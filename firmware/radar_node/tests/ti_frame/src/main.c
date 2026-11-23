#include <string.h>
#include <zephyr/ztest.h>
#include "ti_frame.h"
#include "rx_gaps.h"

#define FRAME_SIZE TI_FRAME_MAX_LEN
#define UNIT_M     0.01f
#define UNIT_M_S   0.01f

static uint8_t frame[FRAME_SIZE];
static size_t used;
static uint32_t tlvs;

static void put_u32(size_t at, uint32_t value)
{
	memcpy(&frame[at], &value, sizeof(value));
}

static void put_f32(size_t at, float value)
{
	memcpy(&frame[at], &value, sizeof(value));
}

static void start_frame(void)
{
	static const uint8_t magic[8] = {0x02, 0x01, 0x04, 0x03, 0x06, 0x05, 0x08, 0x07};

	memset(frame, 0, sizeof(frame));
	memcpy(frame, magic, sizeof(magic));
	used = TI_FRAME_HEADER_LEN;
	tlvs = 0;
}

static void finish_frame(void)
{
	put_u32(12, used);
	put_u32(32, tlvs);
}

static void add_tracks(const float tracks[][2], uint32_t count)
{
	put_u32(used, TI_TLV_TRACKS);
	put_u32(used + 4, count * TI_TRACK_LEN);
	used += 8;
	for (uint32_t i = 0; i < count; i++) {
		put_u32(used, i + 5);
		put_f32(used + 4, tracks[i][0]);
		put_f32(used + 8, tracks[i][1]);
		used += TI_TRACK_LEN;
	}
	tlvs++;
}

struct point {
	float x, y, z, v;
	uint8_t snr; /* in TI's units, set to 0.25 dB below */
};

static void add_points(const struct point *points, uint32_t count)
{
	put_u32(used, TI_TLV_POINTS);
	put_u32(used + 4, TI_POINTS_HEADER_LEN + count * TI_POINT_LEN);
	used += 8;
	put_f32(used, UNIT_M);
	put_f32(used + 4, UNIT_M_S);
	put_f32(used + 8, 0.25f);
	put_f32(used + 12, 1.0f);
	frame[used + 16] = (uint8_t)count;
	used += TI_POINTS_HEADER_LEN;
	for (uint32_t i = 0; i < count; i++) {
		int16_t row[4] = {(int16_t)(points[i].x / UNIT_M), (int16_t)(points[i].y / UNIT_M),
				  (int16_t)(points[i].z / UNIT_M), (int16_t)(points[i].v / UNIT_M_S)};

		memcpy(&frame[used], row, sizeof(row));
		frame[used + 8] = points[i].snr;
		used += TI_POINT_LEN;
	}
	tlvs++;
}

ZTEST(ti_frame, test_no_tracks_means_no_summary)
{
	static const struct point points[] = {{0.0f, 1.0f, 0.0f, 1.0f}};
	struct ti_targets out;

	start_frame();
	add_points(points, 1);
	finish_frame();
	zassert_ok(ti_frame_parse_targets(frame, used, &out));
	zassert_equal(out.n_motion, 0);
}

ZTEST(ti_frame, test_every_track_gets_a_summary_nearest_first)
{
	static const float tracks[][2] = {{0.0f, 3.0f}, {0.5f, 1.5f}};
	static const struct point points[] = {
		{0.5f, 1.6f, 0.2f, -1.0f}, /* near and fast toward the radar */
		{0.4f, 1.4f, 0.4f, -2.0f}, /* near and fast toward the radar */
		{0.6f, 1.5f, 0.6f, 1.5f},  /* near and fast away */
		{0.5f, 1.5f, 0.0f, 0.1f},  /* near but slow */
		{0.0f, 3.0f, 0.0f, 3.0f},  /* near the other track */
	};
	struct ti_targets out;

	start_frame();
	add_points(points, ARRAY_SIZE(points));
	add_tracks(tracks, ARRAY_SIZE(tracks));
	finish_frame();
	zassert_ok(ti_frame_parse_targets(frame, used, &out));
	zassert_equal(out.n_motion, 2);
	zassert_equal(out.motion[0].track, 6);
	zassert_equal(out.motion[0].near, 4);
	zassert_equal(out.motion[0].toward, 2);
	zassert_equal(out.motion[0].away, 1);
	zassert_within(out.motion[0].mean_mm_s, -500, 1);
	zassert_within(out.motion[0].height_mm, 300, 2);
	zassert_within(out.motion[0].top_mm, 600, 1);
	/* 11/2: someone further off has to be heard too, or they cannot be seen waving */
	zassert_equal(out.motion[1].track, 5);
	zassert_equal(out.motion[1].near, 1);
	zassert_equal(out.motion[1].toward, 0);
	zassert_equal(out.motion[1].away, 1);
	zassert_within(out.motion[1].mean_mm_s, 3000, 1);
}

ZTEST(ti_frame, test_an_arm_is_the_few_points_well_above_the_body)
{
	static const float tracks[][2] = {{0.0f, 3.0f}};
	static const struct point points[] = {
		{0.0f, 3.0f, 0.0f, 0.05f}, /* the body */
		{0.1f, 3.0f, 0.0f, 0.05f},
		{0.0f, 3.1f, 0.0f, 0.05f},
		{0.1f, 3.1f, 0.0f, 0.05f},
		{0.2f, 3.0f, 1.2f, 0.2f},  /* a hand up, moving sideways */
		{0.2f, 3.1f, 1.2f, 0.05f}, /* a hand up, held */
	};
	struct ti_targets out;

	start_frame();
	add_points(points, ARRAY_SIZE(points));
	add_tracks(tracks, ARRAY_SIZE(tracks));
	finish_frame();
	zassert_ok(ti_frame_parse_targets(frame, used, &out));
	zassert_equal(out.motion[0].near, 6);
	zassert_equal(out.motion[0].raised, 2);
	zassert_equal(out.motion[0].raised_moving, 1);
}

ZTEST(ti_frame, test_a_frame_without_points_still_names_the_track)
{
	static const float tracks[][2] = {{0.0f, 2.0f}};
	struct ti_targets out;

	start_frame();
	add_tracks(tracks, 1);
	finish_frame();
	zassert_ok(ti_frame_parse_targets(frame, used, &out));
	zassert_equal(out.n_motion, 1);
	zassert_equal(out.motion[0].track, 5);
	zassert_equal(out.motion[0].near, 0);
}

ZTEST(ti_frame, test_a_bad_point_length_is_refused)
{
	static const float tracks[][2] = {{0.0f, 2.0f}};
	struct ti_targets out;

	start_frame();
	put_u32(used, TI_TLV_POINTS);
	put_u32(used + 4, TI_POINTS_HEADER_LEN + 3);
	used += 8 + TI_POINTS_HEADER_LEN + 3;
	tlvs++;
	add_tracks(tracks, 1);
	finish_frame();
	zassert_equal(ti_frame_parse_targets(frame, used, &out), -EBADMSG);
}

ZTEST(ti_frame, test_the_summary_packs_into_a_reserved_target)
{
	struct s2i_motion motion = {.track = 3, .near = 40, .toward = 7, .away = 2,
				    .mean_mm_s = -1250, .height_mm = 500, .top_mm = 1100,
				    .raised = 3, .raised_moving = 1};
	struct s2i_target target;

	s2i_motion_to_target(&motion, 0, &target);
	zassert_equal(target.id, S2I_MOTION_TARGET_ID);
	zassert_equal((uint16_t)target.x_mm, 3 | (40 << 8));
	zassert_equal((uint16_t)target.y_mm, 7 | (2 << 8));
	zassert_equal(target.z_mm, -1250);
	zassert_equal(target.vx_mm_s, 500);
	zassert_equal(target.vy_mm_s, 1100);
	zassert_equal((uint16_t)target.vz_mm_s, 3 | (1 << 8));
}

ZTEST(ti_frame, test_each_summary_has_its_own_reserved_id)
{
	struct s2i_motion motion = {.track = 3};
	struct s2i_target target;

	s2i_motion_to_target(&motion, 2, &target);
	zassert_equal(target.id, S2I_MOTION_TARGET_ID - 2);
}

ZTEST(ti_frame, test_the_points_in_a_frame_are_counted)
{
	static const struct point points[] = {{0.0f, 1.0f, 0.0f, 1.0f}, {0.1f, 1.0f, 0.0f, 0.0f}, {0.0f, 2.0f, 0.5f, 0.0f}};
	struct ti_targets out;

	start_frame();
	add_points(points, ARRAY_SIZE(points));
	finish_frame();
	zassert_ok(ti_frame_parse_targets(frame, used, &out));
	zassert_equal(out.n_points, 3);

	start_frame();
	finish_frame();
	zassert_ok(ti_frame_parse_targets(frame, used, &out));
	zassert_equal(out.n_points, 0);
}

ZTEST(ti_frame, test_the_points_go_on_in_mm_speed_steps_and_quarter_db)
{
	static const struct point points[] = {{-0.5f, 2.0f, 0.3f, -1.0f, 40}, {0.25f, 1.5f, -0.2f, 0.5f, 255}};
	struct ti_targets out;

	start_frame();
	add_points(points, ARRAY_SIZE(points));
	finish_frame();
	zassert_ok(ti_frame_parse_targets(frame, used, &out));
	zassert_equal(out.n_kept, 2);
	zassert_equal(out.points[0].x_mm, -500);
	zassert_equal(out.points[0].y_mm, 2000);
	zassert_equal(out.points[0].z_mm, 300);
	zassert_equal(out.points[0].speed, -20); /* -1 m/s in 50 mm/s steps */
	zassert_equal(out.points[0].snr_qdb, 40); /* 10 dB */
	zassert_equal(out.points[1].speed, 10);
	zassert_equal(out.points[1].snr_qdb, 255);
}

ZTEST(ti_frame, test_more_than_a_hundred_points_keep_the_first_hundred)
{
	static struct point points[120];
	struct ti_targets out;

	for (size_t i = 0; i < ARRAY_SIZE(points); i++) {
		points[i] = (struct point){0.0f, 1.0f + i * 0.01f, 0.0f, 0.0f, 8};
	}
	start_frame();
	add_points(points, ARRAY_SIZE(points));
	finish_frame();
	zassert_ok(ti_frame_parse_targets(frame, used, &out));
	zassert_equal(out.n_points, 120);
	zassert_equal(out.n_kept, S2I_MAX_POINTS);
	zassert_within(out.points[99].y_mm, 1990, 10); /* the helper rounds down to TI's 1 cm units */
}

ZTEST(ti_frame, test_points_split_into_parts_that_read_back)
{
	struct s2i_points sent = {.frame = 77, .part = 1, .parts = 4, .n = S2I_POINTS_PER_PART};
	struct s2i_points got;
	uint8_t buf[S2I_POINTS_MAX_LEN];

	for (uint8_t i = 0; i < sent.n; i++) {
		sent.p[i] = (struct s2i_point){.x_mm = -i, .y_mm = 1000 + i, .z_mm = i * 10, .speed = -i, .snr_qdb = i};
	}
	zassert_equal(s2i_points_encode(&sent, buf, sizeof(buf)), S2I_POINTS_MAX_LEN);
	zassert_true(s2i_points_decode(buf, S2I_POINTS_MAX_LEN, &got));
	zassert_equal(got.frame, 77);
	zassert_equal(got.part, 1);
	zassert_equal(got.p[28].x_mm, -28);
	zassert_equal(got.p[28].speed, -28);
	zassert_false(s2i_points_decode(buf, S2I_POINTS_MAX_LEN - 1, &got));

	buf[5] = 4; /* part 4 of 4 */
	zassert_false(s2i_points_decode(buf, S2I_POINTS_MAX_LEN, &got));
	sent.n = S2I_POINTS_PER_PART + 1;
	zassert_equal(s2i_points_encode(&sent, buf, sizeof(buf)), 0);
}

ZTEST(ti_frame, test_the_status_carries_the_profile_and_older_lengths_still_read)
{
	struct s2i_radar_status sent = {.source = S2I_SOURCE_LIVE_RADAR, .boot_id = 7, .baud = 500000,
					.profile = S2I_PROFILE_FINE, .points_peak = 87};
	struct s2i_radar_status got;
	uint8_t buf[S2I_STATUS_MAX_LEN + 1] = {0};

	zassert_equal(s2i_status_encode(&sent, buf, sizeof(buf)), S2I_STATUS_LEN);
	zassert_true(s2i_status_decode(buf, S2I_STATUS_LEN, &got));
	zassert_equal(got.profile, S2I_PROFILE_FINE);
	zassert_equal(got.points_peak, 87);
	zassert_equal(got.baud, 500000);

	/* A node before 11/2 sends 38 bytes: the standard profile, no peak. */
	zassert_true(s2i_status_decode(buf, S2I_STATUS_MIN_LEN, &got));
	zassert_equal(got.profile, S2I_PROFILE_STANDARD);
	zassert_equal(got.points_peak, 0);
	zassert_equal(got.boot_id, 7);

	/* A later node may send more; what is known still reads. */
	zassert_true(s2i_status_decode(buf, S2I_STATUS_MAX_LEN, &got));
	zassert_equal(got.points_peak, 87);
	zassert_false(s2i_status_decode(buf, S2I_STATUS_MAX_LEN + 1, &got));
	zassert_false(s2i_status_decode(buf, S2I_STATUS_MIN_LEN - 1, &got));
}

ZTEST(ti_frame, test_the_status_carries_the_radars_own_timing_and_a_node_of_11_2_reads_without)
{
	struct s2i_radar_status sent = {.source = S2I_SOURCE_LIVE_RADAR, .profile = S2I_PROFILE_FINE_TALL, .points_peak = 40,
					.processing_us = 30834, .sending_us = 23100, .frame_ms = 66};
	struct s2i_radar_status got;
	uint8_t buf[S2I_STATUS_MAX_LEN] = {0};

	zassert_equal(s2i_status_encode(&sent, buf, sizeof(buf)), S2I_STATUS_LEN);
	zassert_true(s2i_status_decode(buf, S2I_STATUS_LEN, &got));
	zassert_equal(got.profile, S2I_PROFILE_FINE_TALL);
	zassert_equal(got.processing_us, 30834);
	zassert_equal(got.sending_us, 23100);
	zassert_equal(got.frame_ms, 66);

	/* A node of 11/2 sends 41 bytes: a profile and a peak, no timing, and frames 100 ms apart. */
	zassert_true(s2i_status_decode(buf, 41, &got));
	zassert_equal(got.points_peak, 40);
	zassert_equal(got.processing_us, 0);
	zassert_equal(got.sending_us, 0);
	zassert_equal(got.frame_ms, 100);
}

ZTEST(ti_frame, test_the_radars_stats_give_its_timing)
{
	const float track[][2] = {{0.0f, 2.0f}};
	struct ti_targets out;

	start_frame();
	add_tracks(track, 1);
	put_u32(used, TI_TLV_STATS);
	put_u32(used + 4, 24);
	put_u32(used + 8, 30834);
	put_u32(used + 12, 23100);
	used += 8 + 24;
	tlvs++;
	finish_frame();
	zassert_ok(ti_frame_parse_targets(frame, used, &out));
	zassert_equal(out.processing_us, 30834);
	zassert_equal(out.sending_us, 23100);
	zassert_equal(out.n, 1);

	start_frame();
	add_tracks(track, 1);
	finish_frame();
	zassert_ok(ti_frame_parse_targets(frame, used, &out));
	zassert_equal(out.processing_us, 0);
}

/* The framer, fed a stream: frames, some with bytes lost on the UART (review of 11/23, B-036) */

static uint8_t stream[3 * TI_FRAME_MAX_LEN];
static uint32_t read_frames[8];
static int n_read, n_bad;

static void on_read(const uint8_t *data, size_t len, void *user)
{
	struct ti_targets t;

	ARG_UNUSED(user);
	if (ti_frame_parse_targets(data, len, &t) != 0 || t.n != 1) {
		n_bad++;
		return;
	}
	read_frames[n_read++] = t.frame;
}

/* One frame numbered number with one track, put into the stream at at with lost bytes missing from pos on. */
enum extra { PLAIN, MAGIC_POINT, LONGEST, EMPTY };

/* One frame numbered number with one track (and a point whose bytes are a magic, or a filler to the longest a
 * frame can be), padded to 32 as the radar's are, put into the stream at at with lost bytes missing from pos on. */
static size_t put_extra_frame(size_t at, uint32_t number, size_t pos, size_t lost, enum extra extra)
{
	static const uint8_t magic[8] = {0x02, 0x01, 0x04, 0x03, 0x06, 0x05, 0x08, 0x07};
	const float track[1][2] = {{0.1f * number, 2.0f}};

	start_frame();
	put_u32(8, 0x06050004);   /* the SDK's version, and a platform: kept the same from frame to frame */
	put_u32(16, 0x6432);
	if (extra != EMPTY) {
		add_tracks(track, 1);
	}
	if (extra == MAGIC_POINT) {
		/* at 1 mm and 1 mm/s a unit: (258, 772, 1286) mm, 1.8 m/s, whose four numbers are the magic's bytes */
		put_u32(used, TI_TLV_POINTS);
		put_u32(used + 4, TI_POINTS_HEADER_LEN + TI_POINT_LEN);
		used += 8;
		put_f32(used, 0.001f);
		put_f32(used + 4, 0.001f);
		put_f32(used + 8, 0.25f);
		put_f32(used + 12, 1.0f);
		frame[used + 16] = 1;
		used += TI_POINTS_HEADER_LEN;
		memcpy(&frame[used], magic, sizeof(magic));
		frame[used + 8] = 40;
		used += TI_POINT_LEN;
		tlvs++;
	} else if (extra == LONGEST) {
		put_u32(used, 999);   /* a kind it does not read, filling the frame to its longest */
		put_u32(used + 4, TI_FRAME_MAX_LEN - used - 8);
		used = TI_FRAME_MAX_LEN;
		tlvs++;
	}
	used = (used + 31) / 32 * 32;
	put_u32(20, number);
	finish_frame();
	memcpy(&stream[at], frame, pos);
	memcpy(&stream[at + pos], &frame[pos + lost], used - pos - lost);
	return at + used - lost;
}

static size_t put_frame(size_t at, uint32_t number, size_t pos, size_t lost)
{
	return put_extra_frame(at, number, pos, lost, PLAIN);
}

static void feed(size_t len, size_t chunk)
{
	static struct ti_framer framer;

	ti_framer_init(&framer);
	n_read = n_bad = 0;
	for (size_t at = 0; at < len; at += chunk) {
		ti_framer_feed(&framer, &stream[at], MIN(chunk, len - at), on_read, NULL);
	}
}

ZTEST(ti_frame, test_bytes_lost_in_a_frame_lose_only_that_frame)
{
	/* Before, the short frame ran on into the next, was read from the wrong bytes, and the next was lost */
	for (size_t chunk = 1; chunk <= 256; chunk *= 4) {
		for (size_t lost = 1; lost <= 40; lost++) {
			for (size_t pos = TI_FRAME_HEADER_LEN; pos + lost <= TI_FRAME_HEADER_LEN + 8 + TI_TRACK_LEN; pos += 23) {
				size_t len = put_frame(0, 1, pos, lost);

				len = put_frame(len, 2, 0, 0);
				len = put_frame(len, 3, 0, 0);
				feed(len, chunk);
				zassert_equal(n_bad, 0, "lost %u at %u", (unsigned)lost, (unsigned)pos);
				zassert_equal(n_read, 2, "lost %u at %u: %d read", (unsigned)lost, (unsigned)pos, n_read);
				zassert_equal(read_frames[0], 2);
				zassert_equal(read_frames[1], 3);
			}
		}
	}
}

ZTEST(ti_frame, test_a_whole_frame_whose_points_look_like_a_magic_is_read)
{
	/* Codex's review 16: the point's bytes were taken for the next frame, and frame 10 was lost */
	for (size_t chunk = 1; chunk <= 256; chunk *= 4) {
		size_t len = put_extra_frame(0, 10, 0, 0, MAGIC_POINT);

		len = put_frame(len, 11, 0, 0);
		feed(len, chunk);
		zassert_equal(n_bad, 0);
		zassert_equal(n_read, 2, "chunk %u: %d read", (unsigned)chunk, n_read);
		zassert_equal(read_frames[0], 10);
		zassert_equal(read_frames[1], 11);
	}
}

ZTEST(ti_frame, test_the_longest_frame_short_of_a_few_bytes_loses_only_itself)
{
	/* Codex's review 16: full, the framer waited for bytes it had no room for, for ever */
	for (size_t lost = 1; lost <= 8; lost++) {
		size_t len = put_extra_frame(0, 1, TI_FRAME_MAX_LEN - lost, lost, LONGEST);

		len = put_frame(len, 2, 0, 0);
		len = put_frame(len, 3, 0, 0);
		feed(len, 64);
		zassert_equal(n_read, 2, "lost %u: %d read", (unsigned)lost, n_read);
		zassert_equal(read_frames[0], 2);
		zassert_equal(read_frames[1], 3);
	}
	size_t len = put_extra_frame(0, 1, 0, 0, LONGEST);   /* and whole, it is read */

	len = put_frame(len, 2, 0, 0);
	feed(len, 64);
	zassert_equal(n_read, 2, "%d read", n_read);
	zassert_equal(read_frames[0], 1);
}

/* Every frame that parses, with or without a track */
static uint32_t parsed[32];
static int n_parsed;

static void on_parsed(const uint8_t *data, size_t len, void *user)
{
	struct ti_targets t;

	ARG_UNUSED(user);
	if (ti_frame_parse_targets(data, len, &t) == 0 && n_parsed < (int)ARRAY_SIZE(parsed)) {
		parsed[n_parsed++] = t.frame;
	}
}

static void feed_parsed(size_t len, size_t chunk)
{
	static struct ti_framer framer;

	ti_framer_init(&framer);
	n_parsed = 0;
	for (size_t at = 0; at < len; at += chunk) {
		ti_framer_feed(&framer, &stream[at], MIN(chunk, len - at), on_parsed, NULL);
	}
}

ZTEST(ti_frame, test_a_byte_lost_from_a_frames_header_loses_only_that_frame)
{
	/* Codex's review 17: one byte lost at the start of frame 10's platform field read it as an empty frame, and
	 * frame 11 was lost with it; any field of its header, after the magic */
	for (size_t pos = 8; pos < TI_FRAME_HEADER_LEN; pos++) {
		for (size_t chunk = 1; chunk <= 64; chunk *= 8) {
			size_t len = put_frame(0, 10, pos, 1);

			len = put_frame(len, 11, 0, 0);
			len = put_frame(len, 12, 0, 0);
			feed_parsed(len, chunk);
			zassert_true(n_parsed >= 2, "lost at %u, chunk %u: %d parsed", (unsigned)pos, (unsigned)chunk, n_parsed);
			zassert_equal(parsed[n_parsed - 2], 11, "lost at %u, chunk %u", (unsigned)pos, (unsigned)chunk);
			zassert_equal(parsed[n_parsed - 1], 12, "lost at %u, chunk %u", (unsigned)pos, (unsigned)chunk);
			for (int k = 0; k < n_parsed - 2; k++) {
				zassert_not_equal(parsed[k], 0, "lost at %u: a frame read from shifted bytes", (unsigned)pos);
			}
		}
	}
}

ZTEST(ti_frame, test_a_byte_lost_from_a_short_frames_header_loses_only_that_frame)
{
	/* Codex's review 18: the same, with frames of 64 bytes (no TLVs), read the frame as a valid empty one and lost
	 * the next */
	for (size_t pos = 8; pos < TI_FRAME_HEADER_LEN; pos++) {
		for (size_t chunk = 1; chunk <= 64; chunk *= 8) {
			size_t len = put_extra_frame(0, 10, pos, 1, EMPTY);

			len = put_extra_frame(len, 11, 0, 0, EMPTY);
			len = put_extra_frame(len, 12, 0, 0, EMPTY);
			feed_parsed(len, chunk);
			zassert_true(n_parsed >= 2, "lost at %u, chunk %u: %d parsed", (unsigned)pos, (unsigned)chunk, n_parsed);
			zassert_equal(parsed[n_parsed - 2], 11, "lost at %u, chunk %u", (unsigned)pos, (unsigned)chunk);
			zassert_equal(parsed[n_parsed - 1], 12, "lost at %u, chunk %u", (unsigned)pos, (unsigned)chunk);
		}
	}
}

ZTEST(ti_frame, test_a_block_lost_the_length_of_the_next_frame_loses_only_that_frame)
{
	/* Codex's review 18B: 64 bytes lost from frame 10's body, frames 11 and 12 of 64 bytes: frame 12 began where 10
	 * said it ended, and 11 was taken for 10's body */
	for (size_t chunk = 1; chunk <= 64; chunk *= 8) {
		size_t len = put_frame(0, 10, TI_FRAME_HEADER_LEN + 8, 64);

		len = put_extra_frame(len, 11, 0, 0, EMPTY);
		len = put_extra_frame(len, 12, 0, 0, EMPTY);
		len = put_extra_frame(len, 13, 0, 0, EMPTY);
		feed_parsed(len, chunk);
		zassert_true(n_parsed >= 3, "chunk %u: %d parsed", (unsigned)chunk, n_parsed);
		zassert_equal(parsed[n_parsed - 3], 11, "chunk %u", (unsigned)chunk);
		zassert_equal(parsed[n_parsed - 2], 12, "chunk %u", (unsigned)chunk);
		zassert_equal(parsed[n_parsed - 1], 13, "chunk %u", (unsigned)chunk);
		for (int k = 0; k < n_parsed - 3; k++) {
			zassert_not_equal(parsed[k], 10, "frame 10, short, was read");
		}
	}
}

/* A frame of size bytes numbered number at at: its header, a TLV of a kind the parser passes over, random bytes */
static uint32_t seed = 1;

static uint32_t random_next(void)
{
	seed = seed * 1103515245u + 12345u;
	return seed >> 8;
}

static size_t put_random_frame(size_t at, uint32_t number, size_t size)
{
	static const uint8_t magic[8] = {0x02, 0x01, 0x04, 0x03, 0x06, 0x05, 0x08, 0x07};
	uint8_t *p = &stream[at];

	memset(p, 0, size);
	memcpy(p, magic, sizeof(magic));
	memcpy(p + 8, &(uint32_t){0x06050004}, 4);
	memcpy(p + 12, &(uint32_t){(uint32_t)size}, 4);
	memcpy(p + 16, &(uint32_t){0x6432}, 4);
	memcpy(p + 20, &number, 4);
	memcpy(p + 32, &(uint32_t){1}, 4);
	memcpy(p + 40, &(uint32_t){999}, 4);
	memcpy(p + 44, &(uint32_t){(uint32_t)(size - 48)}, 4);
	for (size_t k = 48; k < size; k++) {
		p[k] = (uint8_t)random_next();
	}
	return at + size;
}

ZTEST(ti_frame, test_a_block_lost_anywhere_never_loses_a_frame_it_did_not_reach)
{
	/* Random streams: frames of 64 to 544 bytes, one block of up to 400 lost from one of them on, the stream going on
	 * after as the radar's does. Every frame the block did not reach is read once (Codex's reviews 16 to 18B). */
	seed = 1;
	for (int trial = 0; trial < 500; trial++) {
		size_t at = 0, starts[10], sizes[10];
		int frames = 4 + random_next() % 6;
		int victim = random_next() % (frames - 1);

		for (int k = 0; k < frames; k++) {
			sizes[k] = 64 + 32 * (random_next() % 16);
			starts[k] = at;
			at = put_random_frame(at, 10 + k, sizes[k]);
		}
		size_t from = starts[victim] + 8 + random_next() % (sizes[victim] - 8);
		size_t lost = 1 + random_next() % MIN(at - from - 1, (size_t)400);

		memmove(&stream[from], &stream[from + lost], at - from - lost);
		at -= lost;
		for (int k = 0; k < 12; k++) {
			at = put_random_frame(at, 100 + k, 64);
		}
		feed_parsed(at, 1 + random_next() % 300);
		for (int k = 0; k < frames; k++) {
			bool reached = starts[k] < from + lost && from < starts[k] + sizes[k];
			int times = 0;

			for (int j = 0; j < n_parsed; j++) {
				times += parsed[j] == (uint32_t)(10 + k);
			}
			zassert_true(reached || times == 1, "trial %d: frame %d read %d times", trial, 10 + k, times);
		}
	}
}

/* The stream fed in chunk-byte pieces, the framer told of a gap before byte gap_at */
static void feed_with_gap(size_t len, size_t gap_at, size_t chunk)
{
	static struct ti_framer framer;

	ti_framer_init(&framer);
	n_parsed = 0;
	for (size_t at = 0; at < len;) {
		size_t take = MIN(chunk, len - at);

		if (at < gap_at && at + take > gap_at) {
			take = gap_at - at;
		}
		ti_framer_feed(&framer, &stream[at], take, on_parsed, NULL);
		at += take;
		if (at == gap_at) {
			ti_framer_gap(&framer, on_parsed, NULL);
		}
	}
}

ZTEST(ti_frame, test_a_gap_the_uart_saw_drops_the_frame_it_cut_and_nothing_else)
{
	/* Codex's review 19A: bytes lost across the end of a frame left one that read as whole, its track from the next
	 * frame's bytes. Told where bytes were lost, the frame cut there goes, whatever the bytes after it make */
	for (size_t chunk = 1; chunk <= 64; chunk *= 8) {
		for (size_t lost = 1; lost <= 200; lost += 13) {
			size_t len = put_frame(0, 10, 0, 0);
			size_t cut = len + 60;   /* in frame 11, after its header */

			len = put_frame(len, 11, 0, 0);
			len = put_frame(len, 12, 0, 0);
			len = put_frame(len, 13, 0, 0);
			memmove(&stream[cut], &stream[cut + lost], len - cut - lost);
			len -= lost;
			feed_with_gap(len, cut, chunk);
			bool ten = false, eleven = false;

			for (int k = 0; k < n_parsed; k++) {
				ten |= parsed[k] == 10;
				eleven |= parsed[k] == 11;
			}
			zassert_true(ten, "lost %u, chunk %u: the frame before the gap is read", (unsigned)lost, (unsigned)chunk);
			zassert_false(eleven, "lost %u, chunk %u: the frame the gap cut is not", (unsigned)lost, (unsigned)chunk);
			zassert_equal(parsed[n_parsed - 1], 13, "lost %u, chunk %u", (unsigned)lost, (unsigned)chunk);
		}
	}
}

ZTEST(ti_frame, test_a_gap_just_after_a_whole_frame_loses_nothing_of_it)
{
	size_t len = put_frame(0, 10, 0, 0);
	size_t cut = len;

	len = put_frame(len, 11, 0, 0);
	feed_with_gap(len, cut, 7);
	zassert_equal(n_parsed, 2);
	zassert_equal(parsed[0], 10);
	zassert_equal(parsed[1], 11);
}

ZTEST(ti_frame, test_an_empty_frame_is_read_and_so_is_the_next)
{
	size_t len = put_extra_frame(0, 20, 0, 0, EMPTY);

	len = put_frame(len, 21, 0, 0);
	feed_parsed(len, 1);
	zassert_equal(n_parsed, 2);
	zassert_equal(parsed[0], 20);
	zassert_equal(parsed[1], 21);
}

ZTEST(ti_frame, test_a_frame_ending_like_a_magic_waits_for_the_next_and_both_are_read)
{
	size_t len = put_frame(0, 1, 0, 0);

	stream[len - 2] = 0x02;   /* its last bytes, its own: the start of a magic */
	stream[len - 1] = 0x01;
	len = put_frame(len, 2, 0, 0);
	feed(len, 1);
	zassert_equal(n_read, 2);
	zassert_equal(read_frames[0], 1);
	zassert_equal(read_frames[1], 2);
}

/*
 * The UART's side (rx_gaps.c), as radar_ctrl.c uses it: the stream here is what went into the ring, positions are
 * counts of it, and the radar thread takes bytes as pump_stream does (Codex's review 20C).
 */
static struct rx_gaps gaps;
static struct ti_framer gap_framer;
static uint32_t taken;   /* ring_out */

static void gaps_start(void)
{
	memset(&gaps, 0, sizeof(gaps));
	ti_framer_init(&gap_framer);
	taken = 0;
	n_parsed = 0;
}

/* The radar thread, with in bytes put into the ring so far */
static void pump_to(uint32_t in, size_t chunk, int64_t now_ms)
{
	ARG_UNUSED(now_ms);
	while (true) {
		uint32_t want = rx_gaps_readable(&gaps, taken, chunk, in);

		if (want == 0) {
			return;
		}
		rx_gaps_feed(&gaps, &gap_framer, &stream[taken], want, taken, on_parsed, NULL);
		taken += want;
	}
}

static bool was_parsed(uint32_t number)
{
	for (int k = 0; k < n_parsed; k++) {
		if (parsed[k] == number) {
			return true;
		}
	}
	return false;
}

ZTEST(ti_frame, test_the_ring_full_again_and_again_at_one_place_is_one_gap)
{
	gaps_start();
	size_t len = put_frame(0, 10, 0, 0);
	size_t cut = len + 60;

	len = put_frame(len, 11, 60, 100);   /* 100 bytes of frame 11 never went in */
	len = put_frame(len, 12, 0, 0);
	len = put_frame(len, 13, 0, 0);
	for (int k = 0; k < 9; k++) {
		rx_gaps_lost(&gaps, cut, cut);   /* batch after batch refused, nothing taken between */
	}
	zassert_equal(gaps.put - gaps.got, 1, "one gap, not nine");
	pump_to(len, 64, 0);
	zassert_true(was_parsed(10));
	zassert_false(was_parsed(11));
	zassert_true(was_parsed(12) && was_parsed(13));
}

ZTEST(ti_frame, test_a_loss_with_no_room_left_is_not_passed_by)
{
	/* Codex's review 20C: eight gaps waiting, the ninth was not kept, and the frame it cut went on as whole */
	gaps_start();
	size_t len = put_frame(0, 0, 0, 0);
	size_t cuts[9];

	for (uint32_t number = 1; number <= 10; number++) {
		if (number <= 8 || number == 10) {
			cuts[number <= 8 ? number - 1 : 8] = len + 60;
			len = put_frame(len, number, 60, 30);
		} else {
			len = put_frame(len, number, 0, 0);
		}
	}
	len = put_frame(len, 11, 0, 0);
	len = put_frame(len, 12, 0, 0);
	for (int k = 0; k < 9; k++) {
		rx_gaps_lost(&gaps, cuts[k], cuts[k]);
	}
	zassert_equal(gaps.put - gaps.got, RX_GAPS);
	zassert_equal(gaps.merged, 1);
	pump_to(len, 64, 0);
	zassert_true(was_parsed(0));
	for (uint32_t number = 1; number <= 10; number++) {
		zassert_false(was_parsed(number), "frame %u: cut, or between two cuts with no room to tell them apart",
			      (unsigned)number);
	}
	zassert_true(was_parsed(11) && was_parsed(12), "read again from the next whole frame");
}

ZTEST(ti_frame, test_what_a_stopped_reception_still_hands_over_is_let_go)
{
	/* The driver says UART_RX_STOPPED, then hands over what was left of that reception, then UART_RX_DISABLED, and
	 * nowhere which byte was wrong. Here the rest of frame 11 and all of frame 12 come after the stop, frame 12
	 * looking whole with one byte wrong */
	for (size_t chunk = 1; chunk <= 64; chunk *= 8) {
		gaps_start();
		size_t len = put_frame(0, 10, 0, 0);
		uint32_t stopped = len + 100;   /* in frame 11 */

		len = put_frame(len, 11, 0, 0);
		size_t twelve = len;

		len = put_frame(len, 12, 0, 0);   /* all of it in what the stopped reception still hands over */
		stream[twelve + 60] ^= 0x40;      /* in its track: it parses, wrong */
		uint32_t ended = len;

		len = put_frame(len, 13, 0, 0);
		len = put_frame(len, 14, 0, 0);
		pump_to(stopped, chunk, 0);            /* handed over before the error */
		rx_gaps_stopped(&gaps, stopped, 0);
		pump_to(ended, chunk, 10);             /* the rest of that reception: none of it is read yet */
		zassert_equal(taken, stopped, "chunk %u: nothing past the stop", (unsigned)chunk);
		rx_gaps_disabled(&gaps, ended);
		pump_to(len, chunk, 20);               /* received again */
		zassert_true(was_parsed(10), "chunk %u", (unsigned)chunk);
		zassert_false(was_parsed(11), "chunk %u: the frame it stopped in", (unsigned)chunk);
		zassert_false(was_parsed(12), "chunk %u: a frame in what it handed over after, looking whole", (unsigned)chunk);
		zassert_true(was_parsed(13) && was_parsed(14), "chunk %u: received again", (unsigned)chunk);
	}
}

ZTEST(ti_frame, test_a_stop_the_driver_leaves_open_lets_nothing_through_until_it_ends)
{
	/* Codex's review 21B: ended for it after 200 ms, the last of that reception, coming at 201 ms, went to the framer.
	 * Now the time only has the radar thread end the reception (radar_ctrl.c); until it has ended nothing is read */
	gaps_start();
	size_t len = put_frame(0, 10, 0, 0);
	uint32_t stopped = len + 50;

	len = put_frame(len, 11, 0, 0);
	pump_to(stopped, 64, 0);
	rx_gaps_stopped(&gaps, stopped, 0);
	zassert_false(rx_gaps_stop_overdue(&gaps, RX_STOP_SETTLE_MS - 1));
	zassert_true(rx_gaps_stop_overdue(&gaps, RX_STOP_SETTLE_MS));
	pump_to(len, 64, RX_STOP_SETTLE_MS);
	len = put_frame(len, 12, 0, 0);           /* the last of that reception, after the time */
	pump_to(len, 64, RX_STOP_SETTLE_MS + 1);
	zassert_equal(taken, stopped, "nothing past the stop while it is open");
	rx_gaps_disabled(&gaps, len);             /* ended, by the driver or for it */
	zassert_false(rx_gaps_stop_overdue(&gaps, RX_STOP_SETTLE_MS + 2));
	len = put_frame(len, 13, 0, 0);
	len = put_frame(len, 14, 0, 0);
	pump_to(len, 64, RX_STOP_SETTLE_MS + 20);
	zassert_true(was_parsed(10));
	zassert_false(was_parsed(11) || was_parsed(12), "of the reception that stopped");
	zassert_true(was_parsed(13) && was_parsed(14), "received again");
}

ZTEST(ti_frame, test_the_ring_full_in_what_a_stopped_reception_hands_over_keeps_the_stop)
{
	/* Codex's review 21B: the ring full in the tail put a gap there first, and the stop's stretch merged into it kept
	 * only its later start: frame 12 of the stopped reception went to the framer */
	gaps_start();
	size_t len = put_frame(0, 10, 0, 0);
	uint32_t stopped = len + 100;

	len = put_frame(len, 11, 0, 0);
	len = put_frame(len, 12, 0, 0);
	uint32_t full = len - 40;                 /* in frame 12 */

	pump_to(stopped, 64, 0);
	rx_gaps_stopped(&gaps, stopped, 0);
	rx_gaps_lost(&gaps, full, full);
	rx_gaps_lost(&gaps, full + 10, full + 10);
	rx_gaps_disabled(&gaps, len);
	len = put_frame(len, 13, 0, 0);
	len = put_frame(len, 14, 0, 0);
	pump_to(len, 64, 10);
	zassert_true(was_parsed(10));
	zassert_false(was_parsed(11) || was_parsed(12), "of the reception that stopped");
	zassert_true(was_parsed(13) && was_parsed(14));
}

ZTEST(ti_frame, test_a_stop_reported_between_the_look_and_the_take_lets_nothing_through)
{
	/* Codex's review 21B: told 256 bytes could be taken, then the stop and its tail came, and they were taken */
	gaps_start();
	size_t len = put_frame(0, 10, 0, 0);
	uint32_t stopped = len + 100;

	len = put_frame(len, 11, 0, 0);
	len = put_frame(len, 12, 0, 0);
	uint32_t ended = len;

	pump_to(len - (len - stopped), 64, 0);    /* all up to the stop taken */
	uint32_t want = rx_gaps_readable(&gaps, taken, 256, stopped);   /* ring_in read: nothing more yet */

	rx_gaps_stopped(&gaps, stopped, 0);       /* then, before the take, the stop and the tail */
	zassert_equal(want, 0, "only what was in when ring_in was read");
	pump_to(ended, 64, 1);
	zassert_equal(taken, stopped);
	rx_gaps_disabled(&gaps, ended);
	len = put_frame(len, 13, 0, 0);
	pump_to(len, 64, 2);
	zassert_false(was_parsed(11) || was_parsed(12));
	zassert_true(was_parsed(10) && was_parsed(13));
}

ZTEST(ti_frame, test_a_reception_ended_with_no_stop_is_a_boundary)
{
	/* Codex's review 22B: its last buffer full and no next one, the driver ends the reception with UART_RX_DISABLED
	 * alone; what came after it was read on from it, and frame 11, half from each reception, went to the framer */
	for (size_t chunk = 1; chunk <= 64; chunk *= 8) {
		gaps_start();
		size_t len = put_frame(0, 10, 0, 0);
		uint32_t ended = len + 80;          /* in frame 11 */

		len = put_frame(len, 11, 0, 0);
		len = put_frame(len, 12, 0, 0);
		pump_to(ended, chunk, 0);
		rx_gaps_disabled(&gaps, ended);      /* no stop before it */
		pump_to(len, chunk, 1);              /* received again: here the rest of 11 stands for what came then */
		zassert_true(was_parsed(10), "chunk %u", (unsigned)chunk);
		zassert_false(was_parsed(11), "chunk %u: half from each reception", (unsigned)chunk);
		zassert_true(was_parsed(12), "chunk %u: read again from the next whole frame", (unsigned)chunk);
	}
}

ZTEST(ti_frame, test_a_stop_and_its_end_are_one_gap)
{
	gaps_start();
	size_t len = put_frame(0, 10, 0, 0);
	uint32_t stopped = len + 50;

	len = put_frame(len, 11, 0, 0);
	pump_to(stopped, 64, 0);
	rx_gaps_stopped(&gaps, stopped, 0);
	rx_gaps_disabled(&gaps, len);
	zassert_equal(gaps.put - gaps.got, 1, "the stop's stretch, not that and a boundary");
	rx_gaps_disabled(&gaps, len);           /* asked to again: the same place */
	zassert_equal(gaps.put - gaps.got, 1);
}

ZTEST(ti_frame, test_what_was_in_before_a_stop_still_goes)
{
	gaps_start();
	size_t len = put_frame(0, 10, 0, 0);
	size_t eleven = len;

	len = put_frame(len, 11, 0, 0);
	uint32_t stopped = len + 30;               /* in frame 12 */

	uint32_t want = rx_gaps_readable(&gaps, 0, 4096, (uint32_t)eleven + 40);
	zassert_equal(want, eleven + 40, "what was in when ring_in was read");
	len = put_frame(len, 12, 0, 0);
	pump_to(stopped, 64, 0);
	rx_gaps_stopped(&gaps, stopped, 0);
	rx_gaps_disabled(&gaps, len);
	pump_to(len, 64, 1);
	zassert_true(was_parsed(10) && was_parsed(11), "whole before the stop");
	zassert_false(was_parsed(12));
}

ZTEST(ti_frame, test_a_gap_after_a_whole_frame_through_the_uarts_side_loses_nothing)
{
	gaps_start();
	size_t len = put_frame(0, 10, 0, 0);

	rx_gaps_lost(&gaps, len, len);
	len = put_frame(len, 11, 0, 0);
	pump_to(len, 7, 0);
	zassert_equal(n_parsed, 2);
	zassert_true(was_parsed(10) && was_parsed(11));
}

ZTEST_SUITE(ti_frame, NULL, NULL, NULL, NULL, NULL);
