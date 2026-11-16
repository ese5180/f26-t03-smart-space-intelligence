// Plan geometry shared by the designer and the 3D room. Points are [x, y] in metres on the floor.
const RAY_STEP_DEG = 1;
const TRACKED_HALF_WIDTH_M = 3.5;   // boundaryBox in the radar configuration: no track exists further to the side

export function signedArea(outline) {
  let area = 0;
  outline.forEach(([x0, y0], index) => {
    const [x1, y1] = outline[(index + 1) % outline.length];
    area += x0 * y1 - x1 * y0;
  });
  return area / 2;
}

// Corners in counter-clockwise order, so the room is always on the left of each wall.
export function counterClockwise(outline) {
  return signedArea(outline) < 0 ? outline.slice().reverse() : outline;
}

export function bounds(outline) {
  const xs = outline.map((p) => p[0]);
  const ys = outline.map((p) => p[1]);
  return {x0: Math.min(...xs), x1: Math.max(...xs), y0: Math.min(...ys), y1: Math.max(...ys)};
}

export function inside([x, y], outline) {
  let odd = false;
  outline.forEach(([x0, y0], index) => {
    const [x1, y1] = outline[(index + 1) % outline.length];
    if ((y0 > y) !== (y1 > y) && x < (x1 - x0) * (y - y0) / (y1 - y0) + x0) odd = !odd;
  });
  return odd;
}

// Distance along a ray to a segment, or Infinity.
function rayHit(ox, oy, dx, dy, [ax, ay], [bx, by]) {
  const ex = bx - ax;
  const ey = by - ay;
  const det = dx * ey - dy * ex;
  if (Math.abs(det) < 1e-9) return Infinity;
  const t = ((ax - ox) * ey - (ay - oy) * ex) / det;
  const u = ((ax - ox) * dy - (ay - oy) * dx) / det;
  return t > 1e-6 && u >= 0 && u <= 1 ? t : Infinity;
}

// What the radar can see: its sector, stopped by the walls. Heading 0 looks along +y; positive turns to the left.
export function radarView(outline, radar) {
  const start = Math.PI / 2 + (radar.heading - radar.fov / 2) * Math.PI / 180;
  const steps = Math.ceil(radar.fov / RAY_STEP_DEG);
  const nudge = 1e-3;                    // a radar on a wall still looks into the room
  const look = start + radar.fov * Math.PI / 360;
  const ox = radar.x + Math.cos(look) * nudge;
  const oy = radar.y + Math.sin(look) * nudge;
  const points = [[radar.x, radar.y]];
  for (let i = 0; i <= steps; i++) {
    const angle = start + i / steps * radar.fov * Math.PI / 180;
    const dx = Math.cos(angle);
    const dy = Math.sin(angle);
    const off = (i / steps - .5) * radar.fov * Math.PI / 180;
    let reach = Math.min(radar.range, TRACKED_HALF_WIDTH_M / Math.max(Math.abs(Math.sin(off)), 1e-3));
    outline.forEach((corner, index) => {
      reach = Math.min(reach, rayHit(ox, oy, dx, dy, corner, outline[(index + 1) % outline.length]));
    });
    points.push([ox + dx * reach, oy + dy * reach]);
  }
  return points;
}

// The nearest point on a wall, with how far along it lies.
export function nearestOnWall([x, y], [ax, ay], [bx, by]) {
  const ex = bx - ax;
  const ey = by - ay;
  const length = Math.hypot(ex, ey);
  const along = Math.max(0, Math.min(length, ((x - ax) * ex + (y - ay) * ey) / (length || 1)));
  const px = ax + ex / (length || 1) * along;
  const py = ay + ey / (length || 1) * along;
  return {along, length, point: [px, py], distance: Math.hypot(x - px, y - py)};
}

// Where a light strip on a wall runs, set in from the wall by inset metres so that it shows inside the room.
export function stripLine(outline, strip, inset = 0) {
  const a = outline[strip.wall];
  const b = outline[(strip.wall + 1) % outline.length];
  if (!a || !b) return null;
  const length = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
  const [ux, uy] = [(b[0] - a[0]) / length, (b[1] - a[1]) / length];
  const side = signedArea(outline) < 0 ? -1 : 1;   // the room is on the left of each wall of a counter-clockwise outline
  const [nx, ny] = [-uy * side * inset, ux * side * inset];
  const at = (distance) => [a[0] + ux * distance + nx, a[1] + uy * distance + ny];
  return [at(strip.at), at(strip.at + strip.length)];
}

export function wallsCross(outline) {
  const side = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
  const count = outline.length;
  for (let i = 0; i < count; i++) {
    for (let j = i + 2; j < count; j++) {
      if (i === 0 && j === count - 1) continue;
      const [a, b, c, d] = [outline[i], outline[(i + 1) % count], outline[j], outline[(j + 1) % count]];
      if (side(a, b, c) * side(a, b, d) < 0 && side(c, d, a) * side(c, d, b) < 0) return true;
    }
  }
  return false;
}
