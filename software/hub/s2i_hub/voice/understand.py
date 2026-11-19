"""What a sentence means, in any of the languages the recogniser hears: fine, help, a light command, stop, or nothing.

Rules come first: they are instant and never invent anything. A call for help wins over everything else in the
sentence, since "I'm fine, it just hurts" is not fine. A help word that is negated ("不需要帮忙", "not hurt") is taken
out before the rest is read. What the rules cannot place is handed to a local language model when one is set up
(llm.py); what neither can place is "unclear", which the assistant answers by asking again, and which never cancels
anything.
"""
from dataclasses import dataclass, field
import re

FINE, HELP, LIGHT, STOP, YES, NO, UNCLEAR, NONE = "fine", "help", "light", "stop", "yes", "no", "unclear", "none"

# A call for help in any context, even with nobody asked about.
CALLS = re.compile(r"救命|救救我|快来人|叫救护车|打120|help me|call (an )?ambulance|call 911|call 999|emergency|"
                   r"助けて|살려|도와주세요|도와줘|socorro|ayuda|au secours|hilfe", re.I)
# Help words that are negated mean the opposite, and are taken out first.
NEGATED = re.compile(r"不(需要|用|要)(人)?(帮助|帮忙|帮|救)|不(疼|痛)|没(有)?(受伤|摔(倒|伤)?|事)|"
                     r"(don'?t|do not|doesn'?t) need (any )?help|no help|not hurt|no pain|(doesn'?t|does not) hurt|"
                     r"痛くない|안 아파|no me duele|pas mal", re.I)
# Having fallen is not on its own a call for help: "我摔了一下，没事" is an answer, and the radar already knows they are down.
HELP_WORDS = re.compile(r"帮(帮)?我|需要(帮助|帮忙|人)|要(帮助|帮忙)|快来|叫人|(好|很|有点)?(痛|疼)|起不来|起不了|爬不起来|动不了|"
                        r"受伤|摔伤|不舒服|头晕|流血|喘不过气|"
                        r"\bhelp\b|\bhurt|\bpain|can'?t (get|stand) up|cannot (get|stand) up|injured|bleeding|dizzy|"
                        r"痛い|起きられない|아파|일어날 수 없|好痛|起唔到身|唔舒服|me duele|no puedo levantarme|j'?ai mal", re.I)
FINE_WORDS = re.compile(r"没事|没关系|不要紧|没问题|我很好|我挺好|还好|挺好|好着呢|不用(了|管|担心)?|不需要|别担心|放心|"
                        r"我?(自己)?(能|可以)?起来(了)?|我在(休息|躺着|看)|"
                        r"i'?m (fine|ok|okay|alright|all right|good)|i am (fine|ok|okay|alright|all right|good)|"
                        r"no,? thanks|no need|all good|it'?s (ok|okay|fine)|never ?mind|nothing wrong|"
                        r"大丈夫|だいじょうぶ|平気|問題ない|괜찮|冇事|冇嘢|唔使|唔洗|冇問題|"
                        r"estoy bien|todo bien|no necesito|ça va|je vais bien|pas besoin|mir geht'?s gut|alles gut", re.I)
# "好" and "ok" are left out: after "are you all right? do you need help?" they could answer either question.
YES_WORDS = re.compile(r"^(是|是的|对|对的|要|需要|yes|yeah|yep|yup|please|はい|네|예|sí|si|oui|ja)$", re.I)
NO_WORDS = re.compile(r"^(不|不是|不要|不用|不需要|没有|no|nope|nah|not really|いいえ|아니|아니요|no gracias|non|nein)$", re.I)
STOP_WORDS = re.compile(r"^(停|停下|停止|别响了|别说了|安静|闭嘴|关掉声音|stop|quiet|be quiet|shut up|enough|やめて|그만|basta)$", re.I)

LIGHT_OFF = re.compile(r"关灯|把灯关|关掉灯|灯关|灯熄|熄灯|lights? off|turn (off|out) the lights?|switch off the lights?|"
                       r"電気を消|불 꺼|apaga la luz|éteins", re.I)
LIGHT_ON = re.compile(r"开灯|把灯(打)?开|打开灯|灯开|亮灯|lights? on|turn on the lights?|switch on the lights?|"
                      r"電気をつけ|불 켜|enciende la luz|allume", re.I)
LIGHT_WORD = re.compile(r"灯|光|light|lamp|電気|불|luz|lumière", re.I)
COLOURS = [
    (r"红|red|赤|빨간|rojo|rouge", (255, 0, 0)), (r"橙|橘|orange|오렌지|naranja", (255, 110, 0)),
    (r"黄|yellow|黄色|노란|amarillo|jaune", (255, 200, 0)), (r"绿|green|緑|초록|verde|vert", (0, 255, 0)),
    (r"青|cyan|청록", (0, 220, 220)), (r"蓝|blue|青い|파란|azul|bleu", (0, 60, 255)),
    (r"紫|purple|violet|보라|morado", (150, 0, 255)), (r"粉|pink|ピンク|분홍|rosa|rose", (255, 60, 150)),
    (r"暖(白|光|色|黄)?|warm", (255, 170, 90)), (r"冷(白|光)|cool white", (200, 220, 255)),
    (r"白|white|白い|흰|blanco|blanc", (255, 255, 255)),
]
EFFECTS = [
    (r"呼吸|breath", "breathe"), (r"彩虹|rainbow|虹", "wave"), (r"七彩|变色|渐变|colou?rful|spectrum|cycle", "spectrum"),
    (r"闪烁|一闪|闪|blink|flash", "blink"), (r"跑马|追逐|流水|chase|running", "chase"), (r"星星|星光|twinkle|stars?", "twinkle"),
    (r"跟着我|跟随|follow( me)?", "follow"), (r"常亮|不要动|不闪|steady|static|still", "static"),
]
BRIGHTER = re.compile(r"亮一点|亮点|调亮|更亮|再亮|brighter|turn (it )?up|more light", re.I)
DIMMER = re.compile(r"暗一点|暗点|调暗|更暗|再暗|dimmer|dim |turn (it )?down|less light", re.I)
BRIGHTEST = re.compile(r"最亮|全亮|maximum|full brightness|as bright", re.I)
DIMMEST = re.compile(r"最暗|一点点亮|夜灯|night ?light|dimmest", re.I)
LEVEL = re.compile(r"(亮度|brightness)\D{0,6}(\d{1,3})")
PUNCTUATION = re.compile(r"[\s,.!?;:，。！？；：、~～…\"“”()（）]+")   # apostrophes stay: "I'm"


@dataclass
class Meaning:
    kind: str
    light: dict = field(default_factory=dict)
    source: str = "rules"


def clean(text):
    return PUNCTUATION.sub(" ", (text or "").replace("’", "'").replace("‘", "'")).strip().lower()


def light_change(text):
    """The change a sentence asks of the strip, or {} if it asks none."""
    change = {}
    if LIGHT_OFF.search(text):
        return {"on": False}
    if LIGHT_ON.search(text):
        change["on"] = True
    for pattern, effect in EFFECTS:
        if re.search(pattern, text, re.I) and (LIGHT_WORD.search(text) or effect in ("follow", "breathe", "wave", "twinkle")):
            change["effect"] = effect
            break
    for pattern, colour in COLOURS:
        if re.search(pattern, text, re.I) and (LIGHT_WORD.search(text) or change or re.search(r"调成|变成|换成|改成|make it|turn it", text, re.I)):
            change["color"] = list(colour)
            break
    level = LEVEL.search(text)
    if level:
        change["brightness"] = max(1, min(100, int(level.group(2))))
    elif BRIGHTEST.search(text):
        change["brightness"] = 100
    elif DIMMEST.search(text):
        change["brightness"] = 10
    elif BRIGHTER.search(text):
        change["brighter"] = 20
    elif DIMMER.search(text):
        change["brighter"] = -20
    if change and "on" not in change:
        change["on"] = True   # asking for a colour or a brightness means the light should be on
    return change


def by_rules(text, asking=False):
    """asking: the Hub has just asked whether they need help, so a bare yes or no answers that."""
    said = clean(text)
    if not said:
        return Meaning(NONE)
    if CALLS.search(said):
        return Meaning(HELP)
    rest = NEGATED.sub(" ", said)
    negated = rest != said
    if HELP_WORDS.search(rest):
        return Meaning(HELP)
    if negated or FINE_WORDS.search(said):
        return Meaning(FINE)
    if STOP_WORDS.match(said):
        return Meaning(STOP)
    if asking and YES_WORDS.match(said):
        return Meaning(HELP)
    if asking and NO_WORDS.match(said):
        return Meaning(FINE)
    change = light_change(said)
    if change:
        return Meaning(LIGHT, change)
    return Meaning(UNCLEAR if asking else NONE)
