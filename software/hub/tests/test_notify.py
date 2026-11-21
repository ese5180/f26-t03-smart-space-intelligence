"""Messages to staff (fifth review, 11/21): an address httpx cannot read stops nothing, and no error carries a token."""
import asyncio
import unittest
from unittest import mock

import httpx

from s2i_hub import notify

SETTINGS = {"ntfy_url": "https://user:tk_SECRET123@ntfy.example/room9?auth=SECRETAUTH", "webhook_url": "https://hooks.example/s2i",
            "practice": True}


def client_with(handler):
    real = httpx.AsyncClient
    return mock.patch.object(notify.httpx, "AsyncClient", lambda **kwargs: real(transport=httpx.MockTransport(handler), **kwargs))


class Sending(unittest.TestCase):
    def test_no_error_carries_any_part_of_the_address(self):
        with client_with(lambda request: httpx.Response(403)):
            results = asyncio.run(notify.send(SETTINGS, "t", "m", urgent=True))
        self.assertEqual([channel for channel, _ in results], ["ntfy", "webhook"])
        for _, error in results:
            self.assertIn("403", error)
            for secret in ("SECRET", "tk_", "user", "ntfy.example", "hooks.example"):
                self.assertNotIn(secret, error)

    def test_an_address_httpx_cannot_read_stops_neither_channel(self):
        seen = []

        def handler(request):
            seen.append(request.url.host)
            return httpx.Response(200)

        with client_with(handler):
            results = asyncio.run(notify.send({**SETTINGS, "ntfy_url": "https://xn--/x"}, "t", "m"))
        self.assertTrue(results[0][1].startswith("Could not send"))
        self.assertEqual(results[1], ("webhook", None))
        self.assertEqual(seen, ["hooks.example"])


if __name__ == "__main__":
    unittest.main()
