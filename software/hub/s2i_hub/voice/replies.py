"""What the assistant says, in each language its voice speaks (Qwen3-TTS: worker.py). Spoken words, as a kind carer
would say them, not written ones: the user found the first, formal wording mechanical (11/19). Cantonese is answered in
Mandarin, which has no Cantonese voice yet; a language with no table at all is answered in the room's own."""

# The replies whose kept speech may be made again nearer its voice (worker.tidy, B-175). Only everyday ones: the question
# after someone, calling for help, what staff were told, the alarm and "那就好" are never replaced, since a take that
# dropped one word ("联系不上" said as "联系上") would say the opposite of what happened (review P3CV).
RETAKE_KEYS = ("awake", "abilities", "ok", "lights_away", "not_understood", "thinking", "bye", "test")

REPLIES = {
    "zh": {
        "help_unset": "好，我已经发出求助警报，但现在联系不上工作人员。请你大声呼救，或者打电话找人帮忙。",
        "told_unset": "我已经发出求助警报，但还没联系上工作人员。请你大声呼救，或者打电话找人帮忙。",
        "help_trying": "好，我马上联系工作人员。你先别乱动。",
        "told_trying": "求助警报已经启动，我正在联系工作人员。",
        "told_sent": "求助通知已经发出去了，正在等工作人员确认。",
        "fine_noted": "好，我会转告工作人员。",
        "ask": "你还好吗？要不要我叫人来帮你呀？没事的话，跟我说一声“我没事”就好。",
        "ask_again": "我刚才没听清楚。你还好吗？要叫人来帮你吗？没事的话，说一声“我没事”就好。",
        "fine": "那就好，没事就好。有事随时叫我哦。",
        "fine_floor": "好。要是你还在地上，过两三分钟我再问问你；那时没回答，我就请工作人员过来看看。",
        "fine_told": "好，我跟工作人员说一声。他们已经在过来的路上了。",
        "fine_stopped": "好，警报关掉了。我会告诉工作人员你说没事。",
        "fine_stopped_quiet": "好，警报关掉了。有事随时叫我哦。",
        "help": "好，我马上叫工作人员过来。你先别乱动，他们很快就到。",
        "told": "我已经叫工作人员了，你别着急，他们马上就来。",
        "awake": "我在呢，怎么啦？",
        "confirm_help": "要不要我现在就叫工作人员过来？",
        "abilities": "我能帮你开灯关灯、换颜色、调亮暗，开勿扰，请人来打扫，调我说话的音量，告诉你雷达看到你在干什么，还能报时、陪你聊聊天。你要是摔倒了，我会先问问你，需要的话马上叫工作人员。",
        "ok": "好，没问题。",
        "light_none": "我还不知道之前是什么样子。你想换成什么颜色？",
        "lights_away": "灯带现在好像没连上，暂时调不了。",
        "not_understood": "不好意思，我没听明白，你能再说一遍吗？",
        "thinking": "嗯，我想一下。",
        "bye": "好的，有需要再叫我。",
        "test": "你好呀，我是小i。",
    },
    "en": {
        "help_unset": "Okay, I've raised the alarm, but I can't reach the staff right now. Please call out for help, or phone someone.",
        "told_unset": "I've raised the alarm, but I haven't reached the staff. Please call out for help, or phone someone.",
        "help_trying": "Okay, I'm contacting the staff now. Try not to move.",
        "told_trying": "The alarm is on, and I'm trying to reach the staff.",
        "told_sent": "The call for help has gone out. I'm waiting for the staff to confirm.",
        "fine_noted": "Okay, I'll pass that on to the staff.",
        "ask": "Are you okay? Do you want me to get someone to help? If you're fine, just tell me \"I'm fine\".",
        "ask_again": "Sorry, I didn't quite catch that. Are you okay? Should I get someone? If you're fine, just say \"I'm fine\".",
        "fine": "Oh good, glad you're okay. Just call me if you need anything.",
        "fine_floor": "Okay. If you're still on the floor, I'll check on you again in a few minutes, and if you don't answer then, I'll ask the staff to come and check.",
        "fine_told": "Okay, I'll let the staff know. They're already on their way.",
        "fine_stopped": "Okay, I've turned the alarm off. I'll let the staff know you said you're fine.",
        "fine_stopped_quiet": "Okay, I've turned the alarm off. Just call me if you need anything.",
        "help": "Okay, I'm getting the staff right now. Try not to move, they'll be here soon.",
        "told": "I've called the staff. Don't worry, they're coming.",
        "awake": "I'm here, what's up?",
        "confirm_help": "Do you want me to call the staff now?",
        "abilities": "I can turn the lights on or off and change their colour and brightness, turn on do not disturb, ask housekeeping to clean, change my volume, tell you what the radar sees of you, tell you the time, and chat. And if you fall, I'll check on you and call the staff if you need them.",
        "ok": "Sure thing.",
        "light_none": "I don't know how it was before yet. Which colour would you like?",
        "lights_away": "Looks like the light strip isn't connected right now.",
        "not_understood": "Sorry, I didn't quite get that. Could you say it again?",
        "thinking": "Hmm, let me think.",
        "bye": "Okay, just call me if you need me.",
        "test": "Hi there, I'm FallSentry.",
    },
    "ja": {
        "help_unset": "わかりました。警報を出しましたが、今スタッフに連絡できません。大きな声で助けを呼ぶか、電話で誰かを呼んでください。",
        "told_unset": "警報を出しましたが、まだスタッフに連絡できていません。大きな声で助けを呼ぶか、電話で誰かを呼んでください。",
        "help_trying": "わかりました。今スタッフに連絡します。動かないでください。",
        "told_trying": "警報を出しました。今スタッフに連絡しています。",
        "told_sent": "呼び出しを送りました。スタッフの確認を待っています。",
        "fine_noted": "わかりました。スタッフに伝えます。",
        "ask": "大丈夫ですか？助けが必要ですか？大丈夫なら、「大丈夫」と言ってください。",
        "ask_again": "よく聞こえませんでした。助けが必要ですか？大丈夫なら、「大丈夫」と言ってください。",
        "fine": "よかった。何かあったら、いつでも呼んでくださいね。",
        "fine_floor": "わかりました。まだ床にいるようなら、数分後にもう一度声をかけます。そのとき返事がなければ、スタッフを呼びます。",
        "fine_told": "わかりました。スタッフに伝えます。もう向かっています。",
        "fine_stopped": "わかりました。警報を止めました。大丈夫だとスタッフに伝えます。",
        "fine_stopped_quiet": "わかりました。警報を止めました。何かあったら、いつでも呼んでくださいね。",
        "help": "わかりました。すぐにスタッフに知らせます。動かずに待っていてください。",
        "told": "スタッフを呼びました。心配しないで、すぐ来ますからね。",
        "awake": "はい、どうしましたか？",
        "confirm_help": "今すぐスタッフを呼びましょうか？",
        "abilities": "ライトのオンオフや色と明るさの変更、おやすみモード、清掃の依頼、私の音量調整、レーダーが見ているあなたの様子のお知らせ、時刻のお知らせ、おしゃべりができます。転んだときは声をかけて、必要ならスタッフを呼びます。",
        "ok": "はい、わかりました。",
        "light_none": "前の色がまだわかりません。何色にしますか？",
        "lights_away": "今、ライトがつながっていません。",
        "not_understood": "すみません、もう一度言ってください。",
        "thinking": "ええと、ちょっと考えますね。",
        "bye": "わかりました。また呼んでくださいね。",
        "test": "こんにちは、FallSentryです。",
    },
    "ko": {
        "help_unset": "알겠습니다. 경보를 울렸지만 지금 직원에게 연락이 되지 않아요. 큰 소리로 도움을 요청하거나 전화로 사람을 불러 주세요.",
        "told_unset": "경보를 울렸지만 아직 직원에게 연락이 되지 않았어요. 큰 소리로 도움을 요청하거나 전화로 사람을 불러 주세요.",
        "help_trying": "알겠습니다. 지금 직원에게 연락할게요. 움직이지 마세요.",
        "told_trying": "경보를 울렸고, 지금 직원에게 연락하고 있어요.",
        "told_sent": "도움 요청을 보냈어요. 직원의 확인을 기다리고 있어요.",
        "fine_noted": "알겠습니다. 직원에게 전할게요.",
        "ask": "괜찮으세요? 도움이 필요하세요? 괜찮으시면 \"괜찮아요\"라고 말해 주세요.",
        "ask_again": "잘 못 들었어요. 도움이 필요하세요? 괜찮으시면 \"괜찮아요\"라고 말해 주세요.",
        "fine": "다행이에요. 필요하면 언제든 불러 주세요.",
        "fine_floor": "알겠습니다. 아직 바닥에 계시면 몇 분 뒤에 다시 여쭤볼게요. 그때 대답이 없으면 직원을 부를게요.",
        "fine_told": "알겠습니다. 직원에게 전할게요. 이미 오고 있어요.",
        "fine_stopped": "알겠습니다. 경보를 껐어요. 괜찮다고 하셨다고 직원에게 전할게요.",
        "fine_stopped_quiet": "알겠습니다. 경보를 껐어요. 필요하면 언제든 불러 주세요.",
        "help": "알겠습니다. 지금 바로 직원에게 알릴게요. 움직이지 말고 기다려 주세요.",
        "told": "직원을 불렀어요. 걱정 마세요, 곧 올 거예요.",
        "awake": "네, 무슨 일이세요?",
        "confirm_help": "지금 직원을 부를까요?",
        "abilities": "조명을 켜고 끄거나 색과 밝기를 바꾸고, 방해 금지를 켜고, 청소를 요청하고, 제 목소리 크기를 바꾸고, 레이더가 보는 당신의 모습을 알려 드리고, 시간을 알려 드리고, 이야기도 할 수 있어요. 넘어지시면 괜찮은지 여쭤보고 필요하면 직원을 부를게요.",
        "ok": "네, 알겠어요.",
        "light_none": "이전 색을 아직 몰라요. 어떤 색으로 할까요?",
        "lights_away": "지금 조명이 연결되어 있지 않아요.",
        "not_understood": "죄송해요, 다시 말씀해 주시겠어요?",
        "thinking": "음, 잠깐 생각해 볼게요.",
        "bye": "네, 필요하면 또 불러 주세요.",
        "test": "안녕하세요, FallSentry입니다.",
    },
    "es": {
        "help_unset": "De acuerdo, he activado la alarma, pero ahora no puedo avisar al personal. Pida ayuda en voz alta o llame a alguien por teléfono.",
        "told_unset": "He activado la alarma, pero no he podido avisar al personal. Pida ayuda en voz alta o llame a alguien por teléfono.",
        "help_trying": "De acuerdo, estoy avisando al personal. No se mueva.",
        "told_trying": "La alarma está activada y estoy intentando avisar al personal.",
        "told_sent": "El aviso de ayuda se ha enviado. Estoy esperando que el personal lo confirme.",
        "fine_noted": "De acuerdo, se lo diré al personal.",
        "ask": "¿Está bien? ¿Necesita ayuda? Si está bien, diga «estoy bien».",
        "ask_again": "No le he entendido. ¿Necesita ayuda? Si está bien, diga «estoy bien».",
        "fine": "Qué bien, me alegro. Llámeme si necesita algo.",
        "fine_floor": "De acuerdo. Si sigue en el suelo, volveré a preguntarle en unos minutos, y si no responde, avisaré al personal.",
        "fine_told": "De acuerdo, se lo diré al personal. Ya vienen de camino.",
        "fine_stopped": "De acuerdo, he apagado la alarma. Le diré al personal que está bien.",
        "fine_stopped_quiet": "De acuerdo, he apagado la alarma. Llámeme si necesita algo.",
        "help": "De acuerdo, aviso al personal ahora mismo. No se mueva, llegarán pronto.",
        "told": "Ya he llamado al personal. Tranquilo, ya vienen.",
        "awake": "Aquí estoy, ¿qué pasa?",
        "confirm_help": "¿Quiere que avise al personal ahora?",
        "abilities": "Puedo encender o apagar la luz y cambiar su color y brillo, activar no molestar, pedir limpieza, cambiar mi volumen, decirle lo que el radar ve de usted, decirle la hora y conversar. Si se cae, le preguntaré si está bien y avisaré al personal si lo necesita.",
        "ok": "Claro que sí.",
        "light_none": "Todavía no sé cómo estaba antes. ¿Qué color quieres?",
        "lights_away": "La tira de luz no está conectada ahora.",
        "not_understood": "Perdone, no le he entendido. ¿Puede repetirlo?",
        "thinking": "Mmm, déjeme pensar.",
        "bye": "De acuerdo, llámeme si me necesita.",
        "test": "Hola, soy FallSentry.",
    },
    "fr": {
        "help_unset": "D'accord, j'ai déclenché l'alarme, mais je ne peux pas joindre le personnel pour l'instant. Appelez à l'aide ou téléphonez à quelqu'un.",
        "told_unset": "J'ai déclenché l'alarme, mais je n'ai pas pu joindre le personnel. Appelez à l'aide ou téléphonez à quelqu'un.",
        "help_trying": "D'accord, je contacte le personnel. Ne bougez pas.",
        "told_trying": "L'alarme est déclenchée et j'essaie de joindre le personnel.",
        "told_sent": "L'appel à l'aide est parti. J'attends que le personnel le confirme.",
        "fine_noted": "D'accord, je le dirai au personnel.",
        "ask": "Ça va ? Avez-vous besoin d'aide ? Si tout va bien, dites « ça va ».",
        "ask_again": "Je n'ai pas bien entendu. Avez-vous besoin d'aide ? Si tout va bien, dites « ça va ».",
        "fine": "Tant mieux, je suis content. Appelez-moi si besoin.",
        "fine_floor": "D'accord. Si vous êtes encore au sol, je vous redemanderai dans quelques minutes, et sans réponse, je préviendrai le personnel.",
        "fine_told": "D'accord, je le dirai au personnel. Ils sont déjà en route.",
        "fine_stopped": "D'accord, j'ai arrêté l'alarme. Je dirai au personnel que vous allez bien.",
        "fine_stopped_quiet": "D'accord, j'ai arrêté l'alarme. Appelez-moi si besoin.",
        "help": "D'accord, je préviens le personnel tout de suite. Ne bougez pas, ils arrivent.",
        "told": "J'ai appelé le personnel. Ne vous inquiétez pas, ils arrivent.",
        "awake": "Je suis là, qu'est-ce qu'il y a ?",
        "confirm_help": "Voulez-vous que j'appelle le personnel maintenant ?",
        "abilities": "Je peux allumer ou éteindre la lumière et changer sa couleur et sa luminosité, activer ne pas déranger, demander le ménage, changer mon volume, vous dire ce que le radar voit de vous, donner l'heure et discuter. Si vous tombez, je vous demanderai si ça va et j'appellerai le personnel si besoin.",
        "ok": "Très bien, c'est fait.",
        "light_none": "Je ne sais pas encore comment c'était avant. Quelle couleur veux-tu ?",
        "lights_away": "Le ruban lumineux n'est pas connecté pour le moment.",
        "not_understood": "Pardon, je n'ai pas compris. Pouvez-vous répéter ?",
        "thinking": "Hmm, laissez-moi réfléchir.",
        "bye": "D'accord, appelez-moi si vous avez besoin.",
        "test": "Bonjour, je suis FallSentry.",
    },
    "de": {
        "help_unset": "In Ordnung, ich habe Alarm ausgelöst, kann das Personal aber gerade nicht erreichen. Rufen Sie laut um Hilfe oder rufen Sie jemanden an.",
        "told_unset": "Ich habe Alarm ausgelöst, aber das Personal noch nicht erreicht. Rufen Sie laut um Hilfe oder rufen Sie jemanden an.",
        "help_trying": "In Ordnung, ich verständige das Personal. Bitte bewegen Sie sich nicht.",
        "told_trying": "Der Alarm ist ausgelöst, und ich versuche, das Personal zu erreichen.",
        "told_sent": "Der Hilferuf ist gesendet. Ich warte, bis das Personal ihn bestätigt.",
        "fine_noted": "In Ordnung, ich sage es dem Personal.",
        "ask": "Geht es Ihnen gut? Brauchen Sie Hilfe? Wenn alles in Ordnung ist, sagen Sie „mir geht's gut“.",
        "ask_again": "Ich habe Sie nicht verstanden. Brauchen Sie Hilfe? Wenn alles in Ordnung ist, sagen Sie „mir geht's gut“.",
        "fine": "Schön, das freut mich. Rufen Sie mich, wenn Sie etwas brauchen.",
        "fine_floor": "In Ordnung. Wenn Sie noch am Boden sind, frage ich in ein paar Minuten noch einmal nach, und ohne Antwort sage ich dem Personal Bescheid.",
        "fine_told": "In Ordnung, ich sage es dem Personal. Es ist schon unterwegs.",
        "fine_stopped": "In Ordnung, ich habe den Alarm ausgeschaltet. Ich sage dem Personal, dass es Ihnen gut geht.",
        "fine_stopped_quiet": "In Ordnung, ich habe den Alarm ausgeschaltet. Rufen Sie mich, wenn Sie etwas brauchen.",
        "help": "In Ordnung, ich sage dem Personal sofort Bescheid. Bitte bewegen Sie sich nicht, es kommt gleich.",
        "told": "Ich habe das Personal gerufen. Keine Sorge, es kommt gleich.",
        "awake": "Ich bin da, was gibt's?",
        "confirm_help": "Soll ich jetzt das Personal rufen?",
        "abilities": "Ich kann das Licht ein- und ausschalten und Farbe und Helligkeit ändern, Bitte nicht stören einschalten, den Zimmerservice zum Putzen rufen, meine Lautstärke ändern, Ihnen sagen, was das Radar von Ihnen sieht, die Uhrzeit sagen und plaudern. Wenn Sie stürzen, frage ich, ob alles in Ordnung ist, und rufe bei Bedarf das Personal.",
        "ok": "Alles klar.",
        "light_none": "Ich weiß noch nicht, wie es vorher war. Welche Farbe möchtest du?",
        "lights_away": "Der Lichtstreifen ist gerade nicht verbunden.",
        "not_understood": "Entschuldigung, das habe ich nicht verstanden. Können Sie es wiederholen?",
        "thinking": "Hm, einen Moment, ich überlege.",
        "bye": "Gut, rufen Sie mich, wenn Sie mich brauchen.",
        "test": "Hallo, ich bin FallSentry.",
    },
}
LANGUAGES = {"zh": "中文", "en": "English", "ja": "日本語", "ko": "한국어", "es": "Español", "fr": "Français", "de": "Deutsch"}
# What the recogniser hears, and the voice used to answer each.
HEARD = {"zh": "zh", "yue": "zh", "en": "en", "ja": "ja", "ko": "ko", "es": "es", "fr": "fr", "de": "de"}


def reply(key, lang, default="zh"):
    lang = HEARD.get(lang, lang)
    table = REPLIES.get(lang) or REPLIES.get(default) or REPLIES["zh"]
    return table[key], (lang if lang in REPLIES else default if default in REPLIES else "zh")


WEEKDAYS = {"zh": "星期一 星期二 星期三 星期四 星期五 星期六 星期日", "ja": "月曜日 火曜日 水曜日 木曜日 金曜日 土曜日 日曜日",
            "ko": "월요일 화요일 수요일 목요일 금요일 토요일 일요일",
            "en": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday",
            "es": "lunes martes miércoles jueves viernes sábado domingo",
            "fr": "lundi mardi mercredi jeudi vendredi samedi dimanche",
            "de": "Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag"}
MONTHS = {"en": "January February March April May June July August September October November December",
          "es": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
          "fr": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
          "de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember"}


def _zh_part(hour):
    return ("凌晨" if hour < 5 else "早上" if hour < 8 else "上午" if hour < 11 else "中午" if hour < 13 else
            "下午" if hour < 18 else "晚上")


def clock(kind, lang, now):
    """The time or the date in words, from the computer's clock: the model once said the 26th on the 19th."""
    lang = HEARD.get(lang, lang)
    lang = lang if lang in WEEKDAYS else "zh"
    h, m = now.hour, now.minute
    h12 = h % 12 or 12
    weekday = WEEKDAYS[lang].split()[now.weekday()]
    month = MONTHS[lang].split()[now.month - 1] if lang in MONTHS else now.month
    if kind == "time":
        return {"zh": f"现在是{_zh_part(h)}{h12}点{m:02d}分。", "ja": f"今は{h}時{m}分です。",
                "ko": f"지금은 {'오전' if h < 12 else '오후'} {h12}시 {m}분이에요.",
                "en": f"It's {h12}:{m:02d} {'in the morning' if h < 12 else 'in the afternoon' if h < 18 else 'in the evening'}.",
                "es": f"Son las {h}:{m:02d}.", "fr": f"Il est {h} h {m:02d}.", "de": f"Es ist {h}:{m:02d} Uhr."}[lang]
    return {"zh": f"今天是{now.month}月{now.day}日，{weekday}。", "ja": f"今日は{now.month}月{now.day}日、{weekday}です。",
            "ko": f"오늘은 {now.month}월 {now.day}일 {weekday}이에요.", "en": f"Today is {weekday}, {month} {now.day}.",
            "es": f"Hoy es {weekday}, {now.day} de {month}.", "fr": f"Nous sommes le {weekday} {now.day} {month}.",
            "de": f"Heute ist {weekday}, der {now.day}. {month}."}[lang]
