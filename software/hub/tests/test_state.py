import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.rooms import DEFAULT_RADAR, in_room
from s2i_hub.settings import DEFAULTS, merged
from s2i_hub.state import FRAME_EXPIRY_MS, INFO_WAIT_MS, RESTING_MS, STALE_MS, GatewayState


def packet(kind, boot=1, seq=0, uptime=1000, **fields):
    return {"kind": kind, "gateway_boot_id": boot, "gateway_seq": seq, "gateway_uptime_ms": uptime, **fields}


def targets(boot=1, seq=0, frame=1):
    return {**packet(p.TARGETS, boot, seq), "source": "live_radar", "seq": 0, "frame": frame,
            "targets": [{"id": 1, "x_mm": 100, "y_mm": 2000}]}


def diag(link, boot=1, seq=0, role="radar"):
    return packet(p.BLE_DIAGNOSTICS, boot, seq, role=role, link=link, source="live_radar", mtu=247,
                  **dict.fromkeys(p.DIAG_FIELDS, 0))


def info(version, confirmed=True, boot=1, seq=0):
    return packet(p.GATEWAY_INFO, boot, seq, version=version, confirmed=confirmed, build_id="00" * 8)


def kinds(notes):
    return [kind for kind, _ in notes]


class PostureTests(unittest.TestCase):
    """Heights as the radar reports them, from the radar and not from the floor: it is 1.63 m up, which the rules take as
    1.46 m, the height they were tuned at (RULES_LOW_M)."""
    SEATED, ON_FLOOR = -420, -1040

    def setUp(self):
        self.s = GatewayState("gw-1", "gateway", "10.0.0.2:7402", radar={**DEFAULT_RADAR, "height": 1.63})
        self.s.connection(True, 0)
        self.seq = 0

    def hold(self, z_mm, seconds=4, step_ms=100, start_ms=0):
        notes = []
        for i in range(int(seconds * 1000 / step_ms)):
            self.seq += 1
            frame = targets(seq=self.seq, frame=self.seq)
            frame["targets"][0]["z_mm"] = z_mm
            notes += self.s.packet(frame, start_ms + i * step_ms)
        return notes

    def test_the_posture_goes_out_with_the_track(self):
        self.hold(self.ON_FLOOR)
        self.assertEqual(self.s.frame["targets"][0]["posture"], "floor")

    def test_sitting_down_reaches_the_timeline(self):
        self.hold(-170)
        self.assertIn("posture.changed", kinds(self.hold(self.SEATED, start_ms=4000)))

    def test_someone_sitting_still_for_an_hour_is_no_concern(self):
        notes = self.hold(self.SEATED, seconds=3600, step_ms=1000)
        self.assertEqual([kind for kind in kinds(notes) if kind.startswith("care.")], [])

    def test_someone_still_on_the_floor_is_asked_within_a_minute(self):
        """With no fall seen it waits twice as long, but asks all the same where nobody lies down."""
        notes = self.hold(self.ON_FLOOR, seconds=50)
        self.assertIn("care.check", kinds(notes))

    def test_someone_sitting_far_off_is_not_asked_whether_they_are_down(self):
        """11/2 18:45 to 19:07: a desk 5.2 m away read like the floor, and the Hub asked three times and told staff once."""
        notes = []
        for i in range(900):
            self.seq += 1
            frame = targets(seq=self.seq, frame=self.seq)
            frame["targets"][0].update(x_mm=-700, y_mm=5200, z_mm=-900)
            notes += self.s.packet(frame, i * 100)
        self.assertEqual([kind for kind in kinds(notes) if kind.startswith("care.")], [])
        self.assertIsNone(self.s.frame["targets"][0]["posture"])

    def test_nothing_in_a_bed_or_sofa_area_raises_anything_however_low(self):
        for kind in ("bed", "seat"):
            self.s.zones.set_zones([{"id": kind, "name": kind, "kind": kind, "x0": -3, "y0": 0, "x1": 3, "y1": 6}])
            self.hold(self.ON_FLOOR)
            self.assertIs(self.s._resting(1), True)
        self.s.zones.set_zones([{"id": "path", "name": "Walkway", "kind": "path", "x0": -3, "y0": 0, "x1": 3, "y1": 6}])
        self.assertIs(self.s._resting(1), False)

    def test_lying_on_the_bed_is_no_concern(self):
        self.s.zones.set_zones([{"id": "bed", "name": "Bed", "kind": "bed", "x0": -3, "y0": 0, "x1": 3, "y1": 6}])
        self.assertNotIn("care.check", kinds(self.hold(-720, seconds=300, step_ms=1000)))

    def test_the_rules_take_the_radar_as_high_as_they_were_tuned_at(self):
        """Measured 1.63 m on 11/4; the rules were tuned taking it as 1.46 m, and someone on the floor stays on it."""
        self.assertAlmostEqual(self.s._rules_m(), 1.46)
        self.hold(self.ON_FLOOR)
        self.assertEqual(self.s.frame["targets"][0]["posture"], "floor")

    def test_an_area_does_not_change_the_reading(self):
        """11/4: standing, sitting and the floor read the same anywhere in the room."""
        self.hold(-720)
        anywhere = self.s.frame["targets"][0]["posture"]
        self.s.zones.set_zones([{"id": "bed", "name": "Bed", "kind": "bed", "x0": -3, "y0": 0, "x1": 3, "y1": 6}])
        self.hold(-720, start_ms=4000)
        self.assertEqual(self.s.frame["targets"][0]["posture"], anywhere)

    def test_just_up_off_the_floor_the_head_is_taken_as_standing(self):
        """11/4: getting up read sitting 2 s while standing, and a head over the seated line drew a hand held up."""
        height_m = self.s.settings["person"]["height_m"]
        self.hold(self.ON_FLOOR, seconds=8)
        self.hold(self.SEATED, seconds=3, start_ms=8000)
        self.assertEqual(self.s.frame["targets"][0]["posture"], "sit")
        self.assertAlmostEqual(self.s._head_mm(1), (height_m - 1.63) * 1000)
        self.assertFalse(self.s._seated(1))
        self.hold(self.SEATED, seconds=8, start_ms=11_000)
        self.assertEqual(self.s.frame["targets"][0]["posture"], "sit")
        self.assertLess(self.s._head_mm(1), (height_m - 1.63) * 1000)
        self.assertTrue(self.s._seated(1))

    def test_without_elevation_the_old_long_wait_still_protects_them(self):
        notes = self.hold(0, seconds=1000, step_ms=1000)
        self.assertIsNone(self.s.frame["targets"][0]["posture"])
        self.assertIn("care.check", kinds(notes))


class RoutineTests(unittest.TestCase):
    """From packets to a quiet concern, through the same notes the timeline gets."""
    ZONES = [{"id": "bath", "name": "Bathroom door", "kind": "bathroom", "x0": -1, "y0": 0, "x1": 1, "y1": 3}]

    def setUp(self):
        settings = merged(DEFAULTS, {"routines": {"bathroom_on": True, "away_s": 300}})
        self.s = GatewayState("gw-1", "gateway", "10.0.0.2:7402", settings=settings, radar={**DEFAULT_RADAR, "height": 1.63})
        self.s.zones.set_zones(self.ZONES)
        self.s.connection(True, 0)
        self.seq = 0

    def frames(self, seconds, start_ms, tracked=True):
        notes = []
        for i in range(seconds * 10):
            self.seq += 1
            frame = targets(seq=self.seq, frame=self.seq)
            if not tracked:
                frame["targets"] = []
            now = start_ms + i * 100
            notes += self.s.packet(frame, now)
            if i % 10 == 0:
                notes += self.s.tick(now)
        return notes

    def test_a_long_visit_reaches_the_timeline_and_the_page(self):
        notes = self.frames(2, 0) + self.frames(2500, 2000, tracked=False)
        self.assertIn("routine.raised", kinds(notes))
        self.assertEqual(self.s.snapshot(2_600_000)["routines"]["open"][0]["what"], "bathroom")

    def test_the_room_going_quiet_is_not_a_bathroom_visit_without_one(self):
        self.s.zones.set_zones([])
        notes = self.frames(2, 0) + self.frames(1000, 2000, tracked=False)
        self.assertIn("routine.away", kinds(notes))
        self.assertNotIn("routine.raised", kinds(notes))


class StateTests(unittest.TestCase):
    def setUp(self):
        self.s = GatewayState("gw-1", "gateway", "10.0.0.2:7402")
        self.s.connection(True, 0)

    def test_sequence_accounting(self):
        self.s.packet(packet(p.HELLO, seq=10), 1)
        self.s.packet(packet(p.HELLO, seq=13), 2)
        self.s.packet(packet(p.HELLO, seq=13), 3)
        self.s.packet(packet(p.HELLO, seq=12), 4)
        self.assertEqual((self.s.gaps, self.s.duplicates, self.s.out_of_order), (2, 1, 1))
        self.assertEqual(self.s.packets, 2)

    def test_the_radar_says_which_profile_it_runs(self):
        status = dict(zip(p.STATUS_FIELDS, range(9)), source="live_radar")
        self.s.packet(packet(p.NODE_STATUS, seq=1, **status, profile="fine", points_peak=87), 1)
        self.assertEqual((self.s.radar.status["profile"], self.s.radar.status["points_peak"]), ("fine", 87))
        self.s.packet(packet(p.NODE_STATUS, seq=2, **status), 2)   # recorded before 11/2
        self.assertEqual((self.s.radar.status["profile"], self.s.radar.status["points_peak"]), ("standard", None))

    def test_a_radar_with_heights_in_32_steps_reads_them_on_its_own_grid(self):
        status = dict(zip(p.STATUS_FIELDS, range(9)), source="live_radar")
        self.assertEqual(self.s.postures.grid, 8)
        self.s.packet(packet(p.NODE_STATUS, seq=1, **status, profile="fine-tall", processing_us=30834, sending_us=8000), 1)
        self.assertEqual(self.s.postures.grid, 16)
        self.assertEqual(self.s.radar.status["processing_us"], 30834)
        self.s.packet(packet(p.NODE_STATUS, seq=2, **status, profile="fine"), 2)
        self.assertEqual(self.s.postures.grid, 8)

    def test_a_radar_at_15_frames_a_second_counts_frames_to_the_same_times(self):
        status = dict(zip(p.STATUS_FIELDS, range(9)), source="live_radar")
        self.s.packet(packet(p.NODE_STATUS, seq=1, **status, profile="fine-tall", frame_ms=66), 1)
        self.assertAlmostEqual(self.s.rate, 100 / 66)
        self.assertEqual({self.s.postures.rate, self.s.people.rate, self.s.steady.rate, self.s.hands.rate}, {self.s.rate})
        self.assertEqual(self.s.link_health.expected_fps, 15.2)
        self.s.packet(packet(p.NODE_STATUS, seq=2, **status, profile="fine-tall"), 2)   # a node that does not say
        self.assertEqual((self.s.rate, self.s.link_health.expected_fps), (1.0, 10.0))

    def points(self, seq, frame, part, parts, points):
        return self.s.packet(packet(p.POINTS, seq=seq, frame=frame, part=part, parts=parts, points=points), 1000 + seq)

    def test_a_point_cloud_is_kept_once_every_part_has_come(self):
        self.s.radar_pose = {**self.s.radar_pose, "x": 1.0, "y": .5, "heading": 90}
        self.points(1, 40, 1, 2, [[0, 2000, -300, -1000, 40]])
        self.assertIsNone(self.s.cloud)
        self.points(2, 40, 0, 2, [[1000, 0, 100, 0, 8]])
        self.assertEqual(self.s.cloud["frame"], 40)
        # turned a quarter: the radar's forward is the room's -x, its right the room's +y
        self.assertEqual(sorted(map(tuple, self.s.cloud["points"])), [(-1000, 500, -300, -1000, 40), (1000, 1500, 100, 0, 8)])

    def test_a_frame_missing_a_part_is_never_shown(self):
        self.points(1, 40, 0, 2, [[0, 2000, 0, 0, 8]])
        self.points(2, 41, 0, 1, [[0, 1000, 0, 0, 8]])
        self.assertEqual((self.s.cloud["frame"], len(self.s.cloud["points"])), (41, 1))
        self.points(3, 41, 0, 1, [[0, 1000, 0, 0, 8]])   # the same part again changes nothing
        self.points(4, 40, 1, 2, [[0, 2000, 0, 0, 8]])   # the rest of a frame already given up on
        self.assertEqual(self.s.cloud["frame"], 41)

    def test_a_raised_hand_goes_out_with_the_cloud(self):
        for i in range(12):
            self.s.packet(targets(seq=i + 1, frame=i + 1), 1000 + i * 100)
        body = [[150, 2000, -900, 0, 40], [40, 2100, -500, 50, 40], [100, 1950, -300, -50, 40]]
        self.points(13, 12, 0, 1, body + [[-200, 2000, 550, -200, 50]])
        self.assertEqual(self.s.cloud["hands"], [])
        self.points(14, 13, 0, 1, body + [[-200, 2000, 650, 200, 50]])
        self.assertEqual(self.s.cloud["hands"], [{"track": 1, "x_mm": -200, "y_mm": 2000, "z_mm": 600, "nearer_mm": -4}])

    def test_no_points_are_kept_while_watching_is_paused(self):
        self.s.settings = {**self.s.settings, "privacy": {**self.s.settings["privacy"], "paused": True}}
        self.points(1, 40, 0, 1, [[0, 2000, 0, 0, 8]])
        self.assertIsNone(self.s.cloud)

    def test_sequence_wraps(self):
        self.s.packet(packet(p.HELLO, seq=0xFFFFFFFF), 1)
        self.s.packet(packet(p.HELLO, seq=0), 2)
        self.assertEqual((self.s.gaps, self.s.out_of_order), (0, 0))

    def test_someone_further_from_the_radar_can_wave(self):
        """11/2 in class: a wave from the back went unseen whenever someone else stood nearer the radar."""
        still = {"track": 1, "near": 4, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": -.3, "top_m": -.1}
        heard = []
        for i in range(30):
            stroke = (0, 1, 0, -1)[i % 4]
            waver = {"track": 2, "near": 4, "toward": int(stroke < 0), "away": int(stroke > 0), "mean_m_s": .4 * stroke, "height_m": -.3,
                     "top_m": .6 if i % 2 else .45}
            back = {"id": 2, "x_mm": 1200, "y_mm": 1500, "z_mm": -300}
            frame = ({"targets": [back], "motion": {**waver, "top_m": -.1}} if i < 10 else
                     {"targets": [{"id": 1, "x_mm": 0, "y_mm": 700, "z_mm": -300}, back], "motion": still, "motions": [still, waver]})
            heard += self.s.packet({**targets(seq=i + 1, frame=i + 1), **frame}, 1000 + i * 100)
        self.assertIn(("gesture.wave", 2), [(kind, detail.get("track")) for kind, detail in heard])

    def test_unknown_and_invalid_are_counted_not_fatal(self):
        self.s.packet(packet(77, seq=1, unknown=True), 1)
        self.s.packet({**packet(p.GATEWAY_STATUS, seq=2), "invalid": "bad"}, 2)
        self.assertEqual((self.s.unknown, self.s.invalid), (1, 1))

    def test_version_not_reported_by_an_older_image(self):
        self.s.packet(packet(p.HELLO), 1)
        self.assertEqual(self.s.snapshot(1)["gateway"]["version_state"], "waiting")
        self.assertEqual(kinds(self.s.tick(INFO_WAIT_MS)), ["gateway.version_unreported"])
        self.assertEqual(self.s.tick(INFO_WAIT_MS + 1000), [])
        self.assertEqual(self.s.snapshot(INFO_WAIT_MS)["gateway"]["version_state"], "unreported")

    def test_update_records_every_step(self):
        self.s.packet(packet(p.HELLO, seq=1), 100)
        self.s.connection(False, 4100, "No data for 4 s")
        self.s.connection(True, 95000)
        notes = self.s.packet(packet(p.HELLO, boot=2, uptime=10000), 95000)
        self.assertEqual(kinds(notes), ["gateway.rebooted"])
        self.assertEqual(self.s.restart["booted_ms"], 85000)
        self.assertEqual(self.s.restart["lost_ms"], 100)
        self.assertEqual(kinds(self.s.packet(info("0.2.1", False, boot=2, seq=1), 96000)), ["gateway.version"])
        self.s.packet(diag("subscribed", boot=2, seq=2), 99000)
        notes = self.s.packet(targets(boot=2, seq=3), 100500)
        self.assertEqual(kinds(notes), ["radar.first_frame", "gateway.updated"])
        record = self.s.restart
        self.assertTrue(record["updated"])
        self.assertEqual((record["version_before"], record["version_after"]), (None, "0.2.1"))
        self.assertEqual(record["frame_ms"], 100500)
        self.assertEqual(self.s.restarts, 1)

    def test_a_plain_reset_is_not_an_update(self):
        self.s.packet(info("0.2.1"), 100)
        self.s.packet(packet(p.HELLO, boot=2), 5000)
        self.s.packet(info("0.2.1", boot=2, seq=1), 5100)
        notes = self.s.packet(targets(boot=2, seq=2), 6000)
        self.assertIn("gateway.restart_done", kinds(notes))
        self.assertFalse(self.s.restart["updated"])

    def test_a_trial_that_came_back_on_the_old_version_went_back(self):
        """11/2: the faulty software test showed in the history as two updates."""
        self.s.packet(info("0.3.5"), 100)
        self.s.packet(packet(p.HELLO, boot=2), 5000)
        self.s.packet(info("0.3.99", False, boot=2, seq=1), 5100)
        self.assertIn("gateway.updated", kinds(self.s.packet(targets(boot=2, seq=2), 6000)))
        self.s.packet(packet(p.HELLO, boot=3), 9000)
        self.s.packet(info("0.3.5", boot=3, seq=1), 9100)
        notes = kinds(self.s.packet(targets(boot=3, seq=2), 10000))
        self.assertIn("gateway.went_back", notes)
        self.assertNotIn("gateway.updated", notes)
        self.assertEqual((self.s.restart["version_before"], self.s.restart["version_after"]), ("0.3.99", "0.3.5"))

    def test_a_trial_updated_to_a_third_version_is_an_update(self):
        self.s.packet(info("0.3.5"), 100)
        self.s.packet(packet(p.HELLO, boot=2), 5000)
        self.s.packet(info("0.3.6", False, boot=2, seq=1), 5100)
        self.s.packet(targets(boot=2, seq=2), 6000)
        self.s.packet(packet(p.HELLO, boot=3), 9000)
        self.s.packet(info("0.3.7", False, boot=3, seq=1), 9100)
        self.assertIn("gateway.updated", kinds(self.s.packet(targets(boot=3, seq=2), 10000)))

    def test_test_image_confirmation_is_noted(self):
        self.s.packet(info("0.2.1", False), 100)
        self.assertTrue(self.s.wants_info())
        self.assertEqual(kinds(self.s.packet(info("0.2.1", True, seq=1), 200)), ["gateway.confirmed"])
        self.assertFalse(self.s.wants_info())

    def test_link_loss_makes_nodes_unknown_not_offline(self):
        self.s.packet(diag("subscribed"), 1)
        self.assertEqual(self.s.snapshot(1)["radar"]["state"], "online")
        self.s.connection(False, 2, "No data")
        self.assertEqual(self.s.snapshot(2)["radar"]["state"], "unknown")

    def test_radar_goes_stale_after_five_seconds_and_recovers(self):
        self.s.packet(diag("subscribed"), 1000)
        self.s.packet(targets(seq=1), 1000)
        self.assertNotIn("radar.stale", kinds(self.s.tick(1000 + STALE_MS)))
        self.assertIn("radar.stale", kinds(self.s.tick(1001 + STALE_MS)))
        self.assertEqual(self.s.snapshot(1001 + STALE_MS)["radar"]["state"], "stale")
        self.assertEqual(kinds(self.s.packet(targets(seq=2), 7000)), ["radar.resumed"])

    def test_first_frame_is_noted_once_when_it_beats_the_link_report(self):
        self.s.packet(packet(p.HELLO, seq=0), 100)
        self.s.packet(packet(p.HELLO, boot=2), 5000)
        self.assertIn("radar.first_frame", kinds(self.s.packet(targets(boot=2, seq=1), 6000)))
        self.s.packet(diag("subscribed", boot=2, seq=2), 6400)
        self.assertNotIn("radar.first_frame", kinds(self.s.packet(targets(boot=2, seq=3), 6500)))

    def test_old_position_expires(self):
        self.s.packet(targets(), 100)
        self.assertEqual(self.s.snapshot(100 + FRAME_EXPIRY_MS + 1)["radar"]["frame_age_ms"], FRAME_EXPIRY_MS + 1)

    def test_reboot_forgets_the_old_image(self):
        self.s.packet(info("0.2.0"), 1)
        self.s.packet(diag("subscribed", seq=1), 2)
        self.s.packet(packet(p.HELLO, boot=9), 3)
        snap = self.s.snapshot(3)
        self.assertEqual(snap["gateway"]["version_state"], "waiting")
        self.assertEqual(snap["radar"]["state"], "unknown")
        self.assertEqual(snap["restart"]["version_before"], "0.2.0")


class RestingTests(unittest.TestCase):
    BED = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -3, "y0": 0, "x1": 3, "y1": 6}
    WALKWAY = {**BED, "id": "walk", "name": "Walkway", "kind": "path"}

    def state(self, zone):
        state = GatewayState("g", "gateway", zones=[zone])
        state.connection(True, 0)
        self.seq = 0
        return state

    def frames(self, state, seen, seconds, start_ms=0, step_ms=500):
        for i in range(int(seconds * 1000 / step_ms)):
            self.seq += 1
            frame = targets(seq=self.seq, frame=self.seq)
            state.packet({**frame, "targets": frame["targets"] if seen else []}, start_ms + i * step_ms)
        return start_ms + int(seconds * 1000)

    def test_a_track_that_ends_in_bed_does_not_empty_the_room(self):
        state = self.state(self.BED)
        end = self.frames(state, False, 30 * 60, self.frames(state, True, 5))
        self.assertEqual(state.occupancy(end - 100)["state"], "occupied")
        self.assertTrue(state.occupancy(end - 100)["resting"])

    def test_a_track_that_ends_elsewhere_does(self):
        state = self.state(self.WALKWAY)
        end = self.frames(state, False, 11 * 60, self.frames(state, True, 5))
        self.assertEqual(state.occupancy(end - 100)["state"], "vacant")

    def test_getting_up_ends_it(self):
        state = self.state(self.BED)
        end = self.frames(state, False, 60, self.frames(state, True, 5))
        self.assertIsNotNone(state.rested_ms)
        self.frames(state, True, 6, end)
        self.assertIsNone(state.rested_ms)

    def test_a_blip_in_bed_does_not(self):
        state = self.state(self.BED)
        end = self.frames(state, False, 60, self.frames(state, True, 5))
        self.frames(state, True, .5, end)
        self.assertIsNotNone(state.rested_ms)

    def rest_at_the_far_side(self):
        state = self.state({**self.BED, "x0": 3, "x1": 4})
        for i in range(12):
            state.packet({**targets(seq=i, frame=i), "targets": [{"id": 1, "x_mm": 3500, "y_mm": 2000}]}, i * 500)
        self.seq = 20
        return state, self.frames(state, False, 60, 6000)

    def test_someone_else_coming_and_going_does_not(self):
        state, end = self.rest_at_the_far_side()
        self.frames(state, True, 30, end)
        self.assertIsNotNone(state.rested_ms)

    def test_a_visitor_walking_up_to_the_bed_does_not(self):
        state, end = self.rest_at_the_far_side()
        for i in range(60):
            self.seq += 1
            x_mm = min(2600, 100 + i * 200)
            state.packet({**targets(seq=self.seq, frame=self.seq), "targets": [{"id": 2, "x_mm": x_mm, "y_mm": 2000}]}, end + i * 500)
        self.assertIsNotNone(state.rested_ms)

    def test_a_track_only_passing_through_a_bed_is_nobody_resting(self):
        state = self.state(self.BED)
        end = self.frames(state, True, 3)
        self.frames(state, False, 5, end)
        self.assertIsNone(state.rested_ms)

    def test_someone_seen_since_being_blind_is_someone_in_the_room(self):
        state = self.state({**self.BED, "x0": 3, "x1": 4})
        for i in range(12):
            state.packet({**targets(seq=i, frame=i), "targets": [{"id": 1, "x_mm": 3500, "y_mm": 2000}]}, i * 500)
        self.seq = 20
        end = self.frames(state, False, 10, 6000)
        state.tick(end + 30_000)
        end = self.frames(state, True, 5, end + 60_000)
        self.assertEqual(state.occupancy(end - 100)["state"], "occupied")

    def test_renaming_the_bed_keeps_someone_resting(self):
        state = self.state(self.BED)
        self.frames(state, False, 10, self.frames(state, True, 6))
        state.new_layout([{**self.BED, "name": "Big bed"}], 20_000)
        self.assertIsNotNone(state.rested_ms)

    def test_frames_stopping_with_someone_in_bed_counts_as_them_resting(self):
        state = self.state(self.BED)
        end = self.frames(state, True, 5)
        state.tick(end + 30_000)
        self.assertIsNotNone(state.rested_ms)

    def test_after_being_blind_it_is_not_sure(self):
        state = self.state(self.BED)
        end = self.frames(state, False, 10, self.frames(state, True, 5))
        state.tick(end + 30_000)
        end = self.frames(state, False, 5, end + 60_000)
        self.assertEqual(state.occupancy(end - 100)["state"], "unknown")

    def test_new_areas_start_over(self):
        state = self.state(self.BED)
        self.frames(state, False, 10, self.frames(state, True, 6))
        state.new_layout([], 20_000)
        self.assertIsNone(state.rested_ms)

    def test_it_does_not_last_for_ever(self):
        state = self.state(self.BED)
        end = self.frames(state, False, 11 * 60, self.frames(state, True, 5))
        state.rested_ms -= RESTING_MS
        self.assertEqual(state.occupancy(end - 100)["state"], "vacant")

    def test_no_frames_is_still_not_sure(self):
        state = self.state(self.BED)
        end = self.frames(state, False, 10, self.frames(state, True, 5))
        self.assertEqual(state.occupancy(end + 60_000)["state"], "unknown")


class NotReportingTests(unittest.TestCase):
    def test_a_room_whose_frames_stop_is_mentioned(self):
        state = GatewayState("g", "gateway")
        state.connection(True, 0)
        for i in range(5):
            state.packet(targets(seq=i, frame=i), i * 500)
        notes = []
        for minute in range(10):
            notes += state.tick(10_000 + minute * 60_000)
        self.assertIn("silent", [detail["what"] for kind, detail in notes if kind == "routine.raised"])

    def test_a_hub_that_never_saw_a_frame_says_nothing(self):
        state = GatewayState("g", "gateway")
        notes = []
        for minute in range(10):
            notes += state.tick(minute * 60_000)
        self.assertNotIn("routine.raised", kinds(notes))


class OwnTracker(unittest.TestCase):
    """tracking.own_tracker: the Hub makes the tracks from the point cloud (tracker.py) instead of taking the chip's"""

    CHIP = {"id": 7, "x_mm": 2500, "y_mm": 3000, "z_mm": 0}   # the chip's track, somewhere else

    def state(self, on=True, paused=False):
        settings = merged(DEFAULTS, {"tracking": {"own_tracker": on}, "privacy": {"paused": paused}})
        state = GatewayState("g", "gateway", settings=settings)
        state.connection(True, 0)
        return state

    @staticmethod
    def frame(state, k, seq, with_cloud=True):
        """frame k: the chip's tracks packet, then the cloud in two parts, of someone walking 2 m off"""
        t = 1000 + 80 * k
        y = 2000 + 8 * k
        body = [[dx, y + dy, dz, 800, 88] for dx, dy, dz in ((-80, 0, -400), (60, 40, -200), (0, -50, 0), (40, 30, -600),
                                                            (-30, 60, -100), (20, -20, -300), (-60, -40, -500), (70, 10, -50))]
        notes = state.packet({**packet(p.TARGETS, seq=seq), "source": "live_radar", "seq": 0, "frame": k,
                              "targets": [dict(OwnTracker.CHIP)]}, t)
        if with_cloud:
            notes += state.packet(packet(p.POINTS, seq=seq + 1, frame=k, part=0, parts=2, points=body[:4]), t + 5)
            notes += state.packet(packet(p.POINTS, seq=seq + 2, frame=k, part=1, parts=2, points=body[4:]), t + 10)
        return notes

    def walk(self, state, frames=40, with_cloud=True):
        for k in range(frames):
            self.frame(state, k, 1 + 3 * k, with_cloud)

    def test_it_is_off_by_default_and_frames_are_taken_as_they_come(self):
        self.assertFalse(DEFAULTS["tracking"]["own_tracker"])
        state = self.state(on=False)
        self.walk(state, 3)
        self.assertIsNone(state.own)
        self.assertIsNone(state.held)
        self.assertEqual([t["id"] for t in state.frame["targets"]], [7])

    def test_a_frame_waits_for_its_cloud_and_shows_the_tracks_made_from_it(self):
        state = self.state()
        self.walk(state)
        shown = state.frame["targets"]
        self.assertEqual(len(shown), 1)
        self.assertNotEqual((shown[0]["x_mm"], shown[0]["y_mm"]), (2500, 3000))
        self.assertAlmostEqual(shown[0]["y_mm"] / 1000, 2.3, delta=.3)
        self.assertIsNone(state.held)   # the last frame's cloud came whole, so nothing waits

    def test_with_no_cloud_the_chips_tracks_are_used(self):
        state = self.state()
        self.walk(state, 5, with_cloud=False)
        self.assertEqual([t["id"] for t in state.frame["targets"]], [7])

    def test_nothing_is_tracked_while_watching_is_paused(self):
        state = self.state(paused=True)
        self.walk(state, 5)
        self.assertIsNone(state.own)
        self.assertIsNone(state.frame)

    def test_turned_off_a_waiting_frame_is_let_go_at_once(self):
        state = self.state()
        self.walk(state, 3)
        self.frame(state, 3, 100, with_cloud=False)
        self.assertIsNotNone(state.held)
        state.settings = merged(DEFAULTS, {"tracking": {"own_tracker": False}})
        state.packet(packet(p.GATEWAY_STATUS, seq=101, **dict.fromkeys(p.HEALTH_FIELDS, 0)), 2000)
        self.assertIsNone(state.held)
        self.assertEqual(state.frame["frame"], 3)


class OwnSummaries(unittest.TestCase):
    """tracking.own_summaries: the chip's tracks, each one's summary made on the Hub from the points nearest it alone"""

    A = {"id": 7, "x_mm": 0, "y_mm": 2000, "z_mm": -400}
    B = {"id": 8, "x_mm": 600, "y_mm": 2000, "z_mm": -400}

    @staticmethod
    def cloud():
        """A sitting still, B beside them waving an arm high (0.65 m to the side of A: within the node's 0.8 m of both)"""
        a = [[dx, 2000 + dy, -600 + dz, 0, 88] for dx, dy, dz in ((-50, 0, 0), (40, 30, 100), (0, -40, -100), (30, 20, 50))]
        b = [[600 + dx, 2000 + dy, -600 + dz, 0, 88] for dx, dy, dz in ((-50, 0, 0), (40, 30, 100), (0, -40, -100))]
        arm = [[650, 2000, 900, 900, 88], [660, 2010, 920, -900, 88]]   # 1.5 m over the others' middle
        return a + b + arm

    def test_a_neighbours_arm_is_not_summed_up_as_theirs(self):
        p = {"targets": [dict(self.A), dict(self.B)], "motions": ["the node's"]}
        out = GatewayState._own_summaries(p, self.cloud())
        self.assertEqual(out["motions"], ["the node's"])   # postures, People and the floor keep the node's summaries
        motions = {m["track"]: m for m in out["wave_motions"]}
        self.assertEqual(motions[7]["raised_moving"], 0)
        self.assertGreater(motions[8]["raised_moving"], 0)
        self.assertEqual(motions[7]["near"], 4)

    def state(self, on):
        state = GatewayState("g", "gateway", settings=merged(DEFAULTS, {"tracking": {"own_summaries": on}}))
        state.connection(True, 0)
        return state

    def test_off_by_default_and_on_a_frame_waits_for_its_cloud_with_the_chips_tracks(self):
        self.assertFalse(DEFAULTS["tracking"]["own_summaries"])
        shown = {}
        for on in (False, True):
            state = self.state(on)
            state.packet({**packet(p.TARGETS, seq=1), "source": "live_radar", "seq": 0, "frame": 1,
                          "targets": [dict(self.A), dict(self.B)]}, 1000)
            self.assertEqual(state.held is not None, on)
            state.packet(packet(p.POINTS, seq=2, frame=1, part=0, parts=1, points=self.cloud()), 1005)
            self.assertIsNone(state.held)
            self.assertEqual(state.frame["frame"], 1)
            self.assertIsNone(state.own)   # the chip's tracks, not our tracker's
            shown[on] = sorted(t["id"] for t in state.frame["targets"])
        self.assertEqual(shown[True], shown[False])


class OwnFill(unittest.TestCase):
    """tracking.own_fill: the chip's tracks as they are, but when it has had none for a second, our own tracker's
    confirmed track near where the chip lost someone is shown in its place"""

    def state(self, on=True):
        state = GatewayState("g", "gateway", settings=merged(DEFAULTS, {"tracking": {"own_fill": on}}))
        state.connection(True, 0)
        return state

    @staticmethod
    def frame(state, k, chip, x=0):
        """frame k: the chip's tracks packet (chip: its tracks), then the cloud of someone walking slowly 2 m off, x_mm
        across"""
        t = 1000 + 80 * k
        y = 2000 + 8 * k
        body = [[x + dx, y + dy, dz, 800, 88] for dx, dy, dz in ((-80, 0, -400), (60, 40, -200), (0, -50, 0), (40, 30, -600),
                                                            (-30, 60, -100), (20, -20, -300), (-60, -40, -500), (70, 10, -50))]
        state.packet({**packet(p.TARGETS, seq=1 + 2 * k), "source": "live_radar", "seq": 0, "frame": k,
                      "targets": [dict(c) for c in chip(k, y)]}, t)
        state.packet(packet(p.POINTS, seq=2 + 2 * k, frame=k, part=0, parts=1, points=body), t + 5)

    def run_frames(self, state, chip, frames=80, x=0):
        ids = []
        for k in range(frames):
            self.frame(state, k, chip, x)
            ids.append(sorted(t["id"] for t in state.frame["targets"]))
        return ids

    @staticmethod
    def lost_at(k_lost, x_mm=0):
        """the chip tracks them (at x_mm across) until frame k_lost, then has no track at all"""
        return lambda k, y: [{"id": 7, "x_mm": x_mm, "y_mm": y, "z_mm": -300}] if k < k_lost else []

    def test_off_by_default_the_chips_tracks_are_shown_as_they_are(self):
        self.assertFalse(DEFAULTS["tracking"]["own_fill"])
        ids = self.run_frames(self.state(on=False), self.lost_at(40))
        self.assertEqual(ids[39], [7])
        self.assertTrue(all(i == [] for i in ids[40:]))

    def test_someone_the_chip_lost_is_shown_by_our_track_after_a_second(self):
        state = self.state()
        ids = self.run_frames(state, self.lost_at(40))
        self.assertEqual(ids[39], [7])
        self.assertTrue(all(i == [] for i in ids[40:52]))   # under FILL_AFTER_MS of nothing from the chip: nobody yet
        filled = ids[-1]
        self.assertEqual(len(filled), 1)
        self.assertIn(filled[0], range(200, 230))
        self.assertEqual(len({tuple(i) for i in ids[55:]}), 1)   # the same number all the while

    def test_nothing_is_filled_in_far_from_where_the_chip_last_had_someone(self):
        ids = self.run_frames(self.state(), self.lost_at(40, x_mm=2500))   # the chip's last track was 2.5 m to the side
        self.assertTrue(all(i == [] for i in ids[40:]))

    def test_nothing_is_filled_in_where_the_chip_keeps_nobody_still(self):
        # 3.3 m to the side, past the chip's staticBoundaryBox: on their way out of the door
        self.assertTrue(all(i == [] for i in self.run_frames(self.state(), self.lost_at(40, x_mm=-3300), x=-3300)[40:]))
        ids = self.run_frames(self.state(), self.lost_at(40, x_mm=-2500), x=-2500)   # inside it, as anywhere else
        self.assertIn(ids[-1][0], range(200, 230))

    def test_when_the_chip_has_a_track_again_its_own_are_shown(self):
        state = self.state()
        chip = lambda k, y: [{"id": 9, "x_mm": 0, "y_mm": y, "z_mm": -300}] if k < 40 or k >= 70 else []
        ids = self.run_frames(state, chip)
        self.assertIn(ids[69][0], range(200, 230))
        self.assertEqual(ids[70], [9])


class HeardDownSetting(unittest.TestCase):
    def flags(self, settings):
        state = GatewayState("g", "gateway", settings=settings)
        state.connection(True, 0)
        state.packet(targets(), 100)
        return state.people.heard_down, state.postures.heard_down

    def test_it_is_on_by_default(self):
        """B-008: off, a new install missed someone lying down beside someone else (11/11)."""
        self.assertTrue(DEFAULTS["tracking"]["heard_down"])
        self.assertTrue(DEFAULTS["tracking"]["found_down"])
        self.assertEqual(self.flags(DEFAULTS), (True, True))

    def test_turned_off_it_leaves_people_and_postures(self):
        self.assertEqual(self.flags(merged(DEFAULTS, {"tracking": {"heard_down": False}})), (False, False))


class DemoTimerTests(unittest.TestCase):
    def quiet(self, settings):
        state = GatewayState("g", "gateway", settings=settings)
        state.connection(True, 0)
        for i in range(70):
            frame = targets(seq=i, frame=i)
            state.packet({**frame, "targets": frame["targets"] if i < 5 else []}, i * 1000)
        return state.occupancy(69_100)["state"]

    def test_it_takes_ten_minutes_as_a_rule(self):
        self.assertEqual(self.quiet(DEFAULTS), "occupied")

    def test_the_demo_timer_takes_half_a_minute(self):
        self.assertEqual(self.quiet(merged(DEFAULTS, {"demo_timer": True})), "vacant")

    def test_no_frames_is_not_sure_even_so(self):
        state = GatewayState("g", "gateway", settings=merged(DEFAULTS, {"demo_timer": True}))
        state.connection(True, 0)
        state.packet(targets(), 0)
        self.assertEqual(state.occupancy(60_000)["state"], "unknown")


class SleepIsPrivate(unittest.TestCase):
    BED = {"id": "bed", "name": "Bed", "kind": "bed", "x0": -3, "y0": 0, "x1": 3, "y1": 6}

    def still(self, zones, settings=DEFAULTS):
        state = GatewayState("g", "gateway", zones=zones, settings=settings)
        state.connection(True, 0)
        for i in range(2000):
            frame = targets(seq=i, frame=i)
            state.packet(frame, i * 1000)
        return state

    def test_lying_still_in_bed_is_not_counted_until_someone_agrees(self):
        self.assertFalse(self.still([self.BED]).barely_moving(1_999_000))

    def test_it_is_with_their_agreement(self):
        self.assertTrue(self.still([self.BED], merged(DEFAULTS, {"routines": {"night_on": True}})).barely_moving(1_999_000))

    def test_nor_is_keeping_still_anywhere_else(self):
        self.assertFalse(self.still([]).barely_moving(1_999_000))

    def test_turning_it_off_stops_the_count_with_nobody_in_view(self):
        values = merged(DEFAULTS, {"routines": {"night_on": True}})
        state = self.still([self.BED], values)
        values["routines"]["night_on"] = False
        self.assertFalse(state.barely_moving(1_999_000))


class WallTests(unittest.TestCase):
    RADAR = {**DEFAULT_RADAR, "x": 0, "y": 0}
    OUTLINE = [(-2, 0), (2, 0), (2, 4), (-2, 4)]

    def frame(self, state, x_mm, y_mm, t_ms=1000):
        state.connection(True, 0)
        state.packet({**targets(), "targets": [{"id": 1, "x_mm": x_mm, "y_mm": y_mm}]}, t_ms)
        return state.frame

    def test_a_track_beyond_a_drawn_wall_is_nobody_and_is_owned_up_to(self):
        frame = self.frame(GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE), 0, 5500)
        self.assertEqual((frame["targets"], frame["beyond"]), ([], 1))

    def test_someone_in_the_room_counts(self):
        frame = self.frame(GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE), 0, 2000)
        self.assertEqual((len(frame["targets"]), frame["beyond"]), (1, 0))

    def test_someone_standing_at_a_wall_counts(self):
        frame = self.frame(GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE), 2200, 2000)
        self.assertEqual(len(frame["targets"]), 1)

    def test_something_past_the_walls_keeps_a_room_from_looking_empty(self):
        state = GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE)
        state.connection(True, 0)
        for i in range(700):
            frame = targets(seq=i, frame=i)
            state.packet({**frame, "targets": [{"id": 1, "x_mm": 0, "y_mm": 5500}]}, i * 1000)
        self.assertEqual(state.occupancy(699_100)["state"], "unknown")

    def walk(self, state, *steps, start_ms=1000):
        """Each step is a frame's tracks, as (id, x_mm, y_mm), 100 ms after the last."""
        state.connection(True, 0)
        for i, seen in enumerate(steps):
            frame = {**targets(seq=i, frame=i), "targets": [{"id": n, "x_mm": x, "y_mm": y} for n, x, y in seen]}
            state.packet(frame, start_ms + i * 100)
        return state.frame

    def test_someone_who_slides_past_a_wall_stays_someone(self):
        """11/1: sitting still gave the radar no points, and the track slid a metre onto a reflection beyond the drawn wall."""
        state = GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE)
        frame = self.walk(state, [(2, -1000, 2000)], [(2, -2000, 2000)], [(2, -2600, 2000)], [(2, -3200, 2000)])
        self.assertEqual((len(frame["targets"]), frame["beyond"]), (1, 0))

    SLID = [(2, -1000, 2000)], [(2, -2000, 2000)], [(2, -2600, 2000)], [(2, -3200, 2000)]

    def test_a_track_past_the_wall_gives_way_to_someone_inside(self):
        """11/1, 19:19: the reflection held the room while the person it came from sat at the desk under a new track, not shown."""
        state = GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE)
        frame = self.walk(state, *self.SLID, [(2, -3200, 2000), (1, -300, 800)])
        self.assertEqual(([t["id"] for t in frame["targets"]], frame["beyond"]), ([1], 1))

    def test_someone_sitting_stays_in_the_room_when_only_their_track_left_it(self):
        state = GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE)
        state.connection(True, 0)
        for i, x in enumerate([-1000] * 5 + list(range(-1000, -3200, -100))):
            frame = {**targets(seq=i, frame=i), "targets": [{"id": 2, "x_mm": x, "y_mm": 2000}], "motion": {"track": 2, "near": 3, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": 0, "top_m": 0}}
            state.packet(frame, 1000 + i * 100)
        self.assertEqual([(t["x_mm"], t["y_mm"]) for t in state.frame["targets"]], [(-1000, 2000)])

    def test_points_on_a_reflection_are_not_a_wave(self):
        """11/1: raised points from a track that had slid to the window opened the curtain."""
        state = GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE)
        state.connection(True, 0)
        heard = []
        path = [-1000] * 5 + list(range(-1000, -3200, -100)) + [-3200] * 40
        for i, x in enumerate(path):
            top = .45 if i % 2 else .6
            frame = {**targets(seq=i, frame=i), "targets": [{"id": 2, "x_mm": x, "y_mm": 2000, "z_mm": -300}],
                     "motion": {"track": 2, "near": 4, "toward": 0, "away": 0, "mean_m_s": 0, "height_m": 0, "top_m": top}}
            heard += [kind for kind, _ in state.packet(frame, 1000 + i * 100)]
        self.assertNotIn("gesture.wave", heard)

    def test_the_reflection_holds_the_room_again_if_that_track_goes(self):
        state = GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE)
        frame = self.walk(state, *self.SLID, [(2, -3200, 2000), (1, -300, 800)], [(2, -3200, 2000)])
        self.assertEqual([t["id"] for t in frame["targets"]], [2])

    def test_a_track_that_begins_where_someone_ended_past_a_wall_is_them(self):
        state = GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE)
        frame = self.walk(state, [(2, -2000, 2000)], [(2, -3000, 2000)], [], [(1, -3300, 2100)])
        self.assertEqual(len(frame["targets"]), 1)

    def test_a_ghost_past_the_wall_gets_nothing_from_someone_in_the_room(self):
        state = GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE)
        frame = self.walk(state, [(2, 0, 3500)], [(2, 0, 3500), (1, 0, 4600)], [(2, 0, 3500), (1, 0, 4600)])
        self.assertEqual(([t["id"] for t in frame["targets"]], frame["beyond"]), ([2], 1))

    def test_a_track_number_handed_on_past_the_wall_is_nobody(self):
        state = GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE)
        frame = self.walk(state, [(2, 0, 2000)], *[[]] * 30, [(2, 0, 5500)])
        self.assertEqual(frame["targets"], [])

    def test_someone_gone_for_a_while_leaves_no_way_in(self):
        state = GatewayState("g", "gateway", radar=self.RADAR, outline=self.OUTLINE)
        frame = self.walk(state, [(2, -2000, 2000)], *[[]] * 320, [(1, -2600, 2000)])
        self.assertEqual(frame["targets"], [])

    def test_the_sample_room_filters_nothing(self):
        frame = self.frame(GatewayState("g", "gateway", radar=self.RADAR), 0, 9000)
        self.assertEqual(len(frame["targets"]), 1)

    def test_a_room_with_a_corner_missing(self):
        outline = [(0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)]
        self.assertTrue(in_room(outline, 1, 3))
        self.assertFalse(in_room(outline, 3, 3))
        self.assertTrue(in_room(outline, 2.2, 3, .3))



class TopNearTests(unittest.TestCase):
    """Sitting close by, a wave takes the highest point from the cloud within TOP_NEAR_M of the track: on 11/9 points
    0.45 to 0.72 m from a seated person made a raised hand of a chair rolled to and fro."""

    def setUp(self):
        self.s = GatewayState("gw-1", "gateway", "10.0.0.2:7402")
        self.s.cloud = {"frame": 10, "points": [[600, 1000, 400, 0, 10], [100, 1000, 100, 0, 10]]}
        self.motion = {"track": 1, "near": 5, "top_m": .4, "height_m": -.3}

    def top(self, frame, x=0):
        return self.s._top_near(self.motion, {"id": 1, "x_mm": x, "y_mm": 1000}, frame)["top_m"]

    def test_a_point_far_to_the_side_is_left_out(self):
        self.assertAlmostEqual(self.top(11), .1)

    def test_one_near_the_body_counts(self):
        self.assertAlmostEqual(self.top(11, x=500), .4)

    def test_an_old_cloud_leaves_the_node_s_top(self):
        self.assertAlmostEqual(self.top(14), .4)

    def test_with_no_point_near_it_is_no_higher_than_the_body(self):
        self.s.cloud["points"] = [[900, 1000, 400, 0, 10]]
        self.assertAlmostEqual(self.top(11), -.3)


class FirstTopsTests(unittest.TestCase):
    """A track close by with no posture yet takes its highest point from near the body: on 11/10 the Hub restarted with
    someone seated 0.64 m off, the first tops were the radar's own clutter, and they read standing 37 s."""

    def setUp(self):
        self.s = GatewayState("gw-1", "gateway", "10.0.0.2:7402")
        self.s.cloud = {"frame": 10, "points": [[0, 100, 30, 0, 10], [0, 640, -300, 0, 10]]}
        self.motion = {"track": 1, "near": 5, "top_m": .03, "height_m": -.6}

    def top(self, y_mm):
        return self.s._first_tops([{"id": 1, "x_mm": 0, "y_mm": y_mm}], [self.motion], 11)[0]["top_m"]

    def test_close_by_the_clutter_by_the_radar_is_left_out(self):
        self.assertAlmostEqual(self.top(640), -.3)

    def test_further_off_the_node_s_top_stands(self):
        self.assertAlmostEqual(self.top(1500), .03)


class ArmUpTests(unittest.TestCase):
    """What Postures is told of a raised hand: not one drawn sitting right over the person, which is as often their head
    as they stand up (hands.close_in)."""

    def setUp(self):
        self.s = GatewayState("gw-1", "gateway", "10.0.0.2:7402")
        self.s.hands.up[1] = (0, 0, 2000, 100, 0)

    def test_a_drawn_hand_is_an_arm(self):
        self.assertTrue(self.s._arm_up(1))

    def test_but_not_one_right_over_a_sitter(self):
        self.s.hands.close_in.add(1)
        self.assertFalse(self.s._arm_up(1))

    def test_no_hand_no_arm(self):
        self.assertFalse(self.s._arm_up(2))


if __name__ == "__main__":
    unittest.main()
