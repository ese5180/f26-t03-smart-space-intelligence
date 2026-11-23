/*
 * A node's hardware watchdog (review of 11/23, B-016): without one, a node that hung or met a fatal error stayed so
 * until someone pulled its power, and the room was not seen, or its light did not change, all that time. Fed from
 * the node's own loop, and only while what it watches is alive; not fed for S2I_WATCHDOG_MS, the chip restarts.
 * Paused while a debugger holds the CPU. Include it in one file of a node.
 */

#ifndef S2I_WATCHDOG_H_
#define S2I_WATCHDOG_H_

#include <zephyr/device.h>
#include <zephyr/drivers/watchdog.h>

#define S2I_WATCHDOG_MS 10000

static const struct device *const s2i_watchdog = DEVICE_DT_GET(DT_ALIAS(watchdog0));
static int s2i_watchdog_channel = -1;

/* Starts it; returns 0, or why it could not (the node then runs without one, as before). */
static inline int s2i_watchdog_start(void)
{
	const struct wdt_timeout_cfg timeout = {
		.window.max = S2I_WATCHDOG_MS,
		.flags = WDT_FLAG_RESET_SOC,
	};

	if (!device_is_ready(s2i_watchdog)) {
		return -ENODEV;
	}
	s2i_watchdog_channel = wdt_install_timeout(s2i_watchdog, &timeout);
	if (s2i_watchdog_channel < 0) {
		return s2i_watchdog_channel;
	}
	return wdt_setup(s2i_watchdog, WDT_OPT_PAUSE_HALTED_BY_DBG);
}

static inline void s2i_watchdog_feed(void)
{
	if (s2i_watchdog_channel >= 0) {
		wdt_feed(s2i_watchdog, s2i_watchdog_channel);
	}
}

#endif /* S2I_WATCHDOG_H_ */
