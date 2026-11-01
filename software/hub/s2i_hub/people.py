"""Which radar tracks are people.

The radar can hold a track on something that is not there. In the test room one sat 3.6 m away for
minutes at a time, only while someone moved near the radar, and never followed them. Across 226,000
recorded frames, nearly all of one person, 27.9% showed two or more tracks. A person gets into a room
by walking, so a track that begins beside someone has to walk too before it counts. On the same frames
that leaves 1.7% with two or more, and 1.6% with nobody, some of them the false track on its own.

The first track in an empty room counts at once, because calling an occupied room empty is the worse
mistake. Tracks are in the radar's own coordinates, and of several found together the nearest counts:
the Hub can start with the false track already running, under any id. Records keep every track, so
this can be measured again.

False tracks also sit where nobody can walk, so once someone has drawn their room a track beyond
its walls is nobody. In a box measured from where people had walked, 12,790 target frames counted as
people were outside it. Nothing is filtered for the sample room, which says nothing of the real walls.

Treating far tracks at the radar's own height as doubtful was tried and dropped: mounted at 1.46 m that
height is a person's head. On the recordings it hid someone for most of four minutes."""
import math

MOVED_MM = 800        # how far a doubtful track must get from where it began
RETURN_MM = 1000      # the tracker loses people who keep still, and finds them again about here
RETURN_MS = 30_000
FORGET_MS = 1500      # after this the tracker may give the id to something else


def spot(target):
    return target.get("x_mm", 0), target.get("y_mm", 0)


class Track:
    def __init__(self, x_mm, y_mm, person):
        self.x_mm = x_mm
        self.y_mm = y_mm
        self.person = person
        self.last_ms = 0


class People:
    def __init__(self):
        self.tracks = {}
        self.last_seen = {}  # id: where a person was, kept a while after their track ends

    def _expected(self, x_mm, y_mm, here):
        alone = not any(key in here and track.person for key, track in self.tracks.items())
        return alone or any(math.hypot(x_mm - x, y_mm - y) <= RETURN_MM for x, y, _ in self.last_seen.values())

    def among(self, targets, t_ms):
        """The targets of this frame that are people, in the same form and order."""
        self.tracks = {key: track for key, track in self.tracks.items() if t_ms - track.last_ms <= FORGET_MS}
        self.last_seen = {key: spot for key, spot in self.last_seen.items() if t_ms - spot[2] <= RETURN_MS}
        here = {target["id"] for target in targets}
        for target in sorted(targets, key=lambda t: math.hypot(*spot(t))):
            x_mm, y_mm = spot(target)
            track = self.tracks.get(target["id"])
            if track is None:
                track = self.tracks[target["id"]] = Track(x_mm, y_mm, self._expected(x_mm, y_mm, here))
            track.last_ms = t_ms
            track.person = track.person or math.hypot(x_mm - track.x_mm, y_mm - track.y_mm) >= MOVED_MM
            if track.person:
                self.last_seen[target["id"]] = (x_mm, y_mm, t_ms)
        return [target for target in targets if self.tracks[target["id"]].person]
