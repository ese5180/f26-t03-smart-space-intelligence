/*
 * S2I audio node (XIAO nRF52840 Sense, MAX98357A amplifier and speaker).
 *
 * The node is the room's ears and mouth; the Hub on the computer does the
 * listening and the talking. It streams the microphone to the Hub, plays the
 * speech the Hub sends back, and has a chime and an alarm of its own. From
 * 11/21 all of it goes over Bluetooth through the room's gateway
 * (ble_audio.h); the second USB serial port (audio_link.h) stays for the
 * bench, and the first carries the log. Capture adapted from Zephyr samples/drivers/audio/dmic by way of
 * weiye's xiao_audio_node.
 */

#include <errno.h>

#include <hal/nrf_pdm.h>
#include <zephyr/audio/dmic.h>
#include <zephyr/device.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>

#include "audio_link.h"
#include "ble_audio.h"
#include "fault.h"
#include "speaker.h"
#include "s2i_watchdog.h"

LOG_MODULE_REGISTER(audio_node, LOG_LEVEL_INF);

#define RATE_HZ         16000U
#define BLOCK_MS        100U
#define BLOCK_SAMPLES   (RATE_HZ * BLOCK_MS / 1000U)
#define BLOCK_SIZE      (BLOCK_SAMPLES * sizeof(int16_t))
#define BLOCK_COUNT     8U
#define READ_TIMEOUT_MS 1000
#define STATUS_EVERY    (1000U / BLOCK_MS)
#define LOG_EVERY       (30000U / BLOCK_MS)

K_MEM_SLAB_DEFINE_STATIC(mic_slab, BLOCK_SIZE, BLOCK_COUNT, 4);

static void speaker_changed(void)
{
	audio_link_status_soon();   /* called from the speaker's thread, and from Bluetooth's when a command starts it */
}



static int capture(const struct device *mic)
{
	struct pcm_stream_cfg stream = {
		.pcm_rate = RATE_HZ,
		.pcm_width = 16,
		.block_size = BLOCK_SIZE,
		.mem_slab = &mic_slab,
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
			.req_num_chan = 1,
			.req_chan_map_lo = dmic_build_channel_map(0, 0, PDM_CHAN_LEFT),
		},
	};
	int err = dmic_configure(mic, &cfg);

	if (err) {
		LOG_ERR("microphone configuration failed: %d", err);
		return err;
	}
	/* Zephyr leaves the gain at 0 dB; the register keeps this until the next configure. */
	nrf_pdm_gain_set(NRF_PDM0, CONFIG_S2I_AUDIO_MIC_GAIN, CONFIG_S2I_AUDIO_MIC_GAIN);
	err = dmic_trigger(mic, DMIC_TRIGGER_START);
	if (err) {
		LOG_ERR("microphone start failed: %d", err);
		return err;
	}
	audio_link_set_mic_ok(true);
	LOG_INF("microphone: %u Hz mono, gain register 0x%02x", RATE_HZ, CONFIG_S2I_AUDIO_MIC_GAIN);
	uint32_t blocks = 0;
	int32_t peak = 0;

	for (;;) {
		void *buffer;
		size_t size;

		err = dmic_read(mic, 0, &buffer, &size, READ_TIMEOUT_MS);
		if (err) {
			LOG_ERR("microphone read failed: %d", err);
			break;
		}
		if (speaker_alive()) {
			s2i_watchdog_feed();   /* fed every 100 ms block, while the speaker's loop goes round too */
		}
		if (size == BLOCK_SIZE) {
			const int16_t *s = buffer;

			for (size_t i = 0; i < BLOCK_SAMPLES; i++) {
				int32_t m = s[i] < 0 ? -s[i] : s[i];

				peak = m > peak ? m : peak;
			}
			audio_link_mic(buffer, BLOCK_SAMPLES, speaker_sounding());
		}
		k_mem_slab_free(&mic_slab, buffer);
		blocks++;
		if (blocks == FAULT_GOOD_S * 1000U / BLOCK_MS) {
			fault_good();
		}
		if (blocks % STATUS_EVERY == 0) {
			audio_link_status();
		}
		if (blocks % LOG_EVERY == 0) {
			struct speaker_stats st;

			speaker_stats(&st);
			LOG_INF("mic peak %d in 30 s; speaker state %u played %u underruns %u overruns %u",
				peak, st.state, st.played, st.underruns, st.overruns);
			peak = 0;
		}
	}
	audio_link_set_mic_ok(false);
	(void)dmic_trigger(mic, DMIC_TRIGGER_STOP);
	return err;
}

int main(void)
{
	const struct device *mic = DEVICE_DT_GET(DT_ALIAS(dmic0));

	LOG_INF("S2I audio node: microphone up, speech and sounds down, through the gateway");
	fault_boot();
	if (audio_link_init()) {
		return -ENODEV;
	}
	if (ble_audio_init()) {
		LOG_ERR("no Bluetooth: only the bench USB link works");
	}
	if (speaker_init() == 0) {
		speaker_on_change(speaker_changed);
	}
	/* Started once the rest is up; not fed for S2I_WATCHDOG_MS, the chip restarts. A node that hung stayed so until its
	 * power was pulled, with no question and no siren all that time (review C4-09, B-070). */
	int watchdog = s2i_watchdog_start();

	LOG_INF("watchdog %d ms: %d", S2I_WATCHDOG_MS, watchdog);
	if (!device_is_ready(mic)) {
		LOG_ERR("microphone not ready");
		for (;;) {   /* the speaker and Bluetooth still work: kept fed while the speaker goes round */
			if (speaker_alive()) {
				s2i_watchdog_feed();
			}
			k_msleep(1000);
		}
	}
	for (;;) {
		int err = capture(mic);

		LOG_ERR("capture stopped (%d); starting again in 1 s", err);
		if (speaker_alive()) {
			s2i_watchdog_feed();   /* a microphone that will not start is not a hung node */
		}
		k_msleep(1000);
	}
	return 0;
}
