#ifndef TEST_FF_H
#define TEST_FF_H
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
typedef unsigned UINT;
typedef struct { const unsigned char *data; size_t size,pos,short_at; } FIL;
typedef int FRESULT;
typedef int FATFS;
typedef struct {unsigned pos;} DIR;
typedef struct {char fname[256];unsigned fattrib;} FILINFO;
#define FR_OK 0
#define FR_NOT_READY 1
#define FR_DISK_ERR 2
#define FR_NO_FILE 3
#define FR_NO_PATH 4
#define FA_READ 1
#define AM_DIR 16
#define AM_HID 2
#define AM_SYS 4
int f_open(FIL *,const char *,int);
int f_close(FIL *);
int f_mount(FATFS *,const char *,int);
int f_unmount(const char *);
int f_opendir(DIR *,const char *);
int f_readdir(DIR *,FILINFO *);
int f_closedir(DIR *);
#define f_size(f) ((f)->size)
int f_read(FIL *, void *, UINT, UINT *);
int f_lseek(FIL *, size_t);
#endif
