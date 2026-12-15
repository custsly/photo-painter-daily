#include "EPD_7in3e.h"
#include <assert.h>
#include <stdio.h>
static uint64_t now;
static unsigned dc,mode,command,poweroff;
static uint64_t refresh_start;
void DEV_Digital_Write(unsigned pin,unsigned n){if(pin==EPD_DC_PIN)dc=n;}
void DEV_Delay_ms(unsigned n){now+=n*1000u;}
void sleep_ms(unsigned n){now+=n*1000u;}
uint64_t time_us_64(void){return now;}
void watchdog_update(void){}
unsigned DEV_Digital_Read(unsigned pin){
 if(mode==1)return 0;
 if(mode==2 && command==0x12 && now-refresh_start<50000)return 0;
 return 1;
}
void DEV_SPI_WriteByte(unsigned n){if(!dc){command=n;if(n==0x12)refresh_start=now;if(n==0x02)++poweroff;}}
int main(void){
 static UBYTE image[192000];
 mode=1;assert(!EPD_7IN3E_Init());assert(now>=120000000 && command==0);
 mode=0;now=0;assert(!EPD_7IN3E_Display(image));assert(now>=2000000 && poweroff==0);
 mode=2;now=0;assert(EPD_7IN3E_Display(image));assert(poweroff==1 && now>=50000);
 assert(EPD_7IN3E_Sleep());puts("EPD: stuck-low initialization, missing BUSY assertion, normal refresh and sleep passed");
}
