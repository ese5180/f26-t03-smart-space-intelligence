/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * USB device setup, from weiye's xiao_audio_node (itself adapted from Zephyr's
 * subsys/usb/device_next/app/cdc_acm_serial.c). The board's own helper only
 * registers one CDC-ACM port; this registers both in the devicetree:
 *   1. board_cdc_acm_uart  "S2I Audio Log"   - the log
 *   2. audio_cdc_acm_uart  "S2I Audio Link"  - microphone up, speaker down (audio_link.c)
 *
 * Setting either port to 1200 baud reboots into the UF2 bootloader, so the
 * board can be reflashed without pressing reset.
 */

#include <stdint.h>

#include <hal/nrf_power.h>

#include <zephyr/device.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/init.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/reboot.h>
#include <zephyr/usb/usbd.h>

LOG_MODULE_REGISTER(audio_usb, LOG_LEVEL_INF);

/* Zephyr's test VID/PID, as the board's own console uses: for the lab only. */
#define AUDIO_USB_VID 0x2fe3
#define AUDIO_USB_PID 0x0004

USBD_DEVICE_DEFINE(audio_usbd, DEVICE_DT_GET(DT_NODELABEL(zephyr_udc0)), AUDIO_USB_VID, AUDIO_USB_PID);

USBD_DESC_LANG_DEFINE(audio_lang);
USBD_DESC_MANUFACTURER_DEFINE(audio_mfr, "ESE5180 T03");
USBD_DESC_PRODUCT_DEFINE(audio_product, "S2I Audio Node");
/* The chip's own ID as the USB serial number, so the Hub knows this speaker node from any other, on any USB port
 * (11/21: every board one to one). Without it Windows made one up from the port it was plugged into. */
USBD_DESC_SERIAL_NUMBER_DEFINE(audio_serial);
USBD_DESC_CONFIG_DEFINE(audio_fs_cfg_desc, "FS Configuration");

/* Bus powered, 125 mA (units of 2 mA); the amplifier has its own 5 V. */
USBD_CONFIGURATION_DEFINE(audio_fs_config, 0, 125, &audio_fs_cfg_desc);

/* The Adafruit UF2 bootloader Seeed ships stays in USB mode when GPREGRET holds this. */
#define UF2_BOOTLOADER_MAGIC  0x57U
#define BOOTLOADER_TOUCH_BAUD 1200U
#define BOOTLOADER_DELAY_MS   100   /* let SET_LINE_CODING finish before USB goes away */

static void enter_bootloader(struct k_work *work)
{
	ARG_UNUSED(work);
	nrf_power_gpregret_set(NRF_POWER, 0, UF2_BOOTLOADER_MAGIC);
	sys_reboot(SYS_REBOOT_COLD);
}

static K_WORK_DELAYABLE_DEFINE(bootloader_work, enter_bootloader);

/* Whether a computer has set the USB port up since it was plugged in: a charger gives power and nothing else */
static atomic_t host_seen;

bool usb_host_attached(void)
{
	return atomic_get(&host_seen) != 0;
}

static void usb_message(struct usbd_context *const ctx, const struct usbd_msg *const msg)
{
	ARG_UNUSED(ctx);
	uint32_t baud = 0;

	if (msg->type == USBD_MSG_CONFIGURATION) {
		atomic_set(&host_seen, 1);
	} else if (msg->type == USBD_MSG_VBUS_REMOVED) {
		atomic_set(&host_seen, 0);
	}

	if (msg->type == USBD_MSG_CDC_ACM_LINE_CODING &&
	    uart_line_ctrl_get(msg->dev, UART_LINE_CTRL_BAUD_RATE, &baud) == 0 && baud == BOOTLOADER_TOUCH_BAUD) {
		LOG_WRN("1200 baud on %s: rebooting into the UF2 bootloader", msg->dev->name);
		k_work_schedule(&bootloader_work, K_MSEC(BOOTLOADER_DELAY_MS));
	}
}

static int audio_usb_init(void)
{
	int err = usbd_add_descriptor(&audio_usbd, &audio_lang);

	if (!err) {
		err = usbd_add_descriptor(&audio_usbd, &audio_mfr);
	}
	if (!err) {
		err = usbd_add_descriptor(&audio_usbd, &audio_product);
	}
	if (!err) {
		err = usbd_add_descriptor(&audio_usbd, &audio_serial);
	}
	if (!err) {
		err = usbd_add_configuration(&audio_usbd, USBD_SPEED_FS, &audio_fs_config);
	}
	if (!err) {
		err = usbd_register_all_classes(&audio_usbd, USBD_SPEED_FS, 1, NULL);
	}
	if (!err) {
		err = usbd_msg_register_cb(&audio_usbd, usb_message);
	}
	/* CDC-ACM uses interface association descriptors. */
	if (!err) {
		err = usbd_device_set_code_triple(&audio_usbd, USBD_SPEED_FS, USB_BCC_MISCELLANEOUS, 0x02, 0x01);
	}
	if (!err) {
		err = usbd_init(&audio_usbd);
	}
	if (!err) {
		err = usbd_enable(&audio_usbd);
	}
	if (err) {
		LOG_ERR("USB setup failed: %d", err);
	}
	return err;
}

SYS_INIT(audio_usb_init, APPLICATION, CONFIG_APPLICATION_INIT_PRIORITY);
