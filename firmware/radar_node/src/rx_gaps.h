/*
 * Where the radar's UART lost bytes, for the framer to be told there (B-036).
 *
 * Positions are counts of the bytes put into the receive ring (ring_in). Each loss is a stretch of them: the framer is
 * told of a gap at its start and the bytes up to its end, which may be wrong, are let go. A full ring loses bytes that
 * never went in, so its stretch is empty. An error on the line is reported (UART_RX_STOPPED) before the driver hands
 * over what was left of that reception (UART_RX_RDY), and says nowhere which byte was lost: the stretch is all it still
 * hands over, to UART_RX_DISABLED, and nothing past where it stopped is read until then (Codex's review 20C). Only
 * the end of that reception ends it: a stop the driver leaves open has the radar thread end the reception itself
 * (rx_gaps_stop_overdue), and what comes before it ends is let go too (Codex's review 21B).
 *
 * The UART callback calls rx_gaps_lost, rx_gaps_stopped and rx_gaps_disabled; the radar thread rx_gaps_readable and
 * rx_gaps_feed. Both sides take the lock.
 */
#ifndef RX_GAPS_H_
#define RX_GAPS_H_

#include <stdbool.h>
#include <stdint.h>
#include <zephyr/spinlock.h>
#include "ti_frame.h"

#define RX_GAPS 8
#define RX_STOP_SETTLE_MS 200   /* a stop the driver has not ended by then: the radar thread ends the reception */

struct rx_gap {
	uint32_t from, to;
};

struct rx_gaps {
	struct k_spinlock lock;
	struct rx_gap q[RX_GAPS];
	uint32_t put, got;
	bool told;          /* the radar thread's: the framer has been told of the gap at got */
	bool stopping;      /* an error stopped the receiver, and what it still hands over has not ended */
	uint32_t stop_from;
	int64_t stop_ms;
	uint32_t merged;    /* losses that came with no room for them: the last gap was made to run to them */
};

void rx_gaps_reset(struct rx_gaps *g);

/* Bytes from..to of the count were lost or are not to be trusted. With no room left, the last gap runs to to: what
 * came between, which may hold whole frames, goes with it, so no loss is passed by unseen. One in what a stopped
 * reception still hands over is in the stretch its end lets go. */
void rx_gaps_lost(struct rx_gaps *g, uint32_t from, uint32_t to);

/* UART_RX_STOPPED, with at bytes put into the ring then. */
void rx_gaps_stopped(struct rx_gaps *g, uint32_t at, int64_t now_ms);

/* UART_RX_DISABLED, with at bytes put into the ring: a reception ended, so what comes after does not run on from
 * it; a stopped one's tail, handed over since the stop, ends here and is let go. */
void rx_gaps_disabled(struct rx_gaps *g, uint32_t at);

/* How many of the want bytes from out on may be taken now, in being ring_in as read just before: none put in after
 * that, which a stop reported meanwhile may cover, and none past where a reception stopped until it has ended. */
uint32_t rx_gaps_readable(struct rx_gaps *g, uint32_t out, uint32_t want, uint32_t in);

/* A reception stopped on an error, and not ended RX_STOP_SETTLE_MS later. */
bool rx_gaps_stop_overdue(struct rx_gaps *g, int64_t now_ms);

/* Feeds n bytes taken from the ring, the first of them at start of the count, to the framer: up to each gap, then the
 * gap, its bytes let go. */
void rx_gaps_feed(struct rx_gaps *g, struct ti_framer *f, const uint8_t *data, uint32_t n, uint32_t start,
		  ti_frame_cb cb, void *user);

#endif
