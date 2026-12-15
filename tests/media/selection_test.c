#include "photo_service.h"
#include "ImageData.h"
#include "hw_config.h"
#include "GUI_Paint.h"
#include "EPD_7in3e.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static uint8_t sunrise[800*480/2];
static unsigned service_calls;
static void count_service(void){++service_calls;}
static unsigned displays;
static uint8_t bmp[54+800*480*3];
static sd_card_t card={0,"0:",false};
static const char **names;
static unsigned name_count;
static int mount_result,read_result;
static unsigned simulated_entries, attributes;
static uint64_t read_delay;
static uint64_t now;
unsigned sd_get_num(void){return 1;}
sd_card_t *sd_get_by_num(unsigned n){return &card;}
void watchdog_update(void){}
void DEV_Digital_Write(unsigned p,unsigned n){}
void sleep_ms(unsigned n){}
uint64_t time_us_64(void){return now;}
bool EPD_7IN3E_Init(void){return true;}
bool EPD_7IN3E_Display(uint8_t*p){assert(p==Paint.Image); ++displays; return true;}
bool EPD_7IN3E_Sleep(void){return true;}
void EPD_7IN3E_SetServiceHook(void(*h)(void)){}
int f_open(FIL*f,const char*p,int m){*f=(FIL){.data=bmp,.size=sizeof bmp};return FR_OK;}
int f_lseek(FIL*f,size_t n){f->pos=n;return FR_OK;}
int f_read(FIL*f,void*b,UINT n,UINT*got){
 assert(f->pos+n<=f->size);
 memcpy(b,f->data+f->pos,n); f->pos+=n; *got=n; return FR_OK;
}
int f_close(FIL*f){return 0;}
int f_mount(FATFS*f,const char*p,int m){return mount_result;}
int f_unmount(const char*p){return 0;}
int f_opendir(DIR*d,const char*p){d->pos=0;return 0;}
int f_readdir(DIR*d,FILINFO*f){
 memset(f,0,sizeof *f);
 if(simulated_entries) {
  if(d->pos++<simulated_entries) strcpy(f->fname,"unrelated.txt");
 } else if(d->pos<name_count) strcpy(f->fname,names[d->pos++]);
 f->fattrib=attributes;now+=read_delay;return read_result;
}
int f_closedir(DIR*d){return 0;}

/* Golden mask from the approved preview. Mirror vertically and repeat
 * the centre row. Dots preserve the photo, including adjacent nibbles. */
static unsigned badge_pixel(int x,int y,photo_battery_t level,unsigned background){
 static const char mask[][57]={
    ".....WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW..........",
    "...WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW........",
    "..WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW.......",
    ".WWWWW#######################################WWWWW......",
    ".WWW###########################################WWW......",
    "WWWW###########################################WWWW.....",
    "WWW####CCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCC####WWW.....",
    "WWW###CCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCC###WWW.....",
    "WWW###CCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCC###WWWWWW..",
    "WWW###CCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCC###WWWWWWW.",
    "WWW###CCCCWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWCCCC###WWWWWWWW",
    "WWW###CCCCWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWCCCC########WWW",
 };
 if(level==PHOTO_BATTERY_NONE || x<0 || x>=56 || y<0 || y>=32) return background;
 if(y>=16) y=31-y;
 if(level==PHOTO_BATTERY_LOW){
    if(y>=10 && x>=10 && x<18) return EPD_7IN3E_YELLOW;
    if(y>=6 && x>=18 && x<21) return EPD_7IN3E_BLACK;
 }
 switch(mask[y>11 ? 11 : y][x]){
    case '.': return background;
    case 'W': return EPD_7IN3E_WHITE;
    case '#': return EPD_7IN3E_BLACK;
    case 'C': return level==PHOTO_BATTERY_LOW ? EPD_7IN3E_YELLOW : EPD_7IN3E_RED;
    default: assert(0); return 0;
 }
}
static unsigned pixel_at(const uint8_t *frame,int x,int y){
 uint8_t pair=frame[400*y+x/2];
 return x%2 ? pair&15 : pair>>4;
}
static void test_sunrise(void){
 memset(sunrise,0x44,sizeof sunrise);  /* Neither nibble is a supported color. */
 image_draw_default(sunrise,count_service);
 assert(service_calls>0);
 unsigned colors=0;
 for(int y=0;y<480;++y) for(int x=0;x<800;++x)
    colors|=1u<<pixel_at(sunrise,x,y);
 assert(colors==((1u<<EPD_7IN3E_BLACK)|(1u<<EPD_7IN3E_WHITE)|(1u<<EPD_7IN3E_RED)|
                 (1u<<EPD_7IN3E_YELLOW)|(1u<<EPD_7IN3E_BLUE)|(1u<<EPD_7IN3E_GREEN)));
 assert(pixel_at(sunrise,469,172)==EPD_7IN3E_RED);
 assert(pixel_at(sunrise,469,271)==EPD_7IN3E_YELLOW);
 assert(pixel_at(sunrise,799,479)==EPD_7IN3E_BLUE);

 uint32_t crc;
 assert(photo_prepare_default(&crc)==PHOTO_OK);
 assert(Paint.Width==800 && Paint.Height==480 && Paint.Rotate==ROTATE_0);
 assert(Paint.Scale==6 && Paint.WidthByte==400 && Paint.HeightByte==480);
 assert(memcmp(Paint.Image,sunrise,sizeof sunrise)==0);
 /* Independent CRC-32 of the reviewed native bytes, before the overlay. */
 assert(crc==0x795c0fa2u);
 photo_release();
}
static void check_frame(int width,bool builtin,photo_battery_t level){
 int height=width==800 ? 480 : 800;
 assert(Paint.Image);
 for(int y=0;y<height;++y) for(int x=0;x<width;++x){
    /* Independent source-to-panel coordinates, including BMP bottom-up rows. */
    int px=builtin ? x : (width==800 ? 799-x : y);
    int py=builtin ? y : (width==800 ? 479-y : 479-x);
    unsigned pixel=pixel_at(Paint.Image,px,py);
    unsigned background=builtin ? pixel_at(sunrise,x,y) : EPD_7IN3E_GREEN;
    assert(pixel==badge_pixel(x-(width-72),y-16,level,background));
 }
}
static void put32(unsigned offset,uint32_t n){
 for(int i=0;i<4;++i) bmp[offset+i]=(uint8_t)(n>>(i*8));
}
static void test_battery(int width,bool builtin){
 uint32_t crc,again;
 if(builtin){
    assert(photo_prepare_default(&crc)==PHOTO_OK);
 }else{
    bmp[0]='B'; bmp[1]='M'; put32(2,sizeof bmp); put32(10,54); put32(14,40);
    put32(18,width); put32(22,width==800 ? 480 : 800); bmp[26]=1; bmp[28]=24;
    for(size_t i=54;i<sizeof bmp;i+=3) bmp[i+1]=255;
    assert(photo_prepare("pic/sample.bmp",0,&crc)==PHOTO_OK);
 }
 unsigned before=displays;
 photo_overlay_battery(PHOTO_BATTERY_NONE);
 photo_overlay_battery((photo_battery_t)99);
 check_frame(width,builtin,PHOTO_BATTERY_NONE);
 photo_overlay_battery(PHOTO_BATTERY_LOW);
 check_frame(width,builtin,PHOTO_BATTERY_LOW);
 photo_overlay_battery(PHOTO_BATTERY_CRITICAL);
 check_frame(width,builtin,PHOTO_BATTERY_CRITICAL);
 assert(displays==before);
 assert(photo_show()==PHOTO_OK && displays==before+1);
 if(builtin){
    assert(photo_prepare_default(&again)==PHOTO_OK && again==crc);
 }else{
    assert(photo_prepare("pic/sample.bmp",crc,&again)==PHOTO_OK && again==crc);
 }
 check_frame(width,builtin,PHOTO_BATTERY_NONE);
 if(!builtin){
    assert(photo_prepare("pic/sample.bmp",crc^1u,&again)==PHOTO_INVALID && !again);
    assert(!Paint.Image);
 }
 photo_release();
 photo_overlay_battery(PHOTO_BATTERY_CRITICAL);
 assert(photo_show()==PHOTO_INVALID && displays==before+1);
}
int main(void){
 const char *list[]={"20260920-10.bmp","20260920-2.bmp","20260920-1.bmp","20260920.bmp","20260920-01.bmp","20260920-10000.bmp","20260920-0.bmp","20260921-1.bmp","._20260920-3.bmp"};
 names=list;name_count=9;char out[100];int32_t index;
 assert(photo_select(2026,9,20,-1,out,&index)==PHOTO_OK && index==1 && !strcmp(out,"pic/20260920-1.bmp"));
 assert(photo_select(2026,9,20,1,out,&index)==PHOTO_OK && index==2);
 assert(photo_select(2026,9,20,2,out,&index)==PHOTO_OK && index==10);
 assert(photo_select(2026,9,20,10,out,&index)==PHOTO_OK && index==1);
 names=list+3;name_count=4;assert(photo_select(2026,9,20,-1,out,&index)==PHOTO_OK && index==0);
 names=list+4;name_count=3;assert(photo_select(2026,9,20,-1,out,&index)==PHOTO_OK && index==-1 && !out[0]);
 mount_result=FR_NOT_READY;assert(photo_select(2026,9,20,-1,out,&index)==PHOTO_NO_CARD && index==-1);
 mount_result=FR_DISK_ERR;assert(photo_select(2026,9,20,-1,out,&index)==PHOTO_IO_ERROR);
 mount_result=0;read_result=FR_DISK_ERR;assert(photo_select(2026,9,20,-1,out,&index)==PHOTO_IO_ERROR);
 assert(photo_select(2026,2,29,-1,out,&index)==PHOTO_INVALID);
 read_result=0;names=list;name_count=9;
 attributes=AM_HID;assert(photo_select(2026,9,20,-1,out,&index)==PHOTO_OK && index==-1);
 attributes=AM_DIR;assert(photo_select(2026,9,20,-1,out,&index)==PHOTO_OK && index==-1);
 attributes=0;simulated_entries=4096;
 assert(photo_select(2026,9,20,-1,out,&index)==PHOTO_OK);
 simulated_entries=4097;assert(photo_select(2026,9,20,-1,out,&index)==PHOTO_INVALID);
 simulated_entries=0;read_delay=10000000;
 assert(photo_select(2026,9,20,-1,out,&index)==PHOTO_TIMEOUT);read_delay=0;
 uint32_t crc;assert(photo_prepare_default(&crc)==PHOTO_OK);assert(photo_show()==PHOTO_OK);photo_release();assert(photo_show()==PHOTO_INVALID);
 puts("selection: numeric order/wrap/exact date/canonical index/bare fallback/default/error/date/bounds/timeout validation passed");
 test_sunrise();
 puts("sunrise: native 800x480 frame, six colors, service hook and CRC passed");
 test_battery(800,false);
 test_battery(480,false);
 test_battery(800,true);
 puts("battery: full-frame portrait/landscape/default pixels, CRC, cleanup and refresh count passed");
}
