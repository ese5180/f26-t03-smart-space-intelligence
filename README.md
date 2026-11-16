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

原理：`GPREGRET`（POWER 0x51C）是保持寄存器，软复位不清零、引脚复位会清零（nRF52840 PS v1.5 §5.3.6.8、§5.3.7.16）；Seeed 预装的 Adafruit nRF52 UF2 bootloader 启动时读到 0x57（`DFU_MAGIC_UF2_RESET`）即进入 UF2 模式。双击 RESET 则是 bootloader 在 RAM 中做标记实现的。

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
