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
 */

#include <stdint.h>

#include <zephyr/device.h>
#include <zephyr/init.h>
#include <zephyr/logging/log.h>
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
