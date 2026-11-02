/*
 * Radar node BLE peripheral: advertises the S2I radar service, starts the
 * radar when the gateway subscribes to targets, and stops it on unsubscribe
 * or disconnect.
 */

#ifndef BLE_SVC_H_
#define BLE_SVC_H_

#include "ti_frame.h"

int ble_svc_init(void);

/* Queue one parsed radar frame for the gateway; never blocks the caller. */
void ble_svc_send_targets(const struct ti_targets *targets);

/* Node counters for the status characteristic and the USB log. */
uint32_t ble_svc_drops(void);

/* Frames whose points did not all go out, for the USB log. */
uint32_t ble_svc_point_drops(void);

#endif /* BLE_SVC_H_ */
