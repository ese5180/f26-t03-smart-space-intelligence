"""The voice assistant inside the Hub: the speaker node's link, the models, and the conversation, joined up.

The microphone comes in on the link's thread and goes to a worker thread that finds sentences and writes them down;
each sentence comes back to the Hub's event loop for the assistant. Speech goes the other way: written on a worker
thread (phrases the assistant says often are kept once made) and streamed to the node. Whatever the node hears while
its own speaker is sounding is dropped, so the assistant never answers itself. What was said stays in memory for the
page; the timeline keeps what it meant, and the words only when keep_text is on.
"""
import asyncio
import queue
import threading
import time

from . import engines, llm, replies
from .assistant import Assistant
from .link import MIC_PLAYING, NodeLink

LIGHT_STEP_MIN, LIGHT_STEP_MAX = 5, 100


def wall_ms():
    return int(time.time() * 1000)


class VoiceService:
    def __init__(self, hub, models_dir, link=None, listener=None, speaker=None):
        self.hub = hub
        self.models = models_dir
        self.loop = None
        self.link = link
        self.listener = listener
        self.speaker = speaker
        self.assistant = Assistant(hub.settings, self)
        self.problem = None
        self.loading = False
        self.audio = queue.Queue(maxsize=200)   # 20 s of microphone; more means the recogniser has fallen behind
        self.worker = None
        self.running = False
        self.cache = {}                 # (text, lang) -> speech
        self.heard_count = 0
        self.dropped = 0
        self.saying = None              # what is being said now, for the page
        self.models_ready = False

    @property
    def settings(self):
        return self.hub.settings["voice"]

    def gateway(self):
        wanted = self.settings["gateway"]
        if wanted != "auto" and wanted in self.hub.states:
            return wanted
        real = [g for g, s in self.hub.states.items() if s.kind == "gateway"]
        return (real or list(self.hub.states) or [None])[0]

    async def start(self):
        self.loop = asyncio.get_running_loop()
        self.running = True
        if self.link is None:
            self.link = NodeLink(self.settings["port"], on_mic=self._mic, on_status=self._status)
        self.link.start()
        self.link.volume(self.settings["volume"])
        if self.listener is None or self.speaker is None:
            gaps = engines.missing(self.models)
            if gaps:
                self.problem = "Missing " + "; ".join(gaps)
                return
            self.loading = True
            try:
                self.listener, self.speaker = await asyncio.to_thread(self._load)
            except Exception as exc:   # a broken model file says so on the page rather than stopping the Hub
                self.problem = f"The models did not load: {exc}"
                return
            finally:
                self.loading = False
        self.models_ready = True
        self.worker = threading.Thread(target=self._work, name="voice-listen", daemon=True)
        self.worker.start()

    def _load(self):
        return engines.Listener(self.models), engines.Speaker(self.models)

    async def stop(self):
        self.running = False
        if self.link:
            await asyncio.to_thread(self.link.stop)

    # The link's thread

    def _status(self, status):
        pass

    def _mic(self, seq, flags, pcm):
        if flags & MIC_PLAYING or not self.settings["enabled"]:
            try:
                self.audio.put_nowait(None)   # what the node said itself: start again after it
            except queue.Full:
                pass
            return
        try:
            self.audio.put_nowait(pcm)
        except queue.Full:
            self.dropped += 1

    # The worker thread

    def _work(self):
        reset = False
        while self.running:
            try:
                pcm = self.audio.get(timeout=.5)
            except queue.Empty:
                continue
            if pcm is None:
                if not reset:
                    self.listener.reset()
                    reset = True
                continue
            reset = False
            for sentence in self.listener.feed(pcm):
                self.heard_count += 1
                self.loop.call_soon_threadsafe(self._sentence, sentence)

    # The Hub's loop

    def _sentence(self, sentence):
        self.loop.create_task(self.assistant.heard(sentence["text"], sentence["lang"], wall_ms()))

    def care(self, gateway_id, kind, detail, now):
        if gateway_id == self.gateway():
            self.assistant.care(kind, detail, now)

    def tick(self, now):
        self.assistant.tick(now)

    def wake(self):
        self.assistant.wake(wall_ms())

    # What the assistant asks of the room (act)

    def say(self, key, lang, chime=False, then=None, text=None):
        words, voice = (text, lang) if text else replies.reply(key, lang)
        self.saying = {"text": words, "lang": voice}
        if not self.models_ready or self.speaker is None:
            if then:
                then()
            return

        async def run():
            speech = self.cache.get((words, voice))
            if speech is None:
                speech = await asyncio.to_thread(self.speaker.say, words, voice, self.settings["speed"])
                if key and key != "custom":
                    self.cache[(words, voice)] = speech
            if chime:
                speech = engines.chime() + speech
            done = (lambda: self.loop.call_soon_threadsafe(then)) if then else None
            self.link.speak(speech, done=done)

        self.loop.create_task(run())

    def sound(self, name, repeat=0):
        self.link.sound(name, repeat)

    def stop(self):
        self.link.stop_sound()

    def spoken(self, answer):
        gateway = self.gateway()
        return self.hub.spoken(gateway, answer) if gateway else []

    def lights(self, change):
        """Applies a spoken light command to the Lights page's scene. Returns whether a strip is there to show it."""
        scene = dict(self.hub.settings["lights"]["scene"])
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
        self.hub.update_settings({"lights": {"scene": scene}})
        director = self.hub.directors.get(self.gateway())
        return bool(director and director.online)

    def understood(self, meaning, text, lang, woke):
        gateway = self.gateway()
        if gateway is None:
            return
        detail = {"meaning": meaning.kind, "lang": lang, "woke": woke, "by": meaning.source}
        if meaning.light:
            detail["light"] = meaning.light
        if self.settings["keep_text"]:
            detail["text"] = text
        self.hub.voice_note(gateway, detail, text)

    async def llm(self, text, asking):
        if not self.settings["understand_with_llm"]:
            return None
        return await llm.ask(text, self.settings["llm_url"], self.settings["llm_model"], asking)

    def brief(self):
        """For the microphone on every page."""
        now = wall_ms()
        state = self.assistant.state(now)
        left = None if self.assistant.awake_until is None else max(0, round((self.assistant.awake_until - now) / 1000))
        return {"running": self.problem is None, "state": state, "awake_s": left}

    def snapshot(self):
        now = wall_ms()
        return {"enabled": self.settings["enabled"], "problem": self.problem, "loading": self.loading,
                "models_ready": self.models_ready, "node": self.link.snapshot() if self.link else None,
                "gateway": self.gateway(), "heard": self.heard_count, "dropped": self.dropped, "saying": self.saying,
                **self.assistant.snapshot(now)}
