# PhotoPainter (B) 开发指引

本仓库包含 Pico 2 / RP2350 每日换图固件、电脑端照片工具和 USB 串口工具。电脑把照片与日期渲染成六色 BMP，经 FAT32 卡交给设备。设备根据 RTC 选图、刷新墨水屏并记录进度。USB 串口负责校时、配置和控制，不传图片。

从 [README](README.md) 了解当前功能。[开发指南](docs/DEVELOPMENT.md) 中的播放列表逻辑属于历史基线。当前每日固件只读 TF 卡，不依赖 `fileList.txt` 或 `index.txt`。修改上游文件时保留原有署名，并核对[第三方来源与许可](THIRD_PARTY_NOTICES.md)。

## 按任务定位

| 改动 | 从这里开始 | 优先验证 |
| --- | --- | --- |
| 校时、调度、NEXT、断电恢复 | `main.c` 的主循环和 `refresh()`、`app/daily.c`、`lib/RTC/waveshare_PCF85063.c` | `tests/run.sh`、`tests/main/`、`tests/rtc/` |
| Flash 日志、链接布局 | `app/daily.h`、`app/state_store.c`、`app/flash_store.c`、`CMakeLists.txt` | 日志断电测试、主流程、构建及 UF2 校验 |
| TF 卡选图、解码、显示 | `examples/photo_service.c` → `lib/GUI/GUI_BMPfile.c` → `lib/e-Paper/EPD_7in3e.c`。SD 传输在 `lib/FatFs_SPI/sd_driver/` | `tests/media/`、`tests/main/`、`tests/spi/`、`tests/sd_error/` |
| 日历预览、排期、批量导出 | `tools/calendar_generator/` 下的 `__main__.py` 和 `server.py` 共用 `core.py` 与 `batch.py`。界面在 `web/`，使用原生 HTML/CSS/JS | `tests/test_calendar_*.py`，交互改动另用浏览器验证 |
| 键盘速筛、局域网选片 | `tools/quick_photo_review.py` 和同名 HTML、`tools/photo_review_lan_server.py` | `tests/test_quick_photo_review.py`、`tests/test_photo_review_lan_server.py` |
| USB 命令和状态字段 | `main.c` 的 `command()`、`status_reply()` 与 `tools/photopainterctl/src/photopainterctl/cli.py` | `tests/main/` 和独立串口工具的 unittest |

## 修改时保持一致

### 设备与串口

- RTC 存 UTC，设备按可配置的固定偏移计算本地日期。默认 UTC+08:00 每天 08:00 触发，只补当天。时钟失去可信状态后暂停自动刷新，直到成功校时。NEXT 不推迟计划，恰好到期时可合并为一次刷新。
- 固件在读卡前保存自动尝试次数，每日最多三次。解码后再次核对日期，依次保存 `DAILY_PREPARED`、`DAILY_STARTED`，再调用 `photo_show()`。成功后回到 `DAILY_IDLE` 并更新显示游标，只有自动任务推进 `last_day`。中断恢复只重画同日、同目标、同 CRC 的图。
- `daily_state_t` 按内存布局写入双区 Flash 日志。修改结构需处理格式版本、旧记录迁移和断电恢复。链接脚本预留 16 KiB 主栈，E9 块位于 `0x103fbf00`，日志占 `[0x103fc000, 0x10400000)`。改布局时联查 `scripts/verify_uf2.py` 和 [存储约定](docs/DAILY-VALIDATION.md)。
- `@PP1` 按请求 ID 匹配响应。`NEXT` 和 `RECOVER` 返回 OK 仅表示已受理，继续查询 `STATUS` 确认结果。超时先查状态，避免重复发送修改命令。详见 [串口工具](tools/photopainterctl/README.md)。

### 图片与日历

- [图片契约](docs/CALENDAR_IMAGE_CONTRACT.md)规定 `pic/YYYYMMDD-N.bmp`，每天从 1 连续编号、不补零。固件按数字顺序循环，允许缺号，无编号图 `YYYYMMDD.bmp` 仅在当天没有编号图时回退使用。改命名须同时核对生成、校验、`photo_select()` 和恢复路径 `daily_path()`。
- 输出为 800×480 或 480×800 的 24 位未压缩 BMP，仅用黑、白、黄、红、蓝、绿。日期已合成，量化后不缩放。无当日图或卡未就绪时显示内置图，坏图或明确 I/O 错误时保留原画面并报错。
- 固件只接受 2000–2099 年、编号 1–9999，扫描 `pic/` 最多 4096 个目录项，隐藏项过滤前就计数。Python 的 `verify` 未覆盖所有设备上限，改批量导出时要检查合并后的卡目录。
- `core.py` 负责 `resolve_config`、`render_entry` 和 `validate_bmp`。EXIF 初始化按 `DateTimeOriginal` 的月日匹配。`dated_batch.py` 按拍摄日期加一年后补空日，`uniform_batch.py` 保留首图并调剂到每天一至两张。两者只生成编排和记录。
- 草稿允许空日。导出默认 `require_all`，显式选择 `assigned_only` 时用 `skipped_dates` 记录空日。`batch.py` 在临时目录校验后再发布新目录。保留拒绝覆盖、复制后回读和哈希校验。只清理与本批次生成文件对应的 macOS `._*` 文件。详见 [日历指南](docs/CALENDAR.md)。
- `tools/image-converter/convert.py` 使用 Pillow 实现独立的单图转换，兼容上游命令行，会覆盖原图旁的同名转换结果。回归见 `tests/test_image_converter.py`。修改日历渲染时从 `core.py` 入手。

## 本地开发与验证

以下命令在仓库根目录执行。按改动选择测试，跨固件与电脑端的改动要覆盖两端。沿用现有中文说明和所在模块的代码风格，行为变更同步补回归测试及对应文档。

### Python 与网页

需要 uv 和 Python 3.11+，根目录的 `.python-version` 指定 3.12。根项目与 `tools/photopainterctl` 各自维护 `uv.lock` 和 `.venv`。若本机已有 3.11 且不想另装 3.12，可先在当前终端执行 `export UV_PYTHON=3.11`。

```bash
uv sync --locked
uv run --locked python -m pytest -q tests
uv run --locked --project tools/photopainterctl python -m unittest discover -s tools/photopainterctl/tests -v
```

用 `uv run --locked python -m tools.calendar_generator serve` 启动本地日历，访问 <http://127.0.0.1:8765/>。改界面时用临时照片走一遍读取、排期、预览和导出。若导出到 `outputs/demo`，用 `uv run --locked python -m tools.calendar_generator verify outputs/demo` 校验。

### 固件

主机仿真使用支持 ASan/UBSan 的 C 编译器，无需开发板或 Pico SDK。`tests/run.sh` 只覆盖日历和状态存储。完整回归在 Bash 或 Zsh 下执行以下六组。

```bash
(
  set -e
  for suite in tests/run.sh tests/{main,media,rtc,spi,sd_error}/run.sh; do
    bash "$suite"
  done
)
```

交叉编译需要 CMake、Ninja 和带 newlib 的 `arm-none-eabi-gcc`，安装见 [开发指南](docs/DEVELOPMENT.md)。构建脚本使用 `pico2-release` 预设，初始化固定的 Pico SDK 2.0.0 和 TinyUSB，首次构建可能联网获取 picotool。更换编译器后给构建脚本加 `--fresh`。

```bash
./scripts/build.sh
uv run --locked python scripts/verify_uf2.py build/epd.uf2 --manifest build/daily-manifest.json
```

## 数据与实机

- 测试使用临时目录和测试照片。日历的 `--test-mode` 不隔离文件操作。速筛启动时可能在 `--volume` 指定的工作目录下写入进度，局域网选片会提供原图访问。保留原图、已有批次和筛选记录，避免将私人素材、导出清单或访问令牌提交到仓库。
- 仅在任务涉及真实设备或数据时执行写卡、刷机、串口修改或对外开放照片服务。交付时分清主机测试、UF2 校验和实机结果。屏幕方向、供电切换、RTC 保时和跨日唤醒按[实机验收矩阵](docs/DAILY-VALIDATION.md)验证。
