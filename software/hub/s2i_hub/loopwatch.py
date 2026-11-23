"""A stalled event loop says where it stalled. On 11/22 at 13:23:43, as S²I was switched on, the gateway's link went
quiet for 4 s and was dropped as idle, and nothing said whether the gateway or the Hub had stopped. A task stamps the
time every TICK_S; a thread that finds the stamp older than STALL_S writes once, to stderr, what the Hub's thread is
doing, and the task says how long it was when it runs again."""
import asyncio
import sys
import threading
import time

from .clock import wall_ms
import traceback

TICK_S = .25
STALL_S = 2.0


class LoopWatch:
    def __init__(self, out=None, stall_s=STALL_S):
        self.out = out
        self.stall_s = stall_s
        self.stamp = time.monotonic()
        self.thread_id = None
        self.running = False
        self.reported = None   # when the stall being reported was found
        self.stalls = []       # (wall time, seconds) of each, for tests and the curious

    def _print(self, text):
        print(text, file=self.out or sys.stderr, flush=True)

    async def run(self):
        self.thread_id = threading.get_ident()
        self.running = True
        threading.Thread(target=self._watch, name="loop-watch", daemon=True).start()
        try:
            while True:
                now = time.monotonic()
                if self.reported is not None:
                    self.stalls.append((wall_ms() / 1000, now - self.stamp))
                    self._print(f"hub: the event loop ran again after {now - self.stamp:.1f} s")
                    self.reported = None
                self.stamp = now
                await asyncio.sleep(TICK_S)
        finally:
            self.running = False

    def _watch(self):
        while self.running:
            time.sleep(TICK_S)
            late = time.monotonic() - self.stamp
            if late >= self.stall_s and self.reported is None:
                self.reported = time.monotonic()
                frame = sys._current_frames().get(self.thread_id)
                where = "".join(traceback.format_stack(frame)) if frame is not None else "(its frame was not found)\n"
                self._print(f"hub: the event loop has not run for {late:.1f} s; it is in:\n{where}")
