/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * The audio link, see audio_link.h. The microphone path follows weiye's
 * pcm_stream.c: the capture thread copies each block into a ring before the
 * block goes back to the microphone's slab, and the CDC-ACM callback moves the
 * ring into the USB FIFO. A full ring drops whole frames and counts them; the
 * microphone never waits for USB.
 */

#include "audio_link.h"

#include <string.h>

#include <zephyr/device.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/byteorder.h>
#include <zephyr/sys/crc.h>
#include <zephyr/sys/ring_buffer.h>

#include "ble_audio.h"
#include "fault.h"
#include "speaker.h"

LOG_MODULE_REGISTER(audio_link, LOG_LEVEL_INF);

#define TX_RING_SIZE   (16U * 1024U)
#define HEADER_UP      8U
#define HEADER_DOWN    8U
#define CRC_SIZE       2U
#define MAX_PAYLOAD    4096U

static const struct device *const link_uart = DEVICE_DT_GET(DT_NODELABEL(audio_cdc_acm_uart));

RING_BUF_DECLARE(tx_ring, TX_RING_SIZE);
static struct k_spinlock tx_lock;
static uint16_t mic_seq, status_seq;
static bool mic_gap;
static atomic_t mic_dropped, bad_frames, mic_ok;

/* What the Hub is sending, gathered a byte at a time. */
static uint8_t rx_frame[HEADER_DOWN + MAX_PAYLOAD + CRC_SIZE] __aligned(4);
static size_t rx_have;

static bool host_open(void)
{
	uint32_t dtr = 0;

	return uart_line_ctrl_get(link_uart, UART_LINE_CTRL_DTR, &dtr) == 0 && dtr;
}

/* Puts a whole frame or none of it. */
static bool put_frame(uint8_t sync1, const uint8_t *head, size_t head_len, const uint8_t *body, size_t body_len)
{
	uint8_t sync[2] = {LINK_UP_SYNC0, sync1};
	uint8_t crc_le[CRC_SIZE];
	uint16_t crc = crc16_itu_t(0xFFFFU, head, head_len);

	crc = crc16_itu_t(crc, body, body_len);
	sys_put_le16(crc, crc_le);
	size_t total = sizeof(sync) + head_len + body_len + CRC_SIZE;
	k_spinlock_key_t key = k_spin_lock(&tx_lock);
	bool fits = ring_buf_space_get(&tx_ring) >= total;

	if (fits) {
		ring_buf_put(&tx_ring, sync, sizeof(sync));
		ring_buf_put(&tx_ring, head, head_len);
		ring_buf_put(&tx_ring, body, body_len);
		ring_buf_put(&tx_ring, crc_le, sizeof(crc_le));
	}
	k_spin_unlock(&tx_lock, key);
	uart_irq_tx_enable(link_uart);
	return fits;
}

void audio_link_mic(const int16_t *samples, size_t count, bool playing)
{
	ble_audio_mic(samples, count, playing);
	if (!count || count > UINT16_MAX || !host_open()) {
		return;
	}
	uint8_t head[6];

	sys_put_le16(mic_seq, &head[0]);
	sys_put_le16((uint16_t)count, &head[2]);
	sys_put_le16((mic_gap ? LINK_MIC_GAP : 0) | (playing ? LINK_MIC_PLAYING : 0), &head[4]);
	/* The nRF52840 is little endian: the samples are already in wire order. */
	if (put_frame(LINK_MIC_SYNC1, head, sizeof(head), (const uint8_t *)samples, count * sizeof(int16_t))) {
		mic_seq++;
		mic_gap = false;
	} else {
		atomic_inc(&mic_dropped);
		mic_gap = true;
	}
}

void audio_link_status(void)
{
	bool usb = host_open();

	if (!usb && !ble_audio_connected()) {
		return;
	}
	struct speaker_stats s;
	uint8_t p[LINK_STATUS_LEN];
	uint8_t head[4];

	speaker_stats(&s);
	p[0] = LINK_STATUS_VERSION;
	p[1] = s.state;
	p[2] = s.sound;
	p[3] = s.volume;
	sys_put_le16(s.buffered_ms, &p[4]);
	sys_put_le32(s.underruns, &p[6]);
	sys_put_le32(s.overruns, &p[10]);
	sys_put_le32(s.played, &p[14]);
	sys_put_le32((uint32_t)atomic_get(&mic_dropped), &p[18]);
	sys_put_le32((uint32_t)atomic_get(&bad_frames), &p[22]);
	sys_put_le32((uint32_t)(k_uptime_get() / 1000), &p[26]);
	uint32_t heard, sent;

	ble_audio_counts(&heard, &sent);
	sys_put_le32(heard, &p[30]);
	sys_put_le32(sent, &p[34]);
	const struct fault_info *f = fault_last();

	sys_put_le32(f->reset_cause, &p[38]);
	p[42] = f->count;
	p[43] = f->reason;
	p[44] = 0;
	p[45] = 0;
	sys_put_le32(f->pc, &p[46]);
	sys_put_le32(f->lr, &p[50]);
	memcpy(&p[54], f->thread, sizeof(f->thread));
	p[1] |= (s.ok ? 0x40 : 0) | (atomic_get(&mic_ok) ? 0x80 : 0);
	ble_audio_status(p, sizeof(p));
	if (!usb) {
		return;
	}
	k_spinlock_key_t key = k_spin_lock(&tx_lock);

	sys_put_le16(status_seq++, &head[0]);
	k_spin_unlock(&tx_lock, key);
	sys_put_le16(sizeof(p), &head[2]);
	(void)put_frame(LINK_STATUS_SYNC1, head, sizeof(head), p, sizeof(p));
}

static void status_work_handler(struct k_work *work)
{
	ARG_UNUSED(work);
	audio_link_status();
}

static K_WORK_DEFINE(status_work, status_work_handler);

void audio_link_status_soon(void)
{
	(void)k_work_submit(&status_work);
}

void audio_link_set_mic_ok(bool ok)
{
	atomic_set(&mic_ok, ok);
}

void audio_link_count_bad(void)
{
	atomic_inc(&bad_frames);
}

void audio_link_count_mic_drop(void)
{
	atomic_inc(&mic_dropped);
}

static void command(uint16_t kind, const uint8_t *payload, uint16_t len)
{
	switch (kind) {
	case LINK_PCM:
		speaker_stream((const int16_t *)payload, len / sizeof(int16_t));
		break;
	case LINK_END:
		speaker_stream_end();
		break;
	case LINK_STOP:
		speaker_stop();
		break;
	case LINK_SOUND:
		if (len >= 1) {
			speaker_sound((enum speaker_sound)payload[0], len >= 2 ? payload[1] : 0);
		}
		break;
	case LINK_VOLUME:
		if (len >= 1) {
			speaker_volume(payload[0]);
		}
		break;
	default:
		atomic_inc(&bad_frames);
		break;
	}
}

/* One byte from the Hub. Frames are checked whole; anything that is not one is skipped a byte at a time. */
static void receive(uint8_t byte)
{
	if (rx_have == 0 && byte != LINK_DOWN_SYNC0) {
		return;
	}
	if (rx_have == 1 && byte != LINK_DOWN_SYNC1) {
		rx_have = byte == LINK_DOWN_SYNC0 ? 1 : 0;
		return;
	}
	rx_frame[rx_have++] = byte;
	if (rx_have < HEADER_DOWN) {
		return;
	}
	uint16_t len = sys_get_le16(&rx_frame[4]);

	if (len > MAX_PAYLOAD) {
		atomic_inc(&bad_frames);
		rx_have = 0;
		return;
	}
	if (rx_have < HEADER_DOWN + len + CRC_SIZE) {
		return;
	}
	uint16_t crc = crc16_itu_t(0xFFFFU, &rx_frame[2], HEADER_DOWN - 2 + len);

	if (crc == sys_get_le16(&rx_frame[HEADER_DOWN + len])) {
		command(sys_get_le16(&rx_frame[6]), &rx_frame[HEADER_DOWN], len);
	} else {
		atomic_inc(&bad_frames);
	}
	rx_have = 0;
}

static void link_isr(const struct device *dev, void *user_data)
{
	ARG_UNUSED(user_data);
	while (uart_irq_update(dev) > 0 && uart_irq_is_pending(dev) > 0) {
		if (uart_irq_rx_ready(dev) > 0) {
			uint8_t buf[64];
			int got;

			while ((got = uart_fifo_read(dev, buf, sizeof(buf))) > 0) {
				for (int i = 0; i < got; i++) {
					receive(buf[i]);
				}
			}
		}
		int space = uart_irq_tx_ready(dev);

		if (space <= 0) {
			continue;
		}
		uint8_t *data;
		k_spinlock_key_t key = k_spin_lock(&tx_lock);
		uint32_t len = ring_buf_get_claim(&tx_ring, &data, (uint32_t)space);

		k_spin_unlock(&tx_lock, key);
		if (!len) {
			uart_irq_tx_disable(dev);
			break;
		}
		int sent = uart_fifo_fill(dev, data, (int)len);

		key = k_spin_lock(&tx_lock);
		(void)ring_buf_get_finish(&tx_ring, sent > 0 ? (uint32_t)sent : 0U);
		k_spin_unlock(&tx_lock, key);
		if (sent <= 0) {
			break;
		}
	}
}

int audio_link_init(void)
{
	if (!device_is_ready(link_uart)) {
		LOG_ERR("audio link USB port not ready");
		return -ENODEV;
	}
	int err = uart_irq_callback_user_data_set(link_uart, link_isr, NULL);

	if (err) {
		LOG_ERR("audio link callback failed: %d", err);
		return err;
	}
	uart_irq_rx_enable(link_uart);
	return 0;
}
