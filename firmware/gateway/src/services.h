#pragma once

/* Wi-Fi, Memfault reports and releases, and the SMP peripheral. */
int s2i_services_start(void);
/* Send what Memfault has queued within seconds, such as an alert's trace event. It does not close a heartbeat or check
 * for a release, and alerts close together share one upload. */
void s2i_services_upload_soon(void);
/* Whether Memfault may install a newer release by itself: the Hub's switch, kept in flash, off until a Hub turns it on.
 * A release deployed on Memfault went in round the Hub's checks and its list of withdrawn releases (B-058; the user,
 * 11/25: a switch in the Hub, as for automatic updates). */
bool s2i_cloud_updates_allowed(void);
void s2i_cloud_updates_set(bool allow);
