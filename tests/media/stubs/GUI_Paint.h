#include <stdint.h>
extern struct paint {uint8_t *Image;} Paint;
void Paint_NewImage(uint8_t*,unsigned,unsigned,unsigned,unsigned);
void Paint_SetScale(unsigned);
void Paint_SetRotate(unsigned);
void Paint_SetPixel(unsigned, unsigned, unsigned);
