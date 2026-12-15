# 第三方来源与许可

本项目基于 Waveshare 的 [PhotoPainter (B) 示例固件](https://github.com/waveshareteam/PhotoPainter_B/tree/fc2b261e985934bf67d99aa26358e463deb0aa65)。本页记录各组件的出处和分发条件，不授予整个仓库统一的许可。随附的第三方源文件保留各自的作者、版权、许可和免责声明。

## Waveshare 示例代码与内置图

- `lib/Config/DEV_Config.*`、`lib/Config/Debug.h`、`lib/GUI/`、`lib/e-Paper/` 及部分 `examples/` 源文件带有 Waveshare team 的 MIT 式许可声明。复制、修改或分发这些文件或其主要部分时，请一并保留原声明。
- [默认图绘制程序](examples/ImageData.c) 使用整数几何图形绘制六色山水日出图，保留原文件的作者和许可声明。仓库不包含上游的风景照片像素数组。
- 原版 [PCF85063 驱动](https://github.com/waveshareteam/PhotoPainter_B/blob/fc2b261e985934bf67d99aa26358e463deb0aa65/lib/RTC/waveshare_PCF85063.c) 由 Waveshare team 提供，版本 V1.0，日期 2021-02-02。每日版重写了主循环和 RTC 驱动，沿用了设备型号、文件名和硬件地址。
- 上游基线没有仓库级许可证。每日版使用显式列出源码和依赖的 CMake 构建配置，固定 SDK 版本和固件存储布局。SDK 导入脚本的来源见下文。

## 存储驱动

- [FatFs R0.14a](lib/FatFs_SPI/ff14a/) 由 ChaN 编写。分发源代码时保留各源文件中的版权声明、分发条件和免责声明。详见 [FatFs 许可](lib/FatFs_SPI/ff14a/LICENSE.txt)。
- `lib/FatFs_SPI/include/`、`lib/FatFs_SPI/src/`、`lib/FatFs_SPI/sd_driver/` 的 C 源码和头文件，以及 `lib/Config/hw_config.c` 标有 [Apache License 2.0](LICENSES/Apache-2.0.txt)。版权声明包括 Carl John Kugler III、Neil Thiessen 和 ARM Limited，具体以文件头为准。分发时附上许可证，保留适用的原始声明，并在修改过的文件中显著注明改动。每日版修改了 GPIO 配置、索引边界、SPI 传输及错误恢复。

## 字体

- [Noto Sans CJK SC Medium 2.004](assets/fonts/README.md) 的字体元数据标明 © 2014–2021 Adobe。随工具分发时保留字体内的版权信息和 [SIL Open Font License 1.1](assets/fonts/OFL.txt)。该许可不要求生成的日历图片采用相同许可。自定义字体另按其自身许可使用。
- [固件点阵字体](lib/Fonts/) 来自 STMicroelectronics，© 2014 STMicroelectronics。按[文件头的三条款 BSD 式许可](lib/Fonts/fonts.h)保留版权、条件和免责声明。若分发包含这些字体的二进制文件，也应在随附文档或材料中重现这些声明。未经许可不得使用权利人或贡献者名称为衍生产品背书。

## 构建与运行依赖

- [Raspberry Pi Pico SDK 2.0.0](https://github.com/raspberrypi/pico-sdk/tree/efe2103f9b28458a1615ff096054479743ade236) 以 Git 子模块固定版本。根目录的 `pico_sdk_import.cmake` 与该版本的 `external/pico_sdk_import.cmake` 一致。保留 [SDK 的三条款 BSD 许可](LICENSES/Pico-SDK.txt)，分发二进制时在随附材料中重现版权、条件和免责声明。
- SDK 引用的 [TinyUSB](https://github.com/hathach/tinyusb/tree/4232642899362fa5e9cf0dc59bad6f1f6d32c563) 由构建脚本初始化。分发其代码或主要部分时附上 [MIT 许可及版权声明](LICENSES/TinyUSB.txt)。
- 发布自行构建的 UF2 时，还应根据实际链接内容核对 SDK 内各组件和工具链运行库的许可。Pillow、fontTools、pySerial 等 Python 依赖由 uv 安装。若打包分发解释器、依赖库或可执行程序，需随包保留相应版本的许可和声明。

## 未随本仓库分发的上游材料

- Waveshare 预编译 UF2、独立标志图片、旧播放列表实现、LED 演示模块和原版图片转换脚本。这里的单图工具由本项目用 Pillow 实现，原工具来源见[开发指南](docs/DEVELOPMENT.md)。
- 原有的演示日志模块同时带有 Apache 2.0 和 [FreeRTOS V9.0.0 的 GPLv2 及例外声明](https://github.com/FreeRTOS/FreeRTOS/blob/V9.0.0/FreeRTOS/License/license.txt)。本项目不包含该模块。
