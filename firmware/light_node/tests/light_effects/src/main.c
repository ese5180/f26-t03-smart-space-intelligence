/*
 * light_effect_render, what the node really draws (main.c): review C6-14, B-136. The strip tests drove
 * light_strip_apply, which nothing in the node calls, with segments split another way.
 */
#include <string.h>
#include <zephyr/ztest.h>

#include "light_effects.h"

static struct led_rgb strip[30];

static struct s2i_light_effect_command steady(uint8_t mask, uint8_t brightness, uint8_t r, uint8_t g, uint8_t b)
{
	return (struct s2i_light_effect_command){.effect = S2I_EFFECT_STATIC, .segment_mask = mask,
						 .brightness = brightness, .r = r, .g = g, .b = b};
}

static bool is_rgb(struct led_rgb p, uint8_t r, uint8_t g, uint8_t b)
{
	return p.r == r && p.g == g && p.b == b;
}

ZTEST(light_effects, test_the_segments_are_the_ones_the_hub_draws)
{
	/* floor(4 i / n), as web/light-effects.js: 30 pixels split 0-7, 8-14, 15-22 and 23-29 */
	struct s2i_light_effect_command c = steady(0x09, 100, 10, 20, 30);

	light_effect_render(&c, 0, 0, strip, 30, 255);
	for (size_t i = 0; i < 30; i++) {
		bool lit = i <= 7 || i >= 23;

		zassert_true(lit ? is_rgb(strip[i], 10, 20, 30) : is_rgb(strip[i], 0, 0, 0), "pixel %zu", i);
	}
	c.segment_mask = 0x06;
	light_effect_render(&c, 0, 0, strip, 30, 255);
	for (size_t i = 0; i < 30; i++) {
		bool lit = i >= 8 && i <= 22;

		zassert_true(lit ? is_rgb(strip[i], 10, 20, 30) : is_rgb(strip[i], 0, 0, 0), "pixel %zu", i);
	}
}

ZTEST(light_effects, test_brightness_and_the_cap_scale_each_channel_rounding)
{
	struct s2i_light_effect_command c = steady(0x0F, 50, 200, 100, 51);

	light_effect_render(&c, 0, 0, strip, 30, 255);
	zassert_true(is_rgb(strip[0], 100, 50, 26), "%u %u %u", strip[0].r, strip[0].g, strip[0].b);
	light_effect_render(&c, 0, 0, strip, 30, 128);   /* 200 * 0.5 * 128 / 255 = 50.2 */
	zassert_true(is_rgb(strip[29], 50, 25, 13), "%u %u %u", strip[29].r, strip[29].g, strip[29].b);
}

ZTEST(light_effects, test_brightness_zero_is_dark_whatever_the_colour)
{
	struct s2i_light_effect_command c = steady(0x0F, 0, 255, 255, 255);

	memset(strip, 0x5a, sizeof(strip));
	light_effect_render(&c, 1234, 0, strip, 30, 255);
	for (size_t i = 0; i < 30; i++) {
		zassert_true(is_rgb(strip[i], 0, 0, 0), "pixel %zu", i);
	}
}

ZTEST(light_effects, test_blink_shows_each_colour_for_half_a_period)
{
	struct s2i_light_effect_command c = steady(0x0F, 100, 255, 0, 0);

	c.effect = S2I_EFFECT_BLINK;
	c.g2 = 255;
	zassert_equal(light_effect_period_ms(0), 4000);
	light_effect_render(&c, 100, 0, strip, 30, 255);
	zassert_true(is_rgb(strip[5], 255, 0, 0));
	light_effect_render(&c, 2100, 0, strip, 30, 255);
	zassert_true(is_rgb(strip[5], 0, 255, 0));
	light_effect_render(&c, 4100, 0, strip, 30, 255);   /* and round again */
	zassert_true(is_rgb(strip[5], 255, 0, 0));
}

ZTEST(light_effects, test_breathe_starts_dark_and_is_full_halfway)
{
	struct s2i_light_effect_command c = steady(0x0F, 100, 0, 0, 255);

	c.effect = S2I_EFFECT_BREATHE;
	light_effect_render(&c, 0, 0, strip, 30, 255);
	zassert_true(is_rgb(strip[0], 0, 0, 0));
	light_effect_render(&c, 2000, 0, strip, 30, 255);
	zassert_true(is_rgb(strip[0], 0, 0, 255), "%u", strip[0].b);
	zassert_true(light_effect_moves(S2I_EFFECT_BREATHE));
	zassert_false(light_effect_moves(S2I_EFFECT_STATIC));
}

ZTEST(light_effects, test_an_uneven_strip_puts_every_pixel_in_one_segment)
{
	struct s2i_light_effect_command c = steady(0x01, 100, 1, 1, 1);

	for (size_t n = 4; n <= 30; n++) {
		size_t lit = 0;

		light_effect_render(&c, 0, 0, strip, n, 255);
		for (size_t i = 0; i < n; i++) {
			lit += is_rgb(strip[i], 1, 1, 1);
		}
		zassert_equal(lit, (n + 3) / 4, "n %zu: %zu lit", n, lit);   /* the first quarter, rounded up */
	}
}

ZTEST_SUITE(light_effects, NULL, NULL, NULL, NULL, NULL);
