#include "photo_service.h"
#include "DEV_Config.h"
#include "EPD_7in3e.h"
#include "GUI_BMPfile.h"
#include "GUI_Paint.h"
#include "hw_config.h"
#include "ff.h"
#include "ImageData.h"
#include <stdlib.h>
#include <string.h>

enum { FRAME_BYTES = EPD_7IN3E_WIDTH * EPD_7IN3E_HEIGHT / 2 };
static uint8_t *frame;
static void (*service_hook)(void);
static void service(void) {
    watchdog_update();
    if (service_hook) service_hook();
}
void photo_set_service_hook(void (*hook)(void)) {
    service_hook = hook;
    EPD_7IN3E_SetServiceHook(hook);
}
void photo_release(void) {
    free(frame);
    frame = NULL;
    Paint.Image = NULL;
}
static bool new_frame(void) {
    frame = malloc(FRAME_BYTES);
    if (!frame) return false;
    /* The default scene is drawn upright in native 800 x 480 order. */
    Paint_NewImage(frame, EPD_7IN3E_WIDTH, EPD_7IN3E_HEIGHT, ROTATE_0, EPD_7IN3E_WHITE);
    Paint_SetScale(6);
    return true;
}
photo_result_t photo_prepare(const char *path, uint32_t expected_crc, uint32_t *actual_crc) {
    photo_release();
    if (actual_crc) *actual_crc = 0;
    if (!path || !*path || strlen(path) >= PHOTO_PATH_MAX) return PHOTO_INVALID;
    if (sd_get_num() == 0) return PHOTO_NO_CARD;
    sd_card_t *card = sd_get_by_num(0);
    if (!card) return PHOTO_NO_CARD;
    photo_result_t result = PHOTO_NO_CARD;
    FIL file;
    bool opened = false;
    /* Explicit volume selection; never share strtok state with a command parser. */
    char full_path[PHOTO_PATH_MAX + 16];
    int n = snprintf(full_path, sizeof full_path, "%s/%s", card->pcName, path);
    if (n < 0 || (size_t)n >= sizeof full_path) return PHOTO_INVALID;
    if (f_mount(&card->fatfs, card->pcName, 1) != FR_OK) goto cleanup;
    card->mounted = true;
    FRESULT fr = f_open(&file, full_path, FA_READ);
    if (fr != FR_OK) {
        result = (fr == FR_NO_FILE || fr == FR_NO_PATH) ? PHOTO_NO_IMAGES : PHOTO_IO_ERROR;
        goto cleanup;
    }
    opened = true;
    if (!new_frame()) { result = PHOTO_NO_MEMORY; goto cleanup; }
    memset(frame, 0x11, FRAME_BYTES);
    uint32_t crc = 0;
    int decoded = GUI_DecodeBmp6(&file, &crc, service);
    if (decoded != GUI_BMP_OK) {
        result = decoded == GUI_BMP_IO ? PHOTO_IO_ERROR : PHOTO_INVALID;
        goto cleanup;
    }
    if (expected_crc && crc != expected_crc) { result = PHOTO_INVALID; goto cleanup; }
    /* GUI_DecodeBmp6 mirrors X and reads bottom-up rows. Add 180 degrees
     * to its 0/90 rotation so new pixels use the viewer's top-left origin. */
    Paint_SetRotate(Paint.Rotate == ROTATE_90 ? ROTATE_270 : ROTATE_180);
    if (actual_crc) *actual_crc = crc;
    result = PHOTO_OK;
cleanup:
    if (opened && f_close(&file) != FR_OK) result = PHOTO_IO_ERROR;
    if (f_unmount(card->pcName) != FR_OK && result == PHOTO_OK) result = PHOTO_IO_ERROR;
    card->mounted = false;
    if (result != PHOTO_OK) {
        photo_release();
        if (actual_crc) *actual_crc = 0;
    }
    return result;
}

/* Rounded rectangles on the 56 x 32 badge. Double pixel-centre distances
 * keep the corners symmetric without antialiasing or floating point. */
static void battery_rect(int x, int y, int width, int height, int radius, uint8_t color) {
    int left = Paint.Width - 16 - 56 + x;
    int top = 16 + y;
    for (int row = 0; row < height; ++row) {
        int dy = abs(2 * row + 1 - height) - (height - 2 * radius);
        if (dy < 0) dy = 0;
        for (int col = 0; col < width; ++col) {
            int dx = abs(2 * col + 1 - width) - (width - 2 * radius);
            if (dx < 0) dx = 0;
            if (dx * dx + dy * dy <= 4 * radius * radius)
                Paint_SetPixel(left + col, top + row, color);
        }
    }
}
void photo_overlay_battery(photo_battery_t level) {
    if (!frame || (level != PHOTO_BATTERY_LOW && level != PHOTO_BATTERY_CRITICAL)) return;
    bool low = level == PHOTO_BATTERY_LOW;
    battery_rect(0, 0, 51, 32, 8, EPD_7IN3E_WHITE);
    battery_rect(46, 8, 10, 16, 4, EPD_7IN3E_WHITE);
    battery_rect(3, 3, 45, 26, 5, EPD_7IN3E_BLACK);
    battery_rect(46, 11, 7, 10, 1, EPD_7IN3E_BLACK);
    battery_rect(6, 6, 39, 20, 2, low ? EPD_7IN3E_YELLOW : EPD_7IN3E_RED);
    battery_rect(10, 10, 31, 12, 1, EPD_7IN3E_WHITE);
    if (low) {
        battery_rect(6, 7, 12, 18, 0, EPD_7IN3E_YELLOW);
        battery_rect(18, 6, 3, 20, 0, EPD_7IN3E_BLACK);
    }
}

photo_result_t photo_show(void) {
    if (!frame) return PHOTO_INVALID;
    DEV_Digital_Write(EPD_POWER_EN, 1);
    sleep_ms(20);
    bool ok = EPD_7IN3E_Init();
    if (ok) ok = EPD_7IN3E_Display(frame);
    /* On a timeout no further panel commands are issued. Power removal is recovery. */
    if (ok) ok = EPD_7IN3E_Sleep();
    DEV_Digital_Write(EPD_POWER_EN, 0);
    return ok ? PHOTO_OK : PHOTO_TIMEOUT;
}

/* Accept canonical positive decimal indices only: 1..9999, no leading zeros. */
static int32_t parse_index(const char *name, const char *prefix) {
    if (strncmp(name, prefix, 8) != 0) return -1;
    if (strcmp(name + 8, ".bmp") == 0) return 0;
    if (name[8] != '-' || name[9] < '1' || name[9] > '9') return -1;
    int32_t index = 0;
    const char *p = name + 9;
    while (*p >= '0' && *p <= '9') {
        index = index * 10 + (*p++ - '0');
        if (index > 9999) return -1;
    }
    return strcmp(p, ".bmp") == 0 ? index : -1;
}
photo_result_t photo_select(int year, int month, int day, int32_t after_index,
                            char out[PHOTO_PATH_MAX], int32_t *selected_index) {
    if (!out || !selected_index) return PHOTO_INVALID;
    out[0] = 0;
    *selected_index = -1;
    static const unsigned days[] = {0,31,28,31,30,31,30,31,31,30,31,30,31};
    if (year < 2000 || year > 2099 || month < 1 || month > 12 || day < 1 ||
        day > (int)(days[month] + (month == 2 && year % 4 == 0)) ||
        after_index < -1 || after_index > 9999) return PHOTO_INVALID;
    if (sd_get_num() == 0) return PHOTO_NO_CARD;
    sd_card_t *card = sd_get_by_num(0);
    if (!card) return PHOTO_NO_CARD;
    char dir_path[32], prefix[9];
    snprintf(prefix, sizeof prefix, "%04d%02d%02d", year, month, day);
    int n = snprintf(dir_path, sizeof dir_path, "%s/pic", card->pcName);
    if (n < 0 || (size_t)n >= sizeof dir_path) return PHOTO_INVALID;
    photo_result_t result = PHOTO_IO_ERROR;
    bool opened = false, bare = false;
    DIR dir;
    int32_t first = 10000, next = 10000;
    uint64_t deadline = time_us_64() + 10000000ULL;
    FRESULT fr = f_mount(&card->fatfs, card->pcName, 1);
    if (fr != FR_OK) {
        /* No card-detect pin: NOT_READY also covers an unresponsive medium. */
        if (fr == FR_NOT_READY) result = PHOTO_NO_CARD;
        goto done;
    }
    card->mounted = true;
    fr = f_opendir(&dir, dir_path);
    if (fr == FR_NO_PATH || fr == FR_NO_FILE) { result = PHOTO_OK; goto done; }
    if (fr != FR_OK) goto done;
    opened = true;
    for (unsigned entries = 0;; ++entries) {
        FILINFO info;
        if (time_us_64() >= deadline) { result = PHOTO_TIMEOUT; goto done; }
        if (f_readdir(&dir, &info) != FR_OK) goto done;
        if (!info.fname[0]) break;
        if (entries >= 4096) { result = PHOTO_INVALID; goto done; }
        service();
        if ((info.fattrib & (AM_DIR | AM_HID | AM_SYS)) || info.fname[0] == '.') continue;
        int32_t index = parse_index(info.fname, prefix);
        if (index == 0) bare = true;
        if (index <= 0) continue;
        if (index < first) first = index;
        if (index > after_index && index < next) next = index;
    }
    if (first < 10000) {
        *selected_index = next < 10000 ? next : first;
        snprintf(out, PHOTO_PATH_MAX, "pic/%s-%ld.bmp", prefix, (long)*selected_index);
    } else if (bare) {
        *selected_index = 0;
        snprintf(out, PHOTO_PATH_MAX, "pic/%s.bmp", prefix);
    }
    result = PHOTO_OK;
done:
    if (opened && f_closedir(&dir) != FR_OK) result = PHOTO_IO_ERROR;
    if (f_unmount(card->pcName) != FR_OK && result == PHOTO_OK) result = PHOTO_IO_ERROR;
    card->mounted = false;
    if (result != PHOTO_OK) { out[0] = 0; *selected_index = -1; }
    return result;
}
photo_result_t photo_prepare_default(uint32_t *crc) {
    photo_release();
    if (crc) *crc = 0;
    if (!new_frame()) return PHOTO_NO_MEMORY;
    image_draw_default(frame, service);
    uint32_t value = 0xffffffffu;
    for (size_t j = 0; j < FRAME_BYTES; ++j) {
        value ^= frame[j];
        for (unsigned bit = 0; bit < 8; ++bit)
            value = (value >> 1) ^ (0xedb88320u & (0u - (value & 1u)));
        if ((j & 1023u) == 0) service();
    }
    if (crc) *crc = value ^ 0xffffffffu;
    return PHOTO_OK;
}
