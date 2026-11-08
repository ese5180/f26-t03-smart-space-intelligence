"""Is a radar track a person? A model learnt from recordings, used beside People's rules.

The rules in people.py keep showing a track the radar has left behind once the person has walked out: on 11/5, after
someone left the room, a track stayed by the desk or in the doorway, frozen and with no points of its own, and was
shown for 87 to 100% of the time they were away. A model was trained on what the radar alone shows of each track,
with a camera beside the radar as the answer key during recording only (03-Tools/radar-model in the project notes).
The camera is not part of the product: nothing here reads it.

Each frame, every radar track gets a chance of being a person from its points over the last 0.5 to 30 s (how many,
how many nearer it than any other track, how high, how fast), how it has moved, and the nearest other track. The
chance is smoothed per track. A track the rules show is hidden while the smoothed chance is low (under VETO_SHOW until
it has risen back over it, after falling under VETO_HIDE). When that leaves nobody, the track the rules hid that the
model likes best is shown instead, if its chance is over FILL and it is within FILL_NEAR_MM of one vetoed: the rules
sometimes keep the track beside the person and hide the person's own.

Held out a recording at a time, on seven recordings of 11/4 to 11/6 the camera labelled: tracks that were no person
went from shown 70.5% of the time to 13.7%, the person's track from hidden 2.9% to 2.6%, an empty room from showing
someone 93.2% to 13.8%, and coached steps after leaving the room from 100% to 0.4%, with someone shown 98.1% of the
time they were there, and every floor step (sitting down there, lying, struggling, lying still, getting up) at 100%.
Replayed through the Hub, the twenty recordings since 11/4 18:00 asked, alerted and cleared at the same times with it
on as off. It acts only with the radar settings it was trained on (PROFILE).
Those are one person in one room, and the left-behind tracks come from three times someone left, so it is off unless
turned on in Settings (tracking.learned).

The features copy track_dataset.py, which made the training rows. Replayed through the Hub, 3,000 rows of 11/5 came out
the same in all but 11, where two frames had the same time. MODEL holds the trained trees: 148 of them, trained on
233,000 rows labelled a person and 4,100 labelled not, that give the same chances as scikit-learn.
"""
from collections import deque
import json
import math
from pathlib import Path

MODEL = Path(__file__).with_name("models") / "presence.json"
WINDOWS_S = (0.5, 1.5, 4.0, 10.0, 30.0)
KEEP_MS = 31_000
NEAR_MM = 600
FAST_MM_S = 300
EVERY = 2                 # frames between readings, as the training rows were taken
TAU_S = .8                # the chance is smoothed over about this long
FORGET_MS = 3000          # a track unread this long starts its smoothing again
VETO_SHOW, VETO_HIDE = .5, .25   # lower, someone getting up at the desk on 11/5 was vetoed for 3 s
FILL = .5                 # when the veto leaves nobody, the likeliest track the rules hid is shown if over this
FILL_NEAR_MM = 1200       # and if it is this close to one vetoed: on 11/5 one 1.9 m off, low down, read as on the floor
PROFILE = "near-tall"     # the radar settings every training recording had; others give other points

WINDOW_KEYS = ("rate", "own_rate", "h10", "h50", "h90", "hmax", "fast_rate", "fast_hmax", "speed", "snr", "range_off",
               "across_sd")
ALL_FEATURES = [f"{w}s_{k}" for w in WINDOWS_S for k in WINDOW_KEYS] + [
    "range", "track_h", "track_vz", "track_v", "age", "frozen", "moves_3s", "moves_10s", "path_10s", "path_60s",
    "span_10s", "since_point", "since_own_point", "others", "nearest_other", "other_rate_1.5s", "other_moves_3s",
    "other_frozen", "d_h90_1.5_30", "d_h50_4_30", "d_hmax_1.5_10", "fps"]
NAN = float("nan")


def percentile(ordered, q):
    """numpy's default (linear) percentile of an already sorted list."""
    at = (len(ordered) - 1) * q / 100
    low = math.floor(at)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (at - low)


def median(values):
    ordered = sorted(values)
    return percentile(ordered, 50)


def window(pts, own, seconds, anchor_range):
    """pts: (height m, speed mm/s, snr, range m, across m, age s) of the track's points within this window."""
    if not pts:
        return [0.0, own / seconds if own else 0.0, NAN, NAN, NAN, NAN, 0.0, NAN, NAN, NAN, NAN, NAN]
    heights = sorted(p[0] for p in pts)
    fast = [p[0] for p in pts if abs(p[1]) >= FAST_MM_S]
    across = [p[4] for p in pts]
    mean_across = sum(across) / len(across)
    return [len(pts) / seconds, own / seconds, percentile(heights, 10), percentile(heights, 50), percentile(heights, 90),
            heights[-1], len(fast) / seconds, max(fast) if fast else NAN, sum(p[1] for p in pts) / len(pts) / 1000,
            sum(p[2] for p in pts) / len(pts), median([p[3] for p in pts]) - anchor_range,
            math.sqrt(sum((a - mean_across) ** 2 for a in across) / len(across)) if len(pts) > 1 else 0.0]


def path_length(path):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(path[:-1], path[1:])) / 1000


class Track:
    def __init__(self, t_ms):
        self.born = t_ms
        self.raw = None
        self.raw_ms = t_ms
        self.moves = deque()
        self.path = deque()


class Trees:
    """Gradient boosted trees as exported from scikit-learn's HistGradientBoostingClassifier: the chance of a person."""
    def __init__(self, spec):
        self.features = spec["features"]
        self.index = [ALL_FEATURES.index(name) for name in self.features]
        self.baseline = spec["baseline"]
        self.trees = spec["trees"]   # each: [feature, threshold, missing_left, left, right, value] per node; leaf: feature -1

    def chance(self, row):
        x = [row[i] for i in self.index]
        total = self.baseline
        for nodes in self.trees:
            k = 0
            while True:
                feature, threshold, missing_left, left, right, value = nodes[k]
                if feature < 0:
                    total += value
                    break
                v = x[feature]
                k = (left if missing_left else right) if v != v else (left if v <= threshold else right)
        return 1 / (1 + math.exp(-total))


def load(path=MODEL):
    return Trees(json.loads(Path(path).read_text(encoding="utf-8")))


_SHARED = []


def shared():
    """The model, read once for every gateway."""
    if not _SHARED:
        _SHARED.append(load())
    return _SHARED[0]


class Presence:
    def __init__(self, trees=None):
        self.trees = trees
        self.grid = {}            # (column, row) of NEAR_MM squares: (t_ms, point) there, oldest first. Points as the Hub
                                  # keeps them: x, y in room mm, z from the radar mm, speed, snr
        self.tracks = {}
        self.smooth = {}          # track: (t_ms, smoothed chance, vetoed)
        self.frames = 0

    def cloud(self, t_ms, points):
        for point in points:
            self.grid.setdefault((int(point[0] // NEAR_MM), int(point[1] // NEAR_MM)), deque()).append((t_ms, point))

    def note(self, raw, t_ms):
        """Every frame: the radar's tracks in room coordinates, to follow how each has moved."""
        ids = {target["id"] for target in raw}
        for k in [k for k in self.tracks if k not in ids]:
            del self.tracks[k]
        for target in raw:
            tr = self.tracks.get(target["id"]) or self.tracks.setdefault(target["id"], Track(t_ms))
            spot = (target["x_mm"], target["y_mm"])
            if tr.raw != spot:
                if tr.raw is not None:
                    tr.moves.append(t_ms)
                tr.raw, tr.raw_ms = spot, t_ms
            tr.path.append((t_ms, *spot))
            while tr.moves and tr.moves[0] < t_ms - 10_000:
                tr.moves.popleft()
            while tr.path and tr.path[0][0] < t_ms - 60_000:
                tr.path.popleft()
        if self.frames % 100 == 0:
            for key in list(self.grid):
                cell = self.grid[key]
                while cell and cell[0][0] < t_ms - KEEP_MS:
                    cell.popleft()
                if not cell:
                    del self.grid[key]

    def near(self, x, y, t_ms):
        """The points of the last KEEP_MS within NEAR_MM of (x, y) across the floor: (t_ms, point)."""
        cx, cy = int(x // NEAR_MM), int(y // NEAR_MM)
        out = []
        for gx in (cx - 1, cx, cx + 1):
            for gy in (cy - 1, cy, cy + 1):
                cell = self.grid.get((gx, gy))
                if not cell:
                    continue
                while cell and cell[0][0] < t_ms - KEEP_MS:
                    cell.popleft()
                out += [(t, p) for t, p in cell if math.hypot(p[0] - x, p[1] - y) <= NEAR_MM]
        return out

    def features(self, raw, t_ms, radar):
        """One row of ALL_FEATURES per track in raw, as track_dataset.py makes them."""
        radar_h = radar["height"]
        rx, ry = radar["x"] * 1000, radar["y"] * 1000
        spots = [(target["x_mm"], target["y_mm"]) for target in raw]
        near = [self.near(x, y, t_ms) for x, y in spots]
        rows = []
        for k, target in enumerate(raw):
            tr = self.tracks[target["id"]]
            ax, ay = spots[k]
            rng = math.hypot(ax - rx, ay - ry) / 1000
            ux, uy = (ax - rx) / 1000 / max(rng, 1e-6), (ay - ry) / 1000 / max(rng, 1e-6)
            mine = []        # (height, speed, snr, range, across, age, own, t)
            for t, p in near[k]:
                d = math.hypot(p[0] - ax, p[1] - ay)
                # nearer this track than any other, ties going to the first listed, as numpy's argmin does
                own = all(math.hypot(p[0] - x, p[1] - y) > d if j < k else math.hypot(p[0] - x, p[1] - y) >= d
                          for j, (x, y) in enumerate(spots) if j != k)
                dx, dy = (p[0] - rx) / 1000, (p[1] - ry) / 1000
                mine.append((p[2] / 1000 + radar_h, p[3], p[4] / 4, math.hypot(dx, dy), dx * -uy + dy * ux,
                             (t_ms - t) / 1000, own, t))
            row, by = [], {}
            for w in WINDOWS_S:
                inside = [m for m in mine if m[5] <= w]
                v = window(inside, sum(1 for m in inside if m[6]), w, rng)
                by[w] = {"h50": v[3], "h90": v[4], "hmax": v[5]}
                row += v
            moved = sum(1 for t in tr.moves if t >= t_ms - 3000)
            path10 = [(x, y) for t, x, y in tr.path if t >= t_ms - 10_000]
            span = max((math.hypot(x - ax, y - ay) for x, y in path10), default=0) / 1000
            others = [o for o in raw if o is not target]
            if others:
                nearest = min(others, key=lambda o: math.hypot(o["x_mm"] - ax, o["y_mm"] - ay))
                ko = raw.index(nearest)
                o_tr = self.tracks[nearest["id"]]
                o_rate = sum(1 for t, _ in near[ko] if t >= t_ms - 1500) / 1.5
                o_moves = sum(1 for t in o_tr.moves if t >= t_ms - 3000)
                o_frozen = (t_ms - o_tr.raw_ms) / 1000
                o_dist = math.hypot(nearest["x_mm"] - ax, nearest["y_mm"] - ay) / 1000
            else:
                o_rate, o_moves, o_frozen, o_dist = 0.0, 0, NAN, NAN
            since = (t_ms - max(m[7] for m in mine)) / 1000 if mine else KEEP_MS / 1000
            own_times = [m[7] for m in mine if m[6]]
            since_own = (t_ms - max(own_times)) / 1000 if own_times else KEEP_MS / 1000
            row += [rng, target.get("z_mm", 0) / 1000 + radar_h, target.get("vz_mm_s", 0) / 1000,
                    math.hypot(target.get("vx_mm_s", 0), target.get("vy_mm_s", 0)) / 1000, (t_ms - tr.born) / 1000,
                    (t_ms - tr.raw_ms) / 1000, moved, len(tr.moves), path_length(path10),
                    path_length([(x, y) for _, x, y in tr.path]), span, since, since_own, len(others), o_dist, o_rate,
                    o_moves, o_frozen, by[1.5]["h90"] - by[30.0]["h90"], by[4.0]["h50"] - by[30.0]["h50"],
                    by[1.5]["hmax"] - by[10.0]["hmax"], NAN]
            rows.append(row)
        return rows

    def frame(self, raw, inside, shown, t_ms, radar):
        """raw: the radar's tracks in room coordinates; inside: the tracks as the rules had them to choose from; shown:
        those the rules chose. Returns those to show."""
        self.note(raw, t_ms)
        self.frames += 1
        if self.trees is None or not raw:
            return shown
        if self.frames % EVERY == 0:
            for target, row in zip(raw, self.features(raw, t_ms, radar)):
                p = self.trees.chance(row)
                prev = self.smooth.get(target["id"])
                if prev is None or t_ms - prev[0] > FORGET_MS:
                    s, vetoed = p, p < VETO_SHOW
                else:
                    s = prev[1] + (1 - math.exp(-(t_ms - prev[0]) / 1000 / TAU_S)) * (p - prev[1])
                    vetoed = s < VETO_SHOW if prev[2] else s < VETO_HIDE
                self.smooth[target["id"]] = (t_ms, s, vetoed)
            self.smooth = {k: v for k, v in self.smooth.items() if t_ms - v[0] <= FORGET_MS}
        out = [target for target in shown if not self.vetoed(target["id"])]
        if shown and not out:
            # the rules chose a track the model is sure is nobody: on 11/5 that was often the one beside the person,
            # with the person's own track hidden
            shown_ids = {target["id"] for target in shown}
            hidden = [target for target in inside if target["id"] not in shown_ids and (self.chance(target["id"]) or 0) >= FILL
                      and min(math.hypot(target["x_mm"] - v["x_mm"], target["y_mm"] - v["y_mm"]) for v in shown) <= FILL_NEAR_MM]
            if hidden:
                out = [max(hidden, key=lambda target: self.chance(target["id"]))]
        return out

    def vetoed(self, track):
        s = self.smooth.get(track)
        return bool(s and s[2])

    def chance(self, track):
        s = self.smooth.get(track)
        return s and round(s[1], 3)
