// Whether a state the Hub pushed is live, so the page may show it as the room now (B-014). Kept apart from the page so
// that it can be tried with made-up times. `now` is the page's own steady clock (performance.now), `t` the Hub's time in
// the state (its steady wall_ms): the two run at one rate, so how far apart they are says how late a state came.
//
// A new connection's first state is live: nothing can have queued behind it. After that a state is live while it comes
// no more than STATE_STALE_MS later than the best seen on this connection. Once states stop being live (the Hub stalled,
// or they pile up behind), the page asks the Hub for its state as it is now (/api/state), and a pushed state is live
// again only if it is no older than that answer and comes within RECOVER_LAG_MS of when it should. Given up on (no
// answer, or the stream not catching up within RECOVER_WINDOW_MS) FRESH_TRIES times, the page starts a new connection.
// The page's timer calls tick() each second, so all this goes on when nothing comes at all; and an answer's age counts
// from when it was asked for, so a slow answer does not hide how late the stream is.
// Codex's reviews 6 to 10: queued states, a request that hung, a stream that stayed 20 s behind, a connection that went
// silent, and a slow answer were each shown live or never left.

export const STATE_STALE_MS = 5000;
export const RECOVER_LAG_MS = 2000;
export const RECOVER_WINDOW_MS = 4000;
export const FRESH_TRIES = 2;

export class LiveGate {
  constructor() {
    this.round = 0;
    this.opened(0);
  }

  // A new connection: its first state will be live.
  opened(now) {
    this.openedAt = now;
    this.first = true;
    this.stale = true;
    this.offset = null;    // the least now - t seen on this connection: how late a state that came at once comes
    this.freshT = null;    // the Hub's time in its answer to /api/state, after a stall
    this.freshAt = null;   // when that answer came, by the page's clock
    this.failed = 0;
    this.round += 1;
  }

  // States have stopped being live. Only the first call of a stall starts it: an answer asked for before it is of no use.
  stalled() {
    if (this.stale) return;
    this.stale = true;
    this.freshT = null;
    this.round += 1;
  }

  // A pushed state. Returns {live, recovered, ask, restart}: whether to show it, whether it ends a stall, whether to
  // ask the Hub for its state now, and whether to start a new connection.
  state(t, now) {
    if (this.first) {
      this.first = false;
      this.stale = false;
      this.offset = now - t;
      return {live: true, recovered: true};
    }
    if (!this.stale) {
      this.offset = Math.min(this.offset, now - t);
      if (now - t - this.offset <= STATE_STALE_MS) return {live: true};
      this.stalled();   // far behind: the Hub's states are piling up somewhere
      return {live: false, ask: true};
    }
    if (this.freshT === null) return {live: false, ask: true};
    const behind = (now - this.freshAt) - (t - this.freshT);
    if (t >= this.freshT && behind <= RECOVER_LAG_MS) {
      this.stale = false;
      this.offset = this.freshAt - this.freshT;
      this.freshT = null;
      this.failed = 0;
      return {live: true, recovered: true};
    }
    if (now - this.freshAt > RECOVER_WINDOW_MS) return this.gaveUp(this.round);   // the stream has not caught up
    return {live: false};
  }

  // The Hub's answer to /api/state, for the round it was asked in. askedAt: when it was asked for, the earliest it can
  // have been made, so the stream is judged against the answer's oldest possible time.
  answered(t, askedAt, round) {
    if (round !== this.round || !this.stale || typeof t !== 'number') return;
    this.freshT = t;
    this.freshAt = askedAt;
  }

  // Each second, whatever comes or does not: a stall asks, an answer the stream has not caught up with runs out, and a
  // connection that has brought no state at all in STATE_STALE_MS + RECOVER_WINDOW_MS is started again.
  tick(now) {
    if (this.first) {
      return now - this.openedAt > STATE_STALE_MS + RECOVER_WINDOW_MS ? {restart: true} : {};
    }
    if (!this.stale) return {};
    if (this.freshT === null) return {ask: true};
    if (now - this.freshAt > RECOVER_WINDOW_MS) return this.gaveUp(this.round);
    return {};
  }

  // An ask of this round came to nothing (no answer in time, or the stream did not catch up after one).
  gaveUp(round) {
    if (round !== this.round) return {live: false};
    this.freshT = null;
    this.failed += 1;
    if (this.failed >= FRESH_TRIES) {
      this.failed = 0;
      return {live: false, restart: true};
    }
    return {live: false, ask: true};
  }
}
