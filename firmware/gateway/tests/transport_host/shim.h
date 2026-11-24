/* Just enough of Zephyr, its sockets and Memfault to build the gateway's transport.c on the host with gcc. */
#pragma once
#include <assert.h>
#include <errno.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>

/* util */
#define BIT(n) (1UL << (n))
#define BIT_MASK(n) (BIT(n) - 1UL)
#ifndef MAX
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#endif
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define ARG_UNUSED(x) (void)(x)
#define BUILD_ASSERT(c, ...) _Static_assert(c, "" __VA_ARGS__)
#define __packed __attribute__((packed))
static inline size_t bin2hex(const uint8_t *buf, size_t buflen, char *hex, size_t hexlen)
{
	static const char digits[] = "0123456789abcdef";
	size_t i;
	for (i = 0; i < buflen && 2 * i + 2 < hexlen; ++i) {
		hex[2 * i] = digits[buf[i] >> 4];
		hex[2 * i + 1] = digits[buf[i] & 15];
	}
	hex[2 * i] = 0;
	return 2 * i;
}

/* byte order */
static inline void sys_put_le16(uint16_t v, uint8_t *p) { p[0] = v; p[1] = v >> 8; }
static inline void sys_put_le32(uint32_t v, uint8_t *p) { sys_put_le16(v, p); sys_put_le16(v >> 16, p + 2); }
static inline uint16_t sys_get_le16(const uint8_t *p) { return p[0] | (p[1] << 8); }
static inline uint32_t sys_get_le32(const uint8_t *p) { return sys_get_le16(p) | ((uint32_t)sys_get_le16(p + 2) << 16); }
static inline void sys_put_be16(uint16_t v, uint8_t *p) { p[0] = v >> 8; p[1] = v; }
static inline void sys_put_be32(uint32_t v, uint8_t *p) { sys_put_be16(v >> 16, p); sys_put_be16(v, p + 2); }
static inline uint16_t sys_get_be16(const uint8_t *p) { return (p[0] << 8) | p[1]; }
static inline uint32_t sys_get_be32(const uint8_t *p) { return ((uint32_t)sys_get_be16(p) << 16) | sys_get_be16(p + 2); }

/* atomics: one thread here, so plain */
typedef long atomic_t;
typedef long atomic_val_t;
#define ATOMIC_INIT(x) (x)
static inline atomic_val_t atomic_get(const atomic_t *p) { return *p; }
static inline atomic_val_t atomic_set(atomic_t *p, atomic_val_t v) { atomic_val_t o = *p; *p = v; return o; }
static inline atomic_val_t atomic_inc(atomic_t *p) { return (*p)++; }
static inline atomic_val_t atomic_clear(atomic_t *p) { return atomic_set(p, 0); }
static inline atomic_val_t atomic_or(atomic_t *p, atomic_val_t v) { atomic_val_t o = *p; *p |= v; return o; }
static inline bool atomic_cas(atomic_t *p, atomic_val_t old, atomic_val_t v)
{
	if (*p != old) { return false; }
	*p = v;
	return true;
}

/* logging */
extern int host_verbose;
static inline void host_log(const char *level, const char *fmt, ...)
{
	if (!host_verbose) { return; }
	va_list ap;
	va_start(ap, fmt);
	fprintf(stderr, "%s ", level);
	vfprintf(stderr, fmt, ap);
	fputc('\n', stderr);
	va_end(ap);
}
#define LOG_MODULE_REGISTER(...) extern int host_log_module
#define LOG_INF(...) host_log("INF", __VA_ARGS__)
#define LOG_WRN(...) host_log("WRN", __VA_ARGS__)
#define LOG_ERR(...) host_log("ERR", __VA_ARGS__)
#define LOG_DBG(...) host_log("DBG", __VA_ARGS__)

/* kernel */
extern int64_t host_now_ms;
static inline int64_t k_uptime_get(void) { return host_now_ms; }
typedef int k_timeout_t;
#define K_NO_WAIT 0
struct k_msgq {
	size_t size, cap, head, used;
	uint8_t *buf;
};
#define K_MSGQ_DEFINE(name, sz, cap_, align)                                                   \
	static uint8_t name##_buf[(sz) * (cap_)];                                              \
	static struct k_msgq name = {(sz), (cap_), 0, 0, name##_buf}
static inline int k_msgq_put(struct k_msgq *q, const void *m, k_timeout_t t)
{
	(void)t;
	if (q->used == q->cap) { return -ENOMSG; }
	memcpy(q->buf + ((q->head + q->used) % q->cap) * q->size, m, q->size);
	q->used++;
	return 0;
}
static inline int k_msgq_get(struct k_msgq *q, void *m, k_timeout_t t)
{
	(void)t;
	if (q->used == 0) { return -ENOMSG; }
	memcpy(m, q->buf + q->head * q->size, q->size);
	q->head = (q->head + 1) % q->cap;
	q->used--;
	return 0;
}
static inline uint32_t k_msgq_num_used_get(struct k_msgq *q) { return (uint32_t)q->used; }
struct k_thread { int unused; };
#define K_THREAD_STACK_DEFINE(name, size) static char name[size]
#define K_THREAD_STACK_SIZEOF(s) sizeof(s)
#define k_thread_create(...) ((void)0)
#define k_thread_name_set(...) ((void)0)
struct k_spinlock { int unused; };
typedef int k_spinlock_key_t;
static inline k_spinlock_key_t k_spin_lock(struct k_spinlock *l) { (void)l; return 0; }
static inline void k_spin_unlock(struct k_spinlock *l, k_spinlock_key_t k) { (void)l; (void)k; }
typedef struct { uint64_t execution_cycles, total_cycles, idle_cycles; } k_thread_runtime_stats_t;
static inline int k_thread_runtime_stats_all_get(k_thread_runtime_stats_t *s) { (void)s; return 0; }
static inline uint32_t sys_rand32_get(void) { return 0x5a5a1234; }

/* sockets: the test makes them */
struct zsock_pollfd { int fd; short events, revents; };
#define ZSOCK_POLLIN POLLIN
#define ZSOCK_POLLERR POLLERR
#define ZSOCK_POLLHUP POLLHUP
#define ZSOCK_POLLNVAL POLLNVAL
int zsock_socket(int family, int type, int proto);
int zsock_bind(int sock, const struct sockaddr *addr, socklen_t len);
int zsock_listen(int sock, int backlog);
int zsock_accept(int sock, struct sockaddr *addr, socklen_t *len);
int zsock_setsockopt(int sock, int level, int name, const void *value, socklen_t len);
int zsock_close(int sock);
int zsock_send(int sock, const void *data, size_t len, int flags);
int zsock_sendto(int sock, const void *data, size_t len, int flags, const struct sockaddr *to, socklen_t tolen);
int zsock_recv(int sock, void *data, size_t len, int flags);
int zsock_recvfrom(int sock, void *data, size_t len, int flags, struct sockaddr *from, socklen_t *fromlen);
int zsock_poll(struct zsock_pollfd *fds, int n, int timeout);

/* shell */
struct shell { int unused; };
#define shell_print(...) ((void)0)
#define SHELL_CMD_REGISTER(...) extern int host_shell_cmd
#define SHELL_CMD_ARG_REGISTER(...) extern int host_shell_cmd

/* flash, MCUboot, Bluetooth */
struct flash_area { long fa_off; size_t fa_size; };
#define PARTITION_ID(x) 0
static inline int flash_area_open(int id, const struct flash_area **fa) { (void)id; (void)fa; return -ENOENT; }
static inline int flash_area_read(const struct flash_area *fa, long off, void *dst, size_t len)
{ (void)fa; (void)off; (void)dst; (void)len; return -EIO; }
static inline void flash_area_close(const struct flash_area *fa) { (void)fa; }
static inline bool boot_is_img_confirmed(void) { return true; }
#define CONFIG_BT_ID_MAX 1
#define BT_ID_DEFAULT 0
typedef struct { uint8_t type; struct { uint8_t val[6]; } a; } bt_addr_le_t;
static inline void bt_id_get(bt_addr_le_t *addrs, size_t *count) { memset(addrs, 0, sizeof(*addrs)); *count = 1; }
#define BT_UUID_128_ENCODE(a, b, c, d, e) 0

/* version */
#define APP_VERSION_MAJOR 0
#define APP_VERSION_MINOR 3
#define APP_PATCHLEVEL 21

/* Memfault */
typedef struct { uint8_t build_id[20]; } sMemfaultBuildInfo;
static inline bool memfault_build_info_read(sMemfaultBuildInfo *info) { (void)info; return false; }
typedef struct { const char *device_serial, *software_type, *software_version, *hardware_version; } sMemfaultDeviceInfo;
static inline void memfault_platform_get_device_info(sMemfaultDeviceInfo *info) { info->device_serial = "TEST"; }
#define MEMFAULT_METRIC_ADD(...) ((void)0)
#define MEMFAULT_METRIC_SET_UNSIGNED(...) ((void)0)
#define MEMFAULT_TRACE_EVENT_WITH_STATUS(...) ((void)0)
