"""A delayed Recent read must preserve events pushed while it was in flight."""
import unittest

from tests.test_review15 import run_js
from tests.test_web_syntax import runtime


@unittest.skipIf(runtime() is None, "no Node here (nor VS Code to borrow it from)")
class RecentTimeline(unittest.TestCase):
    def test_an_older_recent_read_does_not_drop_live_events(self):
        recent = run_js("replay_late.js", "app.js")["recent"]
        self.assertEqual(recent["afterReplies"],
                         {"first": 2, "last": {"id": 301, "text": "live", "gateway": "replay", "kind": "flag"},
                          "count": 300}, "the delayed read keeps the pushed event and the list stays bounded")
        self.assertEqual(recent["afterPushes"],
                         {"first": 3, "last": {"id": 302, "text": "newer", "gateway": "replay", "kind": "flag"},
                          "count": 300, "copies": 1}, "a repeated push must not become a second, newer event")
