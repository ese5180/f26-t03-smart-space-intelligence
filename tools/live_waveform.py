#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Live waveform viewer for the XIAO Sense audio node.

Reads binary PCM frames from the board's second USB serial port ("XIAO Audio
PCM") and shows a scrolling waveform plus a loudness history. Runs until the
window is closed; Pause only freezes the picture while data keeps arriving in
the background, so Resume jumps straight back to live audio.

Frame format (little-endian), matching src/pcm_stream.h:
    A5 5A | seq u16 | n_samples u16 | flags u16 | int16 * n | crc16 u16
CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF) covers seq..samples.

Usage:
    .venv/bin/python tools/live_waveform.py            # auto-detect the port
    .venv/bin/python tools/live_waveform.py --port /dev/cu.usbmodem1103
"""

from __future__ import annotations

import argparse
import binascii
import collections
import struct
import sys
import threading
import time

import numpy as np
import serial
from serial.tools import list_ports

SAMPLE_RATE = 16000
SYNC = b"\xA5\x5A"
HEADER = struct.Struct("<HHH")  # seq, n_samples, flags (after the sync bytes)
HEADER_SIZE = 2 + HEADER.size
CRC_SIZE = 2
MAX_SAMPLES_PER_FRAME = 8000  # sanity bound; firmware sends 1600
FLAG_GAP = 0x0001
ZEPHYR_VID = 0x2FE3

DISPLAY_HISTORY_S = 10  # longest selectable waveform window
LEVEL_BLOCK = 800  # 50 ms per loudness point
LEVEL_HISTORY_S = 30
RATE_WINDOW_S = 10.0


# --------------------------------------------------------------------------
# Frame parsing
# --------------------------------------------------------------------------


def crc16_ccitt_false(data: bytes) -> int:
    return binascii.crc_hqx(data, 0xFFFF)


class FrameParser:
    """Turns a raw byte stream into (seq, flags, samples) frames.

    Re-synchronises on the A5 5A marker and rejects frames with a bad CRC, so
    it recovers from joining mid-frame or from corrupted bytes.
    """

    def __init__(self) -> None:
        self._buf = bytearray()
        self.crc_errors = 0
        self.skipped_bytes = 0

    def feed(self, data: bytes) -> list[tuple[int, int, np.ndarray]]:
        self._buf += data
        frames = []
        buf = self._buf
        while True:
            start = buf.find(SYNC)
            if start < 0:
                # Keep a trailing A5 in case the 5A arrives in the next read.
                keep = 1 if buf.endswith(SYNC[:1]) else 0
                self.skipped_bytes += len(buf) - keep
                del buf[: len(buf) - keep]
                break
            if start:
                self.skipped_bytes += start
                del buf[:start]
            if len(buf) < HEADER_SIZE:
                break
            seq, count, flags = HEADER.unpack_from(buf, 2)
            if count == 0 or count > MAX_SAMPLES_PER_FRAME:
                self.skipped_bytes += 1
                del buf[:1]
                continue
            total = HEADER_SIZE + 2 * count + CRC_SIZE
            if len(buf) < total:
                break
            body = bytes(buf[2 : total - CRC_SIZE])
            (crc,) = struct.unpack_from("<H", buf, total - CRC_SIZE)
            if crc16_ccitt_false(body) != crc:
                # Probably a false sync inside audio data; slide forward.
                self.crc_errors += 1
                self.skipped_bytes += 1
                del buf[:1]
                continue
            samples = np.frombuffer(body, dtype="<i2", offset=HEADER.size).copy()
            frames.append((seq, flags, samples))
            del buf[:total]
        return frames


# --------------------------------------------------------------------------
# Shared state between the serial thread and the GUI
# --------------------------------------------------------------------------


class AudioState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.wave = np.zeros(DISPLAY_HISTORY_S * SAMPLE_RATE, dtype=np.int16)
        self.wave_pos = 0  # total samples written (also ring index source)
        self.level_db = collections.deque(
            [float("nan")] * (LEVEL_HISTORY_S * SAMPLE_RATE // LEVEL_BLOCK),
            maxlen=LEVEL_HISTORY_S * SAMPLE_RATE // LEVEL_BLOCK,
        )
        self._level_acc = np.zeros(0, dtype=np.int16)
        self.frames = 0
        self.lost_frames = 0
        self.device_gap_flags = 0
        self.last_seq: int | None = None
        # (time, received + lost samples) so frame loss doesn't skew the rate.
        self.sample_clock = 0
        self.rate_marks: collections.deque[tuple[float, int]] = collections.deque()
        self.peak_recent = 0
        self.status = "等待连接…"
        self.port = ""
        self.connected = False

    def reset_session(self) -> None:
        with self.lock:
            self.last_seq = None
            self.rate_marks.clear()

    def add_frame(self, seq: int, flags: int, samples: np.ndarray) -> None:
        now = time.monotonic()
        with self.lock:
            if self.last_seq is not None:
                missing = (seq - self.last_seq - 1) & 0xFFFF
                if missing and missing < 0x8000:
                    self.lost_frames += missing
                    self.sample_clock += missing * len(samples)
            self.last_seq = seq
            if flags & FLAG_GAP:
                self.device_gap_flags += 1
            self.frames += 1

            n = len(samples)
            size = len(self.wave)
            idx = (self.wave_pos + np.arange(n)) % size
            self.wave[idx] = samples
            self.wave_pos += n

            acc = np.concatenate((self._level_acc, samples))
            whole = len(acc) // LEVEL_BLOCK * LEVEL_BLOCK
            for block in acc[:whole].reshape(-1, LEVEL_BLOCK):
                rms = float(np.sqrt(np.mean(block.astype(np.float64) ** 2)))
                self.level_db.append(20 * np.log10(max(rms, 1.0) / 32768.0))
            self._level_acc = acc[whole:]

            self.peak_recent = int(np.max(np.abs(samples.astype(np.int32))))
            self.sample_clock += n
            self.rate_marks.append((now, self.sample_clock))
            while self.rate_marks and now - self.rate_marks[0][0] > RATE_WINDOW_S:
                self.rate_marks.popleft()

    def measured_rate(self) -> float | None:
        with self.lock:
            if len(self.rate_marks) < 2:
                return None
            (t0, n0), (t1, n1) = self.rate_marks[0], self.rate_marks[-1]
        if t1 - t0 < 2.0:
            return None
        return (n1 - n0) / (t1 - t0)

    def snapshot(self, seconds: float) -> np.ndarray:
        count = int(seconds * SAMPLE_RATE)
        with self.lock:
            size = len(self.wave)
            end = self.wave_pos % size
            idx = (end - count + np.arange(count)) % size
            return self.wave[idx].copy()


# --------------------------------------------------------------------------
# Serial reader thread
# --------------------------------------------------------------------------


def candidate_ports() -> list[str]:
    """Board ports first, the one labelled PCM (if the OS reports it) first."""
    ports = [p for p in list_ports.comports() if p.vid == ZEPHYR_VID]
    if not ports:
        ports = [p for p in list_ports.comports() if "usbmodem" in p.device]
    # The PCM port is the board's second CDC interface, so on macOS it is
    # usually the higher-numbered usbmodem node; try that first.
    ports.sort(key=lambda p: p.device, reverse=True)
    ports.sort(key=lambda p: "PCM" not in (p.interface or ""))
    return [p.device for p in ports]


def open_and_probe(device: str, parser: FrameParser, timeout_s: float = 1.5):
    """Open a port and return it if valid PCM frames arrive, else None."""
    try:
        # pyserial asserts DTR on open; the firmware only streams while DTR is set.
        ser = serial.Serial(device, baudrate=115200, timeout=0.1)
    except (serial.SerialException, OSError):
        return None, []
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            data = ser.read(4096)
        except (serial.SerialException, OSError):
            break
        frames = parser.feed(data)
        if frames:
            return ser, frames
    ser.close()
    return None, []


class SerialReader(threading.Thread):
    def __init__(self, state: AudioState, port: str | None) -> None:
        super().__init__(daemon=True)
        self.state = state
        self.port = port
        self.stop_event = threading.Event()

    def _connect(self):
        devices = [self.port] if self.port else candidate_ports()
        if not devices:
            self.state.status = "未找到开发板串口（检查 USB 线 / 是否已烧录新固件）"
            return None, None, []
        self.state.status = "正在查找 PCM 串口：" + ", ".join(devices)
        for device in devices:
            parser = FrameParser()
            ser, frames = open_and_probe(device, parser)
            if ser is not None:
                return ser, parser, frames
        self.state.status = (
            "串口已找到，但没有收到 PCM 帧：" + ", ".join(devices)
            + "（关闭占用该口的其他串口工具后会自动重试）"
        )
        return None, None, []

    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                ser, parser, frames = self._connect()
            except Exception as exc:  # keep the thread alive; retry
                self.state.status = f"打开串口出错：{exc}，1 秒后重试"
                ser = None
            if ser is None:
                self.stop_event.wait(1.0)
                continue
            self.state.reset_session()
            self.state.port = ser.port
            self.state.connected = True
            self.state.status = f"已连接 {ser.port}"
            for frame in frames:
                self.state.add_frame(*frame)
            try:
                while not self.stop_event.is_set():
                    data = ser.read(max(ser.in_waiting, 1024))
                    for frame in parser.feed(data):
                        self.state.add_frame(*frame)
            except (serial.SerialException, OSError) as exc:
                self.state.status = f"连接断开：{exc}，正在重连…"
            finally:
                self.state.connected = False
                try:
                    ser.close()
                except Exception:
                    pass


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------


def build_window(state: AudioState):
    import pyqtgraph as pg
    from PyQt6 import QtCore, QtGui, QtWidgets

    pg.setConfigOptions(antialias=False, background="w", foreground="k")

    class Window(QtWidgets.QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle("XIAO Sense 实时音频波形")
            self.resize(1100, 680)
            self.paused = False

            central = QtWidgets.QWidget()
            layout = QtWidgets.QVBoxLayout(central)
            self.setCentralWidget(central)

            controls = QtWidgets.QHBoxLayout()
            self.pause_btn = QtWidgets.QPushButton("暂停 (空格)")
            self.pause_btn.setCheckable(True)
            self.pause_btn.toggled.connect(self.set_paused)
            controls.addWidget(self.pause_btn)

            controls.addWidget(QtWidgets.QLabel("显示时长"))
            self.window_box = QtWidgets.QComboBox()
            for s in (1, 2, 5, 10):
                self.window_box.addItem(f"{s} 秒", s)
            self.window_box.setCurrentIndex(1)
            controls.addWidget(self.window_box)

            controls.addWidget(QtWidgets.QLabel("纵轴"))
            self.scale_box = QtWidgets.QComboBox()
            for label, value in (("自动", 0), ("±32768 满幅", 32768), ("±8192", 8192),
                                 ("±2048", 2048), ("±512", 512)):
                self.scale_box.addItem(label, value)
            self.scale_box.setCurrentIndex(1)
            controls.addWidget(self.scale_box)
            controls.addStretch(1)
            layout.addLayout(controls)

            self.wave_plot = pg.PlotWidget(title="波形（最新在右侧）")
            self.wave_plot.setLabel("bottom", "时间", units="s")
            self.wave_plot.setLabel("left", "幅度 (int16)")
            self.wave_plot.showGrid(x=True, y=True, alpha=0.3)
            self.wave_plot.setDownsampling(auto=True, mode="peak")
            self.wave_plot.setClipToView(True)
            self.wave_plot.setMouseEnabled(x=False, y=False)
            self.wave_curve = self.wave_plot.plot(pen=pg.mkPen("#1f5fbf", width=1))
            layout.addWidget(self.wave_plot, stretch=3)

            self.level_plot = pg.PlotWidget(title="响度历史（每 50 ms 的 RMS，dBFS）")
            self.level_plot.setLabel("bottom", "时间", units="s")
            self.level_plot.setLabel("left", "dBFS")
            self.level_plot.showGrid(x=True, y=True, alpha=0.3)
            self.level_plot.setYRange(-90, 0)
            self.level_plot.setXRange(-LEVEL_HISTORY_S, 0)
            self.level_plot.setMouseEnabled(x=False, y=False)
            self.level_curve = self.level_plot.plot(pen=pg.mkPen("#c2410c", width=1.5))
            self.level_x = (np.arange(len(state.level_db)) - len(state.level_db) + 1) * (
                LEVEL_BLOCK / SAMPLE_RATE)
            layout.addWidget(self.level_plot, stretch=2)

            self.status = QtWidgets.QLabel()
            self.status.setTextInteractionFlags(
                QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(self.status)

            QtGui.QShortcut(QtGui.QKeySequence("Space"), self,
                            activated=self.pause_btn.toggle)

            self.timer = QtCore.QTimer(self)
            self.timer.timeout.connect(self.refresh)
            self.timer.start(33)

        def set_paused(self, paused: bool) -> None:
            self.paused = paused
            self.pause_btn.setText("继续 (空格)" if paused else "暂停 (空格)")

        def refresh(self) -> None:
            if not self.paused:
                seconds = self.window_box.currentData()
                wave = state.snapshot(seconds)
                x = (np.arange(len(wave)) - len(wave)) / SAMPLE_RATE
                self.wave_curve.setData(x, wave)
                self.wave_plot.setXRange(-seconds, 0, padding=0)
                scale = self.scale_box.currentData()
                if scale:
                    self.wave_plot.setYRange(-scale, scale, padding=0)
                else:
                    self.wave_plot.enableAutoRange(axis="y")
                with state.lock:
                    levels = np.fromiter(state.level_db, dtype=float)
                self.level_curve.setData(self.level_x, levels, connect="finite")
            self.status.setText(self.status_text())

        def status_text(self) -> str:
            rate = state.measured_rate()
            rate_text = f"{rate:,.0f} Hz" if rate else "统计中…"
            with state.lock:
                lost, gaps, frames = state.lost_frames, state.device_gap_flags, state.frames
                peak = state.peak_recent
                level = state.level_db[-1]
            level_text = "—" if np.isnan(level) else f"{level:.1f}"
            parts = [
                state.status if not state.connected else f"● 已连接 {state.port}",
                f"实测采样率 {rate_text}（近 {RATE_WINDOW_S:.0f} 秒）",
                f"当前响度 {level_text} dBFS，峰值 {peak}",
                f"已收 {frames} 帧，丢帧 {lost}（设备报告 {gaps} 次）",
            ]
            if peak >= 32760:
                parts.append("⚠ 削波")
            if self.paused:
                parts.insert(0, "⏸ 已暂停显示（后台仍在接收）")
            return "   |   ".join(parts)

        def closeEvent(self, event) -> None:  # noqa: N802 (Qt API name)
            self.timer.stop()
            super().closeEvent(event)

    return Window


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", help="PCM serial port, e.g. /dev/cu.usbmodem1103 "
                                   "(default: auto-detect)")
    ap.add_argument("--list", action="store_true", help="list serial ports and exit")
    args = ap.parse_args(argv)

    if args.list:
        for p in list_ports.comports():
            vid = f"{p.vid:04x}" if p.vid is not None else "----"
            print(f"{p.device}\tVID={vid}\t{p.description}\t{p.interface or ''}")
        return 0

    from PyQt6 import QtWidgets

    state = AudioState()
    reader = SerialReader(state, args.port)
    reader.start()

    app = QtWidgets.QApplication(sys.argv)
    window = build_window(state)()
    window.show()
    code = app.exec()
    reader.stop_event.set()
    return code


if __name__ == "__main__":
    sys.exit(main())
