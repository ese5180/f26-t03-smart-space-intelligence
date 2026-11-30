// The Lights page: the strip as it is now, and the scene it shows when the room needs nothing else of it. Changes are
// sent as they are made, so dragging round the colour wheel moves the real strip along with it.
import {confirmSafety} from './guard.js';
import {PIXELS, SEGMENTS, StripPlayer, render} from './light-effects.js';

const $ = (id) => document.getElementById(id);
const SEND_EVERY_MS = 120;

export const EFFECTS = [
  {id: 'static', name: 'Static', note: 'One steady colour', colours: 1},
  {id: 'breathe', name: 'Breathing', note: 'Fades in and out. A second colour takes every other breath', colours: 2, speed: true},
  {id: 'blink', name: 'Blink', note: 'On and off, or between two colours', colours: 2, speed: true},
  {id: 'spectrum', name: 'Spectrum', note: 'The whole strip turns through every colour', speed: true},
  {id: 'wave', name: 'Wave', note: 'A rainbow flowing along the strip', speed: true, direction: true},
  {id: 'chase', name: 'Chase', note: 'One light runs along with a tail. The second colour is behind it', colours: 2, speed: true, direction: true},
  {id: 'twinkle', name: 'Starlight', note: 'Lights glint and fade at random', colours: 1, speed: true},
  {id: 'follow', name: 'Follow me', note: 'A glow on the strip that moves with you', colours: 1, width: true},
];
const SWATCHES = [
  ['Warm white', [255, 170, 90]], ['Candle', [255, 110, 25]], ['Daylight', [255, 225, 190]], ['Red', [255, 0, 0]],
  ['Orange', [255, 70, 0]], ['Yellow', [255, 180, 0]], ['Green', [0, 255, 40]], ['Teal', [0, 255, 170]],
  ['Blue', [0, 60, 255]], ['Violet', [140, 0, 255]], ['Pink', [255, 0, 110]],
];
const NONE = [0, 0, 0];
const SHOWING = {
  off: ['Off', ''],
  scene: ['On', ''],
  path: ['Night path light', 'Someone got up in the night. It goes off once they are back in bed.'],
  asking: ['Asking if they are all right', 'Breathing amber while the Hub asks. Your scene comes back when this ends.'],
  alarm: ['Calling for help', 'Blinking red until someone looks or they move. Your scene comes back when this ends.'],
};

const hex = (rgb) => `#${rgb.map((value) => value.toString(16).padStart(2, '0')).join('')}`;
const css = ([r, g, b]) => `rgb(${Math.round(r * 255)} ${Math.round(g * 255)} ${Math.round(b * 255)})`;

function toHsv([r, g, b]) {
  const top = Math.max(r, g, b);
  const span = top - Math.min(r, g, b);
  let hue = 0;
  if (span) {
    if (top === r) hue = ((g - b) / span + 6) % 6;
    else if (top === g) hue = (b - r) / span + 2;
    else hue = (r - g) / span + 4;
  }
  return [hue * 60, top ? span / top : 0];
}

function fromHs(hue, saturation) {
  const f = (n) => {
    const k = (n + hue / 60) % 6;
    return Math.round(255 * (1 - saturation * Math.max(0, Math.min(k, 4 - k, 1))));
  };
  return [f(5), f(3), f(1)];
}

// A row of LEDs on a canvas, sized to its box. Each lit LED gets a soft halo, as the real strip has through its cover.
function paint(canvas, pixels) {
  const ratio = devicePixelRatio || 1;
  const width = Math.round(canvas.clientWidth * ratio);
  const height = Math.round(canvas.clientHeight * ratio);
  if (!width || !height) return;
  if (canvas.width !== width || canvas.height !== height) Object.assign(canvas, {width, height});
  const ctx = canvas.getContext('2d');
  if (!ctx) return;   // no 2D graphics here: nothing drawn, and the page still starts (review of fac9b7a)
  ctx.clearRect(0, 0, width, height);
  const pitch = width / pixels.length;
  const size = Math.min(pitch * .62, height * .5);
  ctx.globalCompositeOperation = 'lighter';
  pixels.forEach((pixel, i) => {
    const x = (i + .5) * pitch;
    const y = height / 2;
    const lit = Math.max(...pixel);
    if (lit > .02) {
      const halo = ctx.createRadialGradient(x, y, 0, x, y, pitch * 1.6);
      halo.addColorStop(0, css(pixel.map((v) => v * .55)));
      halo.addColorStop(1, 'rgb(0 0 0)');
      ctx.fillStyle = halo;
      ctx.fillRect(x - pitch * 1.6, 0, pitch * 3.2, height);
    }
  });
  ctx.globalCompositeOperation = 'source-over';
  pixels.forEach((pixel, i) => {
    const x = (i + .5) * pitch;
    const lit = Math.max(...pixel);
    ctx.fillStyle = lit > .02 ? css(pixel.map((v) => Math.min(1, v * .7 + lit * .3))) : 'rgb(74 62 53)';
    ctx.beginPath();
    ctx.roundRect(x - size / 2, height / 2 - size / 2, size, size, size * .22);
    ctx.fill();
  });
}

export class LightsPage {
  constructor(source) {
    this.source = source;          // () -> the gateway whose strip this is
    this.scene = null;
    this.values = null;
    this.which = 0;                // the colour the wheel sets: 0 the first, 1 the second
    this.player = new StripPlayer();
    this.tiles = new Map();
    this.timer = null;
    this.sendAt = 0;
    this.frame = null;
    this.unsent = {};              // scene fields changed here and not yet sent
    this.opened = false;
    this.buildEffects();
    this.buildSwatches();
    this.buildSegments();
    this.drawWheel();
    this.listen();
  }

  buildEffects() {
    const grid = $('effect-grid');
    for (const effect of EFFECTS) {
      const tile = Object.assign(document.createElement('button'), {type: 'button', className: 'effect-tile'});
      tile.setAttribute('role', 'radio');
      tile.dataset.effect = effect.id;
      const strip = Object.assign(document.createElement('canvas'), {className: 'effect-strip'});
      strip.setAttribute('aria-hidden', 'true');
      tile.append(strip, Object.assign(document.createElement('strong'), {textContent: effect.name}),
        Object.assign(document.createElement('span'), {textContent: effect.note}));
      tile.addEventListener('click', () => this.change({effect: effect.id, on: true}));
      grid.append(tile);
      this.tiles.set(effect.id, {tile, strip, started: performance.now()});
    }
  }

  buildSwatches() {
    const list = $('swatches');
    for (const [name, rgb] of [...SWATCHES, ['None', NONE]]) {
      const swatch = Object.assign(document.createElement('button'), {type: 'button', className: 'swatch', title: name});
      swatch.setAttribute('aria-label', name);
      swatch.style.setProperty('--swatch', hex(rgb));
      swatch.dataset.rgb = rgb.join(',');
      if (rgb === NONE) swatch.dataset.none = '';
      swatch.addEventListener('click', () => this.pick(rgb));
      list.append(swatch);
    }
  }

  buildSegments() {
    const row = $('light-segments');
    for (let segment = 1; segment <= SEGMENTS; segment += 1) {
      const label = Object.assign(document.createElement('label'), {className: 'segment'});
      const box = Object.assign(document.createElement('input'), {type: 'checkbox', value: segment});
      box.addEventListener('change', () => {
        const segments = [...row.querySelectorAll('input:checked')].map((input) => Number(input.value));
        if (!segments.length) {
          box.checked = true;
          return;
        }
        this.change({segments});
      });
      label.append(box, Object.assign(document.createElement('span'), {textContent: `Part ${segment}`}));
      row.append(label);
    }
  }

  drawWheel() {
    const canvas = $('colour-wheel');
    const ctx = canvas.getContext('2d');
    if (!ctx) return;   // drawn in the constructor: without 2D graphics it stopped the whole page starting
    const size = canvas.width;
    const image = ctx.createImageData(size, size);
    const middle = size / 2;
    for (let y = 0; y < size; y += 1) {
      for (let x = 0; x < size; x += 1) {
        const dx = x - middle + .5;
        const dy = y - middle + .5;
        const radius = Math.hypot(dx, dy) / middle;
        if (radius > 1) continue;
        const [r, g, b] = fromHs((Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360, radius);
        const at = (y * size + x) * 4;
        image.data.set([r, g, b, Math.round(255 * Math.min(1, (1 - radius) * middle + .5))], at);
      }
    }
    ctx.putImageData(image, 0, 0);
  }

  listen() {
    const wheel = $('colour-wheel');
    const pickAt = (event) => {
      const box = wheel.getBoundingClientRect();
      const dx = event.clientX - box.left - box.width / 2;
      const dy = event.clientY - box.top - box.height / 2;
      const radius = Math.min(1, Math.hypot(dx, dy) / (box.width / 2));
      this.pick(fromHs((Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360, radius));
    };
    wheel.addEventListener('pointerdown', (event) => {
      wheel.setPointerCapture(event.pointerId);
      pickAt(event);
    });
    wheel.addEventListener('pointermove', (event) => {
      if (wheel.hasPointerCapture(event.pointerId)) pickAt(event);
    });
    wheel.addEventListener('keydown', (event) => {
      const step = {ArrowLeft: [-10, 0], ArrowRight: [10, 0], ArrowUp: [0, .1], ArrowDown: [0, -.1]}[event.key];
      if (!step || !this.scene) return;
      event.preventDefault();
      const [hue, saturation] = toHsv(this.colour());
      this.pick(fromHs((hue + step[0] + 360) % 360, Math.max(0, Math.min(1, saturation + step[1]))));
    });
    for (const button of document.querySelectorAll('#colour-which button')) {
      button.addEventListener('click', () => {
        this.which = Number(button.dataset.which);
        this.showControls();
      });
    }
    $('light-on').addEventListener('change', (event) => this.change({on: event.target.checked}));
    $('light-bright').addEventListener('input', (event) => this.change({brightness: Number(event.target.value)}));
    $('light-speed').addEventListener('input', (event) => this.change({speed: Number(event.target.value)}));
    $('light-reverse').addEventListener('change', (event) => this.change({reverse: event.target.checked}));
    $('light-alarm').addEventListener('change', async (event) => {
      const on = event.target.checked;
      if (await confirmSafety('lights.alarm', on)) this.save({alarm: on});
      else event.target.checked = true;
    });
    $('light-follow').addEventListener('change', (event) => this.save({follow_path: event.target.checked}));
    $('light-flip').addEventListener('change', (event) => this.save({din_at_start: !event.target.checked}));
    // The scene dimmed at night (SRS-06): the night path and the alarm keep their own brightness
    $('light-dim').addEventListener('change', (event) => this.save({dim: event.target.checked}));
    $('light-dim-from').addEventListener('change', (event) => event.target.value && this.save({dim_from: event.target.value}));
    $('light-dim-to').addEventListener('change', (event) => event.target.value && this.save({dim_to: event.target.value}));
    $('light-dim-bright').addEventListener('change', (event) => {
      const value = Math.round(Number(event.target.value));
      if (value >= 1 && value <= 100) this.save({dim_brightness: value});
    });
  }

  colour() {
    return this.which ? this.scene.color2 : this.scene.color;
  }

  pick(rgb) {
    if (!this.scene) return;
    this.change(this.which ? {color2: rgb} : {color: rgb, on: true});
  }

  async open() {
    this.opened = true;
    let response;
    try {
      response = await fetch('/api/settings');
    } catch {
      return false;   // opened again once the Hub answers (review C5-13, B-082)
    }
    // Left before the answer came: the drawing loop started on Home and ran until Lights was next opened (sixth review)
    if (!response.ok) return false;
    if (!this.opened) return true;
    this.values = (await response.json()).lights;
    this.scene = {...this.values.scene};
    this.showControls();
    if (!this.frame) this.frame = requestAnimationFrame(() => this.animate());
  }

  close() {
    this.opened = false;
    cancelAnimationFrame(this.frame);
    this.frame = null;
  }

  // Only what was changed here is sent: the whole scene from when the page opened undid what the voice assistant had
  // changed since, "turn the light off" undone by the next drag (sixth review, 11/21)
  change(part) {
    if (!this.scene) return;
    Object.assign(this.scene, part);
    this.unsent = {...this.unsent, ...part};
    this.showControls();
    clearTimeout(this.timer);
    const wait = Math.max(0, this.sendAt + SEND_EVERY_MS - performance.now());
    this.timer = setTimeout(() => {
      const scene = this.unsent;
      this.unsent = {};
      this.save({scene});
    }, wait);
  }

  async save(lights) {
    this.sendAt = performance.now();
    if (!this.values) return;
    Object.assign(this.values, {...lights, ...(lights.scene ? {scene: {...this.values.scene, ...lights.scene}} : {})});
    const response = await fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({lights})});
    $('lights-said').textContent = response.ok ? '' : 'That was not saved. Try again.';
    this.showControls();
  }

  showControls() {
    const scene = this.scene;
    if (!scene) return;
    const effect = EFFECTS.find((item) => item.id === scene.effect) ?? EFFECTS[0];
    if (!effect.colours || (effect.colours < 2 && this.which)) this.which = 0;
    $('light-on').checked = scene.on;
    for (const [id, {tile}] of this.tiles) tile.setAttribute('aria-checked', String(id === scene.effect));
    $('light-bright').value = scene.brightness;
    $('light-bright-value').textContent = `${scene.brightness}%`;
    $('light-speed').value = scene.speed;
    $('light-speed-label').textContent = effect.width ? 'Glow width' : 'Speed';
    $('light-speed-ends').textContent = effect.width ? 'narrow · wide' : 'slow · fast';
    $('light-speed-row').hidden = !(effect.speed || effect.width);
    $('light-reverse-row').hidden = !effect.direction;
    $('light-reverse').checked = scene.reverse;
    for (const box of $('light-segments').querySelectorAll('input')) box.checked = scene.segments.includes(Number(box.value));
    const own = !effect.colours;
    $('colour-card').classList.toggle('muted', own);
    $('colour-own').hidden = !own;
    $('colour-which').hidden = effect.colours !== 2;
    for (const button of document.querySelectorAll('#colour-which button')) {
      button.setAttribute('aria-pressed', String(Number(button.dataset.which) === this.which));
    }
    $('colour-which-second').textContent = {breathe: 'Every other breath', blink: 'Between blinks', chase: 'Behind the light'}[effect.id] ?? 'Second colour';
    const rgb = this.colour();
    $('colour-hex').textContent = rgb.every((value) => value === 0) ? 'None' : hex(rgb).toUpperCase();
    $('colour-chip').style.background = hex(rgb);
    const [hue, saturation] = toHsv(rgb);
    const marker = $('colour-marker');
    marker.style.left = `${50 + 50 * saturation * Math.cos(hue * Math.PI / 180)}%`;
    marker.style.top = `${50 + 50 * saturation * Math.sin(hue * Math.PI / 180)}%`;
    marker.hidden = own || rgb.every((value) => value === 0);
    for (const swatch of $('swatches').children) {
      swatch.setAttribute('aria-pressed', String(swatch.dataset.rgb === rgb.join(',')));
      swatch.hidden = swatch.dataset.none !== undefined && this.which === 0;
    }
    $('light-alarm').checked = this.values.alarm;
    $('light-follow').checked = this.values.follow_path;
    $('light-flip').checked = !this.values.din_at_start;
    $('light-dim').checked = Boolean(this.values.dim);
    $('light-dim-from').value = this.values.dim_from ?? '22:00';
    $('light-dim-to').value = this.values.dim_to ?? '07:00';
    $('light-dim-bright').value = this.values.dim_brightness ?? 15;
    $('light-dim-times').hidden = !this.values.dim;
  }

  // The strip as the light node is told to show it, from the Hub's state.
  show(hub) {
    // What the voice assistant changed meanwhile, shown here too (the user, 11/30); not over a change of this page's
    // own that is still being sent
    const live = hub?.lights_scene;
    if (this.opened && this.scene && this.values && live && !Object.keys(this.unsent).length
        && performance.now() - this.sendAt > SEND_EVERY_MS + 1500
        && JSON.stringify(live) !== JSON.stringify(this.values.scene)) {
      this.values.scene = {...live};
      this.scene = {...live};
      this.showControls();
    }
    const gateway = this.source();
    const lights = gateway?.lights;
    // what it shows as the light node said; what it is asked while that is not known, said so (review 11)
    // what it shows as the light node said; what it is asked while that is not known, said so (reviews 11, 12)
    const shown = lights?.showing;
    const pending = lights && lights.wanted !== shown && ['asking', 'alarm'].includes(lights.wanted);
    let [title, why] = SHOWING[pending ? lights.wanted : shown] ?? ['', ''];
    if (!pending && lights?.effect === 'static' && ['asking', 'alarm'].includes(shown)) {
      why = shown === 'alarm' ? 'Steady red, as this light node shows only steady colours, until someone looks or they move.'
        : 'Steady amber, as this light node shows only steady colours, while the Hub asks.';
    }
    if (pending) {
      why = lights.result && lights.result !== 'ok' && !lights.waiting
        ? `The light node did not take it (${lights.result}). The Hub is trying again.` : 'Sent to the light node; not shown yet.';
    }
    const unsure = pending ? (lights.result && lights.result !== 'ok' && !lights.waiting ? ' (not taken)' : ' (not shown yet)') : '';
    const sum = $('lights-sum');
    if (!lights) {
      sum.textContent = 'No gateway';
      sum.dataset.tone = 'warn';
    } else if (!lights.online) {
      sum.textContent = 'The light node is not connected';
      sum.dataset.tone = 'warn';
    } else {
      sum.textContent = `Light strip: ${title.toLowerCase()}${unsure}`;
      sum.dataset.tone = ['asking', 'alarm'].includes(pending ? lights.wanted : shown) ? 'warn' : '';
    }
    $('lights-why').textContent = why;
    $('lights-why').hidden = !why;
    this.player.show(lights?.command ?? null);
    const follows = Boolean(lights?.follows);
    $('light-follow-hint').textContent = follows
      ? 'A warm glow under the person, moving with them along the strip. Off, the whole strip lights.'
      : 'Draw the strip on its wall in Room first, so the Hub knows where along it someone is. Until then the whole strip lights.';
    $('follow-needs-strip').hidden = follows || this.scene?.effect !== 'follow';
  }

  animate() {
    const now = performance.now();
    if (!$('page-lights').hidden) {
      paint($('strip-view'), this.player.frame(now));
      if (this.scene) {
        const base = {mask: 15, brightness: 100, color: this.scene.color, color2: this.scene.color2, speed: this.scene.speed, param: this.scene.reverse ? 1 : 0};
        for (const [id, {strip, started}] of this.tiles) {
          const elapsed = now - started;
          const command = id === 'follow'
            ? {...base, effect: 'spot', speed: 40}
            : {...base, effect: id};
          const sweep = (Math.sin(elapsed / 900) + 1) / 2 * (PIXELS / 2 - 1);
          paint(strip, render(command, elapsed, sweep, PIXELS / 2).map((pixel) => pixel.map((v) => v / 255)));
        }
      }
    }
    this.frame = requestAnimationFrame(() => this.animate());
  }
}
