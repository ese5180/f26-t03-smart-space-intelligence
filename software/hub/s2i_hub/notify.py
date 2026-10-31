"""Tell a person outside the room. Nothing leaves this computer until an address is set in Settings, and a message only
says that someone may need help in which room. It never carries positions or recordings (SEC-02)."""
from base64 import b64encode

import httpx

TIMEOUT_S = 5


def header_text(text):
    """HTTP headers are ASCII. Anything else travels in the RFC 2047 form that ntfy reads."""
    if text.isascii():
        return text
    return f"=?UTF-8?B?{b64encode(text.encode('utf-8')).decode('ascii')}?="


async def send(notify, title, message, *, urgent=False):
    """Returns a list of (channel, error or None), one for each channel that is set up."""
    results = []
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        if notify["ntfy_url"]:
            headers = {"Title": header_text(title), "Priority": "urgent" if urgent else "default", "Tags": "warning" if urgent else "bell"}
            results.append(("ntfy", await _post(client, notify["ntfy_url"], content=message.encode("utf-8"), headers=headers)))
        if notify["webhook_url"]:
            body = {"title": title, "message": message, "urgent": urgent}
            results.append(("webhook", await _post(client, notify["webhook_url"], json=body)))
    return results


async def _post(client, url, **request):
    try:
        response = await client.post(url, **request)
        response.raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        return str(error) or type(error).__name__
    return None
