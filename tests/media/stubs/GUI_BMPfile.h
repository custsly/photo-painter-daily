#ifndef TEST_GUI_BMPFILE_H
#define TEST_GUI_BMPFILE_H
#include "ff.h"
typedef uint8_t UBYTE;
typedef uint16_t UWORD;
enum { GUI_BMP_OK, GUI_BMP_INVALID, GUI_BMP_IO };
int GUI_DecodeBmp6(FIL *, uint32_t *, void (*)(void));
void watchdog_update(void);
#endif
