# 主流程仿真回归

```sh
./tests/main/run.sh
```

测试通过 `#include "../../main.c"` 并重命名入口，直接执行当前固件的串口处理、刷新事务和主循环，同时链接生产 `app/daily.c`。RTC、USB、GPIO、图片服务与状态存储使用可控桩。默认启用 AddressSanitizer / UndefinedBehaviorSanitizer；可指定 `CC`，工具链不支持时设置 `SANITIZE=0`。

覆盖：

- NEXT 排队期间 STATUS 为 busy，重复动作返回 BUSY。
- 已过期 RECOVER 被拒绝；排队期间跨午夜不能转成次日自动任务。
- 每日已到期时 NEXT 仍选择下一张，同时完成当天自动任务。
- 电池模式完成刷新后先关面板再拉低电池保持引脚，USB 模式继续运行。
- STARTED 时掉电、DONE 提交失败后恢复同一路径，CRC 变化禁止显示。
- 电量预警和停刷线两侧的 ADC 读数、默认图提示、送屏前电压骤降、接 USB 后同图恢复。检查刷新和日志写入次数，USB 模式跳过电池采样。
- attempt、PREPARED、STARTED、DONE 四个保存断点的故障行为。
- 无卡／无当日图加载默认图；明确 I/O 错误不加载默认图。
- 解码期间跨午夜不显示昨天的图片。
- 自动失败每日三次上限跨重启保留，实际主循环不超额；显式 RECOVER 仍可执行。

测试不依赖固定的显示冷却时间常量。屏幕刷新、硬件电源、Flash 原子写入及 RTC 实物时序不在仿真覆盖范围内。
