// The room without 3D: what the page uses when WebGL cannot start (a crashed graphics process, a remote desktop, an old
// driver). It keeps what the rest of the page reads of the room (the outline, the radar, the latest frame and whether it
// is fresh) and draws nothing, so the headline, alerts and their sound go on without it (review of 11/23, B-015).
import {bounds} from '../geometry.js';
import {FRAME_EXPIRY_MS, SAMPLE_OUTLINE, SAMPLE_RADAR} from './stage.js';

export class FlatStage {
  constructor(host, overlayCanvas, why) {
    this.host = host;
    this.overlayCanvas = overlayCanvas;
    this.overlayContext = overlayCanvas.getContext('2d');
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
    for (const canvas of host.querySelectorAll('canvas:not(.zone-overlay)')) canvas.remove();   // a renderer made half way
    host.dataset.flat = 'true';
    const note = document.createElement('p');
    note.className = 'stage-flat';
    note.setAttribute('role', 'status');
    note.textContent = 'The 3D room cannot be shown on this computer: its graphics did not start. Alerts, their sound and every page still work. Restarting the computer usually brings the 3D room back.';
    host.append(note);
    new ResizeObserver(() => this.resize()).observe(host);
    this.resize();
  }

  resize() {
    const {clientWidth: width, clientHeight: height} = this.host;
    if (!width || !height) return;
    const ratio = devicePixelRatio || 1;
    this.overlayCanvas.width = width * ratio;
    this.overlayCanvas.height = height * ratio;
    this.overlayContext.setTransform(ratio, 0, 0, ratio, 0, 0);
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

  // From above, for the area editor: metres to the stage's pixels and back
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
    this.active = active;
  }

  setReach(reach) {
    this.reach = reach;
  }

  setView(name) {
    this.view = name;
  }

  // Nothing is drawn: these keep the calls the page makes harmless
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
