#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/photopainter-rtc.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
"${CC:-clang}" -std=c11 -Wall -Wextra -Werror -pedantic \
    -I"$root/tests/rtc" -I"$root/lib/RTC" \
    "$root/lib/RTC/waveshare_PCF85063.c" "$root/tests/rtc/test_rtc.c" \
    -o "$work/test_rtc"
"$work/test_rtc"
