#include <ctype.h>
#include <errno.h>
#include <string.h>
#include <bluetooth/gatt_dm.h>
#include <zephyr/bluetooth/bluetooth.h>
#include <zephyr/bluetooth/conn.h>
#include <zephyr/bluetooth/gatt.h>
#include <zephyr/settings/settings.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/shell/shell.h>
#include <zephyr/sys/atomic.h>
#include <zephyr/sys/reboot.h>
#include "s2i_ble.h"
#include "ble_receiver.h"
#include "transport.h"

LOG_MODULE_REGISTER(s2i_ble_rx, LOG_LEVEL_INF);

#define LEFT_BEHIND_TRIES 5

/* These service UUIDs are gateway test fixtures, not changes to the shared ABI.
 * Test mode cannot match either real S2I node service. Characteristic ABI is v1. */
static struct bt_uuid_128 live_svc[S2I_ROLES] = {
	BT_UUID_INIT_128(S2I_UUID_RADAR_SVC_VAL), BT_UUID_INIT_128(S2I_UUID_LIGHT_SVC_VAL), BT_UUID_INIT_128(S2I_UUID_AUDIO_SVC_VAL)};
static struct bt_uuid_128 test_svc[S2I_ROLES] = {
	BT_UUID_INIT_128(S2I_UUID(0x68d5f001)), BT_UUID_INIT_128(S2I_UUID(0x68d5f101)), BT_UUID_INIT_128(S2I_UUID(0x68d5f201))};
static struct bt_uuid_128 target_uuid = BT_UUID_INIT_128(S2I_UUID_RADAR_TARGETS_VAL);
static struct bt_uuid_128 status_uuid = BT_UUID_INIT_128(S2I_UUID_RADAR_STATUS_VAL);
static struct bt_uuid_128 points_uuid = BT_UUID_INIT_128(S2I_UUID_RADAR_POINTS_VAL);
static struct bt_uuid_128 ack_uuid = BT_UUID_INIT_128(S2I_UUID_LIGHT_ACK_VAL);
static struct bt_uuid_128 command_uuid = BT_UUID_INIT_128(S2I_UUID_LIGHT_COMMAND_VAL);
static struct bt_uuid_128 audio_up_uuid = BT_UUID_INIT_128(S2I_UUID_AUDIO_UP_VAL);
static struct bt_uuid_128 audio_down_uuid = BT_UUID_INIT_128(S2I_UUID_AUDIO_DOWN_VAL);

enum event_type { EV_START, EV_STOP, EV_ADV, EV_CONNECT, EV_DISCONNECT,
	EV_MTU, EV_DISCOVERY, EV_READ, EV_SUB_STATUS, EV_SUB_DATA, EV_ERROR,
	EV_PAUSE, EV_RESUME, EV_RECONNECT, EV_DATA_OFF, EV_SUB_POINTS, EV_LIGHT_WRITE, EV_LIGHT_WRITTEN, EV_BIND };
enum phase { IDLE, CONNECTING, MTU, DISCOVERING, READING, SUB_STATUS, SUB_DATA, READY, CLOSING,
	PAUSED, PAUSING, SUB_POINTS };
struct event {
	enum event_type type;
	struct bt_conn *conn;
	bt_addr_le_t addr;
	uint16_t handles[6]; /* data, its CCC, status (light: command), its CCC, points, its CCC (0 from nodes before 11/2) */
	int err;
	uint8_t role;
	uint8_t light[S2I_LIGHT_WRITE_MAX];
	uint8_t light_len;
};
enum sub_kind { SUB_KIND_DATA, SUB_KIND_STATUS, SUB_KIND_POINTS };
struct subscription {
	struct bt_gatt_subscribe_params params;
	uint8_t role;
	enum sub_kind kind;
	atomic_t expected_off;
};
struct peer {
	struct bt_conn *conn; /* Only the control thread owns this reference. */
	enum phase phase;
	uint8_t role;
	int64_t deadline, retry_at;
	int64_t closing_at;   /* when it was asked to disconnect: a link that never says it has is let go (B-059) */
	/* A link let go while the controller still called it connected: its reference is kept and it is asked to
	 * disconnect again until it has, no new one is made to the role meanwhile, and the gateway restarts if it never
	 * goes (Codex's review 8, B-059). Control thread only. */
	struct bt_conn *stale;
	int64_t stale_at;
	int left_behind;
	bt_addr_le_t addr;
	struct bt_gatt_exchange_params exchange;
	struct bt_gatt_read_params read;
	struct subscription status_sub, data_sub, points_sub;
	uint8_t status_data[S2I_STATUS_MAX_LEN];
	size_t status_len;
	uint16_t data_handle, data_ccc, status_handle, status_ccc, points_handle, points_ccc;
	uint16_t command_handle; /* the light node's command, or the audio node's DOWN */
	bool points_on; /* subscribed on this connection; a pause leaves it on */
};
static struct peer peers[S2I_ROLES];
static atomic_t mode, scanning, adv_pending, event_overflow;
static atomic_t overflow_recoveries;   /* times the receiver started again after a lost event (B-059) */
static atomic_val_t resume_mode;       /* the mode to start again in, once every link has closed; control thread only */
static int64_t resume_at;
#define OVERFLOW_PAUSE_MS 2000
#define CLOSING_RETRY_MS 5000
#define CLOSING_GIVE_UP_MS 30000
#define STALE_RESTART_MS 120000   /* a link the controller will not close for this long after being let go: restart */
/* What the receiver was last asked to be, `s2i_ble stop`, `live`, `live_radar` or `test` or the start once the network
 * is up, kept apart from the event queue: (number << 4) | mode, the number one more for each. The control thread takes
 * the latest each round, so the last asked always holds, whatever order they were asked and taken in: a stop refused
 * during a recovery, a start queued before a stop, and a stop taken after the start asked after it each undid the last
 * one asked (Codex's reviews 8, 10 and 11, B-059). */
static atomic_t asked;
static atomic_t phase_view[S2I_ROLES];
static atomic_t radar_targets;
/* The Hub's switch (from 0.3.21): off, the radar node's targets are not asked for, so it keeps its radar stopped, on
 * every connection until switched on again. Kept in flash: a restart switched off started the radar again until the
 * Hub's word came (Codex's review of 9067454, B-040). The control thread puts the link right each round, so a switch
 * whose event did not fit the queue, or two in quick turn, still lands. */
static atomic_t radar_wanted = ATOMIC_INIT(1);
/* The switch as last written to flash, or -1 when that is not known: a save that failed is tried again each round
 * (save_radar_switch), not only when the switch changes (Codex's review of 1196308). */
static atomic_t radar_kept = ATOMIC_INIT(-1);
static atomic_t radar_keep;   /* a Hub's switch is to be kept */
/* `s2i_ble stop` lasts until `s2i_ble live`, `live_radar` or `test`, restarts included: kept only in memory, the
 * restart for a link that would not close started the receiver again at boot (Codex's review 9, B-059). */
static atomic_t receiver_stopped;
static atomic_t receiver_stopped_kept = ATOMIC_INIT(-1);   /* as last written to flash; -1 not known */

#ifdef CONFIG_SETTINGS
static int radar_setting(const char *name, size_t len, settings_read_cb read, void *arg)
{
	uint8_t on;

	if (strcmp(name, "on") != 0) { return -ENOENT; }
	if (len != 1 || read(arg, &on, 1) != 1) { return -EINVAL; }
	atomic_set(&radar_wanted, on ? 1 : 0);
	atomic_set(&radar_kept, on ? 1 : 0);
	LOG_INF("radar switch from flash: %s", on ? "on" : "off");
	return 0;
}
SETTINGS_STATIC_HANDLER_DEFINE(s2i_radar, "s2i_radar", NULL, radar_setting, NULL, NULL);

static int receiver_setting(const char *name, size_t len, settings_read_cb read, void *arg)
{
	uint8_t stopped;

	if (strcmp(name, "stopped") != 0) { return -ENOENT; }
	if (len != 1 || read(arg, &stopped, 1) != 1) { return -EINVAL; }
	atomic_set(&receiver_stopped, stopped ? 1 : 0);
	atomic_set(&receiver_stopped_kept, stopped ? 1 : 0);
	if (stopped) {
		atomic_set(&asked, (1 << 4) | 0);   /* a stop asked before this start: what holds until asked otherwise */
	}
	if (stopped) { LOG_INF("receiver stopped by s2i_ble stop before this start: stays stopped"); }
	return 0;
}
SETTINGS_STATIC_HANDLER_DEFINE(s2i_ble, "s2i_ble", NULL, receiver_setting, NULL, NULL);
#endif

/* Tried again each round until it is in flash, like the radar switch. */
static void save_receiver_stop(void)
{
#ifdef CONFIG_SETTINGS
	atomic_val_t stopped = atomic_get(&receiver_stopped);
	if (atomic_get(&receiver_stopped_kept) == stopped) { return; }
	uint8_t value = stopped;
	int err = settings_save_one("s2i_ble/stopped", &value, sizeof(value));
	if (err) {
		static int64_t said;
		if (k_uptime_get() - said > 60000) { LOG_WRN("receiver stop not kept in flash: %d; trying again", err); said = k_uptime_get(); }
		return;
	}
	atomic_set(&receiver_stopped_kept, stopped);
#endif
}

static void save_radar_switch(void)
{
#ifdef CONFIG_SETTINGS
	atomic_val_t want = atomic_get(&radar_wanted);
	if (!atomic_get(&radar_keep) || atomic_get(&radar_kept) == want) { return; }
	uint8_t value = want;
	int err = settings_save_one("s2i_radar/on", &value, sizeof(value));
	if (err) {
		static int64_t said;
		if (k_uptime_get() - said > 60000) { LOG_WRN("radar switch not kept in flash: %d; trying again", err); said = k_uptime_get(); }
		return;
	}
	atomic_set(&radar_kept, want);
#endif
}
static atomic_t wanted[S2I_ROLES];
static bool scan_active;
/* How the gateway is scanning: off, fast for a missing radar, or slow and passive while only the light is missing, so
 * a light node that is not there costs the radar's link about 3 % of the radio instead of all the time it is not sending. */
enum scan_kind { SCAN_OFF, SCAN_FAST, SCAN_SLOW };
static enum scan_kind scan_now;
#define SLOW_SCAN BT_LE_SCAN_PARAM(BT_LE_SCAN_TYPE_PASSIVE, BT_LE_SCAN_OPT_NONE, 0x0640, 0x0030) /* 30 ms each second */
/* One light write at a time: the node answers each in well under 100 ms, and the Hub sends a few a second at most. */
static struct bt_gatt_write_params light_write;
static uint8_t light_data[S2I_LIGHT_WRITE_MAX];
static bool light_writing;
K_MSGQ_DEFINE(events, sizeof(struct event), 16, 4);

/* Which nodes this gateway may take, set by the Hub: the radar and light nodes certified for it, so that a XIAO
 * flashed with this software but never certified is not used, and two rooms' boards stay apart (11/21). Until the Hub
 * says, any node will do: the Hub uses nothing from one that is not certified, and lists it to be certified. */
struct binding {
	uint8_t mode;
	uint8_t count;
	bt_addr_le_t addrs[S2I_BIND_MAX];
};
static struct binding bindings[S2I_ROLES];
static struct k_spinlock bind_lock;
/* Kept in flash, like the radar switch: in memory only, a gateway restarted took any node until the Hub said again,
 * and two rooms' gateways restarted together could each take the other's radar (review C3-15, B-066). A save that
 * failed is tried again each round. */
static atomic_t bind_unsaved;   /* a bit for each role whose binding is still to be kept */

#ifdef CONFIG_SETTINGS
static int bind_setting(const char *name, size_t len, settings_read_cb read, void *arg)
{
	struct binding b;
	int role = name != NULL && name[0] >= '0' && name[0] < '0' + S2I_ROLES && name[1] == '\0' ? name[0] - '0' : -1;

	if (role < 0) { return -ENOENT; }
	if (len != sizeof(b) || read(arg, &b, sizeof(b)) != sizeof(b) || b.mode > S2I_BIND_EXCEPT || b.count > S2I_BIND_MAX ||
	    (b.mode == S2I_BIND_ONLY && b.count == 0)) {
		LOG_WRN("role=%d binding in flash not readable: any node until the Hub says", role);
		return -EINVAL;
	}
	k_spinlock_key_t key = k_spin_lock(&bind_lock);
	bindings[role] = b;
	k_spin_unlock(&bind_lock, key);
	LOG_INF("role=%d binding from flash: mode=%u count=%u", role, b.mode, b.count);
	return 0;
}
SETTINGS_STATIC_HANDLER_DEFINE(s2i_bind, "s2i_bind", NULL, bind_setting, NULL, NULL);
#endif

static void save_bindings(void)
{
#ifdef CONFIG_SETTINGS
	for (int role = 0; role < S2I_ROLES; ++role) {
		if (!(atomic_get(&bind_unsaved) & BIT(role))) { continue; }
		atomic_and(&bind_unsaved, ~BIT(role));   /* a bind meanwhile sets it again */
		k_spinlock_key_t key = k_spin_lock(&bind_lock);
		struct binding b = bindings[role];
		k_spin_unlock(&bind_lock, key);
		char name[] = "s2i_bind/0";
		name[sizeof(name) - 2] = (char)('0' + role);
		int err = settings_save_one(name, &b, sizeof(b));
		if (err) {
			atomic_or(&bind_unsaved, BIT(role));
			static int64_t said;
			if (k_uptime_get() - said > 60000) { LOG_WRN("role=%d binding not kept in flash: %d; trying again", role, err); said = k_uptime_get(); }
		}
	}
#endif
}

static bool allowed(int role, const bt_addr_le_t *addr)
{
	k_spinlock_key_t key = k_spin_lock(&bind_lock);
	const struct binding *b = &bindings[role];
	bool listed = false;
	for (uint8_t i = 0; i < b->count && i < S2I_BIND_MAX; ++i) {
		listed = listed || bt_addr_le_eq(&b->addrs[i], addr);
	}
	bool ok = b->mode == S2I_BIND_ANY || (b->mode == S2I_BIND_ONLY ? listed : !listed);
	k_spin_unlock(&bind_lock, key);
	return ok;
}
K_THREAD_STACK_DEFINE(control_stack, 4096);
static struct k_thread control_thread;

static void post(struct event *e)
{
	/* bt_gatt_dm can report a failure after the connection was released. An
	 * unref without a reference would underflow and block that address for good. */
	if (e->conn && !bt_conn_ref(e->conn)) { return; }
	if (k_msgq_put(&events, e, K_NO_WAIT)) {
		if (e->conn) { bt_conn_unref(e->conn); }
		atomic_inc(&event_overflow); /* Control thread fails closed on lost events. */
	}
}

static void conn_event(enum event_type type, struct bt_conn *conn, int err)
{
	struct event e = {.type = type, .conn = conn, .err = err};
	post(&e);
}

static void connected(struct bt_conn *conn, uint8_t err)
{ conn_event(EV_CONNECT, conn, err); }
static void disconnected(struct bt_conn *conn, uint8_t reason)
{ conn_event(EV_DISCONNECT, conn, reason); }
BT_CONN_CB_DEFINE(s2i_node_connections) = {.connected = connected, .disconnected = disconnected};

static void mtu_done(struct bt_conn *conn, uint8_t err, struct bt_gatt_exchange_params *params)
{ ARG_UNUSED(params); conn_event(EV_MTU, conn, err); }

static uint8_t notified(struct bt_conn *conn, struct bt_gatt_subscribe_params *params,
		       const void *data, uint16_t len)
{
	struct subscription *s = CONTAINER_OF(params, struct subscription, params);
	if (!data) {
		if (s->kind == SUB_KIND_DATA && s->role == 0 && atomic_get(&s->expected_off)) {
			conn_event(EV_DATA_OFF, conn, 0);
		} else {
			conn_event(EV_ERROR, conn, -ENOTCONN);
		}
		return BT_GATT_ITER_STOP;
	}
	/* Bounded copies only. Decode, sequence accounting, UDP and logging are
	 * performed by the transport worker, outside the Bluetooth RX thread. */
	if (s->kind == SUB_KIND_STATUS) { s2i_transport_ble_status(data, len); }
	else if (s->kind == SUB_KIND_POINTS) { s2i_transport_ble_points(data, len); }
	else if (s->role == S2I_ROLE_RADAR) { s2i_transport_ble_targets(data, len); }
	else if (s->role == S2I_ROLE_AUDIO) { s2i_transport_ble_audio(data, len); }
	else { s2i_transport_ble_ack(data, len); }
	return BT_GATT_ITER_CONTINUE;
}

static void subscribed(struct bt_conn *conn, uint8_t err, struct bt_gatt_subscribe_params *params)
{
	struct subscription *s = CONTAINER_OF(params, struct subscription, params);
	/* Zephyr also calls this completion callback for the CCC=0 write. */
	if (atomic_get(&s->expected_off)) {
		if (err) { conn_event(EV_ERROR, conn, err); }
		return;
	}
	conn_event(s->kind == SUB_KIND_STATUS ? EV_SUB_STATUS : s->kind == SUB_KIND_POINTS ? EV_SUB_POINTS : EV_SUB_DATA,
		   conn, err);
}

static uint8_t read_status(struct bt_conn *conn, uint8_t err, struct bt_gatt_read_params *params,
			 const void *data, uint16_t len)
{
	struct peer *p = CONTAINER_OF(params, struct peer, read);
	if (err || (data && p->status_len + len > sizeof(p->status_data))) {
		conn_event(EV_READ, conn, err ? err : -EMSGSIZE);
		return BT_GATT_ITER_STOP;
	}
	if (data) {
		memcpy(p->status_data + p->status_len, data, len);
		p->status_len += len;
		return BT_GATT_ITER_CONTINUE;
	}
	/* Enqueue status before targets can be subscribed: boot_id precedes seq. */
	int result = p->status_len >= S2I_STATUS_MIN_LEN ?
		s2i_transport_ble_status(p->status_data, p->status_len) : -EMSGSIZE;
	conn_event(EV_READ, conn, result);
	return BT_GATT_ITER_STOP;
}

static bool handles(struct bt_gatt_dm *dm, const struct bt_uuid *uuid, uint16_t *value, uint16_t *ccc)
{
	const struct bt_gatt_dm_attr *ch = bt_gatt_dm_char_by_uuid(dm, uuid);
	if (!ch) { return false; }
	const struct bt_gatt_dm_attr *v = bt_gatt_dm_desc_by_uuid(dm, ch, uuid);
	const struct bt_gatt_dm_attr *c = bt_gatt_dm_desc_by_uuid(dm, ch, BT_UUID_GATT_CCC);
	if (!v || !c) { return false; }
	*value = v->handle;
	*ccc = c->handle;
	return true;
}

static void discovered(struct bt_gatt_dm *dm, void *context)
{
	struct peer *p = context;
	struct event e = {.type = EV_DISCOVERY, .conn = bt_gatt_dm_conn_get(dm)};
	/* What comes up (targets, the light's ACKs, the audio node's UP) and, for the light and audio nodes, where to write */
	const struct bt_uuid *up = p->role == S2I_ROLE_RADAR ? &target_uuid.uuid :
				   p->role == S2I_ROLE_LIGHT ? &ack_uuid.uuid : &audio_up_uuid.uuid;
	bool ok = handles(dm, up, &e.handles[0], &e.handles[1]);
	if (!p->role) { ok = ok && handles(dm, &status_uuid.uuid, &e.handles[2], &e.handles[3]); }
	if (p->role) {
		const struct bt_uuid *write = p->role == S2I_ROLE_LIGHT ? &command_uuid.uuid : &audio_down_uuid.uuid;
		const struct bt_gatt_dm_attr *ch = bt_gatt_dm_char_by_uuid(dm, write);
		const struct bt_gatt_dm_attr *v = ch ? bt_gatt_dm_desc_by_uuid(dm, ch, write) : NULL;
		ok = ok && v;
		e.handles[2] = v ? v->handle : 0;
	}
	/* Optional: nodes before 11/2 have no point cloud, and the handles stay 0. */
	if (!p->role) { handles(dm, &points_uuid.uuid, &e.handles[4], &e.handles[5]); }
	e.err = ok ? 0 : -ENOENT;
	/* Release the singleton discovery context before another role can start. */
	bool held = bt_conn_ref(e.conn) != NULL;
	bt_gatt_dm_data_release(dm);
	if (held) {
		post(&e);
		bt_conn_unref(e.conn);
	}
}
static void no_service(struct bt_conn *conn, void *context)
{ ARG_UNUSED(context); conn_event(EV_ERROR, conn, -ENOENT); }
static void discovery_error(struct bt_conn *conn, int err, void *context)
{ ARG_UNUSED(context); conn_event(EV_ERROR, conn, err); }
static const struct bt_gatt_dm_cb dm_cb = {
	.completed = discovered, .service_not_found = no_service, .error_found = discovery_error};

/* What `s2i_ble nearby` heard. The Bluetooth thread fills it while listening is set. */
#define NEARBY_MAX 16
#define NEARBY_NAME_LEN 20
#define NEARBY_MS 4000
struct nearby_device {
	bt_addr_le_t addr;
	int8_t rssi;
	char name[NEARBY_NAME_LEN + 1];
};
static struct nearby_device nearby[NEARBY_MAX];
static size_t nearby_count;
static atomic_t listening;

static bool parse_name(struct bt_data *data, void *context)
{
	char *name = context;
	if (data->type != BT_DATA_NAME_COMPLETE && data->type != BT_DATA_NAME_SHORTENED) { return true; }
	size_t len = MIN(data->data_len, NEARBY_NAME_LEN);
	for (size_t i = 0; i < len; ++i) { name[i] = isprint(data->data[i]) ? data->data[i] : '?'; }
	name[len] = '\0';
	return false;
}
static struct nearby_device *nearby_slot(const struct bt_le_scan_recv_info *info)
{
	struct nearby_device *weakest = &nearby[0];
	for (size_t i = 0; i < nearby_count; ++i) {
		if (bt_addr_le_eq(&nearby[i].addr, info->addr)) { return &nearby[i]; }
		if (nearby[i].rssi < weakest->rssi) { weakest = &nearby[i]; }
	}
	/* A building holds more than fit here. Keep the closest. */
	if (nearby_count == NEARBY_MAX && weakest->rssi >= info->rssi) { return NULL; }
	struct nearby_device *d = nearby_count < NEARBY_MAX ? &nearby[nearby_count++] : weakest;
	d->addr = *info->addr;
	d->name[0] = '\0';
	return d;
}
static void nearby_heard(const struct bt_le_scan_recv_info *info, struct net_buf_simple *ad)
{
	struct nearby_device *d = nearby_slot(info);
	if (!d) { return; }
	d->rssi = info->rssi;
	struct net_buf_simple_state kept;
	net_buf_simple_save(ad, &kept);
	bt_data_parse(ad, parse_name, d->name);
	net_buf_simple_restore(ad, &kept);
}

struct ad_match { int role; int mode; };
static bool parse_ad(struct bt_data *data, void *context)
{
	struct ad_match *m = context;
	if (data->type != BT_DATA_UUID128_ALL && data->type != BT_DATA_UUID128_SOME) { return true; }
	for (size_t offset = 0; offset + 16 <= data->data_len; offset += 16) {
		for (int role = 0; role < S2I_ROLES; ++role) {
			const struct bt_uuid_128 *uuid = m->mode == 2 ? &test_svc[role] : &live_svc[role];
			if (atomic_get(&wanted[role]) && !memcmp(data->data + offset, uuid->val, 16)) {
				m->role = role;
				return false;
			}
		}
	}
	return true;
}
static void scan_received(const struct bt_le_scan_recv_info *info, struct net_buf_simple *ad)
{
	if (atomic_get(&listening)) { nearby_heard(info, ad); }
	int current_mode = atomic_get(&mode);
	if (!current_mode || !(info->adv_props & BT_GAP_ADV_PROP_CONNECTABLE)) { return; }
	struct ad_match match = {.role = -1, .mode = current_mode};
	bt_data_parse(ad, parse_ad, &match);
	if (match.role >= 0 && allowed(match.role, info->addr) && atomic_cas(&adv_pending, 0, 1)) {
		struct event e = {.type = EV_ADV, .addr = *info->addr, .role = match.role};
		post(&e);
	}
}
static struct bt_le_scan_cb scan_cb = {.recv = scan_received};

static void phase_set(struct peer *p, enum phase phase)
{
	p->phase = phase;
	atomic_set(&phase_view[p->role], phase);
	p->deadline = k_uptime_get() + 15000;
}
static void close_peer(struct peer *p, int reason)
{
	LOG_WRN("role=%u closing, reason=%d", p->role, reason);
	phase_set(p, CLOSING);
	p->closing_at = k_uptime_get();
	if (p->conn) {
		int err = bt_conn_disconnect(p->conn, BT_HCI_ERR_REMOTE_USER_TERM_CONN);
		if (err && err != -ENOTCONN) { LOG_WRN("role=%u disconnect failed=%d; tried again", p->role, err); }
	}
}
static struct peer *find_peer(struct bt_conn *conn)
{
	if (!conn) { return NULL; }
	for (int i = 0; i < S2I_ROLES; ++i) { if (peers[i].conn == conn) { return &peers[i]; } }
	return NULL;
}
static int subscribe_to(struct peer *p, enum sub_kind kind)
{
	struct subscription *sub = kind == SUB_KIND_STATUS ? &p->status_sub :
				   kind == SUB_KIND_POINTS ? &p->points_sub : &p->data_sub;
	memset(&sub->params, 0, sizeof(sub->params));
	sub->role = p->role;
	sub->kind = kind;
	atomic_clear(&sub->expected_off);
	sub->params.notify = notified;
	sub->params.subscribe = subscribed;
	sub->params.value = BT_GATT_CCC_NOTIFY;
	sub->params.value_handle = kind == SUB_KIND_STATUS ? p->status_handle :
				   kind == SUB_KIND_POINTS ? p->points_handle : p->data_handle;
	sub->params.ccc_handle = kind == SUB_KIND_STATUS ? p->status_ccc :
				 kind == SUB_KIND_POINTS ? p->points_ccc : p->data_ccc;
	atomic_set_bit(sub->params.flags, BT_GATT_SUBSCRIBE_FLAG_VOLATILE);
	phase_set(p, kind == SUB_KIND_STATUS ? SUB_STATUS : kind == SUB_KIND_POINTS ? SUB_POINTS : SUB_DATA);
	return bt_gatt_subscribe(p->conn, &sub->params);
}
static int subscribe(struct peer *p, bool status)
{ return subscribe_to(p, status ? SUB_KIND_STATUS : SUB_KIND_DATA); }
static void tell_peer(const struct peer *p, bool here)
{
	uint8_t addr[7] = {p->addr.type};
	memcpy(addr + 1, p->addr.a.val, sizeof(p->addr.a.val));
	s2i_transport_ble_peer(p->role, here ? addr : NULL);
}
/* The speaker node's downlink: frames from the Hub wait here and a thread of their own writes them, so neither the Wi-Fi
 * worker nor this control thread ever waits on a Bluetooth buffer. */
struct audio_frame {
	uint8_t len;
	uint8_t data[S2I_AUDIO_DOWN_FRAME_MAX];
};
K_MSGQ_DEFINE(audio_down, sizeof(struct audio_frame), 12, 4); /* 240 ms of speech: the Hub keeps 200 ms ahead */
#define AUDIO_CONN_PARAM BT_LE_CONN_PARAM(12, 12, 0, 400) /* 15 ms, supervision 4 s */
K_THREAD_STACK_DEFINE(audio_stack, 1536);
static struct k_thread audio_thread;
static struct k_spinlock audio_lock;
static struct bt_conn *audio_conn; /* a reference of its own while the audio node is ready */
static uint16_t audio_handle;
static atomic_t audio_drops;

static void audio_link_set(struct peer *p)
{
	struct bt_conn *held = bt_conn_ref(p->conn);
	k_spinlock_key_t key = k_spin_lock(&audio_lock);
	struct bt_conn *old = audio_conn;
	audio_conn = held;
	audio_handle = p->command_handle;
	k_spin_unlock(&audio_lock, key);
	if (old) { bt_conn_unref(old); }
}
static void audio_link_clear(void)
{
	k_spinlock_key_t key = k_spin_lock(&audio_lock);
	struct bt_conn *old = audio_conn;
	audio_conn = NULL;
	audio_handle = 0;
	k_spin_unlock(&audio_lock, key);
	if (old) { bt_conn_unref(old); }
	k_msgq_purge(&audio_down);
}
static void audio_sender(void *a, void *b, void *c)
{
	ARG_UNUSED(a); ARG_UNUSED(b); ARG_UNUSED(c);
	struct audio_frame f;
	while (true) {
		k_msgq_get(&audio_down, &f, K_FOREVER);
		k_spinlock_key_t key = k_spin_lock(&audio_lock);
		struct bt_conn *conn = audio_conn ? bt_conn_ref(audio_conn) : NULL;
		uint16_t handle = audio_handle;
		k_spin_unlock(&audio_lock, key);
		if (!conn || !handle || bt_gatt_write_without_response(conn, handle, f.data, f.len, false)) {
			atomic_inc(&audio_drops);
		}
		if (conn) { bt_conn_unref(conn); }
	}
}
int s2i_ble_audio_write(const uint8_t *data, size_t len)
{
	struct audio_frame f = {.len = (uint8_t)len};
	if (!len || len > sizeof(f.data)) { return -EINVAL; }
	memcpy(f.data, data, len);
	if (k_msgq_put(&audio_down, &f, K_NO_WAIT)) {
		atomic_inc(&audio_drops);
		return -ENOBUFS;
	}
	return 0;
}

static void ready(struct peer *p)
{
	phase_set(p, READY);
	tell_peer(p, true);
	if (p->role == S2I_ROLE_AUDIO) { audio_link_set(p); }
	if (p->role == 0) { atomic_set(&radar_targets, 1); }
	s2i_transport_ble_link(p->role, 2, bt_gatt_get_mtu(p->conn));
	LOG_INF("role=%u ready MTU=%u points=%u", p->role, bt_gatt_get_mtu(p->conn), p->points_on);
}
/* A connection that has gone: everything kept for it let go, and the role free to connect again in 2 s. */
static void release_peer(struct peer *p)
{
	if (p->role == 0) { atomic_clear(&radar_targets); }
	if (p->role == S2I_ROLE_LIGHT) { light_writing = false; p->command_handle = 0; }
	if (p->role == S2I_ROLE_AUDIO) { audio_link_clear(); p->command_handle = 0; }
	s2i_transport_ble_link(p->role, 0, 0);
	tell_peer(p, false);
	bt_conn_unref(p->conn);
	p->conn = NULL;
	phase_set(p, IDLE);
	p->retry_at = k_uptime_get() + 2000;
	LOG_INF("role=%u disconnected; retry >=2s", p->role);
}
/* The radar's targets let go: the node stops its radar. Status, and the link, stay. */
static int pause_radar(struct peer *p)
{
	atomic_set(&p->data_sub.expected_off, 1);
	phase_set(p, PAUSING);
	return bt_gatt_unsubscribe(p->conn, &p->data_sub.params);
}
static void discover_peer(struct peer *p)
{
	uint16_t mtu = bt_gatt_get_mtu(p->conn);
	if ((p->role == S2I_ROLE_RADAR && mtu < S2I_TARGETS_MIN_MTU) || (p->role == S2I_ROLE_AUDIO && mtu < S2I_AUDIO_MIN_MTU)) {
		close_peer(p, -EMSGSIZE);
		return;
	}
	struct bt_uuid_128 *svc = atomic_get(&mode) == 2 ? &test_svc[p->role] : &live_svc[p->role];
	phase_set(p, DISCOVERING);
	int err = bt_gatt_dm_start(p->conn, &svc->uuid, &dm_cb, p);
	if (err) { close_peer(p, err); }
}
/* After a phone or computer has used the update service, a node that drops can leave its connection object held inside
 * the Bluetooth stack, disconnected but never released. The stack then refuses every new connection to that node, so the
 * radar stays away until a restart. All of this file's references are accounted for, so nothing here can release it. */
static bool connection_left_behind(const bt_addr_le_t *addr)
{
	struct bt_conn *held = bt_conn_lookup_addr_le(BT_ID_DEFAULT, addr);
	struct bt_conn_info info;
	bool left = held && bt_conn_get_info(held, &info) == 0 && info.state == BT_CONN_STATE_DISCONNECTED;

	if (held) { bt_conn_unref(held); }
	return left;
}
static void scan_update(void)
{
	bool on = atomic_get(&mode) != 0;
	bool settling = false;
	int64_t now = k_uptime_get();
	for (int i = 0; i < S2I_ROLES; ++i) {
		bool want = peers[i].phase == IDLE && now >= peers[i].retry_at &&
			(atomic_get(&mode) != 3 || i == 0);
		atomic_set(&wanted[i], want);
		/* Serialize connection setup and the singleton GATT discovery manager. */
		if (peers[i].phase != IDLE && peers[i].phase != READY && peers[i].phase != PAUSED) { settling = true; }
	}
	enum scan_kind kind = SCAN_OFF;
	if (!settling && (atomic_get(&listening) || (on && atomic_get(&wanted[0])))) { kind = SCAN_FAST; }
	else if (!settling && on && (atomic_get(&wanted[S2I_ROLE_LIGHT]) || atomic_get(&wanted[S2I_ROLE_AUDIO]))) { kind = SCAN_SLOW; }
	if (kind == scan_now) { return; }
	int err = 0;
	if (scan_now != SCAN_OFF) {
		err = bt_le_scan_stop();
		if (err && err != -EALREADY) { LOG_WRN("scan stop failed=%d", err); return; }
	}
	scan_now = SCAN_OFF;
	scan_active = false;
	atomic_clear(&scanning);
	if (kind == SCAN_OFF) { return; }
	err = bt_le_scan_start(kind == SCAN_FAST ? BT_LE_SCAN_ACTIVE : SLOW_SCAN, NULL);
	if (!err || err == -EALREADY) {
		scan_now = kind;
		scan_active = true;
		atomic_set(&scanning, kind);
	} else { LOG_WRN("scan start failed=%d", err); }
}

static void light_written(struct bt_conn *conn, uint8_t err, struct bt_gatt_write_params *params)
{
	ARG_UNUSED(conn); ARG_UNUSED(params);
	struct event e = {.type = EV_LIGHT_WRITTEN, .err = err};
	if (k_msgq_put(&events, &e, K_NO_WAIT)) { atomic_inc(&event_overflow); }
}

/* Only the control thread writes: the peer and its connection are its own. A command that cannot be written is answered
 * BUSY by the gateway, so the Hub always hears back about each seq. */
static void light_command(const uint8_t *data, uint8_t len)
{
	struct peer *p = &peers[1];
	uint16_t seq = sys_get_le16(data);
	if (p->phase != READY || !p->command_handle || light_writing) {
		s2i_transport_light_result(seq, S2I_LIGHT_BUSY);
		return;
	}
	memcpy(light_data, data, len);
	memset(&light_write, 0, sizeof(light_write));
	light_write.func = light_written;
	light_write.handle = p->command_handle;
	light_write.data = light_data;
	light_write.length = len;
	int err = bt_gatt_write(p->conn, &light_write);
	if (err) {
		LOG_WRN("light write failed=%d", err);
		s2i_transport_light_result(seq, S2I_LIGHT_BUSY);
		return;
	}
	light_writing = true;
}
static void handle_event(struct event *e)
{
	if (e->type == EV_PAUSE || e->type == EV_RESUME || e->type == EV_RECONNECT) {
		struct peer *p = &peers[0];
		/* Not connected: radar_wanted is applied when it is (EV_SUB_STATUS) */
		if (!p->conn) { LOG_INF("radar control: no connection yet"); return; }
		int err = 0;
		if (e->type == EV_PAUSE && p->phase == READY) {
			err = pause_radar(p);
		} else if (e->type == EV_RESUME && p->phase == PAUSED) {
			err = subscribe(p, false);
		} else if (e->type == EV_RECONNECT) {
			close_peer(p, 0); /* Preserve scan mode: reconnection is automatic. */
		} else { LOG_WRN("radar control rejected phase=%u", p->phase); }
		if (err) { close_peer(p, err); }
		return;
	}
	if (e->type == EV_LIGHT_WRITE) { light_command(e->light, e->light_len); return; }
	if (e->type == EV_BIND) {
		struct peer *p = &peers[e->role];
		if (p->conn && p->phase != CLOSING && !allowed(p->role, &p->addr)) {
			LOG_INF("role=%u node is not this gateway's; letting it go", p->role);
			close_peer(p, 0);
		}
		return;
	}
	if (e->type == EV_LIGHT_WRITTEN) {
		light_writing = false;
		if (e->err) {
			LOG_WRN("light write rejected att=%d", e->err);
			s2i_transport_light_result(sys_get_le16(light_data), S2I_LIGHT_BUSY);
		}
		return;
	}
	if (e->type == EV_ADV) {
		atomic_clear(&adv_pending);
		struct peer *p = &peers[e->role];
		if (!atomic_get(&mode) || p->phase != IDLE || p->stale || !scan_active || !allowed(e->role, &e->addr)) { return; }
		bt_le_scan_stop();
		scan_active = false;
		scan_now = SCAN_OFF;
		atomic_clear(&scanning);
		p->addr = e->addr;
		phase_set(p, CONNECTING);
		/* The audio node every 15 ms: at the default 30-50 ms, shared with the radar and light, a frame or two went each
		 * interval and speech, 50 frames a second each way, ran dry (11/21). At 1M: 2M was tried and crowded the
		 * gateway's Wi-Fi, 27 failed sends in 30 s with nothing playing against 2 a minute at 1M, and the radar slowed */
		int err = bt_conn_le_create(&p->addr, BT_CONN_LE_CREATE_CONN,
					    p->role == S2I_ROLE_AUDIO ? AUDIO_CONN_PARAM : BT_LE_CONN_PARAM_DEFAULT, &p->conn);
		if (err) {
			p->conn = NULL;
			phase_set(p, IDLE);
			p->retry_at = k_uptime_get() + 2000;
			LOG_WRN("role=%u create failed=%d", p->role, err);
			if (err == -EINVAL && connection_left_behind(&p->addr) && ++p->left_behind >= LEFT_BEHIND_TRIES) {
				LOG_ERR("role=%u connection left behind; restarting", p->role);
				sys_reboot(SYS_REBOOT_COLD);
			}
		} else {
			p->left_behind = 0;
		}
		return;
	}
	struct peer *p = find_peer(e->conn);
	if (!p) { return; } /* SMP peripheral connections belong to the other service. */
	int err = 0;
	if (e->type == EV_DISCONNECT || (e->type == EV_CONNECT && e->err)) {
		release_peer(p);
		return;
	}
	if (p->phase == CLOSING) { return; }
	if (e->err || e->type == EV_ERROR) { close_peer(p, e->err); return; }
	switch (e->type) {
	case EV_CONNECT:
		s2i_transport_ble_link(p->role, 1, bt_gatt_get_mtu(p->conn));
		p->exchange.func = mtu_done;
		phase_set(p, MTU);
		err = bt_gatt_exchange_mtu(p->conn, &p->exchange);
		if (err == -EALREADY) { discover_peer(p); err = 0; }
		break;
	case EV_MTU: discover_peer(p); break;
	case EV_DISCOVERY:
		p->data_handle = e->handles[0]; p->data_ccc = e->handles[1];
		p->status_handle = e->handles[2]; p->status_ccc = e->handles[3];
		p->points_handle = e->handles[4]; p->points_ccc = e->handles[5];
		p->command_handle = p->role != S2I_ROLE_RADAR ? e->handles[2] : 0;
		p->points_on = false;
		if (p->role) { err = subscribe(p, false); break; }
		p->status_len = 0;
		memset(&p->read, 0, sizeof(p->read));
		p->read.func = read_status;
		p->read.handle_count = 1;
		p->read.single.handle = p->status_handle;
		phase_set(p, READING);
		err = bt_gatt_read(p->conn, &p->read);
		break;
	case EV_READ: {
		struct s2i_radar_status status;
		if (!s2i_status_decode(p->status_data, p->status_len, &status)) {
			err = -EBADMSG;
			break;
		}
		err = subscribe(p, true);
		break;
	}
	case EV_SUB_STATUS:
		if (p->role == S2I_ROLE_RADAR && !atomic_get(&radar_wanted)) {
			/* Switched off at the Hub (B-040): connected and reporting its status, its targets not asked for, so
			 * the node keeps the radar stopped (radar_node ble_svc.c) */
			phase_set(p, PAUSED);
			tell_peer(p, true);
			s2i_transport_ble_link(p->role, 2, bt_gatt_get_mtu(p->conn));
			LOG_INF("radar connected and kept stopped: switched off at the Hub");
			break;
		}
		err = subscribe(p, false);
		break;
	case EV_SUB_DATA:
		/* After a pause only the targets come back; the points were never let go. */
		if (p->role == 0 && p->points_handle && !p->points_on) { err = subscribe_to(p, SUB_KIND_POINTS); break; }
		ready(p);
		if (p->role == S2I_ROLE_RADAR && !atomic_get(&radar_wanted)) { err = pause_radar(p); }   /* switched off meanwhile */
		break;
	case EV_SUB_POINTS:
		p->points_on = true;
		ready(p);
		if (p->role == S2I_ROLE_RADAR && !atomic_get(&radar_wanted)) { err = pause_radar(p); }
		break;
	case EV_DATA_OFF:
		atomic_clear(&radar_targets);
		phase_set(p, PAUSED);
		LOG_INF("radar targets unsubscribed; status remains subscribed");
		if (atomic_get(&radar_wanted)) { err = subscribe(p, false); }   /* switched on while it was stopping */
		break;
	default: break;
	}
	if (err) { close_peer(p, err); }
}
/* Asks for this mode (0 off, 1 live, 2 test, 3 radar only), after whatever was asked before. */
static void ask_mode(atomic_val_t wanted)
{
	atomic_val_t was;

	do {
		was = atomic_get(&asked);
	} while (!atomic_cas(&asked, was, (((was >> 4) + 1) << 4) | (wanted & 0xF)));
}

static void control(void *a, void *b, void *c)
{
	ARG_UNUSED(a); ARG_UNUSED(b); ARG_UNUSED(c);
	atomic_val_t taken = 0;   /* what was asked, as last taken: nothing yet */
	while (true) {
		struct event e;
		if (k_msgq_get(&events, &e, K_MSEC(100)) == 0) {
			handle_event(&e);
			if (e.conn) { bt_conn_unref(e.conn); }
		}
		if (atomic_get(&event_overflow)) {
			/* An event was lost, so no link's state can be trusted: all are closed and started again from nothing.
			 * The receiver stayed off until the gateway restarted, every node lost (review of 11/23, B-059). */
			atomic_val_t was = atomic_get(&mode);
			atomic_clear(&mode);
			for (int i = 0; i < S2I_ROLES; ++i) {
				if (peers[i].conn && peers[i].phase != CLOSING) { close_peer(&peers[i], -ENOBUFS); }
			}
			atomic_clear(&event_overflow);
			atomic_inc(&overflow_recoveries);
			if (was) { resume_mode = was; }
			resume_at = k_uptime_get() + OVERFLOW_PAUSE_MS;
			LOG_ERR("BLE event lost; links closed, receiver starts again in %d ms", OVERFLOW_PAUSE_MS);
		}
		atomic_val_t now_asked = atomic_get(&asked);
		if (now_asked != taken) {
			/* the last asked holds, over a recovery under way too: what was asked before is gone */
			taken = now_asked;
			atomic_set(&mode, now_asked & 0xF);
			resume_mode = 0;
			for (int i = 0; i < S2I_ROLES; ++i) {
				if (peers[i].conn && peers[i].phase != CLOSING) { close_peer(&peers[i], 0); }
			}
			LOG_INF("BLE receiver mode=%ld (0=off,1=live,2=test,3=radar-only)", atomic_get(&mode));
		}
		save_radar_switch();
		save_receiver_stop();
		save_bindings();
		/* The radar's link as the switch says, whatever events were lost or came in quick turn (B-040) */
		struct peer *r = &peers[S2I_ROLE_RADAR];
		bool want = atomic_get(&radar_wanted);
		if (r->conn && ((r->phase == READY && !want) || (r->phase == PAUSED && want))) {
			int err = want ? subscribe(r, false) : pause_radar(r);
			if (err) { close_peer(r, err); }
		}
		/* A link closing that never says it has (its disconnect lost with an event, or refused): asked again every
		 * CLOSING_RETRY_MS, let go once it reads disconnected, and in any case after CLOSING_GIVE_UP_MS, so no lost
		 * event or stuck driver keeps a role, and the receiver, waiting for ever (Codex's review of e72ad1a) */
		for (int i = 0; i < S2I_ROLES; ++i) {
			struct peer *p = &peers[i];
			int64_t closing_for = k_uptime_get() - p->closing_at;
			if (p->phase != CLOSING || !p->conn || closing_for < CLOSING_RETRY_MS) { continue; }
			struct bt_conn_info info;
			bool gone = bt_conn_get_info(p->conn, &info) == 0 && info.state == BT_CONN_STATE_DISCONNECTED;
			if (gone || closing_for >= CLOSING_GIVE_UP_MS) {
				if (!gone) {
					LOG_ERR("role=%u never said it disconnected; let go, still asked to", p->role);
					p->stale = bt_conn_ref(p->conn);
					p->stale_at = k_uptime_get();
				}
				release_peer(p);
			} else if (closing_for / CLOSING_RETRY_MS != (closing_for - 100) / CLOSING_RETRY_MS) {
				bt_conn_disconnect(p->conn, BT_HCI_ERR_REMOTE_USER_TERM_CONN);
			}
		}
		for (int i = 0; i < S2I_ROLES; ++i) {
			struct peer *p = &peers[i];
			int64_t stale_for = k_uptime_get() - p->stale_at;
			if (!p->stale || stale_for / CLOSING_RETRY_MS == (stale_for - 100) / CLOSING_RETRY_MS) { continue; }
			struct bt_conn_info info;
			/* closed only when it says so: a query that fails says nothing (Codex's review 9, B-059) */
			if (bt_conn_get_info(p->stale, &info) == 0 && info.state == BT_CONN_STATE_DISCONNECTED) {
				bt_conn_unref(p->stale);
				p->stale = NULL;
				LOG_INF("role=%u old link closed at last", p->role);
			} else if (stale_for >= STALE_RESTART_MS && !atomic_get(&receiver_stopped)) {
				/* stopped by hand, the receiver needs the link for nothing: no restart, which could start it again
				 * if the stop had not reached flash (Codex's review 10, B-059) */
				LOG_ERR("role=%u old link never closed; restarting", p->role);
				sys_reboot(SYS_REBOOT_COLD);
			} else {
				bt_conn_disconnect(p->stale, BT_HCI_ERR_REMOTE_USER_TERM_CONN);
			}
		}
		if (resume_mode && k_uptime_get() >= resume_at) {
			bool closing = false;
			for (int i = 0; i < S2I_ROLES; ++i) {
				closing = closing || peers[i].phase == CLOSING;
			}
			if (closing) {
				resume_at = k_uptime_get() + 1000;
			} else {
				atomic_set(&mode, resume_mode);
				resume_mode = 0;
				LOG_INF("BLE receiver started again after a lost event, mode=%ld", (long)atomic_get(&mode));
			}
		}
		for (int i = 0; i < S2I_ROLES; ++i) {
			struct peer *p = &peers[i];
			if (p->phase != IDLE && p->phase != READY && p->phase != PAUSED && p->phase != CLOSING && k_uptime_get() > p->deadline) {
				close_peer(p, -ETIMEDOUT);
			}
		}
		scan_update();
	}
}
static int nearby_command(const struct shell *sh)
{
	static const char *const roles[] = {"radar", "light", "audio"};
	char addr[BT_ADDR_STR_LEN];

	nearby_count = 0;
	atomic_set(&listening, 1);
	k_msleep(NEARBY_MS);
	atomic_clear(&listening);
	k_msleep(150);  /* the control thread stops the scan on its next pass */
	for (int i = 0; i < S2I_ROLES; ++i) {
		if (atomic_get(&phase_view[i]) == READY) {
			bt_addr_to_str(&peers[i].addr.a, addr, sizeof(addr));
			shell_print(sh, "LINK %s %s", roles[i], addr);
		}
	}
	for (size_t i = 0; i < nearby_count; ++i) {
		bt_addr_to_str(&nearby[i].addr.a, addr, sizeof(addr));
		shell_print(sh, "HEARD %s %d %s", addr, nearby[i].rssi, nearby[i].name);
	}
	shell_print(sh, "Nearby done");
	return 0;
}
static int command(const struct shell *sh, size_t argc, char **argv)
{
	ARG_UNUSED(argc);
	if (!strcmp(argv[1], "status")) {
		shell_print(sh, "mode=%ld scan=%ld radar_phase=%ld light_phase=%ld audio_phase=%ld event_overflow=%ld overflow_restarts=%ld radar_targets=%ld radar_wanted=%ld audio_drops=%ld",
			atomic_get(&mode), atomic_get(&scanning), atomic_get(&phase_view[0]),
			atomic_get(&phase_view[1]), atomic_get(&phase_view[2]), atomic_get(&event_overflow), atomic_get(&overflow_recoveries),
			atomic_get(&radar_targets), atomic_get(&radar_wanted), atomic_get(&audio_drops));
		return 0;
	}
	if (!strcmp(argv[1], "nearby")) { return nearby_command(sh); }
	static const char *const modes[] = {"stop", "live", "test", "live_radar"};
	for (int wanted = 0; wanted < (int)ARRAY_SIZE(modes); ++wanted) {
		if (strcmp(argv[1], modes[wanted])) { continue; }
		/* stopped, it stays so after a restart too, until started again by hand */
		atomic_set(&receiver_stopped, wanted == 0);
		ask_mode(wanted);
		shell_print(sh, "Requested %s", argv[1]);
		if (wanted == 1 || wanted == 3) { shell_print(sh, "Live target subscription can start radar sensing"); }
		return 0;
	}
	struct event e = {.type = EV_PAUSE};
	if (!strcmp(argv[1], "targets_off")) { e.type = EV_PAUSE; atomic_clear(&radar_wanted); }
	else if (!strcmp(argv[1], "targets_on")) { e.type = EV_RESUME; atomic_set(&radar_wanted, 1); }
	else if (!strcmp(argv[1], "reconnect")) { e.type = EV_RECONNECT; }
	else { return -EINVAL; }
	if (atomic_get(&event_overflow) || resume_mode) { return -EBUSY; }   /* starting again after a lost event */
	if (k_msgq_put(&events, &e, K_NO_WAIT)) { return -ENOBUFS; }
	shell_print(sh, "Requested %s", argv[1]);
	if (e.type == EV_RESUME) { shell_print(sh, "Live target subscription can start radar sensing"); }
	return 0;
}
SHELL_CMD_ARG_REGISTER(s2i_ble, NULL, "status|test|live|live_radar|targets_off|targets_on|reconnect|stop|nearby", command, 2, 0);

int s2i_ble_receiver_start(void)
{
	for (int i = 0; i < S2I_ROLES; ++i) { peers[i].role = i; }
	bt_le_scan_cb_register(&scan_cb);
	k_thread_create(&control_thread, control_stack, K_THREAD_STACK_SIZEOF(control_stack),
			control, NULL, NULL, NULL, 7, 0, K_NO_WAIT);
	k_thread_name_set(&control_thread, "s2i_ble_control");
	k_thread_create(&audio_thread, audio_stack, K_THREAD_STACK_SIZEOF(audio_stack),
			audio_sender, NULL, NULL, NULL, 7, 0, K_NO_WAIT);
	k_thread_name_set(&audio_thread, "s2i_audio_down");
	LOG_INF("BLE receiver initialized; scanning OFF until IPv4 is ready or a shell command");
	return 0;
}

void s2i_ble_receiver_follow_radar(void)
{
	/* Only while nothing has ever been asked, in one step with the asking: a stop asked between a look at the stop
	 * and the asking was undone by it (Codex's review 12, B-059). A stop kept from before this start counts as asked
	 * (receiver_setting), and so does a DHCP renewal's second try. */
	if (atomic_cas(&asked, 0, (1 << 4) | 1)) {   /* the radar, and the light node */
		LOG_INF("BLE receiver asked to start: the network is up");
	} else {
		LOG_INF("receiver left as last asked (s2i_ble stop or a start by hand)");
	}
}

int s2i_ble_bind(uint8_t role, uint8_t mode, const uint8_t *addrs, uint8_t count)
{
	if (role >= S2I_ROLES || mode > S2I_BIND_EXCEPT || count > S2I_BIND_MAX || (mode == S2I_BIND_ONLY && count == 0) ||
	    (count && addrs == NULL)) {
		return -EINVAL;
	}
	struct binding b = {.mode = mode, .count = count};
	for (uint8_t i = 0; i < count; ++i) {
		b.addrs[i].type = addrs[7 * i];
		memcpy(b.addrs[i].a.val, &addrs[7 * i + 1], sizeof(b.addrs[i].a.val));
	}
	k_spinlock_key_t key = k_spin_lock(&bind_lock);
	bindings[role] = b;
	k_spin_unlock(&bind_lock, key);
	atomic_or(&bind_unsaved, BIT(role));   /* kept by the control thread's next round */
	LOG_INF("role=%u binding mode=%u count=%u", role, mode, count);
	struct event e = {.type = EV_BIND, .role = role};
	/* Not post(), as for a light command: a full queue must not close the links */
	return k_msgq_put(&events, &e, K_NO_WAIT) ? -ENOBUFS : 0;
}

int s2i_ble_radar_power(bool on, bool keep)
{
	bool changed = atomic_set(&radar_wanted, on) != on;
	if (keep) { atomic_set(&radar_keep, 1); }
	struct event e = {.type = on ? EV_RESUME : EV_PAUSE};
	/* Only to act at once: the control thread puts the link right each round anyway, so a full queue loses nothing.
	 * Not post(), which would close the links. */
	k_msgq_put(&events, &e, K_NO_WAIT);
	return changed;
}

void s2i_ble_radar_state(bool *wanted, bool *measuring)
{
	*wanted = atomic_get(&radar_wanted);
	*measuring = atomic_get(&radar_targets);
}

int s2i_ble_light_command(const uint8_t *data, size_t len)
{
	struct event e = {.type = EV_LIGHT_WRITE, .light_len = (uint8_t)len};
	if (len != S2I_LIGHT_COMMAND_LEN && len != S2I_LIGHT_EFFECT_LEN) { return -EINVAL; }
	memcpy(e.light, data, len);
	/* Not post(): a full queue here is the Hub sending too fast, not a lost Bluetooth event, so it must not close the links. */
	return k_msgq_put(&events, &e, K_NO_WAIT) ? -ENOBUFS : 0;
}
