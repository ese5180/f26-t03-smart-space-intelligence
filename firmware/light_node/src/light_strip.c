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
	ARG_UNUSED(ls);
	ARG_UNUSED(cmd);
	return S2I_LIGHT_BUSY;
}
