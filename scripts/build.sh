#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_dir"
local_toolchain="$project_dir/.tools/arm-gnu-toolchain-13.2.Rel1-darwin-arm64-arm-none-eabi"
if [[ ! -d "$local_toolchain/bin" ]]; then
    local_toolchain="$project_dir/.tools/xpack-arm-none-eabi-gcc-13.2.1-1.1"
fi
if [[ -d "$local_toolchain/bin" ]]; then
    export PATH="$local_toolchain/bin:$PATH"
    export PICO_TOOLCHAIN_PATH="$local_toolchain"
fi
for tool in cmake ninja arm-none-eabi-gcc; do
    command -v "$tool" >/dev/null || { echo "Missing tool: $tool" >&2; exit 1; }
done
if ! printf '#include <stdint.h>\n' | arm-none-eabi-gcc -x c -E - >/dev/null 2>&1; then
    echo "Arm toolchain is missing standard C headers; install a complete toolchain (see docs/DEVELOPMENT.md)." >&2
    exit 1
fi
git submodule update --init third_party/pico-sdk
git -C third_party/pico-sdk submodule update --init lib/tinyusb
cmake --preset pico2-release "$@"
cmake --build --preset pico2-release --parallel
