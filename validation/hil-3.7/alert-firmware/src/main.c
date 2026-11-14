#include <zephyr/device.h>
#include <zephyr/drivers/led_strip.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/atomic.h>
#include <zephyr/sys/util.h>
#include <errno.h>
#include <stdio.h>
#include "protocol.h"

#define STRIP_NODE DT_ALIAS(led_strip)
#define SERIAL_NODE DT_CHOSEN(zephyr_console)
#define ALERT_FRAME_COUNT 6
#define ALERT_INTERVAL_MS 500
BUILD_ASSERT(DT_NODE_HAS_COMPAT(SERIAL_NODE, zephyr_cdc_acm_uart),
	     "Command UART must be USB CDC ACM");
BUILD_ASSERT(DT_PROP(STRIP_NODE, chain_length) == NP_LED_COUNT,
	     "Devicetree and protocol LED counts must match");

static const struct device *const strip = DEVICE_DT_GET(STRIP_NODE);
static const struct device *const serial = DEVICE_DT_GET(SERIAL_NODE);
struct queued_command { enum np_command command; atomic_val_t session; };
K_MSGQ_DEFINE(commands, sizeof(struct queued_command), 8, 4);
K_MUTEX_DEFINE(tx_lock);
K_SEM_DEFINE(startup_finished, 0, 1);
static atomic_t session_id;
static int startup_result;

static bool connected(void)
{
	uint32_t dtr = 0;
	return uart_line_ctrl_get(serial, UART_LINE_CTRL_DTR, &dtr) == 0 && dtr != 0;
}

/* Both threads can reply. Serialize whole lines, and stop after a disconnect. */
static void reply(const char *message, atomic_val_t session)
{
	k_mutex_lock(&tx_lock, K_FOREVER);
	if (session == atomic_get(&session_id) && connected()) {
		for (const char *p = message; *p && connected(); ++p) {
			uart_poll_out(serial, (unsigned char)*p);
		}
	}
	k_mutex_unlock(&tx_lock);
}

/* This function is called exclusively from the LED worker thread. */
static int write_frame(enum np_command command)
{
	struct np_pixel frame[NP_LED_COUNT];
	struct led_rgb pixels[NP_LED_COUNT] = {0};
	if (!device_is_ready(strip)) {
		return -ENODEV;
	}
	if (!np_render(command, frame)) {
		return -EINVAL;
	}
	/* led_rgb can include driver scratch bytes: copy channels, never cast. */
	for (size_t i = 0; i < NP_LED_COUNT; ++i) {
		pixels[i].r = frame[i].r;
		pixels[i].g = frame[i].g;
		pixels[i].b = frame[i].b;
	}
	return led_strip_update_rgb(strip, pixels, ARRAY_SIZE(pixels));
}

static int run_alert(void)
{
	const int64_t start_ms = k_uptime_get();

	for (int step = 0; step < ALERT_FRAME_COUNT; ++step) {
		if (step > 0) {
			k_sleep(K_TIMEOUT_ABS_MS(start_ms + step * ALERT_INTERVAL_MS));
		}
		int result = write_frame(step % 2 == 0 ? NP_ZONE_1 : NP_OFF);
		if (result != 0) {
			/* Attempt to clear any red pixels before reporting the first error. */
			write_frame(NP_OFF);
			return result;
		}
	}
	return 0;
}

static void led_worker(void *unused1, void *unused2, void *unused3)
{
	ARG_UNUSED(unused1);
	ARG_UNUSED(unused2);
	ARG_UNUSED(unused3);
	startup_result = write_frame(NP_OFF);
	k_sem_give(&startup_finished);
	for (;;) {
		struct queued_command item;
		char response[48];
		k_msgq_get(&commands, &item, K_FOREVER);
		if (item.session != atomic_get(&session_id) || !connected()) {
			continue;
		}
		int result = item.command == NP_ALERT ? run_alert() : write_frame(item.command);
		if (result == 0) {
			snprintf(response, sizeof(response), "ACK %s\r\n",
				 np_command_name(item.command));
		} else {
			snprintf(response, sizeof(response), "ERR LED %s %d\r\n",
				 np_command_name(item.command), result);
		}
		reply(response, item.session);
	}
}
K_THREAD_DEFINE(led_thread, 1536, led_worker, NULL, NULL, NULL, 5, 0, 0);

int main(void)
{
	struct np_line_reader reader;
	bool was_connected = false;
	np_line_reset(&reader);
	k_sem_take(&startup_finished, K_FOREVER);
	if (!device_is_ready(serial)) {
		return -ENODEV;
	}
	/* New-stack CDC needs RX enabled to queue the first USB OUT transfer.
	 * poll_in only drains its ring buffer; keep main as the sole consumer.
	 * No IRQ callback is registered, and no callback reads the FIFO.
	 */
	uart_irq_rx_enable(serial);
	for (;;) {
		bool is_connected = connected();
		if (is_connected != was_connected) {
			/* Invalidate pending commands and partial lines between sessions. */
			atomic_inc(&session_id);
			k_msgq_purge(&commands);
			np_line_reset(&reader);
			was_connected = is_connected;
			if (is_connected) {
				char response[80];
				if (startup_result == 0) {
					reply("READY commands=1,2,3,4,OFF,ALERT\r\n",
					      atomic_get(&session_id));
				} else {
					snprintf(response, sizeof(response), "ERR STARTUP LED %d\r\n",
						 startup_result);
					reply(response, atomic_get(&session_id));
				}
			}
		}
		unsigned char byte;
		if (!is_connected) {
			/* Discard bytes while closed; never execute them at the next open. */
			while (uart_poll_in(serial, &byte) == 0) { }
			k_sleep(K_MSEC(10));
			continue;
		}
		/* Bound each receive batch so DTR is rechecked even during a flood. */
		for (unsigned int n = 0; n < 64 && connected() &&
		     uart_poll_in(serial, &byte) == 0; ++n) {
			enum np_command command;
			enum np_line_event event = np_line_feed(&reader, byte, &command);
			atomic_val_t session = atomic_get(&session_id);
			if (event == NP_LINE_COMMAND) {
				struct queued_command item = {command, session};
				if (k_msgq_put(&commands, &item, K_NO_WAIT) != 0) {
					reply("ERR BUSY\r\n", session);
				}
			} else if (event == NP_LINE_INVALID) {
				reply("ERR COMMAND\r\n", session);
			} else if (event == NP_LINE_TOO_LONG) {
				reply("ERR LINE_TOO_LONG\r\n", session);
			}
		}
		k_sleep(K_MSEC(1));
	}
}
