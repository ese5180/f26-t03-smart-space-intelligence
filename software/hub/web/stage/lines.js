// Lines on the room floor: octilinear routes, stations and the trains that run on them.
import * as THREE from 'three';

const BEND_M = .28;
const DASH_M = .26;
const GAP_M = .2;
export const FLOOR_Y = .014;

// One bend at 45 degrees, the way a transit diagram connects two stations.
export function octilinear(a, b) {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const run = Math.min(Math.abs(dx), Math.abs(dy));
  const corner = Math.abs(dx) > Math.abs(dy)
    ? [b[0] - Math.sign(dx) * run, a[1]]
    : [a[0], b[1] - Math.sign(dy) * run];
  return run < .01 || Math.abs(Math.abs(dx) - Math.abs(dy)) < .01 ? [a, b] : [a, corner, b];
}

export function route(stations) {
  const points = [stations[0]];
  for (let i = 1; i < stations.length; i++) points.push(...octilinear(stations[i - 1], stations[i]).slice(1));
  return rounded(points);
}

function rounded(points) {
  const out = [points[0]];
  for (let i = 1; i < points.length - 1; i++) {
    const [p, q, r] = [points[i - 1], points[i], points[i + 1]];
    const before = Math.hypot(q[0] - p[0], q[1] - p[1]);
    const after = Math.hypot(r[0] - q[0], r[1] - q[1]);
    const cut = Math.min(BEND_M, before / 2, after / 2);
    const a = [q[0] + (p[0] - q[0]) * cut / before, q[1] + (p[1] - q[1]) * cut / before];
    const c = [q[0] + (r[0] - q[0]) * cut / after, q[1] + (r[1] - q[1]) * cut / after];
    for (let t = 0; t <= 1.001; t += .125) {
      const u = 1 - t;
      out.push([u * u * a[0] + 2 * u * t * q[0] + t * t * c[0], u * u * a[1] + 2 * u * t * q[1] + t * t * c[1]]);
    }
  }
  out.push(points.at(-1));
  return out;
}

function strip(points, width, positions, indices) {
  const base = positions.length / 3;
  points.forEach((point, i) => {
    const previous = points[Math.max(i - 1, 0)];
    const next = points[Math.min(i + 1, points.length - 1)];
    const dx = next[0] - previous[0];
    const dy = next[1] - previous[1];
    const length = Math.hypot(dx, dy) || 1;
    const nx = -dy / length * width / 2;
    const ny = dx / length * width / 2;
    positions.push(point[0] + nx, 0, -(point[1] + ny), point[0] - nx, 0, -(point[1] - ny));
    if (i) {
      const k = base + (i - 1) * 2;
      indices.push(k, k + 1, k + 2, k + 1, k + 3, k + 2);
    }
  });
}

function pieces(points, dashed) {
  if (!dashed) return [points];
  const out = [];
  let current = [points[0]];
  let left = DASH_M;
  let drawing = true;
  for (let i = 1; i < points.length; i++) {
    let [ax, ay] = points[i - 1];
    const [bx, by] = points[i];
    let span = Math.hypot(bx - ax, by - ay);
    while (span > left) {
      const f = left / span;
      ax += (bx - ax) * f;
      ay += (by - ay) * f;
      span -= left;
      if (drawing) {
        current.push([ax, ay]);
        out.push(current);
      } else {
        current = [[ax, ay]];
      }
      drawing = !drawing;
      left = drawing ? DASH_M : GAP_M;
    }
    left -= span;
    if (drawing) current.push([bx, by]);
  }
  if (drawing && current.length > 1) out.push(current);
  return out;
}

export function ribbon(points, width, color, {dashed = false, opacity = 1, y = FLOOR_Y} = {}) {
  const positions = [];
  const indices = [];
  for (const part of pieces(points, dashed)) strip(part, width, positions, indices);
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setIndex(indices);
  const mesh = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({color, side: THREE.DoubleSide,
    transparent: opacity < 1, opacity, depthWrite: false, toneMapped: false}));
  mesh.position.y = y;
  return mesh;
}

// Short pieces of a route, set beside it: the four light sections along a path.
export function sections(points, count, length, offset) {
  const lengths = [0];
  for (let i = 1; i < points.length; i++) lengths.push(lengths[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
  const total = lengths.at(-1);
  const at = (distance) => {
    let i = 1;
    while (i < lengths.length - 1 && lengths[i] < distance) i += 1;
    const f = (distance - lengths[i - 1]) / (lengths[i] - lengths[i - 1] || 1);
    const [ax, ay] = points[i - 1];
    const [bx, by] = points[i];
    const size = Math.hypot(bx - ax, by - ay) || 1;
    return [ax + (bx - ax) * f - (by - ay) / size * offset, ay + (by - ay) * f + (bx - ax) / size * offset];
  };
  return Array.from({length: count}, (_, index) => {
    const start = (index + .5) / count * total - length / 2;
    return [0, .25, .5, .75, 1].map((f) => at(start + f * length));
  });
}

export function disc(radius, color, y = FLOOR_Y + .002) {
  const mesh = new THREE.Mesh(new THREE.CircleGeometry(radius, 36), new THREE.MeshBasicMaterial({color, toneMapped: false}));
  mesh.rotation.x = -Math.PI / 2;
  mesh.position.y = y;
  return mesh;
}

export function ring(inner, outer, color, y = FLOOR_Y + .003) {
  const mesh = new THREE.Mesh(new THREE.RingGeometry(inner, outer, 40), new THREE.MeshBasicMaterial({color, side: THREE.DoubleSide, toneMapped: false}));
  mesh.rotation.x = -Math.PI / 2;
  mesh.position.y = y;
  return mesh;
}

// Walks a route by distance. Trains carry one frame each, so their spacing is the link's frame rate.
export class Trains {
  constructor(scene, points, color, {count = 28, speed = 2.6} = {}) {
    this.points = points;
    this.speed = speed;
    this.lengths = [0];
    for (let i = 1; i < points.length; i++) {
      this.lengths.push(this.lengths[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
    }
    this.total = this.lengths.at(-1);
    this.mesh = new THREE.InstancedMesh(new THREE.CapsuleGeometry(.055, .2, 4, 10), new THREE.MeshBasicMaterial({color, toneMapped: false}), count);
    this.mesh.frustumCulled = false;
    this.mesh.count = 0;
    this.positions = [];
    this.limit = count;
    this.matrix = new THREE.Matrix4();
    this.quaternion = new THREE.Quaternion();
    this.axis = new THREE.Vector3(0, 1, 0);
    this.position = new THREE.Vector3();
    this.direction = new THREE.Vector3();
    this.scale = new THREE.Vector3(1, 1, 1);
    scene.add(this.mesh);
  }

  depart() {
    if (this.positions.length < this.limit) this.positions.push(0);
  }

  at(distance) {
    let i = 1;
    while (i < this.lengths.length - 1 && this.lengths[i] < distance) i += 1;
    const span = this.lengths[i] - this.lengths[i - 1] || 1;
    const f = (distance - this.lengths[i - 1]) / span;
    const [ax, ay] = this.points[i - 1];
    const [bx, by] = this.points[i];
    this.position.set(ax + (bx - ax) * f, FLOOR_Y + .05, -(ay + (by - ay) * f));
    this.direction.set(bx - ax, 0, -(by - ay)).normalize();
  }

  update(dt) {
    this.positions = this.positions.map((p) => p + this.speed * dt).filter((p) => p < this.total);
    this.positions.forEach((distance, index) => {
      this.at(distance);
      this.quaternion.setFromUnitVectors(this.axis, this.direction);
      this.matrix.compose(this.position, this.quaternion, this.scale);
      this.mesh.setMatrixAt(index, this.matrix);
    });
    this.mesh.count = this.positions.length;
    this.mesh.instanceMatrix.needsUpdate = true;
  }

  clear() {
    this.positions = [];
    this.mesh.count = 0;
  }
}
