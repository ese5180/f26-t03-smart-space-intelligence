#include "ble_svc.h"

#include <zephyr/bluetooth/bluetooth.h>
#include <zephyr/bluetooth/conn.h>
#include <zephyr/bluetooth/gatt.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/byteorder.h>

LOG_MODULE_REGISTER(ble_svc, LOG_LEVEL_INF);

/* Service, command declaration and value, ACK declaration and value, CCC. */
#define ACK_ATTR_IDX 4
#define QUEUE_DEPTH  8

static struct k_spinlock conn_lock;
static struct bt_conn *current_conn;
static atomic_t acks_on;
static atomic_t writes;
static atomic_t refused;
static atomic_t ack_failures;
static atomic_t busy_seq;   /* seq of the last write refused for a full queue */

K_MSGQ_DEFINE(writes_q, sizeof(struct light_write), QUEUE_DEPTH, 4);

static void advertise_work_handler(struct k_work *work);
static void busy_work_handler(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(advertise_work, advertise_work_handler);
static K_WORK_DEFINE(busy_work, busy_work_handler);

static void ack_ccc_changed(const struct bt_gatt_attr *attr, uint16_t value)
{
	ARG_UNUSED(attr);
	atomic_set(&acks_on, value == BT_GATT_CCC_NOTIFY);
	LOG_INF("ACK notifications %s", value == BT_GATT_CCC_NOTIFY ? "on" : "off");
}

/* Runs in the Bluetooth RX thread: decode, queue, return. */
static ssize_t write_command(struct bt_conn *conn, const struct bt_gatt_attr *attr,
			     const void *buf, uint16_t len, uint16_t offset, uint8_t flags)
{
	ARG_UNUSED(conn);
	ARG_UNUSED(attr);
	ARG_UNUSED(flags);
	struct light_write write = {0};

	if (offset != 0) {
		return BT_GATT_ERR(BT_ATT_ERR_INVALID_OFFSET);
	}
	write.result = s2i_light_effect_decode(buf, len, &write.cmd);
	if (write.result == S2I_LIGHT_BAD_LENGTH && len >= 2) {
		write.cmd.seq = sys_get_le16(buf); /* so the ACK still says which write it was */
	}
	atomic_inc(&writes);
	if (k_msgq_put(&writes_q, &write, K_NO_WAIT) != 0) {
		atomic_inc(&refused);
		atomic_set(&busy_seq, write.cmd.seq);
		k_work_submit(&busy_work);
	}
	return len;
}

BT_GATT_SERVICE_DEFINE(light_svc,
	BT_GATT_PRIMARY_SERVICE(BT_UUID_DECLARE_128(S2I_UUID_LIGHT_SVC_VAL)),
	BT_GATT_CHARACTERISTIC(BT_UUID_DECLARE_128(S2I_UUID_LIGHT_COMMAND_VAL),
			       BT_GATT_CHRC_WRITE, BT_GATT_PERM_WRITE, NULL, write_command, NULL),
	BT_GATT_CHARACTERISTIC(BT_UUID_DECLARE_128(S2I_UUID_LIGHT_ACK_VAL),
			       BT_GATT_CHRC_NOTIFY, BT_GATT_PERM_NONE, NULL, NULL, NULL),
	BT_GATT_CCC(ack_ccc_changed, BT_GATT_PERM_READ | BT_GATT_PERM_WRITE),
);

static struct bt_conn *conn_get(void)
{
	k_spinlock_key_t key = k_spin_lock(&conn_lock);
	struct bt_conn *conn = current_conn ? bt_conn_ref(current_conn) : NULL;

	k_spin_unlock(&conn_lock, key);
	return conn;
}

int ble_svc_ack(uint16_t seq, enum s2i_light_result result)
{
	struct bt_conn *conn = conn_get();
	uint8_t data[S2I_LIGHT_ACK_LEN];
	int err = -ENOTCONN;

	sys_put_le16(seq, data);
	data[2] = (uint8_t)result;
	if (conn != NULL && atomic_get(&acks_on)) {
		err = bt_gatt_notify(conn, &light_svc.attrs[ACK_ATTR_IDX], data, sizeof(data));
	}
	if (conn) {
		bt_conn_unref(conn);
	}
	if (err) {
		atomic_inc(&ack_failures);
	}
	return err;
}

static void busy_work_handler(struct k_work *work)
{
	ARG_UNUSED(work);
	ble_svc_ack((uint16_t)atomic_get(&busy_seq), S2I_LIGHT_BUSY);
}

int ble_svc_next(struct light_write *write, k_timeout_t timeout)
{
	return k_msgq_get(&writes_q, write, timeout);
}

void ble_svc_stats(struct light_link_stats *stats)
{
	struct bt_conn *conn = conn_get();

	stats->writes = (uint32_t)atomic_get(&writes);
	stats->refused = (uint32_t)atomic_get(&refused);
	stats->ack_failures = (uint32_t)atomic_get(&ack_failures);
	stats->connected = conn != NULL;
	stats->acks_on = atomic_get(&acks_on);
	if (conn) {
		bt_conn_unref(conn);
	}
}

static const struct bt_data ad[] = {
	BT_DATA_BYTES(BT_DATA_FLAGS, (BT_LE_AD_GENERAL | BT_LE_AD_NO_BREDR)),
	BT_DATA_BYTES(BT_DATA_UUID128_ALL, S2I_UUID_LIGHT_SVC_VAL),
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
	if (conn != NULL && (atomic_get(&acks_on))) {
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
	LOG_INF("central connected");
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
	atomic_set(&acks_on, 0);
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
	k_work_reschedule(&advertise_work, K_NO_WAIT);
	LOG_INF("advertising as %s", CONFIG_BT_DEVICE_NAME);
	return 0;
}
