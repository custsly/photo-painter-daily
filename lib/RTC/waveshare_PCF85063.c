#include "waveshare_PCF85063.h"
#include "DEV_Config.h"
#include <string.h>

#define CONTROL1 0x00
#define CONTROL2 0x01
#define RAM 0x03
#define SECONDS 0x04
#define ALARM_SECONDS 0x0B
#define TIMER_MODE 0x11
#define C1_STOP 0x20
#define C1_12H 0x02
#define C1_EXT_TEST 0x80
#define C1_CIE 0x04
#define C1_CAP_SEL 0x01
#define C2_AIE 0x80
#define C2_AF 0x40
#define C2_TF 0x08
#define C2_CLKOUT_OFF 0x07

static uint8_t bcd(uint8_t value)
{
    return (uint8_t)((value / 10) * 16 + value % 10);
}

static bool unbcd(uint8_t raw, uint8_t *value)
{
    if ((raw & 15) > 9 || (raw >> 4) > 9) return false;
    *value = (raw >> 4) * 10 + (raw & 15);
    return true;
}

static uint8_t month_days(uint16_t year, uint8_t month)
{
    static const uint8_t days[] = {31,28,31,30,31,30,31,31,30,31,30,31};
    return days[month - 1] + (month == 2 && year % 4 == 0);
}

static bool valid_date(const rtc_datetime_t *t)
{
    return t && t->year >= 2000 && t->year <= 2099 && t->month >= 1 &&
           t->month <= 12 && t->day >= 1 && t->day <= month_days(t->year, t->month) &&
           t->hour < 24 && t->minute < 60 && t->second < 60;
}

static uint8_t weekday(const rtc_datetime_t *t)
{
    unsigned days = 6; /* 2000-01-01 = Saturday; Sunday = 0. */
    for (uint16_t year = 2000; year < t->year; ++year) days += 365 + (year % 4 == 0);
    for (uint8_t month = 1; month < t->month; ++month) days += month_days(t->year, month);
    return (uint8_t)((days + t->day - 1) % 7);
}

static bool write_byte(uint8_t reg, uint8_t value)
{
    return DEV_I2C_Write(reg, &value, 1);
}

bool rtc_read_snapshot(rtc_snapshot_t *out)
{
    uint8_t raw[11], year = 0;
    if (!out) return false;
    memset(out, 0, sizeof(*out));
    /* One burst latches the complete calendar; bounded I2C completes < 1 s. */
    if (!DEV_I2C_Read(CONTROL1, raw, sizeof(raw))) return false;
    out->control1 = raw[0];
    out->control2 = raw[1];
    out->ram = raw[3];
    out->seconds_raw = raw[4];
    bool decoded = unbcd(raw[4] & 0x7f, &out->time.second) &&
                   unbcd(raw[5] & 0x7f, &out->time.minute) &&
                   unbcd(raw[6] & 0x3f, &out->time.hour) &&
                   unbcd(raw[7] & 0x3f, &out->time.day) &&
                   unbcd(raw[9] & 0x1f, &out->time.month) &&
                   unbcd(raw[10], &year);
    out->time.year = 2000 + year;
    out->valid = decoded && valid_date(&out->time) && (raw[8] & 7) <= 6 &&
                 !(raw[4] & 0x80) && !(raw[0] & (C1_STOP | C1_12H | C1_EXT_TEST));
    return true;
}

bool rtc_set_utc(const rtc_datetime_t *t)
{
    uint8_t c1, c2, readback[7];
    if (!valid_date(t) || !DEV_I2C_Read(CONTROL1, &c1, 1) ||
        !DEV_I2C_Read(CONTROL2, &c2, 1)) return false;
    /* Keep both asynchronous flags until the scheduler explicitly handles them. */
    if (!write_byte(CONTROL2, (c2 & ~C2_AIE) | C2_AF | C2_TF)) return false;
    /* Only crystal load selection survives. No reset command or test mode. */
    c1 &= C1_CAP_SEL;
    if (!write_byte(CONTROL1, c1 | C1_STOP)) return false;
    uint8_t raw[] = {bcd(t->second), bcd(t->minute), bcd(t->hour), bcd(t->day),
                     weekday(t), bcd(t->month), bcd((uint8_t)(t->year - 2000))};
    if (!DEV_I2C_Write(SECONDS, raw, sizeof(raw)) ||
        !DEV_I2C_Read(SECONDS, readback, sizeof(readback)) ||
        memcmp(raw, readback, sizeof(raw)) != 0) {
        /* Leave STOP asserted: partial calibration must never look trustworthy. */
        return false;
    }
    if (!write_byte(CONTROL1, c1)) return false;
    rtc_snapshot_t snapshot;
    return rtc_read_snapshot(&snapshot) && snapshot.valid;
}

bool rtc_set_daily_alarm(uint8_t utc_hour, uint8_t minute, bool enabled)
{
    uint8_t c1, alarm[5] = {0, bcd(minute), bcd(utc_hour), 0x80, 0x80};
    uint8_t verify[5], c2, timer;
    if (utc_hour > 23 || minute > 59) return false;
    if (!DEV_I2C_Read(CONTROL1, &c1, 1)) return false;
    if (enabled && (c1 & (C1_STOP | C1_12H | C1_EXT_TEST))) return false;
    /* Disable AIE/MI/HMI/CLKOUT, retaining flags until sources are quiescent. */
    if (!write_byte(CONTROL2, C2_AF | C2_TF | C2_CLKOUT_OFF) ||
        !write_byte(TIMER_MODE, 0x18) ||
        !write_byte(CONTROL1, c1 & ~C1_CIE) ||
        !DEV_I2C_Write(ALARM_SECONDS, alarm, sizeof(alarm)) ||
        !DEV_I2C_Read(ALARM_SECONDS, verify, sizeof(verify)) ||
        memcmp(alarm, verify, sizeof(alarm)) != 0) return false;
    /* Acknowledge stale AF/TF before AIE; preserve any newly arriving flags
     * in the separate enable write. The scheduler rechecks time afterward. */
    if (!write_byte(CONTROL2, C2_CLKOUT_OFF)) return false;
    c2 = C2_CLKOUT_OFF | (enabled ? C2_AIE : 0);
    if (!write_byte(CONTROL2, c2 | C2_AF | C2_TF) ||
        !DEV_I2C_Read(CONTROL2, &verify[0], 1) ||
        !DEV_I2C_Read(TIMER_MODE, &timer, 1)) return false;
    return (verify[0] & ~(C2_AF | C2_TF)) == c2 && timer == 0x18;
}

bool rtc_ack_alarm(void)
{
    uint8_t c2;
    if (!DEV_I2C_Read(CONTROL2, &c2, 1) ||
        !write_byte(CONTROL2, (c2 & ~C2_AF) | C2_TF) ||
        !DEV_I2C_Read(CONTROL2, &c2, 1)) return false;
    return (c2 & C2_AF) == 0;
}

bool rtc_set_marker(uint8_t marker)
{
    uint8_t value;
    return write_byte(RAM, marker) && DEV_I2C_Read(RAM, &value, 1) && value == marker;
}
