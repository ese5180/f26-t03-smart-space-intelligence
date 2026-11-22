/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * IMA ADPCM, see adpcm.h. The step and index tables are the IMA's.
 */

#include "adpcm.h"

static const int16_t steps[ADPCM_INDEX_MAX + 1] = {
	7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97,
	107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796,
	876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871,
	5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623,
	27086, 29794, 32767};
static const int8_t index_change[16] = {-1, -1, -1, -1, 2, 4, 6, 8, -1, -1, -1, -1, 2, 4, 6, 8};

static void advance(struct adpcm_state *s, uint8_t code)
{
	int32_t step = steps[s->index];
	int32_t diff = step >> 3;

	if (code & 4) {
		diff += step;
	}
	if (code & 2) {
		diff += step >> 1;
	}
	if (code & 1) {
		diff += step >> 2;
	}
	int32_t predictor = s->predictor + ((code & 8) ? -diff : diff);

	s->predictor = (int16_t)(predictor > 32767 ? 32767 : predictor < -32768 ? -32768 : predictor);
	int index = s->index + index_change[code & 15];

	s->index = (uint8_t)(index < 0 ? 0 : index > ADPCM_INDEX_MAX ? ADPCM_INDEX_MAX : index);
}

static uint8_t encode_one(struct adpcm_state *s, int16_t sample)
{
	int32_t diff = (int32_t)sample - s->predictor;
	uint8_t code = 0;

	if (diff < 0) {
		code = 8;
		diff = -diff;
	}
	int32_t step = steps[s->index];

	if (diff >= step) {
		code |= 4;
		diff -= step;
	}
	if (diff >= step >> 1) {
		code |= 2;
		diff -= step >> 1;
	}
	if (diff >= step >> 2) {
		code |= 1;
	}
	advance(s, code);   /* the decoder's own reconstruction, so both sides keep the same state */
	return code;
}

void adpcm_encode(struct adpcm_state *state, const int16_t *in, size_t count, uint8_t *out)
{
	for (size_t i = 0; i + 1 < count; i += 2) {
		uint8_t low = encode_one(state, in[i]);
		uint8_t high = encode_one(state, in[i + 1]);

		out[i / 2] = (uint8_t)(low | (high << 4));
	}
}

void adpcm_decode(struct adpcm_state *state, const uint8_t *in, size_t bytes, int16_t *out)
{
	for (size_t i = 0; i < bytes; i++) {
		advance(state, in[i] & 15);
		out[2 * i] = state->predictor;
		advance(state, in[i] >> 4);
		out[2 * i + 1] = state->predictor;
	}
}
