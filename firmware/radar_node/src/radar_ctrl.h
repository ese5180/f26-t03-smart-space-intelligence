/*
 * Radar control over the XIAO UART (D6 = TX to J8-7, D7 = RX from J8-5).
 *
 * A dedicated thread owns the UART: it brings the radar CLI to a known rate,
 * sends the configuration, then frames and parses the streamed output.
 */

#ifndef RADAR_CTRL_H_
#define RADAR_CTRL_H_

#include <stdint.h>

#include "s2i_ble.h"
#include "ti_frame.h"

enum radar_state {
	RADAR_IDLE = 0,
	RADAR_CONFIGURING = 1,
	RADAR_STREAMING = 2,
	RADAR_ERROR = 3,
	/* Not known to be stopped: from start until a stop has been seen to quiet the radar, and when a stop could not be
	 * shown to. A XIAO that restarted with the radar still sending, or whose UART never started, said idle (Codex's
	 * review 8, B-040). */
	RADAR_UNKNOWN = 0xFF,
};

struct radar_stats {
	uint8_t state;          /* enum radar_state */
	uint32_t rx_frames;
	uint32_t parse_errors;
	uint32_t uart_errors;
	uint32_t range_errors;
	uint32_t resync_bytes;
	uint32_t baud;
	uint32_t rx_bytes;      /* raw UART bytes received, for wiring checks */
	uint32_t ring_overflows; /* radar thread fell behind the UART */
	uint32_t rx_stopped;    /* UART framing/overrun/break errors */
	uint32_t baud_reg;      /* UARTE BAUDRATE register as programmed */
};

/* Called from the radar thread for every parsed frame. */
typedef void (*radar_targets_cb)(const struct ti_targets *targets);

int radar_ctrl_init(radar_targets_cb cb);

/* Requests are handled asynchronously by the radar thread. */
void radar_ctrl_start(void);
void radar_ctrl_stop(void);

void radar_ctrl_get_stats(struct radar_stats *stats);

/* Whether the radar thread is going: waiting for someone to want the radar, or moving on within RADAR_HUNG_MS. The
 * watchdog is fed only then (B-016). */
bool radar_ctrl_alive(void);

/* The most points in one frame since the count last started, which start_again starts again: the once-a-second
 * status does, a read of the characteristic does not (review C6-20, B-142: a read left the next second's peak short). */
uint16_t radar_ctrl_take_points_peak(bool start_again);

/* The radar's own longest processing between frames and sending of a frame since they last started, in us. */
void radar_ctrl_take_timing(uint32_t *processing_us, uint32_t *sending_us, bool start_again);

#define RADAR_PROFILE (IS_ENABLED(CONFIG_S2I_RADAR_NEAR) ? S2I_PROFILE_NEAR_TALL : \
		       IS_ENABLED(CONFIG_S2I_RADAR_TALL) ? S2I_PROFILE_FINE_TALL : \
		       IS_ENABLED(CONFIG_S2I_RADAR_FINE) ? S2I_PROFILE_FINE : S2I_PROFILE_STANDARD)

#endif /* RADAR_CTRL_H_ */
