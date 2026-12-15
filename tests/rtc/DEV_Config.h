#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
bool DEV_I2C_Read(uint8_t,uint8_t*,size_t);
bool DEV_I2C_Write(uint8_t,const uint8_t*,size_t);
