#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "waveshare_PCF85063.h"

/* Register model implements AF/TF write-zero-to-clear semantics. */
static uint8_t registers[18];
static unsigned operations, fail_at;
static bool fail_all, corrupt_calendar, inject_timer_flag;

bool DEV_I2C_Read(uint8_t reg, uint8_t *out, size_t length)
{
    if (fail_all || ++operations == fail_at) return false;
    assert(reg + length <= sizeof registers);
    memcpy(out, registers + reg, length);
    if (corrupt_calendar && reg == 4) out[0] ^= 1;
    /* A timer event between the CONTROL2 read and AF acknowledgement. */
    if (inject_timer_flag && reg == 1) registers[1] |= 8;
    return true;
}

bool DEV_I2C_Write(uint8_t reg, const uint8_t *data, size_t length)
{
    if (fail_all || ++operations == fail_at) return false;
    assert(reg + length <= sizeof registers);
    for (size_t i = 0; i < length; ++i) {
        if (reg + i == 1)
            registers[1] = (data[i] & ~0x48) | (registers[1] & data[i] & 0x48);
        else registers[reg + i] = data[i];
    }
    return true;
}

static void reset(void)
{
    memset(registers, 0, sizeof registers);
    operations = fail_at = 0;
    fail_all = corrupt_calendar = inject_timer_flag = false;
}

static void test_calendar(void)
{
    reset();
    rtc_snapshot_t snapshot;
    rtc_datetime_t time = {2028, 2, 29, 23, 59, 59};
    assert(rtc_set_utc(&time));
    assert(rtc_read_snapshot(&snapshot) && snapshot.valid);
    assert(snapshot.time.day == 29 && snapshot.time.year == 2028);
    assert(registers[8] == 2); /* Tuesday. */
    time.year = 2027;
    assert(!rtc_set_utc(&time));
    assert(registers[10] == 0x28);
    time.year = 2100;
    assert(!rtc_set_utc(&time));
    assert(!rtc_set_utc(NULL));
    assert(!rtc_read_snapshot(NULL));
    registers[4] |= 0x80;
    assert(rtc_read_snapshot(&snapshot) && !snapshot.valid);
    assert(registers[4] & 0x80); /* Reads must not erase oscillator-stop evidence. */
    registers[4] &= 0x7f;
    registers[5] = 0x6a;
    assert(rtc_read_snapshot(&snapshot) && !snapshot.valid);
    registers[5] = 0x59;
    const uint8_t invalid_modes[] = {0x20, 0x02, 0x80};
    for (size_t i = 0; i < sizeof invalid_modes; ++i) {
        registers[0] = invalid_modes[i];
        assert(rtc_read_snapshot(&snapshot) && !snapshot.valid);
    }
}

static void test_alarm_and_marker(void)
{
    reset();
    registers[1] = 0x48;
    assert(rtc_ack_alarm());
    assert(registers[1] == 8);
    registers[1] = 0x40;
    inject_timer_flag = true;
    assert(rtc_ack_alarm());
    assert(registers[1] == 8); /* Newly arriving TF must survive. */
    inject_timer_flag = false;
    assert(rtc_set_daily_alarm(0, 0, true));
    assert(registers[1] == 0x87);
    assert(registers[11] == 0 && registers[12] == 0 && registers[13] == 0);
    assert(registers[14] == 0x80 && registers[15] == 0x80 && registers[17] == 0x18);
    assert(!rtc_set_daily_alarm(24, 0, true));
    assert(!rtc_set_daily_alarm(0, 60, true));
    assert(rtc_set_daily_alarm(23, 59, true));
    assert(registers[12] == 0x59 && registers[13] == 0x23);
    assert(rtc_set_daily_alarm(0, 0, false));
    assert(registers[1] == 7);
    assert(rtc_set_marker(RTC_TIME_MARKER));
    assert(registers[3] == RTC_TIME_MARKER);
}

static void test_failure_propagation(void)
{
    const rtc_datetime_t time = {2026, 9, 20, 0, 0, 0};
    reset();
    assert(rtc_set_utc(&time));
    unsigned calibration_operations = operations;
    for (unsigned step = 1; step <= calibration_operations; ++step) {
        reset();
        fail_at = step;
        assert(!rtc_set_utc(&time));
    }
    reset();
    corrupt_calendar = true;
    assert(!rtc_set_utc(&time));
    assert(registers[0] & 0x20); /* Failed readback leaves STOP set. */
    reset();
    assert(rtc_set_daily_alarm(0, 0, true));
    unsigned alarm_operations = operations;
    for (unsigned step = 1; step <= alarm_operations; ++step) {
        reset();
        fail_at = step;
        assert(!rtc_set_daily_alarm(0, 0, true));
    }
    reset();
    fail_all = true;
    rtc_snapshot_t snapshot;
    memset(&snapshot, 0xff, sizeof snapshot);
    assert(!rtc_read_snapshot(&snapshot) && !snapshot.valid);
    assert(!rtc_ack_alarm());
    assert(!rtc_set_marker(1));
}

int main(void)
{
    test_calendar();
    test_alarm_and_marker();
    test_failure_propagation();
    puts("RTC driver mock tests passed");
    return 0;
}
