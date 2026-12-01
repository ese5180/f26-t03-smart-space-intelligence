"""The voice assistant inside the Hub: the speaker node's link, the voice worker with the models, and the
conversation, joined up.

The microphone comes in on the link's thread and goes straight to the worker (worker_client.py), a process of its
own in the voice environment; what the node hears while its own speaker sounds is not sent, and the worker is told to
start afresh after it, so the assistant never answers itself. Sentences and wake words come back to the Hub's event
loop for the assistant. Speech goes the other way: the worker makes it once and keeps it on disk; the Hub keeps the
phrases it has used in memory too, and streams them to the node.

With voice.gpu off (Save graphics memory) the worker hears with SenseVoice on the CPU, speaks only phrases already
made, and the language model is unloaded from LM Studio; the rules alone decide what was meant.
What was said stays in memory for the page; the timeline keeps what it meant, and the words only with keep_text.
"""
import array
import asyncio
import contextvars
from collections import deque
from difflib import SequenceMatcher
import itertools
import math
import queue
from pathlib import Path
import threading
import time

from . import brain, llm, lmstudio, replies, room_facts
from . import understand as U
from .assistant import CONFIRM_MS, HEARING_MOST_MS, Assistant
from .gateway_link import GatewayLink
from .llamaserver import let_go
from .link import MIC_PLAYING, NodeLink, RATE, find_port
from .worker_client import WorkerClient, missing

LIGHT_STEP_MIN, LIGHT_STEP_MAX = 5, 100
SPEECH_WAIT_S = 30           # a first phrase may wait for the speech model to load
ALERT_VOLUME = 60            # the question, "staff are told", "help" and the siren are never quieter than this
QUIET_VOLUME = 35            # the question about someone up at night: soft, and still heard (the user, 11/24, B-039)
ALERT_KEYS = ("ask", "ask_again", "told", "help", "fine_floor", "fine_told", "confirm_help", "help_unset", "told_unset",
              "help_trying", "told_trying", "told_sent", "fine_noted", "fine_stopped", "fine_stopped_quiet")
PIECE_WAIT_S = 30            # and then each piece: with a slow GPU a later clause can take this long
HISTORY_S = 120              # earlier exchanges this recent are given to the brain, so that follow-ups make sense
LLM_CHECK_S = 60             # after the model fails to answer, LM Studio is checked (and the model loaded) this often
LLM_IDLE_S = 60              # energy saving: the language model leaves the graphics card this long after it was wanted
WARM_WAIT_S = 10             # a sentence waits this long for the language model being loaded and warmed, on waking:
                             # with its 8 s after (llm.TIMEOUT_S), within the 20 s a sentence is waited on (review of P3AR)
LANGUAGE_NAMES = {"zh": "simplified Chinese", "en": "English", "ja": "Japanese", "ko": "Korean", "es": "Spanish",
                  "fr": "French", "de": "German"}
RECENT = 20                  # the conversation shown on the Voice page, kept in memory only
DEFAULT_PYTHON = Path.home() / ".s2i" / "venvs" / "voice" / "Scripts" / "python.exe"


def wake_words_in(saying, stop=False):
    """Whether what it is saying holds its own name (or, for stop, "别说了"), which the spotter would hear in its own
    voice (the test phrase does)."""
    text = (saying or {}).get("text", "").lower()
    return any(word in text for word in (("别说了",) if stop else ("小i", "s2i", "小爱")))


from ..clock import wall_ms  # noqa: E402  the Hub's own steady clock, so the two never disagree (B-054)

# The microphone stream what the assistant is acting on was heard in, for as long as it acts on it (VoiceService._hear)
HEARD_IN = contextvars.ContextVar("heard_in", default=None)
# when a heard sentence's time is up: all its clauses share it, so its waits and requests to the model together stay
# within the HEARING_MOST_MS a sentence is worked on (review of P3AS: 10 s and 8 s for each clause)
DEADLINE = contextvars.ContextVar("deadline", default=None)
SENTENCE_BUDGET_S = 18
CLOSE_WAIT_S = 15            # a shut-down assistant waits this long for its loader; past it, the loader stands aside


def chime():
    """C5 E5 G5 C6, made here so that a question follows it without a gap."""
    out = array.array("h")
    for freq, ms in ((523, 140), (659, 140), (784, 140), (1047, 260)):
        n = RATE * ms // 1000
        fade = RATE * 5 // 1000
        for i in range(n):
            edge = min(i, n - 1 - i, fade) / fade
            out.append(int(16000 * edge * math.sin(2 * math.pi * freq * i / RATE)))
    out.extend([0] * (RATE * 150 // 1000))
    return out.tobytes()


CHIME = chime()


class Retired:
    """What an assistant whose room the speaker no longer serves may still do: a call heard there, or an answer to
    its question, goes to that room by the rules its stream had when it ended (review 22A); the model is still
    asked; nothing is said, sounded or scheduled on the speaker, which serves another room now."""

    def __init__(self, service, room, stream):
        self.service, self.room, self.stream = service, room, stream

    def spoken(self, answer):
        hub = self.service.hub
        if answer not in ("help", "fine") or self.room not in hub.states:
            return []
        if not self.service.stream_open.get(self.stream):
            if answer == "help":
                hub.voice_note(self.room, {"meaning": "unconfirmed_help", "earlier_stream": True}, "")
            return []
        return hub.spoken(self.room, answer)

    async def llm(self, text, asking):
        return await self.service.llm(text, asking)

    async def think(self, text, lang, named=True):
        return await self.service.think(text, lang, named)

    def heard_back(self, text):
        return self.service.heard_back(text)

    @staticmethod
    def retired():
        """Nothing can be asked from here: a call only the model heard is told of, not asked about (Assistant._care_answer)."""
        return True

    def __getattr__(self, name):
        return lambda *args, **kwargs: None   # say, stop, sound, later, lights...


class VoiceService:
    def __init__(self, hub, models_dir, python=None, link=None, worker=None):
        self.hub = hub
        self.models = Path(models_dir)
        self.python = Path(python) if python else DEFAULT_PYTHON
        self.loop = None
        self.link = link
        self.worker = worker
        self.assistant = Assistant(hub.settings, self)
        # the microphone stream the worker is hearing, and each one's room, so what it heard of an earlier one is not
        # taken for the room's now (reviews 15 and 16, B-103)
        self.stream = 0
        self.stream_rooms = {}
        self.stream_open = {}    # each stream past: whether a clear call in it would have told staff then (B-103)
        self.stream_lock = threading.Lock()
        self.problem = None
        self.llm_problem = None
        self.muted = False
        self.cache = {}                 # (text, lang) -> speech made this run
        self.echo = None                # the echo canceller's last report: how much of its own voice it took out
        self.speed_changes = 0          # speech asked for before a speed change is not kept
        self.speech_made = None         # the last streamed sentence: first sound, and how fast the voice was made
        self.pending = {}               # speech request id -> future
        self.streams = {}               # streamed speech request id -> asyncio.Queue of pieces, ended by None
        self.saying_task = None         # what say() is still fetching, cancelled by the next say or a stop
        self.llm_checked = -LLM_CHECK_S  # when LM Studio was last checked after a failed answer
        self.llm_wanted = -LLM_IDLE_S    # when the language model was last wanted: woken, asking, or a sentence for it
        self._ready_for = None           # (mode, address, model) loaded and warmed: llm_ready
        self._settle_again = False       # the loader is to look at the settings once more before it stops
        self._failed_for = None          # the (mode, address, model) whose loading failed last, kept from again a while
        self.closed = False              # shut down: this one loads and lets go of nothing more (review of P3AT)
        # which assistant this is: one made after it takes the model over (Hub.llm_lock; review of P3AU)
        made = getattr(hub, "llm_generation", 0)
        self.generation = (made if isinstance(made, int) else 0) + 1
        try:
            hub.llm_generation = self.generation
        except AttributeError:
            pass
        self._own_lock = None
        self.llm_loaded = False          # on the graphics card, warmed or not: what energy saving lets go
        self.llm_failed = False          # the last loading did not end loaded and warmed: tried again after LLM_CHECK_S
        self.model_task = getattr(self, "model_task", None)   # loading or letting go of it
        self.ids = itertools.count(1)
        self.heard_count = 0
        self.saying = None              # what is being said now, for the page
        self.prepared = None
        self.in_hand = []   # when each sentence handed to the assistant came, until it has been worked on (gateway)
        self.recent = deque(maxlen=RECENT)
        self.light_before = None   # the strip before the last spoken change: what "换回之前的颜色" puts back (11/29)
        self.said_log = deque(maxlen=8)   # (time, its own words, cleaned): heard back, they are no one's call (echo)

    @property
    def settings(self):
        return self.hub.settings["voice"]

    @property
    def mode(self):
        return "full" if self.settings["gpu"] else "light"

    def gateway(self):
        """The room the assistant serves. On auto: the room whose gateway has the speaker node, kept while a
        conversation, a question or an alarm is under way; without one, the first real gateway that is connected. The Hub's
        own command line names the gateway twice (searched for, and by its address), and the assistant followed the first
        even while only the second was connected, so it never asked after anyone (backend review, 11/21). Not the room
        with someone to ask after: the speaker is in one room, and a "fine" heard there ended another room's check-in
        (third review). Two rooms of their own need the gateway named in Voice."""
        wanted = self.settings["gateway"]
        current = getattr(self, "_voice_room", None)
        if wanted != "auto" and wanted in self.hub.states:
            # named in Voice: that room, and the same change of stream as on auto when it is another (review 17)
            choice = wanted
        elif current in self.hub.states and self._busy():
            # On auto, the room with the speaker node, and the same room for as long as a conversation, a question or
            # an alarm lasts: following whichever gateway was connected first, a link blinking in the middle of one put
            # its answers and its call in another room than its sound (review of 11/23, B-103)
            return current
        else:
            real = [g for g, s in self.hub.states.items() if s.kind == "gateway"]
            connected = [g for g in real if self.hub.states[g].connected]
            speaker = [g for g in real if (getattr(self.hub, "gateway_nodes", {}).get(g) or {}).get("speaker")]
            choice = (next((g for g in speaker if g in connected), None) or (speaker[0] if speaker else None)
                      or (current if current in connected else None)
                      or (connected or real or list(self.hub.states) or [None])[0])
        if current is not None and choice != current and self._in_hand():
            # a sentence heard here is worked on here first: queued, or waiting on the model, and taken up after the
            # change, it was answered with the next room's question, and told staff by its rules (review 21A)
            return current
        if current is not None and choice != current:
            self.stream_rooms.setdefault(self.stream, current)   # the stream ending was the last room's
        self._voice_room = choice
        if current is not None and choice != current:
            ended = self.stream
            self.new_stream()   # another room: what was heard is the last room's (review 16)
            if getattr(self, "assistant", None) is not None:
                self._another_assistant(current, ended, choice)
        return choice

    def _another_assistant(self, room, stream, choice):
        """The next room gets an assistant of its own, with that room's check-in or alarm taken up before anything is
        heard there (review 20B). The last room's stops what it says and is left with what it still has in hand,
        whose word reaches only its own room, by its stream's rules: one shared, an answer still waiting on the model
        when the change could wait no longer took the next room's question as answered (review 22A)."""
        old = self.assistant
        old.another_room({}, wall_ms())   # stopped while it can still stop the speaker
        old.act = Retired(self, room, stream)
        self.assistant = Assistant(self.hub.settings, self)
        self.assistant.lang = old.lang
        self.assistant.sync(self._room_concerns(choice), wall_ms())

    def _in_hand(self):
        now = wall_ms()
        self.in_hand = [at for at in self.in_hand if now - at < HEARING_MOST_MS]   # none waited on for ever
        return bool(self.in_hand)

    def _room_concerns(self, gateway):
        state = self.hub.states.get(gateway)
        return dict(state.open_concerns()) if state is not None and hasattr(state, "open_concerns") else {}

    def new_stream(self):
        """A new microphone stream: another room, or the same one connected or begun again. The worker lets go of
        what it was hearing, and what it says it heard before this is the last stream's. Returns its number."""
        # whether a clear call in the stream ending would have told staff then: in a conversation or waiting for an
        # answer, or "Help!" at any time on then, whatever it is changed to after (review 19A)
        listening = self._listening() or bool(self.settings["help_anytime"])
        with self.stream_lock:
            self.stream_open[self.stream] = listening   # the stream ending, as it was
            self.stream_rooms.setdefault(self.stream, getattr(self, "_voice_room", None))   # the first one's too
            self.stream += 1
            number = self.stream
            self.stream_rooms[number] = getattr(self, "_voice_room", None)
            for old in [n for n in self.stream_rooms if n < number - 16]:
                del self.stream_rooms[old]
                self.stream_open.pop(old, None)
        if self.worker:
            self.worker.send(("reset", number))
        return number

    def _heard_before(self, stream, info, now):
        """What the worker heard in an earlier stream: of the room it was heard in, not the room now, and answered
        there no more (another room's "我没事" ended the check-in of the room now: third review, review 16). A
        call that tells staff at once is told for that room. One that is asked about first ("快来看") cannot be asked
        about there now, the speaker having moved on, and is not raised to an alarm for it (review 17): it is
        written in that room's History, for whoever looks."""
        room = self.stream_rooms.get(stream)
        text = info.get("text") or ""
        level = U.call_level(text)
        if room not in self.hub.states or level is None:
            return
        if level == "tell" and self.stream_open.get(stream):
            # as it would have been told then: with "Help!" at any time switched off, only in a conversation or an
            # answer being waited for (review 18A)
            self.hub.spoken(room, "help")
            self.hub.voice_note(room, {"meaning": "help", "earlier_stream": True}, text)
        else:
            self.hub.voice_note(room, {"meaning": "unconfirmed_help", "earlier_stream": True}, text)

    def _listening(self):
        """Whether a clear call heard now would tell staff without "Help!" at any time: in a conversation, or the
        answer to "shall I call the staff?" or to a question about someone being waited for."""
        assistant = getattr(self, "assistant", None)
        if assistant is None:
            return False
        now = wall_ms()
        confirming = assistant.confirming_ms is not None and now - assistant.confirming_ms < CONFIRM_MS
        return bool(confirming or assistant.state(now) != "idle")

    def _busy(self):
        """A conversation, a question about someone, or an alarm under way."""
        assistant = getattr(self, "assistant", None)
        if assistant is None:
            return False
        return assistant.alarm or assistant.state(wall_ms()) != "idle"

    async def start(self):
        self.loop = asyncio.get_running_loop()
        if self.link is None:
            # Through the room's gateway (11/21), or the node's own USB audio port when Settings say "usb": the user,
            # 11/30, "把喇叭用usb串口链接，蓝牙太卡了". A COM port saved before 11/23 is not used (B-100).
            if self.settings["port"] == "usb":
                self.link = NodeLink("auto", on_mic=self._mic, on_far=self._far)
            else:
                self.link = GatewayLink(self.hub, self.gateway, on_mic=self._mic, on_far=self._far,
                                        on_stream=self.new_stream)
        self.link.start()
        self.link.volume(self.settings["volume"])
        if self.worker is None:
            try:
                gaps = missing(self.python, self.models, self.mode, self.settings["tts"])
            except Exception as exc:   # noqa: BLE001 - a check that fails says so on the page, never stops the Hub
                gaps = [f"the voice models could not be checked ({exc!r})"]
            if gaps:
                self.problem = "Missing " + "; ".join(gaps)
                return
            self.worker = WorkerClient(self.python, self.models, self.mode, self._from_worker,
                                       tts=self.settings["tts"], style=self.settings["style"],
                                       speaker=self.settings.get("speaker", "serena"))
        self.worker.start()
        self.model_task = self.loop.create_task(self._language_model())   # closing waits for it
        self._follow_the_hub(wall_ms())   # a restart takes up what is still open (sixth review)

    # The language model has one loader. Every reason to load it or let it go (the start, a waking, a question, a
    # sentence, the Performance switch, another model or address, being idle, no answer) asks it to settle, and it
    # settles on the settings as they are when each step ends, however many changes came meanwhile: three rounds missed
    # the last of three changes, and a change of model started a second loader beside the first (review of P3AS).

    def settle_model(self):
        """Load or let go of the language model as the settings and the assistant now want, once the loader is free."""
        if self.closed:
            return   # a restarted assistant's own loader does it; two worked one model at once (review of P3AT)
        self._settle_again = True
        if self.loop and (self.model_task is None or self.model_task.done()):
            self.model_task = self.loop.create_task(self._language_model())

    async def _language_model(self):
        """Loaded and warmed while it may be asked, let go when graphics memory is to be saved. Performance
        (keep_loaded) keeps it loaded all the time; energy saving loads it when the assistant is woken, asks after
        someone or is given a sentence for it, and lets it go LLM_IDLE_S after (the user, 11/25)."""
        self._settle_again = True
        while self._settle_again and not self.closed:
            self._settle_again = False
            did = await self._settle_once()
            if self._wanted_now() != did:
                self._settle_again = True   # changed while it worked, told or not: once more
        if self.llm_loaded and not self.settings.get("keep_loaded"):
            # energy saving always looks at it again: switched back from performance during an alarm, nothing did and
            # it stayed on the graphics card (review of P3AS)
            self._idle_later()

    def _backend_lock(self):
        """The Hub's one lock for the model's backend; a lock of this assistant's own with no Hub that keeps one."""
        try:
            lock = self.hub.llm_lock()
        except Exception:   # noqa: BLE001 - a stand-in Hub (tests): this assistant's own
            lock = None
        if not isinstance(lock, asyncio.Lock):
            if self._own_lock is None:
                self._own_lock = asyncio.Lock()
            lock = self._own_lock
        return lock

    def _superseded(self):
        """A later assistant has been made: the model is its to load and let go."""
        latest = getattr(self.hub, "llm_generation", self.generation)
        return isinstance(latest, int) and latest != self.generation

    async def _settle_once(self):
        """Loads or lets go once, as wanted now; returns whether it was wanted. Under the Hub's one lock, and only while
        this is the latest assistant: an earlier one's loading, run on past its shut-down, warmed and let go beside the
        next one's (review of P3AU)."""
        async with self._backend_lock():
            return await self._settle_held()

    async def _settle_held(self):
        url, model = self.settings["llm_url"], self.settings["llm_model"]
        backend = self._llm()
        if self._superseded():
            return self._wanted_now()   # nothing here: the latest assistant settles it
        if self._wanted_now() and not self.closed:
            if self.llm_ready:
                return True
            key = self._model_key()
            if key == self._failed_for and time.monotonic() - self.llm_checked < LLM_CHECK_S:
                return True   # this very one failed a moment ago: not again yet. Another model or address is tried at once
            self.llm_problem = await asyncio.to_thread(backend.ensure, url, model)
            self.llm_loaded = self.llm_problem is None
            if self.closed or self._superseded():
                # shut down while it loaded: a later assistant settles the model; with none (the assistant turned off),
                # it is let go here, not left on the graphics card
                if self.llm_loaded and not self._superseded():
                    await asyncio.to_thread(let_go, backend, url, model)
                self._ready_for, self.llm_loaded = None, False
                return False
            # its first request after loading is not a sentence's: warmed, a sentence's time is its own (11/25)
            warmed = self.llm_loaded and await llm.warm(backend.url_for(url), self._model_name(backend, url, model))
            self._ready_for = key if warmed else None   # this model at this address; changed meanwhile, loaded again
            self.llm_failed = not warmed
            self._failed_for = None if warmed else key
            if not warmed:
                # tried again LLM_CHECK_S after it failed, not after it began (review of P3AR); a change asked for while
                # it failed is still made, the loop going on for it (review of P3AT: it was dropped)
                self.llm_checked = time.monotonic()
            return True
        self.llm_problem = None
        self._ready_for, self.llm_loaded = None, False
        await asyncio.to_thread(let_go, backend, url, model)
        return False

    def _model_key(self):
        return (self.mode, self.settings["llm_url"], self.settings["llm_model"])

    @property
    def llm_ready(self):
        """Loaded and warmed, and the model and address the settings name now: another model's readiness was taken
        for this one's (review of P3AS)."""
        return self._ready_for is not None and self._ready_for == self._model_key()

    @llm_ready.setter
    def llm_ready(self, ready):
        self._ready_for = self._model_key() if ready else None

    def _wanted_now(self):
        return self.mode == "full" and self.settings["understand_with_llm"] and self._llm_wanted()

    def _llm_wanted(self):
        """Whether the language model is to be on the graphics card now: always in performance; in energy saving while
        the assistant is awake, asks after someone or sounds the alarm, and for LLM_IDLE_S after it was last wanted."""
        if self.settings.get("keep_loaded"):
            return True
        a = self.assistant
        return bool(a.asking or a.alarm or (a.awake_until is not None and wall_ms() < a.awake_until)
                    or time.monotonic() - self.llm_wanted < LLM_IDLE_S)

    def _want_language_model(self):
        """Woken, asking, or a sentence for it: loaded now if it is not, and let go a while after if energy saving.
        After a failure, not again before LLM_CHECK_S: not at every sentence."""
        self.llm_wanted = time.monotonic()
        if not self.loop or self.mode != "full" or not self.settings["understand_with_llm"]:
            return
        failed_lately = self.llm_failed and time.monotonic() - self.llm_checked < LLM_CHECK_S
        if not self.llm_ready and not failed_lately:
            self.llm_checked = time.monotonic()   # and again when it fails: no other look at it a moment after
            self.settle_model()
        if not self.settings.get("keep_loaded"):
            self._idle_later()

    def _idle_later(self):
        if self.loop:
            self.loop.call_later(LLM_IDLE_S + 1, self._language_model_idle)

    def _language_model_idle(self):
        """Energy saving: let go once nothing has wanted it for LLM_IDLE_S. Still wanted (an alarm sounding, someone
        being asked after), looked at again later: it was not, and stayed loaded after the alarm (review of P3AR)."""
        if self.closed or not self.loop or not self.llm_loaded or self.settings.get("keep_loaded"):
            return
        if self._llm_wanted():
            self._idle_later()
            return
        self.settle_model()

    def keep_loaded(self, keep):
        """Performance or energy saving chosen on the Voice page: the language model and the voice kept on the
        graphics card, or loaded when woken (the user, 11/25)."""
        if self.worker:
            self.worker.send(("keep", bool(keep)))
            if keep:
                self.worker.send(("warm",))
        self.settle_model()
        if not keep:
            self._idle_later()

    def _left(self):
        """Seconds left of this sentence's time (SENTENCE_BUDGET_S, all its clauses together), or None outside one."""
        deadline = DEADLINE.get()
        return None if deadline is None else deadline - time.monotonic()

    async def _model_for_sentence(self):
        """Whether the language model is loaded and warmed for a sentence, waiting up to WARM_WAIT_S for it, so the
        time a sentence is given (llm.TIMEOUT_S) is its own, not the loading's (the user, 11/25). Not warmed in time,
        the sentence is not put to it: the rules alone decide (review of P3AR: it was put to a cold model). Never past
        what is left of the sentence's own time, shared by its clauses (review of P3AS)."""
        self._want_language_model()
        left = self._left()
        if left is not None and left <= 0:
            return False
        task = self.model_task
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), WARM_WAIT_S if left is None else min(WARM_WAIT_S, left))
            except Exception:   # noqa: BLE001 - not loaded in time: the rules decide
                pass
        return self.llm_ready

    def _ask_within(self, limit):
        """The time a model request has: limit, or what is left of the sentence's own time if less; None if too little."""
        left = self._left()
        if left is None:
            return limit
        return min(limit, left) if left > .5 else None

    def _llm(self):
        """The Hub's language model: the install's own llama-server, or LM Studio (llamaserver.py)."""
        found = getattr(self.hub, "llm", None)
        if found is None:
            from .llamaserver import LmStudio
            found = LmStudio()
        return found

    def _llm_url(self):
        return self._llm().url_for(self.settings["llm_url"])

    def _model_name(self, backend=None, url=None, model=None):
        """The name its requests go to: LM Studio's name of this Hub's own for a model it loaded, the model's own when
        borrowed (review of P3AY); the model's own for any backend that does not say."""
        backend = backend or self._llm()
        url = url or self.settings["llm_url"]
        model = model or self.settings["llm_model"]
        if getattr(type(backend), "name_for", None) is None:
            return model
        return backend.name_for(url, model)

    async def shut_down(self):
        """The worker and the node's port let go. It was called stop, and stop (quiet, for the assistant) defined
        further down replaced it: every change of voice, model or port left the old worker running and the port held,
        so the new one could not open the speaker (11/20). Its loader stops and is waited for, so the assistant started
        after it is the only one loading or letting go of the model (review of P3AT)."""
        self.closed = True
        task = self.model_task
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), CLOSE_WAIT_S)
            except Exception:   # noqa: BLE001 - a loading stuck past this is left; nothing of it follows (closed)
                pass
        if self.worker:
            await asyncio.to_thread(self.worker.stop)
        if self.link:
            await asyncio.to_thread(self.link.stop)

    # The link's thread

    def _mic(self, seq, flags, pcm, stream=None):
        if not self.worker:
            return
        if stream is not None and stream != self.stream:
            return   # a block of a stream before this one, still on its way (review 16, B-103)
        if flags & MIC_PLAYING or not self.settings["enabled"]:
            if not self.muted:
                self.worker.send(("reset",))   # what the node said itself: start again after it
                self.muted = True
            if self.settings["enabled"]:
                self.worker.send(("echo", pcm))   # but the wake word may interrupt it
            return
        self.muted = False
        self.worker.send(("audio", pcm))

    def _far(self, pcm):
        """What the speaker is about to say, for the worker's echo canceller."""
        if self.worker and self.settings["enabled"]:
            self.worker.send(("far", pcm))

    # The worker's thread, handed to the Hub's loop

    def _from_worker(self, message):
        if self.loop:
            self.loop.call_soon_threadsafe(self._handle, message)

    def _handle(self, message):
        kind, now = message[0], wall_ms()
        if kind in ("wake", "sentence") and isinstance(message[1], dict):
            self.gateway()   # the room now, which begins a new stream if it has changed
            heard_in = message[1].get("stream", self.stream)
            if heard_in != self.stream:
                if kind == "sentence":
                    self._heard_before(heard_in, message[1], now)
                return   # heard in a stream before this one: another room's, or one begun again (B-103)
        if kind == "ready":
            self.assistant.hearing(False, now)   # whatever the last worker was hearing when it stopped is over
            self.worker.send(("speed", self.settings["speed"]))
            # performance: the voice stays put, said before its phrases are made, whose end let it go (review of P3AR)
            self.worker.send(("keep", bool(self.settings.get("keep_loaded"))))
            self.worker.send(("prepare", self.phrases(), self.retakable()))
            self.worker.send(("reset", self.stream))   # a new worker counts from where the Hub is
        elif kind == "wake" and message[1].get("barge"):
            if not wake_words_in(self.saying, stop=bool(message[1].get("stop"))):
                self.assistant.barge(now, stop=bool(message[1].get("stop")))
        elif kind == "wake":
            if self._too_far(message[1], "(wake word)", now):
                return
            self.assistant.keyword(now, alone=bool(message[1].get("alone")), voice=message[1].get("voice"))
        elif kind == "hearing":
            self.assistant.hearing(bool(message[1]), now)
        elif kind == "sentence":
            info = message[1]
            if self._too_far(info, info.get("text", ""), now):
                return
            self.heard_count += 1
            # what it wrote going round in a loop, by the words: stopping at its limit alone says nothing of noise, and
            # a clear call cut short there is still a call (review 13, B-032)
            looped = U.looped(info["text"])
            self.in_hand.append(now)
            self.loop.create_task(self._hear(info.get("stream", self.stream), info["text"], info["lang"], now,
                                             keyword=info.get("keyword"), voice=info.get("voice"), looped=looped))
        elif kind == "speech":
            future = self.pending.pop(message[1], None)
            if future and not future.done():
                future.set_result(message[2])
        elif kind == "speech_part":
            pieces = self.streams.get(message[1])
            if pieces is not None:
                pieces.put_nowait(message[2])
        elif kind == "speech_end":
            pieces = self.streams.pop(message[1], None)
            if pieces is not None:
                pieces.put_nowait(None)
            if message[2].get("rate") is not None:
                self.speech_made = {**message[2], "t": wall_ms() / 1000}
        elif kind == "prepared":
            self.prepared = message[1]
            self.loop.create_task(self._remember_replies())
        elif kind == "retaken":
            # a kept phrase made again, nearer its voice's usual way (worker.tidy, B-175): the new one, kept in memory
            # in its place, is the one said from now on
            self.cache.pop((message[1], message[2]), None)
            self.loop.create_task(self._speech(message[1], message[2]))
        elif kind == "echo":
            self.echo = {**message[1], "t": wall_ms() / 1000}

    async def _remember_replies(self):
        """Every fixed reply into memory, so that none waits on the worker when it is needed."""
        for text, lang in self.phrases():
            await self._speech(text, lang)

    @staticmethod
    def phrases():
        return [(text, lang) for lang, table in replies.REPLIES.items() for text in table.values()]

    @staticmethod
    def retakable():
        """The kept phrases the worker may make again nearer its voice: everyday replies only (RETAKE_KEYS)."""
        return [(table[key], lang) for lang, table in replies.REPLIES.items() for key in replies.RETAKE_KEYS
                if key in table]

    # The Hub's loop

    def care(self, gateway_id, kind, detail, now):
        if gateway_id == self.gateway():
            self.assistant.care(kind, detail, now)
            self._follow_the_hub(now)   # and at once the Hub's own list, so nothing waits for the next second

    def _follow_the_hub(self, now):
        state = self.hub.states.get(self.gateway())
        if state is not None and hasattr(state, "open_concerns"):
            self.assistant.sync(self._room_concerns(self.gateway()), now)

    def tick(self, now):
        self._follow_the_hub(now)
        self.assistant.tick(now)
        if hasattr(self.link, "listen"):
            self.link.listen(self.assistant.state(now) != "idle")   # while it speaks the node sends all of it anyway

    def wake(self):
        self.assistant.wake(wall_ms())

    async def _speech(self, words, lang, keep=True):
        speech = self.cache.get((words, lang))
        if speech is not None or not (self.worker and self.worker.ready):
            return speech
        job = next(self.ids)
        future = self.loop.create_future()
        self.pending[job] = future
        speed_changes = self.speed_changes
        self.worker.send(("speak", job, words, lang, keep))
        try:
            speech = await asyncio.wait_for(future, SPEECH_WAIT_S)
        except asyncio.TimeoutError:
            self.pending.pop(job, None)
            return None
        if speech and keep and speed_changes == self.speed_changes:
            self.cache[(words, lang)] = speech
        return speech

    async def _speech_stream(self, words, lang):
        """Speech in its own words, piece by piece as the worker makes it: the first sound comes in about 0.3 s
        instead of after the whole sentence (1.2-2 s, 11/20)."""
        if not (self.worker and self.worker.ready):
            return
        job = next(self.ids)
        pieces = asyncio.Queue()
        self.streams[job] = pieces
        self.worker.send(("stream", job, words, lang))
        wait = SPEECH_WAIT_S
        ended = False
        try:
            while True:
                piece = await asyncio.wait_for(pieces.get(), wait)
                if piece is None:
                    ended = True
                    return
                wait = PIECE_WAIT_S
                yield piece
        except asyncio.TimeoutError:
            return
        finally:
            self.streams.pop(job, None)
            if not ended and self.worker:
                # Interrupted or given up on: the worker stops making it, so the next reply is not queued behind it
                self.worker.send(("cancel", job))

    # What the assistant asks of the room (act)

    # What it says of telling staff, by what is known of this alert's message (hub.alert_state): never that they are on
    # their way, which nothing here can know (review of 11/23, B-153; review of 6f366f7)
    # ("I'm fine" that ended the alarm says staff will hear of it only when they can: Hub._send_fine)
    SAYS = {"none": {"help": "help_unset", "told": "told_unset", "fine_told": "told_unset", "fine_stopped": "fine_stopped_quiet"},
            "failed": {"help": "help_unset", "told": "told_unset", "fine_told": "told_unset", "fine_stopped": "fine_stopped_quiet"},
            "sent": {"help": "help_trying", "told": "told_sent", "fine_told": "fine_noted", "fine_stopped": "fine_stopped"},
            "trying": {"help": "help_trying", "told": "told_trying", "fine_told": "fine_noted", "fine_stopped": "fine_stopped"}}

    ECHO_S = 15   # its own words heard back this long after it began them

    def heard_back(self, text):
        """Whether what was heard is its own words come back through the microphone: most of one thing it said in the
        last seconds. "要不要我现在就叫工作人员过来？" heard back was a call for help (review of 6f366f7). A
        short answer inside it ("叫工作人员") is not most of it, so it is still heard."""
        said = U.clean(text)
        if len(said) < 4:
            return False
        now = wall_ms() / 1000
        return any(now - when <= self.ECHO_S and len(said) >= .6 * len(words)
                   and SequenceMatcher(None, said, words).ratio() >= .7 for when, words in self.said_log)

    def _honest(self, key):
        if key not in self.SAYS["trying"]:
            return key
        try:
            state = self.hub.alert_state(self.gateway() or "")
            if state is None and not self.hub.staff()["ways"]:
                state = "none"   # no alert yet, and no way of telling anyone set up
        except Exception:
            state = None
        return self.SAYS.get(state if state in self.SAYS else "trying")[key]   # unknown: only what is known, that it is trying

    def say(self, key, lang, chime=False, then=None, text=None, parts=None, quiet=False):
        """Says a fixed reply (key), its own words (text), or several of either one after another (parts, as (key,
        own words or None)). Fixed replies are ready-made, so a reply in parts starts with them while the new sentence
        is still being made, rather than waiting for all of it to be made as one (11/19). quiet: at QUIET_VOLUME, the
        question about someone up at night, unless the alarm is on."""
        self._level(key in ALERT_KEYS or any(part in ALERT_KEYS for part, _ in parts or []) or self.assistant.alarm,
                    quiet=quiet and not self.assistant.alarm)
        spoken = []
        for part_key, own in [(self._honest(k), o) for k, o in (parts or [(key, text)])]:
            words, voice = (own, replies.HEARD.get(lang, "en")) if own else replies.reply(part_key, lang)
            if not spoken or spoken[-1][0] != words:
                spoken.append((words, voice, not own))
        words = " ".join(w for w, _, _ in spoken)
        self.saying = {"text": words, "lang": spoken[0][1]}
        self.said_log.append((wall_ms() / 1000, U.clean(words)))
        if self.recent and self.recent[-1].get("reply") is None and wall_ms() / 1000 - self.recent[-1]["t"] < 15:
            self.recent[-1]["reply"] = words
        # then only once words were heard: after a restart the question and "told" came out as the chime alone (the
        # worker still loading) and counted as said, and nothing asked again (eighth review)
        worded = [False]
        done = (lambda: worded[0] and self.loop.call_soon_threadsafe(then)) if then else None
        stream = queue.Queue()
        self.link.speak_parts(stream, done=done)

        async def run():
            # Fixed replies are asked for at once (ready made, so they come at once); its own words are streamed
            # when their turn comes, while what is before them plays
            jobs = [asyncio.ensure_future(self._speech(w, v)) if fixed else None for w, v, fixed in spoken]
            heard = False
            for (w, v, fixed), job in zip(spoken, jobs):
                if job is not None:
                    speech = await job
                    if speech:
                        stream.put((CHIME if chime and not heard else b"") + speech)
                        heard = worded[0] = True
                    continue
                started = False
                async for piece in self._speech_stream(w, v):
                    stream.put(((CHIME if chime and not heard else b"") + piece, False))
                    started = heard = worded[0] = True
                if started:
                    stream.put((b"", True))
            if not heard:
                stream.put(CHIME)   # no voice for it: the chime at least says the assistant is there
            stream.put(None)

        self._cancel_saying()
        self.saying_task = self.loop.create_task(run())

    def _cancel_saying(self):
        if self.saying_task is not None and not self.saying_task.done():
            self.saying_task.cancel()
        self.saying_task = None

    def sound(self, name, repeat=0):
        """False when the node did not take it (it is away), so the siren is tried again."""
        self._level(name == "alarm" or self.assistant.alarm)
        return self.link.sound(name, repeat)

    def stop(self):
        self.link.stop_sound()
        self._cancel_saying()
        self._level(False)

    def apply_volume(self):
        """The Voice page's volume changed: at once, but not under ALERT_VOLUME while it asks after someone or the alarm
        is on (seventh review: the slider took the siren down to 10), and still soft while it asks softly about someone
        up at night: moved then, the soft question went to ALERT_VOLUME (review of P3K)."""
        self._level(self.assistant.alarm or self.assistant.asking, quiet=self.assistant.asking_softly and not self.assistant.alarm)

    def _level(self, alert, quiet=False):
        """The volume set on the Voice page, but never under ALERT_VOLUME for what keeps someone safe: turned down to 10
        ("小声点" three times) or 0, the question and the siren could not be heard (sixth review). Everything said
        during the alarm counts: the siren plays under it (seventh review). The question about someone up at night is
        at QUIET_VOLUME, whatever the page's: soft, never silent."""
        if self.link:
            volume = self.settings["volume"]
            self.link.volume(QUIET_VOLUME if quiet else max(volume, ALERT_VOLUME) if alert else volume)

    def later(self, seconds, then):
        """then(now) after seconds, on the Hub's loop."""
        if self.loop:
            self.loop.call_later(seconds, lambda: then(wall_ms()))

    def warm(self):
        """Woken, or about to ask after someone: the voice and, in energy saving, the language model readied."""
        if self.worker and self.mode == "full":
            self.worker.send(("warm",))
        self._want_language_model()

    def room(self, change):
        """Do not disturb or ask housekeeping, as the guest buttons do."""
        if change:
            self.hub.update_settings({"guest": change})

    async def think(self, text, lang, named=True):
        """named False: said after its name without it, in a conversation open until they send it away: first asked
        whether it was said to it at all (brain.to_you). Not to it: "others", and nothing is said back; no answer to
        that: None, and nothing is said either."""
        if not self.settings["understand_with_llm"] or self.mode != "full":
            return None
        now = wall_ms()
        facts = room_facts.describe(self.hub, self.gateway(), self.assistant.state(now), now)
        # The language to answer in, said outright: left to itself the model answered English and Spanish in Chinese
        language = self.settings["language"]
        answer_in = replies.HEARD.get(lang) if language == "auto" else language
        prompt_text = f"{text}\n(Answer in {LANGUAGE_NAMES[answer_in]}.)" if answer_in in LANGUAGE_NAMES else text
        if not await self._model_for_sentence():
            return None   # not warmed in time: no answer of its own, as with no model
        if not named:
            within = self._ask_within(brain.TO_YOU_TIMEOUT_S)
            if within is None:
                return None
            try:
                to_it = await asyncio.wait_for(brain.to_you(text, self._llm_url(), self._model_name(),
                                                            history=self.conversation(), timeout=within), within)
            except asyncio.TimeoutError:
                to_it = None
            if to_it is False:
                return {"intent": "others", "light": {}, "room": {}, "volume": None, "say": ""}
            if to_it is None:
                return None
        within = self._ask_within(brain.TIMEOUT_S)
        if within is None:
            return None   # the sentence's time is up
        try:
            # the whole request within it, not only each step of it (review of P3AT: httpx times each read)
            answer = await asyncio.wait_for(brain.think(prompt_text, self._llm_url(), self._model_name(), facts,
                                                        history=self.conversation(), timeout=within), within)
        except asyncio.TimeoutError:
            return None
        if answer is None:
            self._recover_language_model()
        return answer

    def _recover_language_model(self):
        """No answer: if LM Studio has unloaded the model (or was closed), it is loaded again for the next request,
        rather than everything from now on being "didn't understand"."""
        now = time.monotonic()
        if now - self.llm_checked >= LLM_CHECK_S and self.loop:
            self.llm_checked = now
            self.llm_ready = False   # it did not answer: looked at again, not taken as warmed
            self.settle_model()      # by the one loader, never beside it (reviews of P3AR and P3AS)

    def conversation(self):
        """The last two exchanges, if they were in the last two minutes: what was said, what it meant, what was said
        back (the sentence being answered now is noted only once it has been understood, so it is not among them)."""
        cutoff = wall_ms() / 1000 - HISTORY_S
        turns = [r for r in self.recent
                 if r["t"] >= cutoff and r.get("reply") and r.get("meaning") not in ("wake", "none", None)]
        return [(r["text"], r.get("meaning") or "chat", r["reply"]) for r in turns[-2:]]

    def facts(self):
        now = wall_ms()
        return room_facts.describe(self.hub, self.gateway(), self.assistant.state(now), now)

    def speed(self, factor):
        """The speaking speed setting: the worker stretches speech to it, so what was kept here at the old speed goes."""
        if self.worker:
            self.worker.send(("speed", factor))
        self.speed_changes += 1
        self.cache.clear()
        if self.worker and self.worker.ready and self.loop:
            self.loop.create_task(self._remember_replies())

    def volume(self, way):
        """Its own voice louder or quieter, by a fifth, as the Voice page's slider would."""
        level = max(10, min(100, self.settings["volume"] + (20 if way == "up" else -20)))
        self.hub.update_settings({"voice": {"volume": level}})

    def _too_far(self, info, text, now=None):
        """Too quiet to be the one near the microphone (Settings near_db, the user 11/30): let go, and kept among the
        levels shown. Never while it asks after someone or the alarm sounds: an answer then is heard at any level. Nor
        a call for help, or the answer to "shall I call the staff?": someone on the floor is far from the microphone
        and may speak low (P3FD: "I fell and can't get up" was let go)."""
        level = info.get("level_db")
        self.levels = (getattr(self, "levels", []) + [{"text": text[:40], "level_db": level}])[-12:]
        near = self.settings.get("near_db", -100)
        assistant = getattr(self, "assistant", None)
        if level is None or near <= -100 or assistant is None or assistant.asking or assistant.alarm:
            return False
        # its answer, as long as the assistant itself waits for one (P3FE: confirming_ms stays set after it lapses), at
        # the now the assistant gets too (P3FF: read again here, a "Yes" inside the window was let go at its edge)
        asked = assistant.confirming_ms
        now = wall_ms() if now is None else now
        if assistant.confirm_pending or (asked is not None and now - asked < CONFIRM_MS):
            return False
        if text and (U.call_level(text) or U.by_rules(text).kind == U.HELP):
            return False
        if level < near:
            self.levels[-1]["far"] = True
            return True
        return False

    async def _hear(self, stream, text, lang, now, **kwargs):
        """The assistant hears it as heard in this stream: what it does with it goes to that stream's room. One taken up
        after its stream ended all the same is a late sentence of that room's, as _heard_before says (review
        21A): the assistant, which serves the next room now, does not hear it."""
        HEARD_IN.set(stream)
        DEADLINE.set(time.monotonic() + SENTENCE_BUDGET_S)
        try:
            if stream != self.stream:
                self._heard_before(stream, {"text": text}, now)
                return None
            return await self.assistant.heard(text, lang, now, **kwargs)
        finally:
            if now in self.in_hand:
                self.in_hand.remove(now)
            self.gateway()   # a change of room that waited for it

    def spoken(self, answer):
        gateway = self.gateway()
        heard_in = HEARD_IN.get()
        if heard_in is not None and heard_in != self.stream:
            # heard before the stream changed (the model took its time): a call goes to the room it was heard in, by the
            # rules its stream had then, and nothing else to any room (reviews 16 and 21A, B-103)
            room = self.stream_rooms.get(heard_in)
            if answer != "help" or room not in self.hub.states or not self.stream_open.get(heard_in):
                return []
            return self.hub.spoken(room, "help")
        return self.hub.spoken(gateway, answer) if gateway else []

    def retired(self):
        """What is being acted on was heard before the stream changed, or another room named in Voice waits for it to be
        done (gateway, review 21A): nothing can be asked of whoever said it here, so a call only the model heard in it is
        told of, not asked about (Assistant._care_answer)."""
        heard_in = HEARD_IN.get()
        if heard_in is not None and heard_in != self.stream:
            return True
        wanted = self.settings["gateway"]
        return wanted != "auto" and wanted in self.hub.states and wanted != getattr(self, "_voice_room", None)

    def lights(self, change):
        """Applies a spoken light command to the Lights page's scene. Returns whether a strip is there to show it; None
        for a change back with nothing to go back to, the strip there (review P3EG: "好" said, and nothing changed)."""
        scene = dict(self.hub.settings["lights"]["scene"])
        director = self.hub.directors.get(self.gateway())
        if change.get("back"):
            # back as it was before the last spoken change, and that change kept to go back to again (11/29)
            online = bool(director and director.online)
            if self.light_before is None or self.light_before == scene:
                return None if online else False
            before, self.light_before = self.light_before, dict(scene)
            self.hub.update_settings({"lights": {"scene": before}})
            return online
        was = dict(scene)
        if "on" in change:
            scene["on"] = change["on"]
        if "color" in change:
            scene["color"] = change["color"]
            if scene["effect"] in ("spectrum", "wave", "twinkle") and "effect" not in change:
                scene["effect"] = "static"   # a rainbow has no one colour: asking for one means a steady light
        if "effect" in change:
            scene["effect"] = change["effect"]
        if "brightness" in change:
            scene["brightness"] = change["brightness"]
        if "brighter" in change:
            scene["brightness"] = max(LIGHT_STEP_MIN, min(LIGHT_STEP_MAX, scene["brightness"] + change["brighter"]))
        if scene != was:
            self.light_before = was
        self.hub.update_settings({"lights": {"scene": scene}})
        return bool(director and director.online)

    def understood(self, meaning, text, lang, woke):
        gateway = self.gateway()
        if gateway is None:
            return
        detail = {"meaning": meaning.kind, "lang": lang, "woke": woke, "by": meaning.source}
        if meaning.light:
            detail["light"] = meaning.light
        self.recent.append({"t": wall_ms() / 1000, "text": text, **detail, "reply": None})
        if self.settings["keep_text"]:
            detail["text"] = text
        self.hub.voice_note(gateway, detail, text)

    async def llm(self, text, asking):
        if not self.settings["understand_with_llm"] or self.mode != "full":
            return None
        if not await self._model_for_sentence():
            return None   # not warmed in time: the rules alone, as with no model (review of P3AR)
        within = self._ask_within(llm.TIMEOUT_S)
        if within is None:
            return None   # the sentence's time is up: the rules alone
        try:
            # the whole request within it, not only each step of it (review of P3AT: httpx times each read)
            return await asyncio.wait_for(llm.ask(text, self._llm_url(), self._model_name(), asking,
                                                  timeout=within), within)
        except asyncio.TimeoutError:
            return None

    def brief(self):
        """For the microphone on every page."""
        now = wall_ms()
        left = None if self.assistant.awake_until is None else max(0, round((self.assistant.awake_until - now) / 1000))
        node = self.link.snapshot() if self.link else None
        status = (node or {}).get("status") or {}
        return {"running": self.problem is None and bool(self.worker and self.worker.ready),
                "state": self.assistant.state(now), "awake_s": left, "enabled": self.settings["enabled"],
                # as set (the top bar's volume, the Voice page, "大声点"); the node's own may be higher for an alert
                "volume": self.settings["volume"], "alert_volume": ALERT_VOLUME,
                "node": node and {"connected": node["connected"], "port": node["port"], "error": node.get("error"),
                                  "speaker_ok": status.get("speaker_ok"), "mic_ok": status.get("mic_ok"),
                                  "volume": status.get("volume"), "underruns": status.get("underruns"),
                                  "frames": node.get("frames")}}

    def snapshot(self):
        now = wall_ms()
        worker = self.worker.snapshot() if self.worker else None
        return {"enabled": self.settings["enabled"], "problem": self.problem or (worker or {}).get("error"),
                "loading": bool(self.worker and not self.worker.ready and not (worker or {}).get("error")),
                "models_ready": bool(self.worker and self.worker.ready), "mode": self.mode, "worker": worker,
                "llm_problem": self.llm_problem, "prepared": self.prepared,
                "node": self.link.snapshot() if self.link else None, "gateway": self.gateway(),
                "heard": self.heard_count, "saying": self.saying, "recent": list(self.recent), "echo": self.echo,
                "speech_made": self.speech_made, "volume": self.settings["volume"],
                "levels": list(getattr(self, "levels", [])), "near_db": self.settings.get("near_db", -100),
                **self.assistant.snapshot(now)}
