#include <errno.h>
#include <string.h>

#include "light_strip.h"

/* channel * brightness% * max_level / 255, rounded half up. */
static uint8_t scale(uint8_t channel, uint8_t brightness, uint8_t max_level)
{
	const uint32_t full = S2I_LIGHT_MAX_BRIGHTNESS * UINT8_MAX;

	return ((uint32_t)channel * brightness * max_level + full / 2) / full;
}

int light_strip_init(struct light_strip *ls, const struct device *dev, struct led_rgb *pixels,
		     size_t num_pixels, uint8_t max_level)
{
	if (num_pixels < S2I_LIGHT_SEGMENTS) {
		return -EINVAL;
	}
	if (!device_is_ready(dev)) {
		return -ENODEV;
	}

	ls->dev = dev;
	ls->pixels = pixels;
	ls->num_pixels = num_pixels;
	ls->max_level = max_level;

	memset(pixels, 0, num_pixels * sizeof(pixels[0]));
	return led_strip_update_rgb(dev, pixels, num_pixels);
}

enum s2i_light_result light_strip_apply(struct light_strip *ls,
					const struct s2i_light_command *cmd)
{
	if ((cmd->segment_mask & ~BIT_MASK(S2I_LIGHT_SEGMENTS)) ||
	    cmd->brightness > S2I_LIGHT_MAX_BRIGHTNESS) {
		return S2I_LIGHT_BAD_VALUE;
	}

	/* Segment k covers [k * n / 4, (k + 1) * n / 4), so every pixel is in one segment. */
	for (size_t k = 0; k < S2I_LIGHT_SEGMENTS; k++) {
		size_t start = k * ls->num_pixels / S2I_LIGHT_SEGMENTS;
		size_t end = (k + 1) * ls->num_pixels / S2I_LIGHT_SEGMENTS;
		bool on = cmd->segment_mask & BIT(k);

		for (size_t i = start; i < end; i++) {
			ls->pixels[i].r = on ? scale(cmd->r, cmd->brightness, ls->max_level) : 0;
			ls->pixels[i].g = on ? scale(cmd->g, cmd->brightness, ls->max_level) : 0;
			ls->pixels[i].b = on ? scale(cmd->b, cmd->brightness, ls->max_level) : 0;
		}
	}
	if (led_strip_update_rgb(ls->dev, ls->pixels, ls->num_pixels) != 0) {
		return S2I_LIGHT_BUSY;
	}
	return S2I_LIGHT_OK;
}
