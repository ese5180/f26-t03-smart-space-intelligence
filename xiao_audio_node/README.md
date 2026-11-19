# ESE5180 XIAO Sense 音频节点

护理房间项目的独立 Zephyr 应用。硬件为 **Seeed Studio XIAO nRF52840 Sense，非 Plus**。

**[打开公开交互接线图 →](https://ese5180-audio-wiring.affablejellyfish1.chatgpt.site/wiring.html)**

点击即可进入已部署网页，任何人均可访问，无需 ChatGPT 账号、登录、下载或输入命令。平台会将 `/wiring.html` 自动简化为 `/wiring`，不影响访问和交互。

当前版本基于 Zephyr `samples/drivers/audio/dmic` 的板载麦克风模板：上电即持续采集单声道 PCM，USB 上出现两个串口——日志口约每秒输出一次信号统计，PCM 口实时输出原始音频帧，电脑运行 [`tools/live_waveform.py`](tools/live_waveform.py) 即可连续看到实时波形（不用听声音）。界面里的录音按钮可截取最长 20 秒的片段保存为 WAV，用于回放核对音质。扬声器测试：在查看器里点按钮（或运行 `tools/play_tone.py`），板子通过 D8/D9/D10 的 I²S 让 MAX98357A 播放 1 kHz 测试音或提示音，已接功放和扬声器实测能正常发声。尚未实现语音识别和 BLE 音频上传。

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
| I²S 扬声器测试：PCM 口收到 `T`/`C` 播放 1 kHz 1 秒 / 四音提示音，采集不中断 | 已实现，已接 MAX98357A + 扬声器上板实测，能正常发声 |
| 独立录音、传输、指令和播放任务 | 部分：播放已是独立线程；采集仍运行在 Zephyr main 线程 |
| BLE → gateway → 电脑识别 | 待开发，协议需与队友约定 |
| 电脑指令 → gateway → XIAO 播放提示音 | 待开发 |
| 外壳：3D 打印底壳 + 盖板，另有激光切割亚克力盖板 | 设计完成，打印文件已生成；待 RPL 打印，扬声器安装孔距待实测，见[外壳](#外壳) |

2026-11-19 加入 I²S 扬声器测试后已完成干净编译，无警告。Flash 使用 77548 B，RAM 使用 71968 B；见[验证记录](docs/verification.md)。麦克风采集、PCM 串流和扬声器发声都已上板验证。原窗帘/电机应用已取消。

## 本地与 GitHub

- GitHub：<https://github.com/master869/ese5180-audio-node>（私有）。
- 本地唯一开发目录：`/Users/master/ESE5180/Final_Project/xiao_audio_node`。
- VS Code 直接打开这个文件夹。不要继续修改旧电机工程来开发音频。
- 需求、清单、供电和完整对接说明：[docs/handoff.md](docs/handoff.md)。
- 在线交互接线图：[直接打开公开网站](https://ese5180-audio-wiring.affablejellyfish1.chatgpt.site/wiring.html)，支持点击/悬停高亮导线，无需登录。
- 网页源码：[docs/wiring.html](docs/wiring.html)；[部署与更新记录](docs/site-hosting.md)。
- 静态接线图：[PNG](docs/assets/wiring.png) · [SVG](docs/assets/wiring.svg)。
- 模板来源与改动：[docs/template-origin.md](docs/template-origin.md)。
- 外壳 3D 模型（下载后用浏览器打开）：[docs/enclosure/enclosure-model.html](docs/enclosure/enclosure-model.html)；打印提交说明：[docs/enclosure/print/README.md](docs/enclosure/print/README.md)。

## 文件结构

```text
xiao_audio_node/
├── CMakeLists.txt
├── prj.conf
├── boards/xiao_ble_nrf52840_sense.overlay
├── src/
│   ├── main.c          # 采集循环、统计日志
│   ├── pcm_stream.c/.h # PCM 帧格式与第二串口发送；接收电脑发来的命令字节
│   ├── speaker.c/.h    # I²S → MAX98357A 扬声器测试音
│   └── usb_device.c    # 注册两个 USB 串口；1200 波特率触发进 bootloader
├── tools/
│   ├── live_waveform.py   # 电脑端实时波形 + 录音存 WAV + 扬声器测试按钮
│   ├── play_tone.py       # 命令行触发扬声器测试音（不开查看器时用）
│   ├── simulate_stream.py # 无硬件时的模拟 PCM 串口
│   ├── enter_bootloader.py # 1200 波特率触发，免按 RESET 进入 UF2 烧录模式
│   └── requirements.txt
├── docs/
│   ├── handoff.md
│   ├── template-origin.md
│   ├── verification.md
│   ├── site-hosting.md
│   ├── wiring.html
│   ├── assets/
│   │   ├── wiring.png
│   │   └── wiring.svg
│   └── enclosure/
│       ├── enclosure-model.html # 可旋转的外壳 3D 模型：零件位置、接线、开口
│       ├── cad/
│       │   ├── build_enclosure.py # 参数化生成 STL 和 DXF
│       │   └── requirements.txt
│       └── print/
│           ├── README.md                       # RPL 提交说明、邮件模板、装配用料
│           ├── zhaiwy_ESE5180_Base.STL         # 底壳
│           ├── zhaiwy_ESE5180_Lid.STL          # 盖板
│           └── zhaiwy_ESE5180_LaserLid_mm.dxf  # 激光切割亚克力盖板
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
- **Windows**：脚本只认 macOS 和 Linux 上挂载的 UF2 盘，这个流程没在 Windows 上测过。Windows 上照样运行 `enter_bootloader.py`，触发会发出去，板子会出现一个 `XIAO-SENSE` 盘。脚本等不到盘会报错退出，这个报错可以忽略，然后手动把 `build/zephyr/zephyr.uf2` 拷进那个盘。拷完板子会自动重启，运行新程序。

### 装进外壳后：按不到 RESET

XIAO 在外壳里是翻面装的，RESET 键朝下，外壳上也没开 RESET 孔。下面"需要双击 RESET 的情况"在外壳里做不了，**只能开盖把 XIAO 取出来**。所以只要节点装在外壳里，任何要刷进去的固件都必须遵守：

1. **保留 `src/usb_device.c` 和两个 USB 串口**，包括 `prj.conf` 里的 `CONFIG_USB_DEVICE_STACK_NEXT`、`CONFIG_USBD_CDC_ACM_CLASS`，以及 overlay 里的两个 CDC-ACM 节点。1200 波特率触发靠的就是它们。
2. **在 USB 起来之前不能阻塞或崩溃。** 启动早期的死循环、断言失败、硬件错误，都会让下一次触发收不到。新外设的初始化失败时，要像 `speaker_init()` 那样记一条日志后继续运行，不要让 `main` 返回或卡住。
3. **长时间运行的任务不能占满 CPU。** 触发要靠 USB 的工作队列处理，优先级更高的线程长期忙等，会让触发没反应。
4. **每次刷完新固件，先确认还能免按 RESET 进烧录模式**（跑一次 `enter_bootloader.py`，看到盘出现再拔插或重烧），再去测新功能。

真的进不去时还有一条不用拆板的路：开盖后 XIAO 背面朝上，背面的 SWD 焊盘可以接 J-Link 或 nRF DK 的 Debug out 直接烧，见[限制与排查](#6-限制与排查)最后一行。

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
| 脚本 10 秒后报“没有出现 XIAO-SENSE 盘” | 板上程序不含此功能（如首次烧入、回退到 `a26e56f` 及更早版本），或程序死机、USB 没起来；在 Windows 上则是脚本认不出盘 | 双击 RESET，然后单独运行 `west flash -r uf2 ...`（装在外壳里时要先开盖，见[装进外壳后](#装进外壳后按不到-reset)）；Windows 上看盘是否已经出现，出现了就手动拷 UF2 |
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

### 扬声器测试（I²S → MAX98357A）

按[硬件连接基准](#硬件连接基准)接好功放和扬声器，然后任选一种方式触发：

- **查看器里**：点 **♪ 1 kHz 1 秒**（或按 `T`）、**♪ 提示音**（或按 `C`）。
- **不开查看器时**（查看器独占 PCM 口，两者不能同时用）：

  ```sh
  .venv/bin/python tools/play_tone.py          # 1 kHz 1 秒
  .venv/bin/python tools/play_tone.py chime    # C5-E5-G5-C6 提示音
  ```

| 命令字节 | 声音 |
|---|---|
| `T` | 1 kHz 正弦 1 秒 |
| `C` | C5、E5、G5 各 200 ms，C6 400 ms |

- 原理：电脑往 PCM 口写一个字节，固件在 USB 接收回调里识别后交给播放线程；I²S 输出 16 kHz / 16 bit，左右两个声道放同一个采样，功放选哪个声道都有声。幅度为满量程的 25%（−12 dBFS），每个音头尾各 5 ms 渐入渐出，避免爆音。
- **播放时麦克风不停**，所以可以把板载麦克风当示波器用：点按钮时波形上应出现约 1 秒的正弦（1 kHz 时每毫秒一个周期），响度图会冒出一段平台；同时录音存 WAV，就能用 FFT 核对频率。
- 日志口每播放一次会输出两行；`51 blocks` 是 50 块声音加 1 块收尾静音：

  ```text
  <inf> speaker: Speaker: playing 1 kHz tone, 1 s (#1)
  <inf> speaker: Played 1 kHz tone, 1 s: 51 blocks of 20 ms in 1034 ms
  ```

  播放中再发命令会被忽略，日志口提示 `Speaker busy`。
- **没声音时的排查**（不用逻辑分析仪）：
  1. 日志里有 `Played ...` 说明固件已把数据送进 I²S；如果有 `I2S ... failed`，问题在固件侧。
  2. 万用表直流档测 D8（BCLK）对 GND：播放的 1 秒内约 1.6 V（50% 占空比方波的平均值），空闲时 0 V。D9（LRC）同理。可以用 `play_tone.py tone --repeat 5` 连续播放，方便读数。
  3. 测功放 VIN 是否为 5 V、GND 是否与 XIAO 共地；SD 引脚电压接近 0 V 表示功放处于关断状态。
  4. 喇叭接在 OUT+ / OUT− 两端，OUT− 不接 GND。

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
5. 日志口不接收命令，只输出统计（扬声器命令走 PCM 口，见[扬声器测试](#扬声器测试i²s--max98357a)）；停止采集可复位/断电。读取出错后停止，不自动重试，日志提示复位。

`blocks` 是启动以来累计块数，`samples` 与幅度统计对应本次十块窗口。目标每块 100ms；实际采样时钟要在后续音频导出时核对。打开串口后如果持续全零、值完全不变或报错，不要据此认为麦克风已验证成功。

离开 `screen`：Ctrl-A，K，Y。串口监视器一次只用一个，避免争抢端口。

## 硬件连接基准

<img src="docs/assets/wiring.png" alt="XIAO Sense、MAX98357A、扬声器与独立 5V 电源接线图">

图中 I²S 与功放连接已由当前固件使用（扬声器测试）。交互网页中的引脚位置以 Adafruit #3006 为参考，收到其他模块时按实物丝印核对。

板载麦克风已经在板内连接：P1.00 为时钟，P0.16 为数据，P1.10 为电源使能；无需外接麦克风。overlay 启用了对应电源。

MAX98357A 和扬声器按下表接线：

| 起点 | 终点 |
|---|---|
| XIAO D8 / P1.13 | MAX98357A BCLK |
| XIAO D9 / P1.14 | MAX98357A LRC / WS |
| XIAO D10 / P1.15 | MAX98357A DIN |
| XIAO GND | MAX98357A GND，与外部电源负极共地 |
| 外部稳压 +5V，建议 2A 电源 | MAX98357A VIN |
| MAX98357A OUT+ / OUT− | 4Ω / 3W 扬声器正极 / 负极 |

XIAO 从电脑 USB-C 供电；外部 +5V 只接功放，不接已插电脑 USB 的 XIAO 5V 排针。扬声器 OUT− 不能接 GND。Adafruit #3006 的 GAIN/SD 可采用其默认悬空配置，其他厂家模块要核对默认电路。

D8/D9/D10 默认是板级 SPI2 的引脚，overlay 已关闭 SPI2，并把这三个脚分给 I2S0（SCK=P1.13，LRCK=P1.14，SDOUT=P1.15，不输出 MCK）。麦克风用的是 PDM 外设和板内引脚，和 I²S 互不占用。

桌面实测（2026-11-19）时，功放的 5V 由 USB-C PD 诱骗板提供：诱骗板用 C-C 线插在 Mac 上，DIP 开关 1 拨到下方（远离 ON 一侧）、2 和 3 任意，即 5V 档。接功放前先用万用表确认端子输出约 5V，并核对端子的 + / −。XIAO 的 GND 必须和功放 GND、诱骗板 − 接在一起（面包板同一列）。I²S 信号以 XIAO 的地为参考，这根线就是信号电流的回路。

装进外壳后改由 USB-C PD 诱骗板统一供电，见下一节。

## 外壳

四个部件装进一个 86 × 42 × 38 mm 的盒子（底壳 36 mm + 盖板 2 mm），用 PLA 3D 打印。

- **3D 模型**：[docs/enclosure/enclosure-model.html](docs/enclosure/enclosure-model.html)，用浏览器打开，可以用鼠标旋转。点零件或开口能看尺寸和说明，也可以打开盖板、切换使用姿态。
- **打印文件**：[docs/enclosure/print/](docs/enclosure/print/)，里面的 README 写了 RPL 的提交规定、邮件模板、打印参数和装配用料。
- **参数化源文件**：[docs/enclosure/cad/build_enclosure.py](docs/enclosure/cad/build_enclosure.py)。改尺寸后重新生成 STL 和 DXF：

  ```sh
  pip install -r docs/enclosure/cad/requirements.txt
  python docs/enclosure/cad/build_enclosure.py --pennkey zhaiwy --out docs/enclosure/print
  ```

布局：

- **XIAO 翻面放**，元件面朝下，麦克风正对底板上的 Ø2.2 mm 收音孔，中间垫一块打了孔的 2 mm 泡棉。功放和诱骗板正面朝上。
- **扬声器**装在盖板内侧，盖板上开出声孔。
- **使用时盒子侧放**：底板（麦克风孔）朝前，盖板（出声孔）朝后，避免扬声器的声音直接灌进麦克风。
- **开口 A**：电源 USB-C，接 PD 充电头或 5V 适配器。**开口 B**：XIAO 的 USB-C，刷机和看串口用，是开到底边的 U 形槽。

装进外壳后的供电：

| 起点 | 终点 |
|---|---|
| 诱骗板 5V | MAX98357A VIN |
| 诱骗板 5V | 肖特基二极管（1N5819 / SS14）→ XIAO 5V 脚，色环（阴极）朝 XIAO |
| 诱骗板 GND | MAX98357A GND、XIAO GND |

- 诱骗板的 DIP 开关设成 5V，装之前先用万用表确认输出是 5V。
- 二极管防止插电脑刷机时，电脑的 VBUS 倒灌进诱骗板。I²S 三根线和桌面调试时一样。

待确认：扬声器安装孔距现在用的是估计值 62 × 22 mm。实测后改 `build_enclosure.py` 里的 `SPK_HOLES`，然后重新生成。

## 后续实施顺序

1. 在板上确认麦克风统计有响应，并用实时波形确认说话/拍手有波形（已完成）。
2. 在波形工具中截取片段保存 WAV 并回放，确认采样率和音质。
3. ~~独立验证 MAX98357A 的 I²S 播放~~：已完成，接功放和扬声器后能正常发声。可选：录一段麦克风回录的 WAV 做 FFT，核对 1 kHz 频率。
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
