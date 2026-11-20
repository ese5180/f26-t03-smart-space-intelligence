"""What the assistant makes of a request once it has been called by name: the local language model (LM Studio)
reads it with what the Hub knows about the room right now, and answers with what to do and what to say, in the
language it was asked in. The rules (understand.py) come first for help and for the plain light commands; this is for
everything else: other ways of asking for the light, the room's services, questions about the room or the time, and
small talk. It never decides that someone is fine or needs help: that stays with the rules and the care rules."""
import json

import httpx

from .llm import EFFECTS, TIMEOUT_S

# Every field is required, null when not asked for: with optional fields the model said it had done things it left out.
COLOURS = {"red": [255, 0, 0], "orange": [255, 110, 0], "yellow": [255, 200, 0], "green": [0, 255, 0],
           "cyan": [0, 220, 220], "blue": [0, 60, 255], "purple": [150, 0, 255], "pink": [255, 60, 150],
           "warm white": [255, 170, 90], "candle": [255, 110, 25], "cool white": [200, 220, 255], "white": [255, 255, 255]}
NULLABLE_BOOL = {"type": ["boolean", "null"]}
SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": ["light", "room", "help", "stop", "chat", "unclear"]},
        "light_on": NULLABLE_BOOL,
        "color": {"type": ["string", "null"], "enum": list(COLOURS) + [None]},
        "brightness": {"type": ["integer", "null"], "minimum": 1, "maximum": 100},
        "brighter": {"type": ["string", "null"], "enum": ["up", "down", None]},
        "effect": {"type": ["string", "null"], "enum": EFFECTS + [None]},
        "do_not_disturb": NULLABLE_BOOL,
        "make_up_room": NULLABLE_BOOL,
        "say": {"type": "string", "maxLength": 160},
    },
    "required": ["intent", "light_on", "color", "brightness", "brighter", "effect", "do_not_disturb", "make_up_room", "say"],
}
PROMPT = """You are 小i (S2I), the voice assistant of a room in a care home or hotel. Someone in the room has just called
you by name and said the sentence below. Answer with JSON only.

What you can do:
- "light": change the room's LED strip, filling in what they asked and null for the rest: light_on, color (one of the
  names given; "cosy" or "warm" is warm white, "for sleeping" is candle), brightness 1-100, brighter ("up" or "down"),
  effect (static, breathe, blink, spectrum = colour cycle, wave = rainbow, chase, twinkle = stars, follow = a glow
  that follows them). Going to sleep: candle colour, brightness 10.
- "room": do_not_disturb (true or false) or make_up_room (true asks housekeeping to clean the room).
- "help": they are hurt, unwell, have fallen or want someone to come. Staff will be told at once.
- "stop": they want you to stop talking or stop a sound.
- "chat": anything else: a question about the room, the time or the date, or ordinary small talk. Answer it from the
  facts below or common knowledge. Never make up facts about the room that are not below. You cannot browse, call
  people other than staff, play music or set alarms; say so kindly if asked.
- "unclear": you cannot tell what they want.

"say" is what you say back, warm and plain, one or two short sentences, no lists, no emoji. Say it in the language
they used; for Cantonese use standard written Chinese; for a language other than Chinese, English, Japanese, Korean,
Spanish, French or German, use English. For light and room, confirm what you did in a few words, and only what you
filled in.

Facts about the room right now:
{facts}"""


def facts(now_text, room_name, people, occupancy, light, guest, care):
    """The room as the Hub sees it, in short lines for the prompt."""
    lines = [f"- Local time: {now_text}", f"- Room: {room_name}"]
    if people is not None:
        lines.append(f"- The radar sees {people} {'person' if people == 1 else 'people'} in the room now")
    if occupancy:
        lines.append(f"- The room looks {occupancy}")
    if light:
        state = "off" if not light.get("on") else f"on, {light.get('effect')}, colour {light.get('color')}, brightness {light.get('brightness')}%"
        lines.append(f"- Light strip: {state}{'' if light.get('online') else ' (the strip is not connected right now)'}")
    if guest:
        lines.append(f"- Do not disturb: {'on' if guest.get('do_not_disturb') else 'off'}; housekeeping asked for: "
                     f"{'yes' if guest.get('make_up_room') else 'no'}")
    if care:
        lines.append(f"- The Hub is {care} someone in the room")
    return "\n".join(lines)


async def think(text, url, model, room_facts, client=None):
    """The model's answer as a dict with intent, light, room and say, or None if it could not give one."""
    body = {"model": model, "temperature": .3, "max_tokens": 200, "reasoning_effort": "none",
            "messages": [{"role": "system", "content": PROMPT.format(facts=room_facts)}, {"role": "user", "content": text}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": SCHEMA}}}
    own = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT_S)
    try:
        reply = await client.post(url.rstrip("/") + "/chat/completions", json=body)
        reply.raise_for_status()
        answer = json.loads(reply.json()["choices"][0]["message"]["content"])
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError):
        return None
    finally:
        if own:
            await client.aclose()
    if not isinstance(answer, dict) or answer.get("intent") not in SCHEMA["properties"]["intent"]["enum"]:
        return None
    light = {}
    if isinstance(answer.get("light_on"), bool):
        light["on"] = answer["light_on"]
    if answer.get("color") in COLOURS:
        light["color"] = list(COLOURS[answer["color"]])
    if isinstance(answer.get("brightness"), int) and 1 <= answer["brightness"] <= 100:
        light["brightness"] = answer["brightness"]
    if answer.get("brighter") in ("up", "down"):
        light["brighter"] = 20 if answer["brighter"] == "up" else -20
    if answer.get("effect") in EFFECTS:
        light["effect"] = answer["effect"]
    if light and "on" not in light:
        light["on"] = True
    room = {key: answer[key] for key in ("do_not_disturb", "make_up_room") if isinstance(answer.get(key), bool)}
    intent = answer["intent"]
    if intent == "light" and not light:
        intent = "unclear"
    if intent == "room" and not room:
        intent = "unclear"
    say = answer.get("say") if isinstance(answer.get("say"), str) else ""
    return {"intent": intent, "light": light, "room": room, "say": say.strip()[:160]}
