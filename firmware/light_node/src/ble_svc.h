/*
 * The light node's GATT service: commands written by the gateway, ACKs
 * notified back. A write only queues the command, so the Bluetooth thread
 * never waits on the strip.
 */

#ifndef LIGHT_BLE_SVC_H_
#define LIGHT_BLE_SVC_H_

#include <stdbool.h>
#include <stdint.h>
#include <zephyr/kernel.h>

#include "s2i_ble.h"

/* One write, a 7-byte steady command or a 13-byte effect, decoded as an effect, or why it could not be. */
struct light_write {
	struct s2i_light_effect_command cmd;
	enum s2i_light_result result;
};

struct light_link_stats {
	uint32_t writes;       /* commands written by the central */
	uint32_t refused;      /* queue full: answered BUSY at once */
	uint32_t ack_failures; /* ACK not sent: no link, not subscribed, or no buffer */
	bool connected;
	bool acks_on;
};

int ble_svc_init(void);

/* The next write, waiting up to timeout. Returns 0 or -EAGAIN. */
int ble_svc_next(struct light_write *write, k_timeout_t timeout);

/* Notifies seq and result to the central. Returns 0 or a negative errno. */
int ble_svc_ack(uint16_t seq, enum s2i_light_result result);

void ble_svc_stats(struct light_link_stats *stats);

#endif /* LIGHT_BLE_SVC_H_ */
