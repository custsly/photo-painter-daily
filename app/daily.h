#ifndef PHOTO_DAILY_H
#define PHOTO_DAILY_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define DAILY_MIN_UTC UINT64_C(946684800)
#define DAILY_MAX_UTC UINT64_C(4102444800)
#define DAILY_NO_DAY (-1)
enum { DAILY_IDLE, DAILY_PREPARED, DAILY_STARTED };
enum { DAILY_AUTO = 1, DAILY_MANUAL = 2 };
typedef struct {
    uint64_t checkpoint;
    uint32_t config_seq;
    int32_t last_day;
    int32_t pending_day;
    uint32_t image_crc;
    int32_t pending_index;
    int32_t shown_day;
    int32_t shown_index;
    int32_t attempt_day;
    uint32_t attempt_count;
    uint32_t request_crc;
    char request_id[17];
    int16_t offset_minutes;
    uint8_t hour, minute, enabled, time_valid, time_pending;
    uint8_t phase, reason;
    uint8_t reserved[3];
} daily_state_t;
typedef struct {
    int year, month, day, hour, minute, second;
} daily_calendar_t;

void daily_defaults(daily_state_t *s);
bool daily_state_valid(const daily_state_t *s);
bool daily_calendar_to_utc(const daily_calendar_t *c, uint64_t *utc);
bool daily_utc_to_calendar(uint64_t utc, daily_calendar_t *c);
int32_t daily_local_day(uint64_t utc, int offset);
bool daily_path(int32_t day, int32_t index, char *out, size_t capacity);
bool daily_due(const daily_state_t *s, uint64_t utc);
uint64_t daily_next_due(const daily_state_t *s, uint64_t utc);
uint32_t daily_crc32(const void *data, size_t size);
#endif
