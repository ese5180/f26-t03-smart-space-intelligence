// The room without 3D: what the page uses when WebGL cannot start (a crashed graphics process, a remote desktop, an old
// driver). It keeps what the rest of the page reads of the room (the outline, the radar, the latest frame and whether it
// is fresh) and draws the room from above, with the area editors' shapes and handles on it, so the headline, alerts and
// their sound go on without 3D (review of 11/23, B-015). Without even a 2D canvas it draws nothing and still never
// throws: the page connects and alerts whatever the graphics do (Codex's review of fac9b7a).
import {bounds} from '../geometry.js';
import {FRAME_EXPIRY_MS, SAMPLE_OUTLINE, SAMPLE_RADAR} from './stage.js';

export class FlatStage {
  constructor(host, overlayCanvas, why) {
    this.host = host;
    this.overlayCanvas = overlayCanvas;
    try {
      this.overlayContext = overlayCanvas?.getContext('2d') ?? null;
    } catch {
      this.overlayContext = null;
    }
    this.overlay = null;
    this.onSelect = () => {};
    this.active = true;
    this.flat = true;
    this.why = why;
    this.frame = null;
    this.arrived = -Infinity;
    this.sampleOutline = SAMPLE_OUTLINE;
    this.outline = SAMPLE_OUTLINE;
    this.radar = SAMPLE_RADAR;
    this.fit = {center: [0, 3], scale: 1};
    this.drawFailed = false;
    try {
      for (const canvas of host.querySelectorAll('canvas:not(.zone-overlay)')) canvas.remove();   // a renderer made half way
      host.dataset.flat = 'true';
      if (!this.overlayContext) {
        // nothing can be drawn, so nothing is to be drawn blind: areas are set in their forms (Codex's review of 6a5bf7f)
        overlayCanvas.style.pointerEvents = 'none';
        host.dataset.draw = 'off';
      }
      const note = document.createElement('p');
      note.className = 'stage-flat';
      note.setAttribute('role', 'status');
      note.textContent = this.overlayContext
        ? 'The 3D room cannot be shown on this computer: its graphics did not start. The room is drawn from above instead. Alerts, their sound and every page still work.'
        : 'The room cannot be drawn on this computer: its graphics did not start. Alerts, their sound and every page still work; areas can still be set in their forms.';
      host.append(note);
      new ResizeObserver(() => this.resize()).observe(host);
    } catch {
      // nothing here may keep the page from starting
    }
    this.resize();
    this.tick = () => {
      this.draw();
      if (this.active) requestAnimationFrame(this.tick);
    };
    requestAnimationFrame(this.tick);
  }

  resize() {
    const {clientWidth: width, clientHeight: height} = this.host;
    if (!width || !height || !this.overlayContext) return;
    const ratio = devicePixelRatio || 1;
    this.overlayCanvas.width = width * ratio;
    this.overlayCanvas.height = height * ratio;
    this.overlayContext.setTransform(ratio, 0, 0, ratio, 0, 0);
  }

  // The room's walls and the radar from above, and whatever an area editor draws over them
  draw() {
    const context = this.overlayContext;
    if (!context || this.drawFailed) return;
    try {
      context.clearRect(0, 0, this.host.clientWidth, this.host.clientHeight);
      context.save();
      context.strokeStyle = 'rgba(63, 42, 29, .55)';
      context.lineWidth = 3;
      context.beginPath();
      this.outline.forEach(([x, y], index) => {
        const [px, py] = this.project(x, y);
        if (index) context.lineTo(px, py);
        else context.moveTo(px, py);
      });
      context.closePath();
      context.stroke();
      const [rx, ry] = this.project(this.radar.x, this.radar.y);
      context.fillStyle = 'rgba(178, 78, 42, .9)';
      context.beginPath();
      context.arc(rx, ry, 6, 0, 2 * Math.PI);
      context.fill();
      if (this.fresh()) {
        context.fillStyle = 'rgba(63, 42, 29, .8)';
        for (const target of this.frame?.targets ?? []) {
          const [px, py] = this.project(target.x_mm / 1000, target.y_mm / 1000);
          context.beginPath();
          context.arc(px, py, 9, 0, 2 * Math.PI);
          context.fill();
        }
      }
      context.restore();
      this.overlay?.draw(context, this);
    } catch (error) {
      this.drawFailed = true;   // drawing stops; the page goes on
      console.error('S2I: drawing the room from above failed', error);
    }
  }

  setShape(shape) {
    this.outline = shape?.outline ?? SAMPLE_OUTLINE;
    this.radar = shape?.radar ?? SAMPLE_RADAR;
    const box = bounds(this.outline);
    this.fit = {center: [(box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2], scale: Math.max((box.x1 - box.x0) / 8, (box.y1 - box.y0) / 6, .7)};
  }

  setRadar(radar) {
    this.radar = radar;
  }

  setFrame(frame) {
    this.frame = frame;
    this.arrived = performance.now();
  }

  clear() {
    this.frame = null;
    this.arrived = -Infinity;
  }

  fresh() {
    return performance.now() - this.arrived <= FRAME_EXPIRY_MS;
  }

  get seen() {
    return Math.min(this.radar.range, this.reach ?? Infinity);
  }

  // From above: metres to the stage's pixels and back, for the drawing and the area editors
  scale() {
    return Math.min(this.host.clientWidth / 8, this.host.clientHeight / 6) / this.fit.scale;
  }

  project(x, y) {
    const k = this.scale();
    return [this.host.clientWidth / 2 + (x - this.fit.center[0]) * k, this.host.clientHeight / 2 - (y - this.fit.center[1]) * k];
  }

  toWorld(px, py) {
    const k = this.scale();
    return [(px - this.host.clientWidth / 2) / k + this.fit.center[0], (this.host.clientHeight / 2 - py) / k + this.fit.center[1]];
  }

  setActive(active) {
    const was = this.active;
    this.active = active;
    if (active && !was) requestAnimationFrame(this.tick);
    if (active) this.resize();
  }

  setReach(reach) {
    this.reach = reach;
  }

  setView(name) {
    this.view = name;
  }

  // Nothing of these is drawn from above: they keep the calls the page makes harmless
  setPoints() {}
  setZones() {}
  setFieldStrength() {}
  setGrid() {}
  setLongTrail() {}
  setLights() {}
  setDevices() {}
  setCare() {}
  wave() {}
}
