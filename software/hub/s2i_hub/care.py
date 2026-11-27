"""Someone who may need help. Pure logic on the frame's own time.

With elevation on, the radar shows who is upright and who is on the floor, so someone sitting or standing still is no
concern at all, and someone still on the floor outside a bed or chair gets the short waits. It still cannot see a fall
happen, and sitting on the floor looks like lying on it. Without elevation it has no heights, and what it can see is a
person who was moving, stopped abruptly and stayed down, or one who has not moved for a long time outside anywhere
people rest. Either way this says "may need help" and asks first. It is a prompt to go and look, never a diagnosis, and
without fresh frames it says nothing at all (SRS-03).

A motionless person can lose their track within seconds, because the radar drops tracks with no points. So a track that
vanishes away from the door is worrying, not the end of the concern: its timer keeps running at the last place it was
seen. On its own that only earns a question, because 5.7 hours of real recordings with no fall in them show that tracks
also vanish from people sitting at a desk. The radar node also resets its radar when its link goes and when its frames
stall, which clears every track (B-017): a concern about someone down goes on, under any track found where they were or
none; a fall seen just before, not yet read as the floor, is a concern of its own, which no track found after takes over
(_fell_unseen); and someone read on the floor soon after where a person was as the radar went blind may have been down
since (_found_down_there), and is told of no later than a fall seen there. Each of these is asked about first, and staff
are told the waits between a question and an alert after that, however late the Hub gets to it, unless its own clock and
its own waits, as they were before B-017, already say staff are told at that moment: then they are, in that same pass,
saying nobody was asked first, as after a stall (B-004), since holding it back would tell them later than before
(_escalate).

Every concern is asked about before staff are told, and staff are told only if nobody answers: getting up, moving on or
someone saying they are fine (acknowledge) ends it. A Hub that comes to a concern with both its waits passed, stalled or
with its waits just brought down, asks and tells in one pass and says so (unasked, B-004). In a bed, chair or sofa area,
keeping still is rest.py's to ask about (11/10). Being on the floor is this one's anywhere else, a chair area included,
but someone read low in a drawn bed or sofa area is lying there, and only rest.py's rules apply, with those rules off
none: the user's decisions of 11/21 and 11/24 (frame). Being on the floor gets the short waits if the points were seen
going down fast. Going down slowly is a concern too, as it may be a slow fall, the kind older people have, but it may
also be someone sitting on the floor or looking under the bed, so the Hub waits twice as long to ask and to tell. Moving
about down there says nothing, and a height nobody has heard about lately neither.

The waits come from those recordings: asking at 15 minutes and telling staff at 30 gave 0.17 false alerts an hour with
no bed or chair marked, against 4.4 at 2 and 5 minutes. A bed or chair area removes most of what remains."""
import itertools
import math

from .postures import FLOOR, OFF_THE_FLOOR

STILL_M = .45            # a resting track wanders about this much
HARD_STOP_M_S = .7       # moving at least this fast...
STOPPED_M_S = .2         # ...then this slow...
HARD_STOP_MS = 1500      # ...within this long is an abrupt stop
HAND_ON_FLOOR_M_S = 1.2  # a burst of fast points at a quick stop makes it more likely a fall
SLOW_FALL = 2            # how much longer the waits are on the floor with no fall seen
QUICK_M_S = 1.0          # that burst counts only from at least this speed; walking makes bursts of its own
CLEAR_MS = 1500          # moving again this long ends a concern
UP_MS = 3000             # sitting or standing this long ends one
SAME_PLACE_M = 1.0       # a new track this close to a lost one is the same person
RETURN_MS = 30_000       # the tracker finds someone still again within this, so an acknowledged track is kept that long
JUMP_M_S = 1.5           # a floor track crossing this fast before it reads up is the radar giving its number to someone
                         # else (11/21 20:56: 0.6 m in 0.35 s onto a person standing beside them), not them getting up
SPEED_OVER_MS = 250      # that speed is measured over at least this long
SOFA_GRACE_MS = 5000     # on the floor this long outside a sofa area, the floor rules stay when the track drifts into it
# In a drawn bed or sofa area this long without a break, by this frame's point and no margin, before a track there is
# the area's: as an area's entry (zones.ENTER_MS), and none of its way out, whose 0.15 m kept someone down 0.1 m outside
# the line in the area, and never asked about (review of P3K). A floor reading there is never the floor, not even before
# this: only one outside every area starts the floor rules (frame, review of P3BH)
AREA_ENTER_MS = 300
ABRUPT_CARRY_MS = 6000   # an abrupt stop seen while the posture still read upright counts if the floor follows this soon
SOMEONE_THERE_MS = 2 * UP_MS   # someone else up beside a lost track this long ends a question about it (not about the floor)
RISE_MS = 1500           # read up, near where they were down, this long before the track is theirs on their feet
REJOIN_MS = 3000         # a track back where it jumped from within this was a spike, and takes its concern back
HOLD_MS = 300            # a jump away holds this long before the concern is left where they were (one-frame spikes do not)
ACK_HOLD_MS = 5 * 60_000 # after "They are OK", someone still on the floor is asked about again from this long on (B-050)
FINE_HOLD_MS = 2 * 60_000   # after "I'm fine" said out loud, the same, sooner: nobody has looked (11/27)
RISE_GAP_MS = 500        # getting up is read frame by frame: the radar sends about 10 a second, and a gap past this (four
                         # frames lost) starts it again
BLIND_FOUND_MS = 60_000  # read on the floor this soon after someone was last seen there, as the frames stopped or the
                         # radar's numbers started again, they may have been down since (_found_down_there, B-017)
# A track lost no longer than this before the frames stopped or the numbers started again was in view as that happened,
# at the place it was last seen (_in_view): as long as the radar node waits on a radar sending nothing before it starts it
# again (STREAM_STALL_MS in radar_ctrl.c). A frame with nobody in it just before the gap made the track lost or let it go
# as passing, and a fall seen there was forgotten with it (review of P3BF). Longer, and tracks the tracker drops in the
# ordinary way from someone keeping still, seconds before, would count as well.
LOST_IN_VIEW_MS = 3000
# A fall seen as sight was lost (_fell_unseen) is a fast drop or an abrupt stop no longer ago than this. With the drop
# seen, the posture rules read the floor as soon as the track's height, the median of WINDOW_MS (3 s), is under
# FLOOR_M, with no FLOOR_HELD_MS (2 s) wait: a drop this long before the radar went blind and still no floor reading
# was someone sitting down fast, not falling. With the posture rules' whole 60 s, replayed on the 69 recordings, 11
# concerns were made at radar gaps, every one of them false or probably false: nine people who had sat down fast in
# that minute and two abrupt stops after a walk (review of P3BH's replays). Counted to the last frame the room had
# before the gap, not the track's own: one lost 3 s before it (_in_view) carried a drop 5.7 s old. An abrupt stop with
# no drop is no fall seen: two people who walked and sat down were taken for one at a 2.5 s stop of the frames. It
# is a place where a fall may have been (_blind_spot): a track found on the floor there has the fall's waits.
BLIND_FRESH_MS = 5000

OK, CHECK, ALERT = "ok", "check", "alert"
REST_RULES = ("sleep", "still", "sudden", "sofa", "night")   # rest.py's concerns: a place's, whoever is there


def concern_key(detail):
    """How the voice and the strip know one concern from another. A bed or sofa concern is the place's: its note names
    whoever is first there, which changes as tracks come and go, and a key with the track in it stayed open for good
    after the concern ended (sixth review). A floor concern is the track's (care.adopted carries it to a new one)."""
    rule = detail.get("rule")
    if rule in REST_RULES:
        return rule, None, detail.get("zone")
    return rule, detail.get("track"), detail.get("zone")


WATCH_IDS = itertools.count(1)   # every watch its own, never given again: the person's, whatever track they are under
CROWD_FRAMES = 3   # frames with someone else in them before a person counts as seen beside anyone (one is a reflection)


class Watch:
    def __init__(self, x, y, t_ms, person=None):
        self.id = next(WATCH_IDS)
        self.lineage = self.id   # this watch's first id, kept when it is found as nobody known: which concern it is
        # who it is about: a watch made afresh for the same track (seen up, moved on, in a bed or sofa area) is the same
        # person's, and a watch found again under another track goes on being theirs. Someone else's number taken over
        # (_keep_apart) or a new track starts another. The person rehearsing stood as the rehearsal began, and their
        # watch was made afresh at every frame up (review of P3R)
        self.person = self.id if person is None else person
        self.was = []            # the ids it had before it was found again as nobody known (_found)
        self.seen_others = False  # someone was in view while it was lost
        self.blind = False       # frames stopped while it was kept (no_data): nothing was seen of anyone
        self.x, self.y = x, y
        self.still_ms = self.seen_ms = t_ms
        # when this stretch of keeping still began. still_ms is the clock the questions go by, which someone looking moves
        # on (ACK_HOLD_MS) and a wave from the floor moves back; this one only a fresh stretch moves: what a rehearsal is
        # told apart by (review of P3Q: looked at, someone still down taken for the rehearsal begun after)
        self.began_ms = t_ms
        self.stage = OK
        self.abrupt = False
        self.floor = False       # read on the floor with the track outside every drawn bed and sofa area (frame)
        self.dropped = False
        self.adopted = False     # taken over by a new track, which says nothing about how this person is
        self.up_ms = None
        self.moved_ms = None
        self.waved_off = False
        # when a wave, "fine" or someone looking last said they were fine (waved_off). It speaks for what came before it
        # only: a fast drop after it is news it never answered (_fell_unseen, review of P3BH)
        self.waved_ms = None
        self.wave_noted = False
        self.said_fine = False   # said out loud they were fine while this could not end it
        self.lost = False
        self.floor_ms = None     # when they were first read on the floor, outside every drawn bed and sofa area
        # read low in a drawn bed or sofa area, and not yet on the floor outside: since when. Lying there is the area's,
        # but the watch, its clock and what it saw of a fall are kept, for should they be read on the floor outside it,
        # as they were before B-017 (_lying_there, review of P3BH)
        self.low_in_ms = None
        # read low first within AREA_ENTER_MS of coming into the area, with a drop, a stop or a question by then: a floor
        # watch before B-017 would have kept them (kept_down), and the clock kept for it was the track's own. Otherwise
        # the area's from the start, as before, and the clock kept for it only borrowed by whoever is found beside it
        # (_found_down_there, review of P3BL)
        self.low_in_base = False
        # read low first within AREA_ENTER_MS of coming in, fall seen or not: before B-017 a floor watch, kept there
        # SOFA_GRACE_MS (or for good with a fall seen), and out on the floor as one, however they came out (_still_down)
        self.low_in_first = False
        self.low_jump_ms = None   # since when their number has been away faster than a floor track crosses (HOLD_MS)
        self.low_far_ms = None    # since when it has been more than SAME_PLACE_M off them, not read low (HOLD_MS)
        # read up while lying there as a floor watch kept them before B-017 (low_in_base): since when, without a break,
        # and the last such frame. Only RISE_MS of it ends lying there, as it ended that floor watch (_still_down)
        self.low_risen_ms = None
        self.low_up_seen = None
        self.low_in_down = False   # what kept such a reading to the floor rules then: a drop, a stop, a question
        self.low_in_abrupt = False  # the abrupt stop among it, kept here, not as abrupt, while they lie there
        self.low_in_found = False  # lost while lying there and found again: whoever it is now has not shown them down
        # when the low spell this floor reading is part of began: read low in a drawn area first (low_in_ms) or
        # floor_ms. Down SOFA_GRACE_MS from it, and read low outside then, it is the floor's, as before B-017 (frame)
        self.floor_from_ms = None
        self.low_out_ms = None   # when last read low outside every drawn bed and sofa area
        self.renumbered = False  # kept over the radar's numbers starting again: only someone looking ends it
        self.abrupt_ms = None    # when an abrupt stop was seen, carried to the watch that follows an upright reading
        # the same, only for a stop seen with the track outside every drawn bed and sofa area, by that frame's point and
        # no margin: what _fell_unseen counts. In an area, lying down is the area's, entered 100 ms before or not
        self.abrupt_out_ms = None
        # the posture rules say its points fell fast (postures.dropped, kept there 60 s), and the frame they first said so
        # had the track outside every drawn bed and sofa area (CareWatch.drops); carried as abrupt_ms is (_fell_unseen)
        self.fell_ms = None
        self.blind_fall = False  # a concern because of a fall seen just before sight was lost (_fell_unseen)
        self.fell_there = False  # read on the floor where such a fall was seen: a fall's waits (_found_down_there)
        # the falls seen as sight was lost (blind_fall watches) this track, found on the floor where they were, may be:
        # told of no later than they are, and named in its notes so that the two can be tied (_found_down_there)
        self.related = []
        # made a concern, or put back, with no question of its own before (_fell_unseen, _found_down_there): asked about
        # first, and staff told the waits between a question and an alert after, unless its own clock says sooner
        # (_escalate)
        self.ask_first = False
        # when such a concern was asked about, or the fall it may be was (related): staff are told the waits between a
        # question and an alert after (_answering)
        self.asked_ms = None
        # its clock as it was before B-017, with no place or fall seen as sight was lost (_found_down_there,
        # _fell_unseen): staff are never told later than this and its own waits would have told them
        self.own_still_ms = None
        # its own waits are a fall's as before B-017: found on the floor where someone lay in a drawn area with a drop
        # or a stop seen, whose floor watch it would have taken over then (_found_down_there)
        self.own_fell = False
        self.acked = False       # quiet because someone acknowledged, not because they waved
        self.rose = False        # read up near where they were on the floor for RISE_MS, with no jump on the way
        self.risen_ms = None     # since when it has read up there
        self.jump_ms = None      # since when the track has been away after a jump; HOLD_MS of it leaves the concern
        self.far_ms = None       # since when it has read up more than SAME_PLACE_M away, not yet seen getting up
        self.confirmed = True    # the track has shown this person down (a track that adopted the concern must)
        self.jump = 0.0          # kept for the notes: fastest crossing seen while not yet up (m/s)
        self.trail = []          # (t_ms, x, y) of the last second, for that speed


class CareWatch:
    """check_s and alert_s are measured from the moment a track stopped; abrupt_* apply after an abrupt stop."""

    def __init__(self, check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60):
        self.check_ms, self.alert_ms = check_s * 1000, alert_s * 1000
        self.abrupt_check_ms, self.abrupt_alert_ms = abrupt_check_s * 1000, abrupt_alert_s * 1000
        self.watches = {}
        self.recent = {}         # track id -> (t_ms, speed) of the last fast moment
        self.spare = -1000       # keys no track has, for a lost watch whose number the radar gave to someone else
        self.took = {}           # track -> the spare key of the concern whose number it took: never "someone there" for it
        self.spiked = {}         # track -> (spare key, when) of a concern it left behind with a jump, which it may take back
        self.called_ms = None    # someone asked for help out loud with nobody of concern on the radar; staff were told
        self.in_area = {}        # track -> since when its point has been inside a drawn bed or sofa area, without a break
        # who has been in view beside anyone else: found again, any track near may be them or the other (_adopt)
        self.crowded = set()
        self.crowd_now = False   # more than one track in this frame, ours or the radar's own
        self.crowd_frames = 0    # how many frames have had more than one
        self.crowd_seen = {}     # person -> frames they were in with more than one in it (crowded at CROWD_FRAMES)
        self.renamed = {}        # who a watch is about after new numbers -> who it was about before (renumbered)
        self.renumbers = 0       # how many times the numbers started again
        self.gaps = 0            # how many times frames stopped (no_data): whoever is seen after may be anyone
        # (x, y, seen_ms, fell) of each person in view as the frames stopped or the numbers started again, whose watch
        # ended there with no fall seen, or became a fall seen as sight was lost (fell): where they were last seen, and
        # when (_blind_spot, _set_apart, _found_down_there)
        self.blind_spots = []
        self.just_lost = {}      # track -> its watch, let go as passing in the last LOST_IN_VIEW_MS (_in_view)
        # track -> whether the posture rules' fast fall on it (postures.dropped) was first said with the track outside
        # every drawn bed and sofa area, by that frame's point and no margin; False once it has been counted (_set_apart)
        self.drops = {}
        self.last_frame_ms = None   # when the last frame came, with anyone in it or not

    def renumbered(self):
        """The radar's track numbers start again: a number heard before is someone else's now. Returns the notes.

        Each concern goes on under a key no track has, lost, told in a care.adopted note so that what keeps concerns by
        their track (the voice, the strip, whose a rehearsal's is) moves with it: moved silently, a rehearsal's question
        went on to staff as a real alert (review of P3N). Kept under its old number, it was ended as "upright" by whoever
        the radar gave that number next, standing beside them (review of P3M); taken over by someone else beside them
        who went low for 8 s and got up, it was too (review of P3N). Nothing after new numbers says which track is
        whose, so such a concern is still asked about and told of on time, under any track that takes it over or none,
        and only someone looking ends it (acknowledge). A fall seen just before, not yet read as the floor, stopped
        abruptly or not, is a concern of its own from now on, which no track takes over (_fell_unseen). A watch with no
        concern goes; so does what each
        number did in a bed or sofa area (review of P3L); where its person was is kept a while (_blind_spot)."""
        self.renumbers += 1
        notes = self._sight_lost()
        self.in_area.clear()
        self.drops.clear()   # the posture rules forget every number too (state._new_tracks)
        for track in [key for key in self.watches if isinstance(key, int) and key >= 0]:   # spare keys are below 0
            watch = self.watches.pop(track)
            if watch.stage == OK and not self._down(watch):
                self._blind_spot(watch)
            else:
                watch.lost = watch.renumbered = True
                self._unseen(watch)
                # a fall its old number showed is counted already (_sight_lost): a track that takes it over never brings
                # these up to date, and a later gap took them for a fall seen as that happened (_fell_unseen)
                watch.fell_ms, watch.abrupt_ms, watch.abrupt_out_ms = None, None, None
                self.spare -= 1
                self.watches[self.spare] = watch
                notes.append(self._carried(self.spare, watch, track))
                # after new numbers nothing says who is who: the concern, and whose it was judged as it moved, go on;
                # who it is about is known no more (review of P3T: by whether a new number met the old ones, a
                # rehearsal went to staff as real, or a real fall as the rehearsal's)
                again = next(WATCH_IDS)
                if watch.person in self.crowded:
                    self.crowded.add(again)
                self.crowd_seen[again] = self.crowd_seen.get(watch.person, 0)
                self.renamed[again] = watch.person
                watch.person = again
        self.took.clear()
        self.spiked.clear()
        self.recent.clear()
        return notes

    def configure(self, check_s, alert_s, abrupt_check_s, abrupt_alert_s):
        self.check_ms, self.alert_ms = check_s * 1000, alert_s * 1000
        self.abrupt_check_ms, self.abrupt_alert_ms = abrupt_check_s * 1000, abrupt_alert_s * 1000

    @staticmethod
    def _down(watch):
        """Read on the floor, or stopped abruptly: what the floor rules protect. A gap, a lost track or a track number
        moving on only delays. Read on the floor, nothing but an acknowledgement or the person seen up where they were
        down ends it. Stopped abruptly and not read on the floor, it ends as well when they move on in view, and, not yet
        asked about, when they are lost by a way out (review P2Q)."""
        return watch.floor or watch.abrupt

    def no_data(self):
        """Frames stopped: what the person is doing is unknown, so a question about someone off the floor ends without a
        verdict. A concern staff have been told of stays, kept as lost, until someone acknowledges it or the person is
        seen up: a Wi-Fi blip ended the siren and the red light with someone still on the floor (sixth review). So does
        any concern about someone down, with its timer, asked about yet or not: ended by a 3 s gap before the first
        question, it was never asked again and staff were never told (review of 11/23, B-003). A fall seen just before,
        not yet read as the floor, stopped abruptly or not, is a concern of its own from now on, which no track takes
        over (_fell_unseen). Where each other person in view was is kept a while (_blind_spot)."""
        self.gaps += 1
        notes = self._sight_lost()
        self.in_area.clear()   # unseen is a break
        for track, watch in list(self.watches.items()):
            # lying in a drawn bed or sofa area is kept too, with its clock, as a floor reading there was before B-017:
            # found again on the floor outside it, it goes on from then (_lying_there); nothing is said of it meanwhile
            if watch.stage == ALERT or self._down(watch) or (watch.low_in_ms is not None and watch.stage == OK):
                if watch.low_in_ms is not None:
                    self._blind_spot(watch)   # and where they lay, should another track take this one over (P3BJ)
                watch.lost = True
                watch.blind = True
                self._unseen(watch)
                continue
            if watch.stage != OK:
                notes.append(("care.unknown", self._detail(track, watch)))
            self._blind_spot(watch)
            del self.watches[track]
        self.recent.clear()
        return notes

    def _in_view(self, watch):
        """In view as the frames stopped or the numbers started again: in the last frame, or lost no more than
        LOST_IN_VIEW_MS before it."""
        return not watch.lost or (self.last_frame_ms is not None and self.last_frame_ms - watch.seen_ms <= LOST_IN_VIEW_MS)

    def _sight_lost(self):
        """The frames stopped or the radar's numbers started again: whoever was in view, a fall seen and where they were
        (_fell_unseen, _blind_spot). A watch let go as passing just before counts as well. Returns the notes."""
        notes = []
        for track, watch in self.just_lost.items():
            if self._fell_unseen(watch):
                notes += self._set_apart(track, watch)
            else:
                self._blind_spot(watch)
        self.just_lost.clear()
        for key, watch in list(self.watches.items()):
            if self._fell_unseen(watch):
                notes += self._set_apart(key, watch)
        return notes

    def _fell_unseen(self, watch):
        """A fall seen as sight was lost (B-017): someone in view (_in_view), not read on the floor, whose points the
        posture rules said had fallen fast (fell_ms) within BLIND_FRESH_MS, the track outside every drawn bed and sofa
        area in the frame they first said so, while the posture still read them upright, as it does for a few seconds of
        a fall. The radar node resets its radar when its link goes and when its frames stall, and every track goes with
        it: the watch was dropped, and if the radar found them again it was a new track on the floor, asked about from
        then with a slow fall's waits; if it did not, nobody was ever asked (review of P3BF). Now it is a concern about
        someone down, on its own clock and a fall's waits, asked about and told of by tick() with no frames and as any
        lost concern is with them. Its notes say blind_fall.

        So is someone who also stopped abruptly then. Kept as lost, as before B-017, their concern was taken over by
        whoever the radar gave their number to after a short gap, or by a track found near, and that track standing
        there ended it at once, or 3 s after it was asked about (review of P3BH). It keeps its stage, its clock and when
        it was asked: a question already asked is not asked again, and staff are told no later than its own clock and
        waits told them before (own_still_ms). Someone already told of, or read on the floor, is the floor rules' as
        ever.

        It is its event's, and nobody else's (_set_apart). Nothing after the gap says who is who (reviews of P3M, P3N,
        P3T): taken over by the track found where they were, under their old number after a short gap or under another
        after new numbers, it was ended by that track standing there for a few seconds or walking off, by its wave, or by
        anyone in the room saying "fine", whoever the track was (review of P3BG). So no track takes it over, nothing a
        track does ends it, a voice saying "fine" is passed on as one from the floor is, and only someone looking ends it
        (acknowledge), as a concern kept over new numbers. A track found on the floor where they were is a concern of
        its own, counted from when they were last seen, and told of no later than this one (_found_down_there); all its
        own readings count for it. Not yet asked about, it is asked about first when the Hub comes to it, however long
        they had been still before, and staff are told the waits between a question and an alert after, or when its own
        clock says, if it had one before B-017 (ask_first, _escalate); already asked about keeping still, staff are told
        at once, as they would have been once it was read on the floor.

        A wave, or someone saying or looking that they were fine (waved_off), answers only what came before it: a fast
        drop after it is news it never answered, and counts all the same (waved_ms; review of P3BH: a wave seconds
        earlier kept an independent fall from ever being asked about). A drop before the wave does not.

        What this costs: someone who sat down fast onto a low seat, or went to the floor and back up, in the 5 s
        before the radar resets (BLIND_FRESH_MS, not the posture rules' 60 s), is asked about, and staff are told unless
        someone looks: getting up, walking off, waving or saying they are fine no longer ends it. Accepted for fall
        safety: it needs the frames to stop or the numbers to start again on top of a fast drop to 0.6 m or lower just
        before, and without it a fall then went unasked. An abrupt stop with no drop is no fall seen, only a place
        (_blind_spot). Its notes say blind_fall, so that how often it is told of for nothing can be counted on its own.
        A drop seen in a drawn bed or sofa area is not counted, as lying down there is not the floor. Returns whether it
        is now a concern."""
        if watch.blind_fall or watch.stage == ALERT or watch.floor or not self._in_view(watch):
            return False
        if not self._fresh(watch.fell_ms):
            return False
        if watch.waved_off and (watch.waved_ms is None or watch.fell_ms <= watch.waved_ms):
            return False   # the wave, or the look, came after the drop: it answered it
        kept = self._down(watch)   # stopped abruptly: kept over the gap before B-017, on its own clock
        watch.abrupt = watch.blind_fall = True
        watch.dropped = True
        watch.waved_off = watch.acked = False   # what said they were fine came before this
        watch.related = []
        # kept where it was last seen: someone upright is watched from where they last moved, which a fall can have left
        # behind. Its clock is its own: put on to its question, it said nothing of how long they had been still, and a
        # late tick asked and told in one pass anyway (review of P3BG)
        watch.x, watch.y = self._last_place(watch)
        if watch.stage == OK:
            watch.ask_first = True
            if kept and watch.own_still_ms is None:
                # its question, and staff told, when they would have been before B-017, and never later (B-004)
                watch.own_still_ms = watch.still_ms
        return True

    def _set_apart(self, key, watch):
        """A fall seen as sight was lost (_fell_unseen) goes on under a key no track has, lost, at the place they were
        last seen: no track found after takes it over, so none of its readings, nor its wave, can end it (review of
        P3BG), and each track found there is watched as its own. Where they were is a place: a track read on the floor
        there soon after counts from when they were last seen (_found_down_there). The drop it counted is not counted
        again at a later gap. Returns its care.adopted note, as renumbered gives each concern it moves, so that what
        keeps concerns by their track (the voice, the strip, whose a rehearsal's is) moves with it."""
        watch.lost = True
        self.blind_spots.append((watch.x, watch.y, watch.seen_ms, True, watch.seen_ms, False))
        if key in self.drops:
            self.drops[key] = (self.drops[key][0], False)
        if isinstance(key, int) and key < 0:
            return []   # under a key no track has already
        self.watches.pop(key, None)
        self.spare -= 1
        self.watches[self.spare] = watch
        return [self._carried(self.spare, watch, key)]

    @staticmethod
    def _kept(watch):
        """A concern only someone looking ends (acknowledge): kept over new numbers (renumbered), or a fall seen as sight
        was lost (blind_fall). Nothing says the track under it, or the voice, is the person it is about."""
        return watch.renumbered or watch.blind_fall

    def _fresh(self, at_ms):
        """Is a drop or a stop seen at at_ms no older than BLIND_FRESH_MS at the last frame before sight was lost?"""
        return at_ms is not None and self.last_frame_ms is not None and self.last_frame_ms - at_ms <= BLIND_FRESH_MS

    @staticmethod
    def _last_place(watch):
        return (watch.trail[-1][1], watch.trail[-1][2]) if watch.trail else (watch.x, watch.y)

    def _blind_spot(self, watch):
        """Someone in view whose watch ends as the frames stop or the radar's numbers start again, with no fall seen
        (_fell_unseen): where they were last seen, and when. A watch read on the floor there soon after may be them, down
        since (_found_down_there). Someone a wave or someone looking said was fine is no exception: that said nothing of
        them after it, and they were last seen after it (review of P3BH)."""
        lying = watch.low_in_ms is not None   # in a drawn area, however long ago the track lost them (_lying_there)
        if watch.stage == ALERT or self._down(watch) or not (lying or self._in_view(watch)):
            return
        # stopped abruptly just before, with no drop: a place where a fall may have been, the fall's waits for a track
        # found on the floor there, and no concern of its own (BLIND_FRESH_MS). Not a stop a wave or a look came after
        stop = watch.abrupt_out_ms
        fell = self._fresh(stop) and not (watch.waved_off and (watch.waved_ms is None or stop <= watch.waved_ms))
        seen = since = watch.seen_ms
        if lying:
            # lying there, low: its clock, and the drop or stop seen, as a floor reading there kept them before B-017.
            # Only the place was kept, and the one found on the floor beside the area after the new numbers was asked
            # about and told of from when they were last seen, on a slow fall's waits (review of P3BJ). Lost, it was
            # kept as lying there until now: seen now, or a place of a minute ago was gone before anyone was found
            fell, since = fell or watch.dropped or watch.low_in_abrupt, self._lying_since(watch)
            if watch.lost and self.last_frame_ms is not None:
                seen = max(seen, self.last_frame_ms)
        self.blind_spots.append((*self._last_place(watch), seen, fell, since, lying and watch.low_in_base))

    def _found_down_there(self, watch, x, y, t_ms):
        """A watch begun since the frames stopped or the numbers started again, read on the floor for the first time,
        within SAME_PLACE_M of where someone was last seen as that happened (_blind_spot, _set_apart), within
        BLIND_FOUND_MS: they may have been down since they were last seen, so their wait is counted from then. Called
        once this frame's own signs of a fall are in (review of P3BF), and never for a track in a drawn bed or sofa area
        (frame).

        Nothing says which track is whose after a gap or new numbers (reviews of P3M, P3N, P3T), so each way it can be
        read goes to asking sooner: a place is not taken by the first watch found there, and two found near one place,
        or near two places, all count from the earliest. Nothing read up there takes a place away, as a bystander
        standing there, or the person found again reading sitting before the floor, is no sign they were up since
        (review of P3BF), and neither does someone looking at a concern near it: that says nothing of whoever else was
        there, and took a second person's place 0.8 m away, or a second gap's at the same spot, with it (review of
        P3BG). A place goes only BLIND_FOUND_MS after it was seen, or with care switched off (acknowledge).

        Where a fall was seen as sight was lost (_set_apart), the track found there gets a fall's waits as well
        (fell_there): asked about, and told of, with that concern, rather than 20 s and a minute after it, so that
        someone looking at the one sees to both (B-050 keeps a watch not yet asked about waiting for its own question).
        It is a concern of its own, and nothing it shows ends the other: a second fall there is not swallowed.

        Such a fall, still open, is never seen again, so a track found on the floor near where it was may be that person
        however late it is found: it is counted from the fall's own clock, as asked about when the fall was, and told of
        no later than it (related, _answering), and its notes name it (related) so that the page and the messages can
        tie the two. Found after the fall was asked about, on its own question's clock it was told 20 s after the fall:
        asked at 30 s, found down at 50 s, told at 90 s rather than with it at 70 s (review of P3BH).

        Put back past its question, or its waits brought down, it is asked about first, when the Hub comes to it, and
        staff are told the waits between a question and an alert after, or when its own clock and its own waits, as
        before B-017, would have told them, whichever comes first (ask_first, own_still_ms, _escalate). When that is in
        the very pass it is asked in, both go out together and the alert says nobody was asked first, as they did before
        B-017: holding the alert would tell staff later than that (review of P3BH: someone last seen at 100 s, a track
        found there at 110 s, first read on the floor with a fast drop at 145 s, waits of 20 s and 30 s). It only ever
        brings a question and an alert sooner: nothing here starts a concern, ends one or puts one off. Someone looking,
        for the whole room, before its own clock would have asked it, puts it back to its own clock (acknowledge)."""
        if watch.stage != OK:
            return
        # each place by when it was last seen, counted from when they may have been down since (since_ms: when last
        # seen, or for someone lying in a drawn area, its clock). One left in this very frame counts for a watch begun
        # in it: someone standing where a person lay, taking their lost watch over, left the place, and the track low
        # just outside, in the same frame, began then and was counted from then (review of P3BK)
        spots = [(since_ms, fell, lay) for spot_x, spot_y, seen_ms, fell, since_ms, lay in self.blind_spots
                 if seen_ms <= watch.began_ms and t_ms - seen_ms <= BLIND_FOUND_MS
                 and math.hypot(x - spot_x, y - spot_y) <= SAME_PLACE_M]
        # falls seen as sight was lost, near, before this track began, and not yet looked at (only that ends one)
        falls = [other for other in self.watches.values() if other.blind_fall and other is not watch
                 and other.seen_ms < watch.began_ms and math.hypot(x - other.x, y - other.y) <= SAME_PLACE_M]
        watch.related += [fall for fall in falls if fall not in watch.related]
        since = min([since_ms for since_ms, _, _ in spots] + [fall.still_ms for fall in falls], default=watch.still_ms)
        # a fall seen there, and none in its own readings, which would give it the fall's waits anyway
        fell = (bool(falls) or any(fell for _, fell, _ in spots)) and not (watch.abrupt or watch.dropped)
        lay = [(since_ms, fell) for since_ms, fell, lay in spots if lay]
        if since >= watch.still_ms and not fell:
            return
        if watch.own_still_ms is None:
            watch.own_still_ms = watch.still_ms
        if lay:
            # where someone lay in a drawn area, not yet on the floor outside it, as a floor watch before B-017 kept
            # them (low_in_base): their floor watch was taken over by the track found beside the area, clock, drop and
            # all. That is this one's own clock, then, and its own waits: held to its question, it was told 40 s after
            # both waits had passed (review of P3BJ). Lying there as the area's from the start, the clock is only
            # borrowed: asked sooner, and put back to its own when a look may have been at someone else (P3BL)
            watch.own_still_ms = min(watch.own_still_ms, min(since_ms for since_ms, _ in lay))
            watch.own_fell = watch.own_fell or any(fell for _, fell in lay)
        watch.still_ms = min(watch.still_ms, since)
        watch.fell_there = watch.fell_there or fell
        watch.ask_first = True

    def tick(self, t_ms):
        """Without frames, a concern about someone down still comes to its question and its alert on time: with the
        radar or the gateway gone, staff heard nothing until frames came back (review of 11/23, B-004). Called only while
        no frames arrive; the notes say so."""
        notes = []
        for track, watch in list(self.watches.items()):
            if watch.lost and self._down(watch) and not watch.waved_off:
                notes += [(kind, {**detail, "radar_silent": True}) for kind, detail in self._escalate(track, watch, t_ms)]
        return notes

    def acknowledge(self, reason="acknowledged", t_ms=None, others=False, hold_ms=ACK_HOLD_MS):
        """Someone has looked. What was being asked about or told of is cleared, and only that: someone else on the floor
        not yet asked about was silenced with it (review of 11/23, B-050). Someone still on the floor is asked about
        again from hold_ms on, as if they had just gone down: "They are OK" pressed by mistake, or staff gone to
        call an ambulance, kept the floor quiet for as long as they lay there. Others are quiet until they move.
        Switched off (reason "off"), every track is quiet until it moves. others: a concern this watch does not keep,
        the bed and sofa rules', was being asked about or told of too, so the look may have been at that. "I'm fine" said
        out loud ends them the same way (said), with someone still on the floor asked again sooner (FINE_HOLD_MS).

        It is pressed for the room, not for one concern. A concern asked about only because its clock was brought back
        to a place or a fall seen as the radar went blind (own_still_ms), which its own clock and its own waits, as
        before B-017, had not yet come to, may be someone else than whoever was looked at. Before B-017 it was not asked
        yet, so this passed it by: held ACK_HOLD_MS, it was asked and told of minutes later than that (review of P3BH: a
        third concern looked at, 1 m away, put off someone found down at 50 s from being told at 170 s). So it goes back
        to just that, its own clock and waits, with nothing borrowed, and is asked and told of when it would have been
        (_own_clock). Unless the look can only have been at it: when it is the only concern being asked about or told of
        in the room, it is held as above; put back, someone alone in the room, looked at, was asked again at once
        (B-050). Not when another one is, however near, a fall it may be or not: one 0.8 m off, looked at, held it as
        if it were the same, and it was told of later than before B-017 (review of P3BJ). Asked about on its own clock,
        it is held as above."""
        notes = []
        # what the look can have been at: every concern being asked about or told of, a call for help with nobody on the
        # radar and the bed and sofa rules' as well, before any is cleared
        looked = [watch for watch in self.watches.values() if watch.stage != OK]
        alone = len(looked) <= 1 and self.called_ms is None and not others
        if self.called_ms is not None:
            notes.append(("care.cleared", {**self._voice_detail(), "reason": reason}))
            self.called_ms = None
        # Looking at one concern says nothing of anyone else who was in view as the radar went blind: the places where
        # they were stay (_found_down_there), and the wait ACK_HOLD_MS keeps is the looked-at watch's own. Cleared near
        # what was looked at, they took a second person's place 0.8 m away with them, and that person, found on the floor
        # there after, was counted from then (review of P3BG). Switched off, no place is.
        if reason == "off":
            self.blind_spots, self.just_lost = [], {}
        for track, watch in list(self.watches.items()):
            if self._kept(watch):
                # kept over new numbers, or a fall seen as the radar went blind, so nothing after could end it: looked
                # at, it ends. Someone still down is a new track's own concern from its first frame low (renumbered).
                # One not yet asked about was not looked at: it waits for its question, as any other does (B-050);
                # looking at another alarm took it away unasked, unsaid (review of P3O). Switched off, it goes.
                if watch.stage == OK and reason != "off":
                    continue
                if watch.stage != OK:
                    notes.append(("care.cleared", {**self._detail(track, watch), "reason": reason}))
                del self.watches[track]
                continue
            if watch.stage == OK and reason != "off":
                continue
            if watch.stage != OK:
                notes.append(("care.cleared", {**self._detail(track, watch), "reason": reason}))
                if reason != "off" and not alone and self._asked_early(watch, watch.seen_ms if t_ms is None else t_ms):
                    self._own_clock(watch)   # not held, not let go even if out of sight: as before B-017
                    continue
                watch.stage = OK
            watch.acked = True
            if watch.floor and reason != "off":
                # still a floor watch: only them seen getting up, for RISE_MS, ends it; one frame misread as standing
                # took the place of the concern, and nobody was asked again (review of 6a5bf7f)
                watch.acked = False
                watch.waved_off = False
                watch.still_ms = (watch.seen_ms if t_ms is None else t_ms) + hold_ms
                watch.own_still_ms, watch.ask_first, watch.asked_ms = None, False, None   # asked, and looked at
                watch.wave_noted = False
            else:
                watch.waved_off = True
                watch.waved_ms = watch.seen_ms if t_ms is None else t_ms   # a drop after it is news (_fell_unseen)
            if watch.lost:
                # not in sight when someone looked: helped up and away, or still there and found again as a new track,
                # which is asked about as anyone on the floor is
                del self.watches[track]
        return notes

    def _asked_early(self, watch, t_ms):
        """Asked about (or told of) only on a clock brought back to a place or a fall seen as sight was lost: by its own
        clock and its own waits, as before B-017 (own_still_ms, _limits own), its question was not yet due at t_ms."""
        return watch.own_still_ms is not None and t_ms - watch.own_still_ms < self._limits(watch, own=True)[0]

    @staticmethod
    def _own_clock(watch):
        """Back to what its own readings say, as before B-017: not asked about, on its own clock and its own waits, with
        no place, no fall it may be, and no time to answer borrowed from either (acknowledge)."""
        watch.stage = OK
        watch.still_ms, watch.own_still_ms = watch.own_still_ms, None
        watch.ask_first, watch.asked_ms, watch.fell_there, watch.related = False, None, watch.own_fell, []
        watch.up_ms = watch.moved_ms = None
        watch.said_fine = watch.wave_noted = False

    def waved(self, track):
        """A wave from someone upright says they are fine. From the floor, or once staff have been told, it may be a call
        for help, so it is passed on and nothing is cancelled. It only ever speaks for the track that waved, and so
        never for a concern only someone looking ends (_kept): the track under one kept over new numbers may be anyone,
        and its wave ended the question (review of P3BG). A fall seen as the radar went blind is under no track at all."""
        watch = self.watches.get(track)
        if watch is None:
            return []
        # someone lying in a drawn area (a floor watch kept them before B-017), or with a fall seen there, waves from
        # the floor: taken as fine, out of the area with no posture read their clock started again at every frame
        # and they were never asked about (found looking over P3BR's path)
        lying = watch.low_in_ms is not None and (watch.low_in_first or watch.low_in_down)
        if watch.floor or watch.stage == ALERT or self._kept(watch) or lying:
            if watch.stage == OK and watch.floor and watch.still_ms > watch.seen_ms:
                # after someone looked (acknowledge), a wave from the floor ends the wait: they are asked about again at
                # the next frame, rather than ACK_HOLD_MS on (B-050)
                watch.still_ms = watch.seen_ms - self._limits(watch)[0]
                watch.own_still_ms = None
                return []
            if watch.stage == OK or watch.wave_noted:
                return []
            watch.wave_noted = True
            return [("care.waved", self._detail(track, watch))]
        notes = [("care.cleared", {**self._detail(track, watch), "reason": "waved"})] if watch.stage != OK else []
        watch.stage = OK
        watch.waved_off = True
        # it speaks for what this track showed up to its last frame: a drop first seen in the frame the wave came with,
        # or after, is news it never answered (_fell_unseen)
        watch.waved_ms = watch.seen_ms
        if watch.lost:
            del self.watches[track]
        return notes

    def said(self, answer, t_ms, others=False):
        """A spoken answer heard by the speaker node: "fine" or "help". The node cannot tell who in the room spoke.

        "fine" is an answer, and the question and the alarm are for someone who does not answer (the user's rule, 11/4:
        "都要先问，然后没回复就报警"). So it ends every concern being asked about or told of, as "They are OK" does
        (acknowledge), on the floor or not, kept over new numbers or seen as the radar went blind. Someone still on the
        floor is asked about again from FINE_HOLD_MS on, and told of only if they do not answer then. Until 11/27 a voice
        never relaxed the floor rules: someone at a desk, read as on the floor, said "我没事", was told "你好像还在地上"
        and asked again, the alert still to come ("我说了我没事，他还一直再报警"). others: as for acknowledge.

        Whoever says it: the node cannot tell, and "I'm fine" from anyone in the room ends the concerns of everyone in it,
        someone else down and not answering included. That is the user's decision (11/27, on being told exactly that
        in the review of P3CO: "这个是我要的"): someone in the room who speaks for it is there with them.

        "help" tells staff at once about everyone being asked after, and with nobody of concern on the radar it raises an
        alert of its own, since the radar may simply not see them."""
        notes = []
        if answer == "fine":
            return self.acknowledge("said_fine", t_ms, others=others, hold_ms=FINE_HOLD_MS)
        if answer != "help":
            return notes
        asked = [(track, watch) for track, watch in self.watches.items() if watch.stage == CHECK]
        for track, watch in asked:
            watch.stage = ALERT
            notes.append(("care.alert", {**self._detail(track, watch), "still_s": round((t_ms - watch.still_ms) / 1000), "voice": "help"}))
        told = any(watch.stage == ALERT for watch in self.watches.values()) or self.called_ms is not None
        if not asked and not told:
            self.called_ms = t_ms
            notes.append(("care.alert", {**self._voice_detail(), "still_s": 0, "voice": "help"}))
        elif not asked:
            notes.append(("care.called_again", self._voice_detail()))
        return notes

    @staticmethod
    def _voice_detail():
        return {"track": None, "abrupt": False, "floor": False, "lost": False, "x": None, "y": None}

    @staticmethod
    def _detail(track, watch):
        detail = {"track": track, "abrupt": watch.abrupt, "floor": watch.floor, "lost": watch.lost, "x": round(watch.x, 2), "y": round(watch.y, 2),
                  "began_ms": watch.began_ms, "watch_id": watch.id, "person": watch.person, "lineage": watch.lineage}
        if watch.said_fine:
            detail["said_fine"] = True
        if watch.blind_fall:
            detail["blind_fall"] = True   # a fall seen just before the radar went blind, not read on the floor (_fell_unseen)
        if watch.fell_there:
            detail["fell_there"] = True   # found on the floor where one was: its waits are that fall's (_found_down_there)
        if watch.related:
            # the falls seen as the radar went blind that this track, found on the floor where they were, may be: told
            # of with them, a concern of its own all the same (_found_down_there)
            detail["related"] = [{"watch_id": fall.id, "lineage": fall.lineage} for fall in watch.related]
        return detail

    @classmethod
    def _carried(cls, track, watch, was):
        """The care.adopted note of a concern going on under another key. Its began_ms is when it began: whose it is, the
        rehearsal's or not, is judged by that as it moves (review of P3P: judged by the time it moved, someone down before
        the rehearsal began went to staff as the rehearsal)."""
        return ("care.adopted", {**cls._detail(track, watch), "was": was})

    def _limits(self, watch, own=False):
        """Its waits: a question's and an alert's. own: as its own track's readings alone say, without a fall seen where
        it was found (fell_there), but for one where someone lay in a drawn area, whose waits it had before
        (own_fell)."""
        if watch.abrupt or (watch.floor and (watch.dropped or (watch.fell_there and (not own or watch.own_fell)))):
            return self.abrupt_check_ms, self.abrupt_alert_ms
        if watch.floor:
            return self.abrupt_check_ms * SLOW_FALL, self.abrupt_alert_ms * SLOW_FALL
        return self.check_ms, self.alert_ms

    def _moved(self, track, watch, x, y, t_ms):
        """Returns notes once the track has really moved on; a single jump of the estimate does not count."""
        if watch.stage == OK:
            # gone from where they lay, under a track that never showed them down there; or, lying there with a fall seen,
            # their number jumped off faster than a floor track crosses (JUMP_M_S, frame): someone else's now, and where
            # they lay stays a place, as that floor watch before B-017 was kept apart where they went down (_still_down,
            # _keep_apart), and the one found low there after took its clock
            self._lying_left(watch, taken=watch.low_in_down or watch.low_in_first)
            watch.x, watch.y, watch.still_ms = x, y, t_ms
            watch.began_ms = t_ms
            watch.abrupt = watch.floor = watch.dropped = watch.waved_off = watch.wave_noted = watch.said_fine = False
            watch.acked = watch.rose = watch.blind_fall = watch.fell_there = watch.ask_first = False
            watch.floor_ms, watch.jump, watch.own_still_ms, watch.asked_ms = None, 0.0, None, None
            watch.related, watch.waved_ms, watch.floor_from_ms, watch.own_fell = [], None, None, False
            watch.low_in_ms, watch.low_in_down, watch.low_in_abrupt, watch.low_in_found = None, False, False, False
            watch.low_in_base = False
            watch.low_in_first = False
            watch.low_jump_ms = watch.low_far_ms = None
            watch.low_risen_ms = watch.low_up_seen = None
            return []
        watch.moved_ms = watch.moved_ms or t_ms
        if t_ms - watch.moved_ms < CLEAR_MS:
            return []
        notes = [("care.cleared", {**self._detail(track, watch), "reason": "moving"})]
        fresh = self.watches[track] = Watch(x, y, t_ms, watch.person)
        fresh.fell_ms = watch.fell_ms
        return notes

    def _escalate(self, track, watch, t_ms):
        """The question, then the alert, each once its wait has passed on the watch's clock.

        The rule for the first question (review of P3BH). A concern made, or put back, with no question of its own
        before (ask_first: a fall seen as sight was lost, a track found on the floor where someone was) is asked about
        first, at the time this runs, and staff are told once the waits between a question and an alert have passed
        since then (_answering): its clock, put on or put back, said both were due, and a Hub that came to it late, or
        its waits coming down after it was put back, asked and told in one pass (reviews of P3BF, P3BG). With two
        exceptions, each because holding the alert back would tell staff later than they were told before: when its own
        clock and its own waits, as they were before B-017 (own_still_ms), say staff are told by now, they are, and in
        the very pass of its question the alert says nobody was asked first, as B-004 does after a stall; and a track
        found on the floor where a fall was seen as sight was lost (related) is told of no later than that fall, and in
        the pass of its own first question it says nobody was asked first all the same, and that the fall was asked
        about (related_asked): asking about the one is not asking about the other. A concern on its own clock keeps it,
        asked about yet or not: both waits passed at once, a Hub stalled or its waits brought down by a fast drop on
        someone still a while, it asks and tells in one pass, unasked (B-004), as it always did."""
        check_ms, alert_ms = self._limits(watch)
        still_ms = t_ms - watch.still_ms
        notes = []
        asked_now = False
        if watch.stage == OK and still_ms >= check_ms:
            watch.stage = CHECK
            asked_now = True
            if watch.ask_first:
                # found down where a fall was seen as sight was lost, and that fall asked about: asked then, as one
                watch.asked_ms = min([t_ms] + [fall.asked_ms for fall in self._falls(watch)
                                               if fall.stage != OK and fall.asked_ms is not None])
            else:
                watch.asked_ms = None
            watch.ask_first = False
            notes.append(("care.check", {**self._detail(track, watch), "still_s": round(still_ms / 1000)}))
        due = watch.stage == CHECK and still_ms >= alert_ms
        if due and (watch.abrupt or watch.floor or not watch.lost):
            if self._answering(watch, t_ms, check_ms, alert_ms):
                return notes
            watch.stage = ALERT
            alert = {**self._detail(track, watch), "still_s": round(still_ms / 1000)}
            if asked_now:
                # Both times passed while nothing ran (the computer asleep, the Hub stalled), or its waits came down
                # past both: the alert is not held back, but it says nobody was asked first (review of 11/23, B-004).
                # So too for a track found down where a fall already asked about was: that question was about someone
                # who may be them or not, and the alert says only that (related_asked; review of P3BH)
                alert["unasked"] = True
                if any(fall.stage != OK for fall in self._falls(watch)):
                    alert["related_asked"] = True
            notes.append(("care.alert", alert))
        elif due and watch.lost:
            # Asked about, then out of sight, off the floor and not stopped abruptly: by the time an alert would come it
            # ends without a verdict, as a gap does. Never raised for this, nor kept: the question and the amber light
            # stayed for hours (review of 11/23, B-051). Seen again, they are a new track and asked about as anyone is.
            notes.append(("care.unknown", {**self._detail(track, watch), "still_s": round(still_ms / 1000), "reason": "unseen"}))
            self.watches.pop(track, None)
        return notes

    def _answering(self, watch, t_ms, check_ms, alert_ms):
        """Still the time to answer the first question of a concern asked first (ask_first): less than the waits between
        a question and an alert, as they are now, since it was asked. Never past what its own clock and its own waits,
        with no place (own_still_ms, _limits own), would have told staff by: held to the time to answer after its waits
        came down, a track found 10 s after a place was seen was told of later than with no place. Nor past a fall seen
        as sight was lost that it may be (related) being told of: held to its own question, a track found on the floor
        where one was, after it was asked about, was told 20 s after it (review of P3BH)."""
        if watch.asked_ms is None or t_ms - watch.asked_ms >= alert_ms - check_ms:
            return False
        if watch.own_still_ms is not None and t_ms - watch.own_still_ms >= self._limits(watch, own=True)[1]:
            return False
        return not any(self._told_now(fall, t_ms) for fall in self._falls(watch))

    def _falls(self, watch):
        """The falls seen as sight was lost that this track may be (related), still open: only someone looking ends
        one."""
        return [fall for fall in watch.related if fall in self.watches.values()] if watch.related else []

    def _told_now(self, fall, t_ms):
        """Is staff told of this fall seen as sight was lost by now, or in this pass (_escalate, which may come to it
        after the track that may be them)?"""
        if fall.stage == ALERT:
            return True
        check_ms, alert_ms = self._limits(fall)
        return (fall.stage == CHECK and t_ms - fall.still_ms >= alert_ms
                and not self._answering(fall, t_ms, check_ms, alert_ms))

    def _upright(self, track, watch, t_ms, reason="upright", wait_ms=UP_MS):
        """Sitting or standing, however still, is nobody's emergency. An abrupt stop seen in the last seconds goes with
        the new watch: a fall reads upright for a few seconds before it reads the floor, and the stop was lost with each
        new watch, so a fall seen only as one waited twice as long (review of 11/23, B-024)."""
        if watch.stage != OK:
            watch.up_ms = watch.up_ms or watch.risen_ms or t_ms   # from the moment they were first seen up there
            if t_ms - watch.up_ms < wait_ms:
                return []
        notes = [("care.cleared", {**self._detail(track, watch), "reason": reason})] if watch.stage != OK else []
        self._lying_left(watch)   # up where they lay, under a track that never showed them down there
        fresh = self.watches[track] = Watch(watch.x, watch.y, t_ms, watch.person)
        if watch.abrupt_ms is not None and t_ms - watch.abrupt_ms <= ABRUPT_CARRY_MS:
            fresh.abrupt_ms = watch.abrupt_ms
        if watch.abrupt_out_ms is not None and t_ms - watch.abrupt_out_ms <= ABRUPT_CARRY_MS:
            fresh.abrupt_out_ms = watch.abrupt_out_ms
        fresh.fell_ms = watch.fell_ms   # so is a fast drop: the radar going blind now would lose it (_fell_unseen)
        fresh.trail = watch.trail
        return notes

    def _up_nearby(self, key, watch, targets, posture, heard):
        """One body can hold two tracks, and the low one is the one that ends. Whoever is up beside a lost track is either
        that person on their feet or someone there with them, and the Hub cannot tell which, so it says only that. Not
        the track that took this concern's number: on 11/21 it was someone else's, and the person on the floor had none."""
        return any(posture(target["id"]) in OFF_THE_FLOOR and heard(target["id"]) and self.took.get(target["id"]) != key
                   and math.hypot(target.get("x_mm", 0) / 1000 - watch.x, target.get("y_mm", 0) / 1000 - watch.y) <= SAME_PLACE_M
                   for target in targets)

    @staticmethod
    def _crossed(watch, x, y, t_ms):
        """How fast the track has crossed the room, over at least SPEED_OVER_MS so the estimate's own jitter on someone
        lying still is not a jump (m/s). The trail is the last second of places."""
        watch.trail = [(t, px, py) for t, px, py in watch.trail if t_ms - 1000 <= t < t_ms]
        before = [(t, px, py) for t, px, py in watch.trail if t_ms - t >= SPEED_OVER_MS]
        then = before[-1] if before else None   # no shorter span: 200 ms of frames made a jump of jitter
        watch.trail.append((t_ms, x, y))
        return math.hypot(x - then[1], y - then[2]) * 1000 / (t_ms - then[0]) if then else 0.0

    def _keep_apart(self, track, watch, x, y, t_ms, spike=False):
        """The track of someone on the floor went somewhere else without getting up: the radar gave its number to someone
        else. The concern stays where they were down, under a key no track has, with its timers; the track gets a new
        watch, which may not end the concern as "someone there" (review of 11/23, B-005: an alert cleared as "moving")."""
        self.spare -= 1
        watch.lost = True
        self.watches[self.spare] = watch
        self.took[track] = self.spare
        if spike:
            self.spiked[track] = (self.spare, t_ms)
        watch.risen_ms = watch.jump_ms = watch.far_ms = None
        fresh = self.watches[track] = Watch(x, y, t_ms)
        fresh.trail = [(t_ms, x, y)]
        return [self._carried(self.spare, watch, track)] if watch.stage != OK else []

    def _adopt(self, track, x, y, t_ms):
        """A track appearing where one vanished is the same person, with the same concern. A concern carried over is
        told in a note, for what keeps concerns by their track (the voice and the strip): on 11/20 they were not told,
        the concern ended under the new track, and the speaker stayed in its alarm and the strip flashed red after."""
        for old, watch in self.watches.items():
            # never a fall seen as the radar went blind: nothing says this track is them (_set_apart, review of P3BG)
            if watch.lost and not watch.blind_fall and math.hypot(x - watch.x, y - watch.y) <= SAME_PLACE_M:
                del self.watches[old]
                self._found(watch)
                watch.adopted = True
                watch.confirmed = not watch.floor   # it must show them down before it may show them getting up
                watch.trail = []   # a new track's speed starts with it, not from where the old one was last seen
                watch.risen_ms = watch.jump_ms = watch.far_ms = None
                watch.rose = False
                self.watches[track] = watch
                return [self._carried(track, watch, old)] if watch.stage != OK else []
        return []

    def _still_down(self, track, watch, x, y, t_ms, crossed, low, up, gap_ms=0):
        """A concern about someone read on the floor, under a track that has not yet shown them getting up. Returns
        (notes, done); done when nothing more is to be done with this watch in this frame.

        The person on the floor and anyone beside them are two facts: nobody else's track may take the concern over or end
        it, only an acknowledgement or this person seen getting up where they were down, for RISE_MS, with no jump of the
        track on the way (review of 11/23, B-005, B-007: an alert cleared by one frame read standing before the number
        moved on, an un-asked concern taken by someone standing beside it). Crawling, and a slow drift with no height,
        move where they are; a jump away that holds for HOLD_MS leaves the concern where they went down, and a one-frame
        spike does not (B-052, B-005)."""
        spot = math.hypot(x - watch.x, y - watch.y)
        watch.jump = max(watch.jump, crossed)
        if crossed > JUMP_M_S and spot > STILL_M:
            watch.jump_ms = watch.jump_ms or t_ms   # often still read on the floor: the posture lags the jump
        elif spot <= STILL_M:
            watch.jump_ms = None
        if low and watch.jump_ms is None:
            watch.confirmed = True
            watch.risen_ms = watch.far_ms = None
            watch.rose = False
            watch.x, watch.y = x, y   # crawling: only a track read low moves where they are down
            return [], False
        if not watch.confirmed and up:
            # A track up where someone was down that has not shown them down since it took the concern, or since it was
            # lost: a new track, or the same number after a gap, may be someone else as well as them up while nobody
            # watched (review of 3e7d73b). Either way the concern stays where they were.
            return self._keep_apart(track, watch, x, y, t_ms), True
        watch.far_ms = (watch.far_ms or t_ms) if spot > SAME_PLACE_M else None
        if any(since is not None and t_ms - since >= HOLD_MS for since in (watch.jump_ms, watch.far_ms)):
            return self._keep_apart(track, watch, x, y, t_ms, spike=True), True
        if watch.jump_ms is not None or watch.far_ms is not None:
            watch.risen_ms = watch.up_ms = None
            watch.rose = False
            return [], True   # away, for now: it may come back, or hold and leave the concern behind
        if up:
            # Getting up is read without a break, near where they were down: a frame of no posture, a gap or a lost
            # track starts it again (review of 3e7d73b: one frame up, then 1.7 s of nothing, ended an alert).
            # So does a gap between this track's frames longer than RISE_GAP_MS, frames for nobody included: the time
            # between is not seen, whatever was read either side (review of 09ac4cd).
            if watch.risen_ms is None or gap_ms > RISE_GAP_MS:
                watch.risen_ms = t_ms
                watch.up_ms = None
            watch.rose = t_ms - watch.risen_ms >= RISE_MS
        else:
            watch.risen_ms = watch.up_ms = None
            watch.rose = False
        return [], False

    @staticmethod
    def _unseen(watch):
        """Not in this frame: whatever it showed of getting up is over, and the same number coming back must show them
        down again before it may show them up (review of 3e7d73b)."""
        if watch.floor:
            watch.risen_ms = watch.jump_ms = watch.far_ms = watch.up_ms = None
            watch.rose = False
            watch.confirmed = False
        if watch.low_in_ms is not None:
            # lying in a drawn area, as a floor watch then kept them: what it showed of getting up, or of their
            # number away, is over too; kept, 1.4 s sitting before a frame gone and a frame sitting outside after
            # made them up (review of P3BS)
            watch.low_risen_ms = watch.low_up_seen = watch.low_jump_ms = watch.low_far_ms = None

    def _found(self, watch):
        """A lost watch seen again: under its own number where it was lost, under another number near (_adopt), or back
        after a jump (_rejoin). Someone else who has been in view beside them, however long ago, may be the one found:
        the concern goes on, with its timers, but who it is about, and so whose it is, is no longer known. Taken for them,
        someone else's real fall went to staff as the rehearsal's: under another number (reviews of P3S, P3T), and under
        theirs, which skipped the question (review of P3U). So may anyone found in a frame with someone else in it, or
        after someone was seen while it was lost, or after the frames stopped while it was kept: told only at the frame's
        end, or by nothing, they went unasked (review of P3V)."""
        if watch.lost and (watch.person in self.crowded or self.crowd_now or watch.seen_others or watch.blind):
            watch.was.append(watch.id)
            watch.id = next(WATCH_IDS)
            watch.person = watch.id
        if watch.lost and watch.low_in_ms is not None:
            watch.low_in_found = True   # lying there, lost, and found: up, they may be someone else (_lying_left)
        watch.lost = watch.seen_others = watch.blind = False

    def _rejoin(self, track, x, y, t_ms):
        """A track that left a concern behind with a jump, back where it was: it was a spike, and the concern is its own
        again (review of 11/23: one 0.55 m spike split an alert off for good, the person getting up there never ended it)."""
        key, since = self.spiked.get(track, (None, None))
        kept, now = self.watches.get(key), self.watches.get(track)
        if (kept is None or now is None or now.stage != OK or now.floor or t_ms - since > REJOIN_MS
                or math.hypot(x - kept.x, y - kept.y) > STILL_M):
            return []
        del self.watches[key], self.spiked[track]
        self.took.pop(track, None)
        self._found(kept)
        kept.trail = now.trail
        kept.risen_ms = kept.up_ms = None   # back, it shows getting up again from the start
        kept.rose = False
        self.watches[track] = kept
        return [self._carried(track, kept, key)] if kept.stage != OK else []

    def _lying_there(self, watch, low, up, dropped, t_ms, inside_ms, stopped=False):
        """In a drawn bed or sofa area, by the frame's point, and not yet read on the floor outside it: is this someone
        lying there, whose watch is kept as it is (frame)? Read low there, they are, from then on, and nothing of the
        floor's is said while they stay. Kept so as long as a floor reading there was kept to the floor rules before
        B-017: for good with a drop, an abrupt stop or a question open (low_in_down), otherwise SOFA_GRACE_MS into the
        area. Read on the floor outside it then, the floor rules go on from the watch's own clock, with that evidence,
        as they did before (review of P3BH); later, the watch is made afresh as it was before. Sat or stood up there,
        lying there is over, and so is the clock kept for it, unless the track had lost them and may be someone else
        (_lying_left). inside_ms: how long the track has been in the area. stopped: an abrupt stop in this frame, which
        the frame tests only after this: first read low there in the frame they stopped short in, the stop was lost, and
        out on the floor after they were asked about and told of on a slow fall's waits from 9.9 s, not a fall's from
        0 s as before B-017 (review of P3BM)."""
        if up and self._still_lying(watch, up, t_ms):
            return True   # a frame or two up, as a floor watch then kept them (RISE_MS)
        if not up:
            self._still_lying(watch, up, t_ms)
        if up:
            self._lying_left(watch)
            watch.low_in_ms, watch.low_in_down, watch.low_in_abrupt, watch.low_in_found = None, False, False, False
            watch.low_in_base = False
            watch.low_in_first = False
            watch.low_jump_ms = watch.low_far_ms = None
            watch.low_risen_ms = watch.low_up_seen = None
            return False
        if low:
            watch.low_in_found = False   # it shows them lying there again
        if low and watch.low_in_ms is None:
            watch.low_in_ms = t_ms
            watch.low_in_base = watch.low_in_first = inside_ms < AREA_ENTER_MS
            # a stop just before counts as it did with the floor read then (ABRUPT_CARRY_MS, B-024)
            watch.low_in_abrupt = watch.abrupt_ms is not None and t_ms - watch.abrupt_ms <= ABRUPT_CARRY_MS
        if watch.low_in_ms is None:
            return False
        # an abrupt stop is kept with the lying, not on the watch: as it is, the watch is someone down, kept over a gap
        # and told of without frames (tick), lying in the area
        # what was seen of a fall before this frame: the AREA_ENTER_MS line is judged on it, as before B-017 the frame
        # that came to it looked at the watch's drop before this frame's was counted (review of P3BM: a drop first said
        # at 300 ms was taken for one a floor watch had kept). This frame's still counts for the clock it lends
        down_before = watch.low_in_down or watch.low_in_abrupt or watch.abrupt or watch.dropped or watch.stage != OK
        watch.low_in_abrupt = watch.low_in_abrupt or watch.abrupt or stopped
        watch.abrupt = False
        watch.dropped = watch.dropped or dropped
        watch.low_in_down = watch.low_in_down or watch.dropped or watch.low_in_abrupt or watch.stage != OK
        if watch.low_in_base and inside_ms >= AREA_ENTER_MS and not down_before:
            watch.low_in_base = False   # before B-017 the area's from here: made afresh, no floor watch kept
        if watch.low_in_down or inside_ms < SOFA_GRACE_MS:
            return True
        # lying there that long with no fall seen: made afresh, as before
        watch.low_in_ms, watch.low_in_abrupt, watch.low_in_base, watch.low_in_first = None, False, False, False
        watch.low_jump_ms = watch.low_far_ms = None
        watch.low_risen_ms = watch.low_up_seen = None
        return False

    @staticmethod
    def _still_lying(watch, up, t_ms):
        """Lying in a drawn area as a floor watch kept them before B-017 (low_in_first: read low within AREA_ENTER_MS,
        kept SOFA_GRACE_MS or, with a fall seen, for good), or with a fall seen there (low_in_down), read up in this
        frame: are they
        still lying there? That floor watch ended only when read up, without a break of more than RISE_GAP_MS, for
        RISE_MS (_still_down): one frame read sitting as they slid off the sofa made the watch afresh, its clock and
        its stop lost. Not up, the time read up starts again. Not for a track that took them over and has not shown
        them low since (low_in_found): up there it may be someone else, and the place is left for whoever is found on
        the floor beside it, as that floor watch was kept apart from it (_keep_apart, _lying_left)."""
        if not (watch.low_in_ms is not None and (watch.low_in_first or watch.low_in_down)):
            return False
        if not up:
            # found again too: a frame not up ends getting up, as it ended a floor watch's (review of P3BS)
            watch.low_risen_ms = watch.low_up_seen = None
            return False
        if watch.low_in_found:
            return False
        if watch.low_risen_ms is None or (watch.low_up_seen is not None and t_ms - watch.low_up_seen > RISE_GAP_MS):
            watch.low_risen_ms = t_ms
        watch.low_up_seen = t_ms
        return t_ms - watch.low_risen_ms < RISE_MS

    def _stopped_short(self, track, speed, motion, t_ms):
        """Did this track stop abruptly in this frame: still now, after a peak of speed within HARD_STOP_MS (or a hand
        put down fast on the floor)?"""
        if speed > STOPPED_M_S or track not in self.recent or t_ms - self.recent[track][0] > HARD_STOP_MS:
            return False
        peak = self.recent[track][1]
        hand = motion and motion["track"] == track and abs(motion["mean_m_s"]) >= HAND_ON_FLOOR_M_S and peak >= QUICK_M_S
        return bool(hand) or peak >= 2 * HARD_STOP_M_S

    @staticmethod
    def _lying_since(watch):
        """The clock of someone lying in a drawn area (low_in_ms): the watch's own, as before B-017 it went on."""
        return min(watch.still_ms, watch.low_in_ms)

    def _lying_left(self, watch, taken=False):
        """Someone lying in a drawn bed or sofa area, whose watch is made afresh now by a track that may be someone
        else: one that took it over, or their number, after the track had lost them (low_in_found), and now reads up
        there or moves off; or their number come back far from them (taken). Where they lay is a place, with their clock
        and what was seen of a fall (_found_down_there): someone else standing there took the clock, and the one found
        on the floor beside the area after was asked about and told of from then (review of P3BJ). Nothing is said of
        it."""
        if watch.low_in_ms is not None and (taken or watch.low_in_found):
            self.blind_spots.append((watch.x, watch.y, self.last_frame_ms, watch.dropped or watch.low_in_abrupt,
                                     self._lying_since(watch), watch.low_in_base))

    def frame(self, targets, motion, resting, t_ms, leaving=lambda x, y: False, posture=lambda track: None,
              dropped=lambda track: False, heard=lambda track: True, lying_area=lambda x, y: None, raw=0,
              dropped_at=lambda track: None):
        """targets are this frame's tracks. resting(track id) says if a track is somewhere people rest,
        leaving(x, y) says if a place is next to a way out of the room, posture(track id) gives a track's posture if it
        is known, dropped(track id) says if it was seen going down, heard(track id) if its height can be believed,
        lying_area(x, y) the kind of drawn bed or sofa area that point is in ("bed", "sofa"), with no margin, or None,
        and dropped_at(track id) when its points last fell fast, or None (then the first frame dropped said so)."""
        notes = []
        seen = {target["id"] for target in targets}
        # raw: how many tracks the radar itself gave inside the walls, before anything decided who is a person. More
        # than one is someone else in the room, whatever the people filter made of them (review of P3X)
        self.crowd_now = len(seen) > 1 or raw > 1
        for track in set(self.in_area) - seen:
            del self.in_area[track]   # unseen is a break: back in view it is inside anew
        self.last_frame_ms = t_ms
        self.just_lost = {track: watch for track, watch in self.just_lost.items()
                          if track not in seen and t_ms - watch.seen_ms <= LOST_IN_VIEW_MS}
        if self.blind_spots:   # nothing read there takes a place away, only time (_found_down_there)
            self.blind_spots = [spot for spot in self.blind_spots if t_ms - spot[2] <= BLIND_FOUND_MS]
        for target in targets:
            # The radar reuses its few track numbers: a lost watch's number coming back far from where it was lost is
            # someone else, and found again it was ended by their moving or standing (fourth review, 11/21: a floor
            # alarm cleared as "moving" by a second person's track 2.5 m away). The watch keeps its concern, and its
            # timers, under a key no track has; the new track gets a watch of its own.
            watch = self.watches.get(target["id"])
            if watch is None or not watch.lost or math.hypot(target.get("x_mm", 0) / 1000 - watch.x,
                                                             target.get("y_mm", 0) / 1000 - watch.y) <= SAME_PLACE_M:
                continue
            del self.watches[target["id"]]
            self._lying_left(watch, taken=True)   # lying in a drawn area: where they lay stays a place (P3BJ)
            if watch.stage != OK or self._down(watch):
                self.spare -= 1
                self.watches[self.spare] = watch
                self.took[target["id"]] = self.spare
                if watch.stage != OK:
                    notes.append(self._carried(self.spare, watch, target["id"]))
        for track in seen & self.watches.keys():
            self._found(self.watches[track])
        for target in targets:
            track = target["id"]
            x, y = target.get("x_mm", 0) / 1000, target.get("y_mm", 0) / 1000
            speed = math.hypot(target.get("vx_mm_s", 0), target.get("vy_mm_s", 0)) / 1000
            area = lying_area(x, y)
            if dropped(track):
                # when and where the posture rules said its points fell fast, kept as long as they say so: in a drawn bed
                # or sofa area that is lying down there, however short a while the track has been in it (review of P3BG:
                # 100 ms into a sofa area, then new numbers, was taken for a fall seen as the radar went blind). A new
                # drop within the posture rules' 60 s is a new one, as dropped_at says
                at = dropped_at(track)
                kept = self.drops.get(track)
                if kept is None or (at is not None and at != kept[0]):
                    self.drops[track] = (t_ms if at is None else at, not area)
            else:
                self.drops.pop(track, None)
            if speed >= HARD_STOP_M_S:  # keep the peak: a tracker's speed fades on the way down
                since, peak = self.recent.get(track, (0, 0))
                self.recent[track] = (t_ms, max(speed, peak if t_ms - since <= HARD_STOP_MS else 0))
            if track not in self.watches:
                notes += self._adopt(track, x, y, t_ms)
            watch = self.watches.setdefault(track, Watch(x, y, t_ms))
            gap_ms = t_ms - watch.seen_ms   # since this track's last frame
            watch.seen_ms = t_ms
            crossed = self._crossed(watch, x, y, t_ms)
            notes += self._rejoin(track, x, y, t_ms)
            watch = self.watches[track]
            if self._kept(watch):
                # a concern from before the radar's numbers started again, taken over by this track: nothing says this is
                # them, so nothing it does ends it; it is asked about and told of on time (renumbered)
                notes += self._escalate(track, watch, t_ms)
                continue
            if area:
                inside_since = self.in_area.setdefault(track, t_ms)
            else:
                self.in_area.pop(track, None)
                if posture(track) == FLOOR:
                    watch.low_out_ms = t_ms
            # down SOFA_GRACE_MS, and read low outside an area at the end of it: what was read outside it, not time
            # spent in it alone (review of P3L). Counted from when the low spell began, in the area too, as before
            # B-017: from the first reading outside, someone low across the line twice was made afresh in the area and
            # asked about and told of 11 s later than before (review of P3BJ)
            floor_from = watch.floor_ms if watch.floor_from_ms is None else watch.floor_from_ms
            kept_down = watch.floor and (watch.stage != OK or watch.dropped or watch.abrupt or (
                watch.low_out_ms is not None and watch.low_out_ms - floor_from >= SOFA_GRACE_MS))
            # Kept to the floor rules, but first read low lying in the area (_lying_there), back in it: kept, and its
            # clock, but nothing is said while the point is in it, as when they first lay there. Back outside, it goes
            # on from that clock. Someone on the floor outside first keeps the floor rules in it, as ever (B-006)
            quiet_here = (area and kept_down and t_ms - inside_since >= AREA_ENTER_MS
                          and watch.floor_from_ms is not None and watch.floor_from_ms < watch.floor_ms)
            if area and not watch.floor and self._lying_there(watch, posture(track) == FLOOR,
                                                              posture(track) in OFF_THE_FLOOR and heard(track),
                                                              dropped(track), t_ms, t_ms - inside_since,
                                                              self._stopped_short(track, speed, motion, t_ms)):
                # Read low in the area, and not on the floor outside it: lying there, which the bed and sofa rules see
                # to, and nothing of the floor's is said, however long. The watch is kept, its clock and what it saw of
                # a fall with it: made afresh at every frame from AREA_ENTER_MS on, someone low across the line, there
                # at 0 s with a drop and outside at 2 s, was asked about and told of 2 s later than before B-017, from
                # when they crossed (review of P3BH). A question open as they lay down there is the area's now.
                if t_ms - inside_since >= AREA_ENTER_MS and watch.stage != OK:
                    notes.append(("care.cleared", {**self._detail(track, watch), "reason": "in_bed" if area == "bed" else "on_sofa"}))
                    watch.stage, watch.asked_ms, watch.up_ms, watch.moved_ms = OK, None, None, None
                if posture(track) == FLOOR:
                    watch.x, watch.y = x, y   # where they are lying, should they be read on the floor beside it
                    if watch.waved_off and not watch.acked:
                        # low there, a wave while up no longer says they are fine, as a floor reading there said
                        # before B-017 (B-021); kept, out with no height read they were never asked about
                        watch.waved_off = False
                continue
            if area and t_ms - inside_since >= AREA_ENTER_MS and not kept_down:
                if watch.floor and t_ms - inside_since < SOFA_GRACE_MS:
                    # Read low outside the line moments ago, and in the area since for less than SOFA_GRACE_MS: what was
                    # seen outside is kept, and nothing is said meanwhile. In and out across the line, each spell in the
                    # area started the floor's timer again, and someone low on the line was never asked about (review
                    # of P3L). In the area that long without a break, they are lying there.
                    continue
                # On a drawn bed or sofa only their own rules apply (rest.py: reminders, a sudden drop by day, long
                # stillness), however low the radar reads it: lying on a sofa read 0.59 m, under the floor line, and was
                # asked about as a fall. The user's choices, told that a fall inside the area then gets only those:
                # "沙发区一律不按地上算" (11/21), and for beds too on 11/24, "如果我在沙发和床上倒下，说明我是躺下了".
                # Only for someone first read low there: someone already on the floor outside it, asked about or told
                # of, seen going down there, or down there 5 s, keeps the floor rules when their track drifts in, as it
                # does at an area's edge; the alert was cleared as "on_sofa" (review of 11/23, B-006).
                if watch.stage != OK:
                    notes.append(("care.cleared", {**self._detail(track, watch), "reason": "in_bed" if area == "bed" else "on_sofa"}))
                fresh = self.watches[track] = Watch(x, y, t_ms, watch.person)
                fresh.trail = [(t_ms, x, y)]
                continue
            drop = self.drops.get(track)
            # lying down fast on a bed is not a fall, nor is a drop long enough ago with no floor reading (_fell_unseen)
            watch.fell_ms = drop[0] if drop is not None and drop[1] else None
            low = posture(track) == FLOOR
            up = posture(track) in OFF_THE_FLOOR and heard(track)
            free = True   # not a concern about someone down that has yet to see them get up
            # Seen up for RISE_MS, it is still checked in every frame until the concern ends: a frame with no height, or
            # a jump, before then starts getting up again (review of 3db1049: up 1.5 s, then nothing, then one
            # frame up ended the alert on the old time). Only up and at a person's pace may they walk off and end it,
            # and only frame after frame: three frames up 1.7 s apart ended an alert (review of 09ac4cd).
            # Acknowledged: someone has looked.
            if watch.floor and not watch.acked and not (watch.rose and up and crossed <= JUMP_M_S and gap_ms <= RISE_GAP_MS):
                more, done = self._still_down(track, watch, x, y, t_ms, crossed, low, up, gap_ms)
                notes += more
                if done:
                    continue
                free = watch.rose
            # Someone lying in a drawn area with a fall seen there (low_in_down), read low outside it now: a floor
            # track crossing the line, judged as one is (_still_down, JUMP_M_S), not by a resting one's wander. Before
            # B-017 that was a floor watch, and its first frame outside, 0.46 m on at 1.17 m/s, took the new place with
            # its clock and its stop; made afresh as moving, it was asked about 30 s later (review of P3BN)
            lying = watch.low_in_ms is not None and (watch.low_in_down or watch.low_in_first) and not area
            if lying:
                # their number away faster than a floor track crosses: held HOLD_MS it is someone else's, and where they
                # lay stays a place (_moved); back near them before then it was a spike, and the clock goes on, as a
                # floor watch before B-017 waited out a jump (_still_down). Made afresh at the first frame of it, two
                # frames away and back were asked about and told of 30 s later (review of P3BO)
                spot = math.hypot(x - watch.x, y - watch.y)
                if crossed > JUMP_M_S and spot > STILL_M:
                    watch.low_jump_ms = watch.low_jump_ms or t_ms
                elif spot <= STILL_M:
                    watch.low_jump_ms = None   # back near them
                # and, not read low, more than SAME_PLACE_M off them: their number gone off with someone who gives no
                # height, at a walk. Held HOLD_MS, a floor watch then was kept apart where they went down, and the one
                # found low there after took its clock; kept with the number, nothing was left there (review of P3BP)
                if low and watch.low_jump_ms is None:
                    watch.low_far_ms = None
                else:
                    watch.low_far_ms = (watch.low_far_ms or t_ms) if spot > SAME_PLACE_M else None
                away = [since for since in (watch.low_jump_ms, watch.low_far_ms) if since is not None]
                if away:
                    # away, for now: what was read of getting up before it is over, as a floor watch then let go of
                    # it (_still_down); kept, 1.4 s up before a jump and one frame sitting back made them up (P3BQ)
                    watch.low_risen_ms = watch.low_up_seen = None
                    if all(t_ms - since < HOLD_MS for since in away):
                        continue
                    notes += self._moved(track, watch, x, y, t_ms)
                    continue
            # a jump or a walk off is waited out above; what comes here is slow or back near them, and a fast reading
            # against the far point as the number came back took them for moving or up at once (review of P3BP)
            lying_out = lying
            if lying_out and self._still_lying(watch, up, t_ms):
                # Read up a moment outside as they slid out, as a floor watch then kept them (RISE_MS). That floor
                # watch went on asking and telling meanwhile; this waits, and says nothing until they are read low
                # again, or found again so. Made a floor watch here (review of P3BT), someone up from a sofa and
                # walking off, out of the area within RISE_MS, was asked about and told of at once on the time they
                # lay there, and with their track gone a moment after, the alert never ended (11/21 00:29:31)
                continue
            if lying_out and not up:
                if low:
                    watch.x, watch.y = x, y   # only a track read low moves where they are down (_still_down)
            elif free and math.hypot(x - watch.x, y - watch.y) > STILL_M:
                if watch.stage == OK or not low:
                    notes += self._moved(track, watch, x, y, t_ms)
                    continue
                watch.x, watch.y = x, y
            watch.moved_ms = None
            if self._stopped_short(track, speed, motion, t_ms):
                watch.abrupt, watch.abrupt_ms = True, t_ms
                if not area:
                    watch.abrupt_out_ms = t_ms   # what a gap now takes for a fall (_fell_unseen), as with drops
            if up and free:
                notes += self._upright(track, watch, t_ms)
                continue
            watch.up_ms = None
            # lying in an area as a floor watch then kept them, out of it and not read up: on the floor (below)
            out_lying = lying_out and not up
            if watch.waved_off and not watch.acked and not watch.floor and posture(track) == FLOOR:
                watch.waved_off = False   # a wave said they were fine while up; on the floor now, it no longer does (B-021)
            # somewhere people rest keeps the clock at nought for someone not on the floor; out of an area they lay
            # in, still held by it (ZoneEngine.holding, 0.15 m past the line), a floor watch before B-017 went on
            # with its clock, and with no height read they were never asked about (looking over P3BR's path)
            if (resting(track) and posture(track) != FLOOR and not watch.floor and not out_lying) or watch.waved_off:
                if watch.stage == OK:
                    watch.still_ms = watch.began_ms = t_ms
                continue
            # On the floor only with the track outside every drawn bed or sofa area, by this frame's point and no
            # margin. Read low in one, they are lying there, however short a while the track has been in it: read so in
            # the AREA_ENTER_MS before it was the area's, a new track with a drop from the posture rules' minute was a
            # floor concern, kept to the floor rules when that time was up (kept_down), and asked about and told of in a
            # sofa area (review of P3BH; 11/21 23:57). Someone read on the floor outside, who then drifts in, keeps them
            # as ever (B-006). This is rarer than before, in the drawn areas only, as the user chose: "沙发区一律不按地上算"
            # (11/21), and for beds on 11/24. Their clock goes on: read on the floor once outside, they are asked about
            # and told of from when they stopped, the time in the area counted, with the drop or stop seen there, as
            # before B-017 (_lying_there).
            # Someone lying in an area as a floor watch then kept them, or with a fall seen there, is out on the floor
            # outside it whatever the posture says, but up (read up a moment is waited out above, RISE_MS): before
            # B-017 that floor watch went on with its clock with no height read outside, and a stretch of that, nothing
            # read low, was never asked about at all (review of P3BQ's path)
            first_floor = (posture(track) == FLOOR or out_lying) and not watch.floor and not area
            if first_floor:
                watch.floor, watch.floor_ms = True, t_ms
                watch.floor_from_ms = t_ms if watch.low_in_ms is None else watch.low_in_ms
                if watch.low_in_found and not low:
                    # lying there, lost and seen again (low_in_found), out with no height: the track has not shown
                    # them down since, as a floor watch then, lost, had to again (_unseen, _still_down). Taken as
                    # shown, someone standing there next got it up and ended it (review of P3BR)
                    watch.confirmed = False
                if watch.low_in_abrupt or (watch.abrupt_ms is not None and t_ms - watch.abrupt_ms <= ABRUPT_CARRY_MS):
                    watch.abrupt = True
                watch.low_in_ms, watch.low_in_down, watch.low_in_abrupt, watch.low_in_found = None, False, False, False
                watch.low_in_base = False
                watch.low_in_first = False
                watch.low_jump_ms = watch.low_far_ms = None
                watch.low_risen_ms = watch.low_up_seen = None
            watch.dropped = watch.dropped or dropped(track)
            if first_floor:
                # this frame's drop in: its waits are final (review of P3BF)
                self._found_down_there(watch, x, y, t_ms)
            if not quiet_here:
                notes += self._escalate(track, watch, t_ms)
        for track in [t for t in self.took if t not in seen or self.took[t] not in self.watches]:
            del self.took[track]
        for track in [t for t, (key, _) in self.spiked.items() if t not in seen or key not in self.watches]:
            del self.spiked[track]
        for track in [t for t, watch in self.watches.items() if t not in seen]:
            watch = self.watches[track]
            self.recent.pop(track, None)
            self._unseen(watch)
            if watch.waved_off:  # quiet until they move, and the tracker dropping someone still is not moving
                watch.lost = True
                if t_ms - watch.seen_ms > RETURN_MS:
                    del self.watches[track]
                continue
            if watch.low_in_ms is not None and watch.stage == OK:
                # lying in a drawn bed or sofa area as the track went: kept, with its clock, as a floor reading there
                # was before B-017, for should they be found on the floor outside it (its number back, _adopt); nothing
                # is said of it meanwhile (_lying_there)
                watch.lost = True
                continue
            passing = watch.stage == OK and not self._down(watch) and t_ms - watch.still_ms < self._limits(watch)[0] / 4
            # by a way out: walked out. Never someone read on the floor, nor someone stopped abruptly once asked about:
            # an alert about a stop by the door ended as 'left' with the track lost, when nothing said they had gone
            # (review P2Q)
            went_out = leaving(watch.x, watch.y) and not watch.floor and (watch.stage == OK or not watch.abrupt)
            if not watch.lost and (went_out or passing):
                # Walked out, or a passing track that was never of concern. Never someone read on the floor or stopped
                # abruptly: lost 5 s after going down, they were dropped as passing and never asked about (B-002).
                del self.watches[track]
                if watch.stage != OK:
                    notes.append(("care.cleared", {**self._detail(track, watch), "reason": "left"}))
                elif not went_out:
                    watch.lost = True
                    self.just_lost[track] = watch   # in view still, should the radar go blind now (_in_view)
                continue
            watch.lost = True
            if (watch.stage == CHECK and not self._down(watch) and not watch.renumbered
                    and self._up_nearby(track, watch, targets, posture, heard)):
                # Never for someone down: a track up beside a lost floor concern took it away, asked about or not, and
                # held its alert back while it stood there (review of 11/23, B-007). Someone beside them is not them.
                notes += self._upright(track, watch, t_ms, "someone_there", SOMEONE_THERE_MS)
                continue
            watch.up_ms = None
            notes += self._escalate(track, watch, t_ms)
        if self.crowd_now:   # who has been in view beside anyone else (_found), in CROWD_FRAMES frames or more
            for person in {self.watches[track].person for track in seen if track in self.watches}:
                self.crowd_seen[person] = self.crowd_seen.get(person, 0) + 1
                if self.crowd_seen[person] >= CROWD_FRAMES:
                    # one frame's reflection, the people filter's or the radar's, left a person nobody known when they
                    # were next found again, a rehearsal sent as real (review of P3Y)
                    self.crowded.add(person)
            self.crowd_frames += 1
        if seen or raw:   # someone was in view while these were lost (_found), even if only to the radar
            for watch in self.watches.values():
                if watch.lost:
                    watch.seen_others = True
        if len(self.crowded) + len(self.crowd_seen) + len(self.renamed) > 64 + 6 * len(self.watches):
            # only someone still watched can be found again, or was about someone before new numbers
            alive = {watch.person for watch in self.watches.values()}
            self.crowded &= alive
            self.crowd_seen = {person: n for person, n in self.crowd_seen.items() if person in alive}
            self.renamed = {person: was for person, was in self.renamed.items() if person in alive}
        return notes

    def snapshot(self, t_ms):
        worst = None
        for track, watch in self.watches.items():
            if watch.stage == OK:
                continue
            entry = {"track": track, "stage": watch.stage, "abrupt": watch.abrupt, "floor": watch.floor, "lost": watch.lost,
                     "still_s": round((t_ms - watch.still_ms) / 1000), "x": round(watch.x, 2), "y": round(watch.y, 2),
                     "said_fine": watch.said_fine, "since_ms": watch.still_ms}   # which concern it is, for the page
            if watch.blind_fall:
                entry["blind_fall"] = True
            if worst is None or watch.stage == ALERT:
                worst = entry
        if self.called_ms is not None and (worst is None or worst["stage"] != ALERT):
            worst = {"track": None, "stage": ALERT, "abrupt": False, "floor": False, "lost": False, "voice": "help",
                     "still_s": round((t_ms - self.called_ms) / 1000), "x": None, "y": None, "since_ms": self.called_ms}
        return worst
