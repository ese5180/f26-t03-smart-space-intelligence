#include <zephyr/app_version.h>
#include <zephyr/device.h>
#include <zephyr/dfu/mcuboot.h>
#include <zephyr/drivers/flash.h>
#include <zephyr/drivers/watchdog.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/logging/log_ctrl.h>
#include <zephyr/storage/flash_map.h>
#include <zephyr/sys/reboot.h>

LOG_MODULE_REGISTER(s2i_gateway, LOG_LEVEL_INF);

#ifdef CONFIG_S2I_SERVICES
#include "services.h"
#endif
#ifdef CONFIG_S2I_TRANSPORT
#include "transport.h"
#endif

/* The timer runs on through a soft reset. MCUboot feeds it during the swap, so a trial has this
 * long from its own start. Firing before the image confirms is what sends a hung trial back. */
#define WATCHDOG_MS 180000
/* A trial keeps itself only once a Hub has read its version and said to keep it (KEEP_IMAGE): it confirmed itself 10 s
 * after starting, before Wi-Fi was up, so software that could not reach the Hub was kept for good (review of 11/23,
 * B-057). A trial no Hub has kept in TRIAL_HUB_WAIT_MS restarts, and MCUboot puts the old software back. The Hub waits
 * ota.RETURN_S for it: the swap (about 130 s), this wait, the swap back (about 130 s) and Wi-Fi (about 140 s). */
#define TRIAL_HUB_WAIT_MS (5 * 60 * 1000)
#define CONFIRM_TRIES 3

static const struct device *const watchdog = DEVICE_DT_GET(DT_ALIAS(watchdog0));
static int watchdog_channel = -1;
static atomic_t workqueue_answered;

static void workqueue_alive(struct k_work *work)
{
	ARG_UNUSED(work);
	atomic_set(&workqueue_answered, 1);
}

static K_WORK_DEFINE(alive_work, workqueue_alive);

static void watchdog_start(void)
{
	const struct wdt_timeout_cfg timeout = {
		.window.max = WATCHDOG_MS,
		.flags = WDT_FLAG_RESET_SOC,
	};
	int err = -ENODEV;

	if (device_is_ready(watchdog)) {
		watchdog_channel = wdt_install_timeout(watchdog, &timeout);
		err = watchdog_channel < 0 ? watchdog_channel : wdt_setup(watchdog, WDT_OPT_PAUSE_HALTED_BY_DBG);
	}
	LOG_INF("Watchdog %d ms result=%d", WATCHDOG_MS, err);
}

/* A hung image never confirms, so this reset is what sends a trial back to the old software.
 * Feeding proves the system workqueue is alive as well as this thread. */
static void watchdog_feed(void)
{
	bool worker = true;
#ifdef CONFIG_S2I_SERVICES
	static bool told;
	/* and the Wi-Fi worker: stuck in a driver call, it keeps every Wi-Fi check from running (review of P3EH) */
	worker = s2i_services_worker_alive();
	if (!worker && !told) {
		LOG_ERR("Wi-Fi worker silent; the watchdog restarts the gateway");
		told = true;
	}
#endif
	if (watchdog_channel >= 0 && worker && atomic_cas(&workqueue_answered, 1, 0)) {
		wdt_feed(watchdog, watchdog_channel);
	}
	k_work_submit(&alive_work);
}

int main(void)
{
	const struct flash_area *secondary;
	int err = flash_area_open(PARTITION_ID(slot1_partition), &secondary);
	bool flash_ready = err == 0 && device_is_ready(secondary->fa_dev);

	LOG_INF("S2I gateway %s; stage=%s; source=none", APP_VERSION_STRING,
		IS_ENABLED(CONFIG_S2I_BLE_RECEIVER) ? "BLE" :
		IS_ENABLED(CONFIG_S2I_TRANSPORT) ? "G1" :
		IS_ENABLED(CONFIG_S2I_SERVICES) ? "G2" : "G0");
	if (err == 0) {
		LOG_INF("Secondary: device=%s offset=0x%lx size=0x%lx ready=%u",
			secondary->fa_dev->name, (unsigned long)secondary->fa_off,
			(unsigned long)secondary->fa_size, flash_ready);
		flash_area_close(secondary);
	} else {
		LOG_ERR("Cannot open external secondary slot: %d", err);
	}

	watchdog_start();
	bool services_ready = true;
#ifdef CONFIG_S2I_SERVICES
	services_ready = s2i_services_start() == 0;
#endif
	k_sleep(K_SECONDS(10));
	if (IS_ENABLED(CONFIG_S2I_TEST_HANG)) {
		LOG_WRN("Test image: hanging on purpose; the watchdog resets it and MCUboot goes back");
		k_sleep(K_FOREVER);
	}
	bool trial = mcuboot_swap_type() == BOOT_SWAP_TYPE_REVERT;
	bool reached = true;
#ifdef CONFIG_S2I_TRANSPORT
	if (IS_ENABLED(CONFIG_S2I_CONFIRM_IMAGE) && trial && flash_ready && services_ready) {
		LOG_INF("Trial image: waiting up to %d s for the Hub before keeping it", TRIAL_HUB_WAIT_MS / 1000);
		for (int64_t until = k_uptime_get() + TRIAL_HUB_WAIT_MS; !s2i_transport_keep_asked() && k_uptime_get() < until;) {
			watchdog_feed();
			k_sleep(K_SECONDS(1));
		}
		reached = s2i_transport_keep_asked();
	}
#endif
	bool kept = false;
	if (IS_ENABLED(CONFIG_S2I_CONFIRM_IMAGE) && flash_ready && services_ready && reached) {
		/* a confirmation that fails to write is tried again, then the trial goes back rather than running on unkept */
		for (int i = 0; i < CONFIRM_TRIES && !kept; i++) {
			err = boot_write_img_confirmed();
			LOG_INF("Image confirmation result: %d", err);
			kept = err == 0;
			if (!kept) {
				watchdog_feed();
				k_sleep(K_SECONDS(1));
			}
		}
	}
	if (IS_ENABLED(CONFIG_S2I_CONFIRM_IMAGE) && trial && !kept) {
		/* An unhealthy trial that is not hung would feed the watchdog and stay until someone pulled
		 * the power. Restarting now is what makes MCUboot put the old image back. Only a trial
		 * restarts: any other image would come back to itself, and one written over USB onto blank
		 * flash never reads as confirmed, so asking that would restart it for ever. */
		LOG_ERR("Trial image not kept flash=%d services=%d hub=%d; restarting to go back", flash_ready, services_ready, reached);
		LOG_PANIC();
		sys_reboot(SYS_REBOOT_COLD);
	}
	while (true) {
		LOG_INF("Gateway alive uptime_ms=%lld", (long long)k_uptime_get());
		watchdog_feed();
		k_sleep(K_SECONDS(10));
	}
	return 0;
}
