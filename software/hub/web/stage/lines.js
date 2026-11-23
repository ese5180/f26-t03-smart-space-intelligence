// Marks on the room floor: the outline of each area, dashed while the room cannot be read.
import * as THREE from 'three';

const DASH_M = .2;
const GAP_M = .16;
const CORNER_STEPS = 6;
export const FLOOR_Y = .03;

// A rounded rectangle on the floor, as a closed list of points.
export function outline(x0, y0, x1, y1, radius = .16) {
  const r = Math.min(radius, (x1 - x0) / 2, (y1 - y0) / 2);
  const corners = [[x1 - r, y0 + r, -Math.PI / 2], [x1 - r, y1 - r, 0], [x0 + r, y1 - r, Math.PI / 2], [x0 + r, y0 + r, Math.PI]];
  const points = [];
  for (const [cx, cy, start] of corners) {
    for (let i = 0; i <= CORNER_STEPS; i++) {
      const a = start + i / CORNER_STEPS * Math.PI / 2;
      points.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]);
    }
  }
  points.push(points[0]);
  return points;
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

// What a part of the scene holds on the graphics card, let go: its shapes, its paints and an instanced mesh's own
// buffers. Pictures painted on (textures) are shared and stay. Only the shapes were let go, or nothing: the areas, the
// radar's view at every move of the radar, the LED strips and the room left their paints behind (review C5-20, B-130).
export function disposeTree(root) {
  root.traverse((node) => {
    node.geometry?.dispose();
    for (const material of [node.material].flat()) material?.dispose();
    if (node.isInstancedMesh) node.dispose();
  });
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
