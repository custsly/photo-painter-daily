#include "DEV_Config.h"
#include "waveshare_PCF85063.h"
#include "photo_service.h"
#include "daily.h"
#include "flash_store.h"
#include "sd_card.h"
#include <ctype.h>
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* One core owns RTC, storage and display. Interrupts never mutate this state. */
static daily_state_t state;
static state_store_t store;
static bool busy, storage_failed, clock_fault, alarm_ready;
static bool manual_requested, recovery_requested;
static uint64_t current_utc, next_attempt_ms, last_refresh_ms;
static const char *last_error = "NONE";
static const char *display_note = "NONE";
static char input[193];
static unsigned input_size;
static bool input_overflow;
static bool usb_power(void) { return gpio_get(VBUS); }
static uint64_t monotonic_ms(void) { return time_us_64() / 1000; }

/* Provisional ADC thresholds before panel power-up. Calibrate under load. */
#define BATTERY_LOW_V      3.60f
#define BATTERY_CRITICAL_V 3.45f
#define BATTERY_STOP_V     3.30f

static float voltage(void) {
    unsigned sum = 0;
    for (int i=0;i<8;++i) sum += adc_read();
    return sum * (3.3f * 3.0f / (4096.0f * 8.0f));
}
static bool power_safe(photo_battery_t *warning) {
    if (warning) *warning=PHOTO_BATTERY_NONE;
    if (usb_power()) return true;
    float v=voltage();
    if (v<BATTERY_STOP_V) return false;
    if (warning && v<BATTERY_LOW_V)
        *warning=v<BATTERY_CRITICAL_V ? PHOTO_BATTERY_CRITICAL : PHOTO_BATTERY_LOW;
    return true;
}
static bool save_state(daily_state_t *next) {
    if (!power_safe(NULL)) { last_error="LOW_POWER"; return false; }
    if (storage_failed || !state_store_save(&store,next)) {
        storage_failed=true; last_error="STORAGE_ERROR"; return false;
    }
    state=*next;
    return true;
}
static bool read_clock(uint64_t *utc, rtc_snapshot_t *snapshot) {
    rtc_snapshot_t snap;
    if (!snapshot) snapshot=&snap;
    if (!rtc_read_snapshot(snapshot) || !snapshot->valid) return false;
    daily_calendar_t c={snapshot->time.year,snapshot->time.month,snapshot->time.day,
        snapshot->time.hour,snapshot->time.minute,snapshot->time.second};
    return daily_calendar_to_utc(&c,utc);
}
static bool clock_valid(void) {
    rtc_snapshot_t snap;
    if (!read_clock(&current_utc,&snap) || snap.ram!=RTC_TIME_MARKER ||
        !state.time_valid || state.time_pending || current_utc+2 < state.checkpoint) {
        clock_fault=true;
        return false;
    }
    /* Once lost, clock trust returns only after an explicit successful sync. */
    return !clock_fault;
}
static bool arm_alarm(void) {
    int minutes=(state.hour*60+state.minute-state.offset_minutes+1440)%1440;
    alarm_ready=rtc_set_daily_alarm(minutes/60,minutes%60,
        state.enabled && state.time_valid && !state.time_pending && !clock_fault && !storage_failed);
    if (!alarm_ready) last_error="RTC_ALARM_ERROR";
    return alarm_ready;
}
static void reply_error(const char *id,const char *error) {
    printf("@PP1 %s ERR %s\n",id,error);
}
static void reply_ok(const char *id) { printf("@PP1 %s OK {}\n",id); }
static void status_reply(const char *id) {
    bool valid=clock_valid();
    const char *runtime=(busy || manual_requested || recovery_requested) ? "busy" : (!valid ? "time_invalid" :
        (strcmp(last_error,"NONE") ? "error" : "idle"));
    printf("@PP1 %s OK {\"product\":\"PhotoPainter-B-Daily\",\"version\":1,"
        "\"utc\":%" PRIu64 ",\"valid\":%s,\"enabled\":%s,\"hour\":%u,\"minute\":%u,"
        "\"offset\":%d,\"next_due\":%" PRIu64 ",\"state\":\"%s\",\"last_day\":%" PRId32 ","
        "\"pending\":%u,\"pending_day\":%" PRId32 ",\"pending_index\":%" PRId32 ","
        "\"shown_day\":%" PRId32 ",\"shown_index\":%" PRId32 ",\"last_error\":\"%s\","
        "\"note\":\"%s\",\"config_seq\":%" PRIu32 ",\"attempts\":%" PRIu32 ",\"usb\":%s,\"alarm_ready\":%s,"
        "\"diagnostic_build\":\"sd-poll-byte-2\",\"uptime_ms\":%" PRIu64 ",\"watchdog_reboot\":%s}\n",
        id,current_utc,valid?"true":"false",state.enabled?"true":"false",state.hour,state.minute,
        state.offset_minutes,valid?daily_next_due(&state,current_utc):0,runtime,state.last_day,
        state.phase,state.pending_day,state.pending_index,state.shown_day,state.shown_index,
        last_error,display_note,state.config_seq,state.attempt_count,usb_power()?"true":"false",alarm_ready?"true":"false",
        monotonic_ms(),watchdog_caused_reboot()?"true":"false");
}
static bool integer(const char *text,int64_t minimum,int64_t maximum,int64_t *value) {
    if (!text || !*text) return false;
    char *end; errno=0;
    *value=strtoll(text,&end,10);
    return !errno && !*end && *value>=minimum && *value<=maximum;
}
static bool identifier(const char *id) {
    if (!id || !*id || strlen(id)>16) return false;
    for (const char *p=id;*p;++p) if (!isalnum((unsigned char)*p)) return false;
    return true;
}
static void request_stamp(daily_state_t *next,const char *id,uint32_t crc) {
    memset(next->request_id,0,sizeof next->request_id);
    memcpy(next->request_id,id,strlen(id)); next->request_crc=crc;
}
static bool set_time(uint64_t utc,bool rebase,const char *id,uint32_t request_crc) {
    daily_calendar_t calendar;
    if (!daily_utc_to_calendar(utc,&calendar)) { last_error="INVALID_TIME"; return false; }
    int32_t day=daily_local_day(utc,state.offset_minutes);
    if (!rebase && (day<state.last_day || (state.time_valid &&
        day<daily_local_day(state.checkpoint,state.offset_minutes)))) {
        last_error="TIME_BACKWARD_USE_REBASE"; return false;
    }
    daily_state_t next=state;
    next.time_pending=1; next.time_valid=0;
    if (!save_state(&next)) return false;
    clock_fault=true;
    rtc_datetime_t target={(uint16_t)calendar.year,(uint8_t)calendar.month,(uint8_t)calendar.day,
        (uint8_t)calendar.hour,(uint8_t)calendar.minute,(uint8_t)calendar.second};
    if (!rtc_set_marker(0) || !rtc_set_utc(&target)) { last_error="RTC_WRITE_ERROR"; return false; }
    /* Explicit calibration may wait briefly; normal startup never stops the clock. */
    uint64_t start=monotonic_ms(), observed=0;
    while (monotonic_ms()-start<2000) {
        sleep_ms(20); watchdog_update();
        if (read_clock(&observed,NULL) && observed>utc && observed<=utc+3) break;
    }
    if (observed<=utc || observed>utc+3 || !rtc_set_marker(RTC_TIME_MARKER)) {
        last_error="RTC_NOT_TICKING"; return false;
    }
    next=state; next.time_valid=1; next.time_pending=0; next.checkpoint=observed;
    if (rebase) {
        next.last_day=DAILY_NO_DAY; next.phase=DAILY_IDLE; next.pending_day=DAILY_NO_DAY;
        next.attempt_count=0; next.attempt_day=DAILY_NO_DAY;
    }
    request_stamp(&next,id,request_crc);
    if (!save_state(&next)) return false;
    current_utc=observed; clock_fault=false;
    if (!arm_alarm()) return false;
    last_error="NONE"; next_attempt_ms=0;
    return true;
}
static void command(char *line) {
    /* Compute before tokenisation so request IDs cannot be reused with new data. */
    uint32_t request_crc=daily_crc32(line,strlen(line));
    char *context=NULL;
    char *prefix=strtok_r(line," ",&context), *id=strtok_r(NULL," ",&context);
    char *verb=strtok_r(NULL," ",&context);
    char *a=strtok_r(NULL," ",&context), *b=strtok_r(NULL," ",&context);
    char *c=strtok_r(NULL," ",&context), *extra=strtok_r(NULL," ",&context);
    if (!prefix || strcmp(prefix,"@PP1") || !identifier(id) || !verb) return;
    if ((!strcmp(verb,"HELLO") || !strcmp(verb,"STATUS") || !strcmp(verb,"GET_CONFIG")) && !a) {
        status_reply(id); return;
    }
    if (busy || manual_requested || recovery_requested) { reply_error(id,"BUSY"); return; }
    if (storage_failed) { reply_error(id,"STORAGE_ERROR"); return; }
    if (state.request_id[0] && !strcmp(id,state.request_id)) {
        if (request_crc!=state.request_crc) reply_error(id,"REQUEST_ID_REUSED");
        else if (state.time_pending) reply_error(id,"TIME_UPDATE_INCOMPLETE");
        else if (!arm_alarm()) reply_error(id,last_error);
        else status_reply(id);
        return;
    }
    if ((!strcmp(verb,"SET_TIME") || !strcmp(verb,"REBASE")) && a && !b) {
        int64_t epoch;
        if (!integer(a,DAILY_MIN_UTC,DAILY_MAX_UTC-1,&epoch)) { reply_error(id,"INVALID_TIME"); return; }
        busy=true;
        bool ok=set_time((uint64_t)epoch,!strcmp(verb,"REBASE"),id,request_crc);
        busy=false;
        if (ok) status_reply(id); else reply_error(id,last_error);
    } else if (!strcmp(verb,"SET_SCHEDULE") && a && b && c && !extra) {
        int64_t offset,enabled;
        if (strlen(a)!=5 || a[2]!=':' || !isdigit((unsigned char)a[0]) || !isdigit((unsigned char)a[1]) ||
            !isdigit((unsigned char)a[3]) || !isdigit((unsigned char)a[4]) ||
            !integer(b,-720,840,&offset) || !integer(c,0,1,&enabled)) { reply_error(id,"INVALID_CONFIG"); return; }
        int hour=(a[0]-'0')*10+a[1]-'0', minute=(a[3]-'0')*10+a[4]-'0';
        if (hour>23 || minute>59) { reply_error(id,"INVALID_CONFIG"); return; }
        daily_state_t next=state;
        next.hour=hour; next.minute=minute; next.offset_minutes=(int16_t)offset; next.enabled=(uint8_t)enabled;
        ++next.config_seq; request_stamp(&next,id,request_crc);
        if (!save_state(&next) || !arm_alarm()) reply_error(id,last_error);
        else { last_error="NONE"; next_attempt_ms=0; status_reply(id); }
    } else if (!strcmp(verb,"NEXT") && !a) {
        manual_requested=true; last_error="NONE"; reply_ok(id);
    } else if (!strcmp(verb,"RECOVER") && !a) {
        if (!state.phase) reply_error(id,"NO_PENDING_REFRESH");
        else if (!clock_valid()) reply_error(id,"TIME_INVALID");
        else if (state.pending_day!=daily_local_day(current_utc,state.offset_minutes)) reply_error(id,"PENDING_EXPIRED");
        else { recovery_requested=true; last_error="NONE"; reply_ok(id); }
    } else reply_error(id,"INVALID_COMMAND");
}
static void service_usb(void) {
    /* Bounded work prevents serial flooding from starving RTC/display deadlines. */
    for (int count=0;count<256;++count) {
        int ch=getchar_timeout_us(0);
        if (ch==PICO_ERROR_TIMEOUT) break;
        if (ch=='\r') continue;
        if (ch=='\n') {
            if (!input_overflow) { input[input_size]='\0'; command(input); }
            else printf("@PP1 0 ERR LINE_TOO_LONG\n");
            input_size=0; input_overflow=false;
        } else if (ch<32 || ch>126 || input_size>=sizeof input-1) input_overflow=true;
        else if (!input_overflow) input[input_size++]=(char)ch;
    }
    watchdog_update();
}
static const char *photo_error(photo_result_t result) {
    static const char *names[]={"NONE","SD_NOT_READY","IMAGE_MISSING","INVALID_IMAGE","SD_IO_ERROR","DISPLAY_TIMEOUT","NO_MEMORY"};
    return (unsigned)result<sizeof names/sizeof *names ? names[result] : "PHOTO_ERROR";
}
static void refresh(bool manual,bool recover,bool explicit_recovery) {
    busy=true; gpio_put(BAT_OFF,1);
    bool valid=clock_valid();
    int32_t day=valid ? daily_local_day(current_utc,state.offset_minutes) : DAILY_NO_DAY;
    int32_t index=-1;
    char path[PHOTO_PATH_MAX]={0};
    uint32_t crc=0;
    photo_result_t result=PHOTO_OK;
    if (!power_safe(NULL)) { last_error="LOW_POWER"; goto done; }
    if (!valid && !manual) { last_error="TIME_INVALID"; goto done; }
    /* Reserve an autonomous attempt before SD access, which itself could hang.
     * Three per date survives watchdog reboots; explicit NEXT/RECOVER may retry. */
    if (!manual && !explicit_recovery) {
        daily_state_t attempt=state;
        if (attempt.attempt_day!=day) { attempt.attempt_day=day; attempt.attempt_count=0; }
        if (attempt.attempt_count>=3) { last_error="RETRY_LIMIT_USE_NEXT"; goto done; }
        ++attempt.attempt_count;
        if (!save_state(&attempt)) goto done;
    }
    bool same_pending=recover && state.phase && state.pending_day==day;
    if (same_pending) {
        index=state.pending_index;
        if (index>=0 && !daily_path(day,index,path,sizeof path)) { last_error="INVALID_DATE"; goto done; }
        display_note="RECOVER_SAME_IMAGE";
    } else if (valid) {
        daily_calendar_t calendar;
        if (!daily_utc_to_calendar((uint64_t)day*86400,&calendar)) { last_error="INVALID_DATE"; goto done; }
        result=photo_select(calendar.year,calendar.month,calendar.day,
            manual && state.shown_day==day ? state.shown_index : -1,path,&index);
        if (result!=PHOTO_OK && result!=PHOTO_NO_CARD) { last_error=photo_error(result); goto done; }
        display_note=result==PHOTO_NO_CARD ? "SD_NOT_READY_DEFAULT" : (index<0 ? "NO_DATE_IMAGES_DEFAULT" : "DATE_IMAGE");
    } else display_note="TIME_INVALID_DEFAULT";
    result=index<0 ? photo_prepare_default(&crc) : photo_prepare(path,0,&crc);
    if (result!=PHOTO_OK) { last_error=photo_error(result); goto done; }
    if (same_pending && state.image_crc!=crc) { last_error="PENDING_IMAGE_CHANGED_USE_NEXT"; goto done; }
    /* Preparing a frame can straddle midnight. Never start yesterday's frame. */
    if (valid && (!clock_valid() || daily_local_day(current_utc,state.offset_minutes)!=day)) {
        last_error="DATE_CHANGED"; goto done;
    }
    daily_state_t next=state;
    next.phase=DAILY_PREPARED; next.pending_day=day; next.pending_index=index; next.image_crc=crc;
    next.reason=same_pending ? state.reason :
        (valid && daily_due(&state,current_utc) ? DAILY_AUTO : (manual ? DAILY_MANUAL : DAILY_AUTO));
    if (valid) next.checkpoint=current_utc;
    if (!save_state(&next)) goto done;
    next.phase=DAILY_STARTED;
    if (!save_state(&next)) goto done;
    /* Sample again after the SD read and journal writes. Recovery checks the
     * original image CRC and chooses a fresh warning for the current supply. */
    photo_battery_t warning;
    if (!power_safe(&warning)) { last_error="LOW_POWER"; goto done; }
    if (warning!=PHOTO_BATTERY_NONE) photo_overlay_battery(warning);
    result=photo_show();
    last_refresh_ms=monotonic_ms();
    if (result!=PHOTO_OK) { last_error=photo_error(result); goto done; }
    next=state; next.phase=DAILY_IDLE;
    next.shown_day=day; next.shown_index=index;
    if (state.reason==DAILY_AUTO) next.last_day=day;
    if (clock_valid()) next.checkpoint=current_utc;
    if (!save_state(&next)) goto done;
    last_error="NONE";
 done:
    photo_release();
    busy=false;
    /* Hardware retry alarms are deliberately not added: USB retries at most once
     * per five minutes; battery retries on the next wake or tomorrow's alarm. */
    next_attempt_ms=monotonic_ms()+300000;
}
int main(void) {
    if (DEV_Module_Init()!=0) return 1;
    watchdog_enable(8000,true);
    bool was_usb=usb_power();
    rtc_snapshot_t boot={0};
    bool boot_read=rtc_read_snapshot(&boot);
    bool boot_key=!gpio_get(BAT_STATE);
    storage_failed=!state_store_load(&store,flash_store_io(),&state);
    if (storage_failed) last_error="STORAGE_ERROR";
    bool valid=clock_valid();
    /* Snapshot is captured before any operation that acknowledges AF. */
    if (!rtc_ack_alarm()) last_error="RTC_ACK_ERROR";
    if (!arm_alarm()) alarm_ready=false;
    if (!sd_init_driver()) last_error="SD_INIT_ERROR";
    photo_set_service_hook(service_usb);
    manual_requested=boot_key || (!was_usb && !watchdog_caused_reboot() &&
        !(boot_read && (boot.control2&RTC_ALARM_FLAG)) && !state.phase);
    if (!valid && !was_usb && !watchdog_caused_reboot()) manual_requested=true;
    bool raw_key=!gpio_get(BAT_STATE), stable_key=raw_key;
    uint64_t key_change=monotonic_ms(), poll=0;
    for (;;) {
        service_usb();
        uint64_t now=monotonic_ms();
        bool key=!gpio_get(BAT_STATE);
        if (key!=raw_key) { raw_key=key; key_change=now; }
        if (raw_key!=stable_key && now-key_change>=40) {
            stable_key=raw_key;
            if (stable_key) manual_requested=true;
        }
        bool usb=usb_power();
        if (usb && !was_usb) { gpio_put(BAT_OFF,1); next_attempt_ms=0; arm_alarm(); }
        was_usb=usb;
        if (now-poll>=500 || manual_requested || recovery_requested) {
            poll=now; valid=clock_valid();
            rtc_snapshot_t snap;
            if (rtc_read_snapshot(&snap) && (snap.control2&RTC_ALARM_FLAG)) {
                gpio_put(BAT_OFF,1);
                if (!rtc_ack_alarm()) { last_error="RTC_ACK_ERROR"; alarm_ready=false; }
            }
            if (valid && state.phase && state.pending_day!=daily_local_day(current_utc,state.offset_minutes)) {
                if (recovery_requested) { recovery_requested=false; last_error="PENDING_EXPIRED"; }
                daily_state_t next=state; next.phase=DAILY_IDLE; next.pending_day=DAILY_NO_DAY;
                if (save_state(&next)) display_note="EXPIRED_PENDING";
            }
            bool pending=valid && state.phase && state.pending_day==daily_local_day(current_utc,state.offset_minutes);
            bool auto_due=valid && daily_due(&state,current_utc);
            bool retry=pending && (state.reason==DAILY_MANUAL || state.enabled);
            bool attempts_left=state.attempt_day!=daily_local_day(current_utc,state.offset_minutes) || state.attempt_count<3;
            if ((auto_due || retry) && !attempts_left && !manual_requested && !recovery_requested)
                last_error="RETRY_LIMIT_USE_NEXT";
            bool ready=(!last_refresh_ms || now-last_refresh_ms>=1000);
            if (!storage_failed && ready && (manual_requested || recovery_requested ||
                ((auto_due || retry) && attempts_left && now>=next_attempt_ms))) {
                bool manual=manual_requested;
                bool recover=!manual_requested && pending;
                bool explicit_recovery=recovery_requested;
                manual_requested=false; recovery_requested=false;
                refresh(manual,recover,explicit_recovery);
            }
            if (!usb && !power_safe(NULL)) {
                rtc_set_daily_alarm(0,0,false); alarm_ready=false; last_error="LOW_POWER";
            }
            /* USB stays available, including when no battery or no valid clock. */
            if (!usb && !manual_requested && !recovery_requested) {
                gpio_put(EPD_POWER_EN,0);
                gpio_put(BAT_OFF,0);
            }
        }
        sleep_ms(5);
    }
}
