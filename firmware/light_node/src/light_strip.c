#include <errno.h>
#include <string.h>

#include "light_strip.h"

int light_strip_init(struct light_strip *ls, const struct device *dev, struct led_rgb *pixels,
		     size_t num_pixels, uint8_t max_level)
{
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
	size_t segment_len = ls->num_pixels / S2I_LIGHT_SEGMENTS;

	for (size_t i = 0; i < ls->num_pixels; i++) {
		size_t segment = i / segment_len;
		bool on = segment < S2I_LIGHT_SEGMENTS && (cmd->segment_mask & BIT(segment));

		ls->pixels[i].r = on ? cmd->r : 0;
		ls->pixels[i].g = on ? cmd->g : 0;
		ls->pixels[i].b = on ? cmd->b : 0;
	}
	led_strip_update_rgb(ls->dev, ls->pixels, ls->num_pixels);
	return S2I_LIGHT_OK;
}
