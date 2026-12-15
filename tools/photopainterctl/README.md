# PhotoPainter B 每日换图工具

通过 USB 数据线校时、配置计划、换图和查询状态。需要已安装每日计划固件的 PhotoPainter B、Python 3.11+ 和 uv；依赖由 uv 安装在本目录 `.venv` 内。

在本目录执行：

```sh
uv sync --locked
uv run photopainterctl status
uv run photopainterctl sync
uv run photopainterctl schedule --time 08:00 --utc-offset +08:00 --enable
uv run photopainterctl next
uv run photopainterctl recover
```

默认每天北京时间 08:00 **触发刷新**，显示完成需要额外时间。仅补当天错过的一次，不追赶以前日期；NEXT 不改变每日时间。计划为固定时区偏移，不随电脑时区或夏令时变化。校时使用电脑 UTC，使用前确保电脑时间准确。

自动连接通过 HELLO 握手识别设备；发现多台时必须指定端口：

```sh
uv run photopainterctl --port /dev/cu.usbmodem123 status
uv run photopainterctl --port /dev/ttyACM0 sync
uv run photopainterctl --port COM3 status
uv run photopainterctl schedule --time 08:00 --utc-offset=-05:00 --enable
uv run photopainterctl schedule --time 08:00 --utc-offset +08:00 --disable
```

全局参数 `--port`、`--timeout` 放在子命令前；负时区建议用 `--utc-offset=-05:00`。`schedule` 总是发送完整计划，请在禁用时也填写希望保留的时刻及偏移。

`next` 和 `recover` 在设备接受后继续查询状态，默认等 150 秒。`recover` 重试未完成任务的同一张图片；掉电重试可能再次刷新这张图片。出现超时不代表操作失败，工具不会盲目重发修改命令，应先运行 `status`。`BUSY` 表示设备正在处理任务，稍后查询。错误返回非零退出码。

若校时需要向后跨越已处理日期，设备会返回 `TIME_BACKWARD_USE_REBASE`。确认确实需要重建时间基线并允许历史日期重新处理后执行：

```sh
uv run photopainterctl rebase --ack-reset-history
```

校时结果提供通信往返时间和 UTC 读回误差估计。RTC 的整秒分辨率、通信耗时及电脑时间误差都影响估计，工具不会承诺毫秒级精度。

TF 卡图片放入 `pic/`：`YYYYMMDD-1.bmp`、`YYYYMMDD-2.bmp` 等正整数编号。当天自动任务使用第一张，NEXT 切换当天下一张并循环；没有编号图时兼容 `YYYYMMDD.bmp`；当天无图或无卡显示固件内置图。本工具不上传图片。

开发验证：

```sh
uv run python -m unittest discover -s tests -v
```
