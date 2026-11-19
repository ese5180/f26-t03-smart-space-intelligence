"""The models, all from k2-fsa/sherpa-onnx (Apache-2.0) and run on this computer's CPU: Silero voice activity,
SenseVoice recognition (Mandarin, Cantonese, English, Japanese, Korean, with the language it heard), and Kokoro speech
(Mandarin and English). They live in a folder outside the repo; install.ps1 -Voice fetches them. Without sherpa-onnx or
the models the Hub runs as before and Settings says what is missing."""
from pathlib import Path

RATE = 16000
VAD_FILE = "silero_vad.onnx"
ASR_DIR = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"
TTS_DIR = "kokoro-int8-multi-lang-v1_1"
MIN_SILENCE_S = .45      # a pause this long ends a sentence
MIN_SPEECH_S = .25
MAX_SPEECH_S = 8.0
VAD_WINDOW = 512         # Silero's step at 16 kHz
VOICES = {"zh": 47, "en": 2}  # Kokoro v1.1 speakers: zf_001 for Mandarin, af_bella for English (checked when installed)


def missing(models):
    """What is missing for the assistant to run, or [] when nothing is."""
    gaps = []
    try:
        import numpy  # noqa: F401
        import sherpa_onnx  # noqa: F401
    except ImportError:
        gaps.append("the sherpa-onnx package (pip install sherpa-onnx numpy)")
    models = Path(models)
    for need in (VAD_FILE, ASR_DIR, TTS_DIR):
        if not (models / need).exists():
            gaps.append(f"the model {need} in {models}")
    return gaps


class Listener:
    """Voice activity and recognition. feed() samples as they come; it returns the sentences that ended."""

    def __init__(self, models, threads=2):
        import numpy as np
        import sherpa_onnx
        self.np = np
        models = Path(models)
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = str(models / VAD_FILE)
        config.silero_vad.min_silence_duration = MIN_SILENCE_S
        config.silero_vad.min_speech_duration = MIN_SPEECH_S
        config.silero_vad.max_speech_duration = MAX_SPEECH_S
        config.sample_rate = RATE
        self.vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=30)
        asr = models / ASR_DIR
        self.recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(asr / "model.int8.onnx"), tokens=str(asr / "tokens.txt"), num_threads=threads, use_itn=True,
            language="auto")
        self.pending = np.zeros(0, np.float32)

    def reset(self):
        """Drop anything half heard: the speaker was talking over it."""
        self.vad.reset()
        self.pending = self.np.zeros(0, self.np.float32)

    def feed(self, pcm):
        np = self.np
        self.pending = np.concatenate([self.pending, np.frombuffer(pcm, "<i2").astype(np.float32) / 32768])
        sentences = []
        while len(self.pending) >= VAD_WINDOW:
            self.vad.accept_waveform(self.pending[:VAD_WINDOW])
            self.pending = self.pending[VAD_WINDOW:]
            while not self.vad.empty():
                samples = self.vad.front.samples
                self.vad.pop()
                sentences.append(self.recognise(samples))
        return [s for s in sentences if s["text"]]

    def recognise(self, samples):
        stream = self.recognizer.create_stream()
        stream.accept_waveform(RATE, samples)
        self.recognizer.decode_stream(stream)
        r = stream.result
        lang = (getattr(r, "lang", "") or "").strip("<|>")
        return {"text": r.text.strip(), "lang": lang, "emotion": (getattr(r, "emotion", "") or "").strip("<|>"),
                "event": (getattr(r, "event", "") or "").strip("<|>"), "seconds": round(len(samples) / RATE, 2)}


class Speaker:
    """Text to 16 kHz mono int16 speech, Kokoro at 24 kHz brought down to the node's rate."""

    def __init__(self, models, threads=2):
        import numpy as np
        import sherpa_onnx
        self.np = np
        tts = Path(models) / TTS_DIR
        lexicons = ",".join(str(tts / name) for name in ("lexicon-us-en.txt", "lexicon-zh.txt") if (tts / name).exists())
        kokoro = sherpa_onnx.OfflineTtsKokoroModelConfig(
            model=str(next(tts.glob("model*.onnx"))), voices=str(tts / "voices.bin"), tokens=str(tts / "tokens.txt"),
            data_dir=str(tts / "espeak-ng-data"), dict_dir=str(tts / "dict"), lexicon=lexicons)
        config = sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(kokoro=kokoro, num_threads=threads))
        self.tts = sherpa_onnx.OfflineTts(config)

    def say(self, text, lang="zh", speed=1.0):
        np = self.np
        audio = self.tts.generate(text, sid=VOICES.get(lang, VOICES["zh"]), speed=speed)
        samples = np.asarray(audio.samples, np.float32)
        if audio.sample_rate != RATE:
            t_out = np.arange(int(len(samples) * RATE / audio.sample_rate)) / RATE
            samples = np.interp(t_out, np.arange(len(samples)) / audio.sample_rate, samples).astype(np.float32)
        peak = float(np.abs(samples).max()) if len(samples) else 0.0
        if peak > 0:
            samples *= .9 / peak
        return (samples * 32767).astype("<i2").tobytes()


def chime():
    """The node's own chime, made here so that it can lead into a question without a gap: C5 E5 G5 C6."""
    import numpy as np
    parts = []
    for freq, ms in ((523, 140), (659, 140), (784, 140), (1047, 260)):
        t = np.arange(int(RATE * ms / 1000)) / RATE
        tone = np.sin(2 * np.pi * freq * t) * .5
        fade = min(len(t) // 2, int(RATE * .005))
        tone[:fade] *= np.linspace(0, 1, fade)
        tone[-fade:] *= np.linspace(1, 0, fade)
        parts.append(tone)
    parts.append(np.zeros(int(RATE * .15)))
    return (np.concatenate(parts) * 32767).astype("<i2").tobytes()
