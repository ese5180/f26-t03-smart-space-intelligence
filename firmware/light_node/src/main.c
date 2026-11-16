/*
 * S2I light node (XIAO nRF52840).
 *
 * Gateway -> BLE command (segments, brightness, colour) -> WS2812B strip on
 * D0 -> BLE ACK with the command's seq and result. The strip keeps showing
 * the last command when the link drops; nothing here decides what to show.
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
#include "light_strip.h"

LOG_MODULE_REGISTER(main, LOG_LEVEL_INF);

#define UF2_BOOTLOADER_MAGIC  0x57
#define BOOTLOADER_TOUCH_BAUD 1200
#define LOG_PERIOD_MS         5000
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

int main(void)
{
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

	uint32_t shown = 0;
	uint32_t failed = 0;
	uint16_t last_seq = 0;
	int64_t next_log = k_uptime_get() + LOG_PERIOD_MS;

	while (true) {
		struct light_write write;

		if (ble_svc_next(&write, K_MSEC(200)) == 0) {
			enum s2i_light_result result = write.result;

			if (result == S2I_LIGHT_OK) {
				result = strip_err ? S2I_LIGHT_BUSY : light_strip_apply(&strip, &write.cmd);
			}
			if (result == S2I_LIGHT_OK) {
				shown++;
			} else {
				failed++;
			}
			last_seq = write.cmd.seq;
			ble_svc_ack(write.cmd.seq, result);
			LOG_INF("seq=%u mask=0x%x brightness=%u rgb=%u,%u,%u -> %d", write.cmd.seq,
				write.cmd.segment_mask, write.cmd.brightness, write.cmd.r, write.cmd.g,
				write.cmd.b, result);
		}
		check_bootloader_touch();

		if (k_uptime_get() >= next_log) {
			struct light_link_stats s;

			ble_svc_stats(&s);
			LOG_INF("link=%u acks_on=%u writes=%u shown=%u failed=%u refused=%u ack_fail=%u last_seq=%u",
				s.connected, s.acks_on, s.writes, shown, failed, s.refused, s.ack_failures, last_seq);
			next_log += LOG_PERIOD_MS;
		}
	}
	return 0;
}
