#include <errno.h>
#include <string.h>
#include <zephyr/app_version.h>
#include <zephyr/bluetooth/bluetooth.h>
#include <zephyr/dfu/mcuboot.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/net/socket.h>
#include <zephyr/random/random.h>
#include <zephyr/shell/shell.h>
#include <zephyr/storage/flash_map.h>
#include <zephyr/sys/atomic.h>
#include <zephyr/sys/byteorder.h>
#include <zephyr/sys/util.h>
#include <memfault/core/build_info.h>
#include <memfault/core/platform/device_info.h>
#include <memfault/core/trace_event.h>
#include <memfault/metrics/metrics.h>
#include "s2i_ble.h"
#include "services.h"
#include "transport.h"
#include "rx_stream.h"
#include "ble_receiver.h"

LOG_MODULE_REGISTER(s2i_transport, LOG_LEVEL_INF);

#define LAN_HEADER 20
#define LAN_PORT 7401
#define TCP_PORT 7402
#define HELLO 0
#define TARGETS 1
#define NODE_STATUS 2
#define HEALTH 3
#define BLE_DIAGNOSTICS 4
#define LIGHT_ACK 5
#define GATEWAY_INFO 6
#define POINTS 7
#define LAN_IDENTITY 8      /* from 0.3.16: this board and the nodes it has, so the Hub knows each board by itself; not
                             * IDENTITY, which is Zephyr's own macro (sys/util_macro.h) */
#define AUDIO 9             /* from 0.3.17: a frame from the speaker's audio node, as it came (s2i_ble.h) */
#define LINK_EVENT 240
#define TEST_INPUT 129
#define INFO_REQUEST 130
#define LIGHT_COMMAND 131
#define CARE_EVENT 132
#define BIND 133            /* from 0.3.16: which node of a role this gateway may take (s2i_ble_bind) */
#define AUDIO_COMMAND 134   /* from 0.3.17: a frame for the audio node, written to it as it came */
#define RADAR_POWER 135     /* from 0.3.21: format 1, on 1/0: the Hub's switch for the radar (B-040) */
#define RADAR_STATE 10      /* from 0.3.21: format 1, what the Hub asked (on 1/0), measuring now (1/0) */
#define RADAR_POWER_LEN 2
#define KEEP_IMAGE 136      /* from 0.3.21: format 1, major, minor, patch, build id (8): the Hub has seen this build running */
#define CLOUD_UPDATES 137   /* from 0.3.22: format 1, allow 1/0: the Hub's switch for Memfault installing releases (B-058) */
#define CLOUD_STATE 12      /* from 0.3.22: format 1, allowed now 1/0, kept in flash 1/0; on each switch and with
                             * every IDENTITY */
#define CLOUD_LEN 2
#define CLOUD_STATE_LEN 3
#define KEEP_IMAGE_LEN 12
#define RADAR_STATE_LEN 3
#define TCP_PAYLOAD_MAX S2I_AUDIO_DOWN_FRAME_MAX /* the longest the Hub sends: an audio frame */
#define BIND_HEADER 4       /* format 1, role, mode, count; then count addresses of BIND_ADDR bytes */
#define BIND_ADDR 7
#define IDENTITY_SERIAL 20  /* the Memfault device serial, which `s2i diagnostics` shows over USB, padded with zeros */
#define IDENTITY_PEER 8     /* connected 1/0, address type, address last byte first */
#define IDENTITY_OWN 7      /* from 0.3.21: this gateway's own address, type then last byte first; zeros until known */
#define IDENTITY_LEN (1 + IDENTITY_SERIAL + S2I_ROLES * IDENTITY_PEER + IDENTITY_OWN)
#define IDENTITY_EVERY_MS 10000
#define CARE_EVENT_LEN 4    /* format 1, event, cause, flags */
#define CARE_CHECK 1        /* the Hub asked the person if they are all right */
#define CARE_ALERT 2        /* nobody answered and the Hub told staff */
#define CARE_CAUSE_MAX 3    /* 1 on the floor, 2 a bed, sofa or chair rule, 3 not moving */
#define CARE_SUDDEN BIT(0)  /* they went down suddenly */
#define GATEWAY_INFO_LEN 16
#define GATEWAY_INFO_BUILD_ID 8
#define GATEWAY_INFO_BUILD_ID_LEN 8
/* From 0.3.21, after each GATEWAY_INFO: format 1 and the whole hash of the key the running software is signed with, as
 * its own TLVs say. MCUboot started that software, so its bootloader holds that key: what the Hub needs to write a
 * signed application alone over USB (reviews 8 and 9, B-029). Hubs before it count it unknown and go on. */
#define BOOT_KEY 11
#define IMAGE_MAGIC 0x96f3b83d
#define TLV_INFO_MAGIC 0x6907
#define TLV_PROTECTED_MAGIC 0x6908
#define TLV_KEY_HASH 0x01
#define KEY_HASH_LEN 32
#define BOOT_KEY_LEN (1 + KEY_HASH_LEN)

#define MESSAGE_MAX MAX(S2I_TARGETS_MAX_LEN, S2I_POINTS_MAX_LEN)
#define QUEUE_CAP 24
#define POINTS_ROOM 12 /* points wait only while the queue is under half full */
#define TCP_BATCH 1400 /* one TCP segment on a 1500-byte link */
struct message {
	uint8_t kind;
	uint8_t origin;
	uint8_t len;
	uint8_t epoch;   /* the low byte of its link's count of connections when it was sent (B-158) */
	uint8_t data[MESSAGE_MAX];
};
BUILD_ASSERT(MESSAGE_MAX <= UINT8_MAX, "a message's length fits its byte");
K_MSGQ_DEFINE(frames, sizeof(struct message), QUEUE_CAP, 4);
K_THREAD_STACK_DEFINE(transport_stack, 4096);
static struct k_thread transport_thread;
static atomic_t allow_test;
static atomic_t queue_drops;
static atomic_t queue_peak, audit_enabled, points_dropped, points_held;
static uint32_t received, rejected, wifi_sends, wifi_errors;
static uint32_t tcp_sends, tcp_errors;
static uint32_t tcp_closes, tcp_tails; /* sessions this end closed, and batches that went in two parts */
static uint32_t gateway_boot, tx_seq;
static int fd = -1;
static int listener = -1, client = -1;
/* k_uptime_get_32() when the TCP receiver last sent anything or connected, never 0; 0 with none. Read by the Wi-Fi
 * worker's router check (services.c), so one atomic word, not client_heard_ms: on 11/27 Gateway 1, its three nodes
 * busy, lost four pings to the router in a row while the Hub's session went on, let go of Wi-Fi to rejoin it, and the
 * supplicant hung there (B-172). A Hub heard is the network working. */
static atomic_t hub_heard_ms;
static bool tcp_registered;
static uint8_t tcp_input[2 * (LAN_HEADER + TCP_PAYLOAD_MAX)];
static size_t tcp_used;
static atomic_t network_ready, network_epoch;
/* A Hub has read this gateway's GATEWAY_INFO, version and all, on a session that works both ways, and said to keep
 * that version (KEEP_IMAGE): what a trial image waits for before it keeps itself (main.c). A HELLO alone, one packet in
 * one direction, kept a trial whose replies never reached the Hub (review of e72ad1a, B-057). */
static atomic_t keep_asked;
static struct sockaddr_in peer;
static int64_t peer_seen;
static struct s2i_rx_stream streams[S2I_ROLES] = {{.source = 255}, {.source = 255}, {.source = 255}};
static atomic_t ble_queue_drops[S2I_ROLES];
static atomic_t ble_oversized[S2I_ROLES];
/*
 * A link's numbers, said again ahead of each of its frames until a batch with them has gone whole (B-158): sent once
 * when the link came up, they were dropped with the rest of a batch the stack could not take (EAGAIN), and the link's
 * next frames reached the Hub with the epoch before them (review P2R). The worker's own: the roles whose
 * numbers are due, and those of them in the batch being made.
 */
static uint8_t diag_due, diag_batched;
/* Each link as the BLE side last said it, (link << 16) | mtu, and its count of connections, kept where its events are
 * made: a link event the queue had no room for loses neither, and every message of the link carries the count it was
 * sent under. Kept by the worker as the last state alone, three events dropped in a row, the connecting among them,
 * left the new link under the old count (reviews P2R, P2S). links_dropped: the roles with an event dropped. */
static atomic_t link_now[S2I_ROLES], link_count[S2I_ROLES], links_dropped;
static uint8_t peer_identity[S2I_ROLES][IDENTITY_PEER];
static struct k_spinlock identity_lock;
static atomic_t identity_changed;

bool s2i_transport_keep_asked(void)
{
	return atomic_get(&keep_asked);
}

void s2i_transport_network_state(int ready)
{
	if (atomic_set(&network_ready, !!ready) != !!ready) { atomic_inc(&network_epoch); }
}

static int enqueue_from(uint8_t kind, uint8_t origin, const uint8_t *data, size_t len)
{
	if (data == NULL || len > MESSAGE_MAX) {
		if (origin > 0 && origin <= S2I_ROLES) { atomic_inc(&ble_oversized[origin - 1]); }
		return -EMSGSIZE;
	}
	struct message message = {.kind = kind, .origin = origin, .len = (uint8_t)len};
	if (origin > 0 && origin <= S2I_ROLES) {
		message.epoch = (uint8_t)atomic_get(&link_count[origin - 1]);
	}
	memcpy(message.data, data, len);
	if (k_msgq_put(&frames, &message, K_NO_WAIT) != 0) {
		atomic_inc(&queue_drops);
		if (origin > 0 && origin <= S2I_ROLES) {
			atomic_inc(&ble_queue_drops[origin - 1]);
		}
		return -ENOSPC;
	}
	atomic_val_t used = k_msgq_num_used_get(&frames);
	atomic_val_t peak = atomic_get(&queue_peak);
	while (used > peak && !atomic_cas(&queue_peak, peak, used)) { peak = atomic_get(&queue_peak); }
	return 0;
}

int s2i_transport_targets(const uint8_t *data, size_t len)
{
	return enqueue_from(TARGETS, 0, data, len);
}

int s2i_transport_status(const uint8_t *data, size_t len)
{
	return enqueue_from(NODE_STATUS, 0, data, len);
}

int s2i_transport_ble_link(uint8_t role, uint8_t link, uint16_t mtu)
{
	if (role >= S2I_ROLES || link > 2) { return -EINVAL; }
	atomic_val_t was = atomic_set(&link_now[role], (atomic_val_t)(((uint32_t)link << 16) | mtu));
	if (link == 1 && (was >> 16) != 1) {
		atomic_inc(&link_count[role]);   /* connecting again: a new link, counted before anything it sends */
	}
	uint8_t data[8] = {role, link};
	sys_put_le16(mtu, data + 2);
	sys_put_le32((uint32_t)atomic_get(&link_count[role]), data + 4);
	int err = enqueue_from(LINK_EVENT, role + 1, data, sizeof(data));

	if (err == -ENOSPC) {
		atomic_or(&links_dropped, BIT(role));
	}
	return err;
}

int s2i_transport_ble_targets(const uint8_t *data, size_t len)
{ return enqueue_from(TARGETS, 1, data, len); }
int s2i_transport_ble_status(const uint8_t *data, size_t len)
{ return enqueue_from(NODE_STATUS, 1, data, len); }
int s2i_transport_ble_ack(const uint8_t *data, size_t len)
{ return enqueue_from(LIGHT_ACK, 2, data, len); }
int s2i_transport_light_result(uint16_t seq, uint8_t result)
{
	uint8_t ack[S2I_LIGHT_ACK_LEN];
	sys_put_le16(seq, ack);
	ack[2] = result;
	return enqueue_from(LIGHT_ACK, 0, ack, sizeof(ack));
}
/* Points give way: from half the queue up they are dropped, so the radar's targets always fit, and their drops are
 * counted apart from the radar link's. */
void s2i_transport_points_hold(bool hold)
{
	atomic_set(&points_held, hold);
}

int s2i_transport_ble_points(const uint8_t *data, size_t len)
{
	if (atomic_get(&points_held) || k_msgq_num_used_get(&frames) >= POINTS_ROOM) {
		atomic_inc(&points_dropped);
		return -ENOSPC;
	}
	return enqueue_from(POINTS, 1, data, len);
}

int s2i_transport_ble_audio(const uint8_t *data, size_t len)
{
	if (k_msgq_num_used_get(&frames) >= POINTS_ROOM) {
		atomic_inc(&ble_queue_drops[S2I_ROLE_AUDIO]);
		return -ENOSPC;
	}
	return enqueue_from(AUDIO, S2I_ROLE_AUDIO + 1, data, len);
}

static bool valid_targets(const uint8_t *data, size_t len)
{
	struct s2i_targets decoded;
	if (!s2i_targets_decode(data, len, &decoded)) {
		return false;
	}
	for (uint8_t i = 0; i < decoded.n; ++i) {
		for (uint8_t j = i + 1; j < decoded.n; ++j) {
			if (decoded.t[i].id == decoded.t[j].id) {
				return false;
			}
		}
	}
	return true;
}

static atomic_t tracks_peak;

/* What the cloud learns of the room: how often the radar follows anyone and at most how many tracks
 * at once, from live frames only. Not positions, and not people: the Hub decides who is a person. */
static void note_tracks(const uint8_t *data, size_t len)
{
	struct s2i_targets decoded;
	if (!s2i_targets_decode(data, len, &decoded) || decoded.source != S2I_SOURCE_LIVE_RADAR) {
		return;
	}
	atomic_val_t tracks = 0;
	for (uint8_t i = 0; i < decoded.n; ++i) {
		tracks += decoded.t[i].id < S2I_MOTION_TARGET_FIRST;
	}
	if (tracks) {
		MEMFAULT_METRIC_ADD(room_frames_with_tracks, 1);
	}
	atomic_val_t peak = atomic_get(&tracks_peak);
	if (tracks > peak && atomic_cas(&tracks_peak, peak, tracks)) {
		MEMFAULT_METRIC_SET_UNSIGNED(room_tracks_peak, tracks);
	}
}

void s2i_transport_heartbeat_done(void)
{
	atomic_clear(&tracks_peak);
}

void s2i_transport_ble_peer(uint8_t role, const uint8_t *addr)
{
	if (role >= S2I_ROLES) { return; }
	k_spinlock_key_t key = k_spin_lock(&identity_lock);
	memset(peer_identity[role], 0, IDENTITY_PEER);
	if (addr) {
		peer_identity[role][0] = 1;
		memcpy(&peer_identity[role][1], addr, IDENTITY_PEER - 1);
	}
	k_spin_unlock(&identity_lock, key);
	atomic_set(&identity_changed, 1);
}

/* What the cloud learns of the people in the room: how often the Hub asked whether someone was all right, how often
 * it told staff, and for each alert the kind of concern. The Hub decides all of it. Where, who and for how long stay
 * on the site network. Each alert is a trace event, grouped in Memfault by its status: the cause, plus 8 if the person
 * went down suddenly. It goes up within seconds; the counts go with the hourly heartbeat. */
static bool note_care(const uint8_t *event)
{
	uint8_t kind = event[1], cause = event[2], flags = event[3];

	if (event[0] != 1 || kind < CARE_CHECK || kind > CARE_ALERT || cause < 1 || cause > CARE_CAUSE_MAX ||
	    (flags & ~CARE_SUDDEN)) {
		return false;
	}
	if (kind == CARE_CHECK) {
		MEMFAULT_METRIC_ADD(room_care_checks, 1);
	} else {
		MEMFAULT_METRIC_ADD(room_care_alerts, 1);
		MEMFAULT_TRACE_EVENT_WITH_STATUS(room_care_alert, cause + ((flags & CARE_SUDDEN) ? 8 : 0));
		s2i_services_upload_soon();
	}
	LOG_INF("Care %s cause=%u sudden=%u", kind == CARE_CHECK ? "check" : "alert", cause,
		(unsigned int)(flags & CARE_SUDDEN));
	return true;
}

static void tally(bool via_tcp, bool sent, uint32_t messages)
{
	if (sent) {
		if (via_tcp) { tcp_sends += messages; }
		wifi_sends += messages;
		MEMFAULT_METRIC_ADD(gateway_wifi_sends, messages);
	} else {
		if (via_tcp) { tcp_errors += messages; }
		wifi_errors += messages;
		MEMFAULT_METRIC_ADD(gateway_wifi_errors, messages);
	}
}

/* With points a frame is a targets message and up to four point parts, about 50 messages a second, and each
 * one sent alone was a TCP segment of its own: on 11/2 the eight packets and the send pool ran out whenever
 * acknowledgements were slow, and every small frame costs Wi-Fi its full overhead. What one round of the
 * worker takes from the queue now goes out together, flushed at the end of the round. */
static uint8_t batch[TCP_BATCH];
static size_t batch_len;
/* Where each message in the batch ends: a message is counted as sent once all of it has gone, and as not sent if the
 * rest it is in is given up. Counting by batch called a message sent with the batch only part gone, and its whole
 * rest not sent when given up, the messages that had gone with it too (review of e72ad1a, B-115). */
#define BATCH_MESSAGES (TCP_BATCH / LAN_HEADER)
static uint16_t message_ends[BATCH_MESSAGES];
static uint32_t batch_messages;
BUILD_ASSERT(LAN_HEADER + MAX(MESSAGE_MAX, IDENTITY_LEN) <= TCP_BATCH, "every message fits an empty batch");

/*
 * The rest of a batch the send timed out in goes first next round (11/22). Ending the session there instead cut the
 * Hub off for a second about once a minute, with the speaker node's microphone sharing a weak 5 GHz link (RSSI -64):
 * 8 times from 13:23 to 13:32. The rest stays at the front of the batch, and nothing new joins it until it has gone,
 * so the stream stays whole without another buffer (RAM has none to spare); a rest that cannot go for
 * TAIL_GIVE_UP_MS, or any error but a timeout, still ends the session.
 */
#define TAIL_GIVE_UP_MS 2000
static bool tail_waiting;
static int64_t tail_since;

/* The messages wholly within the first `sent` bytes of the batch have gone: counted, and taken off its front. */
static void batch_sent(size_t sent)
{
	uint32_t gone = 0;

	while (gone < batch_messages && message_ends[gone] <= sent) { gone++; }
	tally(true, true, gone);
	for (uint32_t i = gone; i < batch_messages; i++) { message_ends[i - gone] = message_ends[i] - sent; }
	batch_messages -= gone;
	memmove(batch, batch + sent, batch_len - sent);
	batch_len -= sent;
}

/* Whatever is in the batch never went. */
static void batch_dropped(void)
{
	tally(true, false, batch_messages);
	batch_len = 0;
	batch_messages = 0;
}

static bool timed_out(int err)
{
	return err == EAGAIN || err == EWOULDBLOCK;
}

static void end_session(void)
{
	batch_dropped();
	zsock_close(client);
	client = -1;
	atomic_clear(&hub_heard_ms);
	tcp_registered = false;
	tcp_used = 0;
	tail_waiting = false;
	tcp_closes++;
}

static void flush_tcp(void)
{
	if (batch_len == 0) { return; }
	size_t sent = 0;
	int err = 0;
	while (client >= 0 && sent < batch_len) {
		int n = zsock_send(client, batch + sent, batch_len - sent, 0);
		if (n <= 0) { err = n < 0 ? errno : EPIPE; break; }
		sent += n;
	}
	if (sent == batch_len) {
		batch_sent(sent);
		tail_waiting = false;
		diag_due &= ~diag_batched;   /* the links' numbers went, whole and ahead of their frames */
		diag_batched = 0;
		return;
	}
	diag_batched = 0;   /* not gone whole: said again ahead of the next frames (a tail still waiting has them first) */
	if (client < 0) {
		batch_sent(sent);
		batch_dropped();
		tail_waiting = false;
		return;
	}
	if (!timed_out(err)) {
		/* The messages that went whole before the error count as sent, as on a timeout: counted with the rest as
		 * not sent, a reset after two of three messages said 0 sent and 3 dropped (review 8, B-115). */
		batch_sent(sent);
		end_session();
		return;
	}
	/* On a phone hotspot the link stalls for a moment about every 100 s (11/1). A batch that could not
	 * start is dropped and the stream goes on; one cut off part way goes on next round. */
	if (sent == 0 && !tail_waiting) {
		batch_dropped();
		return;
	}
	if (!tail_waiting) {
		tail_waiting = true;
		tail_since = k_uptime_get();
		tcp_tails++;
	}
	/* the rest waits at the front with whatever numbers it holds: they go first, whole, before anything joins it */
	batch_sent(sent);   /* the messages that went whole count now; the rest waits at the front */
	if (k_uptime_get() - tail_since > TAIL_GIVE_UP_MS) {
		end_session();
	}
}

/* Whether it took the message: into the batch, or sent over UDP. */
static bool send_packet(uint8_t kind, const uint8_t *data, size_t len)
{
	if (!(client >= 0 && tcp_registered) && (!peer_seen || k_uptime_get() - peer_seen > 30000)) {
		return false;
	}
	bool via_tcp = client >= 0 && tcp_registered;
	if (via_tcp && tail_waiting) {
		tally(true, false, 1);   /* the rest of a batch is still going: this waits for nobody */
		return false;
	}
	if (via_tcp && batch_len + LAN_HEADER + len > sizeof(batch)) {
		flush_tcp();
		via_tcp = client >= 0 && tcp_registered;
		/* A flush that timed out part way keeps the rest at the front of the batch: this message was written after
		 * it, up to 259 bytes past the end, on a weak link (review of 11/23, B-001). It waits for nobody: the
		 * rest goes first, and a message that does not fit is counted as not sent. */
		if (via_tcp && (tail_waiting || batch_len + LAN_HEADER + len > sizeof(batch))) {
			tally(true, false, 1);
			return false;
		}
	}
	uint8_t single[LAN_HEADER + MESSAGE_MAX];
	uint8_t *packet = via_tcp ? &batch[batch_len] : single;
	memcpy(packet, "S2IG", 4);
	packet[4] = 1;
	packet[5] = kind;
	sys_put_be32(gateway_boot, &packet[6]);
	sys_put_be32(tx_seq++, &packet[10]);
	sys_put_be32((uint32_t)k_uptime_get(), &packet[14]);
	sys_put_be16(len, &packet[18]);
	if (len) {
		memcpy(&packet[LAN_HEADER], data, len);
	}
	if (via_tcp) {
		batch_len += LAN_HEADER + len;
		message_ends[batch_messages++] = batch_len;
		return true;
	}
	int result = zsock_sendto(fd, packet, LAN_HEADER + len, 0, (struct sockaddr *)&peer, sizeof(peer));
	tally(false, result == LAN_HEADER + len, 1);
	return true;
}

/* The hash of the key the running image (slot 0) is signed with, from the TLVs after its code. -ENOENT when it carries
 * none, another error when slot 0 could not be read as an image. Every read is checked, and every length is kept
 * inside the slot and inside its TLV area: a failed read or a wrong magic went on to use what was never read (review
 * 9, B-029). */
static int running_key_hash(uint8_t hash[KEY_HASH_LEN])
{
	const struct flash_area *slot;
	struct __packed { uint32_t magic, load; uint16_t header, protect; uint32_t size; } image;
	struct __packed { uint16_t magic, total; } info;
	struct __packed { uint16_t type, len; } tlv;
	int err = flash_area_open(PARTITION_ID(slot0_partition), &slot);

	if (err) { return err; }
	size_t room = slot->fa_size;
	off_t at = 0, end = 0;

	err = flash_area_read(slot, 0, &image, sizeof(image));
	/* by subtraction, so a damaged size cannot wrap round past the slot (review 10) */
	if (!err && (image.magic != IMAGE_MAGIC || image.header < sizeof(image) || image.size > room ||
		     image.header > room - image.size || room - image.size - image.header < sizeof(info))) { err = -EINVAL; }
	if (!err) {
		at = image.header + image.size;
		err = flash_area_read(slot, at, &info, sizeof(info));
	}
	if (!err && info.magic == TLV_PROTECTED_MAGIC) {   /* its total counts its own four bytes */
		if (info.total < sizeof(info) || info.total != image.protect || info.total > room - (size_t)at ||
		    room - (size_t)at - info.total < sizeof(info)) {
			err = -EINVAL;
		} else {
			at += info.total;
			err = flash_area_read(slot, at, &info, sizeof(info));
		}
	}
	if (!err && (info.magic != TLV_INFO_MAGIC || info.total < sizeof(info) || info.total > room - (size_t)at)) {
		err = -EINVAL;
	}
	if (!err) {
		end = at + info.total;
		at += sizeof(info);
	}
	while (!err && at + (off_t)sizeof(tlv) <= end) {
		err = flash_area_read(slot, at, &tlv, sizeof(tlv));
		if (err) { break; }
		if (at + (off_t)sizeof(tlv) + tlv.len > end) { err = -EINVAL; break; }   /* runs past the TLV area */
		if (tlv.type == TLV_KEY_HASH) {
			err = tlv.len == KEY_HASH_LEN ? flash_area_read(slot, at + sizeof(tlv), hash, KEY_HASH_LEN) : -EINVAL;
			flash_area_close(slot);
			return err;
		}
		at += sizeof(tlv) + tlv.len;
	}
	flash_area_close(slot);
	return err ? err : -ENOENT;
}

/* The running build's own id, the first GATEWAY_INFO_BUILD_ID_LEN bytes of its GNU build id; false when it has none. */
static bool running_build_id(uint8_t id[GATEWAY_INFO_BUILD_ID_LEN])
{
	sMemfaultBuildInfo build;

	if (!memfault_build_info_read(&build)) { return false; }
	memcpy(id, build.build_id, GATEWAY_INFO_BUILD_ID_LEN);
	return true;
}

/* Sent only on request: a receiver that never asks sees the original LAN stream. */
static void send_gateway_info(void)
{
	uint8_t info[GATEWAY_INFO_LEN] = {1, APP_VERSION_MAJOR, APP_VERSION_MINOR, APP_PATCHLEVEL,
					  boot_is_img_confirmed() ? BIT(0) : 0};

	running_build_id(&info[GATEWAY_INFO_BUILD_ID]);
	send_packet(GATEWAY_INFO, info, sizeof(info));
}

/* With each GATEWAY_INFO, when the running image says which key signed it; nothing when it does not, and the Hub takes
 * no key for this board's bootloader. */
static void send_boot_key(void)
{
	static uint8_t key[BOOT_KEY_LEN] = {1};
	static int key_read = 1;   /* 1: not read yet; once read (or found absent), it cannot change while this runs */

	if (key_read != 0 && key_read != -ENOENT) {   /* a read that failed is tried again with the next INFO */
		key_read = running_key_hash(&key[1]);
		if (key_read) { LOG_WRN("running image's key hash not read: %d", key_read); }
	}
	if (key_read == 0) {
		send_packet(BOOT_KEY, key, sizeof(key));
	}
}

/* Sent when a node comes or goes, every IDENTITY_EVERY_MS, and on request: a Hub that has never heard of IDENTITY
 * counts it as unknown and carries on. */
static void send_identity(void)
{
	uint8_t identity[IDENTITY_LEN] = {1};
	sMemfaultDeviceInfo info = {0};

	memfault_platform_get_device_info(&info);
	if (info.device_serial) {
		strncpy((char *)&identity[1], info.device_serial, IDENTITY_SERIAL);
	}
	k_spinlock_key_t key = k_spin_lock(&identity_lock);
	memcpy(&identity[1 + IDENTITY_SERIAL], peer_identity, sizeof(peer_identity));
	k_spin_unlock(&identity_lock, key);
	/* The address it advertises for updates (no privacy, so its identity address): every gateway advertises the same
	 * name, and the Hub updated whichever answered first (review of 11/23, B-013) */
	bt_addr_le_t own[CONFIG_BT_ID_MAX];
	size_t count = ARRAY_SIZE(own);

	bt_id_get(own, &count);
	if (count > 0) {
		uint8_t *at = &identity[1 + IDENTITY_SERIAL + S2I_ROLES * IDENTITY_PEER];

		at[0] = own[BT_ID_DEFAULT].type;
		memcpy(&at[1], own[BT_ID_DEFAULT].a.val, IDENTITY_OWN - 1);
	}
	send_packet(LAN_IDENTITY, identity, sizeof(identity));
}

/* What the Hub's radar switch asked, and whether the radar is measuring: sent on each switch and with every IDENTITY,
 * so the page says the radar has stopped only once it has (B-040). A Hub that has never heard of it counts it as
 * unknown and carries on. */
static void send_radar_state(void)
{
	bool wanted, measuring;

	s2i_ble_radar_state(&wanted, &measuring);
	uint8_t state[RADAR_STATE_LEN] = {1, wanted, measuring};
	send_packet(RADAR_STATE, state, sizeof(state));
}

static void send_cloud_state(void)
{
	uint8_t state[CLOUD_STATE_LEN] = {1, s2i_cloud_updates_allowed(), s2i_cloud_updates_kept()};
	send_packet(CLOUD_STATE, state, sizeof(state));
}

static bool registered(const struct sockaddr_in *sender)
{
	return sender ? sender->sin_addr.s_addr == peer.sin_addr.s_addr &&
			sender->sin_port == peer.sin_port : tcp_registered;
}

static void process_input(const uint8_t *packet, int len, const struct sockaddr_in *sender)
{
	if (len < LAN_HEADER || memcmp(packet, "S2IG", 4) || packet[4] != 1 ||
	    sys_get_be16(&packet[18]) != len - LAN_HEADER) {
		rejected++;
		return;
	}
	if (packet[5] == HELLO && len == LAN_HEADER) {
		if (sender) { peer = *sender; peer_seen = k_uptime_get(); }
		else if (!tcp_registered) {
			tcp_registered = true;
			/* a new session: every link's numbers again, ahead of its next frame. Said in a batch the last receiver
			 * took and lost, a link's count was not said to the next, and its frames came first (review P2T) */
			diag_due = BIT_MASK(S2I_ROLES);
			diag_batched = 0;
		}
		send_packet(HELLO, NULL, 0);
	} else if (packet[5] == INFO_REQUEST && len == LAN_HEADER && registered(sender)) {
		/* Which board first: the Hub keeps a trial image only once it knows which gateway says it (B-057) */
		send_identity();
		send_gateway_info();
		send_boot_key();
		send_radar_state();
		send_cloud_state();
	} else if (packet[5] == LIGHT_COMMAND && registered(sender) &&
		   (len == LAN_HEADER + S2I_LIGHT_COMMAND_LEN || len == LAN_HEADER + S2I_LIGHT_EFFECT_LEN)) {
		/* A steady colour or an effect, passed to the light node as it is; the node checks the values and its ACK
		 * comes back the usual way. */
		if (s2i_ble_light_command(&packet[LAN_HEADER], len - LAN_HEADER)) {
			s2i_transport_light_result(sys_get_le16(&packet[LAN_HEADER]), S2I_LIGHT_BUSY);
		}
	} else if (packet[5] == CARE_EVENT && registered(sender) && len == LAN_HEADER + CARE_EVENT_LEN) {
		if (!note_care(&packet[LAN_HEADER])) { rejected++; }
	} else if (packet[5] == BIND && registered(sender) && len >= LAN_HEADER + BIND_HEADER &&
		   packet[LAN_HEADER] == 1 &&
		   len == LAN_HEADER + BIND_HEADER + BIND_ADDR * packet[LAN_HEADER + 3]) {
		int err = s2i_ble_bind(packet[LAN_HEADER + 1], packet[LAN_HEADER + 2], &packet[LAN_HEADER + BIND_HEADER],
				       packet[LAN_HEADER + 3]);
		if (err == -EINVAL) { rejected++; }
	} else if (packet[5] == KEEP_IMAGE && registered(sender) && len == LAN_HEADER + KEEP_IMAGE_LEN && packet[LAN_HEADER] == 1) {
		/* only for the build running: one meant for another (an older answer, another build of the same version)
		 * keeps nothing (review 8, B-057) */
		uint8_t id[GATEWAY_INFO_BUILD_ID_LEN];
		if (packet[LAN_HEADER + 1] == APP_VERSION_MAJOR && packet[LAN_HEADER + 2] == APP_VERSION_MINOR &&
		    packet[LAN_HEADER + 3] == APP_PATCHLEVEL && running_build_id(id) &&
		    !memcmp(&packet[LAN_HEADER + 4], id, sizeof(id))) {
			atomic_set(&keep_asked, 1);
		} else {
			rejected++;
		}
	} else if (packet[5] == RADAR_POWER && registered(sender) && len == LAN_HEADER + RADAR_POWER_LEN &&
		   packet[LAN_HEADER] == 1 && packet[LAN_HEADER + 1] <= 1) {
		/* Kept until a Hub switches it again: a session that has not sent it yet does not switch the radar on, so a
		 * gateway switched off stays off however its next session begins (review of 1196308). A Hub too
		 * old to send it cannot switch it on: the shell's targets_on can. */
		s2i_ble_radar_power(packet[LAN_HEADER + 1], true);
		send_radar_state();
	} else if (packet[5] == CLOUD_UPDATES && registered(sender) && len == LAN_HEADER + CLOUD_LEN &&
		   packet[LAN_HEADER] == 1 && packet[LAN_HEADER + 1] <= 1) {
		/* Kept until a Hub switches it again, restarts included (the user, 11/25; B-058) */
		(void)s2i_cloud_updates_set(packet[LAN_HEADER + 1]);   /* not kept yet: said, and the Hub tells it again */
		send_cloud_state();
	} else if (packet[5] == AUDIO_COMMAND && registered(sender) && len > LAN_HEADER &&
		   len <= LAN_HEADER + S2I_AUDIO_DOWN_FRAME_MAX) {
		/* A full queue drops the frame: the speaker node counts the gap as an underrun */
		if (s2i_ble_audio_write(&packet[LAN_HEADER], len - LAN_HEADER) == -EINVAL) { rejected++; }
	} else if (packet[5] == TEST_INPUT && atomic_get(&allow_test) && registered(sender) &&
		   len >= LAN_HEADER + S2I_TARGETS_HDR_LEN &&
		   packet[LAN_HEADER + 1] != S2I_SOURCE_LIVE_RADAR &&
		   valid_targets(&packet[LAN_HEADER], len - LAN_HEADER)) {
		s2i_transport_targets(&packet[LAN_HEADER], len - LAN_HEADER);
	} else {
		rejected++;
	}
}

static void udp_incoming(void)
{
	uint8_t packet[LAN_HEADER + S2I_TARGETS_MAX_LEN + 1];
	struct sockaddr_in sender;
	socklen_t size = sizeof(sender);
	int len = zsock_recvfrom(fd, packet, sizeof(packet), 0, (struct sockaddr *)&sender, &size);
	process_input(packet, len, &sender);
}

static void close_client(void)
{
	if (client >= 0) { zsock_close(client); }
	batch_dropped();   /* never went (B-115) */
	client = -1;
	atomic_clear(&hub_heard_ms);
	tcp_registered = false;
	tcp_used = 0;
	tail_waiting = false;
}

/* Kept as the time plus one, so that 0 can mean no receiver; the one time in 49 days that would come out 0 is kept as
 * UINT32_MAX, read back a millisecond early, never late (reviews of P3CI, P3CJ). */
static void hub_heard(void)
{
	uint32_t kept = k_uptime_get_32() + 1U;

	atomic_set(&hub_heard_ms, (atomic_val_t)(kept != 0U ? kept : UINT32_MAX));
}

bool s2i_transport_hub_heard(uint32_t within_ms)
{
	uint32_t kept = (uint32_t)atomic_get(&hub_heard_ms);

	return kept != 0U && k_uptime_get_32() - (kept - 1U) <= within_ms;
}

static int open_listener(void)
{
	struct sockaddr_in local = {.sin_family = AF_INET, .sin_port = htons(TCP_PORT),
		.sin_addr.s_addr = INADDR_ANY};
	int sock = zsock_socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
	if (sock < 0 || zsock_bind(sock, (struct sockaddr *)&local, sizeof(local)) < 0 || zsock_listen(sock, 1) < 0) {
		int err = errno;
		if (sock >= 0) { zsock_close(sock); }
		LOG_WRN("TCP listener setup errno=%d; retry after network ready", err);
		return -1;
	}
	LOG_INF("TCP listening port=%u after IPv4 ready", TCP_PORT);
	return sock;
}

/*
 * The Hub says HELLO every 10 s. A receiver that has sent nothing for CLIENT_IDLE_MS is gone: a computer that changed
 * networks may never send its RST, and until Zephyr's retransmissions ran out every new connection from the Hub was
 * turned away, the room unwatched all that time (review C3-10, B-061). It is let go, and a new one may take its place.
 */
#define CLIENT_IDLE_MS 30000
static int64_t client_heard_ms;   /* when the receiver last sent anything, or connected */

/* One link's numbers for the Hub: its state, the node's boot, the link's count of connections (epoch) and its
 * packets. */
#define DIAG_LEN 40
BUILD_ASSERT(2 * LAN_HEADER + DIAG_LEN + MESSAGE_MAX <= TCP_BATCH, "a link's numbers and its frame fit an empty batch");

static bool send_diag(uint8_t role)
{
	const struct s2i_rx_stream *s = &streams[role];
	uint8_t diag[DIAG_LEN] = {1, role, s->link, s->source};

	sys_put_be16(s->mtu, diag + 4);
	sys_put_be32(s->boot_id, diag + 8);
	sys_put_be32(s->epoch, diag + 12);
	sys_put_be32(s->packets, diag + 16);
	sys_put_be32(s->gaps, diag + 20);
	sys_put_be32(s->duplicates, diag + 24);
	sys_put_be32(s->old_packets, diag + 28);
	sys_put_be32(s->malformed + atomic_get(&ble_oversized[role]), diag + 32);
	sys_put_be32(atomic_get(&ble_queue_drops[role]), diag + 36);
	return send_packet(BLE_DIAGNOSTICS, diag, sizeof(diag));
}

/* A link's numbers ahead of its frame in the batch being made, once a batch. Over UDP, for the old monitor, there is
 * no batch to go whole or not: said once. */
static void due_ahead(uint8_t role, size_t then)
{
	if (diag_batched & BIT(role)) { return; }
	/* room in the batch for both first: a batch sent between them, and lost, left the frame in the next without them */
	if (client >= 0 && tcp_registered && batch_len + 2 * LAN_HEADER + DIAG_LEN + then > sizeof(batch)) {
		flush_tcp();
	}
	if (!send_diag(role)) {
		return;   /* not taken: nor is the frame after it */
	}
	if (client >= 0 && tcp_registered) {
		diag_batched |= BIT(role);
	} else {
		diag_due &= ~BIT(role);
	}
}

/* A link's numbers as they are now, said ahead of what it sends next. */
static void link_said(uint8_t role, uint8_t link, uint16_t mtu, uint32_t epoch)
{
	s2i_rx_link_at(&streams[role], link, mtu, epoch);
	diag_due |= BIT(role);
	diag_batched &= ~BIT(role);
}

/* Links with an event the queue had no room for, as they are now, once nothing sent before it waits in the queue:
 * every message keeps the link it was sent on. Taken before then, the old link's frames still queued went to the Hub
 * under the new count (review P2S). A message of a link further on says it first (take_message). */
static void dropped_links(void)
{
	atomic_val_t dropped = atomic_clear(&links_dropped);

	for (uint8_t role = 0; role < S2I_ROLES; ++role) {
		if (!(dropped & BIT(role))) { continue; }
		if (k_msgq_num_used_get(&frames) > 0) {
			atomic_or(&links_dropped, BIT(role));   /* some of it may be from before: next round */
			continue;
		}
		atomic_val_t now = atomic_get(&link_now[role]);
		link_said(role, (uint8_t)(now >> 16), (uint16_t)now, (uint32_t)atomic_get(&link_count[role]));
	}
}

static void accept_client(void)
{
	int accepted = zsock_accept(listener, NULL, NULL);
	if (accepted < 0) { return; }
	/* One active receiver: a second connection does not evict a session that is alive */
	if (client >= 0 && k_uptime_get() - client_heard_ms > CLIENT_IDLE_MS) {
		LOG_WRN("TCP receiver silent %lld ms: let go for a new one", k_uptime_get() - client_heard_ms);
		close_client();
	}
	if (client >= 0) { zsock_close(accepted); return; }
	/* 50 ms cut the session on the hotspot about every 100 s; a frame is 100 ms apart anyway. */
	struct timeval timeout = {.tv_sec = 0, .tv_usec = 200000};
	int nodelay = 1;
	if (zsock_setsockopt(accepted, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout)) < 0 ||
	    zsock_setsockopt(accepted, IPPROTO_TCP, TCP_NODELAY, &nodelay, sizeof(nodelay)) < 0) {
		LOG_ERR("TCP socket options failed errno=%d", errno);
		zsock_close(accepted);
		return;
	}
	client = accepted;
	client_heard_ms = k_uptime_get();
	hub_heard();
	tcp_used = 0;
	tcp_registered = false;
	batch_dropped();
	tail_waiting = false;
	LOG_INF("TCP receiver connected port=%u", TCP_PORT);
}

static void tcp_incoming(void)
{
	int n = zsock_recv(client, tcp_input + tcp_used, sizeof(tcp_input) - tcp_used, 0);
	if (n <= 0) { close_client(); return; }
	client_heard_ms = k_uptime_get();
	hub_heard();
	tcp_used += n;
	while (tcp_used >= LAN_HEADER) {
		size_t payload = sys_get_be16(tcp_input + 18);
		if (memcmp(tcp_input, "S2IG", 4) || tcp_input[4] != 1 || payload > TCP_PAYLOAD_MAX) {
			rejected++;
			close_client();
			return;
		}
		size_t size = LAN_HEADER + payload;
		if (tcp_used < size) { return; }
		process_input(tcp_input, size, NULL);
		if (client < 0) { return; }
		tcp_used -= size;
		memmove(tcp_input, tcp_input + size, tcp_used);
	}
}

/* One message off the queue: a link's event, or what a link or this gateway sent, to go to the Hub. */
static void take_message(const struct message *message)
{
	struct s2i_rx_stream *stream = message->origin ? &streams[message->origin - 1] : NULL;
	uint32_t epoch;

	if (message->kind == LINK_EVENT) {
		/* and told the Hub at once, ahead of the link's first frame: said only with the once-a-second numbers, a new
		 * link whose first frames were lost, numbered on from the last, could not be told from the old one until they
		 * came (review 37A, B-158). In the queue's order, so before anything the link sent after it, and
		 * again ahead of its frames until they have gone whole */
		if (message->origin) {
			link_said(message->origin - 1, message->data[1], sys_get_le16(message->data + 2),
				  sys_get_le32(message->data + 4));
		}
		return;
	}
	if (stream && s2i_rx_further(stream, message->epoch, &epoch)) {
		/* sent on a link whose events the queue had no room for: the first sign of it, said ahead of it. Only a
		 * subscribed link sends. */
		atomic_val_t now = atomic_get(&link_now[message->origin - 1]);
		link_said(message->origin - 1, 2, (now >> 16) == 2 ? (uint16_t)now : stream->mtu, epoch);
	}
	if (message->origin && atomic_get(&audit_enabled)) {
		char hex[2 * MESSAGE_MAX + 1];
		bin2hex(message->data, message->len, hex, sizeof(hex));
		LOG_INF("AUDIT origin=%u kind=%u len=%u raw=%s", message->origin, message->kind, message->len, hex);
	}
	bool valid;
	if (message->kind == TARGETS) {
		valid = valid_targets(message->data, message->len);
		if (valid && stream) {
			struct s2i_targets decoded;
			s2i_targets_decode(message->data, message->len, &decoded);
			if (!s2i_rx_sequence(stream, decoded.source, decoded.seq)) { return; }
		}
	} else if (message->kind == NODE_STATUS) {
		struct s2i_radar_status status;
		valid = s2i_status_decode(message->data, message->len, &status);
		if (valid && stream) { s2i_rx_boot(stream, status.boot_id, status.source); }
	} else if (message->kind == POINTS) {
		struct s2i_points points;
		valid = s2i_points_decode(message->data, message->len, &points);
	} else if (message->kind == AUDIO) {
		valid = message->len >= 1 && (message->data[0] == S2I_AUDIO_UP_MIC || message->data[0] == S2I_AUDIO_UP_STATUS);
		if (valid && stream) { stream->packets++; }
	} else {
		valid = message->kind == LIGHT_ACK && message->len == 3 && message->data[2] <= 3;
		if (valid && stream) { stream->packets++; }
	}
	if (valid) {
		if (message->kind == TARGETS) {
			received++;
			MEMFAULT_METRIC_ADD(gateway_frames_rx, 1);
			note_tracks(message->data, message->len);
		}
		if (message->origin && (diag_due & BIT(message->origin - 1))) {
			due_ahead(message->origin - 1, message->len);
		}
		send_packet(message->kind, message->data, message->len);
	} else {
		if (stream) { stream->malformed++; }
		rejected++;
		MEMFAULT_METRIC_ADD(gateway_frames_rejected, 1);
	}
}

/* A round's worth of the queue. While the rest of a batch is still going nothing new can join it: frames were taken
 * off the queue 16 a round and dropped, up to 2 s of radar (review of 11/23, B-060). They wait in the queue instead,
 * behind the rest, which is tried again first. */
static void take_queued(void)
{
	struct message message;

	if (tail_waiting) { flush_tcp(); }
	for (int i = 0; i < 16 && !tail_waiting && k_msgq_get(&frames, &message, K_NO_WAIT) == 0; ++i) {
		take_message(&message);
	}
	dropped_links();
}

static void worker(void *a, void *b, void *c)
{
	ARG_UNUSED(a); ARG_UNUSED(b); ARG_UNUSED(c);
	LOG_INF("TCP ready port=%d; UDP compatibility port=%d; replay input disabled", TCP_PORT, LAN_PORT);
	int64_t next_health = 0;
	int64_t next_identity = 0;
	int64_t next_listen = 0;
	atomic_val_t seen_epoch = 0;
	while (true) {
		atomic_val_t current_epoch = atomic_get(&network_epoch);
		if (current_epoch != seen_epoch) {
			close_client();
			if (listener >= 0) { zsock_close(listener); listener = -1; }
			seen_epoch = current_epoch;
			next_listen = 0;
		}
		if (atomic_get(&network_ready) && listener < 0 && k_uptime_get() >= next_listen) {
			listener = open_listener();
			next_listen = k_uptime_get() + 1000;
		}
		struct zsock_pollfd pollfd[3] = {
			{.fd = fd, .events = ZSOCK_POLLIN},
			{.fd = listener, .events = ZSOCK_POLLIN},
			{.fd = client, .events = ZSOCK_POLLIN}};
		if (zsock_poll(pollfd, 3, 20) > 0) {
			if (client >= 0 && pollfd[2].fd == client) {
				if (pollfd[2].revents & ZSOCK_POLLIN) { tcp_incoming(); }
				else if (pollfd[2].revents & (ZSOCK_POLLERR | ZSOCK_POLLHUP | ZSOCK_POLLNVAL)) { close_client(); }
			}
			if (pollfd[0].revents & ZSOCK_POLLIN) { udp_incoming(); }
			if (pollfd[1].revents & ZSOCK_POLLIN) { accept_client(); }
			else if (pollfd[1].revents & (ZSOCK_POLLERR | ZSOCK_POLLHUP | ZSOCK_POLLNVAL)) {
				zsock_close(listener); listener = -1;
			}
		}
		if (client >= 0 && k_uptime_get() - client_heard_ms > CLIENT_IDLE_MS) {
			LOG_WRN("TCP receiver silent %lld ms: let go", k_uptime_get() - client_heard_ms);
			close_client();
		}
		take_queued();
		if (k_uptime_get() >= next_health) {
			uint8_t health[20];
			sys_put_be32(received, health);
			sys_put_be32(rejected, health + 4);
			sys_put_be32(atomic_get(&queue_drops), health + 8);
			sys_put_be32(wifi_sends, health + 12);
			sys_put_be32(wifi_errors, health + 16);
			send_packet(HEALTH, health, sizeof(health));
			for (uint8_t role = 0; role < S2I_ROLES; ++role) {
				send_diag(role);
			}
			next_health = k_uptime_get() + 1000;
		}
		if (atomic_cas(&identity_changed, 1, 0) || k_uptime_get() >= next_identity) {
			send_identity();
			send_radar_state();
			send_cloud_state();
			next_identity = k_uptime_get() + IDENTITY_EVERY_MS;
		}
		flush_tcp();
	}
}

static int test_input(const struct shell *sh, size_t argc, char **argv)
{
	ARG_UNUSED(argc);
	if (!strcmp(argv[1], "on")) {
		atomic_set(&allow_test, 1);
	} else if (!strcmp(argv[1], "off")) {
		atomic_set(&allow_test, 0);
	} else {
		return -EINVAL;
	}
	shell_print(sh, "Replay/synthetic input %s; source=live_radar cannot enter through UDP", argv[1]);
	return 0;
}

SHELL_CMD_ARG_REGISTER(s2i_test_input, NULL, "on|off: enable explicitly tagged test frames", test_input, 2, 0);

static int audit_command(const struct shell *sh, size_t argc, char **argv)
{
	ARG_UNUSED(argc);
	if (!strcmp(argv[1], "on")) { atomic_set(&audit_enabled, 1); }
	else if (!strcmp(argv[1], "off")) { atomic_clear(&audit_enabled); }
	else { return -EINVAL; }
	shell_print(sh, "Ingress UART audit %s", argv[1]);
	return 0;
}
SHELL_CMD_ARG_REGISTER(s2i_audit, NULL, "on|off: raw BLE ingress audit (default off)", audit_command, 2, 0);

static int stats_command(const struct shell *sh, size_t argc, char **argv)
{
	ARG_UNUSED(argc); ARG_UNUSED(argv);
	k_thread_runtime_stats_t cpu = {0};
	int err = k_thread_runtime_stats_all_get(&cpu);
	shell_print(sh, "S2I_STATS uptime=%lld rx=%u rejected=%u queue_used=%u queue_cap=%d queue_peak=%ld queue_drops=%ld points_dropped=%ld tcp_sends=%u tcp_errors=%u tcp_closes=%u tcp_tails=%u cpu_rc=%d cpu_exec=%llu cpu_active=%llu cpu_idle=%llu",
		k_uptime_get(), received, rejected, k_msgq_num_used_get(&frames), QUEUE_CAP, atomic_get(&queue_peak), atomic_get(&queue_drops), atomic_get(&points_dropped),
		tcp_sends, tcp_errors, tcp_closes, tcp_tails, err, (unsigned long long)cpu.execution_cycles,
		(unsigned long long)cpu.total_cycles, (unsigned long long)cpu.idle_cycles);
	return 0;
}
SHELL_CMD_REGISTER(s2i_stats, NULL, "Queue, TCP and scheduler CPU runtime counters", stats_command);

int s2i_transport_start(void)
{
	struct sockaddr_in local = {.sin_family = AF_INET, .sin_port = htons(LAN_PORT),
		.sin_addr.s_addr = INADDR_ANY};
	fd = zsock_socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
	if (fd < 0 || zsock_bind(fd, (struct sockaddr *)&local, sizeof(local)) < 0) {
		int err = errno;
		LOG_ERR("UDP setup failed errno=%d", err);
		if (fd >= 0) {
			zsock_close(fd);
		}
		return -err;
	}
	gateway_boot = sys_rand32_get();
	k_thread_create(&transport_thread, transport_stack, K_THREAD_STACK_SIZEOF(transport_stack),
			worker, NULL, NULL, NULL, 7, 0, K_NO_WAIT);
	k_thread_name_set(&transport_thread, "s2i_transport");
	return 0;
}
