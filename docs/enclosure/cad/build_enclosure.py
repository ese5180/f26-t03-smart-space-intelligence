"""Parametric enclosure for the XIAO voice node.

Builds the two RPL 3D-print parts (base + lid) as binary STL and the
laser-cut acrylic lid as a DXF (R12, millimetres).

    pip install manifold3d numpy
    python build_enclosure.py --pennkey zhaiwy --out ../print

Coordinates follow the web model (docs/enclosure/enclosure-model.html):
x runs from end A (power, -x) to end B (debug, +x), "up" is the floor-to-lid
direction, and model z is the box width. In the STL/DXF frame the build
plate is XY and Z is up: X = x, Y = -z(model), Z = up. That is a rotation,
not a mirror, so the part matches the web model exactly.
"""
import argparse
import math
import os
import struct

import numpy as np
from manifold3d import CrossSection, Manifold, set_circular_segments

set_circular_segments(72)

# ---------------------------------------------------------------- dimensions (mm)
EX, EZ = 86.0, 42.0          # outside length / width
WALL, FLOOR = 2.0, 2.0
BASE_H = 36.0                # floor underside to top rim (lid sits on the rim)
LID_T = 2.0
CORNER_R = 3.0               # outside vertical edge radius
IX, IZ = EX / 2 - WALL, EZ / 2 - WALL   # 41, 19 inner half sizes

# screw bosses: 4-40 brass insert pressed in from the top
BOSS = dict(x=39.5, z=17.5, r=3.75, insert_d=4.2, insert_depth=7.0, pilot_d=2.6, pilot_depth=14.0)
LID_SCREW_D = 2.8            # 4-40 clearance after print shrink
LID_SCREW_D_LASER = 0.103 * 25.4   # RPL table: 0.101-0.105 in for 4-40 bolts (kerf opens it up)

# XIAO (flipped, component side down). DXF board frame -> model frame.
XI_X1, XI_CZ = 39.5, 3.5
def dx2x(dx): return XI_X1 - (26.797 - dx)
def dy2z(dy): return XI_CZ + (dy - 10.173)
MIC = dict(x=dx2x(7.366), z=dy2z(4.651), d=2.2)

PORT_A = dict(z=-4.0, y=7.7, w=12.0, h=7.0, r=2.8)       # PD trigger USB-C, end A wall
PORT_B = dict(z=XI_CZ, w=12.0, top=9.0, r=2.0)           # XIAO USB-C, U-slot from the floor edge

# locating pads (top at 4.5 mm) for the two boards that stay face up
PAD = dict(size=3.0, top=4.5, inset=2.0)
AMP = dict(x0=-5.75, x1=12.75, z0=-8.75, z1=8.75)
PD = dict(x0=-40.0, x1=-12.0, z0=-10.0, z1=2.0)

# lid features
GRILLE = dict(a=23.5, b=9.8, pitch=3.4, d=2.1)
SPK_HOLES = dict(x=31.0, z=11.0, d=2.8, slot=1.0)        # estimated 62 x 22, slotted +-1 mm along x


# ---------------------------------------------------------------- helpers
def Y(z_model):
    return -z_model


def rounded_rect(w, h, r):
    return CrossSection.square([w - 2 * r, h - 2 * r], center=True).offset(r, circular_segments=48)


def box(x0, x1, y0, y1, z0, z1):
    return Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0])


def cyl(x, y, z0, h, d):
    return Manifold.cylinder(h, d / 2).translate([x, y, z0])


def slot_cs(cx, cy, d, half_len):
    """Stadium shape elongated along X."""
    c = CrossSection.circle(d / 2)
    return CrossSection.batch_hull([c.translate([cx - half_len, cy]), c.translate([cx + half_len, cy])])


def grille_points():
    pts = []
    step_z = GRILLE['pitch'] * 0.866
    z = -GRILLE['b']
    row = 0
    while z <= GRILLE['b'] + 0.01:
        off = GRILLE['pitch'] / 2 if row % 2 else 0.0
        x = -GRILLE['a'] - 2
        while x <= GRILLE['a'] + 2:
            xx = x + off
            if (xx / GRILLE['a']) ** 2 + (z / GRILLE['b']) ** 2 <= 1:
                pts.append((xx, Y(z)))
            x += GRILLE['pitch']
        z += step_z
        row += 1
    return pts


def corners(sx_vals=(1, -1), sz_vals=(1, -1)):
    return [(sx, sz) for sx in sx_vals for sz in sz_vals]


# ---------------------------------------------------------------- parts
def build_base():
    outer = rounded_rect(EX, EZ, CORNER_R).extrude(BASE_H)
    cavity = box(-IX, IX, -IZ, IZ, FLOOR, BASE_H + 1)
    body = outer - cavity

    # bosses fused into the corners, trimmed to the outside skin
    bosses = Manifold.batch_boolean(
        [cyl(sx * BOSS['x'], sz * BOSS['z'], FLOOR - 0.01, BASE_H - FLOOR + 0.01, 2 * BOSS['r']) for sx, sz in corners()],
        _op_add())
    body = body + (bosses ^ outer)
    for sx, sz in corners():
        x, y = sx * BOSS['x'], sz * BOSS['z']
        body = body - cyl(x, y, BASE_H - BOSS['insert_depth'], BOSS['insert_depth'] + 1, BOSS['insert_d'])
        body = body - cyl(x, y, BASE_H - BOSS['pilot_depth'], BOSS['pilot_depth'], BOSS['pilot_d'])

    # locating pads under the amp and PD boards
    pads = []
    s = PAD['size']
    for b in (AMP, PD):
        for px in (b['x0'] + PAD['inset'], b['x1'] - PAD['inset']):
            for pz in (b['z0'] + PAD['inset'], b['z1'] - PAD['inset']):
                pads.append(box(px - s / 2, px + s / 2, Y(pz) - s / 2, Y(pz) + s / 2, FLOOR - 0.01, PAD['top']))
    body = body + Manifold.batch_boolean(pads, _op_add())

    # port A: rounded rectangle through the end-A wall
    a = rounded_rect(PORT_A['h'], PORT_A['w'], PORT_A['r']).extrude(WALL + 2)  # X-extent = h for now
    a = a.rotate([0, 90, 0])            # extrude axis -> +X ; section (h along Z, w along Y)
    a = a.translate([-EX / 2 - 1, Y(PORT_A['z']), PORT_A['y']])
    body = body - a

    # port B: U-slot from below the floor up to `top`, rounded top corners
    yb0, yb1 = Y(PORT_B['z']) - PORT_B['w'] / 2, Y(PORT_B['z']) + PORT_B['w'] / 2
    r = PORT_B['r']
    slot = box(IX - 0.5, EX / 2 + 1, yb0, yb1, -1, PORT_B['top'] - r)
    slot = slot + box(IX - 0.5, EX / 2 + 1, yb0 + r, yb1 - r, -1, PORT_B['top'])
    for yc in (yb0 + r, yb1 - r):
        slot = slot + Manifold.cylinder(EX / 2 + 1 - (IX - 0.5), r).rotate([0, 90, 0]).translate([IX - 0.5, yc, PORT_B['top'] - r])
    body = body - slot

    # mic hole through the floor
    body = body - cyl(MIC['x'], Y(MIC['z']), -1, FLOOR + 2, MIC['d'])
    return body


def lid_profile(screw_d, grille_d):
    cs = rounded_rect(EX, EZ, CORNER_R)
    holes = [CrossSection.circle(grille_d / 2).translate([x, y]) for x, y in grille_points()]
    for sx, sz in corners():
        holes.append(CrossSection.circle(screw_d / 2).translate([sx * BOSS['x'], sz * BOSS['z']]))
        holes.append(slot_cs(sx * SPK_HOLES['x'], sz * SPK_HOLES['z'], screw_d, SPK_HOLES['slot']))
    return cs - CrossSection.batch_boolean(holes, _cs_op_add())


def build_lid():
    return lid_profile(LID_SCREW_D, GRILLE['d']).extrude(LID_T)


def _op_add():
    from manifold3d import OpType
    return OpType.Add


def _cs_op_add():
    from manifold3d import OpType
    return OpType.Add


# ---------------------------------------------------------------- writers
def write_stl(man, path, name):
    mesh = man.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3].astype(np.float64)
    t = np.asarray(mesh.tri_verts).astype(np.int64)
    p0, p1, p2 = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    n = np.cross(p1 - p0, p2 - p0)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    rec = np.zeros(len(t), dtype=[('n', '<f4', 3), ('v', '<f4', 9), ('a', '<u2')])
    rec['n'] = n
    rec['v'] = np.hstack([p0, p1, p2])
    with open(path, 'wb') as f:
        f.write(name.encode('ascii')[:80].ljust(80, b' '))
        f.write(struct.pack('<I', len(t)))
        f.write(rec.tobytes())


class Dxf:
    """Minimal DXF R12 writer: closed POLYLINEs (with bulges) and CIRCLEs, millimetres."""

    def __init__(self):
        self.ents = []

    def circle(self, x, y, d, layer='CUT'):
        self.ents += ['0', 'CIRCLE', '8', layer, '10', f'{x:.4f}', '20', f'{y:.4f}', '30', '0', '40', f'{d / 2:.4f}']

    def poly(self, pts, layer='CUT'):
        """pts: [(x, y, bulge)], closed."""
        self.ents += ['0', 'POLYLINE', '8', layer, '66', '1', '70', '1', '10', '0', '20', '0', '30', '0']
        for x, y, b in pts:
            self.ents += ['0', 'VERTEX', '8', layer, '10', f'{x:.4f}', '20', f'{y:.4f}', '30', '0']
            if b:
                self.ents += ['42', f'{b:.8f}']
        self.ents += ['0', 'SEQEND', '8', layer]

    def save(self, path, extmin, extmax):
        hdr = ['0', 'SECTION', '2', 'HEADER',
               '9', '$ACADVER', '1', 'AC1009',
               '9', '$INSUNITS', '70', '4',
               '9', '$MEASUREMENT', '70', '1',
               '9', '$EXTMIN', '10', f'{extmin[0]}', '20', f'{extmin[1]}', '30', '0',
               '9', '$EXTMAX', '10', f'{extmax[0]}', '20', f'{extmax[1]}', '30', '0',
               '0', 'ENDSEC',
               '0', 'SECTION', '2', 'TABLES',
               '0', 'TABLE', '2', 'LAYER', '70', '1',
               '0', 'LAYER', '2', 'CUT', '70', '0', '62', '1', '6', 'CONTINUOUS',
               '0', 'ENDTAB', '0', 'ENDSEC']
        body = ['0', 'SECTION', '2', 'ENTITIES'] + self.ents + ['0', 'ENDSEC', '0', 'EOF']
        with open(path, 'w', newline='\r\n') as f:
            f.write('\n'.join(hdr + body) + '\n')


def build_laser_lid_dxf(path):
    d = Dxf()
    k = math.tan(math.radians(90) / 4)          # quarter-circle bulge
    hx, hy, r = EX / 2, EZ / 2, CORNER_R
    # outline (counter-clockwise), translated so the sheet origin is the lower-left corner
    ox, oy = hx, hy
    d.poly([(-hx + r + ox, -hy + oy, 0), (hx - r + ox, -hy + oy, k), (hx + ox, -hy + r + oy, 0), (hx + ox, hy - r + oy, k),
            (hx - r + ox, hy + oy, 0), (-hx + r + ox, hy + oy, k), (-hx + ox, hy - r + oy, 0), (-hx + ox, -hy + r + oy, k)])
    for x, y in grille_points():
        d.circle(x + ox, y + oy, 2.0)
    dd = LID_SCREW_D_LASER
    for sx, sz in corners():
        d.circle(sx * BOSS['x'] + ox, sz * BOSS['z'] + oy, dd)
        cx, cy, hl, rr = sx * SPK_HOLES['x'] + ox, sz * SPK_HOLES['z'] + oy, SPK_HOLES['slot'], dd / 2
        d.poly([(cx - hl, cy - rr, 0), (cx + hl, cy - rr, 1), (cx + hl, cy + rr, 0), (cx - hl, cy + rr, 1)])
    d.save(path, (0, 0), (EX, EZ))


# ---------------------------------------------------------------- main
def report(name, man):
    lo, hi = man.bounding_box()[:3], man.bounding_box()[3:]
    print(f'{name}: status={man.status().name} genus={man.genus()} tris={man.num_tri()} '
          f'volume={man.volume() / 1000:.1f} cm^3 bbox=({lo[0]:.2f},{lo[1]:.2f},{lo[2]:.2f})..({hi[0]:.2f},{hi[1]:.2f},{hi[2]:.2f})')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pennkey', required=True)
    ap.add_argument('--course', default='ESE5180')
    ap.add_argument('--out', default=os.path.join(os.path.dirname(__file__), '..', 'print'))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    prefix = f'{args.pennkey}_{args.course}'

    base = build_base()
    lid = build_lid()
    report('base', base)
    report('lid', lid)
    write_stl(base, os.path.join(args.out, f'{prefix}_Base.STL'), f'{prefix}_Base')
    write_stl(lid, os.path.join(args.out, f'{prefix}_Lid.STL'), f'{prefix}_Lid')
    build_laser_lid_dxf(os.path.join(args.out, f'{prefix}_LaserLid_mm.dxf'))
    print('mic hole at X=%.2f Y=%.2f (print frame)' % (MIC['x'], Y(MIC['z'])))
    print('wrote', sorted(os.listdir(args.out)))


if __name__ == '__main__':
    main()
