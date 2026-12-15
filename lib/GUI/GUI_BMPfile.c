/*****************************************************************************
* | File      	:   GUI_BMPfile.h
* | Author      :   Waveshare team
* | Function    :   Hardware underlying interface
* | Info        :
*                   Used to shield the underlying layers of each master
*                   and enhance portability
*----------------
* |	This version:   V1.0
* | Date        :   2022-10-11
* | Info        :   
* -----------------------------------------------------------------------------
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documnetation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to  whom the Software is
# furished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS OR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.
#
******************************************************************************/
#include "GUI_BMPfile.h"
#include "GUI_Paint.h"
#include <string.h>

static uint16_t le16(const uint8_t *p) { return p[0] | ((uint16_t)p[1] << 8); }
static uint32_t le32(const uint8_t *p) {
    return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static uint32_t crc_update(uint32_t crc, const uint8_t *p, size_t n) {
    while (n--) {
        crc ^= *p++;
        for (unsigned i = 0; i < 8; ++i)
            crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
    }
    return crc;
}
static int read_exact(FIL *file, uint8_t *buf, UINT size, uint32_t *crc) {
    UINT got = 0;
    if (f_read(file, buf, size, &got) != FR_OK || got != size) return GUI_BMP_IO;
    *crc = crc_update(*crc, buf, size);
    return GUI_BMP_OK;
}
/* Reads once: the CRC describes exactly the bytes that produced this frame. */
int GUI_DecodeBmp6(FIL *file, uint32_t *out_crc, void (*hook)(void)) {
    uint8_t header[54], row[2400];
    uint32_t crc = 0xffffffffu;
    if (f_lseek(file, 0) != FR_OK || read_exact(file, header, sizeof header, &crc)) return GUI_BMP_IO;
    uint32_t size = le32(header + 2), offset = le32(header + 10);
    uint32_t dib = le32(header + 14), width = le32(header + 18), height = le32(header + 22);
    if (header[0] != 'B' || header[1] != 'M' || dib < 40 || dib > 124 ||
        !((width == 800 && height == 480) || (width == 480 && height == 800)) ||
        le16(header + 26) != 1 || le16(header + 28) != 24 || le32(header + 30) != 0 ||
        size != f_size(file) || size > 2097152u || offset < 14 + dib || offset > size ||
        size - offset < width * height * 3u) return GUI_BMP_INVALID;
    uint32_t image_size = le32(header + 34);
    if (image_size && image_size != width * height * 3u) return GUI_BMP_INVALID;
    /* Both supported widths have naturally aligned 24-bit rows. */
    for (uint32_t remaining = offset - sizeof header; remaining;) {
        UINT n = remaining > sizeof row ? sizeof row : remaining;
        if (read_exact(file, row, n, &crc)) return GUI_BMP_IO;
        remaining -= n;
        if (hook) hook();
    }
    Paint_SetRotate(width > height ? 0 : 90);
    for (uint32_t y = 0; y < height; ++y) {
        if (read_exact(file, row, width * 3u, &crc)) return GUI_BMP_IO;
        for (uint32_t x = 0; x < width; ++x) {
            const uint8_t *p = row + x * 3u;
            uint8_t color;
            if (p[0] == 0 && p[1] == 0 && p[2] == 0) color = 0;
            else if (p[0] == 255 && p[1] == 255 && p[2] == 255) color = 1;
            else if (p[0] == 0 && p[1] == 255 && p[2] == 255) color = 2;
            else if (p[0] == 0 && p[1] == 0 && p[2] == 255) color = 3;
            else if (p[0] == 255 && p[1] == 0 && p[2] == 0) color = 5;
            else if (p[0] == 0 && p[1] == 255 && p[2] == 0) color = 6;
            else return GUI_BMP_INVALID;
            /* Preserve the vendor's mirror and portrait rotation. */
            Paint_SetPixel(width - 1u - x, y, color);
        }
        if (hook) hook();
    }
    for (uint32_t remaining = size - offset - width * height * 3u; remaining;) {
        UINT n = remaining > sizeof row ? sizeof row : remaining;
        if (read_exact(file, row, n, &crc)) return GUI_BMP_IO;
        remaining -= n;
        if (hook) hook();
    }
    if (out_crc) *out_crc = crc ^ 0xffffffffu;
    return GUI_BMP_OK;
}

/* Compatibility entry point: caller owns the mount and paint buffer. */
UBYTE GUI_ReadBmp_RGB_6Color(const char *path, UWORD x, UWORD y) {
    FIL file;
    if (!path || x || y || f_open(&file, path, FA_READ) != FR_OK) return GUI_BMP_IO;
    int result = GUI_DecodeBmp6(&file, NULL, watchdog_update);
    if (f_close(&file) != FR_OK) result = GUI_BMP_IO;
    return result;
}
