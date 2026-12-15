#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
typedef uint8_t UBYTE;
typedef uint16_t UWORD;
typedef uint32_t UDOUBLE;
#define EPD_POWER_EN 16
void watchdog_update(void);
void DEV_Digital_Write(unsigned,unsigned);
void sleep_ms(unsigned);
uint64_t time_us_64(void);
