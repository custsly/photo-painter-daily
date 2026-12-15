#!/bin/sh
# Host-only simulated tests. No SDK, hardware, SD card or dependencies required.
set -eu
media_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo_dir=$(CDPATH= cd -- "$media_dir/../.." && pwd)
build_dir=$(mktemp -d "${TMPDIR:-/tmp}/photopainter-media.XXXXXX")
trap 'rm -rf "$build_dir"' EXIT HUP INT TERM
cp "$media_dir"/stubs/*.h "$build_dir/"
# Copies select the simulator headers for quoted includes in production sources.
# The sources under test are always the current repository files, never snapshots.
cp "$repo_dir/lib/GUI/GUI_BMPfile.c" "$build_dir/decoder.c"
cp "$repo_dir/lib/e-Paper/EPD_7in3e.c" "$build_dir/epd.c"
compiler=${CC:-cc}
# Disable sanitizers only on toolchains that do not support them: SANITIZE=0.
flags='-std=c11 -Wall -Wextra -Werror -Wno-unused-parameter -g'
if [ "${SANITIZE:-1}" != 0 ]; then
    flags="$flags -fsanitize=address,undefined -fno-omit-frame-pointer"
fi
# Check packed pixels using the real rotation and nibble writes. Only the
# vendor Paint_DrawPoint has signed/unsigned comparisons in its loops.
"$compiler" $flags -Wno-sign-compare -I"$build_dir" -c "$repo_dir/lib/GUI/GUI_Paint.c" -o "$build_dir/paint.o"
for suite in decoder selection epd; do
    case "$suite" in
        selection) set -- -I"$repo_dir/lib/GUI" -I"$repo_dir/examples" \
            "$repo_dir/examples/photo_service.c" "$repo_dir/examples/ImageData.c" \
            "$repo_dir/lib/GUI/GUI_BMPfile.c" "$build_dir/paint.o" ;;
        *) set -- "$build_dir/$suite.c" ;;
    esac
    # Word splitting is intentional for this fixed compiler flag list.
    "$compiler" $flags "$@" -I"$build_dir" \
        "$media_dir/${suite}_test.c" -o "$build_dir/$suite-test"
    "$build_dir/$suite-test"
done
