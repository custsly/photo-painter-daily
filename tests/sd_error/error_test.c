#include "platform.h"
#include <string.h>
#include "crc.h"
#include "sd_spi.c"
#undef TRACE_PRINTF
#include "sd_card.c"

unsigned transfers, fail_at;
bool spi_locked, cs;
static uint8_t responses[2048];
static bool emulate_card;
static unsigned packet_left, command, queue_pos, queue_size;
static uint8_t queue[32];
static uint8_t card_byte(uint8_t tx) {
    if (queue_pos<queue_size) return queue[queue_pos++];
    if (packet_left) {
        if (--packet_left) return 0xff;
        memset(queue,0,sizeof queue); queue_pos=0; queue_size=1;
        if (command==0) queue[0]=1;
        if (command==8) { queue_size=5; queue[0]=1; queue[3]=1; queue[4]=0xaa; }
        if (command==58) { queue_size=5; queue[1]=0x40; queue[2]=0x10; }
        if (command==9) {
            queue_size=20; queue[1]=0xfe; queue[2]=0x40;
            uint16_t crc=crc16((const char *)&queue[2],16);
            queue[18]=crc>>8; queue[19]=crc;
        }
        return 0xff;
    }
    if ((tx&0xc0)==0x40) { command=tx&0x3f; packet_left=5; }
    return 0xff;
}
bool spi_transfer(spi_t *spi,const uint8_t *tx,uint8_t *rx,size_t n) {
    (void)spi;
    unsigned call=++transfers;
    if (call==fail_at) return false;
    uint8_t value=emulate_card && n==1 ? card_byte(tx ? *tx : 0xff) : responses[call];
    if (rx) memset(rx, value, n);
    return true;
}
void spi_lock(spi_t *spi) { (void)spi; assert(!spi_locked); spi_locked=true; }
void spi_unlock(spi_t *spi) { (void)spi; assert(spi_locked); spi_locked=false; }
static sd_card_t card;
static spi_t spi;
static void reset(void) {
    memset(&card,0,sizeof card);
    card.spi=&spi; card.sectors=1000; card.card_type=SDCARD_V2HC;
    memset(responses,255,sizeof responses);
    transfers=fail_at=0; spi_locked=false; cs=true;
    emulate_card=false; packet_left=queue_pos=queue_size=0;
}
static void assert_failed(void) {
    assert(card.transfer_failed);
    assert(card.m_Status & STA_NOINIT);
    assert(!card.mutex.locked && !spi_locked && cs);
}
int main(void) {
    uint8_t data[512];
    // Single-byte timeout, then repeated calls and release: only one HW attempt.
    reset(); fail_at=1;
    sd_spi_acquire(&card);
    assert(sd_spi_write(&card,0xff)==0xff);
    assert(!sd_spi_transfer(&card,NULL,data,sizeof data));
    sd_spi_release(&card);
    assert(transfers==1); assert_failed();
    // A later healthy initialization clears NOINIT only after the full handshake.
    emulate_card=true; fail_at=0;
    assert(sd_init_card(&card)==0);
    assert(!card.transfer_failed && card.sectors==1024);
    assert(!card.mutex.locked && !spi_locked && cs);
    // Select and command-byte failures must escape public read/write without panic.
    for (unsigned f=1;f<=9;f++) {
        reset(); fail_at=f;
        assert(sd_read_blocks(&card,data,0,1)!=0);
        assert(transfers==f); assert_failed();
        reset(); fail_at=f;
        assert(sd_write_blocks(&card,data,0,1)!=0);
        assert(transfers==f); assert_failed();
    }
    // Successful command R1, data start, payload; fail either CRC byte or release.
    for (unsigned f=11;f<=14;f++) {
        reset(); responses[9]=0; responses[10]=0xfe; fail_at=f;
        assert(sd_read_blocks(&card,data,0,1)!=0);
        assert(transfers==f); assert_failed();
    }
    reset(); responses[9]=0; responses[10]=0xfe;
    responses[11]=responses[12]=responses[13]=0;
    assert(sd_read_blocks(&card,data,0,1)==0);
    assert(!card.transfer_failed && !card.mutex.locked && !spi_locked && cs);
    // Write payload timeout used to assert.
    reset(); responses[9]=0; fail_at=11;
    assert(sd_write_blocks(&card,data,0,1)!=0);
    assert(transfers==11); assert_failed();
    // Init alone clears the sticky error and really attempts the bus again.
    reset(); card.transfer_failed=true; card.m_Status=STA_NOINIT; fail_at=1;
    assert(sd_init_card(&card)&STA_NOINIT);
    assert(transfers==1); assert_failed();
    // Read-ready 0xff must be accepted as an unsigned response byte.
    reset(); assert(sd_wait_ready(&card,100));
    puts("SD transport error tests passed");
}
