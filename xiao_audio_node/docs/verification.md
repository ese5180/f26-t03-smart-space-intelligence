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

### 上板结果（提交 70c03fa 固件，`west flash -r uf2`）

- macOS 枚举出两个口：`/dev/cu.usbmodem1101`、`/dev/cu.usbmodem1103`，产品名 "XIAO Sense Audio Node"，VID 0x2fe3。
- 查看器自动选中 `/dev/cu.usbmodem1103` 为 PCM 口。
- 连续读取约 14 秒：收到 139 帧，丢帧 0，设备端 GAP 标志 0；实测采样率 16002.9 Hz（近 10 秒窗口）。
- 公共场所环境声下：最近 2 秒样本范围 −1475 ~ 2025，均值 −11（直流偏置很小），RMS 约 851；50 ms 响度在 −58.5 ~ −24.0 dBFS 之间变化，说明麦克风数据真实且随环境变化。

### 尚未验证

- 长时间（数十分钟以上）连续运行的丢帧情况。
- 安静环境下的底噪、近距离说话的削波余量；WAV 回放音质（片段截取功能待开发）。

## 2026-11-12：录音截取为 WAV

- `tools/live_waveform.py` 增加录音按钮（R 键）、最长时长（默认 10 秒，1–20 秒）、打开录音文件夹；PCM 口改为独占打开。
- 用 `simulate_stream.py`（含 440 Hz 音调段）测试：
  - 手动停止约 3 秒：WAV 为 1 声道 / 16 bit / 16000 Hz，时长 3.00 秒，频谱峰值 440.0 Hz；`afinfo` 识别为 WAVE、Int16、3.000000 秒。
  - 上限 2 秒：自动停止，时长 2.00 秒；请求 99 秒时被限制为 20 秒。
  - 每 10 帧丢 1 帧、上限 4 秒：丢 4 帧，片段内恰好 4 个全零 100 ms 块，总时长 4.00 秒。
  - 录音中断开模拟串口：已录 1.5 秒自动保存，原因“连接断开”。
  - 界面离屏测试：点击开始后按钮显示“停止录音 2.1 / 10 s”且时长框禁用；再次点击保存 2.5 秒文件；时长设 1 秒时自动停止并保存 1.0 秒文件。
  - 第二个查看器打开同一口被拒绝，第一个继续接收且丢帧 0。

### 尚未验证

- 尚未用真实开发板录音并试听（测试时用户的查看器正占用 PCM 口）。

## 2026-11-16：免按 RESET 自动烧录

- `src/usb_device.c` 注册 USB 消息回调：任一 CDC 口被设为 1200 波特率时，延时 100 ms 写 `GPREGRET = 0x57` 并 `sys_reboot()`（软复位）。加入 `CONFIG_REBOOT=y`。
- 干净构建通过，无警告；Flash 65096 B，RAM 64668 B。
- 旧固件（a26e56f）上运行 `tools/enter_bootloader.py --timeout 5`：发出触发后 5 秒未出现盘，退出码 1 并提示双击 RESET（预期行为）。
- 用户双击 RESET 烧入新固件后，`enter_bootloader.py && west flash -r uf2` 连续两次成功：全程未按 RESET，分别用时 8 秒和 3 秒，`west flash` 退出码 0。
- 自动烧录后两个 USB 串口恢复；PCM 读取 12 秒：119 帧、丢帧 0、实测 15995 Hz，麦克风功能不受影响。

## 2026-11-19：I²S 扬声器测试

- overlay：I2S0 pinctrl 为 SCK P1.13（D8）、LRCK P1.14（D9）、SDOUT P1.15（D10），别名 `i2s-tx`；SPI2 保持关闭。`prj.conf` 加 `CONFIG_I2S=y`。
- `src/speaker.c`：16 kHz / 16 bit / 立体声（同一采样复制到两个声道），4 × 20 ms 块；先送 2 块再 START，播完多送 1 块静音后 DRAIN，等全部块还回内存池即视为停止；出错时 DROP + PREPARE 复位。
- `src/pcm_stream.c`：PCM 口收到的字节交给回调；`T` 播放 1 kHz 1 秒，`C` 播放四音提示音，播放中再收到命令则忽略。
- 干净构建通过，无警告；Flash 77548 B，RAM 71968 B。

### 上板结果（未接功放）

- `enter_bootloader.py && west flash -r uf2` 免按 RESET 烧录成功；启动日志出现 `Speaker ready: I2S 16000 Hz on D8/D9/D10`，没有 I²S 配置错误。
- `play_tone.py tone` / `chime`：日志分别为 `Played 1 kHz tone, 1 s: 51 blocks of 20 ms in 1034 ms` 和 `Played chime ...: 51 blocks of 20 ms in 1030 ms`。51 块的名义时长是 1020 ms，实测比名义多出的十几毫秒是启动高频时钟和停止的开销，说明实际帧时钟接近 16 kHz，且没有出现 `Next buffers not supplied on time`。
- 查看器离屏连接真实板子并点击“1 kHz 1 秒”按钮：板子日志出现第 3 次播放，`Played ... 1034 ms`。
- 播放期间麦克风每秒统计照常输出，`pcm_dropped=0`，采集未受影响。

### 接功放实测

- 接线：D8 → BCLK，D9 → LRC，D10 → DIN，XIAO GND、功放 GND、诱骗板 − 共地；功放 VIN 由 USB-C PD 诱骗板提供 5V（插 Mac，DIP 开关 1 在下方 = 5V 档），扬声器接 OUT+ / OUT−。
- 用户实测：触发测试音后扬声器能正常发声，功能正常。

### 尚未验证

- 用麦克风回录 WAV 做 FFT，核对 1 kHz 频率和 16 kHz 帧时钟偏差。
