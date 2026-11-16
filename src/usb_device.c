/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * USB device setup for the audio node, adapted from Zephyr's
 * subsys/usb/device_next/app/cdc_acm_serial.c and
 * samples/subsys/usb/common/sample_usbd_init.c.
 *
 * The board's automatic CDC-ACM setup only registers the first CDC-ACM
 * instance. This file registers every CDC-ACM node in the devicetree, so the
 * host sees two serial ports:
 *   1. board_cdc_acm_uart  - Zephyr console/log text
 *   2. pcm_cdc_acm_uart    - binary PCM frames for the live waveform viewer
 *
 * It also implements the Arduino-style "1200 baud touch": when the host sets
 * either port to 1200 baud, the app writes the UF2 bootloader's magic value to
 * GPREGRET and soft-resets, so the XIAO-SENSE drive appears without the
 * double-tap on RESET. tools/enter_bootloader.py sends the touch.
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

/*
 * Zephyr Project test VID/PID, same as the board's default CDC-ACM console.
 * Acceptable for lab development only; replace before any distribution.
 */
#define AUDIO_NODE_USB_VID 0x2fe3
#define AUDIO_NODE_USB_PID 0x0004

USBD_DEVICE_DEFINE(audio_usbd, DEVICE_DT_GET(DT_NODELABEL(zephyr_udc0)),
		   AUDIO_NODE_USB_VID, AUDIO_NODE_USB_PID);

USBD_DESC_LANG_DEFINE(audio_lang);
USBD_DESC_MANUFACTURER_DEFINE(audio_mfr, "ESE5180");
USBD_DESC_PRODUCT_DEFINE(audio_product, "XIAO Sense Audio Node");
USBD_DESC_CONFIG_DEFINE(audio_fs_cfg_desc, "FS Configuration");

/* Bus powered from the computer USB port, 125 mA (units of 2 mA). */
USBD_CONFIGURATION_DEFINE(audio_fs_config, 0, 125, &audio_fs_cfg_desc);

/*
 * Adafruit nRF52 UF2 bootloader (preinstalled by Seeed) enters UF2 mass-storage
 * mode when GPREGRET holds 0x57 (DFU_MAGIC_UF2_RESET). GPREGRET survives a soft
 * reset but not a pin reset (nRF52840 PS v1.5, 5.3.6.8 and 5.3.7.16).
 */
#define UF2_BOOTLOADER_MAGIC 0x57U
#define BOOTLOADER_TOUCH_BAUD 1200U
/* Let the host's SET_LINE_CODING request finish before USB disappears. */
#define BOOTLOADER_RESET_DELAY_MS 100

static void enter_bootloader(struct k_work *work)
{
	ARG_UNUSED(work);
	nrf_power_gpregret_set(NRF_POWER, 0, UF2_BOOTLOADER_MAGIC);
	sys_reboot(SYS_REBOOT_COLD); /* NVIC_SystemReset(): a soft reset */
}

static K_WORK_DELAYABLE_DEFINE(bootloader_work, enter_bootloader);

static void audio_usb_msg_cb(struct usbd_context *const ctx, const struct usbd_msg *const msg)
{
	ARG_UNUSED(ctx);

	if (msg->type != USBD_MSG_CDC_ACM_LINE_CODING) {
		return;
	}

	uint32_t baud = 0;

	if (uart_line_ctrl_get(msg->dev, UART_LINE_CTRL_BAUD_RATE, &baud) == 0 &&
	    baud == BOOTLOADER_TOUCH_BAUD) {
		LOG_WRN("1200 baud touch on %s: rebooting into UF2 bootloader", msg->dev->name);
		k_work_schedule(&bootloader_work, K_MSEC(BOOTLOADER_RESET_DELAY_MS));
	}
}

static int audio_usb_init(void)
{
	int err;

	err = usbd_add_descriptor(&audio_usbd, &audio_lang);
	if (err == 0) {
		err = usbd_add_descriptor(&audio_usbd, &audio_mfr);
	}
	if (err == 0) {
		err = usbd_add_descriptor(&audio_usbd, &audio_product);
	}
	if (err) {
		LOG_ERR("USB descriptor setup failed: %d", err);
		return err;
	}

	err = usbd_add_configuration(&audio_usbd, USBD_SPEED_FS, &audio_fs_config);
	if (err) {
		LOG_ERR("USB configuration setup failed: %d", err);
		return err;
	}

	/* Registers cdc_acm_0 (console) and cdc_acm_1 (PCM stream). */
	err = usbd_register_all_classes(&audio_usbd, USBD_SPEED_FS, 1, NULL);
	if (err) {
		LOG_ERR("USB class registration failed: %d", err);
		return err;
	}

	err = usbd_msg_register_cb(&audio_usbd, audio_usb_msg_cb);
	if (err) {
		LOG_ERR("USB message callback setup failed: %d", err);
		return err;
	}

	/* CDC-ACM uses Interface Association Descriptors. */
	err = usbd_device_set_code_triple(&audio_usbd, USBD_SPEED_FS,
					  USB_BCC_MISCELLANEOUS, 0x02, 0x01);
	if (err == 0) {
		err = usbd_init(&audio_usbd);
	}
	if (err == 0) {
		err = usbd_enable(&audio_usbd);
	}
	if (err) {
		LOG_ERR("USB enable failed: %d", err);
	}
	return err;
}

/* Same init level as the board's own CDC-ACM console helper. */
SYS_INIT(audio_usb_init, APPLICATION, CONFIG_APPLICATION_INIT_PRIORITY);
