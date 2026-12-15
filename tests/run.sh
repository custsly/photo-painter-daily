#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
bin_dir="$(mktemp -d)"
trap 'rm -rf "$bin_dir"' EXIT
"${CC:-cc}" -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined -g \
  -I"$root/app" "$root/app/daily.c" "$root/app/state_store.c" \
  "$root/tests/test_daily.c" -o "$bin_dir/test_daily"
"$bin_dir/test_daily"
