/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Speaker test output over I2S, adapted from Zephyr
 * samples/drivers/i2s/output/src/main.c. See speaker.h.
 *
 * I2S stream: 16 kHz frame clock, 16-bit, stereo (the MAX98357A picks a slot
 * from its SD_MODE pin, so both slots carry the same sample). The nRF52840
 * derives the clocks from its 32 MHz clock, so the real frame clock is within
 * about 1 % of 16 kHz; that is inaudible for a test tone.
 *
 * Driver notes (drivers/i2s/i2s_nrfx.c):
 *   - At least one block must be queued before I2S_TRIGGER_START.
 *   - The stream errors out if the next block is not queued in time, so the
 *     slab holds four 20 ms blocks (80 ms of slack).
 *   - After I2S_TRIGGER_DRAIN the driver returns every block to the slab only
 *     once the transfer has stopped; a full slab therefore means "idle".
 */

#include <errno.h>
#include <math.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include <zephyr/device.h>
#include <zephyr/drivers/i2s.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/atomic.h>
#include <zephyr/sys/util.h>

#include "speaker.h"

LOG_MODULE_REGISTER(speaker, LOG_LEVEL_INF);

#define SPK_RATE_HZ 16000U
#define SPK_CHANNELS 2U
#define SPK_BLOCK_MS 20U
#define SPK_BLOCK_FRAMES (SPK_RATE_HZ * SPK_BLOCK_MS / 1000U)
#define SPK_BLOCK_SIZE (SPK_BLOCK_FRAMES * SPK_CHANNELS * sizeof(int16_t))
#define SPK_BLOCK_COUNT 4U
#define SPK_PRIME_BLOCKS 2U
#define SPK_IO_TIMEOUT_MS 500U

/*
 * Peak amplitude as a fraction of full scale, Q15: 8192 = 0.25 (-12 dBFS).
 * The MAX98357A adds 9 dB by default, which is already loud on a 3 W speaker.
 */
#define SPK_AMPLITUDE_Q15 8192
/* Linear fade at both ends of every note, to avoid clicks. */
#define SPK_FADE_SAMPLES (SPK_RATE_HZ * 5U / 1000U)

#define SINE_TABLE_BITS 8U
#define SINE_TABLE_SIZE BIT(SINE_TABLE_BITS)
/* M_PI is not in strict C17. */
#define SPK_TWO_PI 6.28318530717958647692f

#define SPK_THREAD_STACK 1024
#define SPK_THREAD_PRIO 4

struct note {
	uint16_t freq_hz; /* 0 = silence */
	uint16_t duration_ms;
};

struct sound {
	const char *name;
	const struct note *notes;
	size_t count;
};

static const struct note tone_notes[] = {
	{1000, 1000},
};

/* C5 E5 G5 C6. */
static const struct note chime_notes[] = {
	{523, 200},
	{659, 200},
	{784, 200},
	{1047, 400},
};

static const struct sound tone_sound = {
	.name = "1 kHz tone, 1 s",
	.notes = tone_notes,
	.count = ARRAY_SIZE(tone_notes),
};

static const struct sound chime_sound = {
	.name = "chime C5-E5-G5-C6",
	.notes = chime_notes,
	.count = ARRAY_SIZE(chime_notes),
};

/* Renders a sound into PCM, one sample at a time. */
struct player {
	const struct sound *sound;
	size_t note;
	uint32_t pos;     /* sample index inside the current note */
	uint32_t length;  /* samples in the current note */
	uint32_t phase;   /* 32-bit phase accumulator, one turn = 2^32 */
	uint32_t step;    /* phase increment per sample */
};

static const struct device *const i2s_dev = DEVICE_DT_GET(DT_ALIAS(i2s_tx));

/* Blocks live in RAM, as EasyDMA requires. */
K_MEM_SLAB_DEFINE_STATIC(spk_slab, SPK_BLOCK_SIZE, SPK_BLOCK_COUNT, 4);
K_MSGQ_DEFINE(spk_cmdq, sizeof(const struct sound *), 1, sizeof(void *));
K_THREAD_STACK_DEFINE(spk_stack, SPK_THREAD_STACK);
static struct k_thread spk_thread;

static int16_t sine_table[SINE_TABLE_SIZE];
static atomic_t spk_busy;
static uint32_t spk_played;

static void player_load_note(struct player *p)
{
	const struct note *n = &p->sound->notes[p->note];

	p->pos = 0;
	p->phase = 0;
	p->length = SPK_RATE_HZ * n->duration_ms / 1000U;
	p->step = (uint32_t)(((uint64_t)n->freq_hz << 32) / SPK_RATE_HZ);
}

static void player_start(struct player *p, const struct sound *sound)
{
	*p = (struct player){ .sound = sound };
	if (sound->count > 0U) {
		player_load_note(p);
	}
}

static bool player_done(const struct player *p)
{
	return p->note >= p->sound->count;
}

static int16_t player_next_sample(struct player *p)
{
	if (player_done(p)) {
		return 0;
	}

	int32_t sample = 0;

	if (p->step != 0U) {
		uint32_t fade_in = p->pos;
		uint32_t fade_out = p->length - 1U - p->pos;
		uint32_t edge = MIN(fade_in, fade_out);
		int32_t gain = SPK_AMPLITUDE_Q15;

		if (edge < SPK_FADE_SAMPLES) {
			gain = gain * (int32_t)edge / (int32_t)SPK_FADE_SAMPLES;
		}
		sample = (int32_t)sine_table[p->phase >> (32U - SINE_TABLE_BITS)] * gain / 32768;
		p->phase += p->step;
	}

	if (++p->pos >= p->length) {
		p->note++;
		if (!player_done(p)) {
			player_load_note(p);
		}
	}
	return (int16_t)sample;
}

static void player_fill(struct player *p, int16_t *block)
{
	for (size_t i = 0; i < SPK_BLOCK_FRAMES; ++i) {
		int16_t s = player_next_sample(p);

		block[2U * i] = s;      /* left slot */
		block[2U * i + 1U] = s; /* right slot */
	}
}

/* Render the next block of the sound (silence once it has ended) and queue it. */
static int queue_block(struct player *p)
{
	void *block;
	int ret = k_mem_slab_alloc(&spk_slab, &block, K_MSEC(SPK_IO_TIMEOUT_MS));

	if (ret < 0) {
		LOG_ERR("No free speaker block: %d", ret);
		return ret;
	}

	player_fill(p, block);
	ret = i2s_write(i2s_dev, block, SPK_BLOCK_SIZE);
	if (ret < 0) {
		LOG_ERR("I2S write failed: %d", ret);
		k_mem_slab_free(&spk_slab, block);
	}
	return ret;
}

/* The driver hands every block back once the transfer has fully stopped. */
static int wait_idle(uint32_t timeout_ms)
{
	int64_t deadline = k_uptime_get() + timeout_ms;

	while (k_mem_slab_num_free_get(&spk_slab) < SPK_BLOCK_COUNT) {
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
	if (wait_idle(SPK_IO_TIMEOUT_MS) < 0) {
		LOG_ERR("Speaker blocks not returned after DROP");
	}
	(void)i2s_trigger(i2s_dev, I2S_DIR_TX, I2S_TRIGGER_PREPARE);
}

static int play(const struct sound *sound)
{
	struct player p;
	uint32_t blocks = 0;
	int64_t t0 = k_uptime_get();
	int ret = 0;

	player_start(&p, sound);

	for (; blocks < SPK_PRIME_BLOCKS; ++blocks) {
		ret = queue_block(&p);
		if (ret < 0) {
			goto fail;
		}
	}

	ret = i2s_trigger(i2s_dev, I2S_DIR_TX, I2S_TRIGGER_START);
	if (ret < 0) {
		LOG_ERR("I2S start failed: %d", ret);
		goto fail;
	}

	/* Keep feeding until the sound ends, then add one silent block. */
	while (!player_done(&p)) {
		ret = queue_block(&p);
		if (ret < 0) {
			goto fail;
		}
		blocks++;
	}
	ret = queue_block(&p);
	if (ret < 0) {
		goto fail;
	}
	blocks++;

	ret = i2s_trigger(i2s_dev, I2S_DIR_TX, I2S_TRIGGER_DRAIN);
	if (ret < 0) {
		LOG_ERR("I2S drain failed: %d", ret);
		goto fail;
	}

	ret = wait_idle(SPK_BLOCK_COUNT * SPK_BLOCK_MS + SPK_IO_TIMEOUT_MS);
	if (ret < 0) {
		LOG_ERR("I2S did not stop after drain");
		goto fail;
	}

	LOG_INF("Played %s: %u blocks of %u ms in %u ms", sound->name, blocks, SPK_BLOCK_MS,
		(uint32_t)(k_uptime_get() - t0));
	return 0;

fail:
	recover();
	return ret;
}

static void speaker_thread(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);

	for (;;) {
		const struct sound *sound;

		(void)k_msgq_get(&spk_cmdq, &sound, K_FOREVER);
		LOG_INF("Speaker: playing %s (#%u)", sound->name, ++spk_played);
		if (play(sound) < 0) {
			LOG_ERR("Speaker playback failed; check the log above");
		}
		atomic_clear(&spk_busy);
	}
}

void speaker_command(uint8_t byte)
{
	const struct sound *sound;

	switch (byte) {
	case SPEAKER_CMD_TONE:
	case SPEAKER_CMD_TONE + ('a' - 'A'):
		sound = &tone_sound;
		break;
	case SPEAKER_CMD_CHIME:
	case SPEAKER_CMD_CHIME + ('a' - 'A'):
		sound = &chime_sound;
		break;
	default:
		return; /* e.g. line endings from a terminal */
	}

	if (!atomic_cas(&spk_busy, 0, 1)) {
		LOG_WRN("Speaker busy; '%c' ignored", byte);
		return;
	}
	if (k_msgq_put(&spk_cmdq, &sound, K_NO_WAIT) < 0) {
		atomic_clear(&spk_busy);
	}
}

int speaker_init(void)
{
	if (!device_is_ready(i2s_dev)) {
		LOG_ERR("I2S device is not ready");
		return -ENODEV;
	}

	for (size_t i = 0; i < SINE_TABLE_SIZE; ++i) {
		float angle = SPK_TWO_PI * (float)i / (float)SINE_TABLE_SIZE;

		sine_table[i] = (int16_t)lroundf(32767.0f * sinf(angle));
	}

	struct i2s_config cfg = {
		.word_size = 16U,
		.channels = SPK_CHANNELS,
		.format = I2S_FMT_DATA_FORMAT_I2S,
		.options = I2S_OPT_FRAME_CLK_CONTROLLER | I2S_OPT_BIT_CLK_CONTROLLER,
		.frame_clk_freq = SPK_RATE_HZ,
		.mem_slab = &spk_slab,
		.block_size = SPK_BLOCK_SIZE,
		.timeout = SPK_IO_TIMEOUT_MS,
	};
	int ret = i2s_configure(i2s_dev, I2S_DIR_TX, &cfg);

	if (ret < 0) {
		LOG_ERR("I2S configuration failed: %d", ret);
		return ret;
	}

	k_thread_create(&spk_thread, spk_stack, K_THREAD_STACK_SIZEOF(spk_stack),
			speaker_thread, NULL, NULL, NULL, SPK_THREAD_PRIO, 0, K_NO_WAIT);
	k_thread_name_set(&spk_thread, "speaker");

	LOG_INF("Speaker ready: I2S %u Hz on D8/D9/D10. Send '%c' (tone) or '%c' (chime) "
		"on the PCM port.", SPK_RATE_HZ, SPEAKER_CMD_TONE, SPEAKER_CMD_CHIME);
	return 0;
}
