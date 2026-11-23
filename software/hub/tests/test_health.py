import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.health import LinkHealth


def review(health, now, *, connected=True, link="subscribed", stale=False, last_packet_ms=None):
    return health.review(now, connected=connected, link=link, stale=stale,
                         last_packet_ms=now if last_packet_ms is None else last_packet_ms)


def run_frames(health, start, seconds, fps, **kwargs):
    """Drive a link for some time at a fixed frame rate; return the alert notes it produced."""
    notes = []
    now = start
    for tick in range(int(seconds * 1000 / 100)):
        now = start + tick * 100
        if tick % max(1, round(10 / fps)) == 0:
            health.frame(now)
        notes += review(health, now, **kwargs)
    return notes, now


def keys(notes, kind="alert.raised"):
    return [detail["key"] for name, detail in notes if name == kind]


class FrameRate(unittest.TestCase):
    def test_a_healthy_link_raises_nothing(self):
        notes, _ = run_frames(LinkHealth(), 1000, 60, 10)
        self.assertEqual(notes, [])

    def test_low_rate_on_a_subscribed_link_is_flagged(self):
        health = LinkHealth()
        notes, _ = run_frames(health, 1000, 30, 2.5)
        self.assertEqual(keys(notes), ["frames_low"])
        self.assertLess(health.active()[0]["fps"], 8)

    def test_no_alert_while_the_radar_is_still_starting(self):
        health = LinkHealth()
        notes, _ = run_frames(health, 1000, 10, 0.1)
        self.assertEqual(notes, [])

    def test_recovery_clears_the_alert_once_above_the_higher_limit(self):
        health = LinkHealth()
        _, now = run_frames(health, 1000, 30, 2.5)
        notes, _ = run_frames(health, now + 100, 15, 10)
        self.assertEqual(keys(notes, "alert.cleared"), ["frames_low"])

    def test_reconnecting_gateway_gets_the_settling_time_again(self):
        health = LinkHealth()
        _, now = run_frames(health, 1000, 30, 10)
        review(health, now + 1000, connected=False)
        notes, _ = run_frames(health, now + 2000, 10, 1)
        self.assertEqual(notes, [])


class Events(unittest.TestCase):
    def test_counted_drops_raise_an_alert_and_age_out(self):
        health = LinkHealth()
        health.drops(100, 7, 1000)
        health.drops(120, 7, 2000)
        self.assertEqual(keys(review(health, 3000)), ["frames_dropped"])
        self.assertEqual(health.summary(3000)["drops_60s"], 20)
        self.assertEqual(keys(review(health, 70_000), "alert.cleared"), ["frames_dropped"])

    def test_a_node_restart_is_not_counted_as_drops(self):
        health = LinkHealth()
        health.drops(500, 7, 1000)
        health.drops(0, 8, 2000)
        health.drops(2, 8, 3000)
        self.assertEqual(health.summary(3000)["drops_60s"], 2)

    def test_repeated_connection_attempts_show_as_unstable(self):
        health = LinkHealth()
        for second, epoch in enumerate([3, 4, 5, 6]):
            health.attempts(epoch, 1000 + second * 1000)
        self.assertEqual(keys(review(health, 6000)), ["radar_unstable"])

    def test_one_reconnect_is_normal(self):
        health = LinkHealth()
        health.attempts(3, 1000)
        health.attempts(4, 2000)
        self.assertEqual(review(health, 3000), [])


class Outages(unittest.TestCase):
    def test_radar_down_waits_thirty_seconds(self):
        health = LinkHealth()
        self.assertEqual(review(health, 1000, link="disconnected"), [])
        self.assertEqual(review(health, 20_000, link="disconnected"), [])
        self.assertEqual(keys(review(health, 31_000, link="disconnected")), ["radar_down"])

    def test_no_report_yet_is_not_a_down_radar(self):
        health = LinkHealth()
        review(health, 1000, link=None)
        self.assertEqual(review(health, 40_000, link=None), [])

    def test_a_firmware_swap_is_not_a_lost_gateway(self):
        health = LinkHealth()
        self.assertEqual(review(health, 100_000, connected=False, last_packet_ms=1000), [])

    def test_a_long_silence_is(self):
        health = LinkHealth()
        self.assertEqual(keys(review(health, 130_000, connected=False, last_packet_ms=1000)), ["gateway_lost"])

    def test_a_gateway_never_heard_from_is_lost_too(self):
        """B-046: never connected since the Hub started, it was neither lost nor said: the room was never watched."""
        health = LinkHealth()
        self.assertEqual(review(health, 5_000, connected=False, last_packet_ms=0), [])
        self.assertEqual(review(health, 100_000, connected=False, last_packet_ms=0), [], "not before GATEWAY_LOST_MS")
        notes = review(health, 126_000, connected=False, last_packet_ms=0)
        self.assertEqual(keys(notes), ["gateway_lost"])
        self.assertTrue(notes[0][1]["never_heard"])
        self.assertEqual(keys(review(health, 127_100, connected=True), "alert.cleared"), ["gateway_lost"])

    def test_a_gateway_that_keeps_dropping_says_so(self):
        health = LinkHealth()
        for now in (1000, 6000, 11_000):
            health.lost(now)
        self.assertEqual(keys(review(health, 12_000, connected=False)), ["gateway_flapping"])
        self.assertEqual(health.active()[0]["level"], "bad")

    def test_one_restart_is_not_dropping(self):
        health = LinkHealth()
        health.lost(1000)
        self.assertEqual(review(health, 2000, connected=False), [])

    def test_a_steady_minute_clears_it(self):
        health = LinkHealth()
        for now in (1000, 6000, 11_000):
            health.lost(now)
        review(health, 12_000)
        self.assertEqual(keys(review(health, 72_000), "alert.cleared"), ["gateway_flapping"])

    def test_stale_radar_is_bad(self):
        health = LinkHealth()
        review(health, 1000, stale=True)
        self.assertEqual(health.active()[0]["level"], "bad")


if __name__ == "__main__":
    unittest.main()
