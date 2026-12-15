#ifndef PHOTO_SERVICE_H
#define PHOTO_SERVICE_H
#include <stdint.h>
#define PHOTO_PATH_MAX 100
typedef enum {
    PHOTO_OK = 0, PHOTO_NO_CARD, PHOTO_NO_IMAGES, PHOTO_INVALID,
    PHOTO_IO_ERROR, PHOTO_TIMEOUT, PHOTO_NO_MEMORY
} photo_result_t;
typedef enum {
    PHOTO_BATTERY_NONE, PHOTO_BATTERY_LOW, PHOTO_BATTERY_CRITICAL
} photo_battery_t;
/* Index -1 and an empty path selects the compiled-in default image. */
photo_result_t photo_select(int year, int month, int day, int32_t after_index,
                            char out[PHOTO_PATH_MAX], int32_t *selected_index);
photo_result_t photo_prepare_default(uint32_t *crc);
/* Decode an exact path. No fallback or index mutation. CRC 0 disables comparison. */
photo_result_t photo_prepare(const char *path, uint32_t expected_crc, uint32_t *actual_crc);
/* Draw on the prepared frame only, after CRC validation and before photo_show().
 * NONE leaves the frame untouched. Each new prepare starts from the original. */
void photo_overlay_battery(photo_battery_t level);
photo_result_t photo_show(void);
void photo_release(void);
void photo_set_service_hook(void (*hook)(void));
#endif
