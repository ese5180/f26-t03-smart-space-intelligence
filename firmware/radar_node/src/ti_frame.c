#include "ti_frame.h"

#include <errno.h>
#include <math.h>
#include <string.h>
#include <zephyr/sys/util.h>

static const uint8_t magic[8] = {0x02, 0x01, 0x04, 0x03, 0x06, 0x05, 0x08, 0x07};

static uint32_t get_u32(const uint8_t *p)
{
	return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) |
	       ((uint32_t)p[3] << 24);
}

static float get_f32(const uint8_t *p)
{
	uint32_t raw = get_u32(p);
	float value;

	memcpy(&value, &raw, sizeof(value));
	return value;
}

void ti_framer_init(struct ti_framer *f)
{
	memset(f, 0, sizeof(*f));
}

static void discard(struct ti_framer *f, size_t n)
{
	memmove(f->buf, f->buf + n, f->len - n);
	f->len -= n;
}

/* Drop bytes before the next magic; keep a possible partial magic at the end. */
static void sync_to_magic(struct ti_framer *f)
{
	for (size_t i = 0; i + sizeof(magic) <= f->len; i++) {
		if (memcmp(f->buf + i, magic, sizeof(magic)) == 0) {
			f->resync_bytes += i;
			discard(f, i);
			return;
		}
	}

	size_t keep = MIN(f->len, sizeof(magic) - 1);
	size_t drop = f->len - keep;

	f->resync_bytes += drop;
	discard(f, drop);
}

static bool header_valid(const uint8_t *hdr)
{
	uint32_t size = get_u32(hdr + 12);
	uint32_t tlvs = get_u32(hdr + 32);

	return size >= TI_FRAME_HEADER_LEN && size <= TI_FRAME_MAX_LEN && (size % 32) == 0 &&
	       tlvs <= TI_FRAME_MAX_TLVS;
}

void ti_framer_feed(struct ti_framer *f, const uint8_t *data, size_t len, ti_frame_cb cb,
		    void *user)
{
	while (len > 0) {
		size_t room = sizeof(f->buf) - f->len;
		size_t take = MIN(room, len);

		memcpy(f->buf + f->len, data, take);
		f->len += take;
		data += take;
		len -= take;

		while (true) {
			sync_to_magic(f);
			if (f->len < TI_FRAME_HEADER_LEN) {
				break;
			}
			if (!header_valid(f->buf)) {
				/* Skip this magic and look for the next one. */
				f->invalid_headers++;
				f->resync_bytes++;
				discard(f, 1);
				continue;
			}

			uint32_t size = get_u32(f->buf + 12);

			if (f->len < size) {
				break;
			}
			f->frames++;
			cb(f->buf, size, user);
			discard(f, size);
		}
	}
}

/* Convert metres to mm, clamping to i16; each clamp counts as a range error. */
static int16_t to_mm(float metres, uint32_t *range_errors)
{
	float mm = metres * 1000.0f;

	if (!isfinite(mm)) {
		(*range_errors)++;
		return 0;
	}
	if (mm > INT16_MAX) {
		(*range_errors)++;
		return INT16_MAX;
	}
	if (mm < INT16_MIN) {
		(*range_errors)++;
		return INT16_MIN;
	}
	return (int16_t)lroundf(mm);
}

int ti_frame_parse_targets(const uint8_t *frame, size_t len, struct ti_targets *out)
{
	memset(out, 0, sizeof(*out));

	if (len < TI_FRAME_HEADER_LEN || memcmp(frame, magic, sizeof(magic)) != 0 ||
	    get_u32(frame + 12) != len) {
		return -EINVAL;
	}

	uint32_t n_tlvs = get_u32(frame + 32);
	size_t cursor = TI_FRAME_HEADER_LEN;

	out->frame = get_u32(frame + 20);

	for (uint32_t i = 0; i < n_tlvs; i++) {
		if (cursor + 8 > len) {
			return -EMSGSIZE;
		}

		uint32_t type = get_u32(frame + cursor);
		uint32_t length = get_u32(frame + cursor + 4);

		cursor += 8;
		if (length > len - cursor) {
			return -EMSGSIZE;
		}

		if (type == TI_TLV_TRACKS || type == TI_TLV_TRACKS_ALT) {
			if (length % TI_TRACK_LEN) {
				return -EBADMSG;
			}

			uint32_t count = length / TI_TRACK_LEN;
			uint32_t *errs = &out->range_errors;

			out->n_total = count;
			out->n = MIN(count, S2I_MAX_TARGETS);
			*errs += count - out->n;
			for (uint8_t k = 0; k < out->n; k++) {
				const uint8_t *row = frame + cursor + k * TI_TRACK_LEN;
				struct s2i_target *t = &out->t[k];
				uint32_t id = get_u32(row);

				if (id > UINT8_MAX) {
					(*errs)++;
				}
				t->id = (uint8_t)id;
				t->x_mm = to_mm(get_f32(row + 4), errs);
				t->y_mm = to_mm(get_f32(row + 8), errs);
				t->z_mm = to_mm(get_f32(row + 12), errs);
				t->vx_mm_s = to_mm(get_f32(row + 16), errs);
				t->vy_mm_s = to_mm(get_f32(row + 20), errs);
				t->vz_mm_s = to_mm(get_f32(row + 24), errs);
			}
		}
		cursor += length;
	}

	return 0;
}
