// Draw and adjust areas on the floor plan. The form beside it edits the same draft by keyboard.
const SNAP_M = .05;
const MIN_M = .2;
const HANDLE_PX = 14;
const CLAY = '#c65d35';
const CREAM = '#fff6e4';
const INK = '#3f2a1d';

const snap = (value) => Number((Math.round(value / SNAP_M) * SNAP_M).toFixed(2));
const CORNERS = [['x0', 'y0'], ['x1', 'y0'], ['x0', 'y1'], ['x1', 'y1']];

export class ZoneEditor {
  constructor(room, canvas, onChange) {
    this.room = room;
    this.canvas = canvas;
    this.onChange = onChange;
    this.zones = [];
    this.saved = '[]';
    this.selectedId = null;
    this.gesture = null;
    this.count = 0;
    canvas.addEventListener('pointerdown', (e) => this.down(e));
    canvas.addEventListener('pointermove', (e) => this.move(e));
    canvas.addEventListener('pointerup', (e) => this.up(e));
    canvas.addEventListener('pointercancel', (e) => this.up(e));
  }

  get open() {
    return this.room.overlay === this;
  }

  get selected() {
    return this.zones.find((z) => z.id === this.selectedId) ?? null;
  }

  get dirty() {
    return JSON.stringify(this.zones) !== this.saved;
  }

  load(zones, selectedId = null) {
    this.zones = zones.map((z) => ({...z}));
    this.saved = JSON.stringify(this.zones);
    this.count = zones.length;
    this.selectedId = zones.some((z) => z.id === selectedId) ? selectedId : zones[0]?.id ?? null;
    this.onChange();
  }

  discard() {
    this.load(JSON.parse(this.saved), this.selectedId);
  }

  show(selectedId = null) {
    if (selectedId) this.selectedId = selectedId;
    this.room.overlay = this;
    this.canvas.classList.add('editing');
    this.onChange();
  }

  hide() {
    this.room.overlay = null;
    this.canvas.classList.remove('editing');
  }

  select(id) {
    this.selectedId = id;
    this.onChange();
  }

  fresh(x0, y0, x1, y1) {
    this.count += 1;
    return {id: `zone-${Date.now().toString(36)}-${this.count}`, name: `Area ${this.count}`, kind: 'other', x0, y0, x1, y1};
  }

  add() {
    const zone = this.fresh(-.5, 2, .5, 3);
    this.zones.push(zone);
    this.selectedId = zone.id;
    this.onChange();
  }

  remove() {
    this.zones = this.zones.filter((z) => z.id !== this.selectedId);
    this.selectedId = this.zones.at(-1)?.id ?? null;
    this.onChange();
  }

  update(patch) {
    if (this.selected) Object.assign(this.selected, patch);
    this.onChange();
  }

  point(event) {
    const box = this.canvas.getBoundingClientRect();
    return {px: event.clientX - box.left, py: event.clientY - box.top};
  }

  hit(px, py) {
    const zone = this.selected;
    if (zone) {
      for (const [xKey, yKey] of CORNERS) {
        const [cx, cy] = this.room.project(zone[xKey], zone[yKey]);
        if (Math.hypot(px - cx, py - cy) <= HANDLE_PX) return {mode: 'resize', zone, xKey, yKey};
      }
    }
    const [x, y] = this.room.toWorld(px, py);
    const inside = [...this.zones].reverse().find((z) => x >= z.x0 && x <= z.x1 && y >= z.y0 && y <= z.y1);
    return inside ? {mode: 'move', zone: inside, grabX: x - inside.x0, grabY: y - inside.y0} : null;
  }

  down(event) {
    if (!this.open) return;
    event.preventDefault();
    document.activeElement?.blur();  // The form must follow the selection, and it skips a field in use.
    this.canvas.setPointerCapture(event.pointerId);
    const {px, py} = this.point(event);
    this.gesture = this.hit(px, py);
    if (this.gesture) {
      this.selectedId = this.gesture.zone.id;
    } else {
      const [x, y] = this.room.toWorld(px, py).map(snap);
      const zone = this.fresh(x, y, x, y);
      this.gesture = {mode: 'draw', zone, startX: x, startY: y, before: this.selectedId};
      this.zones.push(zone);
      this.selectedId = zone.id;
    }
    this.onChange();
  }

  move(event) {
    const gesture = this.gesture;
    if (!this.open || !gesture) return;
    const {px, py} = this.point(event);
    const [x, y] = this.room.toWorld(px, py).map(snap);
    const zone = gesture.zone;
    if (gesture.mode === 'draw') {
      Object.assign(zone, {x0: Math.min(gesture.startX, x), x1: Math.max(gesture.startX, x),
        y0: Math.min(gesture.startY, y), y1: Math.max(gesture.startY, y)});
    } else if (gesture.mode === 'move') {
      const width = zone.x1 - zone.x0;
      const depth = zone.y1 - zone.y0;
      const x0 = snap(this.room.toWorld(px, py)[0] - gesture.grabX);
      const y0 = snap(this.room.toWorld(px, py)[1] - gesture.grabY);
      Object.assign(zone, {x0, y0, x1: snap(x0 + width), y1: snap(y0 + depth)});
    } else {
      zone[gesture.xKey] = snap(gesture.xKey === 'x0' ? Math.min(x, zone.x1 - MIN_M) : Math.max(x, zone.x0 + MIN_M));
      zone[gesture.yKey] = snap(gesture.yKey === 'y0' ? Math.min(y, zone.y1 - MIN_M) : Math.max(y, zone.y0 + MIN_M));
    }
    this.onChange();
  }

  up(event) {
    if (!this.open || !this.gesture) return;
    const {mode, zone, before} = this.gesture;
    this.gesture = null;
    if (this.canvas.hasPointerCapture(event.pointerId)) this.canvas.releasePointerCapture(event.pointerId);
    if (mode === 'draw' && (zone.x1 - zone.x0 < MIN_M || zone.y1 - zone.y0 < MIN_M)) {
      this.zones = this.zones.filter((z) => z !== zone);
      this.selectedId = before;
      this.count -= 1;
      this.onChange();
    }
  }

  draw(ctx, room) {
    for (const zone of this.zones) {
      const picked = zone.id === this.selectedId;
      const [left, top] = room.project(zone.x0, zone.y1);
      const [right, bottom] = room.project(zone.x1, zone.y0);
      ctx.beginPath();
      ctx.roundRect(left, top, right - left, bottom - top, 10);
      ctx.fillStyle = picked ? 'rgba(198, 93, 53, .32)' : 'rgba(255, 246, 228, .3)';
      ctx.fill();
      ctx.strokeStyle = picked ? CLAY : CREAM;
      ctx.lineWidth = picked ? 3 : 2;
      ctx.stroke();
      ctx.font = '700 16px Candara, "Trebuchet MS", "Segoe UI", sans-serif';
      ctx.textAlign = 'left';
      const width = ctx.measureText(zone.name).width;
      ctx.fillStyle = picked ? CLAY : CREAM;
      ctx.beginPath();
      ctx.roundRect(left + 6, top + 6, width + 16, 24, 12);
      ctx.fill();
      ctx.fillStyle = picked ? CREAM : INK;
      ctx.fillText(zone.name, left + 14, top + 23);
      if (!picked) continue;
      for (const [xKey, yKey] of CORNERS) {
        const [cx, cy] = room.project(zone[xKey], zone[yKey]);
        ctx.beginPath();
        ctx.arc(cx, cy, 8, 0, 2 * Math.PI);
        ctx.fillStyle = CREAM;
        ctx.fill();
        ctx.lineWidth = 3;
        ctx.strokeStyle = CLAY;
        ctx.stroke();
      }
    }
  }
}
