"""What the alarm card and bar say of a live room, practice and a recording, from app.js's own functions run in Node:
a replay said "Staff have been told. Please go and look." of a moment long past (review 14, B-034)."""
import json
from pathlib import Path
import subprocess
import unittest

from tests.test_web_syntax import WEB, runtime

CHECK = Path(__file__).resolve().parent / "js" / "care_words.js"


@unittest.skipIf(runtime() is None, "no Node here (nor VS Code to borrow it from)")
class CareWords(unittest.TestCase):
    def test_a_recording_is_said_as_one_and_tells_nobody(self):
        command, env = runtime()
        done = subprocess.run([*command, str(CHECK), str(WEB / "app.js")], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        live, practice, replay, replay_check, replay_voice, lost, lost_replay, lost_note = [
            json.loads(line) for line in done.stdout.splitlines()]
        self.assertTrue(lost["title"].startswith("Last heard:"), "with S²I Hub not updating the page (B-075)")
        self.assertTrue(lost_replay["title"].startswith("Recording:"), "a recording says what it is (review 18A)")
        self.assertNotIn("go and look", lost_replay["stale"])
        self.assertIn("go and look", lost_note["stale"])
        self.assertEqual(live["title"], "Someone may need help")
        self.assertIn("Staff have been told", live["note"])
        self.assertTrue(practice["title"].startswith("Practice:"))
        for words in (replay, replay_check, replay_voice):
            self.assertTrue(words["title"].startswith("Recording:"), words)
            self.assertNotIn("Staff have been told", words["note"])
            self.assertNotIn("Please go and look", words["note"])
            self.assertIn("in the recording", words["note"])


TOLD = Path(__file__).resolve().parent / "js" / "told_words.js"


@unittest.skipIf(runtime() is None, "no Node here (nor VS Code to borrow it from)")
class ToldWords(unittest.TestCase):
    """Review of P3AM: gone back to an alarm whose message had no answer yet, the card said staff had been told while
    the voice said it was trying; and it counted the room's alarms and reminders as that one's."""

    def test_the_card_says_what_is_known_of_the_message(self):
        command, env = runtime()
        done = subprocess.run([*command, str(TOLD), str(WEB / "app.js")], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        said = json.loads(done.stdout)
        for key in ("trying", "unknown", "not_loaded"):
            self.assertTrue(said[key].startswith("Telling staff now; it is not known yet"), (key, said[key]))
            self.assertNotIn("have been told", said[key])
        self.assertTrue(said["sent"].startswith("Staff have been told."), said["sent"])
        self.assertNotIn("times", said["sent_again"])
        self.assertIn("Alarms and reminders in this room so far: 3.", said["sent_again"])
        # the latest message's ways only, not taken as never having gone by them (review of P3AN)
        self.assertTrue(said["partly"].startswith("Staff have been told. The latest message did not go by webhook."))
        self.assertNotIn("not by", said["partly"])
        self.assertTrue(said["latest_lost"].startswith(
            "Staff have been told. The latest message did not go through (ntfy, webhook)."))
        self.assertTrue(said["failed"].startswith("The message to staff did not go through (ntfy, webhook)."))
        self.assertIn("No message went to staff when this began", said["none"])
        self.assertIn("Set up now: ntfy, webhook.", said["none"])
        for key in ("never_set", "unknown_unset"):
            self.assertTrue(said[key].startswith("No message to staff is set up"), (key, said[key]))
        # what became of this alarm's message apart from what is set up now (review of P3AN)
        self.assertTrue(said["sent_then_removed"].startswith(
            "Staff have been told. Nothing is set up to tell staff now (Settings)."), said["sent_then_removed"])
        self.assertTrue(said["trying_then_removed"].startswith("Telling staff now;"))
        self.assertIn("Nothing is set up to tell staff now", said["trying_then_removed"])
        self.assertTrue(said["none_then_added"].startswith(
            "No message went to staff when this began: no way of telling them was set up then. Set up now: ntfy."),
            said["none_then_added"])
        self.assertNotIn("have been told", said["none_then_added"])
        self.assertEqual(said["practice"], "Practice: no message goes to staff.")
        for key, words in said.items():
            if key != "practice":
                self.assertRegex(words, r"Open \d+ (s|min)\.", key)


DUE = Path(__file__).resolve().parent / "js" / "recordings_due.js"


@unittest.skipIf(runtime() is None, "no Node here (nor VS Code to borrow it from)")
class RecordingsDueWords(unittest.TestCase):
    """The user, 11/25: old recordings are asked about before they go; the banner says how many, how old, how big."""

    def test_the_banner_says_what_would_go_and_what_keeping_them_means(self):
        command, env = runtime()
        done = subprocess.run([*command, str(DUE), str(WEB / "app.js")], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        one, many = json.loads(done.stdout)
        self.assertTrue(one.startswith("1 recording is older than 90 days (300 MB). Delete it?"), one)
        self.assertTrue(many.startswith("12 recordings are older than 30 days (4.5 GB). Delete them?"), many)
        self.assertIn("when they reach their space limit (Settings, Privacy)", many)
        self.assertNotIn("90%", many, "the space limit is not always 90% of the disk (review of P3AR)")


ANNOUNCE = Path(__file__).resolve().parent / "js" / "announce_care.js"


@unittest.skipIf(runtime() is None, "no Node here (nor VS Code to borrow it from)")
class AnnounceCare(unittest.TestCase):
    """Review 19B, B-083: the card and the bar wrote their titles to the one region in turn at every redraw,
    and an alarm begun with the same title as one just ended was not said."""

    def test_one_title_once_for_each_concern_and_stage(self):
        command, env = runtime()
        done = subprocess.run([*command, str(ANNOUNCE), str(WEB / "app.js")], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        steps = {line["name"]: line["writes"] for line in map(json.loads, done.stdout.splitlines())}
        self.assertEqual(steps["first"], ["", "Someone may need help"])
        self.assertEqual(steps["again"], [], "drawn again: nothing said again")
        self.assertEqual(steps["over"], [""])
        self.assertEqual(steps["a new one, the same words"], ["", "Someone may need help"])
        self.assertEqual(steps["its check, then its alarm"], ["", "Is everyone OK?"])
        self.assertEqual(steps["its alarm"], ["", "Someone may need help"])
        self.assertEqual(steps["two rooms"], ["", "Someone may need help (Room 12)"], "the louder, with its room")
        self.assertEqual(steps["practice"], ["", "Practice: someone may need help"])
        self.assertEqual(steps["practice, then a real alarm"], ["", "Someone may need help (Gateway)"],
                         "a real room's before practice of the same stage (review 22C)")


PUT_BACK = Path(__file__).resolve().parent / "js" / "settings_put_back.js"


@unittest.skipIf(runtime() is None, "no Node here (nor VS Code to borrow it from)")
class SettingsPutBack(unittest.TestCase):
    def test_a_late_refusal_puts_back_its_own_field_only(self):
        """Review 19B, B-081: the room name refused after the cursor had moved on, and 22:4 being typed in the
        night's start went back to 21:00."""
        command, env = runtime()
        done = subprocess.run([*command, str(PUT_BACK), str(WEB / "settings-page.js")], env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        said = json.loads(done.stdout)
        self.assertEqual(said["other_field"], {"room": "Room 1", "from": "22:4"})
        self.assertEqual(said["same_field"], "22:4", "typed in again while refused, it keeps the new words (review 22C)")
        self.assertEqual(said["in_turn"], {"in_the_air": 1, "sent": ["22:00", "23:00"], "shown": "23:00", "kept": "23:00"},
                         "one save of a field at a time, the Hub given them in order (reviews 23C, 24C)")
        self.assertEqual(said["refused_then_saved"], {"shown": "23:30", "error": ""},
                         "no error left under the later value saved")
        self.assertEqual(said["queued_value"], {"sent": ["22:00", "23:00"], "shown": "20:00"},
                         "a queued save sends what was given, and what is being typed stays (review 25C)")
        self.assertEqual(said["two_fields"], {"each": {"room": "East wing", "from": "23:00"}, "room": "East wing",
                                              "from": "23:00"},
                         "each field as saved, then the last read asked, not an earlier one come late (review 26C)")
        self.assertEqual(said["reopened"], {"room": "East wing", "field": "East wing"},
                         "an older read on opening is not put back over a newer save (review 27C)")
        self.assertEqual(said["reopened_quiet"], {"room": "West wing", "field": "West wing"},
                         "nothing saved meanwhile: what the Hub has is taken")
        self.assertEqual(said["restarted"], {"after_late": "New saved value", "room": "New saved value", "from": "21:00"},
                         "the Hub started again: the read after the last save shows what it has (review 28C)")
        self.assertEqual(said["unnumbered"], {"room": "East wing", "field": "East wing"},
                         "no numbers: a save shown while reading keeps the read off (review 28C)")
        self.assertEqual(said["overlapped"], {"after_late": "Live room from B", "room": "Confirmed on B", "height": 2},
                         "the last open() is shown, and the running Hub's save after it (review 29C)")
        self.assertEqual(said["same_number"], {"room": "C saved value", "field": "C saved value"},
                         "two runs under one number: the read asked last (review 30C)")
        self.assertEqual(said["interleaved"], {"before_read": "C saved value", "room": "C saved value", "field": "C saved value"},
                         "a read sent after a save, answered by the Hub before, is not shown over it (review 31C)")
        self.assertEqual(said["first_load"], {"said": "Saved.", "field": "23:00", "shown": "23:00"},
                         "saved before the first read was in: saved, and kept over that older read (review 32C)")
        self.assertEqual(said["overtaken"], {"between": "21:00", "said": "Saved.", "field": "23:00", "shown": "23:00",
                                             "room": "East wing"},
                         "a save the Hub had after a read it answered first is kept over that read (review 33C)")
        self.assertEqual(said["counted_late"], {"shown": "Value from other tab", "field": "Value from other tab"},
                         "a save's answer older by the Hub's count than a read shown is not shown (review 32C)")
        self.assertEqual(said["across_runs"], {"said": "Saved. FallSentry Hub started again meanwhile: reload the page to see the "
                                                        "settings as it has them now."},
                         "saved by a Hub started again, the read after failing: said so (review 34C, B-160)")
        self.assertEqual(said["across_runs_read"], {"said": "Saved.", "room": "New room"})
        self.assertEqual(said["across_runs_late_open"], {
            "said": "Saved. FallSentry Hub started again meanwhile: reload the page to see the settings as it has them now.",
            "then": "", "room": "New room"}, "kept through an older opening, gone once a read is taken (review P2O)")
        self.assertEqual(said["unread"], {"read_it": False, "said": "FallSentry Hub is not responding. Try again in a moment.", "values": True},
                         "opened while the Hub does not answer: said, and nothing filled (review C5-13, B-082)")
        for reread in ("fails", "answers"):
            self.assertEqual(said[f"late_{reread}"], {"shown": "Value from other tab", "field": "Value from other tab"},
                             f"a save's late answer is not shown over a read asked after it was sent; the read after {reread}")


CLOSING = Path(__file__).resolve().parent / "js" / "closing_back.js"


@unittest.skipIf(runtime() is None, "no Node here (nor VS Code to borrow it from)")
class ClosingBack(unittest.TestCase):
    def test_a_look_answered_after_back_opens_nothing(self):
        """Review 19B, B-076: two looks in the air; the first said the Hub was back, Back was pressed, and the
        slower one opened the closed screen again."""
        command, env = runtime()
        done = subprocess.run([*command, str(CLOSING), str(WEB / "closing.js")], env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        looks, first, after, other, hanging = json.loads(done.stdout)
        self.assertEqual(hanging, {"hanging": {"asked_while_hanging": 1, "title": "FallSentry Hub is running again"}},
                         "a look whose answer never ends is given up, and the next one goes (review 23C)")
        self.assertEqual(looks, {"looks_in_the_air": 1}, "one look at a time")
        self.assertEqual((first["after_first"], first["title"]), ("shown", "FallSentry Hub is running again"))
        self.assertEqual(after, {"after_back": "hidden"})
        self.assertEqual(other, {"other_program": "FallSentry Hub is closed"},
                         "another program answering 200 is not the Hub back (review 22C)")


EVENTS = Path(__file__).resolve().parent / "js" / "events_kept.js"


@unittest.skipIf(runtime() is None, "no Node here (nor VS Code to borrow it from)")
class EventsKept(unittest.TestCase):
    def test_history_keeps_to_its_limit_whichever_way_it_grows(self):
        """Review 19B, B-077: Show earlier five times from the first page left 1200 in the list and the table."""
        command, env = runtime()
        done = subprocess.run([*command, str(EVENTS), str(WEB / "app.js")], env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        (earlier, live, latest, many, crossed, waiting, same_group, failed, other_room, twice, quiet, trimmed, arrived,
         chosen_again, back_again, group) = json.loads(done.stdout)
        self.assertEqual(chosen_again, {"chosen_again": {"behind_again": True, "kept": True, "newest": 1351, "behind": False}},
                         "the room shown chosen again keeps what came for Show latest (review 31C)")
        self.assertEqual(back_again, {"back_again": {"after_old": {"count": 1, "paged": False, "oldest": 1352},
                                                     "asked_after": 3, "newest": 1352, "oldest": 1001, "count": 201}},
                         "an earlier page asked before the room was chosen again is not taken (review 31C)")
        self.assertEqual(arrived, {"arrived": {"asked_page": 1, "kept": [1341, 1342], "newest": 1342, "count": 202}},
                         "the new room's alarms before and while its first page comes stay (review 30C)")
        self.assertEqual(trimmed, {"trimmed": {"before_earlier": 201, "pushed_off": {"count": 1000, "behind": True, "has_it": False},
                                               "kept": [1311, 1312], "newest": 1312, "behind": False}},
                         "an alarm pushed off the newest end by Show earlier comes back with Show latest (review 29C)")
        self.assertEqual(twice, {"twice": {"behind_twice": True, "kept_alarm": True, "newest": 1301, "behind": False}},
                         "Show latest again keeps what came for the first (review 28C)")
        self.assertEqual(quiet, {"quiet": {"behind_quiet": True, "after_failing": False, "kept_alarm": True,
                                           "newest": 1302}},
                         "what came while behind waits for a Show latest that works")
        self.assertEqual(other_room, {"other_room": {"behind_room": True, "asked_rooms": 2, "has_other": False,
                                                     "newest": 1200, "count": 200}},
                         "another room's list has none of the last room's alarms (review 27C)")
        self.assertEqual(failed, {"failed_latest": {"behind": True, "latest_shown": True, "unchanged": True}},
                         "a failed Show latest leaves the list as it was, nothing after a gap (review 26C)")
        self.assertEqual(same_group, {"same_group": {"behind_before": True, "kept_alarm": True, "behind": False}},
                         "Show latest in the same group keeps an alarm that comes meanwhile (review 25C)")
        self.assertEqual(waiting, {"waiting": {"asked_earlier": 0, "kept_alarm": True, "behind": False,
                                               "newest": 5001, "count": 201}},
                         "the group's from the ask: its alarm kept, no earlier page asked for (review 24C)")
        self.assertEqual(group, {"group": 201, "kinds": ["care.alert"], "behind": False, "newest": 5000 + 9999},
                         "another group starts its own list, and a new alarm goes in (review 23C)")
        self.assertEqual(crossed["over_latest"], {"count": 1000, "newest": 6201, "behind": False, "earlier_shown": True},
                         "the latest page and what came after it, past EVENTS_KEPT: the newest kept (review 28C)")
        # the latest page, 4801 to 5000, and the 1200 that came over the socket beyond the stand-in store's newest (5002 to
        # 6201), pushed off by Show earlier and kept for Show latest: the newest 1000, up to 6201, the last one seen
        # (review 29C); nothing of the earlier page answered after it, all of which is 4800 or less
        self.assertEqual({k: v for k, v in crossed.items() if k != "over_latest"},
                         {"crossed": 1000, "behind": False, "oldest": 5202, "newest": 6201},
                         "an earlier page answered after Show latest is not mixed in (review 22C)")
        self.assertEqual(earlier, {"after_earlier": 1000, "behind": True, "latest_shown": True, "oldest": 3801,
                                   "newest": 4800}, "further back, the newest go; Show latest is offered")
        self.assertEqual(live["after_live"], 1000, "showing earlier ones, a new one waits for Show latest")
        self.assertEqual(latest, {"after_latest": 201, "behind": False, "newest": 5001},
                         "the one that came while behind is kept for Show latest, in the store or not (review 28C)")
        self.assertEqual(many, {"after_many_live": 1000, "rows": 1000})


NIGHT = Path(__file__).resolve().parent / "js" / "night_words.js"


@unittest.skipIf(runtime() is None, "no Node here (nor VS Code to borrow it from)")
class NightWords(unittest.TestCase):
    def test_a_room_found_empty_is_not_still_in_bed(self):
        """Review 24A, B-094: when they got up unknown, the room found empty, read "still there"."""
        command, env = runtime()
        done = subprocess.run([*command, str(NIGHT), str(WEB / "app.js")], env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        words = json.loads(done.stdout)
        self.assertIn("to 06:30", words["up"])
        self.assertIn("still there", words["still"])
        self.assertIn("left unseen", words["unseen"])
        self.assertNotIn("still there", words["unseen"])


if __name__ == "__main__":
    unittest.main()
