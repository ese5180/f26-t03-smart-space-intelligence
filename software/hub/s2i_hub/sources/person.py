"""A scripted person for the built-in gateway. Walks a loop, and on request goes somewhere, waves, falls or gets up.

Everything here is synthetic and is tagged so. Numbers are in the same units the radar node sends."""
import math

PATH_PERIOD_S = 28
WALK_M_S = 1.1
SETTLE_S = 1.5           # stand still before and after a wave
VISIT_S = 1.5
STOP_S = 4
FRAME_S = .1
FALL_S = 1
TRACK_ID = 1
# The shape of a real wave from the 10/26 recordings: + away from the radar, - toward it, at 10 frames a second.
WAVE = "..++..--...++...--..+...-...++..--."
HAND_M_S = {"+": 1.7, "-": -1.7, ".": 0}


def loop_point(t_s):
    a = 2 * math.pi * t_s / PATH_PERIOD_S
    return 1.6 * math.sin(a), 3 + 1.5 * math.cos(2 * a)


def target_at(x, y, vx=0, vy=0):
    return {"id": TRACK_ID, "x_mm": round(x * 1000), "y_mm": round(y * 1000), "z_mm": 0,
            "vx_mm_s": round(vx * 1000), "vy_mm_s": round(vy * 1000), "vz_mm_s": 0}


def quiet_motion(hand=0):
    fast = abs(hand) > .3
    return {"track": TRACK_ID, "near": 6, "toward": 2 if hand < 0 else 0, "away": 2 if fast and hand > 0 else 0,
            "mean_m_s": hand, "height_m": 0, "top_m": 0}


def walking_motion():
    return {"track": TRACK_ID, "near": 6, "toward": 2, "away": 2, "mean_m_s": 0, "height_m": 0, "top_m": 0}


class Person:
    def __init__(self):
        self.clock_s = 0
        self.x, self.y = loop_point(0)
        self.loop_s = 0
        self.steps = []
        self.down = False
        self.hand = 0          # waving: how the hand moves along the beam this frame, + away from the radar
        self.walking = False

    @property
    def state(self):
        return "down" if self.down else self.steps[0][0] if self.steps else "walking"

    def _go(self, x, y):
        self.steps.append(("going", x, y))

    def wave(self, at=None):
        self.down = False
        self.steps.clear()
        if at:
            self._go(*at)
        self.steps += [("still", self.clock_s + 0, SETTLE_S), ("wave", 0), ("still", 0, SETTLE_S), ("return",)]

    def visit(self, places):
        """Go round these in the order that means the least walking."""
        self.down = False
        self.steps.clear()
        here, left = (self.x, self.y), list(places)
        while left:
            here = min(left, key=lambda place: math.dist(here, place))
            left.remove(here)
            self._go(*here)
            self.steps.append(("still", 0, VISIT_S))
        self.steps.append(("return",))

    def lap(self, corners):
        """Walk from here round these corners and back here, without stopping."""
        self.down = False
        self.steps.clear()
        start = self.x, self.y
        for corner in [*corners, corners[0], start]:
            self._go(*corner)
        self.steps.append(("return",))

    def stop_at(self, places, stays=()):
        """Go to these in this order, staying a few seconds at each, or as many as stays gives for each."""
        self.down = False
        self.steps.clear()
        for index, place in enumerate(places):
            self._go(*place)
            self.steps.append(("still", 0, stays[index] if index < len(stays) else STOP_S))
        self.steps.append(("return",))

    def fall(self, at=None):
        self.steps.clear()
        if at:
            self._go(*at)
        self.steps.append(("falling", 0))

    def out_of_sight(self, at=None):
        """Go somewhere the radar cannot see, such as through the bathroom door. The track ends there."""
        self.down = False
        self.steps.clear()
        if at:
            self._go(*at)
        self.steps.append(("hidden",))

    def get_up(self):
        self.down = False
        self.steps = [("still", 0, 1), ("return",)]

    def _walk_to(self, x, y):
        dx, dy = x - self.x, y - self.y
        distance = math.hypot(dx, dy)
        step = WALK_M_S * FRAME_S
        if distance <= step:
            self.x, self.y = x, y
            return True, 0, 0
        self.x += dx / distance * step
        self.y += dy / distance * step
        return False, dx / distance * WALK_M_S, dy / distance * WALK_M_S

    def _follow_loop(self):
        self.loop_s += FRAME_S
        x, y = loop_point(self.loop_s)
        vx, vy = (x - self.x) / FRAME_S, (y - self.y) / FRAME_S
        self.x, self.y = x, y
        return target_at(x, y, vx, vy), walking_motion()

    def frame(self):
        """One radar frame: (target, motion summary), or (None, None) while out of the radar's sight."""
        self.clock_s += FRAME_S
        self.hand = 0
        target, motion = self._frame()
        self.walking = bool(target and (target["vx_mm_s"] or target["vy_mm_s"]))
        return target, motion

    def _frame(self):
        if self.down and not self.steps:
            return target_at(self.x, self.y), quiet_motion()
        if not self.steps:
            return self._follow_loop()
        step = self.steps[0]
        if step[0] == "hidden":
            return None, None
        if step[0] == "going":
            arrived, vx, vy = self._walk_to(step[1], step[2])
            if arrived:
                self.steps.pop(0)
            return target_at(self.x, self.y, vx, vy), walking_motion()
        if step[0] == "still":
            left = step[2] - FRAME_S
            self.steps[0] = ("still", step[1], left)
            if left <= 0:
                self.steps.pop(0)
            return target_at(self.x, self.y), quiet_motion()
        if step[0] == "wave":
            symbol = WAVE[step[1]]
            if step[1] + 1 < len(WAVE):
                self.steps[0] = ("wave", step[1] + 1)
            else:
                self.steps.pop(0)
            self.hand = 1 if symbol == "+" else -1 if symbol == "-" else .3
            return target_at(self.x, self.y), quiet_motion(HAND_M_S[symbol])
        if step[0] == "falling":
            done = step[1] + FRAME_S
            self.steps[0] = ("falling", done)
            if done >= FALL_S:
                self.steps.pop(0)
                self.down = True
            return target_at(self.x, self.y, 0, 1.8 * (1 - done)), quiet_motion(-2.4 if done < .6 else 0)
        # Back to where the loop has reached by the time this person gets there.
        self.loop_s += FRAME_S
        arrived, vx, vy = self._walk_to(*loop_point(self.loop_s))
        if arrived:
            self.steps.pop(0)
        return target_at(self.x, self.y, vx, vy), walking_motion()
