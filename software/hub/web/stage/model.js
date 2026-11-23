// The room as a wooden toy house, in radar coordinates: x to the radar's right, y away from it.
// The furniture is a design model. Only the figures and the areas come from measurements.
import * as THREE from 'three';

export const THICK = .14;
export const HIGH = 2.5;
const PEAK = 1.3;
const CUT = 1.05;
export const STUB = .1;
export const EASE_S = .18;
const REVEAL_STEP_MS = 110;
const REVEAL_EASE_S = .28;
const FLOOR_PX_PER_M = 256;

export const ROOM = {x0: -4, x1: 4, y0: 0, y1: 6};

const paint = (color, roughness = .84) => new THREE.MeshStandardMaterial({color, roughness, envMapIntensity: .2});
export const M = {
  cream: paint(0xf8e7c9),
  milk: paint(0xfff6e4),
  birch: paint(0xefd4a4, .72),
  ply: paint(0xc99a5e, .8),
  oak: paint(0xcf9554, .66),
  walnut: paint(0x7d4c30, .6),
  clay: paint(0xc65d35),
  mustard: paint(0xe6ad34),
  sage: paint(0x93ab7b),
  leaf: paint(0x6d9157),
  moss: paint(0x56794a),
  sky: paint(0xa5c8cc),
  ink: paint(0x4a2f21, .5),
  lit: new THREE.MeshBasicMaterial({color: 0xffe2a6, toneMapped: false}),
  glass: new THREE.MeshStandardMaterial({color: 0xdcebe6, roughness: .1, transparent: true, opacity: .22, depthWrite: false}),
};

export function shadowed(mesh) {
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
export function soft(parent, material, w, h, d, x, y, base = 0, r = .03) {
  const mesh = shadowed(new THREE.Mesh(softGeometry(w, h, d, r), material));
  mesh.position.set(x, base, -y);
  parent.add(mesh);
  return mesh;
}

export function cylinder(parent, material, top, bottom, h, x, y, base = 0) {
  const mesh = shadowed(new THREE.Mesh(new THREE.CylinderGeometry(top, bottom, h, 28), material));
  mesh.position.set(x, base + h / 2, -y);
  parent.add(mesh);
  return mesh;
}

export function ball(parent, material, radius, x, y, base) {
  const mesh = shadowed(new THREE.Mesh(new THREE.SphereGeometry(radius, 20, 14), material));
  mesh.position.set(x, base, -y);
  parent.add(mesh);
  return mesh;
}

export function painting(width, height, draw) {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  draw(canvas.getContext('2d'), width, height);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 8;
  return texture;
}

// The same grain and the same planks on every run.
// A painting of this build of the sample room alone, given back when the room is taken down: kept, each rebuild
// (Undo my changes, leaving a draft, back to the sample room) left about 25 MB of textures on the GPU (sixth review)
function fresh(width, height, draw) {
  const texture = painting(width, height, draw);
  texture.userData.built = true;
  return texture;
}

function seeded(seed) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function oakPlanks(ctx, width, height) {
  const random = seeded(7);
  const rows = 19;
  const row = height / rows;
  for (let r = 0; r < rows; r++) {
    let x = -random() * 500;
    while (x < width) {
      const length = 420 + random() * 520;
      const tone = random();
      ctx.fillStyle = `hsl(${30 + tone * 5}, ${50 + tone * 8}%, ${58 + tone * 9}%)`;
      ctx.fillRect(x, r * row, length, row);
      ctx.strokeStyle = 'rgba(96, 58, 28, .12)';
      ctx.lineWidth = 1.2;
      for (let g = 0; g < 8; g++) {
        const y = r * row + random() * row;
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.bezierCurveTo(x + length * .3, y + (random() - .5) * 9, x + length * .7, y + (random() - .5) * 9, x + length, y + (random() - .5) * 7);
        ctx.stroke();
      }
      ctx.fillStyle = 'rgba(70, 40, 20, .4)';
      ctx.fillRect(x + length - 2, r * row, 2, row);
      x += length;
    }
    ctx.fillStyle = 'rgba(70, 40, 20, .34)';
    ctx.fillRect(0, r * row, width, 2);
  }
}

function checkTiles(ctx, width, height) {
  const size = width / 6;
  for (let x = 0; x < 6; x++) {
    for (let y = 0; y < 6; y++) {
      ctx.fillStyle = (x + y) % 2 ? '#a5c8cc' : '#fff6e4';
      ctx.fillRect(x * size, y * size, size, size);
    }
  }
  ctx.strokeStyle = 'rgba(120, 100, 80, .35)';
  ctx.lineWidth = 2;
  for (let i = 0; i <= 6; i++) {
    ctx.beginPath();
    ctx.moveTo(i * size, 0);
    ctx.lineTo(i * size, height);
    ctx.moveTo(0, i * size);
    ctx.lineTo(width, i * size);
    ctx.stroke();
  }
}

export function stripedRug(ctx, width, height) {
  const bands = [['#f8e7c9', 26], ['#c65d35', 12], ['#f8e7c9', 40], ['#e6ad34', 8], ['#f8e7c9', 40], ['#93ab7b', 12]];
  ctx.fillStyle = '#f8e7c9';
  ctx.fillRect(0, 0, width, height);
  let x = 0;
  for (let i = 0; x < width; i++) {
    const [color, size] = bands[i % bands.length];
    ctx.fillStyle = color;
    ctx.fillRect(x, 0, size, height);
    x += size;
  }
  ctx.fillStyle = 'rgba(90, 60, 30, .06)';
  for (let y = 0; y < height; y += 4) ctx.fillRect(0, y, width, 1.5);
}

export function patchwork(ctx, width, height) {
  const random = seeded(23);
  const inks = ['#e6ad34', '#c65d35', '#93ab7b', '#f8e7c9', '#e6ad34', '#a5c8cc'];
  const size = width / 6;
  for (let x = 0; x < 6; x++) {
    for (let y = 0; y < 5; y++) {
      ctx.fillStyle = inks[Math.floor(random() * inks.length)];
      ctx.fillRect(x * size, y * size, size, size);
    }
  }
  ctx.strokeStyle = 'rgba(255, 246, 228, .85)';
  ctx.setLineDash([8, 7]);
  ctx.lineWidth = 3;
  for (let i = 1; i < 6; i++) {
    ctx.beginPath();
    ctx.moveTo(i * size, 0);
    ctx.lineTo(i * size, height);
    ctx.moveTo(0, i * size);
    ctx.lineTo(width, i * size);
    ctx.stroke();
  }
}

export function wainscot(ctx, width, height) {
  ctx.fillStyle = '#93ab7b';
  ctx.fillRect(0, 0, width, height);
  const rail = height * .62;
  ctx.fillStyle = '#fff1d8';
  ctx.fillRect(0, rail, width, height - rail);
  ctx.fillStyle = 'rgba(120, 90, 60, .24)';
  for (let x = 0; x < width; x += 54) ctx.fillRect(x, rail, 3, height - rail);
  ctx.fillStyle = '#efd4a4';
  ctx.fillRect(0, rail - 10, width, 14);
}

function bathTiles(ctx, width, height) {
  ctx.fillStyle = '#d3e3e0';
  ctx.fillRect(0, 0, width, height);
  ctx.strokeStyle = 'rgba(255, 255, 255, .9)';
  ctx.lineWidth = 3;
  for (let y = 0; y < height; y += 40) {
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
    for (let x = (y / 40) % 2 * 40; x < width; x += 80) {
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(x, y + 40);
      ctx.stroke();
    }
  }
}

export function eveningSky(ctx, width, height) {
  const sky = ctx.createLinearGradient(0, 0, 0, height);
  sky.addColorStop(0, '#f6c98a');
  sky.addColorStop(.7, '#fbe6bd');
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, width, height);
  ctx.fillStyle = '#fff3cf';
  ctx.beginPath();
  ctx.arc(width * .62, height * .42, height * .13, 0, 2 * Math.PI);
  ctx.fill();
  for (const [color, top, wave] of [['#a9bd8f', .68, 40], ['#7f9f68', .8, 60]]) {
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.moveTo(0, height);
    for (let x = 0; x <= width; x += 20) ctx.lineTo(x, height * top + Math.sin(x / width * 9) * wave * .5);
    ctx.lineTo(width, height);
    ctx.fill();
  }
}

function littleHouse(ctx, width, height) {
  ctx.fillStyle = '#fff6e4';
  ctx.fillRect(0, 0, width, height);
  ctx.fillStyle = '#e6ad34';
  ctx.beginPath();
  ctx.arc(width * .76, height * .3, 34, 0, 2 * Math.PI);
  ctx.fill();
  ctx.fillStyle = '#93ab7b';
  ctx.beginPath();
  ctx.ellipse(width * .5, height * 1.05, width * .62, height * .36, 0, 0, 2 * Math.PI);
  ctx.fill();
  ctx.fillStyle = '#c65d35';
  ctx.beginPath();
  ctx.moveTo(width * .28, height * .56);
  ctx.lineTo(width * .46, height * .3);
  ctx.lineTo(width * .64, height * .56);
  ctx.fill();
  ctx.fillStyle = '#f8e7c9';
  ctx.fillRect(width * .32, height * .56, width * .28, height * .26);
  ctx.fillStyle = '#7d4c30';
  ctx.fillRect(width * .43, height * .66, width * .07, height * .16);
}

function picture(parent, texture, w, h, x, y, base) {
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshStandardMaterial({map: texture, roughness: .85, envMapIntensity: .2}));
  mesh.position.set(x, base, -y);
  parent.add(mesh);
  return mesh;
}

// Soft darkening where things meet the floor, which the shadow map alone leaves too clean.
function shadeTexture(draw) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 128;
  const ctx = canvas.getContext('2d');
  if (ctx) draw(ctx);   // made as this module loads: without 2D graphics it kept the whole page from starting
  return new THREE.CanvasTexture(canvas);
}

const contactTexture = shadeTexture((ctx) => {
  ctx.filter = 'blur(14px)';
  ctx.fillStyle = '#3e2412';
  ctx.fillRect(26, 26, 76, 76);
});
const edgeTexture = shadeTexture((ctx) => {
  const gradient = ctx.createLinearGradient(0, 0, 0, 128);
  gradient.addColorStop(0, 'rgba(62,36,18,1)');
  gradient.addColorStop(1, 'rgba(62,36,18,0)');
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, 128, 128);
});

export const glowTexture = shadeTexture((ctx) => {
  const gradient = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
  gradient.addColorStop(0, 'rgba(255,255,255,1)');
  gradient.addColorStop(.45, 'rgba(255,255,255,.45)');
  gradient.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, 128, 128);
});

export const areaTexture = shadeTexture((ctx) => {
  ctx.filter = 'blur(10px)';
  ctx.fillStyle = '#fff';
  ctx.fillRect(16, 16, 96, 96);
});

function shade(parent, texture, opacity, w, d, x, y, turn = 0, height = .009) {
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w, d),
    new THREE.MeshBasicMaterial({map: texture, transparent: true, opacity, depthWrite: false, toneMapped: false}));
  mesh.material.userData.built = true;   // its own paint, over a shared picture: let go with the room (Codex's P2F)
  mesh.rotation.set(-Math.PI / 2, 0, turn);
  mesh.position.set(x, height, -y);
  parent.add(mesh);
}

export function contact(parent, w, d, x, y, opacity = .42) {
  shade(parent, contactTexture, opacity, w * 1.5, d * 1.5, x, y);
}

export function flat(parent, texture, w, d, x, y, height) {
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w, d), new THREE.MeshStandardMaterial({map: texture, roughness: .9, envMapIntensity: .2}));
  mesh.rotation.x = -Math.PI / 2;
  mesh.position.set(x, height, -y);
  mesh.receiveShadow = true;
  parent.add(mesh);
  return mesh;
}

function buildWall({a, b, normal, gaps = [], height = HIGH, drops = true, material = M.cream}) {
  const group = new THREE.Group();
  const horizontal = a[1] === b[1];
  const fixed = horizontal ? a[1] : a[0];
  const [start, end] = horizontal ? [a[0], b[0]] : [a[1], b[1]];
  const piece = (from, to, low, high, skin) => {
    const length = to - from;
    const mesh = shadowed(new THREE.Mesh(new THREE.BoxGeometry(horizontal ? length : THICK, high - low, horizontal ? THICK : length), skin));
    mesh.position.set(horizontal ? (from + to) / 2 : fixed, (low + high) / 2, -(horizontal ? fixed : (from + to) / 2));
    group.add(mesh);
  };
  const solid = (from, to) => {
    piece(from, to, 0, height, material);
    piece(from - THICK / 2, to + THICK / 2, height, height + .035, M.birch);
  };
  let cursor = start;
  for (const gap of gaps) {
    solid(cursor, gap.from);
    if (gap.sill) piece(gap.from, gap.to, 0, gap.sill, material);
    if (gap.head < height) {
      piece(gap.from, gap.to, gap.head, height, material);
      piece(gap.from, gap.to, height, height + .035, M.birch);
    }
    cursor = gap.to;
  }
  solid(cursor, end);
  return {group, normal, drops, level: 1, center: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]};
}

// The back wall rises to a point with a lit round window, so the room reads as a house at once.
function gable(parent) {
  const half = 4 + THICK / 2;
  const shape = new THREE.Shape();
  shape.moveTo(-half, 0);
  shape.lineTo(half, 0);
  shape.lineTo(0, PEAK);
  shape.closePath();
  const mesh = shadowed(new THREE.Mesh(new THREE.ExtrudeGeometry(shape, {depth: THICK, bevelEnabled: false}), M.clay));
  mesh.position.set(0, HIGH + .035, -6 - THICK / 2);
  parent.add(mesh);
  const face = -6 + THICK / 2 + .004;
  const frame = new THREE.Mesh(new THREE.CircleGeometry(.33, 36), M.birch);
  frame.position.set(0, HIGH + .5, face);
  const window = new THREE.Mesh(new THREE.CircleGeometry(.26, 36), M.lit);
  window.position.set(0, HIGH + .5, face + .004);
  parent.add(frame, window);
  const length = Math.hypot(half, PEAK);
  const tilt = Math.atan2(PEAK, half);
  for (const side of [-1, 1]) {
    const beam = shadowed(new THREE.Mesh(new THREE.BoxGeometry(length + .3, .13, THICK + .22), M.birch));
    beam.position.set(side * half / 2, HIGH + PEAK / 2 + .1, -6);
    beam.rotation.z = -side * tilt;
    parent.add(beam);
  }
}

export function door(parent, material, width, height, hingeX, hingeY, angle) {
  const pivot = new THREE.Group();
  pivot.position.set(hingeX, 0, -hingeY);
  pivot.rotation.y = angle;
  const panel = shadowed(new THREE.Mesh(new THREE.BoxGeometry(width, height, .06), material));
  panel.position.set(-width / 2, height / 2, 0);
  const knob = shadowed(new THREE.Mesh(new THREE.SphereGeometry(.05, 16, 12), M.mustard));
  knob.position.set(-width + .12, Math.min(1, height - .1), .06);
  pivot.add(panel, knob);
  parent.add(pivot);
}

// Pleats gather at both ends when open and spread across the window when closed.
function curtain(parent) {
  const pleats = 40;
  const fold = new THREE.CylinderGeometry(.052, .06, 2.12, 10);
  const mesh = new THREE.InstancedMesh(fold, M.milk, pleats);
  mesh.castShadow = true;
  mesh.frustumCulled = false;
  const place = new THREE.Matrix4();
  const hang = (open) => {
    for (let i = 0; i < pleats; i++) {
      const gathered = i < pleats / 2 ? .92 + i * .04 : 4.34 + (i - pleats / 2) * .04;
      const spread = .92 + i / (pleats - 1) * 4.16;
      place.makeTranslation(-3.84 + (i % 2) * .05, 1.2, -(spread + (gathered - spread) * open));
      mesh.setMatrixAt(i, place);
    }
    mesh.instanceMatrix.needsUpdate = true;
  };
  hang(1);
  parent.add(mesh);
  const rail = cylinder(parent, M.walnut, .022, .022, 4.3, -3.84, 3, 0);
  rail.rotation.x = Math.PI / 2;
  rail.position.y = 2.28;
  return hang;
}

export function lamp(parent, x, y, base, size = 1) {
  cylinder(parent, M.lit, .1 * size, .17 * size, .22 * size, x, y, base);
  const glow = new THREE.Sprite(new THREE.SpriteMaterial({map: glowTexture, color: 0xffb95f, transparent: true, opacity: .5,
    blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false}));
  glow.position.set(x, base + .12, -y);
  glow.scale.setScalar(1.5 * size);
  parent.add(glow);
}

function plant(parent, x, y) {
  contact(parent, .5, .5, x, y);
  cylinder(parent, M.clay, .15, .11, .26, x, y);
  cylinder(parent, M.moss, .02, .03, .3, x, y, .26);
  for (const [dx, dy, h, r, skin] of [[0, 0, .78, .21, M.leaf], [.14, .05, .62, .15, M.moss], [-.13, .06, .64, .16, M.leaf], [.05, -.13, .6, .14, M.sage], [-.04, -.06, .98, .13, M.sage]]) {
    ball(parent, skin, r, x + dx, y + dy, h);
  }
}

function bed(room) {
  const c = -1.6;
  contact(room, 2.5, 2.4, c, 4.85, .5);
  soft(room, M.oak, 2.42, 1.1, .1, c, 5.88, 0, .05);
  soft(room, M.walnut, 2.42, .05, .13, c, 5.88, 1.08, .025);
  soft(room, M.oak, 2.14, .22, 2.16, c, 4.8, .06, .04);
  for (const x of [c - .95, c + .95]) for (const y of [3.84, 5.76]) cylinder(room, M.walnut, .05, .05, .08, x, y);
  soft(room, M.milk, 2.0, .28, 2.05, c, 4.8, .26, .08);
  soft(room, M.mustard, 2.08, .11, 1.5, c, 4.42, .49, .05);
  flat(room, fresh(600, 440, patchwork), 2.0, 1.44, c, 4.42, .606);
  for (const [dx, y, w] of [[-.5, 5.45, .82], [.5, 5.45, .82]]) soft(room, M.milk, w, .2, .4, c + dx, y, .52, .09);
  soft(room, M.clay, .62, .17, .3, c, 5.12, .53, .08);
  for (const x of [c - 1.46, c + 1.46]) {
    contact(room, .5, .46, x, 5.66);
    cylinder(room, M.walnut, .25, .25, .5, x, 5.66);
    cylinder(room, M.clay, .04, .08, .16, x, 5.66, .5);
    lamp(room, x, 5.66, .66);
  }
}

function desk(room) {
  contact(room, .66, 2.3, -3.65, 1.6);
  soft(room, M.oak, .64, .06, 2.3, -3.64, 1.6, .72, .03);
  for (const y of [.54, 2.66]) for (const x of [-3.9, -3.38]) cylinder(room, M.walnut, .03, .03, .72, x, y);
  soft(room, M.sage, .46, .08, .46, -3.2, 1.55, .44, .04);
  soft(room, M.sage, .07, .42, .46, -3, 1.55, .5, .035);
  for (const [x, y] of [[-3.38, 1.36], [-3.02, 1.36], [-3.38, 1.74], [-3.02, 1.74]]) cylinder(room, M.walnut, .025, .025, .44, x, y);
  // The computer running the Hub and the gateway stand on the desk, as they do at a demo.
  soft(room, M.milk, .26, .02, .36, -3.62, 2.1, .78, .008);
  const screen = soft(room, M.sky, .014, .24, .36, -3.78, 2.1, .79, .005);
  screen.rotation.z = .18;
  soft(room, M.clay, .12, .05, .17, -3.62, .95, .78, .012);
  cylinder(room, M.ink, .008, .008, .15, -3.67, .95, .83);
}

function furnishings(room) {
  soft(room, M.cream, 3.5, .02, 3.1, -1.6, 4.2, .002, .01);
  flat(room, fresh(512, 256, stripedRug), 3.46, 3.06, -1.6, 4.2, .024);
  contact(room, 2.3, .42, 1.95, .24);
  soft(room, M.oak, 2.3, .5, .42, 1.95, .24, .06, .04);
  for (const x of [.95, 2.95]) cylinder(room, M.walnut, .04, .04, .06, x, .24);
  let shelfX = 1.05;
  for (const [skin, w, h] of [[M.clay, .1, .3], [M.mustard, .08, .34], [M.sage, .12, .26], [M.sky, .09, .32], [M.milk, .11, .28]]) {
    soft(room, skin, w, h, .24, shelfX, .24, .56, .012);
    shelfX += w + .015;
  }
  cylinder(room, M.milk, .1, .08, .16, 2.75, .24, .56);
  contact(room, 1.3, .44, 3.72, 2.75);
  soft(room, M.oak, .5, .3, 1.3, 3.68, 2.75, .05, .04);
  soft(room, M.mustard, .46, .1, 1.24, 3.68, 2.75, .35, .05);
  contact(room, .8, .8, -3.3, 3.55);
  soft(room, M.clay, .78, .36, .78, -3.3, 3.55, .08, .1);
  soft(room, M.clay, .18, .5, .78, -3.6, 3.55, .4, .08);
  soft(room, M.mustard, .42, .13, .42, -3.26, 3.55, .42, .06);
  for (const [x, y] of [[-3.6, 3.26], [-3.0, 3.26], [-3.6, 3.84], [-3.0, 3.84]]) cylinder(room, M.walnut, .03, .03, .08, x, y);
  cylinder(room, M.walnut, .13, .15, .03, -3.55, 2.96);
  cylinder(room, M.walnut, .014, .014, 1.5, -3.55, 2.96, .03);
  lamp(room, -3.55, 2.96, 1.5, 1.2);
  plant(room, 3.6, .4);
  plant(room, -3.55, 5.55);
}

function bathroom(room) {
  contact(room, 1.5, .54, 2.25, 5.65);
  soft(room, M.oak, 1.5, .82, .54, 2.25, 5.65, 0, .03);
  soft(room, M.milk, 1.56, .05, .58, 2.25, 5.65, .82, .02);
  cylinder(room, M.milk, .2, .15, .08, 2.25, 5.62, .87);
  cylinder(room, M.ink, .012, .012, .16, 2.25, 5.84, .87);
  contact(room, .42, .56, 3.72, 3.92);
  const bowl = cylinder(room, M.milk, .2, .15, .38, 3.62, 3.92);
  bowl.scale.z = 1.25;
  soft(room, M.milk, .18, .42, .4, 3.88, 3.92, .3, .05);
  soft(room, M.sky, 1.02, .06, 1.42, 3.46, 5.22, .01, .02);
  const front = new THREE.Mesh(new THREE.BoxGeometry(1, 2, .014), M.glass);
  front.position.set(3.46, 1, -4.5);
  const side = new THREE.Mesh(new THREE.BoxGeometry(.014, 2, 1.4), M.glass);
  side.position.set(2.95, 1, -5.2);
  room.add(front, side);
  cylinder(room, M.ink, .014, .014, 1.9, 3.82, 5.82);
  cylinder(room, M.ink, .11, .11, .02, 3.68, 5.68, 1.9);
  soft(room, M.sage, .8, .025, .5, 2.42, 3.92, .012, .012);
}

function metreGrid() {
  const points = [];
  for (let x = -3; x <= 3; x++) points.push(x, .026, 0, x, .026, -6);
  for (let y = 1; y <= 5; y++) points.push(-4, .026, -y, 4, .026, -y);
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
  const lines = new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({color: 0x5b3a22, transparent: true, opacity: .32, toneMapped: false}));
  lines.material.userData.built = true;   // made with each room: let go with it (Codex's review P2E, B-130)
  lines.visible = false;
  return lines;
}

// The radar on its stand, looking along +y from the origin.
export function radarProp() {
  const prop = new THREE.Group();
  contact(prop, .3, .24, 0, .12);
  cylinder(prop, M.walnut, .15, .17, .04, 0, .12);
  cylinder(prop, M.birch, .02, .025, .84, 0, .12, .04);
  soft(prop, M.clay, .32, .2, .09, 0, .13, .84, .03);
  const eye = cylinder(prop, M.milk, .05, .05, .02, 0, .18, 0);
  eye.rotation.x = Math.PI / 2;
  eye.position.y = .94;
  return prop;
}

export function buildRoom(scene) {
  const room = new THREE.Group();
  scene.add(room);

  // A base of glued birch plywood, with its layers showing at the edge, resting on the table.
  shade(room, contactTexture, .5, 13, 10.4, .5, 3.1, 0, -.243);
  soft(room, M.birch, 8.76, .09, 6.76, 0, 3, -.09, .02);
  soft(room, M.ply, 8.78, .05, 6.78, 0, 3, -.14, .01);
  soft(room, M.birch, 8.76, .1, 6.76, 0, 3, -.24, .03);
  flat(room, fresh(8 * FLOOR_PX_PER_M, 6 * FLOOR_PX_PER_M, oakPlanks), 8, 6, 0, 3, .002);
  const tiles = fresh(512, 512, checkTiles);
  flat(room, tiles, 2.6, 2.6, 2.7, 4.7, .004);

  shade(room, edgeTexture, .34, 8, .6, 0, 5.7);
  shade(room, edgeTexture, .34, 6, .6, -3.7, 3, Math.PI / 2);

  const walls = [
    buildWall({a: [-4, 0], b: [4, 0], normal: [0, -1]}),
    buildWall({a: [-4, 6], b: [4, 6], normal: [0, 1], material: M.sage}),
    buildWall({a: [-4, 0], b: [-4, 6], normal: [-1, 0], gaps: [{from: .9, to: 5.1, sill: .35, head: 2.25}]}),
    buildWall({a: [4, 0], b: [4, 6], normal: [1, 0], gaps: [{from: 1, to: 1.95, head: 2.15}]}),
    buildWall({a: [1.4, 3.4], b: [1.4, 6], normal: [-1, 0], height: CUT, drops: false, material: M.sky}),
    buildWall({a: [1.4, 3.4], b: [4, 3.4], normal: [0, -1], height: CUT, drops: false, material: M.sky, gaps: [{from: 2, to: 2.85, head: 2.1}]}),
  ];
  for (const wall of walls) room.add(wall.group);

  const back = walls[1].group;
  gable(back);
  picture(back, fresh(1024, 500, wainscot), 5.26, HIGH, -1.3, 5.925, HIGH / 2);
  picture(back, fresh(512, 480, bathTiles), 2.46, HIGH, 2.7, 5.925, HIGH / 2);
  soft(back, M.walnut, 1.36, .96, .04, -1.6, 5.9, 1.46, .012);
  picture(back, fresh(512, 360, littleHouse), 1.22, .82, -1.6, 5.87, 1.94);
  const mirror = cylinder(back, M.birch, .46, .46, .03, 2.25, 5.9, 0);
  mirror.rotation.x = Math.PI / 2;
  mirror.position.y = 1.62;
  const silver = cylinder(back, M.sky, .4, .4, .02, 2.25, 5.87, 0);
  silver.rotation.x = Math.PI / 2;
  silver.position.y = 1.62;

  const side = walls[2].group;
  const view = picture(side, fresh(840, 380, eveningSky), 4.2, 1.9, -4.02, 3, 1.3);
  view.rotation.y = Math.PI / 2;
  for (const y of [.9, 2.3, 3.7, 5.1]) soft(side, M.oak, .06, 1.9, .07, -3.98, y, .35, .01);
  soft(side, M.oak, .09, .07, 4.26, -3.96, 3, .32, .01);
  const hangCurtain = curtain(side);

  door(walls[3].group, M.clay, .95, 2.13, 4, 1.95, .65);
  door(room, M.milk, .85, CUT, 2.85, 3.4, -1.25);

  bed(room);
  desk(room);
  furnishings(room);
  bathroom(room);

  room.add(radarProp());

  const grid = metreGrid();
  room.add(grid);

  const started = performance.now();
  walls.forEach((wall, index) => {
    wall.level = .02;
    wall.rise = started + 350 + index * REVEAL_STEP_MS;
    wall.group.scale.y = wall.level;
  });

  return {
    showGrid(shown) {
      grid.visible = shown;
    },
    setCurtain: hangCurtain,
    remove() {
      scene.remove(room);
      room.traverse((node) => {
        node.geometry?.dispose();
        for (const material of [node.material].flat()) {
          if (material?.map?.userData.built) {
            material.map.dispose();
            material.dispose();
          } else if (material?.userData.built) {
            material.dispose();   // its own paint, not one every room shares
          }
        }
      });
    },
    update(camera, dt, now) {
      for (const wall of walls) {
        const facing = (camera.position.x - wall.center[0]) * wall.normal[0]
          + (-camera.position.z - wall.center[1]) * wall.normal[1];
        const risen = now >= wall.rise;
        const target = !risen ? .02 : wall.drops && facing > .05 ? STUB : 1;
        wall.level += (target - wall.level) * (1 - Math.exp(-dt / (now < started + 2500 ? REVEAL_EASE_S : EASE_S)));
        wall.group.scale.y = wall.level;
      }
    },
  };
}
