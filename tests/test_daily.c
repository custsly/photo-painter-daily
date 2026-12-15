#include "daily.h"
#include "state_store.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static uint8_t flash[STORE_BYTES];
static int fail_after=-1;
static bool rd(uint32_t offset,void *out,size_t n) { assert(offset+n<=sizeof flash); memcpy(out,flash+offset,n); return true; }
static bool consume(void) { if (fail_after==0) return false; if (fail_after>0) --fail_after; return true; }
static bool pg(uint32_t offset,const void *data,size_t n) {
    assert(offset%256==0 && n%256==0 && offset+n<=sizeof flash);
    const uint8_t *p=data;
    for (size_t i=0;i<n;++i) { if (!consume()) return false; assert((flash[offset+i]&p[i])==p[i]); flash[offset+i]&=p[i]; }
    return true;
}
static bool er(uint32_t offset,size_t n) {
    assert(offset%4096==0 && n%4096==0 && offset+n<=sizeof flash);
    for (size_t i=0;i<n;++i) { if (!consume()) return false; flash[offset+i]=255; }
    return true;
}
static uint64_t epoch(int y,int m,int d,int h,int min,int sec) {
    daily_calendar_t c={y,m,d,h,min,sec}; uint64_t utc; assert(daily_calendar_to_utc(&c,&utc)); return utc;
}
static void dates(void) {
    /* Round trip every day in the hardware calendar, including 2038. */
    for (uint64_t u=DAILY_MIN_UTC;u<DAILY_MAX_UTC;u+=86400) {
        daily_calendar_t c; uint64_t back;
        assert(daily_utc_to_calendar(u+43210,&c));
        assert(daily_calendar_to_utc(&c,&back) && back==u+43210);
    }
    daily_calendar_t bad={2026,2,29,0,0,0}; uint64_t utc;
    assert(!daily_calendar_to_utc(&bad,&utc)); bad.year=2024;
    assert(daily_calendar_to_utc(&bad,&utc));
    daily_state_t s; daily_defaults(&s); s.time_valid=1; s.checkpoint=DAILY_MIN_UTC;
    uint64_t morning=epoch(2026,9,20,0,0,0); /* Beijing 08:00 */
    assert(!daily_due(&s,morning-1)); assert(daily_due(&s,morning));
    assert(daily_due(&s,morning+15*3600));
    s.last_day=daily_local_day(morning,480);
    assert(!daily_due(&s,morning)); assert(daily_due(&s,morning+86400));
    assert(!daily_due(&s,morning-86400));
    s.hour=7; assert(!daily_due(&s,morning)); /* Config edits do not reset dedupe. */
    s.enabled=0; assert(!daily_due(&s,morning+86400));
    s.enabled=1; s.time_pending=1; assert(!daily_due(&s,morning+86400));
    char path[100];
    assert(daily_path(daily_local_day(morning,480),10,path,sizeof path));
    assert(!strcmp(path,"pic/20260920-10.bmp"));
    assert(daily_path(daily_local_day(morning,480),0,path,sizeof path));
    assert(!strcmp(path,"pic/20260920.bmp"));
    assert(!daily_path(daily_local_day(morning,480),1,path,5));
    assert(daily_crc32("123456789",9)==0xcbf43926u);
}
static void power_cut(unsigned records) {
    memset(flash,255,sizeof flash); fail_after=-1;
    state_store_t st; daily_state_t s; store_io_t io={rd,pg,er};
    assert(state_store_load(&st,io,&s));
    s.time_valid=1; s.checkpoint=epoch(2026,9,20,0,0,0);
    for (unsigned i=0;i<records;++i) { s.config_seq=i+1; assert(state_store_save(&st,&s)); }
    uint8_t baseline[STORE_BYTES]; memcpy(baseline,flash,sizeof flash);
    unsigned budget=records%16==0 && records ? STORE_BANK+STORE_RECORD : STORE_RECORD;
    /* Interrupt every byte of erase, body program and commit program. */
    for (unsigned cut=0;cut<=budget;++cut) {
        memcpy(flash,baseline,sizeof flash); fail_after=-1;
        assert(state_store_load(&st,io,&s));
        daily_state_t next=s; next.config_seq=records+1;
        fail_after=(int)cut; (void)state_store_save(&st,&next); fail_after=-1;
        daily_state_t recovered; state_store_t reload;
        assert(state_store_load(&reload,io,&recovered));
        assert(recovered.config_seq==records || recovered.config_seq==records+1);
        /* A torn slot must be skipped on the subsequent successful write. */
        recovered.config_seq=1000; assert(state_store_save(&reload,&recovered));
        assert(state_store_load(&reload,io,&recovered)); assert(recovered.config_seq==1000);
    }
}
static void refresh_transaction(void) {
    memset(flash,255,sizeof flash); fail_after=-1;
    state_store_t st; daily_state_t s; store_io_t io={rd,pg,er};
    assert(state_store_load(&st,io,&s));
    s.time_valid=1; s.checkpoint=epoch(2026,9,20,0,0,0);
    s.pending_day=daily_local_day(s.checkpoint,480); s.pending_index=2;
    s.image_crc=123; s.phase=DAILY_STARTED; s.reason=DAILY_AUTO;
    assert(state_store_save(&st,&s));
    assert(state_store_load(&st,io,&s));
    assert(s.phase==DAILY_STARTED && s.pending_index==2 && s.last_day==-1);
    s.last_day=s.pending_day; s.shown_day=s.pending_day; s.shown_index=s.pending_index; s.phase=DAILY_IDLE;
    assert(state_store_save(&st,&s)); assert(state_store_load(&st,io,&s));
    assert(!daily_due(&s,s.checkpoint));
    assert(s.shown_index==2);
}
int main(void) {
    dates(); power_cut(0); power_cut(1); power_cut(16); power_cut(32); refresh_transaction();
    puts("daily/calendar/journal: all tests passed (byte-level power cuts)");
}
