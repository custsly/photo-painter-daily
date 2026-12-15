#ifndef WAVESHARE_PCF85063_H_
#define WAVESHARE_PCF85063_H_

#include <stdbool.h>
#include <stdint.h>

#define PCF85063_ADDRESS 0x51
#define RTC_TIME_MARKER 0xA5
#define RTC_ALARM_FLAG 0x40

typedef struct {
    uint16_t year;
    uint8_t month, day, hour, minute, second;
} rtc_datetime_t;

typedef struct {
    rtc_datetime_t time;
    uint8_t control1, control2, seconds_raw, ram;
    bool valid;
} rtc_snapshot_t;

/* A successful read is distinct from a valid clock. This never clears OS/AF. */
bool rtc_read_snapshot(rtc_snapshot_t *snapshot);
/* Explicit calibration only. Caller must persist PENDING first and confirm
 * time advances using a later snapshot before committing calibration. */
bool rtc_set_utc(const rtc_datetime_t *time);
/* UTC daily alarm: match second zero, minute and hour; ignore day/weekday.
 * Caller captures pending AF before this operation, which clears old AF/TF. */
bool rtc_set_daily_alarm(uint8_t utc_hour, uint8_t minute, bool enabled);
/* Clear AF, preserve TF even if it becomes asserted during read-modify-write. */
bool rtc_ack_alarm(void);
bool rtc_set_marker(uint8_t marker);

#endif
