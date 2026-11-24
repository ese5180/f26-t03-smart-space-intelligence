/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * The audio node over Bluetooth, see ble_audio.h. Laid out as the light node's ble_svc.c. Frames going up wait in a
 * queue for a thread of their own, so the microphone never waits on a Bluetooth buffer; speech coming down is decoded
 * in the Bluetooth RX thread and handed to the speaker's own buffer, as the USB link hands it over.
 */

#include "ble_audio.h"

#include <errno.h>
#include <math.h>
#include <string.h>

#include <zephyr/bluetooth/bluetooth.h>
#include <zephyr/bluetooth/conn.h>
#include <zephyr/bluetooth/gatt.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/byteorder.h>

#include "adpcm.h"
#include "audio_link.h"
#include "s2i_ble.h"
#include "speaker.h"

LOG_MODULE_REGISTER(ble_audio, LOG_LEVEL_INF);

/* Service, UP declaration and value, its CCC, DOWN declaration and value. */
#define UP_ATTR_IDX 2
#define UP_QUEUE    40 /* 800 ms of microphone: the half second before someone speaks goes up at once */

/*
 * Sending only while someone speaks (11/21: "那就做有人说话才上传"). The power in the speech band (300 to 3400 Hz, two
 * biquads) over the last 100 ms, in dB, against a floor that follows the room down quickly and up slowly: sending
 * starts GATE_START_DB over it, goes on while over GATE_KEEP_DB and for GATE_HANG frames after, and starts with the
 * GATE_PREROLL frames before. While the speaker sounds, everything goes, for the echo canceller and "别说了".
 * The first gate (whole band, start 6 dB, keep 3 dB) sent 1440 of 1440 frames on 11/21: the room's own level moved more
 * than 3 dB. Simulated on the user's recording of 11/19 18:32 at this gain (eval/gate_vs_silero.py, gate_choice.py),
 * this one sends every stretch the Hub's Silero listener hears as speech, with the 0.24 s before it, all 36, and 26% of
 * the other frames; GATE_HANG is over the 0.51 s of quiet that listener needs to end a sentence.
 */
#define GATE_START_DB  8.0f
#define GATE_KEEP_DB   4.0f
#define GATE_HANG      40  /* 0.8 s */
#define GATE_PREROLL   25  /* 0.5 s */
#define GATE_SMOOTH    5   /* frames averaged, 100 ms */
#define GATE_DOWN      0.05f
#define GATE_UP        0.005f

struct up_frame {
	uint8_t len;
	uint8_t data[S2I_AUDIO_MIC_LEN];
};

K_MSGQ_DEFINE(up_q, sizeof(struct up_frame), UP_QUEUE, 4);
K_THREAD_STACK_DEFINE(up_stack, 1536);
static struct k_thread up_thread;

static struct k_spinlock conn_lock;
static struct bt_conn *current_conn;
static atomic_t up_on;
static atomic_t mic_mode = ATOMIC_INIT(S2I_AUDIO_MIC_SPEECH);
static atomic_t frames_heard, frames_sent;
static atomic_t made_room;   /* a microphone frame dropped for a status: the next one says there is a gap */

/* The capture thread's own */
static struct adpcm_state mic_state;
static uint16_t mic_seq;
static bool mic_gap;
static bool sending;               /* the last frame went up */
static float power[GATE_SMOOTH];
static int power_at;
static float floor_db;
static bool floor_known, talking;
static int quiet;
static struct up_frame preroll[GATE_PREROLL];
static int preroll_at, preroll_held;

static void advertise_work_handler(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(advertise_work, advertise_work_handler);

static void up_ccc_changed(const struct bt_gatt_attr *attr, uint16_t value)
{
	ARG_UNUSED(attr);
	atomic_set(&up_on, value == BT_GATT_CCC_NOTIFY);
	LOG_INF("gateway %s", value == BT_GATT_CCC_NOTIFY ? "listening" : "not listening");
}

static void command(const uint8_t *buf, uint16_t len)
{
	static int16_t pcm[S2I_AUDIO_DOWN_MAX_SAMPLES]; /* the Bluetooth RX thread's alone */

	if (len < S2I_AUDIO_DOWN_HDR_LEN) {
		audio_link_count_bad();
		return;
	}
	switch (buf[0]) {
	case S2I_AUDIO_DOWN_PCM: {
		/* its length first, then its coder state: read before, a short write had the bytes after it read as
		 * the predictor and index (review of 11/23, B-123) */
		if (len < S2I_AUDIO_PCM_HDR_LEN || len > S2I_AUDIO_DOWN_FRAME_MAX || buf[5] > ADPCM_INDEX_MAX) {
			audio_link_count_bad();
			return;
		}
		struct adpcm_state state = {.predictor = (int16_t)sys_get_le16(&buf[3]), .index = buf[5]};
		size_t bytes = len - S2I_AUDIO_PCM_HDR_LEN;

		adpcm_decode(&state, &buf[S2I_AUDIO_PCM_HDR_LEN], bytes, pcm);
		speaker_stream(pcm, 2 * bytes);
		break;
	}
	case S2I_AUDIO_DOWN_END:
		speaker_stream_end();
		break;
	case S2I_AUDIO_DOWN_STOP:
		speaker_stop();
		break;
	case S2I_AUDIO_DOWN_SOUND:
		if (len >= 5 && buf[3] < SOUND_COUNT) {
			speaker_sound((enum speaker_sound)buf[3], buf[4]);
		} else {
			audio_link_count_bad();
		}
		break;
	case S2I_AUDIO_DOWN_VOLUME:
		if (len >= 4) {
			speaker_volume(buf[3]);
			audio_link_status_soon();
		}
		break;
	case S2I_AUDIO_DOWN_MIC:
		if (len >= 4 && buf[3] <= S2I_AUDIO_MIC_SPEECH) {
			atomic_set(&mic_mode, buf[3]);
		} else {
			audio_link_count_bad();
		}
		break;
	default:
		audio_link_count_bad();
		break;
	}
}

static ssize_t write_down(struct bt_conn *conn, const struct bt_gatt_attr *attr, const void *buf, uint16_t len,
			  uint16_t offset, uint8_t flags)
{
	ARG_UNUSED(conn);
	ARG_UNUSED(attr);
	ARG_UNUSED(flags);
	if (offset != 0) {
		return BT_GATT_ERR(BT_ATT_ERR_INVALID_OFFSET);
	}
	command(buf, len);
	return len;
}

BT_GATT_SERVICE_DEFINE(audio_svc,
	BT_GATT_PRIMARY_SERVICE(BT_UUID_DECLARE_128(S2I_UUID_AUDIO_SVC_VAL)),
	BT_GATT_CHARACTERISTIC(BT_UUID_DECLARE_128(S2I_UUID_AUDIO_UP_VAL),
			       BT_GATT_CHRC_NOTIFY, BT_GATT_PERM_NONE, NULL, NULL, NULL),
	BT_GATT_CCC(up_ccc_changed, BT_GATT_PERM_READ | BT_GATT_PERM_WRITE),
	BT_GATT_CHARACTERISTIC(BT_UUID_DECLARE_128(S2I_UUID_AUDIO_DOWN_VAL),
			       BT_GATT_CHRC_WRITE_WITHOUT_RESP, BT_GATT_PERM_WRITE, NULL, write_down, NULL),
);

static struct bt_conn *conn_get(void)
{
	k_spinlock_key_t key = k_spin_lock(&conn_lock);
	struct bt_conn *conn = current_conn ? bt_conn_ref(current_conn) : NULL;

	k_spin_unlock(&conn_lock, key);
	return conn;
}

bool ble_audio_connected(void)
{
	return atomic_get(&up_on);
}

/*
 * A status the stack had no buffer for (-ENOMEM and the like, the link crowded) is kept and sent again, STATUS_TRIES
 * times STATUS_RETRY_MS apart, before anything else: taken off the queue and dropped, the Hub went without it, and
 * after STATUS_FRESH_S took the node for gone (Codex's review P2Q, B-072). One comes every second, so a later one
 * stands in for it after that.
 */
#define STATUS_TRIES     5
#define STATUS_RETRY_MS  20

static void up_sender(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);
	struct up_frame f, held;
	bool holding = false;
	int tries = 0;

	for (;;) {
		bool again = holding;

		if (holding) {
			f = held;
		} else {
			k_msgq_get(&up_q, &f, K_FOREVER);
		}
		struct bt_conn *conn = conn_get();
		int err = conn != NULL && atomic_get(&up_on) ?
			bt_gatt_notify(conn, &audio_svc.attrs[UP_ATTR_IDX], f.data, f.len) : -ENOTCONN;

		if (conn) {
			bt_conn_unref(conn);
		}
		if (f.data[0] == S2I_AUDIO_UP_STATUS) {
			bool crowded = err == -ENOMEM || err == -ENOBUFS || err == -EAGAIN;

			tries = again ? tries + 1 : 0;
			holding = crowded && tries < STATUS_TRIES;
			if (holding) {
				held = f;
				k_msleep(STATUS_RETRY_MS);
			}
		} else if (err != 0 && err != -ENOTCONN && f.data[0] == S2I_AUDIO_UP_MIC) {
			audio_link_count_mic_drop();
		}
	}
}

/* A biquad, direct form I: the speech band's high-pass at 300 Hz and low-pass at 3400 Hz (Q 0.707, 16 kHz) */
struct biquad {
	float b0, b1, b2, a1, a2;
	float x1, x2, y1, y2;
};

static struct biquad band_high = {0.920055495f, -1.840110991f, 0.920055495f, -1.833711407f, 0.846510575f};
static struct biquad band_low = {0.227103989f, 0.454207978f, 0.227103989f, -0.276647591f, 0.185063546f};

static float biquad_step(struct biquad *f, float x)
{
	float y = f->b0 * x + f->b1 * f->x1 + f->b2 * f->x2 - f->a1 * f->y1 - f->a2 * f->y2;

	f->x2 = f->x1;
	f->x1 = x;
	f->y2 = f->y1;
	f->y1 = y;
	return y;
}

/* Whether someone is speaking, from one frame: the gate above */
static bool speaking(const int16_t *samples)
{
	float sum = 0;

	for (size_t i = 0; i < S2I_AUDIO_MIC_SAMPLES; i++) {
		float y = biquad_step(&band_low, biquad_step(&band_high, (float)samples[i]));

		sum += y * y;
	}
	power[power_at] = sum / S2I_AUDIO_MIC_SAMPLES;
	power_at = (power_at + 1) % GATE_SMOOTH;
	float mean = 0;

	for (int i = 0; i < GATE_SMOOTH; i++) {
		mean += power[i];
	}
	float db = 10.0f * log10f(mean / GATE_SMOOTH + 1.0f);

	if (!floor_known) {
		floor_db = db;
		floor_known = true;
	}
	floor_db += (db < floor_db ? GATE_DOWN : GATE_UP) * (db - floor_db);
	if (!talking && db > floor_db + GATE_START_DB) {
		talking = true;
		quiet = 0;
	} else if (talking) {
		quiet = db > floor_db + GATE_KEEP_DB ? 0 : quiet + 1;
		talking = quiet <= GATE_HANG;
	}
	return talking;
}

static void put_up(struct up_frame *f)
{
	if (atomic_clear(&made_room)) {
		mic_gap = true;
	}
	if (mic_gap) {
		f->data[3] |= S2I_AUDIO_MIC_GAP;
	}
	mic_gap = k_msgq_put(&up_q, f, K_NO_WAIT) != 0;
	if (mic_gap) {
		audio_link_count_mic_drop();
	} else {
		atomic_inc(&frames_sent);
	}
}

void ble_audio_mic(const int16_t *samples, size_t count, bool playing)
{
	if (!atomic_get(&up_on) || atomic_get(&mic_mode) == S2I_AUDIO_MIC_OFF) {
		mic_state = (struct adpcm_state){0};
		preroll_held = 0;
		sending = false;
		return;
	}
	for (size_t at = 0; at + S2I_AUDIO_MIC_SAMPLES <= count; at += S2I_AUDIO_MIC_SAMPLES) {
		struct up_frame f = {.len = S2I_AUDIO_MIC_LEN};
		bool voice = speaking(&samples[at]);   /* every frame, so the floor follows the room whatever the mode */
		bool send = playing || voice || atomic_get(&mic_mode) == S2I_AUDIO_MIC_ALWAYS;

		f.data[0] = S2I_AUDIO_UP_MIC;
		sys_put_le16(mic_seq++, &f.data[1]);
		f.data[3] = playing ? S2I_AUDIO_MIC_PLAYING : 0;
		sys_put_le16((uint16_t)mic_state.predictor, &f.data[4]);
		f.data[6] = mic_state.index;
		adpcm_encode(&mic_state, &samples[at], S2I_AUDIO_MIC_SAMPLES, &f.data[S2I_AUDIO_MIC_HDR_LEN]);
		atomic_inc(&frames_heard);
		if (!send) {
			preroll[preroll_at] = f;   /* the last half second not sent, oldest overwritten */
			preroll_at = (preroll_at + 1) % GATE_PREROLL;
			preroll_held = MIN(preroll_held + 1, GATE_PREROLL);
			sending = false;
			continue;
		}
		if (!sending) {
			/* Starting again: the half second before goes first, and the first frame says the gap was quiet */
			bool first = true;

			for (int i = preroll_held; i > 0; i--) {
				struct up_frame *held = &preroll[(preroll_at - i + GATE_PREROLL) % GATE_PREROLL];

				held->data[3] |= first ? S2I_AUDIO_MIC_RESUMED : 0;
				first = false;
				put_up(held);
			}
			f.data[3] |= first ? S2I_AUDIO_MIC_RESUMED : 0;
			preroll_held = 0;
			sending = true;
		}
		put_up(&f);
	}
}

void ble_audio_counts(uint32_t *heard, uint32_t *sent)
{
	*heard = (uint32_t)atomic_get(&frames_heard);
	*sent = (uint32_t)atomic_get(&frames_sent);
}

void ble_audio_status(const uint8_t *payload, size_t len)
{
	struct up_frame f = {.len = (uint8_t)(1 + len)};

	if (!atomic_get(&up_on) || len + 1 > sizeof(f.data)) {
		return;
	}
	f.data[0] = S2I_AUDIO_UP_STATUS;
	memcpy(&f.data[1], payload, len);
	if (k_msgq_put(&up_q, &f, K_NO_WAIT) != 0) {
		/* Full of microphone frames: the oldest makes room. Dropped instead, the status left the Hub thinking the
		 * node gone after 3 s, and it stopped sending speech and the siren (review C4-11, B-072). The capture thread
		 * marks the gap in its next frame; called from the workqueue too, this does not touch its state itself. */
		struct up_frame oldest;

		if (k_msgq_get(&up_q, &oldest, K_NO_WAIT) == 0 && oldest.data[0] == S2I_AUDIO_UP_MIC) {
			audio_link_count_mic_drop();
			atomic_set(&made_room, 1);
		}
		(void)k_msgq_put(&up_q, &f, K_NO_WAIT);
	}
}

static const struct bt_data ad[] = {
	BT_DATA_BYTES(BT_DATA_FLAGS, (BT_LE_AD_GENERAL | BT_LE_AD_NO_BREDR)),
	BT_DATA_BYTES(BT_DATA_UUID128_ALL, S2I_UUID_AUDIO_SVC_VAL),
};

static const struct bt_data sd[] = {
	BT_DATA(BT_DATA_NAME_COMPLETE, CONFIG_BT_DEVICE_NAME, sizeof(CONFIG_BT_DEVICE_NAME) - 1),
};

/*
 * Advertising that will not start (-ENOMEM, -EIO now and then) is tried again ADV_RETRY_MS on, until it does or the
 * gateway has connected: only the connection's recycling started it again, and the node went unheard until it was
 * restarted (review C6-06, B-086, as on the radar and light nodes).
 */
#define ADV_RETRY_MS 1000

static void advertise_work_handler(struct k_work *work)
{
	k_spinlock_key_t held = k_spin_lock(&conn_lock);
	bool connected_now = current_conn != NULL;

	k_spin_unlock(&conn_lock, held);
	if (connected_now) {
		return;   /* advertised again when this connection is recycled */
	}
	int err = bt_le_adv_start(BT_LE_ADV_CONN_FAST_1, ad, ARRAY_SIZE(ad), sd, ARRAY_SIZE(sd));

	if (err && err != -EALREADY) {
		LOG_ERR("advertising failed: %d, trying again in %d ms", err, ADV_RETRY_MS);
		k_work_reschedule(k_work_delayable_from_work(work), K_MSEC(ADV_RETRY_MS));
	}
}

/*
 * A central that connects and subscribes to nothing within S2I_SUBSCRIBE_WAIT_MS is let go, and the node advertises
 * again: a phone or a scanner that connected first held the node's one connection, and its gateway never had it
 * (review of 11/23, B-085). Its gateway subscribes as soon as it has found the node's handles.
 */
static int64_t connected_ms;   /* when current_conn connected */

static void unsubscribed_handler(struct k_work *work)
{
	ARG_UNUSED(work);
	k_spinlock_key_t key = k_spin_lock(&conn_lock);
	/* only a connection that has had its wait: one come since this was set off has its own, and was let go in the
	 * middle of subscribing (Codex's review 17, B-085) */
	bool due = current_conn != NULL && k_uptime_get() - connected_ms >= S2I_SUBSCRIBE_WAIT_MS;
	struct bt_conn *conn = due ? bt_conn_ref(current_conn) : NULL;

	k_spin_unlock(&conn_lock, key);
	if (conn != NULL && (atomic_get(&up_on))) {
		bt_conn_unref(conn);
		return;
	}
	if (conn != NULL) {
		LOG_WRN("a central subscribed to nothing in %d ms: let go", S2I_SUBSCRIBE_WAIT_MS);
		bt_conn_disconnect(conn, BT_HCI_ERR_REMOTE_USER_TERM_CONN);
		bt_conn_unref(conn);
	}
}

static K_WORK_DELAYABLE_DEFINE(unsubscribed_work, unsubscribed_handler);

static void connected(struct bt_conn *conn, uint8_t err)
{
	if (err) {
		k_work_reschedule(&advertise_work, K_NO_WAIT);
		return;
	}
	k_spinlock_key_t key = k_spin_lock(&conn_lock);

	if (current_conn == NULL) {
		current_conn = bt_conn_ref(conn);
		connected_ms = k_uptime_get();
	}
	k_spin_unlock(&conn_lock, key);
	k_work_reschedule(&unsubscribed_work, K_MSEC(S2I_SUBSCRIBE_WAIT_MS));
	LOG_INF("gateway connected");
}

static void disconnected(struct bt_conn *conn, uint8_t reason)
{
	k_spinlock_key_t key = k_spin_lock(&conn_lock);
	struct bt_conn *old = current_conn == conn ? current_conn : NULL;

	if (old) {
		current_conn = NULL;
	}
	k_spin_unlock(&conn_lock, key);
	if (old) {
		bt_conn_unref(old);
	}
	k_work_cancel_delayable(&unsubscribed_work);
	atomic_clear(&up_on);
	atomic_set(&mic_mode, S2I_AUDIO_MIC_SPEECH);
	k_msgq_purge(&up_q);
	LOG_INF("gateway gone (reason 0x%02x)", reason);
}

/* Advertising starts again once the connection is let go, as on the light node: started from disconnected it failed
 * with no free connection, and the node was never heard again after its gateway restarted (11/21). */
static void recycled(void)
{
	k_work_reschedule(&advertise_work, K_NO_WAIT);
}

BT_CONN_CB_DEFINE(audio_conn_cb) = {
	.connected = connected,
	.disconnected = disconnected,
	.recycled = recycled,
};

int ble_audio_init(void)
{
	int err = bt_enable(NULL);

	if (err) {
		LOG_ERR("Bluetooth failed to start: %d", err);
		return err;
	}
	k_thread_create(&up_thread, up_stack, K_THREAD_STACK_SIZEOF(up_stack), up_sender, NULL, NULL, NULL,
			K_PRIO_PREEMPT(7), 0, K_NO_WAIT);
	k_thread_name_set(&up_thread, "audio_up");
	k_work_reschedule(&advertise_work, K_NO_WAIT);
	LOG_INF("Bluetooth up: advertising as %s", CONFIG_BT_DEVICE_NAME);
	return 0;
}
