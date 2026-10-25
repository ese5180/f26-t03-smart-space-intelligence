#include <errno.h>
#include <string.h>
#include <zephyr/bluetooth/bluetooth.h>
#include <zephyr/bluetooth/conn.h>
#include <zephyr/bluetooth/gatt.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/mgmt/mcumgr/transport/smp_bt.h>
#include <zephyr/net/net_event.h>
#include <zephyr/net/net_if.h>
#include <zephyr/net/net_mgmt.h>
#include <zephyr/net/wifi_mgmt.h>
#include <zephyr/net/dhcpv4.h>
#include <coex.h>
#include <zephyr/settings/settings.h>
#include <zephyr/shell/shell.h>
#include <memfault/metrics/metrics.h>
#include <memfault/ports/zephyr/http.h>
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

static void ip_event(struct net_mgmt_event_callback *cb, uint64_t event, struct net_if *iface)
{
	if (event == NET_EVENT_WIFI_CONNECT_RESULT) {
		const struct wifi_status *status = cb->info;
		if (status != NULL && status->status == 0) {
			LOG_INF("Wi-Fi associated; starting DHCP");
			net_dhcpv4_start(iface);
			atomic_set(&coex_requested, 1);
			k_sem_give(&wifi_connect_requested);
		} else {
			LOG_WRN("Wi-Fi association failed; retry in 20 seconds");
			k_work_reschedule(&wifi_work, K_SECONDS(20));
		}
	} else if (event == NET_EVENT_WIFI_DISCONNECT_RESULT) {
#ifdef CONFIG_S2I_TRANSPORT
		s2i_transport_network_state(0);
#endif
		net_dhcpv4_stop(iface);
		k_work_reschedule(&wifi_work, K_SECONDS(5));
	} else if (event == NET_EVENT_IPV4_ADDR_ADD) {
		const struct in_addr *addr = net_if_ipv4_get_global_addr(iface, NET_ADDR_PREFERRED);
		char text[NET_IPV4_ADDR_LEN];
		if (addr != NULL) {
#ifdef CONFIG_S2I_TRANSPORT
			s2i_transport_network_state(1);
#endif
			LOG_INF("Wi-Fi IPv4 ready: %s", net_addr_ntop(AF_INET, addr, text, sizeof(text)));
		}
	}
}

static void wifi_connect(struct k_work *work)
{
	ARG_UNUSED(work);
	k_sem_give(&wifi_connect_requested);
}

static void wifi_worker(void *a, void *b, void *c)
{
	ARG_UNUSED(a); ARG_UNUSED(b); ARG_UNUSED(c);
	while (true) {
		k_sem_take(&wifi_connect_requested, K_FOREVER);
		if (atomic_get(&wifi_paused)) { continue; }
		struct net_if *iface = net_if_get_wifi_sta();
		if (iface == NULL) {
			LOG_ERR("Wi-Fi STA interface missing");
			continue;
		}
		if (atomic_cas(&coex_requested, 1, 0)) {
			struct wifi_iface_status status = {0};
			int err = net_mgmt(NET_REQUEST_WIFI_IFACE_STATUS, iface, &status, sizeof(status));
			enum nrf_wifi_pta_wlan_op_band band = status.band == WIFI_FREQ_BAND_5_GHZ ?
				NRF_WIFI_PTA_WLAN_OP_BAND_5_GHZ : NRF_WIFI_PTA_WLAN_OP_BAND_2_4_GHZ;
			if (!err) { err = nrf_wifi_coex_config_non_pta(true, true); }
			if (!err) { err = nrf_wifi_coex_config_pta(band, true, true); }
			LOG_INF("Wi-Fi/BLE coexistence separate antennas band=%u result=%d", status.band, err);
			continue;
		}
		net_if_up(iface);
		/* The supplicant path can exceed a 4 KiB system-workqueue stack. */
		int err = net_mgmt(NET_REQUEST_WIFI_CONNECT_STORED, iface, NULL, 0);
		if (err != 0 && err != -EALREADY) {
			LOG_INF("Stored Wi-Fi connect result=%d; add local credentials if needed", err);
			k_work_reschedule(&wifi_work, K_SECONDS(20));
		}
	}
}

static int cloud_upload(const struct shell *sh, size_t argc, char **argv)
{
	ARG_UNUSED(argc);
	ARG_UNUSED(argv);
	if (!strcmp(CONFIG_MEMFAULT_NCS_PROJECT_KEY, "UNCONFIGURED")) {
		shell_error(sh, "Memfault project key is not configured; no upload attempted");
		return -EACCES;
	}
	memfault_metrics_heartbeat_debug_trigger();
	int err = memfault_zephyr_port_post_data();
	shell_print(sh, "Memfault upload result: %d", err);
	return err;
}

SHELL_STATIC_SUBCMD_SET_CREATE(s2i_commands,
	SHELL_CMD(upload, NULL, "Upload diagnostics to the configured Memfault project", cloud_upload),
	SHELL_SUBCMD_SET_END);
SHELL_CMD_REGISTER(s2i, &s2i_commands, "S2I gateway", NULL);

static int wifi_control(const struct shell *sh, size_t argc, char **argv)
{
	ARG_UNUSED(argc);
	if (!strcmp(argv[1], "pause")) {
		atomic_set(&wifi_paused, 1);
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
	/* nRF7002 DK: use the separate short-range antenna, as in ble_coex. */
	int err = nrf_wifi_config_sr_switch(true);
	if (err) { return err; }
	k_work_init_delayable(&wifi_work, wifi_connect);
	/* IPv4 and Wi-Fi have different management-event layer codes. */
	net_mgmt_init_event_callback(&ip_cb, ip_event, NET_EVENT_IPV4_ADDR_ADD);
	net_mgmt_add_event_callback(&ip_cb);
	net_mgmt_init_event_callback(&wifi_cb, ip_event,
		NET_EVENT_WIFI_CONNECT_RESULT | NET_EVENT_WIFI_DISCONNECT_RESULT);
	net_mgmt_add_event_callback(&wifi_cb);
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
	k_thread_create(&wifi_thread, wifi_stack, K_THREAD_STACK_SIZEOF(wifi_stack),
			wifi_worker, NULL, NULL, NULL, 7, 0, K_NO_WAIT);
	k_thread_name_set(&wifi_thread, "s2i_wifi");
	k_work_schedule(&wifi_work, K_SECONDS(5));
	LOG_INF("Memfault enabled; automatic upload disabled; no room coordinates in metrics");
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
