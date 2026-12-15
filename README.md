# PhotoPainter (B) 每日换图固件

每天北京时间 **08:00**，根据 RTC 当前日期加载当天第一张照片；按 **NEXT** 在当天多张照片之间切换。当天没有照片时，固件会绘制一幅六色山水日出图。

适用于 RP2350、800×480 六色墨水屏的 PhotoPainter (B)。无需增加 Wi-Fi 或蓝牙，通过电脑 USB 串口校时，RTC 纽扣电池负责保时。08:00 是计划触发时间，读卡和屏幕刷新还需要额外时间，不能理解为 08:00 已显示完成。

当前已通过固件构建和主机仿真测试，**尚未完成实机验收**。实体 AUTO-NEXT 开关、电池/USB 切换、RTC 断电保时及屏幕刷新仍需设备验证。

[照片日历](#照片日历图片生成工具) · [键盘速筛](#键盘照片速筛) · [局域网选片](#局域网连拍选片) · [固件构建](docs/DEVELOPMENT.md) · [USB 命令](tools/photopainterctl/README.md)

用 Git 获取代码，以下命令均在项目根目录执行。首次构建固件时，脚本会按固定版本初始化 Pico SDK 和 TinyUSB 子模块。

```bash
git clone https://github.com/custsly/photo-painter-daily.git
cd photo-painter-daily
```

## 1. 准备 TF 卡和照片

TF 卡使用 **FAT32**，在根目录创建 `pic` 文件夹。图片必须是六色、24 位、未压缩 BMP，尺寸为 **800×480** 或 **480×800**。

普通照片可在项目根目录用转换工具处理，Python 依赖由 uv 隔离管理：

```bash
uv sync --locked
uv run python tools/image-converter/convert.py /path/to/photo.jpg
```

转换后的文件位于原图旁，例如 `photo_scale_output.bmp`，会覆盖同名转换结果。将它重命名后复制到 TF 卡：

```text
pic/
  20260920-1.bmp
  20260920-2.bmp
  20260920-10.bmp
  20260921-1.bmp
```

| 规则 | 行为 |
| --- | --- |
| 文件命名 | `YYYYMMDD-N.bmp`，日期按北京时间，编号为 1—9999，不含前导零，扩展名使用小写 `.bmp` |
| 每日自动刷新 | 选择当天最小编号，不读取其他日期图片 |
| 按 NEXT | 按数字编号切换下一张，末尾回到第一张；允许缺号，`-2` 在 `-10` 前 |
| 单张兼容 | 当天没有编号图片时使用 `YYYYMMDD.bmp`；有编号图片时忽略同日无编号文件 |
| 当天无图或 TF 卡未就绪 | 显示内置默认图；没有有效 RTC 时间时，NEXT 也只显示默认图 |
| 图片损坏或明确读卡错误 | 保留原画面并报告错误，不自动跳到其他日期或编号 |

目录、隐藏文件及 macOS 的 `._*` 文件不参与选择。`pic` 最多扫描 4096 个目录项，扫描超时或超限会报告错误。内置默认图完成当天自动刷新后，当天任务算完成；随后补入图片可按 NEXT 加载。

## 2. 构建与烧录

先按[开发指南](docs/DEVELOPMENT.md)准备 CMake、Ninja 和完整 Arm 工具链，再在项目根目录执行：

```bash
./scripts/build.sh
```

生成的烧录文件为 `build/epd.uf2`。构建脚本不会自动烧录设备。

1. 备份 TF 卡和可用于回退的固件，连接 USB 数据线。
2. 按住 RUN，再按住 BOOT；松开 RUN，最后松开 BOOT。
3. 电脑出现设备 USB 磁盘后，将 `build/epd.uf2` 复制进去。
4. 设备重启后，按下一节完成校时。

电池自动模式需要实体 **AUTO-NEXT 开关置于 ON**，并安装 RTC 纽扣电池。USB 下同样支持每日计划；实体开关是否也影响 USB 调度尚待实测。需要可靠关闭自动刷新时，使用下面的软件禁用命令。

## 3. 首次校时

需要 Python 3.11+、uv 和 USB 数据线。以下命令均在**项目根目录**执行；串口工具依赖安装在它自己的 `.venv` 中，不安装到全局 Python。

```bash
uv sync --project tools/photopainterctl --locked
uv run --project tools/photopainterctl photopainterctl status
uv run --project tools/photopainterctl photopainterctl schedule --time 08:00 --utc-offset +08:00 --enable
uv run --project tools/photopainterctl photopainterctl sync
```

校时前确认电脑日期和时间准确。RTC 保存 UTC，每日计划使用固定 `+08:00`，不随电脑时区或夏令时变化。默认配置就是每日 08:00、UTC+08:00、自动启用，但首次仍需校时。若校时后当天已过计划时刻，会补刷当天一次。

工具会通过握手自动识别设备。找不到设备时检查数据线；有多台设备时指定串口，`--port` 放在子命令前：

```bash
# macOS：替换为实际端口
uv run --project tools/photopainterctl photopainterctl --port /dev/cu.usbmodem123 sync

# Linux / Windows 端口示例
uv run --project tools/photopainterctl photopainterctl --port /dev/ttyACM0 status
uv run --project tools/photopainterctl photopainterctl --port COM3 status
```

## 4. 日常操作

```bash
# 查询时间、计划、供电和最近刷新结果
uv run --project tools/photopainterctl photopainterctl status

# 相当于按 NEXT，加载当天下一张并等待结果
uv run --project tools/photopainterctl photopainterctl next

# 修改每日时刻，例如改成北京时间 09:30
uv run --project tools/photopainterctl photopainterctl schedule --time 09:30 --utc-offset +08:00 --enable

# 关闭自动计划；填写希望保留的时刻和偏移
uv run --project tools/photopainterctl photopainterctl schedule --time 08:00 --utc-offset +08:00 --disable

# 重试当天未完成任务的同一张图片
uv run --project tools/photopainterctl photopainterctl recover
```

`schedule` 会保存完整配置，禁用时也应填写要保留的时刻和时区。设备刷新期间修改命令返回 `BUSY`，等待完成后再操作；刷新中短按实体 NEXT 不保证被记录。`next` 和 `recover` 默认等待结果最多 150 秒，超时后先查询 `status`，不要盲目重发 NEXT。

## 5. 补刷、重启与异常恢复

- **只补当天一次**：断电多天后不会连续追赶历史日期；当天已自动完成时，重启或重新插 USB 不重复自动刷新。
- **NEXT 不推迟每日计划**：每天自动任务仍从当天第一张开始。如果到期任务尚未处理时按 NEXT，会选择当天下一张，并同时满足这次到期任务。
- **允许掉电重画同图**：当天未完成任务恢复时检查目标图片内容。文件已被替换会报告 `PENDING_IMAGE_CHANGED_USE_NEXT`，按 NEXT 明确加载新内容；旧日期的任务跨日后过期。
- **失败重试有上限**：USB 下自动失败重试间隔至少五分钟，每个日期最多三次自主尝试，计数跨重启保留。达到上限后可用 NEXT 或 RECOVER 显式重试。电池下依赖下一次唤醒，不为重试持续开机。
- **时间无效**：自动刷新暂停，接 USB 执行 `sync`。RTC 停振或校时中断后不会猜测当前日期。
- **电量提示**：电池供电时，照片或内置图右上角出现黄色一格电池表示电量低，红色空电池表示请尽快充电。正常电量和 USB 供电时不画图标。提示随下一次成功刷新更新，插上 USB 后旧图标也会暂时保留。
- **电压过低**：低于候选停刷线 3.30 V 时停止新刷新并暂停 RTC 唤醒，保留原画面，可能来不及显示红色图标。需接 USB 或按 NEXT 重新判断。各档电压仍待实机校准，见[低电量说明](docs/DAILY-REFRESH.md#失时与低电量)。

若校时需要回到早于已记录的日期，普通校时会返回 `TIME_BACKWARD_USE_REBASE`。仅在确认电脑日期正确、并接受旧日期可能重新处理时执行：

```bash
uv run --project tools/photopainterctl photopainterctl rebase --ack-reset-history
```

状态中的 `last_error` 表示最近错误，`pending` 表示未完成任务；`shown_index` 为照片编号，0 表示无编号单张，-1 表示内置图。`SD_NOT_READY_DEFAULT` 也可能表示 TF 卡初始化故障，因为硬件没有独立卡检测引脚。RTC 纽扣电池没有剩余电量读数，建议定期用电脑校时。

计划和进度保存在板载 Flash，普通新版 UF2 不覆盖配置区域；整片擦除会清除配置。回退原版固件会恢复原版相对定时和 RTC 重置行为，重新安装每日版后需再次校时。

## 键盘照片速筛

选一个本机或外接硬盘上的工作目录，建议放在仓库外。预先创建两个独立子目录，`photos/` 放一组待筛照片，`reports/` 放 UTF-8 编码的 `待进一步筛选清单.csv`。清单至少有 `file` 和 `path` 两列。每张照片一行，`file` 是文件名，`path` 可填写同一文件名或照片的完整绝对路径。

```csv
file,path
sample-a.jpg,sample-a.jpg
sample-b.jpg,sample-b.jpg
```

启动时会核对清单与照片目录中的文件，不递归扫描。请把其他文件移出照片目录，避免使用符号链接。在项目根目录运行以下命令，替换为你的工作目录。

```bash
uv run python -m tools.quick_photo_review --volume "$HOME/Pictures/review"
```

浏览器打开 <http://127.0.0.1:18766/>。工具仅监听本机。按 `K` 保留、`X` 排除、`S` 暂缓，按左右方向键换图，`N` 跳到下一张未处理照片，`Z` 撤销上一步。点击照片可放大，按 `F` 可全屏查看。

浏览位置和决定自动保存在报告目录的 `快速筛选进度.json` 中。“提交筛选清单”会在同一目录生成含原图路径的 CSV，不移动或删除原图。请勿公开清单或进度文件。

**继续使用旧数据**时，`--volume` 指向原工作目录，另加 `--photo-dir "原照片子目录名" --report-dir "原报告子目录名"`。这两个参数均为工作目录下的相对路径，速筛和局域网选片共用。不需要重命名目录或重建进度。若挂载位置有变化，请先核对清单中的绝对路径。

### 局域网连拍选片

使用前请自行准备可信的 `连拍照片_逐组挑选.html` 和 `连拍相似分组.json`，放在报告目录。分组 JSON 可参考以下示例。

```json
{"groups":[{"group_id":"G001","photos":[{"file":"sample-a.jpg"},{"file":"sample-b.jpg"}]}]}
```

挑选页须包含一处 `image.src=photo.url;`，其中 `photo.url` 的最后一段为已编码的候选照片文件名。服务会将其转换为带口令的本机照片地址。页面向 `/api/export` 提交 POST 请求时须附上页面 URL 中的 `token` 查询参数，JSON 请求体示例为 `{"picks":{"G001":"sample-a.jpg"}}`。选中整组可将文件名换成 `__ALL__`。

```bash
uv run python -m tools.photo_review_lan_server --volume "$HOME/Pictures/review" --host 127.0.0.1
```

上例仅在本机试用。要在手机上选片，请在可信局域网内将 `127.0.0.1` 换成本机的局域网 IPv4 地址。终端会显示临时访问链接。连接使用明文 HTTP，持有链接者可读取候选原图及其元数据，并在报告目录保存选择 CSV。请勿分享链接或终端截图，用完按 `Ctrl+C` 停止服务。

## 照片日历图片生成工具

### 安装与启动

需要 Python 3.11 或更新版本及 [uv](https://docs.astral.sh/uv/getting-started/installation/)。在项目根目录运行，依赖安装在项目的 `.venv` 中：

```bash
uv sync --locked
uv run python -m tools.calendar_generator serve --open
```

浏览器打开 <http://127.0.0.1:8765>。保持终端运行即可使用；端口占用时加 `--port 8766`。照片处理在本机完成，无需上传照片，也不需要构建或烧录固件。

也可以启动时指定照片目录和日期范围：

```bash
uv run python -m tools.calendar_generator serve --open \
  --photo-dir "$HOME/Pictures/sample-photos" \
  --start-date 2026-09-21 --end-date 2027-09-21 \
  --mapping-mode manual
```

起止日期均包含在范围内，上例共 366 天。`manual` 从空的手工安排开始，适合随后按 EXIF 初始化；`cycle` 则按文件名顺序循环分配，默认每天一张。

### 选择照片、初始化并筛选

1. **读取照片库**：点击“选择文件夹”，再点击“读取”。支持 JPEG、PNG、静态 BMP，并递归读取子目录。HEIC、RAW 和动画需先另行转换。
2. **设置日期与画面**：选择起止日期或整年。默认竖屏 `480×800`，也支持横屏 `800×480`；照片下方显示公历日期和中文星期。
3. **初始化日期分配**：点击“按拍摄月日初始化”，或选择按文件名循环、每组照片连续展示多天等方式。
4. **筛选与改日期**：在大图工作区比较短时间连拍和相似照片，可标记收藏、必选，或批量保留与弃用。再在日期概览中调整顺序，或用“移到”更改对应日期。照片库支持大图查看、文件名搜索、状态筛选和使用次数统计。
5. **调整画面**：默认“智能适配”会根据照片与画面比例选择铺满或完整显示，避免大幅裁切；也可手工选择铺满、移动裁剪焦点并缩放。预览显示最终六色图片，日期文字保持纯色笔画。
6. **添加彩蛋**：为某个日期输入短文字并选择强调色，该日的所有图片都会显示彩蛋。
7. **保存配置**：保存当前分配、裁剪、彩蛋、弃用及待安排名单，之后可加载继续筛选。保存不会覆盖已有配置文件，请另存为新文件。

**EXIF 匹配规则**：仅使用原始拍摄时间 `DateTimeOriginal` 的月日，忽略年份。同月同日的照片全部保留，按拍摄时间、文件名排序。范围内同一月日出现多次时，每个对应日期都会分配照片。没有有效拍摄日期或范围内没有对应月日的照片留在“待安排”，不会用文件名、文件修改时间代替；2 月 29 日也不会自动改成其他日期。

初始化会替换当前日期分配，保留弃用名单和彩蛋；初始化后保存为固定安排，后续编辑不会自动被 EXIF 结果覆盖。

连拍组使用 EXIF 原始拍摄时间识别 15 秒内的连续拍摄；相似组使用本机生成的低分辨率视觉特征作提示。分组不是删除判定，仍由用户决定保留多张或弃用。**移出当天**只取消该次使用；**弃用**会取消该原图在本次日历所有日期的使用；**恢复到待安排**不会自动恢复旧日期。这些操作都不删除原图或以前生成的 BMP。编辑时允许空日期。

### 批量生成与 SD 卡复制

选择一个不存在的独立输出目录，然后选择生成范围：

- **全部日期**：每一天都必须安排照片，空日期会阻止生成。
- **只生成已安排照片的日期**：仅导出筛选后保留的图片，在清单中记录空日期；完全没有已安排照片时不能导出。

输出结构：

```text
输出目录/
  pic/
    20260921-1.bmp
    20260921-2.bmp
    20260922-1.bmp
  config.resolved.json
  manifest.json
  preview/
    first.png
    contact-sheet.jpg
```

文件按 `YYYYMMDD-编号.bmp` 命名，每天从 `1` 开始、不补零，单张也带 `-1`。图片为 24 位、未压缩 BMP，所有像素均属于设备支持的黑、白、红、黄、蓝、绿六色。完整校验成功后才发布输出目录；已有输出不会被覆盖。筛选后重新生成时，请使用新的输出目录。

准备并挂载 FAT32 卡，只将输出中的 `pic` 放到卡根目录；也可执行以下命令进行校验和复制：

```bash
uv run python -m tools.calendar_generator verify /path/to/output
uv run python -m tools.calendar_generator copy-sd /path/to/output --card-root /path/to/card
```

复制不会格式化卡或覆盖内容不同的同名文件；同名同内容文件会跳过。当前日期范围内多余的旧图片、隐藏文件或子目录会提示自行整理，避免弃用照片继续出现在设备上。工具不自动探测卡的文件系统类型，复制后请安全推出。

**设备兼容性**：本仓库每日固件支持长文件名和日期编号，08:00 加载当天第一张，NEXT 在当天编号间循环，无图显示内置默认图；上游原版播放列表固件不具备这些行为。电脑预览和文件校验不能代替实机色彩、方向与可读性验证。

### 命令行使用

界面保存的配置可直接用于 CLI：

```bash
# 按 EXIF 月日生成可继续筛选的配置草稿
uv run python -m tools.calendar_generator initialize-exif calendar.json --output exif-draft.json
# 检查配置是否符合所选导出规则
uv run python -m tools.calendar_generator check calendar.json
# 预览指定日期的第 1 张图片
uv run python -m tools.calendar_generator preview calendar.json --date 2026-09-21 --index 1 --output preview.bmp
# 生成到新的独立目录
uv run python -m tools.calendar_generator generate calendar.json --output /path/to/new-output
```

配置示例、详细规则见[照片日历使用指南](docs/CALENDAR.md)；设备对接见[日期图片接口契约](docs/CALENDAR_IMAGE_CONTRACT.md)。

### 按完整拍摄日期批量编排

按完整拍摄日期加一年安排照片。空白日期优先借用距离最近的富余照片，原本有照片的日期始终保留第一张。下面用两天举例，照片目录中有一张拍摄于 2025-09-21 的照片和一张缺少 EXIF 的 `sample.jpg`。用 `--override` 补充缺失的拍摄日，所有照片都有拍摄日期时可省略该参数。

```bash
mkdir -p "$HOME/Pictures/reports"
uv run python -m tools.calendar_generator.dated_batch \
  --photo-dir "$HOME/Pictures/sample-photos" \
  --start-date 2026-09-21 --end-date 2026-09-22 \
  --override sample.jpg=2025-09-22 \
  --config-output "$HOME/Pictures/reports/dated.json" \
  --plan-output "$HOME/Pictures/reports/dated-plan.json"
```

如果希望每天最多两张，可对已有配置运行均匀编排。需要互换两个日期的首张照片时，加上 `--swap-first 日期一 日期二`。

```bash
uv run python -m tools.calendar_generator.uniform_batch \
  --config "$HOME/Pictures/reports/dated.json" \
  --config-output "$HOME/Pictures/reports/uniform.json" \
  --plan-output "$HOME/Pictures/reports/uniform-plan.json"
```

两个命令都要求输出文件尚不存在，且与照片位于同一文件系统。第一次编排的配置和调剂记录还须写入同一目录。命令只生成编排和记录，不修改原图。检查配置后可用 `generate` 生成成品。

**分享前请检查文件内容。** 草稿、调剂记录、`manifest.json` 和 `config.resolved.json` 可能包含原图路径、拍摄日期及筛选信息。预览图和 BMP 也含照片内容。请将个人数据保存在仓库外，或使用已忽略的 `outputs/` 目录。

## 更多资料

- [照片日历生成指南](docs/CALENDAR.md)
- [日期图片接口契约](docs/CALENDAR_IMAGE_CONTRACT.md)
- [字体来源与授权](assets/fonts/README.md)
- [每日固件完整使用说明](docs/DAILY-REFRESH.md)
- [开发、图片转换与烧录指南](docs/DEVELOPMENT.md)
- [主机测试与实机验收清单](docs/DAILY-VALIDATION.md)
- [USB 工具说明](tools/photopainterctl/README.md)
- [PhotoPainter (B) 官方资料](https://www.waveshare.com/wiki/PhotoPainter_%28B%29)

## 上游与授权

本项目在 [Waveshare PhotoPainter (B) 示例固件](https://github.com/waveshareteam/PhotoPainter_B/tree/fc2b261e985934bf67d99aa26358e463deb0aa65)的基础上独立开发。上游的相对定时固件、播放列表和图片转换器见 [Waveshare 原版说明](https://github.com/waveshareteam/PhotoPainter_B/blob/fc2b261e985934bf67d99aa26358e463deb0aa65/README.md)。本项目的构建步骤只生成每日换图版。

各组件的作者、许可证及分发条件见[第三方来源与许可](THIRD_PARTY_NOTICES.md)。本仓库未指定统一的开源许可证。
