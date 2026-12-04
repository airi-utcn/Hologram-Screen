"""Build the Montran sigla as a 3D model, from logo/montran-logo-color.svg.

    python3 exporter/montran_sigla.py              # -> models/montran_sigla/montran_sigla.glb

Needs nothing but Python. The UTCN sigla is built in Blender
(blender/utcn_sigla.py); this one does not need Blender, because the Montran
outlines are straight segments only (see logo/trace_montran.py), so extruding
them is a few hundred lines: each outline is filled (earcut, with its holes),
given a front and a back, and walled round its edge.

The model stands upright like the UTCN one: logo in the XY plane, reading the
right way from +Z (the glTF front), y up, every part's back on z = 0, scaled to
WIDTH_M wide and centred on x = y = 0. Copy the .glb to out/montran_sigla/model.glb
for the web viewer and to Resources/Models/MONTRAN/MONTRAN.glb in the Unity project.
"""
import argparse
import json
import math
import re
import struct
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SVG = REPO / "logo" / "montran-logo-color.svg"
OUT = REPO / "models" / "montran_sigla" / "montran_sigla.glb"

WIDTH_M = 2.0           # finished width of the whole sigla, metres (as the UTCN one)
SMOOTH_DEG = 30         # side walls meeting at less than this are shaded as one curve

# Per fill colour in the SVG: name, depth in SVG units (the logo is 477 x 68 of
# them), roughness. The mark stands further out than the lettering, so it reads
# as the front layer when the sigla turns.
PARTS = {
    "#6D6D6C": ("Montran_Grey", 10.0, 0.45),    # the mark
    "#009681": ("Montran_Teal", 7.5, 0.35),    # MONTRAN
}


# ------------------------------------------------------------------ SVG outlines

def read_svg(path):
    """{fill: [ring, ...]} with each ring a list of (x, y) in SVG units."""
    text = Path(path).read_text(encoding="utf-8")
    out = {}
    for attrs in re.findall(r"<path([^>]*)>", text):
        d = re.search(r'\sd="([^"]+)"', attrs).group(1)
        fill = re.search(r'fill="(#[0-9A-Fa-f]{6})"', attrs).group(1).upper()
        if re.search(r"[A-KN-Ya-z]", d):
            raise ValueError("only M, L and Z path commands are read; the SVG has others")
        rings = []
        for chunk in d.split("Z"):
            nums = [float(v) for v in re.findall(r"-?\d*\.?\d+", chunk)]
            if len(nums) >= 6:
                rings.append(list(zip(nums[0::2], nums[1::2])))
        out.setdefault(fill, []).extend(rings)
    return out


def signed_area(ring):
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]))


def inside(pt, ring):
    x, y = pt
    hit = False
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            hit = not hit
    return hit


def polygons(rings):
    """Group rings into (outer, [holes]) by nesting, as the even-odd fill draws them."""
    depth = [sum(inside(r[0], o) for o in rings if o is not r) for r in rings]
    polys = {i: (r, []) for i, r in enumerate(rings) if depth[i] % 2 == 0}
    for i, r in enumerate(rings):
        if depth[i] % 2:
            # the hole belongs to the smallest outer ring round it
            parent = min((j for j in polys if inside(r[0], rings[j])), key=lambda j: abs(signed_area(rings[j])))
            polys[parent][1].append(r)
    return list(polys.values())


# ------------------------------------------------------------------------ earcut
# A port of mapbox/earcut (ISC licence), without its z-order speed-up: the
# polygons here have a few hundred points at most.

class _Node:
    __slots__ = ("i", "x", "y", "prev", "next", "steiner")

    def __init__(self, i, x, y):
        self.i, self.x, self.y = i, x, y
        self.prev = self.next = None
        self.steiner = False


def earcut(data, hole_indices=()):
    """Triangles (index triples) filling a flat polygon [x0, y0, x1, y1, ...]; holes start at hole_indices."""
    outer_len = hole_indices[0] * 2 if hole_indices else len(data)
    outer = _linked_list(data, 0, outer_len, True)
    tris = []
    if outer is None or outer.next is outer.prev:
        return tris
    if hole_indices:
        outer = _eliminate_holes(data, hole_indices, outer)
    _earcut_linked(outer, tris, 0)
    return tris


def _linked_list(data, start, end, clockwise):
    total = 0.0
    j = end - 2
    for i in range(start, end, 2):
        total += (data[j] - data[i]) * (data[i + 1] + data[j + 1])
        j = i
    last = None
    order = range(start, end, 2) if clockwise == (total > 0) else range(end - 2, start - 2, -2)
    for i in order:
        last = _insert(i // 2, data[i], data[i + 1], last)
    if last is not None and _equals(last, last.next):
        _remove(last)
        last = last.next
    return last


def _filter(start, end=None):
    if start is None:
        return start
    end = end or start
    p = start
    while True:
        again = False
        if not p.steiner and (_equals(p, p.next) or _area(p.prev, p, p.next) == 0):
            _remove(p)
            p = end = p.prev
            if p is p.next:
                break
            again = True
        else:
            p = p.next
        if not again and p is end:
            break
    return end


def _earcut_linked(ear, tris, stage):
    if ear is None:
        return
    stop = ear
    while ear.prev is not ear.next:
        prev, nxt = ear.prev, ear.next
        if _is_ear(ear):
            tris.append((prev.i, ear.i, nxt.i))
            _remove(ear)
            ear = stop = nxt.next
            continue
        ear = nxt
        if ear is stop:
            if stage == 0:
                _earcut_linked(_filter(ear), tris, 1)
            elif stage == 1:
                ear = _cure_local_intersections(_filter(ear), tris)
                _earcut_linked(ear, tris, 2)
            else:
                _split_earcut(ear, tris)
            break


def _is_ear(ear):
    a, b, c = ear.prev, ear, ear.next
    if _area(a, b, c) >= 0:
        return False
    x0, x1 = min(a.x, b.x, c.x), max(a.x, b.x, c.x)
    y0, y1 = min(a.y, b.y, c.y), max(a.y, b.y, c.y)
    p = c.next
    while p is not a:
        if (x0 <= p.x <= x1 and y0 <= p.y <= y1
                and _in_triangle(a.x, a.y, b.x, b.y, c.x, c.y, p.x, p.y)
                and _area(p.prev, p, p.next) >= 0):
            return False
        p = p.next
    return True


def _cure_local_intersections(start, tris):
    p = start
    while True:
        a, b = p.prev, p.next.next
        if not _equals(a, b) and _intersects(a, p, p.next, b) and _locally_inside(a, b) and _locally_inside(b, a):
            tris.append((a.i, p.i, b.i))
            _remove(p)
            _remove(p.next)
            p = start = b
        p = p.next
        if p is start:
            break
    return _filter(p)


def _split_earcut(start, tris):
    a = start
    while True:
        b = a.next.next
        while b is not a.prev:
            if a.i != b.i and _valid_diagonal(a, b):
                c = _split(a, b)
                a = _filter(a, a.next)
                c = _filter(c, c.next)
                _earcut_linked(a, tris, 0)
                _earcut_linked(c, tris, 0)
                return
            b = b.next
        a = a.next
        if a is start:
            break


def _eliminate_holes(data, hole_indices, outer):
    queue = []
    for k, h in enumerate(hole_indices):
        start = h * 2
        end = hole_indices[k + 1] * 2 if k + 1 < len(hole_indices) else len(data)
        lst = _linked_list(data, start, end, False)
        if lst is lst.next:
            lst.steiner = True
        queue.append(_leftmost(lst))
    queue.sort(key=lambda n: (n.x, n.y))
    for hole in queue:
        bridge = _hole_bridge(hole, outer)
        if bridge is None:
            continue
        rev = _split(bridge, hole)
        _filter(rev, rev.next)
        outer = _filter(bridge, bridge.next)
    return outer


def _hole_bridge(hole, outer):
    p, hx, hy, qx, m = outer, hole.x, hole.y, -math.inf, None
    while True:
        if hy <= p.y and hy >= p.next.y and p.next.y != p.y:
            x = p.x + (hy - p.y) * (p.next.x - p.x) / (p.next.y - p.y)
            if hx >= x > qx:
                qx = x
                m = p if p.x < p.next.x else p.next
                if x == hx:
                    return m
        p = p.next
        if p is outer:
            break
    if m is None:
        return None
    stop, mx, my, tan_min = m, m.x, m.y, math.inf
    p = m
    while True:
        if (hx >= p.x >= mx and hx != p.x
                and _in_triangle(hx if hy < my else qx, hy, mx, my, qx if hy < my else hx, hy, p.x, p.y)):
            tan = abs(hy - p.y) / (hx - p.x)
            if _locally_inside(p, hole) and (tan < tan_min or (tan == tan_min and (
                    p.x > m.x or (p.x == m.x and _area(m.prev, m, p.prev) < 0 and _area(p.next, m, m.next) < 0)))):
                m, tan_min = p, tan
        p = p.next
        if p is stop:
            break
    return m


def _leftmost(start):
    p = best = start
    while True:
        if p.x < best.x or (p.x == best.x and p.y < best.y):
            best = p
        p = p.next
        if p is start:
            return best


def _in_triangle(ax, ay, bx, by, cx, cy, px, py):
    return ((cx - px) * (ay - py) >= (ax - px) * (cy - py)
            and (ax - px) * (by - py) >= (bx - px) * (ay - py)
            and (bx - px) * (cy - py) >= (cx - px) * (by - py))


def _valid_diagonal(a, b):
    return (a.next.i != b.i and a.prev.i != b.i and not _intersects_polygon(a, b)
            and ((_locally_inside(a, b) and _locally_inside(b, a) and _middle_inside(a, b)
                  and (_area(a.prev, a, b.prev) or _area(a, b.prev, b)))
                 or (_equals(a, b) and _area(a.prev, a, a.next) > 0 and _area(b.prev, b, b.next) > 0)))


def _area(p, q, r):
    return (q.y - p.y) * (r.x - q.x) - (q.x - p.x) * (r.y - q.y)


def _equals(a, b):
    return a.x == b.x and a.y == b.y


def _sign(v):
    return (v > 0) - (v < 0)


def _on_segment(p, q, r):
    return min(p.x, r.x) <= q.x <= max(p.x, r.x) and min(p.y, r.y) <= q.y <= max(p.y, r.y)


def _intersects(p1, q1, p2, q2):
    o1, o2 = _sign(_area(p1, q1, p2)), _sign(_area(p1, q1, q2))
    o3, o4 = _sign(_area(p2, q2, p1)), _sign(_area(p2, q2, q1))
    if o1 != o2 and o3 != o4:
        return True
    return ((o1 == 0 and _on_segment(p1, p2, q1)) or (o2 == 0 and _on_segment(p1, q2, q1))
            or (o3 == 0 and _on_segment(p2, p1, q2)) or (o4 == 0 and _on_segment(p2, q1, q2)))


def _intersects_polygon(a, b):
    p = a
    while True:
        if p.i != a.i and p.next.i != a.i and p.i != b.i and p.next.i != b.i and _intersects(p, p.next, a, b):
            return True
        p = p.next
        if p is a:
            return False


def _locally_inside(a, b):
    if _area(a.prev, a, a.next) < 0:
        return _area(a, b, a.next) >= 0 and _area(a, a.prev, b) >= 0
    return _area(a, b, a.prev) < 0 or _area(a, a.next, b) < 0


def _middle_inside(a, b):
    p, hit = a, False
    px, py = (a.x + b.x) / 2, (a.y + b.y) / 2
    while True:
        if ((p.y > py) != (p.next.y > py) and p.next.y != p.y
                and px < (p.next.x - p.x) * (py - p.y) / (p.next.y - p.y) + p.x):
            hit = not hit
        p = p.next
        if p is a:
            return hit


def _split(a, b):
    a2, b2 = _Node(a.i, a.x, a.y), _Node(b.i, b.x, b.y)
    an, bp = a.next, b.prev
    a.next, b.prev = b, a
    a2.next, an.prev = an, a2
    b2.next, a2.prev = a2, b2
    bp.next, b2.prev = b2, bp
    return b2


def _insert(i, x, y, last):
    p = _Node(i, x, y)
    if last is None:
        p.prev = p.next = p
    else:
        p.next, p.prev = last.next, last
        last.next.prev = p
        last.next = p
    return p


def _remove(p):
    p.next.prev = p.prev
    p.prev.next = p.next


# --------------------------------------------------------------------- extrusion

class Mesh:
    def __init__(self):
        self.pos, self.nrm, self.idx = [], [], []

    def vert(self, p, n):
        self.pos.append(p)
        self.nrm.append(n)
        return len(self.pos) - 1

    def tri(self, a, b, c, facing):
        """Add a triangle, wound so that it faces `facing` (counter-clockwise seen from there)."""
        pa, pb, pc = self.pos[a], self.pos[b], self.pos[c]
        u = [pb[k] - pa[k] for k in range(3)]
        v = [pc[k] - pa[k] for k in range(3)]
        cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        if sum(cross[k] * facing[k] for k in range(3)) < 0:
            b, c = c, b
        self.idx += [a, b, c]


def extrude(mesh, outer, holes, depth):
    """One filled polygon (y up), front at z = depth, back at z = 0, walls round every ring."""
    rings = [outer] + holes
    data, starts = [], []
    for r in rings:
        starts.append(len(data) // 2)
        for x, y in r:
            data += [x, y]
    flat = [(data[k], data[k + 1]) for k in range(0, len(data), 2)]
    tris = earcut(data, starts[1:])
    for z, n in ((depth, (0.0, 0.0, 1.0)), (0.0, (0.0, 0.0, -1.0))):
        ids = [mesh.vert((x, y, z), n) for x, y in flat]
        for a, b, c in tris:
            mesh.tri(ids[a], ids[b], ids[c], n)

    cos_smooth = math.cos(math.radians(SMOOTH_DEG))
    for k, ring in enumerate(rings):
        # outer rings counter-clockwise, holes clockwise: then (dy, -dx) always points away from the material
        if (signed_area(ring) > 0) != (k == 0):
            ring = ring[::-1]
        n = len(ring)
        normals = []
        for i in range(n):
            (x0, y0), (x1, y1) = ring[i], ring[(i + 1) % n]
            length = math.hypot(x1 - x0, y1 - y0) or 1e-12
            normals.append(((y1 - y0) / length, -(x1 - x0) / length, 0.0))

        def corner(i, own):
            """Normal at ring point i for the wall `own` (i - 1 or i): shared if the turn is gentle."""
            a, b = normals[i - 1], normals[i]
            if a[0] * b[0] + a[1] * b[1] < cos_smooth:
                return normals[own]
            s = (a[0] + b[0], a[1] + b[1])
            length = math.hypot(*s) or 1e-12
            return (s[0] / length, s[1] / length, 0.0)

        for i in range(n):
            j = (i + 1) % n
            (x0, y0), (x1, y1) = ring[i], ring[j]
            n0, n1 = corner(i, i), corner(j, i)
            f0, f1 = mesh.vert((x0, y0, depth), n0), mesh.vert((x1, y1, depth), n1)
            b0, b1 = mesh.vert((x0, y0, 0.0), n0), mesh.vert((x1, y1, 0.0), n1)
            mesh.tri(f0, b0, b1, normals[i])
            mesh.tri(f0, b1, f1, normals[i])


# --------------------------------------------------------------------------- glb

def linear(hex_colour):
    """sRGB hex -> linear RGBA, which glTF's baseColorFactor is in."""
    def chan(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    return [chan(int(hex_colour[i:i + 2], 16)) for i in (1, 3, 5)] + [1.0]


def write_glb(path, name, parts):
    """parts: [(material name, colour, roughness, Mesh)] -> one node, one mesh, a primitive per part."""
    blob = bytearray()
    views, accessors, prims, materials = [], [], [], []

    def add(data, target, comp, count, kind, lo=None, hi=None):
        while len(blob) % 4:
            blob.append(0)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data), "target": target})
        blob.extend(data)
        acc = {"bufferView": len(views) - 1, "componentType": comp, "count": count, "type": kind}
        if lo is not None:
            acc["min"], acc["max"] = lo, hi
        accessors.append(acc)
        return len(accessors) - 1

    for mat_name, colour, rough, mesh in parts:
        pos = b"".join(struct.pack("<3f", *p) for p in mesh.pos)
        nrm = b"".join(struct.pack("<3f", *n) for n in mesh.nrm)
        idx = struct.pack(f"<{len(mesh.idx)}I", *mesh.idx)
        lo = [min(p[k] for p in mesh.pos) for k in range(3)]
        hi = [max(p[k] for p in mesh.pos) for k in range(3)]
        a_pos = add(pos, 34962, 5126, len(mesh.pos), "VEC3", lo, hi)
        a_nrm = add(nrm, 34962, 5126, len(mesh.nrm), "VEC3")
        a_idx = add(idx, 34963, 5125, len(mesh.idx), "SCALAR")
        materials.append({"name": mat_name, "pbrMetallicRoughness": {
            "baseColorFactor": linear(colour), "metallicFactor": 0.0, "roughnessFactor": rough}})
        prims.append({"attributes": {"POSITION": a_pos, "NORMAL": a_nrm}, "indices": a_idx,
                      "material": len(materials) - 1})

    gltf = {
        "asset": {"version": "2.0", "generator": "hologram-oct exporter/montran_sigla.py"},
        "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"name": name, "mesh": 0}],
        "meshes": [{"name": name, "primitives": prims}],
        "materials": materials, "accessors": accessors, "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    blob += b"\0" * (-len(blob) % 4)
    total = 12 + 8 + len(js) + 8 + len(blob)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total))
        f.write(struct.pack("<I4s", len(js), b"JSON") + js)
        f.write(struct.pack("<I4s", len(blob), b"BIN\0") + bytes(blob))


# --------------------------------------------------------------------------- main

def build(svg=SVG):
    by_fill = read_svg(svg)
    every = [p for rings in by_fill.values() for r in rings for p in r]
    x0, x1 = min(p[0] for p in every), max(p[0] for p in every)
    y0, y1 = min(p[1] for p in every), max(p[1] for p in every)
    cx, cy, scale = (x0 + x1) / 2, (y0 + y1) / 2, WIDTH_M / (x1 - x0)

    parts = []
    for fill, (mat_name, depth, rough) in PARTS.items():
        # SVG y runs down the page; flip it so the logo is the right way up
        rings = [[((x - cx) * scale, (cy - y) * scale) for x, y in r] for r in by_fill[fill]]
        mesh = Mesh()
        for outer, holes in polygons(rings):
            extrude(mesh, outer, holes, depth * scale)
        parts.append((mat_name, fill, rough, mesh))
    return parts


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    parts = build()
    write_glb(args.out, "Montran_Sigla", parts)
    verts = sum(len(m.pos) for *_, m in parts)
    tris = sum(len(m.idx) for *_, m in parts) // 3
    every = [p for *_, m in parts for p in m.pos]
    size = [max(p[k] for p in every) - min(p[k] for p in every) for k in range(3)]
    print(f"Montran sigla: {verts} vertices, {tris} triangles, "
          f"{size[0]:.2f} x {size[1]:.2f} x {size[2]:.3f} m -> {args.out}")


if __name__ == "__main__":
    main()
