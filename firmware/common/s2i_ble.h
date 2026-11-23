/*
 * S2I BLE interface shared by the gateway and the XIAO nodes (interface v1).
 *
 * Agreed in 01-Project-Plan section 6. All multi-byte fields are little
 * endian and are encoded/decoded field by field with the helpers below; do
 * not memcpy C structs onto the wire. Positions are TI sensor coordinates
 * (no room transform) in mm.
 */

#ifndef S2I_BLE_H_
#define S2I_BLE_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <zephyr/bluetooth/uuid.h>
#include <zephyr/sys/byteorder.h>

#define S2I_BLE_FORMAT_VERSION 1

#define S2I_UUID(id) BT_UUID_128_ENCODE((id), 0x760d, 0x4b95, 0xa9c4, 0x790ade7bd708ULL)

/* Radar node (peripheral). */
#define S2I_UUID_RADAR_SVC_VAL     S2I_UUID(0x68d50001)
#define S2I_UUID_RADAR_TARGETS_VAL S2I_UUID(0x68d50002) /* notify */
#define S2I_UUID_RADAR_STATUS_VAL  S2I_UUID(0x68d50003) /* read + notify */
#define S2I_UUID_RADAR_POINTS_VAL  S2I_UUID(0x68d50004) /* notify, from 11/2 */

/* Light node (peripheral). */
#define S2I_UUID_LIGHT_SVC_VAL     S2I_UUID(0x68d51001)
#define S2I_UUID_LIGHT_COMMAND_VAL S2I_UUID(0x68d51002) /* write with response */
#define S2I_UUID_LIGHT_ACK_VAL     S2I_UUID(0x68d51003) /* notify */

/* Audio node (peripheral), from 11/21: the speaker node's microphone and speech go through the gateway; the computer
 * is not connected to it. The gateway passes each value on as it is, in LAN AUDIO (up) and AUDIO_COMMAND (down). */
#define S2I_UUID_AUDIO_SVC_VAL  S2I_UUID(0x68d52001)
#define S2I_UUID_AUDIO_UP_VAL   S2I_UUID(0x68d52002) /* notify: microphone frames and status */
#define S2I_UUID_AUDIO_DOWN_VAL S2I_UUID(0x68d52003) /* write without response: speech and commands */

#define S2I_RADAR_DEVICE_NAME "S2I-Radar"
#define S2I_LIGHT_DEVICE_NAME "S2I-Light"
#define S2I_AUDIO_DEVICE_NAME "S2I-Audio"

/*
 * Audio frames. Speech is 16 kHz mono in IMA ADPCM, 4 bits a sample, two samples a byte with the earlier one in the low
 * nibble. Each frame carries the coder's state at its start (predictor s16 LE, step index u8), so a lost frame is only
 * a gap. All fields little endian; the first byte is the frame's type.
 *   up    MIC     type 1, seq u16, flags u8 (bit 0 frames lost before this one, bit 1 the speaker was sounding,
 *                 bit 2 the first frame after a quiet spell not sent: the frames between were not lost), predictor,
 *                 index, S2I_AUDIO_MIC_SAMPLES samples. seq counts every frame heard, sent or not.
 *   up    STATUS  type 2, the 30-byte status of audio_node/src/audio_link.h
 *   down  PCM     type 0, seq u16, predictor, index, up to S2I_AUDIO_DOWN_MAX_SAMPLES samples
 *   down  END 1, STOP 2: type, seq u16
 *   down  SOUND   type 3, seq u16, sound u8, repeat u8
 *   down  VOLUME  type 4, seq u16, level u8 (0..100)
 *   down  MIC     type 5, seq u16, mode u8: 0 the microphone is not sent, 1 all of it, 2 only while someone speaks
 *                 (from 11/21; the half second before they start goes too)
 */
#define S2I_AUDIO_FRAME_MAX       244 /* one ATT value at MTU 247 */
#define S2I_AUDIO_UP_MIC          1
#define S2I_AUDIO_UP_STATUS       2
#define S2I_AUDIO_MIC_SAMPLES     320 /* 20 ms */
#define S2I_AUDIO_MIC_HDR_LEN     7
#define S2I_AUDIO_MIC_LEN         (S2I_AUDIO_MIC_HDR_LEN + S2I_AUDIO_MIC_SAMPLES / 2) /* 167 */
#define S2I_AUDIO_MIN_MTU         (S2I_AUDIO_MIC_LEN + 3)
#define S2I_AUDIO_MIC_GAP         0x01
#define S2I_AUDIO_MIC_PLAYING     0x02
#define S2I_AUDIO_MIC_RESUMED     0x04
#define S2I_AUDIO_MIC_OFF         0
#define S2I_AUDIO_MIC_ALWAYS      1
#define S2I_AUDIO_MIC_SPEECH      2
#define S2I_AUDIO_DOWN_PCM        0
#define S2I_AUDIO_DOWN_END        1
#define S2I_AUDIO_DOWN_STOP       2
#define S2I_AUDIO_DOWN_SOUND      3
#define S2I_AUDIO_DOWN_VOLUME     4
#define S2I_AUDIO_DOWN_MIC        5
#define S2I_AUDIO_DOWN_HDR_LEN    3
#define S2I_SUBSCRIBE_WAIT_MS 10000 /* a central subscribed to nothing by then is let go (B-085) */
#define S2I_AUDIO_PCM_HDR_LEN     6
#define S2I_AUDIO_DOWN_MAX_SAMPLES S2I_AUDIO_MIC_SAMPLES /* the Hub sends speech 20 ms a frame */
#define S2I_AUDIO_DOWN_FRAME_MAX   (S2I_AUDIO_PCM_HDR_LEN + S2I_AUDIO_DOWN_MAX_SAMPLES / 2) /* 166 */

/* Gateway requests this ATT MTU; targets need at least S2I_TARGETS_MIN_MTU. */
#define S2I_ATT_MTU_TARGET 247

enum s2i_source {
	S2I_SOURCE_LIVE_RADAR = 0,
	S2I_SOURCE_REPLAY = 1,
	S2I_SOURCE_SYNTHETIC = 2,
};

/* ---- targets: 9-byte header + 13 bytes per target, at most 12 targets ---- */

#define S2I_MAX_TARGETS     12
#define S2I_TARGETS_HDR_LEN 9
#define S2I_TARGET_LEN      13
#define S2I_TARGETS_LEN(n)  (S2I_TARGETS_HDR_LEN + (n) * S2I_TARGET_LEN)
#define S2I_TARGETS_MAX_LEN S2I_TARGETS_LEN(S2I_MAX_TARGETS) /* 165 */
#define S2I_TARGETS_MIN_MTU (S2I_TARGETS_MAX_LEN + 3)        /* 168 */

struct s2i_target {
	uint8_t id;      /* TI track id */
	int16_t x_mm;
	int16_t y_mm;
	int16_t z_mm;
	int16_t vx_mm_s;
	int16_t vy_mm_s;
	int16_t vz_mm_s;
};

/*
 * A frame may end with reserved entries instead of tracks: the radar node's
 * summary of the points near each track, the nearest track's at id 254 and the
 * next ones at 253, 252 and down. Ids stay unique, which is all the gateway
 * checks before forwarding the list, so the summaries need no gateway change.
 * Those that do not fit after the tracks are left out, the furthest first.
 * Nodes before 11/2 send the nearest track's summary only.
 */
#define S2I_MOTION_TARGET_ID 254
#define S2I_MOTION_TARGET_FIRST (S2I_MOTION_TARGET_ID - S2I_MAX_TARGETS + 1) /* ids from here up are summaries */

struct s2i_motion {
	uint8_t track;      /* TI track id the points belong to */
	uint8_t near;       /* points close to that track */
	uint8_t toward;     /* of those, moving fast toward the radar */
	uint8_t away;       /* of those, moving fast away from it */
	int16_t mean_mm_s;  /* mean radial speed of the fast points */
	int16_t height_mm;  /* mean height of the near points, 0 if not measured */
	int16_t top_mm;     /* highest near point, 0 if not measured */
	uint8_t raised;     /* near points well above the others: an arm, not the body. 0 before 11/2 */
	uint8_t raised_moving; /* of those, moving at all */
};

/* index 0 is the nearest track's summary. */
static inline void s2i_motion_to_target(const struct s2i_motion *m, uint8_t index, struct s2i_target *t)
{
	t->id = S2I_MOTION_TARGET_ID - index;
	t->x_mm = (int16_t)(m->track | ((uint16_t)m->near << 8));
	t->y_mm = (int16_t)(m->toward | ((uint16_t)m->away << 8));
	t->z_mm = m->mean_mm_s;
	t->vx_mm_s = m->height_mm;
	t->vy_mm_s = m->top_mm;
	t->vz_mm_s = (int16_t)(m->raised | ((uint16_t)m->raised_moving << 8));
}

struct s2i_targets {
	uint8_t source;  /* enum s2i_source */
	uint16_t seq;    /* node send counter, wraps at 2^16 */
	uint32_t frame;  /* TI frame number */
	uint8_t n;       /* 0 is a valid "no targets" frame */
	struct s2i_target t[S2I_MAX_TARGETS];
};

/* Returns the encoded length, or 0 if n is out of range or buf is too small. */
static inline size_t s2i_targets_encode(const struct s2i_targets *m, uint8_t *buf, size_t size)
{
	size_t len = S2I_TARGETS_LEN(m->n);

	if (m->n > S2I_MAX_TARGETS || size < len) {
		return 0;
	}
	buf[0] = S2I_BLE_FORMAT_VERSION;
	buf[1] = m->source;
	sys_put_le16(m->seq, &buf[2]);
	sys_put_le32(m->frame, &buf[4]);
	buf[8] = m->n;
	for (uint8_t i = 0; i < m->n; i++) {
		uint8_t *p = &buf[S2I_TARGETS_HDR_LEN + i * S2I_TARGET_LEN];
		const struct s2i_target *t = &m->t[i];

		p[0] = t->id;
		sys_put_le16((uint16_t)t->x_mm, &p[1]);
		sys_put_le16((uint16_t)t->y_mm, &p[3]);
		sys_put_le16((uint16_t)t->z_mm, &p[5]);
		sys_put_le16((uint16_t)t->vx_mm_s, &p[7]);
		sys_put_le16((uint16_t)t->vy_mm_s, &p[9]);
		sys_put_le16((uint16_t)t->vz_mm_s, &p[11]);
	}
	return len;
}

/* Returns false unless version, source, n <= 12 and len == 9 + 13 * n all hold. */
static inline bool s2i_targets_decode(const uint8_t *buf, size_t len, struct s2i_targets *m)
{
	if (len < S2I_TARGETS_HDR_LEN || buf[0] != S2I_BLE_FORMAT_VERSION ||
	    buf[1] > S2I_SOURCE_SYNTHETIC || buf[8] > S2I_MAX_TARGETS ||
	    len != S2I_TARGETS_LEN(buf[8])) {
		return false;
	}
	m->source = buf[1];
	m->seq = sys_get_le16(&buf[2]);
	m->frame = sys_get_le32(&buf[4]);
	m->n = buf[8];
	for (uint8_t i = 0; i < m->n; i++) {
		const uint8_t *p = &buf[S2I_TARGETS_HDR_LEN + i * S2I_TARGET_LEN];
		struct s2i_target *t = &m->t[i];

		t->id = p[0];
		t->x_mm = (int16_t)sys_get_le16(&p[1]);
		t->y_mm = (int16_t)sys_get_le16(&p[3]);
		t->z_mm = (int16_t)sys_get_le16(&p[5]);
		t->vx_mm_s = (int16_t)sys_get_le16(&p[7]);
		t->vy_mm_s = (int16_t)sys_get_le16(&p[9]);
		t->vz_mm_s = (int16_t)sys_get_le16(&p[11]);
	}
	return true;
}

/* ---- status: 51 bytes, sent once per second and readable ----
 * Nodes before 11/2 send the first 38, and before 11/3 the first 41. A reader takes any length from S2I_STATUS_MIN_LEN
 * to S2I_STATUS_MAX_LEN and leaves what it does not know, so a later field cuts no older reader off. Gateways before
 * 0.3.1 take 38 only.
 */

#define S2I_STATUS_MIN_LEN 38
#define S2I_STATUS_LEN     52   /* from 11/23 byte 51: the radar node's control state (S2I_RADAR_*) */
#define S2I_STATUS_MAX_LEN 64

enum s2i_radar_profile {
	S2I_PROFILE_STANDARD = 0,  /* range bins about 20 cm, out to 10 m */
	S2I_PROFILE_FINE = 1,      /* range bins about 10 cm, out to 5 m */
	S2I_PROFILE_FINE_TALL = 2, /* the same, with heights in 32 steps instead of 16 */
	S2I_PROFILE_NEAR_TALL = 3, /* range bins about 6.5 cm, out to 4 m, heights in 32 steps */
};

struct s2i_radar_status {
	uint8_t source;
	uint32_t boot_id;       /* changes every node boot; rebuild seq baseline */
	uint32_t uptime_ms;
	uint32_t rx_frames;     /* complete TI frames received over UART */
	uint32_t parse_errors;  /* frames rejected by the TLV parser */
	uint32_t uart_errors;
	uint32_t ble_drops;     /* frames not sent: link busy, MTU too small, not subscribed */
	uint32_t baud;
	uint32_t range_errors;  /* id > 255, value outside i16, or more than 12 targets */
	uint32_t resync_bytes;  /* bytes skipped while searching for a frame header */
	uint8_t profile;        /* enum s2i_radar_profile; standard from older nodes */
	uint16_t points_peak;   /* most points in one TI frame since the last status; 0 from older nodes */
	uint32_t processing_us; /* the radar's own longest processing between frames since the last status, and... */
	uint32_t sending_us;    /* ...its longest sending of a frame; with the chirps they fill the frame. 0 from older nodes */
	uint16_t frame_ms;      /* the frame period the radar was set to; 100 for older nodes */
	uint8_t radar_state;    /* S2I_RADAR_*: idle only once the radar's stream has gone quiet; unknown from older nodes */
};

/* What the radar node's control thread knows of the radar (radar_ctrl.h): the Hub says the radar has stopped only on
 * IDLE, which comes only once its stream has gone quiet (review of 11/23, B-040). */
#define S2I_RADAR_IDLE        0
#define S2I_RADAR_CONFIGURING 1
#define S2I_RADAR_STREAMING   2
#define S2I_RADAR_ERROR       3
#define S2I_RADAR_UNKNOWN     0xFF

static inline size_t s2i_status_encode(const struct s2i_radar_status *s, uint8_t *buf,
				       size_t size)
{
	if (size < S2I_STATUS_LEN) {
		return 0;
	}
	buf[38] = s->profile;
	sys_put_le16(s->points_peak, &buf[39]);
	sys_put_le32(s->processing_us, &buf[41]);
	sys_put_le32(s->sending_us, &buf[45]);
	sys_put_le16(s->frame_ms, &buf[49]);
	buf[51] = s->radar_state;
	buf[0] = S2I_BLE_FORMAT_VERSION;
	buf[1] = s->source;
	sys_put_le32(s->boot_id, &buf[2]);
	sys_put_le32(s->uptime_ms, &buf[6]);
	sys_put_le32(s->rx_frames, &buf[10]);
	sys_put_le32(s->parse_errors, &buf[14]);
	sys_put_le32(s->uart_errors, &buf[18]);
	sys_put_le32(s->ble_drops, &buf[22]);
	sys_put_le32(s->baud, &buf[26]);
	sys_put_le32(s->range_errors, &buf[30]);
	sys_put_le32(s->resync_bytes, &buf[34]);
	return S2I_STATUS_LEN;
}

static inline bool s2i_status_decode(const uint8_t *buf, size_t len, struct s2i_radar_status *s)
{
	if (len < S2I_STATUS_MIN_LEN || len > S2I_STATUS_MAX_LEN || buf[0] != S2I_BLE_FORMAT_VERSION ||
	    buf[1] > S2I_SOURCE_SYNTHETIC) {
		return false;
	}
	s->profile = len > 38 ? buf[38] : S2I_PROFILE_STANDARD;
	s->points_peak = len > 40 ? sys_get_le16(&buf[39]) : 0;
	s->processing_us = len > 48 ? sys_get_le32(&buf[41]) : 0;
	s->sending_us = len > 48 ? sys_get_le32(&buf[45]) : 0;
	s->frame_ms = len > 50 ? sys_get_le16(&buf[49]) : 100;
	s->radar_state = len > 51 ? buf[51] : S2I_RADAR_UNKNOWN;
	s->source = buf[1];
	s->boot_id = sys_get_le32(&buf[2]);
	s->uptime_ms = sys_get_le32(&buf[6]);
	s->rx_frames = sys_get_le32(&buf[10]);
	s->parse_errors = sys_get_le32(&buf[14]);
	s->uart_errors = sys_get_le32(&buf[18]);
	s->ble_drops = sys_get_le32(&buf[22]);
	s->baud = sys_get_le32(&buf[26]);
	s->range_errors = sys_get_le32(&buf[30]);
	s->resync_bytes = sys_get_le32(&buf[34]);
	return true;
}

/* ---- points: each frame's point cloud in parts, from 11/2 ----
 * An 8-byte header (version, TI frame, part, parts, n) and 8 bytes a point, at most 29 points a part so that a part
 * fits the 247-byte MTU. TI's demo sends at most 100 points a frame, so a frame takes at most 4 parts, and a frame
 * with none still sends one empty part. A gateway that does not subscribe gets none.
 */

#define S2I_MAX_POINTS       100
#define S2I_POINTS_HDR_LEN   8
#define S2I_POINT_LEN        8
#define S2I_POINTS_PER_PART  29
#define S2I_POINTS_MAX_PARTS 4
#define S2I_POINTS_LEN(n)    (S2I_POINTS_HDR_LEN + (n) * S2I_POINT_LEN)
#define S2I_POINTS_MAX_LEN   S2I_POINTS_LEN(S2I_POINTS_PER_PART) /* 240 */
#define S2I_POINT_SPEED_MM_S 50 /* one step of a point's speed */

struct s2i_point {
	int16_t x_mm;
	int16_t y_mm;
	int16_t z_mm;
	int8_t speed;   /* along the beam in steps of S2I_POINT_SPEED_MM_S, away from the radar positive */
	uint8_t snr_qdb; /* in quarter dB, as TI sends it */
};

struct s2i_points {
	uint32_t frame;
	uint8_t part;   /* 0 to parts - 1 */
	uint8_t parts;
	uint8_t n;
	struct s2i_point p[S2I_POINTS_PER_PART];
};

static inline size_t s2i_points_encode(const struct s2i_points *m, uint8_t *buf, size_t size)
{
	if (m->n > S2I_POINTS_PER_PART || m->part >= m->parts || m->parts > S2I_POINTS_MAX_PARTS ||
	    size < S2I_POINTS_LEN(m->n)) {
		return 0;
	}
	buf[0] = S2I_BLE_FORMAT_VERSION;
	sys_put_le32(m->frame, &buf[1]);
	buf[5] = m->part;
	buf[6] = m->parts;
	buf[7] = m->n;
	for (uint8_t i = 0; i < m->n; i++) {
		uint8_t *p = &buf[S2I_POINTS_HDR_LEN + i * S2I_POINT_LEN];

		sys_put_le16((uint16_t)m->p[i].x_mm, &p[0]);
		sys_put_le16((uint16_t)m->p[i].y_mm, &p[2]);
		sys_put_le16((uint16_t)m->p[i].z_mm, &p[4]);
		p[6] = (uint8_t)m->p[i].speed;
		p[7] = m->p[i].snr_qdb;
	}
	return S2I_POINTS_LEN(m->n);
}

/* Returns false unless the version, part < parts <= 4, n <= 29 and len == 8 + 8 * n all hold. */
static inline bool s2i_points_decode(const uint8_t *buf, size_t len, struct s2i_points *m)
{
	if (len < S2I_POINTS_HDR_LEN || buf[0] != S2I_BLE_FORMAT_VERSION || buf[5] >= buf[6] ||
	    buf[6] > S2I_POINTS_MAX_PARTS || buf[7] > S2I_POINTS_PER_PART || len != S2I_POINTS_LEN(buf[7])) {
		return false;
	}
	m->frame = sys_get_le32(&buf[1]);
	m->part = buf[5];
	m->parts = buf[6];
	m->n = buf[7];
	for (uint8_t i = 0; i < m->n; i++) {
		const uint8_t *p = &buf[S2I_POINTS_HDR_LEN + i * S2I_POINT_LEN];

		m->p[i].x_mm = (int16_t)sys_get_le16(&p[0]);
		m->p[i].y_mm = (int16_t)sys_get_le16(&p[2]);
		m->p[i].z_mm = (int16_t)sys_get_le16(&p[4]);
		m->p[i].speed = (int8_t)p[6];
		m->p[i].snr_qdb = p[7];
	}
	return true;
}

/* ---- light: command 7 bytes (write with response), ack 3 bytes (notify) ---- */

#define S2I_LIGHT_COMMAND_LEN 7
#define S2I_LIGHT_ACK_LEN     3
#define S2I_LIGHT_SEGMENTS    4
#define S2I_LIGHT_MAX_BRIGHTNESS 100

enum s2i_light_result {
	S2I_LIGHT_OK = 0,
	S2I_LIGHT_BAD_LENGTH = 1,
	S2I_LIGHT_BAD_VALUE = 2,
	S2I_LIGHT_BUSY = 3,
};

struct s2i_light_command {
	uint16_t seq;
	uint8_t segment_mask;   /* low 4 bits; 0 turns all segments off */
	uint8_t brightness;     /* 0..100 */
	uint8_t r;
	uint8_t g;
	uint8_t b;
};

static inline size_t s2i_light_command_encode(const struct s2i_light_command *c, uint8_t *buf,
					      size_t size)
{
	if (size < S2I_LIGHT_COMMAND_LEN) {
		return 0;
	}
	sys_put_le16(c->seq, &buf[0]);
	buf[2] = c->segment_mask;
	buf[3] = c->brightness;
	buf[4] = c->r;
	buf[5] = c->g;
	buf[6] = c->b;
	return S2I_LIGHT_COMMAND_LEN;
}

/* Returns S2I_LIGHT_OK or the result code the node should send back. */
static inline enum s2i_light_result s2i_light_command_decode(const uint8_t *buf, size_t len,
							     struct s2i_light_command *c)
{
	if (len != S2I_LIGHT_COMMAND_LEN) {
		return S2I_LIGHT_BAD_LENGTH;
	}
	c->seq = sys_get_le16(&buf[0]);
	c->segment_mask = buf[2];
	c->brightness = buf[3];
	c->r = buf[4];
	c->g = buf[5];
	c->b = buf[6];
	if ((c->segment_mask & 0xF0) || c->brightness > S2I_LIGHT_MAX_BRIGHTNESS) {
		return S2I_LIGHT_BAD_VALUE;
	}
	return S2I_LIGHT_OK;
}

/*
 * ---- light effect: 13 bytes (write with response), from 11/16 ----
 * Written to the same command characteristic as the 7-byte command, which
 * the node still takes as a steady colour. The node animates the effect by
 * itself; the gateway passes the bytes on unchanged; the ACK is unchanged.
 * Only pixels in the segments of segment_mask light; mask 0 is off.
 * speed 0..255 runs from slow to fast. param is per effect: WAVE and CHASE
 * direction (0 from the DIN end, 1 towards it), CHASE tail length in pixels
 * (bits 1-7, 0 for 4), SPOT centre. SPOT takes its half width from speed. The
 * spot's centre and half width are in 255ths of the strip from the DIN end, so
 * the sender need not know how many LEDs the strip has. colour 2 is BREATHE's
 * other colour, BLINK's off colour and CHASE's background.
 */
#define S2I_LIGHT_EFFECT_LEN 13
#define S2I_LIGHT_WRITE_MAX  S2I_LIGHT_EFFECT_LEN

enum s2i_light_effect {
	S2I_EFFECT_STATIC = 0,
	S2I_EFFECT_BREATHE = 1,
	S2I_EFFECT_BLINK = 2,
	S2I_EFFECT_SPECTRUM = 3, /* the whole strip through the colour wheel */
	S2I_EFFECT_WAVE = 4,     /* a rainbow flowing along the strip */
	S2I_EFFECT_CHASE = 5,    /* one light running along with a fading tail */
	S2I_EFFECT_TWINKLE = 6,  /* pixels lighting and fading at random, like stars */
	S2I_EFFECT_SPOT = 7,     /* a soft spot of light at one place, moved by later commands */
	S2I_EFFECT_COUNT
};

struct s2i_light_effect_command {
	uint16_t seq;
	uint8_t effect;
	uint8_t segment_mask;
	uint8_t brightness; /* 0..100 */
	uint8_t r, g, b;
	uint8_t r2, g2, b2;
	uint8_t speed;
	uint8_t param;
};

static inline size_t s2i_light_effect_encode(const struct s2i_light_effect_command *c, uint8_t *buf,
					     size_t size)
{
	if (size < S2I_LIGHT_EFFECT_LEN) {
		return 0;
	}
	sys_put_le16(c->seq, &buf[0]);
	buf[2] = c->effect;
	buf[3] = c->segment_mask;
	buf[4] = c->brightness;
	buf[5] = c->r;
	buf[6] = c->g;
	buf[7] = c->b;
	buf[8] = c->r2;
	buf[9] = c->g2;
	buf[10] = c->b2;
	buf[11] = c->speed;
	buf[12] = c->param;
	return S2I_LIGHT_EFFECT_LEN;
}

/* Takes either write: a 7-byte command becomes STATIC. Returns S2I_LIGHT_OK or the result for the ACK. */
static inline enum s2i_light_result s2i_light_effect_decode(const uint8_t *buf, size_t len,
							     struct s2i_light_effect_command *c)
{
	if (len == S2I_LIGHT_COMMAND_LEN) {
		struct s2i_light_command steady;
		enum s2i_light_result result = s2i_light_command_decode(buf, len, &steady);

		*c = (struct s2i_light_effect_command){
			.seq = steady.seq, .effect = S2I_EFFECT_STATIC, .segment_mask = steady.segment_mask,
			.brightness = steady.brightness, .r = steady.r, .g = steady.g, .b = steady.b};
		return result;
	}
	if (len != S2I_LIGHT_EFFECT_LEN) {
		return S2I_LIGHT_BAD_LENGTH;
	}
	c->seq = sys_get_le16(&buf[0]);
	c->effect = buf[2];
	c->segment_mask = buf[3];
	c->brightness = buf[4];
	c->r = buf[5];
	c->g = buf[6];
	c->b = buf[7];
	c->r2 = buf[8];
	c->g2 = buf[9];
	c->b2 = buf[10];
	c->speed = buf[11];
	c->param = buf[12];
	if (c->effect >= S2I_EFFECT_COUNT || (c->segment_mask & 0xF0) ||
	    c->brightness > S2I_LIGHT_MAX_BRIGHTNESS) {
		return S2I_LIGHT_BAD_VALUE;
	}
	return S2I_LIGHT_OK;
}

#endif /* S2I_BLE_H_ */
