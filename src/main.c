/*
 * Copyright (c) 2021 Nordic Semiconductor ASA
 * SPDX-License-Identifier: Apache-2.0
 *
 * Adapted from Zephyr samples/drivers/audio/dmic/src/main.c.
 * Project changes: single-channel Sense capture, bounded buffers, signal
 * statistics, and a live PCM stream on a second USB serial port for the
 * computer-side waveform viewer. A speaker test (src/speaker.c) plays a
 * built-in sound over I2S when the host sends a command byte on the PCM port;
 * capture keeps running meanwhile. BLE transport is pending.
 */

#include <errno.h>
#include <limits.h>
#include <stdint.h>

#include <zephyr/audio/dmic.h>
#include <zephyr/device.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>

#include "pcm_stream.h"
#include "speaker.h"

LOG_MODULE_REGISTER(audio_node);

#define SAMPLE_RATE_HZ 16000U
#define SAMPLE_WIDTH_BITS 16U
#define CHANNEL_COUNT 1U
#define BLOCK_DURATION_MS 100U
#define BLOCK_SAMPLES (SAMPLE_RATE_HZ * BLOCK_DURATION_MS / 1000U)
#define BLOCK_SIZE (BLOCK_SAMPLES * sizeof(int16_t) * CHANNEL_COUNT)
#define BLOCK_COUNT 8U
#define REPORT_BLOCKS (1000U / BLOCK_DURATION_MS)
#define READ_TIMEOUT_MS 1000

K_MEM_SLAB_DEFINE_STATIC(audio_slab, BLOCK_SIZE, BLOCK_COUNT, 4);

struct signal_stats {
	int16_t minimum;
	int16_t maximum;
	uint32_t samples;
	uint32_t clipped;
	uint64_t absolute_sum;
};

static void stats_reset(struct signal_stats *stats)
{
	*stats = (struct signal_stats){
		.minimum = INT16_MAX,
		.maximum = INT16_MIN,
	};
}

static void stats_update(struct signal_stats *stats, const int16_t *samples,
			 size_t count)
{
	for (size_t i = 0; i < count; ++i) {
		int32_t sample = samples[i];
		uint32_t magnitude = sample < 0 ? (uint32_t)-sample : (uint32_t)sample;

		if (sample < stats->minimum) {
			stats->minimum = (int16_t)sample;
		}
		if (sample > stats->maximum) {
			stats->maximum = (int16_t)sample;
		}
		stats->absolute_sum += magnitude;
		stats->clipped += magnitude >= 32760U;
		stats->samples++;
	}
}

static int capture_run(const struct device *mic)
{
	struct pcm_stream_cfg stream = {
		.pcm_rate = SAMPLE_RATE_HZ,
		.pcm_width = SAMPLE_WIDTH_BITS,
		.block_size = BLOCK_SIZE,
		.mem_slab = &audio_slab,
	};
	struct dmic_cfg cfg = {
		.io = {
			.min_pdm_clk_freq = 1000000,
			.max_pdm_clk_freq = 3500000,
			.min_pdm_clk_dc = 40,
			.max_pdm_clk_dc = 60,
		},
		.streams = &stream,
		.channel = {
			.req_num_streams = 1,
			.req_num_chan = CHANNEL_COUNT,
			.req_chan_map_lo = dmic_build_channel_map(0, 0, PDM_CHAN_LEFT),
		},
	};
	struct signal_stats stats;
	uint32_t blocks = 0;
	int ret = dmic_configure(mic, &cfg);

	if (ret < 0) {
		LOG_ERR("Microphone configuration failed: %d", ret);
		return ret;
	}

	ret = dmic_trigger(mic, DMIC_TRIGGER_START);
	if (ret < 0) {
		LOG_ERR("Microphone start failed: %d", ret);
		return ret;
	}

	stats_reset(&stats);
	LOG_INF("Capturing: requested %u Hz, %u-bit, mono; %u-byte blocks",
		SAMPLE_RATE_HZ, SAMPLE_WIDTH_BITS, (unsigned int)BLOCK_SIZE);
	LOG_INF("Speak or clap near the mic. Statistics are printed every 10 blocks.");
	LOG_INF("Open the second USB serial port with tools/live_waveform.py for live PCM.");

	for (;;) {
		void *buffer;
		size_t size;

		ret = dmic_read(mic, 0, &buffer, &size, READ_TIMEOUT_MS);
		if (ret < 0) {
			LOG_ERR("Microphone read failed: %d", ret);
			break;
		}

		if (size != BLOCK_SIZE) {
			LOG_ERR("Unexpected PCM block size: %u", (unsigned int)size);
			k_mem_slab_free(&audio_slab, buffer);
			ret = -EIO;
			break;
		}

		stats_update(&stats, buffer, size / sizeof(int16_t));
		/* The stream copies the PCM; the block can be released right after. */
		pcm_stream_push(buffer, size / sizeof(int16_t));
		k_mem_slab_free(&audio_slab, buffer);

		if (++blocks % REPORT_BLOCKS == 0U) {
			LOG_INF("blocks=%u samples=%u min=%d max=%d mean_abs=%u clipped=%u "
				"pcm_host=%d pcm_dropped=%u",
				blocks, stats.samples, stats.minimum, stats.maximum,
				(uint32_t)(stats.absolute_sum / stats.samples), stats.clipped,
				pcm_stream_host_connected(), pcm_stream_dropped());
			stats_reset(&stats);
		}
	}

	int stop_ret = dmic_trigger(mic, DMIC_TRIGGER_STOP);

	if (stop_ret < 0) {
		LOG_ERR("Microphone stop failed: %d", stop_ret);
	}
	return ret;
}

int main(void)
{
	const struct device *mic = DEVICE_DT_GET(DT_ALIAS(dmic0));

	/*
	 * Capture starts at boot; it no longer waits for a log monitor. Open the
	 * log port any time to see statistics, and the PCM port for the waveform.
	 */
	LOG_INF("XIAO nRF52840 Sense audio node: microphone + live PCM stream + speaker test");
	if (!device_is_ready(mic)) {
		LOG_ERR("Microphone device is not ready");
		return -ENODEV;
	}

	int ret = pcm_stream_init();

	if (ret < 0) {
		return ret;
	}

	/* The speaker is optional for capture: keep recording if it fails. */
	if (speaker_init() == 0) {
		pcm_stream_set_rx_handler(speaker_command);
	}

	ret = capture_run(mic);

	LOG_ERR("Capture ended (%d). Reset the board after checking the error.", ret);
	return ret;
}
