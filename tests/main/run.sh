#!/bin/sh
set -eu
test_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo_dir=$(CDPATH= cd -- "$test_dir/../.." && pwd)
build_dir=$(mktemp -d "${TMPDIR:-/tmp}/photopainter-main.XXXXXX")
trap 'rm -rf "$build_dir"' EXIT HUP INT TERM
flags='-std=c11 -D_POSIX_C_SOURCE=200809L -Wall -Wextra -Werror -Wno-unused-parameter -g'
if [ "${SANITIZE:-1}" != 0 ]; then
    flags="$flags -fsanitize=address,undefined -fno-omit-frame-pointer"
fi
"${CC:-cc}" $flags -I"$test_dir/stubs" -I"$repo_dir/app" \
    -I"$repo_dir/examples" -I"$repo_dir/lib/RTC" \
    "$test_dir/main_test.c" "$repo_dir/app/daily.c" -o "$build_dir/main-test"
"$build_dir/main-test"
