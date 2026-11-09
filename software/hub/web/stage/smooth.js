// Display-only smoothing of radar targets for the 3D figures. Measurements and recordings are never changed.
// Drawn raw, 10 Hz TI tracks make a figure shiver (~4 cm jitter), spin on the spot when standing (heading
// followed velocity noise above 0.12 m/s) and blink whenever a track misses one frame.

export const DISPLAY = {
  confirmFrames: 3,   // a new id is drawn only after 3 measurements (~0.3 s): one-frame blips never appear
  holdS: 1.0,         // a missing id keeps its place for 1 s (fading in the last fadeS) before it is removed
  fadeS: 0.3,
  walkOn: 0.30,       // m/s: start following the walking direction above this speed ...
  walkOff: 0.15,      // ... and stop below this one (hysteresis), so standing still never turns the figure
  turnRate: 4.0,      // rad/s, fastest turn of the drawn body
  turns: false,       // the figure turns and walks with its track. Off on 11/9: the user wants standing, sitting and lying
                      // only, so it keeps facing the radar the way it first appeared and glides without stepping
  stateHoldS: 0.6,    // a colour/state change (e.g. ghost <-> ok) must persist this long before it shows
  labelHz: 4,         // label text updates per second
  minCutoff: 1.0,     // One-Euro filter on positions: Hz at rest (0.6 left a figure 0.27 s behind its points on 11/9) ...
  beta: 1.5,          // ... raised by this per m/s of speed (less lag when walking)
  glideS: 0.08,       // render-time easing toward the filtered position between 10 Hz measurements
  radar: [0, 0],      // where the radar stands in the room (m): a new figure faces it until it walks
  handAheadM: 0.05,   // a raised hand this much nearer the radar than the body, or further, says which way someone faces
  seatSlackM: 0.8,    // someone sitting or lying stays put until their filtered place is this far off: in seven seat trials
                      // on 11/3 an arm raised, waved or reached dragged a sitter's track up to 0.60 m (90th percentile of a
                      // step), and the figure jumped. Standing up shows by the posture, not by the track leaving the seat.
                      // On the floor too: struggling there drags the track every way, and the figure spun as if walking
  seatFollowM: 0.3,   // ... or this far off for seatFollowS: on 11/9 in class people shifted in their seats, the points went
  seatFollowS: 1.2,   // and the figure stayed behind. An arm's drag passes sooner
};

// One-Euro filter (Casiez, Roussel, Vogel, CHI 2012) on a 2-D point: the cutoff grows with speed.
class OneEuro2 {
  constructor(minCutoff, beta, dCutoff = 1.0) {
    Object.assign(this, { minCutoff, beta, dCutoff, p: null, v: [0, 0], t: null });
  }
  static alpha(cutoff, dt) {
    return 1 / (1 + 1 / (2 * Math.PI * cutoff * dt));
  }
  filter(x, y, t) {
    if (this.p === null) {
      this.p = [x, y];
      this.t = t;
      return this.p;
    }
    const dt = Math.max(1e-3, t - this.t);
    this.t = t;
    const ad = OneEuro2.alpha(this.dCutoff, dt);
    this.v = [this.v[0] + ad * ((x - this.p[0]) / dt - this.v[0]), this.v[1] + ad * ((y - this.p[1]) / dt - this.v[1])];
    const a = OneEuro2.alpha(this.minCutoff + this.beta * Math.hypot(...this.v), dt);
    this.p = [this.p[0] + a * (x - this.p[0]), this.p[1] + a * (y - this.p[1])];
    return this.p;
  }
}

const wrap = (a) => Math.atan2(Math.sin(a), Math.cos(a));

class TrackView {
  constructor(id, o) {
    Object.assign(this, {
      id, o, hits: 0, firstT: null, lastT: null, filt: new OneEuro2(o.minCutoff, o.beta),
      fx: 0, fy: 0, vx: 0, vy: 0, speed: 0, walking: false, backward: false, seat: null, offSince: null,
      x: null, y: null, yaw: 0, targetYaw: 0, amp: 0, phase: 0,
      state: undefined, pending: undefined, pendingSince: 0, labelT: -1e9, confirmedT: null,
    });
  }

  measure(k, t, state) {
    let [fx, fy] = this.filt.filter(k.x, k.y, t);
    const a = 0.35;  // the TI velocity is already filtered; a light extra smoothing keeps heading calm
    let vx = this.vx + a * (k.vx - this.vx), vy = this.vy + a * (k.vy - this.vy);
    if (k.seated || k.down) {  // a seated figure, or one on the floor, does not wander or walk with its track
      const off = this.seat === null ? Infinity : Math.hypot(fx - this.seat[0], fy - this.seat[1]);
      if (off <= this.o.seatFollowM) this.offSince = null;
      else if (this.offSince === null) this.offSince = t;
      if (off > this.o.seatSlackM || (this.offSince !== null && t - this.offSince >= this.o.seatFollowS)) {
        this.seat = [fx, fy];
        this.offSince = null;
      }
      [fx, fy] = this.seat;
      vx = vy = 0;
    } else {
      this.seat = this.offSince = null;
    }
    Object.assign(this, { fx, fy, vx, vy });
    this.speed = Math.hypot(this.vx, this.vy);
    if (this.walking ? this.speed < this.o.walkOff : this.speed > this.o.walkOn) {
      this.walking = !this.walking;
      this.backward = false;   // every walk is taken to go forwards until a raised hand says otherwise
    }
    // scene heading convention (scene.js): yaw = atan2(vx, -vy); a new figure faces the radar until it walks
    if (this.firstT === null) this.targetYaw = Math.atan2(this.o.radar[0] - k.x, k.y - this.o.radar[1]);
    if (this.walking && this.o.turns) this.targetYaw = wrap(Math.atan2(this.vx, -this.vy) + (this.backward ? Math.PI : 0));
    // sitting, the Hub can tell which way they face from where their knees are (postures.py, Facing). On the floor the
    // figure keeps the way it lay down
    if (this.o.turns && k.seated && Array.isArray(k.facing)) this.targetYaw = Math.atan2(k.facing[0], -k.facing[1]);
    this.hits += 1;
    if (this.firstT === null) this.firstT = t;
    this.lastT = t;
    if (this.hits >= this.o.confirmFrames && this.confirmedT === null) this.confirmedT = t;
    if (this.state === undefined) this.state = state;
    if (state !== this.pending) {
      this.pending = state;
      this.pendingSince = t;
    } else if (state !== this.state && t - this.pendingSince >= this.o.stateHoldS) {
      this.state = state;
    }
  }

  // A raised hand is in front of the body (hands.py): `nearer` (m) nearer the radar than the body, its owner faces the
  // radar's side; further, the other. Standing, they face the radar or straight away from it. Walking along the beam it
  // tells forwards from backwards; across the beam the range says nothing about it. Returns the way the figure faces.
  faceHand(nearer) {
    if (!this.o.turns || this.firstT === null || !(Math.abs(nearer) >= this.o.handAheadM)) return this.targetYaw;
    const toRadar = Math.atan2(this.o.radar[0] - this.fx, this.fy - this.o.radar[1]);
    if (!this.walking) {
      this.targetYaw = nearer > 0 ? toRadar : wrap(toRadar + Math.PI);
      return this.targetYaw;
    }
    const along = Math.atan2(this.vx, -this.vy);
    const radial = Math.cos(wrap(along - toRadar));   // 1 going straight at the radar, -1 straight away, 0 across
    if (Math.abs(radial) >= 0.5) this.backward = (radial > 0) !== (nearer > 0);
    this.targetYaw = wrap(along + (this.backward ? Math.PI : 0));
    return this.targetYaw;
  }

  // advance drawing state to time `now` (s); returns null while hidden
  view(now, dt) {
    if (this.confirmedT === null) return null;
    const o = this.o;
    const missing = now - this.lastT;
    if (missing > o.holdS) return null;
    // glide toward the filtered position, extrapolated briefly with the smoothed velocity
    const lead = Math.min(Math.max(missing, 0), 0.15) * (missing < 0.3 ? 1 : 0);
    const tx = this.fx + this.vx * lead, ty = this.fy + this.vy * lead;
    if (this.x === null) {
      this.x = tx;
      this.y = ty;
      this.yaw = this.targetYaw;
    } else {
      const g = 1 - Math.exp(-dt / o.glideS);
      this.x += (tx - this.x) * g;
      this.y += (ty - this.y) * g;
    }
    const turn = wrap(this.targetYaw - this.yaw);
    this.yaw += Math.sign(turn) * Math.min(Math.abs(turn), o.turnRate * dt);
    const ampTarget = this.o.turns && this.walking && missing < 0.3 ? Math.min(0.6, this.speed * 0.9) : 0;
    this.amp += (ampTarget - this.amp) * (1 - Math.exp(-dt / 0.25));
    if (this.amp > 0.02) this.phase += dt * (3 + this.speed * 6);
    else this.phase = 0;
    const fadeIn = Math.min(1, (now - this.confirmedT) / o.fadeS);
    const fadeOut = Math.min(1, Math.max(0, (o.holdS - missing) / o.fadeS));
    const labelDue = now - this.labelT >= 1 / o.labelHz;
    if (labelDue) this.labelT = now;
    return { id: this.id, x: this.x, y: this.y, yaw: this.yaw, facing: this.targetYaw, amp: this.amp, phase: this.phase,
      opacity: Math.min(fadeIn, fadeOut), state: this.state, labelDue, missing: missing > 0.15 };
  }
}

export class DisplayTracks {
  constructor(options = {}) {
    this.o = { ...DISPLAY, ...options };
    this.tracks = new Map();
  }

  reset() {
    this.tracks.clear();
  }

  // the radar moved: figures that appear from now on face it there
  placeRadar(x, y) {
    this.o.radar = [x, y];
  }

  // a figure turns to the side its raised hand is on; returns the way it will face
  faceHand(id, nearer) {
    return this.tracks.get(id)?.faceHand(nearer);
  }

  // one radar frame: targets [{id, x, y, vx, vy, seated, down, facing}] measured at t (s), down for someone on the
  // floor, facing a unit vector in the room
  // or null; states: Map id -> any comparable value
  update(t, targets, states = new Map()) {
    for (const k of targets) {
      if (!this.tracks.has(k.id)) this.tracks.set(k.id, new TrackView(k.id, this.o));
      this.tracks.get(k.id).measure(k, t, states.get(k.id));
    }
    for (const [id, tr] of this.tracks) if (t - tr.lastT > this.o.holdS + 0.5) this.tracks.delete(id);
  }

  // every render frame: drawable figures at time now (s), dt = render step (s)
  view(now, dt) {
    const out = [];
    for (const tr of this.tracks.values()) {
      const v = tr.view(now, dt);
      if (v) out.push(v);
    }
    return out;
  }
}
