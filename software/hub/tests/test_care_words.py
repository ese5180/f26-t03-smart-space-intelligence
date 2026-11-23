"""What the alarm card and bar say of a live room, practice and a recording, from app.js's own functions run in Node:
a replay said "Staff have been told. Please go and look." of a moment long past (Codex's review 14, B-034)."""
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
        self.assertTrue(lost_replay["title"].startswith("Recording:"), "a recording says what it is (Codex's review 18A)")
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


if __name__ == "__main__":
    unittest.main()
