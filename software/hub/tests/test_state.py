import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p
from s2i_hub.state import FRAME_EXPIRY_MS, INFO_WAIT_MS, STALE_MS, GatewayState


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

    def test_sequence_wraps(self):
        self.s.packet(packet(p.HELLO, seq=0xFFFFFFFF), 1)
        self.s.packet(packet(p.HELLO, seq=0), 2)
        self.assertEqual((self.s.gaps, self.s.out_of_order), (0, 0))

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


if __name__ == "__main__":
    unittest.main()
