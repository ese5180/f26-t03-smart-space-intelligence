"""What the assistant says, in each language it can speak. A language with no voice yet is answered in the room's own."""

REPLIES = {
    "zh": {
        "ask": "你还好吗？需要帮助吗？没事的话，请说“我没事”。",
        "ask_again": "我没听清。你需要帮助吗？没事的话，请说“我没事”。",
        "fine": "好的，那我就不打扰了。",
        "fine_floor": "好的。你好像还在地上，我会继续看着；如果一直起不来，我会通知工作人员。",
        "fine_told": "好的，我会转告工作人员。他们已经在路上了。",
        "help": "好的，我马上通知工作人员。请别乱动，他们很快就来。",
        "told": "我已经通知工作人员了，请稍等，他们很快就来。",
        "awake": "我在。",
        "ok": "好的。",
        "lights_away": "灯带现在没有连上。",
        "not_understood": "我没听懂，可以再说一遍吗？",
        "test": "你好，我是小i。",
    },
    "en": {
        "ask": "Are you all right? Do you need help? If you're fine, just say I'm fine.",
        "ask_again": "Sorry, I didn't catch that. Do you need help? If you're fine, say I'm fine.",
        "fine": "Okay. Glad you're all right.",
        "fine_floor": "Okay. You still seem to be on the floor, so I'll keep watching, and tell the staff if you don't get up.",
        "fine_told": "Okay, I'll let the staff know. They're already on their way.",
        "help": "Okay, I'm telling the staff now. Try not to move, they'll be here soon.",
        "told": "I've told the staff. Please wait, they're on their way.",
        "awake": "Yes?",
        "ok": "Okay.",
        "lights_away": "The light strip isn't connected right now.",
        "not_understood": "Sorry, I didn't get that. Could you say it again?",
        "test": "Hello, I'm S2I.",
    },
}
LANGUAGES = {"zh": "中文", "en": "English"}
# What the recogniser hears, and the voice used to answer each (a language with no voice of its own borrows one).
HEARD = {"zh": "zh", "yue": "zh", "en": "en", "ja": "en", "ko": "en"}


def reply(key, lang, default="zh"):
    lang = HEARD.get(lang, lang)
    table = REPLIES.get(lang) or REPLIES.get(default) or REPLIES["zh"]
    return table[key], (lang if lang in REPLIES else default if default in REPLIES else "zh")
