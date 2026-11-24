/* The gateway's transport.c, built whole on the host with gcc (run.sh): what reaches the Hub over TCP when the queue
 * or the link misbehaves (B-158, B-116). Each test drives the real take_queued() and flush_tcp() a round at a time,
 * as the worker does, and reads the stream as the Hub would. */
#include "transport.c"

int host_verbose;
int64_t host_now_ms = 10000;

/* ---- the other gateway modules ---- */
int s2i_ble_radar_power(bool on, bool keep) { (void)on; (void)keep; return 0; }
void s2i_ble_radar_state(bool *wanted, bool *measuring) { *wanted = *measuring = true; }
int s2i_ble_light_command(const uint8_t *data, size_t len) { (void)data; (void)len; return 0; }
int s2i_ble_bind(uint8_t role, uint8_t mode, const uint8_t *addrs, uint8_t count)
{ (void)role; (void)mode; (void)addrs; (void)count; return 0; }
int s2i_ble_audio_write(const uint8_t *data, size_t len) { (void)data; (void)len; return 0; }
void s2i_services_upload_soon(void) {}

/* ---- the Hub's end of the TCP stream ---- */
#define WIRE_MAX 65536
static uint8_t wire[WIRE_MAX];
static size_t wire_len, wire_read;
struct seen { uint8_t kind, role, link; uint32_t epoch; uint16_t seq; };
static struct seen seen[512];
static int n_seen;
static int stall_next;      /* the next send fails with EAGAIN, nothing taken */
static size_t take_only;    /* the next send takes this many bytes, the one after fails with EAGAIN */
static int closes;

static void read_wire(void)
{
	while (wire_len - wire_read >= LAN_HEADER) {
		const uint8_t *p = wire + wire_read;
		size_t len = sys_get_be16(p + 18);
		if (wire_len - wire_read < LAN_HEADER + len) { return; }
		assert(memcmp(p, "S2IG", 4) == 0);
		struct seen s = {.kind = p[5]};
		if (s.kind == BLE_DIAGNOSTICS) {
			s.role = p[LAN_HEADER + 1];
			s.link = p[LAN_HEADER + 2];
			s.epoch = sys_get_be32(p + LAN_HEADER + 12);
		} else if (s.kind == TARGETS) {
			s.seq = sys_get_le16(p + LAN_HEADER + 2);
		}
		assert(n_seen < (int)ARRAY_SIZE(seen));
		seen[n_seen++] = s;
		wire_read += LAN_HEADER + len;
	}
}

int zsock_send(int sock, const void *data, size_t len, int flags)
{
	(void)flags;
	assert(sock == client);
	if (stall_next) { stall_next = 0; errno = EAGAIN; return -1; }
	if (take_only) { len = MIN(len, take_only); take_only = 0; stall_next = 1; }
	assert(wire_len + len <= WIRE_MAX);
	memcpy(wire + wire_len, data, len);
	wire_len += len;
	read_wire();
	return (int)len;
}
int zsock_sendto(int sock, const void *data, size_t len, int flags, const struct sockaddr *to, socklen_t tolen)
{ (void)sock; (void)data; (void)flags; (void)to; (void)tolen; assert(!"TCP only here"); return (int)len; }
int zsock_close(int sock) { (void)sock; closes++; return 0; }
int zsock_socket(int family, int type, int proto) { (void)family; (void)type; (void)proto; return -1; }
int zsock_bind(int sock, const struct sockaddr *addr, socklen_t len) { (void)sock; (void)addr; (void)len; return -1; }
int zsock_listen(int sock, int backlog) { (void)sock; (void)backlog; return -1; }
int zsock_accept(int sock, struct sockaddr *addr, socklen_t *len) { (void)sock; (void)addr; (void)len; return -1; }
int zsock_setsockopt(int sock, int level, int name, const void *value, socklen_t len)
{ (void)sock; (void)level; (void)name; (void)value; (void)len; return 0; }
int zsock_recv(int sock, void *data, size_t len, int flags) { (void)sock; (void)data; (void)len; (void)flags; return -1; }
int zsock_recvfrom(int sock, void *data, size_t len, int flags, struct sockaddr *from, socklen_t *fromlen)
{ (void)sock; (void)data; (void)len; (void)flags; (void)from; (void)fromlen; return -1; }
int zsock_poll(struct zsock_pollfd *fds, int n, int timeout) { (void)fds; (void)n; (void)timeout; return 0; }

/* ---- helpers ---- */
static void start(void)
{
	memset(streams, 0, sizeof(streams));
	for (int r = 0; r < S2I_ROLES; ++r) {
		streams[r].source = 255;
		link_now[r] = link_count[r] = 0;
	}
	links_dropped = 0;
	diag_due = diag_batched = 0;
	struct message m;
	while (k_msgq_get(&frames, &m, K_NO_WAIT) == 0) {}
	batch_len = batch_messages = 0;
	tail_waiting = false;
	client = 7;
	tcp_registered = true;
	wire_len = wire_read = 0;
	n_seen = 0;
	stall_next = 0;
	take_only = 0;
}

static int frame(uint16_t seq)
{
	struct s2i_targets t = {.source = 0, .seq = seq, .frame = seq, .n = 0};
	uint8_t buf[S2I_TARGETS_MAX_LEN];
	size_t len = s2i_targets_encode(&t, buf, sizeof(buf));
	assert(len > 0);
	return s2i_transport_ble_targets(buf, len);
}

static void round_trip(void)
{
	take_queued();
	flush_tcp();
	host_now_ms += 20;
}

static void rounds(int n) { while (n--) { round_trip(); } }

/* the epoch of the last diagnostics for the radar before seen[i], or -1 */
static long epoch_before(int i)
{
	for (int j = i - 1; j >= 0; --j) {
		if (seen[j].kind == BLE_DIAGNOSTICS && seen[j].role == 0) { return (long)seen[j].epoch; }
	}
	return -1;
}

static void connect_radar(void)
{
	assert(s2i_transport_ble_link(0, 1, 23) == 0);
	assert(s2i_transport_ble_link(0, 2, 247) == 0);
}

#define CHECK(c) do { if (!(c)) { printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #c); exit(1); } } while (0)

/* ---- the tests ---- */

/* A link event said ahead of the link's first frame, in one batch. */
static void test_a_new_link_is_said_ahead_of_its_first_frame(void)
{
	start();
	connect_radar();
	frame(1);
	frame(2);
	rounds(2);
	CHECK(n_seen >= 3);
	int first = -1;
	for (int i = 0; i < n_seen; ++i) { if (seen[i].kind == TARGETS) { first = i; break; } }
	CHECK(first > 0 && seen[first - 1].kind == BLE_DIAGNOSTICS && seen[first - 1].epoch == 1);
	puts("PASS test_a_new_link_is_said_ahead_of_its_first_frame");
}

/* review P2S: the queue full of the old link's frames; disconnected, connecting and subscribed all dropped;
 * then the new link's frames. Every old frame goes under the old count, and the first new one has the new count
 * said ahead of it. */
static void test_three_link_events_dropped_behind_old_frames(void)
{
	start();
	connect_radar();
	frame(1);
	rounds(2);
	CHECK(streams[0].epoch == 1);
	uint16_t seq = 2;
	while (k_msgq_num_used_get(&frames) < QUEUE_CAP) { CHECK(frame(seq++) == 0); }
	uint16_t last_old = seq - 1;
	CHECK(s2i_transport_ble_link(0, 0, 0) == -ENOSPC);
	CHECK(s2i_transport_ble_link(0, 1, 23) == -ENOSPC);
	CHECK(s2i_transport_ble_link(0, 2, 247) == -ENOSPC);
	round_trip();   /* 16 old frames off the queue */
	for (uint16_t s = 1; s <= 8; ++s) { CHECK(frame(1000 + s) == 0); }   /* the new link's, behind the old */
	rounds(6);
	int old_frames = 0, new_frames = 0;
	for (int i = 0; i < n_seen; ++i) {
		if (seen[i].kind != TARGETS) { continue; }
		if (seen[i].seq <= last_old) {
			old_frames++;
			CHECK(epoch_before(i) == 1);
		} else {
			new_frames++;
			CHECK(epoch_before(i) == 2);
			if (seen[i].seq == 1001) {
				CHECK(seen[i - 1].kind == BLE_DIAGNOSTICS && seen[i - 1].epoch == 2 && seen[i - 1].link == 2);
			}
		}
	}
	CHECK(old_frames == last_old && new_frames == 8);
	CHECK(streams[0].epoch == 2 && streams[0].link == 2 && streams[0].mtu == 247);
	puts("PASS test_three_link_events_dropped_behind_old_frames");
}

/* The same events dropped, and nothing more from the link: once the old frames have gone, its numbers as they are
 * now, under the new count. */
static void test_a_dropped_disconnect_is_said_once_the_queue_is_through(void)
{
	start();
	connect_radar();
	frame(1);
	rounds(2);
	uint16_t seq = 2;
	while (k_msgq_num_used_get(&frames) < QUEUE_CAP) { CHECK(frame(seq++) == 0); }
	CHECK(s2i_transport_ble_link(0, 0, 0) == -ENOSPC);
	round_trip();
	CHECK(streams[0].link == 2);   /* old frames still queued: not yet */
	rounds(3);
	CHECK(k_msgq_num_used_get(&frames) == 0);
	CHECK(streams[0].link == 0 && streams[0].epoch == 1);
	CHECK(diag_due & BIT(0));   /* said with the once-a-second numbers, or ahead of the link's next frame */
	/* connecting and subscribed dropped too, a moment later: the new count, with nothing sent on it yet */
	while (k_msgq_num_used_get(&frames) < QUEUE_CAP) { CHECK(s2i_transport_status((const uint8_t *)"x", 1) == 0); }
	CHECK(s2i_transport_ble_link(0, 1, 23) == -ENOSPC);
	CHECK(s2i_transport_ble_link(0, 2, 185) == -ENOSPC);
	rounds(4);
	CHECK(streams[0].link == 2 && streams[0].epoch == 2 && streams[0].mtu == 185);
	CHECK(diag_due & BIT(0));
	int before = n_seen;
	CHECK(frame(1) == 0);
	rounds(1);
	CHECK(n_seen == before + 2 && seen[before].kind == BLE_DIAGNOSTICS && seen[before].epoch == 2 &&
	      seen[before].link == 2 && seen[before + 1].kind == TARGETS);
	puts("PASS test_a_dropped_disconnect_is_said_once_the_queue_is_through");
}

/* review P2R: a batch with the new link's numbers in it dropped whole (EAGAIN); they are said again ahead of
 * the next frame. And cut off part way: what went whole stays, the rest goes on. */
static void test_numbers_in_a_batch_dropped_or_cut_are_said_again(void)
{
	start();
	connect_radar();
	frame(1);
	take_queued();
	stall_next = 1;
	flush_tcp();
	CHECK(n_seen == 0 && client == 7);
	frame(2);
	rounds(1);
	CHECK(n_seen == 2 && seen[0].kind == BLE_DIAGNOSTICS && seen[0].epoch == 1 && seen[1].kind == TARGETS && seen[1].seq == 2);

	start();
	connect_radar();
	frame(1);
	take_queued();
	take_only = LAN_HEADER + DIAG_LEN;   /* the numbers go, the frame waits */
	flush_tcp();
	CHECK(n_seen == 1 && seen[0].kind == BLE_DIAGNOSTICS && tail_waiting);
	rounds(1);
	CHECK(n_seen == 2 && seen[1].kind == TARGETS && seen[1].seq == 1 && !tail_waiting);
	puts("PASS test_numbers_in_a_batch_dropped_or_cut_are_said_again");
}

/* Another role's link counts on its own. */
static void test_each_link_has_its_own_count(void)
{
	start();
	connect_radar();
	CHECK(s2i_transport_ble_link(1, 1, 23) == 0);
	CHECK(s2i_transport_ble_link(1, 2, 247) == 0);
	CHECK(s2i_transport_ble_link(1, 0, 0) == 0);
	CHECK(s2i_transport_ble_link(1, 1, 23) == 0);
	rounds(2);
	CHECK(streams[0].epoch == 1 && streams[1].epoch == 2);
	puts("PASS test_each_link_has_its_own_count");
}

/* Review P2T: a batch with a link's numbers taken whole by a receiver that was then lost; the next receiver's first
 * frame of that link has the numbers ahead of it. */
static void test_a_new_session_is_told_each_links_numbers_again(void)
{
	start();
	connect_radar();
	frame(1);
	rounds(1);
	CHECK(n_seen == 2 && seen[0].kind == BLE_DIAGNOSTICS && !(diag_due & BIT(0)));
	close_client();   /* the receiver gone before it read them */
	client = 8;
	uint8_t hello[LAN_HEADER] = {'S', '2', 'I', 'G', 1, HELLO};
	process_input(hello, sizeof(hello), NULL);
	CHECK(tcp_registered);
	int before = n_seen;
	frame(2);
	rounds(1);
	int first = -1;
	for (int i = before; i < n_seen; ++i) { if (seen[i].kind == TARGETS) { first = i; break; } }
	CHECK(first > before && seen[first - 1].kind == BLE_DIAGNOSTICS && seen[first - 1].role == 0 && seen[first - 1].epoch == 1);
	/* the same session's HELLO every 10 s does not say them again */
	before = n_seen;
	process_input(hello, sizeof(hello), NULL);
	frame(3);
	rounds(1);
	for (int i = before; i < n_seen; ++i) { CHECK(seen[i].kind != BLE_DIAGNOSTICS || seen[i].role != 0); }
	puts("PASS test_a_new_session_is_told_each_links_numbers_again");
}

/* B-001: a batch nearly full, cut part way into a message's header; nothing joins it while the rest waits, and the rest
 * goes whole when the link takes it. */
static void test_a_batch_cut_inside_a_header_goes_on_whole(void)
{
	start();
	connect_radar();
	for (uint16_t s = 1; s <= 12; ++s) { CHECK(frame(s) == 0); }
	take_queued();   /* the numbers and up to 12 frames in the batch */
	size_t in_batch = batch_len;
	CHECK(in_batch > 3 * (LAN_HEADER + 9));
	take_only = LAN_HEADER + DIAG_LEN + 5;   /* inside the next message's header */
	flush_tcp();
	CHECK(tail_waiting);
	uint8_t extra[4] = {0};
	CHECK(!send_packet(HEALTH, extra, sizeof(extra)));   /* refused while the rest waits */
	rounds(2);
	CHECK(!tail_waiting && wire_read == wire_len);   /* every message whole */
	int frames = 0;
	for (int i = 0; i < n_seen; ++i) { frames += seen[i].kind == TARGETS; }
	CHECK(frames == 12 && seen[0].kind == BLE_DIAGNOSTICS);
	puts("PASS test_a_batch_cut_inside_a_header_goes_on_whole");
}

int main(int argc, char **argv)
{
	host_verbose = argc > 1;
	test_a_new_link_is_said_ahead_of_its_first_frame();
	test_three_link_events_dropped_behind_old_frames();
	test_a_dropped_disconnect_is_said_once_the_queue_is_through();
	test_numbers_in_a_batch_dropped_or_cut_are_said_again();
	test_each_link_has_its_own_count();
	test_a_new_session_is_told_each_links_numbers_again();
	test_a_batch_cut_inside_a_header_goes_on_whole();
	return 0;
}
