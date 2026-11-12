# ESE5180 XIAO Sense 音频节点

护理房间项目的独立 Zephyr 应用。硬件为 **Seeed Studio XIAO nRF52840 Sense，非 Plus**。

**[打开公开交互接线图 →](https://ese5180-audio-wiring.affablejellyfish1.chatgpt.site/wiring.html)**

点击即可进入已部署网页，任何人均可访问，无需 ChatGPT 账号、登录、下载或输入命令。平台会将 `/wiring.html` 自动简化为 `/wiring`，不影响访问和交互。

当前版本是从 Zephyr `samples/drivers/audio/dmic` 整理出的板载麦克风起步模板：打开 USB 串口后持续采集单声道 PCM，约每秒输出一次信号统计。它用于确认麦克风有数据、说话时数值会变化；尚未实现音频文件导出、语音识别、BLE 音频上传或 I²S 扬声器播放。

## 当前与后续功能

| 功能 | 状态 |
|---|---|
| Sense 板载麦克风供电与 PDM 设备配置 | 已配置 |
| 目标 16kHz / 16bit / 单声道采集 | 已实现，需硬件确认实际声音与采样率 |
| USB CDC 串口输出 min/max/mean_abs/clipped | 已实现 |
| 小块内存池，读取后及时释放 | 已实现 |
| USB 原始音频导出与电脑回放 | 待开发 |
| 独立录音、传输、指令和播放任务 | 待开发；当前采集运行在 Zephyr main 线程 |
| BLE → gateway → 电脑识别 | 待开发，协议需与队友约定 |
| 电脑指令 → gateway → XIAO 播放提示音 | 待开发 |

2026-11-11 已在本机完成干净编译，生成 UF2。Flash 使用 62836 B，RAM 使用 43640 B；见 [构建记录](docs/verification.md)。真实采集与声学效果仍需在板上测试。原窗帘/电机应用已取消。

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
├── src/main.c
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

编译成功后，双击 XIAO 的 RESET，等 `XIAO-SENSE` 启动盘出现，再运行：

```sh
source /Users/master/zephyrproject/.venv/bin/activate
cd /Users/master/zephyrproject/zephyr

west flash -r uf2 \
  -d /Users/master/ESE5180/Final_Project/xiao_audio_node/build
```

构建输出为 `build/zephyr/zephyr.uf2`。明确指定 `-r uf2`，不用外部烧录器。

## 板载麦克风测试

这一版只需要 **XIAO + USB-C 数据线**。功放和扬声器可暂不供电。

1. 烧录完成后，找到应用串口：

   ```sh
   ls /dev/cu.usbmodem*
   ```

2. 用 VS Code Serial Monitor 或终端打开匹配串口，115200 波特率，DTR 置为启用。固件等待 DTR 后才开始采集。终端示例中把设备名替换为实际值：

   ```sh
   screen /dev/cu.usbmodemXXXX 115200
   ```

3. 观察启动信息，随后约每秒出现：

   ```text
   blocks=10 samples=16000 min=... max=... mean_abs=... clipped=...
   ```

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

1. 在板上确认麦克风统计有响应。
2. 导出 PCM，在电脑生成 WAV 并回放，确认采样率和音质。
3. 独立验证 MAX98357A 的 I²S 播放。
4. 分离采集、传输与播放/控制任务，用串口模拟内部命令。
5. 与队友约定 BLE 服务、分包、状态回执，再加入 gateway 转发和电脑识别。
6. 先用本地预存提示音和播放编号完成闭环，再评估持续录音或音频下行。

上行音频不能只剩幅度统计。第一版目前有完整 PCM 输入，但处理完就释放；后续传输必须在释放前复制，或通过明确的所有权转移机制交给消费者。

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
