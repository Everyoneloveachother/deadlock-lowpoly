"""Compose a hero from a generated plain base plus deliberate, named parts.

  blender -b --factory-startup <base.blend> --python hero_parts.py -- --recipe config\\heroes\\<hero>.json
          --out-dir <folder> [--prev <parts_report.json of the previous candidate>] [--probe]

<base.blend> is what `lowpoly_hero.py --save-base` wrote: stock meshes, armature and the generated plain
meshes `lp_<stock mesh>`. This script never regenerates them. It

  1. applies the recipe's "paint" rules to the base (recolour the faces inside a box),
  2. builds every part of the recipe as its own piece of geometry with its own colours, lighting normals and
     skin weights (kinds: lathe, box, strip, mark, blend),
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
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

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


def mirrored(piece):
    def swap(name):
        if name.endswith("_L"):
            return name[:-2] + "_R"
        if name.endswith("_R"):
            return name[:-2] + "_L"
        return name
    flip = np.array([-1.0, 1.0, 1.0])
    order = [0, 2, 1]
    return Piece(piece.name, piece.V * flip, piece.T[:, order], piece.C[:, order], piece.N[:, order] * flip,
                 [{swap(k): w for k, w in d.items()} for d in piece.W])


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
        """Rigid on one bone ("head"), or "follow": the weights of the nearest vertex of the surface it lies on."""
        if spec != "follow":
            if self.arm.data.bones.get(spec) is None:
                raise SystemExit("PARTS FAIL: bone %r is not in the skeleton" % spec)
            return [{spec: 1.0} for _ in P]
        src = piece if piece is not None else self.base[mesh]
        bvh = src.bvh()
        out = []
        for p in P:
            loc, _n, idx, _d = bvh.find_nearest(Vector(p))
            vs = src.T[idx]
            k = int(np.argmin(np.linalg.norm(src.V[vs] - np.array(loc[:]), axis=1)))
            out.append(dict(src.W[int(vs[k])]))
        return out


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
    V, N1 = [], []
    for i in range(count):
        if closed:
            tan = locs[(i + 1) % count] - locs[i - 1]
        else:
            tan = locs[min(i + 1, count - 1)] - locs[max(i - 1, 0)]
        side = unit(np.cross(nors[i], unit(tan)))
        c = locs[i] + nors[i] * lift
        V += [c - side * half, c + side * half]
        N1 += [nors[i], nors[i]]
    T, C, N = [], [], []
    col = np.tile(ctx.color(spec["color"]), (3, 1))
    segs = count if closed else count - 1
    for i in range(segs):
        a, b = 2 * i, 2 * i + 1
        c, d = 2 * ((i + 1) % count), 2 * ((i + 1) % count) + 1
        for tri in ((a, c, d), (a, d, b)):
            T.append(tri)
            C.append(col)
            N.append([N1[j] for j in tri])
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
}


def part_mark(ctx, spec, mesh):
    """A small flat shape floating just off a surface: badges, buttons, buckles, stripes."""
    bvh, piece = ctx.target(spec.get("onto", "base"), mesh)
    p = ctx.point(spec["at"])
    loc, n, _i, _d = bvh.find_nearest(Vector(p))
    loc, n = np.array(loc[:]), unit(np.array(n[:]))
    if "normal" in spec:
        n = unit(np.array(spec["normal"], dtype=float))
    up = np.array((0.0, 0.0, 1.0))
    up = unit(up - n * np.dot(up, n)) if abs(np.dot(up, n)) < 0.95 else np.array((0.0, -1.0, 0.0))
    right = unit(np.cross(up, n))
    a = math.radians(spec.get("rot", 0.0))
    up, right = math.cos(a) * up + math.sin(a) * right, math.cos(a) * right - math.sin(a) * up
    w, h = spec["size"]
    outline = SHAPES[spec.get("shape", "diamond")]
    c = loc + n * spec.get("lift", 0.006)
    V = [c] + [c + right * (x * w) + up * (y * h) for x, y in outline]
    T = []
    for i in range(len(outline)):
        tri = (0, 1 + i, 1 + (i + 1) % len(outline))
        T.append(tri)
    V = np.array(V)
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


KINDS = {"lathe": part_lathe, "box": part_box, "obb": part_obb, "strip": part_strip, "band": part_band,
         "mark": part_mark, "blend": part_blend}


# ----------------------------------------------------------------------------- paint rules on the base
def apply_paint(ctx, piece, rules, mesh):
    cen = piece.V[piece.T].mean(axis=1)
    fcol = piece.C.mean(axis=1)
    for rule in rules:
        if rule.get("mesh", "body") != mesh:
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
        base = read_object(bpy.data.objects["lp_" + name], "base")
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
