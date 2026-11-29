#include <errno.h>
#include <limits.h>
#include <string.h>
#include <zephyr/bluetooth/bluetooth.h>
#include <zephyr/bluetooth/conn.h>
#include <zephyr/bluetooth/gatt.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/logging/log_ctrl.h>
#include <zephyr/mgmt/mcumgr/transport/smp_bt.h>
#include <zephyr/net/net_event.h>
#include <zephyr/net/net_if.h>
#include <zephyr/net/net_mgmt.h>
#include <zephyr/net/wifi_credentials.h>
#include <zephyr/net/wifi_mgmt.h>
#include <zephyr/net/dhcpv4.h>
#include <zephyr/net/icmp.h>
#include <zephyr/sys/reboot.h>
#include <zephyr/net/socket.h>
#include <coex.h>
#include <zephyr/settings/settings.h>
#include <zephyr/shell/shell.h>
#include <memfault/metrics/metrics.h>
#include <memfault/ports/zephyr/http.h>
#include <memfault/ports/zephyr/fota.h>
#include <memfault/core/reboot_tracking.h>
#include <memfault/core/build_info.h>
#include <memfault/core/platform/device_info.h>
#include <memfault/panics/coredump.h>
#include <memfault/core/platform/core.h>
#include <dfu/dfu_target.h>
#include <net/fota_download.h>
#include <zephyr/dfu/mcuboot.h>
#include <zephyr/mgmt/mcumgr/mgmt/callbacks.h>
#include <zephyr/mgmt/mcumgr/mgmt/mgmt_defines.h>
#include <zephyr/mgmt/mcumgr/grp/img_mgmt/img_mgmt.h>
#include <psa/crypto.h>
#include "services.h"
#ifdef CONFIG_S2I_TRANSPORT
#include "transport.h"
#endif
#ifdef CONFIG_S2I_BLE_RECEIVER
#include "ble_receiver.h"
#endif

LOG_MODULE_REGISTER(s2i_services, LOG_LEVEL_INF);

static struct net_mgmt_event_callback ip_cb;
static struct net_mgmt_event_callback wifi_cb;
static struct k_work adv_work;
static struct k_work_delayable wifi_work;
K_SEM_DEFINE(wifi_connect_requested, 0, 1);
K_THREAD_STACK_DEFINE(wifi_stack, 8192);
static struct k_thread wifi_thread;
static atomic_t peripheral_connected;
static atomic_t coex_requested;
static atomic_t wifi_paused;
/* One more each time the station's link is lost (wifi_lost), with rejoin_lock held, as network_ready is cleared; and,
 * as each IPv4 address comes (ip_event, rejoin_lock held, as network_ready is set), the link epoch it came in. The
 * router check's rejoin is back only on an address of a link lost after the rejoin began: an address of the old link,
 * told while the disconnect request ran, ended the wait in the IPv4-count form, and a supplicant hung after it was
 * never restarted (review of P3CK, A2). A flag set by the worker after the request returned and cleared by the IPv4
 * event could be set again after the address had come (review of P3CJ, A2). */
static atomic_t link_epoch;
static atomic_t addr_link_epoch;
/* The link epoch of the last association the station made (ip_event, CONNECT_RESULT, rejoin_lock held). An address
 * counts for the rejoin (addr_link_epoch) only when the station associated in its link epoch: between wifi_lost and
 * DHCP's removing the old address, an ADD of that old address was taken for the new link's (review of P3CL, A2). DHCP
 * starts only on an association (CONNECT_RESULT), and the events come in order, so a new link's address always comes
 * after its association. network_ready keeps its old meaning: only the rejoin's wait is stricter. */
static atomic_t assoc_link_epoch;
/* B-182, with rejoin_lock held: an address of an associated link has come since this boot (ip_event), and when the
 * last such link was lost (wifi_lost). The link is up again only when an address of a link associated after the loss
 * has come (addr_link_epoch == link_epoch), not on network_ready: an ADD of the old address can set that after the
 * loss (review of P3CM). */
static bool had_address;
static int64_t offline_since_ms;
static int64_t evidence_ms;      /* the latest sign that a stored network is in range, 0 for none (rejoin_lock) */
static atomic_t scan_failed;     /* the last scan ended with an error status (SCAN_DONE) */
static atomic_t worker_beat;     /* k_uptime_get_32() as the Wi-Fi worker last came round */
static atomic_t worker_started;
/* Orders an IPv4 address against the restart for a rejoin that never came back: the restart is decided, and done,
 * holding it, and ip_event takes it to count the new address, so the address comes either before the decision, which
 * then sees it, or not before the restart (review of P3CJ, A2). Never held across a driver call. */
static K_MUTEX_DEFINE(rejoin_lock);
/* The pause of the stored-network reconnect, said by the shell and taken by the worker, which then starts the router
 * check over: a pause and resume between two of its looks was not seen (review of P3CJ). */
static atomic_t wifi_pause_seen;
static atomic_t network_ready;
static atomic_t wifi_connected_once;
static atomic_t wifi_reconnects;
static atomic_t wifi_choice;
static atomic_t wifi_joined;
static atomic_t wifi_trying;
static atomic_t upload_busy;
K_SEM_DEFINE(upload_requested, 0, 1);
K_THREAD_STACK_DEFINE(upload_stack, 8192);
static struct k_thread upload_thread;
static const struct bt_data ad[] = {
	BT_DATA_BYTES(BT_DATA_FLAGS, BT_LE_AD_GENERAL | BT_LE_AD_NO_BREDR),
	BT_DATA_BYTES(BT_DATA_UUID128_ALL, SMP_BT_SVC_UUID_VAL),
};
static const struct bt_data sd[] = {
	BT_DATA(BT_DATA_NAME_COMPLETE, CONFIG_BT_DEVICE_NAME, sizeof(CONFIG_BT_DEVICE_NAME) - 1),
};

/* Zephyr peripherals request a 420 ms supervision timeout by default; with the
 * radar node a short fade then dropped the link (0x08). Never accept < 4 s.
 */
#define MIN_SUPERVISION_TIMEOUT 400 /* 10 ms units */

/* nRF7002 DK: the short-range radio shares the Wi-Fi antenna. The separate
 * antenna path measured 36 dB weaker and failed connections at 10 cm.
 */
#define SEPARATE_ANTENNAS false

#define WIFI_CHECK K_SECONDS(5)
#define WIFI_LOST_CHECKS 2   /* joined, yet not connected, this many checks running */
#define WIFI_IDLE_CHECKS 12  /* not joined and nothing under way: longer than one connect's 30 s timeout */
/* On 11/16 the gateway sat joined, with its address, for hours while nothing reached it or left it: the router never
 * answered, DNS failed with -101 and the Hub could not find it, until a restart. Nothing above notices that, since the
 * link itself looks fine. So the router is pinged: two minutes without an answer rejoin Wi-Fi, which fetches a new
 * lease, and five restart the gateway. A network with no router reachable at all is not this case and is left alone:
 * only rounds while joined with an address count, one whose router went or with no probe sent among them (P3EH).
 * On 11/27 (B-172) Gateway 1, its three nodes busy on the shared antenna, lost four pings in a row while the Hub's
 * session went on; it let go of Wi-Fi to rejoin, the supplicant hung there ("REMOVE_NETWORK all" timed out), and since
 * misses were counted only while joined, nothing restarted it: the room was gone until a restart by hand. So a round
 * in which the Hub's session was heard counts as answered (the network works, whatever the router's pings say), and a
 * rejoin this check began has PROBE_REJOIN_ROUNDS rounds to be back with an address before the gateway restarts. */
#define PROBE_EVERY_MS       30000
#define PROBE_MISSES_REJOIN  4
#define PROBE_MISSES_RESTART 10
#define PROBE_REJOIN_ROUNDS  3   /* 30 s each; a rejoin takes about 20 s (association 14 s, DHCP 4 s) */
/* On 11/29 (B-182) Gateway 1 lost Wi-Fi when its Wi-Fi chip was reset, then failed every join for hours ("Connection
 * timeout") until the supplicant had no memory left to try (-12): the room was gone until a restart by hand. The router
 * check restarts only for a rejoin it began itself, so nothing did. Now a gateway that had an address this boot and has
 * been without one for OFFLINE_RESTART_MS restarts while a stored network is in range by this outage's own evidence,
 * EVIDENCE_FRESH_MS old at most: a scan that ended well and heard one, or a connect request the gateway itself could not
 * make (-ENOMEM and the like); or while it is associated again, with no address after it. A failing join is scanned for
 * about once a minute (Gateway 1, 11/29), so its evidence stays fresh. Restarted, Gateway 1 was on Wi-Fi in 14 s. Out of
 * range of every stored network it is left alone, and after a restart it needs an address before it can restart so
 * again, so a network it cannot join does not restart it for ever. Gateway 2 took 52 s to join after a reset. */
#define OFFLINE_RESTART_MS     (2 * 60 * 1000)
#define OFFLINE_CHECK_EVERY_MS 15000
#define EVIDENCE_FRESH_MS      90000
/* The Wi-Fi worker comes round every WIFI_CHECK, or after one scan and connect request; one that has not for this long
 * is stuck in a driver call, and the checks above are stuck with it. main.c then stops feeding the hardware watchdog,
 * which restarts the gateway (review of P3EH). */
#define WORKER_STALL_MS        (2 * 60 * 1000)
#define HEARD_MAX 24         /* networks remembered from one scan, strongest kept */
#define SCAN_WAIT K_SECONDS(12)
#define BLIND_EVERY 3        /* with no stored network heard, every this many tries one is tried anyway: a hidden one */
#define UPLOAD_FIRST K_SECONDS(60)    /* after joining: reboot reasons and any coredump go up soon */
#define UPLOAD_EVERY K_MINUTES(60)

/* Memfault takes 100 heartbeats and 100 release checks a day from each device, so an alert's upload sends only what is
 * queued. A few seconds' wait lets alerts that come together go in one upload, and one a minute is the most. */
#define QUICK_WAIT K_SECONDS(3)
#define QUICK_GAP_MS 60000
#define QUICK_BUSY_RETRY K_SECONDS(30)

static struct k_work_delayable upload_work;
static struct k_work_delayable quick_work;
static atomic_t upload_quick;     /* the upload asked for is an alert's: no heartbeat, no release check */
static bool quick_sent;
static int64_t quick_sent_ms;
static bool first_check = true;   /* the first Memfault release check since this boot */
static atomic_t cloud_allowed;                 /* the Hub's switch: 0, off, until flash or a Hub says otherwise */
static atomic_t cloud_kept = ATOMIC_INIT(-1);  /* as last written to flash; -1 not known */
/* One switch, one save and one answer at a time: the upload thread's retry of an earlier "on" could land after a Hub's
 * "off" had been answered, and come back on at the next restart (review of P3AS) */
static K_MUTEX_DEFINE(cloud_lock);

/* The second slot has two writers: a Memfault release the gateway downloads itself, and an image a Hub sends over
 * Bluetooth (MCUmgr). One holds the slot at a time, from before its first write until it is done with it, and the
 * other is refused meanwhile, so neither writes over, or marks to start, what the other wrote. The switch alone did not
 * do it: a download under way when cloud updates were turned off went on writing the slot a Hub could upload to at once
 * (review of P3AU). */
BUILD_ASSERT(IS_ENABLED(CONFIG_MCUMGR_SMP_COMMAND_STATUS_HOOKS) && IS_ENABLED(CONFIG_MCUMGR_GRP_IMG_MUTEX),
	     "cloud releases and a Hub's uploads share the second slot: MCUmgr's command hook and img_mgmt_reset_upload() "
	     "keep them apart");
enum slot_holder { SLOT_FREE, SLOT_CLOUD, SLOT_HUB };
#define HUB_SLOT_HOLD_MS (5 * 60 * 1000)   /* a Hub holds it this long after its last image command */
static K_MUTEX_DEFINE(slot_lock);
static enum slot_holder slot_holder;
static bool restart_decided;        /* the router check is restarting the gateway: no image command is taken now */
static int64_t hub_slot_ms;          /* the Hub's last image command, k_uptime_get() */

#ifdef CONFIG_MEMFAULT_ZEPHYR_FOTA_BACKEND_NCS
/* Before any release check (__wrap_memfault_zephyr_fota_start): true, the slot is the cloud's until its download ends. */
static bool cloud_take_slot(void)
{
	bool took = false;

	k_mutex_lock(&slot_lock, K_FOREVER);
	if (slot_holder == SLOT_CLOUD) {
		LOG_INF("Memfault release check skipped: a release is still downloading");
	} else if (slot_holder == SLOT_HUB && k_uptime_get() - hub_slot_ms < HUB_SLOT_HOLD_MS) {
		LOG_INF("Memfault release check skipped: a Hub is updating this gateway");
	} else if (!boot_is_img_confirmed() || mcuboot_swap_type() != BOOT_SWAP_TYPE_NONE) {
		/* a trial not yet kept has the software to go back to in the second slot; a marked image waits to start */
		LOG_INF("Memfault release check skipped: the second slot holds a way back or an image waiting to start");
	} else {
		slot_holder = SLOT_CLOUD;
		took = true;
	}
	k_mutex_unlock(&slot_lock);
	if (took) {
		/* what MCUmgr remembers of an upload begun earlier no longer matches the slot: forgotten, so a Hub sending
		 * the same image again starts it over from 0, not told the old offset first and then refused (review of
		 * P3AV). Outside slot_lock: img_mgmt's own lock is taken here, and MCUmgr's commands take slot_lock without
		 * it. No Hub upload is under way: none has come for HUB_SLOT_HOLD_MS, and any now is refused. */
		img_mgmt_reset_upload();
	}
	return took;
}
#endif

/* The cloud's download has ended, or never began: a Hub may write the slot again. */
static void cloud_give_slot(void)
{
	k_mutex_lock(&slot_lock, K_FOREVER);
	if (slot_holder == SLOT_CLOUD) { slot_holder = SLOT_FREE; }
	k_mutex_unlock(&slot_lock);
}

/* Every MCUmgr command, before it runs: an image upload, erase or mark is refused while the cloud holds the slot, and
 * otherwise holds it for the Hub. Reading the images, and restarting, are never refused. */
static enum mgmt_cb_return hub_image_command(uint32_t event, enum mgmt_cb_return prev_status, int32_t *rc,
					     uint16_t *group, bool *abort_more, void *data, size_t data_size)
{
	ARG_UNUSED(prev_status); ARG_UNUSED(group); ARG_UNUSED(abort_more);
	if (event != MGMT_EVT_OP_CMD_RECV || data_size != sizeof(struct mgmt_evt_op_cmd_arg)) { return MGMT_CB_OK; }
	const struct mgmt_evt_op_cmd_arg *cmd = data;

	if (cmd->group != MGMT_GROUP_ID_IMAGE || cmd->op != MGMT_OP_WRITE ||
	    (cmd->id != IMG_MGMT_ID_UPLOAD && cmd->id != IMG_MGMT_ID_ERASE && cmd->id != IMG_MGMT_ID_STATE)) {
		return MGMT_CB_OK;
	}
	bool refused = false;

	bool restarting = false;

	k_mutex_lock(&slot_lock, K_FOREVER);
	if (slot_holder == SLOT_CLOUD) {
		refused = true;
	} else if (restart_decided) {
		refused = restarting = true;   /* the router check is restarting the gateway (router_restart) */
	} else {
		slot_holder = SLOT_HUB;
		hub_slot_ms = k_uptime_get();
	}
	k_mutex_unlock(&slot_lock);
	if (refused) {
		LOG_WRN("Hub image command %u refused: %s", cmd->id,
			restarting ? "the gateway is restarting" : "a Memfault release is downloading into the second slot");
		*rc = MGMT_ERR_EBUSY;
		return MGMT_CB_ERROR_RC;
	}
	return MGMT_CB_OK;
}

static struct mgmt_callback hub_command_hook = { .callback = hub_image_command, .event_id = MGMT_EVT_OP_CMD_RECV };

#ifdef CONFIG_SETTINGS
static int cloud_setting(const char *name, size_t len, settings_read_cb read, void *arg)
{
	uint8_t allow;

	if (strcmp(name, "allow") != 0) { return -ENOENT; }
	if (len != 1 || read(arg, &allow, 1) != 1) { return -EINVAL; }
	atomic_set(&cloud_allowed, allow ? 1 : 0);
	atomic_set(&cloud_kept, allow ? 1 : 0);
	LOG_INF("cloud updates from flash: %s", allow ? "allowed" : "off");
	return 0;
}
SETTINGS_STATIC_HANDLER_DEFINE(s2i_cloud, "s2i_cloud", NULL, cloud_setting, NULL, NULL);
#endif

/* Tried again at each upload round until it is in flash, like the radar switch. Called with cloud_lock held. */
static int save_cloud_switch_locked(void)
{
#ifdef CONFIG_SETTINGS
	atomic_val_t allow = atomic_get(&cloud_allowed);
	if (atomic_get(&cloud_kept) == allow) { return 0; }
	uint8_t value = allow;
	int err = settings_save_one("s2i_cloud/allow", &value, sizeof(value));
	if (err) {
		LOG_WRN("cloud update switch not kept in flash: %d; trying again", err);
		return err;
	}
	atomic_set(&cloud_kept, allow);
#endif
	return 0;
}

static void save_cloud_switch(void)
{
	k_mutex_lock(&cloud_lock, K_FOREVER);
	(void)save_cloud_switch_locked();
	k_mutex_unlock(&cloud_lock);
}

bool s2i_cloud_updates_allowed(void)
{
	return atomic_get(&cloud_allowed) == 1;
}

bool s2i_cloud_updates_kept(void)
{
	return atomic_get(&cloud_kept) == atomic_get(&cloud_allowed);
}

int s2i_cloud_updates_set(bool allow)
{
	k_mutex_lock(&cloud_lock, K_FOREVER);
	atomic_set(&cloud_allowed, allow ? 1 : 0);
	int err = save_cloud_switch_locked();
	k_mutex_unlock(&cloud_lock);
	return err;
}

#ifdef CONFIG_MEMFAULT_ZEPHYR_FOTA_BACKEND_NCS
int __real_memfault_zephyr_fota_start(void);

/* Every way into a Memfault release download comes here, linked with --wrap (CMakeLists.txt): the upload thread's
 * check and the Memfault shell's "mflt get_latest_release" alike. Only with cloud updates allowed, and only once the
 * second slot is the cloud's; given back at once when no download starts. The shell's went straight to the SDK, past
 * the switch and the slot (review of P3AV). A build where nothing calls it this way fails to link (__real_). */
int __wrap_memfault_zephyr_fota_start(void)
{
	k_mutex_lock(&cloud_lock, K_FOREVER);
	bool allowed = s2i_cloud_updates_allowed();
	k_mutex_unlock(&cloud_lock);
	if (!allowed) {
		LOG_INF("Memfault release check refused: cloud updates are off in the Hub");
		return -EPERM;
	}
	if (!cloud_take_slot()) { return -EBUSY; }
	int release = __real_memfault_zephyr_fota_start();
	/* 1: downloading, and its end gives the slot back; anything else started nothing */
	if (release != 1) { cloud_give_slot(); }
	return release;
}

int __real_fota_download_any(const char *host, const char *file, const int *sec_tag_list, uint8_t sec_tag_count,
			      uint8_t pdn_id, size_t fragment_size);

/* Memfault's only way into the download itself, once its check has found a release (linked with --wrap): what the SDK
 * keeps of a cloud download that did not finish (its DFU target and offset) no longer matches the slot once a Hub has
 * written it, and a release at the same address went on from that offset over the Hub's bytes (review of P3AW). So
 * every download starts from 0: dfu_target_reset() forgets it and erases the slot's first page. Only here, with a
 * release to write: done before the check, it erased a Hub's image not yet marked when there was no release, or the
 * check failed (review of P3AX). The slot is the cloud's (checked again), and holds neither a trial's way back nor an
 * image waiting to start (cloud_take_slot); -EACCES: nothing kept. Only a download cut off within this boot is lost;
 * none is kept across a restart (no DFU_TARGET_STREAM_SAVE_PROGRESS). */
int __wrap_fota_download_any(const char *host, const char *file, const int *sec_tag_list, uint8_t sec_tag_count,
			     uint8_t pdn_id, size_t fragment_size)
{
	k_mutex_lock(&slot_lock, K_FOREVER);
	bool ours = slot_holder == SLOT_CLOUD;
	k_mutex_unlock(&slot_lock);
	if (!ours) {
		LOG_ERR("Memfault download refused: the second slot is not the cloud's");
		return -EBUSY;
	}
	int forgot = dfu_target_reset();
	if (forgot != 0 && forgot != -EACCES) {
		LOG_ERR("Memfault download stopped: an earlier download could not be forgotten: %d", forgot);
		return forgot;
	}
	return __real_fota_download_any(host, file, sec_tag_list, sec_tag_count, pdn_id, fragment_size);
}
#endif

/* A downloaded release is marked to start only here, and only while cloud updates are allowed: the SDK's own marking
 * (FOTA_CLIENT_AUTOSCHEDULE_UPDATE) is off, so one switched off while it downloaded, or before its download began,
 * stays unmarked in the second slot and no restart starts it. Erasing after the SDK had marked it left a window where
 * it could still start, and a cancel could not reach a download not yet begun (reviews of P3AS and P3AT). */
void memfault_fota_download_callback(const struct fota_download_evt *evt)
{
	switch (evt->id) {
	case FOTA_DOWNLOAD_EVT_FINISHED: {
		k_mutex_lock(&cloud_lock, K_FOREVER);
		bool allowed = s2i_cloud_updates_allowed();
		int err = allowed ? dfu_target_schedule_update(0) : 0;
		k_mutex_unlock(&cloud_lock);
		if (!allowed) {
			LOG_WRN("Memfault release downloaded while cloud updates are off: not marked, not installed");
		} else if (err) {
			LOG_ERR("Memfault release downloaded but could not be marked to start: %d", err);
		} else {
			LOG_INF("Memfault release downloaded: restarting to install it");
			memfault_platform_reboot();
		}
		cloud_give_slot();   /* not marked: a Hub may write over what is in the slot */
		break;
	}
	case FOTA_DOWNLOAD_EVT_ERROR:
	case FOTA_DOWNLOAD_EVT_CANCELLED:
		LOG_WRN("Memfault release download ended without installing: event %d", evt->id);
		cloud_give_slot();
		break;
	default:
		break;
	}
}
static struct net_mgmt_event_callback scan_cb;
K_SEM_DEFINE(scan_done, 0, 1);
static struct {
	char ssid[WIFI_SSID_MAX_LEN];
	uint8_t len;
	int8_t rssi;
} heard[HEARD_MAX];
static size_t heard_count;
static unsigned int unheard_tries;
/* The network last tried that would not let the gateway in: wrong password, or turned away. */
static char failed_ssid[WIFI_SSID_MAX_LEN];
static size_t failed_len;
static char trying_ssid[WIFI_SSID_MAX_LEN];
static size_t trying_len;

static void advertise(struct k_work *work)
{
	ARG_UNUSED(work);
	if (atomic_get(&peripheral_connected)) { return; }
	/* 100-150 ms: SMP stays quick to find while leaving radio time for the
	 * central links; 30-60 ms advertising coincided with 0x3e setup failures.
	 */
	int err = bt_le_adv_start(BT_LE_ADV_CONN_FAST_2, ad, ARRAY_SIZE(ad), sd, ARRAY_SIZE(sd));
	if (err != 0 && err != -EALREADY) {
		LOG_ERR("SMP advertising: %d", err);
	} else {
		LOG_INF("SMP peripheral ready; central capacity=2");
	}
}

static void connected(struct bt_conn *conn, uint8_t err)
{
	struct bt_conn_info info;
	if (err == 0 && bt_conn_get_info(conn, &info) == 0) {
		if (info.role == BT_CONN_ROLE_PERIPHERAL) { atomic_set(&peripheral_connected, 1); }
		LOG_INF("BLE connected role=%s", info.role == BT_CONN_ROLE_CENTRAL ? "central" : "peripheral");
	}
}

static void disconnected(struct bt_conn *conn, uint8_t reason)
{
	struct bt_conn_info info;
	if (bt_conn_get_info(conn, &info) == 0 && info.role == BT_CONN_ROLE_PERIPHERAL) {
		atomic_clear(&peripheral_connected);
	}
	LOG_INF("BLE disconnected reason=0x%02x", reason);
}

static void recycled(void)
{
	k_work_submit(&adv_work);
}

static bool le_param_req(struct bt_conn *conn, struct bt_le_conn_param *param)
{
	ARG_UNUSED(conn);
	if (param->timeout < MIN_SUPERVISION_TIMEOUT) { param->timeout = MIN_SUPERVISION_TIMEOUT; }
	return true;
}

static void le_param_updated(struct bt_conn *conn, uint16_t interval, uint16_t latency,
			     uint16_t timeout)
{
	ARG_UNUSED(conn);
	LOG_INF("BLE params interval=%u latency=%u timeout=%u", interval, latency, timeout);
}

BT_CONN_CB_DEFINE(gateway_connections) = {
	.connected = connected,
	.disconnected = disconnected,
	.recycled = recycled,
	.le_param_req = le_param_req,
	.le_param_updated = le_param_updated,
};

/* Called with rejoin_lock held: an address has come this boot and the link it came on is gone, and no address of a
 * link associated since (B-182). */
static bool offline_locked(void)
{
	return had_address && atomic_get(&addr_link_epoch) != atomic_get(&link_epoch);
}

/* Called with rejoin_lock held: the link lost OFFLINE_RESTART_MS ago, not back, and a stored network in range by
 * evidence from this outage, fresh, or associated since the loss and still with no address (DHCP never answered: review
 * of P3EI). Asked again where the restart is decided (router_restart), so a link that came back and was lost again
 * between the two looks is not restarted on the old one's time (review of P3EH, 1). */
static bool offline_due_locked(int64_t now)
{
	bool associated = atomic_get(&assoc_link_epoch) == atomic_get(&link_epoch);
	bool heard = evidence_ms >= offline_since_ms && now - evidence_ms <= EVIDENCE_FRESH_MS;

	return offline_locked() && now - offline_since_ms >= OFFLINE_RESTART_MS && (associated || heard);
}

/* A sign, now, that a stored network is in range (B-182). */
static void evidence_now(void)
{
	k_mutex_lock(&rejoin_lock, K_FOREVER);
	evidence_ms = k_uptime_get();
	k_mutex_unlock(&rejoin_lock);
}

static void wifi_lost(struct net_if *iface)
{
	k_mutex_lock(&rejoin_lock, K_FOREVER);
	if (had_address && !offline_locked()) {
		offline_since_ms = k_uptime_get();   /* the first loss of the link that had an address: told twice, once */
	}
	atomic_inc(&link_epoch);   /* an address from now on is a new link's (rejoin_waiting) */
	atomic_clear(&network_ready);
	k_mutex_unlock(&rejoin_lock);
	if (atomic_cas(&wifi_joined, 1, 0)) {
		atomic_clear(&wifi_choice);  /* the list may have changed; its first network is preferred */
	}
#ifdef CONFIG_S2I_TRANSPORT
	s2i_transport_network_state(0);
#endif
	net_dhcpv4_stop(iface);
	k_work_reschedule(&wifi_work, K_SECONDS(5));
}

static void ip_event(struct net_mgmt_event_callback *cb, uint64_t event, struct net_if *iface)
{
	if (event == NET_EVENT_WIFI_CONNECT_RESULT) {
		const struct wifi_status *status = cb->info;
		if (status != NULL && status->status == 0) {
			if (!atomic_cas(&wifi_connected_once, 0, 1)) {
				atomic_inc(&wifi_reconnects);
			}
			k_mutex_lock(&rejoin_lock, K_FOREVER);
			atomic_set(&assoc_link_epoch, atomic_get(&link_epoch));   /* this link has associated */
			k_mutex_unlock(&rejoin_lock);
			atomic_set(&wifi_joined, 1);
			failed_len = 0;
			/* The supplicant rejoins by itself in about 4 s. A connect from the timer set on the
			 * drop would end that link and set the timer again, every 5 s for ever. */
			k_work_cancel_delayable(&wifi_work);
			LOG_INF("Wi-Fi associated; starting DHCP");
			net_dhcpv4_start(iface);
			atomic_set(&coex_requested, 1);
			k_sem_give(&wifi_connect_requested);
		} else {
			LOG_WRN("Wi-Fi association failed; next stored network in 20 seconds");
			/* The supplicant retries by itself and reports each failure: seen four
			 * times for one request, which would land back on the same network. */
			if (atomic_cas(&wifi_trying, 1, 0)) {
				atomic_inc(&wifi_choice);
				memcpy(failed_ssid, trying_ssid, trying_len);
				failed_len = trying_len;
			}
			k_work_reschedule(&wifi_work, K_SECONDS(20));
		}
	} else if (event == NET_EVENT_WIFI_DISCONNECT_RESULT) {
		wifi_lost(iface);
	} else if (event == NET_EVENT_IPV4_ADDR_ADD) {
		const struct in_addr *addr = net_if_ipv4_get_global_addr(iface, NET_ADDR_PREFERRED);
		char text[NET_IPV4_ADDR_LEN];
		if (addr != NULL) {
			k_mutex_lock(&rejoin_lock, K_FOREVER);
			atomic_val_t link = atomic_get(&link_epoch);
			if (atomic_get(&assoc_link_epoch) == link) {
				atomic_set(&addr_link_epoch, link);   /* an address of this link, which associated */
				had_address = true;
			}
			atomic_set(&network_ready, 1);
			k_mutex_unlock(&rejoin_lock);
#ifdef CONFIG_S2I_TRANSPORT
			s2i_transport_network_state(1);
#endif
#ifdef CONFIG_S2I_BLE_RECEIVER
			s2i_ble_receiver_follow_radar();
#endif
			LOG_INF("Wi-Fi IPv4 ready: %s", net_addr_ntop(AF_INET, addr, text, sizeof(text)));
			k_work_reschedule(&upload_work, UPLOAD_FIRST);
		}
	}
}

/* Scans started from the shell land here too, which only refreshes what is known to be in range. */
static void scan_event(struct net_mgmt_event_callback *cb, uint64_t event, struct net_if *iface)
{
	ARG_UNUSED(iface);
	if (event == NET_EVENT_WIFI_SCAN_DONE) {
		const struct wifi_status *status = cb->info;
		/* a scan that ended in an error proves nothing heard, nor anything missing (review of P3EH, 2) */
		atomic_set(&scan_failed, status != NULL && status->status != 0);
		k_sem_give(&scan_done);
		return;
	}
	const struct wifi_scan_result *result = cb->info;
	if (result == NULL || result->ssid_length == 0 || result->ssid_length > WIFI_SSID_MAX_LEN) {
		return;
	}
	size_t at = 0;
	while (at < heard_count && (heard[at].len != result->ssid_length ||
				    memcmp(heard[at].ssid, result->ssid, result->ssid_length))) {
		at++;
	}
	if (at == heard_count) {
		if (heard_count == HEARD_MAX) {
			return;
		}
		heard_count++;
		memcpy(heard[at].ssid, result->ssid, result->ssid_length);
		heard[at].len = result->ssid_length;
		heard[at].rssi = result->rssi;
	} else if (result->rssi > heard[at].rssi) {
		heard[at].rssi = result->rssi;
	}
}

static bool can_upload(void)
{
	return atomic_get(&network_ready) && CONFIG_MEMFAULT_NCS_PROJECT_KEY[0] != '\0' &&
	       strcmp(CONFIG_MEMFAULT_NCS_PROJECT_KEY, "UNCONFIGURED");
}

static void upload_tick(struct k_work *work)
{
	ARG_UNUSED(work);
	if (can_upload() && atomic_cas(&upload_busy, 0, 1)) {
		k_sem_give(&upload_requested);
	}
	k_work_reschedule(&upload_work, UPLOAD_EVERY);
}

/* Without Wi-Fi the alert waits for the report after joining, which sends everything queued. */
static void quick_tick(struct k_work *work)
{
	ARG_UNUSED(work);
	int64_t wait_ms = quick_sent_ms + QUICK_GAP_MS - k_uptime_get();

	if (quick_sent && wait_ms > 0) {
		k_work_schedule(&quick_work, K_MSEC(wait_ms));
		return;
	}
	if (!can_upload()) { return; }
	if (!atomic_cas(&upload_busy, 0, 1)) {
		k_work_schedule(&quick_work, QUICK_BUSY_RETRY);   /* the running upload may have missed it */
		return;
	}
	quick_sent = true;
	quick_sent_ms = k_uptime_get();
	atomic_set(&upload_quick, 1);
	k_sem_give(&upload_requested);
}

void s2i_services_upload_soon(void)
{
	k_work_schedule(&quick_work, QUICK_WAIT);   /* already waiting: that upload takes this one too */
}

static void wifi_connect(struct k_work *work)
{
	ARG_UNUSED(work);
	k_sem_give(&wifi_connect_requested);
}

static void coex_apply(struct net_if *iface)
{
	struct wifi_iface_status status = {0};
	int err = net_mgmt(NET_REQUEST_WIFI_IFACE_STATUS, iface, &status, sizeof(status));
	enum nrf_wifi_pta_wlan_op_band band = status.band == WIFI_FREQ_BAND_5_GHZ ?
		NRF_WIFI_PTA_WLAN_OP_BAND_5_GHZ : NRF_WIFI_PTA_WLAN_OP_BAND_2_4_GHZ;
	if (!err) { err = nrf_wifi_coex_config_non_pta(SEPARATE_ANTENNAS, true); }
	if (!err) { err = nrf_wifi_coex_config_pta(band, SEPARATE_ANTENNAS, true); }
	LOG_INF("Wi-Fi/BLE coexistence shared antenna band=%u result=%d", status.band, err);
}

/* Wi-Fi power save off, on every association (B-177). In it (legacy, woken at each DTIM, 200 ms at home) the access
 * point held what the Hub sent until the gateway woke, then gave it all at once: the speaker node's speech came late
 * and in bursts that filled the audio queue. Ten sentences 11/28: 515 underruns with it, 113 with "wifi ps off" on the
 * same firmware, and 84 frames dropped against 23. */
static void power_save_off(struct net_if *iface)
{
	struct wifi_ps_params ps = {.enabled = WIFI_PS_DISABLED, .type = WIFI_PS_PARAM_STATE};
	int err = net_mgmt(NET_REQUEST_WIFI_PS, iface, &ps, sizeof(ps));

	LOG_INF("Wi-Fi power save off result=%d", err);
}

struct stored_pick {
	size_t wanted;
	size_t seen;
	char ssid[WIFI_SSID_MAX_LEN];
	size_t ssid_len;
	int score;   /* of the strongest stored network heard so far, INT_MIN for none */
};

static void stored_pick_visit(void *arg, const char *ssid, size_t ssid_len)
{
	struct stored_pick *pick = arg;

	if (pick->seen++ == pick->wanted) {
		memcpy(pick->ssid, ssid, ssid_len);
		pick->ssid_len = ssid_len;
	}
}

static int heard_rssi(const char *ssid, size_t len)
{
	for (size_t at = 0; at < heard_count; at++) {
		if (heard[at].len == len && !memcmp(heard[at].ssid, ssid, len)) {
			return heard[at].rssi;
		}
	}
	return INT_MIN;
}

/* The strongest stored network in range, with the one that just turned the gateway away put last. */
static void strongest_heard_visit(void *arg, const char *ssid, size_t ssid_len)
{
	struct stored_pick *pick = arg;
	int rssi = heard_rssi(ssid, ssid_len);

	pick->seen++;
	if (rssi == INT_MIN) {
		return;
	}
	int score = rssi - (failed_len == ssid_len && !memcmp(failed_ssid, ssid, ssid_len) ? 100 : 0);
	if (score > pick->score) {
		pick->score = score;
		memcpy(pick->ssid, ssid, ssid_len);
		pick->ssid_len = ssid_len;
	}
}

static int scan_nearby(struct net_if *iface)
{
	heard_count = 0;
	k_sem_reset(&scan_done);
	atomic_clear(&scan_failed);
	int err = net_mgmt(NET_REQUEST_WIFI_SCAN, iface, NULL, 0);
	if (err == 0 && k_sem_take(&scan_done, SCAN_WAIT) != 0) {
		err = -ETIMEDOUT;
	}
	if (err == 0 && atomic_get(&scan_failed)) {
		err = -EIO;
	}
	return err;
}

/* Zephyr's stored connect stops at the first network that accepts the request, so a gateway carried
 * to another room would try its old network for ever. Trying each in turn instead cost about 50 s for
 * every stored network not in range. So a scan comes first, and the strongest stored network heard is
 * joined. A hidden network never shows in a scan, so with none heard one is still tried now and then. */
static int connect_stored(struct net_if *iface)
{
	static struct wifi_credentials_personal creds;
	struct stored_pick pick = {.wanted = SIZE_MAX};

	wifi_credentials_for_each_ssid(stored_pick_visit, &pick);
	if (pick.seen == 0) {
		return -ENOENT;
	}
	size_t stored = pick.seen;
	int scan_err = scan_nearby(iface);
	bool scanned = scan_err == 0;

	if (scan_err == -ENOMEM) {
		evidence_now();   /* the gateway itself is out of memory: nothing will join until it restarts */
	}
	pick = (struct stored_pick){.score = INT_MIN};
	if (scanned) {
		wifi_credentials_for_each_ssid(strongest_heard_visit, &pick);
		if (pick.score != INT_MIN) {
			evidence_now();
		}
	}
	if (pick.score == INT_MIN) {
		if (scanned && ++unheard_tries % BLIND_EVERY != 0) {
			LOG_INF("None of the %zu stored networks is in range", stored);
			return -EAGAIN;
		}
		pick = (struct stored_pick){.wanted = (size_t)atomic_get(&wifi_choice) % stored};
		wifi_credentials_for_each_ssid(stored_pick_visit, &pick);
	} else {
		unheard_tries = 0;
	}
	memcpy(trying_ssid, pick.ssid, pick.ssid_len);
	trying_len = pick.ssid_len;
	int err = wifi_credentials_get_by_ssid_personal_struct(pick.ssid, pick.ssid_len, &creds);

	if (err != 0) {
		return err;
	}
	uint32_t flags = creds.header.flags;
	enum wifi_security_type security = creds.header.type;

	/* A scan calls a WPA3 network HNP unless it hears H2E, and on 11/2 a router with a 6 GHz band, where
	 * only H2E is allowed, timed out every HNP join on 2.4 and 5 GHz. AUTO uses H2E when the access point
	 * offers it and HNP otherwise. */
	if (security == WIFI_SECURITY_TYPE_SAE_HNP || security == WIFI_SECURITY_TYPE_SAE_H2E) {
		security = WIFI_SECURITY_TYPE_SAE_AUTO;
	}
	struct wifi_connect_req_params params = {
		.ssid = (const uint8_t *)creds.header.ssid,
		.ssid_length = creds.header.ssid_len,
		.psk = (const uint8_t *)creds.password,
		.psk_length = creds.password_len,
		.security = security,
		.channel = creds.header.channel ? creds.header.channel : WIFI_CHANNEL_ANY,
		.timeout = creds.header.timeout ? creds.header.timeout :
			   CONFIG_WIFI_CREDENTIALS_CONNECT_STORED_CONNECTION_TIMEOUT,
		.band = (flags & WIFI_CREDENTIALS_FLAG_2_4GHz) ? WIFI_FREQ_BAND_2_4_GHZ :
			(flags & WIFI_CREDENTIALS_FLAG_5GHz) ? WIFI_FREQ_BAND_5_GHZ : WIFI_FREQ_BAND_UNKNOWN,
		.mfp = (flags & WIFI_CREDENTIALS_FLAG_MFP_DISABLED) ? WIFI_MFP_DISABLE :
		       (flags & WIFI_CREDENTIALS_FLAG_MFP_REQUIRED) ? WIFI_MFP_REQUIRED : WIFI_MFP_OPTIONAL,
	};

	LOG_INF("Joining one of %zu stored networks, %s", stored,
		pick.score == INT_MIN ? "none heard: trying one in turn" : "the strongest heard");
	atomic_set(&wifi_trying, 1);
	return net_mgmt(NET_REQUEST_WIFI_CONNECT, iface, &params, sizeof(params));
}

/* The flags here follow events, and not every drop raises one. The supplicant reports a drop during a rekey or a rejoin
 * as a failed connect, and one with no current network as nothing, which on 10/31 left the gateway joined on paper and
 * off the network until someone stepped in. So the link itself is looked at as well. A dormant interface is the driver's
 * own word that the link is down, and reading it costs nothing; a status request would send the Wi-Fi chip two commands
 * on a healthy link, so it waits until the link is down, when it sends none. */
static bool wifi_stranded(struct net_if *iface)
{
	static int checks;
	struct wifi_iface_status status = {0};

	if (!net_if_is_dormant(iface)) {
		checks = 0;
		return false;
	}
	/* a status that cannot be read says nothing against the driver's word that the link is down: the interface is
	 * taken as idle, and counted as when the chip says so (review of P3EH, 3) */
	bool known = net_mgmt(NET_REQUEST_WIFI_IFACE_STATUS, iface, &status, sizeof(status)) == 0;
	bool joined = atomic_get(&wifi_joined);
	bool idle = (!known || status.state <= WIFI_STATE_INACTIVE) && !k_work_delayable_is_pending(&wifi_work);

	if (!joined && !idle) {
		checks = 0;
		return false;
	}
	if (++checks < (joined ? WIFI_LOST_CHECKS : WIFI_IDLE_CHECKS)) {
		return false;
	}
	checks = 0;
	return true;
}

static struct net_icmp_ctx probe_ctx;
static bool probe_ready, probe_pending;
static atomic_t probe_answered;
static int probe_misses;
static uint16_t probe_seq;
static int64_t next_probe;
static atomic_t router_rejoins;
static int rejoin_rounds;   /* rounds the rejoin this check began has waited without an address (B-172) */
static bool rejoin_started;        /* worker only: this check let go of Wi-Fi to rejoin it, and the request was taken */
static atomic_val_t rejoin_epoch;  /* worker only: link_epoch when it began, read before the disconnect request */

/* Whether the rejoin this check began is still waited for: no address of a link lost since it began. */
static bool rejoin_waiting(void)
{
	return rejoin_started && atomic_get(&addr_link_epoch) <= rejoin_epoch;
}
/* A Hub's image upload over Bluetooth counts as under way while its last image command is this recent: longer than the
 * Hub's 90 s wait for the first answer (ota.py, first_timeout_s=90; review of P3CI, A1). */
#define HUB_UPLOAD_QUIET_MS 120000

/* Whether the Hub's session was heard within the last round: the network works (B-172). */
static bool router_hub_heard(void)
{
#ifdef CONFIG_S2I_TRANSPORT
	return s2i_transport_hub_heard(PROBE_EVERY_MS);
#else
	return false;
#endif
}

/* Called with slot_lock held. */
static bool hub_uploading_locked(void)
{
	return slot_holder == SLOT_HUB && k_uptime_get() - hub_slot_ms < HUB_UPLOAD_QUIET_MS;
}

/* Whether a Hub is writing the second slot over Bluetooth just now: that needs no Wi-Fi, a rejoin takes away the
 * Wi-Fi the update's check comes back on, and a restart would cut it. */
static bool hub_uploading(void)
{
	k_mutex_lock(&slot_lock, K_FOREVER);
	bool busy = hub_uploading_locked();
	k_mutex_unlock(&slot_lock);
	return busy;
}

/* Restarts the gateway for the router check, unless a Hub is writing the second slot over Bluetooth: then false, and
 * it is tried again at a later round. Decided under slot_lock, which every image command takes too: once decided, no
 * new image command is taken (hub_image_command), so none starts between the decision and the restart (review of
 * P3CI, A1). For a rejoin (FOR_REJOIN), decided holding rejoin_lock as well, and only if the rejoin is still waited for
 * and no address has come: an address that came after the round looked is not restarted over (review of P3CJ, A2).
 * Lock order: rejoin_lock, then slot_lock; image commands take slot_lock alone, ip_event rejoin_lock alone. */
enum restart_for { FOR_PROBES, FOR_REJOIN, FOR_OFFLINE };

static bool router_restart(const char *why, int count, enum restart_for reason)
{
	k_mutex_lock(&rejoin_lock, K_FOREVER);
	/* for a link lost, decided holding rejoin_lock, as for a rejoin: an address come since is not restarted over */
	if (atomic_get(&wifi_paused) || atomic_get(&wifi_pause_seen) || (reason == FOR_REJOIN && !rejoin_waiting()) ||
	    (reason == FOR_OFFLINE && !offline_due_locked(k_uptime_get()))) {
		/* Wi-Fi paused by hand meanwhile, even paused and resumed already (reviews of P3CK, P3CL), which takes
		 * rejoin_lock to say so; or an address of a link that associated after the rejoin come. Not network_ready:
		 * an ADD of the old address, told between wifi_lost and DHCP's removing it, set it and kept it set, and the
		 * hung gateway was never restarted (review of P3CM) */
		k_mutex_unlock(&rejoin_lock);
		LOG_INF("%s (%d), but Wi-Fi was paused or an address has come: not restarting", why, count);
		return false;
	}
	k_mutex_lock(&slot_lock, K_FOREVER);
	bool busy = hub_uploading_locked();
	if (!busy) { restart_decided = true; }
	k_mutex_unlock(&slot_lock);
	if (busy) {
		k_mutex_unlock(&rejoin_lock);
		LOG_WRN("%s (%d), but a Hub is writing the second slot over Bluetooth: not restarting yet", why, count);
		return false;
	}
	/* rejoin_lock stays held: an address now waits for the restart */
	LOG_ERR("%s (%d); restarting", why, count);
	LOG_PANIC();   /* the line is out before the restart (review of P3CI) */
	MEMFAULT_REBOOT_MARK_RESET_IMMINENT(kMfltRebootReason_SoftwareReset);
	sys_reboot(SYS_REBOOT_COLD);
	return true;
}

/* The check starts over: Wi-Fi was paused by hand, to change networks or the like (review of P3CI, A2). Worker only. */
static void router_forget(void)
{
	probe_misses = 0;
	probe_pending = false;
	rejoin_rounds = 0;
	rejoin_started = false;
	/* and the wait of a lost link (B-182): Wi-Fi paused by hand is not a join that failed, and what was heard before
	 * the pause is not this outage's */
	k_mutex_lock(&rejoin_lock, K_FOREVER);
	offline_since_ms = k_uptime_get();
	evidence_ms = 0;
	k_mutex_unlock(&rejoin_lock);
}

static enum net_verdict probe_reply(struct net_icmp_ctx *ctx, struct net_pkt *pkt, struct net_icmp_ip_hdr *ip_hdr,
				    struct net_icmp_hdr *icmp_hdr, void *user_data)
{
	ARG_UNUSED(ctx); ARG_UNUSED(pkt); ARG_UNUSED(ip_hdr); ARG_UNUSED(icmp_hdr); ARG_UNUSED(user_data);
	atomic_set(&probe_answered, 1);
	return NET_CONTINUE;
}

static void router_check(struct net_if *iface)
{
	int64_t now = k_uptime_get();

	if (now < next_probe) { return; }
	next_probe = now + PROBE_EVERY_MS;
	if (!atomic_get(&network_ready) || !atomic_get(&wifi_joined)) {
		probe_pending = false;  /* a rejoin under way: its misses so far still count */
		/* a rejoin this check began, and has not got an address since, has PROBE_REJOIN_ROUNDS rounds to be back: a
		 * supplicant hung in it brings nothing back by itself (B-172). Not counted while a Hub writes the second slot
		 * over Bluetooth, which needs no Wi-Fi. */
		if (!rejoin_waiting()) {
			rejoin_started = false;
			rejoin_rounds = 0;
		} else if (!hub_uploading() && ++rejoin_rounds >= PROBE_REJOIN_ROUNDS) {
			router_restart("Wi-Fi not back after the rejoin, rounds", rejoin_rounds, FOR_REJOIN);
		}
		return;
	}
	/* joined with an address: the old one, maybe, a disconnect not yet heard of. The rejoin's wait is not ended here,
	 * only by a new address (rejoin_waiting); its offline rounds start again when it is seen offline (review of P3CJ) */
	rejoin_rounds = 0;
	if (!rejoin_waiting()) { rejoin_started = false; }
	if (hub_uploading()) {
		/* not judged while a Hub writes the second slot over Bluetooth: neither a rejoin nor a restart then (review
		 * of P3CI, A1). Looked at again once the upload is done. */
		probe_pending = false;
		return;
	}
	bool heard = router_hub_heard();
	if ((probe_pending && atomic_get(&probe_answered)) || heard) {
		if (probe_misses >= PROBE_MISSES_REJOIN) { LOG_INF("Router%s answers again", heard ? " or Hub" : ""); }
		probe_misses = 0;
		/* the network works: a rejoin whose drop was never told (no wifi_lost, so its address counted for the old
		 * link) is over too, and a later ordinary drop is not taken for it */
		rejoin_started = false;
	} else if (probe_pending) {
		probe_misses++;
	}
	probe_pending = false;
	if (probe_misses >= PROBE_MISSES_RESTART && router_restart("Router silent after a rejoin, probes", probe_misses, FOR_PROBES)) {
		return;
	}
	if (probe_misses == PROBE_MISSES_REJOIN) {
		LOG_WRN("Router silent for %d probes while joined, no Hub heard; rejoining Wi-Fi", probe_misses);
		atomic_inc(&router_rejoins);
		probe_misses++;  /* rejoin once; the next probe that fails counts on towards a restart */
		rejoin_rounds = 0;
		/* the link epoch read before the request: only an address of a link lost after this ends the wait */
		rejoin_epoch = atomic_get(&link_epoch);
		rejoin_started = true;
		int err = net_mgmt(NET_REQUEST_WIFI_DISCONNECT, iface, NULL, 0);
		if (err == -ETIMEDOUT) {
			/* the supplicant sent the disconnect and then timed out waiting for it to be done: the link may well have
			 * changed, so the rejoin is still waited for, and a hung one restarted (review of P3CM). If it did not
			 * change, the link answers or the misses count on towards PROBE_MISSES_RESTART */
			LOG_WRN("Wi-Fi rejoin: the disconnect timed out; waited for all the same");
		} else if (err != 0) {
			/* not taken, still joined: the misses count on towards PROBE_MISSES_RESTART */
			rejoin_started = false;
			LOG_WRN("Wi-Fi did not take the rejoin: %d", err);
		}
		return;
	}
	struct in_addr router = net_if_ipv4_get_gw(iface);
	static atomic_val_t route_link = -1;   /* the link epoch a router was last seen in */
	atomic_val_t link = atomic_get(&link_epoch);

	if (router.s_addr != 0) {
		route_link = link;
	}
	if (!probe_ready || router.s_addr == 0) {
		/* joined with an address, yet no way to ask, or the router this link had gone: a round no Hub was heard in
		 * counts as a probe that went unanswered, so a link that holds on with its route gone still rejoins, and
		 * restarts (review of P3EH, 3). A network that never gave a router, a Hub on the same network, is left
		 * alone as before (review of P3EI) */
		if (!heard && (!probe_ready || route_link == link)) { probe_misses++; }
		return;
	}
	struct sockaddr_in to = {.sin_family = AF_INET, .sin_addr = router};
	struct net_icmp_ping_params params = {.identifier = 0x5332, .sequence = probe_seq++};
	atomic_clear(&probe_answered);
	probe_pending = net_icmp_send_echo_request(&probe_ctx, iface, (void *)&to, &params, NULL) == 0;
	if (!probe_pending && !heard) { probe_misses++; }
}

/* B-182: a link lost OFFLINE_RESTART_MS ago, and no address of a new one, restarts the gateway while a stored network
 * is heard or the connect fails; not while a Hub writes the second slot over Bluetooth (router_restart). Worker only. */
static void offline_check(void)
{
	static int64_t next_check;
	int64_t now = k_uptime_get();

	if (now < next_check) { return; }
	next_check = now + OFFLINE_CHECK_EVERY_MS;
	k_mutex_lock(&rejoin_lock, K_FOREVER);
	bool due = offline_due_locked(now);
	int64_t offline_ms = now - offline_since_ms;
	k_mutex_unlock(&rejoin_lock);
	if (due) {
		/* decided again in router_restart, holding the lock */
		router_restart("Wi-Fi not back with a stored network in range, seconds", (int)(offline_ms / 1000), FOR_OFFLINE);
	}
}

bool s2i_services_worker_alive(void)
{
	return !atomic_get(&worker_started) ||
	       (uint32_t)(k_uptime_get_32() - (uint32_t)atomic_get(&worker_beat)) < WORKER_STALL_MS;
}

static void wifi_worker(void *a, void *b, void *c)
{
	ARG_UNUSED(a); ARG_UNUSED(b); ARG_UNUSED(c);
	while (true) {
		atomic_set(&worker_beat, (atomic_val_t)k_uptime_get_32());
		bool asked = k_sem_take(&wifi_connect_requested, WIFI_CHECK) == 0;

		if (atomic_cas(&wifi_pause_seen, 1, 0)) { router_forget(); }
		if (atomic_get(&wifi_paused)) {
			router_forget();
			continue;
		}
		struct net_if *iface = net_if_get_wifi_sta();
		if (iface == NULL) {
			LOG_ERR("Wi-Fi STA interface missing");
			continue;
		}
		if (!asked) {
			if (wifi_stranded(iface)) {
				LOG_WRN("Wi-Fi is down with nothing reported; rejoining");
				wifi_lost(iface);
			}
			router_check(iface);
			offline_check();
			continue;
		}
		if (atomic_cas(&coex_requested, 1, 0)) {
			coex_apply(iface);
			power_save_off(iface);
			continue;
		}
		if (atomic_get(&wifi_joined)) { continue; }
		net_if_up(iface);
		/* BLE needs the antenna even when no access point is in range. */
		coex_apply(iface);
		/* The supplicant path can exceed a 4 KiB system-workqueue stack. */
		int err = connect_stored(iface);
		if (err != 0 && err != -EALREADY && err != -EAGAIN && err != -ENOENT) {
			evidence_now();   /* a request the gateway could not make (-ENOMEM and the like): not a network missing */
		}
		if (err != 0 && err != -EALREADY) {
			LOG_INF("Stored Wi-Fi connect result=%d; add local credentials if needed", err);
			atomic_inc(&wifi_choice);
			k_work_reschedule(&wifi_work, K_SECONDS(20));
		}
	}
}

static void upload_worker(void *a, void *b, void *c)
{
	ARG_UNUSED(a); ARG_UNUSED(b); ARG_UNUSED(c);
	while (true) {
		k_sem_take(&upload_requested, K_FOREVER);
		bool quick = atomic_cas(&upload_quick, 1, 0);

		if (quick) {
			LOG_INF("Alert upload: queued events only");
		} else {
			uint32_t uptime_s = (uint32_t)(k_uptime_get() / 1000);
			uint32_t reconnects = (uint32_t)atomic_get(&wifi_reconnects);
			MEMFAULT_METRIC_SET_UNSIGNED(gateway_uptime_s, uptime_s);
			MEMFAULT_METRIC_SET_UNSIGNED(gateway_wifi_reconnects, reconnects);
			memfault_metrics_heartbeat_debug_trigger();
#ifdef CONFIG_S2I_TRANSPORT
			s2i_transport_heartbeat_done();
#endif
			LOG_INF("Diagnostics sample uptime_s=%u wifi_reconnects=%u", uptime_s, reconnects);
		}
#ifdef CONFIG_S2I_TRANSPORT
		/* The upload's TLS records and the Hub's stream share one send pool. On 11/2, with points, the
		 * first upload after joining starved it, TCP could not retransmit, and the Hub lost the room for
		 * 30 s. Targets keep going; the points wait the few seconds the upload and the check take. */
		s2i_transport_points_hold(true);
#endif
		ssize_t bytes = memfault_zephyr_port_post_data_return_size();
		size_t unused = 0;
		int stack_err = k_thread_stack_space_get(&upload_thread, &unused);
		LOG_INF("Diagnostics upload bytes=%d stack_unused=%u stack_result=%d",
			(int)bytes, (unsigned int)unused, stack_err);
#ifdef CONFIG_MEMFAULT_ZEPHYR_FOTA_BACKEND_NCS
		/* 0: nothing newer is deployed to this gateway. 1: one is downloading, and the gateway
		 * restarts into it as a trial when it is done. On 11/2 a download that crashed the gateway
		 * started again a minute after each restart, every 80 s; after an unexpected restart the
		 * first check is left to the hourly one, so a release that cannot install costs an hour.
		 * An alert's upload leaves the check to the next report. */
		if (!quick) {
			bool unexpected = false;
			bool wait = first_check &&
				    memfault_reboot_tracking_get_unexpected_reboot_occurred(&unexpected) == 0 && unexpected;

			first_check = false;
			save_cloud_switch();
			k_mutex_lock(&cloud_lock, K_FOREVER);
			bool allowed = s2i_cloud_updates_allowed();
			k_mutex_unlock(&cloud_lock);
			if (wait) {
				LOG_WRN("Memfault release check waits an hour: the last restart was unexpected");
			} else if (!allowed) {
				/* the Hub has not allowed it: a release goes in through the Hub, which checks it first (B-058) */
				LOG_INF("Memfault release check skipped: cloud updates are off in the Hub");
			} else {
				/* through __wrap_memfault_zephyr_fota_start: the switch again, and the slot */
				int release = memfault_zephyr_fota_start();
				LOG_INF("Memfault release check result=%d", release);
			}
		}
#endif
#ifdef CONFIG_S2I_TRANSPORT
		s2i_transport_points_hold(false);
#endif
		atomic_clear(&upload_busy);
	}
}

static int diagnostics(const struct shell *sh, size_t argc, char **argv)
{
	ARG_UNUSED(argc); ARG_UNUSED(argv);
	sMemfaultDeviceInfo info;
	char build_id[41] = {0};
	size_t dump_size = 0;
	memfault_platform_get_device_info(&info);
	bool has_id = memfault_build_id_get_string(build_id, sizeof(build_id));
	bool has_dump = memfault_coredump_has_valid_coredump(&dump_size);
	shell_print(sh, "Device=%s type=%s version=%s hardware=%s build_id=%s",
		info.device_serial, info.software_type, info.software_version,
		info.hardware_version, has_id ? build_id : "unavailable");
	shell_print(sh, "router_misses=%d router_rejoins=%u", probe_misses, (unsigned int)atomic_get(&router_rejoins));
	shell_print(sh, "uptime_s=%u wifi_reconnects=%u network_ready=%u upload_busy=%u coredump=%u bytes=%u",
		(unsigned int)(k_uptime_get() / 1000), (unsigned int)atomic_get(&wifi_reconnects),
		(unsigned int)atomic_get(&network_ready), (unsigned int)atomic_get(&upload_busy),
		has_dump, (unsigned int)dump_size);
	return 0;
}

static int network_diagnostics(const struct shell *sh, size_t argc, char **argv)
{
	ARG_UNUSED(argc); ARG_UNUSED(argv);
	struct net_if *iface = net_if_get_wifi_sta();
	if (iface == NULL) { return -ENODEV; }
	const struct in_addr *ip = net_if_ipv4_get_global_addr(iface, NET_ADDR_PREFERRED);
	struct in_addr gateway = net_if_ipv4_get_gw(iface);
	struct in_addr mask = ip ? net_if_ipv4_get_netmask_by_addr(iface, ip) : (struct in_addr){0};
	char address[NET_IPV4_ADDR_LEN], gateway_text[NET_IPV4_ADDR_LEN], mask_text[NET_IPV4_ADDR_LEN];
	shell_print(sh, "IPv4=%s mask=%s gateway=%s default_wifi=%u iface_up=%u",
		ip ? net_addr_ntop(AF_INET, ip, address, sizeof(address)) : "none",
		net_addr_ntop(AF_INET, &mask, mask_text, sizeof(mask_text)),
		net_addr_ntop(AF_INET, &gateway, gateway_text, sizeof(gateway_text)),
		net_if_get_default() == iface, net_if_is_up(iface));
	struct zsock_addrinfo hints = {.ai_family = AF_INET, .ai_socktype = SOCK_STREAM};
	struct zsock_addrinfo *result = NULL;
	int err = zsock_getaddrinfo("chunks.memfault.com", "443", &hints, &result);
	if (err || result == NULL) {
		shell_print(sh, "Cloud DNS result=%d", err);
		return err ? err : -ENOENT;
	}
	struct sockaddr_in *destination = (struct sockaddr_in *)result->ai_addr;
	shell_print(sh, "Cloud endpoint=%s:443",
		net_addr_ntop(AF_INET, &destination->sin_addr, address, sizeof(address)));
	int socket = zsock_socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
	if (socket >= 0) {
		struct timeval timeout = {.tv_sec = 5};
		zsock_setsockopt(socket, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
		err = zsock_connect(socket, result->ai_addr, result->ai_addrlen);
		int connect_errno = err < 0 ? errno : 0;
		zsock_close(socket);
		shell_print(sh, "Cloud TCP connect=%d errno=%d", err, connect_errno);
	} else {
		shell_print(sh, "Cloud TCP socket errno=%d", errno);
	}
	zsock_freeaddrinfo(result);
	return 0;
}

static int crypto_diagnostics(const struct shell *sh, size_t argc, char **argv)
{
	ARG_UNUSED(argc); ARG_UNUSED(argv);
	psa_key_attributes_t attributes = PSA_KEY_ATTRIBUTES_INIT;
	mbedtls_svc_key_id_t key = MBEDTLS_SVC_KEY_ID_INIT;
	uint8_t public_key[65], shared[32];
	size_t public_size = 0, shared_size = 0;
	psa_status_t init = psa_crypto_init();
	psa_set_key_type(&attributes, PSA_KEY_TYPE_ECC_KEY_PAIR(PSA_ECC_FAMILY_SECP_R1));
	psa_set_key_bits(&attributes, 256);
	psa_set_key_usage_flags(&attributes, PSA_KEY_USAGE_DERIVE);
	psa_set_key_algorithm(&attributes, PSA_ALG_ECDH);
	psa_status_t generated = psa_generate_key(&attributes, &key);
	psa_status_t exported = generated == PSA_SUCCESS ?
		psa_export_public_key(key, public_key, sizeof(public_key), &public_size) : PSA_ERROR_BAD_STATE;
	psa_status_t agreement = exported == PSA_SUCCESS ?
		psa_raw_key_agreement(PSA_ALG_ECDH, key, public_key, public_size,
				      shared, sizeof(shared), &shared_size) : PSA_ERROR_BAD_STATE;
	psa_status_t destroyed = generated == PSA_SUCCESS ? psa_destroy_key(key) : PSA_ERROR_BAD_STATE;
	psa_reset_key_attributes(&attributes);
	memset(shared, 0, sizeof(shared));
	shell_print(sh, "PSA P256 init=%d generate=%d public_export=%d agreement=%d destroy=%d",
		(int)init, (int)generated, (int)exported, (int)agreement, (int)destroyed);
	return 0;
}

static int cloud_upload(const struct shell *sh, size_t argc, char **argv)
{
	ARG_UNUSED(argc);
	ARG_UNUSED(argv);
	if (CONFIG_MEMFAULT_NCS_PROJECT_KEY[0] == '\0' ||
	    !strcmp(CONFIG_MEMFAULT_NCS_PROJECT_KEY, "UNCONFIGURED")) {
		shell_error(sh, "Memfault project key is not configured; no upload attempted");
		return -EACCES;
	}
	if (!atomic_get(&network_ready)) {
		shell_error(sh, "Wi-Fi IPv4 is not ready; no upload attempted");
		return -ENETDOWN;
	}
	if (!atomic_cas(&upload_busy, 0, 1)) { return -EBUSY; }
	k_sem_give(&upload_requested);
	shell_print(sh, "Diagnostics upload queued");
	return 0;
}

SHELL_STATIC_SUBCMD_SET_CREATE(s2i_commands,
	SHELL_CMD(diagnostics, NULL, "Show device identity and diagnostic state", diagnostics),
	SHELL_CMD(network, NULL, "Check Wi-Fi routing and cloud TCP reachability", network_diagnostics),
	SHELL_CMD(crypto, NULL, "Check temporary P-256 key operations without exposing keys", crypto_diagnostics),
	SHELL_CMD(upload, NULL, "Upload diagnostics to the configured Memfault project", cloud_upload),
	SHELL_SUBCMD_SET_END);
SHELL_CMD_REGISTER(s2i, &s2i_commands, "S2I gateway", NULL);

static int wifi_control(const struct shell *sh, size_t argc, char **argv)
{
	ARG_UNUSED(argc);
	if (!strcmp(argv[1], "pause")) {
		k_mutex_lock(&rejoin_lock, K_FOREVER);   /* before, or after, a restart the router check decides */
		atomic_set(&wifi_paused, 1);
		atomic_set(&wifi_pause_seen, 1);
		k_mutex_unlock(&rejoin_lock);
		k_work_cancel_delayable(&wifi_work);
	} else if (!strcmp(argv[1], "resume")) {
		atomic_clear(&wifi_paused);
		k_sem_give(&wifi_connect_requested);
	} else { return -EINVAL; }
	shell_print(sh, "Stored Wi-Fi reconnect %s", argv[1]);
	return 0;
}
SHELL_CMD_ARG_REGISTER(s2i_wifi, NULL, "pause|resume: automatic stored-network retries", wifi_control, 2, 0);

int s2i_services_start(void)
{
	/* before any Bluetooth connection can bring an MCUmgr command */
	mgmt_callback_register(&hub_command_hook);
	int err = nrf_wifi_config_sr_switch(SEPARATE_ANTENNAS);
	if (err) { return err; }
	k_work_init_delayable(&wifi_work, wifi_connect);
	/* IPv4 and Wi-Fi have different management-event layer codes. */
	net_mgmt_init_event_callback(&ip_cb, ip_event, NET_EVENT_IPV4_ADDR_ADD);
	net_mgmt_add_event_callback(&ip_cb);
	net_mgmt_init_event_callback(&wifi_cb, ip_event,
		NET_EVENT_WIFI_CONNECT_RESULT | NET_EVENT_WIFI_DISCONNECT_RESULT);
	net_mgmt_add_event_callback(&wifi_cb);
	net_mgmt_init_event_callback(&scan_cb, scan_event, NET_EVENT_WIFI_SCAN_RESULT | NET_EVENT_WIFI_SCAN_DONE);
	net_mgmt_add_event_callback(&scan_cb);
	k_work_init_delayable(&upload_work, upload_tick);
	k_work_init_delayable(&quick_work, quick_tick);
	probe_ready = net_icmp_init_ctx(&probe_ctx, AF_INET, NET_ICMPV4_ECHO_REPLY, 0, probe_reply) == 0;
	if (!probe_ready) { LOG_WRN("Router check unavailable"); }
	err = bt_enable(NULL);
	if (err != 0) {
		LOG_ERR("Bluetooth startup failed: %d", err);
		return err;
	}
	err = settings_load();
	if (err != 0) {
		LOG_ERR("Settings load failed: %d", err);
		return err;
	}
	k_work_init(&adv_work, advertise);
	k_work_submit(&adv_work);
	atomic_set(&worker_beat, (atomic_val_t)k_uptime_get_32());
	atomic_set(&worker_started, 1);
	k_thread_create(&wifi_thread, wifi_stack, K_THREAD_STACK_SIZEOF(wifi_stack),
			wifi_worker, NULL, NULL, NULL, 7, 0, K_NO_WAIT);
	k_thread_name_set(&wifi_thread, "s2i_wifi");
	k_thread_create(&upload_thread, upload_stack, K_THREAD_STACK_SIZEOF(upload_stack),
			upload_worker, NULL, NULL, NULL, 8, 0, K_NO_WAIT);
	k_thread_name_set(&upload_thread, "s2i_upload");
	k_work_schedule(&wifi_work, K_SECONDS(5));
	LOG_INF("Memfault enabled; upload a minute after joining, hourly and after an alert; no room coordinates in metrics");
#ifdef CONFIG_S2I_TRANSPORT
	err = s2i_transport_start();
	if (err) { return err; }
#ifdef CONFIG_S2I_BLE_RECEIVER
	return s2i_ble_receiver_start();
#else
	return 0;
#endif
#else
	return 0;
#endif
}
