/*
 * The audio link to the Hub on the second USB serial port ("S2I Audio Link"). From 11/21 the Hub reaches the node
 * through its gateway over Bluetooth instead (ble_audio.h); the microphone and the status go both ways, to whichever
 * is listening, and this port stays for the bench.
 * All fields little endian; every frame ends with CRC-16/CCITT-FALSE over the
 * bytes after its two sync bytes.
 *
 * Up, node to Hub:
 *   microphone  A5 5A | seq u16 | n u16 | flags u16 | int16 * n | crc   (weiye's frame, 100 ms of 16 kHz)
 *   status      A5 5B | seq u16 | len u16 | payload[len] | crc          (once a second and on every change)
 * Down, Hub to node:
 *   command     5A A5 | seq u16 | len u16 | kind u16 | payload[len] | crc
 *
 * The microphone streams only while the Hub holds the port open (DTR).
 */

#ifndef AUDIO_LINK_H_
#define AUDIO_LINK_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include <zephyr/sys/util.h>

#define LINK_MIC_SYNC1    0x5AU
#define LINK_STATUS_SYNC1 0x5BU
#define LINK_UP_SYNC0     0xA5U
#define LINK_DOWN_SYNC0   0x5AU
#define LINK_DOWN_SYNC1   0xA5U

/* Microphone frame flags. */
#define LINK_MIC_GAP     BIT(0) /* frames were dropped right before this one */
#define LINK_MIC_PLAYING BIT(1) /* the speaker was sounding: this block is mostly our own voice */

/* Command kinds. */
enum link_kind {
	LINK_PCM = 0,    /* payload: int16 samples, 16 kHz mono, to play next */
	LINK_END = 1,    /* the speech sent so far is all there is */
	LINK_STOP = 2,   /* stop at once and forget what is waiting */
	LINK_SOUND = 3,  /* payload: sound (enum speaker_sound), repeats (255 until STOP) */
	LINK_VOLUME = 4, /* payload: 0..100 */
};

#define LINK_STATUS_VERSION 1
/* Status payload, 30 bytes: version u8, state u8 (enum speaker_state in bits 0-5, bit 6 speaker ok, bit 7 microphone
 * ok), sound u8, volume u8, buffered_ms u16, underruns u32, overruns u32, played u32, mic_dropped u32, bad_frames u32,
 * uptime_s u32. */
#define LINK_STATUS_LEN 30

int audio_link_init(void);

/* Queues one microphone block for the Hub; never blocks, drops and counts when the Hub falls behind. */
void audio_link_mic(const int16_t *samples, size_t count, bool playing);

/* Sends the status frame now (from any thread). */
void audio_link_status(void);

void audio_link_set_mic_ok(bool ok);

/* Counted in the status whichever way they came: a frame that made no sense, a microphone frame that could not go. */
void audio_link_count_bad(void);
void audio_link_count_mic_drop(void);

#endif /* AUDIO_LINK_H_ */
