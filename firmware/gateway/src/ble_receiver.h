#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
/* The Hub's switch for the radar (from 0.3.21, B-040): off, the radar node's targets are let go and it stops its radar;
 * on, they are asked for again. The control thread applies it, at once and at each connection. keep: written to
 * flash, so a restart starts as switched. Returns whether it changed. */
int s2i_ble_radar_power(bool on, bool keep);
/* What the Hub asked for, and whether the radar's targets are subscribed now (it is measuring). */
void s2i_ble_radar_state(bool *wanted, bool *measuring);
int s2i_ble_receiver_start(void);
void s2i_ble_receiver_follow_radar(void);
/* A light command from the Hub, for the light node. Copies it; the control thread writes it. Returns 0 or -ENOBUFS. */
int s2i_ble_light_command(const uint8_t *data, size_t len);
/* Which node of a role this gateway may connect to, from the Hub: any (mode 0), only those in addrs (1), or any but
 * those in addrs (2). addrs holds count addresses of 7 bytes each: the type, then the address with its last byte first,
 * as bt_addr_le_t keeps it. A node already connected that the new rule leaves out is let go. Kept until the next one, or
 * a restart. Returns 0, -EINVAL, or -ENOBUFS when the rule is kept but the node connected could not be checked yet. */
#define S2I_BIND_ANY 0
#define S2I_BIND_ONLY 1
#define S2I_BIND_EXCEPT 2
#define S2I_BIND_MAX 4
int s2i_ble_bind(uint8_t role, uint8_t mode, const uint8_t *addrs, uint8_t count);
/* Node roles: 0 radar, 1 light, 2 the speaker's audio node (from 11/21). */
#define S2I_ROLE_RADAR 0
#define S2I_ROLE_LIGHT 1
#define S2I_ROLE_AUDIO 2
#define S2I_ROLES 3
/* An audio frame from the Hub for the speaker node (s2i_ble.h), copied and written without response by a thread of
 * its own. Returns 0, -EINVAL, or -ENOBUFS when its queue is full and the frame is dropped. */
int s2i_ble_audio_write(const uint8_t *data, size_t len);
