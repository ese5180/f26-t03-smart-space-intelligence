/*
 * S2I light node (XIAO nRF52840).
 *
 * Gateway -> BLE command, a steady colour or an effect -> WS2812B strip on
 * D0 -> BLE ACK with the command's seq and result. Effects are drawn here,
 * 50 frames a second, so the gateway sends one command per change, not
 * frames. The strip keeps showing the last command when the link drops.
 * The XIAO USB port carries the log; opening it at 1200 baud reboots into
 * the UF2 bootloader for reflashing without pressing reset.
 */

#include <zephyr/device.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/reboot.h>
#include <hal/nrf_power.h>

#include "ble_svc.h"
#include "light_effects.h"
#include "light_strip.h"
#include "s2i_watchdog.h"

LOG_MODULE_REGISTER(main, LOG_LEVEL_INF);

#define UF2_BOOTLOADER_MAGIC  0x57
#define BOOTLOADER_TOUCH_BAUD 1200
#define LOG_PERIOD_MS         5000
#define IDLE_WAIT_MS          200
#define SPOT_GLIDE_MS         250  /* a moved spot slides there instead of jumping */
/* A spot's centre comes in 255ths of the strip; it is kept in 256ths of a pixel. */
#define SPOT_Q8(param)        ((int32_t)(param) * (PIXELS - 1) * 256 / 255)
#define STRIP_NODE            DT_ALIAS(led_strip)
#define PIXELS                DT_PROP(STRIP_NODE, chain_length)

static const struct device *const usb_console = DEVICE_DT_GET(DT_CHOSEN(zephyr_console));
static const struct device *const strip_dev = DEVICE_DT_GET(STRIP_NODE);

static struct led_rgb pixels[PIXELS];
static struct light_strip strip;

static void check_bootloader_touch(void)
{
	uint32_t baud = 0;

	if (uart_line_ctrl_get(usb_console, UART_LINE_CTRL_BAUD_RATE, &baud) == 0 &&
	    baud == BOOTLOADER_TOUCH_BAUD) {
		nrf_power_gpregret_set(NRF_POWER, 0, UF2_BOOTLOADER_MAGIC);
		sys_reboot(SYS_REBOOT_COLD);
	}
}

/* Where the spot is now, gliding from where it was to where it was sent. */
static int32_t spot_now(int32_t from_q8, int32_t to_q8, int64_t since_ms, int64_t now_ms)
{
	int64_t gone = now_ms - since_ms;

	if (gone >= SPOT_GLIDE_MS) {
		return to_q8;
	}
	return from_q8 + (int32_t)((to_q8 - from_q8) * gone / SPOT_GLIDE_MS);
}

int main(void)
{
	/* first, so a start that hangs is restarted too (Codex's review 18, B-016) */
	int watchdog = s2i_watchdog_start();
	int strip_err = light_strip_init(&strip, strip_dev, pixels, PIXELS, CONFIG_S2I_LIGHT_MAX_LEVEL);

	if (strip_err) {
		LOG_ERR("strip init failed: %d", strip_err);
	}
	int err = ble_svc_init();

	if (err) {
		LOG_ERR("Bluetooth init failed: %d", err);
	}
	LOG_INF("%d LEDs in %d segments, channel cap %d", PIXELS, S2I_LIGHT_SEGMENTS,
		CONFIG_S2I_LIGHT_MAX_LEVEL);
	LOG_INF("watchdog %d ms: %d", S2I_WATCHDOG_MS, watchdog);

	struct s2i_light_effect_command shown = {0}; /* off */
	int64_t started_ms = k_uptime_get();
	int32_t spot_from = 0, spot_to = 0;
	int64_t spot_since = 0;
	uint32_t applied = 0, failed = 0, frames = 0, draw_failed = 0;
	uint16_t last_seq = 0;
	int64_t next_log = k_uptime_get() + LOG_PERIOD_MS;

	while (true) {
		int64_t now = k_uptime_get();
		bool gliding = shown.effect == S2I_EFFECT_SPOT && now - spot_since < SPOT_GLIDE_MS;
		bool moving = light_effect_moves(shown.effect) && shown.segment_mask && shown.brightness;
		struct light_write write;
		bool draw = moving || gliding;

		if (ble_svc_next(&write, K_MSEC(draw ? LIGHT_FRAME_MS : IDLE_WAIT_MS)) == 0) {
			enum s2i_light_result result = write.result;

			if (result == S2I_LIGHT_OK && strip_err) {
				/* tried again with each command: a strip that was not ready at the start stayed BUSY until the
				 * node was restarted (review of 11/23, B-087) */
				strip_err = light_strip_init(&strip, strip_dev, pixels, PIXELS, CONFIG_S2I_LIGHT_MAX_LEVEL);
				if (strip_err) {
					LOG_ERR("strip init failed again: %d", strip_err);
				}
			}
			if (result == S2I_LIGHT_OK && strip_err) {
				result = S2I_LIGHT_BUSY;
			}
			if (result == S2I_LIGHT_OK) {
				now = k_uptime_get();
				if (write.cmd.effect == S2I_EFFECT_SPOT) {
					spot_from = shown.effect == S2I_EFFECT_SPOT ? spot_now(spot_from, spot_to, spot_since, now)
										    : SPOT_Q8(write.cmd.param);
					spot_to = SPOT_Q8(write.cmd.param);
					spot_since = now;
				}
				/* A new spot position keeps the clock; anything else starts its effect afresh. */
				if (!(write.cmd.effect == S2I_EFFECT_SPOT && shown.effect == S2I_EFFECT_SPOT)) {
					started_ms = now;
				}
				shown = write.cmd;
				/* OK only once it is on the strip: acknowledged first and then drawn, a draw that failed left
				 * the Hub sure the alarm light was on (review of 11/23, B-087). Not drawn, it is BUSY, and the Hub
				 * sends it again; what was asked is kept, for the frames after to show */
				light_effect_render(&shown, (uint32_t)(now - started_ms),
						    spot_now(spot_from, spot_to, spot_since, now), pixels, PIXELS,
						    CONFIG_S2I_LIGHT_MAX_LEVEL);
				int drawn = led_strip_update_rgb(strip_dev, pixels, PIXELS);

				if (drawn == 0) {
					frames++;
					applied++;
				} else {
					LOG_ERR("strip update failed: %d", drawn);
					result = S2I_LIGHT_BUSY;
					failed++;
				}
				draw = false;   /* this frame is drawn */
			} else {
				failed++;
			}
			last_seq = write.cmd.seq;
			ble_svc_ack(write.cmd.seq, result);
			LOG_INF("seq=%u effect=%u mask=0x%x brightness=%u rgb=%u,%u,%u speed=%u param=%u -> %d",
				write.cmd.seq, write.cmd.effect, write.cmd.segment_mask, write.cmd.brightness,
				write.cmd.r, write.cmd.g, write.cmd.b, write.cmd.speed, write.cmd.param, result);
		}
		if (draw && !strip_err) {
			now = k_uptime_get();
			light_effect_render(&shown, (uint32_t)(now - started_ms),
					    spot_now(spot_from, spot_to, spot_since, now), pixels, PIXELS,
					    CONFIG_S2I_LIGHT_MAX_LEVEL);
			if (led_strip_update_rgb(strip_dev, pixels, PIXELS) == 0) {
				frames++;
			} else {
				draw_failed++;
			}
		}
		check_bootloader_touch();
		s2i_watchdog_feed();   /* this loop turns at least every IDLE_WAIT_MS */

		if (k_uptime_get() >= next_log) {
			struct light_link_stats s;

			ble_svc_stats(&s);
			LOG_INF("link=%u acks_on=%u writes=%u applied=%u failed=%u refused=%u ack_fail=%u "
				"last_seq=%u effect=%u frames=%u draw_failed=%u strip_err=%d",
				s.connected, s.acks_on, s.writes, applied, failed, s.refused, s.ack_failures,
				last_seq, shown.effect, frames, draw_failed, strip_err);
			next_log += LOG_PERIOD_MS;
		}
	}
	return 0;
}
