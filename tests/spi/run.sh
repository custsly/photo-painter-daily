#!/bin/sh
set -eu
test_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo_dir=$(CDPATH= cd -- "$test_dir/../.." && pwd)
build_dir=$(mktemp -d "${TMPDIR:-/tmp}/photopainter-spi.XXXXXX")
trap 'rm -rf "$build_dir"' EXIT HUP INT TERM
# Compile the real transport implementation, substituting only SDK includes.
# Bus initialization/locking below spi_lock is outside this transport fixture.
sed '/^#include /d; /^void spi_lock(/,$d' \
    "$repo_dir/lib/FatFs_SPI/sd_driver/spi.c" > "$build_dir/spi-under-test.h"
flags='-std=c11 -Wall -Wextra -Werror -Wno-unused-variable -g'
if [ "${SANITIZE:-1}" != 0 ]; then
    flags="$flags -fsanitize=address,undefined -fno-omit-frame-pointer"
fi
"${CC:-cc}" $flags -I"$build_dir" "$test_dir/spi_test.c" -o "$build_dir/spi-test"
"$build_dir/spi-test"
