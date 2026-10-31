import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import protocol as p


class ProtocolTests(unittest.TestCase):
    def test_tcp_split_and_coalesced_envelopes(self):
        raw = p.encode_targets({"frame": 7, "targets": [{"id": i} for i in range(12)]}, seq=65535, source=2)
        wire = p.envelope(p.HELLO) + p.envelope(p.TARGETS, raw, boot_id=123, seq=4)
        for step in (1, 7, 20, 64, len(wire)):
            decoder = p.StreamDecoder()
            got = []
            for i in range(0, len(wire), step):
                got.extend(decoder.feed(wire[i:i+step]))
            self.assertEqual(len(got), 2)
            self.assertEqual(got[1]["frame"], 7)
            self.assertEqual(len(got[1]["targets"]), 12)
            self.assertFalse(decoder.buffer)

    def test_tcp_rejects_invalid_header_and_waits_for_body(self):
        decoder = p.StreamDecoder()
        data = p.envelope(p.GATEWAY_STATUS, bytes(20))
        self.assertEqual(decoder.feed(data[:-1]), [])
        self.assertEqual(len(decoder.feed(data[-1:])), 1)
        for bad in (b"BAD!" + data[4:], data[:18] + b"\xff\xff"):
            with self.assertRaises(ValueError):
                p.StreamDecoder().feed(bad)

    def test_two_candidates_and_signed_coordinates_survive(self):
        frame = {"frame": 900, "targets": [
            {"id": 3, "x_mm": -1200, "y_mm": 2400, "z_mm": 600},
            {"id": 7, "x_mm": 1300, "y_mm": 3200, "z_mm": 800}]}
        raw = p.encode_targets(frame, seq=65535)
        message = p.decode(p.envelope(p.TARGETS, raw, boot_id=42, seq=100))
        self.assertEqual(message["source"], "replay")
        self.assertEqual(message["targets"][0]["x_mm"], -1200)
        self.assertEqual([t["id"] for t in message["targets"]], [3, 7])
        self.assertEqual(message["gateway_boot_id"], 42)

    def test_empty_and_maximum_frames(self):
        for n in (0, 12):
            raw = p.encode_targets({"frame": 1, "targets": [{"id": i} for i in range(n)]}, seq=0)
            self.assertEqual(len(p.decode_targets(raw)["targets"]), n)

    def test_the_reserved_motion_entry_is_not_a_track(self):
        person = {"id": 1, "x_mm": 100, "y_mm": 2000, "z_mm": 0, "vx_mm_s": 0, "vy_mm_s": 0, "vz_mm_s": 0}
        data = p.encode_targets({"frame": 7, "targets": [person, {**person, "id": p.MOTION_ID}]}, seq=1)
        self.assertEqual(p.decode_targets(data)["targets"], [person])

    def test_rejects_malformed_or_ambiguous_frames(self):
        good = p.encode_targets({"frame": 1, "targets": [{"id": 1}]}, seq=0)
        for raw in (good[:-1], good + b"x", bytes([2]) + good[1:], good[:1] + bytes([3]) + good[2:], good[:8] + bytes([13]) + good[9:]):
            with self.assertRaises(ValueError):
                p.decode_targets(raw)
        with self.assertRaises(ValueError):
            p.encode_targets({"frame": 1, "targets": [{"id": 2}, {"id": 2}]}, seq=0)
        with self.assertRaises(ValueError):
            p.decode(p.envelope(p.TARGETS, good) + b"x")

    def test_status_38_bytes_and_boot_counter(self):
        payload = p.STATUS.pack(1, 0, 17, 1000, 294, 0, 0, 2, 500000, 0, 16)
        data = p.decode(p.envelope(p.NODE_STATUS, payload))
        self.assertEqual(data["node_boot_id"], 17)
        self.assertEqual(data["baud"], 500000)
        self.assertEqual(data["resync_bytes"], 16)
        with self.assertRaises(ValueError):
            p.decode(p.envelope(p.NODE_STATUS, payload[:30]))

    def test_ble_diagnostics_and_ack(self):
        raw = p.BLE_DIAG.pack(1, 0, 2, 2, 247, 0, 123, 4, 100, 2, 1, 1, 3, 0)
        m = p.decode(p.envelope(p.BLE_DIAGNOSTICS, raw))
        self.assertEqual((m["role"], m["link"], m["source"], m["mtu"]),
                         ("radar", "subscribed", "synthetic", 247))
        self.assertEqual(m["node_seq_gaps"], 2)
        self.assertEqual(m["node_duplicates"], 1)
        for raw in (raw[:-1], bytes([2]) + raw[1:], raw[:2] + bytes([3]) + raw[3:]):
            with self.assertRaises(ValueError):
                p.decode(p.envelope(p.BLE_DIAGNOSTICS, raw))
        self.assertEqual(p.decode(p.envelope(p.LIGHT_ACK, b"\xff\xff\x00"))["command_seq"], 65535)
        with self.assertRaises(ValueError):
            p.decode(p.envelope(p.LIGHT_ACK, b"\x00\x00\x04"))


if __name__ == "__main__":
    unittest.main()
