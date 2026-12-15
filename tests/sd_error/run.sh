#!/bin/sh
set -eu
test_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo_dir=$(CDPATH= cd -- "$test_dir/../.." && pwd)
build_dir=$(mktemp -d "${TMPDIR:-/tmp}/photopainter-sd-error.XXXXXX")
trap 'rm -rf "$build_dir"' EXIT HUP INT TERM
mkdir -p "$build_dir/hardware" "$build_dir/pico"
cp "$repo_dir/lib/FatFs_SPI/sd_driver/"sd_card.[ch] "$repo_dir/lib/FatFs_SPI/sd_driver/"sd_spi.[ch] "$build_dir/"
cp "$repo_dir/lib/FatFs_SPI/sd_driver/"crc.[ch] "$build_dir/"
cp "$test_dir/stubs/"*.h "$build_dir/"
for header in hardware/gpio.h pico/mutex.h ff.h spi.h diskio.h my_debug.h; do
    cp "$test_dir/stubs/platform.h" "$build_dir/$header"
done
# Match the Arm toolchain's unsigned plain char (the upstream CRC table relies on it).
flags='-std=c11 -funsigned-char -Wall -Wextra -Wno-unused-variable -Wno-unused-but-set-variable -Wno-implicit-fallthrough -Wno-format -g'
if [ "${SANITIZE:-1}" != 0 ]; then
    flags="$flags -fsanitize=address,undefined -fno-omit-frame-pointer"
fi
for crc in 0 1; do
    ${CC:-cc} $flags -DSD_CRC_ENABLED=$crc -I"$build_dir" "$test_dir/error_test.c" "$build_dir/crc.c" -o "$build_dir/error-test"
    "$build_dir/error-test"
done
