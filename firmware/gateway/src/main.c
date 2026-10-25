#include <zephyr/app_version.h>
#include <zephyr/device.h>
#include <zephyr/dfu/mcuboot.h>
#include <zephyr/drivers/flash.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/storage/flash_map.h>

LOG_MODULE_REGISTER(s2i_gateway, LOG_LEVEL_INF);

#ifdef CONFIG_S2I_SERVICES
int s2i_services_start(void);
#endif

int main(void)
{
	const struct flash_area *secondary;
	int err = flash_area_open(FIXED_PARTITION_ID(slot1_partition), &secondary);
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

	bool services_ready = true;
#ifdef CONFIG_S2I_SERVICES
	services_ready = s2i_services_start() == 0;
#endif
	k_sleep(K_SECONDS(10));
	if (IS_ENABLED(CONFIG_S2I_CONFIRM_IMAGE) && flash_ready && services_ready) {
		err = boot_write_img_confirmed();
		LOG_INF("Image confirmation result: %d", err);
	}
	while (true) {
		LOG_INF("Gateway alive uptime_ms=%lld", (long long)k_uptime_get());
		k_sleep(K_SECONDS(10));
	}
	return 0;
}
