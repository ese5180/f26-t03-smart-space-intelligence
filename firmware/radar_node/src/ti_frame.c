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
	if (n > 0) {
		f->scanned = 0;   /* what was looked at moved */
	}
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

enum next_frame { NEXT_NONE, NEXT_HERE, NEXT_WAIT };

/*
 * Whether frames that can be run from the magic at from right up to end, one after another by the lengths their
 * headers give. A run like that inside a frame is the frames after it: a block of bytes lost the length of the next
 * frame put the one after that where the frame said it ended (Codex's review 18B). A frame's own bytes do not make one.
 */
static bool frames_run_to(const struct ti_framer *f, size_t from, size_t end)
{
	size_t at = from;

	while (at < end) {
		if (at + TI_FRAME_HEADER_LEN > f->len || memcmp(f->buf + at, magic, sizeof(magic)) != 0 ||
		    !header_valid(f->buf + at)) {
			return false;
		}
		at += get_u32(f->buf + at + 12);
	}
	return at == end;
}

/*
 * Whether the next frame begins inside the one at buf[0], before the end its header gives (at), with too few bytes
 * yet to say (NEXT_WAIT), or not. Bytes lost on the UART leave a frame short of its length, and taken whole it ran on
 * into the next frame: the targets came from the wrong bytes, and the next frame was lost with it (review of 11/23,
 * B-036). A magic inside a frame is its own bytes when another frame's magic follows where it says it ends: the next
 * frame begins there. Otherwise the frame is short, and the first header that can be, from that magic on, is the next
 * frame. Judged by the frame's own header, a frame that lost a byte of it, or a point whose numbers are a magic's
 * bytes, lost the frame after or itself (Codex's reviews 16 to 18). Fewer than 8 bytes lost put the next magic across
 * the end: a frame whose last bytes could begin one waits for them (its own padding is taken at once). Each byte is
 * looked at once.
 */
static enum next_frame next_frame(struct ti_framer *f, size_t size, size_t *at)
{
	size_t end = MIN(f->len, size + sizeof(magic) - 1);   /* as far as a magic beginning before its end reaches */
	size_t i = MAX(f->scanned, (size_t)1);

	for (; i + sizeof(magic) <= end; i++) {
		if (memcmp(f->buf + i, magic, sizeof(magic)) != 0) {
			continue;
		}
		if (f->len < size + sizeof(magic)) {
			f->scanned = i;   /* what follows its end is still to come */
			return NEXT_WAIT;
		}
		if (memcmp(f->buf + size, magic, sizeof(magic)) == 0) {
			/* whole, what looked like a magic its own; unless frames run from one inside it to its end */
			for (size_t k = i; k + sizeof(magic) <= size; k++) {
				if (memcmp(f->buf + k, magic, sizeof(magic)) == 0 && frames_run_to(f, k, size)) {
					*at = k;
					return NEXT_HERE;
				}
			}
			f->scanned = size;
			return NEXT_NONE;
		}
		for (size_t k = i; k + sizeof(magic) <= end; k++) {
			if (memcmp(f->buf + k, magic, sizeof(magic)) != 0) {
				continue;
			}
			if (k + TI_FRAME_HEADER_LEN > f->len) {
				f->scanned = i;   /* its header is still to come */
				return NEXT_WAIT;
			}
			if (header_valid(f->buf + k)) {
				*at = k;
				return NEXT_HERE;
			}
		}
		f->scanned = size;   /* short, with nothing to take up: it goes as it is, for the parser to judge */
		return NEXT_NONE;
	}
	f->scanned = MAX(f->scanned, i);
	if (f->len < size) {
		return NEXT_NONE;
	}
	for (size_t from = size > sizeof(magic) - 1 ? size - (sizeof(magic) - 1) : 1; from < size; from++) {
		size_t have = f->len - from;

		if (have < sizeof(magic) && memcmp(f->buf + from, magic, have) == 0) {
			return NEXT_WAIT;
		}
	}
	return NEXT_NONE;
}

void ti_framer_gap(struct ti_framer *f, ti_frame_cb cb, void *user)
{
	while (true) {
		sync_to_magic(f);
		if (f->len < TI_FRAME_HEADER_LEN || !header_valid(f->buf)) {
			break;
		}
		uint32_t size = get_u32(f->buf + 12);
		bool inner = false;

		if (f->len < size) {
			break;   /* the one the gap cut */
		}
		for (size_t i = 1; i + sizeof(magic) <= size && !inner; i++) {
			inner = memcmp(f->buf + i, magic, sizeof(magic)) == 0;
		}
		if (inner) {
			break;   /* whether it is whole was for what follows it to say, and that is lost */
		}
		f->frames++;
		cb(f->buf, size, user);
		discard(f, size);
	}
	f->gaps++;
	f->resync_bytes += f->len;
	discard(f, f->len);
}

void ti_framer_feed(struct ti_framer *f, const uint8_t *data, size_t len, ti_frame_cb cb,
		    void *user)
{
	while (len > 0) {
		size_t room = sizeof(f->buf) - f->len;
		size_t take = MIN(room, len);

		if (take == 0) {
			/* full, and the frame at its start still undecided: never so with the room above, but a byte goes
			 * rather than nothing ever moving again (Codex's review 16, B-036) */
			f->invalid_headers++;
			f->resync_bytes++;
			discard(f, 1);
			continue;
		}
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
			size_t at = 0;
			enum next_frame next = next_frame(f, size, &at);

			if (next == NEXT_HERE) {
				/* cut short: what there is of it goes, and the next frame is read from its start */
				f->cut_frames++;
				f->resync_bytes += at;
				discard(f, at);
				continue;
			}
			if (f->len < size || next == NEXT_WAIT) {
				break;
			}
			f->frames++;
			cb(f->buf, size, user);
			discard(f, size);
		}
	}
}

static int16_t get_i16(const uint8_t *p)
{
	return (int16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static uint8_t count_u8(uint32_t count)
{
	return (uint8_t)MIN(count, UINT8_MAX);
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

static int64_t range_mm2(const struct s2i_target *t)
{
	return (int64_t)t->x_mm * t->x_mm + (int64_t)t->y_mm * t->y_mm;
}

/*
 * Only this node sees the point cloud, and a hand barely moves the track. The
 * Hub decides what the motion means; this reports how the points near one
 * track are moving.
 */
static void summarise_track(const uint8_t *tlv, uint32_t length, const struct s2i_target *track,
			    struct s2i_motion *motion)
{
	memset(motion, 0, sizeof(*motion));
	motion->track = track->id;
	if (tlv == NULL) {
		return;
	}

	float xyz_unit = get_f32(tlv);
	float doppler_unit = get_f32(tlv + 4);

	if (!(xyz_unit > 0.0f) || !(doppler_unit > 0.0f)) {
		return;
	}

	float track_x = track->x_mm / 1000.0f;
	float track_y = track->y_mm / 1000.0f;
	float height_sum = 0.0f;
	float fast_sum = 0.0f;
	float top = -INFINITY;
	uint32_t near = 0, toward = 0, away = 0;
	uint32_t points = (length - TI_POINTS_HEADER_LEN) / TI_POINT_LEN;

	for (uint32_t i = 0; i < points; i++) {
		const uint8_t *row = tlv + TI_POINTS_HEADER_LEN + i * TI_POINT_LEN;
		float dx = get_i16(row) * xyz_unit - track_x;
		float dy = get_i16(row + 2) * xyz_unit - track_y;
		float z = get_i16(row + 4) * xyz_unit;
		float speed = get_i16(row + 6) * doppler_unit;

		if (dx * dx + dy * dy >= TI_NEAR_TRACK_M * TI_NEAR_TRACK_M) {
			continue;
		}
		near++;
		height_sum += z;
		top = MAX(top, z);
		if (fabsf(speed) > TI_FAST_POINT_M_S) {
			fast_sum += speed;
			if (speed < 0.0f) {
				toward++;
			} else {
				away++;
			}
		}
	}
	if (near == 0) {
		return;
	}

	uint32_t ignored = 0;

	motion->near = count_u8(near);
	motion->toward = count_u8(toward);
	motion->away = count_u8(away);
	motion->height_mm = to_mm(height_sum / near, &ignored);
	motion->top_mm = to_mm(top, &ignored);
	if (toward + away > 0) {
		motion->mean_mm_s = to_mm(fast_sum / (toward + away), &ignored);
	}

	float arm_from = height_sum / near + TI_ARM_ABOVE_M;
	uint32_t raised = 0, raised_moving = 0;

	for (uint32_t i = 0; i < points; i++) {
		const uint8_t *row = tlv + TI_POINTS_HEADER_LEN + i * TI_POINT_LEN;
		float dx = get_i16(row) * xyz_unit - track_x;
		float dy = get_i16(row + 2) * xyz_unit - track_y;

		if (dx * dx + dy * dy >= TI_NEAR_TRACK_M * TI_NEAR_TRACK_M ||
		    get_i16(row + 4) * xyz_unit < arm_from) {
			continue;
		}
		raised++;
		if (fabsf(get_i16(row + 6) * doppler_unit) > TI_ARM_MOVING_M_S) {
			raised_moving++;
		}
	}
	motion->raised = count_u8(raised);
	motion->raised_moving = count_u8(raised_moving);
}

/* The point cloud as it goes to the Hub: TI's units turned into mm, speed steps and quarter dB. */
static void keep_points(const uint8_t *tlv, uint32_t length, struct ti_targets *out)
{
	float xyz_unit = get_f32(tlv);
	float doppler_unit = get_f32(tlv + 4);
	float snr_unit = get_f32(tlv + 8);
	uint32_t ignored = 0;

	if (!(xyz_unit > 0.0f) || !(doppler_unit > 0.0f) || !(snr_unit > 0.0f)) {
		return;
	}
	out->n_kept = (uint8_t)MIN((length - TI_POINTS_HEADER_LEN) / TI_POINT_LEN, S2I_MAX_POINTS);
	for (uint8_t i = 0; i < out->n_kept; i++) {
		const uint8_t *row = tlv + TI_POINTS_HEADER_LEN + i * TI_POINT_LEN;
		struct s2i_point *p = &out->points[i];
		float steps = get_i16(row + 6) * doppler_unit * 1000.0f / S2I_POINT_SPEED_MM_S;

		p->x_mm = to_mm(get_i16(row) * xyz_unit, &ignored);
		p->y_mm = to_mm(get_i16(row + 2) * xyz_unit, &ignored);
		p->z_mm = to_mm(get_i16(row + 4) * xyz_unit, &ignored);
		p->speed = (int8_t)CLAMP(lroundf(steps), INT8_MIN, INT8_MAX);
		p->snr_qdb = (uint8_t)CLAMP(lroundf(row[8] * snr_unit * 4.0f), 0, UINT8_MAX);
	}
}

/*
 * Every track gets a summary, the nearest first. Until 11/2 only the nearest
 * did, and with someone else nearer the radar nobody further off could be
 * seen waving.
 */
static void summarise_points(const uint8_t *tlv, uint32_t length, struct ti_targets *out)
{
	uint8_t order[S2I_MAX_TARGETS];

	for (uint8_t k = 0; k < out->n; k++) {
		uint8_t at = k;

		while (at > 0 && range_mm2(&out->t[order[at - 1]]) > range_mm2(&out->t[k])) {
			order[at] = order[at - 1];
			at--;
		}
		order[at] = k;
	}
	for (uint8_t k = 0; k < out->n; k++) {
		summarise_track(tlv, length, &out->t[order[k]], &out->motion[k]);
	}
	out->n_motion = out->n;
}

int ti_frame_parse_targets(const uint8_t *frame, size_t len, struct ti_targets *out)
{
	const uint8_t *points = NULL;
	uint32_t points_len = 0;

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

		if (type == TI_TLV_POINTS) {
			if (length < TI_POINTS_HEADER_LEN ||
			    (length - TI_POINTS_HEADER_LEN) % TI_POINT_LEN) {
				return -EBADMSG;
			}
			points = frame + cursor;
			points_len = length;
			out->n_points = (uint16_t)MIN((length - TI_POINTS_HEADER_LEN) / TI_POINT_LEN, UINT16_MAX);
		} else if (type == TI_TLV_TRACKS || type == TI_TLV_TRACKS_ALT) {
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
		} else if (type == TI_TLV_STATS && length >= TI_STATS_LEN) {
			out->processing_us = get_u32(frame + cursor);
			out->sending_us = get_u32(frame + cursor + 4);
		}
		cursor += length;
	}

	summarise_points(points, points_len, out);
	if (points != NULL) {
		keep_points(points, points_len, out);
	}
	return 0;
}
