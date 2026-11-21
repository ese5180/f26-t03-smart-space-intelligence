"""The link to a gateway starts again after any fault (fifth review, 11/21: one outside a session ended it for good)."""
import asyncio
import unittest
from unittest import mock

from s2i_hub.sources import gateway as gateway_source
from s2i_hub.sources.gateway import GatewaySource


class StartsAgain(unittest.IsolatedAsyncioTestCase):
    async def test_a_fault_outside_a_session_is_logged_and_the_loop_goes_on(self):
        source = GatewaySource("gw-1", "192.0.2.1", 7402, mock.Mock())
        calls = []

        async def connect_forever():
            calls.append(True)
            if len(calls) == 1:
                raise OSError("database or disk is full")
            await asyncio.sleep(3600)

        with mock.patch.object(source, "_connect_forever", connect_forever), mock.patch.object(gateway_source, "RETRY_S", 0), \
                self.assertLogs(gateway_source.log, "ERROR"):
            task = asyncio.create_task(source.run())
            for _ in range(50):
                await asyncio.sleep(.01)
                if len(calls) == 2:
                    break
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
