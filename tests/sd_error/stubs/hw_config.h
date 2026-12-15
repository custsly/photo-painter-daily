#include "sd_card.h"
static inline size_t sd_get_num(void) { return 0; }
static inline sd_card_t *sd_get_by_num(size_t n) { (void)n; return NULL; }
static inline size_t spi_get_num(void) { return 0; }
static inline spi_t *spi_get_by_num(size_t n) { (void)n; return NULL; }
