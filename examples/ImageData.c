/*****************************************************************************
* | File      	:   ImageData.c
* | Author      :   Waveshare team
* | Function    :	
*----------------
* |	This version:   V1.1
* | Date        :   2019-06-12
* | Info        :
*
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

#include "ImageData.h"
#include "EPD_7in3e.h"
#include <string.h>

/* PhotoPainter Daily: an original geometric sunrise, drawn directly in
 * native panel order. No bitmap, extra framebuffer or floating point. */
_Static_assert(EPD_7IN3E_WIDTH == 800 && EPD_7IN3E_HEIGHT == 480,
               "Sunrise composition requires an 800 x 480 panel");

enum {
    INK = EPD_7IN3E_BLACK, PAPER = EPD_7IN3E_WHITE, SUN = EPD_7IN3E_RED,
    GOLD = EPD_7IN3E_YELLOW, LAKE = EPD_7IN3E_BLUE, HILL = EPD_7IN3E_GREEN,
    STRIDE = EPD_7IN3E_WIDTH / 2, HORIZON = 268
};

/* Horizontal half-open interval [left, right). Each byte holds two
 * pixels, with the left pixel in the upper nibble. */
static void span(uint8_t *frame, int y, int left, int right, uint8_t color) {
    if (left < 0) left = 0;
    if (right > EPD_7IN3E_WIDTH) right = EPD_7IN3E_WIDTH;
    if ((unsigned)y >= EPD_7IN3E_HEIGHT || left >= right) return;
    uint8_t *row = frame + y * STRIDE;
    if (left & 1) {
        row[left / 2] = (row[left / 2] & 0xf0) | color;
        ++left;
    }
    memset(row + left / 2, color * 0x11, (right - left) / 2);
    if (right & 1) row[right / 2] = (row[right / 2] & 0x0f) | (color << 4);
}

/* Vertices are ordered top to bottom so flat edges require no division. */
static void triangle(uint8_t *frame, uint8_t color, int x0, int y0,
                     int x1, int y1, int x2, int y2) {
    for (int y = y0; y < y2; ++y) {
        int a = x0 + (x2 - x0) * (y - y0) / (y2 - y0);
        int b = y < y1 ? x0 + (x1 - x0) * (y - y0) / (y1 - y0)
                       : x1 + (x2 - x1) * (y - y1) / (y2 - y1);
        span(frame, y, a < b ? a : b, a < b ? b : a, color);
    }
}

static void pine(uint8_t *frame, int x, int base, int height) {
    for (int tier = 0; tier < 3; ++tier) {
        int top = base - height + tier * height / 5;
        int half = height * (tier + 3) / 30;
        triangle(frame, INK, x, top, x - half, top + height / 2,
                 x + half, top + height / 2);
    }
    for (int y = base - height / 4; y < base; ++y)
        span(frame, y, x - 2, x + 2, INK);
}

static void gull(uint8_t *frame, int x, int y, int size) {
    triangle(frame, INK, x - size, y, x + 1, y + size / 4, x, y + size / 2);
    triangle(frame, INK, x + size, y - size / 4, x - 1, y + size / 4, x, y + size / 2);
}

void image_draw_default(uint8_t *frame, void (*service)(void)) {
    /* Rising sun and ribbons of mist. */
    memset(frame, PAPER * 0x11, STRIDE * HORIZON);
    memset(frame + STRIDE * HORIZON, LAKE * 0x11, STRIDE * (EPD_7IN3E_HEIGHT - HORIZON));
    for (int dy = -115; dy < HORIZON - 172; ++dy) {
        int dx = 115;
        while (dx * dx + dy * dy > 115 * 115) --dx;
        span(frame, 172 + dy, 469 - dx, 470 + dx, SUN);
    }
    for (int y = 197; y < HORIZON; ++y) {
        if (y >= 239) span(frame, y, 0, 800, GOLD);
        else if (y < 200 || (y >= 215 && y < 222)) span(frame, y, 0, 800, PAPER);
    }
    /* A small flock over the pass. */
    gull(frame, 314, 78, 25);
    gull(frame, 260, 55, 17);
    gull(frame, 323, 34, 13);
    if (service) service();

    /* Distant peaks, snow fields and overlapping foothills. */
    triangle(frame, LAKE, 34, 143, -107, HORIZON, 214, HORIZON);
    triangle(frame, LAKE, 199, 84, -62, HORIZON, 432, HORIZON);
    triangle(frame, PAPER, 199, 92, 121, 155, 278, 155);
    triangle(frame, LAKE, 199, 92, 186, 155, 278, 155);
    triangle(frame, LAKE, 168, 137, 117, 158, 192, 158);
    triangle(frame, LAKE, 709, 125, 507, HORIZON, 889, HORIZON);
    triangle(frame, PAPER, 709, 133, 638, 192, 776, 192);
    triangle(frame, LAKE, 709, 133, 638, 192, 710, 192);
    triangle(frame, LAKE, 728, 171, 715, 192, 776, 192);
    triangle(frame, HILL, 83, 165, -96, HORIZON, 367, HORIZON);
    triangle(frame, HILL, 792, 173, 552, HORIZON, 911, HORIZON);
    triangle(frame, INK, 0, 199, 0, HORIZON, 249, HORIZON);
    triangle(frame, INK, 800, 205, 616, HORIZON, 800, HORIZON);
    if (service) service();

    /* Broken reflections. All strokes are horizontal in panel coordinates. */
    static const struct { uint16_t left, y, width; uint8_t height, color; } ripples[] = {
        {0, 268, 800, 4, PAPER}, {367, 268, 194, 9, GOLD},
        {397, 277, 138, 6, SUN}, {411, 286, 140, 4, GOLD},
        {378, 294, 123, 6, SUN}, {420, 305, 100, 6, GOLD},
        {390, 317, 96, 4, GOLD}, {456, 329, 84, 5, GOLD},
        {413, 344, 73, 4, GOLD}, {455, 359, 48, 4, GOLD},
        {442, 382, 32, 4, GOLD}, {464, 408, 20, 3, GOLD},
        {0, 281, 217, 3, PAPER}, {211, 296, 112, 3, PAPER},
        {267, 327, 67, 3, PAPER}, {147, 381, 109, 4, PAPER},
        {308, 416, 63, 4, PAPER}, {61, 352, 58, 3, PAPER},
        {646, 285, 154, 3, PAPER}, {554, 304, 57, 3, PAPER},
        {711, 333, 89, 4, PAPER}, {592, 425, 118, 4, PAPER},
        {497, 451, 54, 3, PAPER}, {762, 393, 38, 4, PAPER}
    };
    for (size_t i = 0; i < sizeof ripples / sizeof ripples[0]; ++i) {
        for (int y = ripples[i].y; y < ripples[i].y + ripples[i].height; ++y)
            span(frame, y, ripples[i].left, ripples[i].left + ripples[i].width, ripples[i].color);
    }

    /* A single sail opposite the wooded headland. */
    triangle(frame, PAPER, 636, 282, 587, 369, 636, 369);
    triangle(frame, GOLD, 641, 305, 641, 369, 674, 369);
    for (int y = 374; y < 388; ++y) span(frame, y, 576 + y - 374, 685 - (y - 374), INK);
    for (int y = 388; y < 392; ++y) span(frame, y, 560, 698, PAPER);
    triangle(frame, INK, 0, 379, 0, 480, 332, 480);
    pine(frame, 24, 398, 108);
    pine(frame, 69, 411, 93);
    pine(frame, 115, 426, 139);
    pine(frame, 159, 437, 86);
    pine(frame, 201, 451, 61);
}
