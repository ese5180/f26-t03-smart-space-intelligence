"""The voice assistant's side of the conversation. Pure logic on the times it is given; act does the speaking.

It is quiet until woken ("hi S2I", "你好小i", or the Hub's Wake button), and then takes one command, or a few in a row,
for awake_s. Two things need no wake word: an answer while the Hub is asking after someone, and a call for help
("救命", "help me"), which is acted on at any time when help_anytime is on.

When the Hub asks after someone (care.check) it says so out loud and listens. An answer goes to the Hub's care rules
(Hub.spoken), which decide what it may end: "fine" from someone off the floor ends the question; from the floor, or
once staff have been told, it ends nothing. Whatever it cannot understand it asks about again, at most max_asks times;
silence changes nothing, and the Hub's own timers still tell staff. When staff are told (care.alert) it says so and
sounds the alarm, which stops when the concern ends.

Once woken, what the rules do not place goes to act.think, the local language model with what the Hub knows of the
room (brain.py): other ways of asking for the light, the room's services, questions and small talk, answered in the
language spoken. It listens again for awake_s from when it has finished speaking, not from when it was spoken to.

act needs: say(key, lang, chime=False, then=None), sound(name, repeat), stop(), spoken(answer) -> notes,
lights(change) -> bool, room(change), volume("up" or "down"), understood(meaning, text, lang, woke), warm(), llm(text, asking) -> awaitable
Meaning or None, and think(text, lang) -> awaitable dict (intent, light, room, say) or None.
"""
import asyncio
from datetime import datetime
import math
import re

from ..care import concern_key
from . import replies
from . import understand as U
from . import understand_before as UB
from . import wake
from .replies import HEARD

ANSWER_WAIT_MS = 12_000   # no answer this long after the question has been said: ask again
KEYWORD_ALONE_MS = 3_000  # the wake word was heard but no sentence followed this long: it was said on its own
HEARING_MOST_MS = 20_000  # someone "speaking" longer than this is noise: it is not waited on any more
STRETCH_GAP_MS = 1_500    # speech again this soon after speech is the same stretch (the worker cuts long speech up)
REPLY_GRACE_MS = 600      # a reply waits this long after someone stops speaking, in case they go on
REPLY_HOLD_MOST_MS = 4_000   # and at most this long: with the television on, someone is always "speaking"
FIRST_ASK_WAIT_MS = 6_000    # the first question waits this long at most for someone speaking (perhaps calling) to stop
CONFIRM_SAY_MS = 10_000      # how long "shall I call the staff?" may take to say: nothing lesser is said over it
VOICE_CALL = concern_key({"track": None})   # the concern a call heard out loud opens (Care's called_ms)
# Asking for someone to be called, with nothing of how they are ("请叫工作人员", "Please call the staff"): a yes to
# "shall I call the staff?", which a later no takes back (review P3DL)
STAFF_ASKED = re.compile(r"(请|麻烦|帮我|快)?(叫|喊|找|通知)(一下|个|一个|我的?)?(工作人员|护士|护工|医生|大夫|家人|儿子|女儿|老伴|人)"
                         r"(过来|来)?(吧)?|\b(call|get|fetch)\b[^.!?,，\d]{0,14}\b(staff|nurse|someone|somebody|doctor|"
                         r"caregiver|carer|aide|helper|family|daughter|son|wife|husband|mom|mum|mother|mommy|dad|father|daddy|"
                         r"grandson|granddaughter|them)\b", re.I)
# A call to an emergency number or service, asked for (review P3DN): a sentence, or a piece of one between commas, that
# begins with it once only asking words are taken off ("Call 911, someone please.", "Someone call an ambulance.",
# "快叫一辆救护车。"). So a number for a room or a line ("Call room 112": review P3DP), a call said not to be made or
# asked of someone else ("Don't get someone to call 911.", "Do not call 911 or send an ambulance.", "不要叫人打120。"),
# and one only told of ("They promised to send an ambulance yesterday.", "护士刚才说会派一辆救护车。") are not (review
# P3DQ).
EMERGENCY_START = re.compile(r"^((call|dial|ring|phone)\s+(911|999|112|nine one one|9-1-1|9 1 1)"
                             r"(?=\s*($|please|now|right now|right away|asap|quick|quickly|immediately|for\b|and\b|or\b))|"
                             r"(call|get|send)\s+((me|us|her|him|them)\s+)?(an?\s+)?ambulances?\b|"
                             r"(打|拨|叫|喊)\s*(个|一个|一辆|辆|一下)?\s*((120|110|119)(?!\s*([\d号房分室楼层间栋座床病窗-]|这个|那个))|救护车)|"
                             r"(派|送)\s*(一)?(辆|个)?\s*救护车)", re.I)
# What asks it of someone, before the call ("please", "someone", "could you", "快", "帮我", "你")
ASKING_PREFIX = re.compile(r"^((please|quick|quickly|hurry|someone|somebody|anyone|anybody|you|just|now|right now|go|ok|okay|"
                           r"so|then|can you|could you|would you|will you|can someone|could someone|would someone|"
                           r"will someone|i need you to|i want you to|you need to|you have to|you should|you must|快点|快|"
                           r"(ask|tell|get|have) (someone|somebody|anyone|anybody)( to)?|don'?t forget to|do not forget to|"
                           r"remember to|don'?t hesitate to|don'?t wait to|don'?t wait,? just|feel free to|go ahead and|"
                           r"别忘了|别忘记|不要忘了|不要忘记|记得|别犹豫|别等了|真的要|一定要|必须|"
                           r"赶紧|赶快|马上|立刻|现在|请您|请|麻烦您|麻烦你|麻烦|劳驾|帮我|帮忙|给我|你们|您|你|快去|去|先|能不能|"
                           r"可不可以|你能|"
                           r"我要你|拜托|叫别人|让别人|叫人|找人|让人|喊人)\s*)+", re.I)
# "call, 911" is one call ("Please call, 911.")
CALL_COMMA = re.compile(r"\b(call|dial|ring|phone)\s*,\s*(?=(911|999|112|nine one one|9-1-1|9 1 1)\b)", re.I)
# A no left open before a pause, so the call after the pause is what it says no to ("Don't, please, call 911.", "Do not,
# under any circumstances, call 911.", "You don't need to, right now, call 911."): not one said whole ("I don't know
# what to do, call 911!", "I'm not sure, call 911.") (reviews P3DP, P3DQ)
NEG_OPEN = re.compile(r"(\b(don'?t|do not|never|no need to)|\b(don'?t|do not|never|not)\b(\s+\w+){0,3}\s+(to|should|must)|"
                      r"\b(don'?t|do not|never)\b[^,.!?]*\b(or|nor))\s*$|"
                      r"(不要|不用|别|甭|不必|没必要|不需要|无需)[你我他她们给帮先再马上现在立刻去让别人都也就还急着赶紧由]{0,8}$", re.I)
# Said only to stress what stands around it
PAREN_WORDS = re.compile(r"(please|ever|really|you|just|yet|now|right now|for me|for now|under any circumstances|at all|"
                         r"whatever you do|i beg you|seriously|honestly|if at all possible|if possible|if you can|"
                         r"if you don'?t mind|actually|on my behalf|for my sake|personally|i mean|well|"
                         r"无论如何|千万|求你了|拜托|拜托你|其实|真的)", re.I)
# A short aside with no no in it and no call, said between a no and the call ("Please don't, my dear, call 911.")
ASIDE = re.compile(r"(\w+\s*){1,3}|[一-鿿]{1,4}", re.I)
NO_IN_ASIDE = re.compile(r"\b(no|not|don'?t|never|nobody|nothing)\b|n'?t\b|[不别甭没]|\b(call|dial|ring|send|get)\b|[打拨叫喊派]", re.I)
# Told of, not asked for: said after someone else's words ("The TV said, call 911.", "电视里有人喊，打120！",
# "He said, please send an ambulance in the video.") (reviews P3DR-P3DT)
QUOTE_END = re.compile(r"(原话是|原话|说的是|写的是)\s*$|\b(said|says|say|yelled|yells|shouted|shouts|screamed|screams|told (me|us|him|her|them)|was like|goes|"
                       r"asked|asks|read|reads|state|states|stated)\b(\s+\w+){0,8}\s*$|"
                       r"((喊|嚷)(着|道|了|起来)?|(说|说着|说道|叫着|写着|播|播着|问(?!题))\S{0,4})\s*$", re.I)
# Urged on to call, the no in it no no to the call ("Don't wait to get a nurse.", "别犹豫，叫护士。")
URGED = re.compile(r"\b(don'?t|do not)\s+(wait|hesitate|delay|take (too |so )?long|be (too |so )?(long|slow))\b|别犹豫|别等|不要犹豫|"
                   r"不要等|别拖|别耽误|别磨蹭", re.I)
# The speaker getting someone themselves, not asking for it ("Don't wait here while I get my daughter.": review P3DT)
BY_MYSELF = re.compile(r"(\b(i|i'?ll|i will|i'?m going to|i am going to|we|we'?ll|let me)\s*|\b(while|when|because|before|after|until)\s+"
                       r"(i|we)\b[^,.!?]*|(?<![给帮让替叫])我(去|自己|来|先|要|会)?\s*)$", re.I)
# What makes the number a line, a room or a desk, after it in the same piece ("打110那边的分机", "120值班室")
LINE_AFTER = re.compile(r"^\s*(那边的|这边的|那里的|的|号|这个|那个)?\s*(分机|房间|病房|值班室|号房|前台|总机|办公室|科室|护士站)|"
                        r"^\s*(extension|ext|room|reception|desk|office|line)\b", re.I)
# A no said before "and", which goes on to the next thing too ("Don't go and call 911.", "Don't pick up the phone and ...")
NO_BEFORE_AND = re.compile(r"\b(don'?t|do not|never|no need to)\b|不要|不用|别(?![人的处])|甭|没|不会|不能", re.I)
# A feeling said not to be there ("I am not dizzy", "I don't feel sick", "我不头晕", "没有不舒服")
NOT_FELT = re.compile(r"(\b(not|never)|n'?t)\s+((feel|feeling|felt|getting|very|really|even|at all|have|any)\s+){0,2}(dizzy|"
                      r"lightheaded|light headed|sick|faint|in pain|in any pain|pain|hurt|hurting|nauseous|short of breath|"
                      r"trouble breathing|bleeding)\b|"
                      r"(不|没|没有|并不)(觉得|感觉|太)?(头晕|晕|疼|痛|难受|不舒服|恶心|胸闷|流血)", re.I)
# Where they are, said beside a cry for help ("I need help. I'm in room 112.", "帮帮我，我在卫生间")
WHERE_I_AM = re.compile(r"(i'?m|i am|we'?re|we are)\s+(in|at|on)\b.*|(我|我们)(现在)?在\S{1,8}", re.I)
# Said to be a drill, in a piece of its own ("这是演练，打120。"); "not a drill" is no drill (review P3DT)
A_DRILL = re.compile(r"(?!.*\b(not|no)\b)(?!.*n't)(?!.*不)((this is|it'?s|it is|that'?s)( just| only)? (a |an )?(fire |practice |training )?"
                     r"(drill|test|exercise|practice)\b.*|we'?re (doing|having|running|in) (a |an )?(fire |practice )?"
                     r"(drill|exercise|practice)\b.*|for the (training )?(exercise|drill|practice|demonstration|demo)\b.*|"
                     r"(这是|这只是|只是|这是在|现在在|正在|我们在)(搞|做)?(演练|演习|测试|练习|训练).*)", re.I)
# Someone else's words, said to be so after them ("Call 911. That's what he said.", "这是他说的")
QUOTE_AFTER = re.compile(r"that'?s what (he|she|they|someone|somebody|the \w+) (said|says|told \w+|yelled)|"
                         r"这是(他|她|别人|老师|医生|护士)\S{0,3}(说|喊)的", re.I)
# A no about how to do it, not about the call after "and" ("Don't panic and call 911.", "Do not hang up and call 911.")
CALM = re.compile(r"\b(panic|worry|hang up|freak out|rush|be afraid|be scared)\b|着急|慌|害怕|担心|紧张|挂", re.I)
# Not now, but when something else happens ("When I ask, please call the nurse.", "等我说了再叫护士")
LATER = re.compile(r"\s*((when|once|after|whenever|as soon as)\b[^,，]*[,，]|(等|等到|待会|明天|以后)[^，,]*[，,])", re.I)
# A cry for help said on its own ("I need help, don't call my daughter.", "帮帮我"): staff are told (review P3DR)
CRY = re.compile(r"((please|someone|somebody)\s+)*(help( me| us)?( please)?|i need help|i need some help|i need your help|"
                 r"can you help me|could you help me|somebody help( me)?)|救命啊?|"
                 r"帮帮我|救救我|救我|我需要帮助|快来人|来人啊?|快来人啊", re.I)
QUOTE_BY_ME = re.compile(r"^\s*(i\s+(just\s+)?(said|say|told you|am saying|'m saying)|我\s*(刚才|刚|都)?\s*(说|说了|喊|跟你说))\s*$", re.I)
# The number said on its own, as the whole of what is said, thanks or please beside it ("911, please.", "Please, 911.",
# "911! Thank you."); a number after a word for a room or a line is that ("Room number: 112.": reviews P3DP, P3DQ)
NUMBER_ALONE = re.compile(r"\W*((please|ok|okay)\W+)*(911|999|112|nine one one|9-1-1|9 1 1)\W*"
                          r"((please|now|quick|quickly|hurry|thank you|thanks)\W*)*", re.I)
# A call said not to be made, words between the no and the call ("别帮我打120", "不用由你帮我打120", "Don't get someone to
# call 911": review P3DQ)
NEG_CALL = re.compile(r"(不要|不用|别(?![人的处])|甭|不必|没必要|不需要|无需)(?![忘犹等拖耽])[^，,。.!?！？忘]{0,8}?(打(?!开|扫|字|针)(?=\S{0,3}(电话|手机|座机|总机|分机|给|1[012][09]|9\s*1\s*1|\d|人|护士|医生))|拨(?!开)(?=\S{0,3}(电话|手机|号|总机|分机|给|1[012][09]|9\s*1\s*1|\d))|叫|喊(?=\S{0,3}(人|护士|工作人员|医生|大夫|护工|家人|儿子|女儿|老伴|救护车|120|110))|派|找(?=\S{0,3}(人|护士|工作人员|医生|大夫|护工|家人|儿子|女儿|老伴)))|"
                      r"\b(don'?t|do not|never|no need to)\b(?!\s+(forget|hesitate|wait|delay|take|be\s))[^,.!?]{0,30}?(\b(call|dial|ring)\b|"
                      r"\b(get|send|fetch)\s+(me\s+|us\s+)?(someone|somebody|anyone|anybody|a nurse|the nurse|nurses|the staff|"
                      r"staff|help|an ambulance|a doctor|the doctor|my \w+)\b)", re.I)
# What may end a piece that only takes it back or puts it off ("先等一下吧", "算了吧", "不用了啊")
HELD_TAIL = re.compile(r"(吧|啊|呀|了|哦|嘛|呢)+$")
# Said only to be polite beside taking it back or putting it off ("算了，谢谢。", "先等等，好吗？")
POLITE_TAG = re.compile(r"^(谢谢(你|您)?|谢了|多谢|thanks|thank you|thanks a lot|please|actually|oh|well|hmm|拜托(了|你了)?|求你了|"
                        r"求求你了?|好吗|好不好|"
                        r"可以吗|行吗|行不行|"
                        r"ok|okay|alright|all right|好|好的|行)$", re.I)
# Taking back the call, said on its own after a yes ("叫吧。算了。", "Yes. Actually, no."): a no (review P3DM)
TAKEN_BACK = re.compile(r"^(那)?(算了|算了吧|还是算了|那就算了|先不用了|不叫了|别叫了)$|^(actually|no|wait|oh)?\s*(no|nope)\s*"
                        r"(actually)?$|^(never ?mind|forget it|forget about it|cancel that|cancel it|scratch that|"
                        r"don'?t bother|no need|please don'?t|don'?t|please no|cancel|"
                        r"(i )?(don'?t|do not) need (anyone|anybody|someone|somebody|help|anything|them|it|that))$", re.I)
# Putting it off ("Yes. Wait."): neither yes nor no yet, and the question still waits (review P3DM)
PUT_OFF = re.compile(r"^((wait|hold on|hang on)( (a|one) (sec|second|minute|moment))?|(one|just a) (sec|second|minute|moment)|"
                     r"not yet|not (right )?now|not at the moment|let me think( about it)?|(先)?(等一下|等等|等一等|等一会儿?|"
                     r"等会儿?|等我一下)|稍等(一下)?|(让我|我)?(再)?想想|(再)?考虑一下|不是现在|现在先不(用|要|叫)?|先不(要|叫))$",
                     re.I)
# What an answer begins with that says nothing of its own ("Okay, please call the staff.", "嗯，叫吧")
LEAD = re.compile(r"^\s*((ok|okay|well|so|then|um+|uh+|hmm+)\b[\s,，、.。!！]*|(好|好的|好吧|行|那|那么|呃|嗯)[\s,，、.。!！]+)+",
                  re.I)
# What the reviews P3DN-P3DV found a new reading of, round after round: an emergency number or service, a cry for help,
# a drill. An answer to "shall I call the staff?" with one of these in it is read as the installed Hub (8b9055b) reads it
# (_as_before), so no reading of it is worse than that one; every other answer keeps the readings agreed in P3DJ-P3DM
# (yes and no in order, taken back, put off, asked back, asking for someone). The user, 11/29: "新版不比旧版差就先装上".
AS_BEFORE = re.compile(r"\b(911|999|112|nine one one|9-1-1|9 1 1)\b|120|110|119|ambulance|\bemergency\b|救护车|急救|\bhelp\b|帮帮|"
                       r"帮忙|帮我|"
                       r"救命|救我|救救|我需要帮助|快来人|来人|\b(drill|drills|exercise|training)\b|演练|演习|训练", re.I)
# Words told of, not said now: from a video, a script or a lesson, or of another day ("In the video, the actor says, I
# can't breathe.", "培训的时候，老师让我们说，我摔倒了。", "During yesterday's drill, I fell."): read as before too (P3DX)
TOLD_OF = re.compile(r"\b(video|videos|movie|film|tv|television|actor|actress|script|yesterday|last (night|week|time|month|year))\b|"
                     r"视频|电视|电影|演员|台词|剧本|培训|课上|昨天|前天|上次|上回", re.I)
# Some time before ("an hour ago", "earlier", "我一小时前", "早上"): read as before when said beside a fine or a no, and
# no fall or feeling is said without it ("I fell an hour ago. I'm fine now.", but not "昨晚没事，我刚摔倒了。": P3DZ)
TIME_BEFORE = re.compile(r"\b(ago|earlier|this morning|last night|used to|before lunch|before dinner)\b|昨晚|今早|早上|上午|"
                         r"之前|以前|[0-9一二两三四五六七八九十几半]+\s*个?(秒钟?|分钟|小时|钟头|天|周|星期|月|年)(以|之)?前", re.I)
# Fine now, said of how they are ("I'm fine now", "我现在没事"): beside a fall, and no danger said now, the fall is one gone
# by ("I fell last Friday. I'm fine now.", "I fell before breakfast. I'm fine now": review P3EA). A no to calling is not:
# "我摔倒了，不用叫人" is still a fall
FINE_NOW = re.compile(r"\bi'?m (really |totally |actually |quite )?(fine|okay|ok|alright|all right|good|better|up)\b(?!\s+(to|with)\b)|"
                      r"\bi am (really |totally |actually |quite )?(fine|okay|ok|alright|all right|good|better|up)\b(?!\s+(to|with)\b)|"
                      r"\bi feel (fine|ok|okay|better|good|alright|all right)\b|\bi got (back )?up\b|\bi'?m back up\b|"
                      r"(?<!不是)(?<!并非)没事|没关系|不要紧|没问题|没大碍|不碍事|(?<!不)还好|挺好|我很好|我挺好|好多了|起来了", re.I)
# A no that begins what is said ("不用？", "No?", "Don't?"): asked, it is a no asked back, not how they are (P3EE)
REFUSAL_START = re.compile(r"^(不用|不要|不需要|不必|没必要|别|甭|no|nope|don'?t|do not|no need)\b|^(不用|不要|不需要|不必|没必要|别|甭)", re.I)
# Nothing but how they are, asked of themselves ("I'm okay?", "Am I okay?", "我没事吧？", "我还好吗？"): with anything else
# in it (a call, a wait, a fall) it is not left out (review P3EF)
SELF_ONLY = re.compile(r"(so |then |and )?(do you think |would you say |do you reckon )?(i'?m|i am|am i) "
                       r"(really |still |actually )?(okay|ok|fine|alright|all right|good)( now)?( right)?|"
                       r"(那|那么)?我?(现在)?(还|真的|应该)?(好|没事|没事儿|没问题|还好|挺好)(的)?(吧|吗|么|呢|吧吗)?|"
                       r"(你觉得|你看|你说|你认为)我?(现在)?(还|真的|应该)?(好|没事|没事儿|没问题|还好|挺好)(的)?(吧|吗|么|呢|吧吗)|"
                       r"(你觉得|你看|你说|你认为)?我?(现在)?是不是(还|真的)?(好|没事|没事儿|没问题|还好|挺好)(的)?(吧|吗|么|呢)?",
                       re.I)
# ("Do you think I'm okay?", "你觉得我还好吗？" asked; "You think I'm fine?", "你觉得我没事？" said back, not asked: review P3EG)
# After a yes, a question of waiting or of whether to call at all ("Am I okay if we wait?", "我没事的话真要叫人吗？") is
# not sure yet: asked again, as the installed Hub did (review P3EG)
# Only a question of whether to wait now or whether to call at all: "能叫在门口等的护士吗？", "工作人员过来之前需要我在原地
#等吗？" ask for the call (review P3EL)
# A wait of the call itself, not of where they are ("Shall I wait here while you call?") nor for whom ("wait for the
# nurse"); a doubt of the call itself, not a call of someone else asked about ("叫吧。我还需要叫我女儿吗？": review P3EM)
HESITANT = re.compile(r"\bif (we|i) wait\b|"
                      r"\b(can|could|should|shall|would) (we|i|you) (just |please )?wait\b"
                      r"(?! (here|there|in |at |outside|inside|while|for (you|them|the (nurse|staff|doctor)|a (nurse|doctor)|help|someone)\b))|"
                      r"\bwait (a bit|a moment|a minute|a second|first|for now|and see)\b|\bbefore (calling|you call)\b|"
                      r"\b(do|should|must) (you|we) (really |actually )?(need to |have to )?call\b(?! (my|your|her|his|our) )|"
                      r"\b(really|actually) (need|have) to call\b(?! (my|your|her|his|our) )|"
                      r"(真(的)?要|一定要|非要|有必要|还(需)?要|是不是(还)?(要|需要|得))叫(人|工作人员|护士|他们)?(吗|吧|呢|啊|？|\?|$)|"
                      r"(能|可以|要不要)先等|(能|可以)(不能)?等(一下|一会)|"
                      r"\bdo (we|i|you) (also |really |actually |even )?need (the |a |any |to call (the |a |any )?)?(staff|nurse|anyone|someone|help|them)\b", re.I)
# After a yes, putting the call off, said or asked ("Yes please. Hold off a minute.", "It's too soon.", "Let's wait a
# minute.", "叫吧。晚点再叫。"): not now (review P3EO). Not a time asked of something else ("Is it too early for my
# daughter to visit?")
WAIT_SAID = re.compile(r"\bhold off\b|\bhold on\b(?! (to|tight|the|my|your)\b)|\btoo (soon|early)\b(?! for (my|your|her|his|our)\b)|"
                       r"\b(could|can|would) you (please )?hold\b(?! (on to|tight|my|the)\b)|\bhold while\b|"
                       r"\blet'?s (just )?wait\b|\bwait (a|for a) (minute|moment|second|sec|bit|little)\b|\bnot (just )?yet\b|"
                       r"\b(i'?d|i would) (rather|prefer to|sooner) wait\b|\bgive me (a|one) (minute|moment|second|sec)\b|"
                       r"\b(call|calling) (just )?yet\b|\bbefore (calling|you call)\b|太早|先别叫|"
                       r"(晚(一)?点|过一会儿?|待会儿?|等会儿?|一会儿?|等一下|等一会儿?)(儿)?再叫|先等(一下|一会|等)", re.I)
# ...unless said not to be made ("Don't hold off.", "No need to wait a minute.") or of someone else's call ("现在给我女儿打
# 电话还太早"): the yes stands (review P3EP)
WAIT_NOT = re.compile(r"(\b(don['’]?t|do not|no need to|never|not|needn['’]?t|shouldn['’]?t|can['’]?t|cannot|mustn['’]?t|"
                      r"won['’]?t)|不用|别|不要|无需)\s*(\w+\s+){0,2}$", re.I)   # "We don't have to hold off." (review P3EQ)
# a call of someone else, said as too soon or for later ("现在给我女儿打电话还太早"): that call is put off, not this one. A wait
# that only mentions someone ("先等等，我女儿还在路上") is still one (review P3EQ)
FAMILY = (r"(妈妈?|妈咪|爸爸?|母亲|父亲|女儿|儿子|家人|老伴|孙子|孙女|妻子|丈夫|老婆|老公|"
          r"\b(mom|mum|mother|mommy|dad|father|daddy|daughter|son|family|wife|husband|grandson|granddaughter)\b)")
WAIT_OTHER = re.compile(r"(给|打给|叫|喊|联系|通知)(我)?(的)?" + FAMILY + r"|"
                        r"\b(call|calling|phone|ring|tell|text|contact) (my|her|his|our) " + FAMILY, re.I)
# After a yes, a call of family said not to be made ("叫护士吧。先别给我妈打电话。", "Call the nurse. Don't call my mom yet.")
# takes back no call of staff: the nurse is still told (review P3ER). "先别叫护士" is not this
FAMILY_NOT = re.compile(r"(先别|别|不要|不用|还不要|暂时别|先不要)(先)?(给|叫|打给|联系|通知|告诉|打电话给|喊)?(我)?(的)?" + FAMILY + r"|"
                        r"\b(don['’]?t|do not|no need to) (call|phone|ring|tell|text|contact|bother|wake) (my|her|his|our) "
                        + FAMILY, re.I)
# anyone at all, or the call itself taken back: "别叫我妈，也别叫任何人", "Don't call my mom or anyone else yet", "算了"
# ...as the one not to be called: "她旁边有其他人", "she's with someone" say who is there, not who is not called (P3ET)
ANYONE = re.compile(r"(叫|找|联系|通知|打给|喊)(任何人|谁|别人|其他人|旁人|人)|谁都别|谁也别|所有人都别|算了|"
                    r"\b(call|get|contact|bother|tell|phone|ring) (anyone|anybody|everyone|everybody|someone|somebody|others)\b|"
                    r"\bor (anyone|anybody|someone|somebody)( else)?\b|\bnever ?mind\b|\bforget it\b|"
                    # nobody as the one called, not as who is there ("nobody is with her": review P3EU)
                    r"\b(call|get|contact|bother|tell|phone|ring|want|need) (nobody|no one)\b|"
                    r"\b(nobody|no one)( else)? (should|needs to|has to|must|is to|is going to|will|can) "
                    r"(come|know|be (called|told|bothered|contacted))\b", re.I)
# ...or said alone in its own piece: "Don't call my mom, nobody." (review P3EU)
NOBODY_ALONE = re.compile(r"(nobody|no one)( else)?( at all)?( please| thanks| thank you)?", re.I)
# The call itself cancelled, after a yes ("Yes please. Please cancel the call.", "let's cancel", "Don't forget to cancel that
# call.", "取消吧"): a no that ends the question, not a wait to be answered by the next "Okay." (review P3EU). Only a
# cancel asked for, of this call or said bare: not one told of ("My appointment was cancelled.", "我今天的检查取消了"),
# nor of something else ("cancel my appointment", "cancel the alarm": review P3EV)
# "Cancel that appointment" is not of the call: it, that or this only said bare (review P3EW)
CANCEL = re.compile(r"\bcancel(ling)?\s+(calling|(the|that|this|my|your)\s+(call|request|alert|help|nurse|staff|message|"
                    r"notification)s?)\b|"
                    r"\b(stop|abort|end)\s+(calling|(the|that|this|my|your)\s+(call|request|alert|message|notification)s?)\b|"
                    r"\bcancel(ling)?(\s+(it|that|this|everything))?(?=(\s+(please|now|then|thanks|thank you|for now|instead|"
                    r"too|anyway|actually|it all|after all|already|for me|altogether|right now|right away|immediately|at once))*"
                    r"\s*[,.;!?]*\s*$)|"
                    r"\bcall it off\b|\bignore (that|this|the|my) (request|call)\b|\bignore (that|it)(?=\s*[,.;!?]*\s*$)", re.I)
# The words of a cancel alone, taken out before distress is judged (review P3EZ)
CANCEL_WORDS = re.compile(r"\b(cancel(ling)?|stop|abort|end)\s+(calling|(the|that|this|my|your)\s+(call|request|alert|help|nurse|"
                          r"staff|message|notification)s?)\b|\bcancel(ling)?(\s+(it|that|this|everything))?\b|\bcall it off\b|"
                          r"\bignore (that|this|the|my) (request|call)\b|(取消|撤回|撤销)(掉|一下)?(呼叫|通知|求助|叫人|请求|这个|那个|它)?",
                          re.I)
# ...in Chinese, the piece of it said whole, a reason may follow: "取消吧", "那就取消", "还是别取消了", "取消求助因为我女儿
# 到了"; not "我今天的检查取消了" (review P3EV)
CANCEL_ZH = re.compile(r"(那|那就|还是|就|请|帮我|你|先|麻烦你?|我|算了|其实|现在|马上|立刻|直接)*(?P<neg>别|不要|不用|不必|不想|甭|没有?)?(给我)?"
                       r"(取消|撤回|撤销)(掉|一下)?(呼叫|通知|求助|叫人|请求|这个|那个|它|刚才的?(呼叫|请求|通知)?)?(吧|了|啊|呀|哦)*"
                       r"((因为|由于|既然|反正).*)?")
# After a cancel, the call wanted after all: "Cancel that, actually go ahead with the call.", "取消，还是叫吧" (review P3EV)
# ..."go ahead and turn on the lights" is no call (review P3EW); only the call itself or staff asked for again: "go ahead"
# said last, "go ahead and call the nurse"; not "go ahead and get me some water", "go ahead, turn on the lights" (P3EX)
GO_AHEAD_LAST = re.compile(r"\bgo ahead( with (it|the call|calling|the request))?(\s+(please|then|anyway|actually|now))*\s*$", re.I)
CALL_AFTER_ALL = re.compile(
                            r"\bgo ahead and (call|get|notify|tell|ring|phone) (the |a )?(nurse|nurses|staff|doctor|someone|"
                            r"somebody|help|them)\b(?!\s+(about|regarding|for)\b|\s+to\s+(?!(come|check|help|see|look|be with|stay)\b))|"
                            r"\bmake the call\b|\bkeep (it|the call|the request)\b|\bgo ahead with (it|the call|calling|the request)\b|"
                            r"\bcall (them|someone|somebody|anyway)\b(?!\s+(about|regarding|for)\b|\s+to\s+(?!(come|check|help|see|look|"
                            r"be with|stay)\b))|"
                            r"^\s*((yes|yeah|okay|ok)\s+)*(please\s+)?(call|make the call)(\s+(them|now|anyway|please|after all))*\s*$|"
                            r"还是叫(吧|人|护士|工作人员)?|照样叫|继续叫|(可以|现在|快)叫人|^\s*(那)?叫吧", re.I)
# ...said not to be done: "I don't want you to cancel the request.", "Please don't cancel.", "别取消": the yes stands.
# "Don't forget to cancel" is one; "I wasn't asking you to cancel the call." is one not to be done (review P3EV)
CANCEL_NOT = re.compile(r"(\b(don't|do not|didn't|did not|never|not|no need to|needn't|shouldn't|won't|wouldn't|mustn't|"
                        r"can't|cannot|wasn't|weren't|isn't|aren't)\s+((want|wanted|wanting|need|needed|mean|meant|meaning|ask|"
                        r"asked|asking|tell|told|telling|say|said|saying|wish|have|like)\s+(you\s+|u\s+|me\s+)?(to\s+)?)?|"
                        r"(别|不要|不用|不必|无需|没有?|不想|不准|不许|甭)(让你|你|我)?)\s*$", re.I)
# A cancel for later is none now: "Cancel the call once the nurse arrives.", "If she gets here first, cancel the call."
# (review P3EW)
# ...in any words: "Cancel the call later.", "...in five minutes", "...only if my daughter gets here", "In a few minutes,
# cancel the call." (review P3EX)
# ...in more words: "in four minutes", "this time tomorrow", "At five o'clock, cancel the call." (review P3EY)
_NUMBER = (r"(a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|forty-five|"
           r"sixty|half|a few|a couple( of)?|several|\d+)")
_LATER = (r"later|in " + _NUMBER + r"\b|only if|if|unless|once|just in case|"
          r"when|after(?! all)|until|till|as soon as|the moment|whenever|in case|before|tomorrow|tonight|"
          r"this (evening|afternoon|morning)|"
          r"this time|next (week|month|time)|(around|by) (\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
          r"noon|midnight|tonight|then)|at (\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|noon|night|"
          r"midnight)|soon|eventually|in a (bit|while|moment|minute|second|sec)")
CANCEL_LATER = re.compile(r"^\s*((" + _LATER + r")\b|(\d+|[一二三四五六七八九十两几半]+)(个)?(分钟|小时|钟头)|等|过|晚点|待会|一会|明天|"
                          r"以后)", re.I)
CANCEL_IF = re.compile(r"^\s*((" + _LATER + r")\b|(如果|要是|假如|万一|一旦|等|过|晚点|待会|一会|明天|以后)|"
                       r"(\d+|[一二三四五六七八九十两几半]+)(个)?(分钟|小时|钟头))", re.I)
CANCEL_ZH_LATER = re.compile(r"(等|过|晚点|待会|一会|以后|之后|(?<!然)后|到了|来了)[^，。,.!?！？]{0,12}?(再)?(取消|撤回|撤销)")
# A call after a cancel that is for another day is no call now: "go ahead and call my doctor for tomorrow" (review P3EX)
# ...nor one for minutes from now: "go ahead and call the nurse in five minutes", "五分钟之后再叫护士" (review P3EY)
CALL_LATER = re.compile(r"\b(tomorrow|tonight|next (week|month|time)|later|in the morning|this (evening|afternoon)|"
                        r"for (tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b|明天|下周|晚点|以后|改天|"
                        r"\bin " + _NUMBER + r" (minutes?|mins?|hours?|seconds?|secs?|moments?)\b|"
                        r"\bin a (bit|while|moment|minute|second|sec)\b|\bin (half an|a half|an) hour\b|"
                        r"\bat (\d+|one|two|three|four|five|six|seven|eight|nine|"
                        r"ten|eleven|twelve)( o'?clock| ?[ap]\.?m\.?)?\b|\bthis time\b|"
                        r"(\d+|[一二三四五六七八九十两几半]+)(个)?(分钟|小时|钟头)(之?后|以后)?|等(一)?会儿?|待会儿?|过一会儿?", re.I)
# What is said after a cancel, clause by clause; "go ahead and" stays whole (review P3EZ)
# Staff asked to come now in everyday words: "Please have the nurse come now.", "I really need someone to come check on
# me.", "I need to see a nurse now." (review P3FA)
STAFF_NOW = re.compile(r"\b(have|get|send|bring|need|want)\b[^,.;!?]{0,14}\b(nurse|nurses|staff|doctor|someone|somebody|help)\b"
                       r"[^,.;!?]{0,14}\b(come|here|over|now|check|see)\b|\b(need|want) to see (a|the) (nurse|doctor)\b|"
                       r"(让|请|叫)(护士|工作人员|医生|人)(现在|马上|快)?(过来|来)|"
                       # ...asked of the Hub, not "I'll send a nurse myself", "The clinic can send a nurse" (review P3FC)
                       r"^\s*((please|just|now|so|and|then|ok|okay|actually|can you|could you|would you|will you|"
                       r"go ahead and)\s+)*(send|bring|page)\s+(a|the|some|one)?\s*(nurse|nurses|staff|doctor|someone|somebody|"
                       r"help)\b(?!\s+(to|for|about|regarding)\b)(?!.*\bmyself\b)|"
                       r"\bask (someone|somebody|a nurse|the nurse|a doctor|the doctor|staff|the staff) to (check|come|help|see|"
                       r"look)\b", re.I)
# A call for an errand or an appointment is none: "Call the nurse about my appointment.", "Call the nurse to bring me some
# water." (review P3FA)
CALL_PURPOSE = re.compile(r"\bfor (a|an|some|my|the) (\w+ ){0,3}(water|drink|tea|coffee|juice|snack|blanket|pillow|towel|food)\b|"
                          r"\b(about|regarding|concerning|for) (\S+ ){0,4}(appointment|visit|bill|schedule|"
                          r"prescription|refill|meal|lunch|dinner|breakfast|meeting|class|ride|order|delivery|insurance|paperwork)\b|"
                          r"\bto (bring|fetch|carry|fix|clean|open|close|turn|switch|cook|pick up|drop off)\b", re.I)
# What is said after a cancel, clause by clause; "go ahead and" stays whole (review P3EZ); a condition or time before a call
# holds it: "If I ask again, then call the nurse.", "Tomorrow, call the nurse.", "等我儿子到了再叫护士" (review P3FA)
CALL_FIRST_IF = re.compile(r"^\s*((if|unless|once|only if|in case|whenever|when|as soon as|until|till|after(?! all)|wait until|"
                           r"wait till|tomorrow|tonight|later|in " + _NUMBER + r"\b|at (\d+|one|two|three|four|five|six|seven|"
                           r"eight|nine|ten|eleven|twelve|noon|midnight))\b|(如果|要是|假如|万一|等|明天|晚点|晚一点|晚些|待会|过))",
                           re.I)
CLAUSES_AFTER = re.compile(r"[,.;!?，。；！？]|(?<!ahead )\band\b|\bbut\b|\bthen\b|然后|但是|并且", re.I)
ERRAND_NEXT = re.compile(r"^\s*(turn|switch|open|close|shut|draw|pull|dim|brighten|adjust)\b.{0,20}\b(lights?|lamps?|curtains?|"
                         r"blinds?|windows?|tv|television|music|fan|heater|ac|air conditioning)\b", re.I)
# Which one of the staff: "the night nurse", "the day nurse" (review P3FC)
STAFF_MARK = re.compile(r"\b(?!(?:the|a|an|my|your|her|his|our|their|this|that|call|tell|ask|get|send|and|to|now|please)\b)"
                        r"(\w+) (?=(nurse|doctor|aide|caregiver)\b)", re.I)
# A time said alone beside a call: "Tomorrow", "in half an hour", "at six", "晚一点" (review P3FB)
TIME_ONLY = re.compile(r"(then |and )?(tomorrow|tonight|later|later on|later tonight|this (morning|afternoon|evening)|"
                       r"in " + _NUMBER + r"( (minutes?|mins?|hours?|seconds?|days?))?|in (half an|a half|an) hour|"
                       r"at (\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|noon|midnight)( o'?clock| ?[ap] ?m)?|"
                       r"明天(早上|上午|中午|下午|晚上)?|今晚|今天(下午|晚上)|晚点|晚一点|晚些|待会儿?|一会儿?|过一会儿?|(\d+|[一二三四五六七八九十两几半]+)(个)?(分钟|小时)(之?后|以后)?)( please| then)?",
                       re.I)
# ...nor a call on a condition: "Call the nurse if I ask for one." (review P3EZ)
CALL_IF = re.compile(r"\b(if|unless|once|only if|in case|whenever|when|as soon as|until|till|after(?! all))\b|"
                     r"(如果|要是|假如|万一)|等.{1,10}(到了|来了|回来|过来)(以后|之后)?(再|就)", re.I)
# ...nor telling staff not to come: "go ahead and tell the nurse not to come" (review P3EY)
NOT_COMING = re.compile(r"\b(not|n't|never|no need) (to )?(come|bother|worry)\b|\bto stay away\b|别来|不用来|不要来|别过来|"
                        r"不用过来|不要过来|"
                        # ...told to them that all is well, not said alone: "I am fine and please call the nurse now" (P3FB)
                        r"\b(tell|let)\b.{0,30}\b(everything('s| is) (ok|okay|fine|alright|all right)|(i'?m|i am) (ok|okay|fine|"
                        r"alright|all right)|(she|he|they) can stay|stay where (she|he|they) (is|are)|all good)\b|告诉.{0,8}没事",
                        re.I)
NOT_COMING_CORE = re.compile(r"\b(not|n't|never|no need) (to )?(come|bother|worry)\b|\bto stay away\b|别来|不用来|不要来|别过来|"
                             r"不用过来|不要过来", re.I)
# Someone called for an errand the room does itself is no call for help: "Call someone to turn the lights on.", "go ahead
# and get someone to open the curtains" (review P3EY)
ERRAND_CALL = re.compile(r"\b(someone|somebody|nurse|nurses|staff|them|her|him)\s+(to\s+come\s+and|to|and)\s+(turn|switch|open|close|shut|draw|"
                         r"pull|dim|brighten|adjust)\b.{0,20}\b(lights?|lamps?|curtains?|blinds?|windows?|tv|television|music|"
                         r"fan|heater|ac|air conditioning)\b|(叫|找|让)(人|护士|工作人员).{0,4}(开|关|拉)(一下)?(灯|窗帘|电视|空调|风扇)",
                         re.I)
# Who a call is of, by kind: "叫护士吧。我还没准备好叫医生。" is not ready for the doctor, not the nurse asked for (review P3EU)
STAFF_KINDS = (("nurse", re.compile(r"护士|护工|\b(nurse|nurses|aide|caregiver)\b", re.I)),
               ("doctor", re.compile(r"医生|大夫|\b(doctor|doctors)\b", re.I)),
               ("staff", re.compile(r"工作人员|\bstaff\b", re.I)))
# a call for now, of anyone or someone: "可以叫人了", "go ahead and call someone" (review P3ES)
ANY_CALL = re.compile(r"(可以|现在|快|马上|赶紧)?叫人|可以叫了|\b(call|get) (someone|somebody|anyone|help|them)\b|\bgo ahead\b",
                      re.I)
STAFF_WORD = re.compile(r"护士|工作人员|医生|大夫|护工|\b(staff|nurse|nurses|doctor|aide|caregiver)\b", re.I)
# Not ready, or family first and staff after ("I'm not ready, please wait.", "Hang on, I'm not ready yet.", "先给我女儿打电话，
# 再叫护士。"): a wait (review P3ER)
# not ready, said bare: "not ready for bed", "还没准备好下床" is not of the call (review P3ES)
# bare, with a word of speech after it, or for the call itself: "Not ready yet.", "我还没准备好呢。", "还没准备好叫护士"
# (review P3ET); not for something else ("还没准备好下床")
WAIT_READY = re.compile(r"((\b(i'?m|i am|we'?re|we are)( still)?|\bstill|^|[,.;!?]) ?)not (quite |yet |really )?ready"
                        r"( yet| right now| now)?(?=\s*([,.;!?]|$|(thanks|thank you|please|sorry|though|actually)\b))|"
                        # ...not to call them oneself ("I'm not ready to call the nurse myself": review P3EU)
                        r"\bnot (quite |yet |really )?ready to (call|get|have you call|talk to|speak to|speak with|see|face) "
                        r"(the (nurse|staff|doctor)|anyone|someone|them|help)\b(?! (myself|by myself|on my own|alone)\b)|"
                        r"\bnot (quite |yet |really )?ready to (call|have you call)( yet| now| right now)?(?=\s*([,.;!?]|$))|"
                        r"\bnot (quite |yet |really )?ready for (the (nurse|staff|doctor)|anyone|them) to come\b|"
                        r"\bnot (quite |yet |really )?ready for (you|u) to (call|get|ring|phone|make)\b|"
                        r"\bnot (quite |yet |really )?ready for (the|that|a) call\b|"
                        r"还没准备好(呢|啊|呀|哦|吧|(叫|请|让|找)(人|护士|工作人员|医生|他们)(过来|来)?)?(?=\s*([，。,.;；!！?？]|$))|"
                        r"(还是)?等一下吧|等一等|先(不要|别)(打|叫|通知|联系|喊|打电话)(了)?(?=\s*([，。,.;；!！?？]|$))|"
                        r"\bplease wait\b|"
                        r"\bhang on\b(?! (to|tight)\b)|先(给|打给|叫|联系)(我)?(的)?" + FAMILY + r".{0,10}再(叫|打|联系|喊)", re.I)
# Waiting for someone to come before the call is a wait ("叫吧。等我女儿回来再叫。"): not now (review P3EP)
WAIT_FOR = re.compile(r"等.{1,8}(回来|来了|到了|过来)(以后|之后)?再(叫|说)|\bwait (until|till|for) (my|her|his|our) \w+ "
                      r"(to (come|get|arrive)|comes|gets|arrives)\b", re.I)
# How they are, asked of themselves ("Am I okay?", "我还好吗？")
SELF_ASKED = re.compile(r"\bam i (really |still )?(okay|ok|fine|alright|all right|good)\b|我(还|真的)?好(吗|吧|么)|"
                        r"没事(吧|吗|么)|没问题(吧|吗|么)", re.I)
# A piece of what was said with the mark that ends it ("我没事？", "I fell.")
PIECE_MARKED = re.compile(r"[^,，、.。!！?？;；]+[,，、.。!！?？;；]*")
# Danger said now ("I'm still on the floor", "I can't get up", "我还在地上", "起不来")
STILL_DOWN = re.compile(r"\bstill (on the (floor|ground)|down|lying)|\b(can'?t|cannot|unable to) (get up|stand|move|walk)\b|"
                        r"还在地上|还躺在地|还倒在|起不来|站不起来|爬不起来|动不了|走不了|走不动", re.I)
CONFIRM_MS = 15_000       # how long a "shall I call the staff?" waits for its answer
AWAKE_MS = 8_000
ALARM_REPEATS = 5         # about 25 s of siren, then quiet; staff have been told either way
SIREN_MS = 30_000         # how long that siren sounds: 6 rounds of 3.2 s and 5 gaps of 1.8 s (speaker.c), and a tick
TOLD_MOST_MS = 12_000     # "staff are told" not over this long after it was begun: the siren sounds anyway
ASK_MOST_MS = 25_000      # a question not over this long after it was begun was never heard: it is asked again
CALLS_AFTER_FINE_MS = 20_000   # after "I'm fine", a call or "I feel unwell" needs no name this long
REFUSED_MS = 120_000           # after "no" to "shall I call the staff?", what may be a call is not asked about again this long
REMIND_MS = 30_000        # "staff are told" said again, on its name or a call during a quiet alarm, at most this often
THINK_FILLER_S = 1.5      # the model has not answered this long: "let me think", so the room knows it was heard
FILLER_WAIT_S = 4.0       # an answer waits at most this long for "let me think" to finish
# After "bye" in the same breath, these are acted on and the goodbye is dropped; small talk is not answered
AFTER_GOODBYE = (U.HELP, U.LIGHT, U.VOLUME, U.TIME, U.DATE, U.ABILITIES, "room")
VOICES_KEPT = 4           # the voiceprints of the person talking with it, averaged: more than one tells better


class Assistant:
    def __init__(self, settings, act):
        self.settings = settings     # all settings; the assistant's are under "voice"
        self.act = act
        self.concerns = {}           # (rule, track, zone) -> "check" or "alert"
        self.awake_until = None
        self.asks = 0                # questions said about the present concern
        self.asked_ms = None         # when the last one finished, or None while it is being said or none is pending
        self.answered = False        # an answer came; nothing more is asked about this concern
        self.alarm = False
        self.siren_on = False        # the siren has started for this alarm (it may since have been quieted)
        self.siren_ms = None         # when it started, while it may still be sounding
        self.told_ms = None          # when "staff are told" was begun, until the siren starts
        self.announced = set()       # the alerts "staff are told" was begun for
        self.asked_about = set()     # the checks a question has been said about (not just begun: seventh review)
        self.question_ms = None      # when the question being said was begun, until it is over
        self.question_about = set()  # the checks it is about
        self.calls_until = None      # until when a call needs no name, after "I'm fine"
        self.reminded_ms = None      # when "staff are told" was last said again (see _remind)
        self.remind_pending = False  # a call came while the siren sounded: "staff are told" once it is over
        self.reminding_ms = None     # when that reminder began, until it has been said
        self.raises = 0              # how often the alarm was raised, so a call knows whether it raised it
        self.check_seen_ms = None    # when a check no question has been said about was first seen, while it waits
        self.confirm_saying_ms = None   # when "shall I call the staff?" began to be said, until it has been
        self.held = None             # a reply waiting for someone to stop speaking: (key, lang, keywords, since)
        self.working = []            # when each sentence still being worked on (heard) came
        self.thinking = None   # an Event set once "let me think" has been said, while it is being said
        self.interrupts = 0          # counts what took the speaker from a conversation (see _interrupt)
        self.goodbyes = 0            # counts sentences that ended the others' answers: sent away, or a call for help
        self.voices = []             # voiceprints of whoever started this conversation, newest last
        self.voice_match = None      # how alike the last voice was to theirs, for the Voice page
        self.lang = None             # the language the resident last spoke, for questions nobody has answered yet
        self.last = None             # what was last heard, for the page
        self._clock = 0              # the latest time given, for callbacks that come with none
        self.keyword_ms = None       # when the keyword spotter last heard a wake word that no sentence has used yet
        self.confirming_ms = None    # when it asked whether to call the staff, the model having heard a call for help
        self.unprompted_ms = None    # when it last asked that about a call said to nobody in particular
        self.refused_ms = None       # when the answer to it was no
        self.confirm_pending = None  # that question is to be said; the wait for its answer starts once it has been
        self.confirm_in_question = False   # the model heard a call while it asked after someone: the next question is
                                           # "shall I call the staff?", and it is asked even if the concern ends first
        self.looked = 0              # counts each time someone answered for the room: They are OK, "fine", switched off
        self.stretch_ms = None       # when the stretch of speech being heard (or last heard) began
        self.quiet_ms = 0            # when that speech stopped; None while someone is speaking
        self.stopped_ms = None       # when someone last stopped speaking, if anyone has

    @property
    def voice(self):
        return self.settings["voice"]

    def _lang(self, heard=None):
        """With language "auto", the language just heard, else the one last heard, else Chinese; else the one chosen."""
        if heard in HEARD:
            self.lang = heard
        chosen = self.voice["language"]
        return (self.lang or "zh") if chosen == "auto" else chosen

    @property
    def asking(self):
        return (self.voice["ask_on_check"] and any(stage == "check" for stage in self.concerns.values())
                and not self.answered)

    @property
    def asking_softly(self):
        """Asking only about someone up at night and not back: softly, they are awake and the rest of the house may not
        be (the user, 11/24, B-039, "可以通过语音助手轻声问询"). A question about anyone down is never quiet."""
        checks = [key for key, stage in self.concerns.items() if stage == "check"]
        return self.asking and bool(checks) and all(key[0] == "night" for key in checks)

    def state(self, now):
        if any(stage == "alert" for stage in self.concerns.values()):
            return "alarm"
        if self.asking:
            return "asking"
        if self.awake_until is not None and now < self.awake_until:
            return "awake"
        return "idle"

    # What the Hub says about the room

    def care(self, kind, detail, now):
        if not self.voice["enabled"]:
            return
        now = self._clock = max(self._clock, now)   # a replay's notes carry the recorded time (eighth review)
        key = concern_key(detail)
        if kind == "care.check":
            self.concerns[key] = "check"
        elif kind == "care.alert":
            self.concerns[key] = "alert"
            # staff are told, with the alarm sound on or off: no "shall I call the staff?" after it, nor its yes (review
            # of P3CQ: with the sound off, _raise_alarm never ran and a later "好" called again). A call the model is
            # still thinking about is kept: this alarm may be a rehearsal's, or another concern's (review of P3CR)
            self._drop_confirm(looked=False)
        elif kind == "care.adopted":   # the same person under a new track: the concern goes with them
            old = concern_key({**detail, "track": detail.get("was")})
            if old in self.concerns:
                self.concerns[key] = self.concerns.pop(old)
                for asked in (self.asked_about, self.question_about, self.announced):
                    if old in asked:
                        asked.add(key)
        elif kind in ("care.cleared", "care.unknown"):
            if kind == "care.cleared" and detail.get("reason") in ("acknowledged", "said_fine", "off"):
                self._drop_confirm()   # an answer for the room, not getting up: nothing is asked after it (_settle)
            self.concerns.pop(key, None)
        else:
            return
        self._settle(now)

    def _siren(self):
        """After "staff are told", or whatever was said over it: the siren, once, while the alarm lasts. If the node is
        away it is tried again (see tick): after a restart "told" and the siren never came (seventh review)."""
        if self.alarm and not self.siren_on:
            if self.act.sound("alarm", ALARM_REPEATS) is False:
                return
            self.siren_on = True
            self.siren_ms, self.told_ms = self._clock, None

    def _loud(self, now):
        """"Staff are told" or the siren is sounding: nothing is asked or said over them."""
        return self.alarm and (self.told_ms is not None or (self.siren_ms is not None and now - self.siren_ms < SIREN_MS))

    def _raise_alarm(self, now):
        """"Staff are told", then the siren."""
        self.alarm, self.siren_on = True, False
        self._drop_confirm(looked=False)   # staff are told: no "shall I call the staff?" after it, nor its yes (P3CP)
        self.keyword_ms = None   # a name heard just before says nothing over "staff are told"
        self.question_ms = None   # a question this cuts off is asked again once the alarm is quiet (see _maybe_ask)
        # A question said before keeps its wait: it is asked again once the siren is over, never under it (fourteenth
        # review: the wait was dropped, and someone else asked once was never asked again)
        self._interrupt()
        self.told_ms, self.siren_ms = now, None
        self.remind_pending = False
        self.raises += 1
        self.act.say("told", self._lang(), then=self._siren)

    def _quieted(self):
        """The siren stopped ("别响了", "别说了"): quiet, though staff still come. Not before it has sounded: the sentence
        may be older than "staff are told", or the television's, so "told" is heard to its end and the siren sounds
        (eighth to tenth reviews: cut off, "told" was never heard, and once the siren never came)."""
        if not self.siren_on:
            return
        self.act.stop()
        self.siren_ms = None
        self.question_cut()

    def question_cut(self):
        """Whatever was being said was stopped ("别响了" heard by the spotter, the Voice page's Stop): a question among it
        was never heard. Its answers are heard again, and it is asked again once the room is quiet (fifteenth review: the
        question stayed "being said", every answer was let go and nothing asked again before the alarm)."""
        if self.question_ms is None:
            return
        self.question_ms = None
        if self.asking:
            self.asks = max(0, self.asks - 1)
            if self.asks:
                self.asked_ms = self._clock - ANSWER_WAIT_MS   # asked again at the next quiet tick
            # the first question: asked again by _maybe_ask, its checks not yet asked about

    def _interrupt(self):
        """Something that matters more takes the speaker: the Hub asking after someone, staff being told, or its name
        or "别说了" while it talks. A conversation still being answered (the model can take seconds) then says
        nothing more, so its "let me think" or late answer never cuts off the question or the alarm (11/20 review)."""
        self.interrupts += 1
        self.thinking = None
        self.held = None

    def _calm(self):
        if self.alarm or self.asked_ms is not None or self.asks or self.question_ms is not None:
            self.act.stop()
        self.alarm, self.asks, self.asked_ms, self.answered = False, 0, None, False
        self.siren_on = False
        self.siren_ms = self.told_ms = self.question_ms = None
        self.remind_pending = False
        self.check_seen_ms = self.confirm_saying_ms = None
        self.confirm_in_question = False
        self.asked_about, self.question_about, self.announced = set(), set(), set()

    def sync(self, open_now, now):
        """The Hub's open concerns, every second (sixth review). What is held here that the Hub has ended goes, so a key
        that drifted can never leave it in the alarm; an alert that ended with another concern still open stops the
        siren, and a question not yet asked is asked; and after a restart what is still open is taken up again."""
        now = self._clock = max(self._clock, now)
        if open_now == self.concerns:
            return
        self.concerns = dict(open_now)
        self._settle(now)

    def _settle(self, now):
        """After the concerns changed, by a note or by the Hub's own list: the alarm only while an alert is open (raised
        with "staff are told" and the siren when one is), and a check not yet asked about asked once nothing louder is
        going on. An alert ending with a bed check still open left the alarm set and the next alert silent (sixth
        review)."""
        self.asked_about &= set(self.concerns)
        self.question_about &= set(self.concerns)
        if self.asked_ms is not None and not any(stage == "check" and key in self.asked_about for key, stage in self.concerns.items()):
            # the wait was for checks that have since ended or become alerts: the next person's first question is "ask",
            # not "I didn't catch that" once (fifteenth review)
            self.asked_ms, self.asks = None, 0
        alerts = {key for key, stage in self.concerns.items() if stage == "alert"}
        self.announced &= alerts
        if not self.concerns:
            unasked = self.confirm_in_question and self.confirming_ms is None
            self._calm()
            if unasked and self.voice["enabled"]:
                # The model heard a call while it asked, and the concern ended (up, moving) before "shall I call the
                # staff?" was said: getting up takes nothing back, so it is asked now, once, as for a call said to
                # nobody (review of P3CO). Said already, its answer is waited for there (confirming_ms, _heard).
                self.unprompted_ms, self.confirm_pending = now, True
                self._say_pieces([("confirm_help", None)], self._lang())
            return
        if self.alarm and not alerts:
            loud = self._loud(now)
            self.alarm = self.siren_on = False
            self.siren_ms = self.told_ms = None
            if loud:   # what still sounds for it; another person's question being said is not cut off (eighth review)
                self.act.stop()
        elif alerts - self.announced and self.voice["alarm_sound"]:
            # Every new alert is said and sounded, not only the first: with one alert still open long after its siren,
            # a second fall had neither (seventh review). One that comes while another's "told" or siren sounds is said
            # and sounded once that is over: taken into it, the second person heard nothing (fourteenth review).
            if not self._loud(now):
                self.announced |= alerts
                self._raise_alarm(now)
                return
        self._maybe_ask(now)

    def _maybe_ask(self, now):
        """A check no question has been said about is asked, once nothing louder sounds and no other question is being
        said or waits for its answer: a fall during an old alert, after the questions ran out, or whose question was cut
        off, was never asked (seventh review)."""
        waiting = self.asked_ms is not None and self.asks < self.voice["max_asks"]   # the last wait asks nothing more
        if not self.voice["ask_on_check"] or self._loud(now) or self.question_ms is not None or waiting:
            return
        if self._reminding(now):
            return   # "staff are told" said again is heard to its end first (tenth review)
        if not any(stage == "check" and key not in self.asked_about for key, stage in self.concerns.items()):
            self.check_seen_ms = None
            return
        if self.check_seen_ms is None:
            self.check_seen_ms = now
        if (not self._quiet(now) or self._speaking_now(now)) and now - self.check_seen_ms < FIRST_ASK_WAIT_MS:
            return   # someone is speaking, perhaps calling: asked once they stop, a few seconds at most (fourteenth review)
        self.check_seen_ms = None
        self.answered, self.asks = False, 0
        self._ask(now)

    def _ask(self, now):
        """The question, the question again, or, once the model heard a call in an answer, "shall I call the staff?"
        (confirm_in_question, _care_answer)."""
        self.question_about = {key for key, stage in self.concerns.items() if stage == "check"}
        self.question_ms = now
        self._interrupt()
        self.keyword_ms = None   # a name heard just before says nothing over the question
        self.asks += 1
        self.asked_ms = None
        confirm = self.confirm_in_question
        key = "confirm_help" if confirm else "ask" if self.asks == 1 else "ask_again"
        self.act.warm()   # the answer may need the language model, loaded when asking in energy saving (11/25)
        self.act.say(key, self._lang(), chime=self.asks == 1, then=lambda: self._asked(confirm), quiet=self.asking_softly)

    def _asked(self, confirm=False):
        """Called once the question has been said; the wait for an answer starts then, and only now are its checks
        asked about. confirm: it was "shall I call the staff?", whose yes ("好", "嗯", "叫吧") is waited for from now,
        as after one said to nobody (CONFIRM_MS), even if the concern ends meanwhile."""
        self.asked_about |= self.question_about & set(self.concerns)
        self.question_ms = None
        if self.asking:
            self.asked_ms = self._clock
        if confirm and self.confirm_in_question:
            self.confirming_ms = self._clock

    def _answered(self):
        """An answer came, or a call: nothing more is asked about the concerns open now."""
        self.answered = True
        self.asked_ms = self.question_ms = None

    def hearing(self, on, now):
        """The worker heard someone start, or stop, speaking. Speech that starts again straight after speech is the
        same stretch: the worker cuts long speech every MAX_SPEECH_S, and a television that never stops must still
        run out of HEARING_MOST_MS rather than hold the question back for good."""
        if on:
            if self.quiet_ms is not None and (self.stretch_ms is None or now - self.quiet_ms > STRETCH_GAP_MS):
                self.stretch_ms = now
            self.quiet_ms = None
        else:
            if self.quiet_ms is None:
                self.quiet_ms = now
            self.stopped_ms = now
            if self.held is not None:
                self._release_later()

    def _speaking_now(self, now):
        return self.quiet_ms is None and self.stretch_ms is not None and now - self.stretch_ms < HEARING_MOST_MS

    def _busy_awake(self, now):
        """A sentence still being worked on in a conversation: the conversation does not end under it."""
        return self.awake_until is not None and any(now - at < HEARING_MOST_MS for at in self.working)

    def _busy(self, now):
        """Someone is speaking, or a sentence they said is still being worked on (each for at most HEARING_MOST_MS)."""
        return self._speaking_now(now) or any(now - at < HEARING_MOST_MS for at in self.working)

    def _quiet(self, now):
        """Nobody is speaking, and nobody has just stopped: the worker tells of speech going on only once it has written
        down the sentence before, so a reply said at once still cut off what came after a short pause."""
        return not self._speaking_now(now) and (self.stopped_ms is None or now - self.stopped_ms >= REPLY_GRACE_MS)

    def _say(self, key, lang, patient=False, **kw):
        """A reply, not said over someone still speaking: playing mutes the microphone, and the rest of what they were
        saying ("我没事……就是起不来了") was lost (seventh review). It waits until they stop and what they said has been
        worked on; a newer reply, or anything that matters more, takes its place."""
        if self._urgent(key, kw):
            # "staff are coming" is said at once, and nothing held takes its place (ninth review: with the alarm sound
            # off, a held "shall I call the staff?" replaced "help")
            self.held = None
            self.act.say(key, lang, **kw)
            return
        since = self._clock
        patient = patient or self._confirms(key, kw)
        if self.held is not None and self._confirms(self.held[0], self.held[2]) and not self._confirms(key, kw):
            # "shall I call the staff?" is not pushed out by a lesser reply (eighth review)
            key, lang, kw, since, patient = self.held
        if not self._quiet(self._clock) or self._confirm_saying(self._clock):
            self.held = (key, lang, kw, since, patient)
            self._release_later()
            return
        self.held = None
        self._say_now(key, lang, kw)

    def _say_now(self, key, lang, kw):
        if self._confirms(key, kw):
            self.confirm_saying_ms = self._clock
        self.act.say(key, lang, **kw)

    def _drop_confirm(self, looked=True):
        """Someone looked ("They are OK"), they said they are fine, watching was switched off, or staff are being told:
        a "shall I call the staff?" still to be said, being said, or waiting for its yes is over, so a later "好" or "嗯"
        calls nobody (review of P3CP: after They are OK, "好" raised a new alarm). They are OK is for the room: a call said
        to nobody, waiting for its yes, ends with it too. looked: someone answered for the room (not an alarm), so what
        the model is still thinking about from before is let go when it comes back (_care_answer). An alarm keeps it:
        a rehearsal's alarm, or another concern's, took the call away and staff never heard of it (review of P3CR)."""
        if looked:
            self.looked += 1
        self.confirm_in_question = False
        self.confirming_ms = self.confirm_pending = None
        if self.held is not None and self._confirms(self.held[0], self.held[2]):
            self.held = None
        if self._confirm_saying(self._clock):
            self.act.stop()
            self.confirm_saying_ms = None

    def _confirm_saying(self, now):
        """"Shall I call the staff?" is being said: a lesser reply cut it off, and its yes was not heard (fourteenth
        review)."""
        return self.confirm_saying_ms is not None and now - self.confirm_saying_ms < CONFIRM_SAY_MS

    @staticmethod
    def _urgent(key, kw):
        return key in ("help", "told") or any(part in ("help", "told") for part, _ in kw.get("parts") or ())

    @staticmethod
    def _confirms(key, kw):
        return key == "confirm_help" or any(part == "confirm_help" for part, _ in kw.get("parts") or ())

    def _release_later(self):
        later = getattr(self.act, "later", None)
        if later is not None:
            since = self.stopped_ms if self.stopped_ms is not None else self._clock
            later(min(.25, max(0, since + REPLY_GRACE_MS - self._clock) / 1000 + .05), self._release)

    def _release(self, now):
        """The reply held back, said once nobody speaks and what they said has been worked on, or once it has waited
        REPLY_HOLD_MOST_MS whatever the room is doing; looked at again soon while it waits."""
        self._clock = max(self._clock, now)
        if self.held is None:
            return
        key, lang, kw, since, patient = self.held
        # An answer to the question, or "shall I call the staff?", waits for them to stop however long (fourteenth review:
        # released after 4 s, "fine" was said over "……就是我腿动不了，起不来了" and the call was lost); other replies wait
        # REPLY_HOLD_MOST_MS at most, as the television is always "speaking"; nothing waits past HEARING_MOST_MS.
        if self._confirm_saying(now) and not self._confirms(key, kw):
            self._release_later()
            return
        quiet = self._quiet(now) and not self._busy(now)
        if quiet or (not patient and now - since >= REPLY_HOLD_MOST_MS) or now - since >= HEARING_MOST_MS:
            self.held = None
            self._say_now(key, lang, kw)
        else:
            self._release_later()

    def tick(self, now):
        self._clock = now
        if self.alarm and not self.siren_on and self.told_ms is not None and now - self.told_ms >= TOLD_MOST_MS:
            # "staff are told" never got said (the node away, the worker still loading after a restart): the siren
            # anyway, and again until the node takes it (seventh review)
            self.told_ms = now
            self._siren()
        alerts = {key for key, stage in self.concerns.items() if stage == "alert"}
        waited = alerts - self.announced
        if self.alarm and self.voice["alarm_sound"] and waited and not self._loud(now):
            # An alert that came while another's "told" or siren sounded (fourteenth review): someone else down is said
            # and sounded; a call heard out loud, likely from the one already down, has "staff are told" said again
            if waited <= {VOICE_CALL}:
                self.announced |= waited
                self.remind_pending = False
                self._remind(now)
            else:
                self._settle(now)
        if self.remind_pending and not self._loud(now) and self.question_ms is None:
            self.remind_pending = False
            self._remind(now)
        self._release(now)   # a reply held back: said when they stop, or once it has waited long enough
        # Nothing is said over someone still speaking: "我在呢" 3 s after its name cut a long sentence off, and a
        # question asked again cut a slow answer off (sixth review)
        if self._speaking_now(now) or self._busy_awake(now):
            if self.awake_until is not None and now >= self.awake_until:
                self.awake_until = now + 1000   # and the conversation does not end in the middle of their sentence
            if self._speaking_now(now):
                self._maybe_ask(now)   # a first question waits for them, but only FIRST_ASK_WAIT_MS
                return
        if self._reminding(now):
            pass   # the question, asked again or not, waits for "staff are told" to be heard
        elif self.question_ms is not None and now - self.question_ms >= ASK_MOST_MS and not self._loud(now):
            # The question was begun but never got said: asked again, and not counted (seventh review)
            self.question_ms = None
            if self.asking:
                self.asks -= 1
                self._ask(now)
        elif (self.asking and self.asked_ms is not None and now - self.asked_ms >= ANSWER_WAIT_MS and self._quiet(now)
              and not self._loud(now)):   # not under another's "told" or siren, where nobody hears it (fourteenth review)
            if self.asks < self.voice["max_asks"]:
                self._ask(now)
            else:
                self.asked_ms = None   # silence: the Hub's own timers decide when staff are told
        self._maybe_ask(now)
        if self.keyword_ms is not None and now - self.keyword_ms >= KEYWORD_ALONE_MS:
            self.keyword_ms = None
            if not (self.asking or self.alarm):
                self.act.say("awake", self._lang())
        if self.awake_until is not None and now >= self.awake_until:
            self.awake_until = None

    def keyword(self, now, alone=False, voice=None):
        """The keyword spotter heard a wake word, before the sentence it is in has ended. It listens from now, but says
        nothing yet: what follows in the same breath is the command, and the sentence brings it. alone: the sentence
        ended with nothing after the wake word, so it answers at once."""
        if not self.voice["enabled"]:
            return
        if alone:
            self.keyword_ms = None
            self.wake(now, voice=voice)
            return
        self.awake_until = self._awake_from(now)
        self.keyword_ms = now
        self.voices = []   # a new conversation: whoever says what follows is the one it listens to
        self.act.warm()   # a reply in its own words will need the voice soon

    def another_room(self, open_now, now):
        """The speaker serves another room now: a conversation, or an answer being waited for, was the last room's.
        Kept, the next room was in the middle of it without its name said, and a "Help!" there told staff with "Help!"
        at any time off (review 19A, B-103). So were its concerns, its question and its alarm: until the Hub's
        next sync, a "Help!" in the new room was taken as the answer to the last room's check-in (review 20B).
        They go, what is being said for them stops, and open_now, the new room's own concerns, are taken up at once.
        The last room's events stay open in the Hub, which tells its staff itself."""
        self.awake_until = self.keyword_ms = None
        self.confirming_ms = self.confirm_pending = self.unprompted_ms = self.refused_ms = None
        self.voices = []
        self.goodbyes += 1   # answers still being thought out were the last room's
        self.thinking = None
        self.held = None     # and so was a reply waiting for someone to stop speaking
        self.calls_until = self.reminded_ms = self.reminding_ms = None
        self.concerns = {}
        self._calm()         # its question or its alarm, stopped if it sounds; the sets of what was asked, emptied
        self.sync(open_now, now)

    def wake(self, now, lang=None, voice=None):
        """Woken by name, or by the Wake button. Whoever said the name is the one it listens to (see _someone_else).
        Not while it asks after someone or the alarm sounds: "I'm here" would cut the question or "staff are told" off
        for good (fourth review), and answers need no name."""
        if self.asking or self.alarm:
            self._remind(now)
            return
        self.voices = [voice] if voice else []
        self.awake_until = self._awake_from(now)
        self.act.warm()
        self._reply("awake", self._lang(lang))

    def _remind(self, now):
        """Its name, or a call, during an alarm whose siren is over: that staff are told, rather than nothing (seventh
        and ninth reviews); not more than once in REMIND_MS."""
        if (self.alarm and not self._loud(now) and self.question_ms is None
                and (self.reminded_ms is None or now - self.reminded_ms >= REMIND_MS)):
            self.reminded_ms = self.reminding_ms = now
            self._say("told", self._lang(), then=self._reminded)

    def _reminded(self):
        self.reminding_ms = None

    def _reminding(self, now):
        """"Staff are told" is being said again: no question begins over it, asked again or not (eleventh review)."""
        return self.reminding_ms is not None and now - self.reminding_ms < TOLD_MOST_MS

    def _reply(self, key, lang, text=None):
        """Says something while awake, and listens again for awake_s once it has been said."""
        self._say(key, lang, text=text, then=self._listen_again)

    def _listen_again(self):
        if self.awake_until is not None:
            # until sent away: stay_s since the last thing said to it (the user, 11/30 evening)
            stay = self.voice.get("stay_s", 120) if self._until_bye() else self.voice["awake_s"]
            self.awake_until = max(self.awake_until, self._clock + stay * 1000)

    def _until_bye(self):
        """Settings listen_after "until_bye" (the user, 11/30 evening: "不要每次都要呼叫，我呼叫完会让他退下，或者他自己识别我不
        是在跟他说话，他也可以保持沉默"): once called it listens until sent away, and what was not said to it gets no answer."""
        return self.voice.get("listen_after", "always") == "until_bye"

    def _awake_from(self, now):
        """Listening for awake_s from now; until sent away, never less than the conversation already had left, so talk
        to someone else in it does not end it sooner."""
        until = now + self.voice["awake_s"] * 1000
        if self._until_bye() and self.awake_until is not None:
            until = max(until, self.awake_until)
        return until

    # What it hears

    async def heard(self, text, lang, now, keyword=None, voice=None, looped=False):
        """One sentence the recogniser wrote down; keyword is the wake word the spotter heard in it, if any, and voice
        its voiceprint, if the speaker model is there; looped, that the recogniser went round in a loop writing it
        (U.looped). Returns the meaning it was given."""
        self.working.append(now)
        try:
            return await self._heard(text, lang, now, keyword, voice, looped)
        finally:
            self.working.remove(now)

    async def _heard(self, text, lang, now, keyword, voice, looped=False):
        self._clock = max(self._clock, now)
        if not self.voice["enabled"]:
            return None
        # What matters more (a question, "staff are told") may begin while this waits on the model: from here on, not
        # from when the conversation begins, or a chat reply cut "told" off and the siren never came (seventh review)
        epoch, goodbyes = self.interrupts, self.goodbyes
        woke, rest = wake.find(text, self.voice["wake_words"])
        if not woke and (keyword or self.keyword_ms is not None):
            woke, rest = True, wake.after_wake_word(text)   # heard by sound though written down otherwise
        self.keyword_ms = None
        if woke and not rest and U.by_rules(text).kind == U.HELP:
            rest = text   # a name misheard, then a call ("你好小安我摔倒了"): the call, not the name alone (sixth review)
        said = rest if woke else text
        reply_lang = self._lang(lang)
        heard_back = getattr(self.act, "heard_back", None)
        if callable(heard_back) and heard_back(said) is True:
            # Its own words heard back: "要不要我现在就叫工作人员过来？" read as a call, and while it asks after someone
            # "要不要我叫人来帮你呀" would be read as an answer (reviews of 6f366f7 and ab2cf17)
            self._note(U.Meaning(U.NONE, source="echo"), text, lang, woke)
            return U.Meaning(U.NONE, source="echo")
        if looped:
            # what a loop wrote is as often noise as speech: never staff told at once, nor an answer to a question; a
            # call in it is asked about, as one said to nobody is (review of 11/23, B-032)
            self._note(U.Meaning(U.NONE, source="looped"), text, lang, woke)
            refused = self.refused_ms is not None and now - self.refused_ms < REFUSED_MS
            if not (self.asking or self.alarm) and self.voice["help_anytime"] and U.call_level(said) and not refused:
                self.unprompted_ms = now
                self.confirm_pending = True
                self._say_pieces([("confirm_help", None)], self._lang(lang))
            return U.Meaning(U.NONE, source="looped")
        if self.asking or self.alarm:
            if woke and not rest:
                # Its name alone while it asks after someone: the question goes on, not "I'm here" over it (third review)
                self._note(U.Meaning("wake"), text, lang, True)
                self._remind(now)
                return U.Meaning("wake")
            return await self._care_answer(said, text, lang, reply_lang, woke, now)
        if woke:
            self.voices = [voice] if voice else []
        if woke and not rest:
            self.wake(now, lang, voice)
            self._note(U.Meaning("wake"), text, lang, True)
            return U.Meaning("wake")
        confirming = self.confirming_ms is not None and now - self.confirming_ms < CONFIRM_MS
        awake = (self.awake_until is not None and now < self.awake_until) or woke
        if U.call_level(said) == "tell" and (awake or confirming or self.voice["help_anytime"]) and not (
                confirming and not self._read_as_before(said) and self._yes_or_no(said).kind != U.HELP):
            # A clear call counts the same whatever is going on: waiting for yes or no, in a conversation or not
            # ("Call 112" after "有人吗？" was no answer, and awake it was not understood: review of 6f366f7)
            self._note(U.Meaning(U.HELP), text, lang, woke)
            self.goodbyes += 1      # answers still being thought out are let go, as for any call (third review)
            self.thinking = None
            self._call_for_help(reply_lang)
            return U.Meaning(U.HELP)
        if confirming and U.CONFIRM_YES.match(U.clean(said)):
            # Yes to "shall I call the staff?", even a plain "嗯", which is a filler anywhere else (sixth review)
            self._note(U.Meaning(U.HELP), text, lang, woke)
            self._call_for_help(reply_lang)
            return U.Meaning(U.HELP)
        if U.filler(said):
            return U.Meaning(U.NONE)   # a cough or a hesitation: no request, and no answer to anything
        after_fine = not self.concerns and self.calls_until is not None and now < self.calls_until
        if self.concerns or after_fine:
            # Someone may still be down (they said they were fine, or staff were told with the siren off): a call is
            # heard as it is while the Hub asks, feeling unwell included (sixth review). Just after "I'm fine" with
            # nothing open, a call or feeling unwell as ordinary talk ("我没事……胸口好闷" was let go: seventh review),
            # not the answer-only rules, which took the television's "对" or "是的" for a call (eighth review)
            call = await self._call_in(said) if self.concerns else self._call_after_fine(said)
            if call is not None:
                self._note(call, text, lang, woke)
                self._call_for_help(reply_lang)
                return call
            if self.interrupts != epoch:
                # The question or the alarm began while the model was asked: what was said before it is no answer to
                # it, and no conversation is answered over it
                self._note(U.Meaning(U.NONE), text, lang, woke)
                return U.Meaning(U.NONE)
        if confirming and not awake:
            # The answer to "shall I call the staff?" needs no name, even once the conversation has ended
            return self._confirm_answer(said, text, lang, reply_lang, woke)
        if not awake:
            meaning = U.by_rules(said)
            self._note(meaning, text, lang, woke)
            # Said to nobody in particular, anything that may be a call ("快来，吃饭了", "救命，太好笑了", "有人吗", "I fell")
            # is asked about first: a clear one has told staff above. Only a yes, or a clear call, then tells them; two
            # sentences that may be calls are not one alarm, and after a no it is not asked again for 2 minutes
            # (review of 11/23, B-011, B-030; review of 6f366f7)
            call = U.call_level(said) if self.voice["help_anytime"] else None
            waiting = confirming or (self.confirm_pending and self.unprompted_ms is not None and now - self.unprompted_ms < CONFIRM_MS)
            refused = self.refused_ms is not None and now - self.refused_ms < REFUSED_MS
            if call == "ask" and not waiting and not refused:
                self.unprompted_ms = now
                self.confirm_pending = True
                self._say_pieces([("confirm_help", None)], reply_lang)
            return meaning
        if not woke and self._someone_else(voice):
            maybe_help = await self._may_be_help(said, now)
            if not maybe_help:
                # Another voice while it talks with someone: not for it. A call for help is never let go this way, and
                # a remark said before the question began is no answer to it (fourth review).
                meaning = U.Meaning(U.OTHER_VOICE)
                self._note(meaning, text, lang, woke)
                return meaning
            if self.asking or self.alarm:
                # The Hub began asking after someone while the model was asked, and this may be a call: staff are told
                self._note(U.Meaning(U.HELP), text, lang, woke)
                self._call_for_help(reply_lang)
                return U.Meaning(U.HELP)
        if voice and not woke and self.voices:
            self.voices = (self.voices + [voice])[-VOICES_KEPT:]
        elif voice and not woke and self._until_bye() and self.voice.get("only_waker", True):
            # Begun with no voice known (the Wake button, its name said over its own voice): until sent away, the first
            # voice heard in it is the one it listens to, not the whole room (the user, 11/30 evening)
            self.voices = [voice]
        # A conversation: each sentence of what was said in turn, answered together. Until sent away, one without its
        # name is not yet known to be said to it and keeps the time it has; an answer listens again after it (P3FD:
        # talk to someone else near the end kept it listening awake_s longer each time)
        if woke or not self._until_bye():
            self.awake_until = self._awake_from(now)
        pieces, first, dismissed, asked_back, put_off = [], None, False, False, False
        parts = U.clauses(said)
        as_said = U.clauses(said, as_said=True)   # with the marks that end each: "No?" is no answer (review P3DJ)
        # "换回之前的颜色。就这样吧。": the change back taken back is not made; its sentence is still answered, so a fall or
        # a call said beside it counts (reviews P3EO, P3EP)
        back_cancelled = U.back_taken_back(said)   # this utterance's own: another heard meanwhile has its own (P3EQ)
        overall = self._yes_or_no(" ".join(as_said)).kind if confirming else None
        as_before = self._read_as_before(said)
        before_first = (UB.clauses(said) or [said])[0] if as_before else None   # the installed Hub's first sentence
        for n, clause in enumerate(parts):
            if self.interrupts != epoch or self.goodbyes != goodbyes:
                # Something that matters more took the speaker, or another sentence sent it away, while a clause waited
                # on the model: the rest is not answered, but a call for help in it still counts
                # ("今天天气怎么样？我摔倒了", third review)
                rules = U.by_rules(clause)
                if U.explicit_help(clause):
                    self.act.spoken("help")
                    first = U.Meaning(U.HELP)
                    pieces = [] if self.alarm else [("help", None)]
                    break
                if rules.kind == U.HELP and self.interrupts == epoch:
                    # words said for any favour are asked about here too (review of 6f366f7)
                    self.confirm_pending = True
                    first = U.Meaning(U.HELP, source="generic")
                    pieces = [("confirm_help", None)]
                    break
                if self.interrupts == epoch and await self._model_hears_a_call(clause, rules):
                    # Only sent away by a later sentence: what the rules cannot place is still asked about
                    # ("讲个故事。我觉得不太对劲", then "拜拜": fifth review)
                    self.confirm_pending = True
                    first = U.Meaning(U.HELP, source="brain")
                    pieces = [("confirm_help", None)]
                    break
                continue
            if confirming and self.confirming_ms is not None and (n == 0 or not as_before):
                # The answer to "shall I call the staff?": yes, or nothing but distress, calls them; ordinary talk with
                # a help word in it is no answer (review of 6f366f7). With an emergency number, a cry for help or a drill
                # in it, or words told of, only its first sentence answers, by the installed Hub's rules, as there
                # (reviews P3DY-P3EA: every reading of these by the rules of now was found worse in some way)
                answer = self._as_before(before_first) if as_before else self._yes_or_no(as_said[n])
                if answer.kind == U.NONE and answer.source == "wait":
                    put_off = True   # "Yes. Wait.": no answer yet, and nothing said to it (review P3DM)
                    continue
                if not as_before and answer.kind in (U.HELP, U.FINE) and overall != answer.kind:
                    # taken back by the rest of what was said ("是的。不用了。", "不用。是的。", "No? No."): all of it
                    # answers, as it does once the conversation is over (reviews P3DK, P3DL)
                    asked_back = True
                    continue
                if answer.kind == U.HELP:
                    self.confirming_ms = self.confirm_pending = None
                    self.act.spoken("help")
                    first = answer
                    if not self.alarm:   # "staff are told" and the siren speak for it (see _call_for_help)
                        pieces.append(("help", None))
                    break
                if answer.kind == U.FINE:
                    self._refused()
                    first = answer
                    pieces.append(("ok", None))
                    continue
                if not as_before and self._asked_back(as_said[n]):
                    # "不用？", "我没事吧": a no asked back is no answer, and it is not answered "好的" as talk either; the
                    # next sentence is still heard as the answer ("No? Yes please.": review P3DK), and the question is
                    # put again below unless the rest was answered (review P3DJ)
                    asked_back = True
                    continue
                # anything else: the question still waits for its answer, and the sentences after this one are heard
                # as the answer too ("What? Yes.", "什么？请叫工作人员。": review P3DK; sixth review)
            if dismissed and U.by_rules(clause).kind not in AFTER_GOODBYE:
                # After the goodbye only a call for help is heard; the model is asked only whether it is one
                # ("拜拜。我胸口好闷": fourth review)
                if await self._model_hears_a_call(clause, U.by_rules(clause)):
                    dismissed = False
                    self.confirm_pending = True
                    first = U.Meaning(U.HELP, source="brain")
                    pieces = [p for p in pieces if p != ("bye", None)] + [("confirm_help", None)]
                    break
                continue
            meaning, piece, last = await self._command(clause, lang, reply_lang, now, epoch, woke, goodbyes,
                                                       back_cancelled=back_cancelled)
            if last and meaning.kind == U.HELP and meaning.source in ("brain", "unwell", "generic") and any(
                    U.explicit_help(later) for later in parts[n + 1:]):
                # "我胸口好闷！救命！": the call after it is not waited on behind "shall I call the staff?" (sixth review)
                self.confirming_ms = self.confirm_pending = None
                self.act.spoken("help")
                first = U.Meaning(U.HELP)
                pieces = [] if self.alarm else [("help", None)]
                break
            first = meaning if meaning.kind == U.HELP else first or meaning   # History says help if any of it was
            if meaning.kind == U.DISMISS:
                dismissed = True
            elif dismissed:
                # "拜拜。哎呀我摔倒了": what comes after the goodbye is acted on (11/20 review)
                dismissed = False
                pieces = [p for p in pieces if p != ("bye", None)]
            if piece:
                pieces.append(piece)
            if last:
                break
        if asked_back and not put_off and not pieces and not (first and first.kind == U.HELP):
            self.confirm_pending = True
            pieces = [("confirm_help", None)]
        first = first or U.Meaning(U.NONE)
        self._note(first, text, lang, woke)
        if self.interrupts != epoch:
            if first.kind == U.HELP and first.source in ("brain", "unwell", "generic"):
                if self.asking or self.alarm:
                    # Only the model (or "I feel unwell") heard a call, and the question began meanwhile: staff are
                    # told rather than the call lost (fourth review)
                    self._call_for_help(reply_lang)
                else:
                    self.confirming_ms = self.confirm_pending = None   # "shall I call the staff?" was never said
            return first   # the speaker was taken for something that matters more; this answer is let go
        if self.goodbyes != goodbyes and first.kind != U.HELP:
            return first   # sent away since, by a later sentence; a call for help is still answered
        if dismissed or first.kind == U.HELP:
            # Answers still being thought out for other sentences are let go, and nothing waits on a "let me think"
            # that this cuts off (a story was told before "bye", and "help" came 4 s late: third review)
            self.goodbyes += 1
            self.thinking = None
        else:
            await self._after_thinking()
            if self.interrupts != epoch or (self.goodbyes != goodbyes and first.kind != U.HELP):
                return first
        if dismissed:
            self.awake_until = None   # sent away: from now on only its name starts a conversation
        self._say_pieces(pieces, reply_lang, listen=not dismissed)
        return first

    def _call_for_help(self, lang, again=False):
        """Staff are told, and it says so, unless the call raised the alarm or it is already sounding: "staff are told"
        and the siren then speak for it. Said over them, "help" cut "told" off and the siren never came (fifth review:
        the Hub turns a spoken call into an alert at once)."""
        raises = self.raises
        self.confirm_in_question = False   # staff are being told: nothing left to confirm, even once the concern ends
        self.act.spoken("help")
        self._answered()
        self.confirming_ms = self.confirm_pending = None
        self.held = None
        if self.raises != raises:
            return   # the call raised the alarm itself: "staff are told" and the siren speak for it (tenth review)
        if not self.alarm:
            self.act.say("help", lang)
        elif self._loud(self._clock):
            self.remind_pending = True   # answered once the siren is over: a call under its end got nothing (ninth review)
        elif again and self.voice["alarm_sound"] and not self._loud(self._clock):
            # Called again once the siren is over: "staff are told" and the siren again, not silence (seventh review).
            # Only for what is a call in itself: every "是的" from the television restarted them (eighth review)
            self._raise_alarm(self._clock)
        elif not self._loud(self._clock):
            # Any other call then: that staff are told, rather than silence (ninth review), at most every 30 s
            self._remind(self._clock)

    def _confirm_answer(self, said, text, lang, reply_lang, woke):
        """Only the answer to "shall I call the staff?", once the conversation is over: anything else opens no
        conversation, and the question still waits for its answer (fourth review)."""
        answer = self._yes_or_no(said)
        self._note(answer, text, lang, woke)
        if answer.kind == U.HELP:
            self._call_for_help(reply_lang)
        elif answer.kind == U.FINE:
            self._refused()
            self._say("ok", reply_lang)
        elif answer.source != "as_before" and any(
                self._asked_back(part) for part in U.clauses(said, as_said=True, full_stops=True)):
            self.confirm_pending = True   # "不用？": asked back, the question is put again (review P3DK)
            self._say_pieces([("confirm_help", None)], reply_lang, listen=False)
        return answer

    @staticmethod
    def _yes_or_no(said):
        """The answer to "shall I call the staff?", all of it, one sentence after another as said (reviews P3DK-P3DN).
        A fall, feeling unwell, an emergency number or a cry for help in any sentence is HELP, whatever else is said
        ("I fell. No thanks.", "Call 911, someone please. No."). Otherwise the last clear word decides: a yes, or asking
        for someone ("No. Okay, please call the staff."); a no, or taking it back ("Please call the staff. No, don't
        bother.", "叫吧。算了。"), FINE with source "taken_back" after a yes; or putting it off ("Yes. Wait.", "No,
        wait.", "先等一下吧"), NONE with source "wait", which leaves it waiting. A plain "ok" after a no is a thank-you
        ("不用。好的。"). A no or fine asked back ("不用？", "Yes please. No?") is no answer yet, unless a clear yes or no
        comes after it ("No? Yes please.", "不用？电视还开着。不用叫护士。": review P3DZ)."""
        said = re.sub(r"\b([ap])\.\s?m\.", r"\1m", said or "", flags=re.I)   # "At six p.m., please..." (review P3FC)
        if Assistant._read_as_before(said):
            return Assistant._as_before(said)
        parts = U.clauses(said, as_said=True, full_stops=True)   # "No. Yes please." is two sentences too
        parts = [piece for part in parts for piece in Assistant._yes_said_last(part)]
        last, asked, had_yes = None, False, False
        if any(A_DRILL.fullmatch(U.clean(part).strip()) for part in parts):
            unwell = any(Assistant._unwell(piece) for part in parts for piece in U.CLAUSE_BREAK.split(part) if piece.strip())
            return U.Meaning(U.HELP) if unwell else U.Meaning(U.NONE)   # "This is a drill. Call 911." (review P3DU)
        if any(QUOTE_AFTER.search(U.clean(part)) for part in parts) and not any(
                Assistant._unwell(piece) for part in parts for piece in U.CLAUSE_BREAK.split(part) if piece.strip()):
            return U.Meaning(U.NONE)   # "Someone yelled. Call 911. That's what he said." (review P3DU)
        before = None
        asked_for = ""   # the calls asked for so far, for whom a wait is of; not who was talked of (reviews P3EU, P3EV)
        asked_cancelled = ""   # ...of the call just cancelled, brought back with it (review P3EX)
        cancelled = None   # the sentence a cancel was just said in, which a "don't cancel" right after takes back
        for at, part in enumerate(parts):   # a sound of hesitation is left out: "嗯？叫吧。" is "叫吧" (review P3DL)
            previous = before or ""
            quoted = before is not None and Assistant._words_of_others(before)
            before = part
            if quoted and not any(Assistant._unwell(piece) for piece in U.CLAUSE_BREAK.split(part) if piece.strip()):
                continue   # "老师在课上说。打120。": what was said by someone else (review P3DU)
            # "Yes please. Cancel the call after all.": a cancel is no distress (review P3EY); only its own words are left
            # out, so "Cancel the call but I just fell and can't get up." is still a fall (review P3EZ)
            heard = CANCEL_WORDS.sub(" ", part.replace("’", "'"))
            if U.clean(heard).strip() and Assistant._cannot_wait(heard, said):
                return U.Meaning(U.HELP)
            if CRY.fullmatch(U.clean(part)):
                continue   # "I need help." with an errand beside it asks for the errand: no yes (review P3DT)
            if last in (U.HELP, U.FINE) and Assistant._asks_how_they_are(part):
                continue   # "No need to call anyone. I'm okay?", "Yes please. 我没事吧？" (review P3EE)
            bare_part = U.clean(part)
            if (last == "wait" and WAIT_OTHER.search(bare_part) and not STAFF_WORD.search(bare_part)
                    and not ANY_CALL.search(bare_part)):
                continue   # "Wait a minute before calling the nurse, then call my daughter too.": still a wait (P3ER);
                # "女儿到了可以叫人了" calls now (review P3ES)
            if (last == U.HELP and FAMILY_NOT.search(bare_part) and not STAFF_WORD.search(bare_part)
                    and not Assistant._says_anyone(part)):
                # "叫护士吧。先别给我妈打电话。": the nurse is still told (review P3ER); "别叫我妈，谁都别叫" is a no to all
                # (review P3ES). What else was said beside it is still heard: "别叫我妈，不用了", "Don't call my mom, wait a
                # minute" (review P3ET)
                part = FAMILY_NOT.sub(" ", part)
                if not U.clean(part).strip():
                    continue
            cancel, rest, after = Assistant._cancels(part, asked_for or asked_cancelled)
            if cancel in ("keep", "later"):
                if (cancelled == at - 1 and last == U.FINE
                        and (had_yes or re.search(r"\b(request|this call|that call|the call|it)\b|求助|呼叫", part, re.I))):
                    # "Yes please. Cancel it. Actually, don't cancel." (review P3EV); not after a no said since ("Cancel
                    # the call. No, don't call anyone. Don't cancel the appointment.": review P3EW). Its nurse with it:
                    # "叫护士吧。取消。还是别取消了。我还没准备好叫医生。" (review P3EX)
                    last, asked_for = U.HELP, asked_cancelled
                cancelled = None
                part = rest   # "Yes please. I don't want you to cancel the request.": the yes stands (review P3EU)
                if not U.clean(part).strip():
                    continue
            elif cancel == "cancel":
                called = Assistant._calls_after(after)
                if not called:
                    last, cancelled = U.FINE, at   # "Yes please. Please cancel the call.": the question ended (P3EU)
                    # a call cancelled is not the one a wait is of (review P3EW)
                    asked_cancelled, asked_for = asked_for or asked_cancelled, ""
                    continue
                # "Cancel that, call the nurse instead.", "Cancel that, actually go ahead with the call.": a call, whatever
                # else is said beside it (review P3FA); a new call of staff is the one a wait is of, the same call again
                # keeps its own (review P3EY)
                last, had_yes, cancelled = U.HELP, True, None
                if STAFF_WORD.search(called):
                    asked_for = " " + called
                if Assistant._puts_off(after, asked_for):
                    last = "wait"
                continue
            elif last == U.FINE and cancelled is not None:
                called = Assistant._calls_after(part)
                if called and not Assistant._holds(previous):
                    # "Cancel it. Actually go ahead with the call.": the same call again, with whom it was of (P3EY);
                    # "Cancel the call. Call the nurse now and don't call my daughter.": a call, its no to family aside
                    # (review P3FA)
                    last, cancelled, had_yes = U.HELP, None, True
                    asked_for = (" " + called) if STAFF_WORD.search(called) else asked_cancelled
                    if Assistant._puts_off(part, asked_for):
                        last = "wait"
                    continue
                if called:
                    continue   # "If I ask again, then call the nurse.": held by what came before it (review P3FA)
                elif Assistant._one_answer(part).kind == U.HELP:
                    # after a cancel, only staff or the call itself asked for again bring it back: "Cancel the call. Go
                    # ahead and get me some water.", "...call my daughter instead." (reviews P3EW, P3EX)
                    continue
            if last == U.HELP and Assistant._puts_off(part, asked_for):
                last = "wait"   # "Yes please. Hold off a minute.", "叫吧。晚点再叫。" (reviews P3EO, P3EP)
                continue
            if last == U.HELP and U.asked(part) and HESITANT.search(U.clean(part)):
                last, asked = "asked", True   # "Yes please. Am I okay if we wait?" (review P3EG)
                continue
            part = Assistant._without_how_they_are(part)   # "我不用叫人，我还好吗？" is "我不用叫人，"
            held = Assistant._held(part)
            if held is not None:
                last = held
                continue
            if ERRAND_CALL.search(U.clean(part)) and not Assistant._calls_after(part):
                # ...unless staff are asked for beside it: "Call someone to turn the lights on and call the nurse now."
                last = last or "errand"
                continue   # "Call someone to turn the lights on.": an errand, no yes (review P3EY)
            one = Assistant._one_answer(part)
            if one.kind == U.HELP:
                if last != U.FINE or not U.POLITE_YES.match(U.clean(part)):
                    last, had_yes, cancelled = U.HELP, True, None
                    asked_for += " " + part
            elif one.kind == U.FINE:
                last = U.FINE
            elif Assistant._asked_back(part):
                last, asked = "asked", True
        if last == U.HELP:
            return U.Meaning(U.HELP)
        if last == "wait":
            return U.Meaning(U.NONE, source="wait")
        if last in ("asked", "errand"):
            return U.Meaning(U.NONE)
        if last == U.FINE:
            return U.Meaning(U.FINE, source="taken_back") if had_yes else U.Meaning(U.FINE)
        return Assistant._one_answer(said)

    @staticmethod
    def _says_anyone(part):
        """Whether anyone at all is said not to be called: "谁都别叫", "or anyone else", "Don't call my mom, nobody." Not who
        is there ("nobody is with her": review P3EU)."""
        if ANYONE.search(U.clean(part)):
            return True
        return any(NOBODY_ALONE.fullmatch(U.clean(piece)) for piece in re.split(r"[,，、.。!！?？;；]", part or "")
                   if U.clean(piece))

    @staticmethod
    def _cancels(part, asked_for=""):
        """The last word in a sentence on cancelling the call, in the order said: cancelled ("cancel"), said not to be
        ("keep"), or none (None); with the sentence once those pieces are taken out, and what was said after the last
        (reviews P3EU, P3EV: "Don't cancel, actually cancel the call.", "取消，还是别取消了。")."""
        text = (part or "").replace("’", "'")
        kind, kept, after, before, later = None, [], "", "", False
        for found in re.finditer(r"[^,.;!?，。；！？、]+[,.;!?，。；！？、]*", text):
            said = Assistant._cancel_said(found.group(), asked_for)
            if said == "cancel" and CANCEL_IF.match(before):
                said = "later"   # "If she gets here first, cancel the call." (review P3EW)
            before = found.group()
            if said is None and kind == "cancel" and after == text[found.start():] and CANCEL_LATER.match(found.group()):
                kind, later = None, True   # "Cancel the call, in five minutes.": the time said after it (review P3EY)
                continue
            if said is None:
                kept.append(found.group())
            elif said == "later":
                later = True   # for later: no word on it now, and the piece is not heard as a no (review P3EW)
                if kind == "cancel":
                    kind = None   # "取消求助，等护士到了再取消。": the later one is the last word (review P3EX)
            else:
                kind, after = said, text[found.end():]
        if kind is None:
            return ("later", " ".join(kept), "") if later else (None, part, "")
        return kind, " ".join(kept), after

    @staticmethod
    def _calls_after(after):
        """Whether what was said after a cancel asks for staff after all: "Cancel that, call the nurse instead.", "Cancel
        that, actually go ahead with the call." (review P3EV); not a call of family ("Cancel the call, go ahead and call my
        daughter instead.") nor something else to go ahead with ("go ahead and turn on the lights": review P3EW)."""
        # clause by clause: "please call the nurse now and tell my daughter not to come", "Call someone to turn the lights
        # on and call the nurse now." (review P3EZ)
        clauses = [clause for clause in CLAUSES_AFTER.split(after or "") if U.clean(clause).strip()]
        for at, clause in enumerate(clauses):
            before = clauses[at - 1] if at else ""
            following = clauses[at + 1] if at + 1 < len(clauses) else ""
            if Assistant._holds(before) or Assistant._holds(following, after_call=True):
                continue   # "If I ask again, then call the nurse.", "Call the nurse, only if I ask again." (P3FA)
            if (at + 1 == len(clauses) and GO_AHEAD_LAST.search(U.clean(clause)) and not NEG_CALL.search(clause)
                    and not CALL_FIRST_IF.match(clause) and not CALL_IF.search(clause) and not CALL_LATER.search(clause)):
                return clause   # "Cancel that, actually go ahead with the call."; not after "If I ask again" (P3FB)
            if not Assistant._calls_now(clause):
                continue
            if ERRAND_NEXT.match(U.clean(following)) and re.search(r"\bcome\s*$", U.clean(clause)):
                continue   # "Get someone to come and turn the lights on." (review P3FA)
            if any((NOT_COMING_CORE.search(other) or NEG_CALL.search(other) or (NOT_COMING.search(other) and other is clauses[-1]))
                   and Assistant._same_one(clause, other) for other in clauses[at + 1:]):
                # ...said after the call: "Tell the nurse not to come but actually call the nurse now." calls (P3FC)
                # all is well told to them takes back the call only said last: not "Call the nurse now and tell her I'm
                # fine but I need to see her." (review P3FB)
                continue   # "Call the nurse and tell her not to come"; not "Call the doctor now and tell the nurse not to
                # come" (review P3FB)
            return clause
        return ""

    @staticmethod
    def _holds(clause, after_call=False):
        """Whether a clause beside a call only sets a time or a condition for it: "If I ask again", "Tomorrow", "only if I
        ask again", "in half an hour"; not one with a doing of its own ("tomorrow I'll call my daughter", "Tomorrow is my
        birthday": review P3FB)."""
        bare = U.clean(clause)
        if not bare or not CALL_FIRST_IF.match(clause) or Assistant._calls_now(clause):
            return False
        if re.match(r"\s*(if|unless|once|only if|in case|whenever|when|as soon as|until|till|after|wait until|wait till)\b|"
                    r"\s*(如果|要是|假如|万一|等)", clause, re.I):
            return not re.search(r"\b(call|phone|ring|text|contact)\b(?!\s+(you|u)\b)|(给|打给).{0,4}" + FAMILY, clause,
                                 re.I) or not after_call
        return bool(TIME_ONLY.fullmatch(bare))

    @staticmethod
    def _same_one(call, other):
        """Whether a no to coming is said of the one called: "her", "them", no one named, or the same kind of staff."""
        if re.search(FAMILY, other, re.I) and not STAFF_WORD.search(other):
            return False
        named, called = Assistant._kinds_named(other), Assistant._kinds_named(call)
        if named & called:
            # "Call the night nurse now and tell the day nurse not to come": two nurses (review P3FC)
            ours, theirs = STAFF_MARK.findall(U.clean(call)), STAFF_MARK.findall(U.clean(other))
            if ours and theirs and set(ours).isdisjoint(theirs):
                return False
        if not named:
            return True   # "tell her not to come"
        if not called:
            return False   # "go ahead with the call, and don't call the doctor": the doctor is another one (P3FA)
        return bool(named & called) or "staff" in named | called

    @staticmethod
    def _calls_now(clause):
        """One clause after a cancel that asks for staff now: not a call of family, one for later or on a condition, one
        telling them not to come, nor one for an errand (reviews P3EX-P3EZ)."""
        bare = U.clean(clause)
        if not bare.strip() or (WAIT_OTHER.search(bare) and not STAFF_WORD.search(bare)) or CALL_LATER.search(clause):
            return False
        if NOT_COMING.search(clause) or ERRAND_CALL.search(bare) or CALL_IF.search(clause):
            return False   # "go ahead and tell the nurse not to come", "...get someone to open the curtains" (review P3EY)
        if CALL_PURPOSE.search(clause):
            return False   # "Call the nurse about my appointment.", "...to bring me some water." (review P3FA)
        if (STAFF_NOW.search(clause) and not NEG_CALL.search(clause)
                and not re.search(r"\b(don't|do not|doesn't|didn't|no need|not|never)\b|n't\b", clause, re.I)):
            return True   # "Please have the nurse come now.", "I need to see a nurse now." (review P3FA)
        return bool((Assistant._one_answer(clause).kind == U.HELP and STAFF_WORD.search(clause))
                    or (CALL_AFTER_ALL.search(bare) and not NEG_CALL.search(clause)))

    @staticmethod
    def _cancel_said(piece, asked_for=""):
        """A piece of what was said on cancelling the call: "cancel", "keep", or None. A cancel of a call of family
        ("cancel the call to my mom", "cancel calling my daughter") is not of this one; one because of family is
        ("cancel the call because my daughter is here": review P3EV), nor is one to "Mom" (review P3EW). One for later
        ("Cancel the call once the nurse arrives.") is "later". A call with someone is another call ("End my call with the
        doctor."), as is one of staff other than those asked for ("Call the nurse. Cancel the call to the doctor.": review
        P3EX)."""
        zh = CANCEL_ZH.fullmatch(re.sub(r"[\s,.;!?，。；！？、]+", "", piece))
        if zh:
            return "keep" if zh.group("neg") else "cancel"
        if CANCEL_ZH_LATER.search(piece):
            return "later"
        for found in CANCEL.finditer(piece):
            rest = piece[found.end():]
            if re.match(r"('s|s'|')", rest):
                continue   # "Cancel the nurse's appointment." (review P3EW)
            if re.match(r"\s*((to|for|with)\s+)?((my|her|his|our|your|the|a)\s+)?" + FAMILY, rest, re.I) and not STAFF_WORD.search(rest):
                continue
            if (re.match(r"\s*(to|for|about|with|from|regarding)\b(?!\s+(now|the moment|today|tonight|a bit|a while|help)\b)",
                         rest, re.I) and not STAFF_WORD.search(rest) and not re.search(r"\bhelp\b", rest, re.I)):
                continue   # "Cancel the call for my appointment.": that call, not this one (review P3EW)
            if re.match(r"\s*(with|from)\b", rest, re.I):
                continue   # "End my call with the doctor.", "Stop my call with the doctor." (review P3EX)
            named, asked = Assistant._kinds_named(rest), Assistant._kinds_named(asked_for)
            if re.match(r"\s*(about|regarding|concerning)\b", rest, re.I) and not (
                    STAFF_WORD.search(rest) and not re.search(r"\b(appointment|visit|schedule|bill|prescription|meeting|class)\b",
                                                              rest, re.I)
                    and not (named and asked and not (named & asked) and "staff" not in named | asked)):
                continue   # "...about my appointment with the doctor", "Call the nurse. Cancel the call regarding the doctor
                # you were about to send." (P3FB); "regarding the nurse you were about to send" is this one
            if re.match(r"\s*(to|for|about|regarding|concerning)\b.*\b(appointment|visit|schedule|bill|prescription|meeting|class)\b",
                        rest, re.I):
                continue   # "Don't cancel the call to my doctor about tomorrow's appointment." (review P3FB)
            if re.match(r"\s*(to|for)\b", rest, re.I) and named and asked and not (named & asked) and "staff" not in named | asked:
                continue   # "Call the nurse. Cancel the call to the doctor." (review P3EX)
            if re.match(r"\s*(i|we|you)\s+(placed|made|put in|set up|booked|scheduled)\b", rest, re.I) and not (
                    named and asked and named & asked):
                continue   # "Don't cancel the call I placed to the doctor." (review P3FC)
            if CANCEL_NOT.search(piece[:found.start()]):
                return "keep"
            return "later" if CANCEL_LATER.match(rest) else "cancel"
        return None

    @staticmethod
    def _kinds_named(text):
        return {kind for kind, pattern in STAFF_KINDS if pattern.search(text or "")}

    @staticmethod
    def _puts_off(part, asked_for=""):
        """Whether a sentence after a yes puts the call off now: a wait asked or said of it, not one said not to be made
        nor one of someone else's call; or waiting for someone to come before it (reviews P3EO, P3EP). Not ready for
        someone other than the one asked for is none (review P3EU); who was only talked of is not asked for ("医生刚走。
        我还没准备好叫护士。": review P3EV)."""
        text = (part or "").replace("’", "'")   # "I’m not quite ready." (review P3ES)
        marks = ",.;!?，。；！？、"
        for pattern in (WAIT_FOR, WAIT_READY, WAIT_SAID):
            for found in pattern.finditer(text):
                # judged in the piece it was said in, marks kept: "I'm not quite ready, wait a minute." waits, "Don't wait
                # for my daughter to arrive, wait for my son to come." waits for the son (review P3ER)
                start = max(text.rfind(mark, 0, found.start()) for mark in marks) + 1
                ends = [at for at in (text.find(mark, found.end()) for mark in marks) if at >= 0]
                piece = text[start:min(ends) if ends else len(text)]
                # "No, don't call yet" is a wait with its "not" in it; "Don't hold off" is none
                if not found.group().lower().startswith("call") and WAIT_NOT.search(text[start:found.start()]):
                    continue
                if pattern is WAIT_SAID and WAIT_OTHER.search(piece):
                    continue   # "现在给我女儿打电话还太早": that call is put off, not this one
                if pattern is WAIT_READY:
                    named, asked = Assistant._kinds_named(found.group()), Assistant._kinds_named(asked_for)
                    if named and asked and not (named & asked) and "staff" not in named | asked:
                        continue   # "叫护士吧。我还没准备好叫医生。": the nurse is still told (review P3EU)
                return True
        return False

    @staticmethod
    def _held(part):
        """A sentence that only takes the call back or puts it off, its pieces said together ("No, don't bother.",
        "No, wait.", "先等一下吧", "算了吧"): FINE, or "wait", as its last piece says; None for anything else. Asked
        ("算了？") it is neither (reviews P3DM, P3DN)."""
        core = Assistant._without_lead(part)
        cut = re.split(r"([，,。！？!?；;.]+)", core)
        kinds = []
        for piece, end in zip(cut[::2], cut[1::2] + [""]):
            bare = U.clean(piece)
            if not bare:
                continue
            base = HELD_TAIL.sub("", bare).strip() or bare
            if POLITE_TAG.match(base) or POLITE_TAG.match(bare):
                continue   # "谢谢", "please", "好吗？" beside it ("算了，谢谢。", "先等等，好吗？": review P3DN)
            if re.search(r"[?？]", end) or re.search(r"吗|[么麼]$", bare):
                return None
            if PUT_OFF.match(base) or PUT_OFF.match(bare):
                kinds.append("wait")
            elif TAKEN_BACK.match(base) or TAKEN_BACK.match(bare):
                kinds.append(U.FINE)
            elif not U.asked(piece) and Assistant._one_answer(piece).kind == U.FINE:
                kinds.append(U.FINE)
            else:
                return None
        return kinds[-1] if kinds else None   # "No, wait." waits; "Wait, don't call the staff." takes it back

    @staticmethod
    def _read_as_before(said):
        """An answer read as the installed Hub reads it: with an emergency number, a cry for help or a drill in it
        (AS_BEFORE), or words told of, not said now (TOLD_OF, or a sentence ending in someone else's "said")."""
        said = said or ""
        if AS_BEFORE.search(said) or TOLD_OF.search(said) or QUOTE_AFTER.search(U.clean(said)):
            return True
        pieces = [piece for piece in U.CLAUSE_BREAK.split(said) if piece.strip()]
        if TIME_BEFORE.search(said) and not any(STILL_DOWN.search(U.clean(piece)) for piece in pieces):
            if any(Assistant._one_answer(piece).kind == U.FINE or (U.FINE_WORDS.search(U.clean(piece)) and not U.asked(piece))
                   for piece in pieces) and not any(
                    Assistant._unwell(piece) and not TIME_BEFORE.search(piece) for piece in pieces):
                return True   # "I fell an hour ago. I'm fine now.", "我一小时前摔倒了，现在没事，不用叫护士。"
        marked = PIECE_MARKED.findall(said)   # with the mark that ends each: "我没事？" is asked (128 combinations)
        falls = [n for n, piece in enumerate(marked) if U.FALLEN.search(U.clean(piece))]
        if falls and any(FINE_NOW.search(U.clean(piece)) and not U.asked(piece) and not TIME_BEFORE.search(piece)
                         for piece in marked[falls[-1] + 1:]) and not any(Assistant._danger_now(piece) for piece in marked):
            return True   # "I fell last Friday. I'm fine now.", "I fell before breakfast. I'm fine now" (review P3EA)
        return any(Assistant._words_of_others(part) for part in U.clauses(said, as_said=True, full_stops=True))

    @staticmethod
    def _without_how_they_are(part):
        """A sentence with a question about how they are at its end, after a comma, without it ("我不用叫人，我还好吗？"
        is "我不用叫人，"): the question answers nothing about calling staff (review P3EE)."""
        pieces = PIECE_MARKED.findall(part or "")
        while len(pieces) > 1 and Assistant._asks_how_they_are(pieces[-1]):
            pieces.pop()
        return "".join(pieces) if pieces else part

    @staticmethod
    def _asks_how_they_are(part):
        """A question about how they are themselves ("I'm okay?", "我没事吧？", "我还好吗？"), not a no asked back ("不用？",
        "No?") nor a call refused: it answers nothing about calling staff."""
        bare = U.clean(part)
        return U.asked(part) and bool(SELF_ONLY.fullmatch(bare))

    @staticmethod
    def _danger_now(piece):
        """Danger said now: still down, not able to get up, or feeling unwell, of no time before; a fall said on its own
        ("I fell last Friday") is not, since a fine said now may follow it."""
        bare = U.clean(piece)
        if STILL_DOWN.search(bare):
            return True
        if TIME_BEFORE.search(piece) or not Assistant._unwell(piece):
            return False
        rest = U.FALLEN.sub(" ", bare).strip()
        return not U.FALLEN.search(bare) or (bool(rest) and Assistant._unwell(rest))

    @staticmethod
    def _as_before(said):
        """The answer to "shall I call the staff?" as the installed Hub (8b9055b) reads it, all of it at once: yes, or
        nothing but distress, is HELP; fine or no is FINE; anything else is no answer, and it still waits (source
        "as_before"), by the installed Hub's own rules (understand_before). Used for an answer with an emergency number,
        a cry for help or a drill in it, or words told of (_read_as_before)."""
        if UB.CONFIRM_YES.match(UB.clean(said)) or UB.distress_only(said):
            return U.Meaning(U.HELP, source="as_before")
        if UB.by_rules(said, asking=True).kind == UB.FINE or UB.denies(UB.clean(said)):
            return U.Meaning(U.FINE, source="as_before")
        return U.Meaning(U.NONE, source="as_before")

    @staticmethod
    def _yes_said_last(part):
        """A sentence ending in a plain yes after a comma ("不用，还是叫吧", "No, yes please"): the yes is a sentence of its
        own, so it is the last word (review P3DL). Anything else stays whole: "快来，吃饭了" is no call."""
        head, sep, tail = max(part.rpartition(","), part.rpartition("，"), key=lambda cut: len(cut[0]))
        bare = U.clean(tail)
        asks = (U.CONFIRM_YES.match(bare) and not U.POLITE_YES.match(bare)) or (
            STAFF_ASKED.search(tail) and not NEG_CALL.search(tail))   # "Don't call my son, call the staff." (review P3DQ)
        asks = asks and (U.CONFIRM_YES.match(bare) or Assistant._asks_someone(tail)) and not LATER.match(head + sep)
        if sep and head.strip() and asks:
            return [head + sep, tail]
        return [part]

    @staticmethod
    def _cannot_wait(said, whole=None):
        """A fall, feeling unwell in its own words, an emergency number, or a cry for help ("救命", "我好痛", "I fell.",
        "Call 911, someone please.", "我头有点晕，不用叫人"): staff are told, however the rest of the answer goes. Only
        asking for someone to be called ("请叫护士", "Please call the staff", "Call my doctor", "快叫人") is a yes, which
        a later no takes back (reviews P3DL-P3DN)."""
        if Assistant._emergency_called(said):
            return True
        if Assistant._cry(whole or said):
            return True   # "I need help, don't call my daughter."; the whole answer, every sentence of it (reviews P3DR, P3DT)
        if CRY.fullmatch(U.clean(said)):
            return False   # "Help me." then "Open the curtains.": the help is the errand (review P3DT)
        if U.call_level(STAFF_ASKED.sub(" ", said)) == "tell":
            return True
        return any(Assistant._unwell(piece) for piece in U.CLAUSE_BREAK.split(said) if piece.strip())

    @staticmethod
    def _emergency_called(said):
        """An emergency number or an ambulance asked for (EMERGENCY_START), with no "don't" left open before it across a
        pause (NEG_OPEN): "Call 911, don't call my son.", "Don't call my son, call 911.", "打120，别叫我儿子。" are;
        "Don't call 911.", "Don't, please, call 911.", "Don't get someone to call 911.", "I'm in room 112." are not
        (reviews P3DN-P3DQ)."""
        text = CALL_COMMA.sub(r"\1 ", (said or "").replace("’", "'").lower())
        for sentence in re.split(r"[.!?;。！？；]+", text):
            # each thing asked for in turn: "turn it off and call 911" (review P3DT)
            cut = re.split(r"(\s*[,，、:：]\s*|\s+(?:and then|and|then)\s+|然后)", sentence)
            pieces, joins = cut[::2], [""] + cut[1::2]
            if any(A_DRILL.fullmatch(piece.strip()) for piece in pieces):
                continue   # "这是演练，打120。" (review P3DT)
            for n, piece in enumerate(pieces):
                asked_for = ASKING_PREFIX.sub("", piece.strip())
                found = EMERGENCY_START.match(asked_for)
                if not found or LINE_AFTER.search(asked_for[found.end():]):
                    continue   # "打110那边的分机。" (review P3DU)
                if Assistant._left_open(pieces[:n]) or Assistant._quoted(pieces[:n]):
                    continue
                if n and not re.search(r"[,，、:：]", joins[n]) and NO_BEFORE_AND.search(pieces[n - 1]) \
                        and not CALM.search(pieces[n - 1]):
                    continue   # "Don't go and call 911.": one no for both (review P3DU)
                return True
        return False

    @staticmethod
    def _left_open(before):
        """Whether the pieces said before a call, back over words only said to stress it, end in a no left open."""
        for piece in reversed(before):
            piece = piece.strip()
            if Assistant._aside(piece):
                continue
            return bool(NEG_OPEN.search(piece)) and not CALM.search(piece)
        return False

    @staticmethod
    def _aside(piece):
        """Words only said to stress what stands around them, or a short aside with no no and no call in it
        ("actually", "on my behalf", "my dear": review P3DR)."""
        return not piece or bool(PAREN_WORDS.fullmatch(piece)) or (
            bool(ASIDE.fullmatch(piece)) and not NO_IN_ASIDE.search(piece) and not QUOTE_END.search(piece))

    @staticmethod
    def _quoted(before):
        """Whether the call is someone else's words told of: the piece before it ends in "said", "喊" and the like, and
        not "I said" ("The TV said, call 911.", "电视里有人喊，打120！"; "I said, call 911!" is asked: review P3DR)."""
        for piece in reversed(before):
            piece = piece.strip()
            if Assistant._aside(piece) and not QUOTE_END.search(piece):
                continue
            return bool(QUOTE_END.search(piece)) and not QUOTE_BY_ME.search(piece)
        return False

    @staticmethod
    def _call_refused(said):
        """Every call in it said not to be made, with none asked for beside it ("别帮我打120。", "不用由你帮我打120。";
        not "Don't call my son, call the staff."): a no to "shall I call the staff?" (review P3DQ)."""
        pieces = [piece for piece in U.CLAUSE_BREAK.split(said) if piece.strip()]
        refused = [piece for piece in pieces if NEG_CALL.search(piece)]
        asked = [piece for piece in pieces if piece not in refused and (
            STAFF_ASKED.search(piece) or U.CONFIRM_YES.match(U.clean(piece)) or U.distress_only(piece))]
        return bool(refused) and not asked

    @staticmethod
    def _only_calls(said):
        """Nothing but a call, said once or again, thanks aside ("有人吗？", "有人吗？谢谢。": review P3DP)."""
        parts = [part for part in U.clauses(said) or [said] if not POLITE_TAG.match(U.clean(part))]
        return bool(parts) and all(U.call_alone(part) for part in parts)

    @staticmethod
    def _words_of_others(sentence):
        """A sentence ending in someone else's "said", "喊" and the like, not "I said", bringing in the next one."""
        bare = U.clean(sentence).strip()
        return bool(QUOTE_END.search(bare)) and not QUOTE_BY_ME.search(bare)

    @staticmethod
    def _asks_someone(said):
        """Someone asked for by name or role, not got by the speaker themselves ("while I get my daughter": review P3DT)."""
        return any(not BY_MYSELF.search(said[:found.start()]) for found in STAFF_ASKED.finditer(said))

    @staticmethod
    def _cry(said):
        """A cry for help ("帮帮我", "I need help"), with nothing beside it but a no to calling someone, thanks, or how they
        are: "I need help, don't call my daughter." is one; "帮帮我，开一下灯。" and "I need help, can you turn on the
        light?" ask for an errand (reviews P3DR, P3DS)."""
        pieces = [piece for piece in U.CLAUSE_BREAK.split(said) if piece.strip()]
        if not any(CRY.fullmatch(U.clean(piece)) for piece in pieces):
            return False
        return all(CRY.fullmatch(U.clean(piece)) or NEG_CALL.search(piece) or POLITE_TAG.match(U.clean(piece))
                   or Assistant._unwell(piece) or WHERE_I_AM.fullmatch(U.clean(piece)) or TAKEN_BACK.match(U.clean(piece))
                   or U.CONFIRM_YES.match(U.clean(piece)) or Assistant._asks_someone(piece)
                   or Assistant._plain_no(piece) for piece in pieces)

    @staticmethod
    def _plain_no(piece):
        """A no or fine said on its own, with nothing else asked for in it ("不用了", "No thanks")."""
        bare = U.clean(piece)
        return bool(U.NO_WORDS.match(bare) or U.FINE_WORDS.fullmatch(bare) or U.by_rules(piece, asking=True).kind == U.FINE)

    @staticmethod
    def _unwell(piece):
        """A fall, or feeling unwell, in words of its own: what is left once the words for calling someone, which any
        favour uses, are taken out ("please" left of "please call the staff" is no distress: review P3DM)."""
        bare = U.clean(piece)
        if NOT_FELT.search(bare):   # what is said not to be felt is left out; a fall or another feeling beside it still counts
            piece = bare = NOT_FELT.sub(" ", bare).strip()
            if not bare:
                return False
        if U.FALLEN.search(bare) and U.by_rules(piece, asking=True).kind == U.HELP:
            return True
        rest = U.GENERIC_HELP.sub(" ", STAFF_ASKED.sub(" ", U.CALLS.sub(" ", bare))).strip()
        return bool(rest) and U.by_rules(rest).kind == U.HELP

    @staticmethod
    def _without_lead(said):
        """A sentence without the "ok", "well" or "嗯，" it begins with ("Okay, please call the staff.": review P3DM)."""
        return LEAD.sub("", said).strip() or said

    @staticmethod
    def _asked_back(said):
        """A no, or fine, asked back ("不用？", "我没事吧", "No?"): no answer to "shall I call the staff?" (review P3DJ)."""
        bare = U.clean(said)
        return U.asked(said) and bool(U.FINE_WORDS.search(bare) or U.NO_WORDS.match(bare) or U.denies(bare))

    @staticmethod
    def _one_answer(said):
        """One sentence answering "shall I call the staff?": yes, asking for staff, or nothing but distress, is HELP;
        fine, no, or taking it back ("算了", "Actually, no.") is FINE; anything else is no answer, and it still waits.
        Ordinary talk with a help word in it was a yes ("快来，吃饭了" after "有人吗？", and after "不需要" too: review of
        6f366f7)."""
        core = Assistant._without_lead(said)
        bare = U.clean(core)
        if TAKEN_BACK.match(bare) and not U.asked(core.replace("算了吧", "算了")):
            return U.Meaning(U.FINE)   # "算了", "算了吧", "Actually, no.", "never mind", not asked (review P3DM)
        if Assistant._call_refused(core) and not U.asked(said):
            return U.Meaning(U.FINE)   # "别帮我打120。": the call said not to be made (review P3DQ)
        if LATER.match(core):
            return U.Meaning(U.NONE)   # "When I ask, please call the nurse.": not now (review P3DU)
        if STAFF_ASKED.search(core) and not Assistant._asks_someone(core) and not U.CONFIRM_YES.match(bare):
            return U.Meaning(U.NONE)   # "I'll call the nurse myself.": no yes to calling staff (review P3DT)
        if Assistant._asks_someone(core) and not NEG_CALL.search(core) and not U.asked(said) and URGED.search(core):
            return U.Meaning(U.HELP)   # "Don't wait to get a nurse.", "别犹豫，叫护士。" (review P3DS)
        if U.CONFIRM_YES.match(bare) or U.distress_only(core):
            return U.Meaning(U.HELP)
        if U.FALLEN.search(U.clean(said)) and U.by_rules(said, asking=True).kind == U.HELP:
            return U.Meaning(U.HELP)   # a fall said outright, whatever came before it ("No? I fell.": review P3DI)
        if U.asked(said):
            return U.Meaning(U.NONE)   # "不用？", "No?": asked back, no answer yet (review P3DI)
        if U.by_rules(core, asking=True).kind == U.FINE or U.denies(bare):
            return U.Meaning(U.FINE)
        return U.Meaning(U.NONE)

    def _refused(self):
        self.confirming_ms = self.confirm_pending = None
        self.refused_ms = self._clock

    async def _care_answer(self, said, text, lang, reply_lang, woke, now):
        """What was said while the Hub asks after someone (or has called staff): an answer, which needs no name."""
        confirming = self.confirming_ms is not None and now - self.confirming_ms < CONFIRM_MS
        verdict = self._yes_or_no(said) if confirming and not self.alarm else None
        if verdict is not None and verdict.kind == U.HELP:
            # yes to "shall I call the staff?", asked because the model heard a call: "好", "嗯", "叫吧", as after one
            # said to nobody, not only the question's narrower yes (review of P3CO)
            meaning = U.Meaning(U.HELP)
            self._note(meaning, text, lang, woke)
            self._call_for_help(reply_lang)
            return meaning
        meaning = U.by_rules(said, asking=True)
        held = verdict is not None and verdict.source in ("taken_back", "wait")
        if verdict is not None and verdict.source != "as_before" and verdict.kind != U.HELP and meaning.kind == U.HELP \
                and not Assistant._only_calls(said):
            # no yes to "shall I call the staff?": the call asked for, taken back, put off or asked back ("Call the staff.
            # No.", "Please call the staff. Wait.", "Yes please. No?"), or said not to be made ("Don't call 911."), with
            # nothing of a fall, feeling unwell or a cry for help in it (that is HELP above): staff are not told, and how
            # they are is asked again (reviews P3DM, P3DO). A call and nothing else ("有人吗？"), from someone who may be
            # down, still calls them, as before.
            if verdict.kind == U.FINE:
                self._refused()
            meaning, held = U.Meaning(U.UNCLEAR), True   # nor is the model asked to hear it again (review P3DO)
        elif verdict is not None and verdict.kind == U.FINE and verdict.source != "as_before" \
                and meaning.kind in (U.UNCLEAR, U.NONE) and UB.by_rules(said, asking=True).kind == UB.FINE:
            # a no to "shall I call the staff?" that the installed Hub heard as fine ends the concern, and with it the
            # question, as there: "我没问题吧？不用。", "I'm okay? Don't call my nurse." left both open, and the "好的。"
            # after them told staff (review P3EB). Anything else it heard as unclear stays as it was there ("I'm not sure
            # I'm okay. Don't call anyone yet.", "I'm okay but my legs feel weak.": reviews P3EC, P3ED)
            self._refused()
            meaning = U.Meaning(U.FINE)
        if meaning.kind == U.UNCLEAR and not held and said:
            # a clear answer with a question after it about how they are themselves ("No need to call anyone. I'm okay?",
            # "不用叫人。我没事吧？"): the question takes back nothing, as in the yes or no (review P3EF), and the answer is
            # heard without it. The installed Hub took the English ones as fine, and asked again after the Chinese
            # (11/29, "有些简单问题也听不懂"). The question alone ("I'm okay?") is no answer, as before
            kept = [Assistant._without_how_they_are(part) for part in U.clauses(said, as_said=True, full_stops=True)
                    if not Assistant._asks_how_they_are(part)]
            rest = " ".join(part for part in kept if part.strip())
            if rest and U.clean(rest) != U.clean(said) and U.by_rules(rest, asking=True).kind == U.FINE:
                if confirming:
                    self._refused()
                meaning = U.Meaning(U.FINE)
        by_rules = meaning.kind
        looked = self.looked
        if meaning.kind in (U.UNCLEAR, U.NONE) and self.voice["understand_with_llm"] and said and not held:
            # (a call asked for, then taken back or put off, with nothing of a fall or feeling unwell in it, is settled:
            # the model is not asked to hear it again: review P3DN)
            better = await self.act.llm(said, True)
            if better is not None and better.kind == U.FINE:
                # Never "fine" from the model: what the rules cannot place as fine is asked about again. Beside "fine" it
                # took "还行，就是腿有点软，使不上劲" (twelfth and thirteenth reviews); the model may only find a call.
                better = None
            if better is not None and better.kind not in (U.NONE,):
                meaning = better
        retired = getattr(self.act, "retired", None)
        model_help = meaning.kind == U.HELP and by_rules != U.HELP
        # in the alarm: staff told of someone here, the alarm sounding or not (its sound only says whether it plays: review
        # of P3CT, a silent rehearsal's alarm beside a question had the call asked about, and never told)
        alerting = self.alarm or any(stage == "alert" for stage in self.concerns.values())
        if model_help and self.looked != looked:
            # Someone looked (They are OK), they said they are fine, or watching was switched off while the model
            # thought: its call was an answer to a question that is over, and nothing is told or asked from it, with
            # nobody saying anything since (review of P3CQ: a new alarm). What is said after is heard as any is. An
            # alarm meanwhile is no answer: the call goes on as before it (review of P3CR).
            dropped = U.Meaning(U.NONE, source="llm_after_look")
            self._note(dropped, text, lang, woke)
            return dropped
        if model_help and not alerting and not self.concerns and not (callable(retired) and retired() is True):
            # the concern ended of itself (up, moving) while the model thought, and nothing else is open: getting up takes
            # back no call, so it is asked whether to call staff, as for one said to nobody, not told at once (review of
            # P3CQ). An alarm still open, its sound off or not, is not that: the call goes to staff (review of P3CS)
            asked = U.Meaning(U.UNCLEAR, source="llm_help")
            self._note(asked, text, lang, woke)
            self.unprompted_ms, self.confirm_pending, self.confirming_ms = now, True, None
            self._say_pieces([("confirm_help", None)], reply_lang)
            return asked
        if (model_help and not alerting and self.asking
                and self.asks < self.voice["max_asks"] and not (callable(retired) and retired() is True)):
            # Only the model heard a call in it: asked whether to call staff, as for one said to nobody (confirm_help),
            # not told at once. "那我要走腿。", said to someone else in the room, raised the alarm (11/27). A call is never
            # let go this way: the next question is that one, after the one being said now, or once they stop speaking,
            # or as soon as the concern ends (_settle); unanswered, the Hub tells staff when the question's own wait is
            # over (care.py). With no question left to ask, or none that can be asked here any more (the speaker moved
            # on: act.retired), it tells them, as before.
            asked = U.Meaning(U.UNCLEAR, source="llm_help")
            self._note(asked, text, lang, woke)
            # a new one: its yes is waited for once its own question is said, not by an earlier one's time, which left the
            # concern's end thinking it said already (review of P3CP)
            self.confirm_in_question, self.confirming_ms = True, None
            if self.question_ms is not None:
                return asked   # said before the question now being said: asked after it (_ask)
            if not self._quiet(now) or self._reminding(now):
                self.asked_ms = now - ANSWER_WAIT_MS   # asked as soon as they stop speaking
            else:
                self._ask(now)
            return asked
        self._note(meaning, text, lang, woke)
        if meaning.kind == U.HELP:
            self._call_for_help(reply_lang, again=U.by_rules(said).kind == U.HELP)
            return meaning
        return self._answer(meaning, reply_lang, now)

    async def _command(self, clause, lang, reply_lang, now, epoch=None, woke=True, goodbyes=None, back_cancelled=False):
        """One sentence said to it while awake. Returns its meaning, what to say back as (reply key, own words), and
        whether nothing after it should be done."""
        meaning = U.by_rules(clause)
        thought = None
        # Until sent away, what follows its name without it may be said to someone else: the model is told so, and
        # nothing is said to what was not for it, nor "let me think" first (the user, 11/30 evening)
        unnamed = not woke and self._until_bye()
        if meaning.kind in (U.UNCLEAR, U.NONE):
            job = asyncio.ensure_future(self.act.think(clause, lang, named=False) if unnamed else self.act.think(clause, lang))
            # After its name it says "let me think" soon; in what follows, which may be said to someone else, it waits
            # longer first, or a slow model has it say "let me think" and then nothing (11/20)
            done, _ = await asyncio.wait({job}, timeout=THINK_FILLER_S * (1 if woke else 2))
            quiet = ((epoch is not None and self.interrupts != epoch) or (goodbyes is not None and self.goodbyes != goodbyes)
                     or self.asking or self.alarm or bool(self.concerns))
            if not done and self.thinking is None and not quiet and not unnamed:
                self.thinking = said = asyncio.Event()
                self.act.say("thinking", reply_lang, then=said.set)
            thought = await job
            if thought is not None:
                kind = {"light": U.LIGHT, "help": U.HELP, "stop": U.STOP, "room": "room", "volume": "volume",
                        "chat": "chat", "others": U.OTHERS, "bye": U.DISMISS}.get(thought["intent"], U.UNCLEAR)
                meaning = U.Meaning(kind, thought["light"] if kind == U.LIGHT else {}, source="brain",
                                    volume=thought.get("volume"))
        if meaning.kind == U.HELP and meaning.source == "rules" and not U.explicit_help(clause):
            # A call only by words said for any favour ("帮我查一下天气", "Can you help me set a timer?"), or beside
            # ordinary talk ("救命，太好笑了"): asked about first, as the model's are; they told staff at once (review of
            # 11/23, B-012)
            meaning = U.Meaning(U.HELP, source="generic")
        if meaning.kind == U.HELP and meaning.source in ("brain", "unwell", "generic"):
            # Only the model heard a call for help in it: ask before telling staff (11/19, "what can you do for me?")
            self.confirm_pending = True
            return meaning, ("confirm_help", None), True
        if meaning.kind == U.HELP:
            self.act.spoken("help")
            self._answered()
            return meaning, ("help", None), True
        own = thought["say"] if thought and thought.get("say") else None
        if meaning.kind == U.OTHERS and not woke:
            return meaning, None, False   # said to someone else in the room, after the name: no answer
        if meaning.kind == U.OTHERS:
            meaning = U.Meaning("chat", source="brain")   # said with its name, it was meant for it after all
        if meaning.kind == U.LIGHT and meaning.light.get("back") and back_cancelled:
            # taken back later in what was said: not made, and anything else said of the light beside it is ("把灯换回去，
            # 然后调暗一点。算了，颜色保持这样。" dims it: review P3EP)
            # heard again without it: what else was said is answered ("... What time is it?")
            meaning = U.by_rules(U.LIGHT_BACK.sub(" ", clause))
        if meaning.kind == U.LIGHT and self.voice["light_control"]:
            shown = self.act.lights(meaning.light)
            # None: a change back with nothing to go back to (review P3EG)
            piece = ("ok", own) if shown else ("light_none", None) if shown is None else ("lights_away", None)
        elif meaning.kind == "room":
            self.act.room(thought["room"])
            piece = ("ok", own)
        elif meaning.kind == U.VOLUME and meaning.volume in ("up", "down"):
            self.act.volume(meaning.volume)
            piece = ("ok", own)
        elif meaning.kind == U.STOP:
            if not (self.asking or self.alarm):   # the question or the alarm that came meanwhile is not cut off
                self.act.stop()
            piece = None
        elif meaning.kind == U.DISMISS:
            if not (self.asking or self.alarm):
                self.act.stop()
            piece = ("bye", None)
        elif meaning.kind == U.ABILITIES:
            piece = ("abilities", None)
        elif meaning.kind in (U.TIME, U.DATE):
            piece = ("custom", replies.clock(meaning.kind, reply_lang, datetime.now()))
        elif meaning.kind == U.FINE:
            piece = ("ok", None)
        elif own:
            piece = ("custom", own)
        elif unnamed:
            piece = None   # not understood, and maybe not said to it: nothing, rather than "I didn't catch that"
        else:
            piece = ("not_understood", None)
        return meaning, piece, False

    async def _after_thinking(self):
        """An answer waits for "let me think" to be said, rather than cutting it off."""
        said, self.thinking = self.thinking, None
        if said is not None:
            try:
                await asyncio.wait_for(said.wait(), FILLER_WAIT_S)
            except asyncio.TimeoutError:
                pass

    def _say_pieces(self, pieces, lang, listen=True):
        """One reply for everything asked: a single fixed reply as it is, several as one sentence after another.
        listen: it goes on listening once it has said it (not once sent away)."""
        if not pieces:
            return
        asks_to_confirm = any(key == "confirm_help" for key, _ in pieces)
        spoken = " ".join(own or replies.reply(key, lang)[0] for key, own in pieces).strip()
        asks_back = spoken.endswith(("?", "？")) or asks_to_confirm

        def when_said():
            if listen and self.voice.get("listen_after", "always") == "question" and not asks_back:
                # like Siri (the user, 11/30): an answer that asks nothing back ends the conversation; only its name
                # starts the next. Talk around it is not taken as more of it
                self.awake_until = self.keyword_ms = None
            elif listen:
                self._listen_again()
            if asks_to_confirm:
                self.confirm_saying_ms = None
                self._release_later()   # a reply that waited for it
            if asks_to_confirm and self.confirm_pending:
                # the wait for yes or no starts once it has been asked (sixth review), and only then: one never said
                # left a later "嗯" calling staff (eighth review)
                self.confirm_pending = None
                self.confirming_ms = self._clock
        if len(pieces) == 1:
            key, own = pieces[0]
            self._say(key, lang, text=own, then=when_said)
            return
        words = []
        for key, own in pieces:
            said = own or replies.reply(key, lang)[0]
            if not words or words[-1] != said:
                words.append(said)
        self._say("custom", lang, text=" ".join(words), then=when_said, parts=pieces)

    def barge(self, now, stop=False):
        """The wake word, heard while it was talking: it stops at once and listens. Not while it asks after someone: the
        question would be cut off and never asked again (third review); answers need no name. During the alarm,
        "别说了" (stop) quiets the siren, as "别响了" does, and staff still come: the microphone only hears the spotter
        while the speaker plays."""
        if not self.voice["enabled"]:
            return
        if self.asking or self.alarm:
            self.keyword_ms = None
            if self.alarm and stop:
                self._quieted()
            return
        self._interrupt()
        self.act.stop()
        self.keyword_ms = None
        self.voices = []   # nobody's voice is known: this conversation is not filtered by voice
        self.awake_until = self._awake_from(now)

    def _answer(self, meaning, lang, now):
        if self.question_ms is not None and meaning.kind != U.HELP:
            # The question is being said and the microphone is off while it plays: this was said before it began, and
            # answers nothing. Taken as an answer it cut the question off, or used up its asking again (fourteenth review).
            return meaning
        if meaning.kind == U.FINE:
            # An answer: the Hub ends every question and alarm in the room (Hub._end_concerns, 11/27), and the alarm here
            # with them (care, _settle), so whether there was one is taken first
            was_alarm = self.alarm
            # a "shall I call the staff?" waiting for its answer has it: no, and not asked again once the concern ends
            self.confirm_in_question, self.confirming_ms, self.confirm_pending = False, None, None
            notes = self.act.spoken("fine")
            ended = [detail for kind, detail in notes if kind == "care.cleared"]
            if self.alarm:
                key = "fine_told"   # an alarm still open: never "glad you're okay" over it (seventh review)
            elif was_alarm:
                key = "fine_stopped"   # the alarm it ended, said so: not "glad you're okay" as if none had sounded
            elif any(detail.get("floor") and not detail.get("lost") for detail in ended):
                key = "fine_floor"   # still read as on the floor: asked again in a few minutes (care.FINE_HOLD_MS)
            else:
                key = "fine"
            self._answered()
            self.calls_until = now + CALLS_AFTER_FINE_MS
            siren = self._siren if self.alarm and not self.siren_on else None

            def said():
                # The window for a call without its name runs from when the reply was said: held while the television
                # talked, it had closed before then (fifteenth review)
                self.calls_until = max(self.calls_until or 0, self._clock + CALLS_AFTER_FINE_MS)
                if siren:
                    siren()   # said over "staff are told" before the siren began, it starts the siren when done (sixth review)
            self._say(key, lang, patient=True, then=said)
        elif meaning.kind == U.STOP and self.alarm:
            # quiet, but staff are still on their way. Before the siren has sounded the sentence may be older than
            # "told", or the television's: it stops what is said, and the siren still comes (ninth review)
            self._quieted()
        elif meaning.kind == U.LIGHT and self.voice["light_control"]:
            self.act.lights(meaning.light)
        elif not self._loud(now) and self.asking and self.asks < self.voice["max_asks"]:
            # never a question once the concern has ended, or with asking turned off (sixth review), nor over someone
            # still speaking: then it is asked as soon as they stop (seventh review)
            if not self._quiet(now) or self._reminding(now):
                # asked again once they have stopped (an answer cut at a pause has more to come: thirteenth review), or
                # "told" has been heard
                self.asked_ms = now - ANSWER_WAIT_MS
            else:
                self._ask(now)
        return meaning

    async def _call_in(self, said):
        """A call in what was said, heard as an answer would be (so "I feel unwell" counts), the model asked about what
        the rules cannot place; or None."""
        meaning = U.by_rules(said, asking=True)
        if meaning.kind == U.HELP:
            return meaning
        if self.voice["understand_with_llm"] and meaning.kind in (U.UNCLEAR, U.NONE):
            better = await self.act.llm(said, True)
            if better is not None and better.kind == U.HELP:
                return better
        return None

    @staticmethod
    def _call_after_fine(said):
        """A call or feeling unwell as ordinary talk, or taking back "I'm fine" ("我说没事是骗你的", "其实还是叫一下吧":
        ninth review)."""
        clean = U.clean(said)
        if U.RETRACT.search(clean):
            return U.Meaning(U.HELP)
        # what each clause says did not happen taken out first: "他不是没有反应" told staff (review 13)
        said_now = " ".join(U.unsaid(part) for part in U.CLAUSE_BREAK.split(said) if part.strip())
        # "come here" alone is the television's as often as theirs: with nothing of them in it, what may be a call is
        # asked about as any is, not told (review of 11/23, B-069: "快来看" told staff at once)
        come = U.ANSWER_CALLS.search(said_now)
        if come and not U.COME_OVER.fullmatch(come.group(0)):
            return U.Meaning(U.HELP)
        meaning = U.by_rules(said_now)
        return meaning if meaning.kind == U.HELP and not U.only_generic_help(said_now) else None

    async def _model_hears_a_call(self, clause, rules):
        """Whether the model takes what the rules could not place for a call. Asked as ordinary talk, not as an answer to
        "do you need help?", where "是的" reads as one."""
        if not self.voice["understand_with_llm"] or rules.kind not in (U.UNCLEAR, U.NONE):
            return False
        better = await self.act.llm(clause, False)
        return better is not None and better.kind == U.HELP

    async def _may_be_help(self, said, now):
        """Whether what another voice said may be a call for help, or the answer to "shall I call the staff?": then it
        is not let go for the voice (11/20 review). The model is asked about what the rules cannot place."""
        if self.confirming_ms is not None and now - self.confirming_ms < CONFIRM_MS:
            return True
        parts = U.clauses(said) or [said]
        if any(U.by_rules(p).kind == U.HELP or U.by_rules(p, asking=True).kind == U.HELP for p in parts):
            return True
        if self.voice["understand_with_llm"] and any(U.by_rules(p).kind in (U.UNCLEAR, U.NONE) for p in parts):
            better = await self.act.llm(said, False)   # as ordinary talk: asked as an answer, "是的" reads as a call
            return better is not None and better.kind == U.HELP
        return False

    def _someone_else(self, voice):
        """Whether this voice is not the voice of whoever started the conversation. Only clearly different voices count
        (same_voice_min is low): this microphone tells people apart only roughly, and turning the person away who is
        talking to it is worse than answering someone else now and then."""
        if not (self.voice.get("only_waker", True) and voice and self.voices):
            return False
        mean = [sum(column) / len(self.voices) for column in zip(*self.voices)]
        size = math.sqrt(sum(x * x for x in mean)) or 1
        self.voice_match = round(sum(x * y for x, y in zip(mean, voice)) / size, 2)
        return self.voice_match < self.voice.get("same_voice_min", .12)

    def _note(self, meaning, text, lang, woke):
        self.last = {"text": text, "lang": lang, "meaning": meaning.kind, "light": meaning.light, "source": meaning.source,
                     "woke": woke, "t_ms": self._clock}
        self.act.understood(meaning, text, lang, woke)

    def snapshot(self, now):
        left = None if self.awake_until is None else max(0, round((self.awake_until - now) / 1000))
        return {"state": self.state(now), "awake_s": left, "asks": self.asks, "alarm": self.alarm, "last": self.last,
                "voices": len(self.voices), "voice_match": self.voice_match,
                "concerns": len(self.concerns)}
