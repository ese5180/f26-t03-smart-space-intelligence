// The light node's effects (firmware/light_node/src/light_effects.c) drawn here the same way, so the Lights page and
// the 3D room show what the strip shows. The node draws them itself; nothing here is sent to it.

export const PIXELS = 30;          // the light node's strip: chain-length in firmware/light_node/app.overlay
export const SEGMENTS = 4;
const WHEEL = 1536;
const FULL = 255;
const CHASE_TAIL = 4;
const SPOT_GLIDE_MS = 250;

export const moves = (effect) => effect !== 'static' && effect !== 'spot';
export const periodMs = (speed) => 4000 - speed * 14;

function swell(phase, period) {
  const half = period / 2;
  const x = Math.min(FULL, phase < half ? phase * FULL / half : (period - phase) * FULL / half);
  return x * x * (3 * FULL - 2 * x) / (FULL * FULL);
}

export function wheel(hue) {
  const x = hue % 256;
  switch (Math.floor((hue % WHEEL) / 256)) {
    case 0: return [FULL, x, 0];
    case 1: return [FULL - x, FULL, 0];
    case 2: return [0, FULL, x];
    case 3: return [0, FULL - x, FULL];
    case 4: return [x, 0, FULL];
    default: return [FULL, 0, FULL - x];
  }
}

function hash(i) {
  i = (i ^ (i >>> 16)) >>> 0;
  i = Math.imul(i, 0x7feb352d) >>> 0;
  i = (i ^ (i >>> 15)) >>> 0;
  i = Math.imul(i, 0x846ca68b) >>> 0;
  return (i ^ (i >>> 16)) >>> 0;
}

const scaled = (colour, intensity) => colour.map((value) => value * intensity / FULL);

// Each pixel's colour, 0 to 255 a channel at full brightness, for one command elapsedMs after it started. spot is the
// spot's centre in pixels. Brightness is left to whoever shows the pixels.
export function render(command, elapsedMs, spot, n = PIXELS) {
  const pixels = [];
  const {effect, mask, color, color2, speed, param} = command;
  const period = periodMs(speed);
  const phase = elapsedMs % period;
  const backwards = (param & 1) === 1;
  const head = Math.floor(elapsedMs * (4 + Math.floor(speed / 6)) / 1000) % n;
  const tail = (param >> 1) || CHASE_TAIL;
  const second = color2.some((value) => value > 0);
  for (let i = 0; i < n; i += 1) {
    const segment = Math.floor(i * SEGMENTS / n);
    if (!(mask & (1 << segment)) || command.brightness === 0) {
      pixels.push([0, 0, 0]);
      continue;
    }
    switch (effect) {
      case 'breathe': {
        const other = second && Math.floor(elapsedMs / period) % 2 === 1;
        pixels.push(scaled(other ? color2 : color, swell(phase, period)));
        break;
      }
      case 'blink':
        pixels.push(phase < period / 2 ? [...color] : [...color2]);
        break;
      case 'spectrum':
        pixels.push(wheel(Math.floor(elapsedMs * WHEEL / (3 * period))));
        break;
      case 'wave': {
        const shift = Math.floor(elapsedMs * WHEEL / (2 * period)) % WHEEL;
        const along = Math.floor(i * WHEEL / n);
        pixels.push(wheel(backwards ? along + shift : along + WHEEL - shift));
        break;
      }
      case 'chase': {
        const at = backwards ? n - 1 - i : i;
        const behind = (head + n - at) % n;
        pixels.push(behind <= tail ? scaled(color, FULL * (tail + 1 - behind) / (tail + 1)) : [...color2]);
        break;
      }
      case 'twinkle': {
        const h = hash(i + 1);
        const own = period + Math.floor(period * (h % 256) / 256);
        const at = (elapsedMs + h % own) % own;
        pixels.push(at < own / 3 ? scaled(color, swell(at, own / 3)) : [0, 0, 0]);
        break;
      }
      case 'spot': {
        const half = Math.max(1, speed * (n - 1) / 255);
        const away = Math.abs(i - spot);
        pixels.push(away < half + 1 ? scaled(color, FULL * (half + 1 - away) / (half + 1)) : [0, 0, 0]);
        break;
      }
      default:
        pixels.push([...color]);
    }
  }
  return pixels;
}

const OFF = {effect: 'static', mask: 0, brightness: 0, color: [0, 0, 0], color2: [0, 0, 0], speed: 0, param: 0};

// Plays commands as the node does: a new command starts its effect afresh, a spot that moves glides there, and the same
// command again changes nothing.
export class StripPlayer {
  constructor(n = PIXELS) {
    this.n = n;
    this.command = OFF;
    this.key = JSON.stringify(OFF);
    this.started = 0;
    this.spot = {from: 0, to: 0, since: 0};
  }

  place(param) {
    return param * (this.n - 1) / 255;
  }

  spotAt(now) {
    const {from, to, since} = this.spot;
    const gone = now - since;
    return gone >= SPOT_GLIDE_MS ? to : from + (to - from) * gone / SPOT_GLIDE_MS;
  }

  show(command, now = performance.now()) {
    const next = command ?? OFF;
    const key = JSON.stringify(next);
    if (key === this.key) return;
    const wasSpot = this.command.effect === 'spot';
    if (next.effect === 'spot') {
      this.spot = {from: wasSpot ? this.spotAt(now) : this.place(next.param), to: this.place(next.param), since: now};
    }
    if (!(next.effect === 'spot' && wasSpot)) this.started = now;
    this.command = next;
    this.key = key;
  }

  // Pixels as 0 to 1 a channel, lifted so that a dim strip still reads on a screen.
  frame(now = performance.now()) {
    const level = this.command.brightness ? .3 + .7 * this.command.brightness / 100 : 0;
    return render(this.command, now - this.started, this.spotAt(now), this.n)
      .map((pixel) => pixel.map((value) => value / FULL * level));
  }
}
