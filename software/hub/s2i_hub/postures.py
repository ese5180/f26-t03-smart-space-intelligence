"""Standing, sitting or on the floor, read from how high a track is. Pure logic on the frame's own time.

A track's height is measured from the radar, so it takes the height the radar is mounted at to know how far that is off
the floor. Software without elevation reports exactly 0 for every track: such a track has no posture at all, because
guessing "standing" would switch off the care that depends on this.

The numbers come from one labelled recording on 10/31, filmed for the answers: one person, radar 1.46 m up, level.
Sitting on a chair 1 m away read 0.98 to 1.12 m, standing there 1.25 to 1.48, standing 2.4 m away 1.17 to 1.19, and on
the floor 2.2 to 2.8 m away 0.41 to 0.45. Sitting on the floor and lying on it read the same, so the low state is only
"floor". Nobody has yet been measured sitting on a chair 2 m away, where sitting and standing may be harder to separate.
After a walk the height sits low for about 15 s before it settles, so a track that has just walked counts as standing.
Walking is judged by how far the track went. Its reported speed will not do: it reads 0.3 m/s while walking and while
sitting alike, and a track holding still with no points can keep a stale speed for as long as it stays.

Real use that evening was less tidy. Someone at a desk read from 0.65 to 1.2 m, and a single line between postures
changed the answer 207 times in under four hours and once reported them still on the floor. So each boundary has a
margin: a track stays on the side it came from until it is clearly past. That cut the changes to 72 and raised the
labelled recording from 94.6% to 96.4%, but the margins were set on those same two recordings."""
from collections import deque
import math
from statistics import median

STAND, SIT, FLOOR = "stand", "sit", "floor"
UPRIGHT = (STAND, SIT)

FLOOR_M = .6             # below this a track is on the floor...
OFF_FLOOR_M = .75        # ...until it is above this
SEATED_M = 1.1           # below this it is sitting...
RISEN_M = 1.25           # ...until it is above this
WINDOW_MS = 3000        # height is the median of this long, because single frames jump by a whole elevation step
WALKED_M = .5            # going this far within the window is walking
AFTER_WALK_MS = 15_000


class Track:
    def __init__(self):
        self.recent = deque()    # (t_ms, height above the floor, x, y)
        self.has_height = False
        self.walked_ms = None
        self.posture = None


class Postures:
    def __init__(self):
        self.tracks = {}

    def of(self, track):
        """The posture of a track, or None while it is not known."""
        entry = self.tracks.get(track)
        return entry.posture if entry else None

    @staticmethod
    def _read(entry, t_ms):
        height = median(sample[1] for sample in entry.recent)
        if height < (OFF_FLOOR_M if entry.posture == FLOOR else FLOOR_M):
            return FLOOR
        if entry.walked_ms is not None and t_ms - entry.walked_ms < AFTER_WALK_MS:
            return STAND
        return SIT if height < (RISEN_M if entry.posture == SIT else SEATED_M) else STAND

    def frame(self, targets, radar_height_m, t_ms):
        """targets are this frame's tracks. Returns a note for each track whose posture changed."""
        notes = []
        for target in targets:
            track = target["id"]
            entry = self.tracks.setdefault(track, Track())
            z_m = target.get("z_mm", 0) / 1000
            entry.has_height = entry.has_height or z_m != 0
            if not entry.has_height:
                continue
            x, y = target.get("x_mm", 0) / 1000, target.get("y_mm", 0) / 1000
            entry.recent.append((t_ms, z_m + radar_height_m, x, y))
            while t_ms - entry.recent[0][0] > WINDOW_MS:
                entry.recent.popleft()
            if math.hypot(x - entry.recent[0][2], y - entry.recent[0][3]) >= WALKED_M:
                entry.walked_ms = t_ms
            posture = self._read(entry, t_ms)
            if posture != entry.posture:
                if entry.posture is not None:
                    notes.append(("posture.changed", {"track": track, "posture": posture, "was": entry.posture}))
                entry.posture = posture
        here = {target["id"] for target in targets}
        self.tracks = {track: entry for track, entry in self.tracks.items() if track in here}
        return notes
