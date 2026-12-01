"""What a sentence means, in any of the languages the recogniser hears: fine, help, a light command, stop, or nothing.

Rules come first: they are instant and never invent anything. A call for help wins over everything else in the
sentence, since "I'm fine, it just hurts" is not fine. A help word that is negated ("不需要帮忙", "not hurt") is taken
out before the rest is read. With nobody speaking to the assistant only a sentence that is nothing but a call counts
(call_alone), so a television or a joke does not call staff. What the rules cannot place is handed to a local language model when one is set up
(llm.py); what neither can place is "unclear", which the assistant answers by asking again, and which never cancels
anything.
"""
from dataclasses import dataclass, field
import re

FINE, HELP, LIGHT, STOP, YES, NO, UNCLEAR, NONE = "fine", "help", "light", "stop", "yes", "no", "unclear", "none"
ABILITIES, TIME, DATE, VOLUME = "abilities", "time", "date", "volume"
DISMISS = "dismiss"   # the conversation is over: it stops listening until its name is said again
OTHERS = "others"           # said to someone else in the room (the model's view), so not answered
OTHER_VOICE = "other_voice"   # not the voice of whoever started the conversation, so not answered
# A cough, "嗯", "啊": nothing anyone asked for (a cough was taken for a call for help, 11/19)
FILLERS = re.compile(r"(嗯|啊|呃|哦|噢|喔|咳|哈|嘿|哎|唉|诶|欸|喂|呀|uh|um|umm|hmm|mm|oh|ah|eh|huh|ha|hey)+", re.I)
# Its own voice louder or quieter. The model missed "我听不清你说话" now and then (11/20), and these are common; anything
# about the television or music is someone else's volume ("电视声音大一点" in the user's own recording).
# "听不见" alone may be someone's hearing going ("我突然听不见了，好难受"), and "太吵了" the neighbours: only what is
# plainly about its voice counts (11/20 review); the rest goes to the model.
VOLUME_UP = re.compile(r"大声(一)?点|说大声|听不(清|见|到)你|(你的?)?声音(再)?大(一)?点|louder|speak up|can'?t hear you|"
                       r"もっと大きな声|크게 말해|más alto|plus fort|lauter", re.I)
VOLUME_DOWN = re.compile(r"小声(一)?点|(你的?)?声音(再)?小(一)?点|你(说话|的声音|声音)?太(大声|吵|响)|(说话|声音)太(大声|响)|"
                         r"quieter|you('re| are) too loud|(speak|talk) (more )?softly|小さい声|작게 말해|más bajo|moins fort|"
                         r"leiser", re.I)
SOMEONE_ELSES = re.compile(r"电视|音乐|歌|广播|tv|television|music|radio|song", re.I)
TIME_WORDS = re.compile(r"几点|什么时间|现在时间|what time|time is it|何時|몇 시|qué hora|quelle heure|wie spät", re.I)
DATE_WORDS = re.compile(r"几号|几月几|什么日子|今天日期|星期几|礼拜几|周几|what('?s| is) the date|what day|today'?s date|"
                        r"何日|何曜日|며칠|무슨 요일|qué día|quel jour|welcher tag|welches datum", re.I)
# Telling it to go, the whole sentence, with a word of politeness either side (11/20: "退下", "退出"). Never while the
# Hub is asking after someone: "退下" is not "I'm fine".
DISMISS_WORDS = re.compile(
    r"((好了|好的|好|行了|行|可以了|ok|okay|嗯|那|谢谢你?|thanks|thank you)\s*)*(你\s*)?(可以\s*)?(先\s*)?"
    r"(退下|退一下|退下去|推下|退出|退出对话|下去|走|走开|回去|休息|去休息|睡吧|去睡|再见|拜拜|没(有)?(别的|其他|什么)(事|事情)?了|(就|先)这样|不用了|"
    r"bye|bye bye|goodbye|good bye|that'?s all|that'?ll be all|never ?mind|dismissed|go away|go to sleep|you can go|see you|"
    r"that'?s it|さようなら|もういいよ|下がって|잘 가|됐어|그만 가|adiós|eso es todo|au revoir|c'?est tout|tschüss|das wär'?s|"
    # more ways to send it away, now that it listens until sent away (listen_after "until_bye", the user 11/30)
    r"that will be all|that is (all|it)|that'?s everything|nothing else|you may go|you can (leave|rest)|stop listening|"
    r"(you'?re )?dismissed|dismiss)"
    r"(\s*now)?\s*(吧|了|啦|呀|吧你|一下|了吧|一下吧)?\s*((谢谢|谢谢你|thanks|thank you|bye)\s*)*$", re.I)
SENTENCE_END = re.compile(r"[。？！?!；;\n]+")
# "What can you do?" is a question about the assistant, never a call: the model read "What can you do for me?" as one
ABILITY_WORDS = re.compile(r"你(都)?(能|会|可以)(帮我)?(做|干)(些)?(什么|啥)|你有(什么|哪些)(功能|本事)|你能帮(我|上)(什么|啥)|"
                           r"what (else )?can you do|what do you do|what are you able to do|how can you help|"
                           r"何ができ|뭘 할 수 있|무엇을 할 수 있|qué puedes hacer|que (peux|sais)-tu faire|was kannst du", re.I)

# A call for help in a conversation with the assistant.
CALLS = re.compile(r"救命|救救我|救我|快来人|来人(啊|呀|哪)|有人吗|有没有人|帮帮忙|叫救护车|打120|help me|call (an )?ambulance|call 911|call 999|call 112|emergency|"
                   r"助けて|살려|도와주세요|도와줘|socorro|ayuda|au secours|hilfe", re.I)
# With nobody speaking to the assistant, only a sentence that is nothing but a call counts: "help me find the remote" or
# "这个电视剧救命啊太好笑了" is not one.
CALL_ALONE = re.compile(r"((救命|救救我|救我|快来人|来人|快来|有人吗|有没有人|帮帮忙|help|help me|somebody help( me)?|someone help( me)?|please|"
                        r"助けて|살려(주세요)?|도와주세요|socorro|ayuda|au secours|hilfe)\s*(啊|呀|啦|吧|!)?\s*)+", re.I)
# Help words that are negated mean the opposite, and are taken out first.
NEGATED = re.compile(r"不(需要|用|要)(人)?(帮助|帮忙|帮|救|叫人|叫)|不(疼|痛)|没(有)?(受伤|摔(倒|伤)?|事)|"
                     r"(别|不要|(?<!不)小心|差点|差一点|险些)(别)?(滑倒|晕倒|摔倒|摔|跌倒)|"
                     r"(don'?t|do not|doesn'?t) need (any )?help|no help (needed|thanks|required|necessary)|need no help|not hurt|"
                     r"no pain|(doesn'?t|does not) hurt|"
                     r"痛くない|안 아파|no me duele|no necesito (ninguna )?ayuda|pas besoin d'aide|pas mal|keine hilfe|"
                     # a call refused ("Please don't call anyone", "I don't need you to call anyone", "别叫人了"): they
                     # were help words, and told staff just after "I'm fine" (review 14, B-069)
                     r"(别|甭|不必|没必要|用不着|不用再)(去)?(叫|喊|找)(人|护士|医生|大夫|工作人员|家人|救护车|护工)?|"
                     r"((don'?t|do not|doesn'?t|does not) need (you |anyone |anybody |someone )?to |no need (for you )?to |"
                     r"there'?s no need to |(please )?(don'?t|do not|never) |needn'?t |you don'?t (have|need) to )"
                     r"(call|get|ring|phone|fetch|bother|send for|tell|alert)( for)? "
                     r"(anyone|anybody|someone|somebody|help|an ambulance|(the|a|my|any) \w+)", re.I)
# What says the denial after it was not said: "I didn't say don't call anyone", "It's not that I don't need help",
# "不是不疼" keep their words (review 14, B-069)
UNDENIED = re.compile(r"(not that|didn'?t (say|mean)|never said|isn'?t that|i'?m not saying|不是说|并不是|不是|没说|谁说)\s*"
                      r"(i|you|we|that)?\s*$", re.I)


def denials_out(said):
    """A clean sentence with what it says is not needed or did not happen taken out, except a denial itself denied."""
    return NEGATED.sub(lambda m: m.group(0) if UNDENIED.search(said[:m.start()]) else " ", said)


def denies(said):
    """Whether a clean sentence says something is not needed or did not happen, and that is not itself denied."""
    return any(not UNDENIED.search(said[:m.start()]) for m in NEGATED.finditer(said))
HELP_WORDS = re.compile(r"(他|她|人|老人|奶奶|爷爷|姥姥|姥爷|外婆|外公|婆婆|公公|妈|爸|老伴|老公|老婆|老头|老太|孙子|孙女|病人)\S{0,6}"
                        r"(没(有)?反应|叫不醒|醒不过来|不省人事)|叫不醒(我)?(妈|爸|老伴|老公|老婆|奶奶|爷爷|婆婆|公公)|(叫|喊)了?\S{0,8}(都|也)(没(有)?反应|叫不醒|不醒)|"
                        r"怎么(叫|喊)都(叫|喊)?不醒|醒不过来了|不省人事|"
                        r"\b(he|she|they|my \w+|someone|somebody|grandma|grandpa|granny|nana|dad|mom|mum|papa|mother|father|husband|"
                        r"wife)\b[^.!?]{0,30}\b(won'?t wake( up)?|not responding|unresponsive|isn'?t responding|collapsed)|(要|得)去医院|头(还|还是|一直|老是)(有点|很|好)?晕(?!车|船|机)|(还|还是|一直|老是)(有点|很|好)晕(?!车|船|机)|帮(帮)?我|需要(帮助|帮忙|人)|要(帮助|帮忙)|快来|叫人|(好|很|有点)?(痛|(?<!心)疼)|起不来|起不了|爬不起来|动不了|"
                        r"扶(我|一下我)|拉我一把|我?需要(医生|大夫|护士)|送我去医院|叫(救护车|医生)|我卡住了|下不了床|"
                        r"(浴缸|浴盆|床|马桶|椅子)(里|上)?(出不来|下不来|起不来)|我出血了|在流血|眼前发黑|(好|很|特别|有点)晕|"
                        r"烫伤|被烫|骨头断|(要|得)去医院|我出不来|被卡住|"
                        r"(站|坐|扶)不起来|(没法|没办法|不能|无法)(站|坐|爬)?起来|起来不了|起不了身|我(有点|快)?站不(住|稳)|"
                        r"(扶|拉|抱|搀|帮)我(一下|一把)?起来|还没起来|头(好|很|有点)?晕|我(好|很|快|有点)晕|"
                        r"(叫|喊|找)(一下|个|一个)?(人|护士|医生|大夫|工作人员|家人|女儿|儿子|护工)|快帮我|"
                        r"呼吸(?!灯)[^灯]{0,4}(困难|不过来|不了|不上|不顺|不畅)|(不能|没法|没办法)呼吸|喘不|透不(过|上)气|上不来气|"
                        r"(?<!让人)窒息|噎住|"
                        r"(can ?not|can'?t|unable to|trouble|difficulty|struggling to|hard to|barely) (breathe?|catch my breath)|"
                        r"out of breath|short of breath|chest (feels |is )?(tight|pain|hurts)|choking|"
                        r"(having|had|i'?m having) (a )?(heart attack|stroke)(?! of)|"
                        r"i need (a doctor|an ambulance)(?!'s| appointment)|get me (a |the )?(nurse|doctor)|i'?m stuck|"
                        r"(can ?not|can'?t|cannot|unable to) (move( my (legs?|arms?|body))?|get up|stand up|get off the floor)"
                        r"(?! (the|this|that|it|a|an|your|his|her|our|their)\b)|"
                        r"受伤|摔伤|扭(了|伤)|骨折|不太?舒服|头晕|流血|喘不过气|叫(我)?(的)?(女儿|儿子|家人|护士|医生)|"
                        r"get (me )?(the |a )?(nurse|doctor)|i need (someone|help|a nurse)|"
                        r"\bhelp\b|\bhurt|(?<!a )\bpain\b(?!-free)|can'?t (get|stand) up|cannot (get|stand) up|injured|bleeding|dizzy|broke|"
                        r"call (my|the|a|someone|somebody)|get (someone|somebody|help)|"
                        r"痛い|起きられない|呼んで|아파|일어날 수 없|好痛|起唔到身|唔舒服|幫(吓)?我|叫人|me duele|no puedo levantarme|"
                        r"ayúdame|j'?ai mal|aufstehen|schmerz", re.I)
# Having fallen is a call only when nothing in the sentence says they are fine: "我摔了一下，没事" is an answer.
FALLEN = re.compile(r"(?<![杯碗盘瓶子机西猫狗])摔(倒|跤|了)|跌倒|滑倒|晕倒|昏倒|滑了一跤|"
                    r"(我|他|她|老人|人)(还|一直)?(倒|躺|摔|在)在?地(上|板)|(床|椅子|沙发|凳子|马桶)上(摔|掉|滑)(下来|了)|"
                    r"i fell(?! asleep| for| in love| behind| short| out with| apart| through)|i'?ve fallen(?! asleep| for| in love| behind| short| out with| apart| through)|"
                    r"i have fallen(?! asleep| for| in love| behind| short| out with| apart| through)|"
                    # with "just" a fall too, wherever it was ("in the living room", "to the floor", "down a flight of
                    # stairs"), unless an idiom follows: "fell into conversation", "fallen into a rut", "fell down a rabbit
                    # hole", "fell off the wagon", "fell over laughing" (reviews P3EF, P3EM, P3EN, P3EO)
                    r"i('ve| have)? just (fell|fallen)(?! (asleep|for\b|in love|behind|short|out with|apart|to pieces|from grace|victim|"
                    # the glass ceiling of a real room is a fall, of an industry an idiom (review P3EU)
                    r"through the glass ceiling(?! (into|onto|and)\b| (in|of|at|above|over|under|below|beneath) (the|a|an|my|our|his|her|their|this|that) "
                    r"(\w+ ){0,2}(sunroom|room|house|home|kitchen|bathroom|greenhouse|conservatory|porch|attic|hall|hallway|"
                    r"garage|atrium|lobby|garden|patio|bedroom|basement|lounge|shed|skylight|roof)\b)|through\b(?! (the|a|an|our|my|this|that) (\w+ ){0,2}(floor|ice|roof|ceiling|window|glass|deck|boards))|"
                    r"back into|on hard times|(down|over),? laughing|off the (radar|map)|under the weather|on (my|his|her) sword|"
                    r"into\b(?! (the|a|an|my|our|his|her|their|this|that) ((?!rabbit\b)\w+ ){0,2}(shower|bath|bathtub|tub|hole|pool|ditch|toilet|river|"
                    r"lake|water|stairwell|gap|table|wall|door|cabinet|chair|bed|sink|corner))|"
                    r"off the wagon|over laughing|in line|in step|down a rabbit hole|out of (touch|love|favou?r|fashion|step)|"
                    r"under (his|her|their|its|a|the) spell))|"
                    r"i (just )?fainted|i slipped|"
                    r"i('ve| have)? had a fall(?! (last|in|when|a few|years|months|weeks|ago|before|once))|"
                    r"i'?m (still |lying )?on the (floor|ground(?! floor))|i am (still |lying )?on the (floor|ground(?! floor))|"
                    r"転んだ|넘어졌", re.I)
# Feeling unwell, said plainly: it asks "shall I call the staff?" first, as for what only the model hears, but needs no
# model ("我胸口好闷" was missed with Save graphics memory on: fourth review)
UNWELL = re.compile(r"(?<![可])喘(?!吁|口气|气儿)|^(好|很|有点)?难受|站不了|站不住|走不了|走不动|没(有)?知觉|"
                    r"my legs (won'?t|can'?t|don'?t) (hold|carry) me|my legs gave (out|way)|light-?headed|(head|room) is spinning|晕得(厉害|不行|很)|(有些|还|一直|还是)晕(?!车|船|机)|头昏|天旋地转|(?<!子)站不稳|"
                    r"(全身|浑身|身上)(没劲|无力|发软|发抖)|快要?(晕倒|晕过去|昏倒|昏过去)|有啲晕|晕咗|头好晕|"
                    r"\bi('ve| have| had| just)* collapsed\b|about to faint|(felt|feel|feeling) (so |very |really )?faint\b|hit my head|"
                    r"can'?t feel my (legs?|arms?|feet|hands?|body)|胸(口)?(好|很|有点)?闷|我(好|很|有点|特别)?难受|(好|很|有点|特别)难受|(?<!别)心慌(?!慌)|"
                    r"我(快|好像|感觉|要)?(不行了|撑不住)|想吐|恶心|没力气|浑身无力|腿软|腿没劲|不大舒服|觉得不(太)?对劲|"
                    r"感觉不(太)?好|要死了|吐了|发烧|说不出话|好冷|^我晕$|好害怕|尿裤子|"
                    r"i'?m not feeling (so |very )?well|i'?m going to be sick|i'?m not (fine|okay|ok|alright|all right)\b(?! (with|about) (that|this|it|him|her|them|you|the|my|your|me)\b| to drive\b)|"
                    r"i don'?t think i'?m (fine|okay|ok|alright|all right)|\bi am not (feeling )?(fine|okay|ok|alright|all right|well)\b(?! (with|about) (that|this|it|him|her|them|you|the|my|your|me)\b| to drive\b)|"
                    r"i don'?t feel (so |very )?(well|good|right|okay|ok|alright|all right)(?! (about|with|for))|"
                    r"i (just |really |kind of )?feel (sick|unwell|faint|awful|terrible|weak|dizzy)(?! (of|for|about))|"
                    r"not feeling well|^(i'?m )?not (so |very )?(ok|okay|alright|all right|good|well)$", re.I)
# Help only as an answer to "are you all right?": too common otherwise ("不好", "not really", "哎哟")
ASKING_HELP = re.compile(r"^(我)?(很|好|特别)?不(太)?好(啊|呀)?$|^not (really|good|great|well)$|^no,? i'?m not$|"
                         r"come here,? please|please come|^哎哟|ouch|^ow$", re.I)
# Taking back "fine": "我不好，不是没事", "没事才怪", "我说没事是骗你的", "其实我不太好哦", "其实还是叫吧",
# "I'm fine. Actually no, I lied" (seventh to eleventh reviews). Heard as an answer, and for a while after "I'm fine"
# (RETRACT). "不好" said of themselves, not "不好笑/不好看/不好说" ("这部电影一点都不好笑" is talk: tenth review); what
# follows it does not matter, the recogniser often writes no punctuation (eleventh review).
_NOT_A_FEELING = r"(?!看|吃|玩|听|用|说|意思|办|弄|找|过|像|笑|使|惹|讲|写|买|卖|走|开|做|拿|放|骑|喝|闻|穿|戴|认|记|学|画|唱|跳|在|于|处理|搞|麻|老|打扰|问|请)"
_NOT_A_FEELING_AFTER_ACTUALLY = r"(?!看|吃|玩|听|用|说|意思|办|弄|找|过|像|笑|使|惹|讲|写|买|卖|走|开|做|拿|放|骑|喝|闻|穿|戴|认|记|学|画|唱|跳|在|于|处理|搞)"
_OK_WITH = r"(?! (with|about) (that|this|it|him|her|them|you|the|my|your|me)\b| to drive\b)"
RETRACT = re.compile(r"(?<!是)不是没事|没事才怪|好才怪|(没事|还好|挺好|很好)(是|都是)?(骗|假)|"
                     r"(其实|还是)我?(并|一点(都|也))?(不太?好受|不太?好" + _NOT_A_FEELING_AFTER_ACTUALLY + r")|"
                     r"(我|身体|身上)(并|一点(都|也))?(不太?好受|不太?好" + _NOT_A_FEELING + r")|"
                     r"(?<![这那个部气])一点(都|也)不好" + _NOT_A_FEELING + r"|"
                     r"(其实|那|那就|还是)(还是)?(要|得)?(叫|喊)(吧|人|一下|个人|他们|工作人员|护士)|还是要(叫|人)|"
                     r"(其实|还是)(得|要)?找(人|个人|他们|工作人员|护士)|"
                     r"(其实|还是)我?有事(?!要|跟|和|找|做|出|去|情|儿|没|想|问|请|麻烦)|"
                     r"\bi lied\b.{0,24}\b(fine|okay|ok|alright|all right)\b|\b(fine|okay|ok|alright|all right)\b.{0,24}\bi lied\b|"
                     r"\b(actually|no|wait)\b.{0,12}\bi lied\b|"
                     r"i don'?t think i'?m (fine|ok|okay|alright|all right|good)|"
                     r"(actually|on second thought|no wait),? (call|get|i need) (them|someone|somebody|the staff|help)|"
                     r"\b(i am|i'?m) (really |actually )?not (really |actually )?(feeling )?(fine|okay|ok|alright|all right|well)\b"
                     + _OK_WITH, re.I)
# And only as an answer to "do you want me to get someone?": "还是要吧", "其实我有事", "not fine"
NOT_FINE = re.compile(RETRACT.pattern + r"|还是要吧|\byes,?\s+please\b|"
                      r"^not (really )?(fine|okay|ok|alright|all right)$", re.I)
# Not knowing whether they are all right is no answer: asked again, the model first (seventh review)
UNSURE = re.compile(r"没事吧\s*$|是不是没事|不知道|不清楚|说不好|说不准|不确定|没事(吗|么)|(not|i'?m not) sure|i don'?t know|no idea", re.I)
# As an answer, "fine" counts only when nothing else was said: anything more ("我没事其实我不太好你过来看看我", "我没事，
# 有点喘", "I'm okay, I hit my head") goes to the model, or is asked about again, and is never taken as fine. The rules
# cannot list every way of not being fine; this way one they miss costs a question, not a person left on the floor
# (eleventh review).
FINE_EXTRA = re.compile(r"嗯|啊|哦|噢|呀|啦|哈|吧|了|的|呢|嘛|喔|诶|哇|唉|哎|呃|嘿|喂|咳|欸|谢谢|谢了|多谢|真的|真|都|挺|还|也|我|你|是|就|很|"
                        r"(不好|不想|不用|不要)(老|总|一直)?(麻烦|打扰)(你们|你|大家|别人)?|不好意思|关心|关照|你忙你的|忙你的|你去忙吧|你忙吧|"
                        r"做饭|睡觉|睡着|睡呢|快要?睡了?|要睡了|准备睡了?|儿|no se preocupe|no te preocupes|no pasa nada|"
                        r"好的|好|行|对|放心|别担心|不用担心|擔心|担心|不用麻烦|不麻烦|不用|不需要|别叫人|不用叫人|不要叫人|没什么|没啥|一切|"
                        # the question or the alarm sent away beside it ("我没事，别报警了", "我已经起来了": 11/27)
                        r"已经|现在|别再?问|不用再?问|别再?响|别报警|不用报警|不要报警|关掉警报|把警报关掉?|"
                        # a rehearsal or a demonstration, said beside it ("我没事，测试一下", "I'm OK, it's a demo")
                        r"测试一?下?|试一下|演示一?下?|演习|练习|"
                        # what they are doing, said plainly ("没事没事，我在看电视"); never the floor
                        r"刚才|刚刚|只是|就是|只|一会儿?|在|看|电视|书|报纸|手机|休息|躺着?|坐着?|歇着?|捡东西|找东西|拿东西|"
                        r"です|ます|ありがとう|ございます|저는|전|요|아요|어요|습니다|감사합니다|merci|danke|gracias|grazie|"
                        r"\b(thanks for (asking|checking)|thank you (so much|for asking|for checking)|i was asleep|how are you|so much|"
                        r"almost done( here)?|"
                        r"i'?m|i am|i|okay|ok|thanks|thank you|really|just|totally|honestly|seriously|"
                        r"all|good|fine|everything|it'?s|is|don'?t worry|no need|no thanks|resting|relaxing|reading|"
                        r"watching tv|taking a rest|a bit|tired|oh|dear|asleep|sleeping|now|"
                        # a filler before it, as "oh" ("Hey, I'm fine.", "Um, I'm okay.": the alarm went on, 11/30)
                        r"hey|um+|uh+|hmm+|mm+|ah|eh|huh|well|"
                        # sitting down, and the alarm or the question sent away, or a demonstration, beside it (11/27)
                        r"sat down|sitting( down)?|stop the (alarm|siren)|turn (off )?the (alarm|siren)( off)?|"
                        r"(just )?testing|(just )?a test|(it'?s )?(just )?a demo|demo(nstration)?)\b", re.I)


# A fall or a faint denied, beside "fine": "我没有跌倒，我没事", "I didn't faint, I'm fine". Only here: taken out of the
# sentence, "我没跌倒，我是晕了" read as fine (eighth review).
DENIED_FALL = re.compile(r"没(有)?(跌倒|滑倒|晕倒|昏倒|晕过去|摔倒|摔)|"
                         r"\b(didn'?t|did not|never|haven'?t|have not|hasn'?t|wasn'?t) (faint(ed)?|fall(en)?|fell|pass(ed)? out|black(ed)? out)"
                         r"|\bi'?m not hurt\b", re.I)


# An answer that stops at "就是", "but" or "just" was cut at a pause, the rest of it still to come ("我没事，就是", 450 ms,
# "腿麻了，站不了"); one that nearly fell or fainted is not plainly fine (twelfth review).
UNFINISHED = re.compile(r"(就是|只是|但是|可是|不过|就|只|(?<!得)很|还|有点|有些|\bbut|\bjust|\bexcept|\bit'?s just|\ba bit|\ba little|"
                        r"\bonly|\bstill|(就是|只是)\s*(起来|站起来|走路|一动|动一下))\s*$", re.I)
NEAR_MISS = re.compile(r"(差点|差一点|险些|快要)(儿)?\S{0,3}(摔|跌|滑|晕|昏|倒)|\b(almost|nearly)\b.{0,12}\b(fell|fall|faint|pass)", re.I)


LEADING_YES_NO = re.compile(r"^(\s*\b(no(?!\s+(worries|necesito|se|te|pasa|need|problem|thanks|thank|help))|nope|nah|yes|yeah|yep|"
                            r"yup|sure|right|oh|ok|okay|sí|si)\b)+", re.I)
# Saying again that they are fine, as they said before: "我说了我没事", "我都说了没事了", "我说：“我没事。”", "I said I'm
# fine", "I told you I'm okay". Only at the start and only them saying it: "谁说我没事", "我没说我没事" and "我说他没事"
# are not plainly fine, and "我说没事是骗你的" is a call (RETRACT, before this). On 11/27 "我说：“我没事。”" was no answer,
# and the question went on. What follows must be them, or the words for fine themselves: "我说你没事", "我说，你现在没事"
# speak of someone else (review of P3CO).
_SAID_THEM = r"(?=\s*(已经|现在)?\s*(我|没事|没关系|不要紧|没问题|还行|还好|挺好|好着呢|好得很|不用|不需要|起来))"
SAID_ALREADY = re.compile(r"^\s*我?(都|刚|刚才|刚刚|已经|早就|早)?(跟你|和你|对你)?(说|讲)(了|过)?(了)?" + _SAID_THEM + "|"
                          r"^\s*(i\s+)?(already\s+|just\s+)?(said|told\s+you)(\s+that)?(?=\s+(i'?m|i\s+am|i\b|fine|okay|ok\b))", re.I)
# Fine said of someone else, to them: "你没事", "你现在没事", "你已经起来了", "您没事". Anyone in the room saying they
# are fine answers for it (the user, 11/27), but this is said of another person, people talking to each other
# (review of P3CP). "你放心，我没事" and "谢谢你，我没事" are still theirs.
# The words for being fine in Chinese are one list for both, FINE_WORDS (theirs) and this (someone else's), so a phrase
# taken as fine is guarded here too ("你没啥事", "你不碍事": review of P3CR); between "你" and them, pauses, fillers and
# the small words FINE_EXTRA lets stand ("你，现在，已经没事了", "你还没事", "你，呃，没事": reviews of P3CQ, P3CR).
_ZH_FINE = r"没事儿|没事|没关系|不要紧|没问题|还行|没啥事|没什么事|没什么大碍|没大碍|不碍事|好得很|还好|挺好|好着呢"
_ZH_BETWEEN = r"\s|现在|已经|还|真的?|都|也|就|很|挺|应该|肯定|确实|是|嗯|啊|哦|噢|呀|啦|哈|吧|了|的|呢|嘛|喔|诶|哇|唉|哎|呃"
# getting up, as FINE_WORDS has it: "我自己能起来了" is theirs, "你自己能起来了" is someone else's (review of P3CS)
_ZH_UP = r"(自己)?(能|可以)?起来(了)?(?!不)"
SECOND_PERSON_FINE = re.compile(r"(你|您)(们)?(" + _ZH_BETWEEN + r")*(" + _ZH_FINE + r"|很好|" + _ZH_UP + r")")


def only_fine(said):
    """Nothing but saying they are fine (and thanks, fillers, "don't worry", a fall denied), and said to its end."""
    if UNFINISHED.search(said) or NEAR_MISS.search(said) or SECOND_PERSON_FINE.search(said):
        return False
    # "No, no, I'm fine", "Yeah, I'm fine", "Sure, I'm fine": a yes or no that begins the answer goes with "fine"; one after
    # it ("No, I'm fine... no") or "yes please" does not, nor the "no" of "No worries", "no help needed", "No necesito ayuda"
    left = LEADING_YES_NO.sub(" ", said)
    left = SAID_ALREADY.sub(" ", left, count=1)
    # the alarm sent away taken out first, on the whole sentence: taken out after "不用", "不用关闭警报" became fine (P3DB)
    left = FINE_WORDS.sub(" ", ALARM_OFF.sub(" ", denials_out(left)))
    return not FINE_EXTRA.sub(" ", DENIED_FALL.sub(" ", left)).strip()


def fine_beside_more(said):
    """"Fine" said beside something else, which may be what matters: the model's "fine" is not taken for it."""
    said = clean(said)
    return bool(FINE_WORDS.search(said) or denies(said)) and not only_fine(said)


# Fainting (seventh to eleventh reviews). As an answer it is a call whoever is said to have fainted, unless denied right
# before it ("没晕倒", "差点晕倒", "I never passed out"; "我差点晕倒，后来还是晕过去了" is a call): the one answering may
# be speaking of the person asked about ("她晕倒了，没反应"). In talk, only of themselves ("我一个人在家晕过去了"), not of
# someone else ("我奶奶上次晕过去了", "A man passed out on the subway").
FAINTED = re.compile(r"晕倒|昏倒|晕过去|昏过去|晕厥|昏厥|\bfainted\b|passed out|blacked out", re.I)
DENIED_BEFORE = re.compile(r"(没|没有|不会|差点|差一点|险些|别|不要|(?<!不)小心|快要|快)$|"
                           r"\b(never|almost|nearly|not|haven'?t|hasn'?t|didn'?t|did not|have not|wasn'?t)\s*$", re.I)
_FAINT_ZH = re.compile(r"晕倒|昏倒|晕过去|昏过去|晕厥|昏厥")
_FAINT_EN = re.compile(r"\b(fainted|passed out|blacked out)\b", re.I)
# Someone else, as a person ("the toilet" is not one: eleventh review)
_OTHER_ZH = re.compile(r"妈妈|爸爸|哥哥|姐姐|弟弟|妹妹|婆婆|公公|(?<!其)他|她|(?<!其)它|人家|女主|男主|主角|演员|奶奶|爷爷|姥姥|姥爷|外婆|"
                       r"外公|妈|爸|朋友|同事|邻居|老伴|老公|老婆|孩子|儿子|女儿|孙子|孙女|哥|姐|弟|妹|别人|(?<!没)有人|老人|路人|新闻|电视剧|"
                       r"剧里|剧中|电影|病人")
_OTHER_EN = re.compile(r"\b(she|he|they|someone|somebody|his|her|their|my (mom|mother|dad|father|wife|husband|friend|grandma|"
                       r"grandpa|grandmother|grandfather|son|daughter|brother|sister|partner|neighbou?r)|(a|an|the|this|that) "
                       r"(man|woman|guy|lady|person|kid|child|boy|girl|actor|actress|patient|old (man|woman|lady|person)))\b", re.I)


# "和朋友说话的时候": someone they were with, not the one who fainted
_WITH_OTHER = re.compile(r"(和|跟|与|同|陪|给|对|扶|帮|带|送|看|找|叫|喊)(" + _OTHER_ZH.pattern + ")")
_WITH_OTHER_EN = re.compile(r"\b(with|helping|helped|help|for|to|beside|next to|carrying|holding|lifting)\s+(my|his|her|the|a|an|our)\s+\w+",
                            re.I)


def self_fainted(said):
    """Fainting said of themselves: "我" or "I" before it in the same sentence, and no one else in between ("我看电视的
    时候晕过去了", "I was in the bathroom and passed out"; not "我奶奶上次晕过去了")."""
    for m in _FAINT_ZH.finditer(said):
        before = said[:m.start()][-12:]
        i = before.rfind("我")
        if i >= 0 and not _OTHER_ZH.search(_WITH_OTHER.sub("", before[i + 1:])):
            return True
    for m in _FAINT_EN.finditer(said):
        before = said[:m.start()][-40:]
        mine = list(re.finditer(r"\bi\b|\bi'?m\b|\bi'?ve\b", before, re.I))
        if mine and not _OTHER_EN.search(_WITH_OTHER_EN.sub(" ", before[mine[-1].end():])):
            return True
    return False


def others_fainted(said):
    """Someone else named before the fainting ("电视剧里女主角昏过去了", "A man passed out on the subway")."""
    return (any(_OTHER_ZH.search(_WITH_OTHER.sub("", re.split(r"\s", said[:m.start()])[-1][-10:])) for m in _FAINT_ZH.finditer(said))
            or any(_OTHER_EN.search(_WITH_OTHER_EN.sub(" ", said[:m.start()][-30:])) for m in _FAINT_EN.finditer(said)))


def fainted(said):
    """Fainting said, and not denied right before it."""
    return any(not DENIED_BEFORE.search(said[:m.start()]) for m in FAINTED.finditer(said))


# Asking for something done, not for help: "帮我开一下灯".
POLITE = re.compile(r"(?<!帮)帮我|幫我|麻烦|请|please", re.I)   # "帮帮我" is a call, not politeness
HELP_ME_DO = re.compile(r"\bhelp me\b(?= (to )?(turn|switch|make|change|dim|brighten|put|set)\b)", re.I)
# Asking for a thing to be fetched or handed over is not a call for help either: "妈，你帮我把遥控器递过来" had the
# Hub calling staff (11/20, "帮我拿东西不算求助"). Not while the Hub asks after someone, and never when a person is to
# come, someone is to be helped up, or anything hurts (HELP_WORDS still sees that).
ERRAND = re.compile(r"(?<![帮幫])(帮我|幫我)\s*(一下\s*)?(叫(个|一个|份)?外卖|点(个)?外卖|把|拿|递|取|找|倒|端|放|捡|收|买|搬|寄|洗|"
                    r"拿个|拿点|递给|查|讲|说|念|读|设|定|记|翻译|订|预订|想|播|放|写|算|看看|问问)|"
                    r"help me (find|get|grab|pass|reach|carry|look for|pick up|with|to|set|pick|choose|remember|write|"
                    r"plan|book|order|decide|understand|translate|check|learn)\b|"
                    r"\bcan you help( me)? (with|to|set|find|pick|choose|remember|write|plan|book|order|check)\b", re.I)
# Anything here and the sentence is taken as it always was: someone down, unwell or needing a hand is never an errand
# ("帮我拿一下手机，我倒在地上了", "帮我拿药，我喘不上气", "帮我带我去厕所": 11/20 review).
NEEDS_A_PERSON = re.compile(r"人|护士|医生|大夫|工作人员|家人|女儿|儿子|老伴|救护车|120|扶|起来|起不|站不|动不|地上|地下|倒在|倒地|倒下|摔|"
                            r"跌|难受|喘|晕|闷|痛|疼|拉我|带我|厕所|洗手间|卫生间|地板|救心丸|硝酸甘油|吸入器|护工|阿姨|保姆|腿麻|脚麻|麻了|"
                            r"出血|流血|鼻血|噎|窒息|心脏|中风|不行了|撑不住|"
                            r"nurse|doctor|staff|someone|somebody|ambulance|get up|stand up|floor|fell|fall|bathroom|toilet|"
                            r"breath|hurt|pain|dizzy|move|ground|out of bed|tub|bath|inhaler|stuck|rail|chair|i can'?t\b|"
                            r"nitro|heart|stroke|chok|bleed|daughter|\bson\b|wife|husband|carer|caregiver", re.I)
FINE_WORDS = re.compile(_ZH_FINE + r"|我很好|我挺好|不用(了|担心)?|不需要|别担心|放心|"
                        r"(?<![不法能站坐爬扶])我?" + _ZH_UP + r"|我在(休息|躺着|看)|"
                        r"i'?m (really |totally |completely |perfectly |absolutely |actually |quite )?(fine|okay|ok|alright|all right|good)|"
                        r"i am (really |totally |completely |perfectly |absolutely |actually |quite )?(fine|okay|ok|alright|all right|good)|"
                        r"i'?m (back )?up\b|i got (back )?up\b|i'?m (back )?on my feet|"
                        # "I'm fine" written half in Chinese, "我 fine now." (11/30: during the alarm it was no answer)
                        r"我\s*(fine|okay|ok|alright|all right|good)\b|"
                        r"no,? thanks|no need|all good|it'?s (okay|ok|fine)|never ?mind|nothing('?s| is)? wrong|don'?t worry( about me)?|"
                        r"i feel (fine|okay|ok|alright|all right|good)|i'?m doing (fine|okay|ok|alright|all right|good|well)|"
                        r"doing (fine|okay|ok|well)|no worries|i'?m alright-?ish|"
                        r"大丈夫|だいじょうぶ|平気|問題ない|괜찮|冇事|冇嘢|唔使|唔洗|唔駛|冇問題|"
                        r"estoy bien|todo bien|no necesito|ça va|je vais bien|pas besoin|mir geht'?s gut|alles gut", re.I)
# The alarm sent away, or a false one, said whole: an answer that nothing is wrong (B-179, the user 11/28: "要，语音方面要智能
# 识别"). "关掉警报" and "False alarm" were nothing at all, while "不用报警" and "No need" were fine. Not a fine word: beside a
# fall it quietened the fall ("关掉警报，我摔倒了" asked again instead of telling staff: review P3DA), so it is fine only when
# the sentence is nothing else (only_fine). Said whole: "Turn the alarm." is no answer; denied, it is none ("这不是误报",
# "It's not a false alarm", "别关警报", "Don't turn off the alarm"). "别报警" alone stays no answer, as reviewed before.
_NOT_EN = (r"(?<!don't )(?<!dont )(?<!do not )(?<!never )(?<!not )(?<!no need to )(?<!not need to )(?<!don't need to )"
           r"(?<!dont need to )(?<!don't have to )(?<!not have to )")
# denied before it: "不用关闭警报", "不需要关这个警报" (review P3DB), "别关", "甭关"
_NOT_ZH = r"(?<!别)(?<!甭)(?<!不要)(?<!不能)(?<!不用)(?<!不必)(?<!无需)(?<!不需要)(?<!用不着)(?<!没必要)"
ALARM_OFF = re.compile(
    _NOT_ZH + r"(请|麻烦你?|快)?关(掉|了|闭)?(这个|那个)?(警报|报警)(吧|了)?|"
    + _NOT_ZH + r"(请|麻烦你?|快)?把(这个|那个)?(警报|报警)(给)?关(掉|了|上|闭)(吧)?|(警报|报警)(可以|能)?关(掉|了|闭)(吧)?|"
    r"(?<!不是)(?<!不算)(?<!并非)(?<!没有)(是)?(误报|假警报)(吧|了)?|" + _NOT_ZH + r"取消(报警|警报)(吧)?|"
    + _NOT_EN + r"(please )?(turn|switch|shut) off the (alarm|siren)( please)?|"
    + _NOT_EN + r"(please )?(turn|switch|shut) the (alarm|siren) off( please)?|"
    + _NOT_EN + r"(please )?(stop|cancel) the (alarm|siren)( please)?|"
    r"(?<!not )(?<!not a )false alarm|it'?s a false alarm", re.I)
# The alarm sent away counts only as a plain request (B-179): "关掉警报", "请把警报关了", "是误报", "Please turn off the
# alarm". Anything else said with it keeps the alarm: a question ("警报关了？", "是误报？", "Turn off the alarm?"), or a
# denial or a taking back anywhere in it, before or after ("不用现在，关掉警报", "不要麻烦你关掉警报", "关掉警报？不用了。",
# "Turn off the alarm? No need.", "Do not, please, turn off the alarm"). Seven reviews found a denial missed each time its
# place was looked for (P3DB to P3DG), so its place is not: it errs towards keeping the alarm, which "我没事", "I'm OK" or
# "They are OK" still end. Reassurance said whole is no denial ("别担心，", "不用叫人，", "Don't worry."). Only the alarm
# counts: "不用关灯" is the light.
_PAUSE = r"[，。！？；、,.!?;…\n]"
# ("不要麻烦" is left out: a comma the recogniser put into "不要麻烦你关掉警报" would turn it around: review P3DG)
_REASSURE = re.compile(r"(别担心|不用担心|不要担心|别怕|不要紧|不碍事|(别|不用|不要)(再)?(叫人|管我)|"
                       r"don'?t worry|do not worry|no worries|not to worry|no need to worry)(了|啦|啊|哦|呀)?"
                       r"(?=\s*(" + _PAUSE + r"|$))", re.I)
_DENY = re.compile(r"别|甭|不要|不能|不是|并非|不用|不必|无需|不需要|用不着|没必要|算了|不了|(?<![没])不(?=\s*(" + _PAUSE + r"|$))|"
                   r"\bdon'?t\b|\bdo not\b|\bnever\b|\bnot\b|\bneedn'?t\b|\bno\b|\bnope\b|\bwait\b|\bhold on\b", re.I)
# asked, as said: a question mark, or a word that asks to be told so ("对吧", "是吧"), with or without one (review P3DH)
# ... a guess put to be confirmed ("警报关了吧", "是误报吧", "我没事了吧"), or trailing off ("关掉警报…") (extra sweep, P3DH)
_ASKED = re.compile(r"[?？]|吗|对吧|对不对|是吧|是不是|没错吧|对么|是么|好不好|行不行|了吧|没事儿?吧|是[^，。！？,.!?]{0,8}?吧|"
                    r"(…|\.{3})[\s。．.!！]*$", re.I)
_QUESTION = re.compile(r"[?？]|吗|对吧|对不对|是吧|没错吧|对么|是么|了吧|是[^，。！？,.!?]{0,8}?吧|(…|\.{3})[\s。．.!！]*$|是不是|要不要|能不能|可不可以|可以不|有没有|好不好|行不行|\bis it\b|\bshould\b|\bcan you\b|"
                       r"\bcould you\b|\bwill you\b|\bwould you\b|\bshall\b|\bdid you\b|\bhave you\b|\bis the\b", re.I)
_ALARM_OFF_ANY = re.compile(r"(关|取消)[^，。！？；、,.!?;…\n]{0,6}?(警报|报警)|把[^，。！？；、,.!?;…\n]{0,6}?(警报|报警)[^，。！？；、,.!?;…\n]{0,4}?关|"
                            r"(警报|报警)[^，。！？；、,.!?;…\n]{0,3}?关|误报|假警报|"
                            r"\b(turn|switch|shut)\b[^,.!?;\n]{0,16}?\b(alarm|siren)\b|\b(stop|cancel)\b[^,.!?;\n]{0,10}?\b(alarm|siren)\b|"
                            r"false alarm|\b(a|only|just) (a )?(test|drill)\b|测试|演示|演习", re.I)


def _lowered(text):
    return (text or "").replace("’", "'").replace("‘", "'").lower()


_TAGGED = re.compile(r"([^，。！？；、,.!?;…\n吧]*)吧")
_TAG_ASKS = re.compile(r"(?<![什怎这那多要])[么麼]")
_TOLD_TO = re.compile(r"关(?![心系])|取消|停|别响|(你|您)(先)?(去)?(忙|休息|歇|走|回去|放心)|去忙|忙你的|放心|^\s*(那)?(好|行)\s*$")


def asked(text):
    """Whether what was said, as written down, asks, guesses or trails off (_ASKED): no answer that they are fine, by
    fine words, a bare no, the alarm sent away or a misheard "我没事" alike (reviews P3DH, P3DI). Said with "吧" to be
    agreed with ("不用吧", "我没事儿吧"), or with "么" ("我没事么"), it is asked too, unless it asks them to do something
    ("关掉警报吧", "你去忙吧") (review P3DJ)."""
    said = _lowered(text)
    if _ASKED.search(said) or _TAG_ASKS.search(said):
        return True
    return any(not _TOLD_TO.search(m.group(1)) for m in _TAGGED.finditer(said))


def alarm_kept(text):
    """Whether what was said, as written down with its punctuation, turns the alarm off but not as a plain request: asked,
    or with a denial or a taking back anywhere in it, reassurance said whole aside."""
    said = _REASSURE.sub(" ", _lowered(text))
    off = _ALARM_OFF_ANY.search(said) or ALARM_OFF.search(clean(said))   # split by a comma in the words, it still is one
    return bool(off) and bool(asked(text) or _QUESTION.search(said) or _DENY.search(said))


def _kept_out(text):
    """What was said without the alarm kept: its denials, questions and turning off taken out, so none is a fine word
    ("不用") and a fall said with it is a fall."""
    said = _REASSURE.sub(" ", _lowered(text))
    return _ALARM_OFF_ANY.sub(" ", _QUESTION.sub(" ", _DENY.sub(" ", said)))


# "我没事" as the recogniser writes it down now and then, said from the floor (the user 11/28: "我是在说我没事 但是一直回复我没听清"):
# no word of their own. Read so only when the whole sentence is then nothing but fine (by_rules), never in place of what
# was said: "没是，我摔倒了" is a fall, and echoes are compared on the words as written (review P3DA).
MISHEARD_FINE = re.compile(r"没是|没似|没视|(?<=我)美食")
# "好" and "ok" are left out: after "are you all right? do you need help?" they could answer either question.
YES_WORDS = re.compile(r"^(是|是的|对|对的|要|需要|yes|yeah|yep|yup|please|はい|네|예|sí|si|oui|ja)(啊|呀)?( please| 谢谢| 吧)?$", re.I)
NO_WORDS = re.compile(r"^(不|不是|不要|不用|不需要|没有|no|nope|nah|いいえ|아니|아니요|no gracias|non|nein)( thanks| 谢谢| 了)?$", re.I)
# A yes to "shall I call the staff?": a plain "嗯" or "好啊" answers that question, though not "are you all right?"
CONFIRM_YES = re.compile(r"^(那就|那还是|还是)?(好|好的|好吧|行|可以|叫吧|叫|快叫|要|要的|要吧|需要|是|是的|对|对的|嗯|嗯嗯|嗯好|快点|快|"
                         r"sure|ok|okay|please do|go ahead|do it|yes|yes please|yeah|yep|uh huh|mm hmm|of course)"
                         r"(啊|呀|吧|的)?( please| 谢谢| 吧)?$", re.I)
# A plain "ok" said after a no is a thank-you, not a yes ("No thanks. Okay.", "不用。好的。": review P3DL)
POLITE_YES = re.compile(r"^(好|好的|好吧|行|可以|嗯|嗯嗯|嗯好|ok|okay|sure)(啊|呀|吧|的)?( 谢谢| thanks| thank you)?$", re.I)
STOP_WORDS = re.compile(r"^(停|停下|停止|别响了|别说了|安静|闭嘴|关掉声音|stop|quiet|be quiet|shut up|enough|やめて|그만|basta)$", re.I)

LIGHT_OFF = re.compile(r"关灯|把灯关|关掉灯|灯关|灯熄|熄灯|关闭(一下)?(灯带|灯光|灯|所有的?灯)|关上(灯带|灯光|灯)|把(灯带|灯光)关|"
                       r"(灯带|灯光)(给我)?关|turn off the (light )?strip|switch off the (light )?strip|lights? off|"
                       r"\b(close|shut)( off| down)? (the |all the |my )?(lights?|lamps?|light strip|strip)\b|\bkill the lights?\b|"
                       r"\blights out\b|turn (off|out) the lights?|switch off the lights?|"
                       r"電気を消|불 꺼|apaga la luz|éteins", re.I)
LIGHT_ON = re.compile(r"开(一下|个|下)?灯|把灯(打)?开|打开灯|灯(打)?开|亮灯|打开(一下)?(灯带|灯光)|开启(灯带|灯光|灯)|"
                      r"把(灯带|灯光)(打)?开|(灯带|灯光)(打)?开|turn on the (light )?strip|switch on the (light )?strip|lights? on|"
                      r"\bopen (the |all the |my )?(lights?|lamps?|light strip)\b|turn on the lights?|switch on the lights?|"
                      r"電気をつけ|불 켜|enciende la luz|allume", re.I)
LIGHT_WORD = re.compile(r"灯|光|light|lamp|電気|불|luz|lumière", re.I)
MODE_WORD = re.compile(r"模式|效果|\bmode\b|\beffect\b", re.I)   # "make it" or "变成" let distress turn into a light (fifth review)
# "别开灯", "灯不要关": that part asks nothing; the rest of the sentence still may ("别开着了，关灯吧")
NOT_THE_LIGHT = re.compile(r"(别|不要|不用|don'?t|do not)\s*(开|打开|关|关掉|turn|switch)(着|了|灯|太亮|太暗)*"
                           r"(\s*(it|them|the lights?)\s*(on|off))?|"
                           # "Don't close the light." (11/30)
                           r"\b(don'?t|do not)\s+(close|shut|open|kill)( off| down)?( (the |all the |my )?(lights?|lamps?|light strip))?",
                           re.I)
COLOURS = [
    (r"红|red|赤|빨간|rojo|rouge", (255, 0, 0)), (r"橙|橘|orange|오렌지|naranja", (255, 110, 0)),
    (r"黄|yellow|黄色|노란|amarillo|jaune", (255, 200, 0)), (r"绿|green|緑|초록|verde|vert", (0, 255, 0)),
    (r"青|cyan|청록", (0, 220, 220)), (r"蓝|blue|青い|파란|azul|bleu", (0, 60, 255)),
    (r"紫|purple|violet|보라|morado", (150, 0, 255)), (r"粉|pink|ピンク|분홍|rosa|rose", (255, 60, 150)),
    (r"暖(白|光|色|黄)?|warm", (255, 170, 90)), (r"冷(白|光)|cool white", (200, 220, 255)),
    (r"白|white|白い|흰|blanco|blanc", (255, 255, 255)),
]
# "breathe" and "twinkle" need a light word with them: "我呼吸不过来" and "I see stars" are no light commands
EFFECTS = [
    (r"呼吸|breath", "breathe"), (r"彩虹|rainbow|虹", "wave"), (r"七彩|变色|渐变|colou?rful|spectrum|cycle", "spectrum"),
    (r"闪烁|一闪|闪|blink|flash", "blink"), (r"跑马|追逐|流水|chase|running", "chase"), (r"星星|星光|twinkle|stars?", "twinkle"),
    (r"跟着我|跟随|follow( me)?", "follow"), (r"常亮|不要动|不闪|steady|static|still", "static"),
]
BRIGHTER = re.compile(r"亮一点|亮点|亮一些|调亮|更亮|再亮|太暗|有点暗|好暗|brighter|turn (it )?up|more light|too dark", re.I)
DIMMER = re.compile(r"暗一点|暗点|暗一些|调暗|更暗|再暗|太亮|太刺眼|dimmer|\bdim\b|turn (it )?down|less light|too bright", re.I)
BRIGHTEST = re.compile(r"最亮|全亮|maximum|full brightness|as bright", re.I)
DIMMEST = re.compile(r"最暗|一点点亮|夜灯|night ?light|dimmest", re.I)
LEVEL = re.compile(r"(亮度|brightness)\D{0,6}(\d{1,3})")
PUNCTUATION = re.compile(r"[\s,.!?;:，。！？；：、~～…\"“”()（）]+")   # apostrophes stay: "I'm"


@dataclass
class Meaning:
    kind: str
    light: dict = field(default_factory=dict)
    source: str = "rules"
    volume: str = None   # "up" or "down", for its own voice


def filler(text):
    """Nothing but a cough or a sound of hesitation."""
    said = re.sub(r"[\s,.!?;:，。！？；：、~～…'\"“”()（）-]+", "", (text or "").lower())
    return not said or FILLERS.fullmatch(said) is not None


_CLAUSE = re.compile(r"([^。？！?!；;\n]+)([。？！?!；;\n]*)")


# An English full stop ending a sentence, with more said after it: not "...", "3.5" or one at the very end
_FULL_STOP = re.compile(r"(?<!\.)\.(?![.\d])(?=\s+\S|[A-Z])|(…+|\.{3,})(?=\s*\S)")


def clauses(text, as_said=False, full_stops=False):
    """What was said, one sentence at a time: "呃，不需要。现在几点了？" is two requests. As said, each keeps the marks
    that end it, so a "No?" is still asked (review P3DJ). With full_stops, an English full stop ends a sentence too,
    and so does trailing off with more said after it: "No. Yes please.", "不用…是的。" are a no taken back by a yes
    (reviews P3DK, P3DL)."""
    if full_stops:
        text = _FULL_STOP.sub(lambda m: m.group(0) + "\n", text or "")
    parts = [(m.group(1).strip(), m.group(0).strip()) for m in _CLAUSE.finditer(text or "")]
    parts = [(bare, whole) for bare, whole in parts if bare and not filler(bare)]
    if not parts and text and not filler(text):
        parts = [(text, text)]
    return [whole if as_said else bare for bare, whole in parts]


def clean(text):
    return PUNCTUATION.sub(" ", (text or "").replace("’", "'").replace("‘", "'")).strip().lower()


# The strip put back as it was before ("换回之前的颜色", "恢复原来的灯光", "change it back", "back to the previous colour")
LIGHT_BACK = re.compile(r"(换|变|改|调|弄|切)回(去|来|之前|原来|刚才|上次|以前|原先)|(恢复|回到)(成)?(之前|原来|刚才|上次|以前|原先)的?"
                        r"(颜色|样子|灯光|灯|效果|设置)?|\b(change|turn|switch|put|set) (it|that|the (light|lights|colou?r|strip)) back\b|"
                        r"\bback to (the )?(previous|last|old|original|earlier|other) (colou?r|light|setting|one)\b", re.I)
# "不要换回之前的颜色。", "请不要把卧室的灯换回之前的颜色。", "Do not change it back.": a change back with a "not" anywhere
# before it is none (reviews P3EG, P3EL); "Change it back, I don't like this one." is still one
LIGHT_BACK_NOT = re.compile(r"不要|别|不用|不必|无需|甭|没让你|不想|\b(don'?t|do not|no need to|never|not)\b", re.I)
# ...and one taken back after it: "换回之前的颜色。算了，别换了。", "Change it back. Actually, don't." (review P3EM); "Change it
# back, I don't like this one." is still one
# taken back in so many words anywhere after it ("Change it back. Don't change it. What time is it?", "... No, keep it
# as it is. Then dim the lights."), or bare at the very end ("Change it back. Actually, don't."): what is said is read
# without its marks, so the end of a sentence cannot be told inside it (reviews P3EO, P3EP)
LIGHT_BACK_CANCEL = re.compile(r"算了|别换|不用换|不换了|别弄了|还是别|就这样|保持(原样|现在这样|这样)|颜色保持|"
                               r"\b(don'?t|do not) (change|switch|touch|put|do) (it|that|anything)( back)?\b|"
                               r"\b(leave|keep) (it|the (current )?colou?r|this colou?r) (as it is|as is|like this|the way it is)\b|"
                               r"\b(leave|keep) (the (current )?colou?r|this colou?r)\b|\bnever ?mind\b|\bforget it\b|\bscratch that\b|"
                               r"(\b(actually|no|wait),? (don'?t|do not|no)|\b(leave|keep) it|\bdon'?t)"
                               r"(\s*[.!,]?\s*(please|thanks|thank you))?\s*[.!]?\s*$", re.I)


def back_taken_back(text):
    """A change back asked for, and taken back later in what was said ("换回之前的颜色。就这样吧。", "Change it back. Actually,
    don't change it."): it is not made at all, the sentences answered one by one or not (review P3EO)."""
    found = list(LIGHT_BACK.finditer(text or ""))
    return bool(found) and bool(LIGHT_BACK_CANCEL.search(text[found[-1].end():]))


def light_change(text):
    """The change a sentence asks of the strip, or {} if it asks none."""
    change = {}
    text = NOT_THE_LIGHT.sub(" ", text)
    back = LIGHT_BACK.search(text)
    if (back and not LIGHT_OFF.search(text) and not LIGHT_BACK_NOT.search(text[:back.start()])
            and not LIGHT_BACK_CANCEL.search(text[back.end():])):
        return {"back": True}   # put back as it was before the last spoken change (11/29)
    if LIGHT_OFF.search(text):
        return {"on": False}
    if LIGHT_ON.search(text):
        change["on"] = True
    for pattern, effect in EFFECTS:
        if re.search(pattern, text, re.I) and (LIGHT_WORD.search(text) or MODE_WORD.search(text) or effect in ("follow", "wave")):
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
    if not change and re.search(r"有点黑|好黑|太黑|it'?s dark|too dark", text, re.I):   # "看不见" may be their eyes
        change["on"] = True
    if change and "on" not in change:
        change["on"] = True   # asking for a colour or a brightness means the light should be on
    return change


# Politeness before asking for something done ("帮我开灯", "请帮我拿"), not before calling someone ("帮我叫个人")
POLITE_REQUEST = re.compile(r"((?<![帮幫])(帮我|幫我)|请|麻烦你?)(?=\s*(一下|个)?\s*(帮我|开|关|调|把|拿|递|取|找|倒|端|放|捡|收|买|搬|"
                            r"寄|洗|看|查|讲|说|告诉))", re.I)


def _distress(text):
    """A fall, a call or a help word anywhere in it ("现在几点了，我摔倒了" is not a question about the time)."""
    return bool(FALLEN.search(text) or CALLS.search(text) or HELP_WORDS.search(POLITE_REQUEST.sub(" ", text))
                or UNWELL.search(text))


def call_alone(text):
    """A sentence that is nothing but a call for help, the only kind acted on with nobody speaking to the assistant."""
    said = clean(text)
    return bool(said) and CALL_ALONE.fullmatch(said) is not None and not re.fullmatch(r"(please\s*)+", said)


# A call nobody says for anything else. "快来", "有人吗", "帮帮忙" and a bare "help" are said to family and in films
# ("快来，吃饭了", "救命，太好笑了" is ordinary talk beside a strong one): with nobody speaking to the assistant, those
# are asked about first, and only these, with nothing but distress beside them, tell staff at once (review of 11/23,
# B-011: two alarms in one night with nobody needing help).
STRONG_CALL = re.compile(
    r"(((请|麻烦|快|赶快|赶紧|please)\s*)?"
    r"(救命|救救我|救我|快来人|来人(啊|呀|哪)|help me|help|somebody help( me)?|someone help( me)?|please help( me)?|"
    r"(快)?(叫|喊|找)(一下|个)?(护士|医生|大夫|救护车)|快叫人|打120|打一二零|"
    r"(call|get)( me)? (an? |the )?(ambulance|nurse|doctor)|call 911|call 999|call 112|"
    r"助けて|살려(주세요)?|도와주세요|socorro|ayuda|au secours|hilfe)\s*(啊|呀|啦|吧|!)?\s*)+", re.I)
# Words that only ask nicely or hurry: beside a call they are not ordinary talk ("Help me, please!" was asked about)
POLITE_ONLY = re.compile(r"((please|pls|quick|quickly|now|right now|hurry|请|拜托|求求你|求你了|快|快点|快快|赶快|马上|现在)\s*(啊|呀|吧)?\s*)+", re.I)
# Where they are, beside a call, is not ordinary talk ("Help! I'm in the bathroom.": review of ab2cf17)
WHERE_ONLY = re.compile(r"((i'?m|i am|我在|我人在|在)\s*(in|on|at|by|near)?\s*(the |my )?\s*"
                        r"(bathroom|toilet|kitchen|bedroom|living room|floor|bath|shower|hall|stairs|"
                        r"卫生间|浴室|厕所|洗手间|厨房|卧室|客厅|地上|床边|门口|阳台|走廊|楼梯)(里|上|边|这里|这儿)?\s*)", re.I)
# Having fallen and not being able to get up says it all, said to nobody in particular (B-030): of themselves, now
CANNOT_GET_UP = re.compile(r"起不来|起不了|爬不起来|站不起来|动不了|(can ?not|can'?t|am unable to|unable to) (get|stand) up|"
                           r"can'?t move", re.I)
SOMEONE_ELSE = re.compile(r"他|她|它|别人|妈妈|爸爸|老伴|老公|老婆|奶奶|爷爷|外婆|外公|儿子|女儿|孩子|朋友|邻居|"
                          r"\b(he|she|they|him|her|his|their)\b|\bmy (mom|mum|dad|wife|husband|son|daughter|"
                          r"grandma|grandpa|mother|father|friend|neighbou?r)\b", re.I)
NOT_NOW = re.compile(r"去年|上周|上个月|上星期|昨天|前天|以前|之前|那次|上次|小时候|年前|天前|月前|周前|摔倒过|摔过|跌倒过|"
                     r"\blast (week|month|year|night|time)\b|\byesterday\b|\bago\b|\bonce\b|\bbefore\b|\buntil\b|\bin the morning\b|"
                     r"早上才|才能|之后才", re.I)
CLAUSE_BREAK = re.compile(r"[，,。！？!?；;.]+")
# Someone else seen going down, said by whoever is with them ("My dad fell and can't get up")
THEY_FELL = re.compile(r"\b(he|she|they|someone|somebody|grandma|grandpa|my (mom|mum|dad|wife|husband|son|daughter|grandma|grandpa|"
                       r"grandmother|grandfather|mother|father|friend|neighbou?r)|an? (old|elderly) (man|woman|lady|person))"
                       r"\s+(just\s+|has\s+|'s\s+)?(fell|fallen|collapsed|fainted|passed out|is on the (floor|ground))", re.I)
# Not answering or not breathing, of a person: an emergency whoever says it
GONE = re.compile(r"昏倒|晕倒|昏过去|晕过去|不省人事|叫不醒|没有?呼吸|不呼吸|没气了|没意识|失去意识|没反应|没有反应|叫(他|她)?不应|"
                  r"\bunconscious\b|passed out|fainted|not breathing|isn'?t breathing|stopped breathing|won'?t wake up|"
                  r"can'?t wake (him|her|them)|(isn'?t|is not|not) responding|unresponsive|won'?t respond|doesn'?t respond", re.I)
THINGS = re.compile(r"手机|电脑|电视|遥控|机器|网络|屏幕|\b(phone|computer|tv|remote|app|screen|wi-?fi|laptop|printer)\b", re.I)
# An event said not to have happened, taken out of its clause before anything is looked for in it: "他没有晕倒" and "My
# father never fainted" were told at once (review of 11b729f). Not "没有呼吸" or "not breathing", which is the
# emergency itself.
NOT_HAPPENED = re.compile(r"(没有?|并没有?|从来没有?|从没|不曾|未)(摔倒|摔|跌倒|滑倒|晕倒|昏倒|晕过去|昏过去|倒在地上|倒地|"
                          r"失去意识|失去知觉|不省人事)(过)?|"
                          r"不是(没有?反应|没有?意识|叫不醒|昏迷|没有?呼吸|不呼吸|没气)|"
                          r"\b(never|didn'?t|did not|hasn'?t|has not|haven'?t|have not|wasn'?t|was not|isn'?t|is not|not)\s+"
                          r"(ever\s+|really\s+|actually\s+)?(fall|fell|fallen|faint|fainted|collapse|collapsed|pass out|passed out|"
                          r"unconscious|unresponsive|on the (floor|ground)|lose consciousness|lost consciousness)\b", re.I)
ALMOST = re.compile(r"差点|差一点|几乎|险些|\balmost\b|\bnearly\b", re.I)


LOOP_REPEATS = 6   # a person calls three or four times; the recogniser going round, to the end of what it may write


def looped(text):
    """Whether the recogniser went round in a loop: one piece (a word, a Chinese character, or up to four of them) six
    times or more in a row, making up most of what it wrote. Noise came out as "help help help help…", which matched a
    call and told staff at once (review of 11/23, B-032)."""
    units = re.findall(r"[a-z0-9']+|[^\W\d_a-z]", (text or "").lower())
    total = len(units)
    if total < LOOP_REPEATS:
        return False
    for size in range(1, 5):
        for start in range(size):
            run, best = 1, 1
            for i in range(start + size, total - size + 1, size):
                run = run + 1 if units[i:i + size] == units[i - size:i] else 1
                best = max(best, run)
            if best >= LOOP_REPEATS and best * size >= .8 * total:
                return True
    return False


def unsaid(part):
    """A clause with what it says did not happen taken out ("他没有晕倒", "My dad is not unresponsive", "他不是没呼吸"),
    which is what telling staff and asking first both look in: only the telling did, and the asking read the denial as
    distress (review 8, B-030)."""
    return NOT_HAPPENED.sub(" ", denials_out(clean(part)))


# Who a clause is about, as far as its words say: a relation by name, a pronoun, or the speaker; None when it says no
# one, and goes on about whoever the clause before it was about. Relations first: "my dad" and "我爸爸" are the dad.
WHO = tuple((name, re.compile(words, re.I)) for name, words in (
    ("dad", r"爸爸|父亲|老爸|\bdad\b|\bfather\b|\bpapa\b"), ("mom", r"妈妈|母亲|老妈|\bmom\b|\bmum\b|\bmother\b|\bmama\b"),
    ("grandpa", r"爷爷|外公|姥爷|\bgrandpa\b|\bgrandfather\b"), ("grandma", r"奶奶|外婆|姥姥|\bgrandma\b|\bgrandmother\b"),
    ("husband", r"老公|丈夫|\bhusband\b"), ("wife", r"老婆|妻子|\bwife\b"), ("son", r"儿子|\bson\b"),
    ("daughter", r"女儿|\bdaughter\b"), ("partner", r"老伴"), ("child", r"孩子|\bchild\b|\bkid\b"),
    ("friend", r"朋友|\bfriend\b"), ("neighbour", r"邻居|\bneighbou?r\b"),
    ("someone", r"别人|有人|\bsomeone\b|\bsomebody\b|\ban? (old|elderly) (man|woman|lady|person)\b"),
    ("he", r"他|\bhe\b|\bhim\b|\bhis\b"), ("she", r"她|\bshe\b|\bher\b"), ("they", r"\bthey\b|\bthem\b|\btheir\b"),
    ("self", r"我|\bi\b|\bi'?m\b|\bme\b|\bmy\b")))
MEN, WOMEN = {"dad", "grandpa", "husband", "son"}, {"mom", "grandma", "wife", "daughter"}
ANYONE = {"partner", "child", "friend", "neighbour", "someone"}


def mentions(part):
    """Each person the clause names, (start, name), in order: "my" and "我" right before a relation are whose it is."""
    found = sorted((m.start(), m.end(), name) for name, words in WHO for m in words.finditer(part))
    relations = [start for start, _, name in found if name not in ("self", "he", "she", "they")]
    return [(start, name) for start, end, name in found
            if not (name == "self" and any(0 <= r - end <= 1 for r in relations))]


def who(part, at=None, after=-1):
    """Who the clause says did what is at `at` (where the fall, or the not getting up, is said): the nearest person
    named before it, at it included ("I fell" names its own subject), and after `after`. The first named anywhere took
    "I fell trying to help my dad" for the dad's fall, and the first before it took "My father was next to me when I
    fell" for the father's (reviews 10 and 11, B-030). None when nobody is named there."""
    named = mentions(part)
    if at is None:
        return named[0][1] if named else None
    before = [name for start, name in named if after < start <= at]
    if before:
        return before[-1]
    return None if after >= 0 else (named[0][1] if named else None)


def said_at(pattern, part):
    found = pattern.search(part)
    return found.start() if found else None


def same_person(a, b):
    """Whether two clauses' people can be one: the same, or a pronoun that fits ("my dad ... he")."""
    if a == b:
        return True
    if "self" in (a, b):
        return False
    if "they" in (a, b):
        return True
    return any(pronoun in (a, b) and ({a, b} - {pronoun}) <= (group | ANYONE)
               for pronoun, group in (("he", MEN), ("she", WOMEN)))


def fell_and_stuck(text):
    """Having fallen and not getting up, now: of themselves ("I fell and can't get up", one subject for both), or of
    someone they are with ("My dad fell and can't get up", "My grandpa just fell and isn't responding"; review
    of 09ac4cd), or someone with them not answering or not breathing. Not a fall that is past or a habit ("我去年摔倒
    了，他现在还是站不起来", "I fell last week. I can't get up before seven.": review of ab2cf17), not "almost",
    not a phone that is not responding, and not taken back.

    Each clause is about someone (who): a fall and not getting up go together only if they are of the same person, and
    being fine takes back only that person's fall. Two people other than the speaker were one: "我妈妈没事" took back the
    dad's fall, and "My dad fell. My mom can't get up." was one person's emergency (review 9, B-030). Not
    breathing or not answering is taken back only in its own clause: an emergency is not missed for a word of comfort
    beside it."""
    said = [clean(part) for part in CLAUSE_BREAK.split(text or "") if part.strip()]
    parts = [unsaid(part) for part in said]
    fine = [who(part, said_at(FINE_WORDS, part)) or "self" for part in said if FINE_WORDS.search(part)]
    for n, part in enumerate(parts):
        if NOT_NOW.search(part) or ALMOST.search(part):
            continue
        if GONE.search(part) and SOMEONE_ELSE.search(part) and not THINGS.search(part) and not FINE_WORDS.search(said[n]):
            return True   # "他晕倒了", "she's not breathing"
        fell_at = said_at(THEY_FELL, part)
        fell_at = said_at(FALLEN, part) if fell_at is None else fell_at
        if fell_at is None:
            continue
        fallen = who(part, fell_at) or "self"
        if any(same_person(fallen, person) for person in fine):
            continue
        for m in (n, n + 1)[:len(parts) - n]:
            stuck = parts[m]
            if NOT_NOW.search(stuck) or ALMOST.search(stuck) or THINGS.search(stuck):
                continue
            stuck_at = said_at(CANNOT_GET_UP, stuck)
            stuck_at = said_at(GONE, stuck) if stuck_at is None else stuck_at
            if stuck_at is None:
                continue
            # in the next clause, whoever it names; in the same one, whoever it names between the two: "I fell and my
            # father can't get up" is two people (review 11)
            who_stuck = who(stuck, stuck_at) if m != n else who(stuck, stuck_at, after=fell_at)
            if who_stuck is not None and not same_person(fallen, who_stuck):
                continue
            return True
    return False


def strong_call(text):
    said = clean(text)
    return bool(said) and STRONG_CALL.fullmatch(said) is not None


def call_level(text):
    """What a sentence asks of the Hub by its words alone, in any state: "tell" (staff at once), "ask" (whether to call
    staff, first), or None. Tell: a strong call, or a weak one beside a clause of distress, with nothing but asking
    nicely or hurrying beside it; or having fallen and not getting up, said of themselves and not taken back. Ask: any
    other call, or any other clause of distress (review of 11/23, B-011, B-030; review of 6f366f7)."""
    parts = [part for part in CLAUSE_BREAK.split(text or "") if part.strip() and not filler(part)]
    parts = [part for part in parts if not (POLITE_ONLY.fullmatch(clean(part)) or WHERE_ONLY.fullmatch(clean(part)))] or parts
    if not parts:
        return None
    strong = [strong_call(part) for part in parts]
    weak = [call_alone(part) and not s for part, s in zip(parts, strong)]
    calls = [s or w for s, w in zip(strong, weak)]
    # Distress in its own words, feeling unwell included ("我胸口好闷！救命！"), not a call word inside other talk
    # ("这个电视剧救命啊太好笑了")
    distress = [not c and by_rules(CALLS.sub(" ", unsaid(part))).kind == HELP for part, c in zip(parts, calls)]
    talk = [not c and not d for c, d in zip(calls, distress)]
    if fell_and_stuck(text):
        return "tell"
    if not any(talk) and (any(strong) or (any(weak) and any(distress))):
        return "tell"
    if any(calls) or any(distress):
        return "ask"
    return None


unprompted_call = call_level


def distress_only(text):
    """Every part of it a call or distress, nothing of ordinary talk: as the answer to "shall I call the staff?", that
    is a yes ("我起不来"), and "救命，太好笑了" is not (review of 6f366f7)."""
    parts = [part for part in CLAUSE_BREAK.split(text or "") if part.strip() and not filler(part)]
    parts = [part for part in parts if not (POLITE_ONLY.fullmatch(clean(part)) or WHERE_ONLY.fullmatch(clean(part)))]
    strong = [strong_call(part) or (not call_alone(part) and by_rules(CALLS.sub(" ", clean(part))).kind == HELP) for part in parts]
    # A weak call ("有人吗？") is no yes, even said again: it stays a question (review of ab2cf17)
    return bool(parts) and any(strong) and all(s or call_alone(part) for s, part in zip(strong, parts))


# What makes a sentence a call only by words people use for any favour ("帮我", "help", "需要人", "叫人", "快来"):
# awake, "帮我查一下天气" told staff at once (review of 11/23, B-012). Such a sentence is asked about first.
GENERIC_HELP = re.compile(r"(?<![帮幫])(帮(帮)?我|幫我)|需要(帮助|帮忙|人)|要(帮助|帮忙)|快来|(叫|喊|找)(一下|个|一个)?人|"
                          r"\bhelp( me)?\b|\bi need (someone|somebody|help|a hand)\b|\bget (someone|somebody|help)\b|"
                          r"\bcall (someone|somebody)\b", re.I)


def only_generic_help(text):
    """A call by the rules only for words said for any favour: without them, nothing in it is a call ("帮我叫个人给客人送
    毛巾", "Can you help me? I need someone to carry a bag.": review of 6f366f7)."""
    said = clean(text)
    if not said or strong_call(said) or call_alone(said):
        return False
    return by_rules(GENERIC_HELP.sub(" ", said)).kind != HELP


def explicit_help(text):
    """Said to the assistant: a call it acts on at once. Anything the rules call help that is more than words said for
    any favour, or a call in any state (call_level "tell")."""
    return call_level(text) == "tell" or (by_rules(text).kind == HELP and not only_generic_help(text) and distress_only(text))


# As an answer, or just after "I'm fine", someone not waking or collapsing is a call whoever it is said of; in talk only
# of a person ("灯没反应" is not one: twelfth and thirteenth reviews).
ANSWER_CALLS = re.compile(r"叫不醒|没(有)?反应|醒不过来|不省人事|\bcollapsed\b|unresponsive|won'?t wake|not responding|"
                          r"isn'?t responding|气短|气不够|看不清|看不见|眼前(有点)?模糊|视线模糊|"
                          r"(麻烦|请)(你们|你)?(过来|来一下|来看看|快来)|过来(一下|看看)(我)?", re.I)
# Asking someone over, which ANSWER_CALLS also holds: a call only beside something of the person (B-069)
COME_OVER = re.compile(r"(麻烦|请)(你们|你)?(过来|来一下|来看看|快来)|过来(一下|看看)(我)?", re.I)
# Spanish "no" before "estoy bien", read with its comma: "No estoy bien" is not fine, "No, estoy bien" is.
NO_ESTOY_BIEN = re.compile(r"\bno\s+(no\s+)?estoy bien|\bestoy bien\s*\?\s*no\b", re.I)


def by_rules(text, asking=False):
    """asking: the Hub has just asked whether they need help, so a bare yes or no answers that. A sentence that is no
    answer as written, and is nothing but fine once "我没事" misheard is read as it (MISHEARD_FINE), is fine (B-179)."""
    meaning = _by_rules(text, asking)
    if meaning.kind not in (UNCLEAR, NONE) or alarm_kept(text) or asked(text):
        return meaning
    said = clean(text)
    heard = MISHEARD_FINE.sub("没事", said)
    if heard != said and only_fine(heard) and _by_rules(heard, asking).kind == FINE:
        return Meaning(FINE)
    return meaning


def _by_rules(text, asking=False):
    if asking and (NO_ESTOY_BIEN.search(text or "") or ANSWER_CALLS.search(clean(text))):
        return Meaning(HELP)
    said = clean(text)
    if not said:
        return Meaning(NONE)
    rest = denials_out(said)
    negated = rest != said
    if not asking and ABILITY_WORDS.search(said) and not _distress(ABILITY_WORDS.sub(" ", said)):
        return Meaning(ABILITIES)
    if not asking and not _distress(said) and not light_change(said):
        if DATE_WORDS.search(said):
            return Meaning(DATE)
        if TIME_WORDS.search(said):
            return Meaning(TIME)
    change = light_change(said)
    if change and asking and not LIGHT_WORD.search(said):
        change = {}   # an answer that only sounds like the light ("I see stars") goes to the model instead
    if change:
        rest = HELP_ME_DO.sub(" ", rest)   # "can you help me turn on the light" asks for the light
    if change and not CALLS.search(rest):
        rest = POLITE.sub(" ", rest)   # "帮我开一下灯" asks for the light, not for help
    elif not asking and not NEEDS_A_PERSON.search(said):
        errand = ERRAND.search(rest)
        if errand:   # the asking for a thing is not help; the rest of the sentence still is heard for it
            rest = rest[:errand.start()] + " " + rest[errand.end():]
    if CALLS.search(rest) or HELP_WORDS.search(rest):
        return Meaning(HELP)
    if asking and (ASKING_HELP.search(said) or NOT_FINE.search(said)):
        return Meaning(HELP)
    if UNWELL.search(rest):   # even beside "我没事": "我没事，就是胸口有点闷" is not fine (fifth review)
        return Meaning(HELP, source="rules" if asking else "unwell")   # asked about first, unless it answers the question
    if fainted(said) and (asking or self_fainted(said) or not others_fainted(said)):
        return Meaning(HELP)
    if asking and UNSURE.search(said) and not FALLEN.search(rest):
        return Meaning(UNCLEAR)
    # a clause that keeps the alarm ("不用关闭警报") says nothing of being fine: its "不用" is no fine word (review P3DC)
    kept = alarm_kept(text)
    fine = FINE_WORDS.search(clean(_kept_out(text)) if kept else said) or \
        (negated and not (FALLEN.search(rest) or HELP_WORDS.search(rest)))
    # asked, not answered: "我没事？", "I'm fine?", "我没事对吧" said to the question ended it (review P3DH)
    fine = fine and not asked(text)
    if FALLEN.search(rest) and not fine:
        return Meaning(HELP)
    if not asking and DISMISS_WORDS.fullmatch(said):
        return Meaning(DISMISS)
    # the alarm sent away is not a fine word, so a fall beside it was a fall above; on its own it is fine (B-179)
    fine = not kept and (fine or (ALARM_OFF.search(said) and only_fine(said)))   # the alarm kept is never fine
    if fine and asking and not only_fine(said):
        return Meaning(UNCLEAR)   # fine beside anything else: the model, or the question again (eleventh review)
    if fine:
        return Meaning(FINE)
    if STOP_WORDS.match(said):
        return Meaning(STOP)
    if asking and YES_WORDS.match(said):
        return Meaning(HELP)
    if asking and NO_WORDS.match(said) and not asked(text):
        return Meaning(FINE)
    if not asking and not SOMEONE_ELSES.search(said):
        if VOLUME_DOWN.search(said):
            return Meaning(VOLUME, volume="down")
        if VOLUME_UP.search(said):
            return Meaning(VOLUME, volume="up")
    if change:
        return Meaning(LIGHT, change)
    return Meaning(UNCLEAR if asking else NONE)
