/*
 * Framer and parser for the TI xWRL6432 SDK 5.5.3 UART output.
 *
 * Frame layout: 40-byte header (8-byte magic, then version, total length,
 * platform, frame number, CPU cycles, detected objects, TLV count, subframe,
 * all u32), followed by TLVs (u32 type, u32 payload length, payload).
 */

#ifndef TI_FRAME_H_
#define TI_FRAME_H_

#include <stddef.h>
#include <stdint.h>

#include "s2i_ble.h"

#define TI_FRAME_HEADER_LEN 40
#define TI_FRAME_MAX_LEN    4096
#define TI_FRAME_MAX_TLVS   128

#define TI_NEAR_TRACK_M   0.8f /* points this close belong to the person */
#define TI_FAST_POINT_M_S 0.3f /* slower points are the standing body */
/*
 * An arm is thin and sticks up: a few points well above the rest of the body.
 * Far off the height grid is about range / 8, so 0.5 m at 4 m, and a head
 * lands one step above the chest while a raised hand lands two.
 */
#define TI_ARM_ABOVE_M    0.7f
#define TI_ARM_MOVING_M_S 0.1f /* a hand waving sideways barely moves along the beam */

#define TI_TLV_POINTS     301
#define TI_POINTS_HEADER_LEN 20 /* four float units, two u16 counts */
#define TI_POINT_LEN      10 /* i16 x, y, z, doppler, u8 snr, noise */
#define TI_TLV_TRACKS     308
#define TI_TLV_TRACKS_ALT 1010
#define TI_TRACK_LEN      112 /* u32 id + 27 floats */
#define TI_TLV_STATS      306 /* u32 processing and sending time in us, then power and temperature (motion_detect.h) */
#define TI_STATS_LEN      8   /* the two times */

struct ti_framer {
	/* a frame, and room past its end for what follows it and the header of one begun before it (B-036) */
	uint8_t buf[TI_FRAME_MAX_LEN + TI_FRAME_HEADER_LEN];
	size_t len;
	uint32_t frames;
	uint32_t resync_bytes;
	uint32_t invalid_headers;
	uint32_t cut_frames; /* frames cut short by bytes lost on the UART: the next one's magic came first */
	uint32_t gaps;       /* places the UART said bytes were lost (ti_framer_gap) */
	size_t scanned;      /* how far into buf no magic but the first was found, so each byte is looked at once */
};

/* Called for every complete frame; data is only valid during the call. */
typedef void (*ti_frame_cb)(const uint8_t *frame, size_t len, void *user);

void ti_framer_init(struct ti_framer *f);

/* Feed raw UART bytes; calls cb once per complete frame found. */
void ti_framer_feed(struct ti_framer *f, const uint8_t *data, size_t len, ti_frame_cb cb,
		    void *user);

/*
 * Bytes were lost here: the UART or the ring before the framer said so. Whole frames before it still go to cb; the frame
 * it cut does not, and what comes after is read from the next magic. Without it, bytes lost across the end of a frame
 * could leave one that reads as whole, its tracks from the wrong bytes (Codex's review 19A, B-036).
 */
void ti_framer_gap(struct ti_framer *f, ti_frame_cb cb, void *user);

struct ti_targets {
	uint32_t frame;
	uint8_t n;          /* targets stored in t[] */
	uint32_t n_total;   /* targets in the frame, may exceed S2I_MAX_TARGETS */
	uint32_t range_errors; /* targets dropped, ids above 255, values clamped to i16 */
	uint16_t n_points;  /* points in the frame's point cloud; TI sends at most 100 */
	uint32_t processing_us; /* the radar's own time between frames processing, 0 without its stats */
	uint32_t sending_us;    /* and sending the frame before, which with the chirps must fit in a frame */
	uint8_t n_kept;     /* of those, in points[] */
	struct s2i_point points[S2I_MAX_POINTS];
	struct s2i_target t[S2I_MAX_TARGETS];
	uint8_t n_motion;   /* summaries in motion[], one per track */
	struct s2i_motion motion[S2I_MAX_TARGETS]; /* points near each track, the nearest first */
};

/*
 * Extract the track list from one complete frame.
 * Returns 0 on success (a frame without a track TLV has n = 0), or a
 * negative errno if the frame is malformed.
 */
int ti_frame_parse_targets(const uint8_t *frame, size_t len, struct ti_targets *out);

#endif /* TI_FRAME_H_ */
