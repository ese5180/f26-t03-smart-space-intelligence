import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import protocol as p


class ProtocolTests(unittest.TestCase):
    def test_split_and_combined_reads(self):
        raw = p.encode_targets({"frame": 7, "targets": [{"id": i} for i in range(12)]}, seq=65535)
        wire = p.envelope(p.HELLO) + p.envelope(p.TARGETS, raw, boot_id=123, seq=4)
        for step in (1, 7, 20, 64, len(wire)):
            decoder = p.StreamDecoder()
            got = []
            for i in range(0, len(wire), step):
                got.extend(decoder.feed(wire[i:i + step]))
            self.assertEqual(len(got), 2)
            self.assertEqual(got[1]["frame"], 7)
            self.assertEqual(len(got[1]["targets"]), 12)
            self.assertFalse(decoder.buffer)

    def test_bad_header_raises_and_bad_payload_keeps_the_stream(self):
        with self.assertRaises(ValueError):
            p.StreamDecoder().feed(b"BAD!" + p.envelope(p.HELLO)[4:])
        decoder = p.StreamDecoder()
        got = decoder.feed(p.envelope(p.GATEWAY_STATUS, bytes(3)) + p.envelope(p.HELLO))
        self.assertIn("invalid", got[0])
        self.assertEqual(got[1]["kind"], p.HELLO)

    def test_unknown_kind_does_not_break_the_session(self):
        got = p.StreamDecoder().feed(p.envelope(77, b"new") + p.envelope(p.HELLO))
        self.assertTrue(got[0]["unknown"])
        self.assertEqual(got[1]["kind"], p.HELLO)

    def test_light_command_round_trip(self):
        packet = p.envelope(p.LIGHT_COMMAND, p.encode_light_command(70000, 0b1010, 100, 255, 0, 7))
        decoded = p.decode(packet)
        self.assertEqual((decoded["command_seq"], decoded["mask"], decoded["brightness"], decoded["blue"]), (70000 & 0xFFFF, 0b1010, 100, 7))

    def test_light_command_values_are_checked(self):
        for args in ((1, 0b10000, 50, 1, 1, 1), (1, 1, 101, 1, 1, 1), (1, 1, 50, 256, 1, 1), (1, -1, 50, 1, 1, 1)):
            with self.assertRaises(ValueError):
                p.encode_light_command(*args)

    def test_light_effect_round_trip(self):
        payload = p.encode_light_effect(70001, "chase", 0b0110, 80, (1, 2, 3), (4, 5, 6), 200, 9)
        self.assertEqual(len(payload), 13)
        got = p.decode(p.envelope(p.LIGHT_COMMAND, payload))
        self.assertEqual({key: got[key] for key in ("command_seq", "effect", "mask", "brightness", "red", "green", "blue",
                                                    "red2", "green2", "blue2", "speed", "param")},
                         {"command_seq": 70001 & 0xFFFF, "effect": "chase", "mask": 0b0110, "brightness": 80, "red": 1,
                          "green": 2, "blue": 3, "red2": 4, "green2": 5, "blue2": 6, "speed": 200, "param": 9})
        self.assertEqual(p.decode(p.envelope(p.LIGHT_COMMAND, p.encode_light_command(1, 1, 1, 1, 1, 1)))["effect"], "static")

    def test_light_effect_values_are_checked(self):
        good = dict(seq=1, effect="wave", mask=1, brightness=50, colour=(1, 1, 1), colour2=(0, 0, 0), speed=10, param=0)
        for change in ({"effect": "follow"}, {"mask": 16}, {"brightness": 101}, {"colour": (256, 0, 0)}, {"colour2": (0, 0)},
                       {"speed": 256}, {"param": -1}):
            with self.assertRaises(ValueError):
                p.encode_light_effect(**{**good, **change})
        unknown = bytearray(p.encode_light_effect(**good))
        unknown[2] = len(p.LIGHT_EFFECTS)
        with self.assertRaises(ValueError):
            p.decode(p.envelope(p.LIGHT_COMMAND, bytes(unknown)))

    def test_a_care_event_carries_the_kind_of_concern_and_nothing_else(self):
        payload = p.encode_care_event("alert", "floor", sudden=True)
        self.assertEqual(payload, bytes((1, 2, 1, 1)))
        got = p.decode(p.envelope(p.CARE_EVENT, payload))
        self.assertEqual((got["event"], got["cause"], got["sudden"]), ("alert", "floor", True))
        got = p.decode(p.envelope(p.CARE_EVENT, p.encode_care_event("check", "rest")))
        self.assertEqual((got["event"], got["cause"], got["sudden"]), ("check", "rest", False))

    def test_a_care_event_is_checked(self):
        for args in (("cleared", "floor"), ("alert", "bathroom"), (None, None)):
            with self.assertRaises(ValueError):
                p.encode_care_event(*args)
        for payload in (bytes((2, 1, 1, 0)), bytes((1, 3, 1, 0)), bytes((1, 1, 4, 0)), bytes((1, 1, 1, 2)), bytes((1, 1, 1))):
            self.assertIn("invalid", p.StreamDecoder().feed(p.envelope(p.CARE_EVENT, payload))[0])

    def test_gateway_info_round_trip(self):
        payload = p.encode_gateway_info((0, 2, 1), confirmed=False, build_id=bytes(range(8)))
        self.assertEqual(len(payload), 16)
        got = p.decode(p.envelope(p.GATEWAY_INFO, payload))
        self.assertEqual((got["version"], got["confirmed"]), ("0.2.1", False))
        self.assertEqual(got["build_id"], "0001020304050607")
        key = p.decode(p.envelope(p.BOOT_KEY, p.encode_boot_key(bytes(range(32)))))
        self.assertEqual(key["boot_key"], bytes(range(32)).hex())
        for bad in (bytes([1]) + bytes(31), bytes([2]) + bytes(32)):
            self.assertIn("invalid", p.StreamDecoder().feed(p.envelope(p.BOOT_KEY, bad))[0])
        self.assertTrue(p.decode(p.envelope(p.GATEWAY_INFO, p.encode_gateway_info((1, 0, 0), confirmed=True)))["confirmed"])
        for bad in (payload[:-1], bytes([2]) + payload[1:]):
            with self.assertRaises(ValueError):
                p.decode(p.envelope(p.GATEWAY_INFO, bad))

    def test_targets_keep_signs_and_reject_duplicates(self):
        frame = {"frame": 9, "targets": [{"id": 3, "x_mm": -1200, "y_mm": 2400}, {"id": 7, "vx_mm_s": -5}]}
        got = p.decode(p.envelope(p.TARGETS, p.encode_targets(frame, seq=1, source=0)))
        self.assertEqual(got["source"], "live_radar")
        self.assertEqual(got["targets"][0]["x_mm"], -1200)
        with self.assertRaises(ValueError):
            p.encode_targets({"frame": 1, "targets": [{"id": 2}, {"id": 2}]}, seq=0)

    def test_status_diagnostics_and_ack(self):
        status = p.STATUS.pack(1, 0, 17, 1000, 294, 0, 0, 2, 500000, 0, 16)
        self.assertEqual(p.decode(p.envelope(p.NODE_STATUS, status))["baud"], 500000)
        diag = p.BLE_DIAG.pack(1, 0, 2, 2, 247, 0, 123, 4, 100, 2, 1, 1, 3, 0)
        got = p.decode(p.envelope(p.BLE_DIAGNOSTICS, diag))
        self.assertEqual((got["role"], got["link"], got["source"], got["mtu"]), ("radar", "subscribed", "synthetic", 247))
        self.assertEqual(p.decode(p.envelope(p.LIGHT_ACK, b"\xff\xff\x00"))["command_seq"], 65535)
        with self.assertRaises(ValueError):
            p.decode(p.envelope(p.LIGHT_ACK, b"\x00\x00\x04"))

    def test_a_point_cloud_part_reads_back_in_mm_and_quarter_db(self):
        points = [[-500, 2000, 300, -1000, 40], [250, 1500, -200, 500, 255]]
        got = p.decode(p.envelope(p.POINTS, p.encode_points(77, 1, 3, points)))
        self.assertEqual((got["frame"], got["part"], got["parts"], got["points"]), (77, 1, 3, points))
        self.assertTrue(p.well_formed(got))
        self.assertEqual(p.decode(p.envelope(p.POINTS, p.encode_points(78, 0, 1, [])))["points"], [])

    def test_a_bad_point_cloud_part_is_refused(self):
        good = p.encode_points(1, 0, 1, [[0, 1000, 0, 0, 8]])
        for name, data in {"cut short": good[:-1], "part past the last": p.encode_points(1, 4, 4, []),
                           "too many parts": p.encode_points(1, 0, 5, []), "wrong version": b"\x02" + good[1:],
                           "too many points": p.POINTS_HEADER.pack(1, 1, 0, 1, 30) + bytes(240)}.items():
            with self.assertRaises(ValueError, msg=name):
                p.decode(p.envelope(p.POINTS, data))
        self.assertFalse(p.well_formed({**p.decode(p.envelope(p.POINTS, good)), "points": [[0, 1, 2]]}))

    def test_a_node_status_from_11_2_says_which_radar_profile_and_how_many_points(self):
        status = p.STATUS.pack(1, 0, 17, 1000, 294, 0, 0, 2, 500000, 0, 16) + bytes([1]) + (87).to_bytes(2, "little")
        got = p.decode(p.envelope(p.NODE_STATUS, status))
        self.assertEqual((got["profile"], got["points_peak"], got["baud"]), ("fine", 87, 500000))
        older = p.decode(p.envelope(p.NODE_STATUS, status[:38]))
        self.assertEqual((older["profile"], older["points_peak"]), ("standard", None))
        self.assertEqual(p.decode(p.envelope(p.NODE_STATUS, status + bytes(23)))["points_peak"], 87)   # a later node may say more
        for size in (37, 65):
            with self.assertRaises(ValueError):
                p.decode(p.envelope(p.NODE_STATUS, (status + bytes(30))[:size]))

    def test_a_node_status_from_11_3_carries_the_radars_own_timing(self):
        status = p.STATUS.pack(1, 0, 17, 1000, 294, 0, 0, 2, 500000, 0, 16) + bytes([2]) + (40).to_bytes(2, "little") + p.STATUS_TIMING.pack(30834, 23100)
        got = p.decode(p.envelope(p.NODE_STATUS, status))
        self.assertEqual((got["profile"], got["processing_us"], got["sending_us"]), ("fine-tall", 30834, 23100))
        older = p.decode(p.envelope(p.NODE_STATUS, status[:41]))
        self.assertEqual((older["profile"], older["processing_us"], older["sending_us"]), ("fine-tall", None, None))
        near = status[:38] + bytes([3]) + status[39:]
        self.assertEqual(p.decode(p.envelope(p.NODE_STATUS, near))["profile"], "near-tall")
        self.assertEqual(p.HEIGHT_GRID["near-tall"], p.HEIGHT_GRID["fine-tall"])

    def test_and_its_frame_period(self):
        status = p.STATUS.pack(1, 0, 17, 1000, 294, 0, 0, 2, 500000, 0, 16) + bytes([2]) + (40).to_bytes(2, "little") \
            + p.STATUS_TIMING.pack(42600, 7700) + (66).to_bytes(2, "little")
        self.assertEqual(p.decode(p.envelope(p.NODE_STATUS, status))["frame_ms"], 66)
        self.assertEqual(p.decode(p.envelope(p.NODE_STATUS, status[:49]))["frame_ms"], 100)

    def test_counts_of_frames_keep_their_time(self):
        self.assertEqual([p.frames_at(count, 100 / 66) for count in (1, 2, 6, 10)], [2, 3, 9, 15])
        self.assertEqual([p.frames_at(count, 1.0) for count in (1, 2, 6, 10)], [1, 2, 6, 10])


if __name__ == "__main__":
    unittest.main()
