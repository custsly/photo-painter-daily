#include "GUI_BMPfile.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static unsigned count,rotation,lastx,lasty;
void Paint_SetRotate(unsigned n){rotation=n;}
void Paint_SetPixel(unsigned x,unsigned y,unsigned c){assert(c==1);lastx=x;lasty=y;++count;}
void watchdog_update(void){}
int f_open(FIL*f,const char*p,int m){return 1;}
int f_close(FIL*f){return 0;}
int f_lseek(FIL*f,size_t n){f->pos=n;return 0;}
int f_read(FIL*f,void*b,UINT n,UINT*got){if(f->short_at && f->pos>=f->short_at)n=0;else if(n>f->size-f->pos)n=f->size-f->pos;memcpy(b,f->data+f->pos,n);f->pos+=n;*got=n;return 0;}
static void put32(unsigned char*p,uint32_t n){for(int i=0;i<4;i++)p[i]=n>>(8*i);}
static uint32_t crc_ref(unsigned char*p,size_t n){uint32_t c=~0u;while(n--){c^=*p++;for(int i=0;i<8;i++)c=(c>>1)^((c&1)?0xedb88320u:0);}return ~c;}
int main(void){
 size_t size=54+800*480*3;unsigned char*p=calloc(1,size);p[0]='B';p[1]='M';put32(p+2,size);put32(p+10,54);put32(p+14,40);put32(p+18,800);put32(p+22,480);p[26]=1;p[28]=24;memset(p+54,255,size-54);
 FIL f={p,size,0,0};uint32_t crc=0;
 assert(GUI_DecodeBmp6(&f,&crc,NULL)==0);assert(count==384000 && rotation==0 && lastx==0 && lasty==479);assert(crc==crc_ref(p,size));
 put32(p+18,480);put32(p+22,800);count=0;assert(GUI_DecodeBmp6(&f,&crc,NULL)==0);assert(count==384000 && rotation==90 && lasty==799);
 p[54]=12;assert(GUI_DecodeBmp6(&f,&crc,NULL)==GUI_BMP_INVALID);p[54]=255;
 p[28]=8;assert(GUI_DecodeBmp6(&f,&crc,NULL)==GUI_BMP_INVALID);p[28]=24;
 p[30]=1;assert(GUI_DecodeBmp6(&f,&crc,NULL)==GUI_BMP_INVALID);p[30]=0;
 put32(p+10,20);assert(GUI_DecodeBmp6(&f,&crc,NULL)==GUI_BMP_INVALID);put32(p+10,54);
 f.size--;assert(GUI_DecodeBmp6(&f,&crc,NULL)==GUI_BMP_INVALID);f.size++;
 f.short_at=54;assert(GUI_DecodeBmp6(&f,&crc,NULL)==GUI_BMP_IO);
 free(p);puts("decoder: portrait/landscape, CRC, invalid color/header/size/offset/compression and short-read checks passed");
}
