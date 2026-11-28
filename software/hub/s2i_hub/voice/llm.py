"""A local language model for sentences the rules cannot place (understand.py), through LM Studio's OpenAI-style API
on this computer. Nothing leaves the computer. When it is off, slow or answers nonsense, the sentence is "unclear"."""
import json

import httpx

from . import understand as U

TIMEOUT_S = 8.0   # for a sentence, once the model is loaded and warmed (the user, 11/25: 4 s, and it timed out cold)
WARM_TIMEOUT_S = 60   # the first request after loading builds the model's graphs, and is not timed as a sentence
EFFECTS = ["static", "breathe", "blink", "spectrum", "wave", "chase", "twinkle", "follow"]
SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": [U.FINE, U.HELP, U.LIGHT, U.STOP, U.UNCLEAR, U.NONE]},
        "light": {"type": "object", "properties": {
            "on": {"type": ["boolean", "null"]},
            "color": {"type": ["array", "null"], "items": {"type": "integer", "minimum": 0, "maximum": 255}},
            "brightness": {"type": ["integer", "null"], "minimum": 1, "maximum": 100},
            "effect": {"type": ["string", "null"], "enum": EFFECTS + [None]}}},
    },
    # light required as well, its parts each nullable: with intent alone required, a model held to the schema stopped
    # after it, and a light asked for came with no colour, brightness or effect (llama-server, 11/23)
    "required": ["intent", "light"],
}
PROMPT = """You read one sentence that someone said out loud in their room, in any language, and say what it asks of the
room's assistant. Reply with JSON only.
intent:
- "help": they are hurt, in pain, cannot get up, feel unwell, or ask for help or for someone to come.
- "fine": they clearly say they are all right or need no help, or that the alarm can go off because nothing is wrong ("turn
  off the alarm", "false alarm", "it's only a test"). A bare "好", "ok" or "嗯" could answer either question: "unclear".
  Never guess "fine"; if in doubt it is "unclear".
- "light": they ask to change the light strip (on, off, a colour, brighter, dimmer, an effect).
- "stop": they ask the assistant to stop talking or stop the sound.
- "unclear": it may be an answer but you cannot tell which.
- "none": it is not meant for the assistant at all.
If both pain or help and fine are said, it is "help".
The sentence was written down by speech recognition and may have words misheard; take what they most likely said (in
Chinese "我没事" can come out as "我没是", "我美食" or "我没似").
{context}"""
ASKING = ("The assistant has just asked them: are you all right, do you need help? Someone may be on the floor, and an "
          "alarm may be sounding; this may be their answer.")
AWAKE = "They have just called the assistant by name, so the sentence is meant for it."


async def ask(text, url, model, asking=False, client=None, timeout=TIMEOUT_S):
    """The meaning of text, or Meaning("unclear") if the model cannot say."""
    context = ASKING if asking else AWAKE
    # reasoning_effort "none": Qwen3.5 thinks by default, which took 3 to 9 s and left no answer within max_tokens;
    # LM Studio ignores chat_template_kwargs and /no_think (tried 11/19), but honours this
    body = {"model": model, "temperature": 0, "max_tokens": 120, "reasoning_effort": "none",
            "messages": [{"role": "system", "content": PROMPT.format(context=context)}, {"role": "user", "content": text}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "meaning", "schema": SCHEMA}}}
    own = client is None
    client = client or httpx.AsyncClient(timeout=timeout)
    try:
        reply = await client.post(url.rstrip("/") + "/chat/completions", json=body)
        reply.raise_for_status()
        answer = json.loads(reply.json()["choices"][0]["message"]["content"])
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError):
        return U.Meaning(U.UNCLEAR, source="llm-failed")
    finally:
        if own:
            await client.aclose()
    intent = answer.get("intent") if isinstance(answer, dict) else None
    if intent not in (U.FINE, U.HELP, U.LIGHT, U.STOP, U.UNCLEAR, U.NONE):
        return U.Meaning(U.UNCLEAR, source="llm-failed")
    light = {}
    if intent == U.LIGHT and isinstance(answer.get("light"), dict):
        given = answer["light"]
        if isinstance(given.get("on"), bool):
            light["on"] = given["on"]
        colour = given.get("color")
        if isinstance(colour, list) and len(colour) == 3 and all(isinstance(c, int) and 0 <= c <= 255 for c in colour):
            light["color"] = colour
        if isinstance(given.get("brightness"), int) and 1 <= given["brightness"] <= 100:
            light["brightness"] = given["brightness"]
        if given.get("effect") in EFFECTS:
            light["effect"] = given["effect"]
        if light and "on" not in light:
            light["on"] = True
        if not light:
            intent = U.UNCLEAR
    return U.Meaning(intent, light, source="llm")


async def warm(url, model, client=None):
    """One short request, its answer not used, so that the next one is not the first after loading: on Vulkan the
    first built its graphs and took 5 to 8 s, past the time a sentence is given (the user, 11/25: warm it first,
    then time it). Returns whether it answered."""
    body = {"model": model, "temperature": 0, "max_tokens": 1, "reasoning_effort": "none",
            "messages": [{"role": "user", "content": "hi"}]}
    own = client is None
    client = client or httpx.AsyncClient(timeout=WARM_TIMEOUT_S)
    try:
        reply = await client.post(url.rstrip("/") + "/chat/completions", json=body)
        return reply.status_code == 200
    except httpx.HTTPError:
        return False
    finally:
        if own:
            await client.aclose()


async def available(url, client=None):
    own = client is None
    client = client or httpx.AsyncClient(timeout=2.0)
    try:
        reply = await client.get(url.rstrip("/") + "/models")
        return [m["id"] for m in reply.json().get("data", [])] if reply.status_code == 200 else []
    except (httpx.HTTPError, ValueError, KeyError):
        return []
    finally:
        if own:
            await client.aclose()
