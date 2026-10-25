#include <errno.h>

#include "light_strip.h"

int light_strip_init(struct light_strip *ls, const struct device *dev, struct led_rgb *pixels,
		     size_t num_pixels, uint8_t max_level)
{
	ARG_UNUSED(ls);
	ARG_UNUSED(dev);
	ARG_UNUSED(pixels);
	ARG_UNUSED(num_pixels);
	ARG_UNUSED(max_level);
	return -ENOSYS;
}
