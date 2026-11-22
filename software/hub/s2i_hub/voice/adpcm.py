"""IMA ADPCM, 4 bits a sample, for the speaker node's sound through its gateway (firmware/common/s2i_ble.h): two
samples a byte, the earlier in the low nibble. The same coder as firmware/audio_node/src/adpcm.c, sample for sample."""
from array import array

STEPS = (7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97,
         107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796,
         876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871,
         5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623,
         27086, 29794, 32767)
INDEX_MAX = len(STEPS) - 1
INDEX_CHANGE = (-1, -1, -1, -1, 2, 4, 6, 8) * 2


def _advance(predictor, index, code):
    step = STEPS[index]
    diff = step >> 3
    if code & 4:
        diff += step
    if code & 2:
        diff += step >> 1
    if code & 1:
        diff += step >> 2
    predictor = predictor - diff if code & 8 else predictor + diff
    predictor = 32767 if predictor > 32767 else -32768 if predictor < -32768 else predictor
    index += INDEX_CHANGE[code]
    return predictor, 0 if index < 0 else INDEX_MAX if index > INDEX_MAX else index


def encode(pcm, predictor=0, index=0):
    """16-bit little-endian samples (an even number) to ADPCM. Returns (data, predictor, index) after them."""
    samples = array("h")
    samples.frombytes(bytes(pcm))
    out = bytearray(len(samples) // 2)
    low = None
    for i, sample in enumerate(samples[:len(out) * 2]):
        diff = sample - predictor
        code = 0
        if diff < 0:
            code, diff = 8, -diff
        step = STEPS[index]
        if diff >= step:
            code |= 4
            diff -= step
        if diff >= step >> 1:
            code |= 2
            diff -= step >> 1
        if diff >= step >> 2:
            code |= 1
        predictor, index = _advance(predictor, index, code)
        if i & 1:
            out[i >> 1] = low | (code << 4)
        else:
            low = code
    return bytes(out), predictor, index


def decode(data, predictor=0, index=0):
    """ADPCM to 16-bit little-endian samples, two a byte. Returns (pcm, predictor, index) after them."""
    out = array("h", bytes(4 * len(data)))[:2 * len(data)] if data else array("h")
    for i, byte in enumerate(data):
        predictor, index = _advance(predictor, index, byte & 15)
        out[2 * i] = predictor
        predictor, index = _advance(predictor, index, byte >> 4)
        out[2 * i + 1] = predictor
    return out.tobytes(), predictor, index
