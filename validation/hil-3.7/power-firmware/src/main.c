#include <errno.h>
#include <string.h>
#include <zephyr/device.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/led_strip.h>
#include <zephyr/irq.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/poweroff.h>

#define STRIP_NODE DT_ALIAS(led_strip)
#define PIXEL_COUNT DT_PROP(STRIP_NODE, chain_length)
#define RED_PIXELS 8
#define RED_VALUE 25
#define INDICATION_TIME_MS 1000
#define RELEASE_DEBOUNCE_MS 20

BUILD_ASSERT(PIXEL_COUNT >= RED_PIXELS);

static const struct gpio_dt_spec button = GPIO_DT_SPEC_GET(DT_ALIAS(standby_button), gpios);
static const struct gpio_dt_spec indicator = GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios);
static const struct device *const strip = DEVICE_DT_GET(STRIP_NODE);

#if !defined(CONFIG_POWEROFF)
K_SEM_DEFINE(button_pressed, 0, 1);
static struct gpio_callback button_callback;

static void on_button_press(const struct device *port, struct gpio_callback *callback,
			    gpio_port_pins_t pins)
{
	ARG_UNUSED(port);
	ARG_UNUSED(callback);
	ARG_UNUSED(pins);
	k_sem_give(&button_pressed);
}
#endif

static int show_indication(void)
{
	struct led_rgb pixels[PIXEL_COUNT] = {0};
	int rc = gpio_pin_set_dt(&indicator, 1);

	if (rc < 0) {
		return rc;
	}

	for (size_t i = 0; i < RED_PIXELS; ++i) {
		pixels[i].r = RED_VALUE;
	}
	rc = led_strip_update_rgb(strip, pixels, ARRAY_SIZE(pixels));
	k_msleep(INDICATION_TIME_MS);
	memset(pixels, 0, sizeof(pixels));
	int clear_rc = led_strip_update_rgb(strip, pixels, ARRAY_SIZE(pixels));
	int led_rc = gpio_pin_set_dt(&indicator, 0);

	return rc < 0 ? rc : (clear_rc < 0 ? clear_rc : led_rc);
}

static int wait_for_release(void)
{
	int released_samples = 0;

	while (released_samples < 2) {
		int active = gpio_pin_get_dt(&button);

		if (active < 0) {
			return active;
		}
		released_samples = active ? 0 : released_samples + 1;
		if (released_samples < 2) {
			k_msleep(RELEASE_DEBOUNCE_MS);
		}
	}
	return 0;
}

static int enter_standby(void)
{
#if defined(CONFIG_POWEROFF)
	/* Keep the active-low sense event available for wake while switching off. */
	unsigned int key = irq_lock();
	int rc = gpio_pin_interrupt_configure_dt(&button, GPIO_INT_LEVEL_ACTIVE);

	if (rc == 0) {
		sys_poweroff();
	}
	irq_unlock(key);
	return rc;
#else
	int rc = gpio_pin_interrupt_configure_dt(&button, GPIO_INT_EDGE_TO_ACTIVE);

	if (rc < 0) {
		return rc;
	}

	/* Also catch a press that began while the input's interrupt was disabled. */
	int active = gpio_pin_get_dt(&button);

	if (active == 0) {
		k_sem_take(&button_pressed, K_FOREVER);
	}
	rc = gpio_pin_interrupt_configure_dt(&button, GPIO_INT_DISABLE);
	k_sem_reset(&button_pressed);
	return active < 0 ? active : rc;
#endif
}

int main(void)
{
	if (!gpio_is_ready_dt(&button) || !gpio_is_ready_dt(&indicator) ||
	    !device_is_ready(strip)) {
		return -ENODEV;
	}
	int rc = gpio_pin_configure_dt(&indicator, GPIO_OUTPUT_INACTIVE);

	if (rc < 0) {
		return rc;
	}
	rc = gpio_pin_configure_dt(&button, GPIO_INPUT);
	if (rc < 0) {
		return rc;
	}

#if !defined(CONFIG_POWEROFF)
	gpio_init_callback(&button_callback, on_button_press, BIT(button.pin));
	rc = gpio_add_callback_dt(&button, &button_callback);
	if (rc < 0) {
		return rc;
	}
#endif

	for (;;) {
		rc = show_indication();
		if (rc < 0) {
			return rc;
		}
		rc = wait_for_release();
		if (rc < 0) {
			return rc;
		}
		rc = enter_standby();
		if (rc < 0) {
			return rc;
		}
	}
}
