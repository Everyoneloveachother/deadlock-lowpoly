"""Loft generator for lowpoly_hero.py (--method loft): builds a hero the way the hand-made
RuneScape-style models are built, instead of shaving triangles off a blob.

  * every body part is a tube: rings of N vertices strung along a bone chain
    (torso, head, each arm with its hand, each leg with its foot)
  * a ring's shape is the outer outline of the stock surface around the chain at that height
  * rings are placed where the outline or the colour changes most (cuffs, belts, boot tops), so
    colour bands follow edge loops and stay crisp
  * each quad gets one flat colour, found by looking at the stock model from outside
  * small bright features of the head (eyes, hair pins) become little diamond polygons floating
    just above the surface, like the painted faces of the hand-made models
  * rigid props (guns) become box-section lofts, one rigid piece per moving bone

Everything here is geometry and colour only; export stays in lowpoly_hero.py.
"""
import colorsys
import os
import math
import re

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

FRONT = np.array((0.0, -1.0, 0.0))
UP = np.array((0.0, 0.0, 1.0))
RAY_U = (0.1, 0.3, 0.5, 0.7, 0.9)
# The bones of the body proper. A loose piece of cloth that is sewn to nothing (a cuff modelled as its own
# ring) goes to the one of these whose bone, joint to joint, passes closest.
BODY_RE = re.compile(r"^(pelvis|spine_\d+|clavicle_[LR]|neck_\d+|head|arm_(upper|lower)_[LR]|hand_[LR]|"
                     r"leg_(upper|lower)_[LR]|ankle_[LR]|ball_[LR])$", re.I)
PROP_RE = re.compile(r"(^|_)(weapon|magazine|cocking|gun|sword|blade|staff|hammer|shield)", re.I)


def humanoid_table():
    table = [
        dict(name="torso", kind="torso", chain=["pelvis", "spine_0", "spine_1", "spine_2", "spine_3", "neck_0"],
             own=r"^(pelvis|spine_\d+|clavicle_[LR]|neck_notwist|neck_\d+_TWIST\d*)$", start="down", end="continue",
             symmetric=True,
             joint_rings=False, offset=0.5),
        dict(name="head", kind="head", chain=["neck_0", "head"], own=r"^(neck_\d+|head)$", start=None, end="up",
             symmetric=True, joint_rings=False, offset=0.5),
    ]
    for s in ("L", "R"):
        table.append(dict(name="arm_" + s, kind="arm", chain=["arm_upper_" + s, "arm_lower_" + s, "hand_" + s],
                          own=r"^(arm_(upper|lower)_%s|hand_%s)$" % (s, s), start="back", end="centroid",
                          symmetric=False, joint_rings=True, offset=0.5, chunk_from="hand_" + s))
        table.append(dict(name="leg_" + s, kind="leg",
                          chain=["leg_upper_" + s, "leg_lower_" + s, "ankle_" + s, "ball_" + s],
                          own=r"^(leg_(upper|lower)_%s|ankle_%s|ball_%s)$" % (s, s, s), start="back", end="continue",
                          symmetric=False, joint_rings=True, offset=0.5, chunk_from="ankle_" + s))
    return table


def unit(v):
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else v


# ----------------------------------------------------------------------------- material helpers
def _principled(mat):
    if mat and mat.use_nodes:
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                return node
    return None


def _material_image(mat):
    node = _principled(mat)
    if node is None:
        return None
    links = node.inputs["Base Color"].links
    if not links:
        return None
    src = links[0].from_node
    hops = 0
    while src and src.type != "TEX_IMAGE" and hops < 6:
        nxt = None
        for inp in src.inputs:
            if inp.links:
                nxt = inp.links[0].from_node
                break
        src = nxt
        hops += 1
    if src and src.type == "TEX_IMAGE" and src.image:
        return src.image
    return None


_small_cache = {}


def _image_small(img, max_size=512):
    key = img.name
    if key in _small_cache:
        return _small_cache[key]
    w, h = img.size
    if w == 0 or h == 0:
        _small_cache[key] = None
        return None
    buf = np.empty(w * h * img.channels, dtype=np.float32)
    img.pixels.foreach_get(buf)
    arr = buf.reshape(h, w, img.channels)[:, :, :3]
    step = max(1, int(math.ceil(max(w, h) / float(max_size))))
    if step > 1:
        hh = (h // step) * step
        ww = (w // step) * step
        arr = arr[:hh, :ww].reshape(hh // step, step, ww // step, step, 3).mean(axis=(1, 3))
    arr = np.ascontiguousarray(arr, dtype=np.float64)
    _small_cache[key] = arr
    return arr


def _nearest_valid(bones, name, valid, fallback):
    b = bones.get(name)
    while b is not None:
        b = b.parent
        if b is not None and b.name in valid:
            return b.name
    return fallback


# ----------------------------------------------------------------------------- source
class LoftSource:
    """Source triangles as arrays: positions, owner bone, texture lookup, skin weights."""

    def __init__(self, objects, arm, valid, skip_fragments, skip_bones=None):
        bones = arm.data.bones
        fallback = "head" if "head" in valid else None
        self.bone_names = []
        self._bone_index = {}
        self.images = [None]
        self.vert_weights = []
        self.skipped = []
        self.has_vertex_colors = False
        self.mat_names = ["?"]
        MAT = []
        V = []
        TRI = []
        OWN = []
        UV = []
        IMG = []
        FLAT = []
        VC = []
        base = 0
        for ob in objects:
            me = ob.data
            me.calc_loop_triangles()
            nv = len(me.vertices)
            nt = len(me.loop_triangles)
            co = np.empty(nv * 3, dtype=np.float32)
            me.vertices.foreach_get("co", co)
            mw = np.array(ob.matrix_world)
            co = co.reshape(nv, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
            tv = np.empty(nt * 3, dtype=np.int32)
            me.loop_triangles.foreach_get("vertices", tv)
            tv = tv.reshape(nt, 3)
            tl = np.empty(nt * 3, dtype=np.int32)
            me.loop_triangles.foreach_get("loops", tl)
            tl = tl.reshape(nt, 3)
            tm = np.empty(nt, dtype=np.int32)
            me.loop_triangles.foreach_get("material_index", tm)

            names = [g.name for g in ob.vertex_groups]
            # Bones the stock skeleton does not list hand their surface to the nearest listed ancestor. Bones with
            # no listed ancestor are loose cloth: Source 2 Viewer exports cloth particles as "$cloth_..." bones
            # hanging off the root. Their vertices are "loose" and are settled below.
            redirect = {}
            loose_bone = {}
            for n in names:
                if n in valid:
                    redirect[n] = n
                    continue
                redirect[n] = _nearest_valid(bones, n, valid, None)
                if redirect[n] is None:
                    loose_bone[n] = bones.get(n)
            dicts = []
            loose = np.zeros(nv, dtype=bool)
            for v in me.vertices:
                d = {}
                lost = 0.0
                for g in v.groups:
                    if g.weight <= 0.0:
                        continue
                    t = redirect.get(names[g.group])
                    if t:
                        d[t] = d.get(t, 0.0) + g.weight
                    else:
                        lost += g.weight
                dicts.append(d)
                loose[v.index] = lost > sum(d.values())
            if loose.any():
                # A loose cloth vertex follows the body where the cloth is sewn on: walk along the mesh to the
                # nearest vertex that is skinned to the body and copy its weights (a cuff finds the forearm, a
                # coat flap the belt). Picking the nearest joint in space instead put coat flaps on the hands.
                import heapq
                keys = np.round(co / 1e-4).astype(np.int64)
                _u, weld = np.unique(keys, axis=0, return_inverse=True)
                weld = weld.reshape(-1)
                nw = int(weld.max()) + 1
                adj = [[] for _ in range(nw)]
                for e0, e1 in ((0, 1), (1, 2), (2, 0)):
                    wa, wb = weld[tv[:, e0]], weld[tv[:, e1]]
                    ln = np.linalg.norm(co[tv[:, e0]] - co[tv[:, e1]], axis=1)
                    for x, y, l in zip(wa.tolist(), wb.tolist(), ln.tolist()):
                        if x != y:
                            adj[x].append((y, l))
                            adj[y].append((x, l))
                dist = [float("inf")] * nw
                origin = [-1] * nw
                heap = []
                for vi in np.nonzero(~loose)[0].tolist():
                    if dicts[vi] and dist[weld[vi]] > 0.0:
                        dist[weld[vi]] = 0.0
                        origin[weld[vi]] = vi
                        heap.append((0.0, int(weld[vi])))
                heapq.heapify(heap)
                while heap:
                    dcur, x = heapq.heappop(heap)
                    if dcur > dist[x]:
                        continue
                    for y, l in adj[x]:
                        nd = dcur + l
                        if nd < dist[y]:
                            dist[y] = nd
                            origin[y] = origin[x]
                            heapq.heappush(heap, (nd, y))
                body = []
                for bb in bones:
                    if bb.name in valid and BODY_RE.match(bb.name):
                        nxt = [c for c in bb.children if c.name in valid and BODY_RE.match(c.name)]
                        a0 = np.array(bb.head_local)
                        a1 = np.array(nxt[0].head_local) if nxt else a0
                        body.append((bb.name, a0, a1))

                def nearest_bone(pt):
                    best, name = float("inf"), None
                    for bn, a0, a1 in body:
                        seg = a1 - a0
                        ll = float(seg.dot(seg))
                        u = 0.0 if ll < 1e-12 else min(1.0, max(0.0, float((pt - a0).dot(seg)) / ll))
                        dd = float(np.sum((pt - (a0 + u * seg)) ** 2))
                        if dd < best:
                            best, name = dd, bn
                    return name

                for vi in np.nonzero(loose)[0].tolist():
                    o = origin[weld[vi]]
                    if o >= 0:
                        dicts[vi] = dict(dicts[o])
                    elif body:      # a loose piece sewn to nothing: the bone that passes closest
                        dicts[vi] = {nearest_bone(np.array(me.vertices[vi].co)): 1.0}
            dom = np.full(nv, -1, dtype=np.int32)
            for vi, d in enumerate(dicts):
                self.vert_weights.append(d)
                if d:
                    dom[vi] = self.bone_index(max(d.items(), key=lambda kv: kv[1])[0])
            d0, d1, d2 = dom[tv[:, 0]], dom[tv[:, 1]], dom[tv[:, 2]]
            own = np.where((d0 == d1) | (d0 == d2), d0, np.where(d1 == d2, d1, d0))

            skip = set()
            slot_img = []
            slot_flat = []
            slot_tex = []
            for i, mat in enumerate(me.materials):
                low = mat.name.lower() if mat else ""
                if mat is not None and any(f in low for f in skip_fragments):
                    skip.add(i)
                    self.skipped.append(mat.name)
                img = _material_image(mat) if mat else None
                arr = _image_small(img) if img is not None else None
                if arr is not None:
                    self.images.append(arr)
                    slot_img.append(len(self.images) - 1)
                else:
                    slot_img.append(0)
                # a real texture (not a 1x1 tint placeholder) is the colour of that material
                slot_tex.append(img is not None and min(img.size[0], img.size[1]) > 8)
                node = _principled(mat)
                c = node.inputs["Base Color"].default_value if node is not None else (0.5, 0.5, 0.5)
                slot_flat.append((c[0], c[1], c[2]))
            if not slot_img:
                slot_img, slot_flat, slot_tex = [0], [(0.5, 0.5, 0.5)], [False]
            slot_mat = []
            for mat in me.materials:
                self.mat_names.append(mat.name if mat else "?")
                slot_mat.append(len(self.mat_names) - 1)
            slot_mat = np.array(slot_mat or [0], dtype=np.int32)
            MAT.append(slot_mat[np.clip(tm, 0, len(slot_mat) - 1)])
            slot_img = np.array(slot_img, dtype=np.int32)
            slot_flat = np.array(slot_flat, dtype=np.float64)
            tmc = np.clip(tm, 0, len(slot_img) - 1)
            keep = ~np.isin(tm, list(skip)) if skip else np.ones(nt, dtype=bool)
            if skip_bones is not None:      # surface of bones the owner wants gone (dangling keys, chains)
                gone = [i for i, n in enumerate(self.bone_names) if skip_bones.search(n)]
                keep &= ~np.isin(own, gone)

            if me.uv_layers.active is not None:
                uvd = np.empty(len(me.loops) * 2, dtype=np.float32)
                me.uv_layers.active.data.foreach_get("uv", uvd)
                tri_uv = uvd.reshape(-1, 2).astype(np.float64)[tl]
            else:
                tri_uv = np.zeros((nt, 3, 2))
            attr = me.color_attributes.active_color if len(me.color_attributes) else None
            if attr is not None and attr.domain in ("CORNER", "POINT"):
                buf = np.empty(len(attr.data) * 4, dtype=np.float32)
                attr.data.foreach_get("color", buf)
                cols = buf.reshape(-1, 4)[:, :3].astype(np.float64)
                tri_vc = cols[tl] if attr.domain == "CORNER" else cols[tv]
                # Stock meshes often carry plain white vertex colours next to their textures. Vertex colour is
                # only the colour where the material has no real texture (community meshes, tinted materials).
                tri_vc = tri_vc.copy()
                tri_vc[np.array(slot_tex, dtype=bool)[tmc]] = np.nan
            else:
                tri_vc = np.full((nt, 3, 3), np.nan)

            V.append(co)
            TRI.append(tv[keep] + base)
            OWN.append(own[keep])
            UV.append(tri_uv[keep])
            IMG.append(slot_img[tmc][keep])
            FLAT.append(slot_flat[tmc][keep])
            VC.append(tri_vc[keep])
            MAT[-1] = MAT[-1][keep]
            base += nv
        self.V = np.concatenate(V)
        self.tris = np.concatenate(TRI)
        self.owner = np.concatenate(OWN)
        self.uv = np.concatenate(UV)
        self.img = np.concatenate(IMG)
        self.flat = np.concatenate(FLAT)
        self.vc = np.concatenate(VC)
        self.vlist = [Vector(p) for p in self.V]
        a, b, c = self.V[self.tris[:, 0]], self.V[self.tris[:, 1]], self.V[self.tris[:, 2]]
        cr = np.cross(b - a, c - a)
        ln = np.linalg.norm(cr, axis=1)
        self.area = 0.5 * ln
        self.normal = cr / np.maximum(ln, 1e-18)[:, None]
        self.mat = np.concatenate(MAT)
        painted = ~np.isnan(self.vc[:, 0, 0])
        # "already styled" source (a community low-poly mesh): most of the surface is vertex-coloured
        self.has_vertex_colors = bool(self.area[painted].sum() > 0.5 * max(1e-12, self.area.sum()))
        self.island = self._islands()

    def _islands(self):
        """Connected piece id per triangle (vertices welded by position, so UV seams do not split)."""
        keys = np.round(self.V / 1e-4).astype(np.int64)
        _u, weld = np.unique(keys, axis=0, return_inverse=True)
        weld = weld.reshape(-1)
        parent = np.arange(int(weld.max()) + 1)

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        wt = weld[self.tris]
        for a, b, c in wt:
            ra, rb, rc = find(a), find(b), find(c)
            if ra != rb:
                parent[ra] = rb
            rb = find(b)
            if rc != rb:
                parent[rc] = rb
        return np.array([find(a) for a in wt[:, 0]], dtype=np.int64)

    def bone_index(self, name):
        i = self._bone_index.get(name)
        if i is None:
            i = len(self.bone_names)
            self.bone_names.append(name)
            self._bone_index[name] = i
        return i

    def colors(self, tri, b0, b1, b2):
        """Colour at barycentric points of triangles (arrays)."""
        out = np.empty((len(tri), 3))
        uv = self.uv[tri]
        u = b0 * uv[:, 0, 0] + b1 * uv[:, 1, 0] + b2 * uv[:, 2, 0]
        v = b0 * uv[:, 0, 1] + b1 * uv[:, 1, 1] + b2 * uv[:, 2, 1]
        img = self.img[tri]
        for k in np.unique(img):
            m = img == k
            if k == 0:
                out[m] = self.flat[tri[m]]
            else:
                arr = self.images[k]
                h, w, _ = arr.shape
                x = (np.floor((u[m] % 1.0) * w).astype(np.int64)) % w
                y = (np.floor((v[m] % 1.0) * h).astype(np.int64)) % h
                out[m] = arr[y, x]
        vc = self.vc[tri]
        has = ~np.isnan(vc[:, 0, 0])
        if has.any():
            out[has] = (b0[has, None] * vc[has, 0] + b1[has, None] * vc[has, 1] + b2[has, None] * vc[has, 2])
        return out

    def bary(self, tri, loc):
        a, b, c = self.V[self.tris[tri, 0]], self.V[self.tris[tri, 1]], self.V[self.tris[tri, 2]]
        v0, v1, v2 = b - a, c - a, np.asarray(loc) - a
        d00, d01, d11 = v0.dot(v0), v0.dot(v1), v1.dot(v1)
        d20, d21 = v2.dot(v0), v2.dot(v1)
        den = d00 * d11 - d01 * d01
        if abs(den) < 1e-18:
            return 1.0 / 3, 1.0 / 3, 1.0 / 3
        b1 = (d11 * d20 - d01 * d21) / den
        b2 = (d00 * d21 - d01 * d20) / den
        b1 = min(1.0, max(0.0, b1))
        b2 = min(1.0 - b1, max(0.0, b2))
        return 1.0 - b1 - b2, b1, b2

    def color_at(self, tri, loc):
        b0, b1, b2 = self.bary(tri, loc)
        return self.colors(np.array([tri]), np.array([b0]), np.array([b1]), np.array([b2]))[0]

    def weights_at(self, tri, loc):
        bw = self.bary(tri, loc)
        out = {}
        for w, vi in zip(bw, self.tris[tri]):
            for name, x in self.vert_weights[vi].items():
                out[name] = out.get(name, 0.0) + w * x
        return out

    def samples(self, cell_area, rng):
        n = np.clip(np.ceil(self.area / cell_area), 1, 48).astype(np.int64)
        tri = np.repeat(np.arange(len(self.tris)), n)
        r1 = np.sqrt(rng.random(len(tri)))
        r2 = rng.random(len(tri))
        b0, b1, b2 = 1.0 - r1, r1 * (1.0 - r2), r1 * r2
        a, b, c = self.V[self.tris[tri, 0]], self.V[self.tris[tri, 1]], self.V[self.tris[tri, 2]]
        P = b0[:, None] * a + b1[:, None] * b + b2[:, None] * c
        return dict(P=P, C=self.colors(tri, b0, b1, b2), tri=tri, bone=self.owner[tri], w=self.area[tri] / n[tri])

    def bvh(self, tri_idx):
        polys = [tuple(int(i) for i in t) for t in self.tris[tri_idx]]
        return BVHTree.FromPolygons(self.vlist, polys, all_triangles=True)


# ----------------------------------------------------------------------------- chain
class Chain:
    """A polyline through joints with a twist-free frame (X, Y) per segment."""

    def __init__(self, pts, ref=None):
        clean = [np.asarray(pts[0], dtype=np.float64)]
        for p in pts[1:]:
            if np.linalg.norm(np.asarray(p) - clean[-1]) > 1e-4:
                clean.append(np.asarray(p, dtype=np.float64))
        self.Q = np.array(clean)
        d = np.diff(self.Q, axis=0)
        self.L = np.linalg.norm(d, axis=1)
        self.T = d / self.L[:, None]
        self.S = np.concatenate(([0.0], np.cumsum(self.L)))
        self.total = float(self.S[-1])
        x = np.array(FRONT if ref is None else ref, dtype=np.float64)
        if abs(float(x.dot(self.T[0]))) > 0.8:
            x = UP.copy()
        X = []
        for t in self.T:
            x = unit(x - t * float(x.dot(t)))
            X.append(x)
        self.X = np.array(X)
        self.Y = np.cross(self.T, self.X)
        self.bend = [0.0]
        for i in range(1, len(self.T)):
            self.bend.append(math.acos(max(-1.0, min(1.0, float(self.T[i - 1].dot(self.T[i]))))))
        self.bend.append(0.0)

    def project(self, P):
        n = len(P)
        best = np.full(n, np.inf)
        seg = np.zeros(n, dtype=np.int64)
        tt = np.zeros(n)
        rad = np.zeros((n, 3))
        for i in range(len(self.T)):
            rel = P - self.Q[i]
            u = np.clip(rel @ self.T[i], 0.0, self.L[i])
            r = rel - u[:, None] * self.T[i]
            d2 = (r * r).sum(axis=1)
            m = d2 < best
            best[m] = d2[m]
            seg[m] = i
            tt[m] = self.S[i] + u[m]
            rad[m] = r[m]
        x = (rad * self.X[seg]).sum(axis=1)
        y = (rad * self.Y[seg]).sum(axis=1)
        rho = np.sqrt(best)
        planar = np.hypot(x, y)
        # points in the wedge of an interior joint keep their full distance (round elbows and heels);
        # points beyond either end of the chain are simply flattened onto the end ring
        interior = (tt > 1e-9) & (tt < self.total - 1e-9)
        scale = np.where(interior, np.minimum(4.0, rho / np.maximum(planar, 1e-9)), 1.0)
        return tt, x * scale, y * scale

    def frame_at(self, t):
        i = int(np.searchsorted(self.S, t, side="right") - 1)
        i = max(0, min(len(self.T) - 1, i))
        centre = self.Q[i] + (t - self.S[i]) * self.T[i]
        T, X = self.T[i], self.X[i]
        if i >= 1 and abs(t - self.S[i]) < 1e-7:
            T = unit(self.T[i - 1] + self.T[i])
            X = unit(self.X[i - 1] + self.X[i])
            X = unit(X - T * float(X.dot(T)))
        return centre, T, X, np.cross(T, X)

    def stations(self, step):
        ts = [0.0]
        joint = [0]
        for i, L in enumerate(self.L):
            n = max(1, int(round(L / step)))
            for j in range(1, n + 1):
                ts.append(self.S[i] + L * j / n)
                joint.append(i + 1 if j == n else -1)
        joint[0] = 0
        return np.array(ts), joint


class Part:
    def __init__(self, name, kind, chain, sides, **kw):
        self.name = name
        self.kind = kind
        self.chain = chain
        self.sides = sides
        self.offset = kw.get("offset", 0.0)
        self.symmetric = kw.get("symmetric", False)
        self.joint_rings = kw.get("joint_rings", False)
        self.start_ext = kw.get("start_ext", False)
        self.end_ext = kw.get("end_ext", False)
        self.cap = kw.get("cap", "pole")
        self.weight = kw.get("weight", 1.0)
        self.pct = kw.get("pct", 90.0)
        self.chunk = kw.get("chunk", 1.0)
        self.chunk_t = kw.get("chunk_t", None)
        self.rigid_bone = kw.get("rigid_bone", None)
        self.round = kw.get("round", 0.15)
        self.smooth = kw.get("smooth", 2)
        self.max_rings = kw.get("max_rings", 99)
        self.clamp = kw.get("clamp", 0.0)
        self.under = None                               # shells: the part this one is wrapped around
        self.shell_range = None
        self.skirt_leg = kw.get("skirt_leg", False)     # leg hidden inside a skirt: starts just above the hem
        self.features = kw.get("features", [])          # sample-index arrays of small pieces lying on the part
        self.flat_color = None                          # one stock colour for the whole part (small solid features)
        self.split_t = kw.get("split_t", None)          # limbs: where the stub that is welded to the body ends
        self.ribbon_zmax = kw.get("ribbon_zmax", None)  # torso: no ribbons above the shoulder line (collar zone)
        self.gap = kw.get("gap", 1.0)                   # factor on the least distance between rings
        self.start_inset = kw.get("start_inset", 1.5)   # first ring, in dense steps from a pointed start
        self.hip_join = kw.get("hip_join", False)       # torso bottom and leg tops are stitched into one surface
        self.cut_z = kw.get("cut_z", None)              # legs: height of the crotch cut
        self.must_z = kw.get("must_z", [])              # heights that must get a ring
        self.lead = 0
        self.idx = kw.get("idx")           # sample indexes
        self.tri_idx = kw.get("tri_idx")   # source triangle indexes


def _fill_circular(vals):
    good = ~np.isnan(vals)
    if good.all():
        return vals
    n = len(vals)
    idx = np.nonzero(good)[0]
    xi = np.concatenate((idx - n, idx, idx + n))
    return np.interp(np.arange(n), xi, np.tile(vals[idx], 3))


def _smooth_valid(arr, valid, passes=2):
    out = arr.copy()
    ids = np.nonzero(valid)[0]
    for _ in range(passes):
        prev = out.copy()
        for a in range(1, len(ids) - 1):
            i = ids[a]
            out[i] = 0.25 * prev[ids[a - 1]] + 0.5 * prev[i] + 0.25 * prev[ids[a + 1]]
    return out


def dense_rings(part, P, C, step, min_half):
    """Outer outline of the samples around the chain at every dense station."""
    ch = part.chain
    N = part.sides
    t, x, y = ch.project(P)
    order = np.argsort(t)
    t, x, y, Cs = t[order], x[order], y[order], C[order]
    ts, joint = ch.stations(step)
    J = len(ts)
    valid = np.zeros(J, dtype=bool)
    ctr = np.zeros((J, 2))
    ext = np.full((J, 2), min_half)
    win = []
    for j in range(J):
        gap = max(ts[j] - ts[j - 1] if j > 0 else 0.0, ts[j + 1] - ts[j] if j < J - 1 else 0.0)
        a = int(np.searchsorted(t, ts[j] - 0.6 * gap))
        b = int(np.searchsorted(t, ts[j] + 0.6 * gap, side="right"))
        win.append((a, b))
        if b - a < 4 * N:
            continue
        lx, hx = np.percentile(x[a:b], (3, 97))
        ly, hy = np.percentile(y[a:b], (3, 97))
        ctr[j] = ((lx + hx) / 2.0, (ly + hy) / 2.0)
        ext[j] = (max(min_half, (hx - lx) / 2.0), max(min_half, (hy - ly) / 2.0))
        valid[j] = True
    # A shell (hair, a hood, a collar) is measured in the frame of the part it wraps, ring for ring, so the two
    # can be compared: where the shell has surface it sits just outside, where it has none it is tucked inside
    # and the weld removes it. That keeps a face open instead of wrapping the hair outline over it.
    under = part.under
    coupled = np.zeros(J, dtype=bool)
    match = np.zeros(J, dtype=np.int64)
    tuck = np.zeros((J, N), dtype=bool)
    own = valid.copy()
    if under is not None:
        for j in range(J):
            if ts[j] <= under.t[-1] + 1e-9:
                match[j] = int(np.argmin(np.abs(under.t - ts[j])))
                coupled[j] = True
        valid = valid | coupled
    if valid.sum() < 2:
        return False
    ctr = _smooth_valid(ctr, valid, passes=part.smooth)
    ext = _smooth_valid(ext, valid, passes=part.smooth)
    for j in np.nonzero(coupled)[0]:
        ctr[j], ext[j] = under._ctr[match[j]], under._ext[match[j]]
    if part.clamp > 0.0:            # a hose or strap leaving a pack must not turn one ring into a slab
        ext = np.minimum(ext, part.clamp * np.median(ext[valid], axis=0))
    if part.symmetric:
        ctr[:, 1] = 0.0
    theta = 2.0 * math.pi * (np.arange(N) + part.offset) / N
    r = np.full((J, N), np.nan)
    col = np.full((J, N, 3), np.nan)
    for j in range(J):
        if not valid[j]:
            continue
        a, b = win[j]
        qx = (x[a:b] - ctr[j, 0]) / ext[j, 0]
        qy = (y[a:b] - ctr[j, 1]) / ext[j, 1]
        rr = np.hypot(qx, qy)
        k = np.floor(np.arctan2(qy, qx) / (2.0 * math.pi) * N - part.offset + 0.5).astype(np.int64) % N
        cs = Cs[a:b]
        for s in range(N):
            m = k == s
            if m.sum() < 3:
                continue
            r[j, s] = np.percentile(rr[m], part.pct)
            outer = m & (rr >= 0.7 * r[j, s])
            col[j, s] = cs[outer].mean(axis=0)
        if coupled[j]:
            base = under._r[match[j]]
            tuck[j] = np.isnan(r[j])
            r[j] = np.where(tuck[j], 0.85 * base, np.maximum(np.nan_to_num(r[j]), 1.03 * base))
            col[j] = np.nan_to_num(col[j], nan=0.5)
            continue
        if (~np.isnan(r[j])).sum() < max(2, N // 3):
            valid[j] = False
            continue
        r[j] = _fill_circular(r[j])
        for c in range(3):
            col[j, :, c] = _fill_circular(col[j, :, c])
    ids = np.nonzero(valid)[0]
    if len(ids) < 2:
        return False
    for j in range(J):          # stations without enough surface copy their nearest good neighbour
        if valid[j]:
            continue
        near = ids[np.argmin(np.abs(ids - j))]
        r[j], col[j], ctr[j], ext[j] = r[near], col[near], ctr[near], ext[near]
    if part.symmetric:
        mirror = (N - np.arange(N) - int(round(2 * part.offset))) % N
        r = 0.5 * (r + r[:, mirror])
    if N > 4 and part.round > 0.0:      # soften single-sector spikes
        r = (1.0 - 2.0 * part.round) * r + part.round * (np.roll(r, 1, axis=1) + np.roll(r, -1, axis=1))
    r = _smooth_valid(r, np.ones(J, dtype=bool), passes=1)
    if under is not None:
        for j in np.nonzero(coupled)[0]:        # smoothing must not smear the shell over the open sectors
            base = under._r[match[j]]
            r[j] = np.where(tuck[j], 0.85 * base, np.maximum(r[j], 1.03 * base))
        has = np.nonzero((coupled & (~tuck).any(axis=1)) | (~coupled & own))[0]
        if len(has) == 0:
            return False
        part.shell_range = (int(has[0]), int(has[-1]))
    part._ctr, part._ext, part._r = ctr, ext, r
    pos = np.zeros((J, N, 3))
    centres = np.zeros((J, 3))
    tang = np.zeros((J, 3))
    rad = np.zeros(J)
    for j in range(J):
        c0, T, X, Y = ch.frame_at(ts[j])
        grow = 1.0
        if part.chunk_t is not None and part.chunk != 1.0:
            grow = 1.0 + (part.chunk - 1.0) * min(1.0, max(0.0, (ts[j] - part.chunk_t + 2 * step) / (2 * step)))
        ax = ext[j, 0] * r[j] * np.cos(theta) * grow
        ay = ext[j, 1] * r[j] * np.sin(theta) * grow
        centres[j] = c0 + ctr[j, 0] * X + ctr[j, 1] * Y
        pos[j] = centres[j] + ax[:, None] * X + ay[:, None] * Y
        tang[j] = T
        rad[j] = float(np.mean(np.hypot(ax, ay)))
    part.t, part.joint, part.valid = ts, joint, valid
    part.lead = int(ids[0])
    part.pos, part.col, part.centres, part.tang, part.rad = pos, col, centres, tang, rad
    return True


# ----------------------------------------------------------------------------- ring selection
def _setup_selection(part, step):
    ts = part.t
    J = len(ts)
    first, last = 0, J - 1
    if part.under is not None:
        # only the stretch where the shell has surface, plus one tucked ring at each end to close it
        first, last = max(0, part.shell_range[0] - 1), min(J - 1, part.shell_range[1] + 1)
    elif part.skirt_leg:
        first = max(0, part.lead - 3)
    elif part.hip_join and part.kind == "leg":
        # the first station whose whole slanted ring, and the slab of surface it was measured from, lies below
        # the crotch cut; rings that straddle the cut saw only part of the thigh and come out too small
        first = part.lead + 1
        while first < J - 3:
            slant = math.sqrt(max(0.0, 1.0 - float(part.tang[first][2]) ** 2))
            top = part.centres[first][2] + float(np.max(part.rad[first:first + 4])) * slant + 0.6 * step
            if part.cut_z is None or top <= part.cut_z:
                break
            first += 1
    elif part.start_ext:
        first = int(np.searchsorted(ts, part.start_inset * step))
    if part.end_ext:
        last = int(np.searchsorted(ts, ts[-1] - 1.5 * step, side="right") - 1)
    first = min(first, J - 2)
    last = max(last, first + 1)
    sel = {first, last}
    for z in part.must_z:
        j = int(np.argmin(np.abs(part.centres[:, 2] - z)))
        if first < j < last:
            sel.add(j)
    blocked = np.zeros(J, dtype=bool)
    blocked[:first] = True
    blocked[last + 1:] = True
    for j in range(first + 1, last):
        ji = part.joint[j]
        if ji > 0:
            if part.joint_rings:
                sel.add(j)
            bend = part.chain.bend[ji]
            if bend > math.radians(20):
                d = part.rad[j] * math.tan(bend / 2.0) * 0.8
                near = (np.abs(ts - ts[j]) < d)
                near[j] = False
                blocked |= near
                sel.add(j)
    part.first, part.last, part.sel, part.blocked = first, last, sel, blocked
    part.cache = None


def _best_candidate(part, lam, min_gap):
    if part.cache is not None:
        return part.cache
    sel = sorted(part.sel)
    ts = part.t
    allowed = ~part.blocked
    for s in sel:
        allowed &= np.abs(ts - ts[s]) >= min_gap * part.gap
    best = (0.0, -1)
    for a, b in zip(sel[:-1], sel[1:]):
        if b - a < 2:
            continue
        js = np.arange(a + 1, b)
        w = ((ts[js] - ts[a]) / (ts[b] - ts[a]))[:, None, None]
        geo = np.linalg.norm(part.pos[js] - ((1 - w) * part.pos[a] + w * part.pos[b]), axis=2).max(axis=1)
        colr = np.linalg.norm(part.col[js] - ((1 - w) * part.col[a] + w * part.col[b]), axis=2).max(axis=1) * lam
        err = np.maximum(geo, colr) * part.weight
        err[~allowed[js]] = 0.0
        k = int(np.argmax(err))
        if err[k] > best[0]:
            best = (float(err[k]), int(js[k]))
    part.cache = best
    return best


def _part_triangles(part):
    N = part.sides
    cap = 2 * (N - 2) if part.cap == "flat" else 2 * N
    return 2 * N * (len(part.sel) - 1) + cap


def select_rings(parts, budget, tol, lam, min_gap, step):
    for p in parts:
        _setup_selection(p, step)
    total = sum(_part_triangles(p) for p in parts)
    while True:
        pick = None
        for p in parts:
            err, j = _best_candidate(p, lam, min_gap)
            if j < 0 or err < tol:
                continue
            if budget > 0 and total + 2 * p.sides > budget:
                continue
            if len(p.sel) >= p.max_rings:
                continue
            if pick is None or err > pick[0]:
                pick = (err, j, p)
        if pick is None:
            break
        pick[2].sel.add(pick[1])
        pick[2].cache = None
        total += 2 * pick[2].sides
    return total


# ----------------------------------------------------------------------------- assembly
class MeshData:
    def __init__(self):
        self.verts = []
        self.vert_part = []
        self.tris = []
        self.tri_group = []
        self.groups = []        # dict(part, kind, tris, grid)
        self.fixed_color = {}   # group -> rgb for decals
        self.normal = []        # per vertex; filled by compute_base_normals / given for overlay vertices
        self.flat = set()       # base triangles lit flat (rigid boxes)
        self.n_base_verts = 0   # everything before this is body surface; after it, stripes and decals
        self.n_base_tris = 0
        self.vcol = {}          # vertex -> colour, for parts painted as a fade
        self.noweld = set()     # triangles of solids that must not be welded to the body
        self.twins = []         # (vertex, vertex) pairs at the same place that must be lit alike
        self.nose = None

    def add_vert(self, p, part_i, normal=None):
        self.verts.append(np.asarray(p, dtype=np.float64))
        self.vert_part.append(part_i)
        self.normal.append(None if normal is None else np.asarray(normal, dtype=np.float64))
        return len(self.verts) - 1

    def add_group(self, part_i, kind, grid=None):
        self.groups.append(dict(part=part_i, kind=kind, tris=[], grid=grid))
        return len(self.groups) - 1

    def add_tri(self, a, b, c, g):
        self.tris.append((a, b, c))
        self.tri_group.append(g)
        self.groups[g]["tris"].append(len(self.tris) - 1)


def assemble(md, part, part_i):
    N = part.sides
    sel = sorted(part.sel)
    rings = []
    for j in sel:
        rings.append([md.add_vert(part.pos[j, k], part_i) for k in range(N)])
    part.ring_ids = rings
    part.ring_station = sel
    part.grid = np.full((len(sel) - 1, N), -1, dtype=np.int64)
    # A limb is welded to the body only by a stub near its joint. Further out it stays its own solid: an arm
    # resting against a coat would otherwise be fused to it and drag the coat up when it is raised.
    split = None
    if part.split_t is not None and part.cap != "flat" and len(sel) >= 3:
        split = next((i for i in range(1, len(sel) - 1) if part.t[sel[i]] >= part.split_t), None)
    dup = None
    first_tri = len(md.tris)
    lower_start = None
    for i in range(len(sel) - 1):
        low = rings[i]
        if split is not None and i == split:
            dup = [md.add_vert(md.verts[v], part_i) for v in rings[i]]
            md.twins += list(zip(rings[i], dup))
            low = dup
            lower_start = len(md.tris)
        for k in range(N):
            a, b = low[k], low[(k + 1) % N]
            d, c = rings[i + 1][k], rings[i + 1][(k + 1) % N]
            g = md.add_group(part_i, "quad", (i, k))
            part.grid[i, k] = g
            if np.linalg.norm(md.verts[a] - md.verts[c]) <= np.linalg.norm(md.verts[b] - md.verts[d]):
                md.add_tri(a, b, c, g)
                md.add_tri(a, c, d, g)
            else:
                md.add_tri(a, b, d, g)
                md.add_tri(b, c, d, g)
    j0, j1 = sel[0], sel[-1]
    part.cap_groups = []
    if part.cap == "flat":
        g = md.add_group(part_i, "cap")
        r = rings[0]
        for k in range(1, N - 1):
            md.add_tri(r[0], r[k + 1], r[k], g)
        part.cap_groups.append((g, -part.tang[j0]))
        g = md.add_group(part_i, "cap")
        r = rings[-1]
        for k in range(1, N - 1):
            md.add_tri(r[0], r[k], r[k + 1], g)
        part.cap_groups.append((g, part.tang[j1]))
        return
    if part.end_ext:
        p1 = part.centres[j1] + part.tang[j1] * (part.t[-1] - part.t[j1])
    else:
        p1 = part.centres[j1] + part.tang[j1] * 0.45 * part.rad[j1]
    v1 = md.add_vert(p1, part_i)
    g = md.add_group(part_i, "cap")
    for k in range(N):
        md.add_tri(v1, rings[-1][k], rings[-1][(k + 1) % N], g)
    part.cap_groups.append((g, part.tang[j1]))
    if dup is not None:
        # close both solids where they meet, with two hidden caps back to back
        js = sel[split]
        centre, T = part.centres[js], part.tang[js]
        g = md.add_group(part_i, "inner")
        v = md.add_vert(centre, part_i, -T)
        for k in range(N):
            md.add_tri(v, dup[(k + 1) % N], dup[k], g)
        part.cap_groups.append((g, -T))
        md.noweld.update(range(lower_start, len(md.tris)))
        g = md.add_group(part_i, "inner")
        v = md.add_vert(centre, part_i, T)
        for k in range(N):
            md.add_tri(v, rings[split][k], rings[split][(k + 1) % N], g)
        part.cap_groups.append((g, T))
    if not part.hip_join:
        start_cap(md, part, part_i)
    if part.skirt_leg:
        md.noweld.update(range(first_tri, len(md.tris)))


def start_cap(md, part, part_i):
    N = part.sides
    j0 = part.ring_station[0]
    ring = part.ring_ids[0]
    if part.start_ext:
        p0 = part.centres[j0] - part.tang[j0] * (part.t[j0] - part.t[0])
    else:
        p0 = part.centres[j0] - part.tang[j0] * 0.45 * part.rad[j0]
    v0 = md.add_vert(p0, part_i)
    g = md.add_group(part_i, "cap")
    for k in range(N):
        md.add_tri(v0, ring[(k + 1) % N], ring[k], g)
    part.cap_groups.append((g, -part.tang[j0]))


def stitch_hips(md, parts, log):
    """Join the open bottom of the torso to the open tops of both legs, trouser fashion.

    Each half of the torso's lowest ring, plus a front and a back crotch point on the centre line, forms a
    loop around one leg; that loop is zipped to the leg's top ring by walking both in angle order.
    """
    ti = [i for i, q in enumerate(parts) if q.kind == "torso" and q.hip_join]
    li = [i for i, q in enumerate(parts) if q.kind == "leg" and q.hip_join]
    if len(ti) != 1 or len(li) != 2:
        return False
    V = md.verts
    hem = parts[ti[0]].ring_ids[0]
    hem_c = np.mean([V[v] for v in hem], axis=0)
    legs = sorted(li, key=lambda i: -float(np.mean([V[v][0] for v in parts[i].ring_ids[0]])))   # +x leg first
    inner = []
    for i in legs:
        pts = np.array([V[v] for v in parts[i].ring_ids[0]])
        inn = pts[np.abs(pts[:, 0]) < abs(pts[:, 0].mean())]
        inner.append(inn if len(inn) else pts)
    both = np.concatenate(inner)
    yc, z = float(both[:, 1].mean()), float(both[:, 2].mean())
    y_front = float(np.mean([q[:, 1].min() for q in inner]))
    y_back = float(np.mean([q[:, 1].max() for q in inner]))
    F = md.add_vert((0.0, yc + 0.7 * (y_front - yc), z), ti[0])
    B = md.add_vert((0.0, yc + 0.7 * (y_back - yc), z), ti[0])

    def add(a, b, c, inside):
        n = np.cross(V[b] - V[a], V[c] - V[a])
        if n.dot((V[a] + V[b] + V[c]) / 3.0 - inside) < 0:
            b, c = c, b
        g = md.add_group(ti[0], "bridge")
        md.add_tri(a, b, c, g)

    count = 0
    for side, i in zip((1.0, -1.0), legs):
        leg = parts[i]
        js = leg.ring_station[0]
        _c0, _T, X, Y = leg.chain.frame_at(leg.t[js])
        c = leg.centres[js]

        def ang(v):
            r = V[v] - c
            return math.atan2(float(r @ Y), float(r @ X))

        half = [v for v in hem if V[v][0] * side > -1e-5]
        A = sorted(half + [F, B], key=ang)
        L = sorted(leg.ring_ids[0], key=ang)
        a = [ang(v) for v in A]
        b = [ang(v) for v in L]
        n, m = len(A), len(L)
        wrap = lambda x: (x + math.pi) % (2.0 * math.pi) - math.pi     # noqa: E731
        k0 = min(range(m), key=lambda q: abs(wrap(b[q] - a[0])))
        L = L[k0:] + L[:k0]
        b = b[k0:] + b[:k0]
        ub = [a[0] + wrap(b[0] - a[0])]
        for q in range(1, m):
            ub.append(ub[-1] + (b[q] - b[q - 1]) % (2.0 * math.pi))
        ub.append(ub[0] + 2.0 * math.pi)
        ua = a + [a[0] + 2.0 * math.pi]
        inside = 0.5 * (c + np.mean([V[v] for v in half], axis=0))
        ia = kb = 0
        while ia < n or kb < m:
            if kb >= m or (ia < n and ua[ia + 1] <= ub[kb + 1]):
                add(A[ia], A[(ia + 1) % n], L[kb % m], inside)
                ia += 1
            else:
                add(A[ia % n], L[(kb + 1) % m], L[kb % m], inside)
                kb += 1
            count += 1
    for crotch, front in ((F, True), (B, False)):       # close the gap on the centre line, front and back
        cand = [v for v in hem if (V[v][1] < hem_c[1]) == front]
        left = min((v for v in cand if V[v][0] > 1e-5), key=lambda v: V[v][0], default=None)
        right = max((v for v in cand if V[v][0] < -1e-5), key=lambda v: V[v][0], default=None)
        mid = [v for v in cand if abs(V[v][0]) <= 1e-5]
        if left is not None and right is not None and not mid:
            add(right, left, crotch, hem_c)
            count += 1
    log("hips: torso and legs stitched with %d triangles" % count)
    if os.environ.get("LOFT_DEBUG"):
        log("  hem  " + " ".join("(%.2f %.2f %.2f)" % tuple(V[v]) for v in hem))
        for i in legs:
            log("  leg  " + " ".join("(%.2f %.2f %.2f)" % tuple(V[v]) for v in parts[i].ring_ids[0]))
            log("  leg2 " + " ".join("(%.2f %.2f %.2f)" % tuple(V[v]) for v in parts[i].ring_ids[1]))
        log("  torso2 " + " ".join("(%.2f %.2f %.2f)" % tuple(V[v]) for v in parts[ti[0]].ring_ids[1]))
    return True


# ----------------------------------------------------------------------------- lighting and welding
def _bary(a, b, c, pt):
    v0, v1, v2 = b - a, c - a, pt - a
    d00, d01, d11 = v0.dot(v0), v0.dot(v1), v1.dot(v1)
    d20, d21 = v2.dot(v0), v2.dot(v1)
    den = d00 * d11 - d01 * d01
    if abs(den) < 1e-20:
        return (1.0 / 3, 1.0 / 3, 1.0 / 3)
    w1 = min(1.0, max(0.0, (d11 * d20 - d01 * d21) / den))
    w2 = min(1.0 - w1, max(0.0, (d00 * d21 - d01 * d20) / den))
    return (1.0 - w1 - w2, w1, w2)


def compute_base_normals(md, parts):
    """One smooth normal per body vertex (area-weighted over every face that uses it).

    No edge is ever split by angle: mixing hard and soft edges on a low-poly tube is what draws stray
    lighting lines across a chest or a back. Rigid boxes are the exception and stay flat-lit.
    """
    V = np.array(md.verts)
    T = np.array(md.tris, dtype=np.int64)
    fn = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    inner = np.array([md.groups[md.tri_group[t]]["kind"] == "inner" for t in range(len(T))])
    fn[inner] = 0.0
    acc = np.zeros_like(V)
    for k in range(3):
        np.add.at(acc, T[:, k], fn)
    for a2, b2 in md.twins:
        acc[a2] = acc[b2] = acc[a2] + acc[b2]
    ln = np.linalg.norm(acc, axis=1)
    acc = acc / np.maximum(ln, 1e-18)[:, None]
    given = list(md.normal)
    md.normal = [given[i] if (ln[i] < 1e-12 and given[i] is not None) else acc[i] for i in range(len(V))]
    md.flat = {t for t in range(len(T)) if parts[md.groups[md.tri_group[t]]["part"]].cap == "flat"}
    md.n_base_verts, md.n_base_tris = len(V), len(T)


def surface_normal(md, tri, loc):
    """Lighting normal of the body surface at a point of base triangle `tri`."""
    a, b, c = md.tris[tri]
    if tri in md.flat:
        return unit(np.cross(md.verts[b] - md.verts[a], md.verts[c] - md.verts[a]))
    w = _bary(md.verts[a], md.verts[b], md.verts[c], np.asarray(loc))
    return unit(w[0] * md.normal[a] + w[1] * md.normal[b] + w[2] * md.normal[c])


def union_solids(md, parts, log, tidy=0.003):
    """Weld the separate closed solids of the body (torso+legs, arms, head, lobes, boxes) into one skin.

    Returns (vertices, triangles) of the welded surface, or None when welding is not possible. Faces
    hidden inside another solid disappear, and where two solids cross there is now a shared row of
    vertices, which lets the lighting blend across the join instead of breaking along it.
    """
    nv, nt = md.n_base_verts, md.n_base_tris
    V = np.array(md.verts[:nv])
    T = np.array(md.tris[:nt], dtype=np.int64)
    parent = list(range(nv))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b, c in T:
        ra, rb, rc = find(a), find(b), find(c)
        if ra != rb:
            parent[ra] = rb
        rb = find(b)
        if rc != rb:
            parent[rc] = rb
    comp = np.array([find(a) for a in T[:, 0]])
    solids = []
    for lab in np.unique(comp):
        tids = np.nonzero(comp == lab)[0]
        edges = {}
        for a, b, c in T[tids]:
            for e in ((a, b), (b, c), (c, a)):
                k = (min(e), max(e))
                edges[k] = edges.get(k, 0) + 1
        owner = parts[md.groups[md.tri_group[int(tids[0])]]["part"]]
        solids.append((tids, all(n == 2 for n in edges.values()) and not owner.name.startswith("prop_")
                       and int(tids[0]) not in md.noweld))
    good = sorted([q for q in solids if q[1]], key=lambda q: -len(q[0]))
    bad = [q for q in solids if not q[1]]
    if len(good) < 2:
        return None
    scene = bpy.context.scene
    objs = []
    for tids, _ok in good:
        used = np.unique(T[tids])
        remap = {int(o): n for n, o in enumerate(used)}
        me = bpy.data.meshes.new("lp_solid")
        me.from_pydata([tuple(float(x) for x in V[o]) for o in used], [],
                       [tuple(remap[int(i)] for i in tri) for tri in T[tids]])
        me.update()
        ob = bpy.data.objects.new("lp_solid", me)
        scene.collection.objects.link(ob)
        objs.append(ob)
    coll = bpy.data.collections.new("lp_union")
    for ob in objs[1:]:
        coll.objects.link(ob)
    U = UT = None
    try:
        mod = objs[0].modifiers.new("lp_union", "BOOLEAN")
        mod.operation = "UNION"
        mod.operand_type = "COLLECTION"
        mod.collection = coll
        mod.solver = "EXACT"
        try:
            mod.use_self = True
        except Exception:  # noqa: BLE001
            pass
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        res = bpy.data.meshes.new_from_object(objs[0].evaluated_get(dg))
        import bmesh
        bm = bmesh.new()
        bm.from_mesh(res)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=tidy)
        bmesh.ops.dissolve_degenerate(bm, dist=tidy * 0.1, edges=bm.edges)
        bmesh.ops.triangulate(bm, faces=bm.faces)
        bm.to_mesh(res)
        bm.free()
        res.calc_loop_triangles()
        U = np.array([v.co[:] for v in res.vertices], dtype=np.float64)
        UT = np.array([lt.vertices[:] for lt in res.loop_triangles], dtype=np.int64)
        bpy.data.meshes.remove(res)
    except Exception as exc:  # noqa: BLE001
        log("WARNING weld failed (%s); parts stay separate" % exc)
    for ob in objs:
        me = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        bpy.data.meshes.remove(me)
    bpy.data.collections.remove(coll)
    total = sum(len(q[0]) for q in good)
    if U is None or len(UT) < 0.3 * total:
        log("WARNING weld gave an implausible result; parts stay separate")
        return None
    for tids, _ok in bad:           # open pieces ride along unchanged
        used = np.unique(T[tids])
        remap = {int(o): len(U) + n for n, o in enumerate(used)}
        U = np.concatenate((U, V[used]))
        UT = np.concatenate((UT, np.array([[remap[int(i)] for i in tri] for tri in T[tids]], dtype=np.int64)))
    log("weld: %d solids, %d -> %d triangles" % (len(good), nt, len(UT)))
    return U, UT


# ----------------------------------------------------------------------------- colour
def kmeans(colors, weights, k, iters=30):
    n = len(colors)
    if k <= 0 or n <= k:
        return colors.copy(), np.arange(n)
    centers = [colors[int(np.argmax(weights))]]
    d = np.full(n, np.inf)
    for _ in range(1, k):
        d = np.minimum(d, ((colors - centers[-1]) ** 2).sum(axis=1))
        centers.append(colors[int(np.argmax(d * weights))])
    centers = np.array(centers)
    for _ in range(iters):
        lab = ((colors[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2).argmin(axis=1)
        for c in range(k):
            m = lab == c
            if m.any():
                centers[c] = (colors[m] * weights[m, None]).sum(axis=0) / weights[m].sum()
    lab = ((colors[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2).argmin(axis=1)
    return centers, lab


def stylise(c, floor, sat, tint, lift=1.0):
    """Lift blacks to a tinted charcoal, brighten mid tones and push saturation, as the hand-made palettes do."""
    c = np.clip(np.asarray(c, dtype=np.float64), 0.0, 1.0)
    h, s, v = colorsys.rgb_to_hsv(float(c[0]), float(c[1]), float(c[2]))
    v2 = floor + (1.0 - floor) * (v ** lift)
    s2 = min(1.0, s * sat) if v > 0.1 else s
    out = np.array(colorsys.hsv_to_rgb(h, s2, v2))
    dark = max(0.0, 1.0 - v / 0.25) * (1.0 - min(1.0, s * 2.0))   # only near-black, colourless tones get the tint
    return out * (1.0 - dark) + (np.asarray(tint) * (v2 / max(1e-6, float(np.mean(tint))))) * dark


def group_rays(md, parts, src, bvhs, tri_maps):
    """For every face group: colours seen when looking at the stock part from outside."""
    V = np.array(md.verts)
    G = len(md.groups)
    K = 25
    cols = np.full((G, K, 3), np.nan)
    area = np.zeros(G)
    uvs = [(u, v) for u in RAY_U for v in RAY_U]
    for g, grp in enumerate(md.groups):
        if g in md.fixed_color:
            continue
        part = parts[grp["part"]]
        bvh = bvhs[grp["part"]]
        tmap = tri_maps[grp["part"]]
        tri = [md.tris[i] for i in grp["tris"]]
        for a, b, c in tri:
            area[g] += 0.5 * np.linalg.norm(np.cross(V[b] - V[a], V[c] - V[a]))
        pts = []
        if grp["kind"] == "quad":
            i, k = grp["grid"]
            N = part.sides
            a, b = V[part.ring_ids[i][k]], V[part.ring_ids[i][(k + 1) % N]]
            d, c = V[part.ring_ids[i + 1][k]], V[part.ring_ids[i + 1][(k + 1) % N]]
            n = unit(np.cross(c - a, d - b))
            for u, v in uvs:
                pts.append(((1 - u) * (1 - v) * a + u * (1 - v) * b + u * v * c + (1 - u) * v * d, n))
            reach = part.rad[part.ring_station[i]]
        elif grp["kind"] == "bridge":
            a, b, c = (V[i] for i in tri[0])
            n = unit(np.cross(b - a, c - a))
            mid = (a + b + c) / 3.0
            pts = [(mid, n)] + [(0.5 * (mid + q), n) for q in (a, b, c)]
            reach = float(np.mean(part.rad))
        else:
            n = None
            for cg, cn in part.cap_groups:
                if cg == g:
                    n = cn
            for a, b, c in tri[:K]:
                pts.append(((V[a] + V[b] + V[c]) / 3.0, n))
            reach = float(np.mean(part.rad))
        m = 0.6 * reach + 0.02
        for s, (p, n) in enumerate(pts[:K]):
            origin = Vector(p + n * m)
            loc, _nrm, idx, _d = bvh.ray_cast(origin, Vector(-n), m + 1.6 * reach)
            if idx is None:
                loc, _nrm, idx, _d = bvh.find_nearest(Vector(p))
            if idx is not None:
                cols[g, s] = src.color_at(int(tmap[idx]), np.array(loc))
    return cols, area


def paint(md, parts, cols, area, opts):
    G = len(md.groups)
    valid = ~np.isnan(cols[:, :, 0])
    flat = cols[valid]
    wts = np.repeat(area[:, None], cols.shape[1], axis=1)[valid]
    if len(flat) == 0:
        return np.full((G, 3), 0.5), np.full((1, 3), 0.5), [], np.full(cols.shape[:2], -1, dtype=np.int64)
    centers, lab = kmeans(flat, np.maximum(wts, 1e-9), opts["palette"])
    wsum = np.bincount(lab, weights=np.maximum(wts, 1e-9), minlength=len(centers))
    alive = list(range(len(centers)))
    remap = np.arange(len(centers))
    def apart(c1, c2):
        """Distance between palette colours. Stock textures have light and shadow painted in; two tones of
        one hue (a lit and a shaded cheek) count as nearly the same colour, so faces and shirts stay flat."""
        d = float(np.linalg.norm(c1 - c2))
        v1, v2 = float(c1.max()), float(c2.max())
        s1 = (v1 - float(c1.min())) / max(v1, 1e-6)
        s2 = (v2 - float(c2.min())) / max(v2, 1e-6)
        if opts["hue_merge"] > 0.0 and min(v1, v2) > 0.15 and min(s1, s2) > 0.3:
            hue = float(np.linalg.norm(c1 / np.linalg.norm(c1) - c2 / np.linalg.norm(c2)))
            if hue < opts["hue_merge"]:
                return min(d, opts["palette_merge"] * hue / opts["hue_merge"])
        return d

    while len(alive) > 2:
        best = None
        for ia in range(len(alive)):
            for ib in range(ia + 1, len(alive)):
                d = apart(centers[alive[ia]], centers[alive[ib]])
                if best is None or d < best[0]:
                    best = (d, alive[ia], alive[ib])
        if best[0] >= opts["palette_merge"]:
            break
        _d, a, b = best
        if wsum[a] + wsum[b] > 0:
            centers[a] = (centers[a] * wsum[a] + centers[b] * wsum[b]) / (wsum[a] + wsum[b])
        wsum[a] += wsum[b]
        remap[remap == b] = a
        alive.remove(b)
    if opts["gradients"]:
        for c in sorted(alive, key=lambda q: wsum[q]):
            target = None
            for pa in alive:
                for qb in alive:
                    if pa >= qb or c in (pa, qb) or wsum[pa] < wsum[c] or wsum[qb] < wsum[c]:
                        continue
                    seg = centers[qb] - centers[pa]
                    t = float((centers[c] - centers[pa]).dot(seg) / max(1e-12, seg.dot(seg)))
                    if 0.15 < t < 0.85 and np.linalg.norm(centers[pa] + t * seg - centers[c]) < 0.09:
                        target = pa if t < 0.5 else qb
                        break
                if target is not None:
                    break
            if target is not None and len(alive) > 2:
                wsum[target] += wsum[c]
                remap[remap == c] = target
                alive.remove(c)
    order = {old: new for new, old in enumerate(alive)}
    lab = np.array([order[remap[x]] for x in lab], dtype=np.int64)
    centers = centers[alive]
    k = len(centers)
    labels = np.full(cols.shape[:2], -1, dtype=np.int64)
    labels[valid] = lab
    # share of every colour per part: an 'accent' is a colour that is rare in its part
    share = {}
    for g, grp in enumerate(md.groups):
        row = labels[g][labels[g] >= 0]
        if len(row) == 0:
            continue
        s = share.setdefault(grp["part"], np.zeros(k))
        s += np.bincount(row, minlength=k) * area[g] / len(row)
    for p in share:
        share[p] = share[p] / max(1e-12, share[p].sum())
    glabel = np.zeros(G, dtype=np.int64)
    strength = np.zeros(G)
    for g, grp in enumerate(md.groups):
        row = labels[g][labels[g] >= 0]
        if len(row) == 0:
            continue
        frac = np.bincount(row, minlength=k) / float(len(row))
        dom = int(np.argmax(frac))
        pick, score = dom, 0.0
        if grp["kind"] == "quad":
            for c in range(k):
                if (c == dom or share[grp["part"]][c] > opts["accent_share"]
                        or frac[c] < opts["accent_by"].get(parts[grp["part"]].kind, opts["accent"])):
                    continue
                contrast = float(np.linalg.norm(centers[c] - centers[dom]))
                if contrast >= 0.3 and contrast * frac[c] > score:
                    pick, score = c, contrast * frac[c]
        glabel[g] = pick
        strength[g] = frac[pick]
    stripes = []
    fracs = {}
    for g in range(G):
        row = labels[g][labels[g] >= 0]
        if len(row):
            fracs[g] = np.bincount(row, minlength=k) / float(len(row))
    for pi, part in enumerate(parts):           # stripes down a limb
        if part.kind not in ("arm", "leg") or pi not in share:
            continue
        R, N = part.grid.shape
        rare = share[pi] <= 0.12
        acc = np.zeros((R, N))
        acc_label = np.zeros((R, N), dtype=np.int64)
        for i in range(R):
            for kk in range(N):
                g = part.grid[i, kk]
                if g not in fracs:
                    continue
                far = np.linalg.norm(centers - centers[glabel[g]], axis=1) >= 0.22
                f = np.where(rare & far, fracs[g], 0.0)
                acc[i, kk] = f.sum()
                acc_label[i, kk] = int(np.argmax(f))
        if opts.get("debug") and part.kind == "leg":
            print("LOWPOLY   stripe? %s | %s" % (part.name, " | ".join(
                " ".join("%2d" % int(100 * acc[i, kk]) for kk in range(N)) for i in range(R))))
        for kk in range(N):
            run = []
            for i in range(R + 1):
                if i < R and acc[i, kk] >= opts["stripe"]:
                    run.append(i)
                    continue
                if len(run) >= opts["stripe_run"]:
                    c = int(np.argmax(np.bincount(acc_label[run, kk], minlength=k)))
                    where = []
                    for q in run:       # where across the quad the stripe sits (0..1 between its two ring vertices)
                        lab = labels[part.grid[q, kk]]
                        far = np.linalg.norm(centers - centers[glabel[part.grid[q, kk]]], axis=1) >= 0.22
                        hit = np.array([l >= 0 and rare[l] and far[l] for l in lab])
                        us = np.array([RAY_U[r // len(RAY_U)] for r in range(len(lab))])
                        where.append(float(us[hit].mean()) if hit.any() else 0.5)
                    stripes.append(dict(part=pi, sector=kk, rows=list(run), where=where, color=centers[c].copy()))
                run = []
    for _ in range(opts["region_passes"]):      # weak single-quad strays join their neighbours
        new = glabel.copy()
        for part in parts:
            R, N = part.grid.shape
            for i in range(R):
                for kk in range(N):
                    g = part.grid[i, kk]
                    if strength[g] >= 0.6:
                        continue
                    ns = [part.grid[i, (kk - 1) % N], part.grid[i, (kk + 1) % N]]
                    if i > 0:
                        ns.append(part.grid[i - 1, kk])
                    if i < R - 1:
                        ns.append(part.grid[i + 1, kk])
                    votes = np.bincount(glabel[ns], minlength=k)
                    if votes[glabel[g]] == 0 and votes.max() >= 3:
                        new[g] = int(np.argmax(votes))
        glabel = new
    for _ in range(2):
        new = glabel.copy()
        for part in parts:
            if part.cap == "flat":
                continue
            R, N = part.grid.shape
            for i in range(R):
                for kk in range(N):
                    g = part.grid[i, kk]
                    ns = [part.grid[i, (kk - 1) % N], part.grid[i, (kk + 1) % N]]
                    if i > 0:
                        ns.append(part.grid[i - 1, kk])
                    if i < R - 1:
                        ns.append(part.grid[i + 1, kk])
                    votes = np.bincount(glabel[ns], minlength=k)
                    top = int(np.argmax(votes))
                    if (top != glabel[g] and votes[glabel[g]] <= 1 and votes[top] >= 2
                            and np.linalg.norm(centers[top] - centers[glabel[g]]) < opts["shade_join"]):
                        new[g] = top
        glabel = new
    for part in parts:              # lone quads of an odd colour on the named part kinds are dropped
        if part.kind not in opts["despeckle"]:
            continue
        R, N = part.grid.shape
        new = glabel.copy()
        for i in range(R):
            for kk in range(N):
                g = part.grid[i, kk]
                ns = [part.grid[i, (kk - 1) % N], part.grid[i, (kk + 1) % N]]
                if i > 0:
                    ns.append(part.grid[i - 1, kk])
                if i < R - 1:
                    ns.append(part.grid[i + 1, kk])
                votes = np.bincount(glabel[ns], minlength=k)
                if votes[glabel[g]] == 0:
                    new[g] = int(np.argmax(votes))
        glabel = new
    for part in parts:
        if part.kind not in ("arm", "leg", "lobe"):
            continue
        R, N = part.grid.shape
        counts = [np.bincount(glabel[part.grid[i]], minlength=k) for i in range(R)]
        major = [int(np.argmax(c)) for c in counts]
        for i in range(R):
            if counts[i][major[i]] < 0.6 * N:
                continue
            for kk in range(N):
                g = part.grid[i, kk]
                lab = glabel[g]
                if lab != major[i] and ((i > 0 and lab == major[i - 1]) or (i < R - 1 and lab == major[i + 1])):
                    glabel[g] = major[i]
    return centers[glabel], centers, stripes, labels


def fade_colors(md, parts, labels, styled, names):
    """Per-vertex colours for parts that should fade from one colour into the next instead of changing in
    flat blocks (a glow creeping up a dark head, a dip-dyed coat).

    Each ring vertex takes the palette colours seen around it on the stock model, weighted by closeness;
    the renderer then blends between vertices. Only palette colours are mixed, so the result stays clean.
    """
    out = {}
    nu = len(RAY_U)
    for part in parts:
        if part.kind not in names and part.name not in names:
            continue
        R, N = part.grid.shape
        for j in range(R + 1):
            for k in range(N):
                acc, wsum = np.zeros(3), 0.0
                for i, kk, u0, v0 in ((j, k, 0.0, 0.0), (j, (k - 1) % N, 1.0, 0.0),
                                      (j - 1, k, 0.0, 1.0), (j - 1, (k - 1) % N, 1.0, 1.0)):
                    if i < 0 or i >= R:
                        continue
                    lab = labels[part.grid[i, kk]]
                    for r, c in enumerate(lab):
                        if c < 0:
                            continue
                        w = (1.0 - abs(RAY_U[r // nu] - u0)) * (1.0 - abs(RAY_U[r % nu] - v0))
                        acc += w * styled[c]
                        wsum += w
                if wsum > 0:
                    out[part.ring_ids[j][k]] = acc / wsum
        ring_verts = {v for ring in part.ring_ids for v in ring}
        for g, _n in part.cap_groups:           # the pole of each cap: what the cap as a whole shows
            lab = labels[g][labels[g] >= 0]
            if len(lab) == 0:
                continue
            col = np.mean([styled[c] for c in lab], axis=0)
            for t in md.groups[g]["tris"]:
                for v in md.tris[t]:
                    if v not in ring_verts:
                        out[v] = col
    return out


def add_stripes(md, parts, stripes, H, half=0.16):
    """Thin raised strips along a limb where the stock has piping too narrow for a whole quad."""
    V = md.verts
    lift = H / 420.0
    for sp in stripes:
        part = parts[sp["part"]]
        N = part.sides
        k0, k1 = sp["sector"], (sp["sector"] + 1) % N
        rows = sp["rows"]
        bounds = list(range(rows[0], rows[-1] + 2))          # ring indexes the strip passes
        g = md.add_group(sp["part"], "stripe")
        prev = None
        for j in bounds:
            near = [sp["where"][rows.index(r)] for r in (j - 1, j) if r in rows]
            sm = min(1.0 - half - 0.03, max(half + 0.03, float(np.mean(near))))
            a, b = V[part.ring_ids[j][k0]], V[part.ring_ids[j][k1]]
            centre = part.centres[part.ring_station[j]]
            na, nb = md.normal[part.ring_ids[j][k0]], md.normal[part.ring_ids[j][k1]]
            pair = []
            for q in (sm - half, sm + half):
                pt = (1.0 - q) * a + q * b
                pair.append(md.add_vert(pt + unit(pt - centre) * lift, sp["part"], unit((1.0 - q) * na + q * nb)))
            if prev is not None:
                md.add_tri(prev[0], prev[1], pair[1], g)
                md.add_tri(prev[0], pair[1], pair[0], g)
            prev = pair
        md.fixed_color[g] = sp["color"]


# ----------------------------------------------------------------------------- decals
def add_decals(md, part, part_i, src, S, bvh_part, group_color, count, H, opts, log):
    """Small strongly contrasting patches of the stock part become floating diamonds."""
    if (count <= 0 and not part.features) or part.idx is None or len(part.idx) == 0:
        return []
    V = np.array(md.verts)
    tri_ids = [i for g in range(len(md.groups)) if md.groups[g]["part"] == part_i for i in md.groups[g]["tris"]
               if i < md.n_base_tris]
    loft = BVHTree.FromPolygons([Vector(p) for p in V], [md.tris[i] for i in tri_ids], all_triangles=True)
    P = S["P"][part.idx]
    C = S["C"][part.idx]
    W = S["w"][part.idx]
    # outward direction of every sample: away from the chain
    t, x, y = part.chain.project(P)
    out = np.zeros_like(P)
    under = np.zeros_like(C)
    for i in range(len(P)):
        _c0, _T, X, Y = part.chain.frame_at(t[i])
        out[i] = unit(x[i] * X + y[i] * Y)
        _loc, _n, idx, _d = loft.find_nearest(Vector(P[i]))
        under[i] = group_color[md.tri_group[tri_ids[idx]]] if idx is not None else C[i]
    sal = np.linalg.norm(C - under, axis=1)
    # separate little pieces of the stock model that lie on this part (a moustache, eyeballs, brows) are
    # features in their own right: each becomes one mark of its own size and colour
    feat_local = []
    taken = np.zeros(len(P), dtype=bool)
    for f in part.features:
        loc = np.nonzero(np.isin(part.idx, f))[0]
        if len(loc) >= 4:
            feat_local.append(loc)
            taken[loc] = True
    cand = np.nonzero((sal > opts["decal_contrast"]) & ~taken)[0]
    keep = []
    nrm = src.normal[S["tri"][part.idx]]
    for i in cand:      # must be visible: nothing in front of it along its own normal, or seen from outside
        loc, _n, idx, _d = bvh_part.ray_cast(Vector(P[i] + nrm[i] * 0.002 * H), Vector(nrm[i]), 0.06 * H)
        if idx is None:
            keep.append(i)
            continue
        o = Vector(P[i] + out[i] * 0.12 * H)
        loc, _n, idx, _d = bvh_part.ray_cast(o, Vector(-out[i]), 0.3 * H)
        if idx is not None and (np.array(loc) - P[i]).dot(np.array(loc) - P[i]) < (H / 150.0) ** 2:
            keep.append(i)
    if len(keep) < 4 and not feat_local:
        return []
    keep = np.array(keep, dtype=np.int64)
    if len(keep) >= 4:
        kc, klab = kmeans(C[keep], W[keep], min(4, len(keep)))
    else:
        kc, klab = np.zeros((0, 3)), np.zeros(0, dtype=np.int64)
    cell = H / 170.0
    blobs = []
    for c in range(len(kc)):
        ids = keep[klab == c]
        if len(ids) == 0:
            continue
        keys = np.floor(P[ids] / cell).astype(np.int64)
        table = {}
        for n, kxyz in enumerate(map(tuple, keys)):
            table.setdefault(kxyz, []).append(n)
        seen = set()
        for start in table:
            if start in seen:
                continue
            stack = [start]
            seen.add(start)
            members = []
            while stack:
                cur = stack.pop()
                members.extend(table[cur])
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        for dz in (-1, 0, 1):
                            nb = (cur[0] + dx, cur[1] + dy, cur[2] + dz)
                            if nb in table and nb not in seen:
                                seen.add(nb)
                                stack.append(nb)
            m = ids[members]
            a = float(W[m].sum())
            if a < (H / 300.0) ** 2 or a > (H / 14.0) ** 2 or len(m) < 4:
                continue
            # contrast decides; size only matters up to "big enough to be seen"
            blobs.append((float(sal[m].mean()) * min(1.0, a / (H / 150.0) ** 2) ** 0.5, m))
    blobs.sort(key=lambda b: -b[0])
    if opts.get("debug"):
        for score, m in blobs[:count + 6]:
            cc = (C[m] * W[m][:, None]).sum(axis=0) / W[m].sum()
            pc = P[m].mean(axis=0)
            log("  blob %-8s score %.4f area %.5f at (%.3f %.3f %.3f) colour (%.2f %.2f %.2f)" % (
                part.name, score, W[m].sum(), pc[0], pc[1], pc[2], cc[0], cc[1], cc[2]))
    made = []
    placed = []                 # dict(c, r, desc, twin, halo)
    lift = H / 420.0
    mirror = np.array((-1.0, 1.0, 1.0))
    lum = np.array((0.2126, 0.7152, 0.0722))
    face = part.kind == "head"  # faces are read from far away: features get a generous minimum size

    def describe(m):
        w = W[m][:, None]
        c0 = (P[m] * w).sum(axis=0) / w.sum()
        bc = (C[m] * w).sum(axis=0) / w.sum()
        n = unit((out[m] * w).sum(axis=0))
        rel = P[m] - c0
        rel = rel - np.outer(rel @ n, n)
        _vals, vecs = np.linalg.eigh((rel * w).T @ rel / w.sum())
        u = vecs[:, 2]
        if u[0] * c0[0] < 0:        # major axis points away from the centre line
            u = -u
        v = np.cross(n, u)
        ra = float(np.percentile(np.abs(rel @ u), 92))
        rb = float(np.percentile(np.abs(rel @ v), 92))
        # a blob that covers little of its own outline and is not elongated is made of thin strokes: a cross
        cross = None
        fill = float(W[m].sum()) / max(1e-12, math.pi * ra * rb)
        if ra < 1.4 * rb and fill < 0.45 and len(m) >= 12:
            x, y = rel @ u, rel @ v
            best = (-1.0, 0.0)
            for deg in range(0, 90, 5):
                ca, sa = math.cos(math.radians(deg)), math.sin(math.radians(deg))
                px, py = x * ca + y * sa, -x * sa + y * ca
                near = float(((np.abs(px) < 0.3 * ra) | (np.abs(py) < 0.3 * ra)).mean())
                if near > best[0]:
                    best = (near, deg)
            if best[0] > 0.8:
                cross = math.radians(best[1])
        ha = max(H / (95.0 if face else 160.0), opts["decal_grow"] * ra)
        hb = max(H / (150.0 if face else 220.0), opts["decal_grow"] * rb)
        return dict(c=c0, col=bc, n=n, u=u, v=v, ha=min(ha, H / 45.0), hb=min(hb, H / 45.0), ra=ra, rb=rb,
                    cross=cross, fill=fill, under=(under[m] * w).sum(axis=0) / w.sum())

    def outline(d, scale):
        ha, hb = d["ha"] * scale, d["hb"] * scale
        if ha >= 1.4 * hb:          # long features (eyes, mouths) are almonds, the rest diamonds
            return [(ha, 0.0), (0.42 * ha, hb), (-0.42 * ha, hb), (-ha, 0.0), (-0.42 * ha, -hb), (0.42 * ha, -hb)]
        return [(ha, 0.0), (0.0, hb), (-ha, 0.0), (0.0, -hb)]

    def place(d, pts2d, fan, color):
        """Wrap a flat outline onto the body: every corner sits above the nearest point of the surface and
        is lit like the body there, so it reads as paint and not as a plate. Returns (vertex ids, normals),
        or None where the surface is too uneven for a flat shape to sit on it."""
        pos, nrms = [], []
        loc, _n, idx, _d = loft.find_nearest(Vector(d["c"]))
        n0 = surface_normal(md, tri_ids[idx], np.array(loc)) if idx is not None else d["n"]
        c0 = np.array(loc) if idx is not None else d["c"]
        for x, y in pts2d:
            q = d["c"] + x * d["u"] + y * d["v"]
            loc, _n, idx, _d = loft.find_nearest(Vector(q))
            if idx is None:
                nrm, base = d["n"], q
            else:
                nrm, base = surface_normal(md, tri_ids[idx], np.array(loc)), np.array(loc)
            if float(nrm @ n0) < 0.75:
                # this corner would fold onto a ledge or an overhang (the underside of a bust, a collar):
                # keep it in the plane of the feature's centre and light it like the centre
                off = x * d["u"] + y * d["v"]
                nrm, base = n0, c0 + off - n0 * float(off @ n0)
            pos.append(base + nrm * lift)
            nrms.append(nrm)
        if min(float(q @ n0) for q in nrms) < 0.9:
            nrms = [n0] * len(nrms)     # on a sharply curving spot, light the whole mark evenly
        if fan:
            n = len(pos) - 1
            tris = [(0, 1 + i, 1 + (i + 1) % n) for i in range(n)]
        else:                       # independent quads
            tris = []
            for i in range(0, len(pos), 4):
                tris += [(i, i + 1, i + 2), (i, i + 2, i + 3)]
        # the body is faceted: between two corners a ridge can poke through. Raise the whole shape until
        # the middle of every triangle and edge clears the surface.
        need = 0.0
        for a2, b2, c2 in tris:
            for sp in ((pos[a2] + pos[b2] + pos[c2]) / 3.0, 0.5 * (pos[b2] + pos[c2])):
                loc, _n, idx, _d = loft.find_nearest(Vector(sp))
                if idx is None:
                    continue
                nrm = surface_normal(md, tri_ids[idx], np.array(loc))
                need = max(need, 0.5 * lift - float((sp - np.array(loc)) @ nrm))
        if need > 2.0 * lift:
            if not d.get("force"):
                return None         # it would have to stand off like a fin
            need = min(need, 5.0 * lift)
        ids = [md.add_vert(q + nrm * need, part_i, nrm) for q, nrm in zip(pos, nrms)]
        g = md.add_group(part_i, "decal")
        for a2, b2, c2 in tris:
            md.add_tri(ids[a2], ids[b2], ids[c2], g)
        md.fixed_color[g] = color
        return ids, nrms

    def emit(d, scale=1.0, color=None):
        color = d["col"] if color is None else color
        if d.get("cross") is not None and scale == 1.0:
            L, wd = 1.15 * max(d["ha"], d["hb"]), 0.26 * max(d["ha"], d["hb"])
            pts = []
            for ang in (d["cross"], d["cross"] + math.pi / 2.0):
                ca, sa = math.cos(ang), math.sin(ang)
                for x, y in ((L, -wd), (L, wd), (-L, wd), (-L, -wd)):
                    pts.append((x * ca - y * sa, x * sa + y * ca))
            return place(d, pts, False, color)
        return place(d, [(0.0, 0.0)] + outline(d, scale), True, color)

    def commit(d, twin):
        handle = emit(d)
        if handle is None:
            return False
        placed.append(dict(c=d["c"], r=d["ha"], desc=d, twin=twin, halo=False, handle=handle))
        record(d)
        return True

    def raise_by(handle, amount):
        for i, nrm in zip(*handle):
            md.verts[i] = md.verts[i] + nrm * amount

    def record(d):
        made.append(dict(center=[round(float(q), 3) for q in d["c"]], half=[round(d["ha"], 3), round(d["hb"], 3)],
                         color=[round(float(q), 3) for q in d["col"]]))

    def flipped(d):
        return dict(d, c=d["c"] * mirror, n=d["n"] * mirror, u=d["u"] * mirror, v=-(d["v"] * mirror))

    feats = []
    for loc in feat_local:
        d = describe(loc)
        d["cross"] = None
        d["force"] = True
        d["ha"] = min(H / 20.0, max(H / 300.0, 1.15 * d["ra"]))
        d["hb"] = min(H / 20.0, max(H / 400.0, 1.15 * d["rb"]))
        _loc, _n, idx, dist = loft.find_nearest(Vector(d["c"]))
        if opts.get("debug"):
            log("  feature on %s at (%.3f %.3f %.3f) half %.3f x %.3f colour (%.2f %.2f %.2f), %.3f from the surface" % (
                part.name, d["c"][0], d["c"][1], d["c"][2], d["ha"], d["hb"], d["col"][0], d["col"][1], d["col"][2],
                dist if idx is not None else -1.0))
        if idx is None or dist > 0.03 * H:
            continue                # it is not actually sitting on this part
        feats.append(d)
    done = [False] * len(feats)
    for i, d in enumerate(feats):
        if done[i]:
            continue
        done[i] = True
        if part.symmetric and abs(d["c"][0]) < max(H / 200.0, 0.3 * d["ha"]):     # spans the centre line
            d = dict(d)
            d["c"] = d["c"] * np.array((0.0, 1.0, 1.0))
            d["n"] = unit(d["n"] * np.array((0.0, 1.0, 1.0)))
            d["u"] = np.array((1.0, 0.0, 0.0))
            d["v"] = np.cross(d["n"], d["u"])
            commit(d, None)
            continue
        twin = None
        if part.symmetric:
            for j in range(i + 1, len(feats)):
                e = feats[j]
                if (not done[j] and np.linalg.norm(e["c"] * mirror - d["c"]) < H / 60.0
                        and np.linalg.norm(e["col"] - d["col"]) < 0.25):
                    twin = j
                    break
        if twin is None:
            commit(d, None)
            continue
        done[twin] = True
        e = feats[twin]
        d = dict(d)
        d["c"] = 0.5 * (d["c"] + e["c"] * mirror)
        d["col"] = 0.5 * (d["col"] + e["col"])
        other = flipped(d)
        commit(d, other)
        commit(other, d)
    if feats:
        log("part %-8s features: %d separate piece(s) drawn as marks" % (part.name, len(made)))
    descs = [describe(m) for _score, m in blobs]
    used = [False] * len(descs)
    for i, d in enumerate(descs):
        if used[i]:
            continue
        used[i] = True
        hit = [q for q in placed if np.linalg.norm(d["c"] - q["c"]) < q["r"] + H / 150.0]
        if hit:
            # a second colour on top of a feature already placed: on a face that is a rim or glow around
            # it (the amber around a glowing eye, the dark line around a pale one) - draw it as a halo
            q = hit[0]
            if (face and not q["halo"] and q["desc"].get("cross") is None and not q["desc"].get("force")
                    and np.linalg.norm(d["col"] - q["desc"]["col"]) >= 0.2):
                for e in [q] + [w for w in placed if w["desc"] is q["twin"]]:
                    e["halo"] = True
                    raise_by(e["handle"], 0.8 * lift)       # the feature floats above its own rim
                    emit(e["desc"], scale=1.35, color=d["col"])
            continue
        if len(made) >= count:
            continue
        if not face and float(d["col"] @ lum) <= float(d["under"] @ lum):
            continue                # on the body only highlights are features; dark patches are regions
        if not face and opts["small_marks"] and (d["ra"] > 1.8 * d["rb"] or d["fill"] < 0.45
                                                 or d["ra"] > H / 70.0):
            continue                # ...and only small compact ones (buttons, badges), not scraps of cord or strap
        sliver = False
        for q in P[blobs[i][1]][:: max(1, len(blobs[i][1]) // 12)]:
            for _loc, _n, idx, _d in loft.find_nearest_range(Vector(q), H / 70.0):
                if np.linalg.norm(group_color[md.tri_group[tri_ids[idx]]] - d["col"]) < 0.3:
                    sliver = True
                    break
            if sliver:
                break
        if sliver:
            continue
        loc, _n, idx, _d = loft.find_nearest(Vector(d["c"]))
        if idx is not None and float(surface_normal(md, tri_ids[idx], np.array(loc)) @ d["n"]) < 0.6:
            continue                # the stock surface faces another way here (an ear, a fold): no flat mark
        twin = None
        if part.symmetric and abs(d["c"][0]) > H / 200.0:
            for j in range(i + 1, len(descs)):
                e = descs[j]
                if (not used[j] and np.linalg.norm(e["c"] * mirror - d["c"]) < H / 60.0
                        and np.linalg.norm(e["col"] - d["col"]) < 0.25):
                    twin = j
                    break
        if twin is not None and abs(d["c"][0]) < 1.3 * d["ha"]:
            # the two halves touch across the centre line: one feature (a mouth, a brow), not a pair
            used[twin] = True
            e = descs[twin]
            d = dict(d)
            d["c"] = 0.5 * (d["c"] + e["c"] * mirror) * np.array((0.0, 1.0, 1.0))
            d["col"] = 0.5 * (d["col"] + e["col"])
            d["n"] = unit(d["n"] * np.array((0.0, 1.0, 1.0)))
            d["u"] = np.array((1.0, 0.0, 0.0))
            d["v"] = np.cross(d["n"], d["u"])
            d["ha"] = min(H / 45.0, abs(descs[i]["c"][0]) + max(d["ra"], H / 300.0))
            d["hb"] = max(H / 260.0, 1.2 * min(d["ra"], d["rb"]))
            commit(d, None)
        elif twin is not None:      # a left/right pair: make the two exact mirror images
            used[twin] = True
            e = descs[twin]
            d = dict(d)
            d["c"] = 0.5 * (d["c"] + e["c"] * mirror)
            d["col"] = 0.5 * (d["col"] + e["col"])
            other = flipped(d)
            commit(d, other)
            commit(other, d)
        else:
            if part.symmetric and abs(d["c"][0]) <= H / 200.0:      # on the centre line: keep it level and centred
                d = dict(d)
                d["c"] = d["c"] * np.array((0.0, 1.0, 1.0))
                d["n"] = unit(d["n"] * np.array((0.0, 1.0, 1.0)))
                if abs(d["u"][0]) >= abs(d["v"][0]):
                    d["u"] = np.array((1.0, 0.0, 0.0))
                    d["v"] = np.cross(d["n"], d["u"])
                else:
                    d["v"] = np.array((1.0, 0.0, 0.0))
                    d["u"] = np.cross(d["v"], d["n"])
            commit(d, None)
    log("part %-8s decals: %d of %d candidate blobs" % (part.name, len(made), len(blobs)))
    return made


def add_ribbons(md, part, part_i, src, S, bvh_part, group_color, count, H, opts, log):
    """Long thin things lying on a part (a cross strap, a cord, the piping round a cape) become ribbons:
    narrow strips of quads following them over the surface.

    The part is unrolled like a label off a tin (distance along its chain, distance round it). In that flat
    picture a strap is a long narrow band: its long axis is cut into short pieces, each piece gets a centre
    and a width, and the strip is laid back onto the surface.
    """
    if count <= 0 or part.idx is None or len(part.idx) == 0:
        return 0
    V = np.array(md.verts)
    tri_ids = [i for g in range(len(md.groups)) if md.groups[g]["part"] == part_i for i in md.groups[g]["tris"]
               if i < md.n_base_tris]
    if not tri_ids:
        return 0
    loft = BVHTree.FromPolygons([Vector(q) for q in V], [md.tris[i] for i in tri_ids], all_triangles=True)
    P, C, W = S["P"][part.idx], S["C"][part.idx], S["w"][part.idx]
    t, x, y = part.chain.project(P)
    rad, phi = np.hypot(x, y), np.arctan2(y, x)
    under = np.zeros_like(C)
    for i in range(len(P)):
        _loc, _n, idx, _d = loft.find_nearest(Vector(P[i]))
        under[i] = group_color[md.tri_group[tri_ids[idx]]] if idx is not None else C[i]
    sal = np.linalg.norm(C - under, axis=1)
    # Candidates are the separate pieces (islands) of the stock surface lying on this part: a strap, a cord and
    # a belt are modelled as their own meshes. The biggest island is the garment itself. A strap that runs
    # round the body is cut into its front and its back half, each of which is one band.
    t_lo, t_hi = float(part.t[part.ring_station[0]]), float(part.t[part.ring_station[-1]])
    isl = src.island[S["tri"][part.idx]]
    ids, inv = np.unique(isl, return_inverse=True)
    a_by = np.bincount(inv, weights=W)
    main = int(np.argmax(a_by))
    front = x > 0.0                     # the frame's first axis points to the front of an upright part
    lum = np.array((0.2126, 0.7152, 0.0722))
    bands = []
    for k in range(len(ids)):
        if k == main or a_by[k] < (H / 45.0) ** 2 or a_by[k] > 0.35 * a_by.sum():
            continue
        whole = np.nonzero(inv == k)[0]
        if float((sal[whole] * W[whole]).sum() / W[whole].sum()) < opts["ribbon_contrast"]:
            continue                    # same colour as what the part already shows there
        ww = W[whole][:, None]
        if float(((C[whole] - under[whole]) * ww).sum(axis=0) @ lum) / float(ww.sum()) < -0.03:
            continue                    # clearly darker than its background: a shadow band or a backing, not kit
        for side in (True, False):
            m = whole[front[whole] == side]
            if len(m) < 20 or W[m].sum() < 0.3 * (H / 45.0) ** 2:
                continue
            w = W[m]
            R = float((rad[m] * w).sum() / w.sum())
            phi0 = math.atan2(float((np.sin(phi[m]) * w).sum()), float((np.cos(phi[m]) * w).sum()))
            arc = ((phi[m] - phi0 + math.pi) % (2.0 * math.pi) - math.pi) * R
            pts = np.stack((t[m], arc), axis=1)
            mu = (pts * w[:, None]).sum(axis=0) / w.sum()
            _v, vecs = np.linalg.eigh(((pts - mu) * w[:, None]).T @ (pts - mu) / w.sum())
            e0, e1 = vecs[:, 1], vecs[:, 0]
            a, b2 = (pts - mu) @ e0, (pts - mu) @ e1
            lo, hi = (float(q) for q in np.percentile(a, (2, 98)))
            width = 2.0 * float(np.percentile(np.abs(b2 - np.median(b2)), 85))
            if hi - lo < H / 14.0 or hi - lo < 1.8 * width or width > H / 12.0:
                continue
            if not (t_lo <= mu[0] <= t_hi):
                continue                # it lies on a cap of the part
            if part.ribbon_zmax is not None and float((P[m][:, 2] * w).sum() / w.sum()) > part.ribbon_zmax:
                continue                # collar and neck pieces are not straps
            bands.append(dict(score=(hi - lo) * float(sal[m].mean()), m=m, R=R, phi0=phi0, mu=mu, e0=e0, e1=e1,
                              a=a, b=b2, lo=lo, hi=hi, col=(C[m] * w[:, None]).sum(axis=0) / w.sum()))
    bands.sort(key=lambda q: -q["score"])
    if opts.get("debug"):
        for q in bands:
            pc = P[q["m"]].mean(axis=0)
            log("  band on %s at (%.2f %.2f %.2f) length %.2f colour (%.2f %.2f %.2f) score %.3f" % (
                part.name, pc[0], pc[1], pc[2], q["hi"] - q["lo"], q["col"][0], q["col"][1], q["col"][2], q["score"]))
    lift = H / 420.0
    made = 0
    for band in bands[:count]:
        def lay(aa, bb):
            q = band["mu"] + aa * band["e0"] + bb * band["e1"]
            tt = float(q[0])
            if tt < t_lo or tt > t_hi:
                return None
            c0, _T, X, Y = part.chain.frame_at(tt)
            ang = band["phi0"] + float(q[1]) / band["R"]
            d = math.cos(ang) * X + math.sin(ang) * Y
            reach = 3.0 * band["R"] + 0.05 * H
            loc, _n, idx, _d = loft.ray_cast(Vector(c0 + d * reach), Vector(-d), reach)
            if idx is None:
                return None
            nn = surface_normal(md, tri_ids[idx], np.array(loc))
            return np.array(loc) + nn * lift, nn

        n = max(2, int(math.ceil((band["hi"] - band["lo"]) / (H / 40.0))))
        edges = np.linspace(band["lo"], band["hi"], n + 1)
        wm = W[band["m"]]
        centre, half = [None] * n, [None] * n
        for i in range(n):
            sel = (band["a"] >= edges[i]) & (band["a"] <= edges[i + 1])
            if wm[sel].sum() < 0.15 * wm.sum() / n:
                continue
            centre[i] = float(np.median(band["b"][sel]))
            half[i] = min(H / 50.0, max(H / 300.0, 1.3 * float(np.percentile(np.abs(band["b"][sel] - centre[i]), 80))))
        known = [i for i in range(n) if centre[i] is not None]
        for _sm in range(2):            # a strap runs straight: calm the centre line and the width
            for q in range(1, len(known) - 1):
                i0, i1, i2 = known[q - 1], known[q], known[q + 1]
                centre[i1] = 0.25 * centre[i0] + 0.5 * centre[i1] + 0.25 * centre[i2]
                half[i1] = 0.25 * half[i0] + 0.5 * half[i1] + 0.25 * half[i2]
        # runs of consecutive cuts, each cut a pair of points on the surface
        runs, cur = [], []
        for j in range(n + 1):
            near = [i for i in (j - 1, j) if 0 <= i < n and centre[i] is not None]
            pair = None
            if near:
                cb = float(np.mean([centre[i] for i in near]))
                hw = float(np.mean([half[i] for i in near]))
                left, right = lay(edges[j], cb - hw), lay(edges[j], cb + hw)
                # both edges must lie on the same even stretch of surface: across a crease (the fold above a belt,
                # the edge of a pouch) a strip twists into shards, so it ends there
                if left is not None and right is not None and float(left[1] @ right[1]) >= 0.7:
                    pair = [left[0], right[0], left[1], right[1]]
            if pair is not None and cur and float((cur[-1][2] + cur[-1][3]) @ (pair[2] + pair[3])) < 4.0 * 0.6:
                if len(cur) >= 2:
                    runs.append(cur)
                cur = []
            if pair is None or (cur and (j - 1) not in near):
                if len(cur) >= 2:
                    runs.append(cur)
                cur = []
            if pair is not None:
                cur.append(pair)
        if len(cur) >= 2:
            runs.append(cur)
        g = None
        for run in runs:
            # the body is faceted and bulges between two cuts: raise each cut until the strip clears it
            need = [0.0] * len(run)
            for q in range(len(run) - 1):
                a2, b2 = run[q], run[q + 1]
                for sp in (0.25 * (a2[0] + a2[1] + b2[0] + b2[1]), 0.5 * (a2[0] + b2[0]), 0.5 * (a2[1] + b2[1])):
                    loc, _n, idx, _d = loft.find_nearest(Vector(sp))
                    if idx is None:
                        continue
                    nn = surface_normal(md, tri_ids[idx], np.array(loc))
                    miss = min(4.0 * lift, max(0.0, 0.5 * lift - float((sp - np.array(loc)) @ nn)))
                    need[q] = max(need[q], miss)
                    need[q + 1] = max(need[q + 1], miss)
            # no sawtooth: a cut is raised at least as much as its neighbours
            need = [max(need[max(0, q - 1):q + 2]) for q in range(len(need))]
            ids = []
            for q, pr in enumerate(run):
                if need[q] > 2.5 * lift:
                    ids.append(None)        # a ledge (a belt, a pouch): the strip stops here instead of rearing up
                    continue
                ids.append((md.add_vert(pr[0] + pr[2] * need[q], part_i, pr[2]),
                            md.add_vert(pr[1] + pr[3] * need[q], part_i, pr[3])))
            if g is None:
                g = md.add_group(part_i, "ribbon")
                md.fixed_color[g] = band["col"]
            for q in range(len(ids) - 1):
                if ids[q] is None or ids[q + 1] is None:
                    continue
                quad = (ids[q][0], ids[q][1], ids[q + 1][1], ids[q + 1][0])
                nq = np.cross(md.verts[quad[1]] - md.verts[quad[0]], md.verts[quad[2]] - md.verts[quad[0]])
                if nq.dot(md.normal[quad[0]]) < 0:
                    quad = (quad[1], quad[0], quad[3], quad[2])
                md.add_tri(quad[0], quad[1], quad[2], g)
                md.add_tri(quad[0], quad[2], quad[3], g)
        if g is not None:
            made += 1
    log("part %-8s ribbons: %d of %d long thin bands" % (part.name, made, len(bands)))
    return made


def add_nose(md, part, part_i, S, H, group_color, log):
    """A small wedge where the stock face has a nose that the head outline rounded away.

    Looks along the centre line of the face for the spot where the stock surface stands furthest in front
    of the generated head. Nothing is added for flat or covered faces, or when the bump is too big to be a
    nose (a hat brim, a snout: those need their own treatment).
    """
    tri_ids = [i for g in range(len(md.groups)) if md.groups[g]["part"] == part_i for i in md.groups[g]["tris"]
               if i < md.n_base_tris]
    if not tri_ids:
        return False
    V = np.array(md.verts)
    loft = BVHTree.FromPolygons([Vector(q) for q in V], [md.tris[i] for i in tri_ids], all_triangles=True)
    front = Vector((0.0, 1.0, 0.0))     # looking at the face from in front: travelling towards +y

    def surface(x, z):
        loc, _n, idx, _d = loft.ray_cast(Vector((x, -0.4 * H + V[:, 1].mean(), z)), front, 1.0 * H)
        return (np.array(loc), tri_ids[idx]) if idx is not None else (None, None)

    P = S["P"][part.idx]
    P = P[np.abs(P[:, 0]) < 0.008 * H]
    zs = np.array([V[i][2] for t in tri_ids for i in md.tris[t]])
    zlo, zhi = float(zs.min()), float(zs.max())
    P = P[(P[:, 2] > zlo + 0.15 * (zhi - zlo)) & (P[:, 2] < zlo + 0.65 * (zhi - zlo))]
    if len(P) < 30:
        return False
    prot = np.full(len(P), -1.0)
    for i, q in enumerate(P):
        loc, _t = surface(0.0, q[2])
        if loc is not None:
            prot[i] = loc[1] - q[1]
    if prot.max() <= 0:
        return False
    tip_z = float(P[int(np.argmax(prot))][2])
    near = prot[np.abs(P[:, 2] - tip_z) < 0.004 * H]
    height = float(np.percentile(near, 90))
    if height < 0.003 * H or height > 0.03 * H:
        log("nose: none (stock stands %.3f in front of the head outline)" % max(0.0, height))
        return False
    base = {}
    for name, x, z in (("bridge", 0.0, tip_z + 0.030 * H), ("under", 0.0, tip_z - 0.010 * H),
                       ("left", 0.011 * H, tip_z - 0.004 * H), ("right", -0.011 * H, tip_z - 0.004 * H),
                       ("mid", 0.0, tip_z)):
        loc, tri = surface(x, z)
        if loc is None:
            return False
        base[name] = (loc, tri)
    tip = base["mid"][0] + np.array((0.0, -0.9 * height, 0.0))
    ids = {k: md.add_vert(base[k][0], part_i, surface_normal(md, base[k][1], base[k][0]))
           for k in ("bridge", "under", "left", "right")}
    ids["tip"] = md.add_vert(tip, part_i, np.array((0.0, -1.0, 0.0)))
    md.nose = dict(ids=ids, base={k: base[k] for k in ("bridge", "under", "left", "right")})
    acc = np.zeros(3)
    for a, b, c in (("bridge", "left", "tip"), ("bridge", "tip", "right"), ("left", "under", "tip"),
                    ("tip", "under", "right")):
        ia, ib, ic = ids[a], ids[b], ids[c]
        n = np.cross(md.verts[ib] - md.verts[ia], md.verts[ic] - md.verts[ia])
        if n[1] > 0:                    # must face forward (-y)
            ib, ic = ic, ib
            n = -n
        acc += n
        cen = (md.verts[ia] + md.verts[ib] + md.verts[ic]) / 3.0
        _loc, _n, idx, _d = loft.find_nearest(Vector(cen))
        g = md.add_group(part_i, "decal")
        md.add_tri(ia, ib, ic, g)
        md.fixed_color[g] = group_color[md.tri_group[tri_ids[idx]]] if idx is not None else group_color[0]
    md.normal[ids["tip"]] = unit(acc)
    log("nose: wedge %.3f deep at height %.2f" % (height, tip_z))
    return True


# ----------------------------------------------------------------------------- parts
def _bone_head(arm, name):
    return np.array(arm.matrix_world @ arm.data.bones[name].head_local)


def _reach(P, origin, d):
    proj = (P - origin) @ d
    pos = proj[proj > 0]
    return float(np.percentile(pos, 99.7)) if len(pos) > 20 else 0.0


def _subtree(arm, name):
    out = set()
    stack = [arm.data.bones[name]]
    while stack:
        b = stack.pop()
        out.add(b.name)
        stack.extend(b.children)
    return out


def _skirt_hem(P, z_top, z_floor, H):
    """Height of the hem if the leg-owned surface below `z_top` is a skirt, else None.

    Trousers are two loops, one around each leg: on the centre line there is nothing in front or behind.
    A skirt or dress is one loop around both legs: the centre line has surface at the very front and the
    very back. Walks down in thin slabs for as long as that holds.
    """
    dz = H / 60.0
    hem, run, miss = None, 0, 0
    z = z_top
    while z - dz > z_floor:
        m = (P[:, 2] <= z) & (P[:, 2] > z - dz)
        ok = False
        if m.sum() >= 40:
            x, y = P[m, 0], P[m, 1]
            w = max(abs(float(np.percentile(x, 2))), abs(float(np.percentile(x, 98))))
            ylo, yhi = (float(q) for q in np.percentile(y, (2, 98)))
            band = np.abs(x) < 0.12 * w
            if band.sum() >= 6 and yhi > ylo:
                yb = y[band]
                ok = yb.min() < ylo + 0.25 * (yhi - ylo) and yb.max() > yhi - 0.25 * (yhi - ylo)
        if ok:
            run, miss, hem = run + 1, 0, z - dz
        else:
            miss += 1
            if miss > 1:
                break
        z -= dz
    return hem if run >= 4 else None


def _box_part(name, bone, idx, tri_idx, S, sides, opts, clamp=0.0):
    """A rigid box-section loft along the longest axis of a piece of surface."""
    if len(idx) < 30:
        return None
    P = S["P"][idx]
    w = S["w"][idx][:, None]
    c0 = (P * w).sum(axis=0) / w.sum()
    rel = P - c0
    _vals, vecs = np.linalg.eigh((rel * w).T @ rel / w.sum())
    axis = vecs[:, 2]
    lo, hi = np.percentile(rel @ axis, (0.3, 99.7))
    chain = Chain([c0 + axis * lo, c0 + axis * hi], ref=vecs[:, 1])
    # a small bit of kit made of thin scattered pieces (a ring of keys, handcuffs on a chain) cannot be traced
    # ring by ring without turning into shards: it gets a plain tapered box
    small = (not opts["prop_per_bone"]) and float(w.sum()) < 0.03 * opts["height"] ** 2
    return Part(name, "prop", chain, sides.get("prop", 4), offset=0.5, cap="flat", pct=96.0, rigid_bone=bone,
                idx=idx, tri_idx=tri_idx, weight=opts["weights"].get("prop", 1.0),
                smooth=8 if small else opts["prop_smooth"], clamp=1.3 if small else clamp,
                max_rings=3 if small else opts["max_rings"].get("prop", 99))


def _split_lobes(src, S, idx, tri_idx, name, H, sides, opts, log, core=None, anchor_z=None):
    """Sort the separate pieces (islands) of a part's surface. Returns (lobes, shell, hat, features).

    * the biggest island on the part's own bones (`core` marks those triangles) is the part itself: a
      skull, not the long braid that hangs off a hair bone below it;
    * a big island mostly outside it and off its axis is a lobe with its own tube (a bun, a braid);
    * an island mostly outside it but over its axis is worn: a helmet, a hat, a crown. Those are returned
      together as one hat, to be turned like on a lathe around the vertical axis (brim, band, dome);
    * islands of another material that lie on it are a shell (hair, a hood): open where there is none;
    * small one-sided islands of the same material lying on it are features (a moustache, eyeballs): they
      stay in the part's outline but are drawn as marks of their own, not smeared into its colour blocks;
    * anything else of the same material stays with the part.
    shell and hat are (sample indexes, triangle indexes) or None; features is a list of such pairs.
    """
    isl = src.island[tri_idx]
    area = src.area[tri_idx]
    ids, inv = np.unique(isl, return_inverse=True)
    a_by = np.bincount(inv, weights=area)
    if len(ids) < 2:
        return [], None, None, [], None
    score = a_by if core is None else np.bincount(inv, weights=area * core, minlength=len(ids))
    cz = (src.V[src.tris[tri_idx, 0], 2] + src.V[src.tris[tri_idx, 1], 2] + src.V[src.tris[tri_idx, 2], 2]) / 3.0
    if anchor_z is not None:
        # the part itself spans the height of its own joint (a skull reaches down to the head joint;
        # a helmet sitting on it, even a bigger one, does not)
        spans = np.array([cz[inv == k].min() <= anchor_z <= cz[inv == k].max() for k in range(len(ids))])
        if (score * spans).max() > 0:
            score = score * spans
    main = int(np.argmax(score))
    mats = src.mat[tri_idx]

    def material(mask):
        return src.mat_names[int(np.argmax(np.bincount(mats[mask], weights=area[mask])))]

    main_mat = material(inv == main)
    cent = (src.V[src.tris[tri_idx, 0]] + src.V[src.tris[tri_idx, 1]] + src.V[src.tris[tri_idx, 2]]) / 3.0
    lo, hi = cent[inv == main].min(axis=0), cent[inv == main].max(axis=0)
    mid = 0.5 * (lo + hi)
    grow = 0.10 * (hi - lo)
    s_isl = src.island[S["tri"][idx]]
    out = []
    shell_isl, hat_isl, rest, features, stray = [], [], [], [], []
    box = {}
    for k in range(len(ids)):
        if k == main:
            continue
        m = inv == k
        beyond = np.any((cent[m] < lo - grow) | (cent[m] > hi + grow), axis=1)
        share = float(area[m][beyond].sum()) / max(1e-12, float(area[m].sum()))
        ilo, ihi = cent[m].min(axis=0), cent[m].max(axis=0)
        box[k] = (ilo, ihi)
        on_axis = ilo[0] <= mid[0] <= ihi[0] and ilo[1] <= mid[1] <= ihi[1]
        sidx = idx[s_isl == ids[k]]
        # worn on top: it starts no lower than about the middle of the part (hair hangs lower, a collar sits
        # lower still) and it either sticks out of the part's box or rises above it
        upper = ilo[2] >= mid[2] - 0.1 * (hi[2] - lo[2])
        on_top = upper and (share >= 0.15 or ihi[2] > hi[2])
        if opts.get("debug") and a_by[k] >= 0.02 * a_by[main]:
            log("  island of %s: area %.3f (main %.3f) z %.2f..%.2f beyond %.2f on_axis %s on_top %s" % (
                name, a_by[k], a_by[main], ilo[2], ihi[2], share, on_axis, on_top))
        if on_axis and on_top and a_by[k] >= 0.04 * a_by[main] and opts["hats"]:
            hat_isl.append(k)
            continue
        if not (not on_axis and share >= 0.55 and a_by[k] >= 0.06 * a_by.sum() and len(sidx) >= 60):
            rest.append(k)
            continue
        P = S["P"][sidx]
        w = S["w"][sidx][:, None]
        c0 = (P * w).sum(axis=0) / w.sum()
        rel = P - c0
        centred = abs(c0[0]) < 0.02 * H
        if centred:                                     # keep a centred lobe symmetric: axis in the middle plane
            rel2 = rel[:, 1:]
            _v, vecs = np.linalg.eigh((rel2 * w).T @ rel2 / w.sum())
            axis = np.array((0.0, vecs[0, 1], vecs[1, 1]))
            ref = np.array((1.0, 0.0, 0.0))
        else:
            _v, vecs = np.linalg.eigh((rel * w).T @ rel / w.sum())
            axis, ref = vecs[:, 2], vecs[:, 1]
        if axis[2] < 0:
            axis = -axis
        a0, a1 = np.percentile(rel @ axis, (0.3, 99.7))
        chain = Chain([c0 + axis * a0, c0 + axis * a1], ref=ref)
        out.append(Part("%s_lobe%d" % (name, len(out) + 1), "lobe", chain, sides.get("lobe", 8), offset=0.5,
                        start_ext=True, end_ext=True, idx=sidx, tri_idx=tri_idx[m],
                        weight=opts["weights"].get("lobe", 1.0), max_rings=opts["max_rings"].get("lobe", 5)))
        log("lobe of %s: %.0f%% of its surface, centre (%.2f %.2f %.2f)" % (
            name, 100.0 * a_by[k] / a_by.sum(), c0[0], c0[1], c0[2]))
    hat = None
    if hat_isl:
        hlo = np.min([box[k][0] for k in hat_isl], axis=0)
        hhi = np.max([box[k][1] for k in hat_isl], axis=0)
        hg = 0.15 * (hhi - hlo)
        for k in list(rest):                # badges, bands, spikes that sit within the hat go with it
            c = 0.5 * (box[k][0] + box[k][1])
            if (np.all(c >= hlo - hg) and np.all(c <= hhi + hg) and c[2] >= hlo[2]
                    and box[k][0][2] >= mid[2] - 0.1 * (hi[2] - lo[2])):
                hat_isl.append(k)
                rest.remove(k)
        hm = np.isin(inv, hat_isl)
        hat = (idx[np.isin(s_isl, ids[hat_isl])], tri_idx[hm])
        log("hat on %s: %.0f%% of its surface" % (name, 100.0 * area[hm].sum() / a_by.sum()))
    for k in rest:
        # another material lying on the part, or anything that wraps right round it (a standing collar, a hood,
        # a cap of hair in the same material): a shell. Small one-sided bits (eyes, a moustache) stay.
        span = box[k][1] - box[k][0]
        wraps = (span[0] >= 0.8 * (hi[0] - lo[0]) and span[1] >= 0.8 * (hi[1] - lo[1])
                 and a_by[k] >= 0.08 * a_by[main])
        if material(inv == k) != main_mat or wraps:
            shell_isl.append(k)
            continue
        ext = np.sort(span)[::-1]
        c = 0.5 * (box[k][0] + box[k][1])
        if not (np.all(c >= lo - grow) and np.all(c <= hi + grow)):
            stray.append(k)         # a loose bit away from the part: it must not stretch the part towards it
            continue
        if (opts["features"] and 0.003 * a_by[main] <= a_by[k] <= 0.10 * a_by[main]
                and (ext[0] <= 0.03 * H or ext[2] <= 0.5 * ext[0])):
            fidx = idx[s_isl == ids[k]]
            if ext[0] >= 0.03 * H and ext[2] >= 0.012 * H and len(fidx) >= 40:
                # thick enough to stand off the face (a bushy moustache, a beard): a small solid of its own
                P = S["P"][fidx]
                w = S["w"][fidx][:, None]
                c0 = (P * w).sum(axis=0) / w.sum()
                if abs(c0[0]) < 0.02 * H and int(np.argmax(span)) == 0:
                    c0 = c0 * np.array((0.0, 1.0, 1.0))         # lies across the centre line: keep it level
                    axis, ref = np.array((1.0, 0.0, 0.0)), UP
                    a1 = float(np.percentile(np.abs((P - c0) @ axis), 99.5))
                    a0 = -a1
                else:
                    rel = P - c0
                    _v, vecs = np.linalg.eigh((rel * w).T @ rel / w.sum())
                    axis, ref = vecs[:, 2], vecs[:, 1]
                    a0, a1 = np.percentile(rel @ axis, (0.5, 99.5))
                out.append(Part("%s_bit%d" % (name, len(out) + 1), "lobe",
                                Chain([c0 + axis * a0, c0 + axis * a1], ref=ref), 6, offset=0.5,
                                start_ext=True, end_ext=True, start_inset=0.8, idx=fidx, tri_idx=tri_idx[inv == k],
                                weight=opts["weights"].get("lobe", 1.0), max_rings=4, round=0.0, pct=92.0, gap=0.5))
                # its one true colour, straight from the stock piece: too small to earn a palette entry
                out[-1].flat_color = (S["C"][fidx] * w).sum(axis=0) / w.sum()
                log("solid feature on %s at (%.2f %.2f %.2f)" % (name, c0[0], c0[1], c0[2]))
                continue
            features.append((fidx, tri_idx[inv == k]))
    shell = None
    if shell_isl and opts["shells"]:
        sm = np.isin(inv, shell_isl)
        if area[sm].sum() >= 0.08 * a_by[main]:
            shell = (idx[np.isin(s_isl, ids[shell_isl])], tri_idx[sm])
            log("shell around %s: %.0f%% of its surface (hair, hood or collar)" % (
                name, 100.0 * area[sm].sum() / a_by.sum()))
    if features:
        log("%d small piece(s) lying on %s kept as features" % (len(features), name))
    gone = None
    if stray:
        gone = (idx[np.isin(s_isl, ids[stray])], tri_idx[np.isin(inv, stray)])
    return out, shell, hat, features, gone


def plan_parts(src, S, arm, H, opts, log):
    """Decide which samples belong to which tube."""
    extra_props = re.compile(opts["prop_bones"], re.I) if opts["prop_bones"] else None

    def is_prop(name):
        return bool(PROP_RE.search(name) or (extra_props is not None and extra_props.search(name)))

    piece_mats = [i for i, n in enumerate(src.mat_names) if any(f in n.lower() for f in opts["pieces"])]
    piece_tri = np.isin(src.mat, piece_mats)
    piece_sample = piece_tri[S["tri"]]
    bones = arm.data.bones
    table = [t for t in humanoid_table() if sum(1 for b in t["chain"] if b in bones) >= 2]
    owner = {}
    for b in bones:
        cur = b
        found = None
        prop = None
        while cur is not None and found is None:
            for t in table:
                if re.match(t["own"], cur.name):
                    found = t["name"]
                    break
            if found is None and is_prop(cur.name):
                prop = cur.name if prop is None else prop
            cur = cur.parent
        owner[b.name] = ("prop", b.name) if prop is not None else (("part", found) if found else ("prop", b.name))
    sb = S["bone"]
    names = src.bone_names
    kind = np.array([owner.get(names[i], ("prop", names[i]))[0] if i >= 0 else "prop" for i in range(len(names))])
    area_by_bone = np.bincount(sb[sb >= 0], weights=S["w"][sb >= 0], minlength=len(names))
    humanoid_share = float(area_by_bone[kind == "part"].sum() / max(1e-12, area_by_bone.sum()))
    sides = opts["sides"]
    parts = []
    late = []
    tri_owner = src.owner
    if humanoid_share >= 0.15:
        fallback = "torso" if any(t["name"] == "torso" for t in table) else table[0]["name"]
        part_of_bone = {}
        for i, n in enumerate(names):
            o = owner.get(n, ("prop", n))
            part_of_bone[i] = o[1] if o[0] == "part" else None
        # Hips. Two tubes pushed into a rounded pelvis meet in a deep V all around each leg. Instead the
        # torso outline takes in everything above the crotch, thigh tops included; each leg tube starts just
        # below the crotch; stitch_hips() then joins the three open ends like a pair of trousers.
        leg_ids = [i for i, p in part_of_bone.items() if p and p.startswith("leg_")]
        tri_c = src.V[src.tris].mean(axis=1)
        tri_z = tri_c[:, 2]
        # Shoulders. Torso surface that lies beyond a shoulder joint (epaulettes, shoulder pads) would stick
        # out of the torso as a flat wing next to the arm. It goes to the arm instead and rounds its top.
        shoulder = {}
        torso_ids = [i for i, p in part_of_bone.items() if p == "torso"]
        for sname in ("L", "R"):
            jn = "arm_upper_" + sname
            if not opts["shoulders"] or jn not in bones or not any(t["name"] == "arm_" + sname for t in table):
                continue
            j = _bone_head(arm, jn)
            side = 1.0 if j[0] > 0 else -1.0
            sm = (np.isin(sb, torso_ids) & ~piece_sample & (S["P"][:, 0] * side > j[0] * side)
                  & (S["P"][:, 2] > j[2] - 0.06 * H))
            tm = (np.isin(tri_owner, torso_ids) & ~piece_tri & (tri_c[:, 0] * side > j[0] * side)
                  & (tri_z > j[2] - 0.06 * H))
            shoulder["arm_" + sname] = (np.nonzero(sm)[0], np.nonzero(tm)[0])
        hip_cut = None
        skirt = False
        # prop bones inside a humanoid mesh become rigid pieces; stray bones fall back to the torso
        for spec in table:
            ids = [i for i, p in part_of_bone.items() if p == spec["name"]]
            if spec["name"] == fallback:
                ids += [i for i, p in part_of_bone.items() if p is None and not is_prop(names[i])]
            idx = np.nonzero(np.isin(sb, ids) & ~piece_sample)[0]
            extra_tri = np.zeros(0, dtype=np.int64)
            lost_tri = np.zeros(0, dtype=np.int64)
            if spec["kind"] == "leg" and hip_cut is not None:
                idx = idx[S["P"][idx][:, 2] <= hip_cut]
            if spec["name"] == "torso" and shoulder:
                idx = np.setdiff1d(idx, np.concatenate([q[0] for q in shoulder.values()]))
                lost_tri = np.concatenate([q[1] for q in shoulder.values()])
            if spec["name"] in shoulder:
                idx = np.union1d(idx, shoulder[spec["name"]][0])
                extra_tri = shoulder[spec["name"]][1]
            if len(idx) < 50:
                continue
            P = S["P"][idx]
            chain_bones = [b for b in spec["chain"] if b in bones]
            pts = [_bone_head(arm, b) for b in chain_bones]
            kw = dict(offset=spec["offset"], symmetric=spec["symmetric"], joint_rings=spec["joint_rings"])
            min_ext = 0.012 * H
            ring_bonus = 0
            if spec["kind"] == "leg" and hip_cut is not None and not skirt:
                kw["hip_join"] = True
                kw["cut_z"] = hip_cut
            if spec["kind"] == "leg" and skirt:
                kw["skirt_leg"] = True
            if spec["start"] == "down":
                L = _reach(P, pts[0], -UP)
                if L > min_ext:
                    pts.insert(0, pts[0] - UP * L)
                    kw["start_ext"] = True
                    if opts["hips"] and leg_ids and spec["kind"] == "torso":
                        hip_cut = float(pts[0][2])
                        hips = [_bone_head(arm, n)[2] for n in ("leg_upper_L", "leg_upper_R") if n in bones]
                        hip_z = float(np.mean(hips)) if hips else hip_cut
                        # Skirts and dresses. Their surface is usually skinned to the leg bones, so per-leg tubes
                        # would split them in two. Where the leg-owned surface is one loop around both legs, the
                        # torso outline runs on down to the hem, closes underneath, and the legs are plain tubes
                        # inside it (no trouser stitching).
                        if opts["skirts"]:
                            hem = _skirt_hem(S["P"][np.isin(sb, leg_ids) & ~piece_sample], hip_cut, 0.05 * H, H)
                            if opts["skirt_to"] > 0.0:      # the owner says where the coat or tunic ends
                                hem = opts["skirt_to"]
                            if hem is not None and (hem < hip_cut or opts["skirt_to"] > 0.0):
                                pts[0] = pts[0] - UP * (hip_cut - hem)
                                hip_cut = hem
                        skirt = (hip_z - hip_cut) > 0.12 * H or (opts["skirts"] and opts["skirt_to"] > 0.0)
                        if skirt:
                            ring_bonus = int(round((hip_z - hip_cut) / (0.07 * H)))
                            log("skirt: hem at height %.2f, %d extra torso rings" % (hip_cut, ring_bonus))
                        extra = np.nonzero(np.isin(sb, leg_ids) & ~piece_sample & (S["P"][:, 2] > hip_cut))[0]
                        idx = np.concatenate([idx, extra])
                        P = S["P"][idx]
                        extra_tri = np.union1d(
                            extra_tri, np.nonzero(np.isin(tri_owner, leg_ids) & ~piece_tri & (tri_z > hip_cut))[0])
                        kw["start_inset"] = 0.6     # lowest torso ring sits just above the crotch (or the hem)
                        kw["hip_join"] = not skirt
                        # a ring at hip-joint height keeps the hips round instead of a straight flare to the hem
                        kw["must_z"] = [hip_z] if hips else []
            elif spec["start"] == "back":       # the ball of a shoulder or hip, behind the joint
                d = -unit(pts[1] - pts[0])
                L = min(0.07 * H, _reach(P, pts[0], d))
                if L > min_ext:
                    pts.insert(0, pts[0] + d * L)
                    kw["start_ext"] = True
            end_dir = unit(pts[-1] - pts[-2])
            if spec["end"] == "up":
                end_dir = UP
            elif spec["end"] == "centroid":
                sub = _subtree(arm, chain_bones[-1])
                sub_ids = [i for i, n in enumerate(names) if n in sub]
                m = np.isin(sb[idx], sub_ids)
                if m.sum() > 20:
                    end_dir = unit(P[m].mean(axis=0) - pts[-1])
            L = _reach(P, pts[-1], end_dir)
            if L > min_ext:
                pts.append(pts[-1] + end_dir * L)
                kw["end_ext"] = True
            chain = Chain(pts)
            if spec["kind"] == "torso":
                sh = [_bone_head(arm, n)[2] for n in ("arm_upper_L", "arm_upper_R") if n in bones]
                if sh:
                    kw["ribbon_zmax"] = float(np.mean(sh)) + 0.02 * H
            if spec["kind"] == "arm" and len(chain_bones) >= 2:
                t_a = float(chain.project(_bone_head(arm, chain_bones[0])[None, :])[0][0])
                t_b = float(chain.project(_bone_head(arm, chain_bones[1])[None, :])[0][0])
                kw["split_t"] = t_a + 0.5 * (t_b - t_a)
            if spec.get("chunk_from") in chain_bones:
                jt = chain.project(_bone_head(arm, spec["chunk_from"])[None, :])[0][0]
                kw["chunk_t"] = float(jt)
                kw["chunk"] = opts["chunk"].get("hand" if spec["kind"] == "arm" else "foot", 1.0)
            kw["weight"] = opts["weights"].get(spec["kind"], 1.0)
            kw["max_rings"] = opts["max_rings"].get(spec["kind"], 99) + ring_bonus
            if spec["kind"] == "head":      # keep nose, chin and jaw: less rounding, a tighter outline
                kw["round"] = 0.05
                kw["pct"] = 85.0
                kw["gap"] = 0.5
            kw["idx"] = idx
            kw["tri_idx"] = np.setdiff1d(
                np.union1d(np.nonzero(np.isin(tri_owner, ids) & ~piece_tri)[0], extra_tri), lost_tri)
            shell_part = None
            if spec["kind"] in opts["lobes"]:
                core_ids = [i for i, n in enumerate(names) if re.match(spec["own"], n)]
                lobes, shell, hat, feats, stray = _split_lobes(src, S, idx, kw["tri_idx"], spec["name"], H, sides, opts, log,
                                                 core=np.isin(tri_owner[kw["tri_idx"]], core_ids),
                                                 anchor_z=float(_bone_head(arm, chain_bones[-1])[2]))
                if hat is not None:             # turned around the vertical axis from its lowest edge to its top
                    hp = S["P"][hat[0]]
                    zlo, zhi = (float(q) for q in np.percentile(hp[:, 2], (0.5, 99.5)))
                    cy = float(np.median(hp[:, 1]))
                    hat_feats = []
                    if opts["features"]:
                        hisl = src.island[hat[1]]
                        hids, hinv = np.unique(hisl, return_inverse=True)
                        harea = np.bincount(hinv, weights=src.area[hat[1]])
                        hs_isl = src.island[S["tri"][hat[0]]]
                        big = int(np.argmax(harea))
                        cols = {}
                        for q in range(len(hids)):
                            sm = hs_isl == hids[q]
                            if sm.any():
                                ww = S["w"][hat[0]][sm][:, None]
                                cols[q] = (S["C"][hat[0]][sm] * ww).sum(axis=0) / ww.sum()
                        for q in range(len(hids)):
                            if (q != big and q in cols and big in cols and harea[q] <= 0.10 * harea[big]
                                    and np.linalg.norm(cols[q] - cols[big]) >= 0.2):
                                hat_feats.append((hat[0][hs_isl == hids[q]], hat[1][hinv == q]))
                    hat_tris = hat[1]
                    if hat_feats:
                        hat_tris = np.setdiff1d(hat[1], np.concatenate([f[1] for f in hat_feats]))
                        log("%d small piece(s) on the hat kept as features" % len(hat_feats))
                    lobes.append(Part(spec["name"] + "_hat", "hat",
                                      Chain([np.array((0.0, cy, zlo)), np.array((0.0, cy, zhi))]),
                                      sides.get(spec["kind"], 8), offset=spec["offset"], symmetric=True,
                                      start_ext=True, end_ext=True, start_inset=0.6, idx=hat[0], tri_idx=hat_tris,
                                      weight=kw["weight"], max_rings=opts["max_rings"].get("hat", 7),
                                      round=0.03, pct=94.0, gap=0.5, features=[f[0] for f in hat_feats]))
                gone_tri = [lb.tri_idx for lb in lobes] + ([shell[1]] if shell is not None else [])
                gone_idx = [lb.idx for lb in lobes] + ([shell[0]] if shell is not None else [])
                if hat is not None:
                    gone_tri.append(hat[1])
                if stray is not None:
                    gone_tri.append(stray[1])
                    gone_idx.append(stray[0])
                if feats:           # their triangles do not colour the part; their surface still shapes it
                    kw["features"] = [f[0] for f in feats]
                    gone_tri = gone_tri + [f[1] for f in feats]
                if gone_tri:
                    kw["tri_idx"] = np.setdiff1d(kw["tri_idx"], np.concatenate(gone_tri))
                    if gone_idx:
                        kw["idx"] = idx = np.setdiff1d(idx, np.concatenate(gone_idx))
                    late.extend(lobes)
                    # the chain end was measured with those pieces on: measure it again without them
                    P = S["P"][idx]
                    base_pts = list(pts[:-1]) if kw.get("end_ext") else list(pts)
                    if kw.get("end_ext"):
                        L = _reach(P, base_pts[-1], end_dir)
                        pts = base_pts + [base_pts[-1] + end_dir * max(L, min_ext)]
                        chain = Chain(pts)
                    if shell is not None:           # same chain, as long as part and shell together need
                        L2 = _reach(S["P"][np.concatenate([idx, shell[0]])], base_pts[-1], end_dir)
                        spts = base_pts + [base_pts[-1] + end_dir * max(L2, min_ext)]
                        shell_part = Part(spec["name"] + "_shell", "shell", Chain(spts),
                                          sides.get(spec["kind"], 8), offset=spec["offset"], symmetric=False,
                                          idx=shell[0], tri_idx=shell[1], weight=kw["weight"],
                                          max_rings=kw["max_rings"], round=0.05, pct=88.0, gap=0.5)
            parts.append(Part(spec["name"], spec["kind"], chain, sides.get(spec["kind"], 8), **kw))
            if shell_part is not None:
                shell_part.under = parts[-1]
                parts.append(shell_part)
        prop_ids = [i for i, p in part_of_bone.items() if p is None and is_prop(names[i])]
        parts.extend(late)
    else:
        prop_ids = list(range(len(names)))
    # rigid pieces: one per bone that carries a real share of the surface, small ones join the biggest
    if prop_ids:
        total = float(area_by_bone[prop_ids].sum())
        big = [i for i in prop_ids if total > 0 and area_by_bone[i] / total >= 0.08]
        if not big:
            big = [max(prop_ids, key=lambda i: area_by_bone[i])]
        main = max(big, key=lambda i: area_by_bone[i])
        groups = {i: [i] for i in big}
        for i in prop_ids:
            if i not in groups and area_by_bone[i] > 0:
                groups[main].append(i)
        if not opts["prop_per_bone"]:
            # One box per prop: every bone joins its top-most ancestor that is itself part of the prop (a gun
            # with its barrel, hinge and magazine is one clean shape, moving as one).
            in_set = {names[i]: i for i in prop_ids}
            groups = {}
            for i in prop_ids:
                if area_by_bone[i] <= 0:
                    continue
                top, b = i, bones.get(names[i])
                while b is not None and b.parent is not None:
                    b = b.parent
                    if b.name in in_set:
                        top = in_set[b.name]
                groups.setdefault(top, []).append(i)
        for i, ids in groups.items():
            idx = np.nonzero(np.isin(sb, ids) & ~piece_sample)[0]
            box = _box_part("prop_" + names[i], names[i], idx, np.nonzero(np.isin(tri_owner, ids) & ~piece_tri)[0],
                            S, sides, opts)
            if box is not None:
                parts.append(box)
    for frag in opts["pieces"]:
        mids = [i for i, n in enumerate(src.mat_names) if frag in n.lower()]
        tri_idx = np.nonzero(np.isin(src.mat, mids))[0]
        idx = np.nonzero(np.isin(src.mat[S["tri"]], mids))[0]
        if len(idx) < 30:
            if humanoid_share >= 0.15:
                log("WARNING piece %r matches no surface" % frag)
            continue
        ok = sb[idx] >= 0
        bone = int(np.argmax(np.bincount(sb[idx][ok], weights=S["w"][idx][ok])))
        box = _box_part("piece_" + frag, names[bone], idx, tri_idx, S, sides, opts, clamp=1.25)
        if box is not None:
            parts.append(box)
    log("layout: %s (%.0f%% of the surface on the standard skeleton)" % (
        ", ".join("%s[%d]" % (p.name, p.sides) for p in parts), 100.0 * humanoid_share))
    return parts


# ----------------------------------------------------------------------------- entry point
def build(sources, arm, valid, stock_name, budget, H, opts, entry, log):
    """Returns a new Blender mesh object: geometry, vertex groups and a painted colour attribute."""
    rng = np.random.default_rng(7)
    opts["height"] = H
    src = LoftSource(sources, arm, valid, opts["skip_fragments"],
                     re.compile(opts["skip_bones"], re.I) if opts["skip_bones"] else None)
    entry["skipped_materials"] = sorted(set(src.skipped))
    S = src.samples((H / 260.0) ** 2, rng)
    step = H / 110.0
    parts = [p for p in plan_parts(src, S, arm, H, opts, log)
             if dense_rings(p, S["P"][p.idx], S["C"][p.idx], step, H / 400.0)]
    if not parts:
        raise SystemExit("LOWPOLY FAIL: loft found no usable part in mesh %r" % stock_name)
    total = select_rings(parts, budget, opts["tolerance"] * H, opts["color_weight"] * H, opts["min_gap"] * step, step)
    md = MeshData()
    for i, p in enumerate(parts):
        assemble(md, p, i)
    if not stitch_hips(md, parts, log):
        for i, p in enumerate(parts):
            if p.hip_join:
                start_cap(md, p, i)
    compute_base_normals(md, parts)
    for g, grp in enumerate(md.groups):
        if parts[grp["part"]].flat_color is not None:
            md.fixed_color[g] = parts[grp["part"]].flat_color
    bvhs = [src.bvh(p.tri_idx) for p in parts]
    tmaps = [p.tri_idx for p in parts]
    cols, area = group_rays(md, parts, src, bvhs, tmaps)
    group_color, centers, stripes, ray_labels = paint(md, parts, cols, area, opts)
    add_stripes(md, parts, stripes, H)
    entry["stripes"] = len(stripes)
    for c in centers:
        st = stylise(c, opts["black_floor"], opts["saturation"], opts["dark_tint"], opts["lift"])
        log("  palette (%.3f %.3f %.3f) -> (%.3f %.3f %.3f)" % (c[0], c[1], c[2], st[0], st[1], st[2]))
    for i, p in enumerate(parts):
        add_ribbons(md, p, i, src, S, bvhs[i], group_color, opts["ribbons"].get(p.kind, 0), H, opts, log)
    for i, p in enumerate(parts):
        if p.kind == "head" and opts["nose"]:
            entry["nose"] = add_nose(md, p, i, S, H, group_color, log)
    decals = {}
    for i, p in enumerate(parts):
        made = add_decals(md, p, i, src, S, bvhs[i], group_color, opts["decals"].get(p.kind, 0), H, opts, log)
        if made:
            decals[p.name] = made
    # final colours
    G = len(md.groups)
    final = np.zeros((G, 3))
    style = not src.has_vertex_colors
    for g in range(G):
        c = md.fixed_color[g] if g in md.fixed_color else group_color[g]
        final[g] = (stylise(c, opts["black_floor"], opts["saturation"], opts["dark_tint"], opts["lift"])
                    if style else c)
    # Owner overrides: the surface of a part kind (or a named part) painted one colour, whatever the stock
    # texture shows there. Marks (eyes, pins, piping) keep their own colours. "darkest" = the darkest palette
    # colour of this mesh. Example: Haze's head is black; the orange on her jaw and neck is a painted reflection.
    for key, value in opts["force_color"].items():
        if value == "darkest":
            raw = centers[int(np.argmin(centers @ np.array((0.2126, 0.7152, 0.0722))))]
        else:
            raw = np.array([float(x) for x in value.split("/")])
        col = stylise(raw, opts["black_floor"], opts["saturation"], opts["dark_tint"], opts["lift"]) if style else raw
        hit = 0
        for g, grp in enumerate(md.groups):
            part = parts[grp["part"]]
            if grp["kind"] in ("quad", "cap", "bridge") and key in (part.kind, part.name):
                final[g] = col
                hit += 1
        log("colour override %s=%s: %d faces" % (key, value, hit))

    # ---- fades: per-vertex colours on the parts that asked for them
    if opts["fade"]:
        styled = np.array([stylise(c, opts["black_floor"], opts["saturation"], opts["dark_tint"], opts["lift"])
                           if style else c for c in centers])
        md.vcol = fade_colors(md, parts, ray_labels, styled, opts["fade"])
        if md.nose is not None:                 # the nose wedge sits on the head: give it the colours under it
            cols_n = []
            for k, (loc, tri) in md.nose["base"].items():
                a2, b2, c2 = md.tris[tri]
                if all(v in md.vcol for v in (a2, b2, c2)):
                    w = _bary(md.verts[a2], md.verts[b2], md.verts[c2], np.asarray(loc))
                    md.vcol[md.nose["ids"][k]] = w[0] * md.vcol[a2] + w[1] * md.vcol[b2] + w[2] * md.vcol[c2]
                    cols_n.append(md.vcol[md.nose["ids"][k]])
            if len(cols_n) == 4:
                md.vcol[md.nose["ids"]["tip"]] = np.mean(cols_n, axis=0)
        log("fade: %d vertices painted" % len(md.vcol))

    # ---- body surface: welded into one skin where possible
    nb_v, nb_t = md.n_base_verts, md.n_base_tris
    Vb = np.array(md.verts[:nb_v])
    Tb = np.array(md.tris[:nb_t], dtype=np.int64)
    fnb = np.cross(Vb[Tb[:, 1]] - Vb[Tb[:, 0]], Vb[Tb[:, 2]] - Vb[Tb[:, 0]])
    fnb = fnb / np.maximum(np.linalg.norm(fnb, axis=1), 1e-18)[:, None]
    welded = union_solids(md, parts, log, tidy=H / 700.0) if opts["weld"] else None
    if welded is None:
        U, UT, orig = Vb, Tb, np.arange(nb_t)
    else:
        U, UT = welded
        base_bvh = BVHTree.FromPolygons([Vector(q) for q in Vb], [tuple(int(i) for i in t) for t in Tb],
                                        all_triangles=True)
        orig = np.zeros(len(UT), dtype=np.int64)
        tol = 2e-3 * H
        for t, (a2, b2, c2) in enumerate(UT):       # which original face does each welded face lie on?
            cen = (U[a2] + U[b2] + U[c2]) / 3.0
            nu = unit(np.cross(U[b2] - U[a2], U[c2] - U[a2]))
            best, score = None, -1e9
            for _loc, _n, idx, dist in base_bvh.find_nearest_range(Vector(cen), tol):
                sc = float(nu.dot(fnb[idx])) - dist / tol
                if sc > score:
                    best, score = idx, sc
            if best is None:
                _loc, _n, best, _d = base_bvh.find_nearest(Vector(cen))
            orig[t] = best
    F = len(UT)
    tri_part = np.array([md.groups[md.tri_group[o]]["part"] for o in orig])
    tri_col = np.array([final[md.tri_group[o]] for o in orig])
    corner_c = np.repeat(tri_col[:, None, :], 3, axis=1)
    for t in range(F):
        a2, b2, c2 = (int(i) for i in Tb[int(orig[t])])
        if a2 in md.vcol and b2 in md.vcol and c2 in md.vcol:
            for k in range(3):
                w = _bary(Vb[a2], Vb[b2], Vb[c2], U[int(UT[t, k])])
                corner_c[t, k] = w[0] * md.vcol[a2] + w[1] * md.vcol[b2] + w[2] * md.vcol[c2]
    corner_n = np.zeros((F, 3, 3))
    per_vert = [dict() for _ in range(len(U))]      # vertex -> {part: normal}; several parts = a welded join
    smooth_corner = np.zeros((F, 3), dtype=bool)
    for t in range(F):
        o = int(orig[t])
        if o in md.flat:
            corner_n[t, :] = fnb[o]
            continue
        for k in range(3):
            v = int(UT[t, k])
            n = surface_normal(md, o, U[v])
            corner_n[t, k] = n
            smooth_corner[t, k] = True
            per_vert[v].setdefault(int(tri_part[t]), n)
    joins = 0
    for v, d in enumerate(per_vert):
        if len(d) > 1:
            joins += 1
    for t in range(F):
        for k in range(3):
            if smooth_corner[t, k]:
                d = per_vert[int(UT[t, k])]
                if len(d) > 1:                      # blend the lighting across the join
                    corner_n[t, k] = unit(np.sum([unit(q) for q in d.values()], axis=0))
    vert_part = np.full(len(U), -1, dtype=np.int64)
    for t in range(F):
        for v in UT[t]:
            if vert_part[v] < 0:
                vert_part[v] = tri_part[t]
    vert_part[vert_part < 0] = 0
    # ---- overlay: stripes and decals, untouched
    off = len(U) - nb_v
    all_verts = [U[i] for i in range(len(U))] + [np.asarray(q) for q in md.verts[nb_v:]]
    all_part = list(vert_part) + list(md.vert_part[nb_v:])
    all_tris = [tuple(int(i) for i in t) for t in UT]
    all_col = [corner_c[t] for t in range(F)]
    all_n = [corner_n[t] for t in range(F)]
    for t in range(nb_t, len(md.tris)):
        tri = md.tris[t]
        all_tris.append(tuple(int(i) + off for i in tri))
        if all(i in md.vcol for i in tri):
            all_col.append(np.array([md.vcol[i] for i in tri]))
        else:
            all_col.append(np.repeat(final[md.tri_group[t]][None, :], 3, axis=0))
        all_n.append(np.array([md.normal[i] for i in tri]))
    entry["welded_joins"] = joins

    me = bpy.data.meshes.new("lp_" + stock_name)
    me.from_pydata([tuple(float(x) for x in v) for v in all_verts], [], all_tris)
    me.update()
    ob = bpy.data.objects.new("lp_" + stock_name, me)
    bpy.context.scene.collection.objects.link(ob)
    attr = me.color_attributes.new("Color", "BYTE_COLOR", "CORNER")
    loop_normals = []
    for poly in me.polygons:
        for k, li in enumerate(poly.loop_indices):
            c = all_col[poly.index][k]
            attr.data[li].color = (float(c[0]), float(c[1]), float(c[2]), 1.0)
            loop_normals.append(tuple(float(x) for x in all_n[poly.index][k]))
    me.color_attributes.active_color = attr
    me.color_attributes.render_color_index = 0
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.normals_split_custom_set(loop_normals)
    me.update()

    groups = {}
    def part_weights(pi, pos):
        if parts[pi].rigid_bone is not None:
            return {parts[pi].rigid_bone: 1.0}
        loc, _n, idx, _d = bvhs[pi].find_nearest(Vector(pos))
        return src.weights_at(int(tmaps[pi][idx]), np.array(loc)) if idx is not None else {}

    for vi, p in enumerate(all_verts):
        # a vertex on a weld between two parts moves with both, half and half: the join then stretches a
        # little on each side instead of one side being dragged along whole
        owners = sorted(per_vert[vi].keys()) if vi < len(per_vert) and len(per_vert[vi]) > 1 else [int(all_part[vi])]
        ws = {}
        for pi in owners:
            for name, w in part_weights(pi, p).items():
                ws[name] = ws.get(name, 0.0) + w / len(owners)
        top = sorted(ws.items(), key=lambda kv: -kv[1])[:4]
        tot = sum(w for _n2, w in top)
        if tot <= 0.0:
            continue
        for name, w in top:
            g = groups.get(name)
            if g is None:
                g = ob.vertex_groups.new(name=name)
                groups[name] = g
            g.add([vi], w / tot, "REPLACE")

    entry["parts"] = [dict(name=p.name, sides=p.sides, rings=len(p.sel)) for p in parts]
    entry["decals"] = decals
    entry["colors"] = len({tuple(np.round(c, 3)) for c in final})
    for p in parts:
        log("part %-22s %2d sides x %2d rings" % (p.name, p.sides, len(p.sel)))
    return ob
