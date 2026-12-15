#include "ff.h"
typedef struct {FATFS fatfs;const char *pcName;bool mounted;} sd_card_t;
unsigned sd_get_num(void);
sd_card_t *sd_get_by_num(unsigned);
