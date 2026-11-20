"""The wake words: "hi S2I" ("hi S two I", "hi S square I") and "你好小i", and any the user adds in Settings.

Matched on what the recogniser wrote down, which spells the same sounds many ways ("S2I", "s two i", "stoi", "嗨 S
平方 I", "你好小爱"), so each word is matched loosely by its sound, and what follows it is kept: "你好小i，开灯" wakes
the assistant and turns the light on in one breath.
"""
import re

GREETING = r"(hi|hey|high|hai|hello|嗨|嘿|海|哈喽|hallo)"
# "S" is also written 是 or 斯, and before "square" it is often lost: "Hi, square eye", "嗨，是Square I" (11/19 test)
S2I = (GREETING + r"\s*(s|es|ess|是|斯|艾斯|爱死|埃斯)\s*(2|two|to|too|tu|二|兔|square|squared|平方|方)\s*(i|eye|ai|ay|爱|艾|哎)\b|" +
       GREETING + r"\s*(s|是|斯)?\s*(square|squared|平方)\s*(i|eye|ai|ay|爱|艾|哎)\b|" +
       GREETING + r"\s*(stoi|stwoi|stooi|stewie|stuey|stowey|s2i|s²i|sti)\b")
XIAO_I = r"(你好|您好|嗨|哈喽)\s*(小|晓|筱)\s*(i|eye|ai|爱|艾|一|衣|伊|依|医|姨|亿|艺|意|易|益|宜|爷)"
# The recogniser sometimes splits "hi S two I" at the pause: "Hi." then "S two I." The name alone, as a whole sentence,
# wakes it too.
NAME_ALONE = re.compile(r"(s|es|是|斯)?\s*(2|two|to|too|square|squared|平方)\s*(i|eye|ai|爱|艾)|s2i|stoi|stwoi", re.I)
DEFAULTS = ("hi S2I", "hi S square I", "你好小i")
BUILT_IN = re.compile(S2I + "|" + XIAO_I, re.I)


def _plain(text):
    text = (text or "").lower().replace("²", "2")
    text = re.sub(r"[,.!?;:，。！？；：、~～…\"'“”‘’()（）-]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _loose(word):
    """A pattern for a word the user added: its letters in order, any spacing or punctuation between."""
    letters = [re.escape(c) for c in _plain(word) if not c.isspace()]
    return r"\s*".join(letters)


LEADING_GREETING = re.compile(r"^\s*" + GREETING + r"[\s,，、]*|^\s*(你好|您好|哈喽)[\s,，、]*", re.I)
FIRST_CLAUSE = re.compile(r"^([^,，。.!！?？]{0,8})[,，。.!！?？]\s*")


def after_wake_word(text):
    """What follows a wake word the keyword spotter heard but the recogniser wrote down otherwise ("你好，小安。",
    "嗨，I two I，开灯"): the greeting and the short clause after it are the wake word."""
    plain = (text or "").strip()
    greeting = LEADING_GREETING.match(plain)
    if greeting:
        plain = plain[greeting.end():]
        clause = FIRST_CLAUSE.match(plain)
        plain = plain[clause.end():] if clause else ("" if len(plain) <= 8 else plain)
    return _plain(plain)


def find(text, extra=()):
    """Returns (woke, the rest of the sentence after the wake word)."""
    plain = _plain(text)
    if NAME_ALONE.fullmatch(plain.replace(" ", "")) or NAME_ALONE.fullmatch(plain):
        return True, ""
    patterns = [BUILT_IN] + [re.compile(_loose(word), re.I) for word in extra if word and word not in DEFAULTS]
    for pattern in patterns:
        match = pattern.search(plain)
        if match:
            return True, plain[match.end():].strip()
    return False, plain
