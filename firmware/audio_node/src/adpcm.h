/*
 * IMA ADPCM, 4 bits a sample, for speech over Bluetooth (s2i_ble.h): two samples a byte, the earlier in the low
 * nibble. The Hub's s2i_hub/voice/adpcm.py is the same coder, sample for sample.
 */

#ifndef AUDIO_ADPCM_H_
#define AUDIO_ADPCM_H_

#include <stddef.h>
#include <stdint.h>

#define ADPCM_INDEX_MAX 88

struct adpcm_state {
	int16_t predictor;
	uint8_t index;
};

/* count samples (even) into count / 2 bytes, carrying the state on. */
void adpcm_encode(struct adpcm_state *state, const int16_t *in, size_t count, uint8_t *out);

/* bytes into 2 * bytes samples, carrying the state on. */
void adpcm_decode(struct adpcm_state *state, const uint8_t *in, size_t bytes, int16_t *out);

#endif /* AUDIO_ADPCM_H_ */
