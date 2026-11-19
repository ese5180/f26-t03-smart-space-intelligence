/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Live PCM stream over the second USB CDC-ACM port. See pcm_stream.h for the
 * frame format.
 *
 * Producer: the capture thread copies each PCM block into a ring buffer before
 * the block returns to the DMIC memory slab.
 * Consumer: the CDC-ACM UART IRQ callback (runs in the CDC work queue) moves
 * bytes from the ring buffer into the USB TX FIFO.
 * Host -> device: bytes the host writes to this port go to the RX handler
 * (speaker test commands).
 */

#include <errno.h>

#include <zephyr/device.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/byteorder.h>
#include <zephyr/sys/crc.h>
#include <zephyr/sys/ring_buffer.h>

#include "pcm_stream.h"

LOG_MODULE_REGISTER(pcm_stream, LOG_LEVEL_INF);

/* About five 100 ms frames (3210 B each) of slack for USB/host hiccups. */
#define PCM_RING_SIZE (16U * 1024U)

static const struct device *const pcm_uart = DEVICE_DT_GET(DT_NODELABEL(pcm_cdc_acm_uart));

RING_BUF_DECLARE(pcm_ring, PCM_RING_SIZE);
static struct k_spinlock pcm_lock;
static uint16_t pcm_seq;
static bool pcm_gap;
static atomic_t pcm_dropped;
static pcm_stream_rx_handler_t pcm_rx_handler;

static void pcm_uart_isr(const struct device *dev, void *user_data)
{
	ARG_UNUSED(user_data);

	for (;;) {
		uart_irq_update(dev);
		if (uart_irq_is_pending(dev) <= 0) {
			break;
		}

		if (uart_irq_rx_ready(dev) > 0) {
			/* Host commands are single bytes; see pcm_stream_set_rx_handler(). */
			uint8_t scratch[16];
			int got;

			while ((got = uart_fifo_read(dev, scratch, sizeof(scratch))) > 0) {
				pcm_stream_rx_handler_t handler = pcm_rx_handler;

				for (int i = 0; handler != NULL && i < got; ++i) {
					handler(scratch[i]);
				}
			}
		}

		int space = uart_irq_tx_ready(dev);

		if (space <= 0) {
			continue;
		}

		uint8_t *data;
		uint32_t len;
		k_spinlock_key_t key = k_spin_lock(&pcm_lock);

		len = ring_buf_get_claim(&pcm_ring, &data, (uint32_t)space);
		k_spin_unlock(&pcm_lock, key);

		if (len == 0U) {
			uart_irq_tx_disable(dev);
			break;
		}

		int sent = uart_fifo_fill(dev, data, (int)len);

		key = k_spin_lock(&pcm_lock);
		(void)ring_buf_get_finish(&pcm_ring, sent > 0 ? (uint32_t)sent : 0U);
		k_spin_unlock(&pcm_lock, key);

		if (sent <= 0) {
			break;
		}
	}
}

int pcm_stream_init(void)
{
	if (!device_is_ready(pcm_uart)) {
		LOG_ERR("PCM USB serial port is not ready");
		return -ENODEV;
	}

	int ret = uart_irq_callback_user_data_set(pcm_uart, pcm_uart_isr, NULL);

	if (ret < 0) {
		LOG_ERR("PCM USB serial callback setup failed: %d", ret);
		return ret;
	}
	uart_irq_rx_enable(pcm_uart);
	return 0;
}

void pcm_stream_set_rx_handler(pcm_stream_rx_handler_t handler)
{
	pcm_rx_handler = handler;
}

bool pcm_stream_host_connected(void)
{
	uint32_t dtr = 0;

	return uart_line_ctrl_get(pcm_uart, UART_LINE_CTRL_DTR, &dtr) == 0 && dtr != 0U;
}

void pcm_stream_push(const int16_t *samples, size_t count)
{
	if (count == 0U || count > UINT16_MAX || !pcm_stream_host_connected()) {
		return;
	}

	const uint32_t payload = count * sizeof(int16_t);
	const uint32_t frame = PCM_FRAME_HEADER_SIZE + payload + PCM_FRAME_CRC_SIZE;
	uint8_t header[PCM_FRAME_HEADER_SIZE];
	uint8_t crc_le[PCM_FRAME_CRC_SIZE];
	k_spinlock_key_t key = k_spin_lock(&pcm_lock);
	bool fits = ring_buf_space_get(&pcm_ring) >= frame;

	k_spin_unlock(&pcm_lock, key);

	if (!fits) {
		atomic_inc(&pcm_dropped);
		pcm_gap = true;
		uart_irq_tx_enable(pcm_uart);
		return;
	}

	header[0] = PCM_FRAME_SYNC0;
	header[1] = PCM_FRAME_SYNC1;
	sys_put_le16(pcm_seq++, &header[2]);
	sys_put_le16((uint16_t)count, &header[4]);
	sys_put_le16(pcm_gap ? PCM_FRAME_FLAG_GAP : 0U, &header[6]);
	pcm_gap = false;

	/* nRF52840 is little-endian, so samples are already in wire order. */
	uint16_t crc = crc16_itu_t(0xFFFFU, &header[2], PCM_FRAME_HEADER_SIZE - 2U);

	crc = crc16_itu_t(crc, (const uint8_t *)samples, payload);
	sys_put_le16(crc, crc_le);

	/* Single producer: free space only grows between the check and here. */
	key = k_spin_lock(&pcm_lock);
	ring_buf_put(&pcm_ring, header, sizeof(header));
	ring_buf_put(&pcm_ring, (const uint8_t *)samples, payload);
	ring_buf_put(&pcm_ring, crc_le, sizeof(crc_le));
	k_spin_unlock(&pcm_lock, key);

	uart_irq_tx_enable(pcm_uart);
}

uint32_t pcm_stream_dropped(void)
{
	return (uint32_t)atomic_get(&pcm_dropped);
}
