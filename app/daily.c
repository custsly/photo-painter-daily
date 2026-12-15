#include "daily.h"
#include <stdio.h>
#include <string.h>

static bool leap(int y) { return y % 4 == 0 && (y % 100 != 0 || y % 400 == 0); }
static int month_days(int y, int m) {
    static const uint8_t days[] = {31,28,31,30,31,30,31,31,30,31,30,31};
    return days[m - 1] + (m == 2 && leap(y));
}
void daily_defaults(daily_state_t *s) {
    memset(s, 0, sizeof *s);
    s->hour = 8; s->offset_minutes = 480; s->enabled = 1;
    s->last_day = s->pending_day = DAILY_NO_DAY;
    s->shown_day = DAILY_NO_DAY; s->shown_index = s->pending_index = -1;
    s->attempt_day = DAILY_NO_DAY;
}
bool daily_state_valid(const daily_state_t *s) {
    return s->hour < 24 && s->minute < 60 && s->offset_minutes >= -720 &&
        s->offset_minutes <= 840 && s->enabled <= 1 && s->time_valid <= 1 &&
        s->time_pending <= 1 && s->phase <= DAILY_STARTED &&
        s->last_day >= DAILY_NO_DAY && s->last_day < 47482 &&
        s->pending_index >= -1 && s->pending_index <= 9999 &&
        s->shown_index >= -1 && s->shown_index <= 9999 &&
        s->request_id[16] == '\0' &&
        (s->phase == DAILY_IDLE || (((s->pending_day >= 10957 && s->pending_day < 47482) ||
         (s->pending_day == DAILY_NO_DAY && s->pending_index == -1 && s->reason == DAILY_MANUAL)) &&
         (s->reason == DAILY_AUTO || s->reason == DAILY_MANUAL))) &&
        (!s->time_valid || (s->checkpoint >= DAILY_MIN_UTC && s->checkpoint < DAILY_MAX_UTC));
}
bool daily_calendar_to_utc(const daily_calendar_t *c, uint64_t *utc) {
    if (c->year < 2000 || c->year > 2099 || c->month < 1 || c->month > 12 ||
        c->day < 1 || c->day > month_days(c->year, c->month) ||
        c->hour < 0 || c->hour > 23 || c->minute < 0 || c->minute > 59 ||
        c->second < 0 || c->second > 59) return false;
    uint64_t days = 0;
    for (int y = 2000; y < c->year; ++y) days += leap(y) ? 366 : 365;
    for (int m = 1; m < c->month; ++m) days += month_days(c->year, m);
    *utc = DAILY_MIN_UTC + (days + c->day - 1) * 86400 + c->hour * 3600 + c->minute * 60 + c->second;
    return true;
}
bool daily_utc_to_calendar(uint64_t utc, daily_calendar_t *c) {
    if (utc < DAILY_MIN_UTC || utc >= DAILY_MAX_UTC) return false;
    uint64_t days = (utc - DAILY_MIN_UTC) / 86400;
    c->year = 2000;
    while (days >= (uint64_t)(leap(c->year) ? 366 : 365)) {
        days -= leap(c->year) ? 366 : 365; ++c->year;
    }
    c->month = 1;
    while (days >= (uint64_t)month_days(c->year, c->month)) {
        days -= month_days(c->year, c->month); ++c->month;
    }
    c->day = (int)days + 1;
    c->hour = utc % 86400 / 3600; c->minute = utc % 3600 / 60; c->second = utc % 60;
    return true;
}
int32_t daily_local_day(uint64_t utc, int offset) { return (int32_t)(((int64_t)utc + offset * 60) / 86400); }
bool daily_path(int32_t day, int32_t index, char *out, size_t capacity) {
    daily_calendar_t c;
    if (day < 0 || index < 0 || index > 9999 || !daily_utc_to_calendar((uint64_t)day * 86400, &c)) return false;
    int n = index == 0 ? snprintf(out, capacity, "pic/%04d%02d%02d.bmp", c.year, c.month, c.day) :
        snprintf(out, capacity, "pic/%04d%02d%02d-%ld.bmp", c.year, c.month, c.day, (long)index);
    return n > 0 && (size_t)n < capacity;
}
static uint64_t today_due(const daily_state_t *s, uint64_t utc) {
    return (uint64_t)((int64_t)daily_local_day(utc, s->offset_minutes) * 86400 +
        s->hour * 3600 + s->minute * 60 - s->offset_minutes * 60);
}
bool daily_due(const daily_state_t *s, uint64_t utc) {
    return s->time_valid && !s->time_pending && s->enabled &&
        utc >= DAILY_MIN_UTC && utc < DAILY_MAX_UTC &&
        daily_local_day(utc, s->offset_minutes) > s->last_day && utc >= today_due(s, utc);
}
uint64_t daily_next_due(const daily_state_t *s, uint64_t utc) {
    if (!s->enabled || !s->time_valid || s->time_pending) return 0;
    uint64_t due = today_due(s, utc);
    if (utc > due || daily_local_day(utc, s->offset_minutes) <= s->last_day) due += 86400;
    return due;
}
uint32_t daily_crc32(const void *data, size_t size) {
    const uint8_t *p = data;
    uint32_t crc = UINT32_MAX;
    while (size--) {
        crc ^= *p++;
        for (int i = 0; i < 8; ++i) crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
    }
    return ~crc;
}
