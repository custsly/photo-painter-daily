# PhotoPainter (B) 开发指南

当前工作区包含每日固定时刻版本：默认北京时间 08:00，按 `pic/YYYYMMDD-N.bmp` 选择当日图片，NEXT 在当日编号间循环，无图使用内置默认图。校时、配置和回退步骤见 [每日固件使用说明](DAILY-REFRESH.md)，测试与实机验收见 [验证说明](DAILY-VALIDATION.md)。下文“来源记录”和“初始化基线代码入口”描述的是初始化基线，不代表新版固件已完成实机验证。

## 源码与硬件

本项目基于 [Waveshare 官方 PhotoPainter_B 仓库](https://github.com/waveshareteam/PhotoPainter_B)，上游基线为 [`fc2b261`](https://github.com/waveshareteam/PhotoPainter_B/tree/fc2b261e985934bf67d99aa26358e463deb0aa65)（2025-05-22）。各组件的来源和许可见[第三方说明](../THIRD_PARTY_NOTICES.md)。

对应 [PhotoPainter (B) 官方说明](https://www.waveshare.com/wiki/PhotoPainter_(B))：7.3 英寸、800×480、黑白红黄蓝绿六色墨水屏。当前源码默认使用 Pico 2 / RP2350，二次开发应以这一型号为基准。首次刷机前核对实际硬件型号。

## 构建固件

依赖：CMake、Ninja、带 newlib 的 Arm GNU Toolchain，以及 Pico SDK。SDK 以 Git submodule 固定在 **2.0.0**；仅初始化本项目 USB 串口所需的 TinyUSB 子模块。建议使用上游配置对应的 **Arm GNU Toolchain 13.2.Rel1**。

macOS Apple Silicon：

```bash
brew install cmake ninja
mkdir -p .tools
curl -fL --retry 2 'https://developer.arm.com/-/media/Files/downloads/gnu/13.2.Rel1/binrel/arm-gnu-toolchain-13.2.Rel1-darwin-arm64-arm-none-eabi.tar.xz' -o .tools/arm-toolchain.tar.xz
tar -xJf .tools/arm-toolchain.tar.xz -C .tools
./scripts/build.sh
```

脚本优先使用上述项目内工具链；其他平台请将完整的 `arm-none-eabi-gcc` 工具链加入 PATH，并按需设置 `PICO_TOOLCHAIN_PATH`。CMake 预设固定 `pico2`、Release 和项目内 SDK 路径；`CMAKE_POLICY_VERSION_MINIMUM=3.5` 用于兼容旧 SDK 中的 CMake 项目与 CMake 4。

Arm 下载站较慢时，可使用 [xPack GNU Arm Embedded GCC 13.2.1-1.1](https://github.com/xpack-dev-tools/arm-none-eabi-gcc-xpack/releases/tag/v13.2.1-1.1) 的 macOS ARM64 完整工具链。这是第三方构建发行版，版本接近上游配置；脚本同样识别其项目内目录：

```bash
curl -fL --retry 2 'https://github.com/xpack-dev-tools/arm-none-eabi-gcc-xpack/releases/download/v13.2.1-1.1/xpack-arm-none-eabi-gcc-13.2.1-1.1-darwin-arm64.tar.gz' -o .tools/xpack-arm.tar.gz
tar -xzf .tools/xpack-arm.tar.gz -C .tools
./scripts/build.sh --fresh
```

Homebrew 的 `arm-none-eabi-gcc` 16.2.0 在本机缺少 newlib 头文件，报 `stdint.h: No such file or directory`，不能单独用于本项目；构建脚本会提前检查这一条件。

首次构建会联网获取 SDK/TinyUSB 和 SDK 固定版本的 picotool（2.0.0），后者用于生成 UF2。成功后生成：

- `build/epd.uf2`：设备烧录文件。
- `build/epd.elf`、`build/epd.bin`：调试及其他烧录格式。
- `build/compile_commands.json`：编辑器代码索引。

构建目录、工具链和 Python 虚拟环境均不进入版本控制。更换编译器后应清理 CMake 缓存，例如使用 `./scripts/build.sh --fresh`。

## 提交与分发前检查

- 用临时照片复现问题。照片、预览、筛选清单、进度和日历配置请放在仓库外或 `outputs/`。自定义文件名可能不在忽略规则中，已跟踪的文件也不会因加入 `.gitignore` 而消失。
- 用 `git diff --cached --stat` 和 `git diff --cached` 检查待提交内容。分享截图和日志前遮去本机路径、原图名称及局域网选片链接。用 `git var GIT_AUTHOR_IDENT` 和 `git var GIT_COMMITTER_IDENT` 在本机核对将写入提交的身份。
- 分发源码时保留[第三方声明](../THIRD_PARTY_NOTICES.md)、许可文件和字体授权。若转移到新仓库，同时保留 `.gitmodules` 和 `third_party/pico-sdk` 的 Git 子模块记录。用 `git ls-files --stage third_party/pico-sdk` 检查模式为 `160000` 且提交与下方来源记录一致。
- 公开已有仓库前，另查所有远端分支、标签、历史版本和托管平台上的讨论、附件及构建日志。删除工作区中的文件不会移除历史记录。

## 图片转换

照片日历工具见 [日历使用指南](CALENDAR.md)，支持日期范围、每日多图、彩蛋、本地预览和批次校验。设备对接见 [图片接口契约](CALENDAR_IMAGE_CONTRACT.md)。该工具独立于以下单图转换器，不修改 MCU 固件。

`tools/image-converter/convert.py` 用 Pillow 重新实现了 Waveshare 单图工具的命令行接口。依赖通过 `uv.lock` 固定，安装在项目 `.venv`，不安装到全局 Python。

```bash
uv sync --locked
uv run python tools/image-converter/convert.py /path/to/photo.jpg
uv run python tools/image-converter/convert.py /path/to/photo.jpg --dir portrait
```

默认按原图宽高选择方向，正方形按竖屏处理。默认的 `--mode scale` 居中裁切，`--mode cut` 完整显示并补白。默认使用六色 Floyd–Steinberg 抖动（`--dither 3`），可用 `--dither 0` 关闭。结果是 800×480 或 480×800 的 24 位 RGB BMP。输出位于原图旁，名称为 `photo_scale_output.bmp` 或 `photo_cut_output.bmp`。已有同名输出会被覆盖，指向原图的硬链接及符号链接会被拒绝。

TF 卡使用 FAT32，将转换后的 BMP 按 `YYYYMMDD-N.bmp` 重命名后放进卡根目录的 `pic` 文件夹。避免放入子目录、普通照片或 macOS 生成的 `._*` 等隐藏文件。当前每日版只读卡，不使用或重建播放列表和索引文件。

## 烧录与验收

连接 USB，按住 RUN，再按住 BOOT，松开 RUN，最后松开 BOOT；出现设备 USB 磁盘后，将 `build/epd.uf2` 拖入。该操作替换设备固件。项目初始化仅生成固件，不自动操作设备。

硬件验收应覆盖正确 BMP 显示、NEXT 换图、横竖图片、断电恢复、AUTO-NEXT 定时和 USB/电池两种供电路径。编译成功不代表上述硬件行为已验证。

## 初始化基线代码入口

下表中的文件名均以[上游基线](https://github.com/waveshareteam/PhotoPainter_B/tree/fc2b261e985934bf67d99aa26358e463deb0aa65)为准。每日版已移除旧播放列表模块，当前读图入口位于 [photo_service.c](../examples/photo_service.c)。无图时由 [ImageData.c](../examples/ImageData.c) 直接在 800×480 的六色帧缓冲区中绘制山水日出图。

| 文件 | 职责 |
| --- | --- |
| `main.c` | 硬件启动、低电量保护、播放模式、定时间隔、USB/电池分支 |
| `examples/run_File.c` | SD 卡扫描、文件排序、播放列表与索引 |
| `examples/EPD_7in3e_test.c` | BMP 显示流程、叠字、刷新后推进索引 |
| `lib/GUI/GUI_BMPfile.c` | BMP 解码及六色像素映射 |
| `lib/e-Paper/EPD_7in3e.c` | 墨水屏驱动 |
| `lib/RTC/waveshare_PCF85063.c` | RTC 时间与闹钟设置 |
| `lib/Config/DEV_Config.h` | GPIO 和外设定义 |

主流程为硬件初始化 → RTC/电量检查 → SD 挂载与选图 → BMP 解码和屏幕刷新 → 索引更新与休眠/关电。

原始上游行为如下；每日版本已经替换这些定时与换图入口：

- `Mode=0`：自动扫描并排序，`alarmTime.hours += 12`：默认定时 12 小时。
- `enChargingRtc=0`：USB 供电循环中的 RTC 刷新被关闭，USB 启动也不会立即走电池分支的首次刷新；按键仍可刷新。
- RTC 每次按固定基准时间重新设定，当前用于相对定时，不是准确日历时钟。
- BMP 解码只识别六种精确 RGB 值；位深错误只打印日志，失败路径和索引推进尚需加强。不要直接放入未量化的普通 BMP。

## 来源记录

2026-09-20 本机基线验证：macOS ARM64、CMake 4.4.3、Ninja 1.13.2、xPack GCC 13.2.1、Pico SDK 2.0.0。552 个构建步骤成功完成；picotool 读取 UF2 确认为 `RP2350 / ARM Secure / pico2 / Release`。`build/epd.uf2` SHA256 为 `088b83b0400ca385fd1d19675d8bae3706241fa19020f31e77d3399ac53bbe74`。尚未进行实机刷写或硬件验证。

图片转换的横、竖图冒烟检查通过，输出尺寸、24 位 BMP 头和六色像素集合均符合要求。构建仍存在上游 `custom_qsort` 数组范围、FatFs `get_fattime` 声明和 `gen_numname` 范围警告，原始日志位于本地 `build/build.log`；本次未修复或屏蔽这些警告。

本机 xPack 压缩包已与发行方提供的 SHA256 比对：`d4ce0de062420daab140161086ba017642365977e148d20f55a8807b1eacd703`。

- 固件：上述官方 Git 仓库，Git 历史可追溯。
- SDK：`https://github.com/raspberrypi/pico-sdk.git`，tag `2.0.0`，提交 `efe2103f`（完整值见 submodule）。
- 图片转换器：[官方源码压缩包](https://files.waveshare.com/wiki/common/ConverTo6c_bmp-7.3.zip)。
- 压缩包 SHA256：`82b34215d6d5c9759b82dedc329b78d7e79d73fee1d177bb3287674ce98613d7`。
- 原始 `convert.py` SHA256：`54830b31a3039f1dded07be6698e0b5da21ecf90f0f1cf575ddc7516a2791e85`。

以上校验值仅供追溯原始版本。官方转换脚本包未附独立许可证，本版不附带原脚本。保留上游声明，各依赖遵循各自授权。
