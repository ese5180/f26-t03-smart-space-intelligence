/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * The speaker, see speaker.h. The I2S setup and the note player follow
 * weiye's xiao_audio_node speaker test (from Zephyr samples/drivers/i2s/output):
 * 16 kHz frames of two 16-bit slots carrying the same sample, since the
 * MAX98357A takes whichever slot its SD_MODE pin picks; 20 ms blocks, four of
 * them in the slab, at least one queued before START; after DRAIN every block
 * comes back to the slab once the transfer stops, so a full slab means idle.
 *
 * I2S runs only while something plays. Without clocks the amplifier shuts
 * itself down, so the speaker is silent rather than hissing in between.
 */

#include "speaker.h"

#include <errno.h>
#include <math.h>
#include <string.h>

#include <zephyr/device.h>
#include <zephyr/drivers/i2s.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/atomic.h>
#include <zephyr/sys/ring_buffer.h>
#include <zephyr/sys/util.h>

LOG_MODULE_REGISTER(speaker, LOG_LEVEL_INF);

/*
 * The I2S clock is 32 MHz divided by whole numbers, so the nearest it gets to
 * 16 kHz is 32 MHz / 63 / 32 = 16000 * 125 / 126 Hz (15873 Hz). Played as it
 * came, speech was 0.8 % slow and its echo slid against the microphone (which
 * runs at 16 kHz exactly) by 13 ms every second, faster than echo cancellation
 * can follow (19 Nov). So the stream is resampled: each 125 frames out take
 * 126 samples in, interpolated between the four nearest (Catmull-Rom), and the
 * Hub's 16 kHz is played at 16 kHz. Notes are made at the real rate directly.
 */
#define OUT_NUM       125U
#define OUT_DEN       126U
#define OUT_RATE_HZ   (SPEAKER_RATE_HZ * OUT_NUM / OUT_DEN)

#define CHANNELS      2U
#define BLOCK_MS      20U
#define BLOCK_FRAMES  (SPEAKER_RATE_HZ * BLOCK_MS / 1000U)
#define BLOCK_IN_MAX  ((OUT_NUM - 1U + OUT_DEN * BLOCK_FRAMES) / OUT_NUM)
#define BLOCK_SIZE    (BLOCK_FRAMES * CHANNELS * sizeof(int16_t))
#define BLOCK_COUNT   4U
#define PRIME_BLOCKS  2U
#define IO_TIMEOUT_MS 500U

#define STREAM_BYTES   (32U * 1024U)  /* about one second of speech */
/* A stream starts with this much waiting. 120 ms rode out USB hiccups; through Wi-Fi, the gateway and Bluetooth (the
 * gateway's one 2.4 GHz radio shared with Wi-Fi, the radar and the light, the microphone going up all the while) speech
 * arrives at about the rate it is played, so what is waiting at the start is the margin for the whole sentence: at 120 ms
 * a 6 s sentence ran dry 14 times in its first 3 s (11/28, B-174). The Hub keeps 300 ms ahead (gateway_link.py LEAD_S),
 * so this much is there as soon as the Bluetooth link has carried it. */
#define START_MS       300U
#define STREAM_IDLE_MS 400U           /* a stream with nothing new for this long has ended */
#define ECHO_TAIL_MS   300U           /* the room still rings this long after the last sound */
#define FADE_SAMPLES   (OUT_RATE_HZ * 5U / 1000U)

#define SINE_BITS 8U
#define SINE_SIZE BIT(SINE_BITS)
#define TWO_PI    6.28318530717958647692f

struct note {
	uint16_t freq_hz; /* 0 is silence */
	uint16_t ms;
};

struct sound_def {
	const char *name;
	const struct note *notes;
	size_t count;
	uint16_t gap_ms; /* silence between repeats; the Hub listens in it */
};

static const struct note chime[] = {{523, 160}, {659, 160}, {784, 160}, {1047, 320}};
static const struct note alarm[] = {{960, 400}, {770, 400}, {960, 400}, {770, 400},
				    {960, 400}, {770, 400}, {960, 400}, {770, 400}};
static const struct note test[] = {{1000, 1000}};
static const struct note heard[] = {{1319, 90}, {0, 40}, {1568, 140}};

static const struct sound_def sounds[SOUND_COUNT] = {
	[SOUND_CHIME] = {"chime", chime, ARRAY_SIZE(chime), 500},
	[SOUND_ALARM] = {"alarm", alarm, ARRAY_SIZE(alarm), 1800},
	[SOUND_TEST] = {"test", test, ARRAY_SIZE(test), 500},
	[SOUND_HEARD] = {"heard", heard, ARRAY_SIZE(heard), 300},
};

/* Renders a sound one sample at a time, repeats and the gaps between them included. */
struct player {
	const struct sound_def *def;
	uint8_t repeats_left;
	bool in_gap;
	size_t note;
	uint32_t pos, length, phase, step;
	bool done;
};

static const struct device *const i2s_dev = DEVICE_DT_GET(DT_ALIAS(i2s_tx));
K_MEM_SLAB_DEFINE_STATIC(spk_slab, BLOCK_SIZE, BLOCK_COUNT, 4);
RING_BUF_DECLARE(stream_ring, STREAM_BYTES);
K_SEM_DEFINE(wake, 0, 1);
K_THREAD_STACK_DEFINE(spk_stack, 2048);   /* 1536 with 646 bytes of it one array left little room (review C4-16) */
static struct k_thread spk_thread;
static atomic_t beat_ms;    /* when the speaker's loop last came round */
static atomic_t started;    /* whether its thread runs */

static struct k_spinlock lock;
/* Requests, under lock. */
static int pending_sound = -1;
static uint8_t pending_repeat;
static bool stop_asked, stream_ended;
static int64_t stream_fed_ms;

static int16_t sine[SINE_SIZE];
static atomic_t state_now, sound_now, volume = ATOMIC_INIT(70), ready;
static atomic_t underruns, overruns, played;
static atomic_t loud_until_ms;  /* speaker_sounding() is true until then */
/* The stream resampler: the last four samples in, and where the next frame out falls after the second of them, in
 * 1/OUT_NUM of a sample. Used by the speaker thread only. */
static int32_t rs_hist[4];
static uint32_t rs_frac;
static speaker_change_cb change_cb;

static void load_note(struct player *p)
{
	const struct note *n = &p->def->notes[p->note];

	p->pos = 0;
	p->phase = 0;
	p->length = OUT_RATE_HZ * n->ms / 1000U;
	p->step = (uint32_t)(((uint64_t)n->freq_hz << 32) / OUT_RATE_HZ);
}

static void player_start(struct player *p, const struct sound_def *def, uint8_t repeat)
{
	*p = (struct player){.def = def, .repeats_left = repeat};
	load_note(p);
}

/* The next sample at full scale, and whether it is part of the sound (not a gap). */
static int32_t player_next(struct player *p, bool *loud)
{
	*loud = false;
	if (p->done) {
		return 0;
	}
	if (p->in_gap) {
		if (++p->pos >= p->length) {
			p->in_gap = false;
			p->note = 0;
			load_note(p);
		}
		return 0;
	}
	int32_t sample = 0;

	if (p->step) {
		uint32_t edge = MIN(p->pos, p->length - 1U - p->pos);
		int32_t gain = 32767;

		if (edge < FADE_SAMPLES) {
			gain = gain * (int32_t)edge / (int32_t)FADE_SAMPLES;
		}
		sample = (int32_t)sine[p->phase >> (32U - SINE_BITS)] * gain / 32768;
		p->phase += p->step;
		*loud = true;
	}
	if (++p->pos >= p->length) {
		if (++p->note < p->def->count) {
			load_note(p);
		} else if (p->repeats_left) {
			if (p->repeats_left != SPEAKER_FOREVER) {
				p->repeats_left--;
			}
			p->in_gap = true;
			p->pos = 0;
			p->length = OUT_RATE_HZ * p->def->gap_ms / 1000U;
		} else {
			p->done = true;
		}
	}
	return sample;
}

static int32_t gain_q15(void)
{
	return (int32_t)atomic_get(&volume) * CONFIG_S2I_AUDIO_MAX_LEVEL * 32768 / 10000;
}

static void mark_loud(void)
{
	/* Blocks queued ahead of the one playing add their time before the sound actually ends. */
	atomic_set(&loud_until_ms, (atomic_val_t)(k_uptime_get() + BLOCK_COUNT * BLOCK_MS + ECHO_TAIL_MS));
}

static size_t stream_buffered_bytes(void)
{
	k_spinlock_key_t key = k_spin_lock(&lock);
	size_t n = ring_buf_size_get(&stream_ring);

	k_spin_unlock(&lock, key);
	return n;
}

static void resampler_reset(void)
{
	memset(rs_hist, 0, sizeof(rs_hist));
	rs_frac = 0;
}

/* Samples in needed for one block out, from where the resampler is now. */
static size_t resampler_need(void)
{
	return (rs_frac + OUT_DEN * BLOCK_FRAMES) / OUT_NUM;
}

/* One frame out, between rs_hist[1] and rs_hist[2]; takes the samples in it moves past from in. */
static int32_t resampler_next(const int16_t *in, size_t *used)
{
	int32_t p0 = rs_hist[0], p1 = rs_hist[1], p2 = rs_hist[2], p3 = rs_hist[3];
	int64_t t = ((int64_t)rs_frac << 15) / OUT_NUM;   /* Q15 */
	int64_t a = -p0 + 3 * p1 - 3 * p2 + p3;
	int64_t b = 2 * p0 - 5 * p1 + 4 * p2 - p3;
	int64_t c = p2 - p0;
	int64_t y = p1 + ((((((a * t) >> 15) + b) * t >> 15) + c) * t >> 16);

	for (rs_frac += OUT_DEN; rs_frac >= OUT_NUM; rs_frac -= OUT_NUM) {
		rs_hist[0] = rs_hist[1];
		rs_hist[1] = rs_hist[2];
		rs_hist[2] = rs_hist[3];
		rs_hist[3] = in[(*used)++];
	}
	return (int32_t)CLAMP(y, INT16_MIN, INT16_MAX);
}

enum outcome { GOING, FINISHED, INTERRUPTED };

/* Fills one block. Returns FINISHED after the last block of the sound or stream. */
static enum outcome render(int16_t *block, struct player *p, bool streaming)
{
	int32_t g = gain_q15();
	bool any_loud = false;
	enum outcome out = GOING;
	k_spinlock_key_t key = k_spin_lock(&lock);
	bool interrupted = stop_asked || pending_sound >= 0;
	bool ended = stream_ended;
	int64_t fed = stream_fed_ms;

	k_spin_unlock(&lock, key);
	if (interrupted) {
		return INTERRUPTED;
	}
	if (streaming) {
		static int16_t mono[BLOCK_IN_MAX];   /* only this thread renders: off its stack (review C4-16, B-122) */
		size_t need = resampler_need();
		size_t used = 0;

		key = k_spin_lock(&lock);
		uint32_t got = ring_buf_get(&stream_ring, (uint8_t *)mono, need * sizeof(int16_t));

		k_spin_unlock(&lock, key);
		size_t n = got / sizeof(int16_t);

		if (n < need) {
			memset(&mono[n], 0, (need - n) * sizeof(int16_t));
			if (ended || k_uptime_get() - fed > STREAM_IDLE_MS) {
				out = FINISHED;
			} else {
				atomic_inc(&underruns);
			}
		}
		for (size_t i = 0; i < BLOCK_FRAMES; i++) {
			int32_t v = resampler_next(mono, &used);
			int16_t s = (int16_t)(v * g / 32768);

			block[2 * i] = block[2 * i + 1] = s;
			any_loud |= v > 64 || v < -64;
		}
	} else {
		for (size_t i = 0; i < BLOCK_FRAMES; i++) {
			bool loud;
			int16_t s = (int16_t)(player_next(p, &loud) * g / 32768);

			block[2 * i] = block[2 * i + 1] = s;
			any_loud |= loud;
		}
		if (p->done) {
			out = FINISHED;
		}
	}
	if (any_loud) {
		mark_loud();
	}
	return out;
}

static int wait_idle(uint32_t timeout_ms)
{
	int64_t deadline = k_uptime_get() + timeout_ms;

	while (k_mem_slab_num_free_get(&spk_slab) < BLOCK_COUNT) {
		if (k_uptime_get() > deadline) {
			return -ETIMEDOUT;
		}
		k_msleep(5);
	}
	return 0;
}

static void recover(void)
{
	(void)i2s_trigger(i2s_dev, I2S_DIR_TX, I2S_TRIGGER_DROP);
	if (wait_idle(IO_TIMEOUT_MS) < 0) {
		LOG_ERR("speaker blocks not back after DROP");
	}
	(void)i2s_trigger(i2s_dev, I2S_DIR_TX, I2S_TRIGGER_PREPARE);
}

static int queue_block(struct player *p, bool streaming, enum outcome *out)
{
	void *block;
	int err;

	/* The loop goes round once a sound or a stream has ended, not while it plays: each block out is a beat too. Without
	 * it the siren (5 x 1.8 s) left the beat 3 s old, the watchdog went unfed and restarted the node 13 s into it,
	 * and the gateway restarted after it (11/30: reset cause 16 at 18:40:31, 19 s after the alarm). */
	atomic_set(&beat_ms, (atomic_val_t)k_uptime_get_32());
	err = k_mem_slab_alloc(&spk_slab, &block, K_MSEC(IO_TIMEOUT_MS));
	if (err) {
		return err;
	}
	*out = render(block, p, streaming);
	err = i2s_write(i2s_dev, block, BLOCK_SIZE);
	if (err) {
		k_mem_slab_free(&spk_slab, block);
	}
	return err;
}

/* Plays a sound or the stream until it ends or something else is asked for. */
static void play(struct player *p, bool streaming)
{
	enum outcome out = GOING;
	int err = 0;
	uint32_t blocks = 0;

	for (; blocks < PRIME_BLOCKS && out == GOING && !err; blocks++) {
		err = queue_block(p, streaming, &out);
	}
	if (!err) {
		err = i2s_trigger(i2s_dev, I2S_DIR_TX, I2S_TRIGGER_START);
	}
	while (!err && out == GOING) {
		err = queue_block(p, streaming, &out);
		blocks++;
	}
	if (err) {
		LOG_ERR("I2S failed: %d", err);
		recover();
		return;
	}
	if (out == INTERRUPTED) {
		recover();   /* whatever is queued is dropped, so the next sound starts at once */
	} else {
		(void)i2s_trigger(i2s_dev, I2S_DIR_TX, I2S_TRIGGER_DRAIN);
		if (wait_idle(BLOCK_COUNT * BLOCK_MS + IO_TIMEOUT_MS) < 0) {
			LOG_ERR("I2S did not stop after DRAIN");
			recover();
		}
	}
	atomic_inc(&played);
	LOG_INF("%s %s after %u blocks", streaming ? "stream" : p->def->name,
		out == INTERRUPTED ? "interrupted" : "finished", blocks);
}

static void set_state(enum speaker_state s, int sound)
{
	atomic_set(&state_now, s);
	atomic_set(&sound_now, sound);
	if (change_cb) {
		change_cb();
	}
}

static void speaker_main(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);
	struct player p;

	for (;;) {
		atomic_set(&beat_ms, (atomic_val_t)k_uptime_get_32());
		(void)k_sem_take(&wake, K_MSEC(50));
		k_spinlock_key_t key = k_spin_lock(&lock);
		int sound = pending_sound;
		uint8_t repeat = pending_repeat;

		pending_sound = -1;
		stop_asked = false;
		size_t buffered = ring_buf_size_get(&stream_ring);
		bool ended = stream_ended;

		k_spin_unlock(&lock, key);
		if (sound >= 0) {
			player_start(&p, &sounds[sound], repeat);
			set_state(SPEAKER_SOUND, sound);
			play(&p, false);
			set_state(SPEAKER_IDLE, 0);
			continue;
		}
		if (buffered >= START_MS * SPEAKER_RATE_HZ / 1000U * sizeof(int16_t) || (buffered && ended)) {
			set_state(SPEAKER_STREAM, 0);
			resampler_reset();
			play(&p, true);
			key = k_spin_lock(&lock);
			if (stream_ended && !ring_buf_size_get(&stream_ring)) {
				stream_ended = false;
			}
			k_spin_unlock(&lock, key);
			set_state(SPEAKER_IDLE, 0);
		}
	}
}

void speaker_stream(const int16_t *samples, size_t count)
{
	size_t bytes = count * sizeof(int16_t);
	k_spinlock_key_t key = k_spin_lock(&lock);
	uint32_t put = ring_buf_put(&stream_ring, (const uint8_t *)samples, bytes);

	stream_ended = false;
	stream_fed_ms = k_uptime_get();
	k_spin_unlock(&lock, key);
	if (put < bytes) {
		atomic_add(&overruns, (atomic_val_t)((bytes - put) / sizeof(int16_t)));
	}
	k_sem_give(&wake);
}

void speaker_stream_end(void)
{
	k_spinlock_key_t key = k_spin_lock(&lock);

	stream_ended = true;
	k_spin_unlock(&lock, key);
	k_sem_give(&wake);
}

void speaker_sound(enum speaker_sound sound, uint8_t repeat)
{
	if (sound >= SOUND_COUNT) {
		return;
	}
	k_spinlock_key_t key = k_spin_lock(&lock);

	pending_sound = sound;
	pending_repeat = repeat;
	ring_buf_reset(&stream_ring);   /* a sound replaces any speech still waiting */
	stream_ended = false;
	k_spin_unlock(&lock, key);
	k_sem_give(&wake);
}

void speaker_stop(void)
{
	k_spinlock_key_t key = k_spin_lock(&lock);

	stop_asked = atomic_get(&state_now) != SPEAKER_IDLE;
	pending_sound = -1;
	ring_buf_reset(&stream_ring);
	stream_ended = false;
	k_spin_unlock(&lock, key);
	k_sem_give(&wake);
}

void speaker_volume(uint8_t v)
{
	atomic_set(&volume, MIN(v, 100));
}

bool speaker_sounding(void)
{
	return k_uptime_get() < (int64_t)atomic_get(&loud_until_ms);
}

void speaker_stats(struct speaker_stats *s)
{
	s->state = (uint8_t)atomic_get(&state_now);
	s->sound = (uint8_t)atomic_get(&sound_now);
	s->volume = (uint8_t)atomic_get(&volume);
	s->ok = atomic_get(&ready);
	s->buffered_ms = (uint16_t)(stream_buffered_bytes() / sizeof(int16_t) * 1000U / SPEAKER_RATE_HZ);
	s->underruns = (uint32_t)atomic_get(&underruns);
	s->overruns = (uint32_t)atomic_get(&overruns);
	s->played = (uint32_t)atomic_get(&played);
}

void speaker_on_change(speaker_change_cb cb)
{
	change_cb = cb;
}

int speaker_init(void)
{
	if (!device_is_ready(i2s_dev)) {
		LOG_ERR("I2S device not ready");
		return -ENODEV;
	}
	for (size_t i = 0; i < SINE_SIZE; i++) {
		sine[i] = (int16_t)lroundf(32767.0f * sinf(TWO_PI * (float)i / (float)SINE_SIZE));
	}
	struct i2s_config cfg = {
		.word_size = 16U,
		.channels = CHANNELS,
		.format = I2S_FMT_DATA_FORMAT_I2S,
		.options = I2S_OPT_FRAME_CLK_CONTROLLER | I2S_OPT_BIT_CLK_CONTROLLER,
		.frame_clk_freq = SPEAKER_RATE_HZ,
		.mem_slab = &spk_slab,
		.block_size = BLOCK_SIZE,
		.timeout = IO_TIMEOUT_MS,
	};
	int err = i2s_configure(i2s_dev, I2S_DIR_TX, &cfg);

	if (err) {
		LOG_ERR("I2S configuration failed: %d", err);
		return err;
	}
	atomic_set(&ready, 1);
	k_thread_create(&spk_thread, spk_stack, K_THREAD_STACK_SIZEOF(spk_stack), speaker_main, NULL, NULL, NULL,
			4, 0, K_NO_WAIT);
	k_thread_name_set(&spk_thread, "speaker");
	atomic_set(&beat_ms, (atomic_val_t)k_uptime_get_32());
	atomic_set(&started, 1);
	LOG_INF("speaker ready: I2S %u Hz (really %u, streams resampled) on D8/D9/D10, level cap %d%%", SPEAKER_RATE_HZ,
		OUT_RATE_HZ, CONFIG_S2I_AUDIO_MAX_LEVEL);
	return 0;
}

/* Whether the speaker's thread is going (SPEAKER_HUNG_MS): its loop comes round at least every 50 ms when idle, and
 * while it plays each block out (queue_block) beats, taking at most IO_TIMEOUT_MS. With no speaker there is nothing
 * to watch. */
bool speaker_alive(void)
{
	return !atomic_get(&started) || (uint32_t)(k_uptime_get_32() - (uint32_t)atomic_get(&beat_ms)) < SPEAKER_HUNG_MS;
}
