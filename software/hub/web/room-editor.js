// Draw the room's shape on the floor plan: walls, doors, windows, light strips, furniture and where the radar stands.
import {ITEMS} from './catalog.js';
import {inside, nearestOnWall, signedArea, stripLine, wallsCross} from './geometry.js';

const SNAP_M = .05;
const ALIGN_M = .12;       // a dragged corner lines up with its neighbours within this
const MIN_WALL_M = .3;
const CORNER_PX = 12;
const WALL_PX = 11;
const HANDLE_PX = 34;      // how far the radar's turning handle stands from it
const UNDO_LIMIT = 50;
const STRIP_INSET_M = .12;  // a strip is drawn this far into the room, so a door on the same wall still shows
const STRIP_M = 1;         // a new strip, before anyone measures it
const SHORTEST_STRIP_M = .1;
const STRIP_LED_PX = 7;    // LEDs drawn closer than this merge into one line
const GLOW = '#f4b740';
const TURN_STEP = 15;
const CLAY = '#c65d35';
const CREAM = '#fff6e4';
const INK = '#3f2a1d';
const BAD = '#b3261e';

const snap = (value) => Number((Math.round(value / SNAP_M) * SNAP_M).toFixed(2));
const copy = (value) => JSON.parse(JSON.stringify(value));
// A room as text with each object's keys in one order, its lists in theirs: the room the Hub sends back saved has the
// same values in another order, and was taken for changed (review P2M, B-132)
const sameOrder = (value) => Array.isArray(value) ? value.map(sameOrder)
  : value && typeof value === 'object' ? Object.fromEntries(Object.keys(value).sort().map((key) => [key, sameOrder(value[key])]))
  : value;
const asSaved = (shape) => JSON.stringify(sameOrder(shape));

function lineCross(a, da, b, db) {
  const det = da[0] * db[1] - da[1] * db[0];
  if (Math.abs(det) < 1e-6) return null;
  const t = ((b[0] - a[0]) * db[1] - (b[1] - a[1]) * db[0]) / det;
  return [a[0] + da[0] * t, a[1] + da[1] * t];
}

export class RoomEditor {
  constructor(room, canvas, onChange) {
    this.room = room;
    this.canvas = canvas;
    this.onChange = onChange;
    this.shape = null;
    this.saved = 'null';
    this.selected = null;
    this.gesture = null;
    this.past = [];
    this.future = [];
    this.edits = 0;   // each change, undo and redo counted: a save answered after one keeps the history it made
    this.problem = '';
    canvas.addEventListener('pointerdown', (e) => this.down(e));
    canvas.addEventListener('pointermove', (e) => this.move(e));
    canvas.addEventListener('pointerup', (e) => this.up(e));
    canvas.addEventListener('pointercancel', (e) => this.up(e));
    canvas.addEventListener('dblclick', (e) => this.split(e));
  }

  get open() {
    return this.room.overlay === this;
  }

  get dirty() {
    return asSaved(this.shape) !== this.saved;
  }

  get walls() {
    return this.shape.outline.map((a, index) => [a, this.shape.outline[(index + 1) % this.shape.outline.length]]);
  }

  // The room saved, with the draft over it kept as it is, its undo too: changed since it was sent, the changes are
  // still to save (review P2L, B-132)
  markSaved(shape) {
    this.saved = asSaved({...copy(shape), lights: copy(shape.lights ?? [])});
    this.onChange();
  }

  // Whether the room in the editor is this one, key order aside
  matches(shape) {
    return asSaved(this.shape) === asSaved({...copy(shape), lights: copy(shape.lights ?? [])});
  }

  load(shape) {
    this.shape = {...copy(shape), lights: copy(shape.lights ?? [])};
    this.saved = asSaved(this.shape);
    this.selected = null;
    this.past = [];
    this.future = [];
    this.problem = '';
    this.onChange();
  }

  show() {
    this.room.overlay = this;
    this.canvas.classList.add('editing');
  }

  hide() {
    this.room.overlay = null;
    this.canvas.classList.remove('editing');
  }

  remember() {
    this.edits += 1;
    this.past.push(JSON.stringify(this.shape));
    if (this.past.length > UNDO_LIMIT) this.past.shift();
    this.future = [];
  }

  restore(from, to) {
    if (!from.length) return;
    this.edits += 1;
    to.push(JSON.stringify(this.shape));
    this.shape = JSON.parse(from.pop());
    this.selected = null;
    this.problem = '';
    this.settled();
  }

  undo() {
    this.restore(this.past, this.future);
  }

  redo() {
    this.restore(this.future, this.past);
  }

  // The drawing has come to rest, so the 3D room can catch up.
  settled() {
    this.room.setShape(this.shape);
    this.onChange();
  }

  useShape(outline, radarAt) {
    this.remember();
    this.shape.outline = copy(outline);
    this.shape.openings = [];
    this.shape.lights = [];
    this.shape.items = this.shape.items.filter((item) => inside([item.x, item.y], outline));
    Object.assign(this.shape.radar, radarAt);
    this.selected = null;
    this.settled();
  }

  // ---- changes from the side panel ----

  change(apply) {
    this.remember();
    apply();
    this.settled();
  }

  addItem(type) {
    const [cx, cy] = this.room.fit.center;
    const crowd = this.shape.items.length % 5;
    this.change(() => {
      this.shape.items.push({type, x: snap(cx + crowd * .3), y: snap(cy - crowd * .3), turn: 0});
      this.selected = {kind: 'item', index: this.shape.items.length - 1};
    });
  }

  addOpening(type) {
    const wall = this.selected?.kind === 'wall' ? this.selected.index : this.longestWall();
    const [a, b] = this.walls[wall];
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const width = Math.min(type === 'door' ? .95 : 1.6, Math.max(.3, length - .4));
    this.change(() => {
      this.shape.openings.push({type, wall, at: snap((length - width) / 2), width});
      this.selected = {kind: 'opening', index: this.shape.openings.length - 1};
    });
  }

  // The longest wall the radar is not standing at, since a strip behind the radar is one it can never find.
  wallForStrip() {
    const {x, y} = this.shape.radar;
    let best = this.longestWall();
    let longest = 0;
    this.walls.forEach(([a, b], index) => {
      const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (nearestOnWall([x, y], a, b).distance > .5 && length > longest) [best, longest] = [index, length];
    });
    return best;
  }

  addLight() {
    const wall = this.selected?.kind === 'wall' ? this.selected.index : this.wallForStrip();
    const length = this.wallLength(wall);
    const strip = Math.max(SHORTEST_STRIP_M, Math.min(STRIP_M, snap(length - .2)));
    this.change(() => {
      // the strip in use has 30 LEDs (firmware/light_node/app.overlay); it was 60 (B-146)
      this.shape.lights.push({wall, at: snap((length - strip) / 2), length: strip, height: .3, leds: 30});
      this.selected = {kind: 'light', index: this.shape.lights.length - 1};
    });
  }

  wallLength(index) {
    const [a, b] = this.walls[index];
    return Math.hypot(b[0] - a[0], b[1] - a[1]);
  }

  // A number typed in the side panel. Length and distance from the corner are kept on the wall.
  setLight(index, patch) {
    this.change(() => {
      const strip = Object.assign(this.shape.lights[index], patch);
      const wall = this.wallLength(strip.wall);
      strip.length = Number(Math.max(SHORTEST_STRIP_M, Math.min(strip.length, wall)).toFixed(2));
      strip.at = Number(Math.max(0, Math.min(strip.at, wall - strip.length)).toFixed(2));
    });
  }

  longestWall() {
    let best = 0;
    let longest = 0;
    this.walls.forEach(([a, b], index) => {
      const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (length > longest) [best, longest] = [index, length];
    });
    return best;
  }

  removeSelected() {
    const picked = this.selected;
    if (!picked) return;
    if (picked.kind === 'corner' && this.shape.outline.length <= 3) {
      this.problem = 'A room needs at least three corners.';
      this.onChange();
      return;
    }
    this.change(() => {
      if (picked.kind === 'item') this.shape.items.splice(picked.index, 1);
      if (picked.kind === 'opening') this.shape.openings.splice(picked.index, 1);
      if (picked.kind === 'light') this.shape.lights.splice(picked.index, 1);
      if (picked.kind === 'corner') this.removeCorner(picked.index);
      this.selected = null;
    });
  }

  removeCorner(index) {
    const count = this.shape.outline.length;
    this.shape.outline.splice(index, 1);
    // The two walls at the corner become one; doors on them are gone, later walls shift down by one.
    const before = (index + count - 1) % count;
    const kept = (o) => o.wall !== index && o.wall !== before;
    const shifted = (o) => ({...o, wall: o.wall > index ? o.wall - 1 : o.wall});
    this.shape.openings = this.shape.openings.filter(kept).map(shifted);
    this.shape.lights = this.shape.lights.filter(kept).map(shifted);
  }

  turnSelected(degrees) {
    const picked = this.selected;
    if (picked?.kind === 'item') this.change(() => { this.shape.items[picked.index].turn = (this.shape.items[picked.index].turn + degrees) % 360; });
    if (picked?.kind === 'radar') this.change(() => { this.shape.radar.heading = (this.shape.radar.heading + degrees) % 360; });
  }

  setRadar(patch) {
    this.change(() => Object.assign(this.shape.radar, patch));
  }

  setWallLength(index, length) {
    const [a, b] = this.walls[index];
    const current = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const next = this.shape.outline.length === index + 1 ? 0 : index + 1;
    const [dx, dy] = [(b[0] - a[0]) / current, (b[1] - a[1]) / current];
    this.change(() => {
      this.shape.outline[next] = [snap(a[0] + dx * length), snap(a[1] + dy * length)];
      if (this.checkShape()) this.fitToWalls();
    });
  }

  setOpeningWidth(index, width) {
    this.change(() => { this.shape.openings[index].width = width; });
  }

  // Doors, windows and strips fitted to their walls once a wall has changed: one ran past a shortened wall, Save stayed
  // enabled, and the Hub refused the room, or kept the door off the end of its wall (sixth review, 11/21)
  fitToWalls() {
    const lengths = this.walls.map(([a, b]) => Math.hypot(b[0] - a[0], b[1] - a[1]));
    this.shape.openings = this.shape.openings.filter((o) => o.wall < lengths.length).map((o) => {
      const width = Math.min(o.width, Math.max(.3, lengths[o.wall] - .1));
      return {...o, width, at: Math.max(0, Math.min(o.at, lengths[o.wall] - width))};
    });
    this.shape.lights = this.shape.lights.filter((s) => s.wall < lengths.length).map((s) => {
      const length = Math.min(s.length, lengths[s.wall]);
      return {...s, length, at: Math.max(0, Math.min(s.at, lengths[s.wall] - length))};
    });
  }

  checkShape() {
    if (wallsCross(this.shape.outline)) {
      this.problem = 'Two walls cross. Move a corner so they do not.';
    } else if (this.walls.some(([a, b]) => Math.hypot(b[0] - a[0], b[1] - a[1]) < MIN_WALL_M)) {
      this.problem = `Each wall must be at least ${MIN_WALL_M} m long.`;
    } else if (Math.abs(signedArea(this.shape.outline)) < 1) {
      this.problem = 'This room has almost no floor.';
    } else {
      this.problem = '';
    }
    return !this.problem;
  }

  // ---- pointer ----

  point(event) {
    const box = this.canvas.getBoundingClientRect();
    return {px: event.clientX - box.left, py: event.clientY - box.top};
  }

  handle() {
    const {x, y, heading} = this.shape.radar;
    const [cx, cy] = this.room.project(x, y);
    const look = (heading + 90) * Math.PI / 180;
    return [cx + Math.cos(look) * HANDLE_PX, cy - Math.sin(look) * HANDLE_PX];
  }

  itemAt(x, y) {
    for (let index = this.shape.items.length - 1; index >= 0; index--) {
      const item = this.shape.items[index];
      const size = ITEMS[item.type];
      const turn = -item.turn * Math.PI / 180;
      const [dx, dy] = [x - item.x, y - item.y];
      const across = dx * Math.cos(turn) - dy * Math.sin(turn);
      const along = dx * Math.sin(turn) + dy * Math.cos(turn);
      if (Math.abs(across) <= size.w / 2 && Math.abs(along) <= size.d / 2) return index;
    }
    return -1;
  }

  hit(px, py) {
    const [hx, hy] = this.handle();
    if (Math.hypot(px - hx, py - hy) <= CORNER_PX) return {kind: 'turn'};
    const [rx, ry] = this.room.project(this.shape.radar.x, this.shape.radar.y);
    if (Math.hypot(px - rx, py - ry) <= CORNER_PX + 4) return {kind: 'radar'};
    const corner = this.shape.outline.findIndex(([x, y]) => {
      const [cx, cy] = this.room.project(x, y);
      return Math.hypot(px - cx, py - cy) <= CORNER_PX;
    });
    if (corner >= 0) return {kind: 'corner', index: corner};
    const [x, y] = this.room.toWorld(px, py);
    const metres = Math.abs(this.room.project(1, 0)[0] - this.room.project(0, 0)[0]);
    const reach = WALL_PX / metres;
    const light = this.shape.lights.findIndex((strip) => {
      const line = stripLine(this.shape.outline, strip, STRIP_INSET_M);
      return line && nearestOnWall([x, y], ...line).distance <= reach * .8;
    });
    if (light >= 0) return {kind: 'light', index: light};
    const opening = this.shape.openings.findIndex((o) => {
      const [a, b] = this.walls[o.wall] ?? [];
      if (!a) return false;
      const near = nearestOnWall([x, y], a, b);
      return near.distance <= reach && near.along >= o.at && near.along <= o.at + o.width;
    });
    if (opening >= 0) return {kind: 'opening', index: opening};
    const wall = this.walls.findIndex(([a, b]) => nearestOnWall([x, y], a, b).distance <= reach);
    if (wall >= 0) return {kind: 'wall', index: wall};
    const item = this.itemAt(x, y);
    return item >= 0 ? {kind: 'item', index: item} : null;
  }

  down(event) {
    if (!this.open) return;
    event.preventDefault();
    document.activeElement?.blur();
    const {px, py} = this.point(event);
    const target = this.hit(px, py);
    this.selected = target?.kind === 'turn' ? {kind: 'radar'} : target;
    if (target) {
      this.canvas.setPointerCapture(event.pointerId);
      const [x, y] = this.room.toWorld(px, py);
      this.gesture = {...target, before: JSON.stringify(this.shape), moved: false, startX: x, startY: y};
    }
    this.onChange();
  }

  moveCorner(index, x, y, free) {
    const outline = this.shape.outline;
    const count = outline.length;
    let [nx, ny] = [snap(x), snap(y)];
    if (!free) {
      for (const neighbour of [outline[(index + 1) % count], outline[(index + count - 1) % count]]) {
        if (Math.abs(nx - neighbour[0]) <= ALIGN_M) nx = neighbour[0];
        if (Math.abs(ny - neighbour[1]) <= ALIGN_M) ny = neighbour[1];
      }
    }
    outline[index] = [nx, ny];
  }

  // A wall moves along its own normal and its ends slide on the walls either side, so right angles stay right.
  moveWall(gesture, x, y) {
    const original = JSON.parse(gesture.before).outline;
    const count = original.length;
    const i = gesture.index;
    const a = original[i];
    const b = original[(i + 1) % count];
    const before = original[(i + count - 1) % count];
    const after = original[(i + 2) % count];
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const normal = [(b[1] - a[1]) / length, -(b[0] - a[0]) / length];
    const push = snap((x - gesture.startX) * normal[0] + (y - gesture.startY) * normal[1]);
    const along = [b[0] - a[0], b[1] - a[1]];
    const shifted = [a[0] + normal[0] * push, a[1] + normal[1] * push];
    const newA = lineCross(shifted, along, a, [a[0] - before[0], a[1] - before[1]]) ?? shifted;
    const newB = lineCross(shifted, along, b, [after[0] - b[0], after[1] - b[1]]) ?? [b[0] + normal[0] * push, b[1] + normal[1] * push];
    const outline = this.shape.outline;
    outline[i] = newA.map(snap);
    outline[(i + 1) % count] = newB.map(snap);
  }

  move(event) {
    const gesture = this.gesture;
    if (!this.open || !gesture) return;
    const {px, py} = this.point(event);
    const [x, y] = this.room.toWorld(px, py);
    gesture.moved = true;
    if (gesture.kind === 'corner') this.moveCorner(gesture.index, x, y, event.altKey);
    else if (gesture.kind === 'wall') this.moveWall(gesture, x, y);
    else if (gesture.kind === 'item') Object.assign(this.shape.items[gesture.index], {x: snap(x), y: snap(y)});
    else if (gesture.kind === 'opening') this.slideOpening(gesture, x, y);
    else if (gesture.kind === 'light') this.slideLight(gesture, x, y);
    else if (gesture.kind === 'radar') {
      Object.assign(this.shape.radar, {x: snap(x), y: snap(y)});
      this.room.setRadar(this.shape.radar);
    } else if (gesture.kind === 'turn') {
      const {x: rx, y: ry} = this.shape.radar;
      const heading = Math.atan2(y - ry, x - rx) * 180 / Math.PI - 90;
      this.shape.radar.heading = event.altKey ? Math.round(heading) : Math.round(heading / TURN_STEP) * TURN_STEP;
      this.room.setRadar(this.shape.radar);
    }
    if (gesture.kind === 'corner' || gesture.kind === 'wall') this.checkShape();
    this.onChange();
  }

  // The width is the one it had when the drag began, as a strip's length is: from the current one, passing a short wall
  // shrank a 3.6 m window to 0.9 m for good (sixth review, 11/21)
  slideOpening(gesture, x, y) {
    const opening = this.shape.openings[gesture.index];
    const original = JSON.parse(gesture.before).openings[gesture.index];
    let best = {distance: Infinity};
    this.walls.forEach(([a, b], wall) => {
      const near = nearestOnWall([x, y], a, b);
      if (near.distance < best.distance) best = {...near, wall};
    });
    opening.wall = best.wall;
    opening.width = Math.min(original.width, Math.max(.3, best.length - .1));
    opening.at = snap(Math.max(0, Math.min(best.length - opening.width, best.along - opening.width / 2)));
  }

  // A strip slides along the walls by where it was grabbed, and hops to another wall if dragged there.
  slideLight(gesture, x, y) {
    const strip = this.shape.lights[gesture.index];
    const original = JSON.parse(gesture.before).lights[gesture.index];
    if (gesture.grab === undefined) {
      const [a, b] = this.walls[original.wall];
      gesture.grab = nearestOnWall([gesture.startX, gesture.startY], a, b).along - original.at;
    }
    let best = {distance: Infinity};
    this.walls.forEach(([a, b], wall) => {
      const near = nearestOnWall([x, y], a, b);
      if (near.distance < best.distance) best = {...near, wall};
    });
    strip.wall = best.wall;
    strip.length = Math.min(original.length, best.length);
    strip.at = snap(Math.max(0, Math.min(best.length - strip.length, best.along - gesture.grab)));
  }

  up(event) {
    const gesture = this.gesture;
    if (!this.open || !gesture) return;
    this.gesture = null;
    if (this.canvas.hasPointerCapture(event.pointerId)) this.canvas.releasePointerCapture(event.pointerId);
    if (!gesture.moved) return;
    // Only a corner or a wall can make a room that is not one; a bed or the radar moved while a wall problem stands is
    // kept. Undone, it is put back on the stage too: the radar's cover stayed where it had been dragged (sixth review)
    const walls = gesture.kind === 'corner' || gesture.kind === 'wall';
    if (walls && !this.checkShape()) {
      const problem = this.problem;
      this.shape = JSON.parse(gesture.before);
      this.problem = problem;
      this.settled();
      return;
    }
    if (walls) this.fitToWalls();
    this.edits += 1;
    this.past.push(gesture.before);
    if (this.past.length > UNDO_LIMIT) this.past.shift();
    this.future = [];
    this.settled();
  }

  // A double click on a wall adds a corner there.
  split(event) {
    if (!this.open) return;
    const {px, py} = this.point(event);
    const target = this.hit(px, py);
    if (target?.kind !== 'wall' || this.shape.outline.length >= 40) return;
    const [x, y] = this.room.toWorld(px, py);
    const [a, b] = this.walls[target.index];
    const near = nearestOnWall([x, y], a, b);
    this.change(() => {
      this.shape.outline.splice(target.index + 1, 0, near.point.map(snap));
      this.shape.openings = this.shape.openings.map((o) => {
        if (o.wall > target.index) return {...o, wall: o.wall + 1};
        if (o.wall === target.index && o.at >= near.along) return {...o, wall: o.wall + 1, at: Math.max(0, o.at - near.along)};
        return o;
      });
      // A strip across the new corner keeps the part before it.
      this.shape.lights = this.shape.lights.map((s) => {
        if (s.wall > target.index) return {...s, wall: s.wall + 1};
        if (s.wall !== target.index) return s;
        if (s.at >= near.along) return {...s, wall: s.wall + 1, at: snap(Math.max(0, s.at - near.along))};
        return {...s, length: snap(Math.max(SHORTEST_STRIP_M, Math.min(s.length, near.along - s.at)))};
      });
      this.fitToWalls();   // a door across the new corner keeps the part before it, as a strip does
      this.selected = {kind: 'corner', index: target.index + 1};
    });
  }

  // ---- drawing ----

  label(ctx, text, x, y, fill, color) {
    ctx.font = '700 15px Candara, "Trebuchet MS", "Segoe UI", sans-serif';
    ctx.textAlign = 'center';
    const width = ctx.measureText(text).width + 14;
    ctx.fillStyle = fill;
    ctx.beginPath();
    ctx.roundRect(x - width / 2, y - 11, width, 22, 11);
    ctx.fill();
    ctx.fillStyle = color;
    ctx.fillText(text, x, y + 5);
  }

  draw(ctx, room) {
    if (!this.shape) return;
    const picked = this.selected;
    this.shape.items.forEach((item, index) => this.drawItem(ctx, room, item, picked?.kind === 'item' && picked.index === index));
    this.walls.forEach(([a, b], index) => {
      const [ax, ay] = room.project(...a);
      const [bx, by] = room.project(...b);
      const chosen = picked?.kind === 'wall' && picked.index === index;
      ctx.beginPath();
      ctx.moveTo(ax, ay);
      ctx.lineTo(bx, by);
      ctx.strokeStyle = this.problem ? BAD : chosen ? CLAY : INK;
      ctx.lineWidth = chosen ? 8 : 6;
      ctx.stroke();
      this.label(ctx, `${Math.hypot(b[0] - a[0], b[1] - a[1]).toFixed(2)} m`, (ax + bx) / 2, (ay + by) / 2, CREAM, INK);
    });
    this.shape.openings.forEach((opening, index) => this.drawOpening(ctx, room, opening, picked?.kind === 'opening' && picked.index === index));
    this.shape.lights.forEach((strip, index) => this.drawLight(ctx, room, strip, picked?.kind === 'light' && picked.index === index));
    this.shape.outline.forEach(([x, y], index) => {
      const [cx, cy] = room.project(x, y);
      ctx.beginPath();
      ctx.arc(cx, cy, 8, 0, 2 * Math.PI);
      ctx.fillStyle = CREAM;
      ctx.fill();
      ctx.lineWidth = 3;
      ctx.strokeStyle = picked?.kind === 'corner' && picked.index === index ? CLAY : INK;
      ctx.stroke();
    });
    this.drawRadar(ctx, room, picked?.kind === 'radar');
  }

  drawItem(ctx, room, item, chosen) {
    const size = ITEMS[item.type];
    const [cx, cy] = room.project(item.x, item.y);
    const metres = Math.abs(room.project(1, 0)[0] - room.project(0, 0)[0]);
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(-item.turn * Math.PI / 180);
    ctx.beginPath();
    ctx.roundRect(-size.w * metres / 2, -size.d * metres / 2, size.w * metres, size.d * metres, 6);
    ctx.fillStyle = chosen ? 'rgba(198, 93, 53, .28)' : 'rgba(255, 246, 228, .16)';
    ctx.fill();
    ctx.strokeStyle = chosen ? CLAY : 'rgba(63, 42, 29, .45)';
    ctx.lineWidth = chosen ? 3 : 1.5;
    ctx.stroke();
    ctx.restore();
    if (chosen) this.label(ctx, size.name, cx, cy, CLAY, CREAM);
  }

  drawOpening(ctx, room, opening, chosen) {
    const wall = this.walls[opening.wall];
    if (!wall) return;
    const [a, b] = wall;
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const at = (distance) => room.project(a[0] + (b[0] - a[0]) * distance / length, a[1] + (b[1] - a[1]) * distance / length);
    const [x0, y0] = at(opening.at);
    const [x1, y1] = at(opening.at + opening.width);
    ctx.beginPath();
    ctx.moveTo(x0, y0);
    ctx.lineTo(x1, y1);
    ctx.lineWidth = chosen ? 10 : 8;
    ctx.strokeStyle = opening.type === 'door' ? '#e6ad34' : '#a5c8cc';
    ctx.stroke();
    if (chosen) this.label(ctx, opening.type === 'door' ? 'Door' : 'Window', (x0 + x1) / 2, (y0 + y1) / 2 - 18, CLAY, CREAM);
  }

  drawLight(ctx, room, strip, chosen) {
    const line = stripLine(this.shape.outline, strip, STRIP_INSET_M);
    if (!line) return;
    const [[x0, y0], [x1, y1]] = line.map(([x, y]) => room.project(x, y));
    ctx.save();
    ctx.lineCap = 'round';
    ctx.shadowColor = GLOW;
    ctx.shadowBlur = chosen ? 18 : 10;
    ctx.beginPath();
    ctx.moveTo(x0, y0);
    ctx.lineTo(x1, y1);
    ctx.lineWidth = chosen ? 7 : 5;
    ctx.strokeStyle = chosen ? CLAY : GLOW;
    ctx.stroke();
    ctx.restore();
    const pixels = Math.hypot(x1 - x0, y1 - y0);
    const dots = Math.min(strip.leds, Math.floor(pixels / STRIP_LED_PX));
    ctx.fillStyle = CREAM;
    for (let i = 0; i < dots; i++) {
      const along = (i + .5) / dots;
      ctx.beginPath();
      ctx.arc(x0 + (x1 - x0) * along, y0 + (y1 - y0) * along, 1.6, 0, 2 * Math.PI);
      ctx.fill();
    }
    if (chosen) this.label(ctx, `Light strip, ${strip.length.toFixed(2)} m`, (x0 + x1) / 2, (y0 + y1) / 2 - 20, CLAY, CREAM);
  }

  drawRadar(ctx, room, chosen) {
    const [cx, cy] = room.project(this.shape.radar.x, this.shape.radar.y);
    const [hx, hy] = this.handle();
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(hx, hy);
    ctx.lineWidth = 3;
    ctx.strokeStyle = CLAY;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(cx, cy, 13, 0, 2 * Math.PI);
    ctx.fillStyle = chosen ? CLAY : CREAM;
    ctx.fill();
    ctx.lineWidth = 3;
    ctx.strokeStyle = CLAY;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(hx, hy, 8, 0, 2 * Math.PI);
    ctx.fillStyle = CLAY;
    ctx.fill();
    this.label(ctx, 'Radar', cx, cy + 28, CLAY, CREAM);
    const {x, y, heading, range} = this.shape.radar;
    const look = (heading + 90) * Math.PI / 180;
    const [sx, sy] = room.project(x + Math.cos(look) * range * .45, y + Math.sin(look) * range * .45);
    this.label(ctx, 'The radar sees this', sx, sy, 'rgba(255, 246, 228, .9)', INK);
  }
}
