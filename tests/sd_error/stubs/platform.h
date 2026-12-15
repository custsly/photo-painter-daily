#ifndef SD_ERROR_TEST_PLATFORM_H
#define SD_ERROR_TEST_PLATFORM_H
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
typedef unsigned uint;
typedef int64_t absolute_time_t;
typedef struct { bool locked; } mutex_t;
typedef struct { int unused; } FATFS;
enum gpio_drive_strength { GPIO_DRIVE_STRENGTH_2MA };
#define GPIO_IN 0
#define GPIO_OUT 1
#define GPIO_FUNC_SPI 1
#define auto_init_mutex(name) static mutex_t name
#define myASSERT(x) assert(x)
#define DBG_PRINTF(...) ((void)0)
#define LED_ON() ((void)0)
#define LED_OFF() ((void)0)
#define SPI_FILL_CHAR 255
#define STA_NOINIT 1
#define STA_NODISK 2
typedef struct { void *hw_inst; uint baud_rate; } spi_t;
extern unsigned transfers, fail_at;
extern bool spi_locked;
extern bool cs;
static inline bool mutex_is_initialized(mutex_t *m) { (void)m; return true; }
static inline void mutex_init(mutex_t *m) { m->locked=false; }
static inline void mutex_enter_blocking(mutex_t *m) { assert(!m->locked); m->locked=true; }
static inline void mutex_exit(mutex_t *m) { assert(m->locked); m->locked=false; }
static inline void gpio_put(uint p, bool value) { (void)p; cs=value; }
static inline bool gpio_get(uint p) { (void)p; return cs; }
static inline void gpio_init(uint p) { (void)p; }
static inline void gpio_pull_up(uint p) { (void)p; }
static inline void gpio_set_dir(uint p,int v) { (void)p; (void)v; }
static inline void gpio_set_function(uint p,int v) { (void)p; (void)v; }
static inline void gpio_set_drive_strength(uint p,int v) { (void)p; (void)v; }
static inline uint spi_set_baudrate(void *s,uint b) { (void)s; return b; }
static inline absolute_time_t get_absolute_time(void) { static int64_t t; return ++t*100; }
static inline absolute_time_t make_timeout_time_ms(uint t) { return get_absolute_time()+t*1000; }
static inline int64_t absolute_time_diff_us(int64_t a,int64_t b) { return b-a; }
static inline void busy_wait_us(uint t) { (void)t; }
bool spi_transfer(spi_t *,const uint8_t *,uint8_t *,size_t);
void spi_lock(spi_t *);
void spi_unlock(spi_t *);
static inline bool my_spi_init(spi_t *s) { (void)s; return true; }
#endif
