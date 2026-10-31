// A hotel room as a porcelain model on an enamel plate, in radar coordinates: x to the radar's right,
// y away from it. The furniture is a design model. Only the tracks and zones are measured.
import * as THREE from 'three';

const THICK = .14;
const HIGH = 2.5;
const CUT = 1.05;
const STUB = .12;
const EASE_S = .18;

export const ROOM = {x0: -4, x1: 4, y0: 0, y1: 6};

const mat = (color, roughness = .7, extra = {}) => new THREE.MeshStandardMaterial({color, roughness, envMapIntensity: .32, ...extra});
const M = {
  wall: mat(0xe9e6dc, .7),
  white: mat(0xf5f3ec, .84),
  soft: mat(0xc9ced9, .78),
  grey: mat(0x98a0b2, .62),
  cap: mat(0x0a1230, .5),
  floor: mat(0x0c1640, .42, {envMapIntensity: .55}),
  tile: mat(0x142055, .34, {envMapIntensity: .55}),
  rug: mat(0xb9bfce, .96),
  blanket: mat(0x2a49a6, .86),
  metal: mat(0xcfd4dd, .32, {metalness: .7}),
  board: mat(0xd2242c, .5),
  glass: new THREE.MeshStandardMaterial({color: 0xcfe0ff, roughness: .08, transparent: true, opacity: .22, depthWrite: false}),
};

function shadowed(mesh) {
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  return mesh;
}

function softGeometry(w, h, d, r = .03) {
  const bevel = Math.min(r, h / 2 - .001, w / 2 - .001, d / 2 - .001);
  const x = w / 2 - bevel;
  const z = d / 2 - bevel;
  const c = Math.min(r, x, z) * .6;
  const shape = new THREE.Shape();
  shape.moveTo(-x + c, -z);
  shape.lineTo(x - c, -z);
  shape.quadraticCurveTo(x, -z, x, -z + c);
  shape.lineTo(x, z - c);
  shape.quadraticCurveTo(x, z, x - c, z);
  shape.lineTo(-x + c, z);
  shape.quadraticCurveTo(-x, z, -x, z - c);
  shape.lineTo(-x, -z + c);
  shape.quadraticCurveTo(-x, -z, -x + c, -z);
  const geometry = new THREE.ExtrudeGeometry(shape, {depth: Math.max(h - 2 * bevel, .001), bevelEnabled: true,
    bevelSize: bevel, bevelThickness: bevel, bevelSegments: 3, curveSegments: 6});
  geometry.rotateX(-Math.PI / 2);
  geometry.translate(0, bevel, 0);
  return geometry;
}

// Placed by floor point and height above the floor, with the box's base at that height.
function soft(parent, material, w, h, d, x, y, base = 0, r = .03) {
  const mesh = shadowed(new THREE.Mesh(softGeometry(w, h, d, r), material));
  mesh.position.set(x, base, -y);
  parent.add(mesh);
  return mesh;
}

function cylinder(parent, material, top, bottom, h, x, y, base = 0) {
  const mesh = shadowed(new THREE.Mesh(new THREE.CylinderGeometry(top, bottom, h, 28), material));
  mesh.position.set(x, base + h / 2, -y);
  parent.add(mesh);
  return mesh;
}

function buildWall({a, b, normal, gaps = [], height = HIGH, drops = true}) {
  const group = new THREE.Group();
  const flat = a[1] === b[1];
  const fixed = flat ? a[1] : a[0];
  const [start, end] = flat ? [a[0], b[0]] : [a[1], b[1]];
  const piece = (from, to, low, high, material) => {
    const length = to - from;
    const mesh = shadowed(new THREE.Mesh(new THREE.BoxGeometry(flat ? length : THICK, high - low, flat ? THICK : length), material));
    mesh.position.set(flat ? (from + to) / 2 : fixed, (low + high) / 2, -(flat ? fixed : (from + to) / 2));
    group.add(mesh);
  };
  const solid = (from, to) => {
    piece(from, to, 0, height, M.wall);
    piece(from - THICK / 2, to + THICK / 2, height, height + .03, M.cap);
  };
  let cursor = start;
  for (const gap of gaps) {
    solid(cursor, gap.from);
    if (gap.sill) piece(gap.from, gap.to, 0, gap.sill, M.wall);
    if (gap.head < height) {
      piece(gap.from, gap.to, gap.head, height, M.wall);
      piece(gap.from, gap.to, height, height + .03, M.cap);
    }
    cursor = gap.to;
  }
  solid(cursor, end);
  return {group, normal, drops, level: 1, height, center: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]};
}

function door(parent, material, width, height, hingeX, hingeY, angle) {
  const pivot = new THREE.Group();
  pivot.position.set(hingeX, 0, -hingeY);
  pivot.rotation.y = angle;
  const panel = shadowed(new THREE.Mesh(new THREE.BoxGeometry(width, height, .05), material));
  panel.position.set(-width / 2, height / 2, 0);
  pivot.add(panel);
  parent.add(pivot);
}

function curtain(parent) {
  const pleats = 34;
  const mesh = new THREE.InstancedMesh(new THREE.CylinderGeometry(.055, .055, 2.1, 10), M.soft, pleats);
  mesh.castShadow = true;
  const place = new THREE.Matrix4();
  for (let i = 0; i < pleats; i++) {
    const y = i < pleats / 2 ? .92 + i * .046 : 3.55 + (i - pleats / 2) * .046;
    place.makeTranslation(-3.84 + (i % 2) * .05, 1.2, -y);
    mesh.setMatrixAt(i, place);
  }
  parent.add(mesh);
  const rail = cylinder(parent, M.metal, .012, .012, 4.3, -3.84, 3, 0);
  rail.rotation.x = Math.PI / 2;
  rail.position.y = 2.28;
}

function bed(room) {
  const c = -1.6;
  soft(room, M.soft, 2.36, 1.2, .1, c, 5.87, 0, .04);
  soft(room, M.grey, 2.05, .24, 2.1, c, 4.8, .02, .03);
  soft(room, M.white, 1.98, .26, 2.05, c, 4.8, .25, .07);
  soft(room, M.white, 2.04, .08, 1.5, c, 4.42, .49, .04);
  soft(room, M.blanket, 2.08, .05, .58, c, 4.1, .55, .025);
  for (const [dx, y, w] of [[-.55, 5.5, .8], [.55, 5.5, .8], [-.5, 5.27, .7], [.5, 5.27, .7]]) {
    soft(room, M.white, w, .17, .34, c + dx, y, .51, .08);
  }
  soft(room, M.blanket, .95, .15, .22, c, 5.02, .51, .07);
  for (const x of [c - 1.44, c + 1.44]) {
    soft(room, M.wall, .5, .5, .46, x, 5.66);
    cylinder(room, M.metal, .025, .045, .18, x, 5.66, .5);
    cylinder(room, M.white, .1, .14, .17, x, 5.66, .68);
  }
}

function desk(room) {
  soft(room, M.wall, 2.3, .05, .62, -2.5, .34, .72, .02);
  for (const x of [-3.58, -1.42]) soft(room, M.soft, .05, .72, .56, x, .34);
  soft(room, M.soft, .46, .07, .46, -2.2, .78, .44, .03);
  soft(room, M.soft, .46, .4, .06, -2.2, .56, .5, .03);
  cylinder(room, M.metal, .02, .03, .44, -2.2, .78);
  // The computer running the Hub and the gateway board stand where the data line ends.
  soft(room, M.grey, .34, .015, .24, -3.05, .34, .77, .006);
  const screen = soft(room, M.cap, .34, .22, .012, -3.05, .22, .78, .004);
  screen.rotation.x = -.18;
  soft(room, M.grey, .15, .02, .1, -1.85, .34, .77, .004);
}

function furnishings(room) {
  soft(room, M.rug, 3.5, .018, 3.1, -1.6, 4.2, 0, .009);
  soft(room, M.wall, 2.3, .46, .42, 1.95, .24, 0, .03);
  soft(room, M.cap, 1.4, .05, .1, 1.95, .24, .46, .02);
  soft(room, M.soft, 1.3, .44, .42, 3.72, 2.75, 0, .03);
  soft(room, M.soft, .74, .4, .74, -3.2, 1.2, 0, .1);
  soft(room, M.soft, .74, .46, .16, -3.2, 1.5, .4, .07);
  soft(room, M.white, .42, .12, .42, -3.2, 1.2, .4, .05);
}

function bathroom(room) {
  soft(room, M.wall, 1.5, .82, .54, 2.25, 5.65, 0, .03);
  cylinder(room, M.white, .2, .16, .05, 2.25, 5.65, .82);
  cylinder(room, M.metal, .012, .012, .16, 2.25, 5.84, .84);
  soft(room, M.white, .42, .34, .56, 3.72, 3.92, 0, .12);
  soft(room, M.white, .2, .46, .46, 3.88, 3.92, .3, .05);
  soft(room, M.soft, 1.02, .05, 1.42, 3.46, 5.22);
  const front = new THREE.Mesh(new THREE.BoxGeometry(1, 2, .012), M.glass);
  front.position.set(3.46, 1, -4.5);
  const side = new THREE.Mesh(new THREE.BoxGeometry(.012, 2, 1.4), M.glass);
  side.position.set(2.95, 1, -5.2);
  room.add(front, side);
  cylinder(room, M.metal, .014, .014, 1.9, 3.92, 5.88);
  cylinder(room, M.metal, .11, .11, .02, 3.72, 5.7, 1.9);
  soft(room, M.white, .8, .02, .5, 2.42, 3.92, 0, .01);
}

export function buildRoom(scene) {
  const room = new THREE.Group();
  scene.add(room);

  const plate = shadowed(new THREE.Mesh(new THREE.BoxGeometry(8.76, .24, 6.76), M.wall));
  plate.position.set(0, -.121, -3);
  room.add(plate);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(8, 6), M.floor);
  floor.rotation.x = -Math.PI / 2;
  floor.position.set(0, .001, -3);
  floor.receiveShadow = true;
  room.add(floor);
  const tile = new THREE.Mesh(new THREE.PlaneGeometry(2.6, 2.6), M.tile);
  tile.rotation.x = -Math.PI / 2;
  tile.position.set(2.7, .003, -4.7);
  tile.receiveShadow = true;
  room.add(tile);

  const walls = [
    buildWall({a: [-4, 0], b: [4, 0], normal: [0, -1]}),
    buildWall({a: [-4, 6], b: [4, 6], normal: [0, 1]}),
    buildWall({a: [-4, 0], b: [-4, 6], normal: [-1, 0], gaps: [{from: .9, to: 5.1, sill: .35, head: 2.25}]}),
    buildWall({a: [4, 0], b: [4, 6], normal: [1, 0], gaps: [{from: 1, to: 1.95, head: 2.15}]}),
    buildWall({a: [1.4, 3.4], b: [1.4, 6], normal: [-1, 0], height: CUT, drops: false}),
    buildWall({a: [1.4, 3.4], b: [4, 3.4], normal: [0, -1], height: CUT, drops: false, gaps: [{from: 2, to: 2.85, head: 2.1}]}),
  ];
  for (const wall of walls) room.add(wall.group);

  const pane = new THREE.Mesh(new THREE.BoxGeometry(.02, 1.9, 4.2), M.glass);
  pane.position.set(-4, 1.3, -3);
  walls[2].group.add(pane);
  curtain(walls[2].group);
  door(walls[3].group, M.white, .95, 2.13, 4, -1.95, Math.PI / 2 + 1.05);
  door(room, M.white, .85, CUT, 2.85, 3.4, -1.25);

  bed(room);
  desk(room);
  furnishings(room);
  bathroom(room);

  // Radar on its stand, facing into the room.
  soft(room, M.grey, .3, .03, .22, 0, .12);
  cylinder(room, M.metal, .012, .016, .86, 0, .12, .03);
  soft(room, M.board, .15, .11, .025, 0, .13, .86, .006);

  return {
    update(camera, dt) {
      const ease = 1 - Math.exp(-dt / EASE_S);
      for (const wall of walls) {
        if (!wall.drops) continue;
        const facing = (camera.position.x - wall.center[0]) * wall.normal[0]
          + (-camera.position.z - wall.center[1]) * wall.normal[1];
        const target = facing > .05 ? STUB : 1;
        wall.level += (target - wall.level) * ease;
        wall.group.scale.y = wall.level;
      }
    },
  };
}
