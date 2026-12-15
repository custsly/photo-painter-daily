#ifndef TEST_MAIN_DEV_H
#define TEST_MAIN_DEV_H
#include <stdint.h>
#include <stdbool.h>
#define VBUS 24
#define BAT_OFF 18
#define BAT_STATE 19
#define EPD_POWER_EN 16
#define PICO_ERROR_TIMEOUT (-1)
int gpio_get(unsigned pin);
void gpio_put(unsigned pin, bool value);
unsigned adc_read(void);
uint64_t time_us_64(void);
void sleep_ms(unsigned ms);
int getchar_timeout_us(unsigned timeout);
int DEV_Module_Init(void);
void watchdog_update(void);
void watchdog_enable(unsigned ms, bool pause);
bool watchdog_caused_reboot(void);
#endif
