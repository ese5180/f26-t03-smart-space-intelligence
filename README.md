# ESE5180 XIAO Sense 音频节点

护理房间项目的独立 Zephyr 应用。硬件为 **Seeed Studio XIAO nRF52840 Sense，非 Plus**。

**[打开公开交互接线图 →](https://ese5180-audio-wiring.affablejellyfish1.chatgpt.site/wiring.html)**

点击即可进入已部署网页，任何人均可访问，无需 ChatGPT 账号、登录、下载或输入命令。平台会将 `/wiring.html` 自动简化为 `/wiring`，不影响访问和交互。

当前版本基于 Zephyr `samples/drivers/audio/dmic` 的板载麦克风模板：上电即持续采集单声道 PCM，USB 上出现两个串口——日志口约每秒输出一次信号统计，PCM 口实时输出原始音频帧，电脑运行 [`tools/live_waveform.py`](tools/live_waveform.py) 即可连续看到实时波形（不用听声音）。界面里的录音按钮可截取最长 20 秒的片段保存为 WAV，用于回放核对音质。尚未实现语音识别、BLE 音频上传或 I²S 扬声器播放。

## 当前与后续功能

| 功能 | 状态 |
|---|---|
| Sense 板载麦克风供电与 PDM 设备配置 | 已配置 |
| 目标 16kHz / 16bit / 单声道采集 | 已实现，需硬件确认实际声音与采样率 |
| USB CDC 串口输出 min/max/mean_abs/clipped | 已实现 |
| 小块内存池，读取后及时释放 | 已实现 |
| 第二个 USB 串口实时输出 PCM 帧（带序号和 CRC） | 已实现，已上板验证：实测 16003 Hz、丢帧 0 |
| 电脑实时波形 + 响度历史，可暂停，连续运行无时长限制 | 已实现，已上板收到真实麦克风数据 |
| 截取音频片段保存 WAV（手动开始/停止，默认 10 秒、最长 20 秒自动停止） | 已实现，已用模拟数据流测试；需上板录音试听 |
| 独立录音、传输、指令和播放任务 | 待开发；当前采集运行在 Zephyr main 线程 |
| BLE → gateway → 电脑识别 | 待开发，协议需与队友约定 |
| 电脑指令 → gateway → XIAO 播放提示音 | 待开发 |

2026-11-11 加入实时 PCM 串流后已在本机完成干净编译，生成 UF2。Flash 使用 64564 B，RAM 使用 64668 B；见 [构建记录](docs/verification.md)。真实采集与声学效果仍需在板上测试。原窗帘/电机应用已取消。

## 本地与 GitHub

- GitHub：<https://github.com/master869/ese5180-audio-node>（私有）。
- 本地唯一开发目录：`/Users/master/ESE5180/Final_Project/xiao_audio_node`。
- VS Code 直接打开这个文件夹。不要继续修改旧电机工程来开发音频。
- 需求、清单、供电和完整对接说明：[docs/handoff.md](docs/handoff.md)。
- 在线交互接线图：[直接打开公开网站](https://ese5180-audio-wiring.affablejellyfish1.chatgpt.site/wiring.html)，支持点击/悬停高亮导线，无需登录。
- 网页源码：[docs/wiring.html](docs/wiring.html)；[部署与更新记录](docs/site-hosting.md)。
- 静态接线图：[PNG](docs/assets/wiring.png) · [SVG](docs/assets/wiring.svg)。
- 模板来源与改动：[docs/template-origin.md](docs/template-origin.md)。

## 文件结构

```text
xiao_audio_node/
├── CMakeLists.txt
├── prj.conf
├── boards/xiao_ble_nrf52840_sense.overlay
├── src/
│   ├── main.c          # 采集循环、统计日志
│   ├── pcm_stream.c/.h # PCM 帧格式与第二串口发送
│   └── usb_device.c    # 注册两个 USB 串口；1200 波特率触发进 bootloader
├── tools/
│   ├── live_waveform.py   # 电脑端实时波形 + 录音存 WAV
│   ├── simulate_stream.py # 无硬件时的模拟 PCM 串口
│   ├── enter_bootloader.py # 1200 波特率触发，免按 RESET 进入 UF2 烧录模式
│   └── requirements.txt
├── docs/
│   ├── handoff.md
│   ├── template-origin.md
│   ├── verification.md
│   ├── site-hosting.md
│   ├── wiring.html
│   └── assets/
│       ├── wiring.png
│       └── wiring.svg
└── LICENSE
```

## 编译

以下命令使用本机已有 Zephyr 工作区和虚拟环境；不需要重新 west init。

```sh
source /Users/master/zephyrproject/.venv/bin/activate
cd /Users/master/zephyrproject/zephyr

west build -b xiao_ble/nrf52840/sense \
  /Users/master/ESE5180/Final_Project/xiao_audio_node \
  -d /Users/master/ESE5180/Final_Project/xiao_audio_node/build -p always
```

这里必须使用带 `/sense` 的板卡目标。`build/` 已由 Git 忽略。

## 烧录

### 日常烧录（不用按 RESET）

固件支持“1200 波特率触发”：电脑以 1200 波特率打开再关闭板子串口，固件把 UF2 bootloader 约定的 0x57 写入 `GPREGRET` 并软复位，`XIAO-SENSE` 盘自动出现。`tools/enter_bootloader.py` 负责发触发并等盘出现，接在 `west flash` 前面即可：

```sh
source /Users/master/zephyrproject/.venv/bin/activate
cd /Users/master/zephyrproject/zephyr

/Users/master/ESE5180/Final_Project/xiao_audio_node/.venv/bin/python \
  /Users/master/ESE5180/Final_Project/xiao_audio_node/tools/enter_bootloader.py && \
west flash -r uf2 -d /Users/master/ESE5180/Final_Project/xiao_audio_node/build
```

- 盘已经在时脚本直接放行；10 秒内没出现盘则退出码 1，`west flash` 不会执行。
- 波形查看器开着也能烧：触发走日志口，烧完后查看器自动重连。

### 需要双击 RESET 的情况

板上程序不支持触发（例如首次烧入带此功能的固件、换回旧固件）或已死机、USB 没起来时：双击 XIAO 的 RESET，等 `XIAO-SENSE` 盘出现，再运行：

```sh
source /Users/master/zephyrproject/.venv/bin/activate
cd /Users/master/zephyrproject/zephyr

west flash -r uf2 \
  -d /Users/master/ESE5180/Final_Project/xiao_audio_node/build
```

构建输出为 `build/zephyr/zephyr.uf2`。明确指定 `-r uf2`，不用外部烧录器。

原理见下一节[“免按 RESET 自动烧录的原理”](#免按-reset-自动烧录的原理)。

## 免按 RESET 自动烧录的原理

### 1. 问题从哪来：XIAO 没有“烧录助手”

| 板子 | 电脑怎么把程序写进去 | 是否需要板上程序配合 |
|---|---|---|
| Nordic DK（如 nRF7002 DK） | 板载 J-Link 调试芯片通过 SWD 直接改写主芯片 Flash | 不需要，程序跑飞也能烧 |
| Arduino Uno、多数 ESP32 板 | USB 转串口芯片 + 自动复位电路，用 DTR/RTS 把主芯片硬件复位进 bootloader | 不需要 |
| **XIAO nRF52840 Sense** | USB 直接连到 nRF52840，没有调试芯片，也没有转串口芯片 | **需要**：要么手动双击 RESET，要么由正在运行的程序主动“让位” |

XIAO 的 USB 在不同时刻归不同的软件管：

```text
正常运行：USB 由我们的 Zephyr 应用控制（日志口 + PCM 口）
烧录模式：USB 由 UF2 bootloader 控制（出现 XIAO-SENSE 盘）
```

`west flash -r uf2`（Zephyr `scripts/west_commands/runners/uf2.py`）只会把 `zephyr.uf2` 复制到**已经挂载**的 UF2 盘，找不到盘就报 `No matching UF2 partitions found`。它不负责让板子进入烧录模式，所以以前必须先双击 RESET。

在 Arduino IDE 里用 XIAO 不用按键，是因为 IDE 会自动发送“1200 波特率触发”，Arduino 板级库里也写好了接收代码。本工程把同样的机制搬到了 Zephyr 固件里。

### 2. Flash 布局与启动顺序

构建生成的设备树（`build/zephyr/zephyr.dts`，来自 `nrf52840_partition_uf2_sdv7.dtsi`）把 1 MB Flash 分成：

| 地址范围 | 名称 | 内容 |
|---|---|---|
| `0x00000`–`0x26FFF` | SoftDevice | Nordic MBR 和 S140 7.3.0 预留区（出厂自带） |
| `0x27000`–`0xEBFFF` | Application | **我们的 Zephyr 程序**；UF2 输出的起始地址正是 `0x27000` |
| `0xEC000`–`0xF3FFF` | Storage | 预留存储 |
| `0xF4000`–`0xFFFFF` | UF2 | **Adafruit nRF52 UF2 bootloader**（Seeed 出厂预装） |

每次复位后，CPU 都会先进入 bootloader，再由它决定是进入烧录模式，还是跳到 `0x27000` 运行我们的程序：

```mermaid
flowchart LR
    R(["任意复位"]) --> MBR["MBR<br/>0x00000"]
    MBR --> BL{"UF2 bootloader<br/>0xF4000<br/>检查进入条件"}
    BL -- "GPREGRET == 0x57" --> U["UF2 烧录模式<br/>电脑出现 XIAO-SENSE 盘"]
    BL -- "500 ms 内第二次按 RESET" --> U
    BL -- "都不是" --> A["跳到 0x27000<br/>运行 Zephyr 应用"]
    U -- "拷入 zephyr.uf2，写完自动复位" --> R
    A -- "收到 1200 波特率触发<br/>写 GPREGRET = 0x57 + 软复位" --> R
```

两条进入烧录模式的路：**双击 RESET**（bootloader 用 RAM 标记判断）和**应用写 0x57 后软复位**（bootloader 读 GPREGRET 判断）。烧录完成后 bootloader 自动复位，此时两个条件都不满足，于是跳到新程序。

### 3. 关键寄存器：GPREGRET

nRF52840 PS v1.5 §5.3.7.16：`GPREGRET` 位于 POWER 外设，地址 `0x40000000 + 0x51C`，低 8 位可读写，手册注明它是 *retained register*（保持寄存器）。是否保留取决于复位来源，§5.3.6.8 复位行为表中的“Retained registers”一列：

| 复位来源 | GPREGRET |
|---|---|
| 软复位（`NVIC_SystemReset()`） | **保留** |
| CPU lockup | 保留 |
| 按 RESET 键（引脚复位） | 清零 |
| 看门狗复位 | 清零 |
| 掉电复位（brownout）、上电复位 | 清零 |

所以应用要在**软复位之前**写好 GPREGRET，bootloader 醒来时才读得到。

芯片本身并不认识 0x57 这个数。它是 Adafruit bootloader 自己的约定（[`src/main.c`](https://github.com/adafruit/Adafruit_nRF52_Bootloader/blob/master/src/main.c)）：

| GPREGRET 值 | bootloader 的行为 |
|---|---|
| `0x57`（`DFU_MAGIC_UF2_RESET`） | 进入 UF2 模式：U 盘 + CDC 串口（本工程使用这个） |
| `0x4E`（`DFU_MAGIC_SERIAL_ONLY_RESET`） | 只开 CDC 串口 DFU |
| `0xA8` / `0xB1` | BLE OTA DFU |
| `0x6D`（`DFU_MAGIC_SKIP`） | 跳过 DFU，直接运行应用 |

bootloader 读到有效值后会把 GPREGRET 清零，所以下次正常复位不会再误进烧录模式。

### 4. 双击 RESET 为什么也能进烧录模式

按键复位会清掉 GPREGRET，所以 bootloader 改用 **RAM** 做标记：手册 §5.3.6.8 注明 RAM 从不被复位（个别复位源下内容可能损坏），引脚复位后标记仍在。

1. 第一次按 RESET：bootloader 发现是引脚复位，在 RAM 地址 `0x20007F7C` 写入标记 `0x5A1AD5`，然后等待 500 ms。
2. 500 ms 内第二次按 RESET：bootloader 再次启动时发现标记还在，于是进入 UF2 模式。
3. 500 ms 内没按第二次：清除标记，跳到应用。

### 5. 本工程的实现：1200 波特率触发

下图是一次 `enter_bootloader.py && west flash -r uf2 ...` 的完整过程，从上往下按时间顺序：

```mermaid
sequenceDiagram
    autonumber
    actor Dev as 终端
    participant Py as enter_bootloader.py
    participant App as Zephyr 应用<br/>(0x27000)
    participant HW as nRF52840 硬件<br/>GPREGRET
    participant BL as UF2 bootloader<br/>(0xF4000)
    participant West as west flash -r uf2

    Note over App: 正常运行中：USB 归应用管<br/>电脑看到日志口 + PCM 口

    rect rgba(59, 130, 246, 0.12)
    Note over Dev,App: 阶段 1 · 电脑发出 1200 波特率触发
    Dev->>Py: 运行 enter_bootloader.py && west flash ...
    Py->>Py: 检查 XIAO-SENSE 盘：还没有
    Py->>App: 以 1200 波特率打开日志口<br/>(USB 请求 SET_LINE_CODING)
    Py->>App: 关闭串口
    end

    rect rgba(234, 88, 12, 0.12)
    Note over App,HW: 阶段 2 · 应用让位
    App->>App: audio_usb_msg_cb() 收到 LINE_CODING<br/>读到 baud == 1200
    App->>App: 延时 100 ms，先应答完这次 USB 请求
    App->>HW: nrf_power_gpregret_set(0x57)
    App->>HW: sys_reboot() → NVIC_SystemReset()
    Note over HW: 软复位：CPU、外设、GPIO 复位<br/>GPREGRET 保留 0x57<br/>USB 断开，两个串口消失
    end

    rect rgba(22, 163, 74, 0.12)
    Note over HW,BL: 阶段 3 · bootloader 接管 USB
    HW->>BL: 复位后经 MBR 进入 bootloader
    BL->>HW: 读 GPREGRET，等于 0x57
    BL->>HW: 把 GPREGRET 清零，避免下次误入
    BL-->>Py: USB 重新枚举，挂载 XIAO-SENSE 盘
    end

    loop 每 0.2 秒检查，最多 10 秒
        Py->>Py: 寻找含 INFO_UF2.TXT 的盘
    end

    alt 盘出现了
        Py-->>Dev: 等 0.5 秒挂载完成，退出码 0
        rect rgba(147, 51, 234, 0.12)
        Note over Dev,West: 阶段 4 · 烧录并启动新程序
        Dev->>West: && 继续执行 west flash
        West->>BL: 复制 zephyr.uf2 到 /Volumes/XIAO-SENSE
        BL->>BL: 把数据写入 0x27000 起的应用区
        BL->>HW: 写完后复位
        HW->>BL: 再次进入 bootloader
        BL->>BL: GPREGRET 为 0，也没有双击标记
        BL->>App: 跳转到 0x27000
        Note over App: 新程序启动<br/>日志口 + PCM 口重新出现
        end
    else 10 秒内没出现（旧程序或程序死机）
        Py-->>Dev: 退出码 1，提示双击 RESET
        Note over Dev,West: && 后面的 west flash 不会执行
    end
```

对应代码：

- [`src/usb_device.c`](src/usb_device.c)：用 `usbd_msg_register_cb()` 注册 USB 消息回调；收到 `USBD_MSG_CDC_ACM_LINE_CODING` 后用 `uart_line_ctrl_get(..., UART_LINE_CTRL_BAUD_RATE, ...)` 读波特率；等于 1200 时调度延时工作 `enter_bootloader()`：
  ```c
  nrf_power_gpregret_set(NRF_POWER, 0, 0x57);  // 给 bootloader 留暗号
  sys_reboot(SYS_REBOOT_COLD);                 // nRF 上即 NVIC_SystemReset()，属于软复位
  ```
  Zephyr 的 `sys_reboot()` 在 nRF 上只调用 `NVIC_SystemReset()`（`soc/nordic/common/reboot.c`），不会自己写 GPREGRET，所以必须由应用先写。
- [`prj.conf`](prj.conf)：`CONFIG_REBOOT=y`。
- 能这样做的前提：USB 初始化由本工程的 `usb_device.c` 自己完成（为了注册两个 CDC 口），因此可以挂载消息回调。日志口和 PCM 口任一被设为 1200 波特率都会触发。
- [`tools/enter_bootloader.py`](tools/enter_bootloader.py)：
  1. 已有带 `INFO_UF2.TXT` 的盘（内容含 nRF52840/XIAO）→ 直接退出 0；
  2. 按 VID `0x2FE3` 找到板子串口，以 1200 波特率打开再关闭；
  3. 每 0.2 秒检查一次盘，出现后再等 0.5 秒让 macOS 挂载完成，退出 0；
  4. 10 秒内没出现 → 退出 1 并提示双击 RESET；用 `&&` 串联时 `west flash` 不会执行。

为什么延时 100 ms：主机设置波特率是一个 USB 控制传输，固件要先把这次传输应答完；如果在回调里立刻复位，主机可能报 I/O 错误。为什么用 1200：这是 Arduino 和 Adafruit 生态的通用约定，正常串口工具几乎不会用这个速率。

### 6. 限制与排查

| 现象 | 原因 | 处理 |
|---|---|---|
| 脚本 10 秒后报“没有出现 XIAO-SENSE 盘” | 板上程序不含此功能（如首次烧入、回退到 `a26e56f` 及更早版本），或程序死机、USB 没起来 | 双击 RESET，然后单独运行 `west flash -r uf2 ...` |
| 脚本报“没找到 XIAO 的串口” | 线没插好、用了只能充电的线、程序没启动 | 换数据线；双击 RESET |
| 用串口工具以 1200 波特率打开日志口后，板子“消失”并出现 U 盘 | 正是本功能被触发 | 拔插 USB 或按一次 RESET，即回到原程序 |
| 想彻底绕开 bootloader | — | 用 J-Link 或 DK 的 Debug out 接 XIAO 背面的 SWD 焊盘；注意全片擦除会把出厂 UF2 bootloader 一起擦掉 |

参考：nRF52840 Product Specification v1.5 §5.3.6.8、§5.3.7.16；[Adafruit_nRF52_Bootloader](https://github.com/adafruit/Adafruit_nRF52_Bootloader)；[Zephyr XIAO BLE 板级文档](https://docs.zephyrproject.org/latest/boards/seeed/xiao_ble/doc/index.html)；本机 Zephyr `scripts/west_commands/runners/uf2.py`、`soc/nordic/common/reboot.c`。


## 实时波形显示（电脑端）

这一版只需要 **XIAO + USB-C 数据线**。烧录新固件后，USB 上会出现两个串口：

| 串口（USB 接口名） | 内容 | 用途 |
|---|---|---|
| `XIAO Audio Log` | 文本日志 | 每秒统计，调试用，可不打开 |
| `XIAO Audio PCM` | 二进制 PCM 帧 | 给 `live_waveform.py`，不要用 screen 打开 |

macOS 上一般表现为两个 `/dev/cu.usbmodem*`，编号较大的通常是 PCM 口。

第一次使用先建 Python 环境（`.venv/` 已被 Git 忽略）：

```sh
cd /Users/master/ESE5180/Final_Project/xiao_audio_node
python3 -m venv .venv
.venv/bin/pip install -r tools/requirements.txt
```

启动查看器（自动寻找 PCM 口）：

```sh
.venv/bin/python tools/live_waveform.py
```

- **连续实时、无时长限制**：开着就一直刷新，直到关窗口。程序只保留最近 10 秒波形和 30 秒响度在内存里，长时间运行内存不增长。
- **暂停/继续**：点按钮或按空格。暂停只冻结画面，后台继续接收；继续后直接回到最新声音。
- 上图：最近 1/2/5/10 秒波形，纵轴可选满幅、放大或自动。下图：最近 30 秒每 50 ms 的响度（dBFS），说话、拍手会出现明显的峰。
- 状态栏：实测采样率（近 10 秒，应接近 16000 Hz）、当前响度和峰值、丢帧计数、削波提示。
- 板子复位或拔插后，查看器会自动重连。
- 同一时间只能开一个查看器：PCM 口以独占方式打开，第二个窗口会提示串口被占用。
- 找不到口时：`.venv/bin/python tools/live_waveform.py --list` 列出串口，再用 `--port /dev/cu.usbmodemXXXX` 指定。
- 没有板子时可先用模拟数据流试界面：运行 `.venv/bin/python tools/simulate_stream.py`，把打印出的 `/dev/ttysNNN` 传给 `--port`。

### 录音截取为 WAV

- 点 **● 开始录音**（或按 `R`）开始，按钮变红并显示 `已录 / 上限` 秒数；再点一次停止。
- **最长**：默认 10 秒，可调 1–20 秒，录满自动停止并保存。录音中不能改。
- 保存位置默认是仓库里的 `recordings/`（已被 Git 忽略，不会提交），文件名如 `rec_20261112_143005_6.4s.wav`；可用 `--out-dir` 改位置。保存后路径显示在按钮下方，点 **打开录音文件夹** 可直接在 Finder 打开。
- 格式：16 kHz、16 bit、单声道标准 WAV，Mac 上双击用 QuickTime/预览即可播放。
- 录音由后台接收线程完成，暂停画面不影响录音。录音期间如有丢帧，会在原位置补静音以保持真实时长，并在保存提示里注明丢了几帧。
- 板子断开或关闭窗口时，已录部分会自动保存。

数据帧格式（小端）：`A5 5A | seq u16 | n_samples u16 | flags u16 | int16×n | CRC16`，CRC 为 CRC-16/CCITT-FALSE，覆盖 seq 到采样数据；每 100 ms 一帧、1600 个采样。详见 [src/pcm_stream.h](src/pcm_stream.h)。固件只在电脑打开 PCM 口（DTR 有效）时发送；发送队列满时丢整帧并计数，绝不阻塞麦克风采集。

## 板载麦克风统计日志（可选）

上电后固件立即开始采集，不再等待串口监视器。需要看文本统计时：

1. 找到串口：

   ```sh
   ls /dev/cu.usbmodem*
   ```

2. 用 VS Code Serial Monitor 或终端打开 **日志口**（不是 PCM 口），115200 波特率。终端示例中把设备名替换为实际值：

   ```sh
   screen /dev/cu.usbmodemXXXX 115200
   ```

3. 约每秒出现：

   ```text
   blocks=10 samples=16000 min=... max=... mean_abs=... clipped=... pcm_host=1 pcm_dropped=0
   ```

   `pcm_host=1` 表示波形查看器已连上 PCM 口；`pcm_dropped` 是设备端因发送队列满丢掉的帧数，正常应保持 0。

4. 对麦克风说话或拍手。`min/max/mean_abs` 应随声音变化；`clipped` 是接近满幅的样本数，持续较大说明可能过载。`mean_abs` 是数字幅度，不是校准后的分贝。
5. 本版本不接收串口命令，串口只输出统计；停止采集可复位/断电。读取出错后停止，不自动重试，日志提示复位。

`blocks` 是启动以来累计块数，`samples` 与幅度统计对应本次十块窗口。目标每块 100ms；实际采样时钟要在后续音频导出时核对。打开串口后如果持续全零、值完全不变或报错，不要据此认为麦克风已验证成功。

离开 `screen`：Ctrl-A，K，Y。串口监视器一次只用一个，避免争抢端口。

## 硬件连接基准

<img src="docs/assets/wiring.png" alt="XIAO Sense、MAX98357A、扬声器与独立 5V 电源接线图">

图中 I²S 与功放连接是后续播放的硬件方案；当前固件仍只采集麦克风并输出统计。交互网页中的引脚位置以 Adafruit #3006 为参考，收到其他模块时按实物丝印核对。

板载麦克风已经在板内连接：P1.00 为时钟，P0.16 为数据，P1.10 为电源使能；无需外接麦克风。overlay 启用了对应电源。

未来加入 MAX98357A 和扬声器时按下表接线；当前固件尚不输出 I²S：

| 起点 | 终点 |
|---|---|
| XIAO D8 / P1.13 | MAX98357A BCLK |
| XIAO D9 / P1.14 | MAX98357A LRC / WS |
| XIAO D10 / P1.15 | MAX98357A DIN |
| XIAO GND | MAX98357A GND，与外部电源负极共地 |
| 外部稳压 +5V，建议 2A 电源 | MAX98357A VIN |
| MAX98357A OUT+ / OUT− | 4Ω / 3W 扬声器正极 / 负极 |

XIAO 从电脑 USB-C 供电；外部 +5V 只接功放，不接已插电脑 USB 的 XIAO 5V 排针。扬声器 OUT− 不能接 GND。Adafruit #3006 的 GAIN/SD 可采用其默认悬空配置，其他厂家模块要核对默认电路。

板级 SPI2 已关闭，给未来 D8/D9/D10 I²S 留出引脚。后续还需要加入 I²S pinctrl、设备树和播放任务。

## 后续实施顺序

1. 在板上确认麦克风统计有响应，并用实时波形确认说话/拍手有波形。
2. 在波形工具中截取片段保存 WAV 并回放，确认采样率和音质。
3. 独立验证 MAX98357A 的 I²S 播放。
4. 分离采集、传输与播放/控制任务，用串口模拟内部命令。
5. 与队友约定 BLE 服务、分包、状态回执，再加入 gateway 转发和电脑识别。
6. 先用本地预存提示音和播放编号完成闭环，再评估持续录音或音频下行。

上行音频不能只剩幅度统计。当前 USB 串流在块释放前把 PCM 复制进发送队列；后续 BLE 传输沿用同样的“释放前复制、队列满丢帧计数”规则，帧格式可直接复用。

## 每版代码的 Git 管理

在 VS Code Source Control 操作，或在该仓库终端运行：

```sh
cd /Users/master/ESE5180/Final_Project/xiao_audio_node
git status
git diff
git add src/main.c
git commit -m "Describe the audio-node change"
git push origin main
```

`git add` 按实际修改文件调整；不要提交 `build/`、真实录音或本地凭据。提交前完成对应阶段的编译/必要验证；只有 `git push` 成功才代表已同步 GitHub。

## 环境与许可

起步环境：west 1.5.0；本机 Zephyr VERSION 为 4.4.99，提交 `e73274a268e1e94c63961a0c28211e41fbf07bd4`。不同 NCS/Zephyr 版本的 USB 配置可能不同；本工程尚未验证队友的 NCS 3.4.0 环境。

源码按 Apache-2.0 使用，保留 Zephyr 示例的原版权声明，见 [LICENSE](LICENSE)。
