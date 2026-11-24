#include "radar_ctrl.h"

#include <string.h>
#include <zephyr/device.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/ring_buffer.h>
#include <hal/nrf_gpio.h>
#include <hal/nrf_uarte.h>
#include "rx_gaps.h"

#include "radar_cfg.h"

LOG_MODULE_REGISTER(radar, LOG_LEVEL_INF);

#define RX_CHUNK         256
#define RX_TIMEOUT_US    1000
#define CLI_TIMEOUT      K_MSEC(1500)
/* sensorStop can take seconds while streaming; the data kit allows 4 s. */
#define STOP_TIMEOUT     K_SECONDS(4)
#define STOP_ATTEMPTS    5
/* After a stop the radar CLI is sometimes slow to answer; let it settle. */
#define STOP_SETTLE      K_SECONDS(1)
#define STREAM_STALL_MS  3000
#define RETRY_DELAY      K_SECONDS(2)
#define THREAD_STACK     4096 /* a frame's targets and points sit on it, about 1.2 KB */
#define THREAD_PRIO      5

/* 500000 * 2^32 / 16 MHz, exact; Zephyr only accepts preset rates. */
#define UARTE_BAUDRATE_500K 0x08000000UL

/*
 * XIAO D2 (P0.28) -> radar J9-10 (RADAR_NRST_2, the S2 reset button net with
 * a 10 kOhm pull-up on the radar board). Driven open-drain: released it reads
 * high, pulled low it holds the radar in reset like pressing S2.
 */
#define RADAR_RESET_PIN   28
#define RADAR_RESET_PULSE K_MSEC(50)
#define RADAR_BOOT_TIME   K_MSEC(1500)

static const struct device *const uart = DEVICE_DT_GET(DT_NODELABEL(xiao_serial));
static const struct device *const gpio0 = DEVICE_DT_GET(DT_NODELABEL(gpio0));

static uint8_t rx_bufs[2][RX_CHUNK];
static uint8_t rx_next;
static volatile bool rx_running;
RING_BUF_DECLARE(rx_ring, 8192);
static K_SEM_DEFINE(rx_sem, 0, 1);
static K_SEM_DEFINE(rx_disabled_sem, 0, 1);
static K_SEM_DEFINE(tx_done_sem, 0, 1);
static uint8_t tx_buf[160];

static atomic_t want_running;
static K_SEM_DEFINE(wake_sem, 0, 1);

static struct ti_framer framer;
static radar_targets_cb targets_cb;
static int64_t last_frame_ms;

/* The radar thread's heartbeat (B-016): each turn of its loop and each CLI command; waiting for someone to want the
 * radar it beats not, and is alive */
#define RADAR_HUNG_MS 30000
static atomic_t beat_ms;
static atomic_t waiting_for_wish;
static atomic_t wished_ms;   /* when the radar was last wanted */

static void beat(void)
{
	atomic_set(&beat_ms, (atomic_val_t)k_uptime_get_32());
}

bool radar_ctrl_alive(void)
{
	uint32_t now = k_uptime_get_32();

	if (atomic_get(&waiting_for_wish)) {
		/* waiting is going on, unless the radar was wanted and the thread never woke (Codex's review 18) */
		return !(atomic_get(&want_running) && now - (uint32_t)atomic_get(&wished_ms) >= RADAR_HUNG_MS);
	}
	return now - (uint32_t)atomic_get(&beat_ms) < RADAR_HUNG_MS;
}

static struct k_spinlock stats_lock;
static struct radar_stats stats = {.state = RADAR_UNKNOWN};   /* so even with radar_ctrl_init failed (B-040) */
static atomic_t uart_errors;   /* ring overflows + UART RX errors, as reported */
static atomic_t ring_overflows;
static atomic_t rx_stopped;

/*
 * Where bytes were lost, for the framer to be told there (B-036, rx_gaps.h): ring_in counts the bytes put into the
 * ring, ring_out those taken from it (the radar thread's own).
 */
static atomic_t ring_in;
static uint32_t ring_out;
static struct rx_gaps rx_gaps;
static bool stop_ended_here;   /* the radar thread's: it has asked the driver to end a reception stopped on an error */

static uint32_t ring_take(uint8_t *data, uint32_t size)
{
	uint32_t n = ring_buf_get(&rx_ring, data, size);

	ring_out += n;
	return n;
}
static atomic_t rx_bytes;
static atomic_t rx_events;      /* every byte batch or receive error, counted whatever the state: what silence is told by */
static atomic_t points_peak;    /* most points in one frame since the status last took it */
static atomic_t processing_peak; /* and the radar's longest processing between frames, in us */
static atomic_t sending_peak;    /* and its longest sending of a frame, in us */
/* Errors are only meaningful while streaming; rate probing produces garbage. */
static atomic_t count_errors;

static void set_state(enum radar_state state)
{
	k_spinlock_key_t key = k_spin_lock(&stats_lock);

	stats.state = state;
	k_spin_unlock(&stats_lock, key);
}

static void uart_cb(const struct device *dev, struct uart_event *evt, void *user_data)
{
	ARG_UNUSED(user_data);

	switch (evt->type) {
	case UART_TX_DONE:
	case UART_TX_ABORTED:
		k_sem_give(&tx_done_sem);
		break;
	case UART_RX_RDY: {
		uint32_t len = evt->data.rx.len;
		uint32_t put = ring_buf_put(&rx_ring, evt->data.rx.buf + evt->data.rx.offset, len);

		atomic_add(&ring_in, (atomic_val_t)put);
		atomic_add(&rx_bytes, len);
		atomic_inc(&rx_events);
		if (put < len) {
			/* the thread fell behind: what came after these bytes follows a gap */
			rx_gaps_lost(&rx_gaps, (uint32_t)atomic_get(&ring_in), (uint32_t)atomic_get(&ring_in));
		}
		if (put < len && atomic_get(&count_errors)) {
			atomic_inc(&uart_errors);
			atomic_inc(&ring_overflows);
		}
		k_sem_give(&rx_sem);
		break;
	}
	case UART_RX_BUF_REQUEST:
		uart_rx_buf_rsp(dev, rx_bufs[rx_next], RX_CHUNK);
		rx_next ^= 1;
		break;
	case UART_RX_STOPPED:
		/* an error on the line, somewhere in what this reception still hands over (Codex's review 20C) */
		rx_gaps_stopped(&rx_gaps, (uint32_t)atomic_get(&ring_in), k_uptime_get());
		atomic_inc(&rx_events);   /* bytes at another rate come as errors: not silence */
		if (atomic_get(&count_errors)) {
			atomic_inc(&uart_errors);
			atomic_inc(&rx_stopped);
		}
		break;
	case UART_RX_DISABLED:
		rx_gaps_disabled(&rx_gaps, (uint32_t)atomic_get(&ring_in));   /* and it ends here */
		rx_running = false;
		k_sem_give(&rx_disabled_sem);
		/* and the thread wakes to start it again now, not when its 100 ms wait is up: some 5 kB, a frame or two,
		 * came and went meanwhile (review C6-08, B-088) */
		k_sem_give(&rx_sem);
		break;
	default:
		break;
	}
}

static int rx_start(void)
{
	int err;

	rx_next = 1;
	k_sem_reset(&rx_disabled_sem);
	/* running before it is enabled: an error at once ends it from the interrupt, and set after, the flag said running
	 * over a reception already ended, until the radar was reset 3 s on (review C6-08, B-088) */
	rx_running = true;
	err = uart_rx_enable(uart, rx_bufs[0], RX_CHUNK, RX_TIMEOUT_US);
	if (err != 0) {
		rx_running = false;
	}
	return err;
}

/* Whether reception has ended: false when the driver had not said so within 100 ms, and its interrupt may still be
 * writing into the ring (review C6-08, B-088: the ring was emptied under it all the same). */
static bool rx_stop(void)
{
	bool ended = true;

	if (rx_running && uart_rx_disable(uart) == 0) {
		ended = k_sem_take(&rx_disabled_sem, K_MSEC(100)) == 0;
	}
	if (ended) {
		rx_running = false;
	}
	return ended;
}

static int set_baud(uint32_t baud)
{
	struct uart_config cfg;
	int err;

	if (!rx_stop()) {
		return -EBUSY;   /* tried again with the next start; the ring is left to the interrupt meanwhile */
	}
	err = uart_config_get(uart, &cfg);
	if (err) {
		return err;
	}
	cfg.baudrate = (baud == RADAR_STREAM_BAUD) ? RADAR_BOOT_BAUD : baud;
	err = uart_configure(uart, &cfg);
	if (err) {
		return err;
	}
	if (baud == RADAR_STREAM_BAUD) {
		nrf_uarte_baudrate_set(NRF_UARTE0, (nrf_uarte_baudrate_t)UARTE_BAUDRATE_500K);
	}
	ring_buf_reset(&rx_ring);
	ring_out = (uint32_t)atomic_get(&ring_in);   /* nothing left to take, nor any gap in it */
	rx_gaps_reset(&rx_gaps);
	err = rx_start();
	if (err == 0) {
		k_spinlock_key_t key = k_spin_lock(&stats_lock);

		stats.baud = baud;
		k_spin_unlock(&stats_lock, key);
	}
	return err;
}

/* The radar CLI accepts an atomic line; per-character writes lose characters. */
static int uart_write_line(const char *line)
{
	size_t len = strlen(line);

	if (len + 1 > sizeof(tx_buf)) {
		return -EINVAL;
	}
	memcpy(tx_buf, line, len);
	tx_buf[len] = '\n';
	k_sem_reset(&tx_done_sem);
	int err = uart_tx(uart, tx_buf, len + 1, SYS_FOREVER_US);

	if (err) {
		return err;
	}
	return k_sem_take(&tx_done_sem, K_MSEC(500));
}

static void rx_drain(void)
{
	uint8_t scratch[64];

	while (ring_take(scratch, sizeof(scratch)) > 0) {
	}
}

/*
 * Wait for "Done" (or an error) followed by the prompt. Only printable bytes
 * are kept, so CLI replies are found even when mixed with streamed frames.
 */
static int cli_wait(k_timeout_t timeout)
{
	char text[512];
	size_t used = 0;
	k_timepoint_t end = sys_timepoint_calc(timeout);

	text[0] = '\0';
	while (!sys_timepoint_expired(end)) {
		uint8_t chunk[64];
		uint32_t n = ring_take(chunk, sizeof(chunk));

		if (n == 0) {
			k_sem_take(&rx_sem, K_MSEC(20));
			continue;
		}
		for (uint32_t i = 0; i < n; i++) {
			if (chunk[i] < 0x20 || chunk[i] > 0x7e) {
				continue;
			}
			if (used == sizeof(text) - 1) {
				memmove(text, text + sizeof(text) / 2, sizeof(text) / 2);
				used -= sizeof(text) / 2;
			}
			text[used++] = (char)chunk[i];
			text[used] = '\0';
		}
		if (strstr(text, "mmwDemo:/>") == NULL) {
			continue;
		}
		if (strstr(text, "Error") || strstr(text, "not recognized")) {
			return -EIO;
		}
		if (strstr(text, "Done")) {
			return 0;
		}
	}
	/* Show what the radar did say, to tell a lost command from a slow reply. */
	LOG_WRN("CLI timeout, last text: %s", text + (used > 120 ? used - 120 : 0));
	return -ETIMEDOUT;
}

static int cli_cmd(const char *line, k_timeout_t timeout)
{
	beat();
	int err = uart_write_line("");

	if (err) {
		return err;
	}
	k_sleep(K_MSEC(100));
	rx_drain();
	err = uart_write_line(line);
	if (err) {
		return err;
	}
	err = cli_wait(timeout);
	if (err) {
		LOG_WRN("CLI '%s' failed: %d", line, err);
	}
	return err;
}

/*
 * Reset the radar through J9-10. The TI CLI sometimes stops answering after
 * sensorStop or an XIAO restart and then only a reset (S2) recovers it, so
 * every start and stop goes through a reset when the wire is fitted.
 */
/*
 * A booted radar drives its UART TX (J8-5 -> D7) high when idle. With D7
 * briefly pulled down, high means "radar UART alive and wired"; low means the
 * radar is held in reset, has not booted, or J8-5 is not connected. Only valid
 * while reception is stopped.
 */
static int radar_tx_line_high(void)
{
	uint32_t pin = NRF_GPIO_PIN_MAP(1, 12); /* XIAO D7 */
	nrf_gpio_pin_pull_t saved = nrf_gpio_pin_pull_get(pin);
	int level;

	nrf_gpio_cfg_input(pin, NRF_GPIO_PIN_PULLDOWN);
	k_busy_wait(200);
	level = nrf_gpio_pin_read(pin);
	nrf_gpio_cfg_input(pin, saved);
	return level;
}

/* Reception ended, asked twice: the driver says so within 100 ms, nearly always the first time. */
static bool rx_stop_sure(void)
{
	return rx_stop() || rx_stop();
}

static void radar_hw_reset(void)
{
	/* The TX line is read on the receive pin, only while reception has ended: read with it still on, the pin's
	 * configuration and pull were changed under the UART (Codex's review P2Q, B-088). Not ended, the reset goes on
	 * and the line is not read. */
	bool ended = rx_stop_sure();

	gpio_pin_set_raw(gpio0, RADAR_RESET_PIN, 0);
	k_sleep(RADAR_RESET_PULSE);
	int held = ended ? radar_tx_line_high() : 0;

	gpio_pin_set_raw(gpio0, RADAR_RESET_PIN, 1);
	k_sleep(RADAR_BOOT_TIME);
	if (ended) {
		LOG_INF("radar reset: TX line %s while held, %s after boot",
			held ? "high" : "low", radar_tx_line_high() ? "high" : "low");
	} else {
		LOG_WRN("radar reset; its TX line not read: reception would not end");
	}
}

/*
 * After a reset the radar is at 115200. Without the reset wire it may still
 * be at 500000 (and possibly streaming) from an earlier session; sensorStop
 * is valid in both cases.
 */
static int radar_sync(void)
{
	static const uint32_t rates[] = {RADAR_BOOT_BAUD, RADAR_STREAM_BAUD};

	/* A radar left streaming at 500000 needs the long stop timeout. */
	static const k_timeout_t timeouts[] = {K_MSEC(1000), STOP_TIMEOUT};

	for (size_t i = 0; i < ARRAY_SIZE(rates); i++) {
		if (set_baud(rates[i]) != 0) {
			continue;
		}
		for (int attempt = 0; attempt < 2; attempt++) {
			if (cli_cmd("sensorStop 0", timeouts[i]) == 0) {
				LOG_INF("radar CLI found at %u baud", rates[i]);
				return 0;
			}
		}
	}
	return -EIO;
}

static int radar_switch_to_stream_baud(void)
{
	if (stats.baud == RADAR_STREAM_BAUD) {
		return 0;
	}

	/* The radar echoes at the old rate, then answers at the new rate. */
	int err = uart_write_line("");

	if (err) {
		return err;
	}
	k_sleep(K_MSEC(100));
	err = uart_write_line(RADAR_CFG_BAUD_LINE);
	if (err) {
		return err;
	}
	k_sleep(K_MSEC(5));
	err = set_baud(RADAR_STREAM_BAUD);
	if (err) {
		return err;
	}
	/* The "Done" may be lost while switching; confirm at the new rate. */
	return cli_cmd("sensorStop 0", K_MSEC(1000));
}

static int radar_configure_and_start(void)
{
	radar_hw_reset();

	int err = radar_sync();

	if (err) {
		LOG_ERR("radar CLI not responding");
		return err;
	}
	for (size_t i = 0; i < ARRAY_SIZE(radar_cfg_lines); i++) {
		err = cli_cmd(radar_cfg_lines[i], CLI_TIMEOUT);
		if (err) {
			return err;
		}
	}
	err = radar_switch_to_stream_baud();
	if (err) {
		return err;
	}

	err = uart_write_line("");
	if (err) {
		return err;
	}
	k_sleep(K_MSEC(100));
	rx_drain();
	ti_framer_init(&framer);
	err = uart_write_line(RADAR_CFG_START_LINE);
	if (err) {
		return err;
	}
	last_frame_ms = k_uptime_get();
	atomic_set(&count_errors, 1);
	LOG_INF("radar streaming at %u baud", RADAR_STREAM_BAUD);
	return 0;
}

/*
 * True only if the UART, receiving at the stream's rate the whole window, hears nothing: no bytes and no receive errors.
 * A radar the reset reached is quiet at either rate; one it did not reach still streams at 500000. It listened with
 * reception off (radar_hw_reset stops it), so the count could not move and a radar still sending was called stopped
 * (Codex's review 8, B-040).
 */
static bool stream_silent(k_timeout_t window)
{
	if (set_baud(RADAR_STREAM_BAUD) != 0 || !rx_running) {
		return false;
	}
	k_sleep(K_MSEC(20));
	rx_drain();

	atomic_val_t before = atomic_get(&rx_events);

	k_sleep(window);
	bool quiet = rx_running && atomic_get(&rx_events) == before;

	rx_drain();
	return quiet;
}

/*
 * Stopped only on the radar's own word: its CLI answering sensorStop (radar_sync: the prompt back, no error) at either
 * rate, and then quiet at the stream's rate. Quiet alone also comes from a broken or idle receive line, and the radar
 * may still be measuring with its reset wire off: that was called stopped (Codex's review 9, B-040). With no answer
 * the state stays error or unknown, and the Hub says it cannot confirm the radar has stopped.
 */
static int radar_stop(void)
{
	atomic_set(&count_errors, 0);

	/* A reset stops the sensor at once and leaves it idle at 115200, when the wire is fitted. */
	radar_hw_reset();
	for (int attempt = 0; attempt < STOP_ATTEMPTS; attempt++) {
		int err = radar_sync();

		if (err == 0 && stream_silent(K_MSEC(500))) {
			/* The radar is stopped: it said so and has gone quiet. Reception asked to end too, and its end is the
			 * next start's to wait for (set_baud): not ended, it is said and counted, not taken for the radar still
			 * going (Codex's review P2Q, B-088) */
			if (!rx_stop_sure()) {
				atomic_inc(&uart_errors);
				LOG_WRN("radar stopped, but reception would not end");
			}
			return 0;
		}
		LOG_WRN("radar stop not confirmed (%s)", err ? "no answer to sensorStop" : "still sending after it");
		k_sleep(K_MSEC(200));
	}
	(void)rx_stop_sure();
	return -EIO;
}

/* Raise a peak to this value if it is higher; the status thread takes it at any moment. */
static void raise_peak(atomic_t *peak, atomic_val_t value)
{
	atomic_val_t now = atomic_get(peak);

	while (value > now && !atomic_cas(peak, now, value)) {
		now = atomic_get(peak);
	}
}

static void on_frame(const uint8_t *frame, size_t len, void *user)
{
	ARG_UNUSED(user);
	struct ti_targets targets;
	int err = ti_frame_parse_targets(frame, len, &targets);
	k_spinlock_key_t key = k_spin_lock(&stats_lock);

	stats.rx_frames++;
	if (err) {
		stats.parse_errors++;
	} else {
		stats.range_errors += targets.range_errors;
	}
	k_spin_unlock(&stats_lock, key);

	if (err == 0) {
		raise_peak(&points_peak, targets.n_points);
		raise_peak(&processing_peak, (atomic_val_t)MIN(targets.processing_us, INT32_MAX));
		raise_peak(&sending_peak, (atomic_val_t)MIN(targets.sending_us, INT32_MAX));
	}

	if (err == 0) {
		/* only a frame read: frames that would not parse kept the stream "alive", and a radar sending only
		 * those was never configured again (review of 11/23, B-133) */
		last_frame_ms = k_uptime_get();
	}
	if (err == 0 && targets_cb != NULL) {
		targets_cb(&targets);
	}
}

static void pump_stream(void)
{
	uint8_t chunk[256];
	uint32_t n;

	if (!rx_running) {
		rx_start();
	}
	k_sem_take(&rx_sem, K_MSEC(100));
	if (!rx_gaps_stop_overdue(&rx_gaps, k_uptime_get())) {
		stop_ended_here = false;
	} else if (!stop_ended_here) {
		/* stopped on an error and not ended by the driver: ended here, and only its end lets the framer read on
		 * (Codex's review 21B). Not receiving at all, nothing more of it can come */
		stop_ended_here = true;
		if (uart_rx_disable(uart) == -EFAULT) {
			rx_gaps_disabled(&rx_gaps, (uint32_t)atomic_get(&ring_in));
			rx_running = false;
		}
	}
	while (true) {
		/* none past where a reception stopped on an error until what it hands over has ended (Codex's review 20C) */
		uint32_t want = rx_gaps_readable(&rx_gaps, ring_out, sizeof(chunk), (uint32_t)atomic_get(&ring_in));

		if (want == 0 || (n = ring_take(chunk, want)) == 0) {
			break;
		}
		rx_gaps_feed(&rx_gaps, &framer, chunk, n, ring_out - n, on_frame, NULL);
	}

	k_spinlock_key_t key = k_spin_lock(&stats_lock);

	stats.resync_bytes = framer.resync_bytes;
	k_spin_unlock(&stats_lock, key);
}

static void radar_thread(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);

	enum radar_state state = RADAR_IDLE;
	/* Whether the radar has been seen to stop since this thread began or last started it: idle is said only then */
	bool stopped_seen = false;

	while (true) {
		beat();
		bool want = atomic_get(&want_running) != 0;

		switch (state) {
		case RADAR_IDLE:
		case RADAR_ERROR:
			atomic_set(&count_errors, 0);
			if (!want && (state == RADAR_ERROR || !stopped_seen)) {
				/* A radar that stalled or failed to start may still be sending, and so may one this XIAO restarted
				 * away from: idle is said only once it is quiet, as from streaming, since the Hub takes idle for the
				 * radar stopped (review of 11/23 and Codex's review 8, B-040). Until then: error, or unknown. */
				if (radar_stop() != 0) {
					LOG_ERR("radar stop not confirmed, retrying");
					k_sem_take(&wake_sem, RETRY_DELAY);
					break;
				}
				stopped_seen = true;
			}
			if (!want) {
				/* Nobody drains the ring while idle, so stop receiving. */
				rx_stop();
				state = RADAR_IDLE;
				set_state(state);
				atomic_set(&waiting_for_wish, 1);
				k_sem_take(&wake_sem, K_FOREVER);
				beat();
				atomic_set(&waiting_for_wish, 0);
				break;
			}
			stopped_seen = false;
			set_state(RADAR_CONFIGURING);
			if (radar_configure_and_start() == 0) {
				state = RADAR_STREAMING;
			} else {
				state = RADAR_ERROR;
				k_sem_take(&wake_sem, RETRY_DELAY);
			}
			set_state(state);
			break;

		case RADAR_STREAMING:
			if (!want) {
				if (radar_stop() == 0) {
					LOG_INF("radar stopped");
					stopped_seen = true;
					k_sleep(STOP_SETTLE);
					state = RADAR_IDLE;
					set_state(state);
				} else {
					/* Stay here and try again; keep draining meanwhile. */
					LOG_ERR("radar stop not confirmed, retrying");
					k_sem_take(&wake_sem, RETRY_DELAY);
				}
				break;
			}
			pump_stream();
			if (k_uptime_get() - last_frame_ms > STREAM_STALL_MS) {
				LOG_WRN("no radar frame for %d ms, reconfiguring", STREAM_STALL_MS);
				state = RADAR_ERROR;
				set_state(state);
			}
			break;

		default:
			state = RADAR_ERROR;
			break;
		}
	}
}

K_THREAD_STACK_DEFINE(radar_stack, THREAD_STACK);
static struct k_thread radar_thread_data;

int radar_ctrl_init(radar_targets_cb cb)
{
	if (!device_is_ready(uart)) {
		return -ENODEV;
	}
	targets_cb = cb;
	stats.baud = RADAR_BOOT_BAUD;

	/* Released (high impedance) until a reset is needed. */
	int err = gpio_pin_configure(gpio0, RADAR_RESET_PIN, GPIO_OUTPUT_HIGH | GPIO_OPEN_DRAIN);

	if (err) {
		return err;
	}
	err = uart_callback_set(uart, uart_cb, NULL);

	if (err) {
		return err;
	}
	k_thread_create(&radar_thread_data, radar_stack, K_THREAD_STACK_SIZEOF(radar_stack),
			radar_thread, NULL, NULL, NULL, THREAD_PRIO, 0, K_NO_WAIT);
	k_thread_name_set(&radar_thread_data, "radar");
	return 0;
}

void radar_ctrl_start(void)
{
	atomic_set(&wished_ms, (atomic_val_t)k_uptime_get_32());
	atomic_set(&want_running, 1);
	k_sem_give(&wake_sem);
}

void radar_ctrl_stop(void)
{
	atomic_set(&want_running, 0);
	k_sem_give(&wake_sem);
}

void radar_ctrl_get_stats(struct radar_stats *out)
{
	k_spinlock_key_t key = k_spin_lock(&stats_lock);

	*out = stats;
	k_spin_unlock(&stats_lock, key);
	out->uart_errors = (uint32_t)atomic_get(&uart_errors);
	out->rx_bytes = (uint32_t)atomic_get(&rx_bytes);
	out->ring_overflows = (uint32_t)atomic_get(&ring_overflows);
	out->rx_stopped = (uint32_t)atomic_get(&rx_stopped);
	out->baud_reg = NRF_UARTE0->BAUDRATE;
}

uint16_t radar_ctrl_take_points_peak(bool start_again)
{
	return (uint16_t)(start_again ? atomic_clear(&points_peak) : atomic_get(&points_peak));
}

void radar_ctrl_take_timing(uint32_t *processing_us, uint32_t *sending_us, bool start_again)
{
	*processing_us = (uint32_t)(start_again ? atomic_clear(&processing_peak) : atomic_get(&processing_peak));
	*sending_us = (uint32_t)(start_again ? atomic_clear(&sending_peak) : atomic_get(&sending_peak));
}
