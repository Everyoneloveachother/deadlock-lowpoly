"""Compose a hero from a generated plain base plus deliberate, named parts.

  blender -b --factory-startup <base.blend> --python hero_parts.py -- --recipe config\\heroes\\<hero>.json
          --out-dir <folder> [--prev <parts_report.json of the previous candidate>] [--probe]

<base.blend> is what `lowpoly_hero.py --save-base` wrote: stock meshes, armature and the generated plain
meshes `lp_<stock mesh>`. This script never regenerates them. It

  1. applies the recipe's "shape" rules to the base (move the vertices inside a box; change which bones they
     move with; make the right half the mirror image of the left), then its "paint" rules (recolour the faces
     inside a box),
  2. builds every part of the recipe as its own piece of geometry with its own colours, lighting normals and
     skin weights (kinds: lathe, rings, box, prism, obb, strip, band, mark, blend),
  3. joins base + parts per stock mesh without welding or re-deriving anything, so a part cannot move another,
  4. exports through the calibrated functions of lowpoly_hero.py (same scale, bone axes, colours, normals),
  5. writes parts_report.json: triangles and a content hash per part, and against --prev which parts changed.

Coordinates are the stock model's bind pose in Blender: Z up, the hero faces -Y, his left hand is at +X.
Colours are named in the recipe's "palette" and are the bytes the game shows (same values the generator logs).
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.interpolate import poly_3d_calc

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lowpoly_hero  # noqa: E402  (export functions; its main() only runs when it is the script)


def log(msg):
    print("PARTS " + msg)
    sys.stdout.flush()


def unit(v):
    v = np.asarray(v, dtype=float)
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.maximum(n, 1e-12)


class Piece:
    """Triangles with per-corner colour and normal and per-vertex bone weights."""

    def __init__(self, name, V, T, C, N, W):
        self.name = name
        self.V = np.asarray(V, dtype=float).reshape(-1, 3)
        self.T = np.asarray(T, dtype=np.int64).reshape(-1, 3)
        self.C = np.asarray(C, dtype=float).reshape(-1, 3, 3)
        self.N = np.asarray(N, dtype=float).reshape(-1, 3, 3)
        self.W = W                                  # list of {bone: weight}, one per vertex

    def digest(self):
        h = hashlib.sha1()
        h.update(np.round(self.V * 1e5).astype(np.int64).tobytes())
        h.update(self.T.tobytes())
        h.update(np.round(self.C * 255.0).astype(np.int64).tobytes())
        h.update(np.round(self.N * 1e3).astype(np.int64).tobytes())
        h.update(json.dumps([sorted((k, round(w, 4)) for k, w in d.items()) for d in self.W]).encode())
        return h.hexdigest()[:16]

    def bvh(self):
        return BVHTree.FromPolygons([Vector(v) for v in self.V], [tuple(int(i) for i in t) for t in self.T],
                                    all_triangles=True)


def face_normals(V, T):
    return unit(np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]))


def corner_normals(V, T, groups):
    """Lighting normals: faces of one smoothing group share normals at shared vertices; group -1 is flat."""
    raw = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])       # length = 2 x area
    fn = unit(raw)
    acc = {}
    for t in range(len(T)):
        if groups[t] >= 0:
            for k in range(3):
                key = (int(T[t, k]), int(groups[t]))
                acc[key] = acc.get(key, 0.0) + raw[t]
    N = np.zeros((len(T), 3, 3))
    for t in range(len(T)):
        for k in range(3):
            N[t, k] = fn[t] if groups[t] < 0 else unit(acc[(int(T[t, k]), int(groups[t]))])
    return N


_SIDE = re.compile(r"_(L|R)(?=_|$)")


def swap_side(name):
    """Bone of the other body side: clavicle_L -> clavicle_R, arm_upper_L_TWIST1 -> arm_upper_R_TWIST1."""
    return _SIDE.sub(lambda m: "_R" if m.group(1) == "L" else "_L", name)


def mirrored(piece):
    flip = np.array([-1.0, 1.0, 1.0])
    order = [0, 2, 1]
    return Piece(piece.name, piece.V * flip, piece.T[:, order], piece.C[:, order], piece.N[:, order] * flip,
                 [{swap_side(k): w for k, w in d.items()} for d in piece.W])


def joined(name, pieces):
    off, Vs, Ts, Cs, Ns, Ws = 0, [], [], [], [], []
    for p in pieces:
        Vs.append(p.V), Ts.append(p.T + off), Cs.append(p.C), Ns.append(p.N), Ws.extend(p.W)
        off += len(p.V)
    return Piece(name, np.concatenate(Vs), np.concatenate(Ts), np.concatenate(Cs), np.concatenate(Ns), Ws)


# ----------------------------------------------------------------------------- reading the base
def read_object(ob, name):
    me = ob.data
    mw = ob.matrix_world
    V = np.array([(mw @ v.co)[:] for v in me.vertices])
    attr = me.color_attributes.get("Color") or me.color_attributes[0]
    cn = me.corner_normals
    T, C, N = [], [], []
    for p in me.polygons:
        if len(p.vertices) != 3:
            raise SystemExit("PARTS FAIL: base mesh %s has a face that is not a triangle" % ob.name)
        T.append(tuple(p.vertices))
        C.append([attr.data[li].color[:3] for li in p.loop_indices])
        N.append([cn[li].vector[:] for li in p.loop_indices])
    names = [g.name for g in ob.vertex_groups]
    W = [{names[g.group]: g.weight for g in v.groups if g.weight > 0.0} for v in me.vertices]
    return Piece(name, V, T, C, N, W)


def stock_points(names):
    pts = []
    for n in names:
        ob = bpy.data.objects.get(n)
        if ob is None or ob.type != "MESH":
            raise SystemExit("PARTS FAIL: stock object %r is not in the base file" % n)
        mw = ob.matrix_world
        pts.append(np.array([(mw @ v.co)[:] for v in ob.data.vertices]))
    return np.concatenate(pts)


def stock_bvh(names):
    V, T, off = [], [], 0
    for n in names:
        ob = bpy.data.objects.get(n)
        if ob is None or ob.type != "MESH":
            raise SystemExit("PARTS FAIL: stock object %r is not in the base file" % n)
        mw = ob.matrix_world
        V.extend(mw @ v.co for v in ob.data.vertices)
        for p in ob.data.polygons:
            vs = list(p.vertices)
            for i in range(1, len(vs) - 1):
                T.append((vs[0] + off, vs[i] + off, vs[i + 1] + off))
        off += len(ob.data.vertices)
    return BVHTree.FromPolygons(V, T, all_triangles=True)


# ----------------------------------------------------------------------------- part kinds
class Ctx:
    def __init__(self, recipe, arm):
        self.recipe = recipe
        self.arm = arm
        self.palette = {k: np.array(v, dtype=float) for k, v in recipe.get("palette", {}).items()}
        self.base = {}       # stock mesh -> Piece (after paint)
        self.built = {}      # part name -> Piece
        self.probe = False

    def color(self, value):
        if isinstance(value, str):
            if value not in self.palette:
                raise SystemExit("PARTS FAIL: colour %r is not in the recipe's palette" % value)
            return self.palette[value]
        return np.array(value, dtype=float)

    def bone_head(self, name):
        b = self.arm.data.bones.get(name)
        if b is None:
            raise SystemExit("PARTS FAIL: bone %r is not in the skeleton" % name)
        return np.array((self.arm.matrix_world @ b.head_local)[:])

    def point(self, spec):
        """[x, y, z] or {"bone": name, "offset": [x, y, z]} (offset in world axes from the bone's joint)."""
        if isinstance(spec, dict):
            return self.bone_head(spec["bone"]) + np.array(spec.get("offset", (0.0, 0.0, 0.0)), dtype=float)
        return np.array(spec, dtype=float)

    def frame(self, name):
        """(origin, axes) of a named frame of the recipe's "frames": a thing that sits at an angle (a gun) is
        described in its own length/width/depth directions. Without a name: the model's own axes."""
        if not name:
            return np.zeros(3), np.eye(3)
        f = self.recipe.get("frames", {}).get(name)
        if f is None:
            raise SystemExit("PARTS FAIL: frame %r is not in the recipe's \"frames\"" % name)
        a0 = unit(np.array(f["along"], dtype=float))
        a1 = np.array(f["side"], dtype=float)
        a1 = unit(a1 - a0 * np.dot(a1, a0))
        return np.array(f["origin"], dtype=float), np.stack([a0, a1, np.cross(a0, a1)])

    def target(self, spec, mesh):
        """Surface a strip or mark lies on: "base", "part:<name>" or "stock:<object>[+<object>]"."""
        if spec == "base":
            return self.base[mesh].bvh(), self.base[mesh]
        if spec.startswith("part:"):
            p = self.built.get(spec[5:])
            if p is None:
                raise SystemExit("PARTS FAIL: %r must come after the part it lies on in the recipe" % spec)
            return p.bvh(), p
        if spec.startswith("stock:"):
            return stock_bvh(spec[6:].split("+")), None
        raise SystemExit("PARTS FAIL: unknown surface %r" % spec)

    def weights(self, spec, mesh, P, piece=None, tri=None):
        """Rigid on one bone ("head"); "follow": moves with the spot of the surface it lies on (the weights of
        that triangle's corners, blended, so neighbouring vertices of a part never jump from one bone to
        another); "stock:<object>[+<object>]": the same, taken from the stock model's own skin, for a part
        that stands off the body (a shoulder cap) and should move the way stock's does."""
        if spec.startswith("stock:"):
            bvh, sV, sT, sW = stock_skin(tuple(spec[6:].split("+")))
            out = surface_weights(bvh, sV, sT, sW, P)
            if any(not d for d in out):                  # stock has only cloth there: move with the body
                back = self.weights("follow", mesh, P)
                out = [d or b for d, b in zip(out, back)]
            return out
        if spec != "follow":
            if self.arm.data.bones.get(spec) is None:
                raise SystemExit("PARTS FAIL: bone %r is not in the skeleton" % spec)
            return [{spec: 1.0} for _ in P]
        src = piece if piece is not None else self.base[mesh]
        return surface_weights(src.bvh(), src.V, src.T, src.W, P)


def surface_weights(bvh, V, T, W, P):
    """Bone weights at the nearest spot of a skinned surface for every point of P: the three corner weights
    blended by where the spot lies in its triangle, four strongest bones kept."""
    out = []
    for p in P:
        loc, _n, idx, _d = bvh.find_nearest(Vector(p))
        vs = [int(v) for v in T[idx]]
        bary = poly_3d_calc([Vector(V[v]) for v in vs], loc)
        acc = {}
        for v, b in zip(vs, bary):
            total = sum(W[v].values())
            if total > 0.0:
                for bone, w in W[v].items():
                    acc[bone] = acc.get(bone, 0.0) + b * w / total
        top = sorted(acc.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
        total = sum(w for _b, w in top)
        out.append({b: w / total for b, w in top if w / total >= 0.01} if total > 0.0 else {})
    return out


_STOCK_SKIN = {}


def stock_skin(names):
    """(bvh, vertices, triangles, weights) of stock meshes. Cloth bones ("$cloth...") are left out: nothing
    simulates them in our model."""
    if names not in _STOCK_SKIN:
        V, T, W, off = [], [], [], 0
        for n in names:
            ob = bpy.data.objects.get(n)
            if ob is None or ob.type != "MESH":
                raise SystemExit("PARTS FAIL: stock object %r is not in the base file" % n)
            mw = ob.matrix_world
            gn = [g.name for g in ob.vertex_groups]
            for v in ob.data.vertices:
                V.append((mw @ v.co)[:])
                W.append({gn[g.group]: g.weight for g in v.groups if g.weight > 0.0 and not gn[g.group].startswith("$")})
            for p in ob.data.polygons:
                vs = list(p.vertices)
                for i in range(1, len(vs) - 1):
                    T.append((vs[0] + off, vs[i] + off, vs[i + 1] + off))
            off += len(ob.data.vertices)
        V = np.array(V)
        _STOCK_SKIN[names] = (BVHTree.FromPolygons([Vector(v) for v in V], T, all_triangles=True), V, T, W)
    return _STOCK_SKIN[names]


def part_lathe(ctx, spec, mesh):
    """A shape turned around a vertical axis: helmets, hats, heads, bottles. Each ring's outline is measured
    from the stock object in `sides` directions (front and back stay different; left and right are made equal),
    or given outright with "r". Bands between rings are flat-coloured; a ring marked "hard" keeps a crease."""
    sides = int(spec.get("sides", 12))
    P = stock_points(spec["measure"]) if spec.get("measure") else None
    if P is not None:
        z0, z1 = float(P[:, 2].min()), float(P[:, 2].max())
    else:
        z0, z1 = spec["z_range"]
    if "axis" in spec:
        cx, cy = spec["axis"]
    else:
        mid = P[(P[:, 2] > z0 + 0.5 * (z1 - z0)) & (P[:, 2] < z0 + 0.9 * (z1 - z0))]
        cx, cy = 0.0, float((mid[:, 1].min() + mid[:, 1].max()) / 2.0)
    theta = 2.0 * math.pi * np.arange(sides) / sides
    dirs = np.stack([np.sin(theta), -np.cos(theta)], axis=1)        # k = 0 looks to the front (-Y)
    if P is not None:
        rad = np.hypot(P[:, 0] - cx, P[:, 1] - cy)
        ang = np.arctan2(P[:, 0] - cx, -(P[:, 1] - cy)) % (2.0 * math.pi)
    rings = spec["rings"]
    R = np.zeros((len(rings), sides))
    Z = np.zeros(len(rings))
    for i, ring in enumerate(rings):
        Z[i] = ring["z"] if "z" in ring else z0 + ring["t"] * (z1 - z0)
        if "r" in ring:
            r = ring["r"]
            if isinstance(r, (int, float)):
                R[i] = r
            else:                                   # [front, side, back]
                c = np.cos(theta)
                s2 = np.sin(theta) ** 2
                R[i] = s2 * r[1] + (1.0 - s2) * np.where(c > 0, r[0], r[2])
        else:
            slab = ring.get("slab", 0.04) * (z1 - z0)
            pick = np.abs(P[:, 2] - Z[i]) <= slab
            for k in range(sides):
                d = np.abs((ang - theta[k] + math.pi) % (2.0 * math.pi) - math.pi)
                m = pick & (d <= math.pi / sides)
                R[i, k] = np.percentile(rad[m], ring.get("pct", 92)) if m.sum() >= 3 else np.nan
            if np.isnan(R[i]).all():
                raise SystemExit("PARTS FAIL: %s ring %d finds no stock surface at height %.3f" % (spec["name"], i, Z[i]))
            for k in range(sides):                  # empty directions take their neighbours' mean
                if np.isnan(R[i, k]):
                    near = [R[i, (k + s) % sides] for s in (-2, -1, 1, 2) if not np.isnan(R[i, (k + s) % sides])]
                    R[i, k] = float(np.mean(near)) if near else float(np.nanmean(R[i]))
        R[i] = 0.5 * (R[i] + R[i][(-np.arange(sides)) % sides])     # left = right
        R[i] = R[i] * ring.get("scale", 1.0) + ring.get("grow", 0.0)
        if "front" in ring:                          # extra reach to the front only (a peak), fading to the sides
            R[i] += ring["front"] * np.clip(np.cos(theta), 0.0, 1.0) ** ring.get("front_sharp", 2.0)
        Z[i] += ring.get("dz", 0.0)
    if ctx.probe:
        log("  %s axis x %.3f y %.3f, stock height %.3f to %.3f" % (spec["name"], cx, cy, z0, z1))
        for i, ring in enumerate(rings):
            log("  %s ring %d z %.3f  front %.3f side %.3f back %.3f  (%s)" % (
                spec["name"], i, Z[i], R[i, 0], R[i, sides // 4], R[i, sides // 2], ring.get("color", "-")))
    V = []
    for i in range(len(rings)):
        tilt = rings[i].get("tilt", 0.0)             # the ring's front edge this much lower than its back edge
        droop = rings[i].get("droop", 0.0)           # the ring's farthest points this much lower than its nearest
        spread = max(R[i].max() - R[i].min(), 1e-9)
        for k in range(sides):
            x, y = cx + R[i, k] * dirs[k, 0], cy + R[i, k] * dirs[k, 1]
            V.append((x, y, Z[i] - tilt * 0.5 * math.cos(theta[k]) * (R[i, k] / max(R[i].max(), 1e-9))
                      - droop * (R[i, k] - R[i].min()) / spread))
    T, C, G = [], [], []
    group = 0
    for i in range(len(rings) - 1):
        col = ctx.color(rings[i]["color"])
        if rings[i].get("hard") and i > 0:
            group += 1
        for k in range(sides):
            a, b = i * sides + k, i * sides + (k + 1) % sides
            c, d = a + sides, b + sides
            T += [(a, b, d), (a, d, c)]
            C += [np.tile(col, (3, 1))] * 2
            G += [group, group]
    last = len(rings) - 1
    if spec.get("top") == "open":                   # a collar or cuff: no lid (give it an inner wall instead)
        top = None
    elif spec.get("apex") is not None:              # close the top to a point
        top = len(V)
        V.append((cx, cy, Z[last] + spec["apex"]))
        col = ctx.color(rings[last]["color"])
        if rings[last].get("hard"):
            group += 1
        for k in range(sides):
            a, b = last * sides + k, last * sides + (k + 1) % sides
            T.append((a, b, top)), C.append(np.tile(col, (3, 1))), G.append(group)
    else:
        top = len(V)
        V.append((cx, cy, Z[last]))
        col = ctx.color(rings[last].get("color", rings[last - 1]["color"]))
        for k in range(sides):
            a, b = last * sides + k, last * sides + (k + 1) % sides
            T.append((a, b, top)), C.append(np.tile(col, (3, 1))), G.append(-1)
    if spec.get("bottom", True):                    # flat underside (the underside of a brim)
        bot = len(V)
        V.append((cx, cy, float(np.mean(Z[0]))))
        col = ctx.color(spec.get("bottom_color", rings[0]["color"]))
        for k in range(sides):
            a, b = k, (k + 1) % sides
            T.append((b, a, bot)), C.append(np.tile(col, (3, 1))), G.append(-1)
    V = np.array(V)
    T = np.array(T)
    return Piece(spec["name"], V, T, np.array(C), corner_normals(V, T, G), ctx.weights(spec["bone"], mesh, V))


def part_rings(ctx, spec, mesh):
    """A shape stacked from level rings that need not share a centre: shoulder caps, pads, pouches with a slant.
    Each ring is the eight-sided outline of the box "x": [from, to], "y": [from, to] at height "z"; "boxy"
    (0 round .. 1 square) pushes its corners out. Rings go bottom to top; the band above a ring takes that
    ring's colour. The underside is flat, the top closes to a low lid ("lid": extra height at its middle)."""
    sides = 8
    rings = spec["rings"]
    boxy = spec.get("boxy", 0.25)
    V = []
    for ring in rings:
        (x0, x1), (y0, y1) = ring["x"], ring["y"]
        cx, cy, rx, ry = 0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * abs(x1 - x0), 0.5 * abs(y1 - y0)
        b = ring.get("boxy", boxy)
        for k in range(sides):                       # k = 0 points to +X, then round through the front (-Y)
            a = 2.0 * math.pi * k / sides
            c, s = math.cos(a), math.sin(a)
            if k % 2:                                # a corner: between the ellipse and the box's own corner
                f = (1.0 - b) + b * math.sqrt(2.0)
                c, s = c * f, s * f
            V.append((cx + rx * c, cy - ry * s, ring["z"]))
    T, C, G = [], [], []
    group = 0
    for i in range(len(rings) - 1):
        col = ctx.color(rings[i]["color"])
        if rings[i].get("hard") and i > 0:
            group += 1
        for k in range(sides):
            a, b2 = i * sides + k, i * sides + (k + 1) % sides
            c2, d = a + sides, b2 + sides
            T += [(a, b2, d), (a, d, c2)]
            C += [np.tile(col, (3, 1))] * 2
            G += [group, group]
    last = len(rings) - 1
    top = len(V)
    V.append((float(np.mean([v[0] for v in V[last * sides:]])), float(np.mean([v[1] for v in V[last * sides:top]])),
              rings[last]["z"] + spec.get("lid", 0.0)))
    col = ctx.color(rings[last].get("color", rings[last - 1]["color"]))
    if rings[last].get("hard"):
        group += 1
    for k in range(sides):
        a, b2 = last * sides + k, last * sides + (k + 1) % sides
        T.append((a, b2, top)), C.append(np.tile(col, (3, 1))), G.append(group)
    bot = len(V)
    V.append((float(np.mean([v[0] for v in V[:sides]])), float(np.mean([v[1] for v in V[:sides]])), rings[0]["z"]))
    col = ctx.color(spec.get("bottom_color", rings[0]["color"]))
    for k in range(sides):
        T.append(((k + 1) % sides, k, bot)), C.append(np.tile(col, (3, 1))), G.append(-1)
    V = np.array(V)
    T = np.array(T)
    cen = V[:top].mean(axis=0)                      # outward winding whichever way the rings were listed
    fn = face_normals(V, T)
    out = sum(float(np.dot(fn[t], V[T[t]].mean(axis=0) - cen)) for t in range(len(T)))
    if out < 0:
        T = T[:, [0, 2, 1]]
    if ctx.probe:
        for i, ring in enumerate(rings):
            log("  %s ring %d z %.3f  x %.3f..%.3f  y %.3f..%.3f" % (spec["name"], i, ring["z"], *ring["x"], *ring["y"]))
    return Piece(spec["name"], V, T, np.array(C), corner_normals(V, T, G),
                 ctx.weights(spec.get("bone", "follow"), mesh, V))


def rot_matrix(deg):
    rx, ry, rz = (math.radians(a) for a in deg)
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    mx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    my = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    mz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return mz @ my @ mx


def part_box(ctx, spec, mesh):
    """A box, optionally tapered towards its local +Z end and rotated (degrees about X, Y, Z in that order).
    "colors" may give one colour per face: [-x, +x, -y, +y, -z, +z]."""
    c = ctx.point(spec["at"])
    sx, sy, sz = (0.5 * s for s in spec["size"])
    tx, ty = spec.get("taper", (1.0, 1.0))
    corners = np.array([(-sx, -sy, -sz), (sx, -sy, -sz), (sx, sy, -sz), (-sx, sy, -sz),
                        (-sx * tx, -sy * ty, sz), (sx * tx, -sy * ty, sz), (sx * tx, sy * ty, sz), (-sx * tx, sy * ty, sz)])
    if "shear" in spec:                              # top end pushed sideways: [dx, dy]
        corners[4:, 0] += spec["shear"][0]
        corners[4:, 1] += spec["shear"][1]
    V = corners @ rot_matrix(spec.get("rot", (0.0, 0.0, 0.0))).T + c
    quads = [(0, 4, 7, 3), (1, 2, 6, 5), (0, 1, 5, 4), (3, 7, 6, 2), (0, 3, 2, 1), (4, 5, 6, 7)]
    cols = spec.get("colors") or [spec["color"]] * 6
    T, C = [], []
    for q, col in zip(quads, cols):
        T += [(q[0], q[1], q[2]), (q[0], q[2], q[3])]
        C += [np.tile(ctx.color(col), (3, 1))] * 2
    T = np.array(T)
    return Piece(spec["name"], V, T, np.array(C), corner_normals(V, T, [-1] * len(T)),
                 ctx.weights(spec["bone"], mesh, V))


def part_prism(ctx, spec, mesh):
    """A straight bar or cylinder between two points: gun barrels, rods, plates, grips. "sides": 4 is a bar
    with the cross-section "size": [width, depth]; more sides is a cylinder with "r" (or "size" for an oval).
    "up" says where the width's direction points. "sections": [[t, scale], ...] steps the cross-section along
    its length (t from 0 at "from" to 1 at "to"; two entries at one t make a shoulder); "colors" gives one
    colour per band between sections. With "frame" all points and directions are in that frame of the recipe."""
    org, axes = ctx.frame(spec.get("frame"))
    a = org + np.array(spec["from"], dtype=float) @ axes
    b = org + np.array(spec["to"], dtype=float) @ axes
    length = float(np.linalg.norm(b - a))
    if length < 1e-6:
        raise SystemExit("PARTS FAIL: %s has no length" % spec["name"])
    ax = (b - a) / length
    hint = np.array(spec["up"], dtype=float) @ axes if "up" in spec else (
        axes[2] if abs(np.dot(ax, axes[2])) < 0.9 else axes[1])
    u = unit(hint - ax * np.dot(hint, ax))
    v = np.cross(ax, u)
    sides = int(spec.get("sides", 4))
    if "size" in spec:
        ru, rv = 0.5 * spec["size"][0], 0.5 * spec["size"][1]
    else:
        ru = rv = float(spec["r"])
    sections = spec.get("sections", [[0.0, 1.0], [1.0, 1.0]])
    turn = math.radians(spec.get("turn", 0.0))
    V = []
    for t, s in sections:
        c = a + ax * (length * t)
        for k in range(sides):
            if sides == 4:                           # a bar: corners, so "size" is its true width and depth
                cu, cv = ((1, 1), (-1, 1), (-1, -1), (1, -1))[k]
            else:
                ang = turn + 2.0 * math.pi * k / sides
                cu, cv = math.cos(ang), math.sin(ang)
            V.append(c + s * (cu * ru * u + cv * rv * v))
    bands = len(sections) - 1
    cols = spec.get("colors") or [spec["color"]] * bands
    T, C, G = [], [], []
    for i in range(bands):
        col = np.tile(ctx.color(cols[i % len(cols)]), (3, 1))
        for k in range(sides):
            p, q = i * sides + k, i * sides + (k + 1) % sides
            T += [(p, q, q + sides), (p, q + sides, p + sides)]
            C += [col, col]
            G += [-1, -1] if sides == 4 or spec.get("flat") else [i, i]
    caps = spec.get("caps", [True, True])
    for end, on in ((0, caps[0]), (bands, caps[1])):
        if not on:
            continue
        col = np.tile(ctx.color(spec.get("cap_color", cols[min(end, bands - 1) % len(cols)])), (3, 1))
        for k in range(1, sides - 1):                # the rings run anticlockwise seen from the "to" end
            tri = (end * sides, end * sides + k, end * sides + k + 1)
            T.append(tri if end else (tri[0], tri[2], tri[1])), C.append(col), G.append(-1)
    V = np.array(V)
    T = np.array(T)
    if ctx.probe:
        log("  %s prism: %.3f long, %d sides, from %s to %s" % (spec["name"], length, sides, np.round(a, 3).tolist(),
                                                              np.round(b, 3).tolist()))
    return Piece(spec["name"], V, T, np.array(C), corner_normals(V, T, G),
                 ctx.weights(spec.get("bone", "follow"), mesh, V))


def stock_group_points(names, bones, min_weight=0.5):
    """Stock vertices skinned mostly to the given bones (exact names, or a prefix ending in '*')."""
    pts = []
    for n in names:
        ob = bpy.data.objects.get(n)
        if ob is None or ob.type != "MESH":
            raise SystemExit("PARTS FAIL: stock object %r is not in the base file" % n)
        want = set()
        for g in ob.vertex_groups:
            for b in bones:
                if g.name == b or (b.endswith("*") and g.name.startswith(b[:-1])):
                    want.add(g.index)
        mw = ob.matrix_world
        for v in ob.data.vertices:
            if sum(g.weight for g in v.groups if g.group in want) >= min_weight:
                pts.append((mw @ v.co)[:])
    return np.array(pts)


def part_obb(ctx, spec, mesh):
    """The tight box around one rigid piece of the stock model: the stock vertices skinned to "group" bones
    (a gun's barrel, a baton, a lantern). The box takes the piece's own directions, so it sits and points
    exactly like the original, and it is skinned to the same bone, so it moves like the original."""
    P = spec["_points"] if "_points" in spec else (
        stock_group_points(spec["measure"], spec["group"]) if spec.get("group") else stock_points(spec["measure"]))
    if len(P) < 8:
        raise SystemExit("PARTS FAIL: %s finds only %d stock vertices for %s" % (spec["name"], len(P), spec.get("group")))
    if spec.get("slabs", 1) > 1 and "_points" not in spec:
        # a long piece (a gun) as a row of boxes along its own long direction: each slab is as wide and as deep
        # as the piece is there, so the row keeps the piece's stepped outline and stays one straight object
        n = int(spec["slabs"])
        c0 = P.mean(axis=0)
        _u, _s, vt = np.linalg.svd(P - c0, full_matrices=False)
        axes = vt.copy()
        if np.linalg.det(axes) < 0:
            axes[2] = -axes[2]
        q = (P - c0) @ axes.T
        trim = spec.get("trim", 2.0)
        lo0, hi0 = np.percentile(q[:, 0], 0.5), np.percentile(q[:, 0], 99.5)
        cuts = spec.get("cuts")                      # optional slab borders as fractions of the length
        edges = lo0 + (hi0 - lo0) * (np.array([0.0] + list(cuts) + [1.0]) if cuts else np.linspace(0.0, 1.0, n + 1))
        cols = spec.get("slab_colors") or [spec["color"]]
        quads = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
        boxes = []
        for i in range(len(edges) - 1):
            m = (q[:, 0] >= edges[i]) & (q[:, 0] <= edges[i + 1])
            if m.sum() < 8:
                continue
            l1, h1 = np.percentile(q[m, 1], trim), np.percentile(q[m, 1], 100.0 - trim)
            l2, h2 = np.percentile(q[m, 2], trim), np.percentile(q[m, 2], 100.0 - trim)
            if spec.get("slab_scale"):               # per slab [wide, deep] factor about the slab's own middle
                s1, s2 = spec["slab_scale"][i]
                l1, h1 = 0.5 * (l1 + h1) - 0.5 * (h1 - l1) * s1, 0.5 * (l1 + h1) + 0.5 * (h1 - l1) * s1
                l2, h2 = 0.5 * (l2 + h2) - 0.5 * (h2 - l2) * s2, 0.5 * (l2 + h2) + 0.5 * (h2 - l2) * s2
            corners = []
            for x in (edges[i], edges[i + 1]):
                for y, z in ((l1, l2), (h1, l2), (h1, h2), (l1, h2)):
                    corners.append((x, y, z))
            V = np.array(corners) @ axes + c0
            T, C = [], []
            col = np.tile(ctx.color(cols[i % len(cols)]), (3, 1))
            for qd in quads:
                T += [(qd[0], qd[1], qd[2]), (qd[0], qd[2], qd[3])]
                C += [col, col]
            T = np.array(T)
            cen = V.mean(axis=0)
            fn = face_normals(V, T)
            for t in range(len(T)):
                if np.dot(fn[t], V[T[t]].mean(axis=0) - cen) < 0:
                    T[t] = T[t][[0, 2, 1]]
            if ctx.probe:
                log("  %s slab %d: %.3f to %.3f along, %.3f x %.3f across (%d stock vertices)" % (
                    spec["name"], i, edges[i], edges[i + 1], h1 - l1, h2 - l2, int(m.sum())))
            boxes.append(Piece(spec["name"], V, T, np.array(C), corner_normals(V, T, [-1] * len(T)),
                               ctx.weights(spec["bone"], mesh, V)))
        return joined(spec["name"], boxes)
    if spec.get("clusters", 1) > 1 and "_points" not in spec:
        # several boxes: the piece is split into compact chunks (same result every run) and each gets its own box
        k = int(spec["clusters"])
        centres = [P[np.argmax(np.linalg.norm(P - P.mean(axis=0), axis=1))]]
        for _ in range(k - 1):
            d = np.min([np.linalg.norm(P - c0, axis=1) for c0 in centres], axis=0)
            centres.append(P[np.argmax(d)])
        centres = np.array(centres)
        for _ in range(25):
            lab = np.argmin(np.linalg.norm(P[:, None, :] - centres[None, :, :], axis=2), axis=1)
            centres = np.array([P[lab == j].mean(axis=0) if (lab == j).any() else centres[j] for j in range(k)])
        cols = spec.get("cluster_colors") or [spec["color"]]
        order = np.argsort(-centres[:, 2])           # highest chunk first, so colours are assigned predictably
        boxes = []
        for n, j in enumerate(order):
            if (lab == j).sum() < 8:
                continue
            sub = dict(spec, _points=P[lab == j], color=cols[n % len(cols)], name="%s_%d" % (spec["name"], n))
            sub.pop("colors", None)
            boxes.append(part_obb(ctx, sub, mesh))
        return joined(spec["name"], boxes)
    c = P.mean(axis=0)
    _u, _s, vt = np.linalg.svd(P - c, full_matrices=False)
    axes = vt                                         # rows: longest, middle, shortest direction
    if "along" in spec:                              # force the long direction (a vector), keep the rest tidy
        a0 = unit(np.array(spec["along"], dtype=float))
        a1 = unit(axes[1] - a0 * np.dot(axes[1], a0))
        axes = np.stack([a0, a1, np.cross(a0, a1)])
    if np.linalg.det(axes) < 0:
        axes[2] = -axes[2]
    q = (P - c) @ axes.T
    lo = np.percentile(q, spec.get("trim", 2.0), axis=0)
    hi = np.percentile(q, 100.0 - spec.get("trim", 2.0), axis=0)
    grow = np.array(spec.get("grow", (1.0, 1.0, 1.0)), dtype=float)
    mid, half = 0.5 * (lo + hi), 0.5 * (hi - lo) * grow
    half = np.maximum(half, spec.get("min_half", 0.008))
    t0, t1 = spec.get("taper", (1.0, 1.0))           # cross-section scale at the far end of the long direction
    corners = []
    for sx in (-1.0, 1.0):
        k1, k2 = (t0, t1) if sx > 0 else (1.0, 1.0)
        for sy, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            corners.append((mid[0] + sx * half[0], mid[1] + sy * half[1] * k1, mid[2] + sz * half[2] * k2))
    V = np.array(corners) @ axes + c
    quads = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    cols = spec.get("colors") or [spec["color"]] * 6   # [near end, far end, then the four long sides]
    T, C = [], []
    for qd, col in zip(quads, cols):
        T += [(qd[0], qd[1], qd[2]), (qd[0], qd[2], qd[3])]
        C += [np.tile(ctx.color(col), (3, 1))] * 2
    T = np.array(T)
    cen = V.mean(axis=0)                             # outward winding whatever the axes' handedness
    fn = face_normals(V, T)
    for t in range(len(T)):
        if np.dot(fn[t], V[T[t]].mean(axis=0) - cen) < 0:
            T[t] = T[t][[0, 2, 1]]
    if ctx.probe:
        log("  %s box: centre %s, half sizes %s, long direction %s (%d stock vertices)" % (
            spec["name"], np.round(c, 3).tolist(), np.round(half, 3).tolist(), np.round(axes[0], 2).tolist(), len(P)))
    return Piece(spec["name"], V, T, np.array(C), corner_normals(V, T, [-1] * len(T)),
                 ctx.weights(spec["bone"], mesh, V))


def part_strip(ctx, spec, mesh):
    """A flat band lying on a surface along a line of points: straps, belts, cords, piping."""
    bvh, piece = ctx.target(spec.get("onto", "base"), mesh)
    if "ring" in spec:                               # a band right round a limb: cuffs, arm bands, boot tops
        ring = spec["ring"]
        c = ctx.point(ring["center"])
        ax = unit(np.array(ring["axis"], dtype=float))
        u = unit(np.cross(ax, (0.0, 0.0, 1.0) if abs(ax[2]) < 0.9 else (1.0, 0.0, 0.0)))
        v = np.cross(ax, u)
        count = int(ring.get("count", 8))
        pts = [c + ring["radius"] * (math.cos(2 * math.pi * i / count) * u + math.sin(2 * math.pi * i / count) * v)
               for i in range(count)]
        spec = dict(spec, closed=True)
    else:
        pts = [ctx.point(p) for p in spec["points"]]
    step = spec.get("step", 0.05)
    dense = []
    for a, b in zip(pts[:-1], pts[1:]):
        n = max(1, int(math.ceil(np.linalg.norm(b - a) / step)))
        dense += [a + (b - a) * (i / n) for i in range(n)]
    dense.append(pts[-1])
    if spec.get("closed"):
        a, b = pts[-1], pts[0]
        n = max(1, int(math.ceil(np.linalg.norm(b - a) / step)))
        dense += [a + (b - a) * (i / n) for i in range(1, n)]
    lift = spec.get("lift", 0.006)
    half = 0.5 * spec["width"]
    half_end = 0.5 * spec.get("width_end", spec["width"])   # a wedge: the band's width at its last point
    locs, nors = [], []
    for p in dense:
        loc, n, _i, _d = bvh.find_nearest(Vector(p))
        loc, n = np.array(loc[:]), unit(np.array(n[:]))
        if np.dot(p - loc, n) < 0 and spec.get("outside", True) and np.linalg.norm(p - loc) > 1e-6:
            pass                                    # the guide point was inside the surface: still use its outside
        locs.append(loc), nors.append(n)
    locs, nors = np.array(locs), np.array(nors)
    for _ in range(spec.get("relax", 0)):           # even out the line itself (facets pull guide points about)
        ll = locs.copy()
        ll[1:-1] = 0.25 * locs[:-2] + 0.5 * locs[1:-1] + 0.25 * locs[2:]
        locs = ll
    for _ in range(spec.get("smooth", 1)):          # calm the normals so the band does not twist at facets
        nn = nors.copy()
        nn[1:-1] = unit(nors[:-2] + 2.0 * nors[1:-1] + nors[2:])
        nors = nn
    count = len(locs)
    closed = bool(spec.get("closed"))
    across = max(1, int(spec.get("drape", 1)))      # a wide band: this many strips side by side, each lying
    row = across + 1                                 # on the surface, so its edges do not stand off a curve
    V, N1 = [], []
    for i in range(count):
        if closed:
            tan = locs[(i + 1) % count] - locs[i - 1]
        else:
            tan = locs[min(i + 1, count - 1)] - locs[max(i - 1, 0)]
        side = unit(np.cross(nors[i], unit(tan)))
        h = half + (half_end - half) * (i / max(count - 1, 1))
        for j in range(row):
            off = side * (h * (2.0 * j / across - 1.0))
            if across == 1:
                V.append(locs[i] + off + nors[i] * lift)
                N1.append(nors[i])
            else:
                loc, n, _i, _d = bvh.find_nearest(Vector(locs[i] + off + nors[i] * 0.03))
                n = unit(np.array(n[:]))
                if np.dot(n, nors[i]) < 0:
                    n = -n
                V.append(np.array(loc[:]) + n * lift)
                N1.append(n)
    T, C, N = [], [], []
    col = np.tile(ctx.color(spec["color"]), (3, 1))
    segs = count if closed else count - 1
    for i in range(segs):
        for j in range(across):
            a, b = row * i + j, row * i + j + 1
            c, d = row * ((i + 1) % count) + j, row * ((i + 1) % count) + j + 1
            for tri in ((a, c, d), (a, d, b)):
                T.append(tri)
                C.append(col)
                N.append([N1[k] for k in tri])
    V = np.array(V)
    T = np.array(T)
    # make sure the band faces away from the surface it lies on
    fn = face_normals(V, T)
    for t in range(len(T)):
        if np.dot(fn[t], N[t][0]) < 0:
            T[t] = T[t][[0, 2, 1]]
            N[t] = [N[t][0], N[t][2], N[t][1]]
    return Piece(spec["name"], V, T, np.array(C), np.array(N),
                 ctx.weights(spec.get("bone", "follow"), mesh, V, piece))


def part_band(ctx, spec, mesh):
    """A clean hoop round a limb (cuff, arm band, boot top): a short tube about an axis, its radius measured
    from the base so it sits just outside the limb. Unlike a strip it is not draped, so its edges stay straight."""
    c = ctx.point(spec["center"])
    ax = unit(np.array(spec["axis"], dtype=float))
    half = 0.5 * spec["width"]
    bvh = ctx.base[mesh].bvh()
    sides = int(spec.get("sides", 8))
    u = unit(np.cross(ax, (0.0, 0.0, 1.0) if abs(ax[2]) < 0.9 else (1.0, 0.0, 0.0)))
    v = np.cross(ax, u)
    lift = spec.get("lift", 0.008)
    reach = spec.get("reach", 0.3)
    flare = spec.get("flare", 1.0)                   # radius factor at the far end (along the axis)
    V, radii = [], []
    for s, k in ((-half, 1.0), (half, flare)):
        o = c + ax * s
        ring = []
        for i in range(sides):                       # where does the limb's surface lie in this direction?
            a = 2.0 * math.pi * i / sides
            d = math.cos(a) * u + math.sin(a) * v
            hit = bvh.ray_cast(Vector(o), Vector(d), reach)
            ring.append(float(hit[3]) if hit[0] is not None else np.nan)
        ring = np.array(ring)
        if np.isnan(ring).all():
            raise SystemExit("PARTS FAIL: %s is not inside the limb (no surface found round its centre)" % spec["name"])
        ring[np.isnan(ring)] = np.nanmean(ring)
        ring = np.minimum(ring, np.median(ring) * 1.35)      # a ray that slips past the limb must not make a spike
        if "radius" in spec:
            ring[:] = spec["radius"]
        radii.append(ring)
        for i in range(sides):
            a = 2.0 * math.pi * i / sides
            V.append(o + (ring[i] + lift) * k * (math.cos(a) * u + math.sin(a) * v))
    if ctx.probe:
        log("  %s band radius %.3f to %.3f" % (spec["name"], float(np.min(radii)), float(np.max(radii))))
    V = np.array(V)
    T = []
    for i in range(sides):
        a, b = i, (i + 1) % sides
        T += [(a, b, b + sides), (a, b + sides, a + sides)]
    T = np.array(T)
    fn = face_normals(V, T)
    for t in range(len(T)):                          # outward
        mid = V[T[t]].mean(axis=0) - c
        if np.dot(fn[t], mid - ax * np.dot(mid, ax)) < 0:
            T[t] = T[t][[0, 2, 1]]
    C = np.tile(ctx.color(spec["color"]), (len(T), 3, 1))
    return Piece(spec["name"], V, T, C, corner_normals(V, T, [0] * len(T)),
                 ctx.weights(spec.get("bone", "follow"), mesh, V))


SHAPES = {
    "diamond": [(0.0, 0.5), (0.5, 0.0), (0.0, -0.5), (-0.5, 0.0)],
    "rect": [(-0.5, 0.5), (0.5, 0.5), (0.5, -0.5), (-0.5, -0.5)],
    "shield": [(-0.5, 0.5), (0.5, 0.5), (0.5, -0.1), (0.0, -0.5), (-0.5, -0.1)],
    "chevron": [(-0.5, 0.5), (0.0, 0.15), (0.5, 0.5), (0.5, 0.05), (0.0, -0.5), (-0.5, 0.05)],
    "octagon": [(-0.2, 0.5), (0.2, 0.5), (0.5, 0.2), (0.5, -0.2), (0.2, -0.5), (-0.2, -0.5), (-0.5, -0.2), (-0.5, 0.2)],
    # one stripe of a rank badge: a thin V. Its height is the drop from the arm tips to the point.
    "vstripe": [(-0.5, 0.5), (0.0, -0.22), (0.5, 0.5), (0.5, 0.22), (0.0, -0.5), (-0.5, 0.22)],
}
HUBS = {"vstripe": (0.0, -0.36)}                    # where a shape's triangles meet, if not at its middle


def part_mark(ctx, spec, mesh):
    """A small flat shape floating just off a surface: badges, buttons, buckles, stripes. "wrap" folds a wide
    one round a limb (give it "columns", not an outline); "on_plane" lays it on another mark."""
    bvh, piece = ctx.target(spec.get("onto", "base"), mesh)
    p = ctx.point(spec["at"])
    loc, n, _i, _d = bvh.find_nearest(Vector(p))
    loc, n = np.array(loc[:]), unit(np.array(n[:]))
    if spec.get("on_plane"):
        # on the flat face of another mark (stripes on a badge): straight down onto its plane, also where the
        # guide point is past its outline; the nearest spot would be its edge and stripes would pile up there
        flat = ctx.built.get(spec["on_plane"])
        if flat is None:
            raise SystemExit("PARTS FAIL: %r must come after the part it lies on in the recipe" % spec["on_plane"])
        n = unit(flat.N[0][0])
        if np.dot(p - flat.V[0], n) < 0:
            n = -n
        loc = p - n * np.dot(p - flat.V[0], n)
        piece = flat
    away = p - loc
    if spec.get("steady") and np.linalg.norm(away) > 1e-5 and np.dot(away, n) > 0:
        # where the nearest spot is an edge or a corner, the face normal is whichever face the search met first
        # and can change when an unrelated part of the base changes; the direction to the guide point cannot
        n = unit(away)
    if "normal" in spec:
        n = unit(np.array(spec["normal"], dtype=float))
    up = np.array((0.0, 0.0, 1.0))
    up = unit(up - n * np.dot(up, n)) if abs(np.dot(up, n)) < 0.95 else np.array((0.0, -1.0, 0.0))
    right = unit(np.cross(up, n))
    a = math.radians(spec.get("rot", 0.0))
    up, right = math.cos(a) * up + math.sin(a) * right, math.cos(a) * right - math.sin(a) * up
    w, h = spec["size"]
    outline = spec.get("outline") or SHAPES[spec.get("shape", "diamond")]   # "outline": [[x, y], ...] in -0.5..0.5
    hub = spec.get("hub") or (HUBS.get(spec.get("shape"), (0.0, 0.0)) if not spec.get("outline") else (0.0, 0.0))
    c = loc + n * spec.get("lift", 0.006)
    V = [c + right * (hub[0] * w) + up * (hub[1] * h)] + [c + right * (x * w) + up * (y * h) for x, y in outline]
    T = []
    for i in range(len(outline)):
        tri = (0, 1 + i, 1 + (i + 1) % len(outline))
        T.append(tri)
    if spec.get("columns"):
        # a band given as columns [x, top, bottom] in -0.5..0.5, left to right: quads between neighbours. Unlike
        # the fan of an outline, no triangle spans the whole width, so the band can fold round a limb ("wrap")
        V, T = [], []
        for x, top, bottom in spec["columns"]:
            V += [c + right * (x * w) + up * (top * h), c + right * (x * w) + up * (bottom * h)]
        for i in range(len(spec["columns"]) - 1):
            T += [(2 * i, 2 * i + 1, 2 * i + 3), (2 * i, 2 * i + 3, 2 * i + 2)]
    V = np.array(V)
    if spec.get("wrap"):
        # a wide mark on a round limb: drop every corner straight onto the surface, so the mark folds round it
        # instead of standing off at its edges. It keeps the lighting of a flat plate.
        for i in range(len(V)):
            hit = bvh.ray_cast(Vector(V[i] + n * 0.15), Vector(-n), 0.5)[0]
            if hit is not None:
                V[i] = np.array(hit[:]) + n * spec.get("lift", 0.006)
    T = np.array(T)
    fn = face_normals(V, T)
    for t in range(len(T)):
        if np.dot(fn[t], n) < 0:
            T[t] = T[t][[0, 2, 1]]
    C = np.tile(ctx.color(spec["color"]), (len(T), 3, 1))
    N = np.tile(n, (len(T), 3, 1))
    return Piece(spec["name"], V, T, C, N, ctx.weights(spec.get("bone", "follow"), mesh, V, piece))


def part_blend(ctx, spec, mesh):
    """A hand-made mesh from a .blend file, used exactly as modelled (bind-pose coordinates, its own colour
    attribute, its own shading). Skin weights: its own vertex groups if it has any, else rigid on "bone"."""
    path = os.path.join(os.path.dirname(ctx.recipe["_path"]), spec["file"])
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        if spec["object"] not in src.objects:
            raise SystemExit("PARTS FAIL: object %r is not in %s" % (spec["object"], path))
        dst.objects = [spec["object"]]
    ob = dst.objects[0]
    bpy.context.scene.collection.objects.link(ob)
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    me.calc_loop_triangles()
    attr = me.color_attributes.active_color
    if attr is None:
        raise SystemExit("PARTS FAIL: %s/%s has no colour attribute" % (spec["file"], spec["object"]))
    mw = ob.matrix_world
    V = np.array([(mw @ v.co)[:] for v in me.vertices])
    cn = me.corner_normals
    rot = np.array(mw.to_3x3().inverted().transposed())
    T, C, N = [], [], []
    for lt in me.loop_triangles:
        T.append(tuple(lt.vertices))
        if attr.domain == "CORNER":
            C.append([attr.data[li].color[:3] for li in lt.loops])
        else:
            C.append([attr.data[vi].color[:3] for vi in lt.vertices])
        N.append([unit(rot @ np.array(cn[li].vector[:])) for li in lt.loops])
    names = [g.name for g in ob.vertex_groups]
    W = [{names[g.group]: g.weight for g in v.groups if g.weight > 0.0} for v in me.vertices]
    if not any(W):
        W = ctx.weights(spec["bone"], mesh, V)
    bpy.data.objects.remove(ob)
    return Piece(spec["name"], V, T, C, N, W)


KINDS = {"lathe": part_lathe, "rings": part_rings, "box": part_box, "prism": part_prism, "obb": part_obb,
         "strip": part_strip, "band": part_band, "mark": part_mark, "blend": part_blend}


# ----------------------------------------------------------------------------- shape rules on the base
def _weld_groups(V):
    """Vertices at one position (the generator leaves a few doubled) count as one for lighting."""
    key, group = {}, np.zeros(len(V), dtype=np.int64)
    for i, v in enumerate(V):
        group[i] = key.setdefault(tuple(np.round(v, 4)), i)
    return group


def _relight(piece, touched):
    """Fresh smooth lighting normals for the given vertices: area-weighted over every face at that position,
    which is how the generator lights the body (one normal per vertex, no hard edges)."""
    if not touched:
        return
    group = _weld_groups(piece.V)
    raw = np.cross(piece.V[piece.T[:, 1]] - piece.V[piece.T[:, 0]], piece.V[piece.T[:, 2]] - piece.V[piece.T[:, 0]])
    acc = np.zeros_like(piece.V)
    for k in range(3):
        np.add.at(acc, group[piece.T[:, k]], raw)
    want = np.zeros(len(piece.V), dtype=bool)
    want[list(touched)] = True
    want = want[group] | want
    for t in range(len(piece.T)):
        for k in range(3):
            v = int(piece.T[t, k])
            if want[v] or want[group[v]]:
                piece.N[t, k] = unit(acc[group[v]])


def shape_move(ctx, piece, rule):
    """Move the base vertices inside a box: "scale": [sx, sy, sz] about the point "about", "by": [dx, dy, dz]
    and/or "set": {"x"|"y"|"z": value}. With "mirror" the box and the movement also apply mirrored to the
    other body side. "radial": {"axis": [x, y], "r": [front, side, back], "only": "out"|"in"} puts a ring of
    the body on the outline a lathe ring with those radii has (a neck that has to fill its collar); with
    "only" the vertices already beyond the outline (out) or inside it (in) stay where they are."""
    lo, hi = np.array(rule["box"][0], dtype=float), np.array(rule["box"][1], dtype=float)
    moved = set()
    for sign in ((1.0, -1.0) if rule.get("mirror") else (1.0,)):
        flip = np.array([sign, 1.0, 1.0])
        P = piece.V * flip
        m = np.all((P >= lo) & (P <= hi), axis=1)
        if "scale" in rule:                          # shrink or stretch about a point: [sx, sy, sz]
            about = np.array(rule.get("about", P[m].mean(axis=0) if m.any() else (0, 0, 0)), dtype=float)
            P[m] = about + (P[m] - about) * np.array(rule["scale"], dtype=float)
        if "by" in rule:
            P[m] += np.array(rule["by"], dtype=float)
        if "radial" in rule and m.any():
            rd = rule["radial"]
            axis2 = np.array(rd["axis"], dtype=float)
            front, flank, back = rd["r"] if isinstance(rd["r"], (list, tuple)) else [rd["r"]] * 3
            d = P[m][:, :2] - axis2
            r = np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-9)
            s2 = (d[:, 0] / r) ** 2                  # as in part_lathe: front is -Y
            want = s2 * flank + (1.0 - s2) * np.where(-d[:, 1] > 0, front, back)
            if rd.get("only") == "out":
                want = np.maximum(want, r)
            elif rd.get("only") == "in":
                want = np.minimum(want, r)
            P[m, :2] = axis2 + d * (want / r)[:, None]
        for axis, value in rule.get("set", {}).items():
            P[m, "xyz".index(axis)] = value
        piece.V[m] = P[m] * flip
        moved |= set(int(i) for i in np.nonzero(m)[0])
    group = _weld_groups(piece.V)
    near = set(moved)
    for t in piece.T:                                # their neighbours' lighting changes too
        if any(int(v) in moved for v in t):
            near |= set(int(v) for v in t)
    if near:
        near |= set(int(i) for i in np.nonzero(np.isin(group, group[sorted(near)]))[0])
    _relight(piece, near)
    return len(moved)


def _close_loops(V, T, C, N, max_len=6):
    """Fill small gaps in a skin: a loop of up to max_len open edges gets the triangles it is missing, wound
    like its neighbours, in the colour of the face across its first edge and with the lighting normals its
    vertices already have. Longer loops are left alone: a tube end may be open on purpose.
    The game draws one side of a face only, so a gap of two triangles is a hole one
    sees straight through (Warden's chest under the collar, found by the owner in the game)."""
    key, group = {}, np.arange(len(V))               # vertices at one position count as one; only those in
    for i in np.unique(T):                           # use, or a gap would be filled from a vertex no face has
        group[i] = key.setdefault(tuple(np.round(V[i], 4)), int(i))
    gT = group[T]
    seen = {}
    for t in range(len(gT)):
        for k in range(3):
            a, b = int(gT[t, k]), int(gT[t, (k + 1) % 3])
            if a != b:
                seen.setdefault((min(a, b), max(a, b)), []).append((a, b, t))
    nxt = {}
    for faces in seen.values():
        if len(faces) == 1:                          # an open edge: the missing face walks it the other way
            a, b, t = faces[0]
            nxt.setdefault(b, []).append((a, t))
    normal = {}
    for t in range(len(gT)):
        for k in range(3):
            normal.setdefault(int(gT[t, k]), N[t, k])
    addT, addC, addN, closed, done = [], [], [], [], set()
    for start in sorted(nxt):
        if start in done:
            continue
        loop, across, cur, ok = [start], [], start, True
        while True:
            out = nxt.get(cur, [])
            if len(out) != 1 or len(loop) > max_len:
                ok = False
                break
            cur = out[0][0]
            across.append(out[0][1])
            if cur == start:
                break
            if cur in loop:
                ok = False
                break
            loop.append(cur)
        done |= set(loop)
        if not ok or len(loop) < 3:
            continue
        if len(loop) == 4 and np.linalg.norm(V[loop[1]] - V[loop[3]]) < np.linalg.norm(V[loop[0]] - V[loop[2]]):
            loop = loop[1:] + loop[:1]               # split a four-sided gap along its shorter diagonal
        colour = C[across[0]].mean(axis=0)
        for i in range(1, len(loop) - 1):
            tri = (loop[0], loop[i], loop[i + 1])
            addT.append(tri), addC.append(np.tile(colour, (3, 1))), addN.append([normal[v] for v in tri])
        closed.append((V[loop].mean(axis=0), len(loop)))
    if addT:
        T = np.concatenate([T, np.array(addT, dtype=np.int64)])
        C = np.concatenate([C, np.array(addC)])
        N = np.concatenate([N, np.array(addN)])
    return T, C, N, closed


def shape_mirror(ctx, piece, rule):
    """Make the body exactly left/right symmetric: the half at +X (the hero's left) is kept and the other half
    becomes its mirror image, with mirrored colours, lighting and bone weights. Faces that cross the middle
    stay, with their far corners moved onto the mirror image of the nearest kept vertex. Where that leaves a
    small gap (the faces of the middle strip were not laid out alike on both sides), the gap is closed."""
    eps = rule.get("eps", 1e-4)
    tol = rule.get("tol", 0.04)
    V, T = piece.V.copy(), piece.T
    side = np.where(V[:, 0] > eps, 1, np.where(V[:, 0] < -eps, -1, 0))
    ts = side[T]
    kept = np.all(ts >= 0, axis=1) & np.any(ts > 0, axis=1)
    flat = np.all(ts == 0, axis=1)
    cross = np.any(ts > 0, axis=1) & np.any(ts < 0, axis=1)
    vn = {}                                          # the base has one lighting normal per vertex
    for t in list(np.nonzero(kept | cross)[0]) + list(range(len(T))):
        for k in range(3):
            vn.setdefault(int(T[t, k]), piece.N[t, k])
    W = [dict(d) for d in piece.W]
    flipv = np.array([-1.0, 1.0, 1.0])
    mirror_of = {}
    newV, newW = [v for v in V], W

    def twin(v):
        """Index of the mirror image of kept vertex v (made on first use)."""
        if v in mirror_of:
            return mirror_of[v]
        sw = {swap_side(b): w for b, w in W[v].items()}
        if side[v] == 0:
            diff = sum(abs(W[v].get(b, 0.0) - sw.get(b, 0.0)) for b in set(W[v]) | set(sw))
            if diff <= 0.5:                          # a vertex of the middle line: one vertex for both halves
                newV[v] = np.array((0.0, V[v][1], V[v][2]))
                newW[v] = {b: 0.5 * (W[v].get(b, 0.0) + sw.get(b, 0.0)) for b in set(W[v]) | set(sw)}
                mirror_of[v] = v
                return v
        mirror_of[v] = len(newV)
        newV.append(V[v] * flipv)
        newW.append(sw)
        return mirror_of[v]

    pos = np.nonzero(side >= 0)[0]
    outT, outC, outN = [], [], []
    for t in np.nonzero(kept | flat)[0]:
        outT.append(tuple(int(v) for v in T[t])), outC.append(piece.C[t]), outN.append(piece.N[t].copy())
    for t in np.nonzero(kept)[0]:
        a, b, c = (twin(int(v)) for v in T[t])
        outT.append((a, c, b)), outC.append(piece.C[t][[0, 2, 1]]), outN.append(piece.N[t][[0, 2, 1]] * flipv)
    worst = 0.0
    for t in np.nonzero(cross)[0]:
        tri, nor = [], []
        for k in range(3):
            v = int(T[t, k])
            if side[v] >= 0:
                tri.append(v), nor.append(piece.N[t, k])
                continue
            d = np.linalg.norm(V[pos] - V[v] * flipv, axis=1)
            j = int(pos[int(np.argmin(d))])
            if float(d.min()) > tol:
                raise SystemExit("PARTS FAIL: mirror finds no left-side partner within %.3f for the vertex at %s" % (
                    tol, np.round(V[v], 3).tolist()))
            worst = max(worst, float(d.min()))
            tri.append(twin(j)), nor.append(vn[j] * flipv)
        if len(set(tri)) == 3:
            outT.append(tuple(tri)), outC.append(piece.C[t]), outN.append(np.array(nor))
    outT, outN = np.array(outT, dtype=np.int64), np.array(outN)
    newV = np.array(newV)
    mid = np.array([i for i, j in mirror_of.items() if i == j], dtype=np.int64)
    if len(mid):                                     # lighting on the middle line must not lean to one side
        onmid = np.isin(outT, mid)
        outN[onmid] = unit(outN[onmid] * np.array([0.0, 1.0, 1.0]))
    outC = np.array(outC)
    outT, outC, outN, closed = _close_loops(newV, outT, outC, outN)
    for centre, n in closed:
        log("shape %-22s closed a gap of %d edges at %s (faces lost where the middle strip was lopsided)" % (
            rule.get("name", "mirror"), n, np.round(centre, 3).tolist()))
    used = np.unique(outT)
    remap = np.full(len(newV), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    before = len(piece.T)
    piece.V, piece.T = newV[used], remap[outT]
    piece.C, piece.N = np.array(outC), outN
    piece.W = [newW[int(i)] for i in used]
    log("shape %-22s kept %d faces, mirrored them, %d cross the middle (partner within %.4f); %d -> %d triangles" % (
        rule.get("name", "mirror"), int(kept.sum()), int(cross.sum()), worst, before, len(piece.T)))
    return len(piece.V)


def shape_skin(ctx, piece, rule):
    """Change which bones the base vertices inside a box move with. "set": {bone: weight} replaces their
    weights; "blend": {bone: share} gives those bones that share and scales what was there down to the rest
    (a coat with no cloth simulation has to be told how far it follows each thigh). Bones are named for the
    hero's left (+X); with "mirror" the mirrored box gets the other side's bones.
    "smooth": n evens the weights out instead: n times over, each vertex in the box takes the average of its
    own weights and its neighbours' ("keep", default 0.5, is its own share); vertices wholly on a bone listed
    in "rigid" stay as they are (a head with its face marks, a backpack). The generator copies weights from
    the nearest stock surface, which may be a belt or a strap skinned to one bone; neighbouring vertices then
    sit on different bones and the surface folds into panels as soon as the spine or a shoulder moves.
    With "merge": d, vertices within d of each other in the box get one shared set of weights (the stitch
    between head and collar is a cluster of slivers; skinned apart they crumple when the head turns).
    "column": [[height, {bone: weight}], ...] makes a trunk bend like one tube: the share of each vertex's
    weights that lies on the bones named in the column is handed out again by the vertex's height, interpolated
    between the listed heights. Its share on other bones (arms, legs) stays. Measure the heights and weights
    from the stock model's own averages per height, not from the joint positions."""
    lo, hi = np.array(rule["box"][0], dtype=float), np.array(rule["box"][1], dtype=float)
    if "smooth" in rule:
        return _smooth_skin(piece, rule, lo, hi)
    if "column" in rule:
        return _column_skin(ctx, piece, rule, lo, hi)
    for group in (rule.get("set", {}), rule.get("blend", {})):
        for bone in group:
            if ctx.arm.data.bones.get(bone) is None:
                raise SystemExit("PARTS FAIL: bone %r is not in the skeleton" % bone)
    share = sum(rule.get("blend", {}).values())
    if share > 1.0 + 1e-9:
        raise SystemExit("PARTS FAIL: skin rule %r blends in more than everything" % rule.get("name", "?"))
    n = 0
    for sign in ((1.0, -1.0) if rule.get("mirror") else (1.0,)):
        P = piece.V * np.array([sign, 1.0, 1.0])
        name = (lambda b: b) if sign > 0 else swap_side
        for i in np.nonzero(np.all((P >= lo) & (P <= hi), axis=1))[0]:
            if "set" in rule:
                total = sum(rule["set"].values())
                piece.W[int(i)] = {name(b): w / total for b, w in rule["set"].items()}
            if share > 0.0:
                old = piece.W[int(i)]
                total = sum(old.values())
                new = {b: w / total * (1.0 - share) for b, w in old.items()}
                for b, w in rule["blend"].items():
                    new[name(b)] = new.get(name(b), 0.0) + w
                piece.W[int(i)] = {b: w for b, w in new.items() if w > 1e-6}
            n += 1
    return n


def _column_skin(ctx, piece, rule, lo, hi):
    stops = sorted((float(z), {b: float(w) for b, w in ws.items()}) for z, ws in rule["column"])
    bones = sorted(set(b for _, ws in stops for b in ws))
    for b in bones:
        if ctx.arm.data.bones.get(b) is None:
            raise SystemExit("PARTS FAIL: bone %r is not in the skeleton" % b)
    rigid = set(rule.get("rigid", []))
    zs = np.array([z for z, _ in stops])
    table = np.array([[ws.get(b, 0.0) / sum(ws.values()) for b in bones] for _, ws in stops])
    n = 0
    for i in np.nonzero(np.all((piece.V >= lo) & (piece.V <= hi), axis=1))[0]:
        old = piece.W[int(i)]
        if any(w >= 0.999 and b in rigid for b, w in old.items()):
            continue
        total = sum(old.values())
        share = sum(w for b, w in old.items() if b in bones) / total
        if share <= 0.0:
            continue
        mix = [float(np.interp(piece.V[i][2], zs, table[:, k])) for k in range(len(bones))]
        new = {b: w / total for b, w in old.items() if b not in bones}
        for b, m in zip(bones, mix):
            if m * share > 1e-4:
                new[b] = m * share / sum(mix)
        piece.W[int(i)] = new
        n += 1
    return n


def _smooth_skin(piece, rule, lo, hi):
    group = _weld_groups(piece.V)                    # vertices at one position are one point of the surface
    m = np.all((piece.V >= lo) & (piece.V <= hi), axis=1)
    if rule.get("mirror"):
        P = piece.V * np.array([-1.0, 1.0, 1.0])
        m |= np.all((P >= lo) & (P <= hi), axis=1)
    rigid = set(rule.get("rigid", []))               # vertices wholly on one of these bones are left alone
    if rule.get("merge"):                            # vertices this close together in the box move as one point
        idx = [int(i) for i in np.nonzero(m)[0]]
        root = {int(g): int(g) for g in group}
        def find(a):
            while root[a] != a:
                root[a] = root[root[a]]
                a = root[a]
            return a
        for k, i in enumerate(idx):
            near = np.linalg.norm(piece.V[idx[k + 1:]] - piece.V[i], axis=1) <= float(rule["merge"])
            for j in np.array(idx[k + 1:], dtype=np.int64)[near]:
                a, b = find(int(group[i])), find(int(group[int(j)]))
                if a != b:
                    root[max(a, b)] = min(a, b)
        group = np.array([find(int(g)) for g in group], dtype=np.int64)
    members, neigh = {}, {}
    for i, g in enumerate(group):
        members.setdefault(int(g), []).append(i)
    for t in piece.T:
        gs = [int(group[int(v)]) for v in t]
        for a in gs:
            for b in gs:
                if a != b:
                    neigh.setdefault(a, set()).add(b)
    def of(g):
        acc = {}
        for i in members[g]:
            for b, w in piece.W[i].items():
                acc[b] = acc.get(b, 0.0) + w / len(members[g])
        return acc
    cur = {g: of(g) for g in members}
    todo = sorted(g for g in members if any(m[i] for i in members[g])
                  and not any(w >= 0.999 and b in rigid for b, w in cur[g].items()))
    keep = float(rule.get("keep", 0.5))
    for _ in range(int(rule["smooth"])):
        new = {}
        for g in todo:
            ns = sorted(neigh.get(g, ()))
            acc = {b: w * keep for b, w in cur[g].items()}
            for n in ns:
                for b, w in cur[n].items():
                    acc[b] = acc.get(b, 0.0) + w * (1.0 - keep) / len(ns)
            new[g] = acc if ns else cur[g]
        cur.update(new)
    for g in todo:
        top = sorted(cur[g].items(), key=lambda kv: (-kv[1], kv[0]))[:4]
        top = [(b, w) for b, w in top if w >= 0.02] or top[:1]
        total = sum(w for _, w in top)
        for i in members[g]:
            piece.W[i] = {b: w / total for b, w in top}
    return sum(len(members[g]) for g in todo)


def shape_split(ctx, piece, rule):
    """Take a limb off the trunk, the way the old low-poly games built their people: the limb becomes a closed
    piece of its own whose cut edge is gathered to one point inside the trunk, and the hole it leaves in the
    trunk gets a lid. No skin is stretched between the two any more, so the join cannot fold into ridges; what
    shows instead is the line where the limb enters the trunk, and a free armpit. Works on the +X side (the
    hero's left); the mirror rule makes the other side.
      "seed"   a point on the limb
      "boxes"  the limb is every face that can be reached from the seed over faces whose middle lies in one of
               these boxes
      "apex"   where the limb's cut edge goes: inside the trunk, close to the joint the limb turns about, so that
               it stays inside however the limb is posed; "apex_bones": its weights
      "limb_drop", "trunk_drop"  patterns of bone names taken out of the weights of the limb's and the trunk's
               vertices within "reach" of the cut: the limb stops following the spine, the trunk the arm
      "trunk_column"  [[height, {bone: weight}], ...] as in a skin rule's "column": the trunk around the hole
               moves with these bones only (the spine, by height), fully within "full" of the cut and fading to
               its own weights at "reach". Without it the lid follows the collar bone and the shoulder blade,
               which pull different ways, and crumples
      "tuck"   [share, distance]: limb vertices closer to the cut than the distance are drawn towards the apex,
               by the share at the cut and less further out. The limb's root then lies buried in the trunk like
               the ball of a doll's arm; left at the trunk's surface it swings out of the chest as a fin
      "keep"   [{"box": [lo, hi], "by": [dx, dy, dz], "tuck": share, "bones": {bone: weight}}, ...]: the limb
               keeps a copy of its own of the cut's vertices lying in a box instead of gathering them to the
               apex: shifted by "by", then drawn towards the apex by the share, and sealed to the apex inside the
               trunk. The limb keeps its girth there. Without it the limb's side towards the trunk is one flat
               face slanting in to the apex: an arm half as wide as its shoulder cap as soon as it turns
               (Warden v9). Shift the copies off the trunk's own surface (two skins in one plane flicker).
               For the side that swings into the trunk when the limb moves (an arm's back); the side that
               swings out of it (the chest) wants the tuck. --probe prints the cut's vertices to choose from
      "rim_smooth"  how many times each vertex of the trunk's new rim takes the mean weights of itself and its
               two neighbours along the rim
      "lid_color"  colour of the lid (it shows in the open armpit)"""
    group = _weld_groups(piece.V)
    G = group[piece.T]
    cen = piece.V[piece.T].mean(axis=1)
    ok = np.zeros(len(cen), dtype=bool)
    for lo, hi in rule["boxes"]:
        ok |= np.all((cen >= np.array(lo, dtype=float)) & (cen <= np.array(hi, dtype=float)), axis=1)
    if not ok.any():
        return 0
    edge_faces = {}
    for f in range(len(G)):
        for k in range(3):
            a, b = int(G[f, k]), int(G[f, (k + 1) % 3])
            edge_faces.setdefault((min(a, b), max(a, b)), []).append(f)
    cand = np.nonzero(ok)[0]
    seed = int(cand[int(np.argmin(np.linalg.norm(cen[cand] - np.array(rule["seed"], dtype=float), axis=1)))])
    limb, todo = {seed}, [seed]
    while todo:
        f = todo.pop()
        for k in range(3):
            a, b = int(G[f, k]), int(G[f, (k + 1) % 3])
            for n in edge_faces[(min(a, b), max(a, b))]:
                if ok[n] and n not in limb:
                    limb.add(n), todo.append(n)
    nxt = {}                                         # the cut: limb edges with no limb face on their other side
    for f in limb:
        for k in range(3):
            a, b = int(G[f, k]), int(G[f, (k + 1) % 3])
            if not any(n in limb for n in edge_faces[(min(a, b), max(a, b))] if n != f):
                nxt.setdefault(a, []).append(b)
    if not nxt or any(len(v) != 1 for v in nxt.values()):
        raise SystemExit("PARTS FAIL: split %r: the cut is not one clean line (%d places where it forks); "
                         "move the boxes" % (rule.get("name", "?"), sum(1 for v in nxt.values() if len(v) != 1)))
    start = min(nxt)
    loop, cur = [start], nxt[start][0]
    while cur != start:
        loop.append(cur)
        cur = nxt[cur][0]
    if len(loop) != len(nxt):
        raise SystemExit("PARTS FAIL: split %r: the cut falls into %d vertices in more than one line; move the "
                         "boxes" % (rule.get("name", "?"), len(nxt)))
    on_cut = set(loop)
    limb_drop = [re.compile(x) for x in rule.get("limb_drop", [])]
    trunk_drop = [re.compile(x) for x in rule.get("trunk_drop", [])]
    reach = float(rule.get("reach", 0.12))
    LP = piece.V[loop]
    limb_faces = np.zeros(len(G), dtype=bool)
    limb_faces[list(limb)] = True

    def dropped(w, pats, fallback):
        left = {b: x for b, x in w.items() if not any(p.search(b) for p in pats)}
        total = sum(left.values())
        return {b: x / total for b, x in left.items()} if total > 1e-6 else dict(fallback)

    apex_w = dict(rule["apex_bones"])
    limb_v = set(int(v) for v in piece.T[limb_faces].ravel())
    trunk_v = set(int(v) for v in piece.T[~limb_faces].ravel())
    W = [dict(d) for d in piece.W]
    lid_w = {}
    column = sorted((float(z), ws) for z, ws in rule.get("trunk_column", []))
    full = float(rule.get("full", 0.03))
    for v in sorted(limb_v | trunk_v):
        dist = float(np.linalg.norm(LP - piece.V[v], axis=1).min())
        if dist > reach:
            continue
        if v in trunk_v and column:
            zs = np.array([z for z, _ in column])
            bones = sorted(set(b for _, ws in column for b in ws))
            mix = {b: float(np.interp(piece.V[v][2], zs, [ws.get(b, 0.0) / sum(ws.values()) for _, ws in column]))
                   for b in bones}
            f = min(1.0, max(0.0, (reach - dist) / max(reach - full, 1e-6)))
            own = dropped(piece.W[v], trunk_drop, mix)
            new = {b: own.get(b, 0.0) * (1.0 - f) + mix.get(b, 0.0) * f for b in set(own) | set(mix)}
            W[v] = {b: x for b, x in new.items() if x > 1e-4}
        elif v in trunk_v:                           # (a vertex of the cut itself stays with the trunk)
            near = [int(u) for t in piece.T[~limb_faces] if v in t for u in t]
            pool = {}
            for u in near:
                for b, x in dropped(piece.W[u], trunk_drop, {}).items():
                    pool[b] = pool.get(b, 0.0) + x
            total = sum(pool.values())
            W[v] = dropped(piece.W[v], trunk_drop, {b: x / total for b, x in pool.items()} if total else piece.W[v])
        else:
            W[v] = dropped(piece.W[v], limb_drop, apex_w)
    for _ in range(int(rule.get("rim_smooth", 0))):
        new = []
        for i, v in enumerate(loop):
            acc = {}
            for u, share in ((loop[i - 1], 0.25), (v, 0.5), (loop[(i + 1) % len(loop)], 0.25)):
                for b, x in W[u].items():
                    acc[b] = acc.get(b, 0.0) + x * share
            new.append(acc)
        for v, acc in zip(loop, new):
            W[v] = acc
    for v in range(len(piece.V)):                    # doubled vertices on the rim share its weights
        if v in trunk_v and int(group[v]) in on_cut and v != int(group[v]):
            W[v] = dict(W[int(group[v])])
    for v in loop:
        for b, x in W[v].items():
            lid_w[b] = lid_w.get(b, 0.0) + x / len(loop)
    V = list(piece.V)
    centre = len(V)
    V.append(LP.mean(axis=0) + np.array(rule.get("lid_shift", (0.0, 0.0, 0.0)), dtype=float))
    W.append(lid_w)
    apex = len(V)
    V.append(np.array(rule["apex"], dtype=float))
    W.append(apex_w)
    kept = {}
    for kp in rule.get("keep", []):
        lo, hi = np.array(kp["box"][0], dtype=float), np.array(kp["box"][1], dtype=float)
        for g in loop:
            if g not in kept and np.all((piece.V[g] >= lo) & (piece.V[g] <= hi)):
                kept[g] = len(V)
                at = piece.V[g] + np.array(kp.get("by", (0.0, 0.0, 0.0)), dtype=float)
                V.append(at + float(kp.get("tuck", 0.0)) * (V[apex] - at))
                W.append(dict(kp["bones"]) if "bones" in kp else dropped(piece.W[g], limb_drop, apex_w))
    if ctx.probe:
        for g in loop:
            log("  cut vertex %s%s" % (np.round(piece.V[g], 3).tolist(), "  kept" if g in kept else ""))
    tucked = set()
    if "tuck" in rule:
        share, far = float(rule["tuck"][0]), float(rule["tuck"][1])
        for v in sorted(limb_v - trunk_v):
            if int(group[v]) in on_cut:
                continue
            dist = float(np.linalg.norm(LP - piece.V[v], axis=1).min())
            if dist < far:
                V[v] = V[v] + share * (1.0 - dist / far) * (V[apex] - V[v])
                tucked.add(v)
    T, C, N = [], [], []
    for f in range(len(piece.T)):
        t = [int(v) for v in piece.T[f]]
        if limb_faces[f]:
            t = [kept.get(int(group[v]), apex) if int(group[v]) in on_cut else v for v in t]
            if len(set(t)) < 3:
                continue
        T.append(t), C.append(piece.C[f]), N.append(piece.N[f])
    lid_col = np.tile(ctx.color(rule.get("lid_color", "navy")), (3, 1))
    flat = np.zeros((3, 3))
    for a, b in ((a, nxt[a][0]) for a in loop):      # the limb's own winding along the cut closes the trunk
        T.append([a, b, centre]), C.append(lid_col), N.append(flat)
    seal = set()
    for a in loop:                                   # the kept edge is sealed to the apex, inside the trunk
        b = nxt[a][0]
        if a in kept and b in kept:
            seal.add(len(T))
            T.append([kept[b], kept[a], apex]), C.append(lid_col), N.append(flat)
    before = len(piece.T)
    piece.V, piece.T = np.array(V), np.array(T, dtype=np.int64)
    piece.C, piece.N, piece.W = np.array(C), np.array(N), W
    mine = set(kept.values())
    touched = set(loop) | {centre, apex} | tucked | mine
    for t in piece.T:
        if (tucked | mine) & set(int(v) for v in t):
            touched |= set(int(v) for v in t)
    for t in piece.T:
        if apex in t:
            touched |= set(int(v) for v in t)
    _relight(piece, touched)
    if mine:                                         # the seal is never seen and must not tilt the kept edge's light
        raw = np.cross(piece.V[piece.T[:, 1]] - piece.V[piece.T[:, 0]], piece.V[piece.T[:, 2]] - piece.V[piece.T[:, 0]])
        acc = {v: np.zeros(3) for v in mine}
        for f, t in enumerate(piece.T):
            if f not in seal:
                for v in t:
                    if int(v) in acc:
                        acc[int(v)] += raw[f]
        for f, t in enumerate(piece.T):
            for k in range(3):
                if int(t[k]) in acc and np.linalg.norm(acc[int(t[k])]) > 1e-12:
                    piece.N[f, k] = unit(acc[int(t[k])])
    log("shape %-22s cut of %d edges around %s; %d of its vertices kept on the limb; %d -> %d triangles" % (
        rule.get("name", "split"), len(loop), np.round(LP.mean(axis=0), 3).tolist(), len(kept), before, len(piece.T)))
    return len(limb)


SHAPES_BASE = {"move": shape_move, "mirror": shape_mirror, "skin": shape_skin, "split": shape_split}


def apply_shape(ctx, piece, rules, mesh):
    for rule in rules:
        if rule.get("off") or rule.get("mesh", "body") != mesh:
            continue
        if rule["kind"] not in SHAPES_BASE:
            raise SystemExit("PARTS FAIL: unknown shape rule kind %r" % rule["kind"])
        n = SHAPES_BASE[rule["kind"]](ctx, piece, rule)
        if rule["kind"] != "mirror":
            log("shape %-22s %4d vertices" % (rule.get("name", "?"), n))
        if n == 0:
            log("WARNING shape rule %r touched nothing" % rule.get("name", "?"))


# ----------------------------------------------------------------------------- paint rules on the base
def apply_paint(ctx, piece, rules, mesh):
    cen = piece.V[piece.T].mean(axis=1)
    fcol = piece.C.mean(axis=1)
    for rule in rules:
        if rule.get("off") or rule.get("mesh", "body") != mesh:
            continue
        lo, hi = np.array(rule["box"][0], dtype=float), np.array(rule["box"][1], dtype=float)
        m = np.all((cen >= lo) & (cen <= hi), axis=1)
        if rule.get("mirror"):
            c2 = cen * np.array([-1.0, 1.0, 1.0])
            m |= np.all((c2 >= lo) & (c2 <= hi), axis=1)
        if "from" in rule:
            froms = rule["from"] if isinstance(rule["from"], list) and isinstance(rule["from"][0], (str, list)) else [rule["from"]]
            near = np.zeros(len(cen), dtype=bool)
            for f in froms:
                near |= np.linalg.norm(fcol - ctx.color(f), axis=1) <= rule.get("tol", 0.08)
            m &= near
        if "bones" in rule:                          # only faces mostly skinned to these bones
            ok = np.zeros(len(cen), dtype=bool)
            for t in np.nonzero(m)[0]:
                w = 0.0
                for v in piece.T[t]:
                    w += sum(x for b, x in piece.W[int(v)].items() if b in rule["bones"])
                ok[t] = w >= 1.5
            m &= ok
        piece.C[m] = ctx.color(rule["to"])
        fcol[m] = ctx.color(rule["to"])
        log("paint %-22s %4d faces -> %s" % (rule.get("name", "?"), int(m.sum()), rule["to"]))
        if int(m.sum()) == 0:
            log("WARNING paint rule %r touched nothing" % rule.get("name", "?"))


# ----------------------------------------------------------------------------- output
def make_object(name, piece, material):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(float(x) for x in v) for v in piece.V], [], [tuple(int(i) for i in t) for t in piece.T])
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    attr = me.color_attributes.new("Color", "BYTE_COLOR", "CORNER")
    loop_normals = []
    for poly in me.polygons:
        for k, li in enumerate(poly.loop_indices):
            c = piece.C[poly.index][k]
            attr.data[li].color = (float(c[0]), float(c[1]), float(c[2]), 1.0)
            loop_normals.append(tuple(float(x) for x in piece.N[poly.index][k]))
    me.color_attributes.active_color = attr
    me.color_attributes.render_color_index = 0
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.normals_split_custom_set(loop_normals)
    me.update()
    groups = {}
    for i, d in enumerate(piece.W):
        top = sorted(d.items(), key=lambda kv: -kv[1])[:4]
        total = sum(w for _b, w in top)
        if total <= 0.0:
            raise SystemExit("PARTS FAIL: a vertex of %s has no skin weight" % name)
        for b, w in top:
            g = groups.get(b)
            if g is None:
                g = groups[b] = ob.vertex_groups.new(name=b)
            g.add([i], w / total, "REPLACE")
    lowpoly_hero.single_material(me, material)
    return ob


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--recipe", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--prev", default="")
    ap.add_argument("--probe", action="store_true", help="print the measured outline of every lathe ring")
    args = ap.parse_args(argv)
    recipe = json.load(open(args.recipe, encoding="utf-8"))
    recipe["_path"] = os.path.abspath(args.recipe)
    meta = json.loads(bpy.context.scene.get("lp_base") or "null")
    if not meta:
        raise SystemExit("PARTS FAIL: this .blend was not written by lowpoly_hero.py --save-base")
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if len(arms) != 1:
        raise SystemExit("PARTS FAIL: expected one armature, found %d" % len(arms))
    arm = arms[0]
    os.makedirs(args.out_dir, exist_ok=True)
    ctx = Ctx(recipe, arm)
    ctx.probe = args.probe

    meshes = {}                                      # stock mesh -> [Piece, ...]
    for name in meta["meshes"]:
        if name in recipe.get("parts_only", []):     # this stock mesh is built from parts; its generated
            meshes[name] = []                        # version in the base file is not used
            ctx.base[name] = None
            continue
        base = read_object(bpy.data.objects["lp_" + name], "base")
        apply_shape(ctx, base, recipe.get("shape", []), name)
        apply_paint(ctx, base, recipe.get("paint", []), name)
        ctx.base[name] = base
        meshes[name] = [base]
    for spec in recipe.get("parts", []):
        if spec.get("off"):
            continue
        mesh = spec.get("mesh", "body")
        if mesh not in meshes:
            meshes[mesh] = []                        # a stock mesh made of parts only (a hand-built gun)
            ctx.base.setdefault(mesh, None)
        piece = KINDS[spec["kind"]](ctx, spec, mesh)
        if "skin_at" in spec:                        # a stiff patch (badge, button): one set of weights, taken
            spot = ctx.point(spec["at"] if spec["skin_at"] == "at" else spec["skin_at"])     # at this one spot
            one = ctx.weights(spec.get("bone", "follow"), mesh, [spot])[0]
            piece.W = [dict(one) for _ in piece.V]
        if spec.get("mirror"):
            piece = joined(spec["name"], [piece, mirrored(piece)])
        ctx.built[spec["name"]] = piece
        meshes[mesh].append(piece)
        log("part %-20s %-6s %4d triangles on %s" % (spec["name"], spec["kind"], len(piece.T), mesh))

    report = {"hero": recipe["hero"], "meshes": {}, "parts": {}, "triangles": 0}
    objects = []
    for name, pieces in meshes.items():
        whole = joined(name, pieces)
        ob = make_object("lp2_" + name, whole, meta["material"])
        objects.append((name, ob))
        report["meshes"][name] = {"triangles": int(len(whole.T)), "vertices": int(len(whole.V))}
        report["triangles"] += int(len(whole.T))
        for p in pieces:
            key = "%s/%s" % (name, p.name)
            report["parts"][key] = {"triangles": int(len(p.T)), "hash": p.digest()}
    budget = recipe.get("triangle_budget", 2500)
    report["budget"] = budget

    if args.prev and os.path.exists(args.prev):
        prev = json.load(open(args.prev, encoding="utf-8"))["parts"]
        changed = sorted(k for k in report["parts"] if k in prev and prev[k]["hash"] != report["parts"][k]["hash"])
        added = sorted(k for k in report["parts"] if k not in prev)
        removed = sorted(k for k in prev if k not in report["parts"])
        same = sorted(k for k in report["parts"] if k in prev and prev[k]["hash"] == report["parts"][k]["hash"])
        report["against_previous"] = {"previous": os.path.abspath(args.prev), "changed": changed, "added": added,
                                      "removed": removed, "unchanged": same}
        log("against previous: changed %s | added %s | removed %s | unchanged %d part(s)" % (
            changed or "-", added or "-", removed or "-", len(same)))

    # ---- export: the calibrated path of lowpoly_hero.py, unchanged
    valid = set(lowpoly_hero.stock_bone_names(meta["stock_vmdl"]))
    for _name, ob in objects:
        bad = [g.name for g in ob.vertex_groups if g.name not in valid]
        if bad:
            raise SystemExit("PARTS FAIL: weights on bones that are not in the stock skeleton: %s" % bad[:5])
    lowpoly_hero.prune_armature(arm, valid)
    lowpoly_hero.reset_pose(arm)
    lowpoly_hero.bake_scale(arm, [ob for _n, ob in objects], meta["data_scale"])
    report["fbx"] = {}
    for name, ob in objects:
        path = os.path.join(args.out_dir, "%s_%s.fbx" % (recipe["hero"], name))
        lowpoly_hero.export_fbx(ob, arm, path, meta["fbx_colors"])
        report["fbx"][name] = path
    with open(os.path.join(args.out_dir, "parts_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
    if report["triangles"] > budget:
        raise SystemExit("PARTS FAIL: %d triangles, budget %d" % (report["triangles"], budget))
    log("PASS %s: %d triangles (budget %d) in %d mesh(es), %d part(s)" % (
        recipe["hero"], report["triangles"], budget, len(objects), len(report["parts"])))


main()
