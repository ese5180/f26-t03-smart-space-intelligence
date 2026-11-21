"""Watch a moment from History, Alerts: the recording that holds it plays from half a minute before, with the ten
minutes before that run through at once for the rules (UI review, 11/21)."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from s2i_hub.api import create_app
from s2i_hub.hub import Config, Hub
from s2i_hub.sources import replay


class Sink:
    def __init__(self):
        self.packets = []

    def on_connection(self, *args, **kwargs):
        pass

    def on_packet(self, gateway, packet, t_ms):
        self.packets.append(t_ms)


class FromAMoment(unittest.IsolatedAsyncioTestCase):
    async def test_only_the_lead_plays_at_its_own_speed_after_the_history_runs_at_once(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "gw-1-20261121T000000Z.jsonl")
            path.write_text("".join(json.dumps({"frame": i, "targets": []}) + "\n" for i in range(100)), encoding="utf-8")
            sink, slept = Sink(), []
            real_sleep = asyncio.sleep

            async def sleep(seconds):
                slept.append(seconds)
                await real_sleep(0)

            with mock.patch.object(replay, "LEAD_MS", 1000), mock.patch.object(replay, "HISTORY_MS", 3000), \
                    mock.patch.object(replay, "YIELD_EVERY", 5), mock.patch.object(replay.asyncio, "sleep", sleep):
                await replay.ReplaySource(path, 1, sink, from_ms=6000).run()
            self.assertEqual(sink.packets[0], 2000, "nothing before the history the rules need")
            self.assertEqual(sink.packets[-1], 10_000)
            played = [s for s in slept if s > 0]
            self.assertEqual(len(played), sum(1 for t in sink.packets if t >= 5000), "only from 5 s on at its own pace")


class FindingTheStart(unittest.IsolatedAsyncioTestCase):
    def test_halving_finds_a_line_just_before_the_moment(self):
        """Third review, 11/21: reading a 388 MB recording line by line to the moment held the Hub for 7 s."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "gw-1-x.jsonl")
            path.write_text("".join(json.dumps({"kind": 1, "received_unix_ms": i * 100, "pad": "x" * 200}) + "\n" for i in range(20_000)),
                            encoding="utf-8")
            with mock.patch.object(replay, "SEARCH_DONE_BYTES", 4096):
                offset = replay.offset_before(path, 1_000_000)
            with path.open("rb") as stream:
                stream.seek(offset)
                stream.readline()
                first = json.loads(stream.readline())["received_unix_ms"]
            self.assertLessEqual(first, 1_000_000)
            self.assertGreater(first, 1_000_000 - 50 * 100, "within a few lines of it")
            self.assertEqual(replay.offset_before(path, -5), 0)
            unstamped = Path(folder, "old.jsonl")
            unstamped.write_text(json.dumps({"frame": 1, "targets": []}) + "\n", encoding="utf-8")
            self.assertEqual(replay.offset_before(unstamped, 10), 0)


class PauseAndWhere(unittest.IsolatedAsyncioTestCase):
    def test_the_span_comes_from_the_first_and_last_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "gw-1-x.jsonl")
            path.write_text("".join(json.dumps({"kind": 1, "received_unix_ms": 1000 + i * 100}) + "\n" for i in range(50)) + '{"cut sho',
                            encoding="utf-8")
            self.assertEqual(replay.span_of(path), (1000, 5900), "a last line cut short is passed over")
            self.assertEqual(replay.span_of(Path(folder, "missing.jsonl")), (None, None))

    async def test_paused_it_stays_where_it_is(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "gw-1-20261121T000000Z.jsonl")
            path.write_text("".join(json.dumps({"frame": i, "targets": []}) + "\n" for i in range(40)), encoding="utf-8")
            sink = Sink()
            source = replay.ReplaySource(path, 20, sink)
            task = asyncio.create_task(source.run())
            await asyncio.sleep(.05)
            source.pause(True)
            await asyncio.sleep(.03)
            held = len(sink.packets)
            await asyncio.sleep(.1)
            self.assertEqual(len(sink.packets), held)
            self.assertTrue(source.snapshot()["paused"])
            source.pause(False)
            await asyncio.wait_for(task, 2)
            self.assertEqual(len(sink.packets), 40)
            self.assertEqual(source.snapshot()["at_ms"], 4000)


class FindingTheRecording(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.folder.name), simulate=True))
        records = self.hub.recorder.directory
        records.mkdir(parents=True)
        for name, ended in (("gw-1-20261121T100000Z.jsonl", "20261121T103000Z"), ("gw-1-20261121T110000Z.jsonl", "20261121T120000Z"),
                            ("sim-20261121T110000Z.jsonl", "20261121T120000Z")):
            (records / name).write_text("", encoding="utf-8")
            stamp = replay_ms(ended) / 1000
            os.utime(records / name, (stamp, stamp))
        self.client = TestClient(create_app(self.hub), base_url="http://127.0.0.1")
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.folder.cleanup()

    def test_the_one_that_holds_the_moment(self):
        self.assertEqual(self.hub.recording_at("gw-1", replay_ms("20261121T101500Z")), "gw-1-20261121T100000Z.jsonl")
        self.assertEqual(self.hub.recording_at("gw-1", replay_ms("20261121T113000Z")), "gw-1-20261121T110000Z.jsonl")
        self.assertIsNone(self.hub.recording_at("gw-1", replay_ms("20261121T104500Z")), "between the two")
        self.assertIsNone(self.hub.recording_at("gw-2", replay_ms("20261121T113000Z")))

    def test_watching_a_moment_with_no_recording_says_so(self):
        reply = self.client.post("/api/replay", json={"gateway": "gw-1", "at_ms": replay_ms("20261121T104500Z")})
        self.assertEqual(reply.status_code, 404)
        self.assertEqual(self.client.post("/api/replay", json={"gateway": "gw-1"}).status_code, 422)


def replay_ms(stamp):
    from datetime import datetime, timezone
    return int(datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)


if __name__ == "__main__":
    unittest.main()
