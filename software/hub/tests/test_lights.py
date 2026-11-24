"""What the light strip is told to show: the scene, the care alarm over it, the night path under it, and following someone."""
import copy
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.lights import ALARM, ASKING, FOLLOW_EVERY_MS, OFF, WARM, LightDirector, along_strip
from s2i_hub.settings import DEFAULTS

ROOM = {"outline": [[0, 0], [4, 0], [4, 3], [0, 3]], "lights": [{"wall": 0, "at": 1, "length": 2, "height": .3, "leds": 30}]}


def person(x, y):
    return {"id": 1, "x_mm": round(x * 1000), "y_mm": round(y * 1000)}


class Director(unittest.TestCase):
    def setUp(self):
        self.settings = {"lights": copy.deepcopy(DEFAULTS["lights"])}
        self.shape = None
        self.sent = []
        self.director = LightDirector(self.settings, lambda: self.shape, self._send)
        self.now = 1000

    def _send(self, command):
        self.sent.append(command)
        return len(self.sent)

    def online(self):
        self.director.note("light.link", {"link": "subscribed"}, self.now)

    def answer(self, result=p.LIGHT_OK):
        self.director.acked(len(self.sent), result, self.now)

    def scene(self, **change):
        self.settings["lights"]["scene"].update(on=True, **change)
        self.director.update(self.now)

    def test_a_light_node_from_before_effects_gets_steady_colours(self):
        """B-092: an old light node answered "bad length" to an effect, the Hub took it as shown, and the alarm stayed dark."""
        self.online()
        self.answer()
        self.director.note("care.alert", {"track": 1}, self.now)
        alarm = self.sent[-1]
        self.assertNotEqual(alarm["effect"], "static")
        self.answer(p.LIGHT_BAD_LENGTH)
        self.assertTrue(self.sent[-1].get("plain"), "sent again as a steady colour")
        self.assertEqual(self.sent[-1]["color"], alarm["color"])
        self.assertEqual(self.director.snapshot()["result"], "bad length")
        self.answer()
        self.assertEqual(self.director.snapshot()["result"], "ok")
        self.director.note("care.cleared", {"track": 1}, self.now)
        self.assertTrue(self.sent[-1].get("plain"), "and from then on")

    def test_what_the_page_is_told_is_what_the_light_node_took(self):
        """Review 11: refused, or shown steady by an old light node, the page still said a blinking red."""
        self.online()
        self.answer()
        self.director.note("care.alert", {"track": 1}, self.now)
        snap = self.director.snapshot()
        self.assertEqual((snap["wanted"], snap["showing"], snap["waiting"]), ("alarm", "off", True), "sent: off until it says")
        self.answer(p.LIGHT_BAD_LENGTH)
        self.answer(p.LIGHT_BAD_VALUE)
        snap = self.director.snapshot()
        self.assertEqual((snap["wanted"], snap["showing"], snap["result"]), ("alarm", None, "bad value"))
        self.director.retry_at = None
        self.director.update(self.now + 60_000)
        self.answer()
        snap = self.director.snapshot()
        self.assertEqual((snap["showing"], snap["effect"], snap["plain"]), ("alarm", "static", True), "shown, and steady")

    def test_a_value_it_would_not_take_is_not_called_shown(self):
        self.online()
        self.answer()
        self.scene()
        count = len(self.sent)
        self.answer(p.LIGHT_BAD_VALUE)
        self.assertIsNone(self.director.shown)
        self.assertEqual(len(self.sent), count, "tried again later, not at once")

    def test_where_someone_is_along_the_strip(self):
        self.assertEqual(along_strip(ROOM, 2, 1), 128)
        self.assertEqual((along_strip(ROOM, 1.5, 1), along_strip(ROOM, 1.5, 1, din_at_start=False)), (64, 191))
        self.assertEqual(along_strip(ROOM, 3.5, 2), 255)
        self.assertEqual(along_strip(ROOM, -1, 2), 0)
        self.assertIsNone(along_strip({**ROOM, "lights": []}, 2, 1))
        self.assertIsNone(along_strip(None, 2, 1))

    def test_nothing_is_sent_until_the_light_node_is_there(self):
        self.scene()
        self.assertEqual(self.sent, [])
        self.online()
        self.assertEqual(self.sent[-1]["effect"], "static")
        self.assertEqual(self.sent[-1]["color"], (255, 170, 90))

    def test_a_scene_is_one_command_and_a_change_is_another(self):
        self.online()
        self.answer()
        self.assertEqual(self.sent, [OFF])
        self.scene(effect="wave", segments=[1, 2], reverse=True, speed=200)
        self.assertEqual(self.sent[-1], {"effect": "wave", "mask": 0b0011, "brightness": 60, "color": (255, 170, 90),
                                         "color2": (0, 0, 0), "speed": 200, "param": 1})
        self.answer()
        self.director.update(self.now)
        self.director.tick(self.now + 5000)
        self.assertEqual(len(self.sent), 2)
        self.scene(brightness=30)
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(self.sent[-1]["brightness"], 30)

    def test_the_next_command_waits_for_the_last_ones_answer(self):
        self.online()
        self.scene(effect="breathe")
        self.scene(effect="blink")
        self.assertEqual([c["effect"] for c in self.sent], ["static"])
        self.answer()
        self.assertEqual([c["effect"] for c in self.sent], ["static", "blink"])

    def test_the_scene_is_dimmed_at_night_and_comes_back_by_itself(self):
        """SRS-06: a brightness schedule by time of day. Checked every second, so it changes on the hour by itself."""
        self.online()
        self.answer()
        self.settings["lights"].update(dim=True, dim_from="22:00", dim_to="07:00", dim_brightness=15)
        self.director.minute = lambda: 21 * 60 + 59
        self.scene(effect="static", brightness=60)
        self.answer()
        self.assertEqual(self.sent[-1]["brightness"], 60)
        self.director.minute = lambda: 23 * 60
        self.now += 1000
        self.director.tick(self.now)
        self.assertEqual(self.sent[-1]["brightness"], 15)
        self.answer()
        self.director.minute = lambda: 7 * 60
        self.now += 1000
        self.director.tick(self.now)
        self.assertEqual(self.sent[-1]["brightness"], 60)

    def test_dimming_leaves_a_dim_scene_and_the_alarm_alone(self):
        self.online()
        self.answer()
        self.settings["lights"].update(dim=True, dim_brightness=15)
        self.director.minute = lambda: 0
        self.scene(effect="static", brightness=5)
        self.assertEqual(self.sent[-1]["brightness"], 5)
        self.answer()
        self.director.note("care.alert", {"track": 4, "floor": True}, self.now)
        self.assertEqual(self.sent[-1], ALARM)

    def test_closing_turns_the_strip_off_over_the_alarm_and_keeps_it_off(self):
        """11/21, "关闭全部系统": a Hub closing leaves no strip blinking with nothing behind it to turn it off."""
        self.online()
        self.answer()
        self.director.note("care.alert", {"track": 4, "floor": True}, self.now)
        self.assertEqual(self.sent[-1], ALARM)
        self.director.close(self.now)                     # the alarm's answer still on its way
        self.assertEqual(self.sent[-1], OFF)
        self.assertFalse(self.director.closed())
        self.answer()
        self.assertTrue(self.director.closed())
        self.director.note("care.alert", {"track": 5, "floor": True}, self.now)
        self.scene(effect="spectrum")
        self.assertEqual(self.sent[-1], OFF)
        self.assertEqual(len([c for c in self.sent if c == OFF]), 2)   # the start, and the close: nothing lit it again

    def test_a_strip_that_says_it_is_busy_is_told_again_while_closing(self):
        self.online()
        self.answer()
        self.scene(effect="spectrum")
        self.answer()
        self.director.close(self.now)
        self.answer(p.LIGHT_BUSY)
        self.assertFalse(self.director.closed())
        self.now += 10_000
        self.director.tick(self.now)
        self.assertEqual(self.sent[-1], OFF)
        self.answer()
        self.assertTrue(self.director.closed())

    def test_with_no_light_node_closing_has_nothing_to_wait_for(self):
        self.director.close(self.now)
        self.assertEqual(self.sent, [])
        self.assertTrue(self.director.closed())

    def test_asking_then_the_alarm_then_back_to_the_scene(self):
        self.online()
        self.scene(effect="spectrum")
        self.answer()
        self.answer()
        self.director.note("care.check", {"track": 4, "floor": True}, self.now)
        self.assertEqual(self.sent[-1], ASKING)
        self.answer()
        self.director.note("care.alert", {"track": 4, "floor": True}, self.now)
        self.assertEqual(self.sent[-1], ALARM)
        self.assertEqual(self.director.snapshot()["wanted"], "alarm")
        self.answer()
        self.director.note("care.cleared", {"track": 4, "reason": "moving"}, self.now)
        self.assertEqual(self.sent[-1]["effect"], "spectrum")

    def test_the_strip_leaves_the_alarm_when_it_ends_under_a_new_track(self):
        self.online()
        self.scene(effect="spectrum")
        self.answer()
        self.answer()
        self.director.note("care.alert", {"track": 4, "floor": True}, self.now)
        self.answer()
        self.director.note("care.adopted", {"track": 6, "floor": True, "was": 4}, self.now)
        self.assertEqual(self.director.snapshot()["wanted"], "alarm")
        self.director.note("care.cleared", {"track": 6, "reason": "someone_there"}, self.now)
        self.assertEqual(self.sent[-1]["effect"], "spectrum")

    def test_a_bed_concern_ends_whatever_track_its_notes_name(self):
        """Sixth review: the strip stayed red for good once a bed note named another track."""
        self.online()
        self.answer()
        self.director.note("care.check", {"rule": "still", "track": 1, "zone": "bed"}, self.now)
        self.director.note("care.alert", {"rule": "still", "track": None, "zone": "bed"}, self.now)
        self.director.note("care.cleared", {"rule": "still", "track": 7, "zone": "bed"}, self.now)
        self.assertNotEqual(self.director.snapshot()["wanted"], "alarm")

    def test_the_strip_follows_the_hubs_open_concerns(self):
        self.online()
        self.answer()
        self.director.note("care.alert", {"track": 4}, self.now)
        self.assertEqual(self.director.snapshot()["wanted"], "alarm")
        self.director.sync({}, self.now)
        self.assertNotEqual(self.director.snapshot()["wanted"], "alarm")
        self.director.sync({(None, 5, None): "alert"}, self.now)
        self.assertEqual(self.director.snapshot()["wanted"], "alarm", "an alert the strip missed is shown")

    def test_one_alarm_keeps_the_strip_red_while_another_concern_ends(self):
        self.online()
        self.answer()
        self.director.note("care.alert", {"track": 4}, self.now)
        self.answer()
        self.director.note("care.check", {"rule": "night", "track": None}, self.now)
        self.director.note("care.cleared", {"rule": "night", "track": None}, self.now)
        self.assertEqual(self.sent[-1], ALARM)
        self.director.note("care.unknown", {"track": 4}, self.now)
        self.assertEqual(self.sent[-1], OFF)

    def test_the_alarm_can_be_kept_off_the_strip(self):
        self.settings["lights"]["alarm"] = False
        self.online()
        self.answer()
        self.director.note("care.alert", {"track": 4}, self.now)
        self.assertEqual(self.sent, [OFF])

    def test_the_night_path_lights_the_whole_strip_when_none_is_drawn(self):
        self.online()
        self.answer()
        self.director.note("service.light", {"on": True, "brightness": 20, "reason": "left the bed"}, self.now)
        self.assertEqual(self.sent[-1], {**OFF, "mask": 0b1111, "brightness": 20, "color": WARM})
        self.answer()
        self.director.note("service.light", {"on": False, "brightness": 0, "reason": "back in bed"}, self.now)
        self.assertEqual(self.sent[-1], OFF)

    def test_a_scene_that_is_on_wins_over_the_night_path(self):
        self.online()
        self.answer()
        self.scene(effect="twinkle")
        self.answer()
        self.director.note("service.light", {"on": True, "brightness": 20, "reason": "left the bed"}, self.now)
        self.assertEqual(len(self.sent), 2)

    def test_the_night_path_follows_someone_along_a_drawn_strip(self):
        self.shape = ROOM
        self.online()
        self.answer()
        self.director.frame([person(1.5, 1)], self.now)
        self.director.note("service.light", {"on": True, "brightness": 20, "reason": "left the bed"}, self.now)
        self.assertEqual((self.sent[-1]["effect"], self.sent[-1]["param"], self.sent[-1]["color"]), ("spot", 64, WARM))
        self.director.frame([person(2.5, 1)], self.now + 50)
        self.assertEqual(len(self.sent), 2)            # still waiting for the answer
        self.answer()
        self.director.frame([person(2.5, 1)], self.now + 100)
        self.assertEqual(len(self.sent), 2)            # too soon after the last
        self.director.frame([person(2.5, 1)], self.now + FOLLOW_EVERY_MS)
        self.assertEqual((len(self.sent), self.sent[-1]["param"]), (3, 191))
        self.answer()
        self.director.frame([person(2.505, 1)], self.now + 2 * FOLLOW_EVERY_MS)
        self.assertEqual(len(self.sent), 3)            # a step too small to show

    def test_follow_me_keeps_to_the_person_it_was_following(self):
        self.shape = ROOM
        self.online()
        self.scene(effect="follow")
        self.answer()
        self.answer()
        self.director.frame([person(1.2, 1)], self.now)
        self.director.frame([person(3, 2.5), person(1.4, 1)], self.now + FOLLOW_EVERY_MS)
        self.assertEqual(self.sent[-1]["param"], round(255 * .2))
        self.assertEqual(self.sent[-1]["speed"], 128 * 85 // 255)   # the width slider in the middle: a sixth either side

    def test_follow_me_moves_by_an_led_of_the_strip_in_use(self):
        """Review C7-17, B-146: the step was taken for a 60-LED strip, a third of an LED of the 30 in use, and Follow me
        sent three commands for every LED the glow moved."""
        from s2i_hub.lights import follow_step
        self.assertEqual(follow_step(ROOM), 8)
        self.assertEqual(follow_step({"lights": [{**ROOM["lights"][0], "leds": 60}]}), 4)
        self.assertEqual(follow_step({"lights": [{"wall": 0}]}), 8, "no count: the strip in use")
        self.shape = ROOM
        self.online()
        self.scene(effect="follow")
        self.answer()
        self.answer()
        self.director.frame([person(1.2, 1)], self.now)
        self.director.frame([person(1.2, 1)], self.now + FOLLOW_EVERY_MS)
        self.answer()
        first = len(self.sent)
        self.director.frame([person(1.23, 1)], self.now + 2 * FOLLOW_EVERY_MS)   # 4 of 255, a 2 m strip of 30: under one LED
        self.assertEqual(len(self.sent), first)
        self.director.frame([person(1.28, 1)], self.now + 3 * FOLLOW_EVERY_MS)   # 10: an LED on
        self.assertEqual(len(self.sent), first + 1)

    def test_follow_me_with_the_strip_the_other_way_round(self):
        self.shape = ROOM
        self.settings["lights"]["din_at_start"] = False
        self.online()
        self.director.frame([person(1.5, 1)], self.now)
        self.scene(effect="follow")
        self.answer()
        self.director.tick(self.now)
        self.assertEqual(self.sent[-1]["param"], 255 - 64)

    def test_a_busy_answer_is_sent_again_later_and_less_often(self):
        self.online()
        self.scene(effect="chase")
        self.answer(p.LIGHT_BUSY)
        self.director.tick(self.now + 100)
        self.assertEqual(len(self.sent), 1)
        self.director.tick(self.now + 500)
        self.assertEqual(len(self.sent), 2)
        self.now += 500
        self.answer(p.LIGHT_BUSY)
        self.director.tick(self.now + 500)
        self.assertEqual(len(self.sent), 2)
        self.director.tick(self.now + 1000)
        self.assertEqual(len(self.sent), 3)

    def test_a_command_with_no_answer_is_taken_as_lost(self):
        self.online()
        self.scene(effect="blink")
        self.director.tick(self.now + 1000)
        self.assertEqual(len(self.sent), 1)
        self.director.tick(self.now + 2000)
        self.assertEqual(len(self.sent), 2)

    def test_the_light_node_coming_back_is_told_again(self):
        self.online()
        self.scene()
        self.answer()
        self.director.note("light.link", {"link": "disconnected"}, self.now)
        self.scene(effect="spectrum")
        self.assertEqual(len(self.sent), 2)
        self.online()
        self.assertEqual(self.sent[-1]["effect"], "spectrum")

    def test_a_full_queue_is_tried_again(self):
        self.director.send = lambda command: None
        self.online()
        self.director.send = self._send
        self.director.tick(self.now + 100)
        self.assertEqual(self.sent, [])
        self.director.tick(self.now + 500)
        self.assertEqual(self.sent, [OFF])

    def test_every_command_encodes(self):
        self.shape = ROOM
        self.online()
        for effect in ("static", "breathe", "blink", "spectrum", "wave", "chase", "twinkle", "follow"):
            self.answer()
            self.scene(effect=effect)
        for name, command in (("alarm", ALARM), ("asking", ASKING), ("off", OFF)):
            self.sent.append(command)
        for seq, command in enumerate(self.sent):
            payload = p.encode_light_effect(seq, command["effect"], command["mask"], command["brightness"], command["color"],
                                            command["color2"], command["speed"], command["param"])
            self.assertEqual(len(payload), 13)


if __name__ == "__main__":
    unittest.main()
