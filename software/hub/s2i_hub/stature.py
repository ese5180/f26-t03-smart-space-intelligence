"""Each person's own heights, learnt while the radar follows them, instead of one height for everyone (Settings).

On their feet, walking, a person is upright and their arms swing low: the highest of their points is their head and
the middle of them is their body. Sitting a while, the same gives their seated head and body. Each kept as the median of
the last KEEP frames once there are LEAST, so the heights follow whoever that cloud of points is, and move with them.

A track that ends and one that begins where it ended, soon after, are taken to be the same person, who keeps what was
learnt: the radar hands a person on to a new track number when they cross someone or get up.

The heights are taken from the radar as the motion summaries give them (top_m, height_m: metres from the radar), so a
caller adds the radar height it works in. Learnt on 11/9 after a class where two people of different heights shared
one setting; none of it has been checked against a camera yet.
"""
from collections import deque
import math

KEEP = 150                 # frames of each kind kept: 12 s at 12.5 frames a second
LEAST = 25                 # and this many before a height is used
WALK_M_S = (.25, 1.6)      # walking: upright, the arms swinging below the head
SAT_MS = 3000              # in a seat this long before the seated heights count
STILL_M_S = .2             # and moving no faster than this
NEAR = 3                   # fewer points than this near a track say nothing of its shape
HANDOFF_MS, HANDOFF_MM = 30_000, 1000


HEAD_SHARE = .8            # the head is high among the frames' highest points: the top of a sparse cloud is often a shoulder


def median(values):
    ordered = sorted(values)
    return ordered[len(ordered) // 2] if ordered else None


def high(values, share=HEAD_SHARE):
    ordered = sorted(values)
    return ordered[min(int(len(ordered) * share), len(ordered) - 1)] if ordered else None


class Person:
    def __init__(self):
        self.stand_top, self.stand_body = deque(maxlen=KEEP), deque(maxlen=KEEP)
        self.sit_top, self.sit_body = deque(maxlen=KEEP), deque(maxlen=KEEP)
        self.sat_since = None
        self.where = (0, 0)

    def head(self, posture):
        tops = self.sit_top if posture == "sit" else self.stand_top
        return high(tops) if len(tops) >= LEAST else None

    def body(self, posture):
        bodies = self.sit_body if posture == "sit" else self.stand_body
        return median(bodies) if len(bodies) >= LEAST else None


class Statures:
    def __init__(self):
        self.people = {}       # track id: Person
        self.lost = []         # (t_ms, x, y, Person) of tracks that ended lately

    def frame(self, targets, motions, posture_of, hand_up, t_ms):
        """targets: those shown, motions: the node's summaries by track, posture_of(track), hand_up(track)."""
        ids = {target["id"] for target in targets}
        for track in [track for track in self.people if track not in ids]:
            person = self.people.pop(track)
            self.lost.append((t_ms, *person.where, person))
        self.lost = [row for row in self.lost if t_ms - row[0] <= HANDOFF_MS]
        for target in targets:
            x, y = target.get("x_mm", 0), target.get("y_mm", 0)
            person = self.people.get(target["id"])
            if person is None:
                person = self._handed_on(x, y) or Person()
                self.people[target["id"]] = person
            person.where = (x, y)
            posture = posture_of(target["id"])
            speed = math.hypot(target.get("vx_mm_s", 0), target.get("vy_mm_s", 0)) / 1000
            if posture == "sit":
                person.sat_since = person.sat_since or t_ms
            else:
                person.sat_since = None
            motion = motions.get(target["id"])
            if motion is None or motion.get("near", 0) < NEAR or hand_up(target["id"]):
                continue
            if posture == "stand" and WALK_M_S[0] <= speed <= WALK_M_S[1]:
                person.stand_top.append(motion["top_m"])
                person.stand_body.append(motion["height_m"])
            elif posture == "sit" and t_ms - person.sat_since >= SAT_MS and speed <= STILL_M_S:
                person.sit_top.append(motion["top_m"])
                person.sit_body.append(motion["height_m"])

    def _handed_on(self, x, y):
        near = [row for row in self.lost if math.hypot(row[1] - x, row[2] - y) <= HANDOFF_MM]
        if not near:
            return None
        row = max(near, key=lambda row: row[0])
        self.lost.remove(row)
        return row[3]

    def head(self, track, posture):
        """The head's height from the radar for that posture, in metres, or None until it has been learnt."""
        person = self.people.get(track)
        return person and person.head(posture)

    def body(self, track, posture):
        person = self.people.get(track)
        return person and person.body(posture)
