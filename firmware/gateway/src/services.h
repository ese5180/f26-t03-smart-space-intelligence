#pragma once

/* Wi-Fi, Memfault reports and releases, and the SMP peripheral. */
int s2i_services_start(void);
/* Whether the Wi-Fi worker has come round lately (or has not started): main.c feeds the hardware watchdog only then, so
 * a worker stuck in a driver call, and every Wi-Fi check with it, restarts the gateway (review of P3EH). */
bool s2i_services_worker_alive(void);
/* Send what Memfault has queued within seconds, such as an alert's trace event. It does not close a heartbeat or check
 * for a release, and alerts close together share one upload. */
void s2i_services_upload_soon(void);
/* Whether Memfault may install a newer release by itself: the Hub's switch, kept in flash, off until a Hub turns it on.
 * A release deployed on Memfault went in round the Hub's checks and its list of withdrawn releases (B-058; the user,
 * 11/25: a switch in the Hub, as for automatic updates). */
bool s2i_cloud_updates_allowed(void);
/* Whether flash holds what is in effect: a switch not kept yet would come back otherwise after a restart. */
bool s2i_cloud_updates_kept(void);
/* The Hub's switch, kept in flash before it is answered; switched off, a release that finishes downloading is not
 * marked to start. Returns 0 when kept, or the flash error (tried again each upload round). */
int s2i_cloud_updates_set(bool allow);
