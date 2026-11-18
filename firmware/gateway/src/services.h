#pragma once

/* Wi-Fi, Memfault reports and releases, and the SMP peripheral. */
int s2i_services_start(void);
/* Send what Memfault has queued within seconds, such as an alert's trace event. It does not close a heartbeat or check
 * for a release, and alerts close together share one upload. */
void s2i_services_upload_soon(void);
