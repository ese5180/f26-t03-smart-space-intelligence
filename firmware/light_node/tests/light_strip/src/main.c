#include <string.h>
#include <zephyr/ztest.h>

#include "light_strip.h"

#define N 8

/* Fake strip: records the last update and, like real WS2812 drivers, may
 * overwrite the buffer it was given.
 */
static struct led_rgb sent[32];
static size_t sent_len;
static int updates;
static int fail_with;

static int fake_update_rgb(const struct device *dev, struct led_rgb *pixels, size_t num_pixels)
{
	ARG_UNUSED(dev);
	if (fail_with) {
		return fail_with;
	}
	memcpy(sent, pixels, num_pixels * sizeof(pixels[0]));
	sent_len = num_pixels;
	updates++;
	memset(pixels, 0x5a, num_pixels * sizeof(pixels[0]));
	return 0;
}

static size_t fake_length(const struct device *dev)
{
	ARG_UNUSED(dev);
	return ARRAY_SIZE(sent);
}

static const struct led_strip_driver_api fake_api = {
	.update_rgb = fake_update_rgb,
	.length = fake_length,
};

DEVICE_DEFINE(fake_strip, "fake_strip", NULL, NULL, NULL, NULL, POST_KERNEL, 0, &fake_api);

/* A strip whose hardware failed to initialise is never ready. */
static int broken_init(const struct device *dev)
{
	ARG_UNUSED(dev);
	return -EIO;
}

DEVICE_DEFINE(broken_strip, "broken_strip", broken_init, NULL, NULL, NULL, POST_KERNEL, 0,
	      &fake_api);

static struct led_rgb pixels[N];
static struct light_strip ls;

static bool is_rgb(struct led_rgb p, uint8_t r, uint8_t g, uint8_t b)
{
	return p.r == r && p.g == g && p.b == b;
}

static void init_strip(uint8_t max_level)
{
	zassert_ok(light_strip_init(&ls, DEVICE_GET(fake_strip), pixels, N, max_level));
	updates = 0;
}

static struct s2i_light_command command(uint8_t mask, uint8_t brightness, uint8_t r, uint8_t g,
					uint8_t b)
{
	return (struct s2i_light_command){
		.seq = 1, .segment_mask = mask, .brightness = brightness, .r = r, .g = g, .b = b};
}

static void reset(void *fixture)
{
	ARG_UNUSED(fixture);
	memset(sent, 0xff, sizeof(sent));
	sent_len = 0;
	updates = 0;
	fail_with = 0;
}

ZTEST_SUITE(light_strip, NULL, NULL, reset, NULL, NULL);

ZTEST(light_strip, test_init_turns_every_pixel_off)
{
	memset(pixels, 0xff, sizeof(pixels));
	zassert_ok(light_strip_init(&ls, DEVICE_GET(fake_strip), pixels, N, 255));
	zassert_equal(updates, 1);
	zassert_equal(sent_len, N);
	for (size_t i = 0; i < N; i++) {
		zassert_true(is_rgb(sent[i], 0, 0, 0), "pixel %zu", i);
	}
}

ZTEST(light_strip, test_all_segments_at_full_brightness_show_the_colour)
{
	struct s2i_light_command c = command(0x0f, 100, 10, 20, 30);

	init_strip(255);
	zassert_equal(light_strip_apply(&ls, &c), S2I_LIGHT_OK);
	zassert_equal(updates, 1);
	zassert_equal(sent_len, N);
	for (size_t i = 0; i < N; i++) {
		zassert_true(is_rgb(sent[i], 10, 20, 30), "pixel %zu", i);
	}
}

ZTEST(light_strip, test_only_masked_segments_light_up)
{
	/* N = 8: segment k covers pixels 2k and 2k + 1; mask 0b0101 = segments 0 and 2. */
	static const bool lit[N] = {true, true, false, false, true, true, false, false};
	struct s2i_light_command c = command(0x05, 100, 10, 20, 30);

	init_strip(255);
	zassert_equal(light_strip_apply(&ls, &c), S2I_LIGHT_OK);
	for (size_t i = 0; i < N; i++) {
		if (lit[i]) {
			zassert_true(is_rgb(sent[i], 10, 20, 30), "pixel %zu should be on", i);
		} else {
			zassert_true(is_rgb(sent[i], 0, 0, 0), "pixel %zu should be off", i);
		}
	}
}

ZTEST(light_strip, test_brightness_scales_each_channel_rounding_half_up)
{
	/* 255 * 50% = 127.5 -> 128, 100 * 50% = 50, 0 stays 0. */
	struct s2i_light_command c = command(0x0f, 50, 255, 100, 0);

	init_strip(255);
	zassert_equal(light_strip_apply(&ls, &c), S2I_LIGHT_OK);
	for (size_t i = 0; i < N; i++) {
		zassert_true(is_rgb(sent[i], 128, 50, 0), "pixel %zu = %u,%u,%u", i, sent[i].r,
			     sent[i].g, sent[i].b);
	}
}

ZTEST(light_strip, test_max_level_caps_every_channel)
{
	/* USB power cannot drive a full-white strip: max_level 64 maps 255 to 64. */
	struct s2i_light_command c = command(0x0f, 100, 255, 128, 0);

	init_strip(64);
	zassert_equal(light_strip_apply(&ls, &c), S2I_LIGHT_OK);
	for (size_t i = 0; i < N; i++) {
		zassert_true(is_rgb(sent[i], 64, 32, 0), "pixel %zu", i);
	}
}

ZTEST(light_strip, test_uneven_strip_splits_into_contiguous_segments)
{
	/* The real strip has 30 pixels: pixel i is in segment floor(4i/30), as
	 * light_effect_render and the Hub draw it: 0-7, 8-14, 15-22 and 23-29.
	 * Mask 0b1001 = first and last segment.
	 */
	static struct led_rgb strip30[30];
	struct s2i_light_command c = command(0x09, 100, 10, 20, 30);

	zassert_ok(light_strip_init(&ls, DEVICE_GET(fake_strip), strip30, 30, 255));
	zassert_equal(light_strip_apply(&ls, &c), S2I_LIGHT_OK);
	zassert_equal(sent_len, 30);
	for (size_t i = 0; i < 30; i++) {
		bool lit = i <= 7 || i >= 23;

		zassert_true(lit ? is_rgb(sent[i], 10, 20, 30) : is_rgb(sent[i], 0, 0, 0),
			     "pixel %zu", i);
	}
}

ZTEST(light_strip, test_invalid_commands_leave_the_strip_untouched)
{
	struct s2i_light_command too_bright = command(0x0f, 101, 10, 20, 30);
	struct s2i_light_command bad_mask = command(0x10, 100, 10, 20, 30);

	init_strip(255);
	zassert_equal(light_strip_apply(&ls, &too_bright), S2I_LIGHT_BAD_VALUE);
	zassert_equal(light_strip_apply(&ls, &bad_mask), S2I_LIGHT_BAD_VALUE);
	zassert_equal(updates, 0);
}

ZTEST(light_strip, test_failed_strip_update_reports_busy)
{
	struct s2i_light_command c = command(0x0f, 100, 10, 20, 30);

	init_strip(255);
	fail_with = -EIO;
	zassert_equal(light_strip_apply(&ls, &c), S2I_LIGHT_BUSY);
}

ZTEST(light_strip, test_init_rejects_a_strip_shorter_than_the_segment_count)
{
	zassert_equal(light_strip_init(&ls, DEVICE_GET(fake_strip), pixels, S2I_LIGHT_SEGMENTS - 1,
				       255),
		      -EINVAL);
	zassert_equal(updates, 0);
}

ZTEST(light_strip, test_init_rejects_a_strip_that_is_not_ready)
{
	zassert_equal(light_strip_init(&ls, DEVICE_GET(broken_strip), pixels, N, 255), -ENODEV);
	zassert_equal(updates, 0);
}
