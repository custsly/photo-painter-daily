/* Exercise the actual firmware command handlers, refresh transaction, and loop.
 * Hardware/storage/media endpoints are simulated; calendar logic is production. */
#include <assert.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
static int captured_printf(const char *, ...);
#define printf captured_printf
#define main firmware_main
#include "../../main.c"
#undef main
#undef printf

static char output[16384], prepared_path[PHOTO_PATH_MAX];
static size_t output_length;
static daily_state_t durable;
static uint64_t fake_us, epoch, stop_us;
static unsigned show_calls, select_calls, default_calls, saves, save_failure_at;
static unsigned adc_raw, overlay_calls;
static int adc_after_start;
static photo_battery_t frame_warning, shown_warning;
static int selected_after;
static bool rtc_ok, usb_present, rebooted, crash_on_show;
static bool panel_off, battery_off;
static bool inject_midnight_recover, inject_next, no_date_images, cross_midnight_prepare;
static photo_result_t show_result, select_result;
static uint32_t prepared_crc;
static jmp_buf stop_loop;

static int captured_printf(const char *format, ...) {
    va_list args;
    va_start(args, format);
    int n = vsnprintf(output + output_length, sizeof output - output_length, format, args);
    va_end(args);
    assert(n >= 0 && (size_t)n < sizeof output - output_length);
    output_length += n;
    return n;
}
int gpio_get(unsigned pin) { return pin == VBUS ? usb_present : 1; }
void gpio_put(unsigned pin, bool value) {
    if (pin == EPD_POWER_EN) panel_off = !value;
    if (pin == BAT_OFF && !value) {
        assert(panel_off && !usb_present);
        battery_off = true;
        longjmp(stop_loop, 1);
    }
}
unsigned adc_read(void) {
    assert(!usb_present);
    return adc_raw;
}
uint64_t time_us_64(void) { return fake_us; }
void sleep_ms(unsigned ms) {
    fake_us += (uint64_t)ms * 1000;
    if (fake_us >= stop_us) longjmp(stop_loop, 1);
}
int getchar_timeout_us(unsigned timeout) {
    /* Queue just before midnight while a previous refresh's cooldown is active. */
    if (inject_midnight_recover) {
        inject_midnight_recover = false;
        last_refresh_ms = monotonic_ms();
        char line[] = "@PP1 recover1 RECOVER";
        command(line);
    }
    if (inject_next) {
        inject_next = false;
        char line[] = "@PP1 next1 NEXT";
        command(line);
    }
    return PICO_ERROR_TIMEOUT;
}
int DEV_Module_Init(void) { return 0; }
void watchdog_update(void) {}
void watchdog_enable(unsigned ms, bool pause) {}
bool watchdog_caused_reboot(void) { return rebooted; }
bool sd_init_driver(void) { return true; }
bool rtc_read_snapshot(rtc_snapshot_t *snapshot) {
    daily_calendar_t calendar;
    assert(daily_utc_to_calendar(epoch + fake_us / 1000000, &calendar));
    memset(snapshot, 0, sizeof *snapshot);
    snapshot->time = (rtc_datetime_t){calendar.year, calendar.month, calendar.day,
        calendar.hour, calendar.minute, calendar.second};
    snapshot->valid = rtc_ok;
    snapshot->ram = RTC_TIME_MARKER;
    return true;
}
bool rtc_set_utc(const rtc_datetime_t *time) { return true; }
bool rtc_set_marker(uint8_t marker) { return true; }
bool rtc_set_daily_alarm(uint8_t hour, uint8_t minute, bool enabled) { return true; }
bool rtc_ack_alarm(void) { return true; }
store_io_t flash_store_io(void) { return (store_io_t){0}; }
bool state_store_load(state_store_t *s, store_io_t io, daily_state_t *value) {
    *value = durable;
    return true;
}
bool state_store_save(state_store_t *s, const daily_state_t *value) {
    assert(daily_state_valid(value));
    ++saves;
    if (saves == save_failure_at) return false;
    durable = *value;
    if (value->phase == DAILY_STARTED && adc_after_start >= 0)
        adc_raw = (unsigned)adc_after_start;
    return true;
}
photo_result_t photo_select(int year, int month, int day, int32_t after,
                            char out[PHOTO_PATH_MAX], int32_t *index) {
    ++select_calls;
    selected_after = after;
    *index = -1;
    out[0] = 0;
    if (select_result != PHOTO_OK || no_date_images) return select_result;
    *index = after < 1 || after >= 10 ? 1 : (after < 2 ? 2 : 10);
    snprintf(out, PHOTO_PATH_MAX, "pic/%04d%02d%02d-%ld.bmp", year, month, day, (long)*index);
    return PHOTO_OK;
}
photo_result_t photo_prepare(const char *path, uint32_t expected, uint32_t *actual) {
    frame_warning = PHOTO_BATTERY_NONE;
    strcpy(prepared_path, path);
    *actual = prepared_crc;
    if (cross_midnight_prepare) fake_us += 86400000000ULL;
    return PHOTO_OK;
}
photo_result_t photo_prepare_default(uint32_t *crc) {
    frame_warning = PHOTO_BATTERY_NONE;
    ++default_calls;
    *crc = prepared_crc;
    return PHOTO_OK;
}
void photo_overlay_battery(photo_battery_t level) {
    assert(!usb_present && durable.phase == DAILY_STARTED);
    assert(durable.image_crc == prepared_crc && frame_warning == PHOTO_BATTERY_NONE);
    assert(level == PHOTO_BATTERY_LOW || level == PHOTO_BATTERY_CRITICAL);
    ++overlay_calls;
    frame_warning = level;
}
photo_result_t photo_show(void) {
    ++show_calls;
    shown_warning = frame_warning;
    assert(durable.phase == DAILY_STARTED);
    assert(durable.image_crc == prepared_crc);
    if (crash_on_show) longjmp(stop_loop, 2);
    return show_result;
}
void photo_release(void) {}
void photo_set_service_hook(void (*hook)(void)) {}

static void reset_fixture(void) {
    daily_defaults(&state);
    state.time_valid = 1;
    daily_calendar_t c = {2026, 9, 20, 1, 0, 0}; /* Beijing 09:00. */
    assert(daily_calendar_to_utc(&c, &epoch));
    state.checkpoint = epoch;
    durable = state;
    busy = storage_failed = clock_fault = manual_requested = recovery_requested = false;
    alarm_ready = true;
    last_error = display_note = "NONE";
    next_attempt_ms = last_refresh_ms = 0;
    current_utc = epoch;
    input_size = 0;
    input_overflow = false;
    fake_us = 1000;
    stop_us = UINT64_MAX;
    show_calls = select_calls = default_calls = saves = save_failure_at = 0;
    adc_raw = 1600;
    adc_after_start = -1;
    overlay_calls = 0;
    frame_warning = shown_warning = PHOTO_BATTERY_NONE;
    selected_after = -999;
    rtc_ok = usb_present = true;
    panel_off = battery_off = false;
    rebooted = crash_on_show = inject_midnight_recover = inject_next = false;
    no_date_images = cross_midnight_prepare = false;
    show_result = select_result = PHOTO_OK;
    prepared_crc = 0x12345678;
    prepared_path[0] = output[0] = 0;
    output_length = 0;
}
static int32_t today(void) { return daily_local_day(epoch, state.offset_minutes); }
static void pending(int32_t day, int32_t index) {
    state.phase = DAILY_STARTED;
    state.pending_day = day;
    state.pending_index = index;
    state.image_crc = prepared_crc;
    state.reason = DAILY_AUTO;
    durable = state;
}
static void issue(const char *request) {
    char text[193];
    strcpy(text, request);
    command(text);
}
static void run_loop(uint64_t duration_us) {
    stop_us = fake_us + duration_us;
    if (!setjmp(stop_loop)) firmware_main();
}
static void test_power_off_after_refresh(void) {
    reset_fixture();
    usb_present = false;
    run_loop(1000000);
    assert(show_calls == 1 && durable.last_day == today() && battery_off);
    reset_fixture();
    run_loop(1000000);
    assert(show_calls == 1 && !battery_off);
}
static void test_queue_and_expiration(void) {
    reset_fixture();
    issue("@PP1 one NEXT");
    assert(manual_requested);
    issue("@PP1 two STATUS");
    assert(strstr(output, "\"state\":\"busy\""));
    issue("@PP1 three NEXT");
    assert(strstr(output, "@PP1 three ERR BUSY"));
    reset_fixture();
    pending(today() - 1, 2);
    issue("@PP1 expired RECOVER");
    assert(!recovery_requested && strstr(output, "ERR PENDING_EXPIRED"));
}
static void test_next_when_daily_due(void) {
    reset_fixture();
    state.shown_day = today();
    state.shown_index = 1;
    durable = state;
    assert(daily_due(&state, epoch));
    refresh(true, false, false);
    assert(selected_after == 1 && state.shown_index == 2);
    assert(state.last_day == today() && state.phase == DAILY_IDLE && show_calls == 1);
    reset_fixture();
    state.shown_day = today();
    state.shown_index = 2;
    durable = state;
    inject_next = true;
    run_loop(1000000);
    assert(selected_after == 2 && state.shown_index == 10 && show_calls == 1);
}
static void test_store_failure_boundaries(void) {
    for (unsigned phase = 1; phase <= 4; ++phase) {
        reset_fixture();
        save_failure_at = phase; /* attempt, PREPARED, STARTED, DONE */
        refresh(false, false, false);
        assert(storage_failed && !strcmp(last_error, "STORAGE_ERROR"));
        assert(show_calls == (phase == 4 ? 1u : 0u));
        if (phase == 4) {
            assert(durable.phase == DAILY_STARTED && durable.last_day != today());
            state = durable;
            save_failure_at = 0;
            storage_failed = false; /* Next boot reloads the last committed record. */
            refresh(false, true, false);
            assert(select_calls == 1 && show_calls == 2 && durable.phase == DAILY_IDLE);
        }
    }
}
static void test_crash_recovery(void) {
    reset_fixture();
    usb_present = false;
    adc_raw = 1427;
    crash_on_show = true;
    if (!setjmp(stop_loop)) refresh(false, false, false);
    assert(durable.phase == DAILY_STARTED && durable.pending_index == 1);
    assert(shown_warning == PHOTO_BATTERY_CRITICAL && durable.image_crc == prepared_crc);
    char original[PHOTO_PATH_MAX];
    strcpy(original, prepared_path);
    state = durable;
    busy = false;
    crash_on_show = false;
    usb_present = true;
    refresh(false, true, false);
    assert(select_calls == 1 && !strcmp(original, prepared_path));
    assert(show_calls == 2 && state.phase == DAILY_IDLE && state.last_day == today());
    assert(overlay_calls == 1 && shown_warning == PHOTO_BATTERY_NONE);
    reset_fixture();
    usb_present = false;
    adc_raw = 1427;
    pending(today(), 10);
    ++prepared_crc;
    refresh(false, true, false);
    assert(!overlay_calls && !show_calls && !strcmp(last_error, "PENDING_IMAGE_CHANGED_USE_NEXT"));
}
static void test_battery_warnings(void) {
    /* Adjacent ADC counts on either side of the provisional thresholds. */
    static const struct { unsigned raw; photo_battery_t warning; } cases[] = {
        {1490, PHOTO_BATTERY_NONE}, {1489, PHOTO_BATTERY_LOW},   /* 3.60 V */
        {1428, PHOTO_BATTERY_LOW},  {1427, PHOTO_BATTERY_CRITICAL}, /* 3.45 V */
        {1366, PHOTO_BATTERY_CRITICAL} /* just above 3.30 V */
    };
    for (size_t i = 0; i < sizeof cases / sizeof cases[0]; ++i) {
        reset_fixture();
        usb_present = false;
        adc_raw = cases[i].raw;
        refresh(false, false, false);
        assert(shown_warning == cases[i].warning);
        assert(overlay_calls == (cases[i].warning != PHOTO_BATTERY_NONE));
        assert(show_calls == 1 && select_calls == 1 && saves == 4);
        assert(durable.last_day == today() && durable.phase == DAILY_IDLE);
        assert(!strcmp(last_error, "NONE"));
    }
    reset_fixture();
    usb_present = false;
    no_date_images = true;
    adc_after_start = 1489; /* Warning uses the supply just before display. */
    refresh(true, false, false);
    assert(default_calls == 1 && show_calls == 1 && shown_warning == PHOTO_BATTERY_LOW);
    assert(overlay_calls == 1 && durable.shown_index == -1);

    reset_fixture();
    usb_present = false;
    adc_raw = 1365;
    run_loop(1000000);
    assert(!alarm_ready && !strcmp(last_error, "LOW_POWER"));
    assert(!select_calls && !default_calls && !overlay_calls && !show_calls && !saves);

    reset_fixture();
    usb_present = false;
    adc_after_start = 1365; /* A late voltage drop must also block panel power. */
    refresh(false, false, false);
    assert(!show_calls && !overlay_calls && !strcmp(last_error, "LOW_POWER"));
    assert(saves == 3 && durable.phase == DAILY_STARTED && durable.image_crc == prepared_crc);
    assert(durable.last_day != today());
    usb_present = true;
    adc_raw = 0;
    refresh(false, true, false);
    assert(select_calls == 1 && show_calls == 1 && !overlay_calls);
    assert(durable.phase == DAILY_IDLE && durable.last_day == today());
}
static void test_default_and_limit(void) {
    reset_fixture();
    select_result = PHOTO_NO_CARD;
    refresh(false, false, false);
    assert(default_calls == 1 && show_calls == 1 && state.shown_index == -1);
    assert(!strcmp(display_note, "SD_NOT_READY_DEFAULT"));
    reset_fixture();
    no_date_images = true;
    refresh(false, false, false);
    assert(default_calls == 1 && show_calls == 1 && state.shown_index == -1);
    assert(!strcmp(display_note, "NO_DATE_IMAGES_DEFAULT"));
    reset_fixture();
    select_result = PHOTO_IO_ERROR;
    refresh(false, false, false);
    assert(default_calls == 0 && show_calls == 0 && !strcmp(last_error, "SD_IO_ERROR"));
    reset_fixture();
    cross_midnight_prepare = true;
    refresh(false, false, false);
    assert(show_calls == 0 && !strcmp(last_error, "DATE_CHANGED"));
    reset_fixture();
    show_result = PHOTO_TIMEOUT;
    for (unsigned i = 0; i < 4; ++i) {
        state = durable; /* Simulate state surviving each reset. */
        refresh(false, state.phase != DAILY_IDLE, false);
    }
    assert(show_calls == 3 && state.attempt_count == 3);
    assert(!strcmp(last_error, "RETRY_LIMIT_USE_NEXT"));
    show_result = PHOTO_OK;
    refresh(false, true, true);
    assert(show_calls == 4 && state.phase == DAILY_IDLE); /* Explicit recovery allowed. */
    reset_fixture();
    show_result = PHOTO_TIMEOUT;
    run_loop(20ULL * 60 * 1000000);
    assert(show_calls == 3 && durable.attempt_count == 3); /* Actual loop also stops. */
}
static void test_recover_expiring_in_queue(void) {
    reset_fixture();
    daily_calendar_t c = {2026, 9, 20, 15, 59, 59}; /* One second before local midnight. */
    assert(daily_calendar_to_utc(&c, &epoch));
    state.checkpoint = epoch;
    pending(today(), 2);
    state.last_day = today();
    durable = state;
    fake_us = 100000;
    inject_midnight_recover = true;
    run_loop(65ULL * 1000000);
    assert(show_calls == 0); /* Expired recovery must never become tomorrow's auto job. */
}
int main(void) {
    test_power_off_after_refresh();
    test_queue_and_expiration();
    test_next_when_daily_due();
    test_crash_recovery();
    test_battery_warnings();
    test_store_failure_boundaries();
    test_default_and_limit();
    test_recover_expiring_in_queue();
    puts("main: queue/expiry, NEXT, transaction faults, CRC, battery warnings/cutoff, default/error and retries passed (simulated)");
}
