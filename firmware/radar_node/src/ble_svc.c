#include "ble_svc.h"

#include <string.h>
#include <zephyr/bluetooth/bluetooth.h>
#include <zephyr/bluetooth/conn.h>
#include <zephyr/bluetooth/gatt.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/random/random.h>

#include "radar_ctrl.h"
#include "s2i_ble.h"

LOG_MODULE_REGISTER(ble_svc, LOG_LEVEL_INF);

#define TARGETS_ATTR_IDX 2
#define STATUS_ATTR_IDX  5
#define POINTS_ATTR_IDX  8

static struct k_spinlock conn_lock;
static struct bt_conn *current_conn;
static bool targets_on;
static bool status_on;
static bool points_on;
static uint16_t seq;
static uint32_t boot_id;
static atomic_t drops;
static atomic_t point_drops;

static void advertise_work_handler(struct k_work *work);
static void status_work_handler(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(advertise_work, advertise_work_handler);
static K_WORK_DELAYABLE_DEFINE(status_work, status_work_handler);

/* start_again: the once-a-second status starts the peaks again; a read of the characteristic only looks */
static void fill_status(uint8_t *buf, bool start_again)
{
	struct radar_stats rs;
	struct s2i_radar_status st;

	radar_ctrl_get_stats(&rs);
	st.source = S2I_SOURCE_LIVE_RADAR;
	st.boot_id = boot_id;
	st.uptime_ms = k_uptime_get_32();
	st.rx_frames = rs.rx_frames;
	st.parse_errors = rs.parse_errors;
	st.uart_errors = rs.uart_errors;
	st.ble_drops = (uint32_t)atomic_get(&drops);
	st.baud = rs.baud;
	st.range_errors = rs.range_errors;
	st.resync_bytes = rs.resync_bytes;
	st.profile = RADAR_PROFILE;
	st.points_peak = radar_ctrl_take_points_peak(start_again);
	radar_ctrl_take_timing(&st.processing_us, &st.sending_us, start_again);
	st.frame_ms = CONFIG_S2I_RADAR_FRAME_MS;
	st.radar_state = rs.state;   /* enum radar_state has the same numbers as S2I_RADAR_* */
	s2i_status_encode(&st, buf, S2I_STATUS_LEN);
}

static void targets_ccc_changed(const struct bt_gatt_attr *attr, uint16_t value)
{
	ARG_UNUSED(attr);
	targets_on = (value == BT_GATT_CCC_NOTIFY);
	LOG_INF("targets notifications %s", targets_on ? "on" : "off");
	if (targets_on) {
		radar_ctrl_start();
	} else {
		radar_ctrl_stop();
	}
}

static void status_ccc_changed(const struct bt_gatt_attr *attr, uint16_t value)
{
	ARG_UNUSED(attr);
	status_on = (value == BT_GATT_CCC_NOTIFY);
}

static void points_ccc_changed(const struct bt_gatt_attr *attr, uint16_t value)
{
	ARG_UNUSED(attr);
	points_on = (value == BT_GATT_CCC_NOTIFY);
	LOG_INF("point notifications %s", points_on ? "on" : "off");
}

static ssize_t read_status(struct bt_conn *conn, const struct bt_gatt_attr *attr, void *buf,
			   uint16_t len, uint16_t offset)
{
	uint8_t data[S2I_STATUS_LEN];

	fill_status(data, false);
	return bt_gatt_attr_read(conn, attr, buf, len, offset, data, sizeof(data));
}

BT_GATT_SERVICE_DEFINE(radar_svc,
	BT_GATT_PRIMARY_SERVICE(BT_UUID_DECLARE_128(S2I_UUID_RADAR_SVC_VAL)),
	BT_GATT_CHARACTERISTIC(BT_UUID_DECLARE_128(S2I_UUID_RADAR_TARGETS_VAL),
			       BT_GATT_CHRC_NOTIFY, BT_GATT_PERM_NONE, NULL, NULL, NULL),
	BT_GATT_CCC(targets_ccc_changed, BT_GATT_PERM_READ | BT_GATT_PERM_WRITE),
	BT_GATT_CHARACTERISTIC(BT_UUID_DECLARE_128(S2I_UUID_RADAR_STATUS_VAL),
			       BT_GATT_CHRC_READ | BT_GATT_CHRC_NOTIFY, BT_GATT_PERM_READ,
			       read_status, NULL, NULL),
	BT_GATT_CCC(status_ccc_changed, BT_GATT_PERM_READ | BT_GATT_PERM_WRITE),
	BT_GATT_CHARACTERISTIC(BT_UUID_DECLARE_128(S2I_UUID_RADAR_POINTS_VAL),
			       BT_GATT_CHRC_NOTIFY, BT_GATT_PERM_NONE, NULL, NULL, NULL),
	BT_GATT_CCC(points_ccc_changed, BT_GATT_PERM_READ | BT_GATT_PERM_WRITE),
);

static struct bt_conn *conn_get(void)
{
	k_spinlock_key_t key = k_spin_lock(&conn_lock);
	struct bt_conn *conn = current_conn ? bt_conn_ref(current_conn) : NULL;

	k_spin_unlock(&conn_lock, key);
	return conn;
}

/*
 * bt_gatt_notify() can block while the link is slow to free TX buffers. It
 * runs in its own thread so the radar thread keeps draining the UART; the
 * radar thread only queues frames and drops the oldest one when the queue is
 * full (counted as a BLE drop).
 */
#define SENDER_STACK 3072
#define SENDER_PRIO  6
K_MSGQ_DEFINE(targets_q, sizeof(struct ti_targets), 4, 4);

/* After the frame's targets, so that a slow link loses points before it loses people. */
static void notify_points(struct bt_conn *conn, const struct ti_targets *targets)
{
	struct s2i_points part = {.frame = targets->frame};
	uint8_t buf[S2I_POINTS_MAX_LEN];

	part.parts = MAX(1, DIV_ROUND_UP(targets->n_kept, S2I_POINTS_PER_PART));
	if (bt_gatt_get_mtu(conn) < S2I_POINTS_MAX_LEN + 3) {
		atomic_inc(&point_drops);
		return;
	}
	for (part.part = 0; part.part < part.parts; part.part++) {
		uint8_t from = part.part * S2I_POINTS_PER_PART;

		part.n = MIN(targets->n_kept - from, S2I_POINTS_PER_PART);
		memcpy(part.p, &targets->points[from], part.n * sizeof(part.p[0]));

		size_t len = s2i_points_encode(&part, buf, sizeof(buf));

		if (len == 0 || bt_gatt_notify(conn, &radar_svc.attrs[POINTS_ATTR_IDX], buf, len) != 0) {
			atomic_inc(&point_drops);
			return;
		}
	}
}

static void notify_targets(const struct ti_targets *targets)
{
	struct bt_conn *conn = conn_get();
	struct s2i_targets msg = {
		.source = S2I_SOURCE_LIVE_RADAR,
		.seq = seq,
		.frame = targets->frame,
		.n = targets->n,
	};
	uint8_t buf[S2I_TARGETS_MAX_LEN];
	size_t len;

	if (conn == NULL || !targets_on) {
		atomic_inc(&drops);
		goto out;
	}

	memcpy(msg.t, targets->t, targets->n * sizeof(targets->t[0]));
	for (uint8_t k = 0; k < targets->n_motion && msg.n < S2I_MAX_TARGETS; k++) {
		s2i_motion_to_target(&targets->motion[k], k, &msg.t[msg.n++]);
	}
	len = s2i_targets_encode(&msg, buf, sizeof(buf));

	/* No partial packets: if the ATT MTU cannot hold this frame, drop it. */
	if (len == 0 || bt_gatt_get_mtu(conn) < len + 3) {
		atomic_inc(&drops);
		goto out;
	}
	if (bt_gatt_notify(conn, &radar_svc.attrs[TARGETS_ATTR_IDX], buf, len) == 0) {
		seq++;
		/* With the next frame already waiting the link is behind: its points would only make the
		 * targets after them later, and on 11/2 they cost 2% of target frames. */
		if (points_on && k_msgq_num_used_get(&targets_q) == 0) {
			notify_points(conn, targets);
		} else if (points_on) {
			atomic_inc(&point_drops);
		}
	} else {
		atomic_inc(&drops);
	}
out:
	if (conn) {
		bt_conn_unref(conn);
	}
}

static void sender_thread(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);

	struct ti_targets targets;

	while (true) {
		k_msgq_get(&targets_q, &targets, K_FOREVER);
		notify_targets(&targets);
	}
}

K_THREAD_DEFINE(ble_sender, SENDER_STACK, sender_thread, NULL, NULL, NULL, SENDER_PRIO, 0, 0);

void ble_svc_send_targets(const struct ti_targets *targets)
{
	if (!targets_on) {
		atomic_inc(&drops);
		return;
	}
	while (k_msgq_put(&targets_q, targets, K_NO_WAIT) != 0) {
		struct ti_targets oldest;

		if (k_msgq_get(&targets_q, &oldest, K_NO_WAIT) == 0) {
			atomic_inc(&drops);
		}
	}
}

uint32_t ble_svc_drops(void)
{
	return (uint32_t)atomic_get(&drops);
}

uint32_t ble_svc_point_drops(void)
{
	return (uint32_t)atomic_get(&point_drops);
}

static void status_work_handler(struct k_work *work)
{
	struct bt_conn *conn = conn_get();

	if (conn != NULL && status_on) {
		uint8_t data[S2I_STATUS_LEN];

		fill_status(data, true);
		bt_gatt_notify(conn, &radar_svc.attrs[STATUS_ATTR_IDX], data, sizeof(data));
	}
	if (conn) {
		bt_conn_unref(conn);
	}
	k_work_reschedule(k_work_delayable_from_work(work), K_SECONDS(1));
}

static const struct bt_data ad[] = {
	BT_DATA_BYTES(BT_DATA_FLAGS, (BT_LE_AD_GENERAL | BT_LE_AD_NO_BREDR)),
	BT_DATA_BYTES(BT_DATA_UUID128_ALL, S2I_UUID_RADAR_SVC_VAL),
};

static const struct bt_data sd[] = {
	BT_DATA(BT_DATA_NAME_COMPLETE, CONFIG_BT_DEVICE_NAME, sizeof(CONFIG_BT_DEVICE_NAME) - 1),
};

/*
 * Advertising that will not start (-ENOMEM, -EIO now and then) is tried again ADV_RETRY_MS on, until it does or a
 * central has connected: only the connection's recycling started it again, and the node went unseen until it was
 * restarted (review C6-06, B-086).
 */
#define ADV_RETRY_MS 1000

static void advertise_work_handler(struct k_work *work)
{
	k_spinlock_key_t key = k_spin_lock(&conn_lock);
	bool connected_now = current_conn != NULL;

	k_spin_unlock(&conn_lock, key);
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
	if (conn != NULL && (targets_on || status_on || points_on)) {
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

	if (current_conn == conn) {
		bt_conn_unref(current_conn);
		current_conn = NULL;
	}
	k_spin_unlock(&conn_lock, key);

	k_work_cancel_delayable(&unsubscribed_work);
	targets_on = false;
	status_on = false;
	points_on = false;
	radar_ctrl_stop();
	LOG_INF("disconnected (reason 0x%02x)", reason);
}

static void recycled(void)
{
	k_work_reschedule(&advertise_work, K_NO_WAIT);
}

BT_CONN_CB_DEFINE(conn_callbacks) = {
	.connected = connected,
	.disconnected = disconnected,
	.recycled = recycled,
};

int ble_svc_init(void)
{
	int err = bt_enable(NULL);

	if (err) {
		return err;
	}
	boot_id = sys_rand32_get();
	k_work_reschedule(&advertise_work, K_NO_WAIT);
	k_work_schedule(&status_work, K_SECONDS(1));
	LOG_INF("advertising as %s, boot_id 0x%08x", CONFIG_BT_DEVICE_NAME, boot_id);
	return 0;
}
