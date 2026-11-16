/*
 * Light effects for the S2I light node: what every pixel shows at a given
 * time into an effect. Pure arithmetic, so a frame depends only on the
 * command and the time, and the node can draw one whenever it likes.
 */

#ifndef LIGHT_EFFECTS_H_
#define LIGHT_EFFECTS_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <zephyr/drivers/led_strip.h>

#include "s2i_ble.h"

#define LIGHT_FRAME_MS 20 /* 50 frames a second while something moves */

/* True if the effect changes with time and needs frames drawn. */
bool light_effect_moves(uint8_t effect);

/* One period of BREATHE, BLINK and TWINKLE, and the pace of the others, in ms. */
uint32_t light_effect_period_ms(uint8_t speed);

/*
 * Fills pixels for elapsed_ms into the effect. spot_q8 is SPOT's centre in
 * 1/256 pixel, so a moving spot can glide; other effects ignore it. Every
 * channel is scaled by the brightness and capped at max_level.
 */
void light_effect_render(const struct s2i_light_effect_command *cmd, uint32_t elapsed_ms,
			 int32_t spot_q8, struct led_rgb *pixels, size_t n, uint8_t max_level);

#endif /* LIGHT_EFFECTS_H_ */
