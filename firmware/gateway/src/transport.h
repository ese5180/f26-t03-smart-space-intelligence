#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Callbacks may only copy into the bounded queue. Parsing and I/O run elsewhere. */
int s2i_transport_start(void);
void s2i_transport_network_state(int ready);
/* Whether a Hub has read this gateway's version and said to keep it (KEEP_IMAGE): a trial image keeps itself only
 * then (main.c, B-057). */
bool s2i_transport_keep_asked(void);
/* Whether a Hub's TCP session sent this gateway anything, or connected, within the last within_ms: the network
 * working whatever the router's pings say (services.c router check, B-172). Any thread. */
bool s2i_transport_hub_heard(uint32_t within_ms);
int s2i_transport_targets(const uint8_t *data, size_t len);
int s2i_transport_status(const uint8_t *data, size_t len);
/* role 0=radar, 1=light, 2=audio. link 0=disconnected, 1=connecting, 2=subscribed. */
int s2i_transport_ble_link(uint8_t role, uint8_t link, uint16_t mtu);
int s2i_transport_ble_targets(const uint8_t *data, size_t len);
int s2i_transport_ble_status(const uint8_t *data, size_t len);
int s2i_transport_ble_ack(const uint8_t *data, size_t len);
/* The gateway's own answer to a light command it could not pass on, in the node's ACK format. */
int s2i_transport_light_result(uint16_t seq, uint8_t result);
int s2i_transport_ble_points(const uint8_t *data, size_t len);
/* A frame from the speaker node, for the Hub as it is. Like points it gives way when the queue is half full: the radar
 * comes first. */
int s2i_transport_ble_audio(const uint8_t *data, size_t len);
/* While held, points are dropped and only targets go to the Hub. */
void s2i_transport_points_hold(bool hold);
/* A Memfault heartbeat has been taken: the room metrics start again. */
void s2i_transport_heartbeat_done(void);
/* The node of a role now connected and subscribed, as 7 bytes (the type, then the address, last byte first), or NULL
 * when it has gone. The Hub hears it in the gateway's IDENTITY, which names every board by itself. */
void s2i_transport_ble_peer(uint8_t role, const uint8_t *addr);
