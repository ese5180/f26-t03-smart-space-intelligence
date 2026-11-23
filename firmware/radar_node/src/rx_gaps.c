#include "rx_gaps.h"

#include <string.h>
#include <zephyr/sys/util.h>

/* after (or at) b in the count, which wraps */
static bool at_or_after(uint32_t a, uint32_t b)
{
	return (int32_t)(a - b) >= 0;
}

void rx_gaps_reset(struct rx_gaps *g)
{
	k_spinlock_key_t key = k_spin_lock(&g->lock);

	g->got = g->put;
	g->told = false;
	g->stopping = false;
	k_spin_unlock(&g->lock, key);
}

static void add(struct rx_gaps *g, uint32_t from, uint32_t to)
{
	uint32_t queued = g->put - g->got;

	if (queued > 0) {
		struct rx_gap *last = &g->q[(g->put - 1) % RX_GAPS];

		if (at_or_after(last->to, from)) {
			/* nothing came between: the same loss again, or one running on from it, or over it from before */
			if (at_or_after(to, last->to)) {
				last->to = to;
			}
			if (!at_or_after(from, last->from)) {
				last->from = from;
			}
			return;
		}
		if (queued >= RX_GAPS) {
			last->to = to;
			g->merged++;
			return;
		}
	}
	g->q[g->put % RX_GAPS] = (struct rx_gap){from, to};
	g->put++;
}

void rx_gaps_lost(struct rx_gaps *g, uint32_t from, uint32_t to)
{
	k_spinlock_key_t key = k_spin_lock(&g->lock);

	/* in what a stopped reception still hands over: let go with all of it when it ends, from where it stopped. Kept
	 * apart, its later start was all the stop's stretch kept (Codex's review 21B) */
	if (!(g->stopping && at_or_after(from, g->stop_from))) {
		add(g, from, to);
	}
	k_spin_unlock(&g->lock, key);
}

void rx_gaps_stopped(struct rx_gaps *g, uint32_t at, int64_t now_ms)
{
	k_spinlock_key_t key = k_spin_lock(&g->lock);

	if (!g->stopping) {   /* a second error before it ended: from the first */
		g->stopping = true;
		g->stop_from = at;
		g->stop_ms = now_ms;
	}
	k_spin_unlock(&g->lock, key);
}

static void end_stop(struct rx_gaps *g, uint32_t at)
{
	if (g->stopping) {
		g->stopping = false;
		add(g, g->stop_from, at);
	}
}

void rx_gaps_disabled(struct rx_gaps *g, uint32_t at)
{
	k_spinlock_key_t key = k_spin_lock(&g->lock);

	if (g->stopping) {
		end_stop(g, at);
	} else {
		/* a reception ended with no error: its last buffer full and no next one, or asked to. What the radar sends
		 * until the next begins is lost, so what comes then does not run on from this (Codex's review 22B) */
		add(g, at, at);
	}
	k_spin_unlock(&g->lock, key);
}

uint32_t rx_gaps_readable(struct rx_gaps *g, uint32_t out, uint32_t want, uint32_t in)
{
	k_spinlock_key_t key = k_spin_lock(&g->lock);

	/* only what was in the ring when in was read: a stop reported after it, and what followed it, may be in there by
	 * the time the bytes are taken (Codex's review 21B) */
	want = MIN(want, at_or_after(in, out) ? in - out : 0);
	if (g->stopping) {
		uint32_t room = at_or_after(g->stop_from, out) ? g->stop_from - out : 0;

		want = MIN(want, room);
	}
	k_spin_unlock(&g->lock, key);
	return want;
}

bool rx_gaps_stop_overdue(struct rx_gaps *g, int64_t now_ms)
{
	k_spinlock_key_t key = k_spin_lock(&g->lock);
	bool overdue = g->stopping && now_ms - g->stop_ms >= RX_STOP_SETTLE_MS;

	k_spin_unlock(&g->lock, key);
	return overdue;
}

void rx_gaps_feed(struct rx_gaps *g, struct ti_framer *f, const uint8_t *data, uint32_t n, uint32_t start,
		  ti_frame_cb cb, void *user)
{
	for (uint32_t at = 0; at < n;) {
		uint32_t here = start + at;
		struct rx_gap gap = {0, 0};   /* read only with have */
		bool have;
		k_spinlock_key_t key = k_spin_lock(&g->lock);

		have = g->got != g->put;
		if (have) {
			gap = g->q[g->got % RX_GAPS];
			if (at_or_after(here, gap.from) && at_or_after(here, gap.to)) {
				/* past it, its bytes let go: told of it first if it had none */
				if (!g->told) {
					g->told = true;
					k_spin_unlock(&g->lock, key);
					ti_framer_gap(f, cb, user);
					continue;
				}
				g->got++;
				g->told = false;
				k_spin_unlock(&g->lock, key);
				continue;
			}
		}
		k_spin_unlock(&g->lock, key);
		if (have && at_or_after(here, gap.from)) {
			if (!g->told) {
				g->told = true;   /* the radar thread's alone */
				ti_framer_gap(f, cb, user);
			}
			at += MIN(n - at, gap.to - here);   /* bytes that may be wrong, let go */
			continue;
		}
		uint32_t take = have ? MIN(n - at, gap.from - here) : n - at;

		ti_framer_feed(f, data + at, take, cb, user);
		at += take;
	}
}
