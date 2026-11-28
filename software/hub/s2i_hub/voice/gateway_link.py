"""The speaker node through its gateway (11/21: "线路也要改成喇叭的声音走网关，电脑不再直接连喇叭").

The node is the gateway's third Bluetooth node; the gateway passes each of its frames on as it is (LAN AUDIO up,
AUDIO_COMMAND down; firmware/common/s2i_ble.h). Speech goes down in IMA ADPCM, a quarter of the bytes, so the radar's
link keeps its room. Everything above the frames is NodeLink's: the speech is paced the same way, and the microphone
reaches the assistant in the same 100 ms blocks, from a thread of its own."""
import queue
import math
import struct
import threading
import time

from .. import protocol
from . import adpcm
from .link import END, MIC_GAP, MIC_PLAYING, NodeLink, PCM, RATE, STOP, VOLUME, decode_status

UP_MIC, UP_STATUS = 1, 2
MIC = 5                          # down: how the microphone is sent up
MIC_OFF, MIC_ALWAYS, MIC_SPEECH = 0, 1, 2   # not at all, all of it, only while someone speaks (11/21)
MIC_RESUMED = 4                  # the first frame after a quiet spell the node did not send: nothing was lost
GAP_JOIN_S = .1                  # lost microphone frames up to this long are silence inside the sentence
GAP_FILL_S = .6                  # a longer loss is this much silence: more than the worker's 0.45 s pause, a sentence's end
MIC_HEADER = struct.Struct("<BHBhB")
MIC_SAMPLES = 320                # 20 ms
MIC_LEN = MIC_HEADER.size + MIC_SAMPLES // 2
BLOCK_FRAMES = 5                 # 100 ms, as the node sent over USB
# The node numbers every frame, sent or not (ble_audio.c), so the number comes round again only after this long: a frame
# that says it follows a quiet spell yet is behind the last one, sooner than that, is one from before (B-074)
WRAP_S = 0x8000 * MIC_SAMPLES / RATE
# ...and one come late is at most this far behind (what the gateway and Bluetooth hold); further behind, the node has
# begun its numbering again, as it does when it restarts (review 15, B-074)
LATE_FRAMES = 64
PCM_SAMPLES = 320                # each speech frame down
# the node's status comes every second; missed this long, the node is taken for gone. At 3 s a link crowded with
# microphone frames had it gone, and speech and the siren held back (review C4-11, B-072: the node now sends its
# status ahead of them)
STATUS_FRESH_S = 5
QUEUE_BLOCKS = 50                # 5 s of microphone for a busy assistant, then the oldest goes
LEAD_S = .3                      # speech kept this far ahead, for a moment of slow Wi-Fi; the node holds a second


class GatewayLink(NodeLink):
    """hub has .sources and .gateway_nodes; room() is the gateway the assistant serves, and its node is the one used."""

    def __init__(self, hub, room, on_mic=None, on_status=None, on_far=None, on_stream=None):
        """on_stream(): called the moment a new microphone stream begins, on the Hub's thread; returns the stream's
        number, which every block of it carries to on_mic."""
        super().__init__("gateway", on_mic=on_mic, on_status=on_status, on_far=on_far, finder=lambda wanted: None)
        self.on_stream = on_stream
        self.stream_no = None     # the number of the stream being heard, as on_stream gave it
        self.hub = hub
        self.room = room
        self.loop = None
        self.port = None
        self.mic = queue.Queue(QUEUE_BLOCKS)
        self.parts, self.flags, self.mic_seq, self.blocks = [], 0, None, 0
        self.mic_at = None        # when the last frame taken came (time.monotonic)
        self.stream_key = None    # whose microphone it is: room, that link's connection, the speaker node (B-103)
        self.streams = 0          # streams begun, the first included
        self.uptime_s = None      # the node's, from its status: when it goes back, it has restarted (B-074)
        self.coder = (0, 0)       # the speech coder's predictor and index, carried across a stream's frames
        self.lead_s = LEAD_S
        self.sent_frames = 0
        self.heard_frames = 0     # microphone frames that came up, and the gaps between them
        self.heard_gaps = 0
        self.mic_mode = MIC_SPEECH   # the node sends only while someone speaks, unless the assistant is listening

    @property
    def connected(self):
        return self.status is not None and time.monotonic() - self.status_at < STATUS_FRESH_S

    def start(self):
        import asyncio
        self.loop = asyncio.get_running_loop()
        self.running = True
        self.thread = threading.Thread(target=self._run, name="voice-link", daemon=True)
        self.thread.start()
        self.send(MIC, bytes([self.mic_mode]))

    def stop(self):
        self.send(MIC, bytes([MIC_OFF]))   # the node stops sending its microphone up
        super().stop()

    def listen(self, always):
        """All the microphone while the assistant is awake, asking, calling for help or speaking (an answer can be
        quiet, and "别说了" comes while it talks); otherwise only while someone speaks, which the node tells by itself."""
        mode = MIC_ALWAYS if always else MIC_SPEECH
        if mode != self.mic_mode:
            self.mic_mode = mode
            self.send(MIC, bytes([mode]))

    def _new_stream(self, key):
        """Another microphone, or the same one begun again: nothing of the last goes with it. Kept, a room's frames
        waiting went out joined to the next room's, and its numbering made the next one's first frames old (review
        15, B-103, B-074). Said at once (on_stream), not with its first block: until then what was heard of
        the last room was taken for the next one's, and that first block could be pushed out of a full queue
        (review 16). Every block carries its stream's number."""
        self.stream_key = key
        self.streams += 1
        self.parts, self.flags, self.mic_seq, self.mic_at = [], 0, None, None
        self.stream_no = self.on_stream() if self.on_stream else self.streams
        while True:
            try:
                self.mic.get_nowait()
            except queue.Empty:
                break

    def _deliver(self):
        if not self.parts:
            return
        block = (self.blocks & 0xFFFF, self.flags, b"".join(self.parts), self.stream_no)
        self.blocks += 1
        self.parts, self.flags = [], 0
        if self.mic.full():
            self.mic.get_nowait()
        self.mic.put_nowait(block)

    def _run(self):
        """The microphone to the assistant, a 100 ms block at a time, off the Hub's own thread."""
        while self.running:
            try:
                block = self.mic.get(timeout=.2)
            except queue.Empty:
                continue
            self.on_mic(*block)

    # Up, on the Hub's thread

    def feed(self, data, stream=None):
        """A frame from the node, as its gateway passed it on. stream: whose it is, from the Hub (its room, that
        gateway's connection, the speaker node's address); another is a new stream."""
        if not data:
            return
        if stream != self.stream_key:
            self.uptime_s = None   # another node's, or connection's: its uptime is not this one's (review 17)
            self._new_stream(stream)
        if data[0] == UP_MIC and len(data) == MIC_LEN:
            _, seq, flags, predictor, index = MIC_HEADER.unpack_from(data)
            if index > adpcm.INDEX_MAX:
                return
            step = (seq - self.mic_seq) & 0xFFFF if self.mic_seq is not None else 1
            behind = step == 0 or step >= 0x8000
            late = behind and (-step) & 0xFFFF <= LATE_FRAMES
            if behind and not late:
                # far behind: the node has begun again from 0, its numbering a new stream's (review 15)
                self._new_stream(self.stream_key)
                step, behind = 1, False
            if behind and not flags & MIC_RESUMED:
                return   # the same frame again, or one from before: no gap, and nothing new (review 13)
            if behind and time.monotonic() - self.mic_at < WRAP_S:
                # one that follows a quiet spell, come again or late: taken, it let go of what was waiting and put the
                # number back, so the next frame made a second sentence's end and a gap (review 14, B-074).
                # A real one after a spell of more than WRAP_S may be any number, and is taken
                return
            if flags & MIC_RESUMED:
                self._deliver()   # what came before the quiet spell goes on its own, not joined to what comes after
            pcm, _, _ = adpcm.decode(data[MIC_HEADER.size:], predictor, index)
            if not flags & MIC_RESUMED and step != 1:
                flags |= MIC_GAP
                self.heard_gaps += 1
                # Silence where the lost frames were: joined end to end, the words either side were written down as
                # one, which could say the opposite (review of 11/23, B-074). Up to GAP_JOIN_S it is just that, inside
                # the sentence; longer, GAP_FILL_S of it, more than the worker's pause, so the sentence ends there.
                lost = step - 1
                frame_s = max(1, len(pcm) // 2) / RATE
                if lost * frame_s > GAP_JOIN_S:
                    lost = math.ceil(GAP_FILL_S / frame_s)
                self.parts.extend([bytes(len(pcm))] * lost)
            self.heard_frames += 1
            self.mic_seq, self.mic_at = seq, time.monotonic()
            self.mic_mark(flags)
            self.parts.append(pcm)
            self.flags |= flags & (MIC_GAP | MIC_PLAYING)   # what the assistant knows of
            if len(self.parts) >= BLOCK_FRAMES:
                self._deliver()
        elif data[0] == UP_STATUS:
            try:
                status = decode_status(data[1:])
            except ValueError:
                return
            came = not self.connected
            uptime = status.get("uptime_s")
            if uptime is not None and self.uptime_s is not None and uptime < self.uptime_s:
                # restarted: its numbering begins again. Not its status coming late, with its sound coming all the
                # while: that let go of what was being heard (review 16, B-074)
                self._new_stream(self.stream_key)
            self.uptime_s = uptime
            self.status, self.status_at = status, time.monotonic()
            self.port, self.error = "through the gateway", None
            if came:
                # Newly heard from: it may have restarted, or missed what was sent while the gateway's link was down
                # (a session starting drops what waited for it)
                self.send(MIC, bytes([self.mic_mode]))
                if self.wanted_volume is not None:
                    self.send(VOLUME, bytes([self.wanted_volume]))
            self.on_status(status)

    # Down, from any thread

    def _frames(self, kind, payload):
        seq = self.seq
        if kind != PCM:
            self.seq = (seq + 1) & 0xFFFF
            if kind in (END, STOP):
                self.coder = (0, 0)
            return [struct.pack("<BH", kind, seq) + bytes(payload)]
        frames, (predictor, index) = [], self.coder
        for at in range(0, len(payload) - len(payload) % 2, 2 * PCM_SAMPLES):
            data, after_p, after_i = adpcm.encode(payload[at:at + 2 * PCM_SAMPLES], predictor, index)
            frames.append(struct.pack("<BHhB", PCM, self.seq, predictor, index) + data)
            self.seq = (self.seq + 1) & 0xFFFF
            predictor, index = after_p, after_i
        self.coder = (predictor, index)
        return frames

    def send(self, kind, payload=b""):
        """Queued for the gateway on the Hub's thread. False when the node cannot hear it: no gateway, or no node."""
        source = self.hub.sources.get(self.room())
        if source is None or self.loop is None:
            return False
        with self.write_lock:
            frames = self._frames(kind, payload)
        if kind != MIC and not self.connected:
            return False
        try:
            self.loop.call_soon_threadsafe(self._put, source, frames)
        except RuntimeError:   # the loop has closed: the Hub is closing
            return False
        return True

    def _put(self, source, frames):
        for frame in frames:
            if source.send(protocol.AUDIO_COMMAND, frame):
                self.sent_frames += 1

    def snapshot(self):
        nodes = self.hub.gateway_nodes.get(self.room()) or {}
        error = None
        if not self.connected:
            found = nodes.get("speaker")
            error = ("The speaker node is not connected to the gateway" if found is None else
                     "The speaker node is connected but not certified. Certify it in Devices, Boards, if it is yours"
                     if not self.hub.node_ok(self.room(), "speaker") else "The speaker node is not answering")
        status = self.status or {}
        heard, sent = status.get("mic_heard"), status.get("mic_sent")
        return {"port": self.port if self.connected else None, "connected": self.connected, "error": error,
                "status": self.status, "uncertified": False, "ends_unconfirmed": self.ends_unconfirmed,
                "frames": {"up": self.heard_frames, "up_gaps": self.heard_gaps, "down": self.sent_frames,
                           "mic_mode": ("off", "always", "speech")[self.mic_mode],
                           "mic_sent_share": round(sent / heard, 3) if heard else None}}
