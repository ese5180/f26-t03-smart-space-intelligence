"""What is a call for help, said to nobody in particular or to the assistant, after the review of 11/23 (B-011, B-012,
B-030), and what it says when staff cannot be reached (B-153)."""
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.voice import understand as U
from s2i_hub.voice.service import VoiceService

TOLD_AT_ONCE = ["救命", "救命啊", "救命！救命！", "救救我", "快来人啊", "来人啊", "help", "Help!", "Help me!", "Somebody help me",
                "我摔倒了！救命！", "我胸口好闷！救命！", "叫救护车！", "打120", "Call an ambulance!", "Call 911",
                "我摔倒了，起不来", "I fell and I can't get up"]
ASKED_FIRST = ["救命，太好笑了", "救命！笑死我了", "我的天，救命", "快来，吃饭了", "快来！你看这个", "有人吗？", "喂，有人吗？",
               "帮帮忙，别闹了", "Help! I need somebody", "我摔倒了", "我腿好痛", "快来"]
NOTHING = ["今天天气不错", "这个电视剧救命啊太好笑了", "帮我拿一下遥控器", "我刚才去买菜了"]


class SaidToNobody(unittest.TestCase):
    def test_clear_calls_tell_staff_at_once(self):
        for said in TOLD_AT_ONCE:
            self.assertEqual(U.unprompted_call(said), "tell", said)

    def test_calls_beside_ordinary_talk_and_weak_calls_are_asked_about_first(self):
        for said in ASKED_FIRST:
            self.assertEqual(U.unprompted_call(said), "ask", said)

    def test_ordinary_talk_is_nothing(self):
        for said in NOTHING:
            self.assertIsNone(U.unprompted_call(said), said)


class SaidToTheAssistant(unittest.TestCase):
    def test_a_favour_asked_is_not_a_call(self):
        for said in ("帮我查一下明天的天气", "帮我讲个故事", "帮我设个闹钟", "帮我记一下", "帮我翻译一下", "Can you help me set a timer?",
                     "help me pick a song"):
            meaning = U.by_rules(said)
            self.assertTrue(meaning.kind != U.HELP or U.only_generic_help(said), said)

    def test_a_real_call_is_still_one(self):
        for said in ("救命", "我摔倒了", "我起不来了", "叫护士", "我胸口好痛", "help me", "I can't get up"):
            self.assertEqual(U.by_rules(said).kind, U.HELP, said)
            self.assertFalse(U.only_generic_help(said), said)


class Unreached(unittest.TestCase):
    def service(self, ways, last=None):
        service = VoiceService.__new__(VoiceService)
        service.hub = mock.Mock()
        service.hub.staff.return_value = {"ways": ways, "practice": False}
        service.hub.staff_last = {} if last is None else {"gw-1": last}
        service.gateway = lambda: "gw-1"
        return service

    def test_staff_are_not_promised_with_no_way_to_tell_them(self):
        service = self.service([])
        self.assertEqual([service._honest(k) for k in ("help", "told", "fine_told", "ask")],
                         ["help_unset", "told_unset", "told_unset", "ask"])

    def test_nor_once_every_way_failed(self):
        failed = {"t_ms": time.time() * 1000, "failed": ["ntfy"], "all_failed": True}
        self.assertEqual(self.service(["ntfy"], failed)._honest("told"), "told_unset")
        self.assertEqual(self.service(["ntfy"])._honest("told"), "told")


if __name__ == "__main__":
    unittest.main()
