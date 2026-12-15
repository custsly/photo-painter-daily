#include "state_store.h"
#include <string.h>

#define STORE_MAGIC 0x44505031u
#define STORE_COMMIT 0x434f4d31u
_Static_assert(sizeof(daily_state_t) <= 220, "state must fit one flash page");
static uint32_t get32(const uint8_t *p) { uint32_t v; memcpy(&v,p,4); return v; }
static void put32(uint8_t *p, uint32_t v) { memcpy(p,&v,4); }
static bool decode(const uint8_t *r, daily_state_t *s, uint64_t *sequence) {
    if (get32(r) != STORE_MAGIC || get32(r+4) != sizeof *s ||
        get32(r+256) != STORE_COMMIT || get32(r+252) != daily_crc32(r,252) ||
        get32(r+260) != get32(r+252)) return false;
    memcpy(sequence,r+8,8); memcpy(s,r+16,sizeof *s);
    return *sequence != 0 && daily_state_valid(s);
}
bool state_store_load(state_store_t *store, store_io_t io, daily_state_t *state) {
    *store = (state_store_t){.io=io,.latest=-1};
    daily_defaults(state);
    for (unsigned offset=0; offset<STORE_BYTES; offset+=STORE_RECORD) {
        uint8_t record[STORE_RECORD]; daily_state_t candidate; uint64_t seq;
        if (!io.read(offset,record,sizeof record)) return false;
        if (decode(record,&candidate,&seq) && seq > store->sequence) {
            *state=candidate; store->sequence=seq; store->latest=(int)offset;
        }
    }
    return true;
}
static bool erased(const uint8_t *r) {
    for (unsigned i=0;i<STORE_RECORD;++i) if (r[i]!=0xff) return false;
    return true;
}
bool state_store_save(state_store_t *store, const daily_state_t *state) {
    if (!daily_state_valid(state) || store->sequence == UINT64_MAX) return false;
    uint8_t record[STORE_RECORD], verify[STORE_RECORD];
    unsigned bank=store->latest<0 ? 0 : (unsigned)store->latest/STORE_BANK*STORE_BANK;
    unsigned target=bank+STORE_BANK;
    /* Skip torn slots; never program over a partially written page. */
    for (unsigned pos=bank;pos<bank+STORE_BANK;pos+=STORE_RECORD) {
        if (!store->io.read(pos,verify,sizeof verify)) return false;
        if (erased(verify)) { target=pos; break; }
    }
    if (target == bank+STORE_BANK) {
        target=bank==0 ? STORE_BANK : 0;
        if (!store->io.erase(target,STORE_BANK)) return false;
    }
    memset(record,0xff,sizeof record);
    put32(record,STORE_MAGIC); put32(record+4,sizeof *state);
    uint64_t sequence=store->sequence+1;
    memcpy(record+8,&sequence,8); memcpy(record+16,state,sizeof *state);
    put32(record+252,daily_crc32(record,252));
    if (!store->io.program(target,record,256) || !store->io.read(target,verify,256) ||
        memcmp(record,verify,256)) return false;
    put32(record+256,STORE_COMMIT); put32(record+260,get32(record+252));
    if (!store->io.program(target+256,record+256,256) ||
        !store->io.read(target,verify,sizeof verify) || memcmp(record,verify,sizeof verify)) return false;
    store->sequence=sequence; store->latest=(int)target;
    return true;
}
