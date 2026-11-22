/*
 * The audio node over Bluetooth, to its gateway (11/21: the speaker's sound goes through the gateway; the computer is
 * not connected to the speaker). Frames as in s2i_ble.h: the microphone and the status go up as notifications, speech
 * and commands come down as writes without response.
 */

#ifndef AUDIO_BLE_H_
#define AUDIO_BLE_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

int ble_audio_init(void);

/* One microphone block (a whole number of 20 ms frames), from the capture thread. Never blocks: a full queue drops
 * frames and counts them, and the next frame says frames were lost. */
void ble_audio_mic(const int16_t *samples, size_t count, bool playing);

/* The status payload of audio_link.h, sent up when the gateway listens. */
void ble_audio_status(const uint8_t *payload, size_t len);

/* Whether the gateway is connected and listening. */
bool ble_audio_connected(void);

/* Microphone frames heard, and sent up, since the node started: what sending only while someone speaks saves. */
void ble_audio_counts(uint32_t *heard, uint32_t *sent);

#endif /* AUDIO_BLE_H_ */
