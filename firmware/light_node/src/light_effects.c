#include "light_effects.h"

#include <zephyr/sys/util.h>

#define WHEEL       1536 /* six ramps of 256 around the colour wheel */
#define FULL        255
#define CHASE_TAIL  4

bool light_effect_moves(uint8_t effect)
{
	return effect != S2I_EFFECT_STATIC && effect != S2I_EFFECT_SPOT;
}

/* About 4 s at speed 0 down to under half a second at 255. */
uint32_t light_effect_period_ms(uint8_t speed)
{
	return 4000 - (uint32_t)speed * 14;
}

/* 0..FULL..0 over one period, eased at both ends so a breath has no corners. */
static uint8_t swell(uint32_t phase, uint32_t period)
{
	uint32_t half = period / 2;
	uint32_t x = phase < half ? phase * FULL / half : (period - phase) * FULL / half; /* 0..255 */

	x = MIN(x, FULL);
	return (uint8_t)(x * x * (3 * FULL - 2 * x) / (FULL * FULL)); /* smoothstep */
}

static void wheel(uint32_t hue, uint8_t *r, uint8_t *g, uint8_t *b)
{
	uint8_t x = hue % 256;

	switch ((hue % WHEEL) / 256) {
	case 0: *r = FULL; *g = x; *b = 0; break;
	case 1: *r = FULL - x; *g = FULL; *b = 0; break;
	case 2: *r = 0; *g = FULL; *b = x; break;
	case 3: *r = 0; *g = FULL - x; *b = FULL; break;
	case 4: *r = x; *g = 0; *b = FULL; break;
	default: *r = FULL; *g = 0; *b = FULL - x; break;
	}
}

/* A pixel's own number for TWINKLE, the same every frame. */
static uint32_t hash(uint32_t i)
{
	i ^= i >> 16;
	i *= 0x7feb352dU;
	i ^= i >> 15;
	i *= 0x846ca68bU;
	return i ^ (i >> 16);
}

/* colour * intensity/255 * brightness% * max_level/255, rounded. */
static uint8_t level(uint8_t channel, uint8_t intensity, uint8_t brightness, uint8_t max_level)
{
	uint64_t full = (uint64_t)FULL * S2I_LIGHT_MAX_BRIGHTNESS * FULL;

	return (uint8_t)(((uint64_t)channel * intensity * brightness * max_level + full / 2) / full);
}

static void set(struct led_rgb *p, uint8_t r, uint8_t g, uint8_t b, uint8_t intensity,
		const struct s2i_light_effect_command *cmd, uint8_t max_level)
{
	p->r = level(r, intensity, cmd->brightness, max_level);
	p->g = level(g, intensity, cmd->brightness, max_level);
	p->b = level(b, intensity, cmd->brightness, max_level);
}

void light_effect_render(const struct s2i_light_effect_command *cmd, uint32_t elapsed_ms,
			 int32_t spot_q8, struct led_rgb *pixels, size_t n, uint8_t max_level)
{
	uint32_t period = light_effect_period_ms(cmd->speed);
	uint32_t phase = elapsed_ms % period;
	bool backwards = cmd->param & 1;
	/* CHASE moves this many pixels a second: 4 at speed 0, 46 at 255. */
	uint32_t pace = 4 + cmd->speed / 6;
	uint32_t head = (uint32_t)((uint64_t)elapsed_ms * pace / 1000 % n);
	uint32_t tail = (cmd->param >> 1) ? (cmd->param >> 1) : CHASE_TAIL;
	bool second = cmd->r2 || cmd->g2 || cmd->b2;

	for (size_t i = 0; i < n; i++) {
		struct led_rgb *p = &pixels[i];
		size_t segment = i * S2I_LIGHT_SEGMENTS / n;
		uint8_t r, g, b;

		*p = (struct led_rgb){0};
		if (!(cmd->segment_mask & BIT(segment)) || cmd->brightness == 0) {
			continue;
		}
		switch (cmd->effect) {
		case S2I_EFFECT_BREATHE: {
			/* With a second colour, every other breath is in it. */
			bool other = second && (elapsed_ms / period) % 2;

			set(p, other ? cmd->r2 : cmd->r, other ? cmd->g2 : cmd->g, other ? cmd->b2 : cmd->b,
			    swell(phase, period), cmd, max_level);
			break;
		}
		case S2I_EFFECT_BLINK:
			if (phase < period / 2) {
				set(p, cmd->r, cmd->g, cmd->b, FULL, cmd, max_level);
			} else {
				set(p, cmd->r2, cmd->g2, cmd->b2, FULL, cmd, max_level);
			}
			break;
		case S2I_EFFECT_SPECTRUM:
			wheel((uint64_t)elapsed_ms * WHEEL / (3 * period), &r, &g, &b);
			set(p, r, g, b, FULL, cmd, max_level);
			break;
		case S2I_EFFECT_WAVE: {
			/* One rainbow along the whole strip, moving one strip length every two periods. */
			uint32_t shift = (uint64_t)elapsed_ms * WHEEL / (2 * period) % WHEEL;
			uint32_t along = i * WHEEL / n;

			wheel(backwards ? along + shift : along + WHEEL - shift, &r, &g, &b);
			set(p, r, g, b, FULL, cmd, max_level);
			break;
		}
		case S2I_EFFECT_CHASE: {
			uint32_t at = backwards ? (uint32_t)(n - 1 - i) : (uint32_t)i;
			uint32_t behind = (head + n - at) % n;

			if (behind <= tail) {
				set(p, cmd->r, cmd->g, cmd->b, FULL * (tail + 1 - behind) / (tail + 1), cmd, max_level);
			} else {
				set(p, cmd->r2, cmd->g2, cmd->b2, FULL, cmd, max_level);
			}
			break;
		}
		case S2I_EFFECT_TWINKLE: {
			/* Each pixel shines for a third of its own period, which is one to two periods long. */
			uint32_t h = hash(i + 1);
			uint32_t own = period + period * (h % 256) / 256;
			uint32_t at = (elapsed_ms + h % own) % own;

			if (at < own / 3) {
				set(p, cmd->r, cmd->g, cmd->b, swell(at, own / 3), cmd, max_level);
			}
			break;
		}
		case S2I_EFFECT_SPOT: {
			/* speed is the half width in 255ths of the strip, at least one pixel; the edge falls off linearly. */
			int32_t half = MAX(256, (int32_t)cmd->speed * (int32_t)(n - 1) * 256 / 255);
			int32_t away = (int32_t)i * 256 - spot_q8;

			away = away < 0 ? -away : away;
			if (away < half + 256) {
				set(p, cmd->r, cmd->g, cmd->b, (uint8_t)(FULL * (half + 256 - away) / (half + 256)), cmd,
				    max_level);
			}
			break;
		}
		default: /* STATIC */
			set(p, cmd->r, cmd->g, cmd->b, FULL, cmd, max_level);
			break;
		}
	}
}
