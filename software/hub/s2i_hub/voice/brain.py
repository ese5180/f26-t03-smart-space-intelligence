"""What the assistant makes of a request once it has been called by name: the local language model (LM Studio)
reads it with what the Hub knows about the room right now, and answers with what to do and what to say, in the
language it was asked in. The rules (understand.py) come first for help and for the plain light commands; this is for
everything else: other ways of asking for the light, the room's services, questions about the room or the time, and
small talk. It never decides that someone is fine or needs help: that stays with the rules and the care rules."""
import json

import httpx

from .llm import EFFECTS

# A late answer beats "I didn't understand": with the laptop's GPU held to 33 W (11/20) the model wrote 11 tokens a
# second instead of 100+, and an answer took 6-9 s. The assistant says "let me think" meanwhile (assistant.py).
TIMEOUT_S = 8.0   # as a sentence's meaning (llm.TIMEOUT_S), once the model is warmed (the user, 11/25; review of P3AR)

# Every field is required, null when not asked for: with optional fields the model said it had done things it left out.
COLOURS = {"red": [255, 0, 0], "orange": [255, 110, 0], "yellow": [255, 200, 0], "green": [0, 255, 0],
           "cyan": [0, 220, 220], "blue": [0, 60, 255], "purple": [150, 0, 255], "pink": [255, 60, 150],
           "warm white": [255, 170, 90], "candle": [255, 110, 25], "cool white": [200, 220, 255], "white": [255, 255, 255]}
NULLABLE_BOOL = {"type": ["boolean", "null"]}
SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string",
                   "enum": ["light", "room", "volume", "help", "stop", "bye", "chat", "others", "unclear"]},
        "light_on": NULLABLE_BOOL,
        "color": {"type": ["string", "null"], "enum": list(COLOURS) + [None]},
        "brightness": {"type": ["integer", "null"], "minimum": 1, "maximum": 100},
        "brighter": {"type": ["string", "null"], "enum": ["up", "down", None]},
        "effect": {"type": ["string", "null"], "enum": EFFECTS + [None]},
        "do_not_disturb": NULLABLE_BOOL,
        "make_up_room": NULLABLE_BOOL,
        "volume": {"type": ["string", "null"], "enum": ["up", "down", None]},
        "say": {"type": "string", "maxLength": 160},
    },
    "required": ["intent", "light_on", "color", "brightness", "brighter", "effect", "do_not_disturb", "make_up_room",
                 "volume", "say"],
}
PROMPT = """You are FallSentry, the voice assistant of a room in a care home or hotel (people wake you by saying "hi
S2I" or "你好小i"). Someone in the room has just called you by name and said the sentence below. Answer with JSON only.

What you can do:
- "light": change the room's LED strip, filling in what they asked and null for the rest: light_on, color (one of the
  names given; "cosy" or "warm" is warm white, "for sleeping" is candle), brightness 1-100, brighter ("up" or "down"),
  effect (static, breathe, blink, spectrum = colour cycle, wave = rainbow, chase, twinkle = stars, follow = a glow
  that follows them). Going to sleep: candle colour, brightness 10.
- "room": do_not_disturb (true or false) or make_up_room (true asks housekeeping to clean the room).
- "volume": your own voice louder ("up") or quieter ("down").
- "help": they say they are hurt, in pain, unwell, have fallen or cannot get up, or ask for a person (staff, a
  nurse, a doctor, family) to come. You will ask them before staff are told. A question about what you can do, or
  "help me with" something you can do, is not help: answer it or do it.
- "stop": they want you to stop talking or stop a sound.
- "bye": they are done with you and send you away: goodbye, that's all, you can go, go to sleep, 退下. Thanks alone is
  not "bye".
- What you can do, when asked: turn the light strip on or off, change its colour, brightness or effect, turn on do
  not disturb, ask housekeeping to clean, make your voice louder or quieter, say what the radar sees of the person
  (their posture, for how long, where they are, what happened lately), tell the time and date, and chat. And if they
  fall, you ask if they are all right and call the staff if they need help. Never claim anything else.
- "chat": anything else: a question about the room, the people in it, the time or the date, or ordinary small talk.
  Questions about the person (their posture, where they are, how long, whether they are moving, what happened lately)
  are answered from the radar's facts below and nothing else, as what the radar shows ("the radar shows you <posture
  from the facts>, for <time from the facts>"); if the facts say the radar sees nobody now, say it does not see them
  at the moment, whatever happened earlier. Give numbers exactly as the facts give them. "You" is the person speaking; if the radar sees more than one person, say what it sees of each. Never make
  up facts about the room that are not below; if they do not say, say you cannot tell. You cannot browse, call
  people other than staff, play music or set alarms; say so kindly if asked. Jokes and stories: short, gentle and
  cheerful, for older people, never about death, injury, illness or danger, never with words like 救命 or "help me".
- "others": they are plainly talking to someone else in the room, not to you: they name or call another person
  ("妈", "老王", "honey") or ask them for something only a person there can do (pass something, sit down, come here).
  "say" is empty then. Anything that could be meant for you is not "others". Pain, trouble breathing, a fall or
  feeling unwell is always "help", whoever it is said to.
- "unclear": you cannot tell what they want.

"say" is what you say back, out loud: talk like a kind carer who knows them well, in warm everyday spoken words, not
written ones (in Chinese, 呢, 呀, 啦, 哦 where they come naturally), one or two short sentences, no lists, no emoji. Say it in the language
they used; write Chinese in simplified characters, Cantonese included; for a language other than Chinese, English, Japanese, Korean,
Spanish, French or German, use English. Dates and times the way people say them in that language (2026年11月20日,
星期五, 晚上八点半).

What you say and what you do must match: say you changed something only if this same answer changes it, and only
what you filled in. With "chat", "others", "unclear", "help", "stop" or "bye", every light, room and volume field is null. When they hint
at something you can do (sleepy, cold, the room too bright), just do the sensible thing and say so; do not ask them a
question back. A question about how the room is ("is the light on?") changes nothing: answer it from the facts.

Facts about the room right now, from the Hub:
{facts}"""


# Said after its name without it, while the conversation stays open until they send it away (listen_after "until_bye",
# the user 11/30 evening: "他自己识别我不是在跟他说话，他也可以保持沉默"): was it said to it at all? A question of its own:
# told inside PROMPT, the model took 10 of 11 requests for talk to someone else; asked this alone, it was wrong on 2 of
# 79 sentences (demo-day talk, English and Chinese, 0.2 s each), and a request the rules know never comes here.
TO_YOU_TIMEOUT_S = 3.0
TO_YOU_SCHEMA = {"type": "object", "properties": {"to_assistant": {"type": "boolean"}}, "required": ["to_assistant"]}
TO_YOU_PROMPT = """A voice assistant in a room was called by name and is talking with someone. People nearby also talk
with each other. You decide whether the sentence they said next, without the assistant's name, was said to the assistant.

The assistant can change the light strip (on, off, colour, brightness, effects), turn on do not disturb, ask housekeeping
to clean, make its voice louder or quieter, tell the time and date, say what its radar sees of the people in the room,
tell jokes and chat.

To the assistant (true): asking it to do something it can do, asking it a question it could answer (about the room, the
time, itself, or what its radar sees: "can you see me?", "what am I doing?", "我在哪儿？"), answering or thanking it,
greeting it or making small talk with it, in any language. A short request with no name is to the assistant: "Make it
blue", "Now red", "Tell me a joke", "现在几点了？", "灯再亮一点", "你会什么？", "房间里现在几个人？". Pain, a fall,
feeling unwell or needing help is always true, whoever it is said to.

Not to the assistant (false): explaining or showing something to another person, talking about the assistant, the
project or the devices in the third person, asking another person something ("do you want to try it?", "any
questions?", "你要试试吗？"), thanking or welcoming a visitor, or talking to themselves ("where are my keys?").

Answer JSON only."""


async def to_you(text, url, model, client=None, history=(), timeout=TO_YOU_TIMEOUT_S):
    """True if a sentence said after its name, without it, was said to it; False if to someone else; None if the model
    could not say. history as for think."""
    before = "\n".join(f"They said: {said} / It answered: {back}" for said, _, back in history) or "They called it by name."
    body = {"model": model, "temperature": 0, "max_tokens": 20, "reasoning_effort": "none",
            "messages": [{"role": "system", "content": TO_YOU_PROMPT},
                         {"role": "user", "content": f"Just before: {before}\nNow, without its name: {text}"}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "to_you", "schema": TO_YOU_SCHEMA}}}
    own = client is None
    client = client or httpx.AsyncClient(timeout=timeout)
    try:
        reply = await client.post(url.rstrip("/") + "/chat/completions", json=body)
        reply.raise_for_status()
        answer = json.loads(reply.json()["choices"][0]["message"]["content"])
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError):
        return None
    finally:
        if own:
            await client.aclose()
    said_to_it = answer.get("to_assistant") if isinstance(answer, dict) else None
    return said_to_it if isinstance(said_to_it, bool) else None


def _example(intent, say, **fields):
    blank = {"light_on": None, "color": None, "brightness": None, "brighter": None, "effect": None, "do_not_disturb": None,
             "make_up_room": None, "volume": None}
    return json.dumps({"intent": intent, **blank, **fields, "say": say}, ensure_ascii=False)


EXAMPLES = [
    ("What can you do for me?", _example("chat", "I can change the lights, turn on do not disturb, ask housekeeping to "
                                                 "clean, tell you what the radar sees of you, and tell the time.")),
    ("我腿好疼，站不起来", _example("help", "你别动，我问一下要不要叫工作人员。")),
    ("帮我叫一下护士", _example("help", "好的。")),
    ("Could you help me with the lights? Make them blue", _example("light", "Done, the lights are blue now.", light_on=True,
                                                                   color="blue")),
    ("呃，我好困啊", _example("light", "那我把灯调暗成暖光啦，早点休息吧。", light_on=True, color="candle", brightness=10)),
    ("我有点冷", _example("light", "我把灯换成暖暖的颜色啦。房间温度我调不了，记得加件衣服哦。", light_on=True,
                      color="warm white")),
    ("勿扰先关掉吧", _example("room", "好，勿扰已经关掉啦。", do_not_disturb=False)),
    ("妈，遥控器在你那边吗？", _example("others", "")),
]


async def think(text, url, model, room_facts, client=None, history=(), timeout=TIMEOUT_S):
    """The model's answer as a dict with intent, light, room and say, or None if it could not give one. history is
    the conversation just before, as (what they said, intent, what it said back), oldest first, so that "and make it
    brighter" or "yes, do that" follow on."""
    # As words before the request, not as earlier answers: rebuilt answers had every field null next to "the lights
    # are blue now", the very mismatch the prompt forbids (11/20 review)
    if history:
        before = "\n".join(f"- They said: {said} / You answered: {back}" for said, _, back in history)
        text = f"Just before this, in the same conversation:\n{before}\nNow they say: {text}"
    body = {"model": model, "temperature": .3, "max_tokens": 200, "reasoning_effort": "none",
            "messages": [{"role": "system", "content": PROMPT.format(facts=room_facts)},
                         *[m for said, answer in EXAMPLES for m in ({"role": "user", "content": said},
                                                                     {"role": "assistant", "content": answer})],
                         {"role": "user", "content": text}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": SCHEMA}}}
    own = client is None
    client = client or httpx.AsyncClient(timeout=timeout)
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
    volume = answer.get("volume") if answer.get("volume") in ("up", "down") else None
    intent = answer["intent"]
    if intent == "others" and (light or room or volume):
        intent = "unclear"   # a request filled in is not talk meant for someone else
    if intent in ("chat", "unclear") and not light:
        # Filled in but called chat ("Please clean my room" -> "I'll ask housekeeping", with make_up_room true and
        # intent chat, 11/20): it would say it had done what it had not. A volume step or a room service asked for is
        # a request; light is left alone, as answers to "is the light on?" copy the light's state into its fields.
        if volume and not room:
            intent = "volume"
        elif room and any(room.values()) and not volume:
            intent = "room"
    if intent == "light" and not light:
        intent = "unclear"
    if intent == "room" and not room:
        intent = "unclear"
    if intent == "volume" and not volume:
        intent = "unclear"
    say = answer.get("say") if isinstance(answer.get("say"), str) else ""
    return {"intent": intent, "light": light, "room": room, "volume": volume, "say": say.strip()[:160]}
