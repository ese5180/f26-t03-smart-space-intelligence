/*
 * S2I radar node (XIAO nRF52840 Sense).
 *
 * TI IWRL6432BOOST J8 UART -> XIAO -> BLE notifications to the gateway.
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
#include "radar_ctrl.h"
#include "s2i_watchdog.h"

LOG_MODULE_REGISTER(main, LOG_LEVEL_INF);

#define UF2_BOOTLOADER_MAGIC  0x57
#define BOOTLOADER_TOUCH_BAUD 1200
#define LOG_PERIOD_MS         5000

static const struct device *const usb_console = DEVICE_DT_GET(DT_CHOSEN(zephyr_console));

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
	/* first, so a start that hangs is restarted too (Codex's review 18, B-016) */
	int watchdog = s2i_watchdog_start();
	int err = radar_ctrl_init(ble_svc_send_targets);

	if (err) {
		LOG_ERR("radar UART init failed: %d", err);
	}
	err = ble_svc_init();
	if (err) {
		LOG_ERR("Bluetooth init failed: %d", err);
	}

	LOG_INF("watchdog %d ms: %d", S2I_WATCHDOG_MS, watchdog);

	int64_t next_log = k_uptime_get() + LOG_PERIOD_MS;
	bool hung_said = false;

	while (true) {
		k_sleep(K_MSEC(200));
		check_bootloader_touch();
		if (radar_ctrl_alive()) {
			s2i_watchdog_feed();
		} else if (!hung_said) {
			LOG_ERR("radar thread stuck: the watchdog restarts the node");
			hung_said = true;
		}

		if (k_uptime_get() >= next_log) {
			struct radar_stats s;

			radar_ctrl_get_stats(&s);
			LOG_INF("state=%u baud=%u rx_bytes=%u frames=%u parse_err=%u "
				"overflow=%u rx_err=%u range_err=%u resync=%u ble_drops=%u point_drops=%u",
				s.state, s.baud, s.rx_bytes, s.rx_frames, s.parse_errors,
				s.ring_overflows, s.rx_stopped, s.range_errors, s.resync_bytes,
				ble_svc_drops(), ble_svc_point_drops());
			next_log += LOG_PERIOD_MS;
		}
	}
	return 0;
}
