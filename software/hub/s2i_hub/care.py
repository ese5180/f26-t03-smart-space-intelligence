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
also vanish from people sitting at a desk.

Every concern is asked about first, and staff are told only if nobody answers: getting up, moving on or someone saying
they are fine (acknowledge) ends it. In a bed, chair or sofa area, keeping still is rest.py's to ask about (11/10), but
being on the floor is this one's there as anywhere else: the user's rules put the floor first. Being on the floor
gets the short waits if the points were seen going down fast. Going down slowly is a concern too, as it may be a slow
fall, the kind older people have, but it may also be someone sitting on the floor or looking under the bed, so the Hub
waits twice as long to ask and to tell. Moving about down there says nothing, and a height nobody has heard about lately
neither.

The waits come from those recordings: asking at 15 minutes and telling staff at 30 gave 0.17 false alerts an hour with
no bed or chair marked, against 4.4 at 2 and 5 minutes. A bed or chair area removes most of what remains."""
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


class Watch:
    def __init__(self, x, y, t_ms):
        self.x, self.y = x, y
        self.still_ms = self.seen_ms = t_ms
        self.stage = OK
        self.abrupt = False
        self.floor = False
        self.dropped = False
        self.adopted = False     # taken over by a new track, which says nothing about how this person is
        self.up_ms = None
        self.moved_ms = None
        self.waved_off = False
        self.wave_noted = False
        self.said_fine = False   # said out loud they were fine while this could not end it
        self.lost = False


class CareWatch:
    """check_s and alert_s are measured from the moment a track stopped; abrupt_* apply after an abrupt stop."""

    def __init__(self, check_s=900, alert_s=1800, abrupt_check_s=20, abrupt_alert_s=60):
        self.check_ms, self.alert_ms = check_s * 1000, alert_s * 1000
        self.abrupt_check_ms, self.abrupt_alert_ms = abrupt_check_s * 1000, abrupt_alert_s * 1000
        self.watches = {}
        self.recent = {}         # track id -> (t_ms, speed) of the last fast moment
        self.spare = -1000       # keys no track has, for a lost watch whose number the radar gave to someone else
        self.called_ms = None    # someone asked for help out loud with nobody of concern on the radar; staff were told

    def configure(self, check_s, alert_s, abrupt_check_s, abrupt_alert_s):
        self.check_ms, self.alert_ms = check_s * 1000, alert_s * 1000
        self.abrupt_check_ms, self.abrupt_alert_ms = abrupt_check_s * 1000, abrupt_alert_s * 1000

    def no_data(self):
        """Frames stopped: what the person is doing is unknown, so a question ends without a verdict. A concern staff
        have been told of stays, kept as lost, until someone acknowledges it or the person is seen up: a Wi-Fi blip
        ended the siren and the red light with someone still on the floor (sixth review). So does a question about
        someone on the floor, with its timer: ended by a 3 s gap, staff were never told (fourth review, 11/21)."""
        notes = []
        for track, watch in list(self.watches.items()):
            if watch.stage == ALERT or (watch.stage == CHECK and watch.floor):
                watch.lost = True
                continue
            if watch.stage != OK:
                notes.append(("care.unknown", self._detail(track, watch)))
            del self.watches[track]
        self.recent.clear()
        return notes

    def acknowledge(self, reason="acknowledged"):
        """Someone has looked, or the person waved. Stay quiet about these tracks until they move."""
        notes = []
        if self.called_ms is not None:
            notes.append(("care.cleared", {**self._voice_detail(), "reason": reason}))
            self.called_ms = None
        for track, watch in list(self.watches.items()):
            if watch.stage != OK:
                notes.append(("care.cleared", {**self._detail(track, watch), "reason": reason}))
                watch.stage = OK
            watch.waved_off = True
            if watch.lost:
                del self.watches[track]
        return notes

    def waved(self, track):
        """A wave from someone upright says they are fine. From the floor, or once staff have been told, it may be a call
        for help, so it is passed on and nothing is cancelled. It only ever speaks for the track that waved."""
        watch = self.watches.get(track)
        if watch is None:
            return []
        if watch.floor or watch.stage == ALERT:
            if watch.stage == OK or watch.wave_noted:
                return []
            watch.wave_noted = True
            return [("care.waved", self._detail(track, watch))]
        notes = [("care.cleared", {**self._detail(track, watch), "reason": "waved"})] if watch.stage != OK else []
        watch.stage = OK
        watch.waved_off = True
        if watch.lost:
            del self.watches[track]
        return notes

    def said(self, answer, t_ms):
        """A spoken answer heard by the speaker node: "fine" or "help". The node cannot tell who in the room spoke.

        "fine" ends a question about someone off the floor, as a wave does. From someone on the floor, or once staff have
        been told, it is passed on and nothing is cancelled: a voice never relaxes the floor rules, so the alert comes
        when it would have, saying they said they were fine. "help" tells staff at once about everyone being asked
        after, and with nobody of concern on the radar it raises an alert of its own, since the radar may simply not
        see them."""
        notes = []
        if answer == "fine":
            for track, watch in list(self.watches.items()):
                if watch.stage == OK:
                    continue
                if watch.floor or watch.stage == ALERT:
                    if not watch.said_fine:
                        watch.said_fine = True
                        notes.append(("care.said_fine", {**self._detail(track, watch), "stage": watch.stage}))
                    continue
                notes.append(("care.cleared", {**self._detail(track, watch), "reason": "said_fine"}))
                watch.stage = OK
                watch.waved_off = True
                if watch.lost:
                    del self.watches[track]
            return notes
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
        detail = {"track": track, "abrupt": watch.abrupt, "floor": watch.floor, "lost": watch.lost, "x": round(watch.x, 2), "y": round(watch.y, 2)}
        if watch.said_fine:
            detail["said_fine"] = True
        return detail

    def _limits(self, watch):
        if watch.abrupt or (watch.floor and watch.dropped):
            return self.abrupt_check_ms, self.abrupt_alert_ms
        if watch.floor:
            return self.abrupt_check_ms * SLOW_FALL, self.abrupt_alert_ms * SLOW_FALL
        return self.check_ms, self.alert_ms

    def _moved(self, track, watch, x, y, t_ms):
        """Returns notes once the track has really moved on; a single jump of the estimate does not count."""
        if watch.stage == OK:
            watch.x, watch.y, watch.still_ms = x, y, t_ms
            watch.abrupt = watch.floor = watch.dropped = watch.waved_off = watch.wave_noted = watch.said_fine = False
            return []
        watch.moved_ms = watch.moved_ms or t_ms
        if t_ms - watch.moved_ms < CLEAR_MS:
            return []
        notes = [("care.cleared", {**self._detail(track, watch), "reason": "moving"})]
        self.watches[track] = Watch(x, y, t_ms)
        return notes

    def _escalate(self, track, watch, t_ms):
        check_ms, alert_ms = self._limits(watch)
        still_ms = t_ms - watch.still_ms
        notes = []
        if watch.stage == OK and still_ms >= check_ms:
            watch.stage = CHECK
            notes.append(("care.check", {**self._detail(track, watch), "still_s": round(still_ms / 1000)}))
        if watch.stage == CHECK and still_ms >= alert_ms and (watch.abrupt or watch.floor or not watch.lost):
            watch.stage = ALERT
            notes.append(("care.alert", {**self._detail(track, watch), "still_s": round(still_ms / 1000)}))
        return notes

    def _upright(self, track, watch, t_ms, reason="upright"):
        """Sitting or standing, however still, is nobody's emergency."""
        if watch.stage != OK:
            watch.up_ms = watch.up_ms or t_ms
            if t_ms - watch.up_ms < UP_MS:
                return []
        notes = [("care.cleared", {**self._detail(track, watch), "reason": reason})] if watch.stage != OK else []
        self.watches[track] = Watch(watch.x, watch.y, t_ms)
        return notes

    @staticmethod
    def _up_nearby(watch, targets, posture, heard):
        """One body can hold two tracks, and the low one is the one that ends. Whoever is up beside a lost track is either
        that person on their feet or someone there with them, and the Hub cannot tell which, so it says only that."""
        return any(posture(target["id"]) in OFF_THE_FLOOR and heard(target["id"])
                   and math.hypot(target.get("x_mm", 0) / 1000 - watch.x, target.get("y_mm", 0) / 1000 - watch.y) <= SAME_PLACE_M
                   for target in targets)

    def _adopt(self, track, x, y):
        """A track appearing where one vanished is the same person, with the same concern. A concern carried over is
        told in a note, for what keeps concerns by their track (the voice and the strip): on 11/20 they were not told,
        the concern ended under the new track, and the speaker stayed in its alarm and the strip flashed red after."""
        for old, watch in self.watches.items():
            if watch.lost and math.hypot(x - watch.x, y - watch.y) <= SAME_PLACE_M:
                del self.watches[old]
                watch.lost = False
                watch.adopted = True
                self.watches[track] = watch
                return [("care.adopted", {**self._detail(track, watch), "was": old})] if watch.stage != OK else []
        return []

    def frame(self, targets, motion, resting, t_ms, leaving=lambda x, y: False, posture=lambda track: None,
              dropped=lambda track: False, heard=lambda track: True, on_sofa=lambda track: False):
        """targets are this frame's tracks. resting(track id) says if a track is somewhere people rest,
        leaving(x, y) says if a place is next to a way out of the room, posture(track id) gives a track's posture if it
        is known, dropped(track id) says if it was seen going down, heard(track id) if its height can be believed, and
        on_sofa(track id) if it is in a drawn sofa area."""
        notes = []
        seen = {target["id"] for target in targets}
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
            if watch.stage != OK or watch.floor:
                self.spare -= 1
                self.watches[self.spare] = watch
                if watch.stage != OK:
                    notes.append(("care.adopted", {**self._detail(self.spare, watch), "was": target["id"]}))
        for track in seen & self.watches.keys():
            self.watches[track].lost = False
        for target in targets:
            track = target["id"]
            x, y = target.get("x_mm", 0) / 1000, target.get("y_mm", 0) / 1000
            speed = math.hypot(target.get("vx_mm_s", 0), target.get("vy_mm_s", 0)) / 1000
            if speed >= HARD_STOP_M_S:  # keep the peak: a tracker's speed fades on the way down
                since, peak = self.recent.get(track, (0, 0))
                self.recent[track] = (t_ms, max(speed, peak if t_ms - since <= HARD_STOP_MS else 0))
            if track not in self.watches:
                notes += self._adopt(track, x, y)
            watch = self.watches.setdefault(track, Watch(x, y, t_ms))
            watch.seen_ms = t_ms
            if on_sofa(track):
                # On a drawn sofa only the sofa rules apply (rest.py: reminders, a sudden drop by day, long stillness by
                # day), however low the radar reads it: lying on a sofa read 0.59 m, under the floor line, and was asked
                # about as a fall. The user's choice on 11/21, told that a fall inside the area then gets only those:
                # "沙发区一律不按地上算".
                if watch.stage != OK:
                    notes.append(("care.cleared", {**self._detail(track, watch), "reason": "on_sofa"}))
                self.watches[track] = Watch(x, y, t_ms)
                continue
            if math.hypot(x - watch.x, y - watch.y) > STILL_M:
                if watch.stage == OK or (posture(track) != FLOOR and not (watch.floor and watch.adopted)):
                    notes += self._moved(track, watch, x, y, t_ms)
                    continue
                watch.x, watch.y = x, y
            watch.moved_ms = None
            if speed <= STOPPED_M_S and track in self.recent and t_ms - self.recent[track][0] <= HARD_STOP_MS:
                peak = self.recent[track][1]
                hand = motion and motion["track"] == track and abs(motion["mean_m_s"]) >= HAND_ON_FLOOR_M_S and peak >= QUICK_M_S
                watch.abrupt = watch.abrupt or bool(hand) or peak >= 2 * HARD_STOP_M_S
            if posture(track) in OFF_THE_FLOOR and heard(track):
                notes += self._upright(track, watch, t_ms, "someone_there" if watch.floor and watch.adopted else "upright")
                continue
            watch.up_ms = None
            if (resting(track) and posture(track) != FLOOR and not watch.floor) or watch.waved_off:
                if watch.stage == OK:
                    watch.still_ms = t_ms
                continue
            watch.floor = watch.floor or posture(track) == FLOOR
            watch.dropped = watch.dropped or dropped(track)
            notes += self._escalate(track, watch, t_ms)
        for track in [t for t, watch in self.watches.items() if t not in seen]:
            watch = self.watches[track]
            self.recent.pop(track, None)
            if watch.waved_off:  # quiet until they move, and the tracker dropping someone still is not moving
                watch.lost = True
                if t_ms - watch.seen_ms > RETURN_MS:
                    del self.watches[track]
                continue
            if not watch.lost and ((leaving(watch.x, watch.y) and not watch.floor) or (watch.stage == OK and t_ms - watch.still_ms < self._limits(watch)[0] / 4)):
                # Walked out, or a passing track that was never of concern.
                del self.watches[track]
                if watch.stage != OK:
                    notes.append(("care.cleared", {**self._detail(track, watch), "reason": "left"}))
                continue
            watch.lost = True
            if watch.stage != OK and self._up_nearby(watch, targets, posture, heard):
                notes += self._upright(track, watch, t_ms, "someone_there")
                continue
            watch.up_ms = None
            notes += self._escalate(track, watch, t_ms)
        return notes

    def snapshot(self, t_ms):
        worst = None
        for track, watch in self.watches.items():
            if watch.stage == OK:
                continue
            entry = {"track": track, "stage": watch.stage, "abrupt": watch.abrupt, "floor": watch.floor, "lost": watch.lost,
                     "still_s": round((t_ms - watch.still_ms) / 1000), "x": round(watch.x, 2), "y": round(watch.y, 2),
                     "said_fine": watch.said_fine}
            if worst is None or watch.stage == ALERT:
                worst = entry
        if self.called_ms is not None and (worst is None or worst["stage"] != ALERT):
            worst = {"track": None, "stage": ALERT, "abrupt": False, "floor": False, "lost": False, "voice": "help",
                     "still_s": round((t_ms - self.called_ms) / 1000), "x": None, "y": None}
        return worst
