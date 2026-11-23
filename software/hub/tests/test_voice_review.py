"""What is a call for help, said to nobody in particular or to the assistant, after the review of 11/23 (B-011, B-012,
B-030) and Codex's review of 6f366f7, and what it says of telling staff (B-153)."""
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.voice import understand as U
from s2i_hub.voice.assistant import Assistant
from s2i_hub.voice.service import VoiceService
from tests.test_voice import Act, hear, settings

TOLD_AT_ONCE = ["救命", "救命啊", "救命！救命！", "救救我", "快来人啊", "来人啊", "help", "Help!", "Help me!", "Somebody help me",
                "Help me, please!", "请叫护士，我喘不上气", "快叫医生！", "我摔倒了！救命！", "我胸口好闷！救命！", "叫救护车！", "打120",
                "Call an ambulance!", "Call 911", "Call 112", "我摔倒了，起不来", "I fell and I can't get up"]
ASKED_FIRST = ["救命，太好笑了", "救命！笑死我了", "我的天，救命", "快来，吃饭了", "快来！你看这个", "有人吗？", "喂，有人吗？",
               "帮帮忙，别闹了", "Help! I need somebody", "我摔倒了", "我腿好痛", "快来"]
NOTHING = ["今天天气不错", "这个电视剧救命啊太好笑了", "帮我拿一下遥控器", "我刚才去买菜了", "我没有摔倒，我只是说他起不来"]


class Levels(unittest.TestCase):
    def test_clear_calls_tell_staff_at_once(self):
        for said in TOLD_AT_ONCE:
            self.assertEqual(U.call_level(said), "tell", said)

    def test_calls_beside_ordinary_talk_and_weak_calls_are_asked_about_first(self):
        for said in ASKED_FIRST:
            self.assertEqual(U.call_level(said), "ask", said)

    def test_ordinary_talk_and_talk_of_someone_else_is_nothing(self):
        for said in NOTHING:
            self.assertNotEqual(U.call_level(said), "tell", said)


def assistant(**voice):
    act = Act()
    return Assistant(settings(**voice), act), act


def helped(act):
    return ("spoken", "help") in act.done


class Looped(unittest.TestCase):
    """B-032: noise came out of the recogniser as "help help help help…", matched a call and told staff at once."""

    def test_a_loop_is_told_from_calls_said_again(self):
        for said in ("help help help help help help help help", "救命救命救命救命救命救命救命", "好的好的好的好的好的好的"):
            self.assertTrue(U.looped(said), said)
        for said in ("help help help help", "救命救命救命救命", "救命！救命！", "I fell and I can't get up", "help me"):
            self.assertFalse(U.looped(said), said)

    def test_a_looped_call_is_asked_about_never_told(self):
        import asyncio
        a, act = assistant()
        asyncio.run(a.heard("help help help help help help help help", "en", 0, looped=True))
        self.assertFalse(helped(act))
        self.assertIn(("say", "confirm_help", "en"), act.done)
        asyncio.run(a.heard("help", "en", 30_000))   # said plainly after: told as ever
        self.assertTrue(helped(act))


class AfterFine(unittest.TestCase):
    def test_the_televisions_come_here_is_no_call_after_im_fine(self):
        """B-069: just after "I'm fine", the television's "快来看" told staff at once."""
        for said in ("快来看", "快来看，这个好好笑", "你过来一下", "帮我叫个人"):
            self.assertIsNone(Assistant._call_after_fine(said), said)
        for said in ("其实我不太好你过来一下", "我胸口好闷", "叫不醒", "我说没事是骗你的"):
            self.assertIsNotNone(Assistant._call_after_fine(said), said)


class Unprompted(unittest.TestCase):
    """Through Assistant.heard, as the speaker node's words come in, with nobody speaking to it."""

    def test_two_sentences_that_may_be_calls_are_not_one_alarm(self):
        a, act = assistant()
        hear(a, "快来，吃饭了", 0)
        self.assertIn(("say", "confirm_help", "zh"), act.done)
        hear(a, "救命，太好笑了", 6_000)
        hear(a, "救命，太好笑了", 23_000)
        self.assertFalse(helped(act))

    def test_no_means_no(self):
        a, act = assistant()
        hear(a, "有人吗？", 0)
        hear(a, "不需要", 3_000)
        hear(a, "快来，吃饭了", 8_000)
        self.assertFalse(helped(act))
        self.assertEqual([d for d in act.done if d[:2] == ("say", "confirm_help")], [("say", "confirm_help", "zh")])

    def test_yes_calls_them(self):
        a, act = assistant()
        hear(a, "有人吗？", 0)
        hear(a, "好", 5_000)
        self.assertTrue(helped(act))

    def test_asked_again_once_the_first_question_has_lapsed(self):
        a, act = assistant()
        hear(a, "有人吗？", 0)
        hear(a, "有人吗？", 31_000)
        self.assertEqual(len([d for d in act.done if d[:2] == ("say", "confirm_help")]), 2)

    def test_a_clear_call_while_it_waits_for_yes_or_no(self):
        a, act = assistant()
        hear(a, "有人吗？", 0)
        hear(a, "Call 112", 4_000, lang="en")
        self.assertTrue(helped(act))

    def test_its_own_question_heard_back_is_nothing(self):
        a, act = assistant()
        act.heard_back = lambda text: U.clean(text) == U.clean("要不要我现在就叫工作人员过来？")
        hear(a, "有人吗？", 0)
        hear(a, "要不要我现在就叫工作人员过来？", 2_000)
        self.assertFalse(helped(act))


class Awake(unittest.TestCase):
    def woke(self, said, lang="zh"):
        a, act = assistant()
        hear(a, "你好小i", 0, lang=lang)
        hear(a, said, 1_000, lang=lang)
        return act

    def test_a_clear_call_is_acted_on_at_once(self):
        for said in ("Call 112", "我摔倒了", "叫护士", "救命"):
            self.assertTrue(helped(self.woke(said, "en" if said.isascii() else "zh")), said)

    def test_a_vague_or_everyday_request_is_asked_about(self):
        for said in ("帮我叫个人", "帮我叫个人给客人送毛巾", "Can you help me? I need someone to carry a bag.", "救命，太好笑了"):
            act = self.woke(said, "en" if said.isascii() else "zh")
            self.assertFalse(helped(act), said)


class EchoAndStatus(unittest.TestCase):
    def service(self, state=None, ways=("ntfy",)):
        service = VoiceService.__new__(VoiceService)
        service.hub = mock.Mock()
        service.hub.alert_state.return_value = state
        service.hub.staff.return_value = {"ways": list(ways), "practice": False}
        service.gateway = lambda: "gw-1"
        service.said_log = []
        return service

    def test_what_it_says_follows_this_alerts_message(self):
        for state, told in ((None, "told_trying"), ("trying", "told_trying"), ("sent", "told_sent"), ("failed", "told_unset"),
                            ("none", "told_unset")):
            service = self.service(state)
            self.assertEqual(service._honest("told"), told, state)
            self.assertNotEqual(service._honest("help"), "help", state)   # never "they'll be here soon"
            self.assertNotEqual(service._honest("fine_told"), "fine_told", state)   # never "already on their way"

    def test_with_no_way_set_up_and_no_alert_yet_it_says_nobody_is_reached(self):
        self.assertEqual(self.service(None, ways=())._honest("help"), "help_unset")

    def test_its_own_words_heard_back_are_an_echo_but_a_short_answer_is_not(self):
        service = self.service()
        service.said_log = [(time.time(), U.clean("要不要我现在就叫工作人员过来？"))]
        self.assertTrue(service.heard_back("要不要我现在就叫工作人员过来"))
        self.assertFalse(service.heard_back("叫工作人员"))
        self.assertFalse(service.heard_back("救命"))


class RealService(unittest.TestCase):
    """Codex's review of ab2cf17: built as the Hub builds it, the echo canceller's report (self.echo) hid the echo check;
    once one came in, every call for help failed with TypeError before it was understood."""

    def setUp(self):
        self.dirs = []
        self.fresh()

    def fresh(self):
        import tempfile
        from s2i_hub.hub import Config, Hub
        folder = tempfile.TemporaryDirectory()
        self.dirs.append(folder)
        self.service = VoiceService(Hub(Config(Path(folder.name))), Path(folder.name) / "models", link=mock.Mock(),
                                    worker=mock.Mock())
        self.service.say = mock.Mock(side_effect=self.said)
        self.service.spoken = mock.Mock(return_value=[])

    def tearDown(self):
        for folder in self.dirs:
            folder.cleanup()

    def said(self, key, lang, chime=False, then=None, text=None, parts=None):
        self.service.said_log.append((time.time(), U.clean({"confirm_help": "要不要我现在就叫工作人员过来？"}.get(key, key))))
        if then:
            then()

    def helped(self):
        return mock.call("help") in self.service.spoken.call_args_list

    def test_its_own_question_heard_back_is_nothing_before_and_after_an_echo_report(self):
        for report in (False, True):
            self.fresh()
            if report:
                self.service._handle(("echo", {"erle_db": 12}))
            hear(self.service.assistant, "有人吗？", 0)
            hear(self.service.assistant, "要不要我现在就叫工作人员过来？", 2_000)
            hear(self.service.assistant, "要不要我现在就叫工作人员过来？", 3_000)
            self.assertFalse(self.helped(), report)

    def test_a_real_call_still_counts_after_an_echo_report(self):
        for said, lang in (("救命", "zh"), ("help", "en"), ("Call 112", "en")):
            self.fresh()
            self.service._handle(("echo", {"erle_db": 12}))
            hear(self.service.assistant, said, 0, lang=lang)
            self.assertTrue(self.helped(), said)
            self.assertEqual(self.service.snapshot()["echo"]["erle_db"], 12)   # the page keeps its diagnostics

    def test_ordinary_talk_after_an_echo_report_is_still_understood(self):
        self.service._handle(("echo", {"erle_db": 12}))
        self.assertEqual(hear(self.service.assistant, "今天天气不错", 0).kind, U.NONE)


class WeakCallsAndWhatGoesWithThem(unittest.TestCase):
    """Codex's review of ab2cf17."""

    def test_a_weak_call_said_again_is_no_yes(self):
        a, act = assistant()
        hear(a, "有人吗？", 0)
        hear(a, "有人吗？", 3_000)
        self.assertFalse(helped(act))
        hear(a, "好", 6_000)
        self.assertTrue(helped(act))

    def test_falling_and_not_getting_up_with_one_subject_and_a_call_with_where_they_are(self):
        for said in ("I fell and can't get up", "I fell and cannot get up", "Help! I'm in the bathroom.",
                     "救命！我在卫生间", "我摔倒了起不来", "i fell down and i cant get up"):
            self.assertEqual(U.call_level(said), "tell", said)

    def test_a_fall_long_ago_or_a_habit_is_not_told_at_once(self):
        for said in ("我去年摔倒了，他现在还是站不起来", "I fell last week. I can't get up before seven.",
                     "我上周摔倒了，现在早上起不来", "我摔倒过一次，我妈妈现在起不来", "他昨天晕倒了", "我差点晕倒",
                     "My dad fell last year and still can't get up the stairs", "他手机没反应了", "The TV isn't responding",
                     "I almost fainted", "他没有晕倒", "My father never fainted.", "我没有晕倒，我只是说她起不来",
                     "She didn't pass out", "他从来没昏倒过", "他没有失去意识", "My dad is not unresponsive",
                     "她不是没反应", "He never lost consciousness"):
            self.assertNotEqual(U.call_level(said), "tell", said)

    def test_not_breathing_is_the_emergency_not_a_denial(self):
        for said in ("他没有呼吸了", "She's not breathing", "我妈妈晕倒了，没有反应", "他失去意识了", "他没意识了",
                     "My dad is unresponsive", "My dad isn't breathing"):
            self.assertEqual(U.call_level(said), "tell", said)

    def test_a_denial_alone_asks_nothing(self):
        """Codex's review 8: "My dad is not unresponsive" was asked about, and "他不是没呼吸" told at once."""
        for said in ("他没有失去意识", "My dad is not unresponsive", "他不是没呼吸", "她不是没反应", "He never lost consciousness",
                     "他没有晕倒", "My father never fainted.", "She didn't pass out"):
            self.assertIsNone(U.call_level(said), said)

    def test_one_person_being_fine_does_not_hide_anothers_emergency(self):
        """Codex's review 8: "I'm fine" anywhere took everything back."""
        for said in ("I'm fine, but my dad isn't breathing", "我没事，但是他没有呼吸了", "I didn't fall, but my dad isn't breathing",
                     "I'm okay, he fell and can't get up"):
            self.assertEqual(U.call_level(said), "tell", said)
        for said in ("他摔倒了，不过他没事", "我摔倒了，没事，能起来"):
            self.assertNotEqual(U.call_level(said), "tell", said)

    def test_two_other_people_are_kept_apart(self):
        """Codex's review 9: "我妈妈没事" took back the dad's fall, and the dad's fall and the mom's not getting up were
        one emergency."""
        for said in ("我妈妈没事，我爸爸摔倒了起不来", "My mom is fine. My dad fell and can't get up.", "My dad fell. He can't get up.",
                     "我奶奶摔倒了，她起不来"):
            self.assertEqual(U.call_level(said), "tell", said)
        for said in ("My dad fell. My mom can't get up.", "我爸爸摔倒了，我妈妈起不来", "她摔倒了，他站不起来"):
            self.assertNotEqual(U.call_level(said), "tell", said)

    def test_the_one_who_fell_is_the_subject_not_whoever_else_is_named(self):
        """Codex's review 10: "I fell trying to help my dad" was taken for the dad's fall."""
        for said in ("I fell trying to help my dad. I can't get up.", "我摔倒了想扶我爸爸，我自己起不来"):
            self.assertEqual(U.call_level(said), "tell", said)
        self.assertEqual(U.who("my dad fell", 7), "dad")
        self.assertEqual(U.who("我爸爸摔倒了", 3), "dad")
        self.assertEqual(U.who("i fell trying to help my dad", 2), "self")

    def test_one_clause_with_two_people_is_two_people(self):
        """Codex's review 11: the subject nearest the verb, and two people in one clause kept apart."""
        self.assertEqual(U.call_level("My father was next to me when I fell. I can't get up."), "tell")
        for said in ("I fell and my father can't get up.", "我摔倒了但我爸爸起不来"):
            self.assertNotEqual(U.call_level(said), "tell", said)

    def test_someone_with_them_down_now_is_told_at_once(self):
        """Codex's review of 09ac4cd: both waited for a yes."""
        for said in ("My dad fell and can't get up.", "My grandpa just fell and isn't responding.", "我爸爸摔倒了，起不来",
                     "我妈妈摔倒了，叫她没反应", "他晕倒了", "She's not breathing", "Someone collapsed and won't wake up"):
            self.assertEqual(U.call_level(said), "tell", said)


if __name__ == "__main__":
    unittest.main()
