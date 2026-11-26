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
labelled recording from 94.6% to 96.4%, but the margins were set on those same two recordings.

Half of those 72 changes had no movement near them: the height had drifted, or the track had twitched. Nobody goes from
sitting to standing without moving, so sitting and standing now only swap with fast points or a walk in the last 15 s.
Going to the floor does not wait for that, because someone can get there with no fast points at all.

Sitting and standing are told apart by the mean of the highest point, not the track. Elevation has no interpolation, so a
reading lands on a grid of r/8. Walking past, the median of that drifts down with distance while the mean holds at 1.22 m
from 1.5 to 3 m, because the noise moves it between two grid lines. A track also stops updating when nothing moves.
The line under standing falls with distance for the same reason. mm-ADL, a public set of 11 people with a radar at 1.53 m,
agrees: mean over median took standing against sitting from 75% to 85% when put on our grid.

The highest point also stops a slumped sitter being called on the floor. Three readings of the track near 0.6 m had their
highest points at 0.84 to 1.05 m, where a person really on the floor had 0.43 m. All of this was chosen on recordings of
one person, and nobody has yet been measured sitting 2 m away.

A fast drop shows in the mean height of the points, not in the track or in Doppler: on mm-ADL at our resolution speed told
a fall from sitting down no better than chance, and a drop of 0.6 m within 1.5 s to below 0.6 m found 74% of falls on
people it had not seen. It also fires on 11% of sitting down and 16% of getting into bed, so it is only ever evidence. A
track that has lost its points keeps its last height for a long time, so a height is not trusted beyond 30 s without them.

Close by, all that was too slow. Someone 186 cm tall at a desk on 11/1 read 1.19 to 1.28 m sitting and 1.4 to 1.6 m
standing, yet sitting down took 8.7 s to show on the labelled recording and over 30 s at worst that day: the line sat on
top of the seated reading, stray points at 2 m held up a 5 s mean, and anyone who had walked was standing for 15 s. The
grid is fine enough there for a short median, which ignores the strays. So within 1.3 m the line is one height, crossed on
2 s of readings going down and 3 s coming up, with fast points in the last 5 s. Replayed, sitting down shows 2.7 s after
being asked on the labelled recording, and within 4.7 s every time at the desk on 11/1. The track's own height was tried
as a second way up and dropped: it stood sitters up, 37 changes in those 14 minutes became 55. All this is fitted to one
tall person. Someone shorter who gets up close by may keep reading as sitting until they walk.

On the max profile of 11/3 (32 height steps, four chirps added up) someone at a desk 0.75 m away who leaned in to reach
for something was stood up for 4 s: their highest point read 1.43 to 1.49 m, the radar's own height, where it reads 1.0 to
1.3 m sitting back. This radar measures height from two rows of antennas, and up close whatever is nearest its own height
pulls the reading there. Standing up puts the head above it now and then. Each time this rule stood someone up on the
labelled recording and at the desk on 11/1, 13% to 43% of the last 3 s of highest points were more than 0.1 m above the
radar; the lean-in had 11%, and three other changes on 11/3 that nobody wrote down had 3% to 8%. So standing up close by
needs 15%. Replayed, the labelled recording and the desk on 11/1 gave the same results as before, and the lean-in stayed
seated. Nobody has been labelled standing up close by on the max profile yet.

Further off it was the same on that profile. Someone sitting on a chair 1.1 to 1.5 m away and raising an arm now and
then was stood up 13 times in 84 s. Their highest point averaged 1.26 to 1.41 m over 5 s with no arm up, on the line or
over it, while standing 1.3 to 2.1 m away it averaged 1.38 to 1.79. What told them apart was the head: more than 0.1 m
above the radar in a median 0 to 3% of frames sitting, at any distance that day, and 27 to 44% standing. So the line
stands someone up only with the head up too, wherever heights land on lines no more than 0.14 m apart (to 2.2 m with
32 height steps; on 16 the far rule is as it was). Frames with an arm up are left out of it, those in which the node
counts arm points or a raised hand is drawn, and if they are most of the frames nothing changes until the arm comes
down: an arm raised high lifted the body's mean with it and slipped past both. The close-by rule also holds until the
track is 0.25 m past its edge, since a sitter's track there wandered across it and the rules took turns. Replayed, that
sitting went from 13 changes to 1 (sitting down), raising an arm high from 2 to 0, and standing in three wave trials
stayed standing throughout.

That still did not do. A seat trial on 11/3 (drills.py), on a chair 1.6 m away, found standing up read as sitting in
nearly every step that asked for it: standing in front of the chair 1.3 m away the highest point read 1.25 to 1.30 m,
under both lines, and the head showed above the radar in 3% to 8% of frames, no more than sitting. A sitter's raised arm
lifted every height these rules had, the track's and the points' mean included, to 1.05 to 1.22 m, where standing read
1.09 to 1.14. What held was the body's still points (Bodies): the arm moves, the body sitting or standing still is what
the radar's minor-motion pass reports at zero speed, and their median read 0.80 to 0.93 m in every sitting step, a hand
held up, a wave and a reach included, against 1.11 to 1.12 standing. Nearer the radar it reads higher, 1.02 m sitting
at a desk 0.75 m away and 1.08 standing 1.9 m away, so the line falls with distance, 1.15 m less 0.1 m a metre. On the
32-step grid from 1.1 m out, someone sitting stands up 0.05 m over it and someone standing sits 0.04 m under it; a
moment with too few still points changes nothing for 5 s, and after a walk being under the line at all is sitting. At
the desk it read too near the line to use, so nearer in nothing changed. Waving standing moves the body too and leaves
the legs still, which read as sitting in a wave trial, so someone standing stays so for 1.5 s after an arm was seen
moving. Replayed, the seat trial went from 50% of its steps' frames read right to 91%; four wave trials standing 1.9 m
away were read standing 96% to 100% of the time against 99% to 100%, and four spells at a desk sitting throughout.

Heights differ from person to person, and a line set by one cannot suit everyone. Replaying both seat trials with every
height scaled, it read a sitter 10% shorter right 95% and 89% of the time, one 8% taller 65% and 79%, as a taller
sitter reads near it, and 15% either way 48% to 76%. Measuring each person against their own level was tried three ways
on 11/3, and each did worse on the recordings: sitting still the reading swung as far as sitting differs from standing,
0.64 to 1.01 m within a minute on the chair, so a change from the last few seconds fired on it, and a level learned from
what had been read sitting or standing learned the misreadings too. A seat area marked on the room said it for a day:
someone who walked into one and stopped was sitting. On 11/4 areas were taken out of reading postures altogether, so
standing, sitting and the floor read the same anywhere in the room: someone standing on a mat inside a chair area 1.87 m
off in a fall rehearsal read sitting 29% of the time.

A seventh trial still stood a sitter up reaching forward, and sat someone standing down as they lowered a hand, as the
body's still points standing read as low as 0.79 m. So from 1.5 m out a sitter stands up and someone standing sits down
only when seen doing it: a burst of fast points, the track nearer the radar or further from it, and the highest points,
the track or the body after it where standing or sitting puts them (_stood_up, _sat_down). Replayed, each of the seven
trials changed posture exactly the four times it asked for, 4 to 6 s after each chime, and never otherwise; standing in
the wave trials went from 97% to 100% of the time, and sitting at a desk and on a chair close by read as before.

Where the move is clear sooner, it is taken sooner: from 1 s after the burst, over the last second, the highest points
at 1.25 m standing up (no reach read over 1.2), or 0.45 m back with them at 1.1 m or under sitting down (waving standing
kept them at 1.34). Replayed, the eight trials still changed exactly four times each, now a median 2.6 s after the chime
standing up and 2.9 s sitting down, against 5.

Calling it the floor when the highest points are low, whatever the track says, would catch a slow slide that leaves the
track up high. It was tried and dropped: seated people showed the same thing, and it gave a false alert in one evening.

Height alone cannot tell lying on a bed from sitting: on mm-ADL a bed read 0.74 m. With no areas in it, someone on a bed
reads as sitting; a bed or sofa area is what tells, and decides which waits apply there (rest.py).

Far off the grid cannot tell the floor from a chair at all. Readings land on lines r/8 apart below the radar, and the
highest point keeps a sitter off the floor only while it reads above 0.8 m. Mounted at 1.46 m, from 8 x 0.66 = 5.3 m away
even the first line under the radar is lower than that, so a seated head reads like someone on the floor. On 11/2
someone sitting at a desk 5.0 to 5.4 m away read on the floor in 15% of 38 minutes, their highest points at 0.79 m, and
the Hub asked three times whether they were all right and told staff once. The floor was only ever measured out to
2.8 m. So once that line is less than 0.1 m above 0.8 m, from 4.5 m at this height, a track has no posture, as without
elevation, and the long waits look after someone who really is down there. Taking the cut at 3.4 m, where the second
line goes under the floor line, was tried first: someone who walked out through a door 3.9 m away at 19:23 then lost
their standing posture and got an abrupt-stop alert. A track gets its posture back 0.2 m nearer, so that someone
standing at the line does not keep losing it.

The 16-bin grid is no better 3 m off. On 11/5 at noon someone sitting still on a chair 3.1 m away had the track 0.58 m up
and the highest points on the lines at 0.67 and 0.87 m, and read on the floor for 17 s; at 23:43 someone reclined at a
desk 1.45 m away, the highest points at 0.75 to 0.79 m, read on the floor for 15 s. The body's still points told them
apart: 0.41 to 0.64 m on that chair and 0.64 to 0.70 m at the desk, against 0.25 to 0.36 m sitting on the floor 3 m off
on 11/4 and at most 0.27 m lying there. So with no drop seen, someone upright whose body reads 0.4 m or more is not on
the floor, wherever the body tells. Replayed, both went; sitting on the floor read so at most 1 s later than before, and
the falls in the rehearsals and every check and alert of 11/4 and 11/5 came out as before.

Further off the body's line was too high for the 16-bin grid. Coached on 11/5 with the camera as the answer, the body's
still points read 0.83 to 0.99 m standing 2.4 to 2.5 m away and 0.66 to 0.76 m sitting 2.6 to 2.7 m away, landing on
lines 0.16 m apart there, against a line at 0.90 m: standing on the lower line was read as sitting just after the walk,
and stayed so, wrong in three of four steps standing there that evening. Sitting 3.1 m off they read 0.41 to 0.64 m, and
standing 3.1 m off on 11/4 0.86 to 0.87 m. So from 1.6 m the line falls to 0.81 m at 2.5 m and 0.76 m at 3.1 m. A hand
held still up counts among the still points, and in a rehearsal on 11/4 lifted a sitter's 2.7 m off to 0.96 to 1.14 m,
over that line: the line stands nobody up with an arm up or moving up there in the last 1.5 s. And lowering a hand
sitting 2.7 m off that evening lifted the body from 0.75 to 0.96 m for under 2 s with a burst, read as standing up where
they sat: a body risen so must still be up 2 s after the move. Replayed, the evening's coached round read posture right,
one person shown, in 91.1% of frames against 75.8%, standing far off in all of it against a quarter; the round at noon
came out as before, the rehearsals and seat trials no worse, and sitting and standing about the room on 11/4 and 11/5
against the camera exactly as before.

Someone upright goes on the floor only with points on them now (_floor_reading), for the tracks left behind of 11/5. But
someone lying still with others standing near gives next to none: in class on 11/11 a person who lay down 1.7 m from
someone standing had none from 8 s on, and read sitting, then nothing. Their going down was heard, as a track left
behind's is not: upright (UPRIGHT_FROM_M), then the track and the mean of its points both under FLOOR_M, with points
all the way, and the track no further than a walk (DESCENT_M, people.MOVED_MM) from where it is over DESCENT_MS:
lying down on 11/11 moved it at most 0.56 m, walking out and leaving a track behind 0.95 to 1.11 m. So with
tracking.heard_down on, a track heard going down may go on the floor with no points on it now, unless an upright track is within TWIN_M of it (one person's two tracks); the body's
still points and the highest points still say no as before, and the tracks
left behind of 11/5 (going down with no points, or with points at walking height) never were heard going down.

Every way onto the floor still went through the track's own height under FLOOR_M, and, with TOP_MIN frames of points,
the median of the highest of them under FLOOR_TOP_M (review C2-12, B-025). Neither need be the person's: the tracker can
leave a track's height where it was while little on it moves, and someone sliding slowly down moves little, and the node
takes the highest point from 0.8 m round the track, where someone beside them or a reflection may be. So their own
points may put them there too, whatever the track says (_sank, _came_down): the mean height of the points near the track
under SANK_LEVEL_M over SANK_HELD_MS, with points all along and now, every point under FLOOR_TOP_M in at least a quarter
of those frames, and the body's still points read under FLOOR_BODY_M and never over it meanwhile; and those points
SANK_DROP_M lower than the upper quarter of the SANK_WITHIN_MS before, so that someone who has sat as low all along is
not put down by them. Only where the body tells (_body_reads), and never for a low track beside an upright one
(_beside_upright). Seated people stay off it on what has been measured: on 11/21 someone sitting behind a desk 2.4 m
off, read on the floor by the track for 5 minutes, had their points at a median 0.60 m and their body at 0.43 to 0.78 m,
and the points had gone 0.17 m lower; sitting on a yoga mat that evening they read 0.44 and 0.48 m, and on a chair and
at a desk on 11/5 the body 0.41 to 0.70 m, against 0.25 to 0.36 m sitting on the floor and 0.27 m at most lying there.
Once on the floor with their points saying so, however they got there, the track rising over OFF_FLOOR_M does not get
them up: their own evidence must (_points_up). Not while anyone who may be someone else is within CROWD_M, a track read
upright or any other People shows there or sees moving as a body (_crowded), as the node and Bodies count that
person's points as theirs, nor for CROWD_KEPT_MS after one ended there, and then only where they went down; otherwise
their points up throughout FLOOR_HELD_MS, in most of its frames and now, and the body's still points seen up where they
tell, in a whole cloud seen since (review of P3BG: a helper People hid was not seen, and the body last read in a whole
cloud stood for every frame while parts of the clouds since were lost). A new track takes what the points said of the
floor only from the one track it can be (_handovers), and People hides nobody held down while it is plainly the same
track (people._held), nor do the walls of a drawn room (state._in_the_room). Review of P3BH: a number back after a break
in the frames is a track begun where it is (_lapse), and the body is dated by the clouds with still points near them,
its oldest point too (Bodies.seen, Bodies.since). A track gone further than DESCENT_M from where they went down is
let go to its own height, and so is read as before (review of P3BF: the floor let go on a helper's points after 120 s,
and held on a track walking off, it took care's concern along). Nothing here takes anyone off the floor sooner than
before. None of it has been tried on a recording of anyone sliding down slowly or going down beside someone else, and
someone down with a person standing over them has that person's points in every summary of theirs, so it does not see
them down either.

Their points put someone down whose track says otherwise only on the 32-step grid where heights land on lines no more
than HEAD_STEP_M apart (to 2.2 m off), and never nearer than BODY_FROM_M (1.1 m, _body_reads): not at all on the
16-step grid. Its margins are thin and to be measured (the unified test plan has the trials: a low stool, crouching,
kneeling, reaching down, sliding slowly off a chair, two people together): SANK_LEVEL_M is 0.02 m over the 0.48 m read
sitting on a yoga mat on 11/21; FLOOR_BODY_M 0.01 m under the 0.41 m of the lowest chair body of 11/5, and 0.04 m over
the 0.36 m of sitting on the floor 3 m off on 11/4; SANK_UP_M 0.15 m over SANK_LEVEL_M as OFF_FLOOR_M is over FLOOR_M,
and SANK_DROP_M 0.08 m over the 0.17 m the points went down behind the desk on 11/21: all but SANK_UP_M less than one
elevation step from 1.6 m out (0.1 m). Replayed over 73 recordings (11/3 to 11/21, b025v3 against e671cb4, and
against e671cb4 with the same care.py, on 11/26): no frame read on the floor before was not, in any. In 69 of them no
question or alert came later or went, and one alert more came, on 11/18 at 17:07, in a labelled floor step as the
person was getting up; standing read right less often, 92.7% of the labelled frames 1.5 to 2.5 m off against 95.0%, as
people are held down longer getting up. In the 11/21 evening the concern at the yoga mat, already told to staff, stayed
open where it had ended and been asked and told about again; and at 23:57 someone low inside the Sofa area, whom People
had hidden and care then asked and told about as lost on the floor, stayed shown there, where only the sofa rules apply."""
from collections import deque
import math
from statistics import mean, median

from .protocol import by_track, frames_at

STAND, SIT, FLOOR, LIE = "stand", "sit", "floor", "lie"
UPRIGHT = (STAND, SIT)
OFF_THE_FLOOR = (STAND, SIT, LIE)

FLOOR_M = .6             # below this a track is on the floor...
OFF_FLOOR_M = .75        # ...until it is above this
SEATED_M = 1.1           # below this it is sitting...
RISEN_M = 1.25           # ...until it is above this
MIN_WINDOW_MS = 1000     # less than this is a reading or two, and one frame can jump a whole elevation step
FORGET_MS = 30_000       # a track back within this is the same person, and keeps what was known about them
SAME_PLACE_M = 1.0       # so is a new track this close to where one ended
BACK_MS = 1000           # the clock this much behind the last frame has been put back: what was known moves with it
WINDOW_MS = 3000        # height is the median of this long, because single frames jump by a whole elevation step
WALKED_M = .8            # going this far within the window is walking
AFTER_WALK_MS = 15_000
TOP_MS, TOP_MIN = 5000, 5   # the highest point is averaged over this long, from at least this many frames with points
FLOOR_TOP_M = .8         # with its highest points above this, a track is not on the floor
HEARD_NOW_MS = 1500      # and with no drop seen, someone upright only goes down with TOP_MIN frames of points this recently
FLOOR_BODY_M = .4        # nor with the body's still points this high, where they tell (_body_reads)
FLOOR_HELD_MS = 2000     # and every reading this long must say so (_on_the_floor)
DESCENT_MS, DESCENT_M = 8000, .8      # heard going down: upright, then on the floor, all within this long and this far
UPRIGHT_FROM_M = .9      # (a walk, people.MOVED_MM: walking out moved a track left behind 0.95 m or more), this high
TWIN_M, TWIN_NOW_MS = .45, 300   # and no upright track this close (people.TWIN_MM: two people's middles are further apart)
SANK_LEVEL_M = .5        # on the floor by its own points (_sank): their mean height under this over SANK_HELD_MS, a
                         # median of the frames: 0.60 m sitting behind a desk on 11/21, 0.44 and 0.48 m on a yoga mat
SANK_UP_M = .65          # ...until over this for FLOOR_HELD_MS (_points_up), 0.15 m up as OFF_FLOOR_M is over FLOOR_M
SANK_HELD_MS, SANK_LEAST = 4000, 12   # that long, from at least this many frames with points
SANK_TOP_SHARE = .25     # every point near them under FLOOR_TOP_M in at least this share of those frames
SANK_DROP_M, SANK_WITHIN_MS = .25, 30_000   # and the mean this much under its upper quarter over this long before
                         # (_came_down): sitting behind that desk it went 0.17 m lower
CROWD_M = 1.2            # another upright track this close may have its points among theirs (the node's 0.8 m and half
                         # a body), and Bodies' still points too: while one is, their points never get them up (_points_up)
UP_FRAMES = 15, 11       # getting up by their points: frames with points over FLOOR_HELD_MS and over HEARD_NOW_MS, three
                         # in four of the 21 and the 16 a node that speaks of every track every frame gives at 10 a second
CROWD_KEPT_MS = FORGET_MS   # nor for this long after an upright track ended within CROWD_M of them: a track lost on
                         # the spot and begun again within this is the same person, so they may be there still
UP_WHERE_M = .45         # and then only with the track no further than this from where they went down (care.STILL_M, a
                         # resting track's wander); further than DESCENT_M it is let go to its height (_by_own_points)
# what a track keeps of the floor by its points (Track), which a number back after a break takes up only alone
# (_take_up); the last three, when its cloud was, the hold and where, start again under it whatever
FLOOR_BY_POINTS = ("sink", "sunk", "sunk_at", "sunk_ms", "crowd_ms", "body_low_ms", "body_up_ms", "body_up_from_ms",
                   "handed_from", "body_cloud", "held_ms", "held_at")
SEAT_LINE_M = 1.12       # the highest point is below this when sitting close by
SEAT_STEPS = 1.5         # and the line under standing falls 1.5 elevation steps for each metre away, .1875 m on 16 bins
SEAT_MARGIN = .025       # the margin around it, for each metre away
FAST_NEEDED, FAST_MS = 10, 15_000  # sitting and standing only swap with this many fast points this recently
NEAR_M = 1.3             # closer than this, sitting and standing are read by the line below...
NEAR_BACK_M = .25        # ...until this much further off again
NEAR_LINE_M = 1.33
NEAR_DOWN_M, NEAR_DOWN_MS = .04, 2000   # sitting is this far under the line, over this long
NEAR_UP_M, NEAR_UP_MS = .05, 3000       # standing is this far over it, over this long
NEAR_FAST_MS = 5000      # and both need the fast points this recently
HEAD_ABOVE_M, HEAD_SHARE = .1, .15   # and standing needs the highest point this far above the radar in this share of frames,
HEAD_STEP_M = .14        # close by, and further off where heights land on lines no further apart than this,
ARMLESS_SHARE = .6       # in frames with no arm up, which must be this share of them
BODY_MS, BODY_LEAST = 2000, 20   # the body's height is the median of its still points over this long, from this many
BODY_STILL_MM_S = 100    # still: slower than this, as the arm waving is not and the radar's minor-motion pass reports
BODY_NEAR_MM = 800       # the node's: points this close to a track are that person's
KNEE_M, TORSO_M = .7, (.85, 1.4)   # a seated person's knees are under this, off the floor, and their body between these
KNEE_OUT_M = (.25, .8)   # knees stick out of the body this far,
KNEE_BEHIND_M = .05      # and no further behind it, seen from the radar, than this: what is, is as likely the body's own reflection
FACING_MS, FACING_LEAST = 8000, 8   # which way they face, from their knees' points over this long, at least this many,
FACING_TOGETHER = .5     # pointing the same way: the mean of their directions at least this long
BODY_LINE_BY_M = ((1.1, 1.04), (1.6, .99), (2.5, .81), (3.1, .76))   # sitting is under this, standing over it, (metres
# off, line) and in straight lines between: to 1.6 m 1.15 m less 0.1 m a metre, as the seat trials of 11/3 had it
BODY_UP_M, BODY_DOWN_M = .05, .04     # by this much over it to stand someone up, under it to sit them down
BODY_FROM_M = 1.1        # nearer than this the line is too close to a sitter: someone at a desk 0.75 m away read 1.02 m
BODY_HELD_MS = 5000      # with too few still points a moment, what they last told stands this long
BODY_ARM_MS = 1500       # and someone standing stays standing this soon after an arm was seen up and moving
MOVE_BURST, MOVE_WITHIN_MS = 25, 6000   # standing up or sitting down: a second with this many fast points, this recently,
MOVE_AFTER_MS = 2500     # read from this long after it, once the move is over,
MOVE_READ_MS = 1000      # over at least this long,
MOVE_EARLY_MS = 1000      # or, from this long after it, the last MOVE_READ_MS where it is already clear:
STOOD_EARLY_TOP_M = 1.25   # the highest points this high standing up (a reach never read over 1.2 m),
SAT_EARLY_MOVED_M, SAT_EARLY_TOP_M = .45, 1.1   # and sitting down this far back, the highest points this low
MOVE_SETTLED_MS = 1000   # in the posture this long before it: walking up to a chair on 11/3 was read sitting 2.7 s, then stood up
MOVE_LEVEL_MS = 12_000   # against the level since the last change, over at most this long and up to a second before it
STOOD_MOVED_M = .25     # standing up the track goes this far as the body leaves the seat,
STOOD_SHORT_M, STOOD_STAYED_M = .15, .15   # or only this far, getting up where the feet were, but stays this much
                                            # nearer once the move is over (_stood_up)
STOOD_TOP_M, STOOD_TOP_RISE_M = 1.18, .1   # and the highest points read this high, and this much over sitting
CLOSE_STOOD_TOP_M = 1.21  # ending within NEAR_M, at least this high. Sitting there reads higher than further off: at a
# desk 1.0 m away on 11/5 the median was 1.12 to 1.14 m, 0.93 to 0.97 m at 1.3 m. At 23:02 someone rolled back in their
# chair from 0.9 to 1.34 m and in again, a burst with the track 0.36 m nearer and the highest points 0.97 then 1.19 m: read
# standing for 50 s, sitting all the while. The five stand-ups of the 11/3 seat trials that ended this close read 1.23 to 1.32
STOOD_BODY_RISE_M = .15  # or the body's still points rose this much, to over the line: standing up where they sat
BODY_RISE_HELD_MS = 2000 # and stayed up this long after the move, as it still is
OFF_FLOOR_MS = 8000      # just up from the floor, the line says whether they sit or stand
SAT_MOVED_M = .3       # sitting down it goes this far: 0.51 to 0.87 m in the seat trials, 0.35 m 1.3 m out, 0.37 m 3.2 m out,
SAT_TOP_M = 1.25         # with the highest points under this: 0.83 to 1.22 m after each, and 1.34 waving standing
SAT_DROP_M = .15        # and the track or the body's still points go this much lower than standing
LINE_UP_M, LINE_DOWN_M = .15, .3   # with no move seen, only this far over the line or under it changes them,
LINE_FOR_MS = 2000       # every reading this long, and the highest points too over STOOD_TOP_M or under LINE_TOP_M
LINE_TOP_M = 1.2
SAT_AT_MS = 3000         # where they sit is where the track was from MOVE_LEVEL_MS to this long ago, before standing up began
MOVES_FROM_M = 1.1       # those moves tell from this far out (BODY_FROM_M): the seat trials' chairs were 1.6 to 2.2 m off,
# and coached on 11/3 the chair 1.3 m off read right by them where the line flipped six times in 70 s
HELD_FROM_M = 1.5        # standing is held until a sit-down is seen from this far out, or once seen standing up: on 11/1
# someone rolled back from a desk 0.8 m off to 1.5 m, the line read them standing, and nothing then sat them down
# What a stand-up looks like changes with distance, (metres off, value) and in straight lines between. Far off fewer
# points move: 3.2 m off on 11/3 a stand-up was 24 and 25 fast points a second (12.5 frames a second; counted at 10, 19
# and 20), a seated wave 7 to 10. And the highest points read lower, close by as the head leaves the beam and far off as
# heights land on coarser lines: coached on 11/3 with the camera as the answer, standing read a median 1.39 m 1.0 to 1.6 m
# off, 1.18 at 1.6 to 2.6 and 1.08 at 2.6 to 3.6; sitting 1.11, 1.08 and 0.84. A stand-up 1.15 m off read 1.17 to 1.25.
MOVE_BURST_BY_M = ((2.5, 25), (3.0, 16))
STOOD_TOP_BY_M = ((1.3, 1.1), (1.6, STOOD_TOP_M), (2.5, STOOD_TOP_M), (3.0, 1.0))   # 1.6 to 2.5 m as the seat
# trials had it: a reach 1.87 m off read 1.17 m at the top
MOVE_BASE_MS = 30_000    # sitting, the highest points are the lower quarter of this long: an arm up reads as high as
SITTING_SHARE = .25      # standing, and someone may hold one up or wave a while before getting up
STOOD_KEPT_MS = 60_000   # seen standing up, close by they sit again only when seen sitting down, for this long
SEATED_WALKED_M = 1.2    # and a sitter walks only going this far within WINDOW_MS: an arm drags the track 0.74 m
SETTLED_MS = 1000        # this soon after a walk someone is still on their feet
WALKING_MS = 2000        # with fast points, a track that walked this recently is on its feet, however low its top reads
SAT_AFTER_WALK_M = .3    # unless every still point of the last second (SAT_AFTER_WALK_MS, SAT_AFTER_WALK_READS of them) is this
SAT_AFTER_WALK_MS, SAT_AFTER_WALK_READS = 1000, 8   # far under the line, the highest points are under LINE_TOP_M and no arm
                         # is up: on 11/9 sitting down on a wheeled chair rolled it 0.6 m back and forth, which kept the walk
                         # fresh 4.7 s, while the body was 0.30 to 0.43 m under the line, 0.6 m off the floor
ROSE_M = .35             # close by, the node's mean height of the points this much higher over ROSE_NOW_MS than over
ROSE_NOW_MS, ROSE_BEFORE_MS = 1500, (12_000, 2000)   # ROSE_BEFORE_MS ago is someone who stood up: 0.9 m from the radar on
ROSE_LEAST = 5, 20       # 11/9 the head was over what the radar sees and they read sitting 8 s; the mean rose 0.37 m 1 s
ROSE_POINTS = 3          # after the camera saw them up, and in 45,101 seated frames never 0.35 m. Readings: at least this
                         # many of each, with this many points near the track. The highest points must be over NEAR_LINE_M
                         # as well: sitting up from leaning back on 11/6 raised the mean 0.35 m too, with them at 1.08 to
                         # 1.19 m, where standing up they were 1.36 to 1.43 m
SWAP_MS = 2000           # sitting and standing swap at most this often. Nobody does it faster, and the windows behind them differ
CEILING_M = .95          # higher than this above the radar is a reflection
LEVEL_MS = 500           # the height of the points is the median of this long
DROP_M, DROP_MS = .6, 1500   # the points going down this far within this long...
DROP_TO_M = .6           # ...to this low is someone going down
DROP_KEPT_MS = 60_000
DROP_POINTS = 10         # points the node counted on the track over LEVEL_MS, or their height says nothing. Falls in the
# rehearsals of 11/4 had a median of 6 to 14 a frame going down; on 11/5 the track left at a doorway after someone walked out, with 0
# to 2 a frame, read a drop, and with the height under FLOOR_M that would have been an abrupt fall in an empty room
HEARD_MS = 30_000        # how long a track's height stands without any points near it
GRID = 8                 # heights land on lines range / GRID apart: 16 elevation bins (radar_cfg.h), 32 and 16 with the tall profile
LINE_MARGIN_M = .1       # no posture once the first line under the radar is less than this above FLOOR_TOP_M...
BACK_M = .2              # ...until the track is this much nearer again
FLOOR_MEASURED_M = 2.8   # but never nearer than the floor has been measured


def by_distance(table, away):
    """From ((metres, value), ...) in order of distance: the value this far off, in a straight line between two, and
    the first or last value outside them."""
    if away <= table[0][0]:
        return table[0][1]
    for (m0, v0), (m1, v1) in zip(table, table[1:]):
        if away <= m1:
            return v0 + (v1 - v0) * (away - m0) / (m1 - m0)
    return table[-1][1]


class Track:
    def __init__(self):
        self.recent = deque()    # (t_ms, height above the floor, x, y)
        self.has_height = False
        self.walked_ms = None
        self.posture = None
        self.swapped_ms = None
        self.rose_or_sat_ms = None   # when last seen standing up or sitting down
        self.off_floor_ms = None     # when they last got up off the floor
        self.sat_ms = None           # when last seen sitting down
        self.line_sat_ms = None      # when the close-by line alone sat them down just after a walk (_close_by)
        self.last = None         # (t_ms, x, y) when last seen
        self.tops = deque()      # (t_ms, height of the highest point near this track)
        self.armless = deque()   # the same, from frames with no arm up: none counted by the node, no raised hand drawn
        self.near = False        # read by the close-by rule
        self.body = None         # median height of the still points round this track, off the floor, or None
        self.body_ms = None      # when it was last known
        self.arm_ms = None       # when an arm was last seen moving up there, or a raised hand drawn
        self.moves = deque()     # (t_ms, x, y, track height over WINDOW_MS, body, highest point or None) over MOVE_LEVEL_MS and MOVE_WITHIN_MS
        self.bursts = []         # (t_ms the second began, x, y where the track was then) of bursts of fast points
        self.overs = deque()     # (t_ms, how far the body is over the line) over LINE_FOR_MS
        self.stood_ms = None     # when they were last seen standing up
        self.standing_ms = None  # when last read standing, the track upright (fall_within_ms)
        self.fast = deque()      # (t_ms, fast points near this track)
        self.has_motion = False
        self.levels = deque()    # (t_ms, mean height of the points near this track)
        self.rises = deque()     # the same, over ROSE_BEFORE_MS
        self.smooth = deque()    # (t_ms, median of those)
        self.dropped_ms = None
        self.heard_ms = None
        self.floor_from_ms = None   # when an upright track, with no drop seen, began to read on the floor
        self.descent = deque()   # (t_ms, track height, x, y) in frames with points on it, over DESCENT_MS
        self.down_heard = False  # heard going down to the floor, and not seen up since
        self.sink = deque()      # (t_ms, mean height of the points near this track, the highest of them or None),
                                 # over SANK_WITHIN_MS
        self.sunk = False        # on the floor with its own points saying so (_sank), and not seen up by them since
        self.sunk_at = None      # (x, y) where the track was when they did
        self.sunk_ms = None      # and when
        self.crowd_ms = None     # when an upright track that ended within CROWD_M of it since then was last seen
        self.body_low_ms = None  # when the body's still points last read under FLOOR_BODY_M, where they tell: when the
                                 # cloud they came from was seen, not when they were asked for (review of P3BG)
        self.body_up_ms = None   # and when they last read at it or over
        self.body_up_from_ms = None   # and when the oldest of the still points in that reading came (review of P3BH)
        self.body_cloud = None   # the time of that cloud, on the caller's clock as it said, so that each counts once
        self.held_ms = None      # since when this number has been held on the floor by these rules, heard going down or
                                 # by their points (sunk), here or handed on from the track before it on the spot (People,
                                 # review of P3BG)
        self.held_at = None      # (x, y) where it was then, or where their points put them down
        self.key = None          # this track's number
        self.handed_from = []    # (t_ms, number): the tracks whose hold it took on the spot (_handovers), and when


class Postures:
    grid = GRID   # the radar's own, which its status says
    rate = 1.0    # frames a second over 10; the counts of frames and fast points were tuned at 10
    heard_down = False   # tracking.heard_down, which the caller says: someone heard going down needs no points to be on the floor
    fall_within_ms = None   # care.fall_within_s, which the caller says: read standing, then on the floor this soon, is a fall
                            # (straight down, the floor reads some 4.6 s after the last upright frame: FLOOR_HELD_MS and the window)
    raw = ()   # every track People shows this frame and every one it hides that it sees the radar moving as a body (People.
               # bodies): (number, x, y) in metres, as the targets are, which the caller says before each frame (_crowded,
               # review of P3BG); a number may come twice
    since = None   # {number: since when People has had it in every frame that came} (People.since), which the caller
                   # says before each frame: a number with a record from before then is back after a break (_lapse)

    def __init__(self):
        self.tracks = {}
        # tracks a new one began beside with someone else there too (_new_track): they handed on what they read and no
        # more, and are kept FORGET_MS, out of the way of the rules, as tracks that ended there (_ended_beside)
        self.handed = {}
        # {(number, when last seen): record} of numbers back after a break (_lapse): ended where they were, as any
        # track gone is, for a track begun there to take over (_handovers), the number itself first, FORGET_MS
        self.lapsed = {}
        self.raw_last = {}   # number: (t_ms, [(x, y), ...], read low) when and where it was last among raw, and whether
                             # the rules then read it on the floor (_ended_beside)
        self.t_ms = 0
        # track: (a time the caller's walked said before the clock went back, how far back it went since). The caller's
        # own times do not move with it: said again, that time was ahead of the new clock, and held the track standing
        # as just after a walk for as long as the clock went back (review 21A)
        self.hints = {}
        self.said = {}   # track: what walked last said of it, before this frame, on the clock as it was then

    def forget(self):
        """The radar's track numbers start again: what each number read is someone else's now. Kept, a new track 1
        standing beside someone down was read on the floor as the old track 1 had been, and showed them down and then
        up (review of P3M)."""
        self.tracks.clear()
        self.handed.clear()
        self.lapsed.clear()
        self.raw_last.clear()
        self.hints.clear()
        self.said.clear()

    def _put_back(self, by_ms):
        """The clock went back by_ms: every time kept moves back with it, as if it had not. Kept as they were, readings
        from just before were up to WINDOW_MS ahead of the new ones and stayed in the window with them: someone sitting
        who then went down to the floor read sitting until their sitting readings were old by the new clock (review of
        11/23, B-156; replays across a restart, the live Hub's clock being monotonic)."""
        self.raw_last = {key: (seen_ms - by_ms, *rest) for key, (seen_ms, *rest) in self.raw_last.items()}
        for entry in [*self.tracks.values(), *self.handed.values(), *self.lapsed.values()]:
            for name, value in vars(entry).items():
                if name.endswith("_ms") and isinstance(value, (int, float)) and not isinstance(value, bool):
                    setattr(entry, name, value - by_ms)
                elif name == "last" and value is not None:
                    entry.last = (value[0] - by_ms, *value[1:])
                elif isinstance(value, (deque, list)):
                    kept = [(row[0] - by_ms, *row[1:]) for row in value]
                    setattr(entry, name, deque(kept) if isinstance(value, deque) else kept)

    def of(self, track):
        """The posture of a track, or None while it is not known."""
        entry = self.tracks.get(track)
        return entry.posture if entry else None

    def just_up(self, track):
        """Is this track reading sitting just up off the floor, where it only passes on the way up (OFF_FLOOR_MS)?"""
        entry = self.tracks.get(track)
        return bool(entry and entry.posture == SIT and entry.off_floor_ms is not None and entry.last
                    and entry.last[0] - entry.off_floor_ms < OFF_FLOOR_MS)

    def just_swapped(self, track, t_ms, ms):
        """Did this track stand up or sit down, as read, within ms?"""
        entry = self.tracks.get(track)
        return bool(entry and entry.rose_or_sat_ms is not None and 0 <= t_ms - entry.rose_or_sat_ms < ms)

    def below(self, track, height_m):
        """Is this track reading lower than this, on what has been seen lately?"""
        entry = self.tracks.get(track)
        return bool(entry and entry.recent) and median(sample[1] for sample in entry.recent) < height_m

    def dropped(self, track):
        """Did this track's points fall fast, a short while ago?"""
        entry = self.tracks.get(track)
        return bool(entry) and self._dropped(entry)

    def dropped_at(self, track):
        """When this track's points last fell fast, or None."""
        entry = self.tracks.get(track)
        return entry.dropped_ms if entry else None

    def heard(self, track):
        """Is this track's height still worth believing? False once the radar node has gone quiet about it."""
        entry = self.tracks.get(track)
        return not (entry and entry.has_motion) or self.t_ms - entry.heard_ms <= HEARD_MS

    def _on_the_floor(self, entry, height):
        """With no drop seen, someone standing or sitting is on the floor only once it has read so FLOOR_HELD_MS. On
        11/10 someone walked out of the room 3.8 to 3.9 m away: there the track read 0.48 and 0.51 m over 3 s and the
        highest points 0.51 and 0.78 m, and with the points from walking still under 1.5 s old it read on the floor as
        they left. Its track stayed where it was, with nobody in the room, and staff were asked 40 s later and told 2 min
        later, twice in 12 minutes. It read so only while those points lasted. Going down slowly to sit on the floor
        reads on it 2 to 5 s later for this (both times tried, on 11/5), and a fall with the drop seen still at once.
        Their own points may say so as well, whatever the track's height (_by_own_points)."""
        floor = self._floor_reading(entry, height)
        if not floor or entry.posture not in UPRIGHT or self._dropped(entry):
            entry.floor_from_ms = None
        else:
            if entry.floor_from_ms is None:
                entry.floor_from_ms = self.t_ms
            floor = self.t_ms - entry.floor_from_ms >= FLOOR_HELD_MS
        return self._by_own_points(entry, floor)

    def _by_own_points(self, entry, floor):
        """What the track's height said (floor), and what the points near it add (the module's last paragraph). Only
        ever more of the floor: upright, their points put them down when they came down there (_sank, _came_down),
        and on the floor, once their points have said so, only those seen up again (_points_up) get them up with the
        track. Their points say so only for where they went down: a track gone further than DESCENT_M from there (a walk,
        as for going down heard) is somewhere else, and so may be someone else. Held on the floor it takes the concern
        about them along, as care follows someone crawling: someone getting up and walking off, held a moment longer,
        had it ended in view as moving and was not asked about (replays of 11/25, b025check), and the helper given their
        number would end it so. Let go, the track reads as its height says, as before."""
        if entry.posture == FLOOR:
            if entry.sunk and math.hypot(entry.last[1] - entry.sunk_at[0], entry.last[2] - entry.sunk_at[1]) > DESCENT_M:
                entry.sunk = False
            if not entry.sunk and self._sank(entry):
                self._sunk(entry)
            if entry.sunk:
                self._ended_beside(entry)
            return floor or (entry.sunk and not self._points_up(entry))
        # put down by their points alone, the track saying otherwise: only where heights land on lines no more than
        # HEAD_STEP_M apart, 1.1 m (BODY_FROM_M, _sank) to 2.24 m (HEAD_STEP_M x 16) on the 32-step grid and nowhere on
        # the 16-step one; held there already, the track's height or their points keep them, at any range (review of
        # P3BG). Every reading this made in 73 recordings replayed was 2.9 to
        # 3.5 m off, on lines 0.18 to 0.22 m apart, wider than the margins it has to go by (SANK_LEVEL_M over sitting on a
        # mat, FLOOR_BODY_M over the lowest chair): four were people seated or standing by the camera-less judgement of
        # their tracks, two with every point under the floor, one of them asked about and told of; the fifth was a second
        # track on someone already read on the floor by their own, who was asked about all the same, and it went on to
        # ask and tell again after they got up (replays of 11/25, b025check)
        fine = math.hypot(*entry.last[1:]) / self.grid <= HEAD_STEP_M
        if entry.posture in UPRIGHT and self._sank(entry) and (floor or (fine and self._came_down(entry))):
            self._sunk(entry)
            return True
        return floor

    def _sunk(self, entry):
        entry.sunk, entry.sunk_at, entry.sunk_ms, entry.crowd_ms = True, entry.last[1:], self.t_ms, None

    def _ended_beside(self, entry):
        """Notes a track that may have been someone else's and has ended within CROWD_M of this one since their points
        put them down: its person may be there still, with no track of their own and their points in this one's, or the
        radar may have given them this track's number. One that walked off, its track still seen, is further off by its
        last place. Those the rules read upright, those a new track began beside with someone else there too
        (handed), and those whose number came back after a break (lapsed, review of P3BH: it may be someone else's
        now, and whoever had it may still be here); and every other number that was among raw there (raw_last): one
        People showed, or one it hid that it saw the radar moving as a body (review of P3BG: a helper People hid was
        never seen here). Not one the rules read on the floor when it ended: on 11/4 the second track of a body lying
        down, ended a metre off, held someone getting up on the floor 30 s (replays of 11/25), and a helper kneeling
        beside them whose track ends as they kneel is not counted for it. Nor their own number, nor those whose hold
        their track took on the spot (handed_from), up to then."""
        x, y = entry.last[1:]
        since, until = entry.sunk_ms, self.t_ms - TWIN_NOW_MS
        ended = [other.last[0] for other in [*self.tracks.values(), *self.handed.values(), *self.lapsed.values()]
                 if other is not entry and other.last and other.posture in UPRIGHT and since <= other.last[0] < until
                 and math.hypot(other.last[1] - x, other.last[2] - y) < CROWD_M]
        theirs = {}
        for handed_ms, key in entry.handed_from:
            theirs[key] = max(handed_ms, theirs.get(key, handed_ms))
        ended += [seen_ms for key, (seen_ms, spots, low) in self.raw_last.items()
                  if key != entry.key and not low and not seen_ms <= theirs.get(key, -math.inf)
                  and since <= seen_ms < until and any(math.hypot(sx - x, sy - y) < CROWD_M for sx, sy in spots)]
        if ended:
            entry.crowd_ms = max(ended + [entry.crowd_ms or 0])

    def _crowded(self, entry):
        """Is anyone who may be someone else within CROWD_M of this track now? Another track read upright, as before; or
        any other among raw there (review of P3BG): one People shows, whatever the rules read it as, as one read on the
        floor beside them may be a helper kneeling there, whose points go up with them a second or two before their
        track reads up; and one People hides but sees the radar moving as a body, as a helper taken for part of them
        is, whose points are in theirs. Not the tracks People hides as nobody, left behind, hollow or stopped dead: on
        11/4 at 14:56 two such, held by the radar 0.4 and 0.7 m from where someone went down, kept them on the floor
        30 s as they got up and walked to 3 m, and with every number the radar had counted so, standing 1.5 to 2.5 m
        off read right in 91.0% of the labelled frames against 95.0%, and 23 frames read on the floor before were not,
        the history behind them changed (69 recordings, b025v3 as first tried, replays of 11/26)."""
        if self._beside_upright(entry, CROWD_M):
            return True
        x, y = entry.last[1:]
        if any(key != entry.key and math.hypot(rx - x, ry - y) < CROWD_M for key, rx, ry in self.raw):
            return True
        # and one among raw within TWIN_NOW_MS, as _beside_upright has it, until _ended_beside takes it up
        return any(key != entry.key and self.t_ms - seen_ms <= TWIN_NOW_MS and any(math.hypot(sx - x, sy - y) < CROWD_M
                                                                                  for sx, sy in spots)
                   for key, (seen_ms, spots, _) in self.raw_last.items())

    def _sank(self, entry):
        """Do the points near this track say it is down on the floor, whatever its own height? Their mean height under
        SANK_LEVEL_M over SANK_HELD_MS, from points all along and now, every point under FLOOR_TOP_M in SANK_TOP_SHARE
        of those frames, and the body's still points read under FLOOR_BODY_M and never over it meanwhile, where they
        tell. A stray point up high, a reflection or an arm, lifts the highest point of every frame it is in, but the
        mean of the points less and the body's median hardly at all."""
        t_ms = self.t_ms
        since = t_ms - SANK_HELD_MS
        if (not entry.has_motion or not entry.sink or entry.body_low_ms is None or entry.body_low_ms < since
                or (entry.body_up_ms is not None and entry.body_up_ms >= since)
                or not self._body_reads(math.hypot(*entry.last[1:]))):
            return False
        held = [row for row in entry.sink if row[0] >= since]
        if (len(held) < frames_at(SANK_LEAST, self.rate) or held[0][0] > since + 1000
                or sum(t_ms - row[0] <= HEARD_NOW_MS for row in held) < frames_at(TOP_MIN, self.rate)):
            return False   # a track left behind keeps no points: walking out, they were low for the last half second
        if median(row[1] for row in held) >= SANK_LEVEL_M:
            return False
        tops = sorted(row[2] for row in held if row[2] is not None)
        if len(tops) < frames_at(TOP_MIN, self.rate) or tops[int(SANK_TOP_SHARE * (len(tops) - 1))] >= FLOOR_TOP_M:
            return False
        return not self._beside_upright(entry)

    def _came_down(self, entry):
        """Did the points near this track come SANK_DROP_M down to where they are, against the upper quarter of the
        SANK_WITHIN_MS before SANK_HELD_MS? The upper quarter, as a slow slide may take much of that time."""
        t_ms = self.t_ms
        before = sorted(row[1] for row in entry.sink if t_ms - row[0] > SANK_HELD_MS)
        if len(before) < frames_at(SANK_LEAST, self.rate):
            return False
        now = median(row[1] for row in entry.sink if t_ms - row[0] <= SANK_HELD_MS)
        return before[int(.75 * (len(before) - 1))] - now >= SANK_DROP_M

    def _points_up(self, entry):
        """On the floor by their own points, are they up off it by their own evidence? Never while anyone who may be
        someone else is within CROWD_M (_crowded): the node sums up every point within 0.8 m of a track and Bodies every
        still point as near, so with someone there their points, high or low, may be that person's (review of P3BF: the
        120 s after which someone standing beside them was let get them up is gone). Nor for CROWD_KEPT_MS after such a
        track ended beside them (_ended_beside), and then only where they went down, the track within UP_WHERE_M of it:
        the radar can give their number to the person beside them, whose own track ends, and the track that then gets up
        there is the helper. Otherwise their mean over SANK_UP_M throughout FLOOR_HELD_MS, its median in each half of it,
        with points in most of its frames (UP_FRAMES) and in most of the last HEARD_NOW_MS, so that a few high frames and
        then silence are not someone up; and where the body tells (_body_reads), the body's still points seen at
        FLOOR_BODY_M or over within BODY_HELD_MS and not under it since, nor over FLOOR_HELD_MS, by when the cloud they
        came from was seen (frame): an arm raised on the floor lifts the mean and not the body, no body read at all says
        nothing either way, and neither does the last body read while parts of every cloud since were lost (review of
        P3BG: the Hub keeps what it last read of the body, and it was taken as new each frame). Every still point in that
        reading within BODY_HELD_MS, the oldest too (body_up_from_ms): a body reads the still points of BODY_MS, and
        whole clouds with none near them since say nothing new, where they were taken for a new sight of the old ones,
        a helper's who had stood there among them, and kept them up to BODY_MS longer (review of P3BH).
        Where the body does not tell, the points alone, as before: nearer the radar than BODY_FROM_M (1.1 m), where the
        body read 1.02 m sitting at a desk 0.75 m off, too near the line to tell, and on the 16-step grid of the older
        profiles, where it is not used. Nobody is put down by their points there (_sank asks for the body), so this is
        only someone held down further off whose track has since come nearer, within DESCENT_M of where they went down:
        for them, their points over SANK_UP_M in most frames for FLOOR_HELD_MS, an arm or a helper's points beside them
        as well as their own, get them up, with nobody within CROWD_M or ended there lately, and then only with the
        track's height saying so too, which is all that got anyone up before (e671cb4). Kept down for good there
        instead, someone who got up beside the radar would be asked about and told of with nothing to end it.
        What this costs: someone helped up off the floor stays on the floor here while the helper stays within 1.2 m,
        and if the helper's track ends there, CROWD_KEPT_MS more or until they walk off DESCENT_M (_by_own_points), or
        for good if they stand or sit a step from where they were; so does someone up whose body never reads, or whose
        body is read only in clouds short of a part. A second track on their own body that People shows, or sees moving as a
        body, counts as someone else too while it lasts within CROWD_M. Care keeps asking and telling meanwhile, and staff
        can say they are fine: kept
        down with a concern open is what the review asked for in place of letting the floor go on someone else's points,
        and the safe way to be wrong."""
        t_ms = self.t_ms
        x, y = entry.last[1:]
        if self._crowded(entry) or (entry.crowd_ms is not None and (
                t_ms - entry.crowd_ms < CROWD_KEPT_MS or math.hypot(x - entry.sunk_at[0], y - entry.sunk_at[1]) > UP_WHERE_M)):
            return False
        rows = [row for row in entry.sink if t_ms - row[0] <= FLOOR_HELD_MS]
        if (len(rows) < frames_at(UP_FRAMES[0], self.rate)
                or sum(t_ms - row[0] <= HEARD_NOW_MS for row in rows) < frames_at(UP_FRAMES[1], self.rate)):
            return False
        halves = ([row[1] for row in rows if t_ms - row[0] > FLOOR_HELD_MS / 2],
                  [row[1] for row in rows if t_ms - row[0] <= FLOOR_HELD_MS / 2])
        if not all(half and median(half) > SANK_UP_M for half in halves):
            return False
        if not self._body_reads(math.hypot(x, y)):
            return True
        return (entry.body_up_ms is not None and t_ms - entry.body_up_from_ms <= BODY_HELD_MS and (
            entry.body_low_ms is None or (entry.body_low_ms < entry.body_up_ms and t_ms - entry.body_low_ms > FLOOR_HELD_MS)))

    def _beside_upright(self, entry, within_m=TWIN_M):
        """Is another track read upright within TWIN_M of this one (or within_m), as the two tracks of one person are?
        In class on 11/11 someone sitting down had two, 0.17 m apart: the upper one read sitting, and the low one, heard
        going down with them, read on the floor and was asked about."""
        x, y = entry.last[1:]
        return any(other is not entry and other.last and self.t_ms - other.last[0] <= TWIN_NOW_MS and other.posture in UPRIGHT
                   and math.hypot(other.last[1] - x, other.last[2] - y) < within_m for other in self.tracks.values())

    @staticmethod
    def _heard_going_down(entry, motion, height, radar_height_m, t_ms, x, y):
        """Notes whether the track has been heard going down to the floor (the module's last paragraph)."""
        if not motion["near"]:
            return
        entry.descent.append((t_ms, height, x, y))
        while t_ms - entry.descent[0][0] > DESCENT_MS:
            entry.descent.popleft()
        if height > OFF_FLOOR_M:
            entry.down_heard = False
        elif (height < FLOOR_M and motion["height_m"] + radar_height_m < FLOOR_M and any(h >= UPRIGHT_FROM_M for _, h, _, _ in entry.descent)
              and all(math.hypot(hx - x, hy - y) <= DESCENT_M for _, _, hx, hy in entry.descent)):
            entry.down_heard = True   # down where they stood: someone walking out goes further than a body's length

    def _dropped(self, entry):
        return entry.dropped_ms is not None and self.t_ms - entry.dropped_ms <= DROP_KEPT_MS

    def _floor_reading(self, entry, height):
        if entry.posture == FLOOR:
            return height < OFF_FLOOR_M
        heard = len(entry.tops) >= frames_at(TOP_MIN, self.rate)
        now = sum(self.t_ms - seen_ms <= HEARD_NOW_MS for seen_ms, _ in entry.tops) >= frames_at(TOP_MIN, self.rate)
        if (entry.has_motion and entry.posture in UPRIGHT and not now and not self._dropped(entry)
                and not (self.heard_down and entry.down_heard and not self._beside_upright(entry))):
            # someone upright goes down with points, falling or lowering themselves: with next to none, and no drop seen,
            # the track's height is the tracker's guess. On 11/5 someone walked from a desk to 2.5 m away, their track was
            # left 2.1 m off with them gone on, its height 0.22 m and 3 or 4 frames of points in 5 s, and it read on the
            # floor for 24 s. At 21:46 that day someone got up from the desk and walked out of the room: the track stopped
            # dead 1.7 m off with no points on it, the tracker's height 0.38 m, and 3.6 s after its last point the highest
            # points left from walking off read under FLOOR_TOP_M. It went on the floor, and staff were told 2 min later
            # with the room empty. So the points must be on the track now, not just in the last TOP_MS
            return False
        if (not self._dropped(entry) and entry.posture in UPRIGHT and entry.body is not None and entry.body >= FLOOR_BODY_M
                and self._body_reads(math.hypot(*entry.last[1:]))):
            return False
        return height < FLOOR_M and not (heard and median(t for _, t in entry.tops) > FLOOR_TOP_M)

    def _upright(self, entry, height, radar_height_m):
        """What the track looks to be, by its highest points if there are enough, or else by its own height."""
        if len(entry.tops) < frames_at(TOP_MIN, self.rate):
            return SIT if height < (RISEN_M if entry.posture == SIT else SEATED_M) else STAND
        away = math.hypot(*entry.last[1:])
        by_body = self._by_body(entry, away)
        if by_body:
            return by_body
        line = max(SEAT_LINE_M, radar_height_m - SEAT_STEPS / self.grid * away)
        line += SEAT_MARGIN * away * (1 if entry.posture == SIT else -1)
        if mean(top for _, top in entry.tops) < line:
            return SIT
        fine = away / self.grid <= HEAD_STEP_M
        return SIT if entry.posture == SIT and fine and not self._head_up(entry, entry.last[0], radar_height_m, TOP_MS) else STAND

    def _by_body(self, entry, away):
        """Sitting or standing by the body's still points, where they can tell (_body_over), or None. Just after a walk,
        the line says.
        From there, sitting 1.5 m out or more, they stand up and sit down when they are seen doing it (_stood_up,
        _sat_down), and the line changes them only when far off it, every reading for 2 s, with the highest points
        agreeing. Nearer in, the line changes them as before."""
        if entry.walked_ms is not None and entry.last[0] - entry.walked_ms < SETTLED_MS and self._sat_after_walk(entry, entry.last[0]):
            return SIT
        if entry.posture == SIT and entry.line_sat_ms is not None and entry.line_sat_ms == entry.swapped_ms and away < HELD_FROM_M:
            # sat down by the line alone just after a walk: the body stands them up again, without a stand-up being seen. On
            # 11/9 someone walking in stood 1.07 m off with their highest points 1 mm under the line, read sitting 28 s
            # with the body 0.11 to 0.22 m over it, and the stand-up left behind kept them standing 100 s once they sat
            over = self._body_over(entry, away)
            if over is not None:
                return STAND if over > BODY_UP_M else SIT
        over = self._body_over(entry, away)
        if over is None:
            # too few still points a moment, an arm moving or someone turning: the highest points read standing 1.3 m off
            # as sitting, so where the body tells, what it last told stands
            held = entry.body_ms is not None and entry.last[0] - entry.body_ms <= BODY_HELD_MS
            return entry.posture if held and self._body_reads(away) and entry.posture in UPRIGHT else None
        walked_in = entry.walked_ms is not None and (entry.swapped_ms is None or entry.swapped_ms <= entry.walked_ms)
        down = BODY_DOWN_M
        t_ms = entry.last[0]
        if entry.walked_ms is not None and t_ms - entry.walked_ms < SETTLED_MS:
            return STAND   # on the move
        # waving moves the body too, and what is left still is the legs: someone standing is not sat down by the line
        # just then. Standing up moves points up there as well, so this only keeps someone standing
        armed = entry.arm_ms is not None and t_ms - entry.arm_ms <= BODY_ARM_MS
        top = median(t for _, t in entry.tops) if entry.tops else 0
        if walked_in and t_ms - entry.walked_ms < AFTER_WALK_MS:
            # just walked here: by the line, as nothing else tells yet
            return SIT if over < -down and not armed and top < LINE_TOP_M else STAND
        lately = [o for seen_ms, o in entry.overs if t_ms - seen_ms <= LINE_FOR_MS]
        stood = entry.stood_ms is not None and t_ms - entry.stood_ms <= STOOD_KEPT_MS
        seat = [math.hypot(x, y) for seen_ms, x, y, *_ in entry.moves if SAT_AT_MS <= t_ms - seen_ms <= MOVE_LEVEL_MS]
        sat_at = median(seat) if seat else away   # where they were, before any move to stand
        if entry.posture == SIT and entry.off_floor_ms is not None and t_ms - entry.off_floor_ms < OFF_FLOOR_MS:
            # just up from the floor, the body is still on its way: sitting is where it passes, so the line says. On 11/4
            # someone getting up 2.1 m off read sitting 13 s, though their body was over the line from 5 s
            return STAND if over > BODY_UP_M else SIT
        if entry.posture == SIT and sat_at >= MOVES_FROM_M:
            if self._stood_up(entry, t_ms) or (min(lately) > LINE_UP_M and top >= self._stood_top(away) and not armed):
                entry.stood_ms = t_ms   # however it was seen: close by, the line under standing is over the head
                return STAND
            return SIT
        if entry.posture == STAND and (away >= HELD_FROM_M or stood):
            if self._sat_down(entry, t_ms):
                entry.sat_ms = t_ms
                return SIT
            # waving standing 1.9 m away on 11/3 the body's still points read 0.50 m, the highest points 1.34
            return SIT if max(lately) < -LINE_DOWN_M and not armed and top < LINE_TOP_M else STAND
        # nearer in, sitting on a chair 1.1 to 1.5 m away and raising an arm high read 1.2 m and more at the top and
        # dragged the track as far as standing up: by the line, as before
        if entry.posture == SIT:
            return STAND if over > BODY_UP_M else SIT
        if entry.posture == STAND:
            return SIT if over < -down and not armed else STAND
        return STAND if over > -down else SIT

    def _move(self, entry, t_ms):
        """For each recent burst of fast points, now that the move is over: how much nearer the radar the track came and
        how much further it went, the frames from the last change up to a second before the burst, and the frames since
        MOVE_AFTER_MS after it. Along the beam, as a hand waving drags the track 0.2 to 0.4 m any way, but along the
        beam no more than 0.22 m; all the trials faced the radar, and someone facing across it stands up unseen here."""
        for t0, x0, y0 in reversed(entry.bursts):
            early = t_ms - t0 < MOVE_AFTER_MS + MOVE_READ_MS
            if t_ms - t0 < MOVE_EARLY_MS:
                continue
            r0 = math.hypot(x0, y0)
            ranges = [math.hypot(x, y) for seen_ms, x, y, *_ in entry.moves if t0 <= seen_ms <= t0 + MOVE_AFTER_MS + 500]
            went = (r0 - min(ranges), max(ranges) - r0) if ranges else (0, 0)   # nearer the radar, and further
            # from the change itself: on 11/4 someone sat down, then stood up as the next burst began 1.3 s later. With
            # the first second after the change left out there was 0.3 s before it, and the stand-up was missed for 10 s
            since = max(entry.swapped_ms or 0, t0 - 1000 - MOVE_LEVEL_MS)
            before = [row for row in entry.moves if since <= row[0] <= t0 - 1000]
            # a second of it: one frame can read anything. Until the move is over, the last second
            after = [row for row in entry.moves if row[0] >= (t_ms - MOVE_READ_MS if early else t0 + MOVE_AFTER_MS)]
            settled = before and before[-1][0] - before[0][0] >= MOVE_SETTLED_MS   # sitting or standing a while before it
            if settled and after:
                yield t0, went, before, after, early

    @staticmethod
    def _level(rows, i):
        values = [row[i] for row in rows if row[i] is not None]
        return median(values) if values else None

    def _stood_up(self, entry, t_ms):
        """Have they just been seen standing up?

        In seven seat trials on 11/3 each of the 14 stand-ups asked for was a burst of 26 to 52 fast points in a second,
        the track 0.32 to 0.94 m nearer the radar as the body left the seat, and from 2.5 s after it the highest points
        at 1.21 to 1.55 m, 0.13 to 0.57 m over sitting. The body's still points standing read 0.79 to 1.20 m, as often under
        the line as over it, and rose from sitting by anything from 0.02 to 0.38 m. Reaching forward sitting moved the
        track as far, 0.33 to 0.70 m, but its highest points stayed at 0.94 to 1.15 m; raising or waving a hand lifted them
        as high but moved the track no more than 0.22 m.

        Coached on 11/3 at 23:25, 2 m from the radar, someone stood up with the track only 0.20 m nearer at most, and
        missed. It stayed 0.24 m nearer from 2.5 s after the burst, as they stood where they had sat. A hand up or waving
        that dragged the track 0.15 m or more nearer, 0.22 m twice in the seat trials, left it 0.03 m nearer and 0.07 m
        further by then. So a shorter move counts once it is over, if the track stayed nearer.

        In a rehearsal on the 6.5 cm profile on 11/4 someone stood up beside the chair, 2.1 m off, and the track came only
        0.14 m nearer: missed for all 8 s asked. The highest points rose 0.58 m, and the body's still points 0.21 m, from
        0.86 to 1.07 m, over the line. A hand raised sitting in the same run lifted the body 0.17 m, but stayed under the
        line and came with no burst. So a body that rose STOOD_BODY_RISE_M to over the line counts too."""
        for t0, went, before, after, early in self._move(entry, t_ms):
            top, was = self._level(after, 5), self._sitting_top(entry, t0)
            # as far off as the seat: reaching forward drags the track nearer, where the highest points read lower
            seat = median(math.hypot(row[1], row[2]) for row in before)
            away = median(math.hypot(row[1], row[2]) for row in after)
            least = self._stood_top(seat) + (STOOD_EARLY_TOP_M - STOOD_TOP_M if early else 0)
            if away <= NEAR_M:
                least = max(least, CLOSE_STOOD_TOP_M)
            if top is None or was is None or top < least or top - was < STOOD_TOP_RISE_M:
                continue
            if went[0] >= STOOD_MOVED_M:
                return True
            if not early and went[0] >= STOOD_SHORT_M and self._stayed_nearer(before, after) >= STOOD_STAYED_M:
                return True
            body, sat = self._level(after, 4), self._level(before, 4)
            if (not early and body is not None and sat is not None and body - sat >= STOOD_BODY_RISE_M
                    and body - self._body_line(away) >= BODY_UP_M and self._body_held(after, sat, away, t_ms, t0)):
                return True
        return False

    @staticmethod
    def _stood_top(away):
        """How high the highest points read standing up, this far off."""
        return by_distance(STOOD_TOP_BY_M, away)

    def _sitting_top(self, entry, t0):
        """The highest points sitting before a move at t0: the lower quarter since sitting down, over MOVE_BASE_MS. On 11/3
        someone held a hand up and waved sitting for 16 s just before standing up; the median read 1.38 m, as high as
        standing, and the node had marked an arm up in under 2% of those frames."""
        since = max(entry.swapped_ms or 0, t0 - 1000 - MOVE_BASE_MS)
        tops = sorted(row[5] for row in entry.moves if since <= row[0] <= t0 - 1000 and row[5] is not None)
        return tops[int(SITTING_SHARE * (len(tops) - 1))] if tops else None

    @staticmethod
    def _stayed_nearer(before, after):
        """How much nearer the radar the track is after a move than before it, by the medians."""
        return median(math.hypot(row[1], row[2]) for row in before) - median(math.hypot(row[1], row[2]) for row in after)

    def _sat_down(self, entry, t_ms):
        """Have they just been seen sitting down? In the same trials each of the 14 sit-downs was a burst of fast points,
        the track 0.51 to 0.87 m off as the body went back into the seat, and the track 0.20 to 0.53 m and the body's
        still points 0.26 to 0.58 m lower than standing, the highest points at 0.83 to 1.22 m. Lowering a hand standing
        made no burst, and waving standing dragged the track as far but kept the highest points at 1.34 m."""
        for t0, went, before, after, early in self._move(entry, t_ms):
            drops = [b - a for a, b in ((self._level(after, i), self._level(before, i)) for i in (3, 4)) if a is not None and b is not None]
            top = self._level(after, 5)
            if early and (went[1] < SAT_EARLY_MOVED_M or top is None or top > SAT_EARLY_TOP_M):
                continue
            if went[1] >= SAT_MOVED_M and drops and max(drops) >= SAT_DROP_M and top is not None and top < SAT_TOP_M:
                return True
        return False

    def _moves(self, entry, t_ms, x, y, away):
        """Keeps what _stood_up, _sat_down and the line read."""
        top = entry.tops[-1][1] if entry.tops and entry.tops[-1][0] == t_ms else None
        entry.moves.append((t_ms, x, y, median(sample[1] for sample in entry.recent), entry.body, top))
        while abs(t_ms - entry.moves[0][0]) > max(MOVE_LEVEL_MS, MOVE_BASE_MS) + MOVE_WITHIN_MS:   # abs: a clock put back
            entry.moves.popleft()
        burst = sum(count for seen_ms, count in entry.fast if t_ms - seen_ms < 1000)
        t0 = t_ms - 1000
        if burst >= frames_at(by_distance(MOVE_BURST_BY_M, away), self.rate) and not (entry.bursts and t0 - entry.bursts[-1][0] <= 1000):
            was = [(x1, y1) for seen_ms, x1, y1, *_ in entry.moves if t0 - 1000 <= seen_ms <= t0]
            entry.bursts.append((t0, *(map(median, zip(*was)) if was else (x, y))))
        entry.bursts = [burst for burst in entry.bursts if t_ms - burst[0] <= MOVE_WITHIN_MS]
        over = self._body_over(entry, away)
        if over is not None:
            entry.overs.append((t_ms, over))
        while entry.overs and abs(t_ms - entry.overs[0][0]) > LINE_FOR_MS:
            entry.overs.popleft()

    def _body_reads(self, away):
        """Can the body's still points tell sitting from standing here? On a grid fine enough, and far enough off."""
        return self.grid > GRID and away >= BODY_FROM_M

    def _body_over(self, entry, away):
        """How far the body's still points sit over the line between sitting and standing, where they can tell, or None."""
        if entry.body is None or not self._body_reads(away):
            return None
        return entry.body - self._body_line(away)

    @staticmethod
    def _body_line(away):
        """The body's height between sitting and standing, this far off."""
        return by_distance(BODY_LINE_BY_M, away)

    def _body_held(self, after, sat, away, t_ms, t0):
        """Has the body stayed up BODY_RISE_HELD_MS since the move, and is it up still?"""
        if t_ms - t0 < MOVE_AFTER_MS + BODY_RISE_HELD_MS:
            return False
        now = self._level([row for row in after if row[0] >= t_ms - MOVE_READ_MS], 4)
        return now is not None and now - sat >= STOOD_BODY_RISE_M and now - self._body_line(away) >= BODY_UP_M

    def _sat_after_walk(self, entry, t_ms):
        """Standing just after a walk, has the body plainly sat down (SAT_AFTER_WALK_M)?"""
        if entry.posture != STAND:
            return False
        lately = [over for seen_ms, over in entry.overs if t_ms - seen_ms <= SAT_AFTER_WALK_MS]
        armed = entry.arm_ms is not None and t_ms - entry.arm_ms <= BODY_ARM_MS
        return (len(lately) >= frames_at(SAT_AFTER_WALK_READS, self.rate) and max(lately) <= -SAT_AFTER_WALK_M
                and bool(entry.tops) and median(top for _, top in entry.tops) < LINE_TOP_M and not armed)

    def _rose(self, entry, t_ms):
        """Has the mean height of the points round this track gone up by ROSE_M, as standing up does, with the highest
        points over the close-by line?"""
        tops = [top for seen_ms, top in entry.tops if t_ms - seen_ms <= ROSE_NOW_MS]
        if not tops or median(tops) <= NEAR_LINE_M:
            return False
        now = [height for seen_ms, height in entry.rises if t_ms - seen_ms <= ROSE_NOW_MS]
        before = [height for seen_ms, height in entry.rises if ROSE_BEFORE_MS[1] <= t_ms - seen_ms <= ROSE_BEFORE_MS[0]]
        if len(now) < frames_at(ROSE_LEAST[0], self.rate) or len(before) < frames_at(ROSE_LEAST[1], self.rate):
            return False
        return median(now) - median(before) >= ROSE_M

    def _head_up(self, entry, t_ms, radar_height_m, ms):
        """Has the head shown above the radar in enough of these frames, those with an arm up left out?"""
        tops = [top for seen_ms, top in entry.armless if t_ms - seen_ms <= ms]
        every = sum(t_ms - seen_ms <= ms for seen_ms, _ in entry.tops)
        if len(tops) < max(frames_at(TOP_MIN, self.rate), ARMLESS_SHARE * every):
            return False   # an arm up most of the time: nothing to tell by
        return sum(top > radar_height_m + HEAD_ABOVE_M for top in tops) >= HEAD_SHARE * len(tops)

    def _close_by(self, entry, t_ms, radar_height_m):
        """Stays as it was unless the readings are clear, so a few frames with no points change nothing."""
        posture = self._close_by_reading(entry, t_ms, radar_height_m)
        if (entry.posture == STAND and posture == SIT and entry.walked_ms is not None and t_ms - entry.walked_ms < AFTER_WALK_MS
                and entry.sat_ms != t_ms and not self._sat_after_walk(entry, t_ms)):
            entry.line_sat_ms = t_ms
        return posture

    def _close_by_reading(self, entry, t_ms, radar_height_m):
        if entry.walked_ms is not None and t_ms - entry.walked_ms < WALKING_MS and self._sat_after_walk(entry, t_ms):
            return SIT
        if sum(count for seen_ms, count in entry.fast if t_ms - seen_ms <= NEAR_FAST_MS) < frames_at(FAST_NEEDED, self.rate):
            return entry.posture
        if entry.walked_ms is not None and t_ms - entry.walked_ms < WALKING_MS:
            return STAND
        sitting = entry.posture == SIT
        tops = [top for seen_ms, top in entry.tops if t_ms - seen_ms <= (NEAR_UP_MS if sitting else NEAR_DOWN_MS)]
        if len(tops) < frames_at(TOP_MIN, self.rate):
            return entry.posture
        by_body = self._by_body(entry, math.hypot(*entry.last[1:]))
        if by_body:
            return by_body
        if not sitting and entry.stood_ms is not None and t_ms - entry.stood_ms <= STOOD_KEPT_MS:
            # seen standing up, and stepped close: standing 1.1 m off on 11/3 the highest points read 1.22 m, under this line
            if self._sat_down(entry, t_ms):
                entry.sat_ms = t_ms
                return SIT
            return STAND
        if sitting:
            if self._rose(entry, t_ms):
                return STAND
            head = self._head_up(entry, t_ms, radar_height_m, NEAR_UP_MS)
            return STAND if median(tops) > NEAR_LINE_M + NEAR_UP_M and head else SIT
        return SIT if median(tops) < NEAR_LINE_M - NEAR_DOWN_M else STAND

    def _read(self, entry, t_ms, radar_height_m):
        if t_ms - entry.recent[0][0] < MIN_WINDOW_MS:
            return entry.posture
        height = median(sample[1] for sample in entry.recent)
        if self._on_the_floor(entry, height):
            return FLOOR
        away = math.hypot(*entry.last[1:])
        entry.near = away <= NEAR_M or (entry.near and away <= NEAR_M + NEAR_BACK_M)
        if entry.has_motion and entry.posture in UPRIGHT and entry.near:
            return self._close_by(entry, t_ms, radar_height_m)
        over = self._body_over(entry, away)
        walked = entry.walked_ms is not None and t_ms - entry.walked_ms < AFTER_WALK_MS and over is None   # else _by_body
        wanted = STAND if walked else self._upright(entry, height, radar_height_m)
        moved = sum(count for _, count in entry.fast) >= frames_at(FAST_NEEDED, self.rate) or (entry.walked_ms is not None and t_ms - entry.walked_ms < FAST_MS)
        return entry.posture if entry.has_motion and entry.posture in UPRIGHT and not moved else wanted

    @staticmethod
    def _points(entry, motion, radar_height_m, t_ms, hand_up=False):
        """What the radar node said about the points near this track. It only says for one track at a time."""
        entry.has_motion = True
        if motion["near"]:
            entry.heard_ms = t_ms
            entry.levels.append((t_ms, motion["height_m"] + radar_height_m, motion["near"]))
            top = motion["top_m"] + radar_height_m if motion["top_m"] <= CEILING_M else None
            entry.sink.append((t_ms, motion["height_m"] + radar_height_m, top))
            if motion["near"] >= ROSE_POINTS:
                entry.rises.append((t_ms, motion["height_m"]))
            while entry.rises and abs(t_ms - entry.rises[0][0]) > ROSE_BEFORE_MS[0]:
                entry.rises.popleft()
        entry.heard_ms = entry.heard_ms or t_ms
        if motion["near"] and motion["top_m"] <= CEILING_M:
            entry.tops.append((t_ms, motion["top_m"] + radar_height_m))
            if motion.get("raised_moving", 0) or hand_up:
                entry.arm_ms = t_ms
            if not motion.get("raised", 0) and not hand_up:
                entry.armless.append((t_ms, motion["top_m"] + radar_height_m))
        if motion["toward"] + motion["away"]:
            entry.fast.append((t_ms, motion["toward"] + motion["away"]))

    def _went_down(self, entry, t_ms):
        while entry.levels and t_ms - entry.levels[0][0] > LEVEL_MS:
            entry.levels.popleft()
        if sum(count for *_, count in entry.levels) < frames_at(DROP_POINTS, self.rate):
            return
        level = median(height for _, height, _ in entry.levels)
        entry.smooth.append((t_ms, level))
        while t_ms - entry.smooth[0][0] > DROP_MS:
            entry.smooth.popleft()
        if level <= DROP_TO_M and max(height for _, height in entry.smooth) - level >= DROP_M:
            entry.dropped_ms = t_ms

    @staticmethod
    def _trim(entry, t_ms):
        while abs(t_ms - entry.recent[0][0]) > WINDOW_MS:   # abs: a clock put back leaves readings from the future
            entry.recent.popleft()
        while entry.tops and abs(t_ms - entry.tops[0][0]) > TOP_MS:
            entry.tops.popleft()
        while entry.armless and abs(t_ms - entry.armless[0][0]) > TOP_MS:
            entry.armless.popleft()
        while entry.fast and abs(t_ms - entry.fast[0][0]) > FAST_MS:
            entry.fast.popleft()
        while entry.sink and abs(t_ms - entry.sink[0][0]) > SANK_WITHIN_MS:
            entry.sink.popleft()

    def _handovers(self, targets, where, seen, t_ms):
        """Who each new track of this frame takes over from, decided for the whole frame before anything is handed on:
        {new number: (old number or None, whether it alone can be the one)}.

        Trackers often end a still person's track and begin another on the spot. That is the same person, so the new
        track takes the posture of the latest track gone within SAME_PLACE_M, and when it fell lately, as before
        (e671cb4): in the frame's order, each from those not taken already. That is all where it may be someone else's
        track. What their points said of the floor (sink, sunk, the body's times) goes along only where nobody else
        can be the one it began on: the one track gone near it, near no other new track, and no other track of now,
        nor one gone in the last TWIN_NOW_MS, within SAME_PLACE_M of where that one was. Decided one new track at a
        time, the first to come took the latest track gone and the next was left the other, as if alone (review of
        P3BG: someone walking past a person down, both tracks begun again in one frame, could take their history).

        A number back after a break is a new track too, and its old record a track gone where it was (_lapse). Back
        within SAME_PLACE_M of where it was, it takes that record up first (the latest of its own there), before any
        new track takes over from it: the same number where it was, as it would have gone on before (e671cb4); what
        their points said of the floor only as above, alone (_take_up). Back anywhere else, it takes over from whatever
        ended where it is now, as any new track does, and from nothing elsewhere (review of P3BH: the number came back
        two metres off on someone else, and took up the floor, the hold and the body)."""
        fresh = list(dict.fromkeys(target["id"] for target in targets if target["id"] not in self.tracks))
        if not fresh:
            return {}
        pool = {**self.tracks, **self.lapsed}   # the tracks gone, and the numbers back after a break as they were

        def near(track, others):
            # <=: two frames can arrive in the same millisecond, and one not in this frame has ended all the same. On
            # 11/9 a track handed on that way left the new one with nothing known, read standing from a stray point, and
            # seated and still they stayed standing 147 s
            x, y = where[track]
            return [other for other in others if pool[other].last and pool[other].last[0] <= t_ms
                    and math.hypot(pool[other].last[1] - x, pool[other].last[2] - y) <= SAME_PLACE_M]

        every = {track: near(track, set(pool) - seen) for track in fresh}
        # one by one, each taking theirs, as the tracks were then (e671cb4): the same numbers in the same order, so that
        # of two gone as lately the same one is taken
        then = dict.fromkeys(pool)
        plan = {}
        for track in fresh:
            own = [key for key in every[track] if isinstance(key, tuple) and key[0] == track]
            if own:
                plan[track] = max(own, key=lambda key: pool[key].last[0])
                del then[plan[track]]
        for track in fresh:
            if track in plan:
                continue
            gone = near(track, set(then) - seen)
            then[track] = None
            if not gone:
                continue
            previous = max(gone, key=lambda other: pool[other].last[0])
            del then[previous]
            plan[track] = previous
        for track, previous in plan.items():
            px, py = pool[previous].last[1:]
            now = [spot for other, spot in where.items() if other != track] + [
                other.last[1:] for key, other in pool.items() if key not in seen and key != previous and other.last
                and t_ms - other.last[0] <= TWIN_NOW_MS]
            alone = (every[track] == [previous] and not any(previous in every[other] for other in fresh if other != track)
                     and all(math.hypot(ox - px, oy - py) > SAME_PLACE_M for ox, oy in now))
            plan[track] = (previous, alone)
        return plan

    def _lapse(self, targets):
        """Takes out of the tracks every number of this frame that has a record from before People last had it in every
        frame that came (since): it was left out of a frame, or no frame came for longer than People keeps a track, and
        may be anyone now (review of P3BH: the radar never gave a number back within 3 s of leaving it out of a frame
        in 37 recordings, and two in three came back more than 0.8 m off; people._held). The record stays where it
        was, as a track gone (lapsed), under its number and when it was last seen."""
        for key in dict.fromkeys(target["id"] for target in targets):
            entry, start = self.tracks.get(key), (self.since or {}).get(key)
            if entry is not None and entry.last and start is not None and entry.last[0] < start:
                self.lapsed[(key, entry.last[0])] = self.tracks.pop(key)

    def _new_track(self, track, t_ms, handover):
        """A track the radar has just begun, from the one it takes over from (_handovers), if any. Where it may be
        someone else's, what the other read of the floor stays with that one's record (handed), which counts as a track
        that ended there for anyone held down beside it (_ended_beside), and the new one goes by what it shows itself,
        as it did before (e671cb4); taken out of the tracks all the same, as it was, so that the number coming back, or
        another new track, does not take it up again. A number back after a break where it was takes up its own record
        (_take_up)."""
        previous, alone = handover or (None, False)
        if previous in self.lapsed and previous[0] == track:
            entry = self.tracks[track] = self._take_up(self.lapsed.pop(previous), alone)
            return entry
        entry = Track()
        if previous is not None:
            before = self.tracks.pop(previous) if previous in self.tracks else self.lapsed.pop(previous)
            entry.posture, entry.dropped_ms = before.posture, before.dropped_ms
            if alone:
                # what their points said of the floor, so that a track handed on as they slid down still sees them come
                # down, and one begun again on someone held down holds them, from now under this number (People)
                entry.sink, entry.sunk, entry.sunk_at = before.sink, before.sunk, before.sunk_at
                entry.sunk_ms, entry.crowd_ms = before.sunk_ms, before.crowd_ms
                entry.body_low_ms, entry.body_up_ms = before.body_low_ms, before.body_up_ms
                entry.body_up_from_ms = before.body_up_from_ms
                number = previous[0] if isinstance(previous, tuple) else previous   # (lapsed: by number and time)
                entry.handed_from = [(t_ms, number), *before.handed_from]
            else:
                self.handed[previous] = before
        self.tracks[track] = entry
        return entry

    @staticmethod
    def _take_up(entry, alone):
        """A number back after a break where it was, taking up its own record (_handovers): all it read of standing,
        sitting and the floor goes on, as it would have before (e671cb4), so that someone still where they were is read
        no later for the break; what their points said of the floor (_by_own_points) only alone, as for any track
        begun on the spot, as it may be someone else's now. The hold starts again from now under it, as People's does
        (people._held), and the body's times with the still points kept from now (Bodies.forget)."""
        blank = Track()
        for name in (FLOOR_BY_POINTS[-3:] if alone else FLOOR_BY_POINTS):
            setattr(entry, name, getattr(blank, name))
        return entry

    @staticmethod
    def _too_soon(entry, posture, t_ms):
        """Only between sitting and standing: going down must always show at once."""
        return (posture in UPRIGHT and entry.posture in UPRIGHT and entry.swapped_ms is not None
                and abs(t_ms - entry.swapped_ms) < SWAP_MS)

    def frame(self, targets, radar_height_m, t_ms, motion=None, hand_up=lambda track: False, body=lambda track: None,
              walked=lambda track: None, body_seen=None, body_since=None):
        """targets are this frame's tracks, motion the radar node's summary of one track or a list with one per track,
        hand_up(track id) says if a raised hand is drawn for it, body(track id) the median height of its still points
        (Bodies) and walked(track id) when the track walked off upright from where it began (People), or None.
        body_seen(track id) is when the last cloud with still points near it was seen (Bodies.seen), or None; without it
        the body is taken as seen in this frame. body_since(track id) is when the oldest still point in that body came
        (Bodies.since); without it, when body_seen says. Areas play no part. Returns a note for each track whose
        posture changed.

        On 11/4 someone got up from a desk and walked 1.3 m to a mat in a track begun at the desk, which took on the
        sitting posture there and walked too little in its first 3 s for a sitter's 1.2 m: read sitting 20 s, standing.
        So a walk People has seen counts here too, and after a walk the line says, whatever the posture was."""
        if self.t_ms and t_ms < self.t_ms - BACK_MS:
            by = self.t_ms - t_ms
            # what it said in the last frame, not now: a walk it first finds in this frame is on the new clock already,
            # and put back too it sat them down 6 s early (review 22A)
            for track, said in self.said.items():
                if said is not None:
                    hint = self.hints.get(track)
                    self.hints[track] = (said, hint[1] + by if hint and hint[0] == said else by)
            self._put_back(by)
        self.t_ms = t_ms
        told = by_track(motion)
        notes = []
        reach = max(self.grid * (radar_height_m - FLOOR_TOP_M - LINE_MARGIN_M), FLOOR_MEASURED_M)
        where = {target["id"]: (target.get("x_mm", 0) / 1000, target.get("y_mm", 0) / 1000) for target in targets}
        seen = set(where)
        self._lapse(targets)
        plan = self._handovers(targets, where, seen, t_ms)
        for target in targets:
            track = target["id"]
            x, y = where[track]
            entry = self.tracks.get(track) or self._new_track(track, t_ms, plan.get(track))
            entry.key = track
            entry.last = (t_ms, x, y)
            entry.body = body(track)
            entry.body_ms = t_ms if entry.body is not None else entry.body_ms
            # the floor's own times for the body (_sank, _points_up) are when it was seen, once for each cloud: the Hub
            # reads it from the last whole cloud, and with parts of every cloud since lost the same old reading came back
            # each frame as new, and got someone held down up on it (review of P3BG)
            cloud_ms = t_ms if body_seen is None else body_seen(track)
            if cloud_ms is not None and cloud_ms != entry.body_cloud and cloud_ms <= t_ms:
                entry.body_cloud = cloud_ms
                if entry.body is not None and self._body_reads(math.hypot(x, y)):
                    if entry.body < FLOOR_BODY_M:
                        entry.body_low_ms = cloud_ms
                    else:
                        oldest = None if body_since is None else body_since(track)
                        entry.body_up_ms = cloud_ms
                        entry.body_up_from_ms = cloud_ms if oldest is None else min(oldest, cloud_ms)
            z_m = target.get("z_mm", 0) / 1000
            entry.has_height = entry.has_height or z_m != 0
            if not entry.has_height:
                continue
            entry.recent.append((t_ms, z_m + radar_height_m, x, y))
            if track in told:
                self._points(entry, told[track], radar_height_m, t_ms, hand_up(track))
                self._went_down(entry, t_ms)
                self._heard_going_down(entry, told[track], z_m + radar_height_m, radar_height_m, t_ms, x, y)
            elif entry.has_motion and told:
                entry.heard_ms = t_ms  # it spoke of someone else, so this says nothing about this track
            self._trim(entry, t_ms)
            seated = entry.posture == SIT   # at any range: on 11/9 rolling a chair 0.85 m in 3 s, 0.7 m from the radar, read standing
            # just after sitting down or standing up the window still holds the move, or the walk that ended in the seat:
            # on 11/3 the step forwards standing up read as a walk into the seat area, and sat them down again
            just = (entry.posture in UPRIGHT and entry.swapped_ms is not None and t_ms - entry.swapped_ms < WINDOW_MS + 500
                    and self._body_reads(math.hypot(x, y)))
            if math.hypot(x - entry.recent[0][2], y - entry.recent[0][3]) >= (SEATED_WALKED_M if seated else WALKED_M) and not just:
                entry.walked_ms, entry.stood_ms = t_ms, None
            went = walked(track)
            self.said[track] = went
            hint = self.hints.get(track)
            if hint is not None and went == hint[0]:
                went -= hint[1]   # said before the clock went back: on this clock, as the rest
            if went is not None and t_ms - went < AFTER_WALK_MS and (entry.walked_ms is None or went > entry.walked_ms):
                entry.walked_ms, entry.stood_ms = went, None
            self._moves(entry, t_ms, x, y, math.hypot(x, y))
            far = math.hypot(x, y) > reach - (BACK_M if entry.posture is None else 0)
            posture = None if far else self._read(entry, t_ms, radar_height_m)
            if posture != entry.posture and not self._too_soon(entry, posture, t_ms):
                if entry.posture is not None and posture is not None:
                    notes.append(("posture.changed", {"track": track, "posture": posture, "was": entry.posture}))
                if {entry.posture, posture} == {SIT, STAND} and t_ms in (entry.stood_ms, entry.sat_ms):
                    entry.rose_or_sat_ms = t_ms   # seen getting up or sitting down, not the line wavering
                if entry.posture == FLOOR and posture in UPRIGHT:
                    entry.off_floor_ms = t_ms
                # standing, then on the floor within fall_within_ms: going down that fast is a fall, whatever the speed
                # (the speeds of falls and of everyday moves overlap: 0.64 to 1.51 m/s at the fastest in 17 falls, up
                # to 1.85 getting up and 2.03 lying down on purpose)
                if (posture == FLOOR and self.fall_within_ms and entry.standing_ms is not None
                        and t_ms - entry.standing_ms <= self.fall_within_ms):
                    entry.dropped_ms = t_ms
                entry.posture = posture
                if posture != FLOOR:
                    entry.sunk = False
                entry.swapped_ms = t_ms
            # held on the floor by these rules (state._fill, People._held): since when under this number, and where
            if entry.posture == FLOOR and (entry.sunk or entry.down_heard):
                if entry.held_ms is None:
                    entry.held_ms, entry.held_at = t_ms, entry.sunk_at if entry.sunk else entry.last[1:]
            else:
                entry.held_ms = entry.held_at = None
            # standing up: read standing with the track as high as someone upright (the label itself stays standing
            # until the floor has read so for FLOOR_HELD_MS, so it says nothing about how fast they went down)
            if entry.posture == STAND and entry.recent[-1][1] >= UPRIGHT_FROM_M:
                entry.standing_ms = t_ms
        # where every number among raw was this frame, and whether it was read on the floor now
        spots = {}
        for key, x, y in self.raw:
            spots.setdefault(key, []).append((x, y))
        for key, at in spots.items():
            entry = self.tracks.get(key)
            low = key in seen and entry is not None and entry.posture is not None and entry.posture not in UPRIGHT
            self.raw_last[key] = (t_ms, at, low)
        self.raw_last = {key: last for key, last in self.raw_last.items() if t_ms - last[0] <= FORGET_MS}
        self.handed = {key: entry for key, entry in self.handed.items() if t_ms - entry.last[0] <= FORGET_MS}
        self.lapsed = {key: entry for key, entry in self.lapsed.items() if t_ms - entry.last[0] <= FORGET_MS}
        self.tracks = {track: entry for track, entry in self.tracks.items() if entry.last and t_ms - entry.last[0] <= FORGET_MS}
        self.hints = {track: hint for track, hint in self.hints.items() if track in self.tracks}
        self.said = {track: said for track, said in self.said.items() if track in self.tracks}
        return notes


class Bodies:
    """The height of each person's body from the Hub's point cloud: the median of their still points over BODY_MS.

    A raised or waving arm lifts the highest point, the mean height and the radar's own track, so all three read a sitter
    with an arm up as high as someone standing. The arm moves, and the body sitting or standing still is what the radar's
    minor-motion pass reports at zero speed. In a trial on a chair 1.6 m away on 11/3, the still points' median read 0.80
    to 0.93 m sitting, a hand held up, waving and reaching included, and 1.11 to 1.12 m standing 1.3 m away."""

    def __init__(self):
        self.still = {}   # track id: deque of (t_ms, [heights of still points from the radar, in mm])
        # track id: when the last whole cloud that had still points near it came, which is when what height() says of
        # it was last seen: a cloud with none there says nothing new of them, and the reading stays as old as it was
        # (Postures.frame's body_seen, reviews of P3BG and P3BH)
        self.seen = {}
        self.since = {}   # and when the oldest of the still points that reading sums up came (body_since)

    def frame(self, targets, points, t_ms):
        for target in targets:
            x0, y0 = target.get("x_mm", 0), target.get("y_mm", 0)
            heights = [point[2] for point in points
                       if math.hypot(point[0] - x0, point[1] - y0) < BODY_NEAR_MM and abs(point[3]) < BODY_STILL_MM_S]
            kept = self.still.setdefault(target["id"], deque())
            kept.append((t_ms, heights))
            while t_ms - kept[0][0] > BODY_MS:
                kept.popleft()
            # review of P3BH: a whole cloud with nothing still near them was taken as a new sight of the body, and the
            # still points of up to BODY_MS before, a helper's who had stood there, read as theirs now, seconds later
            if any(h <= CEILING_M * 1000 for h in heights):
                self.seen[target["id"]] = t_ms
                self.since[target["id"]] = next(seen_ms for seen_ms, frame in kept
                                                if any(h <= CEILING_M * 1000 for h in frame))
        tracks = {target["id"] for target in targets}
        self.still = {track: kept for track, kept in self.still.items() if track in tracks}
        self.seen = {track: seen_ms for track, seen_ms in self.seen.items() if track in tracks}
        self.since = {track: since_ms for track, since_ms in self.since.items() if track in tracks}

    def forget(self, tracks):
        """These numbers start again (state._observe, _new_tracks): the still points kept under them were someone's
        before, and may be nobody's now."""
        for track in list(tracks):
            self.still.pop(track, None)
            self.seen.pop(track, None)
            self.since.pop(track, None)

    def height(self, track, radar_height_m, ceiling_m=CEILING_M):
        """Off the floor, or None with too few still points."""
        heights = sorted(h for _, frame in self.still.get(track, ()) for h in frame if h <= ceiling_m * 1000)
        return heights[len(heights) // 2] / 1000 + radar_height_m if len(heights) >= BODY_LEAST else None


class Facing:
    """Which way a seated person faces, from their knees: sitting, the thighs stick out of the body, and their points are
    the low ones out in front.

    In four seat trials on 11/3, sitting on a chair 1.6 to 1.9 m away facing the radar, points 0.4 to 0.7 m off the
    floor clustered 0.3 to 0.6 m nearer the radar than the body above them in three of the four, and standing there were
    none. The low points right under the body, the hips and the seat, are as far as the body, so those out from it by
    0.25 to 0.8 m are taken, and their directions from the body, over 8 s, give the way the person faces when they
    agree."""

    def __init__(self):
        self.knees = {}   # track id: deque of (t_ms, [unit vectors from the body to the knees' points])

    def frame(self, targets, points, t_ms, radar_height_m=1.46, radar=(0, 0)):
        """radar is where the radar is in the room, in mm, as the points and targets are."""
        knee_mm, low_mm, high_mm = ((h - radar_height_m) * 1000 for h in (KNEE_M, *TORSO_M))
        for target in targets:
            x0, y0 = target.get("x_mm", 0), target.get("y_mm", 0)
            near = [point for point in points if math.hypot(point[0] - x0, point[1] - y0) < BODY_NEAR_MM + KNEE_OUT_M[1] * 500]
            body = [point for point in near if low_mm <= point[2] <= high_mm]
            out = []
            if len(body) >= 3:
                cx, cy = median(point[0] for point in body), median(point[1] for point in body)
                r = math.hypot(radar[0] - cx, radar[1] - cy) or 1
                ux, uy = (radar[0] - cx) / r, (radar[1] - cy) / r   # from the body toward the radar
                for point in near:
                    away = math.hypot(point[0] - cx, point[1] - cy)
                    ahead = (point[0] - cx) * ux + (point[1] - cy) * uy
                    if point[2] < knee_mm and KNEE_OUT_M[0] * 1000 <= away <= KNEE_OUT_M[1] * 1000 and ahead >= -KNEE_BEHIND_M * 1000:
                        out.append(((point[0] - cx) / away, (point[1] - cy) / away))
            kept = self.knees.setdefault(target["id"], deque())
            kept.append((t_ms, out))
            while t_ms - kept[0][0] > FACING_MS:
                kept.popleft()
        tracks = {target["id"] for target in targets}
        self.knees = {track: kept for track, kept in self.knees.items() if track in tracks}

    def toward(self, track):
        """The way this track faces in the room, as a unit vector, or None."""
        ways = [way for _, frame in self.knees.get(track, ()) for way in frame]
        if len(ways) < FACING_LEAST:
            return None
        x, y = sum(w[0] for w in ways) / len(ways), sum(w[1] for w in ways) / len(ways)
        together = math.hypot(x, y)
        return (x / together, y / together) if together >= FACING_TOGETHER else None
