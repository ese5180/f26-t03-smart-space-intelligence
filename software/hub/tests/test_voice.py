"""The voice assistant: the node's link, wake words, what sentences mean, the conversation, and its place in the Hub.
The models are not needed: the recogniser and the voice are stood in for."""
import asyncio
import os
import json
from pathlib import Path
import queue
import struct
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.api import create_app
from s2i_hub.hub import Config, Hub
from s2i_hub.settings import DEFAULTS, Settings, merged
from s2i_hub.voice import link as L
import s2i_hub.voice.service as service_mod
from s2i_hub.voice import understand as U
from s2i_hub.voice import wake as W
from s2i_hub.voice.assistant import ANSWER_WAIT_MS, Assistant


def mic_frame(seq, samples, flags=0):
    body = struct.pack("<HHH", seq, len(samples), flags) + struct.pack(f"<{len(samples)}h", *samples)
    return L.MIC_SYNC + body + struct.pack("<H", L.crc16(body))


def status_frame(seq=0, state=0x40 | 0x80 | 1):
    payload = L.STATUS.pack(1, state, 0, 70, 120, 0, 0, 3, 0, 0, 42)
    body = struct.pack("<HH", seq, len(payload)) + payload
    return L.STATUS_SYNC + body + struct.pack("<H", L.crc16(body))


class LinkTests(unittest.TestCase):
    def test_the_crc_is_ccitt_false(self):
        self.assertEqual(L.crc16(b"123456789"), 0x29B1)

    def test_commands_are_framed_as_the_node_reads_them(self):
        frame = L.encode_command(7, L.SOUND, bytes([1, 255]))
        self.assertEqual(frame[:2], b"\x5a\xa5")
        self.assertEqual(struct.unpack_from("<HHH", frame, 2), (7, 2, L.SOUND))
        self.assertEqual(struct.unpack_from("<H", frame, len(frame) - 2)[0], L.crc16(frame[2:-2]))

    def test_microphone_and_status_frames_come_out_whole(self):
        parser = L.Parser()
        data = b"junk" + mic_frame(1, [1, -2, 3], L.MIC_PLAYING) + status_frame()
        frames = []
        for i in range(0, len(data), 5):   # in pieces, as USB delivers them
            frames += parser.feed(data[i:i + 5])
        self.assertEqual([f[0] for f in frames], ["mic", "status"])
        self.assertEqual(struct.unpack("<3h", frames[0][3]), (1, -2, 3))
        self.assertEqual(frames[0][2], L.MIC_PLAYING)
        status = frames[1][2]
        self.assertEqual((status["state"], status["speaker_ok"], status["mic_ok"], status["uptime_s"]), ("speaking", True, True, 42))

    def test_a_damaged_frame_is_skipped_and_the_next_one_kept(self):
        parser = L.Parser()
        bad = bytearray(mic_frame(1, [5, 5]))
        bad[9] ^= 0xFF
        frames = parser.feed(bytes(bad) + mic_frame(2, [6]))
        self.assertEqual([f[1] for f in frames], [2])
        self.assertEqual(parser.bad, 1)

    def test_a_reply_in_parts_plays_each_part_in_order_as_it_comes(self):
        far = []
        link = L.NodeLink(on_far=far.append)
        sent = []
        link.send = lambda kind, payload=b"": sent.append((kind, bytes(payload))) or True
        parts, done = queue.Queue(), threading.Event()
        link.speak_parts(parts, done=done.set)
        parts.put(b"\x01\x00" * 160)
        time.sleep(.5)
        self.assertEqual(sent, [(L.PCM, b"\x01\x00" * 160), (L.END, b"")], "the first part plays without waiting")
        self.assertFalse(done.is_set(), "the reply is not over while a part is still coming")
        parts.put(b"\x02\x00" * 160)
        parts.put(None)
        self.assertTrue(done.wait(2))
        self.assertEqual([kind for kind, _ in sent], [L.PCM, L.END, L.PCM, L.END])
        self.assertEqual(far, [b"\x01\x00" * 160, b"\x02\x00" * 160], "the echo canceller gets what the speaker got")

    def test_speech_in_pieces_is_one_stream(self):
        link = L.NodeLink()
        sent = []
        link.send = lambda kind, payload=b"": sent.append(kind) or True
        parts, done = queue.Queue(), threading.Event()
        link.speak_parts(parts, done=done.set)
        for item in ((b"\x01\x00" * 160, False), (b"\x02\x00" * 160, False), (b"", True), None):
            parts.put(item)
        self.assertTrue(done.wait(2))
        self.assertEqual(sent, [L.PCM, L.PCM, L.END], "no end between the pieces")

    def test_a_reply_is_heard_once_the_node_has_had_time_to_play_it_out(self):
        """B-174 with review P3CV: the node begins a stream once 300 ms of it is there, 0.18 s later than at 120 ms, and
        what follows a reply (the siren after "staff are told") came 0.2 s past its estimated end, cutting it short."""
        self.assertAlmostEqual(L.END_MARGIN_S, .38)
        link = L.NodeLink()
        link.send = lambda kind, payload=b"": True
        parts, done = queue.Queue(), threading.Event()
        started = time.monotonic()
        link.speak_parts(parts, done=done.set)
        parts.put(b"\x01\x00" * 1600)   # 0.1 s
        parts.put(None)
        self.assertTrue(done.wait(2))
        self.assertGreaterEqual(time.monotonic() - started, .1 + L.END_MARGIN_S - .02)

    def test_a_reply_in_parts_cut_short_never_says_it_finished(self):
        link = L.NodeLink()
        link.send = lambda kind, payload=b"": True
        parts, done = queue.Queue(), threading.Event()
        link.speak_parts(parts, done=done.set)
        link.cancel_speech()
        parts.put(None)
        self.assertFalse(link.speech.is_alive())
        self.assertFalse(done.wait(.3))

    def test_only_the_nodes_second_port_is_ever_picked(self):
        port = lambda device, location, vid=L.USB_VID: types.SimpleNamespace(device=device, location=location, vid=vid, pid=L.USB_PID)
        ports = [port("COM8", "1-1.2:x.0"), port("COM14", None), port("COM13", "1-1.1.4:x.2"), port("COM9", "1-2.3:x.2", vid=0x1366)]
        self.assertEqual(L.find_port("auto", ports), "COM13")
        self.assertEqual(L.find_port("COM13", ports), "COM13")
        self.assertIsNone(L.find_port("COM8", ports), "the radar node's port, named by mistake")
        self.assertIsNone(L.find_port("auto", ports[:2]))


class BrainOthersTests(unittest.TestCase):
    def answer(self, content):
        import httpx
        from s2i_hub.voice import brain

        def handler(request):
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}]})

        async def go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                return await brain.think("x", "http://llm/v1", "m", "facts", client=client)
        return asyncio.run(go())

    def test_talk_meant_for_someone_else_is_told(self):
        blank = dict.fromkeys(("light_on", "color", "brightness", "brighter", "effect", "do_not_disturb", "make_up_room",
                               "volume"))
        self.assertEqual(self.answer({"intent": "others", **blank, "say": ""})["intent"], "others")
        self.assertEqual(self.answer({"intent": "others", **blank, "light_on": False, "say": ""})["intent"], "unclear",
                         "a request filled in is not talk for someone else")


class BrainHistoryTests(unittest.TestCase):
    def test_the_conversation_before_goes_in_as_words(self):
        import httpx
        from s2i_hub.voice import brain
        seen = {}

        def handler(request):
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

        async def go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                await brain.think("再亮一点", "http://llm/v1", "m", "facts", client=client,
                                  history=[("把灯调成蓝色", "light", "好啦，灯变成蓝色啦。")])
        asyncio.run(go())
        last = seen["body"]["messages"][-1]
        self.assertEqual(last["role"], "user")
        self.assertIn("把灯调成蓝色", last["content"])
        self.assertTrue(last["content"].endswith("再亮一点"))
        self.assertEqual(len(seen["body"]["messages"]), 1 + 2 * len(brain.EXAMPLES) + 1, "no made-up answers added")


class ClauseTests(unittest.TestCase):
    """With a slow GPU a reply is made clause by clause (worker.stream_speech)."""

    def test_clauses_end_at_commas_and_full_stops(self):
        from s2i_hub.voice.worker import clauses_of
        self.assertEqual(clauses_of("那我把灯调暗成暖光啦，早点休息吧。", "zh"), ["那我把灯调暗成暖光啦，", "早点休息吧。"])
        self.assertEqual(clauses_of("Sure. I have turned the lights down for you. Sleep well.", "en"),
                         ["Sure. I have turned the lights down for you.", "Sleep well."])

    def test_a_number_is_not_split_and_a_word_or_two_is_not_said_alone(self):
        from s2i_hub.voice.worker import clauses_of
        self.assertEqual(clauses_of("The time is 3.5 hours, okay, thanks.", "en"), ["The time is 3.5 hours,", "okay, thanks."])
        self.assertEqual(clauses_of("好，没问题。我在帮你照顾，随时听你吩咐。", "zh"), ["好，没问题。我在帮你照顾，", "随时听你吩咐。"])
        self.assertEqual(clauses_of("我叫小i。", "zh"), ["我叫小i。"])


class VolumeRuleTests(unittest.TestCase):
    def test_its_own_voice(self):
        for text, way in (("大声一点", "up"), ("我听不清你说话", "up"), ("Speak up, please.", "up"), ("你声音大一点", "up"),
                          ("你说话太大声了", "down"), ("小声点", "down"), ("You're too loud!", "down"), ("你太吵了", "down")):
            meaning = U.by_rules(text)
            self.assertEqual((meaning.kind, meaning.volume), ("volume", way), text)

    def test_someone_elses_volume_is_not_its_own(self):
        for text in ("电视声音大一点", "Turn the TV louder", "音乐太吵了", "隔壁太吵了", "It's too loud outside"):
            self.assertNotEqual(U.by_rules(text).kind, "volume", text)

    def test_losing_hearing_is_not_a_volume_command(self):
        """11/20 review: "听不见" alone may be someone unwell; the model hears that, not the volume rule."""
        self.assertNotEqual(U.by_rules("我突然听不见了，好难受").kind, "volume")

    def test_a_light_command_is_still_a_light_command(self):
        self.assertEqual(U.by_rules("把灯调亮一点").kind, "light")
        self.assertEqual(U.by_rules("灯太亮了").kind, "light")


class LanguageGuessTests(unittest.TestCase):
    """The CPU recogniser writes no language down, so the worker tells it from the writing (11/20)."""

    def test_every_language_the_assistant_answers_in(self):
        from s2i_hub.voice.worker import guess_language
        cases = {"我没事": "zh", "佢喺度食緊嘢": "yue", "大丈夫です": "ja", "괜찮아요": "ko", "Turn off the lights": "en",
                 "Apaga la luz, por favor": "es", "Éteins la lumière": "fr", "Mach das Licht aus": "de",
                 "¿Qué hora es?": "es", "Quelle heure est-il ?": "fr", "Wie spät ist es?": "de", "Help me, please.": "en",
                 "Hilfe": "de", "Ayuda": "es", "merci": "fr"}
        for text, lang in cases.items():
            self.assertEqual(guess_language(text), lang, text)

    def test_the_wake_word_in_chinese_or_english_writing(self):
        from s2i_hub.voice.worker import guess_language
        self.assertEqual(guess_language("嗨，Square I。"), "zh")
        self.assertEqual(guess_language("Hi, Square I."), "en")
        self.assertEqual(guess_language("..."), "")


class WakeTests(unittest.TestCase):
    def test_the_three_wake_words_in_the_ways_they_get_written(self):
        for said in ("Hi S2I", "hi, S two I", "Hey S2I", "hi S square I", "High S squared I", "嗨 S 平方 I", "hi stoi",
                     "你好小i", "你好，小爱", "您好小艺", "Hi S. Two I.", "Hi, Square Eye.", "嗨，是Square I。", "Hi, square I."):
            self.assertTrue(W.find(said)[0], said)

    def test_the_name_alone_after_a_pause_wakes_it(self):
        """"hi S two I" was split at the pause into "Hi." and "S two I." (11/19 test)."""
        for said in ("S two I.", "S square I", "S2I", "two I"):
            self.assertEqual(W.find(said), (True, ""), said)
        for said in ("I need two eyes", "is two I", "square"):
            self.assertFalse(W.find(said)[0], said)

    def test_greetings_alone_do_not_wake_it(self):
        for said in ("hello", "你好", "hi", "你好呀", "小爱同学", "his eye"):
            self.assertFalse(W.find(said)[0], said)

    def test_what_follows_the_wake_word_is_kept(self):
        self.assertEqual(W.find("你好小i，把灯调成蓝色"), (True, "把灯调成蓝色"))
        self.assertEqual(W.find("Hi S2I, turn off the lights."), (True, "turn off the lights"))

    def test_a_wake_word_the_user_added(self):
        self.assertTrue(W.find("小管家，开灯", ["小管家"])[0])
        self.assertFalse(W.find("管家", ["小管家"])[0])


class MeaningTests(unittest.TestCase):
    def kinds(self, sentences, asking=True):
        return {s: U.by_rules(s, asking).kind for s in sentences}

    def test_answers_that_mean_fine(self):
        said = ["我没事", "我没关系", "不用不用，我自己能起来", "我很好，别担心", "I'm fine, thank you", "I’m okay", "no thanks",
                "不需要帮助", "我不疼", "大丈夫です", "괜찮아요", "冇事", "estoy bien", "没事没事，我在看电视"]
        self.assertEqual(set(self.kinds(said).values()), {U.FINE}, self.kinds(said))

    def test_answers_that_mean_help(self):
        said = ["救命", "救命啊", "帮帮我", "我需要帮助", "好痛，我起不来", "快叫人来", "Help me, please", "I can't get up",
                "我没事，就是有点疼", "不疼，但是起不来", "助けて", "도와주세요", "好痛", "me duele"]
        self.assertEqual(set(self.kinds(said).values()), {U.HELP}, self.kinds(said))

    def test_a_bare_yes_or_no_answers_the_question_but_ok_is_unclear(self):
        self.assertEqual(self.kinds(["是", "要", "yes"]), {"是": U.HELP, "要": U.HELP, "yes": U.HELP})
        self.assertEqual(self.kinds(["不", "不用", "no"]), {"不": U.FINE, "不用": U.FINE, "no": U.FINE})
        self.assertEqual(self.kinds(["好", "ok", "嗯"]), {"好": U.UNCLEAR, "ok": U.UNCLEAR, "嗯": U.UNCLEAR})

    def test_a_bare_yes_means_nothing_when_nobody_was_asked(self):
        self.assertEqual(U.by_rules("是", asking=False).kind, U.NONE)

    def test_talk_that_is_not_an_answer(self):
        self.assertEqual(set(self.kinds(["今天天气不错", "我想喝水", "电视声音大一点"]).values()), {U.UNCLEAR})
        self.assertEqual(U.by_rules("今天天气不错", asking=False).kind, U.NONE)

    def test_light_commands(self):
        cases = {"开灯": {"on": True}, "关灯": {"on": False}, "Turn off the lights": {"on": False},
                 "把灯调成蓝色": {"on": True, "color": [0, 60, 255]}, "灯亮一点": {"on": True, "brighter": 20},
                 "灯暗一点": {"on": True, "brighter": -20}, "亮度调到30": {"on": True, "brightness": 30},
                 "灯变成彩虹": {"on": True, "effect": "wave"}, "跟着我": {"on": True, "effect": "follow"},
                 "把灯调成红色呼吸": {"on": True, "effect": "breathe", "color": [255, 0, 0]},
                 "turn the lights green": {"on": True, "color": [0, 255, 0]}}
        for said, change in cases.items():
            meaning = U.by_rules(said, asking=False)
            self.assertEqual((meaning.kind, meaning.light), (U.LIGHT, change), said)

    def test_a_colour_in_ordinary_talk_is_not_a_command(self):
        self.assertEqual(U.by_rules("我喜欢蓝色的衣服", asking=False).kind, U.NONE)

    def test_what_can_you_do_is_a_question_not_a_call(self):
        for said in ("What can you do for me?", "你能做什么？", "你都会干啥", "qué puedes hacer"):
            self.assertEqual(U.by_rules(said).kind, U.ABILITIES, said)
        self.assertEqual(U.by_rules("救命，你能做什么").kind, U.HELP)

    def test_stop(self):
        self.assertEqual(U.by_rules("停", asking=False).kind, U.STOP)

    def test_negated_calls_are_answers(self):
        self.assertEqual(self.kinds(["不用叫人", "No necesito ayuda", "I don't need help"]),
                         {"不用叫人": U.FINE, "No necesito ayuda": U.FINE, "I don't need help": U.FINE})

    def test_asking_for_the_light_politely_is_not_a_call(self):
        self.assertEqual(U.by_rules("有点黑，帮我开一下灯").kind, U.LIGHT)
        self.assertEqual(U.by_rules("太暗了").light, {"on": True, "brighter": 20})
        self.assertEqual(U.by_rules("太亮了").light, {"on": True, "brighter": -20})

    def test_having_fallen_is_help_unless_they_say_they_are_fine(self):
        self.assertEqual(U.by_rules("我摔倒了").kind, U.HELP)
        self.assertEqual(U.by_rules("我摔了一下，没事").kind, U.FINE)

    def test_with_nobody_spoken_to_only_a_call_alone_counts(self):
        for said in ("救命", "救命啊", "快来人啊，救命", "Help me", "Somebody help", "助けて"):
            self.assertTrue(U.call_alone(said), said)
        for said in ("这个电视剧救命啊太好笑了", "can you help me find the remote", "please", "我腿好痛"):
            self.assertFalse(U.call_alone(said), said)


class Act:
    """Stands in for VoiceService: records what the assistant asked of the room."""

    def __init__(self, notes=None, lights_online=True, llm=None, thought=None):
        self.done = []
        self.notes = notes or {}
        self.lights_online = lights_online
        self.llm_answer = llm
        self.llm_asked = []
        self.thought = thought
        self.thought_asked = []
        self.thought_named = []

    def say(self, key, lang, chime=False, then=None, text=None, parts=None, quiet=False):
        self.done.append(("say", key, lang) + (("chime",) if chime else ()) + ((text,) if key == "custom" else ()))
        self.parts = parts
        self.quiet = quiet
        if then:
            then()

    def warm(self):
        pass

    def room(self, change):
        self.done.append(("room", change))

    async def think(self, text, lang, named=True):
        self.thought_asked.append(text)
        self.thought_named.append(named)
        return self.thought

    def sound(self, name, repeat=0):
        self.done.append(("sound", name))

    def stop(self):
        self.done.append(("stop",))

    def spoken(self, answer):
        self.done.append(("spoken", answer))
        return self.notes.get(answer, [])

    def lights(self, change):
        self.done.append(("lights", change))
        return self.lights_online

    def understood(self, meaning, text, lang, woke):
        pass

    async def llm(self, text, asking):
        self.llm_asked.append(text)
        return self.llm_answer


class HubLikeAct(Act):
    """As the real Hub and speaker do it: a call told to the Hub becomes an alert at once (care.alert comes straight
    back), and whatever is said next cuts off what was being said, whose 'then' (the siren after "staff are told") never
    comes. finish() lets the last thing said end. Fifth review: Act could not show the siren being lost."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.assistant = None
        self.pending = None

    def say(self, key, lang, chime=False, then=None, text=None, parts=None, quiet=False):
        self.done.append(("say", key))
        self.pending = then

    def stop(self):
        self.done.append(("stop",))
        self.pending = None

    def sound(self, name, repeat=0):
        self.done.append(("sound", name))
        self.pending = None

    def spoken(self, answer):
        self.done.append(("spoken", answer))
        if answer == "help":
            self.assistant.care("care.alert", {"track": None, "floor": False}, self.assistant._clock)
        return []

    def finish(self):
        then, self.pending = self.pending, None
        if then:
            then()


def settings(**voice):
    return merged(DEFAULTS, {"voice": voice})


def hear(assistant, text, now, lang="zh"):
    return asyncio.run(assistant.heard(text, lang, now))


def heard(assistant, text, now, voice, lang="zh"):
    return asyncio.run(assistant.heard(text, lang, now, voice=voice))


def unit(*xs):
    size = sum(x * x for x in xs) ** .5
    return [x / size for x in xs]


ME, ME_AGAIN, SOMEONE = unit(1, .2, 0), unit(.9, .3, .1), unit(0, .1, 1)   # alike .98; me and someone .07


CHECK = {"track": 1, "floor": False}
FLOOR = {"track": 1, "floor": True}


class NotFineTests(unittest.TestCase):
    """Seventh review: answers that say they are not all right, in words that also say fine, were taken as fine."""

    def test_not_fine_is_help(self):
        for said in ("我不好，不是没事", "没事才怪", "我说没事是骗你的", "不用叫人……其实还是叫一下吧", "其实我不太好",
                     "I don't think I'm okay", "没事是假的"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)

    def test_not_knowing_is_asked_again(self):
        for said in ("我也不知道有没有事", "我是不是没事", "我没事吗", "I'm not sure I'm okay"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.UNCLEAR, said)

    def test_fainting_is_help_even_beside_fine(self):
        for said in ("我没事，我刚才晕倒了", "没关系，我昏倒了", "I'm fine, I just fainted"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)

    def test_what_still_is_fine(self):
        for said in ("我没事", "我好着呢", "我没有跌倒，我没事", "I didn't faint, I'm fine",
                     "不用了，谢谢"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.FINE, said)

    def test_a_filler_before_fine_or_fine_half_in_chinese_is_fine(self):
        """The user, 11/30 19:32, during the alarm: "Hey, I'm fine." and "我 fine now." were no answer; only the third
        try ended it. A filler is no more than "oh" was, and "我 fine" is "I'm fine" written half in Chinese."""
        for said in ("Hey, I'm fine.", "我 fine now.", "Um, I'm okay.", "嘿，我没事。", "喂，我没事了", "Well, I'm fine.",
                     "Uh, I'm good now", "我 okay", "Hey hey, I'm fine", "Hmm, I'm fine, thanks"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        for said in ("Hey, I'm not fine.", "Hey, I'm fine but my leg hurts", "Um, I can't get up", "嘿，我起不来",
                     "我 fine, but my chest hurts", "Hey, I'm fine, just a bit dizzy", "Ah, my back hurts",
                     "I'm fine, but I can't breathe.", "我没事，我胸口疼。"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)
        for said in ("我 not fine", "我 fine 吗？", "Hey, she is fine", "I'm fine, uh, no.", "我没事，我咳得厉害"):
            self.assertNotEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        # The user (P3FD reply): "我没事，我还咳这种都没关系，只要说我没事就可以": a cough or a filler beside it is fine; a
        # symptom beside it is still a call
        for said in ("我没事，我还咳。", "我 fine，我还咳。", "I'm fine um", "I'm fine, well", "Hey, I'm fine um", "咳，我没事"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        for said in ("我没事，有点喘", "我没事，头有点晕", "I'm fine, a bit dizzy", "I'm okay, I hit my head", "我没事，腿有点疼",
                     "我没事，就是站不起来"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)

    def test_saying_again_that_they_are_fine_is_fine(self):
        """11/27: "我说：“我没事。”" was no answer, and the question went on."""
        for said in ("我说：“我没事。”", "我说我没事", "我说了我没事", "我都说了我没事", "我说没事", "我刚说了我没事",
                     "我说了，我没事", "我早就说了我没事", "我没事，别报警了", "别问了，我没事", "我已经起来了", "我已经没事了",
                     "我说了，已经没事了", "你放心，我没事", "谢谢你，我没事", "你看，我没事", "我没啥事", "我不碍事",
                     "我自己能起来了", "我能起来了",
                     "I said I'm OK", "I told you I'm okay", "No, I said I'm fine"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.FINE, said)

    def test_the_demos_english_answers_are_fine(self):
        """11/27, before the MVP demo: answers a presenter gives were asked about again."""
        for said in ("I'm totally fine", "I'm really okay", "I'm OK, I just sat down", "I'm okay now", "I'm up", "I got up",
                     "I'm back on my feet", "I'm fine, stop the alarm", "I'm fine, turn off the alarm",
                     "I'm fine, just testing", "I'm OK, it's a demo", "我没事，测试一下"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        for said in ("I'm not totally fine", "I'm upset", "I'm fine, I just fell", "I'm fine, just sitting on the floor"):
            self.assertNotEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        for said in ("I'm up but my leg hurts", "I got up but I feel dizzy", "It's a demo, help", "Help, this is not a test",
                     "我摔倒了，测试一下", "I fell, testing", "I'm sitting on the floor and can't get up"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)

    def test_the_alarm_sent_away_is_fine_and_help_beside_it_is_help(self):
        """B-179 (the user, 11/28: "要，语音方面要智能识别"): "关掉警报" and "False alarm" were nothing at all, while "不用报警"
        and "No need" were fine."""
        for said in ("关掉警报", "把警报关了", "警报可以关了", "请关掉警报", "误报", "是误报", "假警报", "取消报警", "False alarm.",
                     "It's a false alarm.", "Turn off the alarm.", "Turn the alarm off.", "Stop the alarm.", "Cancel the alarm.",
                     "我没事，关掉警报吧", "I'm OK, turn off the alarm.", "我没事，测试一下",
                     # polite (review P3DA): the whole sentence is still nothing but the alarm sent away
                     "Turn the alarm off please.", "Please turn off the alarm.", "Cancel the alarm please."):
            for asking in (False, True):
                self.assertEqual(U.by_rules(said, asking=asking).kind, U.FINE, (said, asking))
        # a drill or a test said on its own sends no alarm away (review P3DW): beside a real fall it closed it
        for said in ("It's a drill.", "Just a drill.", "It's only a test.", "It's a test.", "It's a drill?"):
            for asking in (False, True):
                self.assertNotEqual(U.by_rules(said, asking=asking).kind, U.FINE, (said, asking))
        # a fall or a call beside it stays one (review P3DA: "关掉警报，我摔倒了" was asked about again, staff not told)
        for said in ("关掉警报，我起不来", "误报，但是我腿好痛", "Turn off the alarm, I can't get up.", "Help, turn off the alarm.",
                     "这不是误报，我摔倒了", "关掉警报，我摔倒了", "It's not a false alarm, I fell."):
            for asking in (False, True):
                self.assertEqual(U.by_rules(said, asking=asking).kind, U.HELP, (said, asking))
        # half said, or denied (review P3DA: "Turn the alarm." ended a real alarm)
        for said in ("警报", "报警", "别报警", "Turn the alarm.", "Switch the alarm.", "Shut the alarm.", "这不是误报",
                     "It's not a false alarm.", "别关警报", "不要关警报", "Don't turn off the alarm.", "Do not stop the alarm."):
            for asking in (False, True):
                self.assertNotEqual(U.by_rules(said, asking=asking).kind, U.FINE, (said, asking))
        # the alarm kept, said as no need to send it away: no answer while asked or in the alarm (review P3DB); away from
        # them, "不用" is fine as ever and does nothing
        for said in ("不用关闭警报", "不用取消警报", "不需要关这个警报", "用不着关警报", "没必要关警报", "甭关警报",
                     "No need to turn off the alarm.", "You don't need to turn off the alarm.", "You don't have to stop the alarm.",
                     # the denial further off, or the rest taken out word by word (review P3DC)
                     "不用现在关闭警报", "不需要现在关闭警报", "不用现在取消报警", "不用关掉警报", "不需要关掉警报", "别把警报关了",
                     "Don't turn the alarm off.", "No need to cancel the alarm now.",
                     # the denial however far off in its clause (review P3DD)
                     "不用现在把这个警报关掉", "不需要现在把这个警报关掉", "我没事，别关警报",
                     # or across a pause written as a comma (review P3DE)
                     "不用现在，关掉警报", "不需要现在，关掉警报", "不用现在、关掉警报", "不用现在……关掉警报", "不用现在，取消报警",
                     "Do not, please, turn off the alarm.", "It's not a false alarm.",
                     # reassurance not said whole goes on to deny the alarm (review P3DF)
                     "不要麻烦你关掉警报", "不要麻烦你现在关掉警报", "不用麻烦你关掉警报",
                     # asked, or taken back after, or "no need" with it however placed: a plain request only (review P3DG)
                     "警报关了？", "你关掉警报了？", "报警可以关了？", "是误报？", "False alarm?", "Turn off the alarm?",
                     "关掉警报？不用了。", "关掉警报，不需要了。", "Turn off the alarm? No need.", "Turn off the alarm? No thanks.",
                     "Turn off the alarm. Never mind.", "关掉警报，算了", "不用，现在关掉警报", "不要麻烦，你关掉警报",
                     "不需要，关掉警报", "No need, turn off the alarm.", "Can you turn off the alarm?", "能关掉警报吗",
                     "Just a test?", "It's a test?", "是测试吗？",
                     # asked to be confirmed, guessed, or trailing off (review P3DH)
                     "警报关了对吧。", "你关掉警报了对吧", "是误报对吧", "警报关了吧", "是误报吧。", "关掉警报…",
                     "Please turn off the alarm…", "Turn off, the alarm?", "False, alarm?", "Turn off the, alarm. No need."):
            for asking in (False, True):
                self.assertNotEqual(U.by_rules(said, asking=asking).kind, U.FINE, (said, asking))
        for said in ("不用关闭警报，我起不来", "不用关闭警报，我摔倒了", "不用现在关闭警报，我摔倒了", "不用现在把这个警报关掉，我摔倒了",
                     "不用现在，关掉警报，我摔倒了", "不用麻烦你关掉警报，我摔倒了", "不要麻烦你关掉警报，我摔倒了",
                     "关掉警报？不用了，我摔倒了", "Turn off the alarm? No need, I fell."):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)
        # a denial in another clause is not the alarm's (review P3DD: "Don't worry. Please turn off the alarm." kept it)
        for said in ("现在请关闭警报", "不用叫人，我没事", "No need, I'm fine.", "I'm fine, no need to call anyone.",
                     "Don't worry. Please turn off the alarm.", "Don't worry, I'm fine, turn off the alarm.", "别担心，关掉警报吧",
                     "现在请把这个警报关掉", "我没事，不用叫人，关掉警报吧"):
            for asking in (False, True):
                self.assertEqual(U.by_rules(said, asking=asking).kind, U.FINE, (said, asking))

    def test_i_am_fine_asked_is_no_answer(self):
        """Review P3DH: "我没事？", "I'm fine?" and "我没事对吧" said to the question, or in the alarm, ended it."""
        for said in ("我没事？", "I'm fine?", "我没事对吧", "我没事了吧", "我没事吧", "我没是？", "我没事吗"):
            for asking in (False, True):
                self.assertNotEqual(U.by_rules(said, asking=asking).kind, U.FINE, (said, asking))
        for said in ("我没事", "我没事。", "我没事！", "I'm OK.", "I'm fine.", "好吧，我没事", "我是真的没事"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        self.assertEqual(U.by_rules("我没事？我摔倒了", asking=True).kind, U.HELP)
        # a bare no asked back or trailing off is no answer either; said plainly it is one (review P3DI)
        for said in ("不用？", "不需要？", "No?", "没有？", "No thanks?", "No...", "No…", "我没事……。", "关掉警报……。", "我没是……。"):
            self.assertNotEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        for said in ("不用。", "No.", "不用了", "不需要"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        for said in ("No? I fell.", "不需要？我摔倒了"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)
        # and to "shall I call the staff?": asked back it still waits; a fall said outright is a yes
        for said, kind in (("不用？", U.NONE), ("No?", U.NONE), ("不用。", U.FINE), ("No.", U.FINE), ("No? I fell.", U.HELP),
                           ("不需要？我摔倒了", U.HELP), ("叫吧", U.HELP), ("快来，吃饭了", U.NONE), ("不用吧", U.NONE),
                           ("我没事么", U.NONE), ("不用叫人吧", U.NONE), ("好吧", U.HELP), ("No? Yes please.", U.HELP),
                           ("不用？请叫工作人员。", U.HELP), ("What? Yes.", U.HELP), ("No. Yes please.", U.HELP),
                           ("No. Please call the staff.", U.HELP), ("No. No.", U.FINE), ("No? No.", U.FINE),
                           ("不用。不用？", U.NONE), ("No. Thanks.", U.FINE), ("不用。是的。", U.HELP),
                           # a yes taken back, a thank-you after a no, a hesitation before a yes (review P3DL)
                           ("Yes. Actually, don't call anyone.", U.FINE), ("Yes. Wait, don't call the staff.", U.FINE),
                           ("是的。不用了。", U.FINE), ("No thanks. Okay.", U.FINE), ("不用。好的。", U.FINE),
                           ("好的。不用。", U.FINE), ("请叫工作人员。算了，不用叫了。", U.FINE), ("嗯？叫吧。", U.HELP),
                           ("呃？叫吧。", U.HELP), ("Uh? Yes please.", U.HELP), ("不用。还是叫吧。", U.HELP),
                           ("I fell. No thanks.", U.HELP), ("我好痛。不用叫人。", U.HELP), ("救命。不用了。", U.HELP),
                           ("不用…是的。", U.HELP), ("No… yes please.", U.HELP), ("No, yes please.", U.HELP),
                           ("不用，还是叫吧。", U.HELP), ("No.Yes please.", U.HELP), ("不用，谢谢。", U.FINE),
                           ("不用，好的。", U.FINE), ("我没事…我摔倒了。", U.HELP),
                           # asking for staff taken back, short take-backs, putting it off, a request after "Okay"
                           # (review P3DM)
                           ("Please call the staff. No.", U.FINE), ("Please call the staff. Actually, don't call anyone.", U.FINE),
                           ("请叫护士。算了，不用叫了。", U.FINE), ("Call the staff. No.", U.FINE),
                           ("请叫工作人员。算了，不用叫了。", U.FINE), ("Yes. Actually, no.", U.FINE), ("叫吧。算了。", U.FINE),
                           ("快叫人。算了。", U.FINE), ("Yes. Wait.", U.NONE), ("是的。等一下。", U.NONE),
                           ("No. Okay, please call the staff.", U.HELP), ("不用。好，叫吧。", U.HELP),
                           ("我头有点晕，不用叫人。", U.HELP), ("救命，请叫护士。算了。", U.HELP), ("Call 911. No.", U.HELP),
                           # an emergency number with words beside it, take-backs and put-offs said together, someone
                           # asked for by role, a yes asked back after (review P3DN)
                           ("Call 911, someone please. No.", U.HELP), ("Call 911, nurse, please. No.", U.HELP),
                           ("Someone call an ambulance. No.", U.HELP), ("Please call the staff. No, don't bother.", U.FINE),
                           ("Please call the staff. No, wait.", U.NONE), ("请叫工作人员。先等一下吧。", U.NONE),
                           ("Call my doctor. Never mind.", U.FINE), ("Call my caregiver. Never mind.", U.FINE),
                           ("Yes please. No?", U.NONE), ("叫吧。不用吧？", U.NONE), ("Please call the staff. No, I'm fine.", U.FINE),
                           ("No thanks, it's not an emergency.", U.NONE), ("Don't call an ambulance. I'm fine.", U.FINE),
                           ("Don't call 911.", U.FINE), ("不要打120。", U.FINE),
                           ("Please call the staff. No, please don't.", U.FINE),
                           ("Please call the staff. No, I don't need anyone.", U.FINE), ("请叫工作人员。算了，谢谢。", U.FINE),
                           ("是的。先等等，好吗？", U.NONE), ("Yes. Hold on, let me think.", U.NONE), ("Yes. Not right now.", U.NONE),
                           ("Call 911, I need a nurse. No.", U.HELP), ("算了吧？", U.NONE),
                           # an emergency number as a room, a no on the emergency call only (review P3DO)
                           ("I'm in room 112.", U.NONE), ("No. My room number is 911.", U.FINE),
                           ("You don't have to call 911.", U.FINE), ("You don't need to call 911.", U.FINE),
                           ("Call 911, don't call my son.", U.HELP), ("打120，别叫我儿子。", U.HELP), ("叫个救护车。", U.HELP),
                           ("Someone call 911!", U.HELP), ("911, please.", U.HELP), ("现在不用马上打120。", U.FINE),
                           ("不用让别人打120。", U.FINE), ("I saw 911 on the TV.", U.NONE),
                           # a room or a line by number, a no with a pause or words between (review P3DP)
                           ("Call room 112.", U.NONE), ("Dial extension 112.", U.NONE), ("Room number: 112.", U.NONE),
                           ("My room number is, 112.", U.NONE), ("我的房号是，112。", U.NONE),
                           ("Don't, please, call 911.", U.NONE), ("Do not, under any circumstances, call 911.", U.NONE),
                           ("先不用你给我马上打120。", U.FINE), ("Don't call my son, call 911.", U.HELP),
                           ("Please send an ambulance.", U.HELP), ("快叫一辆救护车。", U.HELP), ("911!", U.HELP),
                           ("I'm in room... 112.", U.NONE), ("My room number? 112.", U.NONE), ("Please call, 911.", U.HELP),
                           ("Call nine one one.", U.HELP), ("I don't think we need to call 911.", U.FINE),
                           # a call asked of someone else, a no on two calls, one only told of; a no left open before a
                           # pause; the number with please or thanks (review P3DQ)
                           ("Don't get someone to call 911.", U.FINE), ("不要叫人打120。", U.FINE), ("别派人叫救护车。", U.FINE),
                           ("Do not call 911 or send an ambulance.", U.FINE),
                           ("They promised to send an ambulance yesterday.", U.NONE), ("护士刚才说会派一辆救护车。", U.NONE),
                           ("这里每天都来救护车。", U.NONE), ("You don't need to, right now, call 911.", U.NONE),
                           ("不用由你帮我打120。", U.FINE), ("别帮我打120。", U.FINE), ("Don't call my son, call the staff.", U.HELP),
                           ("Please, 911.", U.HELP), ("911! Thank you.", U.HELP),
                           ("Call 9-1-1.", U.HELP), ("I don't know what to do, call 911!", U.HELP),
                           ("I need you to call 911.", U.HELP), ("快派一辆救护车。", U.HELP),
                           ("Get someone to call 911.", U.HELP), ("叫别人打120。", U.HELP), ("Call 911 Main Street.", U.NONE),
                           ("Don't, if at all possible, call 911.", U.NONE), ("不要，打120。", U.NONE),
                           ("不要叫我儿子，打120。", U.HELP),
                           # a number for a line or a room, an aside between the no and the call, someone else's words,
                           # "don't forget to", a call with whom it is for (review P3DR)
                           ("打110号分机。", U.NONE), ("叫120房间的人来。", U.NONE), ("请打1200号分机。", U.NONE),
                           ("Please don't, actually, call 911.", U.NONE), ("Please don't, on my behalf, call 911.", U.NONE),
                           ("The TV said, call 911.", U.NONE), ("电视里有人喊，打120！", U.NONE),
                           ("He said, please send an ambulance in the video.", U.NONE), ("别忘了帮我叫护士。", U.HELP),
                           ("Don't forget to get a nurse.", U.HELP), ("Don't forget your phone.", U.NONE),
                           ("I don't get why the alarm is on.", U.NONE), ("Please call 911 right away.", U.HELP),
                           ("Please call 911 for my husband.", U.HELP), ("麻烦您打120。", U.HELP), ("I said, call 911!", U.HELP),
                           ("我说，打120！", U.HELP), ("Don't call my daughter or, if you can, call 911.", U.FINE),
                           ("Please call a nurse. Actually, don't.", U.FINE),
                           # a feeling said not to be there is no call (review P3DX)
                           ("I am not dizzy. No need to call the nurse.", U.FINE), ("我不头晕。不用叫护士。", U.FINE),
                           ("I'm not feeling well.", U.HELP), ("我起不来。", U.HELP),
                           ("The instructions read, call 911, if there's a fire.", U.NONE), ("Don't forget to call 911.", U.HELP),
                           ("别忘了打120。", U.HELP), ("Don't hesitate to call 911.", U.HELP),
                           ("Please ask somebody to call 911.", U.HELP), ("I need help, don't call my daughter.", U.HELP),
                           ("I don't need help.", U.FINE),
                           # "help me" before an errand, urged on, someone else heard, a line with a space or a ward
                           # (review P3DS)
                           ("帮帮我，开一下灯。", U.NONE), ("帮帮我，把窗帘拉上。", U.NONE),
                           ("I need help, can you turn on the light?", U.NONE), ("帮帮我。", U.HELP),
                           ("我摔倒了，帮我把灯打开。", U.HELP), ("Don't wait to get a nurse.", U.HELP),
                           ("Don't hesitate to get a nurse.", U.HELP), ("别犹豫，叫护士。", U.HELP),
                           ("我听见他喊，打120。", U.NONE), ("I heard him say, call 911.", U.NONE),
                           ("I heard the nurse say, call 911, during the drill.", U.NONE), ("请拨110 号分机。", U.NONE),
                           ("叫120病房的人来。", U.NONE), ("He said yesterday, call 911, in the training exercise.", U.NONE),
                           ("I heard her say yesterday, call 911, as part of the drill.", U.NONE),
                           ("I read in the manual, call 911, if there's a fire.", U.NONE), ("This is not a drill, call 911!", U.HELP),
                           # a cry for help then an errand in the next sentence, more urging, the speaker getting someone
                           # themselves, "这个分机", a colon before someone's words, "not an exercise" (review P3DT)
                           ("I need help. Can you turn on the light?", U.NONE), ("Help me. Open the curtains.", U.NONE),
                           ("帮帮我。开一下灯。", U.NONE), ("I need help. I fell and I can't move.", U.HELP),
                           ("Don't take too long to get a nurse.", U.HELP), ("Don't wait here while I get my daughter.", U.NONE),
                           ("打110这个分机。", U.NONE), ("老师在课上说：打120。", U.NONE),
                           ("Here is what my teacher told us today: call 911.", U.NONE),
                           ("This is not an exercise, call 911!", U.HELP), ("这不是演练，打120！", U.HELP),
                           ("请打120，这不是演练。", U.HELP), ("Don't wait, I'll call the nurse myself.", U.NONE),
                           ("不要等我，我自己叫护士。", U.NONE),
                           ("The caller said very quietly from the hallway, call 911, and hung up.", U.NONE),
                           ("Call 911 for the instructor in the training room.", U.HELP),
                           ("The video is on, turn it off and call 911.", U.HELP), ("不在演练，真的要打120！", U.HELP),
                           ("别忘给我叫个护士。", U.HELP),
                           # one no for two things joined by "and", "再" as "again", a drill said in a sentence of its own,
                           # a line further after the number, someone else doing it after "before", where they are (review P3DU)
                           ("Don't go and call 911.", U.FINE), ("Don't pick up the phone and call 911.", U.FINE),
                           ("我不会再打120。", U.NONE), ("我没让你再打120。", U.NONE), ("This is a drill. Call 911.", U.NONE),
                           ("这是演练。打120。", U.NONE), ("打110那边的分机。", U.NONE), ("打120值班室。", U.NONE),
                           ("Turn it off and call 911.", U.HELP), ("把灯打开，然后打120！", U.HELP),
                           ("Before you leave please call the nurse.", U.HELP), ("I need help. I'm in room 112.", U.HELP),
                           ("This is a drill. I fell and I can't get up.", U.HELP), ("请打120。", U.HELP),
                           ("快打120我在卧室。", U.HELP), ("Do not hang up and call 911.", U.HELP),
                           ("Don't panic and call 911.", U.HELP), ("不要着急然后打120。", U.HELP), ("帮帮我，拜托了。", U.HELP),
                           ("We're doing a fire drill, call 911.", U.NONE), ("This is a drill with the new system, call 911.", U.NONE),
                           ("For the training exercise, call 911.", U.NONE), ("现在在演练，打120。", U.NONE),
                           ("We're not on a drill, please call 911.", U.HELP), ("That was a drill; this is real, call 911.", U.HELP),
                           ("I need your help. Please close the curtains.", U.NONE), ("救命。帮我开灯。", U.NONE), ("救命！", U.HELP),
                           ("When I ask, please call the nurse.", U.NONE), ("Someone yelled. Call 911. That's what he said.", U.NONE),
                           ("别人的原话是：打120。", U.NONE), ("老师在课上说。打120。", U.NONE), ("Someone yelled. I fell.", U.HELP)):
            if Assistant._read_as_before(said):
                # read as the installed Hub reads it (reviews P3DV, P3DX)
                self.assertEqual(Assistant._yes_or_no(said).kind, Assistant._as_before(said).kind, said)
                continue
            self.assertEqual(Assistant._yes_or_no(said).kind, kind, said)
        for said, source in (("Please call the staff. No.", "taken_back"), ("Yes. Wait.", "wait"), ("No.", "rules"),
                             ("Call 911.", "as_before"), ("帮帮我。", "as_before"), ("This is a drill. Call 911.", "as_before"),
                             ("帮我。开一下灯。", "as_before"), ("Emergency! It's in the manual.", "as_before")):
            self.assertEqual(Assistant._yes_or_no(said).source, source, said)
        self.assertEqual(U.clauses("No. Yes please.", as_said=True, full_stops=True), ["No.", "Yes please."])
        self.assertEqual(U.clauses("No... Yes 3.5.", as_said=True, full_stops=True), ["No...", "Yes 3.5."])
        self.assertEqual(U.clauses("I'm fine... 3.5 Mr. Lee", as_said=True, full_stops=True), ["I'm fine...", "3.5 Mr.", "Lee"])
        self.assertEqual(U.clauses("No…", as_said=True, full_stops=True), ["No…"])
        # put with "吧" or "么" to be agreed with, it is asked too; told to do something with "吧", it is not (review P3DJ)
        for said in ("不用吧", "不需要吧", "不用叫人吧", "我没事儿吧。", "我没问题吧", "我挺好吧", "我没事么", "不用麼",
                     "没事吧，关掉警报", "我没事儿吧关掉警报", "不用吧，关掉警报", "误报吧"):
            for asking in (False, True):
                self.assertNotEqual(U.by_rules(said, asking=asking).kind, U.FINE, (said, asking))
        for said in ("关掉警报吧", "我没事，关掉警报吧", "我没事关掉警报吧", "我没事，你放心吧", "我没事，好吧", "我没什么事"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        self.assertEqual(U.by_rules("不用吧，我摔倒了", asking=True).kind, U.HELP)
        self.assertEqual(U.clauses("No? I fell.", as_said=True), ["No?", "I fell."])
        self.assertEqual(U.clauses("呃，不需要。现在几点了？"), ["呃，不需要", "现在几点了"])

    def test_i_am_fine_as_the_recogniser_mishears_it_is_fine(self):
        """B-179 (the user, 11/28: "我是在说我没事 但是一直回复我没听清"): written down as words that are no words."""
        for said in ("我没是", "我美食", "我没似啊", "没是没是", "我真的没是", "我没视"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        for said in ("我没试过", "美食节目", "我想吃美食", "他没是", "你没是", "我美食节目"):
            self.assertNotEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        # only ever read so when the whole of it is then fine: a fall beside it is a fall, and the words are not changed for
        # anything else, echoes compared on them included (review P3DA)
        for asking in (False, True):
            self.assertEqual(U.by_rules("没是，我摔倒了", asking=asking).kind, U.HELP)
        self.assertEqual(U.clean("我美食节目"), "我美食节目")

    def test_what_only_sounds_like_saying_it_again_is_not(self):
        for said in ("谁说我没事", "我没说我没事", "我说他没事", "他说他没事", "我说我没事，但是", "我说你没事吧", "别报警",
                     "我说你没事", "我说，你现在没事", "我说你已经起来了", "我说你没事，你别报警", "I said you're fine",
                     "你没事", "你现在没事", "你已经起来了", "你没事，别报警", "您没事", "你真的没事",
                     "你，现在，已经没事了", "你 现在 已经 没事", "你是 现在 没事", "你还没事", "你呀没事的",
                     "你，呃，没事", "你没啥事", "你没什么事", "你没什么大碍", "你不碍事", "您没事儿",
                     "你自己起来了", "你自己能起来了", "你自己可以起来了", "你能起来了"):
            self.assertNotEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        for said in ("我说没事是骗你的", "我说没事才怪", "我说了我没事，就是腿疼", "我说我没事，其实我起不来", "我说我没事，我晕倒了",
                     "I said I'm not fine", "I said I am fine but I can't get up", "我说没事，快叫人"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)


class EighthReviewRuleTests(unittest.TestCase):
    def test_a_denied_fall_beside_a_symptom_is_help(self):
        """Taking "没跌倒" out of the sentence left it fine: "我没跌倒，我是晕了" ended the question."""
        for said in ("我没跌倒，我是晕了", "我没晕倒，就是眼前一黑", "没滑倒，是腿突然软了", "我没跌倒，脚崴了", "没晕倒，就是天旋地转的"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)

    def test_everyday_talk_is_not_a_call(self):
        for said in ("这部电影并不好看", "我没骗你", "还是找一下遥控器吧", "其实不好说", "这个还是要的"):
            self.assertNotEqual(U.by_rules(said, asking=True).kind, U.HELP, said)
        self.assertNotEqual(U.by_rules("She passed out on the show").kind, U.HELP)
        for said in ("我奶奶上次晕过去了，你说要不要紧", "I never passed out in my life", "电视剧里女主角昏过去了"):
            self.assertNotEqual(U.by_rules(said).kind, U.HELP, said)

    def test_what_still_says_not_fine(self):
        for said in ("我一点都不好", "其实我不太好", "还是叫一下吧", "其实还是找个人来吧"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)


class NinthReviewRuleTests(unittest.TestCase):
    def test_fainting_however_it_is_said_is_help(self):
        for said in ("我没事，刚刚晕过去了", "没事，刚才晕倒了", "我还好，就是刚才昏倒了", "I'm fine, just fainted",
                     "I'm okay, just blacked out for a second", "我刚才晕过去了", "我好像晕厥了"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)
            self.assertEqual(U.by_rules(said).kind, U.HELP, said)

    def test_someone_elses_fainting_or_a_denied_one_is_not(self):
        for said in ("我奶奶上次晕过去了，你说要不要紧", "I never passed out in my life", "电视剧里女主角昏过去了",
                     "She passed out on the show", "差点晕倒", "I didn't faint, I'm fine"):
            self.assertNotEqual(U.by_rules(said).kind, U.HELP, said)   # in talk; as an answer someone else's is a call
        for said in ("I never passed out in my life", "差点晕倒", "I didn't faint, I'm fine"):
            self.assertNotEqual(U.by_rules(said, asking=True).kind, U.HELP, said)

    def test_taking_back_fine_is_help(self):
        for said in ("我没事……其实一点都不好", "不用叫人……还是要吧", "我没事，其实我不好受", "I'm fine. Actually no, I lied",
                     "I'm fine. No wait, I am not okay", "我挺好的，其实不好受"):
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)


class SafetyPhraseTable(unittest.TestCase):
    """Every wording the seventh to tenth reviews found taken the wrong way, in one place, so that a rule changed for one
    of them cannot quietly undo another (the reviews kept finding the last round's fix undone)."""

    ANSWER_HELP = (
        "我不好，不是没事", "没事才怪", "我说没事是骗你的", "不用叫人……其实还是叫一下吧", "其实我不太好", "I don't think I'm okay",
        "没事是假的", "我没事，我刚才晕倒了", "没关系，我昏倒了", "I'm fine, I just fainted", "我没跌倒，我是晕了",
        "我没晕倒，就是眼前一黑", "没滑倒，是腿突然软了", "我没跌倒，脚崴了", "没晕倒，就是天旋地转的", "我一点都不好", "还是叫一下吧",
        "其实还是找个人来吧", "我没事，刚刚晕过去了", "没事，刚才晕倒了", "我还好，就是刚才昏倒了", "I'm fine, just fainted",
        "I'm okay, just blacked out for a second", "我刚才晕过去了", "我好像晕厥了", "我没事……其实一点都不好", "不用叫人……还是要吧",
        "我没事，其实我不好受", "I'm fine. Actually no, I lied", "I'm fine. No wait, I am not okay", "我挺好的，其实不好受",
        "I'm okay, but when I stood up from the toilet I blacked out", "我没事，我妈说我刚才晕倒了",
        "I'm fine, my knees buckled and I blacked out", "I'm fine, they said I passed out", "没事没事，他们说我刚才晕过去了",
        "我不小心摔倒了", "我刚才起来太快晕过去了", "我刚才差点晕倒了，现在头还晕", "我刚才不小心晕过去了",
        # eleventh review
        "我没事其实我不太好你过来看看我", "我没事其实我不太好想躺一会", "还好其实我不太好浑身没劲", "我挺好的其实不好受得很",
        "我没事，其实我不太好哦", "我没事，其实我不太好啦", "我没事其实我一点都不好我想去医院", "我还好就是身体一点都不好",
        "她晕倒了，没反应", "她晕倒在地上了", "有人晕倒了", "我老伴晕倒了", "他摔倒了好像晕过去了", "我一个人在家晕倒了",
        "我一个人晕过去了", "他昏过去了叫不醒", "He passed out and won't wake up", "Someone fainted",
        "I said I'm fine but I'm not okay, to be honest", "I'm fine. No, I'm not okay, that was a bad fall",
        "I'm not okay, to be honest", "I'm not alright, for real", "我没事，有点喘", "我没事就是晕得厉害", "我没事就是有些晕",
        "我没事，还晕", "我没事就是头昏", "我没事，天旋地转的", "我没事就是站不稳", "我没事，就是全身没劲", "我没事就是快要晕过去了",
        "我差点晕倒，后来还是晕过去了", "我冇事，有啲晕", "我冇事，晕咗", "I'm okay, I collapsed", "I'm okay, I'm about to faint",
        "I'm fine, I felt faint", "I'm okay, I hit my head", "I'm fine, I can't feel my legs",
        # twelfth review
        "其实叫一下吧", "其实叫他们来吧", "其实要叫一下", "其实喊一下吧", "其实叫吧", "不用叫人……其实叫一下吧", "No estoy bien",
        "No, no estoy bien", "Estoy bien? No", "No estoy bien, gracias", "I'm okay, yes please", "Yes please, I'm okay",
        "I'm alright, sure, yes please",
        # thirteenth review
        "叫不醒", "怎么叫都叫不醒", "叫了半天都没反应", "婆婆叫不醒了", "我叫不醒我妈", "叫不醒我老伴了", "怎么都醒不过来",
        "他倒在厕所里叫了好几声都没反应", "Grandma won't wake up", "Dad is unresponsive", "She collapsed", "My husband collapsed",
        "Someone collapsed", "I've collapsed", "I'm okay, I've collapsed", "我气喘得厉害", "我气喘病犯了", "I'm not okay to walk",
        "我不好麻烦你们过来一下", "我没事，就是有点气短", "我没事，就是看不清")
    ANSWER_NOT_FINE = ("我奶奶上次晕过去了，你说要不要紧", "A man passed out on the subway", "新闻里说一个老人晕过去了",
                       "我也不知道有没有事", "我是不是没事", "我没事吗", "I'm not sure I'm okay", "She passed out on the show",
                       # eleventh review: fine beside anything else is not fine
                       "我摔了一下，没事", "我没事，就是有点累了想睡", "I'm okay, just a bit shaken",
                       # twelfth review: cut at a pause, a near miss, a "please" beside "fine"
                       "我没事，就是", "我没事，只是", "我没事就是很", "我没事就是起来", "I'm fine, just a bit", "I'm okay, just",
                       "I'm fine, it's just", "差点晕倒", "我刚才差点晕倒了", "I'm fine. Please. Please",
                       # thirteenth review
                       "还行，就是腿有点软，使不上劲", "没啥事，就是眼前有点模糊", "没什么大碍，就是腰直不起来", "不碍事，就是手抖得厉害",
                       "I feel fine, my chest just feels heavy", "I'm doing okay, my hip is killing me", "I'm alright-ish, my arm went numb",
                       "Doing fine, just can't feel my face", "不用管我", "我没事吧", "No, I'm fine... no")
    ANSWER_NOT_HELP = ("这部电影并不好看", "我没骗你", "还是找一下遥控器吧", "其实不好说", "这个还是要的",
                       "这部电影一点都不好笑", "I am not okay with that", "他这样做并不好", "其实有事要跟你说")
    ANSWER_FINE = ("我没事", "我好着呢", "我没有跌倒，我没事", "I didn't faint, I'm fine", "不用了，谢谢",
                   # twelfth review
                   "我没事，我不好老麻烦你们", "I haven't fainted, I'm fine", "No, I'm alright",
                   # thirteenth review
                   "没事儿", "我没事儿", "没事儿没事儿", "谢谢关心，我没事", "我没事，你忙你的吧", "没事，我在做饭", "没事，我睡觉呢",
                   "我很好，好得很", "Yeah, I'm fine", "Yes, I'm okay", "Yep, all good", "Sure, I'm fine", "I'm fine, thanks for asking",
                   "I'm okay, thanks for checking", "No, no, I'm fine", "No worries, I'm fine", "I'm fine, I was asleep", "No, estoy bien",
                   "Sí, estoy bien", "Estoy bien, no necesito ayuda", "Estoy bien, no se preocupe", "我没事，快要睡了",
                   "I'm fine, almost done here",
                   "没事没事，我在看电视", "不需要帮助", "不用叫人", "I'm okay, thank you", "I don't need help", "I'm not hurt",
                   "No thanks, I'm just resting", "Nothing's wrong", "Don't worry about me", "大丈夫です", "괜찮아요", "Ça va, merci",
                   "嗯，我没事，谢谢")
    TALK_HELP = ("我刚才晕过去了", "I just passed out", "我没事，刚刚晕过去了", "我一个人晕过去了", "我一个人在家晕过去了",
                 "他昏过去了叫不醒", "我看电视的时候晕过去了", "我和朋友说话的时候晕过去了", "I was in the bathroom and passed out",
                 "我妈说我刚才晕倒了",
                 # twelfth review
                 "我刚才剧烈咳嗽，晕过去了", "其实我刚才剧烈咳嗽了一阵，晕过去了", "我没其他事，就是刚才晕过去了", "家里没有人，突然就晕过去了",
                 "我扶老伴上厕所的时候晕过去了", "我看电视剧的时候晕过去了", "I was helping my wife and passed out",
                 "I was on the phone with my daughter and blacked out",
                 # thirteenth review
                 "婆婆叫不醒了", "My wife collapsed", "I've collapsed and can't reach the phone", "我扶妈妈上厕所的时候晕过去了",
                 "我和妈妈说话的时候晕过去了", "我陪爸爸散步的时候昏过去了", "我给姐姐打电话的时候晕过去了", "我刚想叫妈妈就晕过去了",
                 "早上陪老伴散步突然晕过去了")
    TALK_NOT_HELP = ("我奶奶上次晕过去了，你说要不要紧", "I never passed out in my life", "电视剧里女主角昏过去了",
                     "A man passed out on the subway", "新闻里说一个老人晕过去了", "I am not okay with that", "这部电影一点都不好笑",
                     "这个还是要的", "其实有事要跟你说", "我看电视剧女主角昏过去了", "I saw a man who passed out", "这个架子站不稳",
                     # twelfth review
                     "灯没反应", "遥控器按了半天没反应", "The TV is not responding", "The app is unresponsive", "The bridge collapsed",
                     "这孩子早上总是叫不醒", "我明天想去医院看看", "他跑得气喘吁吁")
    # thirteenth review: these stay talk
    TAKEN_BACK = ("我说没事是骗你的", "我不好，不是没事", "其实我不太好", "没事才怪", "其实还是叫一下吧", "I lied, I'm not fine",
                  "I'm fine. No wait, I am not okay", "其实我不太好哦", "其实我不太好你过来一下", "其实我一点都不好我想去医院",
                  "Actually I'm not okay, to be honest", "其实还是叫吧", "那还是叫吧", "还是要人来", "还是要叫", "我一个人晕过去了",
                  "actually no I lied", "其实我有事",
                  # twelfth review: the second half of an answer cut at a pause, and "do call someone"
                  "腿麻了，站不了", "难受", "腿没知觉了", "my legs won't hold me", "其实叫一下吧", "其实叫他们来吧", "其实要叫一下",
                  "其实喊一下吧",
                  # thirteenth review
                  "说实话一点都不好", "唉，一点也不好", "其实我不好麻烦你们过来看看", "其实我不好请你们来一下", "我有点气喘", "其实我气喘得厉害",
                  "Actually I'm not okay to walk", "I'm not okay to go to the bathroom by myself", "我扶妈妈上厕所的时候晕过去了")
    NOT_TAKEN_BACK = ("对", "是的", "要", "Yes.", "哎哟，不错哦", "我没骗你", "这个还是要的", "其实有事要跟你说", "那我还是要吧",
                      "I am not okay with that", "I lied", "我不好麻烦你们", "其实我有事想问你", "今天天气一点都不好",
                      "I'm not okay to drive")

    def test_answers(self):
        for said in self.ANSWER_HELP:
            self.assertEqual(U.by_rules(said, asking=True).kind, U.HELP, said)
        for said in self.ANSWER_NOT_FINE:
            self.assertNotEqual(U.by_rules(said, asking=True).kind, U.FINE, said)
        for said in self.ANSWER_NOT_HELP:
            self.assertNotEqual(U.by_rules(said, asking=True).kind, U.HELP, said)
        for said in self.ANSWER_FINE:
            self.assertEqual(U.by_rules(said, asking=True).kind, U.FINE, said)

    def test_talk(self):
        for said in self.TALK_HELP:
            self.assertEqual(U.by_rules(said).kind, U.HELP, said)
        for said in self.TALK_NOT_HELP:
            self.assertNotEqual(U.by_rules(said).kind, U.HELP, said)

    def test_taking_fine_back(self):
        for said in self.TAKEN_BACK:
            self.assertIsNotNone(Assistant._call_after_fine(said), said)
        for said in self.NOT_TAKEN_BACK:
            self.assertIsNone(Assistant._call_after_fine(said), said)


class AssistantTests(unittest.TestCase):
    def assistant(self, act=None, **voice):
        act = act or Act()
        return Assistant(settings(**voice), act), act

    def test_quiet_until_woken(self):
        a, act = self.assistant()
        self.assertEqual(hear(a, "开灯", 0).kind, U.LIGHT)
        self.assertEqual(act.done, [])

    def test_woken_by_name_it_answers_and_takes_a_command(self):
        a, act = self.assistant()
        hear(a, "你好小i", 0)
        self.assertEqual(act.done, [("say", "awake", "zh")])
        self.assertEqual(a.state(1000), "awake")
        hear(a, "把灯调成蓝色", 2000)
        self.assertEqual(act.done[1:], [("lights", {"on": True, "color": [0, 60, 255]}), ("say", "ok", "zh")])

    def test_wake_word_and_command_in_one_breath(self):
        a, act = self.assistant()
        hear(a, "Hi S2I, turn off the lights", 0, lang="en")
        self.assertEqual(act.done, [("lights", {"on": False}), ("say", "ok", "en")])

    def test_it_falls_asleep_again(self):
        a, act = self.assistant(awake_s=8)
        hear(a, "你好小i", 0)
        a.tick(8500)
        self.assertEqual(a.state(8500), "idle")
        hear(a, "开灯", 9000)
        self.assertEqual(len(act.done), 1)

    def test_the_wake_button(self):
        a, act = self.assistant()
        a.wake(0)
        self.assertEqual(a.state(100), "awake")

    def test_a_light_command_with_no_strip_says_so(self):
        a, act = self.assistant(Act(lights_online=False))
        hear(a, "你好小i，开灯", 0)
        self.assertEqual(act.done[-1], ("say", "lights_away", "zh"))

    def test_a_question_from_the_hub_is_asked_out_loud(self):
        a, act = self.assistant()
        a.care("care.check", CHECK, 0)
        self.assertEqual(act.done, [("say", "ask", "zh", "chime")])
        self.assertEqual(a.state(0), "asking")

    def test_someone_up_at_night_is_asked_softly_and_anyone_down_never(self):
        """The user, 11/24 (B-039): "可以通过语音助手轻声问询". The question about someone up at night and not back is
        said softly; one about someone down is never quiet, nor one with both open."""
        a, act = self.assistant()
        a.care("care.check", {"rule": "night", "place": "bed", "zone": None, "track": None}, 0)
        self.assertEqual(act.done, [("say", "ask", "zh", "chime")])
        self.assertTrue(act.quiet)
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        self.assertFalse(act.quiet)
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.care("care.check", {"rule": "night", "place": "bed", "zone": None, "track": None}, 0)
        self.assertFalse(act.quiet)

    def test_an_answer_needs_no_wake_word(self):
        a, act = self.assistant(Act(notes={"fine": [("care.cleared", {"reason": "said_fine"})]}))
        a.care("care.check", CHECK, 0)
        hear(a, "我没事", 3000)
        self.assertEqual(act.done[1:], [("spoken", "fine"), ("say", "fine", "zh")])
        self.assertEqual(a.state(3000), "idle")

    def test_saying_fine_ends_the_question_and_the_alarm_and_a_symptom_beside_it_does_not(self):
        """Through the assistant, while it asks and during the alarm, as the Hub has them (11/30 19:32; the user in the
        P3FD reply: "只要说我没事就可以", a cough beside it included)."""
        for said, lang, ends in (("Hey, I'm fine.", "en", True), ("我 fine now.", "zh", True), ("嘿，我没事。", "zh", True),
                                 ("我没事，我还咳。", "zh", True), ("I'm fine um", "en", True),
                                 ("我没事，有点喘", "zh", False), ("I'm okay, I hit my head", "en", False)):
            for kind, detail in (("care.check", CHECK), ("care.alert", FLOOR)):
                a, act = self.assistant(Act(notes={"fine": [("care.cleared", {"reason": "said_fine"})]}))
                a.care(kind, detail, 0)
                hear(a, said, 3000, lang)
                self.assertEqual(("spoken", "fine") in act.done, ends, (said, kind))

    def test_a_clear_answer_with_a_question_about_themselves_after_it_is_the_answer(self):
        """11/29 ("有些简单问题也听不懂"): asked how they are, "No need to call anyone. I'm okay?" was asked again; the
        installed Hub took it as fine. The question after the answer takes nothing back; the question alone is no answer."""
        for said, lang in (("No need to call anyone. I'm okay?", "en"), ("Don't call my nurse. I'm okay?", "en"),
                           ("不用叫人。我没事吧？", "zh"), ("我不用叫人，我还好吗？", "zh"), ("我没事。我还好吧？", "zh")):
            a, act = self.assistant(Act(notes={"fine": [("care.cleared", {"reason": "said_fine"})]}))
            a.care("care.check", CHECK, 0)
            hear(a, said, 3000, lang)
            self.assertIn(("spoken", "fine"), act.done, said)
        for said, lang in (("I'm okay?", "en"), ("我没事吧？", "zh"), ("No need. Am I bleeding?", "en"), ("不用叫人。我摔倒了。", "zh")):
            a, act = self.assistant(Act(notes={"fine": [("care.cleared", {"reason": "said_fine"})]}))
            a.care("care.check", CHECK, 0)
            hear(a, said, 3000, lang)
            self.assertNotIn(("spoken", "fine"), act.done, said)

    def test_fine_from_the_floor_is_answered_as_such(self):
        """Ended, and still read as on the floor in view: they are told they will be asked again (care.FINE_HOLD_MS)."""
        a, act = self.assistant(Act(notes={"fine": [("care.cleared", {**FLOOR, "lost": False, "reason": "said_fine"})]}))
        a.care("care.check", FLOOR, 0)
        hear(a, "我没关系", 3000)
        self.assertEqual(act.done[-1], ("say", "fine_floor", "zh"))

    def test_fine_about_a_fall_out_of_view_is_plain_fine(self):
        """11/27: someone sitting at a desk, read as on the floor where the radar lost them, said "我没事": the concern
        ends, and nobody in view is on the floor, so nothing is said of being on the floor."""
        a, act = self.assistant(Act(notes={"fine": [("care.cleared", {**FLOOR, "lost": True, "reason": "said_fine"})]}))
        a.care("care.check", FLOOR, 0)
        hear(a, "我说了我没事", 3000)
        self.assertEqual(act.done[-1], ("say", "fine", "zh"))

    def test_fine_during_the_alarm_ends_it_and_says_so(self):
        """11/27: "我说了我没事，他还一直再报警". The Hub ends the alarm (Hub._end_concerns); it says the alarm is off."""
        class Ends(Act):
            def spoken(self, answer):
                self.done.append(("spoken", answer))
                if answer == "fine":
                    self.assistant.care("care.cleared", {**FLOOR, "lost": False, "reason": "said_fine"}, self.assistant._clock)
                return [("care.cleared", {**FLOOR, "lost": False, "reason": "said_fine"})]
        act = Ends()
        a, act = self.assistant(act)
        act.assistant = a
        a.care("care.alert", FLOOR, 0)
        self.assertEqual(a.state(1000), "alarm")
        hear(a, "我没事", 5000)
        self.assertEqual(act.done[-1], ("say", "fine_stopped", "zh"))
        self.assertNotIn(("sound", "alarm"), act.done[act.done.index(("spoken", "fine")):], "no siren after it")
        self.assertEqual(a.state(5000), "idle")

    def test_the_alarm_sent_away_ends_the_alarm_and_a_fall_beside_it_tells_staff(self):
        """B-179 with review P3DA: "Turn the alarm off please" ends a real alarm; "Turn the alarm." does not; a fall said
        beside the alarm sent away, or beside "not a false alarm", tells staff at once."""
        class Ends(Act):
            def spoken(self, answer):
                self.done.append(("spoken", answer))
                if answer == "fine":
                    self.assistant.care("care.cleared", {**FLOOR, "lost": False, "reason": "said_fine"}, self.assistant._clock)
                return [("care.cleared", {**FLOOR, "lost": False, "reason": "said_fine"})] if answer == "fine" else []
        for said, lang in (("Turn the alarm off please.", "en"), ("Please turn off the alarm.", "en"), ("关掉警报", "zh"),
                           ("是误报", "zh"), ("我没是", "zh"), ("Don't worry. Please turn off the alarm.", "en"),
                           ("Don't worry, I'm fine, turn off the alarm.", "en"), ("关掉警报吧", "zh"),
                           ("我没事，关掉警报吧", "zh"), ("不用。", "zh"), ("No.", "en")):
            act = Ends()
            a, act = self.assistant(act)
            act.assistant = a
            a.care("care.alert", FLOOR, 0)
            hear(a, said, 5000, lang=lang)
            self.assertEqual(act.done.count(("spoken", "fine")), 1, said)
            self.assertEqual(a.state(5000), "idle", said)
        # half said, or the alarm kept: "不用关闭警报" became fine once "不用" was taken out first (review P3DB)
        for said, lang in (("Turn the alarm.", "en"), ("Switch the alarm.", "en"), ("不用关闭警报", "zh"), ("不用取消警报", "zh"),
                           ("不需要关这个警报", "zh"), ("No need to turn off the alarm.", "en"),
                           ("You don't have to stop the alarm.", "en"), ("不用现在关闭警报", "zh"), ("不用关掉警报", "zh"),
                           ("不需要现在关闭警报", "zh"), ("不用现在把这个警报关掉", "zh"), ("不需要现在把这个警报关掉", "zh"),
                           ("不用现在，关掉警报", "zh"), ("不用现在，取消报警", "zh"), ("Do not, please, turn off the alarm.", "en"),
                           ("不要麻烦你关掉警报", "zh"), ("不要麻烦你现在关掉警报", "zh"), ("警报关了？", "zh"), ("是误报？", "zh"),
                           ("Turn off the alarm?", "en"), ("关掉警报？不用了。", "zh"), ("Turn off the alarm? No need.", "en"),
                           ("警报关了对吧。", "zh"), ("我没事？", "zh"), ("I'm fine?", "en"), ("我没是？", "zh"),
                           ("不用？", "zh"), ("No?", "en"), ("No...", "en"), ("不用吧", "zh"), ("不需要吧", "zh"),
                           ("不用叫人吧", "zh"), ("我没事儿吧。", "zh"), ("我没问题吧", "zh"), ("没事吧，关掉警报", "zh"),
                           ("我没事么", "zh")):
            act = Ends()
            a, act = self.assistant(act)
            act.assistant = a
            a.care("care.alert", FLOOR, 0)
            hear(a, said, 5000, lang=lang)
            self.assertNotIn(("spoken", "fine"), act.done, said)
            self.assertEqual(a.state(5000), "alarm", said)
        for said, lang in (("这不是误报，我摔倒了", "zh"), ("关掉警报，我摔倒了", "zh"), ("没是，我摔倒了", "zh"),
                           ("It's not a false alarm, I fell.", "en"), ("不用关闭警报，我摔倒了", "zh"),
                           ("不用现在把这个警报关掉，我摔倒了", "zh"), ("不用现在，关掉警报，我摔倒了", "zh"),
                           ("不用麻烦你关掉警报，我摔倒了", "zh"), ("关掉警报？不用了，我摔倒了", "zh")):
            a, act = self.assistant()
            a.care("care.check", FLOOR, 0)
            hear(a, said, 3000, lang=lang)
            self.assertIn(("spoken", "help"), act.done, said)
            self.assertNotIn(("spoken", "fine"), act.done, said)

    def test_the_alarm_kept_said_to_a_question_leaves_it_open(self):
        """Review P3DC: "不用现在关闭警报" said to the question ended the concern."""
        for said in ("不用现在关闭警报", "不用关掉警报", "Don't turn the alarm off.", "不用现在把这个警报关掉", "不用现在，关掉警报",
                     "不要麻烦你关掉警报", "是误报？", "关掉警报？不用了。"):
            a, act = self.assistant()
            a.care("care.check", FLOOR, 0)
            hear(a, said, 3000, lang="en" if said[0].isascii() else "zh")
            self.assertNotIn(("spoken", "fine"), act.done, said)
            self.assertIn(a.state(3000), ("asking", "listening"), said)

    def test_help_tells_staff(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        hear(a, "好痛，我起不来", 3000)
        self.assertEqual(act.done[1:], [("spoken", "help"), ("say", "help", "zh")])

    def test_a_call_for_help_needs_no_question_and_no_wake_word(self):
        a, act = self.assistant()
        hear(a, "救命啊", 0)
        self.assertEqual(act.done, [("spoken", "help"), ("say", "help", "zh")])

    def test_help_anytime_can_be_turned_off(self):
        a, act = self.assistant(help_anytime=False)
        hear(a, "救命", 0)
        self.assertEqual(act.done, [])

    def test_pain_said_with_nobody_asking_is_asked_about_not_told(self):
        """"好痛" may be said to someone else in the room, so staff are not told; but it is asked about, at most every
        2 minutes: "我摔倒了" and "叫救护车" said to nobody were heard as nothing (review of 11/23, B-030)."""
        a, act = self.assistant()
        hear(a, "我腿好痛", 0)
        self.assertEqual(act.done, [("say", "confirm_help", "zh")])
        hear(a, "我腿好痛", 60_000)
        self.assertNotIn(("spoken", "help"), act.done)

    def test_unclear_is_asked_again_then_left_to_the_hubs_timers(self):
        a, act = self.assistant(Act(llm=U.Meaning(U.UNCLEAR, source="llm")), max_asks=2)
        a.care("care.check", CHECK, 0)
        hear(a, "嗯……", 3000)
        self.assertEqual(act.done[-1], ("say", "ask_again", "zh"))
        hear(a, "嗯……", 6000)
        self.assertEqual(len([d for d in act.done if d[0] == "say"]), 2)
        self.assertNotIn(("spoken", "fine"), act.done)

    def test_silence_asks_again_once_then_waits(self):
        a, act = self.assistant(max_asks=2)
        a.care("care.check", CHECK, 0)
        a.tick(ANSWER_WAIT_MS + 1)
        self.assertEqual(act.done[-1], ("say", "ask_again", "zh"))
        a.tick(3 * ANSWER_WAIT_MS)
        self.assertEqual(len(act.done), 2)

    def test_the_model_is_asked_only_what_the_rules_cannot_place(self):
        act = Act(notes={"fine": []}, llm=U.Meaning(U.FINE, source="llm"))
        a, _ = self.assistant(act)
        a.care("care.check", CHECK, 0)
        hear(a, "我没事", 1000)
        self.assertEqual(act.llm_asked, [])
        a.care("care.check", {"track": 2, "floor": False}, 2000)
        a.answered = False
        hear(a, "我刚才在找眼镜呢", 3000)
        self.assertEqual(act.llm_asked, ["我刚才在找眼镜呢"])
        # the model's "fine" is never taken: asked again (thirteenth review)
        self.assertNotIn(("spoken", "fine"), act.done[2:])
        self.assertEqual(act.done[-1][:2], ("say", "ask_again"))

    def test_the_model_is_never_asked_about_talk_nobody_meant_for_it(self):
        act = Act(llm=U.Meaning(U.HELP, source="llm"))
        a, _ = self.assistant(act)
        hear(a, "今天天气不错", 0)
        self.assertEqual((act.llm_asked, act.done), ([], []))

    def test_staff_told_is_said_and_the_alarm_sounds_until_it_ends(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.care("care.alert", FLOOR, 60_000)
        self.assertEqual(act.done[1:], [("say", "told", "zh"), ("sound", "alarm")])
        a.care("care.cleared", FLOOR, 90_000)
        self.assertEqual(act.done[-1], ("stop",))
        self.assertEqual(a.state(90_000), "idle")

    def test_the_alarm_ends_when_the_concern_ends_under_a_new_track(self):
        """11/20: the radar gave the person a new track; the concern ended under it and the alarm sounded on."""
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.care("care.alert", FLOOR, 60_000)
        a.care("care.adopted", {"track": 2, "floor": True, "was": 1}, 70_000)
        self.assertEqual(a.state(70_000), "alarm")
        a.care("care.cleared", {"track": 2, "floor": True, "reason": "someone_there"}, 90_000)
        self.assertEqual(act.done[-1], ("stop",))
        self.assertEqual(a.state(90_000), "idle")

    def test_a_concern_carried_over_is_not_ended_by_the_old_track(self):
        a, act = self.assistant()
        a.care("care.alert", FLOOR, 60_000)
        a.care("care.adopted", {"track": 2, "floor": True, "was": 1}, 70_000)
        a.care("care.cleared", FLOOR, 80_000)   # nothing of the old track is left to end
        self.assertEqual(a.state(80_000), "alarm")

    def test_sent_away_it_says_so_and_stops_listening(self):
        """11/20: "让他退下，或者退出，他就要自己退出"."""
        for words in ("退下", "你退下吧", "退出", "好的，你可以走了", "没别的事了，谢谢", "That's all, thanks", "Goodbye"):
            a, act = self.assistant()
            a.wake(0)
            hear(a, words, 1000)
            self.assertEqual(act.done[-1][:2], ("say", "bye"), words)
            self.assertEqual(a.state(1500), "idle", words)
            self.assertIsNone(a.awake_until, words)

    def test_sent_away_it_does_not_take_what_is_said_next(self):
        a, act = self.assistant()
        a.wake(0)
        hear(a, "退下吧", 1000)
        said = len(act.done)
        hear(a, "把灯调成蓝色", 3000)
        self.assertEqual(len([d for d in act.done[said:] if d[0] == "lights"]), 0)

    def test_going_away_is_never_an_answer_to_whether_they_are_alright(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        hear(a, "退下", 20_000)
        self.assertNotIn(("spoken", "fine"), act.done)
        self.assertNotEqual(U.by_rules("退下", asking=True).kind, U.FINE)
        self.assertNotEqual(U.by_rules("退下", asking=True).kind, U.DISMISS)

    def test_a_misheard_go_away_still_sends_it_away(self):
        """11/20: "退下" was written down as "退一下"."""
        for words in ("退一下", "你退一下吧"):
            self.assertEqual(U.by_rules(words).kind, U.DISMISS, words)

    def test_asking_for_a_thing_is_not_a_call_for_help(self):
        """11/20: "帮我拿东西不算求助"."""
        for words in ("妈，你帮我把遥控器递过来", "帮我拿一下水杯", "麻烦你帮我倒杯水", "Help me find the remote"):
            self.assertNotEqual(U.by_rules(words).kind, U.HELP, words)

    def test_help_with_a_thing_in_it_is_still_help_when_it_is(self):
        for words in ("帮我把护士叫来", "帮我拿药，我好疼", "帮我扶起来", "帮我拿手机，我起不来了", "帮帮我",
                      "Help me get up", "Help me, call the nurse"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)

    def test_someone_down_or_unwell_asking_for_a_thing_is_still_help(self):
        """11/20 review: the errand rule hid these, which were calls for help before it."""
        for words in ("帮我拿一下手机，我倒在地上了", "帮我把手机拿过来，我在地上", "帮我拿一下药，我好难受", "帮我拿药，我喘不上气",
                      "帮我拿一下药，我头好晕", "帮我拿一下手机，帮帮我", "帮我拉我一把", "帮我带我去厕所",
                      "help me get my phone, I'm on the floor", "help me get to the bathroom", "help me move",
                      "Help me find my phone. Help me", "help me find my inhaler, I can't breathe", "I can't breathe"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)

    def test_while_it_asks_after_someone_a_thing_asked_for_is_still_help(self):
        """Someone on the floor asking for their phone may well need a person: no change to how that is heard."""
        self.assertEqual(U.by_rules("帮我拿一下手机", asking=True).kind, U.HELP)

    def test_a_request_with_a_goodbye_word_in_it_is_still_the_request(self):
        for words in ("退出勿扰模式", "把灯关了再走", "别走开", "我要去休息了，把灯关了"):
            self.assertNotEqual(U.by_rules(words).kind, U.DISMISS, words)

    def test_in_a_conversation_another_voice_is_not_answered(self):
        """11/20: "多人下肯定很吵，需要分别声音"."""
        a, act = self.assistant()
        a.keyword(0, alone=True, voice=ME)
        before = len(act.done)
        self.assertEqual(heard(a, "把灯调成蓝色", 2000, SOMEONE).kind, U.OTHER_VOICE)
        self.assertEqual(act.done[before:], [])
        heard(a, "把灯调成蓝色", 3000, ME_AGAIN)
        self.assertEqual(act.done[before][0], "lights")

    def test_another_voice_calling_for_help_is_always_heard(self):
        a, act = self.assistant()
        heard(a, "你好小i", 0, ME)
        heard(a, "救命", 2000, SOMEONE)
        self.assertIn(("spoken", "help"), act.done)

    def test_another_voice_the_rules_cannot_place_is_asked_about_before_it_is_let_go(self):
        """11/20 review: "我感觉怪怪的" from a voice judged different was dropped without the model being asked."""
        act = Act(llm=U.Meaning(U.HELP, source="llm"), thought={"intent": "help", "light": {}, "room": {}, "say": "x"})
        a, _ = self.assistant(act)
        heard(a, "你好小i", 0, ME)
        self.assertNotEqual(heard(a, "我感觉怪怪的", 2000, SOMEONE).kind, U.OTHER_VOICE)
        self.assertEqual(act.llm_asked, ["我感觉怪怪的"])
        self.assertEqual(act.done[-1][:2], ("say", "confirm_help"))

    def test_yes_to_shall_i_call_the_staff_from_another_voice_calls_them(self):
        act = Act(thought={"intent": "help", "light": {}, "room": {}, "say": "x"})
        a, _ = self.assistant(act)
        heard(a, "你好小i", 0, ME)
        heard(a, "我胸口好闷", 2000, ME)
        heard(a, "是的", 4000, SOMEONE)
        self.assertIn(("spoken", "help"), act.done)

    def test_what_comes_after_the_goodbye_is_still_heard(self):
        """11/20 review: "拜拜。哎呀我摔倒了" said bye and stopped listening; the fall was never read."""
        a, act = self.assistant()
        heard(a, "你好小i", 0, ME)
        self.assertEqual(heard(a, "拜拜。哎呀我摔倒了", 2000, ME).kind, U.HELP)
        self.assertIn(("spoken", "help"), act.done)
        self.assertNotIn("bye", [d[1] for d in act.done if d[0] == "say"])

    def test_small_talk_after_the_goodbye_is_not_answered(self):
        a, act = self.assistant(Act(thought={"intent": "chat", "light": {}, "room": {}, "volume": None, "say": "不客气呀"}))
        heard(a, "你好小i", 0, ME)
        heard(a, "退下吧。谢谢你呀小朋友", 2000, ME)
        self.assertEqual(act.done[-1][:2], ("say", "bye"))
        self.assertIsNone(a.awake_until)

    def test_going_away_never_cuts_off_the_question_that_came_meanwhile(self):
        """11/20 review: a clause waiting on the model, the Hub then asked after someone, and "退下吧" stopped the question
        for good (and with an alert, the siren)."""
        from s2i_hub.voice import assistant as A
        a, act = self.assistant(Act(thought={"intent": "chat", "light": {}, "room": {}, "volume": None, "say": "晴天"}))

        async def slow(text, lang):
            await asyncio.sleep(.05)
            return act.thought
        act.think = slow

        async def go():
            with mock.patch.object(A, "THINK_FILLER_S", 1):
                talk = asyncio.ensure_future(a.heard("今天天气怎么样？退下吧", "zh", 1000, voice=ME))
                await asyncio.sleep(.01)
                a.care("care.check", FLOOR, 1100)
                await talk
        a.wake(0, voice=ME)
        asyncio.run(go())
        self.assertNotIn(("stop",), act.done[act.done.index(("say", "ask", "zh", "chime")):])
        self.assertNotIn("bye", [d[1] for d in act.done if d[0] == "say"])
        self.assertTrue(a.asking)

    def test_going_away_lets_go_of_an_answer_still_being_thought_out(self):
        a, act = self.assistant(Act(thought={"intent": "chat", "light": {}, "room": {}, "volume": None, "say": "从前有座山"}))

        async def slow(text, lang):
            await asyncio.sleep(.05)
            return act.thought
        act.think = slow

        async def go():
            story = asyncio.ensure_future(a.heard("讲个故事", "zh", 1000, voice=ME))
            await asyncio.sleep(.01)
            await a.heard("退下", "zh", 1500, voice=ME)
            await story
        a.wake(0, voice=ME)
        asyncio.run(go())
        said = [d[1] for d in act.done if d[0] == "say"]
        self.assertEqual(said[-1], "bye")
        self.assertNotIn("custom", said)

    def test_someone_who_interrupts_by_name_is_then_listened_to(self):
        """11/20 review: after a barge the earlier speaker's voice was kept and the new one filtered."""
        a, act = self.assistant()
        heard(a, "你好小i", 0, ME)
        a.barge(2000)
        heard(a, "把灯关了", 3000, SOMEONE)
        self.assertIn(("lights", {"on": False}), act.done)
        self.assertEqual(heard(a, "开灯", 5000, ME).kind, U.LIGHT, "nobody's voice is known after a barge: no filter")

    def test_a_new_wake_word_forgets_the_last_conversations_voice(self):
        a, act = self.assistant()
        heard(a, "你好小i", 0, ME)
        a.keyword(60_000)            # the name heard, but nothing written down after it:
        a.tick(64_000)               # it says it is listening
        heard(a, "把灯关了", 65_000, SOMEONE)
        self.assertIn(("lights", {"on": False}), act.done)

    def test_more_ways_of_sending_it_away(self):
        for words in ("好了，退下吧", "行了，退下", "谢谢，没别的事了", "Thank you, that's all", "ok thanks bye"):
            self.assertEqual(U.by_rules(words).kind, U.DISMISS, words)

    # Third review (11/20)

    def interrupted_while_thinking(self, sentence, interrupt):
        """sentence waits on a slow model in its first clause; interrupt(a) comes meanwhile."""
        a, act = self.assistant(Act(thought={"intent": "chat", "light": {}, "room": {}, "volume": None, "say": "晴天"}))

        async def slow(text, lang):
            await asyncio.sleep(.05)
            return act.thought
        act.think = slow

        async def go():
            talk = asyncio.ensure_future(a.heard(sentence, "zh", 1000, voice=ME))
            await asyncio.sleep(.01)
            await interrupt(a)
            await talk
        heard(a, "你好小i", 0, ME)
        asyncio.run(go())
        return a, act

    def test_a_fall_later_in_the_sentence_counts_whatever_came_meanwhile(self):
        async def check(a):
            a.care("care.check", FLOOR, 1100)

        async def barge(a):
            a.barge(1100)

        async def goodbye(a):
            await a.heard("退下", "zh", 1100, voice=ME)
        for name, interrupt in (("the fall question", check), ("its name", barge), ("a goodbye", goodbye)):
            _, act = self.interrupted_while_thinking("今天天气怎么样？我摔倒了", interrupt)
            self.assertIn(("spoken", "help"), act.done, name)

    def test_breathing_trouble_is_help_never_the_breathing_light(self):
        for words in ("我呼吸不过来了", "呼吸不了", "我没法呼吸", "我不能呼吸", "呼吸很困难", "喘不过来气", "透不上气", "上不来气",
                      "我快窒息了", "I can not breathe", "I can't breath", "trouble breathing", "I'm struggling to breathe",
                      "I can't catch my breath", "my chest is tight"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)
            self.assertEqual(U.by_rules(words, asking=True).kind, U.HELP, words)
        self.assertEqual(U.by_rules("把灯调成呼吸").light.get("effect"), "breathe", "with a light word it is still the light")

    def test_an_answer_that_only_sounds_like_the_light_is_not_a_light_command(self):
        for words in ("我眼前都是星星", "I see stars", "我突然看不见了"):
            self.assertNotEqual(U.by_rules(words, asking=True).kind, U.LIGHT, words)
        self.assertNotEqual(U.by_rules("我突然看不见了").kind, U.LIGHT)

    def test_another_voice_asked_about_while_the_question_begins_is_an_answer(self):
        act = Act(thought={"intent": "help", "light": {}, "room": {}, "volume": None, "say": ""})
        a, _ = self.assistant(act)

        async def slow(text, asking):
            await asyncio.sleep(.05)
            return U.Meaning(U.HELP, source="llm")
        act.llm = slow

        async def go():
            talk = asyncio.ensure_future(a.heard("我感觉怪怪的", "zh", 2000, voice=SOMEONE))
            await asyncio.sleep(.01)
            a.care("care.check", FLOOR, 2100)
            await talk
        heard(a, "你好小i", 0, ME)
        asyncio.run(go())
        said = [d[1] for d in act.done if d[0] == "say"]
        self.assertNotIn("confirm_help", said, "nothing said over the question")
        self.assertIn(("spoken", "help"), act.done, "taken as the answer: help")

    def test_distress_beside_an_errand_is_still_help(self):
        for words in ("帮我拿一下速效救心丸", "帮我拿一下药，我心脏不好", "帮我把手机拿过来，我躺在地板上", "帮我拿手机，我不行了",
                      "帮我拿手机，我出血了", "帮我拿纸巾，我流鼻血了", "帮我拿杯水，我噎住了", "帮我找一下护工", "帮我找一下阿姨",
                      "help me get my medicine, I'm having a heart attack", "help me get my phone, I think I'm having a stroke",
                      "help me get some water, I'm choking", "help me get my phone, I'm on the ground", "help me get out of bed",
                      "help me get out of the tub", "help me get my inhaler", "help me get my daughter", "幫幫我拿一下手機",
                      "help me getting up is hard"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)
        for words in ("妈，你帮我把遥控器递过来", "帮我把我的眼镜拿来", "help me find my glasses", "Help me find the remote"):
            self.assertNotEqual(U.by_rules(words).kind, U.HELP, words)

    def test_a_shall_i_call_the_staff_still_waiting_survives_a_later_goodbye(self):
        act = Act(thought={"intent": "help", "light": {}, "room": {}, "volume": None, "say": ""})
        a, _ = self.assistant(act)

        async def slow(text, lang):
            await asyncio.sleep(.05)
            return {"intent": "help", "light": {}, "room": {}, "volume": None, "say": ""}
        act.think = slow

        async def go():
            first = asyncio.ensure_future(a.heard("我感觉怪怪的", "zh", 1000, voice=ME))
            await asyncio.sleep(.01)
            await a.heard("退下吧", "zh", 1100, voice=ME)
            await first
            await a.heard("是的", "zh", 3000, voice=ME)
        heard(a, "你好小i", 0, ME)
        asyncio.run(go())
        self.assertIn(("say", "confirm_help", "zh"), act.done)
        self.assertIn(("spoken", "help"), act.done)

    def answers_while_a_filler_plays(self, then_sentence):
        """A story waits on a slow model and its "let me think" is cut off (its 'then' never comes)."""
        from s2i_hub.voice import assistant as A
        act = Act(thought={"intent": "chat", "light": {}, "room": {}, "volume": None, "say": "从前有座山"})
        a, _ = self.assistant(act)
        act.say = lambda key, lang, chime=False, then=None, text=None, parts=None: act.done.append(("say", key))

        async def slow(text, lang):
            await asyncio.sleep(.3)
            return act.thought
        act.think = slow

        async def go():
            with mock.patch.object(A, "THINK_FILLER_S", .05):
                story = asyncio.ensure_future(a.heard("讲个故事", "zh", 1000, voice=ME))
                await asyncio.sleep(.15)   # "let me think" is being said
                started = asyncio.get_running_loop().time()
                await a.heard(then_sentence, "zh", 1500, voice=ME)
                said_at = asyncio.get_running_loop().time() - started
                await story
                return said_at
        heard(a, "你好小i", 0, ME)
        return asyncio.run(go()), act

    def test_a_goodbye_while_let_me_think_plays_is_said_at_once_and_the_story_dropped(self):
        waited, act = self.answers_while_a_filler_plays("退下")
        self.assertLess(waited, 1)
        said = [d[1] for d in act.done if d[0] == "say"]
        self.assertEqual(said[-1], "bye")
        self.assertNotIn("custom", said)

    def test_a_call_for_help_while_let_me_think_plays_is_answered_at_once(self):
        waited, act = self.answers_while_a_filler_plays("救命")
        self.assertLess(waited, 1, "help is said at once, not after the filler's wait")
        said = [d[1] for d in act.done if d[0] == "say"]
        self.assertEqual(said[-1], "help")
        self.assertNotIn("custom", said)

    def test_the_first_voice_after_the_wake_button_does_not_lock_the_conversation(self):
        a, act = self.assistant()
        a.wake(0)   # the Wake button: nobody's voice
        heard(a, "今天天气不错", 1000, SOMEONE)   # the television
        self.assertEqual(heard(a, "开灯", 2000, ME).kind, U.LIGHT)

    def test_its_name_while_it_asks_after_someone_does_not_cut_off_the_question(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        before = list(act.done)
        heard(a, "你好小i", 2000, ME)
        a.barge(3000)
        self.assertEqual(act.done, before, "no stop and no 'I'm here' over the question")
        self.assertTrue(a.asking)

    def test_stop_after_a_goodbye_keeps_it_sent_away(self):
        a, act = self.assistant()
        heard(a, "你好小i", 0, ME)
        heard(a, "拜拜。别说了", 2000, ME)
        self.assertIsNone(a.awake_until)

    def test_a_light_asked_for_politely_is_a_light_command(self):
        self.assertEqual(U.by_rules("帮我开一下灯").kind, U.LIGHT)

    # Fourth review (11/20)

    def another_voice_as_the_question_begins(self, words, answer):
        act = Act()
        a, _ = self.assistant(act)

        async def slow(text, asking):
            await asyncio.sleep(.05)
            return answer
        act.llm = slow

        async def go():
            talk = asyncio.ensure_future(a.heard(words, "zh", 2000, voice=SOMEONE))
            await asyncio.sleep(.01)
            a.care("care.check", FLOOR, 2100)
            return await talk
        heard(a, "你好小i", 0, ME)
        return asyncio.run(go()), a, act

    def test_a_remark_said_before_the_question_is_no_answer_to_it(self):
        for words in ("你坐吧。没事", "明天多云转晴"):
            meaning, a, act = self.another_voice_as_the_question_begins(words, U.Meaning(U.NONE, source="llm"))
            self.assertEqual(meaning.kind, U.OTHER_VOICE, words)
            self.assertNotIn(("spoken", "fine"), act.done, words)
            self.assertEqual(a.asks, 1, f"{words}: the question is not asked again over itself")

    def test_cannot_stand_up_is_never_i_am_fine(self):
        for words in ("我站不起来", "站不起来", "坐不起来", "没法起来", "不能起来", "起来不了", "腿软站不起来", "I can not get up",
                      "I can't stand up"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)
            self.assertEqual(U.by_rules(words, asking=True).kind, U.HELP, words)
        self.assertEqual(U.by_rules("我自己能起来了", asking=True).kind, U.FINE)
        self.assertNotEqual(U.by_rules("我想不起来了").kind, U.HELP, "not remembering is no call")

    def test_after_a_goodbye_distress_only_the_model_hears_is_still_asked_about(self):
        act = Act(llm=U.Meaning(U.HELP, source="llm"))
        a, _ = self.assistant(act)
        heard(a, "你好小i", 0, ME)
        heard(a, "好了，退下吧。我感觉怪怪的", 2000, ME)
        said = [d[1] for d in act.done if d[0] == "say"]
        self.assertEqual(said[-1], "confirm_help")
        self.assertNotIn("bye", said)

    def test_after_i_am_fine_from_the_floor_a_call_is_still_heard(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        hear(a, "我没事", 20_000)
        hear(a, "其实我起不来了", 30_000)
        self.assertEqual([d for d in act.done if d == ("spoken", "help")], [("spoken", "help")])

    def test_its_name_heard_by_the_spotter_says_nothing_over_the_question_or_the_alarm(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        before = list(act.done)
        a.keyword(1000, alone=True, voice=ME)
        a.keyword(2000)
        a.tick(6000)
        a.wake(7000)   # the Wake button
        self.assertEqual(act.done, before)
        a.care("care.alert", FLOOR, 60_000)
        before = list(act.done)
        a.keyword(61_000)
        a.tick(65_000)
        a.barge(66_000)
        self.assertEqual(act.done, before, "its name does not cut off staff told or the siren")
        a.barge(67_000, stop=True)
        self.assertEqual(act.done[-1], ("stop",), "\"别说了\" quiets the siren; staff still come")

    def test_a_fall_beside_a_question_about_the_time_is_a_fall(self):
        for words in ("现在几点了，我摔倒了", "what time is it, I fell", "今天几号，我摔倒了", "what can you do, I fell"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)
        self.assertEqual(U.by_rules("现在几点了").kind, U.TIME)
        self.assertEqual(U.by_rules("你能帮我做什么").kind, U.ABILITIES)

    def test_their_own_distress_only_the_model_heard_counts_when_the_question_begins(self):
        act = Act(thought={"intent": "help", "light": {}, "room": {}, "volume": None, "say": ""})
        a, _ = self.assistant(act)

        async def slow(text, lang):
            await asyncio.sleep(.05)
            return act.thought
        act.think = slow

        async def go():
            talk = asyncio.ensure_future(a.heard("我感觉怪怪的", "zh", 1000, voice=ME))
            await asyncio.sleep(.01)
            a.care("care.check", {"track": 1, "floor": False}, 1100)
            await talk
        heard(a, "你好小i", 0, ME)
        asyncio.run(go())
        self.assertIn(("spoken", "help"), act.done)
        self.assertIsNone(a.confirming_ms)

    def test_no_let_me_think_after_bye(self):
        from s2i_hub.voice import assistant as A
        act = Act(thought={"intent": "chat", "light": {}, "room": {}, "volume": None, "say": "从前有座山"})
        a, _ = self.assistant(act)

        async def slow(text, lang):
            await asyncio.sleep(.3)
            return act.thought
        act.think = slow

        async def go():
            with mock.patch.object(A, "THINK_FILLER_S", .1):
                story = asyncio.ensure_future(a.heard("讲个故事", "zh", 1000, voice=ME))
                await asyncio.sleep(.05)   # before "let me think"
                await a.heard("拜拜", "zh", 1500, voice=ME)
                await story
        heard(a, "你好小i", 0, ME)
        asyncio.run(go())
        said = [d[1] for d in act.done if d[0] == "say"]
        self.assertEqual(said, ["awake", "bye"])

    def test_everyday_errands_and_figures_of_speech_call_nobody(self):
        for words in ("帮我拿一下遥控器，我想看电视", "帮我拿杯水，我渴了", "帮我把我手机拿过来", "帮我拿一下药",
                      "help me find the remote, I want to watch TV", "what a stroke of luck", "you gave me a heart attack",
                      "这天气热得让人窒息", "呼吸灯开不了"):
            self.assertNotEqual(U.by_rules(words).kind, U.HELP, words)

    def test_a_no_asked_back_in_the_conversation_still_waits(self):
        """Review P3DJ: in a conversation "No?" lost its question mark between sentences, and refused the question."""
        thought = {"intent": "help", "light": {}, "room": {}, "volume": None, "say": ""}
        for said, lang in (("No?", "en"), ("不用？", "zh"), ("我没事？", "zh"), ("不用吧", "zh"), ("我没事么", "zh")):
            a, act = self.assistant(Act(thought=thought))
            heard(a, "你好小i", 0, ME)
            heard(a, "我感觉怪怪的", 1000, ME)
            self.assertIsNotNone(a.confirming_ms, said)
            before = len(act.done)
            heard(a, said, 3000, ME, lang=lang)
            self.assertEqual([d[1] for d in act.done[before:] if d[0] == "say"], ["confirm_help"], said)
            self.assertIsNotNone(a.confirming_ms, said)
            self.assertIsNone(a.refused_ms, said)
            heard(a, "是的", 4000, ME, lang=lang)
            self.assertIn(("spoken", "help"), act.done, said)
        for said, lang in (("No.", "en"), ("不用。", "zh")):
            a, act = self.assistant(Act(thought=thought))
            heard(a, "你好小i", 0, ME)
            heard(a, "我感觉怪怪的", 1000, ME)
            heard(a, said, 3000, ME, lang=lang)
            self.assertIsNone(a.confirming_ms, said)
            self.assertIsNotNone(a.refused_ms, said)
            self.assertNotIn(("spoken", "help"), act.done, said)
        for said, lang in (("No? I fell.", "en"), ("不需要？我摔倒了", "zh")):
            a, act = self.assistant(Act(thought=thought))
            heard(a, "你好小i", 0, ME)
            heard(a, "我感觉怪怪的", 1000, ME)
            heard(a, said, 3000, ME, lang=lang)
            self.assertIn(("spoken", "help"), act.done, said)

    def test_a_yes_or_a_call_after_a_no_asked_back_tells_staff(self):
        """Review P3DK: "No? Yes please." in one transcript was no answer, in the conversation and once it was over, and
        "不用？请叫工作人员。" once it was over: staff were never told."""
        thought = {"intent": "help", "light": {}, "room": {}, "volume": None, "say": ""}

        def asked_to_confirm(ended):
            a, act = self.assistant(Act(thought=thought))
            heard(a, "你好小i", 0, ME)
            heard(a, "我感觉怪怪的", 1000, ME)
            self.assertIsNotNone(a.confirming_ms)
            act.thought = None   # the model heard that one call only
            if ended:
                a.awake_until = None   # the conversation is over; the question still waits
            return a, act
        for ended in (False, True):
            for said, lang in (("No? Yes please.", "en"), ("不用？是的。", "zh"), ("我没事？叫吧。", "zh"), ("What? Yes.", "en"),
                               ("什么？请叫工作人员。", "zh"), ("不用？请叫工作人员。", "zh"), ("No? Please call the staff.", "en"),
                               ("No. Yes please.", "en"), ("No. Please call the staff.", "en"), ("No? I fell.", "en"),
                               ("不用。是的。", "zh"), ("不用。请叫工作人员。", "zh"), ("嗯？叫吧。", "zh"),
                               ("Uh? Yes please.", "en"), ("I fell. No thanks.", "en"), ("我好痛。不用叫人。", "zh"),
                               ("No. Okay, please call the staff.", "en")):
                a, act = asked_to_confirm(ended)
                heard(a, said, 3000, ME, lang=lang)
                self.assertIn(("spoken", "help"), act.done, (said, ended))
            for said, lang in (("No. No.", "en"), ("不用。", "zh"), ("不用。现在几点了？", "zh"),
                               ("Yes. Actually, don't call anyone.", "en"), ("是的。不用了。", "zh"), ("No thanks. Okay.", "en"),
                               ("不用。好的。", "zh"), ("Please call the staff. No.", "en"), ("请叫护士。算了，不用叫了。", "zh"),
                               ("No? No.", "en"), ("不用？不用。", "zh"), ("不用？收音机还开着。不用叫护士。", "zh"),
                               ("Yes. Actually, no.", "en"), ("叫吧。算了。", "zh")):
                a, act = asked_to_confirm(ended)
                heard(a, said, 3000, ME, lang=lang)
                self.assertNotIn(("spoken", "help"), act.done, (said, ended))
                self.assertIsNone(a.confirming_ms, (said, ended))
                self.assertIsNotNone(a.refused_ms, (said, ended))
            # asked back, once the conversation is over too: asked again, and still waiting
            for said, lang in (("不用？", "zh"), ("No?", "en"), ("不用。不用？", "zh")):
                a, act = asked_to_confirm(ended)
                before = len(act.done)
                heard(a, said, 3000, ME, lang=lang)
                self.assertEqual([d[1] for d in act.done[before:] if d[0] == "say"], ["confirm_help"], (said, ended))
                self.assertIsNotNone(a.confirming_ms, (said, ended))
                self.assertIsNone(a.refused_ms, (said, ended))

    def test_put_off_it_waits_and_a_call_taken_back_while_asked_how_they_are_is_not_sent(self):
        """Review P3DM: "Yes. Wait." told staff; asked how they are with "shall I call the staff?" waiting, "Call the
        staff. No." was taken back as an answer and sent by the rules for the question all the same."""
        thought = {"intent": "help", "light": {}, "room": {}, "volume": None, "say": ""}
        for ended in (False, True):
            for said, lang in (("Yes. Wait.", "en"), ("是的。等一下。", "zh")):
                a, act = self.assistant(Act(thought=thought))
                heard(a, "你好小i", 0, ME)
                heard(a, "我感觉怪怪的", 1000, ME)
                act.thought = None
                if ended:
                    a.awake_until = None
                before = len(act.done)
                heard(a, said, 3000, ME, lang=lang)
                self.assertNotIn(("spoken", "help"), act.done, (said, ended))
                self.assertEqual([d for d in act.done[before:] if d[0] == "say"], [], (said, ended))
                self.assertIsNotNone(a.confirming_ms, (said, ended))
                self.assertIsNone(a.refused_ms, (said, ended))
        for said, lang in (("Call the staff. No.", "en"), ("请叫工作人员。算了，不用叫了。", "zh"), ("Please call the staff. No.", "en"),
                           ("请叫护士。算了，不用叫了。", "zh"), ("Yes. Wait.", "en"), ("Please call the staff. Wait.", "en"),
                           ("Please call the staff. No, wait.", "en"), ("Call my doctor. Never mind.", "en"),
                           ("Yes please. No?", "en")):
            # the model hearing a call in it changes nothing: it is not asked (review P3DN)
            a, act = self.assistant(Act(llm=U.Meaning(U.HELP)), understand_with_llm=True)
            a.care("care.check", FLOOR, 0)
            a.confirming_ms, a.confirm_pending = 1000, True
            hear(a, said, 2000, lang=lang)
            self.assertNotIn(("spoken", "help"), act.done, said)
            self.assertNotIn(("spoken", "fine"), act.done, said)
            self.assertEqual(a.state(2000), "asking", said)
            self.assertNotIn(said, act.llm_asked, said)
        for said, lang in (("No. Okay, please call the staff.", "en"), ("I fell. No thanks.", "en"),
                           ("我头有点晕，不用叫人。", "zh"), ("Yes please.", "en"), ("Call 911, someone please. No.", "en"),
                           ("Call 911, don't call my son.", "en"), ("打120，别叫我儿子。", "zh")):
            a, act = self.assistant()
            a.care("care.check", FLOOR, 0)
            a.confirming_ms, a.confirm_pending = 1000, True
            hear(a, said, 2000, lang=lang)
            self.assertIn(("spoken", "help"), act.done, said)

    def test_waiting_for_yes_or_no_does_not_open_a_conversation(self):
        act = Act(thought={"intent": "help", "light": {}, "room": {}, "volume": None, "say": ""})
        a, _ = self.assistant(act)
        heard(a, "你好小i", 0, ME)
        heard(a, "我感觉怪怪的", 1000, ME)
        a.awake_until = None   # the conversation has ended; the question still waits
        before = len(act.done)
        heard(a, "今天天气不错", 3000, SOMEONE)   # the television
        self.assertEqual(act.done[before:], [])
        self.assertIsNone(a.awake_until)
        heard(a, "是的", 4000, ME)
        self.assertIn(("spoken", "help"), act.done)

    def test_light_modes_without_the_word_light_and_lights_left_alone(self):
        for words, effect in (("换成呼吸模式", "breathe"), ("调成星星模式", "twinkle"), ("change to breathing mode", "breathe"),
                              ("把灯调成呼吸", "breathe"), ("make the lights twinkle", "twinkle"), ("跟着我", "follow"),
                              ("彩虹", "wave")):
            self.assertEqual(U.by_rules(words).light.get("effect"), effect, words)
        for words in ("别开灯", "不要关灯", "don't turn on the light"):
            self.assertNotEqual(U.by_rules(words).kind, U.LIGHT, words)

    def test_distress_with_a_light_in_it_is_distress(self):
        for words in ("I'm on the floor, lights on", "我呼吸不顺，开灯", "I can barely breathe, turn on the light"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)
            self.assertEqual(U.by_rules(words, asking=True).kind, U.HELP, words)

    def test_falls_and_feeling_unwell_are_heard_without_the_model(self):
        """Save graphics memory has no model: these were all missed (fourth review)."""
        for words in ("我倒在地上了", "我滑倒了", "我晕倒了", "I'm on the floor", "I need a doctor", "I need an ambulance",
                      "I can't move", "I fainted", "I slipped", "I had a fall"):
            meaning = U.by_rules(words)
            self.assertEqual((meaning.kind, meaning.source), (U.HELP, "rules"), words)
        for words in ("胸闷", "我胸口好闷", "我好难受", "I don't feel well"):
            meaning = U.by_rules(words)
            self.assertEqual((meaning.kind, meaning.source), (U.HELP, "unwell"), f"{words}: asked about first")
            self.assertEqual(U.by_rules(words, asking=True).kind, U.HELP, words)

    def test_feeling_unwell_is_asked_about_first(self):
        a, act = self.assistant()
        heard(a, "你好小i", 0, ME)
        heard(a, "我好难受", 1000, ME)
        self.assertEqual(act.done[-1][:2], ("say", "confirm_help"))
        self.assertNotIn(("spoken", "help"), act.done)
        heard(a, "要", 3000, ME)
        self.assertIn(("spoken", "help"), act.done)

    # Fifth review (11/20)

    def hub_like(self, **voice):
        act = HubLikeAct(thought={"intent": "help", "light": {}, "room": {}, "volume": None, "say": ""},
                         llm=U.Meaning(U.HELP, source="llm"))
        a, _ = self.assistant(act, **voice)
        act.assistant = a
        return a, act

    def test_every_way_of_calling_for_help_ends_with_the_siren(self):
        """Saying "help" after the Hub raised the alarm cut "staff are told" off, and the siren never came."""
        def alone(a, act):
            hear(a, "救命", 1000)

        def answering(a, act):
            a.care("care.check", FLOOR, 0)
            act.finish()
            hear(a, "救命", 2000)

        def talking(a, act):
            heard(a, "你好小i", 0, ME)
            act.finish()
            heard(a, "救命", 1000, ME)

        def yes_in_talk(a, act):
            heard(a, "你好小i", 0, ME)
            heard(a, "我好难受", 1000, ME)
            act.finish()
            heard(a, "要", 2000, ME)

        def yes_after_talk(a, act):
            heard(a, "你好小i", 0, ME)
            heard(a, "我好难受", 1000, ME)
            act.finish()
            a.awake_until = None
            heard(a, "好", 2000, ME)

        def another_voice(a, act):
            heard(a, "你好小i", 0, ME)
            act.finish()
            heard(a, "救命", 1000, SOMEONE)
        for name, how in (("a call alone", alone), ("an answer to the question", answering), ("in a conversation", talking),
                          ("yes to shall I call", yes_in_talk), ("yes after the conversation", yes_after_talk),
                          ("another voice", another_voice)):
            a, act = self.hub_like()
            how(a, act)
            self.assertIn(("spoken", "help"), act.done, name)
            act.finish()   # "staff are told" ends
            self.assertIn(("sound", "alarm"), act.done, f"{name}: {act.done}")

    def test_with_the_siren_off_it_says_it_is_calling_them(self):
        a, act = self.hub_like(alarm_sound=False)
        hear(a, "救命", 1000)
        self.assertEqual(act.done[-1], ("say", "help"))

    def test_a_question_about_the_time_never_hides_a_call(self):
        for words in ("现在几点了，麻烦帮我叫一下护士", "几点了，帮我叫个人", "今天几号，帮我找个人来", "现在几点了？快帮我"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)
        self.assertEqual(U.by_rules("现在几点了，请帮我开灯").kind, U.LIGHT)

    def test_distress_never_turns_into_a_light_mode(self):
        for words in ("I can't make it to the door, I'm out of breath", "I can't make it to the bathroom, I'm still on the floor"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)
        self.assertNotEqual(U.by_rules("我的呼吸变成很急").kind, U.LIGHT)

    def test_help_me_up_is_never_i_am_fine(self):
        for words in ("扶我起来", "快扶我起来", "拉我起来", "我还没起来"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)
            self.assertEqual(U.by_rules(words, asking=True).kind, U.HELP, words)

    def test_fine_but_unwell_is_unwell(self):
        for words in ("我没事，就是胸口有点闷", "还好，就是有点难受", "I'm okay but I feel faint"):
            self.assertEqual(U.by_rules(words, asking=True).kind, U.HELP, words)

    def test_stuck_beside_an_errand_is_help(self):
        for words in ("help me grab the rail, I'm stuck", "帮我拿一下手机，我腿麻了", "help me get out of this chair, I can't"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)

    def test_everyday_talk_calls_nobody_at_once(self):
        for words in ("小心别滑倒", "差点晕倒", "我把水倒在地上了", "我要倒地铁", "这个架子站不稳", "I'm on the ground floor",
                      "I can't move the sofa", "I need a doctor's appointment", "I had a fall last year",
                      "it's a stroke of genius", "it's a stroke of luck", "别心慌", "我心慌慌的有点紧张", "I feel sick of this",
                      "I feel terrible for him", "I don't feel good about this plan"):
            self.assertNotEqual(U.by_rules(words).kind, U.HELP, words)
        for words in ("笑得我快不行了", "我撑不住了太好笑了"):
            self.assertEqual(U.by_rules(words).source, "unwell", f"{words}: asked about, nobody called at once")

    def test_dont_turn_it_on_leaves_the_rest_of_the_request(self):
        self.assertEqual(U.by_rules("别开着了，关灯吧").light, {"on": False})
        self.assertEqual(U.by_rules("关灯，别开了").light, {"on": False})
        self.assertEqual(U.by_rules("灯不要关，调成蓝色").light.get("color"), [0, 60, 255])
        self.assertEqual(U.by_rules("don't turn it off, make it dimmer").light.get("brighter"), -20)
        self.assertNotEqual(U.by_rules("别开灯").kind, U.LIGHT)

    def test_more_distress_the_rules_hear_without_the_model(self):
        for words in ("我头好晕", "我好晕", "我快晕了", "我难受", "我在地上", "我还在地上", "I'm still on the floor",
                      "I can't get off the floor", "my chest feels tight", "get me a nurse", "I'm stuck"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)
            self.assertEqual(U.by_rules(words, asking=True).kind, U.HELP, words)

    def test_a_later_goodbye_still_lets_the_model_hear_a_call(self):
        """"讲个故事。我感觉怪怪的", then "拜拜" while the story waits on the model."""
        act = Act(thought={"intent": "chat", "light": {}, "room": {}, "volume": None, "say": "从前有座山"},
                  llm=U.Meaning(U.HELP, source="llm"))
        a, _ = self.assistant(act)

        async def slow(text, lang):
            await asyncio.sleep(.05)
            return act.thought
        act.think = slow

        async def go():
            talk = asyncio.ensure_future(a.heard("讲个故事。我感觉怪怪的", "zh", 1000, voice=ME))
            await asyncio.sleep(.01)
            await a.heard("拜拜", "zh", 1100, voice=ME)
            await talk
        heard(a, "你好小i", 0, ME)
        asyncio.run(go())
        self.assertEqual(act.llm_asked, ["我感觉怪怪的"])
        self.assertIn(("say", "confirm_help", "zh"), act.done)

    def test_feeling_unwell_while_a_concern_is_open_is_a_call(self):
        """Sixth review: from someone still on the floor, "我胸口好闷" was dropped once they had said they were fine.
        The television saying it calls staff too: while a concern is open, a false call is the safer mistake."""
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        hear(a, "我没事", 20_000)
        hear(a, "我胸口好闷", 30_000)
        self.assertIn(("spoken", "help"), act.done)

    def test_a_plain_yes_answers_shall_i_call_the_staff(self):
        for yes in ("好", "叫吧", "要的", "sure", "go ahead"):
            a, act = self.assistant()
            heard(a, "你好小i", 0, ME)
            heard(a, "我好难受", 1000, ME)
            a.awake_until = None
            heard(a, yes, 2000, ME)
            self.assertIn(("spoken", "help"), act.done, yes)

    # Sixth review (11/20): the rules

    def test_no_then_help_is_help(self):
        for words in ("No, help me!", "No... help", "no no no help me"):
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)
            self.assertEqual(U.by_rules(words, asking=True).kind, U.HELP, words)
        self.assertEqual(U.by_rules("no help needed", asking=True).kind, U.FINE)

    def test_one_thing_denied_is_not_all_well(self):
        for words in ("我没摔倒，我晕倒了", "没受伤，可是很晕", "没事，就是想吐", "没事，就是没力气", "还好，就是眼前发黑",
                      "我很好，就是不太舒服", "I'm alright, I just feel faint"):
            self.assertEqual(U.by_rules(words, asking=True).kind, U.HELP, words)
        self.assertEqual(U.by_rules("我没摔倒", asking=True).kind, U.FINE)
        # a near miss is not plainly fine: asked about again (twelfth review)
        self.assertEqual(U.by_rules("我刚才差点摔倒", asking=True).kind, U.UNCLEAR)
        # a fall beside "fine" is asked about again, not taken as fine (eleventh review)
        self.assertEqual(U.by_rules("我摔了一下，没事", asking=True).kind, U.UNCLEAR)

    def test_distress_answers_the_rules_hear_without_the_model(self):
        for words in ("我有点不太舒服", "我不大舒服", "我觉得不对劲", "我感觉不好", "我难受", "我心口疼", "扶我一下", "拉我一把",
                      "来人啊", "有没有人", "救我", "帮帮忙", "我滑了一跤", "我腿软", "我腿没劲", "我没力气", "我眼前发黑", "我要死了",
                      "我想吐", "我吐了", "我出血了", "我烫伤了", "我骨头断了", "我说不出话", "我发烧了", "我晕", "送我去医院",
                      "我需要医生", "我卡住了", "我在浴缸里出不来", "我下不了床", "我从床上掉下来了", "我从椅子上摔下来了", "哎哟",
                      "不好", "很不好", "I'm not feeling so well", "I don't feel so good", "I'm not okay", "not really", "no I'm not",
                      "I feel weak", "get the nurse", "I need someone", "ouch", "I'm going to be sick", "come here please"):
            self.assertEqual(U.by_rules(words, asking=True).kind, U.HELP, words)

    def test_answers_that_are_help_only_as_answers(self):
        for words in ("不好", "哎哟", "ouch", "not really", "come here please"):
            self.assertNotEqual(U.by_rules(words).kind, U.HELP, f"{words}: everyday talk when nobody asked")

    def test_calls_alone_include_calling_for_anyone(self):
        for words in ("来人啊", "救我", "有没有人", "帮帮忙"):
            self.assertTrue(U.call_alone(words), words)
            self.assertEqual(U.by_rules(words).kind, U.HELP, words)

    def test_a_yes_to_shall_i_call_the_staff_in_many_words(self):
        for words in ("嗯", "嗯嗯", "好啊", "可以", "要啊", "对啊", "是啊", "需要啊", "行啊", "那就叫吧", "of course", "uh huh",
                      "mm hmm", "yes", "go ahead"):
            self.assertTrue(U.CONFIRM_YES.match(U.clean(words)), words)
        for words in ("不用", "不要", "no"):
            self.assertFalse(U.CONFIRM_YES.match(U.clean(words)), words)

    def test_more_everyday_talk_calls_nobody(self):
        for words in ("杯子摔了", "猫摔倒了", "心疼你", "I fell asleep", "帮我叫个外卖", "the movie was a pain", "I'm pain-free"):
            self.assertNotEqual(U.by_rules(words).kind, U.HELP, words)
        self.assertEqual(U.by_rules("can you help me turn on the light").kind, U.LIGHT)

    # Sixth review (11/20): the flow

    def test_a_call_after_feeling_unwell_is_not_held_behind_shall_i_call(self):
        for words in ("我胸口好闷！救命！", "我好难受。快叫救护车", "I feel sick! Help me!", "我胸口好闷！我起不来了！"):
            a, act = self.assistant()
            heard(a, "你好小i", 0, ME)
            heard(a, words, 1000, ME)
            self.assertIn(("spoken", "help"), act.done, words)
            self.assertNotIn("confirm_help", [d[1] for d in act.done if d[0] == "say"], words)
        act = Act(thought={"intent": "help", "light": {}, "room": {}, "volume": None, "say": ""})
        a, _ = self.assistant(act)
        heard(a, "你好小i", 0, ME)
        heard(a, "我感觉怪怪的。救命", 1000, ME)
        self.assertIn(("spoken", "help"), act.done, "a call after what only the model hears")

    def test_while_a_concern_is_open_a_call_is_heard_however_it_is_said(self):
        a, act = self.assistant(alarm_sound=False)
        a.care("care.alert", FLOOR, 0)   # staff told, the siren off: not "asking"
        hear(a, "是的", 1000)
        self.assertIn(("spoken", "help"), act.done, "yes during an alert with the siren off")
        act = Act(llm=U.Meaning(U.HELP, source="llm"))
        a, _ = self.assistant(act)
        a.care("care.check", FLOOR, 0)
        hear(a, "我没事", 20_000)
        hear(a, "我感觉怪怪的", 30_000)
        self.assertIn(("spoken", "help"), act.done, "what only the model hears, once they had said they were fine")

    def test_a_call_said_on_its_own_counts_beside_other_words(self):
        for words in ("我摔倒了！救命！", "救命！救命！我起不来", "I fell. Help!", "我胸口好闷！救命！", "救命，我起不来"):
            a, act = self.assistant()
            hear(a, words, 1000)
            self.assertIn(("spoken", "help"), act.done, words)
        a, act = self.assistant()
        hear(a, "这个电视剧救命啊太好笑了", 1000)
        self.assertNotIn(("spoken", "help"), act.done)

    def test_a_plain_hmm_answers_shall_i_call_the_staff(self):
        a, act = self.assistant()
        heard(a, "你好小i", 0, ME)
        heard(a, "我好难受", 1000, ME)
        heard(a, "嗯", 2000, ME)
        self.assertIn(("spoken", "help"), act.done)

    def test_shall_i_call_the_staff_waits_through_other_talk(self):
        a, act = self.assistant()
        heard(a, "你好小i", 0, ME)
        heard(a, "我好难受", 1000, ME)
        heard(a, "现在几点了", 3000, ME)
        heard(a, "是的", 5000, ME)
        self.assertIn(("spoken", "help"), act.done)

    def test_the_wait_for_yes_starts_once_the_question_is_said(self):
        a, act = self.hub_like()
        heard(a, "你好小i", 0, ME)
        act.finish()
        heard(a, "我好难受", 1000, ME)   # the question takes a while to be made and said
        a.tick(9000)
        act.finish()
        heard(a, "好", 23_000, ME)      # 22 s after the sentence, 14 s after the question
        self.assertIn(("spoken", "help"), act.done)

    def test_i_am_fine_said_over_staff_are_told_still_lets_the_siren_sound(self):
        a, act = self.hub_like()
        a.care("care.alert", FLOOR, 0)
        hear(a, "我没事", 1000)          # while "staff are told" is still being said
        act.finish()
        self.assertIn(("sound", "alarm"), act.done)

    def test_a_misheard_name_then_a_call_is_the_call(self):
        a, act = self.assistant()
        a.keyword(0)
        asyncio.run(a.heard("你好小安我摔倒了", "zh", 1000, keyword="你好小i", voice=ME))
        self.assertIn(("spoken", "help"), act.done)

    def test_with_asking_off_nothing_is_asked_and_its_name_still_works(self):
        a, act = self.assistant(ask_on_check=False)
        a.care("care.check", FLOOR, 0)
        hear(a, "今天天气不错", 1000)
        self.assertNotIn("ask", [d[1] for d in act.done if d[0] == "say"])
        hear(a, "你好小i", 2000)
        self.assertEqual(act.done[-1][:2], ("say", "awake"))

    def test_no_question_once_the_concern_has_ended(self):
        act = Act(llm=U.Meaning(U.UNCLEAR, source="llm"))
        a, _ = self.assistant(act)

        async def slow(text, asking):
            await asyncio.sleep(.05)
            return U.Meaning(U.UNCLEAR, source="llm")
        act.llm = slow

        async def go():
            a.care("care.check", CHECK, 0)
            answer = asyncio.ensure_future(a.heard("嗯这个嘛", "zh", 20_000))
            await asyncio.sleep(.01)
            a.care("care.cleared", CHECK, 20_100)
            await answer
        asyncio.run(go())
        said = [d[1] for d in act.done if d[0] == "say"]
        self.assertEqual(said.count("ask") + said.count("ask_again"), 1, f"only the question at the check: {said}")

    # Sixth review (11/20): following the Hub's open concerns

    def test_a_bed_concern_ends_whatever_track_its_notes_name(self):
        """The bed note named track 1, then None (lost in bed), then 7 (got up): the voice stayed in the alarm for good,
        and the next fall got no question and no siren."""
        a, act = self.hub_like()
        a.care("care.check", {"rule": "still", "track": 1, "zone": "bed"}, 0)
        a.care("care.alert", {"rule": "still", "track": None, "zone": "bed"}, 60_000)
        a.care("care.cleared", {"rule": "still", "track": 7, "zone": "bed"}, 90_000)
        self.assertEqual(a.state(90_000), "idle")
        a.care("care.check", FLOOR, 100_000)
        self.assertEqual(act.done[-1], ("say", "ask"))
        a.care("care.alert", FLOOR, 160_000)
        act.finish()
        self.assertIn(("sound", "alarm"), act.done[-2:])

    def test_what_the_hub_has_ended_is_let_go(self):
        a, act = self.assistant()
        a.care("care.alert", {"track": 4, "floor": True}, 0)
        self.assertTrue(a.alarm)
        a.sync({}, 1000)   # the Hub has no concern open: whatever key this held, it goes
        self.assertEqual((a.alarm, a.concerns, a.state(1000)), (False, {}, "idle"))

    def test_an_alert_ending_with_a_check_still_open_stops_the_siren_and_asks(self):
        a, act = self.assistant()
        a.care("care.alert", FLOOR, 0)
        a.care("care.check", {"rule": "still", "track": 2, "zone": "bed"}, 1000)   # not asked: the alarm sounds
        a.sync({("still", None, "bed"): "check"}, 5000)                              # the floor concern ended
        self.assertFalse(a.alarm)
        self.assertIn(("stop",), act.done)
        self.assertEqual(act.done[-1][:2], ("say", "ask"))

    def test_by_notes_alone_an_alert_ending_asks_the_check_still_open_and_its_alert_sounds(self):
        """Sixth review (3d): the floor alert ended with a bed check open; the alarm stayed set, the check was never
        asked, and the bed's own alert later got no "staff are told" and no siren."""
        a, act = self.hub_like()
        a.care("care.check", {"track": 1, "floor": True}, 0)
        a.care("care.alert", {"track": 1, "floor": True}, 60_000)
        act.finish()
        a.care("care.check", {"rule": "still", "track": 2, "zone": "z1"}, 61_000)
        a.care("care.cleared", {"track": 1, "reason": "upright"}, 70_000)
        self.assertFalse(a.alarm)
        self.assertEqual(act.done[-1], ("say", "ask"), "the bed check is asked once the alarm is over")
        a.care("care.alert", {"rule": "still", "track": 2, "zone": "z1"}, 400_000)
        act.finish()
        self.assertEqual(act.done[-2:], [("say", "told"), ("sound", "alarm")])

    def test_after_a_restart_what_is_open_is_taken_up(self):
        a, act = self.hub_like()
        a.sync({(None, 1, None): "alert"}, 0)
        act.finish()
        self.assertIn(("sound", "alarm"), act.done)
        a, act = self.assistant()
        a.sync({(None, 1, None): "check"}, 0)
        self.assertEqual(act.done[-1][:2], ("say", "ask"))

    def test_a_question_is_not_asked_twice_when_the_hub_agrees(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.sync({(None, 1, None): "check"}, 500)
        self.assertEqual([d[1] for d in act.done if d[0] == "say"], ["ask"])

    # Seventh review (11/20): every alert said and sounded, every check asked, nothing said over them

    def says(self, act):
        return [d[1] for d in act.done if d[0] == "say"]

    def test_a_chat_reply_waiting_on_the_model_never_cuts_off_staff_are_told(self):
        """A concern still open; "你好小i，讲个故事" went to the model, the Hub told staff meanwhile, and the reply cut
        "told" off: the siren never came."""
        act = HubLikeAct()
        a, _ = self.assistant(act, understand_with_llm=True)
        act.assistant = a
        a.care("care.check", FLOOR, 0)
        act.finish()
        hear(a, "我没事", 5000)   # from the floor: the concern stays open

        async def llm(text, asking):
            a.care("care.alert", FLOOR, 7000)   # staff told while the model looks at it
            return None
        act.llm = llm
        hear(a, "你好小i，讲个故事", 7000)
        act.finish()
        self.assertEqual(act.done[-2:], [("say", "told"), ("sound", "alarm")])

    def test_a_fall_while_an_old_alert_is_open_is_asked_and_told(self):
        """A call heard out loud stays open until someone presses "They are OK"; a fall 10 minutes later got no
        question, no "told" and no siren."""
        a, act = self.assistant()
        a.care("care.alert", {"track": None, "floor": False}, 0)
        self.assertEqual(act.done[-2:], [("say", "told", "zh"), ("sound", "alarm")])
        a.tick(600_000)
        a.care("care.check", FLOOR, 600_000)
        self.assertEqual(act.done[-1][:2], ("say", "ask"))
        a.care("care.alert", FLOOR, 680_000)
        self.assertEqual(act.done[-2:], [("say", "told", "zh"), ("sound", "alarm")])

    def test_a_check_while_the_siren_sounds_is_asked_once_it_is_over(self):
        a, act = self.assistant()
        a.care("care.alert", {"track": None, "floor": False}, 0)
        a.care("care.check", FLOOR, 5000)
        a.tick(29_000)   # the firmware's siren lasts 28.2 s (eighth review: 26 s had the question start under it)
        self.assertNotIn("ask", self.says(act))
        a.tick(31_000)
        self.assertEqual(act.done[-1][:2], ("say", "ask"))

    def test_a_new_alert_while_the_siren_sounds_is_in_it(self):
        a, act = self.assistant()
        a.care("care.alert", {"track": None, "floor": False}, 0)
        a.care("care.alert", FLOOR, 5000)
        self.assertEqual(self.says(act), ["told"])
        self.assertEqual([d for d in act.done if d[0] == "sound"], [("sound", "alarm")])

    def test_calling_again_once_the_siren_is_over_is_told_again(self):
        a, act = self.assistant()
        a.care("care.alert", {"track": None, "floor": False}, 0)
        self.assertEqual(hear(a, "救命", 600_000).kind, U.HELP)
        self.assertEqual(act.done[-3:], [("spoken", "help"), ("say", "told", "zh"), ("sound", "alarm")])
        hear(a, "救命", 605_000)   # the siren sounds: nothing over it
        self.assertEqual(act.done[-1], ("spoken", "help"))

    def test_its_name_once_the_siren_is_over_says_staff_are_told(self):
        a, act = self.assistant()
        a.care("care.alert", {"track": None, "floor": False}, 0)
        hear(a, "你好小i", 10_000)
        self.assertEqual(self.says(act), ["told"], "nothing over the siren")
        hear(a, "你好小i", 600_000)
        self.assertEqual(self.says(act), ["told", "told"])
        self.assertEqual(a.state(600_000), "alarm")

    def test_i_am_fine_during_the_alarm_never_says_glad_you_are_ok(self):
        """A second "我没事" (no care.said_fine comes back) said "那就好，没事就好" with staff on their way."""
        a, act = self.assistant()
        a.care("care.alert", FLOOR, 0)
        hear(a, "我没事", 5000)
        hear(a, "我真的没事", 8000)
        self.assertNotIn("fine", self.says(act))
        self.assertEqual(self.says(act)[-1], "fine_told")

    def test_the_siren_is_tried_again_while_the_node_is_away(self):
        """After a restart the port was not open yet: the siren was sent once, into nothing, and never again."""
        class Away(Act):
            away = True

            def sound(self, name, repeat=0):
                super().sound(name, repeat)
                return not self.away
        act = Away()
        a, _ = self.assistant(act)
        a.care("care.alert", FLOOR, 0)
        self.assertFalse(a.siren_on)
        a.tick(13_000)
        self.assertFalse(a.siren_on)
        act.away = False
        a.tick(26_000)
        self.assertTrue(a.siren_on)
        self.assertEqual([d for d in act.done if d[0] == "sound"], [("sound", "alarm")] * 3)

    def test_the_siren_sounds_though_staff_are_told_never_got_said(self):
        """After a restart "told" waited on a worker still loading, and the siren waited on "told"."""
        a, act = self.hub_like()
        a.care("care.alert", FLOOR, 0)
        a.tick(11_000)
        self.assertNotIn(("sound", "alarm"), act.done)
        a.tick(12_000)
        self.assertIn(("sound", "alarm"), act.done)

    def test_a_question_never_said_is_asked_again(self):
        a, act = self.hub_like()
        a.care("care.check", FLOOR, 0)   # begun, and never over
        a.tick(24_000)
        self.assertEqual(self.says(act), ["ask"])
        a.tick(25_000)
        self.assertEqual(self.says(act), ["ask", "ask"])
        self.assertEqual(a.asks, 1, "not counted: it was never heard")

    def test_a_fall_after_the_questions_ran_out_is_asked(self):
        """B went down during the wait after A's second question: once A's questions ran out, B was never asked."""
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.tick(12_000)
        a.care("care.check", {"track": 2, "floor": True}, 14_000)
        # asked at once: the last wait about A asks nothing more (fourteenth review: it held B back)
        self.assertEqual(self.says(act), ["ask", "ask_again", "ask"])
        a.tick(26_000)
        self.assertEqual(self.says(act), ["ask", "ask_again", "ask", "ask_again"])

    def test_a_question_cut_off_by_staff_are_told_is_asked_again(self):
        """B's question was cut off by A's "told"; A was helped up, and B was never asked."""
        a, act = self.hub_like()
        a.care("care.check", {"track": 2, "floor": True}, 0)
        a.care("care.alert", FLOOR, 1000)
        act.finish()
        a.care("care.cleared", FLOOR, 30_000)
        self.assertEqual(act.done[-1], ("say", "ask"))

    def test_a_reply_waits_for_them_to_stop_speaking(self):
        """"我没事……就是起不来了": "fine" said in the pause muted the microphone, and the rest was lost."""
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.hearing(True, 3000)
        a.hearing(False, 5000)
        hear(a, "我没事", 5000)
        a.hearing(True, 5300)   # they go on
        a.tick(6000)
        self.assertEqual(self.says(act), ["ask"])
        a.hearing(False, 8000)
        self.assertEqual(hear(a, "就是起不来了", 8000).kind, U.HELP)
        a.tick(9000)
        self.assertEqual(self.says(act), ["ask", "help"], "the call, and no 'fine' after it")

    def test_a_reply_is_said_once_they_have_stopped(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.hearing(True, 3000)
        a.hearing(False, 5000)
        hear(a, "我没事", 5000)
        a.tick(5400)
        self.assertEqual(self.says(act), ["ask"])
        a.tick(5700)
        self.assertEqual(self.says(act), ["ask", "fine"])

    def test_a_reply_waits_at_most_a_few_seconds_whatever_the_room_does(self):
        """With the television on someone is always speaking: a conversation's reply comes anyway."""
        a, act = self.assistant()
        hear(a, "你好小i", 0)
        a.hearing(True, 3000)
        hear(a, "开灯", 5000)   # the television goes on
        a.tick(8000)
        self.assertEqual(self.says(act), ["awake"])
        a.tick(9000)
        self.assertEqual(self.says(act), ["awake", "ok"])

    def test_an_answers_reply_waits_for_them_however_long(self):
        """Fourteenth review: released after 4 s, "fine" was said over "……就是我腿动不了，起不来了" and the call was lost."""
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.hearing(True, 3000)
        hear(a, "我没事", 5000)   # they go on, and on
        a.tick(9000)
        self.assertEqual(self.says(act), ["ask"])
        a.hearing(False, 12_000)
        a.tick(12_700)
        self.assertEqual(self.says(act), ["ask", "fine"])

    def test_a_held_reply_is_looked_at_again_soon_not_only_each_second(self):
        class Later(Act):
            def __init__(self):
                super().__init__()
                self.calls = []

            def later(self, seconds, then):
                self.calls.append((seconds, then))
        act = Later()
        a, _ = self.assistant(act)
        a.care("care.check", FLOOR, 0)
        a.hearing(True, 3000)
        a.hearing(False, 5000)
        hear(a, "我没事", 5000)
        seconds, then = act.calls[-1]
        self.assertLessEqual(seconds, .25)
        then(5700)
        self.assertEqual(self.says(act), ["ask", "fine"])

    def test_a_call_after_i_am_fine_needs_no_name(self):
        """Off the floor "我没事" ends the question; "……胸口好闷" right after, without its name, was let go."""
        a, act = self.assistant()
        a.care("care.check", CHECK, 0)
        hear(a, "我没事", 5000)
        a.care("care.cleared", CHECK, 5000)
        self.assertEqual(hear(a, "胸口好闷", 9000).kind, U.HELP)
        self.assertIn(("spoken", "help"), act.done)
        self.assertEqual(hear(a, "胸口好闷", 40_000).source, "unwell", "later it needs its name, as before")

    # Fifteenth review (11/21)

    def test_a_question_cut_off_by_a_stop_is_asked_again_and_answers_are_heard(self):
        a, act = self.hub_like()
        a.care("care.alert", FLOOR, 0)
        act.finish()                                            # A: "told", then the siren
        a.care("care.check", {"track": 2, "floor": True}, 40_000)   # B asked, after A's siren
        self.assertEqual(act.done[-1], ("say", "ask"))
        a.barge(42_000, stop=True)                              # "别响了": the question is cut
        self.assertIsNone(a.question_ms)
        a.tick(43_000)
        self.assertEqual(act.done[-1], ("say", "ask"), "asked again")

    def test_after_i_am_fine_the_window_runs_from_the_reply(self):
        a, act = self.assistant()
        a.care("care.check", CHECK, 0)
        a.hearing(True, 3000)                                   # the television on and on
        hear(a, "我没事", 5000)
        a.care("care.cleared", CHECK, 5000)
        a.hearing(False, 22_000)
        a.tick(22_700)                                          # the reply, held 17 s, said now
        self.assertEqual(self.says(act)[-1], "fine")
        self.assertEqual(hear(a, "其实我胸口有点闷", 30_000).kind, U.HELP)
        self.assertIn(("spoken", "help"), act.done)

    def test_a_wait_for_checks_since_ended_does_not_hold_the_next_question(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)                          # A asked
        a.care("care.alert", FLOOR, 5000)                       # A's check is now an alert
        a.tick(40_000)
        a.care("care.check", {"track": 2, "floor": True}, 40_000)
        self.assertEqual(act.done[-1][:2], ("say", "ask"), "B's first question is a first question")

    # Fourteenth review (11/20): flows over time

    def test_a_second_fall_during_anothers_siren_is_told_once_it_is_over(self):
        a, act = self.assistant()
        a.care("care.alert", FLOOR, 0)                          # A: "told", then the siren
        a.care("care.alert", {"track": 2, "floor": True}, 20_000)   # B, under A's siren
        self.assertEqual(self.says(act), ["told"])
        a.tick(31_000)
        self.assertEqual(self.says(act), ["told", "told"])
        self.assertEqual([d for d in act.done if d[0] == "sound"], [("sound", "alarm")] * 2)

    def test_a_question_is_not_asked_again_under_the_siren(self):
        a, act = self.hub_like()
        a.care("care.check", {"track": 2, "floor": True}, 0)    # B asked
        act.finish()
        a.care("care.alert", FLOOR, 1000)                       # A: "told", then the siren
        act.finish()
        a.tick(13_000)
        self.assertNotIn(("say", "ask_again"), act.done)
        a.tick(31_500)
        self.assertEqual(act.done[-1], ("say", "ask_again"))

    def test_the_last_wait_about_one_does_not_hold_anothers_question(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.tick(12_000)                                          # A asked again: the last question about A
        a.care("care.check", {"track": 2, "floor": True}, 13_000)
        self.assertEqual(self.says(act), ["ask", "ask_again", "ask"])

    def test_the_first_question_waits_for_someone_calling(self):
        """"有人吗？我起不来了，快来人啊" said as the check opened: the question played over it and it was lost."""
        a, act = self.assistant()
        a.hearing(True, 39_000)
        a.care("care.check", FLOOR, 41_000)
        self.assertEqual(self.says(act), [])
        a.hearing(False, 41_500)
        self.assertEqual(hear(a, "有人吗？我起不来了，快来人啊", 41_600).kind, U.HELP)
        self.assertIn(("spoken", "help"), act.done)

    def test_the_first_question_waits_a_few_seconds_at_most(self):
        a, act = self.assistant()
        a.hearing(True, 0)                                      # the television, on and on
        a.care("care.check", FLOOR, 1000)
        a.tick(6000)
        self.assertEqual(self.says(act), [])
        a.tick(7000)
        self.assertEqual(self.says(act), ["ask"])

    def test_a_sentence_from_before_the_question_answers_nothing(self):
        """Heard while the question still played (said before it began), it cut the question off and used up the asking
        again."""
        act = HubLikeAct()
        a, _ = self.assistant(act)
        act.assistant = a
        a.care("care.check", CHECK, 0)                          # "ask" being said
        hear(a, "我在找眼镜", 400)
        a.tick(1000)
        self.assertEqual(self.says(act), ["ask"])
        self.assertEqual(a.asks, 1)
        hear(a, "救命", 1500)                                   # a call still counts
        self.assertIn(("spoken", "help"), act.done)

    def test_shall_i_call_the_staff_is_not_cut_off_by_the_next_reply(self):
        a, act = self.hub_like()
        hear(a, "你好小i，我胸口有点闷", 0)
        self.assertEqual(act.done[-1], ("say", "confirm_help"))
        hear(a, "现在几点了", 2000)
        self.assertEqual(act.done[-1], ("say", "confirm_help"), "the time waits for it")
        act.finish()
        self.assertIsNotNone(a.confirming_ms)
        self.assertEqual(hear(a, "要", 9000).kind, U.HELP)

    def test_sentences_with_the_model_do_not_hold_the_question_asked_again(self):
        """The television on and a slow model: a sentence was always being worked on, and nothing was asked again."""
        a, act = self.assistant()
        a.care("care.check", CHECK, 0)
        a.working.append(11_000)                                # the television's line, still with the model
        a.tick(12_000)
        self.assertEqual(self.says(act)[-1], "ask_again")

    # Twelfth review (11/20)

    def test_the_models_fine_is_never_taken(self):
        """Twelfth and thirteenth reviews: beside "fine" in any words ("还行，就是腿有点软，使不上劲") the model's "fine"
        ended the question. The model may only find a call; what the rules cannot place as fine is asked again."""
        a, act = self.assistant(understand_with_llm=True)
        act.llm_answer = U.Meaning(U.FINE, source="llm")
        a.care("care.check", CHECK, 0)
        hear(a, "我没事，就是在想事情", 5000)
        hear(a, "还行，就是腿有点软，使不上劲", 20_000)
        hear(a, "我在厨房做饭呢", 30_000)
        self.assertNotIn(("spoken", "fine"), act.done)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        hear(a, "我那个……快点过来呀", 40_000)
        self.assertIn(("spoken", "help"), act.done, "no question left to ask about it: told, as before 11/27")

    def test_a_call_only_the_model_hears_in_an_answer_is_asked_about_first(self):
        """11/27: "那我要走腿。", said to someone else in the room while it asked, was the model's call for help and
        raised the alarm. Asked whether to call staff: "不用了" ends it, and no answer leaves it to the Hub's wait."""
        a, act = self.assistant(Act(notes={"fine": [("care.cleared", {**CHECK, "reason": "said_fine"})]}),
                                understand_with_llm=True)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        a.care("care.check", CHECK, 0)
        self.assertEqual(hear(a, "那我要走腿。", 5000).kind, U.UNCLEAR)
        self.assertNotIn(("spoken", "help"), act.done)
        self.assertEqual(self.says(act), ["ask", "confirm_help"])
        act.llm_answer = None
        hear(a, "不用了", 9000)
        self.assertEqual(act.done[-2:], [("spoken", "fine"), ("say", "fine", "zh")])

    def test_yes_to_the_models_call_tells_staff(self):
        """Review of P3CO: "好", "嗯", "叫吧" after "shall I call the staff?" were no answer."""
        for yes in ("要", "好", "好的", "嗯", "叫吧", "可以"):
            with self.subTest(yes):
                a, act = self.assistant(understand_with_llm=True)
                act.llm_answer = U.Meaning(U.HELP, source="llm")
                a.care("care.check", CHECK, 0)
                hear(a, "我有点不对劲", 5000)
                self.assertEqual(self.says(act)[-1], "confirm_help")
                act.llm_answer = None
                hear(a, yes, 9000)
                self.assertIn(("spoken", "help"), act.done)

    def test_the_models_call_heard_while_someone_speaks_is_confirmed_once_they_stop(self):
        a, act = self.assistant(understand_with_llm=True)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        a.care("care.check", CHECK, 0)
        a.hearing(True, 4000)   # still speaking
        hear(a, "我有点不对劲", 5000)
        self.assertEqual(self.says(act), ["ask"])
        a.hearing(False, 6000)
        a.tick(12_000)
        self.assertEqual(self.says(act)[-1], "confirm_help", "not the plain question again")

    def test_getting_up_takes_back_no_call_the_model_heard(self):
        """Review of P3CO: the concern ending (up, moving) while "shall I call the staff?" waited left nothing to ask."""
        a, act = self.assistant(understand_with_llm=True)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        a.care("care.check", CHECK, 0)
        a.hearing(True, 4000)
        hear(a, "我有点不对劲", 5000)
        a.hearing(False, 5500)
        a.care("care.cleared", {**CHECK, "reason": "upright"}, 6000)   # up before it was asked
        a.tick(8000)
        self.assertEqual(self.says(act)[-1], "confirm_help", "asked once the concern ended")
        act.llm_answer = None
        hear(a, "好", 9000)
        self.assertIn(("spoken", "help"), act.done)

    def test_yes_after_the_concern_ended_still_tells_staff(self):
        a, act = self.assistant(understand_with_llm=True)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        a.care("care.check", CHECK, 0)
        hear(a, "我有点不对劲", 5000)
        self.assertEqual(self.says(act)[-1], "confirm_help")
        a.care("care.cleared", {**CHECK, "reason": "upright"}, 7000)
        self.assertEqual(self.says(act).count("confirm_help"), 1, "asked already: not again")
        act.llm_answer = None
        hear(a, "嗯", 9000)
        self.assertIn(("spoken", "help"), act.done)

    def test_they_are_ok_ends_a_confirmation_waiting_for_its_yes(self):
        """Review of P3CP: after They are OK, a "好" answered the old "shall I call the staff?" and raised a new alarm."""
        a, act = self.assistant(understand_with_llm=True)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        a.care("care.check", CHECK, 0)
        hear(a, "我有点不对劲", 5000)
        self.assertEqual(self.says(act)[-1], "confirm_help")
        a.care("care.cleared", {**CHECK, "reason": "acknowledged"}, 6000)
        act.llm_answer = None
        hear(a, "好", 9000)
        self.assertNotIn(("spoken", "help"), act.done)

    def test_a_line_of_a_drill_a_fall_gone_by_or_a_feeling_denied_tells_no_one(self):
        """Review of P3DX: "演练台词是，我摔倒了。", a fall in yesterday's drill and "I am not dizzy. No need to call 911."
        told staff while "shall I call the staff?" waited; the installed Hub told no one. A fall said now still tells them."""
        for said, told in (("演练台词是，我摔倒了。", False), ("The script says, I fell. This is a drill.", False),
                           ("昨天演练时，我摔倒了。现在我没事。", False), ("During yesterday's drill, I fell. I'm fine now.", False),
                           ("I am not dizzy. No need to call 911.", False), ("I don't have trouble breathing. No ambulance.", False),
                           ("I am not dizzy. No need to call the nurse.", False), ("我不头晕。不用叫护士。", False),
                           ("In the video, the actor says, I can't breathe.", False), ("培训的时候，老师让我们说，我摔倒了。", False),
                           # a fall gone by, fine now (review P3DZ)
                           ("I fell an hour ago. I'm fine now.", False), ("I fell ten minutes ago. I'm okay now.", False),
                           ("I fell an hour ago. I'm fine now. Please don't call the nurse.", False),
                           ("I fell ten minutes ago. No need to call the nurse.", False),
                           ("我一小时前摔倒了，现在没事，不用叫护士。", False), ("I fell earlier today. I'm fine now.", False),
                           ("I fell an hour ago. I'm still on the floor.", True), ("I fell two days ago. Now I can't get up.", True),
                           ("I used to get dizzy. I'm fine now.", False), ("我早上摔了一跤，现在没事了。", False),
                           ("昨晚没事，我刚摔倒了。", True), ("I fell just a moment ago. I'm still down here.", True),
                           ("I fell ten minutes ago. I still can't get up.", True),
                           ("I fell a few minutes ago, but I'm okay now.", False), ("I fell a second ago. I'm up now and I'm fine.", False),
                           ("I fell last Friday. I'm fine now.", False),
                           ("I fell before breakfast. I'm fine now, no need to call the nurse.", False),
                           ("I fell, but I'm okay now. My leg hurts.", True), ("我摔倒了，不用叫人。", True),
                           ("我没事？我摔倒了。", True), ("I'm fine? I fell.", True), ("我没事。我摔倒了。", True),
                           ("I fell and I can't walk. I'm fine to talk.", True), ("I fell. I'm okay with you calling the nurse.", True),
                           ("I was in pain two hours ago, but I feel fine now.", False),
                           ("我摔倒了，快叫人。", True), ("I fell. Please call the nurse.", True), ("我头晕，叫护士。", True)):
            for awake in (False, True):
                a, act = self.assistant()
                a.confirming_ms, a.confirm_pending = 4000, True
                if awake:
                    a.awake_until = 20_000
                hear(a, said, 5000, "en" if said.isascii() else "zh")
                self.assertEqual(("spoken", "help") in act.done, told, (said, awake))
                if told:
                    self.assertIsNone(a.confirming_ms, (said, awake))

    def test_a_question_beside_words_told_of_still_waits_for_the_yes(self):
        """Review of P3DY: awake, "False alarm? The video is still playing." was taken for a no, and the "Yes." after it
        told no one; the installed Hub waited and told staff on the yes."""
        for first, yes in (("False alarm? The video is still playing.", "Yes."), ("Turn off the alarm? The video is still on.",
                           "Yes please."), ("关掉警报？电视还开着。", "是的。"), ("误报？电视还开着。", "叫吧。"),
                           ("我美食？电视还开着。", "是的。"), ("False alarm. The video is still playing.", "Yes."),
                           # a correction or words of others after it is no no: review P3EA
                           ("什么？电视里说，是误报。", "是的。"), ("What? The actor said, I'm fine.", "Yes."),
                           ("False alarm? The TV is on. No, call the nurse.", "Yes."), ("误报？电视还开着。不是，我摔倒了。", "是的。")):
            for awake in (True, False):
                a, act = self.assistant()
                a.confirming_ms, a.confirm_pending = 4000, True
                if awake:
                    a.awake_until = 20_000
                lang = "en" if first.isascii() else "zh"
                hear(a, first, 5000, lang)
                self.assertNotIn(("spoken", "help"), act.done, (first, awake))
                self.assertIsNotNone(a.confirming_ms, (first, awake))
                hear(a, yes, 7000, lang)
                self.assertEqual(act.done.count(("spoken", "help")), 1, (first, yes, awake))
        # asked back, then a no in the same breath: the no answers, and an "Okay." after it is no yes (review P3DZ)
        for first, after in (("No? The video is on. No, don't call anyone.", "Okay."), ("不用？电视还开着。不用叫护士。", "好的。"),
                             ("No? The video is on. No.", "Okay."), ("No? The TV is on. No, I don't need anyone.", "Okay."),
                             ("不用？电视还开着。不用了。", "好的。"), ("No? The radio is on. No.", "Okay."),
                             ("不用？收音机还开着。不用叫护士。", "好的。"), ("I'm fine? Help with the light.", None)):
            for awake in (True,):
                a, act = self.assistant()
                a.confirming_ms, a.confirm_pending = 4000, True
                if awake:
                    a.awake_until = 20_000
                lang = "en" if first.isascii() else "zh"
                hear(a, first, 5000, lang)
                if after is None:   # an errand after a question: no call (review P3DZ)
                    self.assertNotIn(("spoken", "help"), act.done, first)
                    continue
                self.assertIsNone(a.confirming_ms, (first, awake))
                hear(a, after, 7000, lang)
                self.assertNotIn(("spoken", "help"), act.done, (first, after, awake))

    def test_a_no_to_calling_staff_while_asked_how_they_are_answers_it(self):
        """Review of P3EB: asked how they are with "shall I call the staff?" waiting, "我没问题吧？不用。" was read unclear,
        the question waited, and the "好的。" after it told staff; the installed Hub ended both."""
        for said, after, lang in (("我没问题吧？不用。", "好的。", "zh"), ("我没问题吧？不用叫人。", "好的。", "zh"),
                                  ("I'm okay? No need to call anyone.", "Okay.", "en"),
                                  ("I'm okay? Don't call my nurse.", "Okay.", "en"),      # review P3ED
                                  ("I'm okay? No need to call my doctor.", "Okay.", "en")):
            for model in (False, True):
                a, act = self.assistant(understand_with_llm=model)
                act.llm_answer = U.Meaning(U.HELP, source="llm") if model else None
                a.care("care.check", CHECK, 0)
                a.confirming_ms, a.confirm_pending = 4000, True
                hear(a, said, 5000, lang)
                self.assertIsNone(a.confirming_ms, (said, model))
                self.assertNotIn(("spoken", "help"), act.done, (said, model))
                self.assertIn(("spoken", "fine"), act.done, (said, model))   # the concern ends, as in the installed Hub
                if model:
                    continue   # (no Hub here ends it, and the stand-in model hears a call in every word, "好的" too)
                hear(a, after, 7000, lang)
                self.assertNotIn(("spoken", "help"), act.done, (said, after, model))
        # unsure, or a feeling beside it: the question is answered, the concern stays, and a yes after tells staff
        # (review P3EC)
        for said, lang in (("I'm not sure I'm okay. Don't call anyone yet.", "en"),
                           ("I don't know if I'm okay. Don't call anyone yet.", "en"),
                           ("I'm okay? My legs feel weak. Don't call my daughter.", "en"), ("我没事吧？我也说不清。不用。", "zh"),
                           ("不用找遥控器，我自己有。", "zh"), ("I'm fine, but don't call my daughter.", "en"),
                           # (review P3ED)
                           ("I can't tell if I'm okay. No need to call anyone.", "en"),
                           ("You think I'm fine? No need to call anyone.", "en"),
                           ("I'm okay but my legs feel weak. Don't call anyone.", "en")):
            a, act = self.assistant()
            a.care("care.check", CHECK, 0)
            a.confirming_ms, a.confirm_pending = 4000, True
            hear(a, said, 5000, lang)
            self.assertNotIn(("spoken", "help"), act.done, said)
            self.assertNotIn(("spoken", "fine"), act.done, said)
        # a fall said, or staff asked for, still tells them
        for said, lang in (("我摔倒了，不用。", "zh"), ("No, I fell.", "en"), ("不用？叫护士吧。", "zh")):
            a, act = self.assistant()
            a.care("care.check", CHECK, 0)
            a.confirming_ms, a.confirm_pending = 4000, True
            hear(a, said, 5000, lang)
            self.assertIn(("spoken", "help"), act.done, said)

    def test_a_question_about_how_they_are_takes_back_no_answer(self):
        """Review of P3EE: "No need to call anyone. I'm okay?" left "shall I call the staff?" waiting, and the "Okay."
        after it told staff; the installed Hub took the no. A yes before such a question is still a yes."""
        for said, lang in (("No need to call anyone. I'm okay?", "en"), ("Don't call my nurse. I'm okay?", "en"),
                           ("不用叫人。我没事吧？", "zh"), ("我不用叫人，我还好吗？", "zh"), ("No need, am I okay?", "en")):
            self.assertEqual(Assistant._yes_or_no(said).kind, U.FINE, said)
            for awake in (True, False):
                a, act = self.assistant()
                a.confirming_ms, a.confirm_pending = 4000, True
                if awake:
                    a.awake_until = 20_000
                hear(a, said, 5000, lang)
                self.assertIsNone(a.confirming_ms, (said, awake))
                hear(a, "Okay." if lang == "en" else "好的。", 7000, lang)
                self.assertNotIn(("spoken", "help"), act.done, (said, awake))
        for said in ("Yes please. I'm okay?", "叫吧。我没事吧？"):
            self.assertEqual(Assistant._yes_or_no(said).kind, U.HELP, said)
        # with anything else in it, a call, a fall or a wait still counts (review P3EF)
        for said, yes in (("No need. I'm okay but can you call a nurse?", "Yes."), ("No need. I'm okay? I just fell.", "Yes."),
                          ("No need. I'm okay after I fell, right?", "Yes."), ("不用喊我的名字，我听见了。", "叫吧。")):
            for awake in (True, False):
                a, act = self.assistant()
                a.confirming_ms, a.confirm_pending = 4000, True
                if awake:
                    a.awake_until = 20_000
                lang = "en" if said.isascii() else "zh"
                hear(a, said, 5000, lang)
                hear(a, yes, 7000, lang)
                self.assertIn(("spoken", "help"), act.done, (said, awake))
        for said, no in (("Yes please. I'm okay, can we wait?", "No."), ("叫吧。要是我现在还好就不用吧？", "不用。")):
            for awake in (True, False):
                a, act = self.assistant()
                a.confirming_ms, a.confirm_pending = 4000, True
                if awake:
                    a.awake_until = 20_000
                lang = "en" if said.isascii() else "zh"
                hear(a, said, 5000, lang)
                self.assertNotIn(("spoken", "help"), act.done, (said, awake))
        self.assertEqual(Assistant._yes_or_no("不用喊护士。").kind, U.FINE)
        for said in ("不用。不用？", "Yes please. No?"):   # a no asked back is still no answer
            self.assertEqual(Assistant._yes_or_no(said).kind, U.NONE, said)

    def test_a_no_to_something_else_is_no_no_to_calling_staff(self):
        """Reviews P3ED: "不用打开门，我自己开。", "不用打手电筒，我自己来。" and "不用找遥控器" were a no to "shall I call
        the staff?", and the "叫吧。" after them told no one; the installed Hub told staff."""
        for said in ("不用打开门，我自己开。", "不用打手电筒，我自己来。", "不用找遥控器，我自己有。",
                     "不用拨开窗帘，我自己来。", "不用打开我电话里的手电筒。"):   # (review P3EE)
            for awake in (True, False):
                a, act = self.assistant()
                a.confirming_ms, a.confirm_pending = 4000, True
                if awake:
                    a.awake_until = 20_000
                hear(a, said, 5000, "zh")
                self.assertIsNotNone(a.confirming_ms, (said, awake))
                hear(a, "叫吧。", 7000, "zh")
                self.assertIn(("spoken", "help"), act.done, (said, awake))
        for said in ("不用打电话。", "不用给我打电话。", "别叫护士。", "不用找人。", "不用打手机。", "不用打医院总机。",
                     ):
            self.assertEqual(Assistant._yes_or_no(said).kind, U.FINE, said)

    def test_they_are_ok_before_the_confirmation_is_said_drops_it(self):
        a, act = self.assistant(understand_with_llm=True)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        a.care("care.check", CHECK, 0)
        a.hearing(True, 4000)
        hear(a, "我有点不对劲", 5000)
        a.hearing(False, 5500)
        for reason in ("acknowledged",):
            a.care("care.cleared", {**CHECK, "reason": reason}, 6000)
        a.tick(8000)
        a.tick(20_000)
        self.assertNotIn("confirm_help", self.says(act))
        act.llm_answer = None
        hear(a, "好", 21_000)
        self.assertNotIn(("spoken", "help"), act.done)

    def test_watching_switched_off_drops_a_confirmation(self):
        a, act = self.assistant(understand_with_llm=True)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        a.care("care.check", CHECK, 0)
        hear(a, "我有点不对劲", 5000)
        a.care("care.cleared", {**CHECK, "reason": "off"}, 6000)
        act.llm_answer = None
        hear(a, "嗯", 9000)
        self.assertNotIn(("spoken", "help"), act.done)

    def test_an_alarm_drops_a_confirmation_and_its_yes(self):
        """Review of P3CP: confirmed nothing, the concern's own wait raised the alarm; They are OK ended it, and a "好"
        after called staff again."""
        a, act = self.assistant(understand_with_llm=True)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        a.care("care.check", CHECK, 0)
        hear(a, "我有点不对劲", 5000)
        self.assertEqual(self.says(act)[-1], "confirm_help")
        a.care("care.alert", CHECK, 7000)
        a.care("care.cleared", {**CHECK, "reason": "acknowledged"}, 8000)
        act.llm_answer = None
        hear(a, "好", 9000)
        self.assertNotIn(("spoken", "help"), act.done)

    def test_a_second_call_the_model_hears_is_confirmed_after_an_old_ones_time(self):
        """Review of P3CP: the first confirmation's time, long past, made a later concern's end think the second one had
        been said, and it never was."""
        a, act = self.assistant(understand_with_llm=True)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        a.care("care.check", CHECK, 0)
        hear(a, "我有点不对劲", 5000)
        a.care("care.cleared", {**CHECK, "reason": "upright"}, 6000)
        second = {"track": 2, "floor": False}
        a.care("care.check", second, 30_000)
        a.hearing(True, 34_000)
        hear(a, "我又有点不对劲", 35_000)
        a.hearing(False, 35_500)
        a.care("care.cleared", {**second, "reason": "upright"}, 36_000)
        a.tick(38_000)
        self.assertEqual(self.says(act).count("confirm_help"), 2)
        act.llm_answer = None
        hear(a, "嗯", 41_000)
        self.assertIn(("spoken", "help"), act.done)

    def test_a_call_the_model_hears_after_someone_looked_raises_nothing(self):
        """Review of P3CQ: They are OK (or watching switched off, or the alarm) while the model still thought about an
        answer, and its "help", coming back with nobody saying anything since, raised a new alarm."""
        for ended in ("acknowledged", "off", "alert"):
            with self.subTest(ended):
                a, act = self.assistant(understand_with_llm=True)
                a.care("care.check", CHECK, 0)

                async def llm(text, asking, a=a, ended=ended):
                    if ended == "alert":
                        a.care("care.alert", CHECK, 6000)
                        a.care("care.cleared", {**CHECK, "reason": "acknowledged"}, 6500)
                    else:
                        a.care("care.cleared", {**CHECK, "reason": ended}, 6000)
                    return U.Meaning(U.HELP, source="llm")
                act.llm = llm
                self.assertEqual(hear(a, "那我要走腿。", 5000).kind, U.NONE)
                a.tick(20_000)
                self.assertNotIn(("spoken", "help"), act.done)
                self.assertNotIn("confirm_help", self.says(act))
                act.llm = Act().llm
                hear(a, "救命", 21_000)
                self.assertIn(("spoken", "help"), act.done, "a call said after it is heard as any is")

    def test_an_alarm_while_the_model_thinks_keeps_its_call(self):
        """Review of P3CR: a rehearsal's alarm (or another concern's) while the model thought took the call away, and
        staff heard only the rehearsal's message. An alarm is no answer: the call goes on as before."""
        a, act = self.assistant(understand_with_llm=True)
        a.care("care.check", CHECK, 0)
        other = {"track": 2, "floor": True}

        async def llm(text, asking):
            a.care("care.alert", other, 5500)
            return U.Meaning(U.HELP, source="llm")
        act.llm = llm
        hear(a, "我有点不对劲", 5000)
        self.assertIn(("spoken", "help"), act.done)

    def test_an_alarm_with_its_sound_off_while_the_model_thinks_keeps_its_call(self):
        """Review of P3CS: with the alarm sound off the voice never went into the alarm, the open alert looked like a
        concern that had ended, and the call was only asked about; nobody answering, staff heard nothing of it."""
        for sound in (True, False):
            with self.subTest(sound=sound):
                a, act = self.assistant(understand_with_llm=True, alarm_sound=sound)
                a.care("care.check", CHECK, 0)

                async def llm(text, asking, a=a):
                    a.care("care.alert", CHECK, 5500)
                    return U.Meaning(U.HELP, source="llm")
                act.llm = llm
                hear(a, "我有点不对劲", 5000)
                self.assertIn(("spoken", "help"), act.done)

    def test_an_alarm_beside_a_question_keeps_a_late_call_with_its_sound_off(self):
        """Review of P3CT: a silent alarm (a rehearsal's) beside another question still open, and the call the model heard
        meanwhile was only asked about, never told: the siren's setting decided it."""
        for sound in (True, False):
            with self.subTest(sound=sound):
                a, act = self.assistant(understand_with_llm=True, alarm_sound=sound)
                a.care("care.check", CHECK, 0)
                other = {"track": 2, "floor": True}
                a.care("care.check", other, 0)

                async def llm(text, asking, a=a, other=other):
                    a.care("care.alert", other, 5500)
                    return U.Meaning(U.HELP, source="llm")
                act.llm = llm
                hear(a, "我有点不对劲", 5000)
                self.assertIn(("spoken", "help"), act.done)
                self.assertNotIn("confirm_help", self.says(act))

    def test_a_call_the_model_hears_as_they_get_up_is_asked_about(self):
        a, act = self.assistant(understand_with_llm=True)
        a.care("care.check", CHECK, 0)

        async def llm(text, asking):
            a.care("care.cleared", {**CHECK, "reason": "upright"}, 6000)
            return U.Meaning(U.HELP, source="llm")
        act.llm = llm
        hear(a, "我有点不对劲", 5000)
        a.tick(8000)
        self.assertEqual(self.says(act)[-1], "confirm_help")
        self.assertNotIn(("spoken", "help"), act.done)
        act.llm = Act().llm
        hear(a, "好", 10_000)
        self.assertIn(("spoken", "help"), act.done)

    def test_an_alarm_with_its_sound_off_ends_a_confirmation(self):
        """Review of P3CQ: with the alarm sound off, the alarm never ran _raise_alarm, and a "好" after called again."""
        a, act = self.assistant(understand_with_llm=True, alarm_sound=False)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        a.care("care.check", CHECK, 0)
        hear(a, "我有点不对劲", 5000)
        self.assertEqual(self.says(act)[-1], "confirm_help")
        a.care("care.alert", CHECK, 7000)
        act.llm_answer = None
        hear(a, "好", 9000)
        a.care("care.cleared", {**CHECK, "reason": "acknowledged"}, 10_000)
        hear(a, "好", 11_000)
        self.assertNotIn(("spoken", "help"), act.done)

    def test_no_to_the_models_call_ends_it_and_nothing_is_asked_after(self):
        a, act = self.assistant(Act(notes={"fine": [("care.cleared", {**CHECK, "reason": "said_fine"})]}),
                                understand_with_llm=True)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        a.care("care.check", CHECK, 0)
        hear(a, "我有点不对劲", 5000)
        act.llm_answer = None
        hear(a, "不用了", 9000)
        a.care("care.cleared", {**CHECK, "reason": "said_fine"}, 9000)
        self.assertEqual(self.says(act), ["ask", "confirm_help", "fine"])
        self.assertNotIn(("spoken", "help"), act.done)

    def test_a_call_the_rules_hear_in_an_answer_still_tells_staff_at_once(self):
        a, act = self.assistant(understand_with_llm=True)
        a.care("care.check", CHECK, 0)
        hear(a, "我起不来了", 5000)
        self.assertIn(("spoken", "help"), act.done)

    def test_the_models_call_during_the_alarm_is_passed_on(self):
        """Staff are told already: the model's call goes to them as before."""
        a, act = self.assistant(understand_with_llm=True)
        act.llm_answer = U.Meaning(U.HELP, source="llm")
        a.care("care.alert", FLOOR, 0)
        hear(a, "那我要走腿。", 5000)
        self.assertIn(("spoken", "help"), act.done)

    def test_an_answer_cut_at_a_pause_is_not_asked_over(self):
        """Thirteenth review: "我没事，就是" then 500 ms: the question asked again at once muted the microphone over "腿麻了"."""
        a, act = self.assistant()
        a.care("care.check", CHECK, 0)
        a.hearing(True, 2000)
        a.hearing(False, 2900)
        self.assertEqual(hear(a, "我没事，就是", 2950).kind, U.UNCLEAR)
        self.assertEqual(self.says(act), ["ask"], "not asked again over the rest of it")
        a.hearing(True, 3400)
        a.hearing(False, 4500)
        self.assertEqual(hear(a, "腿麻了，站不了", 4550).kind, U.HELP)
        self.assertIn(("spoken", "help"), act.done)

    # Eleventh review (11/20)

    def test_staff_are_told_again_is_not_cut_off_by_a_question_asked_again(self):
        """A's "told" said again on its name was cut off 2 s later by B's question asked again."""
        a, act = self.hub_like()
        a.care("care.alert", FLOOR, 0)
        act.finish()                                         # "told", then the siren
        a.care("care.check", {"track": 2, "floor": False}, 40_000)
        act.finish()                                         # B asked
        hear(a, "你好小i", 50_000)                           # "told" again, not yet over
        self.assertEqual(act.done[-1], ("say", "told"))
        a.tick(52_000)                                       # B's 12 s are up
        self.assertEqual(act.done[-1], ("say", "told"))
        act.finish()
        a.tick(53_000)
        self.assertEqual(act.done[-1], ("say", "ask_again"))

    # Tenth review (11/20)

    def test_staff_are_told_again_is_not_cut_off_by_a_question(self):
        a, act = self.hub_like()
        a.care("care.alert", FLOOR, 0)
        act.finish()                                       # "told", then the siren
        hear(a, "救命", 10_000)                            # under the siren: answered once it is over
        a.care("care.check", {"track": 2, "floor": False}, 20_000)
        a.tick(31_000)
        self.assertEqual(act.done[-1], ("say", "told"))
        a.tick(32_000)
        self.assertEqual(act.done[-1], ("say", "told"), "the question waits for it")
        act.finish()
        a.tick(33_000)
        self.assertEqual(act.done[-1], ("say", "ask"))

    def test_a_call_that_raised_the_alarm_is_not_told_twice(self):
        a, act = self.hub_like()
        a.care("care.check", CHECK, 0)
        act.finish()
        hear(a, "救命", 5000)   # the Hub tells staff at once
        act.finish()            # "told", then the siren
        for t in (40_000, 60_000, 90_000):
            a.tick(t)
        self.assertEqual(self.says(act), ["ask", "told"])

    # Ninth review (11/20)

    def test_taking_back_i_am_fine_right_after_is_a_call(self):
        """"我没事" ended a chair check; "我说没事是骗你的" 5 s later, without its name, was let go."""
        for said in ("我说没事是骗你的", "我不好，不是没事", "其实我不太好", "没事才怪", "其实还是叫一下吧"):
            a, act = self.assistant()
            a.care("care.check", CHECK, 0)
            hear(a, "我没事", 5000)
            a.care("care.cleared", CHECK, 5000)
            self.assertEqual(hear(a, said, 10_000).kind, U.HELP, said)
            self.assertIn(("spoken", "help"), act.done)

    def test_a_call_during_a_quiet_alarm_is_never_met_with_silence(self):
        a, act = self.assistant()
        a.care("care.alert", FLOOR, 0)
        hear(a, "我不太好", 600_000)
        self.assertEqual(act.done[-2:], [("spoken", "help"), ("say", "told", "zh")])

    def test_a_call_while_the_siren_sounds_is_answered_once_it_is_over(self):
        a, act = self.assistant()
        a.care("care.alert", FLOOR, 0)
        hear(a, "我不太好", 29_000)   # the siren's last second
        self.assertEqual(self.says(act), ["told"])
        a.tick(31_000)
        self.assertEqual(self.says(act), ["told", "told"])

    def test_help_is_never_pushed_out_by_a_held_shall_i_call(self):
        """With the alarm sound off, "help" is all that tells the room staff are coming."""
        a, act = self.assistant(alarm_sound=False)
        hear(a, "你好小i", 0)
        a.hearing(True, 1000)
        a.hearing(False, 2000)
        hear(a, "我觉得不太对劲", 2000)   # "shall I call the staff?" held
        hear(a, "救命", 2300)
        self.assertEqual(self.says(act)[-1], "help")
        a.tick(4000)
        self.assertEqual(self.says(act)[-1], "help", "and the held question is not said after it")

    # Eighth review (11/20)

    def test_the_end_of_one_alert_does_not_cut_off_another_persons_question(self):
        a, act = self.hub_like()
        a.care("care.alert", FLOOR, 0)
        act.finish()                                       # "told", then the siren
        a.tick(40_000)
        a.care("care.check", {"track": 2, "floor": True}, 40_000)
        self.assertEqual(act.done[-1], ("say", "ask"))
        a.care("care.cleared", FLOOR, 42_000)              # A is helped up while B is asked
        self.assertEqual(act.done[-1], ("say", "ask"), "not stopped")
        act.finish()
        self.assertIsNotNone(a.asked_ms, "the question was said")

    def test_after_i_am_fine_a_yes_from_the_television_calls_nobody(self):
        a, act = self.assistant()
        a.care("care.check", CHECK, 0)
        hear(a, "我没事", 5000)
        a.care("care.cleared", CHECK, 5000)
        for n, said in enumerate(("对", "是的", "要", "Yes.", "哎哟，不错哦", "我没骗你", "这个还是要的")):
            hear(a, said, 7000 + n * 100)
        self.assertNotIn(("spoken", "help"), act.done)

    def test_during_the_alarm_a_yes_is_passed_on_but_does_not_sound_the_siren_again(self):
        a, act = self.assistant()
        a.care("care.alert", {"track": None, "floor": False}, 0)
        hear(a, "是的", 600_000)
        # passed on, and the room hears that staff are told (ninth review: silence), but no siren again
        self.assertEqual(act.done[-2:], [("spoken", "help"), ("say", "told", "zh")])
        self.assertEqual([d for d in act.done if d[0] == "sound"], [("sound", "alarm")])
        hear(a, "对", 610_000)
        self.assertEqual(act.done[-1], ("spoken", "help"), "not said again within 30 s")
        hear(a, "救命", 700_000)   # a call in itself: told and sounded again
        self.assertEqual(act.done[-2:], [("say", "told", "zh"), ("sound", "alarm")])

    def test_with_the_alarm_sound_off_a_call_again_sounds_nothing(self):
        a, act = self.assistant()
        a.care("care.alert", {"track": None, "floor": False}, 0)
        a.settings["voice"]["alarm_sound"] = False
        hear(a, "救命", 600_000)
        self.assertEqual([d for d in act.done if d[0] == "sound"], [("sound", "alarm")])

    def test_stop_written_down_before_the_siren_still_lets_it_sound(self):
        """Ninth review: the sentence may be older than "told", or the television's "安静": the siren never came."""
        a, act = self.hub_like()
        a.care("care.alert", FLOOR, 0)   # "told" is being made
        hear(a, "别响了", 2000)
        self.assertNotIn(("stop",), act.done, '"told" is not cut off (tenth review)')
        a.tick(13_000)
        self.assertIn(("sound", "alarm"), act.done)
        hear(a, "别响了", 50_000)   # once it has sounded: quiet for good
        a.tick(70_000)
        a.tick(100_000)
        self.assertEqual([d for d in act.done if d[0] == "sound"], [("sound", "alarm")])

    def test_the_keyword_spotter_alone_cannot_cancel_the_siren_before_it_sounded(self):
        """The television can sound like "别说了": over "told" it stops what is said, and the siren still comes."""
        a, act = self.hub_like()
        a.care("care.alert", FLOOR, 0)
        a.barge(2000, stop=True)
        a.tick(12_000)
        self.assertIn(("sound", "alarm"), act.done)
        a.barge(14_000, stop=True)   # over the siren: quiet for good
        a.tick(30_000)
        a.tick(60_000)
        self.assertEqual([d for d in act.done if d[0] == "sound"], [("sound", "alarm")])

    def test_a_held_shall_i_call_the_staff_is_not_pushed_out(self):
        """"我觉得不太对劲", a pause, "现在几点了": only the time was said, and a later "嗯" called staff."""
        a, act = self.assistant()
        hear(a, "你好小i", 0)
        a.hearing(True, 1000)
        a.hearing(False, 2000)
        hear(a, "我觉得不太对劲", 2000)
        self.assertIsNone(a.confirming_ms, "not waiting for yes before it is asked")
        hear(a, "现在几点了", 2300)
        a.tick(3000)
        self.assertEqual(self.says(act)[-1], "confirm_help")
        self.assertIsNotNone(a.confirming_ms)

    def test_a_shall_i_call_never_said_leaves_no_yes_waiting(self):
        a, act = self.assistant()
        hear(a, "你好小i", 0)
        a.hearing(True, 1000)
        a.hearing(False, 2000)
        hear(a, "我觉得不太对劲", 2000)   # held
        a.care("care.check", CHECK, 2100)   # the question takes the speaker
        a.care("care.cleared", CHECK, 4000)
        self.assertEqual(hear(a, "嗯", 9000).kind, U.NONE)
        self.assertNotIn(("spoken", "help"), act.done)

    def test_a_replays_recorded_times_do_not_start_the_watchdogs(self):
        a, act = self.hub_like()
        a.tick(1_000_000)
        a.care("care.alert", FLOOR, 5000)   # the replay's own time
        a.tick(1_001_000)
        self.assertNotIn(("sound", "alarm"), act.done)
        self.assertEqual(self.says(act), ["told"])

    # Sixth review (11/20): nothing said over someone still speaking

    def test_its_name_then_a_long_sentence_is_not_cut_off(self):
        """"你好小i，我刚才摔倒了，现在起不来了": "我在呢" 3 s after the name cut the rest off."""
        a, act = self.assistant()
        a.keyword(0)
        a.hearing(True, 0)
        a.tick(4000)
        self.assertEqual(act.done, [])
        a.hearing(False, 6000)
        a.tick(6000)
        self.assertEqual(act.done, [("say", "awake", "zh")], "nothing written down after all: it says it is listening")

    def test_a_slow_answer_is_not_cut_off_by_the_question_again(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.hearing(True, 10_000)
        a.tick(13_000)
        self.assertNotIn("ask_again", [d[1] for d in act.done if d[0] == "say"])
        a.hearing(False, 14_000)
        a.tick(14_000)
        self.assertNotIn("ask_again", [d[1] for d in act.done if d[0] == "say"], "a moment more, in case they go on")
        a.tick(14_700)
        self.assertEqual(act.done[-1][:2], ("say", "ask_again"))

    def test_noise_that_never_ends_is_not_waited_on(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.hearing(True, 1000)
        a.tick(25_000)
        self.assertEqual(act.done[-1][:2], ("say", "ask_again"))

    def test_a_television_cut_into_pieces_still_runs_out(self):
        """The worker cuts speech every 8 s and hears it start again at once: that is one stretch, not a fresh 20 s."""
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        for start in (1000, 9000, 17_000):   # cut at 8 s, and heard again at once
            a.hearing(False, start - 100)
            a.hearing(True, start)
        a.tick(20_000)
        self.assertNotIn("ask_again", [d[1] for d in act.done if d[0] == "say"])
        a.tick(22_000)   # 21 s of one stretch: noise, not someone answering
        self.assertEqual(act.done[-1][:2], ("say", "ask_again"))

    def test_a_pause_starts_a_new_stretch(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.hearing(True, 1000)
        a.hearing(False, 5000)
        a.hearing(True, 9000)
        a.tick(12_000)
        self.assertNotIn("ask_again", [d[1] for d in act.done if d[0] == "say"])

    def test_a_conversation_does_not_end_in_the_middle_of_a_sentence(self):
        a, act = self.assistant()
        a.wake(0)
        a.hearing(True, 11_000)
        a.tick(13_000)
        self.assertEqual(a.state(13_000), "awake")

    def test_anyone_can_still_start_a_conversation_by_name(self):
        a, act = self.assistant()
        heard(a, "你好小i", 0, ME)
        heard(a, "你好小i，把灯关了", 2000, SOMEONE)
        self.assertIn(("lights", {"on": False}), act.done)
        self.assertEqual(heard(a, "开灯", 3000, ME).kind, U.OTHER_VOICE, "now it listens to the one who called it last")

    def test_voices_are_not_told_apart_when_that_is_off_or_unknown(self):
        a, act = self.assistant(only_waker=False)
        heard(a, "你好小i", 0, ME)
        self.assertEqual(heard(a, "开灯", 2000, SOMEONE).kind, U.LIGHT)
        a, act = self.assistant()
        a.wake(0)   # the Wake button: nobody's voice
        self.assertEqual(heard(a, "开灯", 2000, SOMEONE).kind, U.LIGHT)
        a, act = self.assistant()
        heard(a, "你好小i", 0, ME)
        self.assertEqual(heard(a, "开灯", 2000, None).kind, U.LIGHT, "no voiceprint (no speaker model)")

    def test_the_answer_to_whether_they_are_alright_is_taken_from_any_voice(self):
        a, act = self.assistant()
        heard(a, "你好小i", 0, ME)
        a.care("care.check", FLOOR, 1000)
        heard(a, "我没事", 20_000, SOMEONE)
        self.assertIn(("spoken", "fine"), act.done)

    def test_talk_to_someone_else_after_its_name_is_not_answered(self):
        act = Act(thought={"intent": "others", "light": {}, "room": {}, "volume": None, "say": ""})
        a, _ = self.assistant(act)
        heard(a, "你好小i", 0, ME)
        before = len(act.done)
        heard(a, "老王你先坐一下", 2000, ME)
        self.assertEqual(act.done[before:], [])
        heard(a, "你好小i，老王你先坐", 3000, ME)
        self.assertEqual(act.done[-1][:2], ("say", "not_understood"), "with its name it was for it")

    def test_stop_quiets_the_alarm_but_staff_still_come(self):
        a, act = self.assistant()
        a.care("care.check", FLOOR, 0)
        a.care("care.alert", FLOOR, 60_000)
        hear(a, "别响了", 61_000)
        self.assertEqual(act.done[-1], ("stop",))
        self.assertNotIn(("spoken", "fine"), act.done)

    def test_it_answers_in_the_language_it_heard(self):
        a, act = self.assistant()
        hear(a, "Hi S2I", 0, lang="en")
        a.care("care.check", CHECK, 5000)
        self.assertEqual(act.done, [("say", "awake", "en"), ("say", "ask", "en", "chime")])

    def test_a_chosen_language_is_always_used(self):
        a, act = self.assistant(language="en")
        hear(a, "你好小i", 0)
        self.assertEqual(act.done, [("say", "awake", "en")])

    def test_off_means_off(self):
        a, act = self.assistant(enabled=False)
        a.care("care.check", CHECK, 0)
        hear(a, "救命", 1000)
        self.assertEqual(act.done, [])


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.dir.name)))
        from s2i_hub.voice.service import VoiceService
        self.worker = mock.Mock()
        self.service = VoiceService(self.hub, Path(self.dir.name) / "models", link=mock.Mock(), worker=self.worker)

    def tearDown(self):
        self.dir.cleanup()

    def test_talk_not_meant_for_it_stays_off_history(self):
        """11/20: the television and people talking to each other filled History with "voice.heard"."""
        notes, published = [], []
        self.hub.states = {"gw": mock.Mock()}
        self.hub._notes = lambda state, items, now: notes.extend(items)
        self.hub._clock = lambda state, now: now
        self.hub._publish = published.append
        self.hub.voice_note("gw", {"meaning": "none", "woke": False}, "今天天气不错")
        self.hub.voice_note("gw", {"meaning": "other_voice", "woke": False}, "把灯关了")
        self.hub.voice_note("gw", {"meaning": "others", "woke": False}, "老王你先坐")
        self.assertEqual(notes, [])
        self.hub.voice_note("gw", {"meaning": "light", "woke": True}, "开灯")
        self.assertEqual([kind for kind, _ in notes], ["voice.heard"])
        self.assertEqual(len(published), 4, "all still reach the Voice page")

    def test_every_page_hears_whether_the_speaker_is_there(self):
        """The Devices page shows the speaker beside the light node (11/20)."""
        self.service.link.snapshot.return_value = {"port": "COM26", "connected": True, "error": None,
                                                   "status": {"speaker_ok": True, "mic_ok": True, "volume": 90, "underruns": 0}}
        node = self.service.brief()["node"]
        self.assertEqual((node["connected"], node["port"], node["volume"]), (True, "COM26", 90))
        self.service.link.snapshot.return_value = {"port": "auto", "connected": False, "error": "no node", "status": None}
        self.assertEqual(self.service.brief()["node"]["speaker_ok"], None)
        self.service.link = None
        self.assertIsNone(self.service.brief()["node"])

    def test_every_page_has_the_volume_as_set_and_its_floor_for_alerts(self):
        """The top bar's volume (11/21): the setting, not the node's, which is higher while it asks or alarms."""
        self.service.settings["volume"] = 35
        self.service.link = None
        self.assertEqual((self.service.brief()["volume"], self.service.brief()["alert_volume"]), (35, 60))
        self.assertEqual(self.service.snapshot()["volume"], 35)

    def test_what_the_node_hears_itself_say_is_not_sent_and_listening_starts_again_after(self):
        self.service._mic(1, L.MIC_PLAYING, b"\x00\x00")
        self.service._mic(2, L.MIC_PLAYING, b"\x00\x00")
        self.service._mic(3, 0, b"\x01\x00")
        self.assertEqual([c.args[0] for c in self.worker.send.call_args_list],
                         [("reset",), ("echo", b"\x00\x00"), ("echo", b"\x00\x00"), ("audio", b"\x01\x00")],
                         "while it talks only the wake word is listened for, so it can be interrupted")

    def test_a_reply_in_parts_starts_with_the_ready_sentence_while_the_new_one_is_made(self):
        """11/19: "算了，没事。你现在在干什么？" waited for all of "好，没问题。 我在…" to be made as one sentence."""
        from s2i_hub.voice import replies

        async def go():
            s = self.service
            s.loop = asyncio.get_running_loop()
            self.worker.ready = True
            words, voice = replies.reply("ok", "zh")
            s.cache[(words, voice)] = b"\x01\x00"
            s.say("custom", "zh", text=words + " 我在这儿陪着你。", parts=[("ok", None), ("custom", "我在这儿陪着你。")])
            stream = s.link.speak_parts.call_args.args[0]
            await asyncio.sleep(.05)
            self.assertEqual(stream.get_nowait(), b"\x01\x00")
            self.assertTrue(stream.empty())
            asked = self.worker.send.call_args.args[0]
            self.assertEqual((asked[0], asked[2]), ("stream", "我在这儿陪着你。"), "its own words are streamed")
            s._handle(("speech_part", asked[1], b"\x02\x00"))
            await asyncio.sleep(.05)
            self.assertEqual(stream.get_nowait(), (b"\x02\x00", False), "played as soon as it is made")
            s._handle(("speech_part", asked[1], b"\x03\x00"))
            s._handle(("speech_end", asked[1], {}))
            await asyncio.sleep(.05)
            self.assertEqual([stream.get_nowait() for _ in range(3)], [(b"\x03\x00", False), (b"", True), None])
            self.assertEqual(s.saying["text"], words + " 我在这儿陪着你。")

        asyncio.run(go())

    def test_an_interrupted_reply_stops_being_made(self):
        """A reply cut short by its name or "别说了" must not keep the voice busy for the next one."""
        async def go():
            s = self.service
            s.loop = asyncio.get_running_loop()
            self.worker.ready = True
            s.say("custom", "zh", text="这是一个很长的回答。")
            await asyncio.sleep(.02)
            asked = self.worker.send.call_args.args[0]
            self.assertEqual(asked[0], "stream")
            s._handle(("speech_part", asked[1], b"\x01\x00"))
            await asyncio.sleep(.02)
            s.stop()
            await asyncio.sleep(.02)
            self.assertEqual(self.worker.send.call_args.args[0], ("cancel", asked[1]))
            self.assertNotIn(asked[1], s.streams)

        asyncio.run(go())

    def test_bie_shuo_le_while_it_talks_stops_it_unless_it_is_saying_that_itself(self):
        self.service.assistant = mock.Mock()
        self.service.saying = {"text": "好的，我马上帮你看看。", "lang": "zh"}
        self.service._handle(("wake", {"by": "keyword", "word": "stop", "barge": True, "stop": True}))
        self.assertEqual(self.service.assistant.barge.call_count, 1)
        self.service.saying = {"text": "你说“别说了”我就停下。", "lang": "zh"}
        self.service._handle(("wake", {"by": "keyword", "word": "stop", "barge": True, "stop": True}))
        self.assertEqual(self.service.assistant.barge.call_count, 1, "its own words do not stop it")
        self.service._handle(("wake", {"by": "keyword", "word": "xiao_i", "barge": True, "stop": False}))
        self.assertEqual(self.service.assistant.barge.call_count, 2)

    def test_the_brain_is_told_the_language_and_the_last_exchanges(self):
        """11/20: asked in English or Spanish it answered in Chinese; "turn it off again" needs what came before."""
        import time as _time
        s = self.service
        s.llm_ready = True   # loaded and warmed: what is told the brain is what this is about
        s.settings["gpu"] = True
        s.settings["understand_with_llm"] = True
        now = _time.time()
        s.recent.extend([
            {"t": now - 500, "text": "太久以前", "meaning": "chat", "reply": "x"},
            {"t": now - 30, "text": "你好小i", "meaning": "wake", "reply": "我在。"},
            {"t": now - 20, "text": "Turn on do not disturb.", "meaning": "room", "reply": "Do not disturb is on."}])
        with mock.patch("s2i_hub.voice.service.brain.think", new=mock.AsyncMock(return_value=None)) as think:
            asyncio.run(s.think("Actually, turn it off again.", "en"))
        text, history = think.call_args.args[0], think.call_args.kwargs["history"]
        self.assertTrue(text.endswith("(Answer in English.)"), text)
        self.assertEqual(history, [("Turn on do not disturb.", "room", "Do not disturb is on.")])

    def test_a_call_for_help_is_heard_at_any_level(self):
        """P3FD: with near_db set, "I fell and can't get up" said low, nothing asked, was let go before the rules read
        it. Someone on the floor is far from the microphone."""
        s = self.service
        s.settings["near_db"] = -40
        for text in ("I fell and can't get up", "救命", "Help me", "我摔倒了", "Call the nurse"):
            self.assertFalse(s._too_far({"level_db": -65}, text), text)
        self.assertTrue(s._too_far({"level_db": -65}, "Nice weather today"))
        self.assertFalse(s._too_far({"level_db": -30}, "Nice weather today"))
        s.assistant.confirm_pending = True   # "shall I call the staff?" being asked: its answer at any level
        self.assertFalse(s._too_far({"level_db": -65}, "Yes"))
        # asked and waiting: its answer at any level; once the wait is over, low talk is let go again (P3FE)
        from s2i_hub.clock import wall_ms
        from s2i_hub.voice.assistant import CONFIRM_MS
        s.assistant.confirm_pending = None
        s.assistant.confirming_ms = wall_ms() - 1000
        self.assertFalse(s._too_far({"level_db": -65}, "Yes"))
        s.assistant.confirming_ms = wall_ms() - CONFIRM_MS - 1000
        self.assertTrue(s._too_far({"level_db": -65}, "Hi S2I, turn off the lights"))
        self.assertFalse(s._too_far({"level_db": -65}, "Help me"))
        # read at the sentence's own now, as the assistant reads it (P3FF): in at the last millisecond, heard
        asked = s.assistant.confirming_ms = 1_000_000
        self.assertFalse(s._too_far({"level_db": -65}, "Yes", asked + CONFIRM_MS - 1))
        self.assertTrue(s._too_far({"level_db": -65}, "Yes", asked + CONFIRM_MS))

    def test_said_without_its_name_it_is_first_asked_whether_that_was_said_to_it(self):
        """The user, 11/30 evening: "他自己识别我不是在跟他说话，他也可以保持沉默" (listen_after "until_bye")."""
        s = self.service
        s.llm_ready = True
        s.settings["gpu"] = True
        s.settings["understand_with_llm"] = True
        answer = {"intent": "chat", "light": {}, "room": {}, "volume": None, "say": "I'm well."}
        for to_it, expected, asked in ((False, "others", False), (True, "chat", True), (None, None, False)):
            with mock.patch("s2i_hub.voice.service.brain.to_you", new=mock.AsyncMock(return_value=to_it)) as to_you, \
                    mock.patch("s2i_hub.voice.service.brain.think", new=mock.AsyncMock(return_value=answer)) as think:
                got = asyncio.run(s.think("How are you?", "en", named=False))
            self.assertEqual(got and got["intent"], expected, to_it)
            self.assertEqual(think.called, asked, to_it)
            self.assertEqual(to_you.call_args.args[0], "How are you?")
        with mock.patch("s2i_hub.voice.service.brain.to_you", new=mock.AsyncMock(return_value=False)) as to_you, \
                mock.patch("s2i_hub.voice.service.brain.think", new=mock.AsyncMock(return_value=answer)):
            self.assertEqual(asyncio.run(s.think("How are you?", "en"))["intent"], "chat")
        self.assertFalse(to_you.called)   # with its name, or in the other ways of listening, never asked

    def test_whether_it_was_said_to_it_is_read_from_the_model(self):
        import httpx
        from s2i_hub.voice import brain
        replies = iter([{"to_assistant": True}, {"to_assistant": False}, {"to_assistant": "yes"}, "x"])

        async def ask():
            def handler(request):
                body = json.loads(request.content)
                self.assertIn("Now, without its name: Now red", body["messages"][-1]["content"])
                self.assertIn("They said: Make it blue / It answered: Done.", body["messages"][-1]["content"])
                return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(next(replies))}}]})
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                return [await brain.to_you("Now red", "http://llm/v1", "m", client=client,
                                           history=[("Make it blue", "light", "Done.")]) for _ in range(4)]
        self.assertEqual(asyncio.run(ask()), [True, False, None, None])

    # Performance or energy saving (the user, 11/25): warmed before it is timed, 8 s for a sentence

    def _backend(self, s):
        backend = mock.Mock()
        backend.ensure.return_value = None
        backend.url_for.side_effect = lambda url: url
        s.hub.llm = backend
        s.settings["gpu"] = True
        s.settings["understand_with_llm"] = True
        return backend

    def test_energy_saving_leaves_the_model_off_the_graphics_card_until_woken(self):
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = False

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=mock.AsyncMock(return_value=True)) as warm:
                await s._language_model()            # started, nobody has woken it
                self.assertEqual((backend.ensure.call_count, backend.release.call_count), (0, 1))
                s.warm()                              # woken by name
                await s.model_task
                self.assertEqual((backend.ensure.call_count, warm.await_count, s.llm_ready), (1, 1, True))
                s.llm_wanted -= service_mod.LLM_IDLE_S + 1   # a minute and more since
                s._language_model_idle()
                await s.model_task
                self.assertEqual((backend.release.call_count, s.llm_ready), (2, False))
        asyncio.run(go())

    def test_performance_keeps_the_model_and_the_voice_on_the_graphics_card(self):
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = True

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=mock.AsyncMock(return_value=True)):
                await s._language_model()
                self.assertEqual((backend.ensure.call_count, backend.release.call_count, s.llm_ready), (1, 0, True))
                s.llm_wanted -= service_mod.LLM_IDLE_S + 1
                s._language_model_idle()
                self.assertEqual(backend.release.call_count, 0, "kept")
                s.keep_loaded(True)
                await s.model_task
        asyncio.run(go())
        self.assertIn(mock.call(("keep", True)), self.worker.send.call_args_list)
        self.assertIn(mock.call(("warm",)), self.worker.send.call_args_list)

    def test_a_sentence_waits_for_the_model_to_be_warmed_and_then_has_8_s(self):
        s = self.service
        self._backend(s)
        s.settings["keep_loaded"] = False
        order = []

        async def warm(url, model, client=None):
            await asyncio.sleep(.05)
            order.append("warmed")
            return True

        async def ask(text, url, model, asking=False, client=None, **rest):
            order.append("asked")
            return None

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=warm), \
                    mock.patch("s2i_hub.voice.service.llm.ask", new=ask):
                await s.llm("这个怎么弄", False)
        asyncio.run(go())
        self.assertEqual(order, ["warmed", "asked"], "warmed first, then timed")
        from s2i_hub.voice import llm as llm_mod
        self.assertEqual(llm_mod.TIMEOUT_S, 8.0)

    def test_asking_after_someone_readies_the_model_for_their_answer(self):
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = False

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=mock.AsyncMock(return_value=True)):
                s.assistant._ask(0)
                await s.model_task
        asyncio.run(go())
        self.assertEqual(backend.ensure.call_count, 1)

    def test_a_model_not_warmed_in_time_is_not_asked(self):
        """Review of P3AR: past the wait for the warm-up, the sentence went to a cold model, and with its own 8 s
        after, past the 20 s a sentence is waited on. Now the rules alone decide."""
        s = self.service
        self._backend(s)
        s.settings["keep_loaded"] = False
        asked = []

        async def warm(url, model, client=None):
            await asyncio.sleep(1)   # longer than the wait below
            return True

        async def ask(text, url, model, asking=False, client=None, **rest):
            asked.append(text)
            return None

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch.object(service_mod, "WARM_WAIT_S", .05), \
                    mock.patch("s2i_hub.voice.service.llm.warm", new=warm), \
                    mock.patch("s2i_hub.voice.service.llm.ask", new=ask):
                said = await s.llm("这个怎么弄", False)
                s.model_task.cancel()
                return said
        self.assertIsNone(asyncio.run(go()))
        self.assertEqual(asked, [], "not put to a cold model")
        from s2i_hub.voice import brain as brain_mod, llm as llm_mod
        self.assertLessEqual(service_mod.WARM_WAIT_S + llm_mod.TIMEOUT_S, 20, "within a sentence's 20 s")
        self.assertEqual(brain_mod.TIMEOUT_S, llm_mod.TIMEOUT_S, "both ways to the model, the same 8 s")

    def test_performance_switched_on_during_a_release_ends_loaded(self):
        """Review of P3AR: the switch came while a release ran; the model stayed off till the next waking."""
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = False

        def release(url, model):
            s.settings["keep_loaded"] = True   # switched on while this runs
            return True
        backend.release.side_effect = release

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=mock.AsyncMock(return_value=True)):
                await s._language_model()
        asyncio.run(go())
        self.assertEqual((backend.release.call_count, backend.ensure.call_count, s.llm_ready), (1, 1, True))

    def test_energy_saving_lets_go_once_the_alarm_is_over(self):
        """Review of P3AR: the one idle check came during an alarm and was not made again; the model stayed."""
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = False
        later = []

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=mock.AsyncMock(return_value=True)), \
                    mock.patch.object(s, "_idle_later", lambda: later.append(1)):
                s.warm()
                await s.model_task
                s.llm_wanted -= service_mod.LLM_IDLE_S + 1
                s.assistant.alarm = True
                s._language_model_idle()
                self.assertEqual((backend.release.call_count, len(later) >= 2), (0, True), "looked at again later")
                s.assistant.alarm = False
                s._language_model_idle()
                await s.model_task
        asyncio.run(go())
        self.assertEqual((backend.release.call_count, s.llm_loaded), (1, False))

    def test_loaded_but_not_warmed_is_still_let_go(self):
        """Review of P3AR: the warm-up failed after loading, and llm_ready kept energy saving from letting it go."""
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = False

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=mock.AsyncMock(return_value=False)):
                s.warm()
                await s.model_task
                self.assertEqual((s.llm_loaded, s.llm_ready), (True, False))
                s.llm_wanted -= service_mod.LLM_IDLE_S + 1
                s._language_model_idle()
                await s.model_task
        asyncio.run(go())
        self.assertEqual(backend.release.call_count, 1)

    def test_a_slow_failure_waits_its_minute_from_when_it_failed(self):
        """Review of P3AR: the minute was counted from when loading began; one that failed after a minute was tried
        again at the next sentence."""
        s = self.service
        backend = self._backend(s)
        clock = [1000.0]
        backend.ensure.side_effect = lambda url, model: clock.__setitem__(0, clock[0] + 90) or "it did not load"

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.time.monotonic", lambda: clock[0]):
                s.warm()
                await s.model_task
                clock[0] += 5
                s.warm()   # 95 s after it began, 5 s after it failed
                if not s.model_task.done():
                    await s.model_task
        asyncio.run(go())
        self.assertEqual(backend.ensure.call_count, 1)

    def test_performance_keeps_the_voice_through_its_phrases(self):
        """Review of P3AR: preparing the phrases ended by letting the voice go, performance or not."""
        from s2i_hub.voice import worker as W

        class Stop(BaseException):
            pass
        w = W.Worker(None, self.dir.name, "full")
        w.gpu_voice, w.tts, w.tts_parked, w.keep_voice = True, object(), None, True
        w.free_tts = mock.Mock()
        w.load_tts = mock.Mock()
        w.gpu_gb = lambda: 0.0

        def send(kind, *rest):
            if kind in ("prepared", "error"):
                raise Stop(kind, rest)
        w.send = send
        w.speech_jobs.put(("prepare", []))
        with self.assertRaises(Stop) as stopped:
            w.speaking()
        self.assertEqual(stopped.exception.args[0], "prepared")
        w.free_tts.assert_not_called()
        w.keep_voice = False
        w.speech_jobs.put(("prepare", []))
        with self.assertRaises(Stop):
            w.speaking()
        w.free_tts.assert_called_once()

    def test_another_model_is_loaded_and_warmed_before_it_is_asked(self):
        """Review of P3AS: the old model was warmed, the setting named another, and the sentence went to the new name
        with nothing loaded under it."""
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = True
        asked = []

        async def ask(text, url, model, asking=False, client=None, **rest):
            asked.append(model)
            return None

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=mock.AsyncMock(return_value=True)), \
                    mock.patch("s2i_hub.voice.service.llm.ask", new=ask):
                await s._language_model()
                s.settings["llm_model"] = "another-model"
                self.assertFalse(s.llm_ready, "the old one's readiness is not this one's")
                await s.llm("这个怎么弄", False)
        asyncio.run(go())
        self.assertEqual([c.args[1] for c in backend.ensure.call_args_list][-1], "another-model")
        self.assertEqual(asked, ["another-model"])

    def test_the_loader_ends_as_the_last_of_several_switches_says(self):
        """Review of P3AS: release, load and release again, each met by a switch: three rounds ended unloaded with
        Performance on."""
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = False
        flips = iter([True, False, True])

        def flip(*args):
            s.settings["keep_loaded"] = next(flips, s.settings["keep_loaded"])
            s.settle_model()   # as the switch on the page does (keep_loaded)
            return None
        backend.release.side_effect = flip
        backend.ensure.side_effect = flip

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=mock.AsyncMock(return_value=True)):
                s.settle_model()
                while s.model_task is not None and not s.model_task.done():
                    await s.model_task
        asyncio.run(go())
        self.assertTrue(s.settings["keep_loaded"])
        self.assertTrue(s.llm_ready, "loaded, as Performance says at the end")

    def test_back_to_energy_saving_during_an_alarm_it_is_let_go_after(self):
        """Review of P3AS: switched from Performance to energy saving while the alarm sounded; nothing looked again
        once it was over, and the model stayed on the graphics card."""
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = True
        later = []

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=mock.AsyncMock(return_value=True)), \
                    mock.patch.object(s, "_idle_later", lambda: later.append(1)):
                await s._language_model()
                s.assistant.alarm = True
                s.settings["keep_loaded"] = False
                s.keep_loaded(False)
                while s.model_task is not None and not s.model_task.done():
                    await s.model_task
                self.assertTrue(later, "an idle look is set")
                self.assertEqual(backend.release.call_count, 0, "kept while the alarm sounds")
                s.assistant.alarm = False
                s.llm_wanted -= service_mod.LLM_IDLE_S + 1
                s._language_model_idle()
                await s.model_task
        asyncio.run(go())
        self.assertEqual((backend.release.call_count, s.llm_loaded), (1, False))

    def test_the_clauses_of_one_sentence_share_its_time(self):
        """Review of P3AS: each clause had 10 s to wait and 8 s to ask, and one sentence of several went past the
        20 s it is worked on."""
        s = self.service
        self._backend(s)
        s.llm_ready = True
        asked = []

        async def ask(text, url, model, asking=False, client=None, timeout=None):
            asked.append(timeout)
            return None

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.ask", new=ask):
                service_mod.DEADLINE.set(service_mod.time.monotonic() + 3)
                await s.llm("第一句", False)
                service_mod.DEADLINE.set(service_mod.time.monotonic() + .2)
                said = await s.llm("最后一句", False)
                return said
        self.assertIsNone(asyncio.run(go()))
        self.assertEqual(len(asked), 1, "the last clause, its time up, is not put to the model")
        self.assertLessEqual(asked[0], 3)
        self.assertLessEqual(service_mod.SENTENCE_BUDGET_S, 20)

    def test_a_failed_loading_does_not_drop_a_change_asked_for_meanwhile(self):
        """Review of P3AT: model A failed to load while the setting named B; the failure ended the loader, and B was
        never loaded."""
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = True

        def ensure(url, model):
            if model == "model-a":
                s.settings["llm_model"] = "model-b"   # changed while A loads
                s.settle_model()
                return "A did not load"
            return None
        backend.ensure.side_effect = ensure
        s.settings["llm_model"] = "model-a"

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=mock.AsyncMock(return_value=True)):
                s.settle_model()
                while s.model_task is not None and not s.model_task.done():
                    await s.model_task
        asyncio.run(go())
        self.assertEqual([c.args[1] for c in backend.ensure.call_args_list], ["model-a", "model-b"])
        self.assertTrue(s.llm_ready)

    def test_the_same_failing_model_is_not_tried_again_at_once(self):
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = True
        backend.ensure.return_value = "it did not load"

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=mock.AsyncMock(return_value=True)):
                await s._language_model()
                s.settle_model()   # a waking a moment after
                await s.model_task
        asyncio.run(go())
        self.assertEqual(backend.ensure.call_count, 1)

    def test_a_shut_down_assistant_loads_and_lets_go_of_nothing_more(self):
        """Review of P3AT: the old assistant's loader went on beside the restarted one's."""
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = True
        gate = None

        async def go():
            nonlocal gate
            s.loop = asyncio.get_running_loop()
            gate = asyncio.Event()

            async def slow_warm(url, model, client=None):
                await gate.wait()
                return True
            with mock.patch("s2i_hub.voice.service.llm.warm", new=slow_warm):
                s.settle_model()
                await asyncio.sleep(0)
                closing = asyncio.create_task(s.shut_down())
                await asyncio.sleep(.01)
                self.assertFalse(closing.done(), "it waits for its loader")
                gate.set()
                await closing
                s.settle_model()
                s._language_model_idle()
                self.assertTrue(s.model_task.done(), "nothing new started")
        s.worker = None
        s.link = None
        asyncio.run(go())
        self.assertTrue(s.closed)
        self.assertEqual(backend.ensure.call_count, 1)

    def test_a_slow_request_is_cut_at_the_sentences_time(self):
        """Review of P3AT: httpx times each step of a request, and a slow answer arriving in pieces went past it."""
        s = self.service
        self._backend(s)
        s.llm_ready = True

        async def slow(text, url, model, asking=False, client=None, timeout=None):
            await asyncio.sleep(5)
            return "late"

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.ask", new=slow):
                service_mod.DEADLINE.set(service_mod.time.monotonic() + .6)
                started = service_mod.time.monotonic()
                said = await s.llm("一句话", False)
                return said, service_mod.time.monotonic() - started
        said, took = asyncio.run(go())
        self.assertIsNone(said)
        self.assertLess(took, 1.5)

    def _stuck_loading(self, then_restart):
        """An assistant's loading runs on past its shut-down's wait; then_restart: a new assistant is made meanwhile."""
        from s2i_hub.voice.service import VoiceService
        s = self.service
        backend = self._backend(s)
        s.settings["keep_loaded"] = True
        s.worker = s.link = None
        release_gate = threading.Event()
        warmed = []

        def ensure(url, model):
            release_gate.wait(5)
            return None
        backend.ensure.side_effect = ensure

        async def warm(url, model, client=None):
            warmed.append(model)
            return True

        async def go():
            s.loop = asyncio.get_running_loop()
            with mock.patch("s2i_hub.voice.service.llm.warm", new=warm), \
                    mock.patch.object(service_mod, "CLOSE_WAIT_S", .05, create=True):
                s.settle_model()
                await asyncio.sleep(.02)
                await s.shut_down()                   # its wait runs out; the loading goes on
                newer = None
                if then_restart:
                    newer = VoiceService(self.hub, Path(self.dir.name) / "models", link=mock.Mock(), worker=mock.Mock())
                    newer.loop = s.loop
                    newer.settings["keep_loaded"] = True
                    newer.settle_model()              # waits for the Hub's lock
                release_gate.set()
                await s.model_task
                if newer is not None:
                    await newer.model_task
                return newer
        newer = asyncio.run(go())
        return backend, warmed, newer

    def test_a_loading_stuck_past_its_shut_down_stands_aside_for_the_next_assistant(self):
        """Review of P3AU: past the 15 s wait, the old loading went on and warmed, beside the restarted assistant's."""
        backend, warmed, newer = self._stuck_loading(then_restart=True)
        self.assertEqual(len(warmed), 1, "warmed once, by the new assistant only")
        self.assertEqual(backend.release.call_count, 0, "the old one let nothing go under the new one")
        self.assertTrue(newer.llm_ready)

    def test_a_loading_stuck_past_its_shut_down_lets_go_with_the_assistant_off(self):
        backend, warmed, newer = self._stuck_loading(then_restart=False)
        self.assertEqual(warmed, [], "not warmed after its shut-down")
        self.assertEqual(backend.release.call_count, 1, "let go: nobody after it to")

    def test_no_answer_from_the_model_has_lm_studio_checked_once_a_minute(self):
        s = self.service
        s.settings["gpu"] = True
        s.settings["understand_with_llm"] = True

        async def go():
            s.loop = asyncio.get_running_loop()
            # never the real LM Studio: not loaded until this ensure (review of P3AY)
            with mock.patch("s2i_hub.voice.service.brain.think", new=mock.AsyncMock(return_value=None)), \
                    mock.patch("s2i_hub.voice.service.lmstudio.loaded", return_value=False), \
                    mock.patch("s2i_hub.voice.service.llm.warm", new=mock.AsyncMock(return_value=False)), \
                    mock.patch("s2i_hub.voice.service.lmstudio.ensure", return_value=None) as ensure:
                await s.think("讲个笑话", "zh")
                await asyncio.sleep(.05)
                await s.think("讲个笑话", "zh")
                await asyncio.sleep(.05)
            return ensure.call_count
        self.assertEqual(asyncio.run(go()), 1)

    def test_requests_go_to_the_name_the_backend_serves_the_model_under(self):
        """Review of P3AY: LM Studio's copy this Hub loaded has a name of its own, and requests go to it; a backend that
        does not say has the model's own name."""
        s = self.service
        backend = mock.Mock()
        type(backend).name_for = lambda self, url, model: "s2i-hub-1-" + model
        self.assertEqual(s._model_name(backend), "s2i-hub-1-" + s.settings["llm_model"])
        self.assertEqual(s._model_name(mock.Mock()), s.settings["llm_model"])

    def test_cantonese_is_answered_in_mandarin_writing(self):
        s = self.service
        s.llm_ready = True   # loaded and warmed: what is told the brain is what this is about
        s.settings["gpu"] = True
        s.settings["understand_with_llm"] = True
        with mock.patch("s2i_hub.voice.service.brain.think", new=mock.AsyncMock(return_value=None)) as think:
            asyncio.run(s.think("今日天氣點呀？", "yue"))
        self.assertTrue(think.call_args.args[0].endswith("(Answer in simplified Chinese.)"))

    def test_the_speaking_speed_goes_to_the_worker_and_speech_kept_at_the_old_speed_goes(self):
        self.service.cache[("好", "zh")] = b"\x01\x00"
        self.service.speed(1.3)
        self.assertEqual(self.worker.send.call_args.args[0], ("speed", 1.3))
        self.assertEqual(self.service.cache, {})

    def test_a_kept_phrase_made_again_is_said_new_from_then_on(self):
        """B-175: the worker made "好，没问题。" again, nearer its voice; the Hub had the old one in memory."""
        async def go():
            s = self.service
            s.loop = asyncio.get_running_loop()
            self.worker.ready = True
            s.cache[("好，没问题。", "zh")] = b"\x01\x00"
            s.cache[("我在呢，怎么啦？", "zh")] = b"\x05\x00"
            s._handle(("retaken", "好，没问题。", "zh"))
            await asyncio.sleep(.05)
            asked = self.worker.send.call_args.args[0]
            self.assertEqual((asked[0], asked[2], asked[3]), ("speak", "好，没问题。", "zh"), "asked for the new one")
            self.assertNotIn(("好，没问题。", "zh"), s.cache, "the old one is not said meanwhile")
            s._handle(("speech", asked[1], b"\x02\x00"))
            await asyncio.sleep(.05)
            self.assertEqual(s.cache[("好，没问题。", "zh")], b"\x02\x00")
            self.assertEqual(s.cache[("我在呢，怎么啦？", "zh")], b"\x05\x00", "no other phrase is touched")

        asyncio.run(go())

    def test_only_everyday_kept_phrases_may_be_made_again(self):
        """Review P3CV: a take that dropped "不" from "联系不上" would say the opposite: care, help, what staff were told
        and the alarm are never made again."""
        from s2i_hub.voice import replies
        from s2i_hub.voice.service import ALERT_KEYS
        self.service._handle(("ready", {}))
        prepare = next(c.args[0] for c in self.worker.send.call_args_list if c.args[0][0] == "prepare")
        self.assertEqual(prepare[1], self.service.phrases())
        retakable = set(prepare[2])
        for lang, table in replies.REPLIES.items():
            for key, text in table.items():
                self.assertEqual((text, lang) in retakable, key in replies.RETAKE_KEYS, (lang, key))
        self.assertFalse(set(replies.RETAKE_KEYS) & (set(ALERT_KEYS) | {"fine"}))
        self.assertIn(("好，没问题。", "zh"), retakable)

    def test_a_new_worker_is_told_the_speed_before_anything_is_made(self):
        self.service.settings["speed"] = 1.2
        self.service._handle(("ready", {}))
        sent = [c.args[0][0] for c in self.worker.send.call_args_list]
        # keep makes nothing; it comes before the phrases, whose end let the voice go in performance (review of P3AR)
        self.assertEqual(sent[:3], ["speed", "keep", "prepare"])

    def test_changing_the_speed_in_settings_reaches_the_assistant_without_a_restart(self):
        hub = self.hub
        hub.config.voice_models = Path(self.dir.name)
        hub.voice = mock.Mock()
        was = dict(DEFAULTS["voice"])
        hub._voice_settings(was, {**was, "speed": 1.3})
        hub.voice.speed.assert_called_once_with(1.3)
        self.assertEqual(hub.tasks, [], "nothing restarted")

    def test_what_the_speaker_says_goes_to_the_echo_canceller_and_its_report_comes_back(self):
        self.service._far(b"\x01\x00")
        self.assertEqual(self.worker.send.call_args.args[0], ("far", b"\x01\x00"))
        self.service._handle(("echo", {"reduced_db": 20.4}))
        self.assertEqual(self.service.snapshot()["echo"]["reduced_db"], 20.4)

    def test_how_fast_the_voice_was_made_is_shown(self):
        self.service._handle(("speech_end", 7, {"first_ms": 320, "ms": 1500, "rate": .38}))
        self.assertEqual(self.service.snapshot()["speech_made"]["rate"], .38)

    def test_every_reply_is_made_ahead_in_every_language(self):
        from s2i_hub.voice.replies import REPLIES
        phrases = self.service.phrases()
        self.assertEqual(len(phrases), sum(len(table) for table in REPLIES.values()))
        self.assertEqual({lang for _, lang in phrases}, {"zh", "en", "ja", "ko", "es", "fr", "de"})

    def test_save_graphics_memory_runs_the_worker_without_the_gpu(self):
        self.assertEqual(self.service.mode, "full")
        self.hub.settings.update({"voice": {"gpu": False}})
        self.assertEqual(self.service.mode, "light")

    def test_the_worker_needs_its_environment_and_models(self):
        from s2i_hub.voice.worker_client import missing
        with mock.patch.dict(os.environ, {"HF_HOME": self.dir.name, "HF_HUB_CACHE": self.dir.name}):
            gaps = missing(Path(self.dir.name) / "no-python.exe", Path(self.dir.name))
        self.assertEqual(len(gaps), 4, gaps)   # the environment, the wake word, writing down, the voice (B-073)
        self.assertIn("install.ps1 -Voice", gaps[0])

    def test_a_spoken_light_command_changes_the_lights_scene(self):
        self.service.lights({"on": True, "color": [0, 60, 255]})
        scene = self.hub.settings["lights"]["scene"]
        self.assertEqual((scene["on"], scene["color"]), (True, [0, 60, 255]))
        self.service.lights({"on": True, "brighter": 20})
        self.assertEqual(self.hub.settings["lights"]["scene"]["brightness"], 80)
        self.service.lights({"on": True, "brighter": 50})
        self.assertEqual(self.hub.settings["lights"]["scene"]["brightness"], 100)
        self.service.lights({"on": False})
        self.assertFalse(self.hub.settings["lights"]["scene"]["on"])

    def test_a_change_back_said_not_to_be_made_or_remembered_changes_nothing(self):
        """Review P3EG: "Do not change it back.", "不要换回之前的颜色。", "I liked the color before." put the strip back."""
        for said in ("Do not change it back.", "不要换回之前的颜色。", "I liked the color before.", "别换回去了。",
                     "请不要把卧室的灯换回之前的颜色。", "先别给那个灯换回刚才的样子。", "换回之前的颜色。算了，别换了。",
                     "Change it back. Actually, don't."):
            self.assertNotIn("back", U.light_change(said), said)
        for said in ("Change it back. No, leave it as it is.", "Change it back. Actually, don't."):
            self.assertNotIn("back", U.light_change(said), said)
        for said in ("Change it back. Actually, don't change it.", "Change it back. No, don't do that.",
                     "Change it back. Leave it as it is, please.", "换回之前的颜色。就这样吧。", "换回去。保持原样，谢谢。",
                     "Change it back. No, leave it as it is.", "Change it back. Actually, don't."):
            self.assertTrue(U.back_taken_back(said), said)   # the whole of what was said (review P3EO)
        for said in ("Change it back. Actually, don't close the curtains.", "Change it back, I don't like this one.",
                     "换回之前的颜色。"):
            self.assertFalse(U.back_taken_back(said), said)
        for said in ("Change it back. Don't change it.", "Change it back. No, leave it as is.",
                     "Change it back. No, keep the current color.", "Change it back. No, keep it as it is. Then dim the lights."):
            self.assertTrue(U.back_taken_back(said), said)   # review P3EP
        for said in ("换回之前的颜色。", "Change it back please.", "恢复原来的颜色", "Change it back, I don't like this one.",
                     "Change it back. Actually, don't close the curtains."):
            self.assertEqual(U.light_change(said), {"back": True}, said)

    def test_a_change_back_with_nothing_to_go_back_to_says_so(self):
        """Review P3EG: with nothing to go back to, "好" was said and nothing changed."""
        scene = dict(self.hub.settings["lights"]["scene"])
        self.assertIn(self.service.lights({"back": True}), (None, False))
        self.assertEqual(self.hub.settings["lights"]["scene"], scene)
        from s2i_hub.voice.replies import REPLIES
        self.assertTrue(all("light_none" in table for table in REPLIES.values()))

    def test_change_it_back_puts_the_strip_back_as_it_was(self):
        """11/29 at home: "换回之前的颜色。" left it green; the colour before was never kept."""
        self.service.lights({"on": True, "color": [255, 0, 0]})
        self.service.lights({"on": True, "color": [0, 255, 0]})
        self.service.lights({"back": True})
        self.assertEqual(self.hub.settings["lights"]["scene"]["color"], [255, 0, 0])
        self.service.lights({"back": True})   # and back again
        self.assertEqual(self.hub.settings["lights"]["scene"]["color"], [0, 255, 0])
        for said in ("换回之前的颜色。", "恢复原来的灯光", "把灯换回去", "Change it back.", "Back to the previous colour, please."):
            self.assertEqual(U.light_change(said), {"back": True}, said)
            self.assertEqual(U.by_rules(said).kind, U.LIGHT, said)
        self.assertEqual(U.light_change("关灯"), {"on": False})
        from s2i_hub.voice import room_facts
        self.hub.voice = self.service
        facts = room_facts.describe(self.hub, self.service.gateway(), self.service.assistant.state(0), 0)
        self.assertIn("Light strip before the last change", facts)

    def test_a_colour_ends_a_rainbow(self):
        self.service.lights({"on": True, "effect": "wave"})
        self.service.lights({"on": True, "color": [255, 0, 0]})
        self.assertEqual(self.hub.settings["lights"]["scene"]["effect"], "static")


class ReplyTests(unittest.TestCase):
    def test_every_language_says_everything(self):
        from s2i_hub.voice.replies import REPLIES
        for lang, table in REPLIES.items():
            self.assertEqual(set(table), set(REPLIES["zh"]), lang)

    def test_cantonese_is_answered_in_mandarin_and_an_unknown_language_in_the_rooms(self):
        from s2i_hub.voice.replies import reply
        self.assertEqual(reply("ok", "yue")[1], "zh")
        self.assertEqual(reply("ok", "ja")[1], "ja")
        self.assertEqual(reply("ok", "xx")[1], "zh")


class KeywordTests(unittest.TestCase):
    """The keyword spotter hears a wake word before its sentence ends; the sentence brings the command."""

    def assistant(self):
        act = Act()
        return Assistant(settings(), act), act

    def test_wake_word_heard_by_sound_listens_without_speaking_over_the_command(self):
        a, act = self.assistant()
        a.keyword(0)
        self.assertEqual((a.state(100), act.done), ("awake", []))
        asyncio.run(a.heard("嗨，I two I，开灯", "zh", 1200, keyword="hi_s2i"))
        self.assertEqual(act.done, [("lights", {"on": True}), ("say", "ok", "zh")])

    def test_wake_word_alone_is_answered_once_the_sentence_ends(self):
        a, act = self.assistant()
        a.keyword(0)
        asyncio.run(a.heard("你好，小爱。", "zh", 900, keyword="xiao_i"))
        self.assertEqual(act.done, [("say", "awake", "zh")])
        a.tick(5000)
        self.assertEqual(len(act.done), 1)

    def test_wake_word_with_no_sentence_after_it_is_answered_anyway(self):
        a, act = self.assistant()
        a.keyword(0)
        a.tick(1000)
        self.assertEqual(act.done, [])
        a.tick(3500)
        self.assertEqual(act.done, [("say", "awake", "zh")])


class BrainTests(unittest.TestCase):
    """Once woken, what the rules do not place goes to the local model with the room's facts."""

    def awake(self, thought):
        act = Act(thought=thought)
        a = Assistant(settings(), act)
        a.wake(0)
        act.done.clear()
        return a, act

    def test_a_question_is_answered_in_its_own_words(self):
        a, act = self.awake({"intent": "chat", "light": {}, "room": {}, "say": "为什么电脑怕水？因为它会死机呀。"})
        hear(a, "给我讲个笑话", 1000)
        self.assertEqual(act.thought_asked, ["给我讲个笑话"])
        self.assertEqual(act.done, [("say", "custom", "zh", "为什么电脑怕水？因为它会死机呀。")])

    def test_another_way_of_asking_for_the_light(self):
        a, act = self.awake({"intent": "light", "light": {"on": True, "color": [255, 110, 25], "brightness": 10}, "room": {},
                             "say": "好的，灯光已调成柔和模式。"})
        hear(a, "我要睡觉了", 1000)
        self.assertEqual(act.done[0], ("lights", {"on": True, "color": [255, 110, 25], "brightness": 10}))

    def test_its_own_volume_by_the_rules_without_the_model(self):
        a, act = self.awake(None)
        act.volume = lambda way: act.done.append(("volume", way))
        hear(a, "我听不清你说话", 1000)
        hear(a, "你说话太大声了", 2000)
        self.assertEqual([d for d in act.done if d[0] == "volume"], [("volume", "up"), ("volume", "down")])
        self.assertEqual(act.thought_asked, [])

    def test_louder(self):
        a, act = self.awake({"intent": "volume", "light": {}, "room": {}, "volume": "up", "say": "好的，我大声一点。"})
        act.volume = lambda way: act.done.append(("volume", way))
        hear(a, "你说话大声一点", 1000)
        self.assertEqual(act.done[0], ("volume", "up"))

    def answer(self, reply):
        import httpx
        from s2i_hub.voice import brain

        def handler(request):
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(reply)}}]})

        async def go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                return await brain.think("x", "http://llm/v1", "m", "facts", client=client)
        return asyncio.run(go())

    def blank(self, **fields):
        return {"intent": "chat", "light_on": None, "color": None, "brightness": None, "brighter": None, "effect": None,
                "do_not_disturb": None, "make_up_room": None, "volume": None, "say": "x", **fields}

    def test_a_request_filled_in_but_called_chat_is_done(self):
        """11/20: "Please clean my room" came back as chat with make_up_room true, and "I'll ask housekeeping"."""
        self.assertEqual(self.answer(self.blank(make_up_room=True))["intent"], "room")
        self.assertEqual(self.answer(self.blank(volume="up"))["intent"], "volume")

    def test_a_question_about_the_light_changes_nothing(self):
        thought = self.answer(self.blank(light_on=True, color="candle"))
        self.assertEqual(thought["intent"], "chat")
        thought = self.answer(self.blank(do_not_disturb=False))
        self.assertEqual(thought["intent"], "chat", "a state copied as false is not a request")

    def test_the_rooms_services_only_when_asked_for(self):
        a, act = self.awake({"intent": "room", "light": {}, "room": {"do_not_disturb": True}, "say": "好的，已为您开启勿扰模式。"})
        hear(a, "请不要打扰我", 1000)
        self.assertEqual(act.done[0], ("room", {"do_not_disturb": True}))

    def test_help_heard_only_by_the_model_is_asked_about_first(self):
        """11/19: the model read "What can you do for me?" as help, and staff were called. That one the rules now answer;
        anything else only the model takes for help is asked about."""
        a, act = self.awake({"intent": "help", "light": {}, "room": {}, "say": "I've told the staff."})
        hear(a, "My chest feels a bit tight", 1000, lang="en")
        self.assertEqual(act.done, [("say", "confirm_help", "en")])
        self.assertNotIn(("spoken", "help"), act.done)
        hear(a, "No, I'm fine", 3000, lang="en")
        self.assertEqual(act.done[-1], ("say", "ok", "en"))
        self.assertNotIn(("spoken", "help"), act.done)

    def test_yes_to_shall_i_call_the_staff_calls_them(self):
        a, act = self.awake({"intent": "help", "light": {}, "room": {}, "say": "x"})
        hear(a, "我胸口闷", 1000)
        hear(a, "要", 3000)
        self.assertEqual(act.done[-2:], [("spoken", "help"), ("say", "help", "zh")])

    def test_a_call_the_rules_hear_is_never_asked_about(self):
        a, act = self.awake({"intent": "chat", "light": {}, "room": {}, "say": "x"})
        hear(a, "救命", 1000)
        self.assertEqual(act.done[0], ("spoken", "help"))

    def test_two_requests_in_one_breath_are_both_answered(self):
        """11/19: "呃，不需要。现在几点了？" got only "好，没问题"."""
        a, act = self.awake({"intent": "help", "light": {}, "room": {}, "say": "x"})
        hear(a, "我胸口闷", 1000)
        hear(a, "呃，不需要。现在几点了？", 3000)
        said = act.done[-1]
        self.assertEqual(said[:3], ("say", "custom", "zh"))
        self.assertTrue(said[3].startswith("好，没问题。 现在是"), said[3])
        self.assertNotIn(("spoken", "help"), act.done)

    def test_a_slow_model_says_let_me_think_first_then_answers(self):
        """11/20: with the GPU held to 33 W the model took 6-9 s and every answer timed out as "didn't understand"."""
        from s2i_hub.voice import assistant as A
        a, act = self.awake({"intent": "chat", "light": {}, "room": {}, "say": "为什么电脑怕水？因为它会死机呀。"})

        async def slow(text, lang):
            act.thought_asked.append(text)
            await asyncio.sleep(.05)
            return act.thought
        act.think = slow
        with mock.patch.object(A, "THINK_FILLER_S", .01):
            hear(a, "给我讲个笑话", 1000)
        self.assertEqual(act.done[0], ("say", "thinking", "zh"))
        self.assertEqual(act.done[-1], ("say", "custom", "zh", "为什么电脑怕水？因为它会死机呀。"))
        self.assertIsNone(a.thinking)

    def slow_brain(self, act, delay=.05):
        async def slow(text, lang):
            act.thought_asked.append(text)
            await asyncio.sleep(delay)
            return act.thought
        act.think = slow

    def test_the_fall_question_is_never_cut_off_by_a_slow_answer(self):
        """11/20 review: a chat answer coming late replaced the question (or "staff are told" and the siren)."""
        from s2i_hub.voice import assistant as A
        a, act = self.awake({"intent": "chat", "light": {}, "room": {}, "say": "为什么电脑怕水？因为它会死机呀。"})
        self.slow_brain(act, .1)

        async def go():
            with mock.patch.object(A, "THINK_FILLER_S", .05):
                talk = asyncio.ensure_future(a.heard("给我讲个笑话", "zh", 1000))
                await asyncio.sleep(.02)
                a.care("care.check", {"rule": "floor", "track": 1, "zone": None}, 1100)
                await talk
        asyncio.run(go())
        said = [d for d in act.done if d[0] == "say"]
        self.assertEqual(said[-1][:2], ("say", "ask"), said)
        self.assertNotIn("thinking", [d[1] for d in said])
        self.assertNotIn("custom", [d[1] for d in said])

    def test_staff_told_and_the_siren_win_over_a_slow_answer(self):
        from s2i_hub.voice import assistant as A
        a, act = self.awake({"intent": "chat", "light": {}, "room": {}, "say": "x"})
        self.slow_brain(act, .1)

        async def go():
            with mock.patch.object(A, "THINK_FILLER_S", .02):
                talk = asyncio.ensure_future(a.heard("给我讲个笑话", "zh", 1000))
                await asyncio.sleep(.05)   # "let me think" has started
                a.care("care.alert", {"rule": "floor", "track": 1, "zone": None}, 1100)
                await talk
        asyncio.run(go())
        said = [d[1] for d in act.done if d[0] == "say"]
        self.assertEqual(said[-1], "told", act.done)
        self.assertIn(("sound", "alarm"), act.done)

    def test_its_name_while_it_thinks_drops_the_answer_without_a_wait(self):
        from s2i_hub.voice import assistant as A
        a, act = self.awake({"intent": "chat", "light": {}, "room": {}, "say": "x"})
        self.slow_brain(act, .3)
        act.say = lambda key, lang, chime=False, then=None, text=None, parts=None: act.done.append(("say", key))

        async def go():
            with mock.patch.object(A, "THINK_FILLER_S", .02):
                talk = asyncio.ensure_future(a.heard("给我讲个笑话", "zh", 1000))
                await asyncio.sleep(.12)   # "let me think" is being said (from .04 s), and will not finish
                a.barge(1100)
                started = asyncio.get_running_loop().time()
                await talk
                return asyncio.get_running_loop().time() - started
        waited = asyncio.run(go())
        self.assertEqual([d for d in act.done if d[0] == "say"], [("say", "thinking")])
        self.assertLess(waited, 1, "no wait for a filler that was cut off")

    def test_what_follows_its_name_waits_longer_before_let_me_think(self):
        """11/20: talk to someone else, with a slow model, got "let me think" and then nothing."""
        from s2i_hub.voice import assistant as A
        a, act = self.awake({"intent": "others", "light": {}, "room": {}, "say": ""})
        self.slow_brain(act, .15)   # between the two waits, with room either side for Windows' timers
        with mock.patch.object(A, "THINK_FILLER_S", .1):
            hear(a, "老王你先坐一下", 1000)
            self.assertNotIn("thinking", [d[1] for d in act.done if d[0] == "say"], "a follow-up waits twice as long")
            act.thought = {"intent": "chat", "light": {}, "room": {}, "say": "好呀"}
            hear(a, "你好小i，讲个笑话", 2000)
            self.assertIn("thinking", [d[1] for d in act.done if d[0] == "say"], "after its name it says it is thinking")

    def test_a_quick_model_answers_straight_away(self):
        a, act = self.awake({"intent": "chat", "light": {}, "room": {}, "say": "为什么电脑怕水？因为它会死机呀。"})
        hear(a, "给我讲个笑话", 1000)
        self.assertEqual(act.done, [("say", "custom", "zh", "为什么电脑怕水？因为它会死机呀。")])

    def test_a_light_and_a_question_together(self):
        a, act = self.awake({"intent": "chat", "light": {}, "room": {}, "say": "为什么电脑怕水？因为它会死机呀。"})
        hear(a, "把灯关了。给我讲个笑话。", 1000)
        self.assertEqual(act.done[0], ("lights", {"on": False}))
        self.assertEqual(act.done[-1], ("say", "custom", "zh", "好，没问题。 为什么电脑怕水？因为它会死机呀。"))
        self.assertEqual(act.parts, [("ok", None), ("custom", "为什么电脑怕水？因为它会死机呀。")],
                         "said in parts, so the ready-made one starts at once")

    def test_a_cough_is_nobodys_request(self):
        """11/19: a cough was taken for a call for help."""
        a, act = self.awake({"intent": "help", "light": {}, "room": {}, "say": "x"})
        for sound in ("咳。", "嗯……", "呃", "Hmm."):
            hear(a, sound, 1000)
        self.assertEqual((act.done, act.thought_asked), ([], []))

    def test_the_time_comes_off_the_clock(self):
        """11/19: the model said the 26th on the 19th."""
        a, act = self.awake(None)
        hear(a, "现在几点了？", 1000)
        hear(a, "今天星期几", 2000)
        self.assertTrue(act.done[0][3].startswith("现在是"), act.done)
        self.assertTrue(act.done[1][3].startswith("今天是"), act.done)
        self.assertEqual(act.thought_asked, [])

    def test_the_wake_word_while_it_talks_stops_it_and_it_listens(self):
        a, act = self.awake(None)
        a.awake_until = None
        a.barge(5000)
        self.assertEqual(act.done, [("stop",)])
        self.assertEqual(a.state(6000), "awake")

    def test_plain_commands_never_wait_for_the_model(self):
        a, act = self.awake({"intent": "chat", "light": {}, "room": {}, "say": "x"})
        hear(a, "关灯", 1000)
        self.assertEqual(act.thought_asked, [])

    def test_without_the_model_it_says_it_did_not_understand(self):
        a, act = self.awake(None)
        hear(a, "给我讲个笑话", 1000)
        self.assertEqual(act.done, [("say", "not_understood", "zh")])

    def test_it_listens_again_from_when_it_has_finished_speaking(self):
        act = Act(thought={"intent": "chat", "light": {}, "room": {}, "say": "好的"})
        a = Assistant(settings(awake_s=8), act)
        a.wake(0)
        a.tick(7000)
        hear(a, "给我讲个笑话", 7500)
        a.tick(14000)
        self.assertEqual(a.state(14000), "awake", "8 s from the answer, not from the wake word")

    def test_a_wake_word_written_down_otherwise_is_still_a_wake_word(self):
        a, act = Assistant(settings(), Act()), None
        a.keyword(0)
        asyncio.run(a.heard("你好，小安。", "zh", 900, keyword="xiao_i"))
        self.assertEqual(a.act.done, [("say", "awake", "zh")])
        self.assertEqual(W.after_wake_word("你好，小安，现在几点了？"), "现在几点了")


class RoomFactsTests(unittest.TestCase):
    def test_the_light_colour_is_given_by_name(self):
        """With the numbers the model told an orange strip it was blue (11/20)."""
        from s2i_hub.voice.room_facts import colour_name
        self.assertEqual(colour_name([255, 110, 25]), "candle")
        self.assertEqual(colour_name([0, 60, 255]), "blue")
        self.assertEqual(colour_name([250, 5, 5]), "red")
        self.assertEqual(colour_name(None), "unknown")

    """What the language model is told about the people in the room."""

    @staticmethod
    def state(targets, connected=True, frame_age_ms=0, swapped_ms=None):
        return types.SimpleNamespace(
            connected=connected, frame={"t_ms": 100_000 - frame_age_ms, "targets": targets},
            zones=types.SimpleNamespace(snapshot=lambda: [{"name": "Bed", "kind": "bed", "tracks": [2]}]),
            radar_pose={"x": 0.0, "y": 0.0},
            postures=types.SimpleNamespace(tracks={1: types.SimpleNamespace(swapped_ms=swapped_ms)}))

    def test_each_person_with_posture_how_long_and_where(self):
        from s2i_hub.voice.room_facts import people
        targets = [{"id": 1, "posture": "sit", "x_mm": 1200, "y_mm": 1600, "vx_mm_s": 0, "vy_mm_s": 0},
                   {"id": 2, "posture": "lie", "x_mm": 0, "y_mm": 3000, "vx_mm_s": 0, "vy_mm_s": 0}]
        lines = people(self.state(targets, swapped_ms=100_000 - 300_000), 100_000)
        self.assertEqual(lines[0], "Person 1: sitting for about 5 min, keeping still, about 2.0 m from the radar")
        self.assertEqual(lines[1], "Person 2: lying down, on a bed or sofa, keeping still, about 3.0 m from the radar, in the Bed area")

    def test_how_long_outlasts_a_restart_of_the_hub(self):
        """The tracker's memory starts again with the Hub; the timeline's newest posture change does not."""
        from s2i_hub.voice.room_facts import people
        targets = [{"id": 1, "posture": "sit", "x_mm": 0, "y_mm": 1000, "vx_mm_s": 0, "vy_mm_s": 0}]
        line = people(self.state(targets, swapped_ms=100_000 - 120_000), 100_000, last_change=(100_000 - 1_860_000, "sit"))[0]
        self.assertIn("sitting for about 31 min", line)
        line = people(self.state(targets, swapped_ms=100_000 - 120_000), 100_000, last_change=(100_000 - 1_860_000, "stand"))[0]
        self.assertIn("sitting for about 2 min", line)

    def test_walking_and_on_the_floor(self):
        from s2i_hub.voice.room_facts import people
        line = people(self.state([{"id": 3, "posture": "floor", "x_mm": 0, "y_mm": 1000, "vx_mm_s": 600, "vy_mm_s": 0}]), 100_000)[0]
        self.assertIn("on the floor", line)
        self.assertIn("walking", line)

    def test_it_says_when_it_cannot_see(self):
        from s2i_hub.voice.room_facts import people
        self.assertIn("not connected", people(self.state([], connected=False), 100_000)[0])
        self.assertIn("has not reported", people(self.state([], frame_age_ms=9000), 100_000)[0])
        self.assertIn("nobody", people(self.state([]), 100_000)[0])


def not_running():
    """A stand-in event loop that runs nothing: what it is given is closed, not left never awaited (review
    C4-19, B-125)."""
    return mock.Mock(create_task=mock.Mock(side_effect=lambda coroutine: coroutine.close()))


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.dir.name), simulate=True))

    def tearDown(self):
        self.dir.cleanup()

    def test_the_page_hears_that_the_hub_runs_without_the_assistant(self):
        with TestClient(create_app(self.hub)) as client:
            state = client.get("/api/voice").json()
            self.assertFalse(state["running"])
            self.assertIn("without", state["problem"])
            self.assertEqual(client.post("/api/voice/wake").status_code, 409)

    def test_a_change_of_voice_lets_the_old_worker_and_the_speakers_port_go(self):
        """11/20: changing the voice left the old worker running and COM26 held; the new one could not open it."""
        from s2i_hub.voice.service import VoiceService
        service = VoiceService(self.hub, Path(self.dir.name) / "models", link=mock.Mock(), worker=mock.Mock())
        self.hub.voice = service
        asyncio.run(self.hub._stop_voice())
        service.worker.stop.assert_called_once_with()
        service.link.stop.assert_called_once_with()
        self.assertIsNone(self.hub.voice)

    def test_the_pages_test_buttons_wait_while_it_asks_after_someone(self):
        """Sixth review: a test sentence cut the question off, and it was never asked again."""
        from s2i_hub.voice.service import VoiceService
        self.hub.voice = VoiceService(self.hub, Path(self.dir.name) / "models", link=mock.Mock(), worker=mock.Mock())
        self.hub.voice.loop = not_running()
        self.hub.voice.assistant.care("care.check", FLOOR, 0)
        self.assertTrue(self.hub.voice.assistant.asking)
        with TestClient(create_app(self.hub)) as client:
            self.assertEqual(client.post("/api/voice/say", json={"key": "test", "lang": "zh"}).status_code, 409)
            self.assertEqual(client.post("/api/voice/sound", json={"sound": "chime"}).status_code, 409)

    def test_the_question_and_the_siren_are_never_too_quiet_to_hear(self):
        from s2i_hub.voice import service as S
        voice = S.VoiceService(self.hub, Path(self.dir.name) / "models", link=mock.Mock(), worker=mock.Mock())
        voice.settings["volume"] = 10
        voice.loop = not_running()
        voice.say("ask", "zh")
        self.assertEqual(voice.link.volume.call_args.args, (S.ALERT_VOLUME,))
        voice.say("ok", "zh")
        self.assertEqual(voice.link.volume.call_args.args, (10,))
        voice.sound("alarm", 5)
        self.assertEqual(voice.link.volume.call_args.args, (S.ALERT_VOLUME,))
        voice.stop()
        self.assertEqual(voice.link.volume.call_args.args, (10,))

    def test_the_question_about_someone_up_at_night_is_soft_but_never_during_the_alarm(self):
        """The user, 11/24 (B-039): asked softly at night; the alarm keeps everything loud."""
        from s2i_hub.voice import service as S
        voice = S.VoiceService(self.hub, Path(self.dir.name) / "models", link=mock.Mock(), worker=mock.Mock())
        voice.settings["volume"] = 80
        voice.loop = not_running()
        voice.say("ask", "zh", quiet=True)
        self.assertEqual(voice.link.volume.call_args.args, (S.QUIET_VOLUME,))
        voice.settings["volume"] = 0
        voice.say("ask", "zh", quiet=True)
        self.assertEqual(voice.link.volume.call_args.args, (S.QUIET_VOLUME,), "soft, never silent")
        voice.assistant.alarm = True
        voice.say("ask", "zh", quiet=True)
        self.assertEqual(voice.link.volume.call_args.args, (S.ALERT_VOLUME,))

    def test_everything_said_during_the_alarm_is_loud_enough(self):
        """Seventh review: "那就好" during the siren took the node, and the siren with it, down to 10."""
        from s2i_hub.voice import service as S
        voice = S.VoiceService(self.hub, Path(self.dir.name) / "models", link=mock.Mock(), worker=mock.Mock())
        voice.settings["volume"] = 10
        voice.loop = not_running()
        voice.assistant.alarm = True
        voice.say("fine", "zh")
        self.assertEqual(voice.link.volume.call_args.args, (S.ALERT_VOLUME,))
        voice.say("custom", "zh", text="x", parts=[("ok", None), ("confirm_help", None)])
        self.assertEqual(voice.link.volume.call_args.args, (S.ALERT_VOLUME,))
        voice.assistant.alarm = False
        voice.say("confirm_help", "zh")
        self.assertEqual(voice.link.volume.call_args.args, (S.ALERT_VOLUME,), '"shall I call the staff?" too')

    def test_the_volume_slider_keeps_the_siren_loud_enough(self):
        from s2i_hub.voice import service as S
        voice = S.VoiceService(self.hub, Path(self.dir.name) / "models", link=mock.Mock(), worker=mock.Mock())
        self.hub.voice = voice
        self.hub.config.voice_models = Path(self.dir.name)
        voice.assistant.alarm = True
        was = dict(self.hub.settings["voice"])
        voice.settings["volume"] = 10
        self.hub._voice_settings(was, {**was, "volume": 10})
        self.assertEqual(voice.link.volume.call_args.args, (S.ALERT_VOLUME,))
        voice.assistant.alarm = False
        self.hub._voice_settings({**was, "volume": 10}, {**was, "volume": 20})
        voice.settings["volume"] = 20
        voice.apply_volume()
        self.assertEqual(voice.link.volume.call_args.args, (20,))

    def test_the_volume_slider_moved_while_asking_softly_keeps_it_soft(self):
        """Review of P3K: asking softly about someone up at night, the Voice page set to 50: from 35 to 60, no alarm on."""
        from s2i_hub.voice import service as S
        voice = S.VoiceService(self.hub, Path(self.dir.name) / "models", link=mock.Mock(), worker=mock.Mock())
        voice.assistant.concerns = {("night", None, None): "check"}
        voice.settings["volume"] = 50
        voice.apply_volume()
        self.assertEqual(voice.link.volume.call_args.args, (S.QUIET_VOLUME,))
        voice.assistant.concerns = {("night", None, None): "check", ("still", 1, None): "check"}   # someone down too: never quiet
        voice.apply_volume()
        self.assertEqual(voice.link.volume.call_args.args, (S.ALERT_VOLUME,))
        voice.assistant.concerns = {}
        voice.apply_volume()
        self.assertEqual(voice.link.volume.call_args.args, (50,), "asked no more: the page's")

    def test_the_siren_says_whether_the_node_took_it(self):
        from s2i_hub.voice import service as S
        voice = S.VoiceService(self.hub, Path(self.dir.name) / "models", link=mock.Mock(), worker=mock.Mock())
        voice.link.sound.return_value = False
        self.assertIs(voice.sound("alarm", 5), False)

    def test_a_reply_that_came_out_as_the_chime_alone_was_not_said(self):
        """Eighth review: after a restart the worker was still loading, the question came out as the chime alone, and
        counted as asked."""
        from s2i_hub.voice.service import VoiceService

        async def go(made):
            voice = VoiceService(self.hub, Path(self.dir.name) / "models", link=mock.Mock(), worker=mock.Mock())
            voice.loop = asyncio.get_running_loop()

            async def speech(words, lang, keep=True):
                return made
            voice._speech = speech
            said = []
            voice.say("ask", "zh", then=lambda: said.append(True))
            await voice.saying_task
            voice.link.speak_parts.call_args.kwargs["done"]()   # the node has played it
            await asyncio.sleep(0)
            return said
        self.assertEqual(asyncio.run(go(None)), [], "the chime alone")
        self.assertEqual(asyncio.run(go(b"\x01\x00")), [True])

    def test_whose_voice_can_be_chosen(self):
        """11/20: Serena with the warm way of speaking was "太温柔，太夹了"."""
        with TestClient(create_app(self.hub)) as client:
            self.assertEqual(client.put("/api/settings", json={"voice": {"speaker": "vivian"}}).status_code, 200)
            self.assertEqual(self.hub.settings["voice"]["speaker"], "vivian")
            self.assertEqual(client.put("/api/settings", json={"voice": {"speaker": "nobody"}}).status_code, 422)

    def test_the_worker_speaks_in_the_voice_chosen_but_japanese_and_korean_keep_theirs(self):
        from s2i_hub.voice import worker as W
        for speaker, zh in (("uncle_fu", "uncle_fu"), ("nobody", "serena")):
            w = W.Worker(None, self.dir.name, "full", "1.7B", "", speaker)
            self.assertEqual((w.voice("zh"), w.voice("en"), w.voice("ja"), w.voice("ko")), (zh, zh, "ono_anna", "sohee"))

    def test_the_worker_is_started_with_the_voice_chosen(self):
        from s2i_hub.voice.worker_client import WorkerClient
        client = WorkerClient("python", self.dir.name, "full", lambda m: None, tts="1.7B", speaker="dylan")
        self.assertEqual(client.speaker, "dylan")
        source = Path(__file__).resolve().parents[1] / "s2i_hub" / "voice" / "worker_client.py"
        self.assertIn('"--speaker", self.speaker', source.read_text(encoding="utf-8"))

    def test_voice_settings_are_checked(self):
        with TestClient(create_app(self.hub)) as client:
            self.assertEqual(client.put("/api/settings", json={"voice": {"volume": 40, "wake_words": ["hi S2I", "小管家"]}}).status_code, 200)
            self.assertEqual(self.hub.settings["voice"]["wake_words"], ["hi S2I", "小管家"])
            self.assertEqual(client.put("/api/settings", json={"voice": {"port": "COM8 && x"}}).status_code, 422)
            self.assertEqual(client.put("/api/settings", json={"voice": {"llm_url": "http://example.com/v1"}}).status_code, 422)

    def test_listening_until_sent_away_can_be_set(self):
        with TestClient(create_app(self.hub)) as client:
            put = client.put("/api/settings", json={"voice": {"listen_after": "until_bye", "stay_s": 90}})
            self.assertEqual(put.status_code, 200)
            self.assertEqual((self.hub.settings["voice"]["listen_after"], self.hub.settings["voice"]["stay_s"]),
                             ("until_bye", 90))
            self.assertEqual(client.put("/api/settings", json={"voice": {"stay_s": 5}}).status_code, 422)
            self.assertEqual(client.put("/api/settings", json={"voice": {"listen_after": "forever"}}).status_code, 422)


def thought(intent, say="", **fields):
    return {"intent": intent, "light": {}, "room": {}, "volume": None, "say": say, **fields}


class UntilByeTests(unittest.TestCase):
    """The user, 11/30 evening: "不要每次都要呼叫，我呼叫完会让他退下，或者他自己识别我不是在跟他说话，他也可以保持沉默".
    listen_after "until_bye": called once, it listens until sent away or nothing is said to it for stay_s; what was not
    said to it gets no answer."""

    def assistant(self, answer=None, **voice):
        act = Act(thought=answer)
        return Assistant(settings(listen_after="until_bye", awake_s=8, stay_s=60, **voice), act), act

    def test_called_once_it_listens_on_until_sent_away(self):
        a, act = self.assistant()
        hear(a, "Hi S2I, turn off the lights", 0, lang="en")
        a.tick(30_000)
        self.assertEqual(a.state(30_000), "awake")
        hear(a, "Turn on the lights", 30_000, lang="en")
        self.assertEqual(act.done[-2:], [("lights", {"on": True}), ("say", "ok", "en")])
        a.tick(80_000)
        self.assertEqual(a.state(80_000), "awake")   # stay_s from the last thing said to it
        hear(a, "Thank you, that is all", 80_000, lang="en")
        self.assertEqual(act.done[-1], ("say", "bye", "en"))
        a.tick(81_000)
        self.assertEqual(a.state(81_000), "idle")
        before = len(act.done)
        hear(a, "Turn off the lights", 82_000, lang="en")
        self.assertEqual(len(act.done), before)   # sent away: only its name starts the next

    def test_sent_away_in_chinese(self):
        a, act = self.assistant()
        hear(a, "你好小i，开灯", 0)
        hear(a, "好了你退下吧", 20_000)
        self.assertEqual(act.done[-1], ("say", "bye", "zh"))
        self.assertEqual(a.state(21_000), "idle")

    def test_what_was_not_said_to_it_gets_nothing_and_the_conversation_stays(self):
        a, act = self.assistant(thought("others"))
        hear(a, "Hi S2I", 0, lang="en")
        before = len(act.done)
        hear(a, "We built this over the semester", 5000, lang="en")
        self.assertEqual(act.done[before:], [])
        self.assertEqual(act.thought_named, [False])   # the model was told it came without the name
        a.tick(30_000)
        self.assertEqual(a.state(30_000), "awake")
        a.tick(61_000)
        self.assertEqual(a.state(61_000), "idle")   # talk to someone else does not keep it listening

    def test_talk_to_someone_else_near_the_end_does_not_keep_it_listening(self):
        """P3FD: renewed before the model said it was not said to it, it listened awake_s longer each time."""
        a, act = self.assistant(thought("others"))
        hear(a, "Hi S2I", 0, lang="en")   # listens until 60 s
        hear(a, "We built this over the semester", 59_000, lang="en")
        a.tick(61_000)
        self.assertEqual(a.state(61_000), "idle")

    def test_said_to_it_near_the_end_it_is_answered_and_listens_on(self):
        a, act = self.assistant(thought("chat", "I'm well, thank you."))
        hear(a, "Hi S2I", 0, lang="en")
        hear(a, "How are you today?", 59_000, lang="en")
        self.assertEqual(act.done[-1], ("say", "custom", "en", "I'm well, thank you."))
        a.tick(100_000)
        self.assertEqual(a.state(100_000), "awake")

    def test_what_it_cannot_make_out_without_its_name_gets_nothing(self):
        a, act = self.assistant(None)   # the model gives no answer
        hear(a, "Hi S2I", 0, lang="en")
        before = len(act.done)
        hear(a, "We built this over the semester", 5000, lang="en")
        self.assertEqual(act.done[before:], [])
        # with its name it still says it did not catch that
        hear(a, "Hi S2I, we built this over the semester", 9000, lang="en")
        self.assertEqual(act.done[-1], ("say", "not_understood", "en"))

    def test_something_said_to_it_is_answered_without_its_name(self):
        a, act = self.assistant(thought("chat", "I'm well, thank you."))
        hear(a, "Hi S2I", 0, lang="en")
        hear(a, "How are you today?", 20_000, lang="en")
        self.assertEqual(act.done[-1], ("say", "custom", "en", "I'm well, thank you."))

    def test_the_model_hears_a_goodbye_the_rules_do_not_know(self):
        a, act = self.assistant(thought("bye"))
        hear(a, "Hi S2I", 0, lang="en")
        hear(a, "Alright, I am off then", 20_000, lang="en")
        self.assertEqual(act.done[-1], ("say", "bye", "en"))
        self.assertEqual(a.state(21_000), "idle")

    def test_a_call_for_help_still_counts_without_its_name(self):
        a, act = self.assistant(thought("others"))
        hear(a, "Hi S2I", 0, lang="en")
        hear(a, "Help, I fell", 20_000, lang="en")
        self.assertIn(("spoken", "help"), act.done)

    def test_begun_with_the_button_it_listens_to_the_first_voice_only(self):
        a, act = self.assistant()
        a.wake(0)
        heard(a, "把灯调成蓝色", 2000, ME)
        self.assertEqual(heard(a, "把灯关了", 4000, SOMEONE).kind, U.OTHER_VOICE)
        heard(a, "把灯关了", 6000, ME_AGAIN)
        self.assertEqual(act.done[-2:], [("lights", {"on": False}), ("say", "ok", "zh")])

    def test_the_other_ways_are_as_before(self):
        for listen_after in ("always", "question"):
            act = Act(thought=None)
            a = Assistant(settings(listen_after=listen_after, awake_s=8), act)
            hear(a, "Hi S2I", 0, lang="en")
            hear(a, "We built this over the semester", 3000, lang="en")
            self.assertEqual(act.done[-1], ("say", "not_understood", "en"), listen_after)
            self.assertEqual(act.thought_named, [True], listen_after)
            a.tick(40_000)
            self.assertEqual(a.state(40_000), "idle", listen_after)


if __name__ == "__main__":
    unittest.main()
