/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Live PCM stream over the second USB CDC-ACM port.
 *
 * Frame layout (all fields little-endian):
 *   offset 0  u8[2]  sync        0xA5 0x5A
 *   offset 2  u16    seq         increments by 1 per frame, wraps at 65535
 *   offset 4  u16    n_samples   int16 samples in this frame
 *   offset 6  u16    flags       PCM_FRAME_FLAG_* bits
 *   offset 8  i16[n] samples     mono PCM, 16 kHz target
 *   offset 8+2n u16  crc         CRC-16/CCITT-FALSE over bytes [2, 8+2n)
 *
 * tools/live_waveform.py implements the matching parser.
 *
 * The host may also write to this port; each byte goes to the handler set with
 * pcm_stream_set_rx_handler() (single-byte speaker commands, see speaker.h).
 */

#ifndef AUDIO_NODE_PCM_STREAM_H_
#define AUDIO_NODE_PCM_STREAM_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include <zephyr/sys/util.h>

#define PCM_FRAME_SYNC0 0xA5U
#define PCM_FRAME_SYNC1 0x5AU
#define PCM_FRAME_HEADER_SIZE 8U
#define PCM_FRAME_CRC_SIZE 2U

/* At least one frame was dropped on the device right before this one. */
#define PCM_FRAME_FLAG_GAP BIT(0)

int pcm_stream_init(void);

/*
 * Queue one block of samples for the host. Never blocks: when nobody has the
 * port open, the block is ignored; when the queue is full, it is dropped and
 * counted. Safe to call from the capture thread only (single producer).
 */
void pcm_stream_push(const int16_t *samples, size_t count);

/* Frames dropped because the queue was full, since boot. */
uint32_t pcm_stream_dropped(void);

/*
 * Called once per byte the host writes to the PCM port, from the CDC-ACM
 * callback (not the capture thread). The handler must not block.
 */
typedef void (*pcm_stream_rx_handler_t)(uint8_t byte);

void pcm_stream_set_rx_handler(pcm_stream_rx_handler_t handler);

/* True while the host holds the PCM port open (DTR asserted). */
bool pcm_stream_host_connected(void);

#endif /* AUDIO_NODE_PCM_STREAM_H_ */
