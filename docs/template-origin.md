# 模板来源与设计边界

来源是本机 Zephyr `samples/drivers/audio/dmic`，不是电机工程，也不是 Arduino 音频库。

- 上游仓库：https://github.com/zephyrproject-rtos/zephyr
- 本机 Zephyr 基线：`e73274a268e1e94c63961a0c28211e41fbf07bd4`
- 参考源文件：`samples/drivers/audio/dmic/src/main.c`
- 参考 overlay：`samples/drivers/audio/dmic/boards/xiao_ble_nrf52840_sense.overlay`
- 播放阶段的参考：`samples/drivers/i2s/output`；该部分尚未复制或启用。

本机原 DMIC 示例包含 `capture_storage` 整段缓存和单/双声道顺序测试。本项目保留它的 DMIC API 配置/读取思路，改为适合单个板载麦克风的连续单声道读取；不复制整段录音数组或双声道演示。

主要改动：

1. 固定单声道、16bit、目标 16kHz，100ms 一块。
2. 启用板载麦克风电源与 USB CDC，等待串口 DTR 后开始。
3. 8 个小块组成有界内存池，读取后统计并释放。
4. 每 10 块打印一次幅度统计；日志延后处理，不在音频回调中输出。
5. 处理设备不可用、配置失败、启动失败、读取失败和异常块大小。
6. 停用占用未来音频引脚的 SPI2，尚未配置 I²S。

这是后续音频开发的第一阶段基线。统计不能代替波形回放验证；BLE、识别和扬声器播放均未实现。没有在本次建库过程中烧录设备。
