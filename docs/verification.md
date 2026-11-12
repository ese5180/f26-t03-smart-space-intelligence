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

## 2026-11-11：实时 PCM 串流与电脑波形

- 新增第二个 USB CDC-ACM 口输出 PCM 帧；`src/usb_device.c` 自行初始化 USB，关闭板级 `CDC_ACM_SERIAL_INITIALIZE_AT_BOOT`（它只注册第一个 CDC 口）。
- 同一命令干净构建，退出码 0，无编译警告。链接器报告：Flash 64564 B / 788KB，RAM 64668 B / 256KB（增加约 16KB 发送队列和 4KB CDC FIFO）。
- 生成的设备树包含 `board_cdc_acm_uart`（XIAO Audio Log）和 `pcm_cdc_acm_uart`（XIAO Audio PCM）。
- 在主机上编译 Zephyr 的 `crc16_itu_t` 软件实现，标准测试串 `123456789` 种子 0xFFFF 分两段计算得 `0x29B1`，与 Python `binascii.crc_hqx(…, 0xFFFF)` 一致。
- 电脑端（Python 3.14.7，numpy 2.5.4，pyserial 3.5，pyqtgraph 0.14.0，PyQt6 6.12.0）：
  - 解析器测试：随机切分读取、音频中含伪同步字节、一帧被改坏 —— 19/20 帧正确还原，坏帧被 CRC 拒绝。
  - 读取线程对接 `simulate_stream.py` 的伪终端：无丢帧时实测采样率 16000.3 Hz、丢帧 0；模拟 15900 Hz 时钟并每 25 帧丢一帧时实测 15899.7 Hz、丢帧计数正确。
  - 界面离屏渲染：波形与响度图正常；暂停期间画面不变而后台帧数继续增加（50 → 70），继续后画面恢复刷新。

### 尚未验证

- 新固件尚未烧录到板上；两个 USB 串口的实际枚举、USB 实际吞吐和真实麦克风波形待上板确认。
- 板上应确认：查看器状态栏实测采样率接近 16000 Hz，日志 `pcm_dropped=0`，说话/拍手时波形与响度明显变化。
