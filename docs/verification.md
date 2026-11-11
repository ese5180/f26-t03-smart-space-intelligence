# 第一版验证记录

日期：2026-11-11。

## 已执行

- 使用 README 中的 `west build` 命令进行干净构建，退出码 0。
- 目标：`xiao_ble/nrf52840/sense`。
- 已加载应用内的 Sense overlay；PDM 与麦克风电源使能配置参与构建。
- 环境：west 1.5.0，Zephyr 4.4.99 / `e73274a268e1e94c63961a0c28211e41fbf07bd4`，Zephyr SDK 1.0.1。
- 生成 `build/zephyr/zephyr.elf` 和 `build/zephyr/zephyr.uf2`。
- 链接器报告：Flash 62836 B / 788KB，RAM 43640 B / 256KB。

## 尚未验证

- 本次没有烧录开发板，也没有打开串口采集真实音频。
- 目标采样率与麦克风实际时钟、波形回放、距离/噪声表现待实测。
- BLE、gateway、电脑识别、I²S 和功放播放尚未实现，不能据此宣称闭环成功。

后续实测应记录 Git 提交、板卡目标、串口输出和实际现象。构建产物与真实录音不提交 Git。
