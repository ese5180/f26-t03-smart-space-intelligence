"""A deliberate hand wave, read from how the points around a standing person move. Pure logic on the frame's own time.

The radar node reports, for the nearest track, how many nearby points move fast and their mean radial speed. A track
alone shows nothing: its velocity during a wave looks like standing still. Counted here are separate bursts of fast
motion. A push or a raised arm makes one or two; a wave keeps going. Direction cannot be required, because the radar
looks for 13 ms in every 100 and often catches the hand going the same way twice.

The numbers come from 16 labelled waves of our own and from 25 other people's gestures and daily movement in mHomeGes.
At these settings 8 of 16 two-second waves were recognised, at 0.07 false events a minute during other deliberate
gestures and 1.4 an hour in daily activity. A lower speed limit recognised 11 of 16 but gave 17 false events an hour,
and a curtain that moves by itself is worse than having to wave for longer."""

WALK_M_S = .7            # a track faster than this is walking, and walking swings the arms
SETTLE_MS = 1000         # stay quiet this long after walking
FAST_M_S = .3
PEAK_M_S = 1.0           # a burst must reach this to count
GAP_MS = 200             # a burst survives this long without motion
WINDOW_MS = 2500
BURSTS = 3
COOLDOWN_MS = 3000
REARM_MS = 800           # one long wave is one wave: the hand must rest before another can begin


class Burst:
    def __init__(self, t_ms, speed):
        self.start_ms = self.end_ms = t_ms
        self.peak = abs(speed)


class WaveDetector:
    def __init__(self):
        self.bursts = []
        self.track = None
        self.quiet_until_ms = 0
        self.last_wave_ms = None
        self.waiting = False
        self.moved_ms = None

    def reset(self):
        self.bursts = []
        self.track = None

    def _note(self, speed, t_ms):
        last = self.bursts[-1] if self.bursts else None
        if last and t_ms - last.end_ms <= GAP_MS:
            last.end_ms = t_ms
            last.peak = max(last.peak, abs(speed))
        else:
            self.bursts.append(Burst(t_ms, speed))

    @property
    def strong(self):
        """How far a wave has got, for the page to show."""
        return sum(burst.peak >= PEAK_M_S for burst in self.bursts)

    def _waving(self):
        return self.strong >= BURSTS

    def frame(self, motion, track_speed, t_ms):
        """motion comes from the radar node, or None without a track. Returns True on the frame a wave is recognised."""
        if motion is None:
            self.reset()
            return False
        if motion["track"] != self.track:
            self.reset()
            self.track = motion["track"]
        if track_speed > WALK_M_S:
            self.quiet_until_ms = t_ms + SETTLE_MS
            self.bursts = []
            return False
        if motion["toward"] + motion["away"] and abs(motion["mean_m_s"]) > FAST_M_S:
            self.moved_ms = t_ms
            if not self.waiting:
                self._note(motion["mean_m_s"], t_ms)
        elif self.waiting and t_ms - self.moved_ms >= REARM_MS:
            self.waiting = False
        self.bursts = [burst for burst in self.bursts if t_ms - burst.end_ms <= WINDOW_MS]
        cooling = self.last_wave_ms is not None and t_ms - self.last_wave_ms < COOLDOWN_MS
        if t_ms < self.quiet_until_ms or cooling or not self._waving():
            return False
        self.last_wave_ms = t_ms
        self.moved_ms = t_ms
        self.waiting = True
        self.bursts = []
        return True
