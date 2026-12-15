# 图片与屏幕驱动的主机仿真测试

运行：

```sh
./tests/media/run.sh
```

需要支持 C11 的 C 编译器，默认启用 AddressSanitizer 和 UndefinedBehaviorSanitizer。可通过 `CC=clang` 选择编译器；不支持 sanitizer 的环境可使用 `SANITIZE=0`。脚本在临时目录编译当前仓库源文件，结束时清理产物，不使用 Pico SDK、不下载依赖，也不连接设备。

覆盖 BMP 横竖方向、文件 CRC、错误格式及短读；当天图片编号排序、环回、兼容文件、默认图及 I/O 错误；BUSY 卡低、刷新未拉低和正常完成。FatFs、时钟和 GPIO 使用桩。内置图测试直接编译 `examples/ImageData.c`，验证 800×480 帧布局、六色像素、服务回调与叠加电量图标前的 CRC-32。

独立解码测试模拟绘图接口。电量提示测试直接编译 `GUI_DecodeBmp6` 和 `GUI_Paint.c`，按实际每字节两像素的帧格式逐点检查横图、竖图和内置图的图标及背景，覆盖 CRC、重复加载、释放和刷新次数。

这些测试不能证明真实 SPI/I²C 时序、屏幕刷新效果、实际旋转方向、电池供电或 TF 卡兼容性；仍需固件构建及硬件验证。
