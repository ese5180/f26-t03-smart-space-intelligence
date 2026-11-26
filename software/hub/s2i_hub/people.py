"""Which radar tracks are people, and where they really are.

The radar can hold a track on something that is not there. In the test room one sat 3.6 m away for
minutes at a time, only while someone moved near the radar, and never followed them. Across 226,000
recorded frames, nearly all of one person, 27.9% showed two or more tracks. A person gets into a room
by walking, so a track that begins beside someone has to walk too before it counts. On the same frames
that leaves 1.7% with two or more, and 1.6% with nobody, some of them the false track on its own.

Someone can also sit down near the radar while another track is running, and they never walk. On 11/1 that
hid a person at a desk for 107 s, and the room showed nobody once the other track ended. So a doubtful track
also counts once the radar hears a body on it, if it is close to the radar and apart from anyone already
counted, since one person close by can show as two tracks. Across 929,401 recorded frames that took tracks
within 1.6 m left unshown from 3.23% of frames to 1.59%, frames with nobody from 1.60% to 0.84%, and frames
with two or more from 3.55% to 4.16%.

The first track in an empty room counts at once, because calling an occupied room empty is the worse
mistake. Tracks are in the radar's own coordinates, and of several found together the nearest counts:
the Hub can start with the false track already running, under any id. Records keep every track, so
this can be measured again.

False tracks also sit where nobody can walk, so once someone has drawn their room a track beyond
its walls is nobody. In a box measured from where people had walked, 12,790 target frames counted as
people were outside it. Nothing is filtered for the sample room, which says nothing of the real walls.

Treating far tracks at the radar's own height as doubtful was tried and dropped: mounted at 1.46 m that
height is a person's head. On the recordings it hid someone for most of four minutes.

A track also moves without its person. Someone sitting still gives the tracker little to hold, and it slides on to a
reflection a metre away and back: 91 times beside a desk across the 16x16 recordings, each with at most 2 fast points. Nobody
crosses a room that way: 2,153 of 2,323 frames of walking had 6 or more within 1.5 s. So Steady leaves someone where they
were until the radar sees speed, and when a track turns up beside that spot it has found them again. A reflection is always
further away than what it reflects, so a track coming nearer is believed at once. What a held track's points say is about
the reflection, so they do not count for waves or postures. Replayed on 11/1, frames with the marker by the window fell 96%
in the four hours of that afternoon, 97% and 87% in the two evening sittings and 45% in the session from 13:16, and frames reading
sitting in the first evening sitting rose from 1,327 to 9,741 of 12,213. Marker jumps over 0.3 m went from 2 to 131 in the four
hours, which the 3D figure glides through.

Only a track that turns up after someone is held can be them found again. On 11/2 in class three people stood within a metre
of each other, and a track that wobbled off its person was handed to a neighbour who had been there all along, so 30% of
frames lost someone. Together with taking 0.8 m rather than 1.3 m as where that track lands, frames with three tracks that
showed all three went from 46% to 77% on that recording, and three recordings at home on 11/1 did not change at all.

On finer range bins one body can hold two tracks with points on both. On 11/4 the 6.5 cm profile split one person at a desk
into two tracks 0.37 to 0.77 m apart, 0.53 m at the median, for minutes, and both counted, each beside the other. That close,
two tracks with points look the same whether they are one person or two standing together, and the user wants one person
shown as one: a room showing two where one is alone is wrong. So a track that begins within 1 m of someone already counted
is the same body, after the rules above have had their say, until it has been more than 1 m from them for 3 s; from
then on it is someone else. Someone who walks up beside another person began further off and still counts, and when the
first track ends the second carries on. Lying down, one body is as long as the person: in a rehearsal on 11/4 going down
to the floor split the two 1.45 m apart, and they stayed 0.85 m apart lying there, so with either track's middle under
0.6 m the reach is 1.6 m. How far apart they are is the nearer of where they are shown and where the radar has them,
since Steady holds a track back where its person was when it slides without speed, and the two tracks of one body slide
that way: on 11/5 at 23:32 it kept one 1.11 m from the other while the radar had them 0.35 to 0.45 m apart, and the two
then counted as two for nearly 8 minutes. Replayed, frames showing two while the camera saw one person went from 5,871 to
none in that recording, with no other recording of 11/4 and 11/5 changed, and the class recordings of 11/2 as before.

A track can also begin further off and come to someone. In the same rehearsal the chair being pulled up held a track that
began 1.13 m from the person, walked the 0.8 m that makes a doubtful track count, and sat 0.1 to 0.6 m from them for two
minutes. Holding together any two tracks that stay close would make a group of people one, so instead a doubtful track
has to walk upright to count, its middle UPRIGHT_M or more off the floor, as anyone walking in is: that chair's track was
0.19 to 0.78 m up all the while, and the person 0.85 to 1.64 m. Whether each of two close tracks shows a head of its own
was tried first, and could not tell one body from two: the middles of the upper-body points round the two tracks of one
person were over 0.35 m apart in 18% to 71% of frames, at five to ten points a frame.

It can be the other way round. In a rehearsal later on 11/4 someone got up from a desk and walked 1.3 m to a mat; the
tracker started a track beside them for that, and kept the one at the desk, unmoving, for over 90 s. Taken for part of
the person, the track that walked was hidden and the empty desk shown, sitting; once points from the person fell within
reach of it, as two. So when a track that began beside someone walks off upright MOVED_MM, to more than SAME_BODY_MM from
theirs, while theirs stays within LEFT_STILL_MM of where it was and is quiet (QUIET_POINTS in QUIET_MS), the walker is them
and the one left behind is nobody until it moves itself, or the walker's track ends. A person standing still among others
has points of their own, breathing, and is never left behind: without that, frames showing all three in the class
recording fell to 10.8%, and with the walker's end not handing back, a desk recording showed nobody 88% of the time.

In a group the tracker drops people standing still and starts them again beside someone else, so a new track nearer to
where someone lost was than to anyone shown is them found again, once, and a track hidden as part of someone is nobody
to find again later.

Replayed, the recordings of the split went from two people in 93%, 19% and 4.3% of frames to none, three single-person
evenings on the older profiles from up to 7.4% to up to 0.9%, with no frame more showing nobody. In the two class
recordings of 11/2, where three people stood within a metre, frames showing all three went from 18.5% to 14.4% and 6.4% to
5.8%, against 6.6% and 3.9% holding close tracks together.

The tracker also leaves a track behind and stops it dead. On 11/5 at 23:04 someone walked from a desk to 2.5 m away, and
their old track stayed 1.1 to 1.4 m from them for 32 s without the radar moving it at all, points from their raised arm
round it: the room showed two people while they raised and waved a hand. At noon that day such tracks sat 0.2 to 1.3 m
from them for up to 32 s. Someone sitting still is stopped dead too, alone at a desk that morning for up to 105 s, but
with nobody moving beside them. So a track the radar has not moved for 2 s, or moved no more than 6 times in 3 s, is
nobody while one within 1.5 m of it moves. Not where there may be two people: in class on 11/2 three people standing
still near each other held tracks the radar did not move either, and hiding them took frames showing all three from
16.6% and 14.4% to 3.5% and 2.1%. Two people show as two tracks moving at once, each with points of its own, further
apart than one body's points reach: 1.6 m for 1 s happened in every class recording and in none of one person at home
on 11/4 and 11/5, where the longest was 0.75 s. Seen within 10 minutes, or before the radar has watched that long,
nothing is hidden. Replayed, frames showing two while the camera saw one person went from 836 to 342 at noon on 11/5,
553 to 73 that evening and 501 to 237 on the night of 11/4; the coached round at noon read posture right with one
person shown in 87.8% of frames against 80.4%, and the class recordings, rehearsals and seat trials came out as before.

At noon some of it was left. Sitting still 3.1 m off, the person's own track was stopped by the radar 1 to 7 s at a
time, and the old one 0.6 m from them for 16 to 32 s; standing, the old track sat 0.2 m from theirs, the two moving by
turns. With nobody else seen, a track still 10 s longer than one within 1.5 m of it is nobody too, and of two tracks
within TWIN_MM frame after frame for TWIN_FRAMES the stiller is the same body as the other. Frames showing two while
the camera saw one went on from 342 to 220 at noon, the round read right with one person shown in 90.6% of frames, and
nothing else changed: the class recordings, rehearsals, seat trials, and every check and alert of 11/4 and 11/5.

The radar also holds tracks right beside itself. At the desk on 11/4 from 22:39, someone sitting 0.7 to 1.2 m from it
had a second track 0.12 to 0.4 m from the radar at its own height, where an arm reaches across the desk and no body can
be, for minutes at a time. They were hidden as part of it, or as still beside it moving, and the room showed the track
at the radar instead of them, or both; and Steady, believing a track that came nearer, held their place 0.25 m from the
radar for two minutes while the radar had them 0.8 to 0.95 m away. So a track nearer than AT_RADAR_MM across the floor
counts only while there is nobody else, nobody is taken for part of it or seen as still beside it, it is no sign of a
second person, and Steady never puts anyone there. Replayed, frames showing only the track at the radar while the
camera saw the person went from 3,152 to 315 that evening, the radar holding no other track then, and frames showing
two from 237 to none; nothing else changed, the class recordings, rehearsals, seat trials and every check and alert of
11/4 and 11/5 included.

Someone lying still with others standing near gives the radar next to no points: in class on 11/11 the track of a
person who lay down 1.7 m from someone standing had none from 8 s on, and was hidden as hollow for the rest of the 40 s
they lay there. A track left on a seat or where someone walked off has none either, and sinks; what a person lying down
has, and those have not, is the going down heard: upright (UPRIGHT_FROM_M), then the track and its points both under
LYING_M, with points all the way, and the track no further than a walk (MOVED_MM) from where it is over DESCENT_MS. The
two people lying down on 11/11 had moved at most 0.17 and 0.56 m in those seconds; tracks left behind by someone walking
out moved 0.95 to 1.11 m (11/5 21:46, 11/9 21:29, 11/10 11:59), and taken for going down, were asked and told about in
an empty room once they were lost. With tracking.heard_down on, a track heard going down is not hidden as hollow while
it is down, until its points show it up again (UP_AGAIN_M). Nor, by any filter, is one the posture rules hold on the
floor, heard going down or by its own points whatever its height (postures.py), while the radar has had its number in
every frame since and it is within a walk of where they held it (_held, reviews of P3BF and P3BG).

Someone down can also lose their track to someone else. On 11/21 at 20:56 a person was on the floor 2.9 m from the radar,
the user at the desk; the user walked round behind them, where their track was lost 1.2 m off, and walking back past
them the radar moved the floor track onto the user, 0.6 m sideways in 0.35 s while it rose from 0.73 to 1.0 m, and on
to the desk. Track after track then began where the person still was, 0.45 to 0.8 m up, with 1.2 to 3.7 points a frame
near them and nearly all of those moving. None walked, all were past HEARD_REACH_MM, and with 2 points or more in only
10% to 17% of their frames none was kept alive: for 20 minutes nobody was counted there, and someone on the floor was
never asked about. A track on someone down that is simply lost does the same once the next one there comes after
RETURN_MS: that evening at 21:02 the last frame of one was 1.06 m off them, and the next began 32 s later. So with
tracking.found_down on, where a counted track is down, under UPRIGHT_M, is the middle of where it was over DOWN_SPOT_MS;
that is kept for FOUND_DOWN_MS once the track is lost within TAKEN_MS of being down there, or gets up and goes RETURN_MM
from there while someone else has been within LYING_MM of the spot within TAKEN_MS; and a new track beginning down low
within RETURN_MM of it is them, counted at once. Someone getting up with nobody near leaves nothing behind.
Replayed, that evening from 20:57 the person was shown in 75.4% of frames instead of none, on the floor in 74.7%, asked
about at 21:07:27, 40 s after the sofa area was redrawn off them, and told about at 21:08:47. In the other 69 recordings
no check, alert or floor reading changed; 521 of 5,171,057 frames showed one more person, and of the 244 the camera saw,
9 came nearer what it saw and 235 went further, 184 of them in class on 11/18 at 16:41: someone got up from a low seat,
0.57 to 0.63 m, between two others and walked off, and the track then begun on the seat counted as them for 14.6 s.
Frames of three-person steps showing three went from 53.18% to 52.94%, and seated postures read right among several
people from 49.42% to 51.06%."""
from collections import deque
import math
from statistics import median

from .protocol import by_track, frames_at

MOVED_MM = 800        # how far a doubtful track must get from where it began
RETURN_MM = 1000      # the tracker loses people who keep still, and finds them again about here
RETURN_MS = 30_000
FORGET_MS = 1500      # after this the tracker may give the id to something else
BACK_MS = 1000        # the clock this much behind the last frame was put back (postures.BACK_MS): since goes back too
BACK_KEPT_MS = 30_000 # a number back this soon where someone was kept as down is shown that frame (_back): as long as
                      # the posture rules keep a track gone, for one begun there to take over (postures.FORGET_MS)
HEARD_FRAMES, HEARD_POINTS = 10, 2   # this many frames with this many points on a track is a body
HEARD_REACH_MM = 1600 # false tracks further out than this can carry points too
APART_MM = 1300       # closer to someone than this, it may be the same person
LIVE_FOR_MS = 3000    # a doubtful track the radar has kept moving this long, frame after frame...
LIVE_MOVED = .6       # ...moving it in this share of those frames...
LIVE_POINTED = .8     # ...with HEARD_POINTS or more round it in this share...
FAR_REACH_MM = 3200   # ...and this near the radar, while someone else is counted, is a body further out than HEARD_REACH_MM
BESIDE_MM = 800       # a held person's track turning up again lands this close; people standing together are closer than 1.3 m
WOBBLE_MM = 500       # a body's points wander this far with nobody going anywhere
SETTLED_MM = 100      # someone held stays held until their track is back this close
ARM_REACH_MM = 1000   # a raised arm pulls a track no further than this from its person
MOVING_POINTS, MOVING_MS = 6, 2000   # this many fast points this recently is someone moving. A sitter fidgets up to about here
FOUND_SINCE_MS = 2000 # a track that turns up this long before someone is held can still be them; one there longer is someone else
GHOST_MS, GHOST_POINTS = 10_000, 10   # fewer points than this round a track for this long: nobody is there
QUIET_MS, QUIET_POINTS = 3000, 2      # nor with this few for this long, once the node has said so frame after frame
HOLLOW_MEMORY_MS = 60_000             # a track hollow this recently, landing on someone, is still not them
TWIN_MM = 450         # two people's centres stay further apart than this; two tracks on one person sat 26 cm apart at the median
TWIN_FRAMES = 10      # that close for this many frames in a row is one person
TWIN_APART_MM = 700   # and they are two again once this far apart
SAME_BODY_MM = 1000   # a track that began this close to someone counted is them until it is further off than this...
CLEAR_MS = 3000       # ...for this long: the two tracks of one body wander past it now and then
LYING_MM, LYING_M = 1600, .6           # someone lying down is this long: with either track this low, SAME_BODY_MM grows to it
DESCENT_MS, UPRIGHT_FROM_M = 8000, .9    # heard going down: this high, then under LYING_M, all of it within MOVED_MM
UP_AGAIN_M = .75                       # up again with points over this (postures.OFF_FLOOR_M)
UPRIGHT_M = .8        # a doubtful track counts once it has walked with its middle this high, as people walk in upright
LEFT_STILL_MM = 300   # a track that has stayed this close to where it was while one beside it walked off was left behind
SPLIT_UP_M = 1.6      # a track centred this far off the floor is an arm or a head, not the middle of a body...
SPLIT_LOWER_M = .4    # ...when another track this much lower is within SPLIT_APART_MM: one person in two tracks
SPLIT_APART_MM = 1000
SPLIT_MS = 1000       # a track's height is the median of this long
SPLIT_YOUNG_MS = 3000  # a track this new, beside an older one, goes at once
MIRROR_BEARING_DEG = 15     # a track this close in bearing to someone...
MIRROR_RANGE = (1.8, 3.4)   # ...this many times as far off...
MIRROR_SHARE, MIRROR_MS = .25, 3000   # ...with no more than this share of their points over this long is their reflection
MIRROR_CLOSE_M = .75        # and close to the radar, whatever its points, at 1.8 to 2.6 times as far...
MIRROR_CLOSE_DEG = 30       # ...within this of their bearing
AT_RADAR_MM = 400     # a track nearer the radar than this across the floor is its own clutter or an arm on the desk
STILL_MS = 2000       # a track the radar has not moved for this long, while one near it moves, is nobody...
STILL_NEAR_MM = 1500  # ...that near...
STALE_MS, STALE_MOVES = 3000, 6   # ...and moved no more often than this over this long is as good as not moved at all...
COMPANY_MM, COMPANY_MS = 1600, 1000   # ...unless two people have been seen: two tracks this far apart moving at once this long,
COMPANY_POINTS = 10   # each with this many points of its own a second where the node says so,
COMPANY_MEMORY_MS = 600_000   # this recently, or before the radar has been watched this long
LIVE_MS, LIVE_SHARE = 1000, .6   # moving: the radar moved it in this share of the frames over this long
STALER_MS = 10_000    # so is one still this much longer than one near it, and of two within TWIN_MM for TWIN_FRAMES the
                      # stiller is the same body
DOWN_SPOT_MS = 10_000   # where someone down is: the middle of where their track was while low, over this long
TAKEN_MS = 10_000       # a track lost this soon after it was down, or that got up and went with someone else within
                        # LYING_MM of that spot this recently, may have left them there...
FOUND_DOWN_MS = 60_000  # ...and a new track down low there within this long after is them found again (found_down)


def spot(target):
    return target.get("x_mm", 0), target.get("y_mm", 0)


class Track:
    def __init__(self, x_mm, y_mm, person, owner):
        self.owner = owner        # the People it belongs to, whose rate counts of frames go by
        self.x_mm = x_mm
        self.y_mm = y_mm
        self.person = person
        self.heard = 0
        self.first_ms = 0
        self.points = deque()     # (t_ms, points round it) from a node that sums up every track
        self.hollow_ms = None     # when it last had next to no points for GHOST_MS
        self.last_ms = 0
        self.heights = deque()    # (t_ms, z_mm from the radar) over SPLIT_MS
        self.quiet_ms = None      # when it last had next to no points for QUIET_MS
        self.beside = None        # the counted track it began beside, while it has not got clear of them
        self.beside_at = None     # where that track was when this one began
        self.now = (x_mm, y_mm)   # where it is in the latest frame
        self.left = None          # where it was left behind by its person walking off, or None
        self.left_by = None       # the track that walked off from it
        self.walked_ms = None     # when it first got MOVED_MM from where it began, upright
        self.clear_ms = None      # since when it has been further off than SAME_BODY_MM
        self.raw = None           # where the radar itself last put it, and since when exactly there
        self.raw_ms = None
        self.moves = deque()      # when the radar moved it, over STALE_MS
        self.recent = deque()     # (t_ms, moved by the radar, points the node counted or None) over LIVE_MS
        self.descent = deque()    # (t_ms, height m, x_mm, y_mm) in frames with points on it, over DESCENT_MS
        self.down_heard = False   # heard going down to the floor, and not seen up since
        self.lows = deque()       # (t_ms, x_mm, y_mm) while counted and down low, over DOWN_SPOT_MS
        self.down_spot = None     # (x_mm, y_mm, t_ms): the middle of those, and when it was last down there

    def note_points(self, motion, t_ms):
        if motion is not None:
            self.points.append((t_ms, motion.get("near", 0)))
        while self.points and t_ms - self.points[0][0] > GHOST_MS:
            self.points.popleft()
        # A node from 11/2 speaks of every track in every frame; an older one only of the nearest, now and then, and a few
        # frames of that are no reason to call anyone hollow.
        told_long = (t_ms - self.first_ms >= GHOST_MS and len(self.points) >= GHOST_MS // 100 * .7 * self.owner.rate
                     and t_ms - self.points[0][0] >= GHOST_MS * .8)
        if told_long and sum(n for _, n in self.points) < frames_at(GHOST_POINTS, self.owner.rate):
            self.hollow_ms = t_ms
        quiet = [n for seen_ms, n in self.points if t_ms - seen_ms <= QUIET_MS]
        if (t_ms - self.first_ms >= QUIET_MS and len(quiet) >= QUIET_MS // 100 * .7 * self.owner.rate
                and sum(quiet) <= frames_at(QUIET_POINTS, self.owner.rate)):
            self.quiet_ms = t_ms

    def lately(self, t_ms):
        """Points round it over the last MIRROR_MS, or None unless the node said frame after frame."""
        points = [n for seen_ms, n in self.points if t_ms - seen_ms <= MIRROR_MS]
        return sum(points) if len(points) >= MIRROR_MS // 100 * .7 * self.owner.rate else None

    def solid(self, t_ms):
        return bool(self.points) and t_ms - self.points[-1][0] <= 1000 and sum(n for _, n in self.points) >= frames_at(GHOST_POINTS, self.owner.rate)


class Place:
    """Where a track's person is, as far as the radar has shown."""

    def __init__(self, target, owner):
        self.owner = owner    # the Steady it belongs to, whose rate counts of points go by
        self.settle(target)
        self.told = False     # the radar node has said something about the points near this track
        self.fast = deque()   # (t_ms, fast points)
        self.found = None     # the track that has taken over from this one
        self.held = False     # shown here, wherever the track has got to
        self.held_ms = None   # since when
        self.seen = spot(target)   # where the track itself last was
        self.born_ms = 0
        self.last_ms = 0

    def settle(self, target):
        self.x_mm, self.y_mm = spot(target)
        self.z_mm = target.get("z_mm", 0)

    def note(self, motion, t_ms):
        if motion:
            self.told = True
            if motion.get("toward", 0) + motion.get("away", 0):
                self.fast.append((t_ms, motion.get("toward", 0) + motion.get("away", 0)))
        while self.fast and t_ms - self.fast[0][0] > MOVING_MS:
            self.fast.popleft()

    @property
    def moving(self):
        return sum(count for _, count in self.fast) >= frames_at(MOVING_POINTS, self.owner.rate)

    def off(self, x_mm, y_mm):
        return math.hypot(x_mm - self.x_mm, y_mm - self.y_mm)


class Steady:
    rate = 1.0   # frames a second over 10; the counts here were tuned at 10

    def __init__(self):
        self.places = {}
        self.left = []   # places of tracks that ended

    def _begin(self, target, t_ms):
        """The tracker often ends a still person's track and begins again on the reflection. That is still them."""
        place = Place(target, self)
        place.born_ms = t_ms
        x_mm, y_mm = spot(target)
        nearby = [old for old in self.left if math.hypot(x_mm - old.seen[0], y_mm - old.seen[1]) <= BESIDE_MM]
        if nearby:
            old = max(nearby, key=lambda left: left.last_ms)
            self.left.remove(old)
            place.x_mm, place.y_mm, place.z_mm, place.told = old.x_mm, old.y_mm, old.z_mm, True
        self.places[target["id"]] = place
        return place

    def _forget(self, t_ms):
        ended = [key for key, place in self.places.items() if t_ms - place.last_ms > FORGET_MS]
        self.left += [self.places.pop(key) for key in ended if self.places[key].told]
        for key in ended:
            self.places.pop(key, None)
        self.left = [place for place in self.left if t_ms - place.last_ms <= RETURN_MS]

    def among(self, targets, t_ms, motion=None, armed=()):
        """This frame's targets, with anyone only the track has moved put back, and in the same form and order. armed
        holds the tracks a raised hand is drawn for.

        A raised arm moves the track too. Clutter removal leaves a still body few points and the moving arm many, and on
        11/3 at 16:51 someone sitting on a chair 1.1 m away who raised an arm had their track pulled 0.77 m along it and
        up to 1.6 m off the floor: the page walked them over and read them standing. So while a hand is up the person
        stays where they were, until the track is further off than an arm reaches."""
        self._forget(t_ms)
        held, pinned = {}, {}
        for target in targets:
            place = self.places.get(target["id"]) or self._begin(target, t_ms)
            place.last_ms = t_ms
            place.seen = spot(target)
            told = motion and motion.get("track") == target["id"]
            place.note(motion if told else None, t_ms)
            x_mm, y_mm = spot(target)
            arm = target["id"] in armed and place.told and place.off(x_mm, y_mm) <= ARM_REACH_MM
            nearer = place.found is None and math.hypot(x_mm, y_mm) < math.hypot(place.x_mm, place.y_mm)
            if (not arm and math.hypot(x_mm, y_mm) >= AT_RADAR_MM
                    and (place.moving or not place.told or nearer or (not told and place.off(x_mm, y_mm) <= WOBBLE_MM))):
                place.settle(target)  # the node speaks of one track a frame, so silence is no reason to stop following
            was_held = place.held
            place.held = not arm and place.off(x_mm, y_mm) > (SETTLED_MM if place.held else WOBBLE_MM)
            if place.held and not was_held:
                place.held_ms = t_ms
            if place.held:
                held[target["id"]] = place
            elif arm and place.off(x_mm, y_mm) > SETTLED_MM:
                pinned[target["id"]] = place
        steady = []
        for target in targets:
            place = held.get(target["id"])
            if target["id"] in pinned:
                place = pinned[target["id"]]
                steady.append({**target, "x_mm": place.x_mm, "y_mm": place.y_mm, "z_mm": place.z_mm, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0})
            elif place is None:
                steady.append(target)
            elif not self._found(place, targets, held):
                steady.append({**target, "x_mm": place.x_mm, "y_mm": place.y_mm, "z_mm": place.z_mm, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0})
        return steady

    def holding(self, track):
        """Is this track somewhere its person is not?"""
        place = self.places.get(track)
        return bool(place and place.held)

    def _found(self, place, targets, held):
        """A track settled beside them is them again, and they go where it goes. One walking past is someone else, and
        so is one that was beside them before their track wandered off."""
        others = {target["id"]: target for target in targets if target["id"] not in held}
        if place.found not in others:
            beside = [key for key, target in others.items() if not self.places[key].moving
                      and self.places[key].born_ms >= place.held_ms - FOUND_SINCE_MS and place.off(*spot(target)) <= BESIDE_MM]
            place.found = beside[0] if beside else None
        if place.found is None:
            return False
        place.x_mm, place.y_mm = spot(others[place.found])
        return True


class People:
    rate = 1.0       # frames a second over 10; the counts here were tuned at 10
    radar_m = 1.46   # how high the radar is, which the caller says
    heard_down = False   # tracking.heard_down: someone heard going down is not hidden as hollow, which the caller says
    found_down = False   # tracking.found_down: someone down whose track went off with another body is found again

    def __init__(self):
        self.tracks = {}
        self.last_seen = {}  # id: where a person was, kept a while after their track ends
        self.close = {}      # (older id, younger id): frames in a row the two have been within TWIN_MM
        self.split = {}      # (higher id, lower id): frames in a row the two have looked like one person split in two
        self.raw = {}        # id: where the radar itself put the track this frame
        self.company_ms = None   # when two people were last seen moving at once
        self.watched_ms = None   # since when this has been watching
        self.together_ms = None  # since when two have been, this time
        self.alone_close = {}    # (id, id): frames in a row two have been within TWIN_MM, with nobody else seen
        self.down_spots = {}     # id: (x_mm, y_mm, t_ms) where someone down was when their track was lost or went off
        # those the posture rules held on the floor as of the last frame, heard going down or by their own points, which
        # the caller says before each: {id: (t_ms, x_mm, y_mm) since when under that number, and where} (_held)
        self.sunk = {}
        self.since = {}    # id: since when the radar has had it in every frame that came (_held, Postures.since)
        self.frame_ms = None   # when the last frame came
        self.kept = set()  # those shown this frame because they are down (_held), whatever the filters said
        self.kept_ms = {}  # id: when it was last so (_back)
        self.came_ms = {}  # id: the last frame that came with it, before this one (_back)
        self.bodies = set()   # those of this frame the radar moves as a body, with points of their own (_moving), shown
                              # or not: a helper hidden as part of someone is one, a track left behind is not (Postures)

    def _expected(self, x_mm, y_mm, here):
        alone = not any(key in here and track.person for key, track in self.tracks.items())
        return alone or any(math.hypot(x_mm - x, y_mm - y) <= RETURN_MM for x, y, _ in self.last_seen.values())

    def _hollow(self, shown, t_ms):
        """Tracks with no body on them, now or a moment before landing on someone. Only from a node that sums up every
        track, and only while someone with points is here: an occupied room shown empty is the worse mistake.

        On 11/2 in class the radar kept a track for minutes on a seat someone had left, 0 to 4 points in each 5 s, and
        when they sat down again its old track took their points and showed as a second person 26 cm away. Someone
        really sitting there had 30 to 60 points a second; alone at a desk at home on 11/1 it was under 10 points in 5 s
        for 4 of 266 sitting spells. Two people standing close both have points, so distance alone is never enough: 8%
        of pairs in class were under 40 cm.

        Ten seconds is long to wait. On 11/3 at 15:35 the radar kept the track of someone who had walked 1.1 m to their desk
        for 20 s, and two people were shown all that while; the track had 6 to 17 points in each 3 s, against 290 to 380
        on the person, and then none. So a track with at most 2 points in the last 3 s goes too, while someone else with
        points is here and not that quiet. Allowing 16 caught that track sooner, but on 11/2 at 13:14, three people
        about, frames showing only one of them went from 11% to 21%, so it stays at 2.
        Replayed, someone alone at a desk on the evening of 11/2 was shown exactly as before."""
        empty = {target["id"] for target in shown if t_ms in (self.tracks[target["id"]].hollow_ms, self.tracks[target["id"]].quiet_ms)}
        if not any(self.tracks[target["id"]].solid(t_ms) and target["id"] not in empty for target in shown):
            self.close = {}
            return shown
        hidden = set(empty)
        close = {}
        for i, a in enumerate(shown):
            for b in shown[i + 1:]:
                was = {key: self.tracks[key].hollow_ms for key in (a["id"], b["id"])
                       if self.tracks[key].hollow_ms is not None and t_ms - self.tracks[key].hollow_ms <= HOLLOW_MEMORY_MS}
                if not was:
                    continue
                pair = (a["id"], b["id"])
                gap = math.dist(spot(a), spot(b))
                frames = self.close.get(pair, 0)
                if gap <= TWIN_MM or (frames >= frames_at(TWIN_FRAMES, self.rate) and gap <= TWIN_APART_MM):
                    close[pair] = frames + 1
                    if close[pair] >= frames_at(TWIN_FRAMES, self.rate):
                        hidden.add(max(was, key=was.get))
        self.close = close
        return [target for target in shown if target["id"] not in hidden or self._kept_down(target)]

    def _heard_going_down(self, track, target, motion, t_ms):
        """Notes whether the track has been heard going down to the floor: see the module's last paragraph."""
        if not motion or not motion.get("near"):
            return
        height = target.get("z_mm", 0) / 1000 + self.radar_m
        points = motion.get("height_m", 0) + self.radar_m
        x_mm, y_mm = spot(target)
        track.descent.append((t_ms, height, x_mm, y_mm))
        while t_ms - track.descent[0][0] > DESCENT_MS:
            track.descent.popleft()
        if height > UP_AGAIN_M:
            track.down_heard = False
        elif (height < LYING_M and points < LYING_M and any(h >= UPRIGHT_FROM_M for _, h, _, _ in track.descent)
              and all(math.hypot(x - x_mm, y - y_mm) <= MOVED_MM for _, _, x, y in track.descent)):
            track.down_heard = True   # down where they stood: someone walking out goes further than a body's length

    def _kept_down(self, target):
        """Someone heard going down (heard_down) is not hidden as hollow while their track is down. Someone down with a
        person standing beside them gives next to no points."""
        track = self.tracks[target["id"]]
        return self.heard_down and track.down_heard and target.get("z_mm", 0) / 1000 + self.radar_m < LYING_M

    def _held(self, target):
        """Is this someone down whom no filter hides (among)? Held on the floor by the posture rules, heard going down or
        by their own points whatever their track's height (sunk, which the caller says, as state._fill has it), and only
        while it is plainly the same body: the radar has had this number in every frame that came since the posture
        rules held it (since), and the track is no further than a walk (MOVED_MM, the posture rules' DESCENT_M) from
        where they held it. Heard going down by these rules alone (_kept_down) keeps a track from being hidden as hollow,
        as before, and no more: in the 11/21 evening replayed (b025v3, 11/26) the second track of someone seated behind
        the desk was heard so, kept from the filters that had hid it, read on the floor, jumped 3.6 m across the room
        with it and was asked and told about there, nobody being there.

        Review of P3BG: kept from hollow alone, someone held down beside a helper who stood still was hidden again by
        _still once ten minutes had gone with nobody seen moving at once, and the hold went by when the posture rules had
        last seen the number and where, so a number back after a break, its new track drifting a little each frame,
        was held as them. Across 37 recordings of 11/11 to 11/22 (1,209,986 frames, 11/25) the radar never left a number
        out of a frame that came and gave it back within 3 s: each of the 93 that came back did so 3 s or more later,
        and two in three of them more than 0.8 m from where they had been. So a number missing from one frame that came is
        someone else from then on. Frames that did not come at all (a lost packet, the link stalled) say nothing of any
        number for as long as People keeps a track (FORGET_MS): 50 of those gaps were longer, and after one every number
        starts again here, as every track does in People.

        Review of P3BH: the walls of a drawn room chose before any of this, and someone held down against a wall, their
        track a little past its margin, was dropped there while anyone else was inside (state._in_the_room); they are
        kept there too, on this same hold (holds). A number that starts again here starts again in the posture rules
        and the body's still points as well (Postures.since, state._observe), so that what someone read before a break
        is not taken up by whoever has that number after it."""
        key = target["id"]
        since, held = self.since.get(key), self.sunk.get(key)
        x_mm, y_mm = spot(target)
        return (since is not None and held is not None and held[0] is not None and since <= held[0]
                and math.hypot(x_mm - held[1], y_mm - held[2]) <= MOVED_MM)

    def _back(self, target, t_ms):
        """Is this number, back in this frame after a break (since), one kept as down in the last frame that came with
        it (came_ms), within BACK_KEPT_MS, and no further than a walk from where they were held? Shown in this frame, so
        that the posture rules see it: they take it for a track begun where it is (Postures._lapse), and whether the
        hold goes on under it from now is theirs to say, by what else is near (Postures._handovers). Hidden, it was
        never seen there: someone down whose number one frame left out stayed hidden as hollow, and after the link
        stalled, as part of someone nearer the radar whose number came back too (review of P3BH)."""
        key = target["id"]
        held, kept_ms = self.sunk.get(key), self.kept_ms.get(key)
        x_mm, y_mm = spot(target)
        return (held is not None and kept_ms is not None and kept_ms == self.came_ms.get(key)
                and t_ms - kept_ms <= BACK_KEPT_MS and math.hypot(x_mm - held[1], y_mm - held[2]) <= MOVED_MM)

    def holds(self, target, t_ms):
        """Would this frame's target, at t_ms, be someone down whom no filter hides (_held, _back), before this frame is
        had? For the room's walls, which choose before People does (state._in_the_room): as since will have it once
        this frame is had, the number going on with no break, or back after one."""
        going_on = self.frame_ms is not None and t_ms - self.frame_ms <= FORGET_MS and target["id"] in self.since
        return self._held(target) if going_on else self._back(target, t_ms)

    def _split(self, shown, t_ms):
        """One person held as two tracks, one of them on a raised arm or the head.

        On 11/3 at 15:36, one person in a wave trial 1.9 m away was shown as two for most of the minute: raising a hand
        pulled a second track onto the arm, 0.2 to 0.4 m from the first and 1.7 to 2.0 m off the floor, and it stayed
        there, still, after the hand came down and they walked back to their desk 0.9 m from it. The middle of a body is
        lower: in about four hours of one person standing, sitting and waving at home on 11/2 and 11/3, a track shown as
        a person sat 1.6 m or more up for 0.1% to 1.4% of its seconds, and wherever it did with another track within
        0.7 m, the other was 0.4 m or more lower and the higher one mostly did not move at all. Replayed, that trial's
        frames showing two people went from 38% to 4%.

        In class on 11/2, three people in the room, the radar held three tracks in most frames, and this takes one of
        them away in a third of the frames that showed all three: for 9 of 28 minutes a track 1.96 m up, 0.45 m from
        someone 1.03 m up. That the radar was at 1.46 m then too, and that nobody's middle sits 1.96 m up, says it was an
        arm or a head as well, which fits the class saying three people were not always all found; but nobody wrote down
        who was where.

        Counting frames let a new track on the arm show for a moment first: in a seat trial on 11/3 at 17:38 a hand going
        up showed a second person for 0.9 s. A track that begins beside an older one, and is the higher, goes at once.
        Replayed, that trial's frames showing two went from 0.8% to none."""
        floor_mm = self.radar_m * 1000
        height = {target["id"]: median(z for _, z in self.tracks[target["id"]].heights) + floor_mm for target in shown}
        hidden, split = set(), {}
        for i, a in enumerate(shown):
            for b in shown[i + 1:]:
                high, low = (a["id"], b["id"]) if height[a["id"]] >= height[b["id"]] else (b["id"], a["id"])
                if (math.dist(spot(a), spot(b)) <= SPLIT_APART_MM and height[high] >= SPLIT_UP_M * 1000
                        and height[high] - height[low] >= SPLIT_LOWER_M * 1000):
                    split[high, low] = self.split.get((high, low), 0) + 1
                    young = t_ms - self.tracks[high].first_ms <= SPLIT_YOUNG_MS and self.tracks[high].first_ms > self.tracks[low].first_ms
                    if split[high, low] >= frames_at(TWIN_FRAMES, self.rate) or young:
                        hidden.add(high)
        self.split = split
        return [target for target in shown if target["id"] not in hidden]

    def _mirrored(self, shown, t_ms):
        """Someone's reflection: a track straight behind them, about twice as far, with few points.

        On 11/3 from 18:51 one person alone at home, sitting 1.7 m from the radar, was shown as two in a fifth of the
        frames for ten minutes: a track 3.8 to 4.3 m off, 0.3 to 0.7 m up, in their bearing, with 0 to 3 points a frame
        against their 10 or so, the radar's signal off them and a wall behind the radar and back. Behind someone, against
        that person: its points were a median 6% of theirs (90th percentile 37%), its range 2.1 to 3.1 times theirs and
        its bearing within 15 degrees in nine frames of ten. In class on 11/2, three people about, other people read a
        median 55% of the busiest one's points and 24 degrees or more off their bearing in nine pairs of ten. The walls
        did not help: none was drawn, and the track began inside them, 2.85 m off, before it slid out.

        Close to the radar the reflection is as strong as the person. At a desk 0.56 m away that evening a track 1.2 m
        off, 2.1 times as far and 24 degrees round, had as many points as them, 170 to 320 in 3 s, and showed a second
        person in 3.7% of 40 minutes. Within 0.75 m of the radar, a track 1.8 to 2.6 times as far within 30 degrees goes
        whatever its points: in the recordings with two and three people there was such a pair in 29 frames of 24,000."""
        polar = {target["id"]: (math.hypot(*spot(target)), math.degrees(math.atan2(*spot(target)))) for target in shown}
        lately = {target["id"]: self.tracks[target["id"]].lately(t_ms) for target in shown}
        hidden = set()
        for a in shown:
            ra, ba = polar[a["id"]]
            if not lately[a["id"]] or ra <= 0:
                continue
            for b in shown:
                rb, bb = polar[b["id"]]
                if b is a:
                    continue
                turn = abs((bb - ba + 180) % 360 - 180)
                faint = (lately[b["id"]] is not None and MIRROR_RANGE[0] <= rb / ra <= MIRROR_RANGE[1] and turn <= MIRROR_BEARING_DEG
                         and lately[b["id"]] <= MIRROR_SHARE * lately[a["id"]])
                close = ra <= MIRROR_CLOSE_M * 1000 and 1.8 <= rb / ra <= 2.6 and turn <= MIRROR_CLOSE_DEG
                if faint or close:
                    hidden.add(b["id"])
        return [target for target in shown if target["id"] not in hidden]

    def hollow(self, track, t_ms):
        """Has this track had next to no points for a while? Such a track is still shown while nobody with points is
        here, and is very likely nobody: on 11/2 at 19:23 and 19:52 the radar held a track 40 s where someone had walked
        to, with no point anywhere in the room, while someone really sitting has under 10 points in 5 s in 4 of 266
        spells. The page draws it faint."""
        entry = self.tracks.get(track)
        return bool(entry and entry.hollow_ms == t_ms)

    def _heard(self, track, target, targets, motion):
        """motion is what the node said of the points round this track this frame, if anything."""
        if motion and motion.get("near", 0) >= HEARD_POINTS:
            track.heard += 1
        x_mm, y_mm = spot(target)
        counted = [spot(other) for other in targets if other["id"] in self.tracks and self.tracks[other["id"]].person]
        return ((track.heard >= frames_at(HEARD_FRAMES, self.rate) and math.hypot(x_mm, y_mm) <= HEARD_REACH_MM
                 and all(math.hypot(x_mm - x, y_mm - y) > APART_MM for x, y in counted)) or self._kept_alive(track, target, counted))

    def _kept_alive(self, track, target, counted):
        """A doubtful track further out than HEARD_REACH_MM that the radar keeps moving with points of its own, as a body, while
        someone else is counted. counted is where the people counted are.

        On 11/11 in a classroom, two and three people standing and sitting 2.4 to 2.8 m from the radar, one of them was not
        counted for whole steps: the tracker had begun their track again when people's tracks swapped over, and the new one
        had walked under 0.55 m, began over RETURN_MM from anyone seen, and was past HEARD_REACH_MM. It had points every
        frame and the radar moved it in most of them, as it does a body, where a reflection or a track left behind barely
        moves. Such a track counts too, but only among others, not a counted person's reflection (MIRROR_RANGE in their
        bearing), not centred arm or head high, and within FAR_REACH_MM. Without those, frames showing two or more on 11/3
        from 18:51, one person and their reflection, went from 207 to 1,042, and at noon on 11/5 from 252 to 1,077.

        Replayed, the coached steps of 11/11 with two people read right in 68% of frames instead of 61%, with three in 39%
        instead of 26%: two people standing apart, and three in a triangle, from none to all. Two steps with three people
        sitting now show four, a leftover track that was hidden with the person no longer being masked. Thirteen other
        recordings, the evenings alone at home from 10/30 to 11/10, the reflection evening of 11/3, 11/5 at noon and in the
        evening, and four class recordings of 11/2, show exactly as before."""
        t_ms = track.last_ms
        if not counted or t_ms - track.first_ms < LIVE_FOR_MS:
            return False
        frames = [n for seen_ms, n in track.points if t_ms - seen_ms <= LIVE_FOR_MS]
        if len(frames) < LIVE_FOR_MS // 100 * .7 * self.rate:
            return False
        moved = sum(1 for moved_ms in track.moves if t_ms - moved_ms <= LIVE_FOR_MS)
        x_mm, y_mm = spot(target)
        reach, bearing = math.hypot(x_mm, y_mm), math.degrees(math.atan2(x_mm, y_mm))
        middle = sorted(z for _, z in track.heights)[len(track.heights) // 2] + self.radar_m * 1000 if track.heights else None
        if (moved < LIVE_MOVED * len(frames) or sum(n >= HEARD_POINTS for n in frames) < LIVE_POINTED * len(frames)
                or reach > FAR_REACH_MM or not self._upright_track(track) or (middle is not None and middle >= SPLIT_UP_M * 1000)
                or any(math.hypot(x_mm - x, y_mm - y) <= APART_MM for x, y in counted)):
            return False
        for x, y in counted:
            other = math.hypot(x, y)
            turn = abs((bearing - math.degrees(math.atan2(x, y)) + 180) % 360 - 180)
            if other and MIRROR_RANGE[0] <= reach / other <= MIRROR_RANGE[1] and turn <= MIRROR_BEARING_DEG:
                return False
        return True

    def among(self, targets, t_ms, motion=None, raw=None):
        """The targets of this frame that are people, in the same form and order. motion is the node's summary of one
        track, or a list of them, one per track. raw is the frame's targets as the radar put them, before Steady held
        anyone back, if they differ."""
        told = by_track(motion)
        self.watched_ms = self.watched_ms if self.watched_ms is not None else t_ms
        self.raw = {target["id"]: spot(target) for target in raw or targets}
        if self.frame_ms is not None and t_ms - self.frame_ms > FORGET_MS:
            self.since = {}   # no frame for longer than People keeps a track: every number starts again (_held)
        elif self.frame_ms is not None and t_ms < self.frame_ms - BACK_MS:
            # the clock was put back: so are the posture rules' times (Postures._put_back), and kept as it was, every
            # number held down was taken for one begun after its hold, and for one back after a break (Postures.since)
            by = self.frame_ms - t_ms
            self.since = {key: start - by for key, start in self.since.items()}
            self.kept_ms = {key: seen_ms - by for key, seen_ms in self.kept_ms.items()}
            self.came_ms = {key: seen_ms - by for key, seen_ms in self.came_ms.items()}
        self.frame_ms = t_ms
        self.since = {key: self.since.get(key, t_ms) for key in self.raw}
        here = {target["id"] for target in targets}
        if self.found_down:
            for key, track in self.tracks.items():
                if (key not in here and track.person and track.down_spot is not None
                        and track.last_ms - track.down_spot[2] <= TAKEN_MS):
                    self.down_spots[key] = (*track.down_spot[:2], track.last_ms)   # lost while down
        self.tracks = {key: track for key, track in self.tracks.items() if t_ms - track.last_ms <= FORGET_MS}
        self.last_seen = {key: spot for key, spot in self.last_seen.items() if t_ms - spot[2] <= RETURN_MS}
        self.down_spots = {key: spot for key, spot in self.down_spots.items() if t_ms - spot[2] <= FOUND_DOWN_MS}
        for target in sorted(targets, key=lambda t: math.hypot(*spot(t))):
            x_mm, y_mm = spot(target)
            track = self.tracks.get(target["id"])
            if track is None:
                track = self.tracks[target["id"]] = Track(x_mm, y_mm, self._expected(x_mm, y_mm, here) or self._found_down(target), self)
                track.first_ms = t_ms
                track.beside = self._began_beside(target, targets)
                track.beside_at = self.tracks[track.beside].now if track.beside is not None else None
            elif track.beside is not None and track.beside not in self.tracks:
                track.beside = None   # the body it began beside has gone, and its number may go to another
            track.last_ms = t_ms
            track.now = (x_mm, y_mm)
            self._note_raw(track, self.raw.get(target["id"], (x_mm, y_mm)), told.get(target["id"]), t_ms)
            if track.walked_ms is None and math.hypot(x_mm - track.x_mm, y_mm - track.y_mm) >= MOVED_MM and self._upright_track(track):
                track.walked_ms = t_ms
            if track.left is not None and math.hypot(x_mm - track.left[0], y_mm - track.left[1]) >= MOVED_MM:
                track.left = None   # it moved itself, so something is there after all
            track.heights.append((t_ms, target.get("z_mm", 0)))
            while t_ms - track.heights[0][0] > SPLIT_MS:
                track.heights.popleft()
            track.note_points(told.get(target["id"]), t_ms)
            self._heard_going_down(track, target, told.get(target["id"]), t_ms)
            track.person = (track.person or (math.hypot(x_mm - track.x_mm, y_mm - track.y_mm) >= MOVED_MM and self._upright(target["id"]))
                            or self._heard(track, target, targets, told.get(target["id"])))
            if track.person and track.beside is None and track.left is None:   # part of someone, or left behind, is nobody to find
                self.last_seen[target["id"]] = (x_mm, y_mm, t_ms)
                self._note_down(target["id"], track, t_ms)
        self._company(t_ms)
        shown = self._one_body(self._still(self._off_the_radar(self._mirrored(self._split(self._hollow(
            [target for target in targets if self.tracks[target["id"]].person], t_ms), t_ms), t_ms)), t_ms), t_ms)
        # someone down stays shown whatever any filter said (_held, review of P3BG): every filter chose for the others as
        # before, with them in or out of its list as before, and they are put back where they were in the frame
        self.kept = {target["id"] for target in targets
                     if self._held(target) or (self.since.get(target["id"]) == t_ms and self._back(target, t_ms))}
        self.kept_ms = {key: seen_ms for key, seen_ms in self.kept_ms.items() if t_ms - seen_ms <= BACK_KEPT_MS}
        self.kept_ms.update(dict.fromkeys(self.kept, t_ms))
        self.came_ms = {key: seen_ms for key, seen_ms in self.came_ms.items() if t_ms - seen_ms <= BACK_KEPT_MS}
        self.came_ms.update(dict.fromkeys(self.raw, t_ms))
        self.bodies = {target["id"] for target in targets if self._moving(self.tracks[target["id"]])}
        ids = {target["id"] for target in shown} | self.kept
        return [target for target in targets if target["id"] in ids]

    def _note_down(self, key, track, t_ms):
        """Keeps where a counted track is down low, and once it has got up and gone RETURN_MM from there with someone else
        that near lately, keeps that spot as one someone may still be down at: see the module's last paragraph."""
        if not self.found_down:
            return
        if not self._upright_track(track):
            track.lows.append((t_ms, *track.now))
            while t_ms - track.lows[0][0] > DOWN_SPOT_MS:
                track.lows.popleft()
            track.down_spot = (median(x for _, x, _ in track.lows), median(y for _, _, y in track.lows), t_ms)
            return
        if track.down_spot is None:
            return
        x_mm, y_mm, down_ms = track.down_spot
        if t_ms - down_ms > TAKEN_MS:   # up a while, where they were: they got up
            track.lows.clear()
            track.down_spot = None
            return
        if math.hypot(track.now[0] - x_mm, track.now[1] - y_mm) < RETURN_MM:
            return
        if any(other != key and t_ms - seen_ms <= TAKEN_MS and math.hypot(x - x_mm, y - y_mm) <= LYING_MM
               for other, (x, y, seen_ms) in self.last_seen.items()):
            self.down_spots[key] = (x_mm, y_mm, t_ms)   # went off with someone else's body
        track.lows.clear()
        track.down_spot = None

    def _found_down(self, target):
        """Does a new track begin down low where someone down was left by their track?"""
        if not self.found_down or "z_mm" not in target or target["z_mm"] / 1000 + self.radar_m >= UPRIGHT_M:
            return False
        x_mm, y_mm = spot(target)
        return any(math.hypot(x_mm - x, y_mm - y) <= RETURN_MM for x, y, _ in self.down_spots.values())

    @staticmethod
    def _off_the_radar(shown):
        """A track right at the radar only while there is nobody else."""
        return [target for target in shown if math.hypot(*spot(target)) >= AT_RADAR_MM] or shown

    @staticmethod
    def _note_raw(track, at, motion, t_ms):
        moved = at != track.raw
        if moved:
            track.raw, track.raw_ms = at, t_ms
            track.moves.append(t_ms)
        while track.moves and t_ms - track.moves[0] > STALE_MS:
            track.moves.popleft()
        track.recent.append((t_ms, moved, motion.get("near", 0) if motion else None))
        while t_ms - track.recent[0][0] > LIVE_MS:
            track.recent.popleft()

    def _still_ms(self, track, t_ms):
        """How long the radar has as good as not moved this track."""
        if t_ms - track.first_ms >= STALE_MS and len(track.moves) <= frames_at(STALE_MOVES, self.rate):
            return max(t_ms - track.raw_ms, STALE_MS)
        return t_ms - track.raw_ms

    def _moving(self, track):
        """Is the radar moving this track frame after frame, with points of its own where the node says?"""
        told = [n for _, _, n in track.recent if n is not None]
        return (len(track.recent) >= frames_at(5, self.rate) and sum(moved for _, moved, _ in track.recent) >= LIVE_SHARE * len(track.recent)
                and (not told or sum(told) >= frames_at(COMPANY_POINTS, self.rate)))

    def _company(self, t_ms):
        moving = [track.raw for track in self.tracks.values() if track.person and track.raw and self._moving(track)
                  and math.hypot(*track.raw) >= AT_RADAR_MM]
        if any(math.dist(a, b) > COMPANY_MM for i, a in enumerate(moving) for b in moving[i + 1:]):
            self.together_ms = t_ms if self.together_ms is None else self.together_ms
            if t_ms - self.together_ms >= COMPANY_MS:
                self.company_ms = t_ms
        else:
            self.together_ms = None

    def _alone(self, t_ms):
        """Has the radar watched a while, and seen nobody moving at once with anyone else lately?"""
        return not (t_ms - self.watched_ms < COMPANY_MEMORY_MS or (self.company_ms is not None and t_ms - self.company_ms <= COMPANY_MEMORY_MS))

    def _still(self, shown, t_ms):
        """Hides a track the radar has stopped while someone near it moves, or that it has stopped far longer than one near
        it, and the stiller of two that stay as close as one body's tracks, unless two people have been seen lately."""
        if not self._alone(t_ms):
            self.alone_close = {}
            return shown
        still = {target["id"]: self._still_ms(self.tracks[target["id"]], t_ms) for target in shown}
        gap = lambda a, b: math.dist(self.tracks[a].raw, self.tracks[b].raw)
        hidden = {key for key in still if still[key] >= STILL_MS and any(
            gap(key, other) <= STILL_NEAR_MM and (still[other] < STILL_MS or still[key] - still[other] >= STALER_MS)
            for other in still if other != key)}
        close = {}
        keys = sorted(still)
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                if gap(a, b) <= TWIN_MM:
                    close[a, b] = self.alone_close.get((a, b), 0) + 1
                    if close[a, b] >= frames_at(TWIN_FRAMES, self.rate):
                        hidden.add(max((a, b), key=lambda key: (still[key], self.tracks[key].first_ms)))
        self.alone_close = close
        return [target for target in shown if target["id"] not in hidden]

    def _began_beside(self, target, targets):
        """The nearest counted track within SAME_BODY_MM of a new one, or None. Not when it is nearer still to where
        someone was whose track has ended: the tracker drops people standing still and starts them again, and in a group
        that is beside someone else."""
        here = {other["id"] for other in targets}
        near = [(math.dist(spot(target), spot(other)), other["id"]) for other in targets
                if other["id"] != target["id"] and other["id"] in self.tracks and self.tracks[other["id"]].person
                and self.tracks[other["id"]].left is None and math.hypot(*spot(other)) >= AT_RADAR_MM]
        near = [(gap, key) for gap, key in near if gap <= SAME_BODY_MM]
        if not near:
            return None
        gap, key = min(near)
        lost = [(math.dist(spot(target), (x, y)), other) for other, (x, y, _) in self.last_seen.items() if other not in here]
        if lost and min(lost)[0] < gap:
            del self.last_seen[min(lost)[1]]   # found again, once: a second new track there is part of someone
            return None
        return key

    def walked(self, key):
        """When this track first walked MOVED_MM upright from where it began, or None."""
        track = self.tracks.get(key)
        return track and track.walked_ms

    def _raw_gap(self, a, b):
        """How far apart the radar itself has two tracks. Steady holds a track back where its person was when it slides
        without speed, and two tracks on one body slide that way."""
        return math.dist(self.raw[a], self.raw[b]) if a in self.raw and b in self.raw else math.inf

    def _upright(self, key):
        """Is this track's middle as high as someone walking? Without heights it is taken to be."""
        return self._upright_track(self.tracks[key])

    def _upright_track(self, track):
        heights = track.heights
        return not heights or median(z for _, z in heights) + self.radar_m * 1000 >= UPRIGHT_M * 1000

    def _lying(self, key):
        """Is this track's middle down near the floor?"""
        heights = self.tracks[key].heights
        return bool(heights) and median(z for _, z in heights) + self.radar_m * 1000 < LYING_M * 1000

    def _one_body(self, shown, t_ms):
        """Hides a track that began beside someone still shown and has not got clear of them, and one left behind."""
        for key, track in self.tracks.items():
            other = self.tracks.get(track.beside)
            if (other is not None and track.beside_at is not None and math.dist(track.now, (track.x_mm, track.y_mm)) >= MOVED_MM
                    and math.dist(track.now, other.now) > SAME_BODY_MM and math.dist(other.now, track.beside_at) <= LEFT_STILL_MM
                    and other.quiet_ms is not None and t_ms - other.quiet_ms <= QUIET_MS and self._upright_track(track)):
                other.left, other.left_by = other.now, key   # its person walked off in the other track
                track.beside = None
        for track in self.tracks.values():
            if track.left is not None and track.left_by not in self.tracks:
                track.left = None   # the walker's track has ended: this may be them again
        shown = [target for target in shown if self.tracks[target["id"]].left is None]
        where = {target["id"]: spot(target) for target in shown}
        kept = []
        for target in shown:
            track = self.tracks[target["id"]]
            other = where.get(track.beside)
            reach = LYING_MM if other is not None and (self._lying(target["id"]) or self._lying(track.beside)) else SAME_BODY_MM
            # alone, one up off the floor that has not itself gone WOBBLE_MM from where it began stays part of them, however
            # far they go: on 11/9 a track begun on a reflection 0.83 m from a seated person, 2 m up, was shown as a second
            # person once they rolled their chair back, though it moved 0.1 m and had 0 to 2 points a second. Down near
            # the floor it may be them going down, so that gets clear as before
            stayed = (self._alone(t_ms) and math.dist(track.now, (track.x_mm, track.y_mm)) < WOBBLE_MM
                      and self._upright_track(track))
            if other is not None and not stayed and min(math.dist(spot(target), other), self._raw_gap(target["id"], track.beside)) > reach:
                track.clear_ms = track.clear_ms or t_ms
                if t_ms - track.clear_ms >= CLEAR_MS:
                    track.beside = None   # got clear: someone else
            elif other is not None:
                track.clear_ms = None
            if track.beside is not None and other is not None:
                continue
            kept.append(target)
        return kept
