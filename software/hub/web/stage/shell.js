// A room of any shape, raised from its outline: floor, walls, doors, windows and furniture.
import * as THREE from 'three';
import {disposeTree} from './lines.js';
import {counterClockwise, stripLine} from '../geometry.js';
import {PIXELS} from '../light-effects.js';
import {FURNITURE, WOOD_FLOOR} from './furniture.js';
import {EASE_S, HIGH, M, STUB, THICK, door, eveningSky, painting, radarProp, shadowed, wainscot} from './model.js';

const BASE_MARGIN = .28;
const BASE_DEPTH = .24;
const SILL = .5;
const WINDOW_HEAD = 2.2;
const DOOR_HEAD = 2.13;
const WALLPAPER_M = 2.6;
const STRIP_GAP = .015;   // a light strip stands this far off the wall's face
const STRIP_BACK = new THREE.MeshStandardMaterial({color: 0x2e2621, roughness: .6});
const LED_OFF = new THREE.Color(0x4a3e35);

let wallpaper = null;
let sky = null;

function wallSkin() {
  if (!wallpaper) {
    wallpaper = painting(1024, 500, wainscot);
    wallpaper.wrapS = THREE.RepeatWrapping;
  }
  return new THREE.MeshStandardMaterial({map: wallpaper, roughness: .85, envMapIntensity: .2});
}

// The inner face of a wall piece, tiled by its place on the wall so the pattern runs through doors and windows.
function piece(from, to, low, high, skins) {
  const geometry = new THREE.BoxGeometry(to - from, high - low, THICK);
  const uv = geometry.attributes.uv;
  for (let i = 20; i < 24; i++) {
    uv.setXY(i, (from + (1 - uv.getX(i)) * (to - from)) / WALLPAPER_M, (low + uv.getY(i) * (high - low)) / HIGH);
  }
  const mesh = shadowed(new THREE.Mesh(geometry, skins));
  mesh.position.set((from + to) / 2, (low + high) / 2, 0);
  return mesh;
}

function windowPane(group, from, to) {
  const width = to - from;
  sky ??= painting(840, 380, eveningSky);
  const view = new THREE.Mesh(new THREE.PlaneGeometry(width, WINDOW_HEAD - SILL), new THREE.MeshStandardMaterial({map: sky, roughness: .85, envMapIntensity: .2}));
  view.position.set((from + to) / 2, (SILL + WINDOW_HEAD) / 2, THICK / 2 + .02);
  view.rotation.y = Math.PI;
  group.add(view);
  const bars = Math.max(1, Math.round(width / 1.2));
  for (let i = 0; i <= bars; i++) {
    const bar = shadowed(new THREE.Mesh(new THREE.BoxGeometry(.06, WINDOW_HEAD - SILL, .07), M.oak));
    bar.position.set(from + i / bars * width, (SILL + WINDOW_HEAD) / 2, 0);
    group.add(bar);
  }
}

function buildWall(a, b, openings, skins) {
  const group = new THREE.Group();
  const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
  group.position.set(a[0], 0, -a[1]);
  group.rotation.y = Math.atan2(b[1] - a[1], b[0] - a[0]);
  const solid = (from, to) => {
    if (to - from < .01) return;
    group.add(piece(from, to, 0, HIGH, skins));
  };
  let cursor = -THICK / 2;
  const sorted = openings.slice().sort((p, q) => p.at - q.at);
  for (const opening of sorted) {
    const from = Math.max(.05, Math.min(opening.at, length - .3));
    const to = Math.min(length - .05, from + opening.width);
    if (from < cursor) continue;
    solid(cursor, from);
    if (opening.type === 'window') {
      group.add(piece(from, to, 0, SILL, skins), piece(from, to, WINDOW_HEAD, HIGH, skins));
      windowPane(group, from, to);
    } else {
      group.add(piece(from, to, DOOR_HEAD, HIGH, skins));
      door(group, M.clay, to - from, DOOR_HEAD, to, 0, -1.05);
    }
    cursor = to;
  }
  solid(cursor, length + THICK / 2);
  const rail = shadowed(new THREE.Mesh(new THREE.BoxGeometry(length + THICK, .035, THICK), M.birch));
  rail.position.set(length / 2, HIGH + .018, 0);
  group.add(rail);
  const dx = (b[0] - a[0]) / (length || 1);
  const dy = (b[1] - a[1]) / (length || 1);
  return {group, normal: [dy, -dx], center: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], level: 1};
}

function outset(outline, margin) {
  const count = outline.length;
  return outline.map((point, index) => {
    const before = outline[(index + count - 1) % count];
    const after = outline[(index + 1) % count];
    const inA = Math.hypot(point[0] - before[0], point[1] - before[1]) || 1;
    const inB = Math.hypot(after[0] - point[0], after[1] - point[1]) || 1;
    const nA = [(point[1] - before[1]) / inA, -(point[0] - before[0]) / inA];
    const nB = [(after[1] - point[1]) / inB, -(after[0] - point[0]) / inB];
    const nx = nA[0] + nB[0];
    const ny = nA[1] + nB[1];
    const size = Math.hypot(nx, ny) || 1;
    const stretch = Math.min(2, 1 / Math.max(.3, (nx * nA[0] + ny * nA[1]) / size));
    return [point[0] + nx / size * margin * stretch, point[1] + ny / size * margin * stretch];
  });
}

const planShape = (points) => new THREE.Shape(points.map(([x, y]) => new THREE.Vector2(x, y)));

export function grid(room, x0, x1, y0, y1) {
  const points = [];
  for (let x = Math.ceil(x0); x <= x1; x++) points.push(x, .026, -y0, x, .026, -y1);
  for (let y = Math.ceil(y0); y <= y1; y++) points.push(x0, .026, -y, x1, .026, -y);
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
  const lines = new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({color: 0x5b3a22, transparent: true, opacity: .32, toneMapped: false}));
  lines.visible = false;
  room.add(lines);
  return lines;
}

export function buildShell(scene, shape, box) {
  const room = new THREE.Group();
  scene.add(room);
  const outline = counterClockwise(shape.outline);
  const reversed = outline[0] !== shape.outline[0];
  const lastWall = shape.outline.length - 1;

  const base = new THREE.Mesh(new THREE.ExtrudeGeometry(planShape(outset(outline, BASE_MARGIN)), {depth: BASE_DEPTH, bevelEnabled: false}), [M.birch, M.ply]);
  base.rotation.x = -Math.PI / 2;
  base.position.y = -BASE_DEPTH;
  base.receiveShadow = true;
  room.add(base);
  const floor = new THREE.Mesh(new THREE.ShapeGeometry(planShape(outline)), new THREE.MeshStandardMaterial({map: WOOD_FLOOR(), roughness: .66, envMapIntensity: .2}));
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = .002;
  floor.receiveShadow = true;
  room.add(floor);

  const skins = [M.cream, M.cream, M.birch, M.birch, M.cream, wallSkin()];
  const walls = outline.map((a, index) => {
    const original = reversed ? (lastWall - index + lastWall) % shape.outline.length : index;
    const b = outline[(index + 1) % outline.length];
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const openings = (shape.openings ?? []).filter((o) => o.wall === original)
      .map((o) => (reversed ? {...o, at: length - o.at - o.width} : o));
    const wall = buildWall(a, b, openings, skins);
    room.add(wall.group);
    return wall;
  });

  // Light strips on the inside face of their wall, at their height: a backing and the light node's LEDs along it, from
  // the end where the strip starts. The LEDs stand proud of the backing on both sides, so either side can face the room.
  const strips = [];
  const colour = new THREE.Color();
  for (const strip of shape.lights ?? []) {
    const line = stripLine(shape.outline, strip, THICK / 2 + STRIP_GAP);
    if (!line) continue;
    const [[x0, y0], [x1, y1]] = line;
    const length = Math.hypot(x1 - x0, y1 - y0);
    const group = new THREE.Group();
    group.add(new THREE.Mesh(new THREE.BoxGeometry(length, .045, .014), STRIP_BACK));   // drawn a little larger than life, to read
    const leds = new THREE.InstancedMesh(new THREE.BoxGeometry(length / PIXELS * .7, .032, .026), new THREE.MeshBasicMaterial({toneMapped: false}), PIXELS);
    const place = new THREE.Matrix4();
    for (let i = 0; i < PIXELS; i += 1) {
      leds.setMatrixAt(i, place.makeTranslation(-length / 2 + (i + .5) * length / PIXELS, 0, 0));
      leds.setColorAt(i, LED_OFF);
    }
    group.add(leds);
    group.position.set((x0 + x1) / 2, Math.max(.02, strip.height), -(y0 + y1) / 2);
    group.rotation.y = Math.atan2(y1 - y0, x1 - x0);
    room.add(group);
    strips.push(leds);
  }

  for (const item of shape.items ?? []) {
    const group = new THREE.Group();
    FURNITURE[item.type]?.(group);
    group.position.set(item.x, 0, -item.y);
    group.rotation.y = (item.turn ?? 0) * Math.PI / 180;
    room.add(group);
  }

  const radar = radarProp();
  radar.position.set(shape.radar.x, 0, -shape.radar.y);
  radar.rotation.y = shape.radar.heading * Math.PI / 180;
  room.add(radar);
  const lines = grid(room, box.x0, box.x1, box.y0, box.y1);

  return {
    showGrid(shown) {
      lines.visible = shown;
    },
    setCurtain() {},
    // pixels: 0 to 1 a channel, from the start of the strip; the same on every strip, as one light node drives them
    paintStrips(pixels) {
      for (const leds of strips) {
        pixels.forEach((pixel, i) => leds.setColorAt(i, Math.max(...pixel) > .02 ? colour.setRGB(...pixel, THREE.SRGBColorSpace) : LED_OFF));
        leds.instanceColor.needsUpdate = true;
      }
    },
    update(camera, dt) {
      for (const wall of walls) {
        const facing = (camera.position.x - wall.center[0]) * wall.normal[0] + (-camera.position.z - wall.center[1]) * wall.normal[1];
        const target = facing > .05 ? STUB : 1;
        wall.level += (target - wall.level) * (1 - Math.exp(-dt / EASE_S));
        wall.group.scale.y = wall.level;
      }
    },
    remove() {
      scene.remove(room);
      disposeTree(room);   // its paints and the LED strips' buffers too (B-130)
    },
  };
}
