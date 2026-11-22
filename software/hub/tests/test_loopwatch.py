"""A stalled event loop says where (s2i_hub/loopwatch.py)."""
import asyncio
import io
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.loopwatch import LoopWatch


def load_models_by_mistake():
    time.sleep(.8)   # a blocking call on the Hub's thread


class Stalls(unittest.IsolatedAsyncioTestCase):
    async def test_a_stall_says_where_and_how_long(self):
        out = io.StringIO()
        watch = LoopWatch(out=out, stall_s=.4)
        task = asyncio.create_task(watch.run())
        await asyncio.sleep(.3)
        load_models_by_mistake()
        await asyncio.sleep(.6)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        text = out.getvalue()
        self.assertIn("has not run for", text)
        self.assertIn("load_models_by_mistake", text, "the stack of the Hub's thread at the time")
        self.assertIn("ran again after", text)
        self.assertEqual(len(watch.stalls), 1)
        self.assertGreater(watch.stalls[0][1], .6)

    async def test_a_loop_that_runs_says_nothing(self):
        out = io.StringIO()
        watch = LoopWatch(out=out, stall_s=.4)
        task = asyncio.create_task(watch.run())
        await asyncio.sleep(1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
