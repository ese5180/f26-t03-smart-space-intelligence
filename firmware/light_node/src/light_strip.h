/*
 * Light strip driver for the S2I light node: turns light commands into pixel
 * colours for a WS2812B strip split into S2I_LIGHT_SEGMENTS segments.
 */

#ifndef LIGHT_STRIP_H_
#define LIGHT_STRIP_H_

#include <stddef.h>
#include <stdint.h>
#include <zephyr/device.h>
#include <zephyr/drivers/led_strip.h>

#include "s2i_ble.h"

struct light_strip {
	const struct device *dev;
	struct led_rgb *pixels; /* scratch buffer; the strip driver may overwrite it */
	size_t num_pixels;
	uint8_t max_level; /* per-channel cap that limits the current draw */
};

/* Turns every pixel off. Returns 0 or a negative errno. */
int light_strip_init(struct light_strip *ls, const struct device *dev, struct led_rgb *pixels,
		     size_t num_pixels, uint8_t max_level);

/* Shows a decoded light command; returns the result code for the ACK. */
enum s2i_light_result light_strip_apply(struct light_strip *ls,
					const struct s2i_light_command *cmd);

#endif /* LIGHT_STRIP_H_ */
