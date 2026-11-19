/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Speaker test output: I2S0 -> MAX98357A on D8 (BCLK), D9 (LRC), D10 (DIN).
 *
 * A playback thread waits for a command byte and plays a built-in test sound
 * at 16 kHz, 16-bit, the same mono sample duplicated on both I2S slots.
 * The microphone keeps running, so the waveform viewer shows the speaker's
 * sound as picked up by the board's own mic.
 */

#ifndef AUDIO_NODE_SPEAKER_H_
#define AUDIO_NODE_SPEAKER_H_

#include <stdint.h>

/* Command bytes, sent by the host on the PCM serial port. */
#define SPEAKER_CMD_TONE 'T'  /* 1 kHz sine for 1 s */
#define SPEAKER_CMD_CHIME 'C' /* four rising notes, about 1 s in all */

/* Configure I2S and start the playback thread. */
int speaker_init(void);

/*
 * Handle one byte received from the host. Unknown bytes are ignored; a
 * command that arrives while a sound is playing is dropped. Never blocks.
 */
void speaker_command(uint8_t byte);

#endif /* AUDIO_NODE_SPEAKER_H_ */
