/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * The audio node over Bluetooth, see ble_audio.h. Laid out as the light node's ble_svc.c. Frames going up wait in a
 * queue for a thread of their own, so the microphone never waits on a Bluetooth buffer; speech coming down is decoded
 * in the Bluetooth RX thread and handed to the speaker's own buffer, as the USB link hands it over.
 */

#include "ble_audio.h"

#include <errno.h>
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
#define UP_QUEUE    12 /* 240 ms of microphone */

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
static atomic_t mic_wanted = ATOMIC_INIT(1);

/* The capture thread's own */
static struct adpcm_state mic_state;
static uint16_t mic_seq;
static bool mic_gap;

static void advertise_work_handler(struct k_work *work);
static K_WORK_DEFINE(advertise_work, advertise_work_handler);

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
		struct adpcm_state state = {.predictor = (int16_t)sys_get_le16(&buf[3]), .index = buf[5]};
		size_t bytes = len > S2I_AUDIO_PCM_HDR_LEN ? len - S2I_AUDIO_PCM_HDR_LEN : 0;

		if (len < S2I_AUDIO_PCM_HDR_LEN || len > S2I_AUDIO_DOWN_FRAME_MAX || state.index > ADPCM_INDEX_MAX) {
			audio_link_count_bad();
			return;
		}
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
			audio_link_status();
		}
		break;
	case S2I_AUDIO_DOWN_MIC:
		if (len >= 4) {
			atomic_set(&mic_wanted, buf[3] != 0);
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

static void up_sender(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);
	struct up_frame f;

	for (;;) {
		k_msgq_get(&up_q, &f, K_FOREVER);
		struct bt_conn *conn = conn_get();

		if (conn != NULL && atomic_get(&up_on) &&
		    bt_gatt_notify(conn, &audio_svc.attrs[UP_ATTR_IDX], f.data, f.len) != 0 && f.data[0] == S2I_AUDIO_UP_MIC) {
			audio_link_count_mic_drop();
		}
		if (conn) {
			bt_conn_unref(conn);
		}
	}
}

void ble_audio_mic(const int16_t *samples, size_t count, bool playing)
{
	if (!atomic_get(&up_on) || !atomic_get(&mic_wanted)) {
		mic_state = (struct adpcm_state){0};
		return;
	}
	for (size_t at = 0; at + S2I_AUDIO_MIC_SAMPLES <= count; at += S2I_AUDIO_MIC_SAMPLES) {
		struct up_frame f = {.len = S2I_AUDIO_MIC_LEN};

		f.data[0] = S2I_AUDIO_UP_MIC;
		sys_put_le16(mic_seq++, &f.data[1]);
		f.data[3] = (mic_gap ? S2I_AUDIO_MIC_GAP : 0) | (playing ? S2I_AUDIO_MIC_PLAYING : 0);
		sys_put_le16((uint16_t)mic_state.predictor, &f.data[4]);
		f.data[6] = mic_state.index;
		adpcm_encode(&mic_state, &samples[at], S2I_AUDIO_MIC_SAMPLES, &f.data[S2I_AUDIO_MIC_HDR_LEN]);
		mic_gap = k_msgq_put(&up_q, &f, K_NO_WAIT) != 0;
		if (mic_gap) {
			audio_link_count_mic_drop();
		}
	}
}

void ble_audio_status(const uint8_t *payload, size_t len)
{
	struct up_frame f = {.len = (uint8_t)(1 + len)};

	if (!atomic_get(&up_on) || len + 1 > sizeof(f.data)) {
		return;
	}
	f.data[0] = S2I_AUDIO_UP_STATUS;
	memcpy(&f.data[1], payload, len);
	(void)k_msgq_put(&up_q, &f, K_NO_WAIT); /* another comes within a second */
}

static const struct bt_data ad[] = {
	BT_DATA_BYTES(BT_DATA_FLAGS, (BT_LE_AD_GENERAL | BT_LE_AD_NO_BREDR)),
	BT_DATA_BYTES(BT_DATA_UUID128_ALL, S2I_UUID_AUDIO_SVC_VAL),
};

static const struct bt_data sd[] = {
	BT_DATA(BT_DATA_NAME_COMPLETE, CONFIG_BT_DEVICE_NAME, sizeof(CONFIG_BT_DEVICE_NAME) - 1),
};

static void advertise_work_handler(struct k_work *work)
{
	ARG_UNUSED(work);
	int err = bt_le_adv_start(BT_LE_ADV_CONN_FAST_1, ad, ARRAY_SIZE(ad), sd, ARRAY_SIZE(sd));

	if (err && err != -EALREADY) {
		LOG_ERR("advertising failed: %d", err);
	}
}

static void connected(struct bt_conn *conn, uint8_t err)
{
	if (err) {
		k_work_submit(&advertise_work);
		return;
	}
	k_spinlock_key_t key = k_spin_lock(&conn_lock);

	if (current_conn == NULL) {
		current_conn = bt_conn_ref(conn);
	}
	k_spin_unlock(&conn_lock, key);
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
	atomic_clear(&up_on);
	atomic_set(&mic_wanted, 1);
	k_msgq_purge(&up_q);
	LOG_INF("gateway gone (reason 0x%02x)", reason);
}

/* Advertising starts again once the connection is let go, as on the light node: started from disconnected it failed
 * with no free connection, and the node was never heard again after its gateway restarted (11/21). */
static void recycled(void)
{
	k_work_submit(&advertise_work);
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
	k_work_submit(&advertise_work);
	LOG_INF("Bluetooth up: advertising as %s", CONFIG_BT_DEVICE_NAME);
	return 0;
}
