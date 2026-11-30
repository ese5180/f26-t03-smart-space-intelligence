"""The voice assistant's models, in a process of their own (started by service.py with the voice environment's Python:
install.ps1 -Voice). It hears the room through the Hub and answers with sentences, wake words and speech.

In it: Silero VAD 6.2 finds sentences; sherpa-onnx's open-vocabulary keyword spotter (zh-en, 2025-12-20) listens
for the wake words all the time; Qwen3-ASR-0.6B (GPU) or, saving graphics memory, SenseVoice-Small (CPU) writes
each sentence down with its language; Qwen3-TTS (0.6B or 1.7B) makes speech, kept on disk so that it is made once;
the speech model leaves the GPU when idle and waits in the PC's memory; WebRTC AEC3 takes the node's own voice out of
the microphone while it talks, so that the wake word can interrupt it. Standalone on purpose: it imports nothing from the Hub, whose environment has none of
these packages.

Messages, as tuples over a multiprocessing connection (both ends CPython 3.12):
  Hub -> here: ("audio", pcm16 bytes), ("echo", pcm16 bytes) heard while the node talks, ("far", pcm16 bytes) what
               it is about to say, ("reset",), ("speak", id, text, lang, keep), ("prepare", [(text, lang), ...]),
               ("stream", id, text, lang) speech made and sent piece by piece, ("cancel", id) to stop making it,
               ("warm",) to have the voice ready for a reply in its own words, ("speed", factor), ("quit",)
  here -> Hub: ("ready", info), ("wake", info) with alone: true when nothing followed it, ("sentence", info),
               ("speech", id, pcm16 bytes or None, info), ("speech_part", id, pcm16 bytes) ... ("speech_end", id, info),
               ("prepared", info), ("error", text)
"""
import argparse
import collections
import hashlib
import os
from pathlib import Path
import queue
import re
import sys
import threading
import time
import traceback

RATE = 16000
WINDOW = 512                  # Silero's step at 16 kHz
PREROLL_S = .25               # kept from before the start of speech
MIN_SPEECH_S = .3              # the whole buffer, the 0.25 s kept from before included
MIN_VOICED_S = .2              # speech the VAD heard, from its start to its end: shorter is a click or a cough (B-032)
ASR_TOKENS = 96                # the GPU recogniser stops here; a sentence that does was going round in a loop (B-032)
MAX_SPEECH_S = 8.0
MIN_SILENCE_MS = 450          # a pause this long ends a sentence
HEARD_ALL = 16                # sentences of all streams waiting: past this the oldest of an earlier stream goes
HEARD_STALE_S = 30            # and one that has waited this long is let go when its turn comes, the Hub told
HEARD_KEPT = 8                # sentences of one stream waiting to be written down; past this one is let go, and the
                              # Hub told. Each stream has its own: the last room's left none for the next (review 19B)
WRITING_STUCK_S = 45          # one sentence written down for longer than this: the worker stops answering pings
WAKE_ALONE_S = .7             # this little speech after the keyword spotter fired: the wake word was said on its own
KWS_DIR = "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
KWS_FILES = {"tokens": "tokens.txt", "encoder": "encoder-epoch-13-avg-2-chunk-16-left-64.int8.onnx",
             "decoder": "decoder-epoch-13-avg-2-chunk-16-left-64.onnx",
             "joiner": "joiner-epoch-13-avg-2-chunk-16-left-64.int8.onnx"}
SENSEVOICE_DIR = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"
SENSEVOICE_FILES = {"model": "model.int8.onnx", "tokens": "tokens.txt"}
ASR_MODEL = "Qwen/Qwen3-ASR-0.6B-hf"


def recogniser(models, mode, cuda):
    """Which model writes down what is said, as load takes it and as worker_client.missing looks for it: "cpu" whenever
    its folder is here, "gpu" in full with CUDA and the GPU model here, else "sensevoice". With CUDA and the GPU model
    not here, load went to fetch it while the check had said SenseVoice would do (review 22C)."""
    models = Path(models)
    if (models / ASR_CPU_DIR).exists():
        return "cpu"
    if mode == "full" and cuda and local_model(models, ASR_MODEL) != ASR_MODEL:
        return "gpu"
    return "sensevoice"


def whole(snapshot):
    """A model's files all here: its config and its weights, every part of them if they come in parts. A config alone
    was taken for the model, and the worker went to load it and failed (review 24C)."""
    if not (snapshot / "config.json").is_file():
        return False
    # the weights the loader takes, in its order: safetensors in one file, in parts, then PyTorch in one file, in
    # parts. An index left beside the one file kept it from being used (review 26C); and PyTorch's one file
    # passed while the loader took the safetensors parts the index named, missing (review 27C)
    for single, index in (("model.safetensors", "model.safetensors.index.json"), ("pytorch_model.bin", "pytorch_model.bin.index.json")):
        if (snapshot / single).is_file():
            return True
        if (snapshot / index).is_file():
            return _parts_here(snapshot, index)
    return False


def _parts_here(snapshot, index):
    """Every part the index names, here."""
    try:
        import json
        parts = set(json.loads((snapshot / index).read_text(encoding="utf-8"))["weight_map"].values())
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return False
    # each part a file name: a null among them stopped the check before SenseVoice was looked at (review 25C)
    if not parts or not all(isinstance(part, str) and part.strip() and Path(part).name == part for part in parts):
        return False
    return all((snapshot / part).is_file() for part in parts)


def local_model(models, repo):
    """The folder of repo's files already on this computer, or repo itself when there is none (then it is fetched).
    Given the name, every start asked Hugging Face first (the log said "unauthenticated requests to the HF Hub"), and
    with no internet each load waited for its timeouts; S²I runs on the site's own network (11/21). The speech model's
    loader also passes no cache folder down, so it read the user's own Hugging Face cache, not models/hf: both are
    looked in, models/hf first."""
    name = "models--" + repo.replace("/", "--")
    home = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")
    for root in (Path(models) / "hf", Path(os.environ.get("HF_HUB_CACHE") or home / "hub")):
        snapshots = root / name / "snapshots"
        found = [path for path in snapshots.iterdir() if whole(path)] if snapshots.is_dir() else []
        if found:
            return str(max(found, key=lambda path: path.stat().st_mtime))
    return repo
# The same model as int8 ONNX for sherpa-onnx, on the CPU. On the user's 24 takes (11/20) it wrote the same words as
# the GPU one but for one character, in 485 ms (median, 4 threads) against 509 ms, and with no graphics memory at all
# (1.46 GB saved) and nothing to share the GPU with while the speech model captures its graphs. Used when present.
ASR_CPU_DIR = "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25"
ASR_CPU_FILES = {"conv_frontend": "conv_frontend.onnx", "encoder": "encoder.int8.onnx", "decoder": "decoder.int8.onnx",
                 "tokenizer": "tokenizer"}
ASR_HOTWORDS = "小i,S2I"       # the wake words written down right: 14 of 16 samples, against 10 without
# With no voice on the graphics card (light, or no CUDA): Kokoro v1.1-zh on the processor, 3 to 4 times faster than it
# speaks on this computer, Chinese and English. It speaks what has not been made before; what has, it does not remake.
KOKORO_DIR = "kokoro-multi-lang-v1_1"
KOKORO_VOICES = {"zh": 3, "en": 0}   # zf_001 and af_maple, the voices file's order
TTS_MODELS = {"0.6B": "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",   # 2.4 GB while speaking
              "1.7B": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"}   # 4.4 GB, and can be told how to speak (style)
FAR_MAX_S = 3.0               # the echo canceller's reference never holds more than this
AEC_DELAY_MS = 150            # where the echo is expected after its reference (node start + its buffer + the mic's frames)
SPEAKER_MODEL = "speaker/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"   # CAM++, 28 MB, CPU
TTS_IDLE_S = 60               # the speech model leaves the GPU after this long unused, and waits in the PC's memory
KEEP_WARM_S = 60              # and while it waits there, its memory is read through this often (see touch_pages)
PAGE = 4096
PAUSE_MAX_S = .45             # a pause longer than this inside speech is cut down to PAUSE_KEEP_S: with "speak a
PAUSE_KEEP_S = .35            # little slower" the 1.7B voice left up to 1.4 s between sentences (11/20)
EDGE_KEEP_S = .06             # silence kept before and after speech
SLOW_S_PER_CHAR = .42         # speech slower than this per character (after pauses are cut) is made again, once
# A phrase kept for good is one take at TTS_TEMPERATURE, and now and then a take came out as if in another voice: of the
# 24 Chinese ones kept on 11/27, the medians ran from 208 to 320 Hz, and "好，没问题" was low and the slowest of all
# (0.52 s a character, the rest 0.16-0.39; the user, 11/28: "有时候回复我好 没问题 声音变成另一种了"). So the kept
# phrases are checked against their voice's usual pitch and pace, only while nothing is waiting to be said, and one far
# from either is made again, a take at a time, the best of it and its takes kept (B-175). Only everyday replies are
# (the Hub's replies.RETAKE_KEYS), and a take only when the recogniser writes down exactly its words (review P3CV).
PITCH_BAND = .15              # a kept phrase's median pitch this far from its voice's usual is made again...
RETAKES = 3                   # ...up to this many times
PRINT_MIN = 8                 # a voice's usual pitch is the median of at least this many of its kept phrases
CHECKED = "checked.json"      # in the phrases folder: the kept phrases checked already, by file name
STREAM_CHUNK = 8              # codec frames per streamed piece: first sound in 0.3-0.4 s, pieces of about 0.6 s
STREAM_GAIN = 2.9             # streamed speech cannot be scaled to its peak; the voice's own peaks are about 0.3
STREAM_MARGIN_S = .3          # held speech is let go this much before it would otherwise run out
REHOLD_S = .15               # sent speech this close to running out, with the GPU slower than speaking: hold again
SPLIT_BELOW_RATE = .9         # speech made slower than this is made clause by clause (see stream_speech)
# The talker's temperature (how it says things) and the predictor's (the sound's fine detail). At .9 and .9 (the user
# chose .9 on 11/19, as .7 sounded flat) a reply shrieked on 11/29 ("还会尖叫"): of 12 replies x 3 takes, one went to
# 839 Hz at its 95th percentile, the voice speaking at about 270, and a sentence's median moved 35 Hz from take to take;
# at .6 and .3, top-k 30 and top-p .9, 24 Hz and fewer odd takes, though still one shriek in 36: hence the checks below.
TTS_TEMPERATURE = .6
PREDICTOR_TEMPERATURE = .3
TTS_TOP_K = 30
TTS_TOP_P = .9
# A phrase kept for good is made whole and checked before it is kept: made again up to LIVE_TAKES times when its 95th
# percentile of pitch is more than SHRIEK_RATIO times its median, or its median is more than LIVE_BAND from its voice's
# usual; of all, the least off is kept. Live speech stays streamed (a slow GPU would have it wait for a whole sentence),
# each piece checked as it comes: one whose 90th percentile is over SHRIEK_RATIO times its voice's usual is not said.
LIVE_TAKES = 3
NO_VOICE_OFF = 10.0   # how far off a take with no voice in it is: past any take with one
SHRIEK_RATIO = 2.0            # 11/29: the shrieks 2.6-3.6, everyday takes 1.2-1.5
LIVE_BAND = .35               # 11/29: everyday medians 206-320 Hz, the takes "in another voice" 447-473 (usual 270)
VOICE_USUAL = {"vivian": 270.0}   # pyin medians of its takes, 11/29; others learn theirs from what they say
USUAL_MIN = 8                 # takes said before a voice's own usual is trusted over VOICE_USUAL
# The wake words as the spotter's tokens: English phones from its en.phone lexicon, Mandarin initials and toned finals.
# Tested 11/19 on 32 synthetic samples: 25 caught at :2.0 #0.15 and no false alarm in 142 s of the user's own speech.
KEYWORDS = ["HH AY1 EH1 S T UW1 AY1 :2.0 #0.15 @hi_s2i", "HH AY1 EH1 S S K W EH1 R AY1 :2.0 #0.15 @hi_s2i",
            "n ǐ h ǎo x iǎo AY1 :2.0 #0.15 @xiao_i", "n ǐ h ǎo x iǎo ài :2.0 #0.15 @xiao_i"]
# Listened for only while the node talks, by a spotter of their own (in the same one they cost the wake words a
# few catches): "别说了" stops it. Tested 11/20 on 12 takes in 6 voices: 11 caught in a quiet room, 9 over the speaker
# after echo cancelling, none in the user's session or its own 98 replies. "停一下", "停" and "stop" were missed or
# set off by its own replies.
STOP_KEYWORDS = ["b ié sh uō l e :2.0 #0.15 @stop"]
TTS_LANGUAGES = {"zh": "Chinese", "en": "English", "ja": "Japanese", "ko": "Korean", "es": "Spanish", "fr": "French",
                 "de": "German"}
TTS_VOICES = {"ja": "ono_anna", "ko": "sohee"}   # anyone else: the speaker chosen on the Voice page (serena unless)
SPEAKERS = ("serena", "vivian", "uncle_fu", "dylan", "eric")   # its Mandarin speakers (11/20: Serena "太温柔，太夹了")
HAN = re.compile(r"[\u4e00-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")
HANGUL = re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")
CANTONESE = set("嘅喺咗唔哋冇嘢啲佢乜嚟睇噉咁嗰")
LATIN_WORDS = {
    "en": set("the i i'm you is are it please turn on off light lights what how help me my can fine okay ok thank thanks "
              "need stop yes no am don't do to and time now hey hi".split()),
    "es": set("el la los las de que y por favor luz luces ayuda estoy bien apaga enciende qué hora sí gracias necesito "
              "es una un mi con para está".split()),
    "fr": set("le la les de je tu vous est lumière aide moi ça bien éteins allume quelle heure oui non merci besoin "
              "suis une et pas il s'il plaît".split()),
    "de": set("der die das und ich du ist bitte licht hilfe mir mach aus an wie spät ja nein danke brauche bin gut "
              "ein eine nicht es mein".split()),
}
ACCENTS = {"es": set("ñ¿¡áíóú"), "fr": set("èêàçœëîïôûù"), "de": set("äöüß")}


def guess_language(text):
    """The language of a sentence from its writing, for a recogniser that does not say: kana is Japanese, hangul
    Korean, Chinese characters Mandarin (Cantonese with its own characters), and Latin letters by their accents and
    commonest words. "" when there is nothing to tell by."""
    if KANA.search(text):
        return "ja"
    if HANGUL.search(text):
        return "ko"
    if HAN.search(text):
        return "yue" if CANTONESE & set(text) else "zh"
    words = re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", text.lower())
    if not words:
        return ""
    scores = {lang: sum(w in vocab for w in words) + 2 * sum(ch in ACCENTS.get(lang, ()) for ch in text.lower())
              for lang, vocab in LATIN_WORDS.items()}
    best = max(scores, key=lambda lang: (scores[lang], lang == "en"))
    return best if scores[best] else "en"


ASR_LANGUAGES = {"chinese": "zh", "cantonese": "yue", "english": "en", "japanese": "ja", "korean": "ko", "spanish": "es",
                 "french": "fr", "german": "de"}


class Stretch:
    """Speech faster or slower without changing its pitch, for the speaking speed setting: WSOLA with 30 ms frames
    15 ms apart in the output, each taken from where the input has got to (give or take 7.5 ms) wherever it best goes
    on from the frame before. Takes float samples at RATE in pieces (push, then finish) and gives them back the same
    way, so streamed speech is stretched as it comes."""
    N, HOP, TOL = 480, 240, 120

    def __init__(self, np, speed):
        self.np = np
        self.speed = float(speed)
        self.x = np.zeros(0, np.float32)    # input from index x0 on
        self.x0 = 0
        self.n_in = 0                       # input samples had so far
        self.k = 0                          # the next output frame
        self.prev = None                    # where in the input the last frame was taken from
        self.acc = np.zeros(self.N, np.float32)   # overlap-add, output from index (k * HOP) on
        n = np.arange(self.N)
        self.win = (.5 - .5 * np.cos(2 * np.pi * n / self.N)).astype(np.float32)   # periodic Hann: sums to 1

    def _frame(self, end_of_input):
        """One output frame: HOP finished samples, None until there is input enough, False once all input is used."""
        np, N, HOP, TOL = self.np, self.N, self.HOP, self.TOL
        nominal = int(round(self.k * HOP * self.speed))
        if end_of_input and nominal >= self.n_in:
            return False
        natural = None if self.prev is None else self.prev + HOP
        lo, hi = (nominal, nominal) if natural is None else (max(0, nominal - TOL), nominal + TOL)
        need = max(hi, natural or 0) + N
        if need > self.n_in and not end_of_input:
            return None
        x = self.x
        if need - self.x0 > len(x):
            x = np.concatenate([x, np.zeros(need - self.x0 - len(x), np.float32)])   # silence after the end
        if natural is None:
            take = nominal
        else:
            ref = x[natural - self.x0:natural - self.x0 + N]
            take = lo + int(np.argmax(np.correlate(x[lo - self.x0:hi - self.x0 + N], ref, "valid")))
        self.acc += x[take - self.x0:take - self.x0 + N] * self.win
        done = self.acc[:HOP].copy()
        self.acc = np.concatenate([self.acc[HOP:], np.zeros(HOP, np.float32)])
        self.prev = take
        self.k += 1
        keep_from = min(int(round(self.k * HOP * self.speed)) - TOL, take + HOP, self.x0 + len(self.x))
        if keep_from > self.x0:
            self.x = self.x[keep_from - self.x0:]
            self.x0 = keep_from
        return done

    def push(self, a, end_of_input=False):
        np = self.np
        a = np.asarray(a, np.float32)
        self.x = np.concatenate([self.x, a])
        self.n_in += len(a)
        out = []
        while True:
            done = self._frame(end_of_input)
            if done is None or done is False:
                break
            out.append(done)
        if end_of_input:
            out.append(self.acc[: self.HOP].copy())
        return np.concatenate(out) if out else np.zeros(0, np.float32)

    def finish(self, a=()):
        return self.push(a, end_of_input=True)


def tts_modules(base):
    """The qwen-tts model and its speech tokenizer's model, which keeps its own device."""
    tokenizer = getattr(base.model, "speech_tokenizer", None)
    return [base.model] + ([tokenizer.model] if tokenizer is not None and hasattr(tokenizer, "model") else [])


def touch_pages(modules):
    """Reads one value from every memory page of these modules' weights, and returns how many bytes that went over.
    Windows takes memory a process has not used for a while out of RAM: after some hours parked the voice took 4.8 s
    rather than 1.2 s to come back to the GPU, and the first reply in its own words then started after 7.1 s rather
    than 2.6 s (11/20). Read like this every minute, it is kept like memory in use. Page-locked memory (which the GPU
    also copies faster) is not allowed this big on Windows: 2 GB of it was refused."""
    seen, done = 0, set()
    for module in modules:
        for tensor in list(module.parameters()) + list(module.buffers()):
            if tensor.device.type != "cpu" or not tensor.numel() or tensor.data_ptr() in done:
                continue
            done.add(tensor.data_ptr())
            tensor.detach().reshape(-1)[::max(1, PAGE // tensor.element_size())].sum()
            seen += tensor.numel() * tensor.element_size()
    return seen


def clauses_of(text, lang):
    """A reply in clauses, each ending at a comma or a full stop, short ones joined to the next (a clause of a word or
    two said on its own sounds clipped). Not split inside a number like 3.5."""
    pieces = [p.strip() for p in re.split(r"(?<=[，。！？；、!?;,])|(?<=\.)(?=\s)", text) if p.strip()]
    cjk = lang in ("zh", "yue", "ja", "ko")
    out = []
    for piece in pieces:
        if out:
            prev = out[-1]
            size = len(re.sub(r"\W", "", prev)) if cjk else len(prev.split())
            if size < (5 if cjk else 3):
                out[-1] = prev + ("" if cjk else " ") + piece
                continue
        out.append(piece)
    return out or [text]


def stretch_pcm(np, pcm, speed):
    """Whole int16 speech at another speed (1 leaves it as it is)."""
    if not pcm or abs(speed - 1) < .02:
        return pcm
    s = Stretch(np, speed)
    y = s.finish(np.frombuffer(pcm, "<i2").astype(np.float32) / 32768)
    return (np.clip(y, -1, 1) * 32767).astype("<i2").tobytes()


class Tightener:
    """Worker.tighten for speech that comes in pieces: silence is held back until speech goes on, then let through
    whole if short, cut to PAUSE_KEEP_S if longer than PAUSE_MAX_S, or at the start to EDGE_KEEP_S; at the end
    EDGE_KEEP_S of it is kept. Takes float samples at RATE, gives int16 bytes."""

    def __init__(self, np):
        self.np = np
        self.rest = np.zeros(0, np.float32)
        self.quiet = []
        self.started = False

    def push(self, a):
        np = self.np
        frame = RATE // 50
        a = np.concatenate([self.rest, np.asarray(a, np.float32)])
        n = len(a) // frame
        self.rest = a[n * frame:]
        out = []
        for f in a[: n * frame].reshape(n, frame):
            if np.sqrt(np.mean(np.square(f))) < .01:
                self.quiet.append(f)
                continue
            if not self.started:
                out += self.quiet[len(self.quiet) - min(len(self.quiet), int(EDGE_KEEP_S * 50)):]
            elif len(self.quiet) > int(PAUSE_MAX_S * 50):
                keep = int(PAUSE_KEEP_S * 50)
                out += self.quiet[:keep // 2] + self.quiet[len(self.quiet) - (keep - keep // 2):]
            else:
                out += self.quiet
            out.append(f)
            self.quiet, self.started = [], True
        return self._pcm(out)

    def finish(self, a):
        tail = self.push(a)
        end = self.quiet[:int(EDGE_KEEP_S * 50)] if self.started else []
        self.quiet = []
        return tail + self._pcm(end)

    def _pcm(self, frames):
        np = self.np
        if not frames:
            return b""
        return (np.clip(np.concatenate(frames), -1, 1) * 32767).astype("<i2").tobytes()


class Worker:
    def __init__(self, conn, models, mode, tts="0.6B", style="", speaker="serena"):
        self.conn = conn
        self.models = Path(models)
        self.mode = mode                  # "full": recognition on the GPU; "light": nothing on the GPU
        self.tts_model = TTS_MODELS.get(tts, TTS_MODELS["0.6B"])
        self.style = style if tts == "1.7B" else ""   # the 0.6B model takes no instruction
        self.tts_speaker = speaker if speaker in SPEAKERS else "serena"   # whose voice (self.speaker tells voices apart)
        self.send_lock = threading.Lock()
        self.speech_jobs = queue.Queue()
        self.tts = None
        self.cpu_tts = None               # Kokoro, once it has been wanted
        self.gpu_voice = mode == "full"   # whether the voice is made on the graphics card; with no CUDA, it is not
        self.tts_parked = None            # the speech model in the PC's memory while it is off the GPU
        self.warm_at = 0.0                # when it was last read through there (see keep_warm)
        self.stream_rate = 2.0            # seconds of speech made per second, as last measured
        self.speed = 1.0                  # the speaking speed setting: speech is stretched to it as it is sent
        self.cancelled = set()            # streamed speech the Hub no longer wants
        self.tts_used = 0.0
        self.keep_voice = False           # performance: never moved off the graphics card when unused
        self.tts_lock = threading.Lock()
        # Capturing CUDA graphs (the speech model's first sentence after loading) fails, and takes down whatever else
        # touched the GPU meanwhile, if recognition runs at the same time: the worker died that way on 11/19 when the
        # user spoke just after waking it. Both hold this lock.
        self.gpu_lock = threading.Lock()
        self.asr_lock = threading.Lock()   # one sentence at a time through the recogniser: the writer's, or tidy's
        self.aec = None                   # WebRTC AEC3, if pywebrtc-audio is installed
        self.asr_cpu = self.asr = self.sensevoice = None
        self.speaker = None               # who is speaking, if the speaker model is there
        self.far = bytearray()            # the reference, int16, consumed as the microphone's samples come in
        self.near_at = 0.0                # when the last microphone samples came
        self.echoing = False              # the node is talking
        self.echo_in = self.echo_out = 0.0   # energy into and out of the echo canceller, for its report
        self.cache = self.models / "phrases"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.usual = {}                    # language: its voice's usual pitch (Hz), from its kept phrases (B-175)
        self.live_pitch = {}               # language: pyin medians of the takes said, for take_off (11/29)
        self.pyin_warm = False
        self.untidy = collections.deque()  # (text, language): kept phrases still to be checked against it
        self.retake = None                 # the one being made again: how far off the best so far is, it, takes made
        self.checked = None                # names of the kept phrases checked already (CHECKED), once read
        # Sentences are written down in a thread of their own (see writing), and the Hub is told someone is being
        # heard from the start of a sentence until what was heard has been sent
        self.heard = collections.deque()   # (time.monotonic(), job): HEARD_KEPT a stream, HEARD_ALL in all (hand_on)
        self.hearing_lock = threading.RLock()
        self.heard_ready = threading.Condition(self.hearing_lock)
        self.in_speech = False            # the VAD is in a sentence
        self.to_write = {}                # stream: its sentences handed on and not yet written down
        self.hearing_said = False         # what the Hub was last told
        self.writing_since = None         # when the sentence being written down was taken up (time.monotonic)
        self.broken = None                # what stopped the writing thread: the listening loop raises it

    def send(self, *message):
        if message[0] in ("wake", "sentence") and isinstance(message[1], dict):
            # the stream it was heard in, so the Hub lets go of an earlier one's (review 15, B-103); a
            # sentence written down later says the stream it ended in
            message = (message[0], {"stream": getattr(self, "stream", 0), **message[1]}, *message[2:])
        with self.send_lock:
            self.conn.send(message)

    # Loading

    def load(self):
        import numpy as np
        import sherpa_onnx
        import torch
        from silero_vad import VADIterator, load_silero_vad
        self.np, self.torch = np, torch
        started = time.perf_counter()
        self.vad_model = load_silero_vad(onnx=True)
        self.vad = VADIterator(self.vad_model, sampling_rate=RATE, threshold=.5, min_silence_duration_ms=MIN_SILENCE_MS,
                               speech_pad_ms=60)
        kws = self.models / KWS_DIR

        def spotter(name, lines):
            keywords = self.models / name
            keywords.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return sherpa_onnx.KeywordSpotter(**{key: str(kws / name) for key, name in KWS_FILES.items()},
                                              keywords_file=str(keywords), num_threads=1)
        self.kws = spotter("wake-keywords.txt", KEYWORDS)
        self.kws_stream = self.kws.create_stream()
        self.stop_kws = spotter("stop-keywords.txt", STOP_KEYWORDS)
        self.stop_stream = self.stop_kws.create_stream()
        try:
            # Its reference is what the Hub sends the speaker, which since the 11/20 firmware plays at 16 kHz exactly
            # like the microphone: before that it drifted 0.8 % and nothing could be cancelled.
            from pywebrtc_audio import EchoCanceller
            self.aec = EchoCanceller(RATE, 1, stream_delay_ms=AEC_DELAY_MS)
        except Exception:
            self.aec = None
        self.asr_cpu = None
        self.gpu_voice = self.mode == "full" and torch.cuda.is_available()
        chosen = recogniser(self.models, self.mode, torch.cuda.is_available())
        if chosen == "cpu":
            d = self.models / ASR_CPU_DIR
            self.asr_cpu = sherpa_onnx.OfflineRecognizer.from_qwen3_asr(
                **{key: str(d / name) for key, name in ASR_CPU_FILES.items()}, num_threads=4,
                max_new_tokens=96, hotwords=ASR_HOTWORDS)
            self.asr = None
            self.asr_name = "Qwen3-ASR-0.6B int8 (CPU)"
            self.recognise(np.zeros(RATE, np.float32))
        elif chosen == "gpu" and self.load_gpu_asr():
            pass
        else:
            d = self.models / SENSEVOICE_DIR
            self.sensevoice = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                **{key: str(d / name) for key, name in SENSEVOICE_FILES.items()}, num_threads=4, use_itn=True,
                language="auto")
            self.asr = None
            self.asr_name = "SenseVoice-Small (CPU)"
        speaker = self.models / SPEAKER_MODEL
        if speaker.is_file():
            try:
                self.speaker = sherpa_onnx.SpeakerEmbeddingExtractor(
                    sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(speaker), num_threads=1))
            except Exception as exc:
                self.send("error", f"speaker model: {exc!r}")
        self.send("ready", {"mode": self.mode, "asr": self.asr_name, "echo_cancel": self.aec is not None,
                            "speaker": self.speaker is not None, "load_s": round(time.perf_counter() - started, 1),
                            "gpu_gb": self.gpu_gb()})

    def load_gpu_asr(self):
        """The GPU recogniser, or False with what went wrong said, for SenseVoice to be loaded in its place: what the
        check found here could still fail to load, and the worker never came up (review 24C)."""
        torch, np = self.torch, self.np
        try:
            from transformers import AutoModelForMultimodalLM, AutoProcessor
            asr_model = local_model(self.models, ASR_MODEL)
            self.processor = AutoProcessor.from_pretrained(asr_model, cache_dir=self.models / "hf")
            self.asr = AutoModelForMultimodalLM.from_pretrained(asr_model, cache_dir=self.models / "hf",
                                                                dtype=torch.bfloat16, device_map="cuda")
            self.asr_name = "Qwen3-ASR-0.6B (GPU)"
            self.recognise(np.zeros(RATE, np.float32))   # the first run sets up the GPU kernels
            return True
        except Exception as exc:   # noqa: BLE001 - any failure to load: the fallback is what is checked for
            if "CUDA" in repr(exc) and "out of memory" not in repr(exc):
                raise   # the GPU is left unusable: the Hub starts a fresh worker
            self.send("error", f"GPU recogniser: {exc!r}; SenseVoice in its place")
            self.asr = self.processor = None
            return False

    def gpu_gb(self):
        torch = self.torch
        return round(torch.cuda.memory_allocated() / 2**30, 2) if torch.cuda.is_available() else 0.0

    # Hearing

    def voiceprint(self, samples):
        """Who said it, as a unit vector (192 numbers, about 20 ms on one CPU thread), or None without the model. It
        tells people apart only roughly through this microphone: two sentences of the user's, half a metre to two metres
        away, matched each other no better than 0.14 in one case in twenty (eval/speaker_test.py, 11/20)."""
        if self.speaker is None:
            return None
        np = self.np
        try:
            stream = self.speaker.create_stream()
            stream.accept_waveform(RATE, np.asarray(samples, np.float32))
            stream.input_finished()
            e = np.asarray(self.speaker.compute(stream), np.float32)
        except Exception:
            return None
        size = float(np.linalg.norm(e))
        return [round(float(x), 4) for x in e / size] if size > 0 else None

    def recognise(self, samples, note=True):
        """What was said, and its language. note: whether it is the sentence the writer is writing down, for whom
        cut_short is kept; a kept phrase checked by its words (tidy) is not, and its turn waits for the writer's."""
        with self.asr_lock:
            return self._recognise(samples, note)

    def _recognise(self, samples, note):
        np = self.np
        if note:
            self.cut_short = False
        if self.asr_cpu is not None:
            s = self.asr_cpu.create_stream()
            s.accept_waveform(RATE, np.asarray(samples, np.float32))
            self.asr_cpu.decode_stream(s)
            text = s.result.text.strip()
            return text, guess_language(text)
        if self.asr is not None:
            torch = self.torch
            inputs = self.processor.apply_transcription_request(audio=samples).to(self.asr.device, self.asr.dtype)
            with self.gpu_lock, torch.inference_mode():
                out = self.asr.generate(**inputs, max_new_tokens=ASR_TOKENS, do_sample=False)
            if note:
                self.cut_short = out.shape[1] - inputs["input_ids"].shape[1] >= ASR_TOKENS
            parsed = self.processor.decode(out[:, inputs["input_ids"].shape[1]:], return_format="parsed")[0]
            lang = (parsed.get("language") or "").strip().lower()
            return (parsed.get("transcription") or "").strip(), ASR_LANGUAGES.get(lang, lang[:2])
        s = self.sensevoice.create_stream()
        s.accept_waveform(RATE, np.asarray(samples, np.float32))
        self.sensevoice.decode_stream(s)
        return s.result.text.strip(), (getattr(s.result, "lang", "") or "").strip("<|>")

    def tell_hearing(self, speaking=None, handed=None, written=None):
        """Whether someone is being heard, as the Hub is told it: from the start of a sentence until it has been
        written down and sent, as before the writing had a thread of its own, so that nothing is said into the gap
        (B-121). handed and written are the stream of a sentence handed on or written down. Only this stream's
        sentences count: the last room's still waiting held the next one as heard (review 19B). Both threads
        change it."""
        with self.hearing_lock:
            if speaking is not None:
                self.in_speech = speaking
            if handed is not None:
                self.to_write[handed] = self.to_write.get(handed, 0) + 1
            if written is not None:
                left = self.to_write.get(written, 0) - 1
                if left > 0:
                    self.to_write[written] = left
                else:
                    self.to_write.pop(written, None)
            on = self.in_speech or self.to_write.get(getattr(self, "stream", 0), 0) > 0
            if on != self.hearing_said:
                self.hearing_said = on
                self.send("hearing", on)

    def hand_on(self, speech, keyword, ended, alone):
        """A sentence heard, to be written down in the writing thread, with the stream it was heard in: the listening
        loop goes straight back to the wake word and "stop"."""
        stream = getattr(self, "stream", 0)
        with self.hearing_lock:
            if self.to_write.get(stream, 0) >= HEARD_KEPT:
                self.tell_hearing(speaking=False)
                self.send("error", f"recognition: {HEARD_KEPT} sentences waiting, one let go")
                return
            if len(self.heard) >= HEARD_ALL:
                # earlier streams' left no end of them ahead of this one: the oldest of them goes (review 22A)
                old = next((item for item in self.heard if item[1][4] != stream), None)
                if old is None:
                    self.tell_hearing(speaking=False)
                    self.send("error", f"recognition: {HEARD_ALL} sentences waiting, one let go")
                    return
                self.heard.remove(old)
                self.tell_hearing(written=old[1][4])
                self.send("error", f"recognition: {HEARD_ALL} sentences waiting, one of stream {old[1][4]} let go")
            self.tell_hearing(speaking=False, handed=stream)
            self.heard.append((time.monotonic(), (speech, keyword, ended, alone, stream)))
            self.heard_ready.notify()

    def writing(self):
        """Writes down each sentence heard. In the listening loop, as it was, the wake word and "stop" went unheard
        for as long as it took, up to seconds on the CPU (review of 11/23, B-121). In order: a wake word said on its
        own after a sentence comes after it."""
        while True:
            with self.heard_ready:
                while not self.heard:
                    self.heard_ready.wait()
                queued, job = self.heard.popleft()
                stale = time.monotonic() - queued > HEARD_STALE_S
                if not stale:
                    self.writing_since = time.monotonic()
            if stale:
                # waited too long behind others: what it answered has moved on (review 22A)
                self.tell_hearing(written=job[4])
                self.send("error", f"recognition: a sentence of stream {job[4]} waited over {HEARD_STALE_S} s, let go")
                continue
            try:
                self.write_down(*job)
            except Exception as exc:
                self.broken = exc   # the GPU is left unusable: the listening loop raises it, and the Hub starts afresh
                return
            finally:
                with self.hearing_lock:
                    self.writing_since = None
                self.tell_hearing(written=job[4])

    def level_db(self, speech):
        """How loud a stretch of speech was, in dBFS: the mean of its louder half of 20 ms frames, so pauses do not
        lower it. The one near the microphone is louder than talk across the room (the user, 11/30). None if it
        cannot be measured: the sentence is then heard at any level, never lost to its loudness (full run of 4c647d0:
        before the models were loaded self.np was not there, and the sentence was never sent)."""
        np = getattr(self, "np", None)
        if np is None:
            return None
        try:
            a = np.asarray(speech, np.float32)
            n = len(a) // 320
            if n < 1:
                return -100.0
            rms = np.sqrt(np.mean(np.square(a[:n * 320].reshape(n, 320)), axis=1))
            top = np.sort(rms)[n // 2:]
            level = float(np.mean(top)) if len(top) else 0.0
            return round(20 * float(np.log10(max(level, 1e-5))), 1)
        except Exception:   # noqa: BLE001 - a level is never worth a sentence
            return None

    def write_down(self, speech, keyword, ended, alone, stream):
        if alone:
            # Only the wake word: said so, without writing it down
            self.send("wake", {"by": "keyword", "word": keyword, "alone": True, "voice": self.voiceprint(speech),
                               "stream": stream, "level_db": self.level_db(speech)})
            return
        started = time.perf_counter()
        try:
            text, lang = self.recognise(speech)
        except Exception as exc:
            if "CUDA" in repr(exc):
                raise
            self.send("error", f"recognition: {exc!r}")   # one sentence lost, not the assistant
            text, lang = "", ""
        if text:
            self.send("sentence", {"text": text, "lang": lang, "seconds": round(len(speech) / RATE, 2),
                                   "asr_ms": round(1000 * (time.perf_counter() - started)),
                                   "cut_short": bool(getattr(self, "cut_short", False)),
                                   "keyword": keyword, "voice": self.voiceprint(speech), "stream": stream,
                                   "level_db": self.level_db(speech)})
        elif keyword and ended:
            # its name, and nothing written down after it: the name alone, said at once
            self.send("wake", {"by": "keyword", "word": keyword, "alone": True, "voice": self.voiceprint(speech),
                               "stream": stream, "level_db": self.level_db(speech)})

    def answers_pings(self):
        """The writing thread is alive and not stuck on one sentence: otherwise no pong, and the Hub ends the worker
        and starts another (B-067), as it did when writing down was in this loop."""
        since = self.writing_since
        return since is None or time.monotonic() - since < WRITING_STUCK_S

    def listen(self):
        np, torch = self.np, self.torch
        pending = np.zeros(0, np.float32)
        history = np.zeros(0, np.float32)     # the last PREROLL_S, for the start of a sentence
        speech = None                         # samples of the sentence being heard
        voiced_from = 0                       # where the VAD said that speech began, by its sample count
        kws_hit = None
        kws_at = None                         # where in it the keyword spotter fired
        from scipy.signal import lfilter
        alpha = 1 / (1 + 2 * np.pi * 80 / RATE)   # first-order high-pass at 80 Hz: the mic's low rumble
        hp_b, hp_a, hp_state = [alpha, -alpha], [1.0, -alpha], np.zeros(1)
        while True:
            message = self.conn.recv()
            if self.broken is not None:
                raise self.broken
            kind = message[0]
            if kind == "quit":
                return
            if kind == "speak":
                # Speech made before comes straight off the disk, never queued behind the voice being loaded
                path = self.phrase_path(message[2], message[3])
                if path.exists():
                    self.send("speech", message[1], self.at_speed(self.tighten(path.read_bytes())), {"ms": 0})
                else:
                    self.speech_jobs.put(message[1:])
                continue
            if kind == "cancel":
                self.cancelled.add(message[1])
                continue
            if kind == "ping":   # from this loop, so a loop that has stopped answers nothing (B-067)
                if self.answers_pings():
                    self.send("pong", message[1])
                continue
            if kind == "speed":
                self.speed = min(1.6, max(.6, float(message[1])))
                continue
            if kind == "stream":
                path = self.phrase_path(message[2], message[3])
                if path.exists():
                    self.send("speech_part", message[1], self.at_speed(self.tighten(path.read_bytes())))
                    self.send("speech_end", message[1], {"ms": 0})
                elif not self.can_speak(message[3]):
                    self.send("speech_end", message[1], {"error": "no voice in this mode"})
                else:
                    self.speech_jobs.put(message)
                continue
            if kind == "warm":
                self.speech_jobs.put(("warm",))
                continue
            if kind == "keep":
                # performance (the user, 11/25): the voice stays on the graphics card rather than leaving it after
                # TTS_IDLE_S unused
                self.keep_voice = bool(message[1])
                continue
            if kind == "prepare":
                # with the phrases that may be made again (B-175): none, from a Hub that does not say
                self.speech_jobs.put(("prepare", message[1], message[2] if len(message) > 2 else []))
                continue
            if kind == "far":
                if not self.far and time.perf_counter() - self.near_at < .5:
                    # A new stream: line its start up with the microphone sample heard as it arrived, not with
                    # wherever the microphone's next frame happens to begin
                    self.far += bytes(2 * int(min(.2, time.perf_counter() - self.near_at) * RATE))
                self.far += message[1]
                del self.far[:max(0, len(self.far) - int(FAR_MAX_S * RATE) * 2)]
                continue
            if kind == "echo":
                # The node is talking: only the keyword spotter listens, so the wake word can interrupt it
                self.near_at = time.perf_counter()
                self.echoing = True
                near = np.frombuffer(message[1], "<i2")
                if self.aec is not None:
                    take = min(len(self.far), len(message[1]))
                    far = np.frombuffer(bytes(self.far[:take]) + bytes(len(message[1]) - take), "<i2")
                    del self.far[:take]
                    clean = self.aec.process(near, far)
                    self.echo_in += float(np.square(near.astype(np.float32)).sum())
                    self.echo_out += float(np.square(clean.astype(np.float32)).sum())
                    y = clean.astype(np.float32) / 32768
                else:
                    y, hp_state = lfilter(hp_b, hp_a, near.astype(np.float32) / 32768, zi=hp_state)
                y = y.astype(np.float32)
                for spotter, stream, stop in ((self.kws, self.kws_stream, False),
                                              (self.stop_kws, self.stop_stream, True)):
                    stream.accept_waveform(RATE, y)
                    while spotter.is_ready(stream):
                        spotter.decode_stream(stream)
                        found = spotter.get_result(stream)
                        if found:
                            spotter.reset_stream(stream)
                            self.send("wake", {"by": "keyword", "word": found, "barge": True, "stop": stop})
                continue
            if kind == "reset":
                if len(message) > 1:
                    self.stream = message[1]   # a new microphone stream: what follows is heard in it
                self.vad.reset_states()
                pending = np.zeros(0, np.float32)
                self.tell_hearing(speaking=False)   # the speech being heard is let go
                speech, kws_hit = None, None
                self.kws.reset_stream(self.kws_stream)
                self.stop_kws.reset_stream(self.stop_stream)
                continue
            if kind != "audio":
                continue
            self.near_at = time.perf_counter()
            if self.echoing:
                self.echoing = False
                self.far.clear()   # the node has stopped: what was left of the reference was never played
                self.report_echo()
            x = np.frombuffer(message[1], "<i2").astype(np.float32) / 32768
            y, hp_state = lfilter(hp_b, hp_a, x, zi=hp_state)
            y = y.astype(np.float32)
            self.kws_stream.accept_waveform(RATE, y)
            while self.kws.is_ready(self.kws_stream):
                self.kws.decode_stream(self.kws_stream)
                found = self.kws.get_result(self.kws_stream)
                if found:
                    self.kws.reset_stream(self.kws_stream)
                    kws_hit = found
                    kws_at = len(speech) if speech is not None else 0
                    self.send("wake", {"by": "keyword", "word": found})
            pending = np.concatenate([pending, y])
            while len(pending) >= WINDOW:
                chunk, pending = pending[:WINDOW], pending[WINDOW:]
                event = self.vad(torch.from_numpy(chunk))
                if speech is not None:
                    speech = np.concatenate([speech, chunk])
                if event and "start" in event and speech is None:
                    speech = np.concatenate([history, chunk])
                    voiced_from = event["start"]   # the VAD's own sample count
                    self.tell_hearing(speaking=True)   # someone is speaking: nothing is said over them (sixth review)
                ended = event and "end" in event and speech is not None
                # what the VAD heard as speech, not the buffer with the 0.25 s before it and the pause after it: a
                # 32 ms blip after a full pre-roll passed the buffer's length (review 13, B-032)
                voiced = ((event["end"] if ended else getattr(self.vad, "current_sample", 0)) - voiced_from) if speech is not None else 0
                if speech is not None and (ended or len(speech) >= MAX_SPEECH_S * RATE):
                    alone = bool(kws_hit and ended and len(speech) - (kws_at or 0) < WAKE_ALONE_S * RATE)
                    if alone or len(speech) >= MIN_SPEECH_S * RATE and voiced >= MIN_VOICED_S * RATE:
                        self.hand_on(speech, kws_hit, ended, alone)
                    else:
                        self.tell_hearing(speaking=False)
                    speech, kws_hit, kws_at = None, None, None
                    if not ended:
                        self.vad.reset_states()
                history = np.concatenate([history, chunk])[-int(PREROLL_S * RATE):]

    def report_echo(self):
        """How much of the node's own voice the echo canceller took out of the microphone, for the Voice page."""
        if self.echo_in > 0 and self.echo_out > 0:
            import math
            self.send("echo", {"reduced_db": round(10 * math.log10(self.echo_in / self.echo_out), 1)})
        self.echo_in = self.echo_out = 0.0

    # Speaking

    def phrase_path(self, text, lang):
        key = hashlib.sha1(f"{self.tts_model}|{self.style}|{TTS_TEMPERATURE}|{self.voice(lang)}|{lang}|{text}".encode("utf-8")).hexdigest()[:20]
        return self.cache / f"{key}.pcm"

    def voice(self, lang):
        return TTS_VOICES.get(lang, self.tts_speaker)

    def load_tts(self):
        """The speech model onto the GPU, with one short sentence to capture its CUDA graphs: about 2 s from the PC's
        memory, 5-9 s from the disk."""
        with self.tts_lock:
            if self.tts is None:
                from faster_qwen3_tts import FasterQwen3TTS
                started = time.perf_counter()
                how = "from the disk"
                if self.tts_parked is not None:
                    # Back from the PC's memory: 0.9 s, against 5-9 s from the disk (1.7B, 11/20)
                    base, self.tts_parked = self.tts_parked, None
                    self.move_tts(base, "cuda")
                    how = f"from memory (moved in {time.perf_counter() - started:.1f} s)"
                    tts = self.tts_graphs(base)
                else:
                    first = FasterQwen3TTS.from_pretrained(local_model(self.models, self.tts_model),
                                                           cache_dir=self.models / "hf")
                    tts = self.tts_graphs(first.model)   # its graphs at PREDICTOR_TEMPERATURE, not the loader's .9
                    del first
                    self.torch.cuda.empty_cache()
                loaded = time.perf_counter()
                with self.gpu_lock:
                    tts.generate_custom_voice(text="好。", speaker="serena", language="Chinese", temperature=.7)
                self.tts = tts
                print(f"speech model {self.tts_model}: loaded {how} in {loaded - started:.1f} s, "
                      f"graphs in {time.perf_counter() - loaded:.1f} s", file=sys.stderr, flush=True)
                if not self.pyin_warm:   # its first call compiles for about 4 s: not in the first reply (11/29)
                    self.pyin_of((self.np.sin(self.np.arange(RATE) * 2 * self.np.pi * 270 / RATE) * 8000).astype("<i2").tobytes())
                    self.pyin_warm = True
            self.tts_used = time.monotonic()

    def cpu_phrase_path(self, text, lang):
        key = hashlib.sha1(f"{KOKORO_DIR}|{KOKORO_VOICES.get(lang)}|{lang}|{text}".encode("utf-8")).hexdigest()[:20]
        return self.cache / f"{key}.pcm"

    def can_speak(self, lang):
        """Whether a sentence not made before can be spoken now: by the graphics card's voice, or by Kokoro."""
        return self.gpu_voice or (lang in KOKORO_VOICES and (self.models / KOKORO_DIR / "model.onnx").exists())

    def cpu_speech(self, text, lang, locked=False):
        """16 kHz int16 speech made by Kokoro on the processor. locked: tts_lock is held already, by a stream (it is a
        plain lock: taken again there, the voice stopped for good, review P3EM)."""
        import contextlib
        np = self.np
        with contextlib.nullcontext() if locked else self.tts_lock:
            if self.cpu_tts is None:
                import sherpa_onnx
                k = self.models / KOKORO_DIR
                model = sherpa_onnx.OfflineTtsModelConfig(kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                    model=str(k / "model.onnx"), voices=str(k / "voices.bin"), tokens=str(k / "tokens.txt"),
                    data_dir=str(k / "espeak-ng-data"), dict_dir=str(k / "dict"),
                    lexicon=f"{k / 'lexicon-us-en.txt'},{k / 'lexicon-zh.txt'}"), num_threads=4, provider="cpu")
                self.cpu_tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
                    model=model, rule_fsts=f"{k / 'phone-zh.fst'},{k / 'date-zh.fst'},{k / 'number-zh.fst'}",
                    max_num_sentences=1))
            made = self.cpu_tts.generate(text, sid=KOKORO_VOICES[lang], speed=1.0)
        import soxr
        a = soxr.resample(np.asarray(made.samples, np.float32), made.sample_rate, RATE)
        peak = float(np.abs(a).max()) if len(a) else 0.0
        if peak > 0:
            a = a * (.9 / peak)
        return (np.clip(a, -1, 1) * 32767).astype("<i2").tobytes()

    def make_speech(self, text, lang, keep=True):
        """16 kHz int16 speech, from the disk if made before; kept there if keep. With no voice on the graphics card,
        Kokoro's. None if it cannot be made here."""
        path = self.phrase_path(text, lang)
        if path.exists():
            pcm = self.tighten(path.read_bytes())
            if self.has_voice(pcm):
                return pcm
            path.unlink(missing_ok=True)   # kept with no voice in it (before 11/29's checks): made again (P3EM)
        if not self.gpu_voice:
            if not self.can_speak(lang):
                return None
            kept = self.cpu_phrase_path(text, lang)
            if kept.exists():
                pcm = self.tighten(kept.read_bytes())
                if self.has_voice(pcm):
                    return pcm
                kept.unlink(missing_ok=True)
            pcm = self.tighten(self.cpu_speech(text, lang))
            if not self.has_voice(pcm):
                return None
            if keep:
                kept.write_bytes(pcm)
            return pcm
        pcm = self.best_take(text, lang)   # checked for a shriek, its voice and its pace (11/29)
        if pcm is None:
            return None
        if not self.take_voiced:
            # no take with a voice in it: never silence given as said, nor kept here or by the Hub (reviews P3EG,
            # P3EL); Kokoro says it whole, or nothing is given
            return self.fallback_speech(text, lang)
        if keep:
            path.write_bytes(pcm)
        return pcm

    def fallback_speech(self, text, lang, locked=False):
        """Kokoro's whole sentence, when no take of the graphics card's voice is fit to say (review P3EL); None without
        Kokoro for the language, or when what it made has no voice in it either (review P3EM). locked: as cpu_speech."""
        if lang not in KOKORO_VOICES or not (self.models / KOKORO_DIR / "model.onnx").exists():
            return None
        try:
            pcm = self.tighten(self.cpu_speech(text, lang, locked=locked))
        except Exception as exc:
            self.send("error", f"fallback speech: {exc!r}")
            return None
        return pcm if self.has_voice(pcm) else None

    def has_voice(self, pcm):
        """Whether speech has a voice in it at all: some 50 ms of it louder than -26 dBFS (speech is made at a peak of
        0.9). Silence, kept or made, is never given as said (reviews P3EG-P3EM)."""
        if not pcm:
            return False
        a = self.np.frombuffer(pcm, "<i2")
        if int((self.np.abs(a.astype(self.np.int32)) > 1600).sum()) < RATE // 20:
            return False
        # loud is not yet a voice: noise or clicks are loud too; pyin finds voiced frames only in a voice (review P3EN)
        try:
            f0 = self.pyin_of(pcm)
        except ImportError:
            return True   # no librosa: loud is all that can be told
        return f0 is not None and float(self.np.median(f0)) < 650   # a buzz is pitched too, above any voice

    def synthesise(self, text, lang):
        self.load_tts()
        with self.tts_lock:
            return self._synthesise(text, lang)

    def _synthesise(self, text, lang):
        """synthesise(), tts_lock held already: a streamed clause made again whole (stream_speech)."""
        np = self.np
        self.tts_used = time.monotonic()
        audio, sr = self.tts.generate_custom_voice(text=text, speaker=self.voice(lang),
                                                   language=TTS_LANGUAGES.get(lang, "Chinese"),
                                                   instruct=self.style or None, temperature=TTS_TEMPERATURE,
                                                   top_k=TTS_TOP_K, top_p=TTS_TOP_P)
        import soxr
        a = soxr.resample(np.asarray(audio[0], np.float32), sr, RATE)
        peak = float(np.abs(a).max()) if len(a) else 0.0
        if peak > 0:
            a = a * (.9 / peak)
        return (np.clip(a, -1, 1) * 32767).astype("<i2").tobytes()

    @staticmethod
    def slow_limit(text, lang):
        """Seconds beyond which a sentence (its pauses cut) is said slower than the voice says it."""
        units = len(text.split()) * 2.5 if lang in ("en", "es", "fr", "de") else sum(ch.isalnum() for ch in text)
        return SLOW_S_PER_CHAR * max(units, 4) + 2 * EDGE_KEEP_S

    def pitch_of(self, pcm):
        """The median pitch (Hz) of speech's voiced 40 ms frames, each by its autocorrelation; None when too little of
        it is voiced to tell."""
        np = self.np
        a = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768
        frame, hop = RATE // 25, RATE // 100
        n = 1 + (len(a) - frame) // hop if len(a) >= frame else 0
        level = float(np.sqrt(np.mean(np.square(a)))) if len(a) else 0.0
        if n < 5 or level <= 0:
            return None
        frames = a[hop * np.arange(n)[:, None] + np.arange(frame)[None, :]] * np.hanning(frame).astype(np.float32)
        frames = frames[np.sqrt(np.mean(np.square(frames), axis=1)) >= .5 * level]
        if len(frames) < 5:
            return None
        ac = np.fft.irfft(np.square(np.abs(np.fft.rfft(frames, 2 * frame, axis=1))), axis=1)[:, :frame]
        lo, hi = RATE // 500, RATE // 70
        lag = lo + np.argmax(ac[:, lo:hi], axis=1)
        clear = ac[np.arange(len(lag)), lag] > .45 * np.maximum(ac[:, 0], 1e-12)
        if clear.sum() < 5:
            return None
        return float(np.median(RATE / lag[clear]))

    def pyin_of(self, pcm):
        """Pitch (Hz) of the voiced 20 ms frames of speech, by pyin up to 1000 Hz (the Hub's autocorrelation missed the
        shrieks: 11/29), or None."""
        import librosa
        np = self.np
        a = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768
        if len(a) < RATE // 5:
            return None
        f0, voiced, _ = librosa.pyin(a, fmin=70, fmax=1000, sr=RATE, frame_length=1024, hop_length=320)
        f0 = f0[voiced & ~np.isnan(f0)]
        return f0 if len(f0) >= 5 else None

    def take_off(self, pcm, text, lang):
        """How far a take is from being said: a shriek (its 95th percentile of pitch over SHRIEK_RATIO times its median),
        a median more than LIVE_BAND from its voice's usual, or slower than its voice; 0 when none of them."""
        import math
        np = self.np
        off = max(0.0, len(pcm) / 2 / RATE / self.slow_limit(text, lang) - 1)
        f0 = self.pyin_of(pcm)
        if f0 is None:
            # no voice in it at all, silence or noise: never chosen over a take with a voice, never kept (review P3EG)
            return off + NO_VOICE_OFF, None
        median = float(np.median(f0))
        off += max(0.0, float(np.percentile(f0, 95)) / median - SHRIEK_RATIO)
        heard = self.live_pitch.setdefault(lang, [])
        usual = float(np.median(heard)) if len(heard) >= USUAL_MIN else VOICE_USUAL.get(self.voice(lang))
        if usual:
            off += max(0.0, abs(math.log(median / usual)) - math.log(1 + LIVE_BAND))
        return off, median

    def shrieks(self, piece, lang):
        """Whether a streamed piece (float samples at RATE) is a shriek: its 90th percentile of pitch above SHRIEK_RATIO
        times its voice's usual (11/29: 839 Hz said, the voice at about 270)."""
        np = self.np
        heard = self.live_pitch.get(lang) or []
        usual = float(np.median(heard)) if len(heard) >= USUAL_MIN else VOICE_USUAL.get(self.voice(lang), 300.0)
        f0 = self.pyin_of((np.clip(piece, -1, 1) * 32767).astype("<i2").tobytes())
        return f0 is not None and float(np.percentile(f0, 90)) > SHRIEK_RATIO * usual

    def best_take(self, text, lang, job_id=None, make=None):
        """The sentence made whole up to LIVE_TAKES times, each checked (take_off); the first that is not off, else the
        least off (11/29: a reply shrieked). take_voiced says whether the one given has a voice in it (review P3EG).
        make: what makes a take, synthesise unless the caller holds tts_lock already."""
        best = None
        self.take_voiced = False
        for _ in range(LIVE_TAKES):
            if job_id is not None and job_id in self.cancelled:
                break
            pcm = self.tighten((make or self.synthesise)(text, lang))
            off, median = self.take_off(pcm, text, lang)
            if best is None or off < best[0]:
                best = (off, pcm, median)
            if off <= 0:
                break
        if best is None:
            return None
        self.take_voiced = best[2] is not None
        if best[2] is not None and best[0] <= 0:
            heard = self.live_pitch.setdefault(lang, [])
            heard.append(best[2])
            del heard[:-50]
        return best[1]

    def off_voice(self, pcm, text, lang, usual):
        """How far a phrase is from its voice's usual way of saying things: 0 when it is not slow and its pitch is
        within PITCH_BAND of usual, more the further it is past either."""
        import math
        off = max(0.0, len(pcm) / 2 / RATE / self.slow_limit(text, lang) - 1)
        f0 = self.pitch_of(pcm)
        if f0 and usual:
            off += max(0.0, abs(math.log(f0 / usual)) - math.log(1 + PITCH_BAND))
        return off

    def says_it(self, pcm, text):
        """Whether a take says its words: what the recogniser writes down of it is them exactly, letters and digits
        only. A take can drop or garble a word, and a kept phrase is said from then on: a likeness of 0.98 let "联系不上"
        said as "联系上" through (review P3CV). A good take the recogniser mishears is only not taken."""
        heard, _ = self.recognise(self.np.frombuffer(pcm, "<i2").astype(self.np.float32) / 32768, note=False)

        def plain(words):
            return "".join(ch for ch in words.lower() if ch.isalnum())
        return bool(plain(text)) and plain(heard) == plain(text)

    def checked_names(self):
        if self.checked is None:
            import json
            try:
                self.checked = set(json.loads((self.cache / CHECKED).read_text("utf-8")))
            except (OSError, ValueError, TypeError):
                self.checked = set()
        return self.checked

    def mark_checked(self, name):
        import json
        self.checked_names().add(name)
        part = self.cache / (CHECKED + ".part")
        part.write_text(json.dumps(sorted(self.checked)), "utf-8")
        os.replace(part, self.cache / CHECKED)

    def learn_voices(self, phrases, retakable):
        """After the kept phrases are made: each language's usual pitch, from all its kept phrases, and those of them
        that may be made again (retakable, the Hub's RETAKE_KEYS) and are not checked yet queued for tidy(). A language
        with none of those left is not read again."""
        checked = self.checked_names()
        retakable = set(retakable)
        kept = collections.defaultdict(list)
        for text, lang in phrases:
            path = self.phrase_path(text, lang)
            if path.exists():
                kept[lang].append((text, path))
        for lang, theirs in kept.items():
            if all(path.name in checked or (text, lang) not in retakable for text, path in theirs):
                continue
            pitches = [p for p in (self.pitch_of(path.read_bytes()) for _, path in theirs) if p]
            if len(pitches) < PRINT_MIN:
                continue
            self.usual[lang] = float(self.np.median(pitches))
            queued = set(self.untidy)
            self.untidy.extend((text, lang) for text, path in theirs
                               if (text, lang) in retakable and path.name not in checked and (text, lang) not in queued)

    def tidy(self):
        """One step in checking the kept phrases, taken only when nothing has waited to be said for a while: a phrase far
        from its voice's usual way is made again, a take a step, and the best of it and up to RETAKES takes is kept.
        The Hub is told, so that it says the new one from then on. Phrases found fine are passed in the same step, for up
        to a second."""
        until = time.monotonic() + 1
        while self.retake is None:
            if not self.untidy or time.monotonic() > until:
                return
            text, lang = self.untidy[0]
            path = self.phrase_path(text, lang)
            usual = self.usual.get(lang)
            if usual is None or not path.exists():
                self.untidy.popleft()
                continue
            off = self.off_voice(path.read_bytes(), text, lang, usual)
            if off:
                self.retake = [off, None, 0]
            else:
                self.untidy.popleft()
                self.mark_checked(path.name)
        text, lang = self.untidy[0]
        path = self.phrase_path(text, lang)
        usual = self.usual.get(lang)
        take = self.tighten(self.synthesise(text, lang))
        best = self.retake
        best[2] += 1
        off = self.off_voice(take, text, lang, usual)
        if off < best[0] and self.says_it(take, text):
            best[0], best[1] = off, take
        elif off < best[0]:
            off = best[0]   # nearer, but it did not say the words: no better than what is kept, and not taken
            print(f"kept phrase {path.name}: a take that did not say its words was not taken", file=sys.stderr,
                  flush=True)
        if off and best[2] < RETAKES:
            return
        self.untidy.popleft()
        self.retake = None
        if best[1] is not None:
            part = path.with_suffix(".part")
            part.write_bytes(best[1])
            os.replace(part, path)
            self.send("retaken", text, lang)
        print(f"kept phrase {path.name}: {best[2]} takes, {'a new one kept' if best[1] is not None else 'kept as it was'}"
              f" ({best[0]:.2f} off)", file=sys.stderr, flush=True)
        self.mark_checked(path.name)

    @staticmethod
    def expected_s(text, lang):
        """About how long the sentence takes to say, from its length."""
        if lang in ("zh", "yue", "ja", "ko"):
            return max(1.0, .22 * sum(ch.isalnum() for ch in text) + .3 * len(re.findall(r"[，。！？,.!?]", text)))
        return max(1.0, .38 * len(text.split()))

    def stream_speech(self, job_id, text, lang):
        """Speech sent piece by piece as the voice makes it, pauses cut as tighten() cuts them. The GPU makes speech
        faster than it is spoken (about 2x the 1.7B voice at full power), so pieces go out as they come. When it is
        slower (the laptop held the GPU to 33 W on 11/20: 0.36x), the reply is made clause by clause, and each clause
        is held back until what is left of it can be made while what is ready (and what is still playing) is spoken:
        the first clause starts early and no clause stops in the middle; the pauses fall between clauses."""
        if not self.gpu_voice:
            # Kokoro makes a sentence 3 to 4 times faster than it is said: made whole, then sent
            pcm = self.make_speech(text, lang)
            if pcm is None:
                self.send("speech_end", job_id, {"error": "no voice in this mode"})
                return
            self.send("speech_part", job_id, self.at_speed(pcm))
            self.send("speech_end", job_id, {"ms": 0, "voice": "kokoro"})
            return
        np = self.np
        import soxr
        started = time.perf_counter()
        first = None
        playing_until = 0.0   # when what has been sent will have been spoken
        state = {"held": [], "held_s": 0.0, "made": 0.0, "first_at": None, "first_len": 0.0, "going": False,
                 "expected": 0.0, "making": started}
        stretch = None

        def send_held():
            nonlocal first, playing_until
            if not state["held"]:
                return
            now = time.perf_counter()
            first = first if first is not None else now - started
            self.send("speech_part", job_id, b"".join(state["held"]))
            playing_until = max(playing_until, now) + state["held_s"]
            state["held"], state["held_s"] = [], 0.0

        def out(pcm, last=False):
            if stretch is not None:
                a = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768
                a = stretch.finish(a) if last else stretch.push(a)
                pcm = (np.clip(a, -1, 1) * 32767).astype("<i2").tobytes()
            if not pcm:
                return
            now = time.perf_counter()
            seconds = len(pcm) / 2 / RATE
            state["made"] += seconds
            if state["first_at"] is None:
                state["first_at"], state["first_len"] = now, state["made"]
                # the first piece alone already tells a slow GPU
                self.stream_rate = min(self.stream_rate, state["made"] / max(now - state["making"], 1e-3))
            elif now - state["first_at"] > .05:
                self.stream_rate = (state["made"] - state["first_len"]) / (now - state["first_at"])
            state["held"].append(pcm)
            state["held_s"] += seconds
            if state["going"] and self.stream_rate < 1 and playing_until - now < REHOLD_S:
                # The GPU slowed on the way (the laptop dropped to 35 W mid-sentence, 11/20: 7 gaps in one reply):
                # hold again until the rest can follow without a break, so it pauses once rather than at every piece
                state["going"] = False
            if not state["going"]:
                left = max(0.0, state["expected"] - state["made"])
                ready = max(0.0, playing_until - now) + state["held_s"]
                state["going"] = (self.stream_rate >= 1.2
                                  or ready >= left / max(self.stream_rate, .05) + STREAM_MARGIN_S)
            if state["going"]:
                send_held()

        parts = clauses_of(text, lang) if self.stream_rate < SPLIT_BELOW_RATE else [text]
        shrieked = 0
        try:
            self.load_tts()
            cut = Tightener(np)
            stretch = Stretch(np, self.speed) if abs(self.speed - 1) >= .02 else None
            resample = None
            # inference_mode: unlike generate_custom_voice, the streaming generator does not set it itself, and without
            # it each piece took 1.6 s for 0.6 s of speech (11/20)
            with self.tts_lock, self.torch.inference_mode():
                for part in parts:
                    if job_id in self.cancelled:
                        break
                    state.update(held=[], held_s=0.0, made=0.0, first_at=None, first_len=0.0, going=False,
                                 expected=self.expected_s(part, lang) / self.speed, making=time.perf_counter())
                    self.tts_used = time.monotonic()
                    redo = False
                    for audio, sr, _ in self.tts.generate_custom_voice_streaming(
                            text=part, speaker=self.voice(lang), language=TTS_LANGUAGES.get(lang, "Chinese"),
                            instruct=self.style or None, temperature=TTS_TEMPERATURE, top_k=TTS_TOP_K,
                            top_p=TTS_TOP_P, chunk_size=STREAM_CHUNK):
                        if resample is None:
                            resample = soxr.ResampleStream(sr, RATE, 1, dtype="float32")
                        if job_id in self.cancelled:
                            break   # interrupted: the voice is wanted for what comes next
                        piece = resample.resample_chunk(np.asarray(audio, np.float32).reshape(-1)) * STREAM_GAIN
                        if self.shrieks(piece, lang):
                            shrieked += 1   # a shriek is not said (11/29)
                            redo = True
                            break
                        out(cut.push(piece))
                    if redo and job_id not in self.cancelled:
                        # nor a piece left quiet, which could drop a word, a "not" among them: what of the clause was
                        # not sent yet is not sent, and the clause is said again whole, each take checked (review P3EG)
                        state["held"], state["held_s"] = [], 0.0
                        cut, resample = Tightener(np), None
                        whole = self.best_take(part, lang, job_id, make=self._synthesise)
                        if whole and (not self.take_voiced or self.shrieks(
                                np.frombuffer(whole, "<i2").astype(np.float32) / 32768, lang)):
                            # no take fit to say: Kokoro, under the lock this stream holds, or nothing (P3EL, P3EM)
                            whole = self.fallback_speech(part, lang, locked=True)
                        if whole:
                            state["going"] = True
                            out(whole)
                    send_held()   # the clause is whole: nothing of it can be cut off any more
                rest = resample.resample_chunk(np.zeros(0, np.float32), last=True) if resample else np.zeros(0)
                state["going"] = True
                out(cut.finish(np.asarray(rest, np.float32) * STREAM_GAIN), last=True)
                send_held()
                self.tts_used = time.monotonic()
        except Exception as exc:
            self.send("error", f"speech: {exc!r}")
        send_held()
        self.cancelled.discard(job_id)
        self.send("speech_end", job_id, {"first_ms": round(1000 * first) if first is not None else None,
                                         "ms": round(1000 * (time.perf_counter() - started)),
                                         "rate": round(self.stream_rate, 2), "clauses": len(parts), "shrieked": shrieked})

    def at_speed(self, pcm):
        return stretch_pcm(self.np, pcm, self.speed) if pcm else pcm

    def tighten(self, pcm):
        """Speech without long pauses: silence (20 ms frames under -40 dBFS) at the ends cut to EDGE_KEEP_S, and
        inside to PAUSE_KEEP_S where it was longer than PAUSE_MAX_S. Speech is always made at a peak of 0.9, so the
        threshold is the same for every sentence. Doing it again changes nothing."""
        np = self.np
        a = np.frombuffer(pcm, "<i2")
        frame = RATE // 50
        n = len(a) // frame
        if n < 3:
            return pcm
        energy = np.sqrt(np.mean(np.square(a[: n * frame].reshape(n, frame).astype(np.float32) / 32768), axis=1))
        loud = np.where(energy >= .01)[0]
        if not len(loud):
            return pcm
        edge = int(EDGE_KEEP_S * RATE)
        keep_gap, max_gap = int(PAUSE_KEEP_S * 50), int(PAUSE_MAX_S * 50)
        pieces = []
        start = loud[0]
        for prev, nxt in zip(loud[:-1], loud[1:]):
            if nxt - prev - 1 > max_gap:
                pieces.append((start, prev + 1 + keep_gap // 2))
                start = nxt - (keep_gap - keep_gap // 2)
        pieces.append((start, loud[-1] + 1))
        out = [a[max(0, loud[0] * frame - edge):loud[0] * frame]]
        for s, e in pieces:
            out.append(a[s * frame:e * frame])
        out.append(a[(loud[-1] + 1) * frame:(loud[-1] + 1) * frame + edge])
        return np.concatenate(out).astype("<i2").tobytes()

    def move_tts(self, base, device):
        """The qwen-tts model and its speech tokenizer (which keeps its own device) onto device."""
        torch = self.torch
        base.model.to(device)
        base.device = torch.device(device)
        tokenizer = getattr(base.model, "speech_tokenizer", None)
        if tokenizer is not None and hasattr(tokenizer, "model"):
            tokenizer.model.to(device)
            tokenizer.device = torch.device(device)

    def keep_warm(self):
        """The parked speech model read through, so that it stays in RAM (see touch_pages)."""
        with self.tts_lock:
            if self.tts_parked is None:
                return
            started = time.perf_counter()
            touch_pages(tts_modules(self.tts_parked))
            took = time.perf_counter() - started
        self.warm_at = time.monotonic()
        if took > 1:   # some of it had been taken out of RAM after all
            print(f"speech model read back into memory in {took:.1f} s", file=sys.stderr, flush=True)

    def tts_graphs(self, base):
        """faster-qwen3-tts around a model already on the GPU, as its from_pretrained builds it; the graphs are captured
        by the first sentence."""
        from faster_qwen3_tts import FasterQwen3TTS
        from faster_qwen3_tts.predictor_graph import PredictorGraph
        from faster_qwen3_tts.talker_graph import TalkerGraph
        dtype = self.torch.bfloat16
        talker = base.model.talker
        config = base.model.config.talker_config
        predictor = PredictorGraph(talker.code_predictor, talker.code_predictor.model.config, config.hidden_size,
                                   device="cuda", dtype=dtype, do_sample=True, top_k=TTS_TOP_K,
                                   temperature=PREDICTOR_TEMPERATURE)
        decode = TalkerGraph(talker.model, config, device="cuda", dtype=dtype, max_seq_len=2048)
        return FasterQwen3TTS(base_model=base, predictor_graph=predictor, talker_graph=decode, device="cuda",
                              dtype=dtype, max_seq_len=2048)

    def free_tts(self):
        """Off the GPU; the model itself waits in the PC's memory (about 3.9 GB for 1.7B) for the next sentence."""
        with self.tts_lock:
            if self.tts is not None:
                base, self.tts = self.tts.model, None
                try:
                    self.move_tts(base, "cpu")
                    self.tts_parked = base
                    self.warm_at = time.monotonic()
                except Exception as exc:   # then it is loaded from the disk next time
                    self.tts_parked = None
                    print(f"speech model not kept in memory: {exc!r}", file=sys.stderr, flush=True)
                import gc
                gc.collect()
                self.torch.cuda.empty_cache()

    def speaking(self):
        while True:
            try:
                job = self.speech_jobs.get(timeout=5)
            except queue.Empty:
                if self.untidy and self.gpu_voice:
                    try:
                        self.tidy()
                    except Exception as exc:   # noqa: BLE001 - that phrase is left as it is; the rest are still checked
                        self.retake = None
                        if self.untidy:
                            self.untidy.popleft()
                        print(f"kept phrase not checked: {exc!r}", file=sys.stderr, flush=True)
                elif self.tts is not None and not self.keep_voice and time.monotonic() - self.tts_used > TTS_IDLE_S:
                    self.free_tts()
                elif self.tts_parked is not None and time.monotonic() - self.warm_at > KEEP_WARM_S:
                    self.keep_warm()
                continue
            try:
                if job[0] == "warm":
                    if self.gpu_voice:
                        self.load_tts()
                    continue
                if job[0] == "stream":
                    if job[1] in self.cancelled:
                        self.cancelled.discard(job[1])
                        self.send("speech_end", job[1], {"cancelled": True})
                    else:
                        self.stream_speech(*job[1:4])
                    continue
                if job[0] == "prepare":
                    started, made = time.perf_counter(), 0
                    for text, lang in job[1]:
                        # on the processor each is made when it is first said: made all at once, a reply waited
                        # behind minutes of them
                        if self.gpu_voice and not self.phrase_path(text, lang).exists():
                            self.make_speech(text, lang)
                            made += 1
                    if self.gpu_voice and self.tts is None and self.tts_parked is None:
                        # Loaded once now and kept in the PC's memory, so that the first reply in its own words after
                        # a start waits about 2 s for the voice rather than 9 s from the disk (11/20)
                        self.load_tts()
                    if not self.keep_voice:   # performance keeps it on the graphics card (review of P3AR)
                        self.free_tts()
                    if self.gpu_voice:
                        try:
                            self.learn_voices(job[1], job[2] if len(job) > 2 else [])
                        except Exception as exc:   # noqa: BLE001 - not checked this time; they are as they were
                            print(f"kept phrases not checked: {exc!r}", file=sys.stderr, flush=True)
                    self.send("prepared", {"made": made, "seconds": round(time.perf_counter() - started, 1),
                                           "gpu_gb": self.gpu_gb(), "to_check": len(self.untidy)})
                    continue
                job_id, text, lang = job[:3]
                keep = job[3] if len(job) > 3 else True
                started = time.perf_counter()
                pcm = self.at_speed(self.make_speech(text, lang, keep))
                self.send("speech", job_id, pcm, {"ms": round(1000 * (time.perf_counter() - started))})
            except Exception as exc:
                self.send("error", f"speech: {exc!r}")
                if job[0] != "prepare":
                    self.send("speech", job[0], None, {"error": repr(exc)})


class Stamped:
    """A stream whose every line begins with the time it was written: the worker's log had none (review of 11/23,
    B-048)."""

    def __init__(self, stream):
        self.stream, self.fresh = stream, True

    def write(self, text):
        out = []
        for part in text.splitlines(keepends=True):
            if self.fresh:
                out.append(time.strftime("%Y-%m-%d %H:%M:%S "))
            out.append(part)
            self.fresh = part.endswith("\n")
        self.stream.write("".join(out))
        self.stream.flush()
        return len(text)

    def flush(self):
        self.stream.flush()

    def __getattr__(self, name):
        return getattr(self.stream, name)


def main():
    from multiprocessing.connection import Client
    sys.stdout, sys.stderr = Stamped(sys.stdout), Stamped(sys.stderr)
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--models", required=True)
    ap.add_argument("--mode", choices=("full", "light"), default="full")
    ap.add_argument("--tts", choices=tuple(TTS_MODELS), default="0.6B")
    ap.add_argument("--style", default="", help="how to speak, for the 1.7B voice")
    ap.add_argument("--speaker", choices=SPEAKERS, default="serena", help="whose voice, for everything but Japanese and Korean")
    args = ap.parse_args()
    conn = Client(("127.0.0.1", args.port), authkey=bytes.fromhex(os.environ["S2I_VOICE_KEY"]))
    worker = Worker(conn, args.models, args.mode, args.tts, args.style, args.speaker)
    try:
        worker.load()
        threading.Thread(target=worker.speaking, name="speaking", daemon=True).start()
        threading.Thread(target=worker.writing, name="writing", daemon=True).start()
        worker.listen()
    except (EOFError, ConnectionError):
        pass
    except Exception:
        try:
            worker.send("error", traceback.format_exc())
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
