"""Link quality and alerts for one gateway. Fed by packets and judged on their time, so a recording
of a bad link raises the same alerts at any replay speed."""
from collections import deque

EXPECTED_FPS = 10        # frameCfg in the radar configuration, until its status says otherwise
LOW, RECOVERED = .8, .9  # of that
FRAME_WINDOW_MS = 10_000
EVENT_WINDOW_MS = 60_000
SETTLE_MS = 15_000       # subscribing to the first frame takes about 5.5 s, then the window fills
REVIEW_MS = 1000
RECONNECT_LIMIT = 3      # connection attempts in a minute
DROP_LIMIT = 5           # frames the node could not send in a minute
LOSS_LIMIT = 3           # lost connections to the gateway in a minute; a restart is one
RADAR_DOWN_MS = 30_000
GATEWAY_LOST_MS = 120_000  # longer than a firmware swap, which takes about 100 s

LEVELS = {"gateway_lost": "bad", "gateway_flapping": "bad", "radar_stale": "bad", "radar_down": "warn", "radar_unstable": "warn",
          "frames_low": "warn", "frames_dropped": "warn"}


class LinkHealth:
    def __init__(self):
        self.expected_fps = EXPECTED_FPS
        self.alerts = {}
        self.next_review_ms = 0
        self.first_ms = None   # when this gateway was first looked at: since then, if it has never been heard (B-046)
        self.reset()

    def reset(self):
        self.frames = deque()
        self.drop_events = deque()
        self.attempt_events = deque()
        self.loss_events = deque()
        self.drop_total = self.drop_boot = self.epoch = None
        self.subscribed_ms = self.down_ms = None

    def frame(self, t_ms):
        self.frames.append(t_ms)

    def drops(self, total, boot_id, t_ms):
        if boot_id == self.drop_boot and total > self.drop_total:
            self.drop_events.append((t_ms, total - self.drop_total))
        self.drop_boot, self.drop_total = boot_id, total

    def attempts(self, epoch, t_ms):
        """link_epoch counts connection attempts, including those too short to see in a report."""
        if self.epoch is not None and epoch > self.epoch:
            self.attempt_events.append((t_ms, epoch - self.epoch))
        self.epoch = epoch

    def lost(self, t_ms):
        self.loss_events.append((t_ms, 1))

    def _trim(self, now_ms):
        while self.frames and now_ms - self.frames[0] > FRAME_WINDOW_MS:
            self.frames.popleft()
        for events in (self.drop_events, self.attempt_events, self.loss_events):
            while events and now_ms - events[0][0] > EVENT_WINDOW_MS:
                events.popleft()

    def rate(self):
        return round(len(self.frames) * 1000 / FRAME_WINDOW_MS, 1)

    def summary(self, now_ms):
        self._trim(now_ms)
        return {"fps_10s": self.rate(), "expected_fps": self.expected_fps,
                "drops_60s": sum(count for _, count in self.drop_events),
                "attempts_60s": sum(count for _, count in self.attempt_events)}

    def _wanted(self, now_ms, connected, link, stale, last_packet_ms):
        wanted = {}
        if self.first_ms is None:
            self.first_ms = now_ms
        self._trim(now_ms)
        if len(self.loss_events) >= LOSS_LIMIT:
            wanted["gateway_flapping"] = {"losses": len(self.loss_events)}
        if not connected:
            self.subscribed_ms = self.down_ms = None
            # never heard from since the Hub started is as lost as gone silent: it was neither, and nobody knew the room
            # had never been watched (review of 11/23, B-046)
            since = last_packet_ms or self.first_ms
            if now_ms - since >= GATEWAY_LOST_MS:
                wanted["gateway_lost"] = {"silent_ms": now_ms - since, **({} if last_packet_ms else {"never_heard": True})}
            return wanted
        self.subscribed_ms = (self.subscribed_ms or now_ms) if link == "subscribed" else None
        self.down_ms = None if link in ("subscribed", None) else self.down_ms or now_ms
        summary = self.summary(now_ms)
        if stale:
            wanted["radar_stale"] = {}
        if self.down_ms and now_ms - self.down_ms >= RADAR_DOWN_MS:
            wanted["radar_down"] = {"down_ms": now_ms - self.down_ms}
        if summary["attempts_60s"] >= RECONNECT_LIMIT:
            wanted["radar_unstable"] = {"attempts": summary["attempts_60s"]}
        if summary["drops_60s"] >= DROP_LIMIT:
            wanted["frames_dropped"] = {"drops": summary["drops_60s"]}
        if self.subscribed_ms and not stale and now_ms - self.subscribed_ms >= SETTLE_MS:
            limit = self.expected_fps * (RECOVERED if "frames_low" in self.alerts else LOW)
            if summary["fps_10s"] < limit:
                wanted["frames_low"] = {"fps": summary["fps_10s"], "expected_fps": self.expected_fps}
        return wanted

    def review(self, now_ms, *, connected, link, stale, last_packet_ms):
        if 0 < self.next_review_ms - now_ms <= REVIEW_MS:  # further off than that, the clock has been put back
            return []
        self.next_review_ms = now_ms + REVIEW_MS
        wanted = self._wanted(now_ms, connected, link, stale, last_packet_ms)
        notes = []
        for key, detail in wanted.items():
            if key in self.alerts:
                self.alerts[key].update(detail)
            else:
                self.alerts[key] = {"key": key, "level": LEVELS[key], "since_ms": now_ms, **detail}
                notes.append(("alert.raised", dict(self.alerts[key])))
        for key in [k for k in self.alerts if k not in wanted]:
            del self.alerts[key]
            notes.append(("alert.cleared", {"key": key}))
        return notes

    def active(self):
        return list(self.alerts.values())
