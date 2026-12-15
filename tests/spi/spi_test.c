#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef unsigned uint;
typedef unsigned absolute_time_t;
typedef struct { unsigned count; } semaphore_t;
typedef struct { bool read_inc, write_inc; } dma_channel_config;
typedef struct { uint32_t ctrl_trig, transfer_count; } dma_channel_hw_t;
typedef struct { uint32_t ints0, ints1, intr, inte0, inte1; } dma_hw_t;
typedef struct { uint32_t dr, sr, ris; unsigned baud; } spi_inst_t;
typedef struct {
    spi_inst_t *hw_inst;
    uint tx_dma, rx_dma;
    dma_channel_config tx_dma_cfg, rx_dma_cfg;
    semaphore_t sem;
} spi_t;
static dma_hw_t dma_registers;
static dma_hw_t *dma_hw = &dma_registers;
static dma_channel_hw_t channels[4];
static bool busy[4], writable, readable, interrupt_disabled;
static unsigned ticks, aborts, resets, acks[2], irq_changes[2];
static unsigned selected_irq;
enum { COMPLETE, NO_NOTIFICATION, NOTIFY_STILL_BUSY };
static int behavior;
static spi_t bus;
static spi_inst_t peripheral;
#define DMA_CH0_CTRL_TRIG_EN_BITS 1u
#define SPI_FILL_CHAR 0xff
#define myASSERT(x) assert(x)
#define DBG_PRINTF(...) ((void)0)

static uint32_t save_and_disable_interrupts(void) {
    uint32_t old = interrupt_disabled;
    interrupt_disabled = true;
    return old;
}
static void restore_interrupts(uint32_t old) { interrupt_disabled = old; }
static bool sem_try_acquire(semaphore_t *s) {
    if (!s->count) return false;
    --s->count;
    return true;
}
static void sem_release(semaphore_t *s) { ++s->count; }
static void ack(uint irq, uint channel) {
    assert(interrupt_disabled);
    assert(irq == selected_irq && channel == bus.rx_dma);
    ++acks[irq];
    dma_hw->intr &= ~(1u << channel);
}
static void dma_channel_acknowledge_irq0(uint c) { ack(0, c); }
static void dma_channel_acknowledge_irq1(uint c) { ack(1, c); }
static void enable_irq(uint irq, uint channel, bool enabled) {
    assert(interrupt_disabled);
    assert(irq == selected_irq && channel == bus.rx_dma);
    ++irq_changes[irq];
    uint32_t *reg = irq ? &dma_hw->inte1 : &dma_hw->inte0;
    if (enabled) *reg |= 1u << channel;
    else *reg &= ~(1u << channel);
}
static void dma_channel_set_irq0_enabled(uint c, bool e) { enable_irq(0,c,e); }
static void dma_channel_set_irq1_enabled(uint c, bool e) { enable_irq(1,c,e); }
static dma_channel_hw_t *dma_channel_hw_addr(uint c) { return &channels[c]; }
static void hw_clear_bits(volatile uint32_t *reg, uint32_t bits) { *reg &= ~bits; }
static void dma_channel_abort(uint c) {
    assert(interrupt_disabled);
    /* E5 ordering: BOTH channels must be disabled before EITHER abort. */
    assert(!(channels[bus.tx_dma].ctrl_trig & DMA_CH0_CTRL_TRIG_EN_BITS));
    assert(!(channels[bus.rx_dma].ctrl_trig & DMA_CH0_CTRL_TRIG_EN_BITS));
    assert(!((selected_irq ? dma_hw->inte1 : dma_hw->inte0) & (1u << bus.rx_dma)));
    busy[c] = false;
    ++aborts;
    /* Model a completion racing with abort; cleanup must discard it. */
    dma_hw->intr |= 1u << bus.rx_dma;
    bus.sem.count = 1;
}
static bool dma_channel_is_busy(uint c) { return busy[c]; }
static uint spi_get_baudrate(spi_inst_t *s) { return s->baud; }
static void spi_deinit(spi_inst_t *s) {
    assert(!busy[bus.tx_dma] && !busy[bus.rx_dma]);
    s->dr = s->sr = s->ris = 0;
    ++resets;
}
static uint spi_init(spi_inst_t *s, uint baud) { s->baud = baud; return baud; }
static spi_inst_t *spi_get_hw(spi_inst_t *s) { return s; }
static bool spi_is_writable(spi_inst_t *s) { (void)s; return writable; }
static bool spi_is_readable(spi_inst_t *s) { (void)s; return readable; }
static absolute_time_t make_timeout_time_ms(uint ms) { return ticks + ms; }
static bool time_reached(absolute_time_t t) { return ++ticks >= t; }
static void tight_loop_contents(void) {}
static void channel_config_set_read_increment(dma_channel_config *c, bool v) { c->read_inc=v; }
static void channel_config_set_write_increment(dma_channel_config *c, bool v) { c->write_inc=v; }
static void dma_channel_configure(uint c, dma_channel_config *cfg,
                                  volatile void *dst, const volatile void *src,
                                  size_t length, bool start) {
    (void)cfg; (void)dst; (void)src;
    assert(!start && !busy[c]);
    channels[c].transfer_count = (uint)length;
    channels[c].ctrl_trig = DMA_CH0_CTRL_TRIG_EN_BITS;
}
static void dma_start_channel_mask(uint32_t mask) {
    assert(bus.sem.count == 0); /* stale completion drained before launch */
    assert(!(dma_hw->intr & (1u << bus.rx_dma)));
    for (uint c=0;c<4;++c) if (mask & (1u<<c)) busy[c]=true;
}
static bool sem_acquire_timeout_ms(semaphore_t *s, uint ms) {
    (void)s;
    if (behavior == NO_NOTIFICATION) { ticks += ms; return false; }
    if (behavior == COMPLETE) busy[bus.tx_dma] = busy[bus.rx_dma] = false;
    return true;
}

#include "spi-under-test.h"

static void setup(uint irq) {
    memset(&dma_registers,0,sizeof dma_registers);
    memset(channels,0,sizeof channels);
    memset(busy,0,sizeof busy);
    memset(acks,0,sizeof acks);
    memset(irq_changes,0,sizeof irq_changes);
    peripheral = (spi_inst_t){.baud=12500000,.dr=0xaa,.sr=3,.ris=8};
    bus = (spi_t){.hw_inst=&peripheral,.tx_dma=0,.rx_dma=1};
    selected_irq=irq;
    set_spi_dma_irq_channel(irq != 0,true);
    dma_hw->inte0=dma_hw->inte1=0xf;
    ticks=aborts=resets=0;
    interrupt_disabled=false;
    writable=readable=true;
}
static void assert_recovered(void) {
    assert(aborts==2 && resets==1);
    assert(!busy[0] && !busy[1]);
    assert(!interrupt_disabled && !bus.sem.count);
    assert(!(dma_hw->intr & (1u<<bus.rx_dma)));
    assert(irq_changes[selected_irq]==2 && irq_changes[1-selected_irq]==0);
    assert(acks[selected_irq]>0 && acks[1-selected_irq]==0);
    assert(dma_hw->inte0==0xf && dma_hw->inte1==0xf);
    assert(peripheral.baud==12500000 && peripheral.dr==0 && peripheral.ris==0);
}
static void test_dma_failure(uint irq, int mode) {
    setup(irq);
    uint8_t data[512]={0};
    bus.sem.count=1;
    dma_hw->intr=1u<<bus.rx_dma;
    behavior=mode;
    assert(!spi_transfer(&bus,NULL,data,sizeof data));
    assert(ticks>=1000 && ticks<=1001);
    assert_recovered();
    behavior=COMPLETE;
    assert(spi_transfer(&bus,NULL,data,sizeof data));
    assert(aborts==2 && resets==1);
}
static void test_byte_timeout(uint irq, bool tx_timeout) {
    setup(irq);
    writable=!tx_timeout;
    readable=false;
    uint8_t value=0x5a;
    assert(!spi_transfer(&bus,&value,NULL,1));
    assert(ticks==1000);
    assert_recovered();
    writable=readable=true;
    uint8_t result=0;
    assert(spi_transfer(&bus,&value,&result,1) && result==value);
    assert(aborts==2 && resets==1);
}
int main(void) {
    for(uint irq=0;irq<2;++irq) {
        test_dma_failure(irq,NO_NOTIFICATION);
        test_dma_failure(irq,NOTIFY_STILL_BUSY);
        test_byte_timeout(irq,true);
        test_byte_timeout(irq,false);
    }
    puts("SPI recovery tests: 8 cases passed");
    return 0;
}
