#pragma once
#include <stddef.h>
#include <stdint.h>
int s2i_ble_receiver_start(void);
void s2i_ble_receiver_follow_radar(void);
/* A light command from the Hub, for the light node. Copies it; the control thread writes it. Returns 0 or -ENOBUFS. */
int s2i_ble_light_command(const uint8_t *data, size_t len);
