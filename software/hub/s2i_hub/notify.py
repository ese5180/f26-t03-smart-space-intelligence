"""Tell a person outside the room. Nothing leaves this computer until an address is set in Settings, and a message only
says that someone may need help in which room. It never carries positions or recordings (SEC-02)."""
import asyncio
from base64 import b64encode

import httpx

TIMEOUT_S = 5


def header_text(text):
    """HTTP headers are ASCII. Anything else travels in the RFC 2047 form that ntfy reads."""
    if text.isascii():
        return text
    return f"=?UTF-8?B?{b64encode(text.encode('utf-8')).decode('ascii')}?="


async def send(notify, title, message, *, urgent=False, only=None):
    """Returns a list of (channel, error or None), one for each channel that is set up, or of those in only. Both at
    once: one after the other, a slow ntfy held the webhook up by its whole timeout (fifth review, 11/21)."""
    posts = []
    wanted = lambda channel: only is None or channel in only
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        if notify["ntfy_url"] and wanted("ntfy"):
            headers = {"Title": header_text(title), "Priority": "urgent" if urgent else "default", "Tags": "warning" if urgent else "bell"}
            posts.append(("ntfy", _post(client, notify["ntfy_url"], content=message.encode("utf-8"), headers=headers)))
        if notify["webhook_url"] and wanted("webhook"):
            body = {"title": title, "message": message, "urgent": urgent}
            posts.append(("webhook", _post(client, notify["webhook_url"], json=body)))
        errors = await asyncio.gather(*(post for _, post in posts))
    return [(channel, error) for (channel, _), error in zip(posts, errors)]


async def _post(client, url, **request):
    """None, or what went wrong in words that carry no part of the address: httpx's own words hold the whole URL, and
    an ntfy token in it went into History for good (fifth review, 11/21). Anything at all is caught: an address
    httpx could not even read (idna) stopped the other channel and left no trace."""
    try:
        response = await client.post(url, **request)
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        return f"The server answered {error.response.status_code} {error.response.reason_phrase}".strip()
    except httpx.TimeoutException:
        return "No answer in time"
    except httpx.ConnectError:
        return "Could not connect"
    except Exception as error:   # noqa: BLE001 - one bad address must not stop the other channel
        return f"Could not send ({type(error).__name__})"
    return None
