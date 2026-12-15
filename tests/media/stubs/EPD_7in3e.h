#include <stdbool.h>
#include <stdint.h>
typedef uint8_t UBYTE;
typedef uint16_t UWORD;
#define EPD_RST_PIN 12
#define EPD_DC_PIN 8
#define EPD_CS_PIN 9
#define EPD_BUSY_PIN 13
#define EPD_7IN3E_WIDTH 800
#define EPD_7IN3E_HEIGHT 480
#define EPD_7IN3E_BLACK 0
#define EPD_7IN3E_WHITE 1
#define EPD_7IN3E_YELLOW 2
#define EPD_7IN3E_RED 3
#define EPD_7IN3E_BLUE 5
#define EPD_7IN3E_GREEN 6
void DEV_Digital_Write(unsigned,unsigned);
void DEV_Delay_ms(unsigned);
unsigned DEV_Digital_Read(unsigned);
void DEV_SPI_WriteByte(unsigned);
void watchdog_update(void);
void sleep_ms(unsigned);
uint64_t time_us_64(void);
bool EPD_7IN3E_Init(void);
bool EPD_7IN3E_Display(UBYTE *);
bool EPD_7IN3E_Sleep(void);
void EPD_7IN3E_SetServiceHook(void (*hook)(void));
