r"""Blender (headless) mesh tool for the Deadlock low-poly pipeline.

  blender -b --factory-startup --python lowpoly_hero.py -- --glb in.glb --stock-vmdl stock.vmdl ^
      --out-dir DIR --name haze --map "body=haze.body,haze_gun_l=haze.haze_gun_l" [options]

For every 'stockMeshName=glbObjectName' pair it writes DIR/<name>_<stockMeshName>.fbx, ready for
Build-Hero.ps1. Several glb objects can feed one stock mesh: 'body=a+b'.

Modes
  --method keep      keep the source geometry (community meshes). Only weights are repaired.
  --method remesh    voxel-remesh the source into closed shells, drop hidden inner shells and
                     crumbs, smooth, then collapse to the triangle budget. Colour is sampled from
                     the stock textures into flat per-face vertex colours with a small palette.
  --method collapse  plain edge collapse. Kept for single-shell props; it shreds layered heroes.
  --method loft      build the hero from tubes strung along the bone chains, the way the hand-made
                     RuneScape-style models are built (see lowpoly_loft.py). This is the method for
                     generated heroes; remesh is the fallback for shapes with no standard skeleton.

In every mode, weights that point at bones missing from today's stock skeleton move to the nearest
surviving parent bone, influences are capped at four, and the mesh gets one material.

Calibration facts (tests\Test-FbxRoute.ps1 proves them against the DMX-route Victor):
  * import the glb with bone_heuristic BLENDER, export with the armature in rest pose
  * bake scale 1/2.54 into mesh and bone data; every object keeps an identity transform
  * FBX colours 'LINEAR', and painted colours written through the linear setter, so the
    compiled vertex-colour bytes equal the intended colour values

Writes DIR/<name>_report.json and, with --preview, PNG renders for a visual check.
"""
import argparse
import json
import math
import os
import re
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.interpolate import poly_3d_calc

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lowpoly_loft  # noqa: E402


# ----------------------------------------------------------------------------- args
def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", required=True)
    ap.add_argument("--stock-vmdl", required=True, help="decompiled stock .vmdl; its Bone names are the valid skeleton")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--map", required=True, help="stockMesh=glbObject[+glbObject...], comma separated")
    ap.add_argument("--method", choices=("keep", "collapse", "remesh", "loft"), default="keep")
    ap.add_argument("--budget", default="", help="triangles per stock mesh: 'body=2000,gun=250'; or one number for all")
    ap.add_argument("--voxel", default="", help="remesh voxel size in metres: one number or 'body=0.02,gun=0.008'; empty = automatic")
    ap.add_argument("--smooth", type=int, default=4, help="smoothing passes after remeshing")
    ap.add_argument("--palette", type=int, default=14, help="number of flat colours (0 = no quantising)")
    ap.add_argument("--region-passes", type=int, default=2, help="passes that merge stray single-face colours into their neighbours")
    ap.add_argument("--gamma", type=float, default=0.8, help="exponent applied to sampled texture colours (<1 lifts darks)")
    ap.add_argument("--skip-materials", default="smoke,glow,ghost,trail,_fx",
                    help="source materials whose name contains one of these fragments are ignored")
    ap.add_argument("--protect", default="head,neck,hand,finger", help="bone-name fragments kept at higher detail")
    ap.add_argument("--protect-strength", type=float, default=2.0)
    ap.add_argument("--shade", choices=("smooth", "flat"), default="smooth")
    ap.add_argument("--sharp-angle", type=float, default=0.0,
                    help="smooth shading: edges sharper than this stay hard (default 40, loft 70)")
    # loft only
    ap.add_argument("--sides", default="torso=12,head=14,arm=8,leg=8,lobe=8,prop=4", help="loft: ring vertices per part kind")
    ap.add_argument("--chunk", default="hand=1.25,foot=1.12", help="loft: thickness factor for hands and feet")
    ap.add_argument("--max-rings", default="torso=10,head=11,arm=8,leg=9,lobe=5,hat=7,prop=6", help="loft: ring limit per part kind")
    ap.add_argument("--piece", default="", help="loft: source materials (name fragments) built as separate rigid boxes, "
                                                "e.g. 'backpack'")
    ap.add_argument("--decals", default="head=8,hat=2,torso=6,arm=1", help="loft: floating feature polygons per part kind (eyes, pins)")
    ap.add_argument("--decal-contrast", type=float, default=0.35)
    ap.add_argument("--decal-grow", type=float, default=1.6)
    ap.add_argument("--part-weight", default="head=2.5", help="loft: detail priority per part kind")
    ap.add_argument("--accent", default="0.3", help="loft: share of a quad a rare colour needs to win it; "
                                                    "per part kind too, e.g. '0.3,torso=0.5'")
    ap.add_argument("--accent-share", type=float, default=0.12,
                    help="loft: a colour counts as rare (and may win a quad by --accent) while it covers no more "
                         "than this share of its part (Warden's striped cuffs need 0.25)")
    ap.add_argument("--stripe", type=float, default=0.1,
                    help="loft: share a rare colour needs in several quads in a row along a limb to become a stripe")
    ap.add_argument("--stripe-run", type=int, default=3)
    ap.add_argument("--ribbons", default="",
                    help="loft: straps, cords and piping drawn as thin strips, per part kind, e.g. 'torso=4,arm=1'")
    ap.add_argument("--ribbon-contrast", type=float, default=0.2)
    ap.add_argument("--prop-smooth", type=int, default=6,
                    help="loft: smoothing passes along a prop; fewer keeps more of its outline (grips, drums)")
    ap.add_argument("--small-marks", action="store_true",
                    help="loft: on the body keep only small compact marks (buttons, badges) and drop scraps of "
                         "cord or strap (Warden)")
    ap.add_argument("--despeckle", default="",
                    help="loft: part kinds on which a lone quad of an odd colour takes its neighbours' colour, "
                         "e.g. 'torso' (scraps of cord on a tunic)")
    ap.add_argument("--shade-join", type=float, default=0.0,
                    help="loft: a lone quad whose colour is within this of its neighbours' colour joins them "
                         "(painted shadows on cloth; Warden uses 0.2). 0 = off")
    ap.add_argument("--palette-merge", type=float, default=0.10,
                    help="loft: palette colours closer than this merge (Haze uses 0.16)")
    ap.add_argument("--merge-gradients", action="store_true",
                    help="loft: drop palette colours that are only the blend between two commoner ones "
                         "(painted fades; Haze uses it)")
    ap.add_argument("--hue-merge", type=float, default=0.0,
                    help="loft: saturated colours whose hue differs by less than this merge even if one is darker "
                         "(for heroes with light painted into the texture; Haze uses 0.11). 0 = off")
    ap.add_argument("--lobes", default="head", help="loft: part kinds whose big separate outlying pieces "
                                                   "(hair buns, ponytails) get their own tube")
    ap.add_argument("--no-hips", action="store_true",
                    help="loft: do not let the torso cover the thigh tops (legs then join the pelvis in a deep crease)")
    ap.add_argument("--prop-bones", default="",
                    help="loft: regex of bone names whose surface is built as separate rigid boxes "
                         "(a baton, a lantern on a belt), e.g. 'club|hand_cage'")
    ap.add_argument("--skip-bones", default="",
                    help="loft: regex of bone names whose surface is left out (dangling keys, chains)")
    ap.add_argument("--no-features", action="store_true",
                    help="loft: do not draw small separate pieces on a head (moustache, eyeballs) as marks")
    ap.add_argument("--prop-per-bone", action="store_true",
                    help="loft: one rigid box per moving bone of a prop instead of one per prop (Haze's guns)")
    ap.add_argument("--no-hats", action="store_true",
                    help="loft: fold helmets and hats into the head outline instead of turning them as their own shape")
    ap.add_argument("--no-shells", action="store_true",
                    help="loft: fold hair, hoods and collars into the head outline instead of a shell around it")
    ap.add_argument("--skirt-to", type=float, default=0.0,
                    help="loft: height (model units, as in the log) where a coat or tunic ends; the torso is built "
                         "down to there as one piece even if the coat is split front and back")
    ap.add_argument("--no-skirts", action="store_true",
                    help="loft: never treat leg-owned surface as a skirt (it is then built per leg)")
    ap.add_argument("--no-nose", action="store_true", help="loft: never add a nose wedge to the head")
    ap.add_argument("--fade", default="",
                    help="loft: part kinds or part names painted as a smooth fade between colours instead of flat "
                         "blocks, e.g. 'head' (a glow creeping up a dark head)")
    ap.add_argument("--force-color", default="",
                    help="loft: paint the surface of a part kind or named part one colour, e.g. 'head=darkest' or "
                         "'head=0.02/0.02/0.02,arm_L=0.5/0.3/0.1' (stock-texture values; marks keep their colours)")
    ap.add_argument("--no-weld", action="store_true",
                    help="loft: leave arms, head and boxes as separate solids pushed into the torso")
    ap.add_argument("--no-shoulders", action="store_true",
                    help="loft: keep torso surface beyond the shoulder joints (epaulettes) on the torso")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--tolerance", type=float, default=0.006, help="loft: stop adding rings below this error (x height)")
    ap.add_argument("--color-weight", type=float, default=0.05, help="loft: how strongly colour changes attract rings")
    ap.add_argument("--min-gap", type=float, default=2.0, help="loft: least distance between rings, in dense steps")
    ap.add_argument("--black-floor", type=float, default=0.12, help="loft: darkest value a colour may have")
    ap.add_argument("--saturation", type=float, default=1.15)
    ap.add_argument("--lift", type=float, default=0.85, help="loft: exponent on colour value (<1 brightens mid tones)")
    ap.add_argument("--dark-tint", default="0.17,0.15,0.20", help="loft: hue given to colourless near-black tones")
    ap.add_argument("--material", default="materials/runescape",
                    help="content-relative material path without .vmat; every output mesh gets this one material")
    ap.add_argument("--fbx-colors", choices=("SRGB", "LINEAR"), default="LINEAR")
    ap.add_argument("--data-scale", type=float, default=1.0 / 2.54)
    ap.add_argument("--bone-heuristic", choices=("BLENDER", "TEMPERANCE", "FORTUNE"), default="BLENDER")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--save-base", default="",
                    help="also save the scene (stock meshes, armature, generated meshes named lp_<stock mesh>) "
                         "as this .blend before the export steps; hero_parts.py adds parts to it")
    return ap.parse_args(argv)


def log(msg):
    print("LOWPOLY " + msg)
    sys.stdout.flush()


def per_mesh(spec, cast, default):
    """Parse 'a=1,b=2' or '5' into (dict, default)."""
    table = {}
    for part in [p for p in spec.split(",") if p.strip()]:
        if "=" in part:
            k, v = part.split("=", 1)
            table[k.strip()] = cast(v)
        else:
            default = cast(part)
    return table, default


# ----------------------------------------------------------------------------- helpers
def stock_bone_names(vmdl_path):
    names = []
    with open(vmdl_path, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    for i, line in enumerate(lines):
        if line.strip() == '_class = "Bone"':
            for j in range(i + 1, min(i + 4, len(lines))):
                m = re.match(r'^\s*name = "([^"]+)"', lines[j])
                if m:
                    names.append(m.group(1))
                    break
    return names


def find_object(name):
    ob = bpy.data.objects.get(name)
    if ob:
        return ob
    cands = [o for o in bpy.data.objects if o.type == "MESH" and (o.name.endswith("." + name) or o.name == name)]
    if len(cands) == 1:
        return cands[0]
    raise SystemExit("LOWPOLY FAIL: glb object %r not found. Mesh objects: %s" % (
        name, ", ".join(o.name for o in bpy.data.objects if o.type == "MESH")))


def principled(mat):
    if mat and mat.use_nodes:
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                return node
    return None


def material_image(mat):
    """Base-colour image of a material imported from glTF, or None."""
    node = principled(mat)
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


def material_flat_color(mat):
    node = principled(mat)
    if node is not None:
        c = node.inputs["Base Color"].default_value
        return (c[0], c[1], c[2])
    return (0.5, 0.5, 0.5)


_image_cache = {}


def image_array(img, max_size=256):
    """Image as a small float array (h, w, 3), area-averaged so one texel is a patch average."""
    key = img.name
    if key in _image_cache:
        return _image_cache[key]
    w, h = img.size
    if w == 0 or h == 0:
        _image_cache[key] = None
        return None
    buf = np.empty(w * h * img.channels, dtype=np.float32)
    img.pixels.foreach_get(buf)
    arr = buf.reshape(h, w, img.channels)[:, :, :3]
    step = max(1, int(math.ceil(max(w, h) / float(max_size))))
    if step > 1:
        hh = (h // step) * step
        ww = (w // step) * step
        arr = arr[:hh, :ww].reshape(hh // step, step, ww // step, step, 3).mean(axis=(1, 3))
    _image_cache[key] = arr
    return arr


def sample_image(arr, u, v):
    h, w, _ = arr.shape
    x = int((u % 1.0) * w) % w
    y = int((v % 1.0) * h) % h
    return arr[y, x]


def skipped_slots(ob, fragments):
    """Material slot indexes of `ob` to ignore, and their names."""
    idx = set()
    names = []
    for i, mat in enumerate(ob.data.materials):
        if mat is None:
            continue
        low = mat.name.lower()
        if any(f in low for f in fragments):
            idx.add(i)
            names.append(mat.name)
    return idx, names


# ----------------------------------------------------------------------------- weights
def nearest_valid(bones, name, valid, fallback):
    b = bones.get(name)
    while b is not None:
        b = b.parent
        if b is not None and b.name in valid:
            return b.name
    return fallback


def remap_groups(ob, arm, valid):
    """Move weights from groups whose bone is not in `valid` to the nearest valid ancestor."""
    moved = {}
    bones = arm.data.bones
    fallback = "head" if "head" in valid else (next(iter(valid)) if valid else None)
    for vg in list(ob.vertex_groups):
        if vg.name in valid:
            continue
        target = nearest_valid(bones, vg.name, valid, fallback)
        tg = ob.vertex_groups.get(target) or ob.vertex_groups.new(name=target)
        count = 0
        idx = vg.index
        for v in ob.data.vertices:
            for g in v.groups:
                if g.group == idx and g.weight > 0.0:
                    tg.add([v.index], g.weight, "ADD")
                    count += 1
                    break
        if count:
            moved[vg.name] = {"to": target, "vertices": count}
        ob.vertex_groups.remove(vg)
    return moved


def limit_and_normalise(ob, max_influences=4):
    groups = ob.vertex_groups
    for v in ob.data.vertices:
        ws = sorted(((g.weight, g.group) for g in v.groups), reverse=True)
        keep = ws[:max_influences]
        for _, gi in ws[max_influences:]:
            groups[gi].remove([v.index])
        total = sum(w for w, _ in keep)
        if total > 0.0:
            for w, gi in keep:
                groups[gi].add([v.index], w / total, "REPLACE")


# ----------------------------------------------------------------------------- source sampler
class Source:
    """Triangles of the source objects with a colour and bone weights, searchable by position."""

    def __init__(self, objects, valid, arm, gamma, skip_fragments):
        verts = []
        tris = []
        self.tri_color = []
        self.vert_weights = []
        self.skipped = []
        bones = arm.data.bones
        fallback = "head" if "head" in valid else None
        for ob in objects:
            me = ob.data
            me.calc_loop_triangles()
            mw = ob.matrix_world
            base = len(verts)
            verts.extend(mw @ v.co for v in me.vertices)
            names = [g.name for g in ob.vertex_groups]
            redirect = {n: (n if n in valid else nearest_valid(bones, n, valid, fallback)) for n in names}
            for v in me.vertices:
                d = {}
                for g in v.groups:
                    t = redirect.get(names[g.group])
                    if t and g.weight > 0.0:
                        d[t] = d.get(t, 0.0) + g.weight
                self.vert_weights.append(d)
            skip_idx, skip_names = skipped_slots(ob, skip_fragments)
            self.skipped.extend(skip_names)
            uv = me.uv_layers.active.data if me.uv_layers.active else None
            col = me.color_attributes.active_color if me.color_attributes else None
            mats = []
            for m in me.materials:
                img = material_image(m)
                mats.append((image_array(img) if img is not None else None, material_flat_color(m)))
            for lt in me.loop_triangles:
                if lt.material_index in skip_idx:
                    continue
                tris.append((base + lt.vertices[0], base + lt.vertices[1], base + lt.vertices[2]))
                if col is not None and col.domain in ("CORNER", "POINT"):
                    acc = np.zeros(3)
                    items = lt.loops if col.domain == "CORNER" else lt.vertices
                    for i in items:
                        cc = col.data[i].color
                        acc += (cc[0], cc[1], cc[2])
                    c = acc / 3.0
                else:
                    arr, flat = (mats[lt.material_index] if lt.material_index < len(mats) else (None, (0.5, 0.5, 0.5)))
                    if arr is not None and uv is not None:
                        uvs = [uv[li].uv for li in lt.loops]
                        cu = (uvs[0][0] + uvs[1][0] + uvs[2][0]) / 3.0
                        cv = (uvs[0][1] + uvs[1][1] + uvs[2][1]) / 3.0
                        acc = np.array(sample_image(arr, cu, cv), dtype=np.float64)
                        for k in range(3):
                            acc += sample_image(arr, (cu + uvs[k][0]) / 2.0, (cv + uvs[k][1]) / 2.0)
                        c = acc / 4.0
                    else:
                        c = np.array(flat, dtype=np.float64)
                    if gamma != 1.0:
                        c = np.power(np.clip(c, 0.0, 1.0), gamma)
                self.tri_color.append(c)
        self.verts = verts
        self.tris = tris
        self.bvh = BVHTree.FromPolygons(verts, tris, all_triangles=True)

    def lookup(self, point):
        loc, _normal, index, _dist = self.bvh.find_nearest(point)
        return loc, index

    def color_at(self, point):
        _loc, index = self.lookup(point)
        return self.tri_color[index] if index is not None else np.array((0.5, 0.5, 0.5))

    def weights_at(self, point):
        loc, index = self.lookup(point)
        if index is None:
            return {}
        tri = self.tris[index]
        coords = [self.verts[i] for i in tri]
        bary = poly_3d_calc(coords, loc)
        out = {}
        for w, vi in zip(bary, tri):
            for name, bw in self.vert_weights[vi].items():
                out[name] = out.get(name, 0.0) + w * bw
        return out


# ----------------------------------------------------------------------------- geometry
def joined_bmesh(objects, skip_fragments):
    bm = bmesh.new()
    for ob in objects:
        tmp = bmesh.new()
        tmp.from_mesh(ob.data)
        skip_idx, _names = skipped_slots(ob, skip_fragments)
        if skip_idx:
            doomed = [f for f in tmp.faces if f.material_index in skip_idx]
            bmesh.ops.delete(tmp, geom=doomed, context="FACES")
        tmp.transform(ob.matrix_world)
        me = bpy.data.meshes.new("lp_tmp")
        tmp.to_mesh(me)
        tmp.free()
        bm.from_mesh(me)
        bpy.data.meshes.remove(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    return bm


def islands_of(bm):
    bm.verts.ensure_lookup_table()
    bm.verts.index_update()
    seen = set()
    out = []
    for v in bm.verts:
        if v.index in seen:
            continue
        stack = [v]
        island = []
        seen.add(v.index)
        while stack:
            cur = stack.pop()
            island.append(cur)
            for e in cur.link_edges:
                o = e.other_vert(cur)
                if o.index not in seen:
                    seen.add(o.index)
                    stack.append(o)
        out.append(island)
    return out


def clean_shells(ob, min_rel=0.06):
    """After a voxel remesh: drop inner cavity shells (negative volume) and crumbs."""
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    islands = islands_of(bm)
    info = []
    for isl in islands:
        faces = set()
        for v in isl:
            faces.update(v.link_faces)
        vol = 0.0
        for f in faces:
            vs = [l.vert.co for l in f.loops]
            for i in range(1, len(vs) - 1):
                vol += vs[0].dot(vs[i].cross(vs[i + 1])) / 6.0
        xs = [p.co.x for p in isl]; ys = [p.co.y for p in isl]; zs = [p.co.z for p in isl]
        diag = math.sqrt((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2 + (max(zs) - min(zs)) ** 2)
        info.append((isl, vol, diag))
    biggest = max((d for _i, _v, d in info), default=0.0)
    doomed = []
    inner = crumbs = 0
    for isl, vol, diag in info:
        if vol < 0.0:
            doomed.extend(isl)
            inner += 1
        elif diag < biggest * min_rel:
            doomed.extend(isl)
            crumbs += 1
    if doomed and len(doomed) < len(bm.verts):
        bmesh.ops.delete(bm, geom=doomed, context="VERTS")
    kept = len(info) - inner - crumbs
    bm.to_mesh(ob.data)
    bm.free()
    ob.data.update()
    return {"shells_kept": kept, "inner_shells_dropped": inner, "crumbs_dropped": crumbs}


def smooth_mesh(ob, passes):
    if passes <= 0:
        return
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    for _ in range(passes):
        bmesh.ops.smooth_vert(bm, verts=bm.verts, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
    bm.to_mesh(ob.data)
    bm.free()
    ob.data.update()


def new_object(name, bm):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def apply_modifiers(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = ob.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev)
    old = ob.data
    ob.modifiers.clear()
    ob.data = me
    bpy.data.meshes.remove(old)


def tri_count(me):
    me.calc_loop_triangles()
    return len(me.loop_triangles)


def bbox_diag(ob):
    cs = [ob.matrix_world @ v.co for v in ob.data.vertices]
    if not cs:
        return 0.0
    lo = Vector((min(c.x for c in cs), min(c.y for c in cs), min(c.z for c in cs)))
    hi = Vector((max(c.x for c in cs), max(c.y for c in cs), max(c.z for c in cs)))
    return (hi - lo).length


def reduce_to_budget(ob, budget, source, protect_fragments, strength):
    """Collapse-decimate to `budget` triangles, keeping more detail near protected bones."""
    if budget <= 0 or tri_count(ob.data) <= budget:
        return
    if protect_fragments and strength > 1.0:
        # Blender's Decimate skips vertices entirely when their (inverted) group weight is 0, so a
        # protected vertex must keep a non-zero influence: 1/strength of an ordinary vertex.
        mw = ob.matrix_world
        shares = []
        for v in ob.data.vertices:
            ws = source.weights_at(mw @ v.co)
            p = sum(w for n, w in ws.items() if any(f in n.lower() for f in protect_fragments))
            t = sum(ws.values()) or 1.0
            shares.append(min(1.0, p / t))
        covered = sum(1 for s in shares if s > 0.5) / float(max(1, len(shares)))
        if 0.0 < covered < 0.6:
            vg = ob.vertex_groups.new(name="lp_protect")
            scale = 1.0 - 1.0 / strength
            for i, s in enumerate(shares):
                vg.add([i], s * scale, "REPLACE")
    for _ in range(4):
        current = tri_count(ob.data)
        if current <= budget * 1.02:
            break
        mod = ob.modifiers.new("lp_decimate", "DECIMATE")
        mod.decimate_type = "COLLAPSE"
        mod.ratio = max(0.0005, min(1.0, budget / float(current)))
        mod.use_collapse_triangulate = True
        if ob.vertex_groups.get("lp_protect") is not None and strength > 1.0:
            mod.vertex_group = "lp_protect"
            mod.invert_vertex_group = True
            mod.vertex_group_factor = 1.0
        apply_modifiers(ob)
    g = ob.vertex_groups.get("lp_protect")
    if g:
        ob.vertex_groups.remove(g)


def triangulate(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(ob.data)
    bm.free()
    ob.data.update()


def build_remeshed(sources, src, stock_name, voxel, budget, args, protect, entry):
    """Remesh -> clean -> smooth -> reduce. Coarsens the voxel grid when the budget is out of reach."""
    attempt_voxel = voxel
    ob = None
    for attempt in range(4):
        if ob is not None:
            bpy.data.objects.remove(ob, do_unlink=True)
        ob = new_object("lp_" + stock_name, joined_bmesh(sources, args.skip_fragments))
        mod = ob.modifiers.new("lp_remesh", "REMESH")
        mod.mode = "VOXEL"
        mod.voxel_size = attempt_voxel
        mod.use_smooth_shade = False
        apply_modifiers(ob)
        shells = clean_shells(ob)
        smooth_mesh(ob, args.smooth)
        remeshed = tri_count(ob.data)
        reduce_to_budget(ob, budget, src, protect, args.protect_strength)
        triangulate(ob)
        got = tri_count(ob.data)
        entry.update({"voxel": round(attempt_voxel, 5), "remesh_triangles": remeshed, "attempts": attempt + 1})
        entry.update(shells)
        if budget <= 0 or got <= budget * 1.1:
            break
        attempt_voxel *= 1.6
    return ob


# ----------------------------------------------------------------------------- colour
def kmeans(colors, weights, k, iters=25):
    """Returns (centers, labels)."""
    n = len(colors)
    if k <= 0 or n <= k:
        return colors.copy(), np.arange(n)
    centers = [colors[int(np.argmax(weights))]]
    d = np.full(n, np.inf)
    for _ in range(1, k):
        d = np.minimum(d, ((colors - centers[-1]) ** 2).sum(axis=1))
        centers.append(colors[int(np.argmax(d * weights))])
    centers = np.array(centers)
    lab = np.zeros(n, dtype=np.int64)
    for _ in range(iters):
        dist = ((colors[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        lab = dist.argmin(axis=1)
        for c in range(k):
            m = lab == c
            if m.any():
                centers[c] = (colors[m] * weights[m, None]).sum(axis=0) / weights[m].sum()
    dist = ((colors[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
    return centers, dist.argmin(axis=1)


def merge_stray_faces(me, labels, passes):
    """A face whose colour differs from most of its edge neighbours takes the neighbours' colour."""
    if passes <= 0:
        return labels
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    neigh = []
    for f in bm.faces:
        ns = []
        for e in f.edges:
            for o in e.link_faces:
                if o.index != f.index:
                    ns.append(o.index)
        neigh.append(ns)
    bm.free()
    labels = labels.copy()
    for _ in range(passes):
        new = labels.copy()
        for i, ns in enumerate(neigh):
            if not ns:
                continue
            votes = {}
            for j in ns:
                votes[labels[j]] = votes.get(labels[j], 0) + 1
            best = max(votes.items(), key=lambda kv: kv[1])
            own = votes.get(labels[i], 0)
            if best[0] != labels[i] and best[1] >= 2 and own == 0:
                new[i] = best[0]
        labels = new
    return labels


def paint_faces(ob, source, palette, region_passes):
    me = ob.data
    mw = ob.matrix_world
    n = len(me.polygons)
    cols = np.zeros((n, 3))
    areas = np.zeros(n)
    for p in me.polygons:
        center = mw @ p.center
        acc = np.array(source.color_at(center), dtype=np.float64)
        cnt = 1
        for vi in p.vertices:
            acc += source.color_at(center.lerp(mw @ me.vertices[vi].co, 0.5))
            cnt += 1
        cols[p.index] = acc / cnt
        areas[p.index] = max(p.area, 1e-9)
    if palette > 0:
        centers, labels = kmeans(cols, areas, palette)
        labels = merge_stray_faces(me, labels, region_passes)
        cols = centers[labels]
    for a in list(me.color_attributes):
        me.color_attributes.remove(a)
    attr = me.color_attributes.new("Color", "BYTE_COLOR", "CORNER")
    for p in me.polygons:
        c = cols[p.index]
        # linear setter + FBX 'LINEAR' export => compiled bytes equal these values
        rgba = (float(c[0]), float(c[1]), float(c[2]), 1.0)
        for li in p.loop_indices:
            attr.data[li].color = rgba
    me.color_attributes.active_color = attr
    me.color_attributes.render_color_index = 0
    return len({tuple(np.round(c, 3)) for c in cols})


def single_material(me, mat_path):
    """One material slot named after the content path: the compiler resolves '<name>.vmat'."""
    mat = bpy.data.materials.get(mat_path) or bpy.data.materials.new(mat_path)
    me.materials.clear()
    me.materials.append(mat)
    me.polygons.foreach_set("material_index", [0] * len(me.polygons))
    me.update()


def shade(me, mode, sharp_angle):
    if "custom_normal" in me.attributes:
        me.attributes.remove(me.attributes["custom_normal"])
    if mode == "smooth":
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        try:
            me.set_sharp_from_angle(angle=math.radians(sharp_angle))
        except Exception as exc:  # noqa: BLE001
            log("WARNING set_sharp_from_angle unavailable (%s); using flat shading" % exc)
            me.polygons.foreach_set("use_smooth", [False] * len(me.polygons))
    else:
        me.polygons.foreach_set("use_smooth", [False] * len(me.polygons))
    me.update()


def transfer_weights(ob, source):
    mw = ob.matrix_world
    groups = {}
    for v in ob.data.vertices:
        ws = source.weights_at(mw @ v.co)
        top = sorted(ws.items(), key=lambda kv: -kv[1])[:4]
        total = sum(w for _, w in top)
        if total <= 0.0:
            continue
        for name, w in top:
            g = groups.get(name)
            if g is None:
                g = ob.vertex_groups.get(name) or ob.vertex_groups.new(name=name)
                groups[name] = g
            g.add([v.index], w / total, "REPLACE")


# ----------------------------------------------------------------------------- export / preview
def prune_armature(arm, valid):
    removed = 0
    try:
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        for eb in list(arm.data.edit_bones):
            if eb.name not in valid:
                arm.data.edit_bones.remove(eb)
                removed += 1
        bpy.ops.object.mode_set(mode="OBJECT")
    except Exception as exc:  # noqa: BLE001 - background-mode context failures are survivable here
        log("WARNING could not prune armature bones: %s" % exc)
    return removed


def reset_pose(arm):
    """The glb leaves the armature in a pose; the compiler must see the bind (rest) pose."""
    moved = 0
    for pb in arm.pose.bones:
        if (pb.location.length > 1e-6 or abs(pb.rotation_quaternion.angle) > 1e-6
                or (pb.scale - Vector((1.0, 1.0, 1.0))).length > 1e-6):
            moved += 1
        pb.location = (0.0, 0.0, 0.0)
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)
    arm.data.pose_position = "REST"
    bpy.context.view_layer.update()
    return moved


def bake_scale(arm, meshes, factor):
    """Scale armature and mesh *data* so every object keeps an identity transform.

    The compiler re-fits vertices to bones from the FBX; if the unit scale lives in object
    transforms it applies to bones and vertices inconsistently and limbs come out splayed.
    """
    # Unparent first: applying scale on a parent makes Blender compensate its children,
    # which would scale the meshes a second time.
    for ob in meshes:
        ob.parent = None
        ob.matrix_world = Matrix.Identity(4)
        ob.data.transform(Matrix.Scale(factor, 4))
        ob.data.update()
    for o in bpy.data.objects:
        o.select_set(False)
    arm.scale = (factor, factor, factor)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    arm.select_set(False)
    for ob in meshes:
        ob.parent = arm
        ob.matrix_parent_inverse = Matrix.Identity(4)
        ob.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()


def export_fbx(ob, arm, path, colors):
    for o in bpy.data.objects:
        o.select_set(False)
    if ob.parent is not arm:
        ob.parent = arm
    if not any(m.type == "ARMATURE" for m in ob.modifiers):
        mod = ob.modifiers.new("Armature", "ARMATURE")
        mod.object = arm
    ob.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.export_scene.fbx(
        filepath=path,
        use_selection=True,
        object_types={"ARMATURE", "MESH"},
        use_mesh_modifiers=False,
        mesh_smooth_type="FACE",
        add_leaf_bones=False,
        bake_anim=False,
        colors_type=colors,
        prioritize_active_color=True,
        global_scale=1.0,
        apply_unit_scale=False,
        apply_scale_options="FBX_SCALE_NONE",
        use_armature_deform_only=False,
        axis_forward="-Z",
        axis_up="Y",
        bake_space_transform=False,
    )


def render_preview(objects, out_base, arm=None):
    scene = bpy.context.scene
    try:
        scene.render.engine = "BLENDER_WORKBENCH"
        sh = scene.display.shading
        sh.light = "STUDIO"
        sh.color_type = "VERTEX"
        sh.show_cavity = False
        sh.show_specular_highlight = False
        scene.display.render_aa = "8"
        scene.view_settings.view_transform = "Standard"
    except Exception as exc:  # noqa: BLE001
        log("WARNING workbench setup: %s" % exc)
    pts = []
    for ob in objects:
        pts.extend(ob.matrix_world @ v.co for v in ob.data.vertices)
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    mid = (lo + hi) / 2.0
    size = max((hi - lo).z, (hi - lo).x, (hi - lo).y)
    cam_data = bpy.data.cameras.new("lp_cam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = size * 1.15
    cam = bpy.data.objects.new("lp_cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    scene.render.resolution_x = 700
    scene.render.resolution_y = 900
    scene.render.film_transparent = False
    if scene.world is None:
        scene.world = bpy.data.worlds.new("lp_world")
    scene.world.color = (0.35, 0.35, 0.38)
    # The game reads the colour bytes as sRGB. The attribute holds those byte values as linear numbers
    # (that is what makes the FBX export exact), so the preview gets a copy that means the same on screen.
    temp = []
    for ob in objects:
        me = ob.data
        srcattr = me.color_attributes.active_color
        if srcattr is None or srcattr.domain != "CORNER":
            continue
        tmp = me.color_attributes.new("lp_preview", "BYTE_COLOR", "CORNER")
        srcattr = me.color_attributes[0] if me.color_attributes[0].name != "lp_preview" else srcattr
        for i, d in enumerate(srcattr.data):
            tmp.data[i].color_srgb = d.color
        me.color_attributes.active_color = tmp
        me.color_attributes.render_color_index = len(me.color_attributes) - 1
        temp.append((me, srcattr.name))
    visible = set(objects)
    for o in bpy.data.objects:
        if o.type == "MESH":
            o.hide_render = o not in visible
    written = []
    views = [("front", -25.0, mid, size), ("back", 155.0, mid, size), ("side", 90.0, mid, size)]
    head = arm.data.bones.get("head") if arm is not None else None
    if head is not None:
        # frame from the head joint to the top of the model (helmets and tall hair included)
        hj = arm.matrix_world @ head.head_local
        span = max(size * 0.14, hi.z - hj.z)
        hp = Vector((hj.x, hj.y, hj.z + 0.42 * span))
        views.append(("head", -15.0, hp, span * 1.45))
        views.append(("head34", -50.0, hp, span * 1.45))
        views.append(("headside", -90.0, hp, span * 1.45))
    chest = arm.data.bones.get("spine_2") if arm is not None else None
    if chest is not None:
        # "shade" views: one plain light colour with highlights, so every lighting seam and crease shows
        cp = arm.matrix_world @ chest.head_local + Vector((0.0, 0.0, size * 0.04))
        views += [("shade_front", -20.0, cp, size * 0.42), ("shade_back", 160.0, cp, size * 0.42),
                  ("shade_side", -75.0, cp, size * 0.42)]
    for label, angle, mid, vsize in views:
        plain = label.startswith("shade")
        sh.color_type = "SINGLE" if plain else "VERTEX"
        sh.single_color = (0.75, 0.75, 0.75)
        sh.show_specular_highlight = plain
        cam_data.ortho_scale = vsize * 1.15
        rad = math.radians(angle)
        direction = Vector((math.sin(rad), -math.cos(rad), 0.25)).normalized()
        cam.location = mid + direction * size * 3.0
        cam.rotation_euler = (mid - cam.location).to_track_quat("-Z", "Y").to_euler()
        path = "%s_%s.png" % (out_base, label)
        scene.render.filepath = path
        try:
            bpy.ops.render.render(write_still=True)
            written.append(path)
        except Exception as exc:  # noqa: BLE001
            log("WARNING render %s failed: %s" % (label, exc))
    for me, name in temp:
        me.color_attributes.remove(me.color_attributes["lp_preview"])
        me.color_attributes.active_color = me.color_attributes[name]
        me.color_attributes.render_color_index = 0
    return written


def render_pose_test(objects, out_base, arm):
    """Bend joints and raise the arms, then render, to catch broken skin weights and ugly joins before the game does.

    Writes <out_base>_front/back/side.png (bent joints) and <out_base>_armsup_front/back/side.png.
    """
    from mathutils import Quaternion
    mods = []
    for ob in objects:
        m = ob.modifiers.new("lp_pose", "ARMATURE")
        m.object = arm
        mods.append((ob, m))
    arm.data.pose_position = "POSE"
    written = []

    def snapshot(names):
        out = []
        for name in names:
            pb = arm.pose.bones.get(name)
            if pb is not None:
                pb.rotation_mode = "QUATERNION"
                out.append((pb, pb.rotation_quaternion.copy(), pb.location.copy()))
        return out

    def restore(saved):
        for pb, q, loc in saved:
            pb.rotation_quaternion = q
            pb.location = loc
        bpy.context.view_layer.update()

    # 1. bends about each bone's own axis
    bends = (("arm_lower_L", 1.2), ("arm_upper_R", 0.9), ("leg_upper_L", -0.9), ("leg_lower_L", 1.3),
             ("leg_lower_R", 0.6), ("head", 0.4), ("spine_2", 0.3))
    saved = snapshot([n for n, _a in bends])
    for pb, _q, _loc in saved:
        angle = dict(bends)[pb.name]
        pb.rotation_quaternion = pb.rotation_quaternion @ Quaternion((0.0, 0.0, 1.0), angle)
    bpy.context.view_layer.update()
    written += render_preview(objects, out_base, None)
    restore(saved)

    # 2. both arms raised sideways over the head (rotation about the front-back axis through the shoulder)
    saved = snapshot(["arm_upper_L", "arm_upper_R"])
    for pb, _q, _loc in saved:
        angle = -2.3 if pb.name.endswith("_L") else 2.3
        mat = pb.matrix.copy()
        pivot = mat.translation.copy()
        pb.matrix = (Matrix.Translation(pivot) @ Matrix.Rotation(angle, 4, "Y") @ Matrix.Translation(-pivot) @ mat)
        bpy.context.view_layer.update()
    written += render_preview(objects, out_base + "_armsup", None)
    restore(saved)

    for ob, m in mods:
        ob.modifiers.remove(m)
    bpy.context.view_layer.update()
    return written


# ----------------------------------------------------------------------------- main
def main():
    args = parse_args()
    args.skip_fragments = [f.strip().lower() for f in args.skip_materials.split(",") if f.strip()]
    os.makedirs(args.out_dir, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    # 'BLENDER' keeps each bone's original local axes; other heuristics re-aim bones, and the
    # compiler then re-fits the mesh to differently oriented bones (limbs come out splayed).
    bpy.ops.import_scene.gltf(filepath=args.glb, bone_heuristic=args.bone_heuristic, guess_original_bind_pose=True)

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if len(arms) != 1:
        raise SystemExit("LOWPOLY FAIL: expected one armature in the glb, found %d" % len(arms))
    arm = arms[0]
    valid = set(stock_bone_names(args.stock_vmdl))
    if not valid:
        raise SystemExit("LOWPOLY FAIL: no Bone nodes found in %s" % args.stock_vmdl)
    glb_bones = set(b.name for b in arm.data.bones)
    log("skeleton: glb has %d bones, stock has %d, glb-only %d, stock-only %d" % (
        len(glb_bones), len(valid), len(glb_bones - valid), len(valid - glb_bones)))

    if args.sharp_angle <= 0.0:
        args.sharp_angle = 70.0 if args.method == "loft" else 40.0
    loft_opts = {
        "skip_fragments": args.skip_fragments,
        "sides": per_mesh(args.sides, int, 8)[0],
        "chunk": per_mesh(args.chunk, float, 1.0)[0],
        "decals": per_mesh(args.decals, int, 0)[0],
        "max_rings": per_mesh(args.max_rings, int, 99)[0],
        "pieces": [f.strip().lower() for f in args.piece.split(",") if f.strip()],
        "weights": per_mesh(args.part_weight, float, 1.0)[0],
        "decal_contrast": args.decal_contrast, "decal_grow": args.decal_grow,
        "accent": per_mesh(args.accent, float, 0.3)[1], "accent_by": per_mesh(args.accent, float, 0.3)[0],
        "accent_share": args.accent_share, "stripe": args.stripe, "stripe_run": args.stripe_run, "shade_join": args.shade_join, "small_marks": args.small_marks,
        "ribbons": per_mesh(args.ribbons, int, 0)[0], "ribbon_contrast": args.ribbon_contrast,
        "prop_smooth": args.prop_smooth,
        "despeckle": [f.strip() for f in args.despeckle.split(",") if f.strip()],
        "palette_merge": args.palette_merge, "hue_merge": args.hue_merge, "gradients": args.merge_gradients, "lobes": [f.strip() for f in args.lobes.split(",") if f.strip()], "debug": args.debug, "hips": not args.no_hips, "weld": not args.no_weld, "nose": not args.no_nose, "skirts": not args.no_skirts, "skirt_to": args.skirt_to, "shells": not args.no_shells, "hats": not args.no_hats,
        "features": not args.no_features, "prop_per_bone": args.prop_per_bone,
        "prop_bones": args.prop_bones, "skip_bones": args.skip_bones,
        "force_color": per_mesh(args.force_color, str, "")[0],
        "fade": [f.strip() for f in args.fade.split(",") if f.strip()],
        "shoulders": not args.no_shoulders, "tolerance": args.tolerance, "color_weight": args.color_weight,
        "min_gap": args.min_gap, "palette": args.palette, "region_passes": args.region_passes,
        "black_floor": args.black_floor, "saturation": args.saturation, "lift": args.lift,
        "dark_tint": [float(x) for x in args.dark_tint.split(",")],
    }
    height = 0.0
    if args.method == "loft":
        zs = []
        for pair in [p for p in args.map.split(",") if p.strip()]:
            for n in pair.split("=", 1)[1].split("+"):
                o = find_object(n)
                zs.extend((o.matrix_world @ v.co).z for v in o.data.vertices)
        height = max(zs) - min(zs)
        log("hero height %.3f" % height)

    budgets, default_budget = per_mesh(args.budget, int, 0)
    voxels, default_voxel = per_mesh(args.voxel, float, 0.0)
    protect = [f.strip().lower() for f in args.protect.split(",") if f.strip()]

    report = {"name": args.name, "method": args.method, "meshes": [], "skeleton": {
        "glb_only_bones": sorted(glb_bones - valid), "stock_only_bones": sorted(valid - glb_bones)}}
    results = []
    for pair in [p for p in args.map.split(",") if p.strip()]:
        stock_name, src_names = pair.split("=", 1)
        sources = [find_object(n) for n in src_names.split("+")]
        src_tris = sum(tri_count(o.data) for o in sources)
        entry = {"stock_mesh": stock_name, "source": [o.name for o in sources], "source_triangles": src_tris}

        if args.method == "keep":
            if len(sources) != 1:
                raise SystemExit("LOWPOLY FAIL: --method keep needs exactly one glb object per stock mesh")
            ob = sources[0]
            entry["remapped"] = remap_groups(ob, arm, valid)
            limit_and_normalise(ob)
            if not ob.data.color_attributes:
                src = Source([ob], valid, arm, args.gamma, [])
                entry["colors"] = paint_faces(ob, src, args.palette, args.region_passes)
        elif args.method == "loft":
            budget = budgets.get(stock_name, default_budget)
            entry["budget"] = budget
            # the loft sets its own lighting normals; shade() would replace them with angle-split ones
            ob = lowpoly_loft.build(sources, arm, valid, stock_name, budget, height, loft_opts, entry, log)
        else:
            src = Source(sources, valid, arm, args.gamma, args.skip_fragments)
            entry["skipped_materials"] = sorted(set(src.skipped))
            budget = budgets.get(stock_name, default_budget)
            entry["budget"] = budget
            if args.method == "remesh":
                size = max(bbox_diag(o) for o in sources)
                voxel = voxels.get(stock_name, default_voxel) or min(0.03, max(0.005, size / 110.0))
                ob = build_remeshed(sources, src, stock_name, voxel, budget, args, protect, entry)
            else:
                ob = new_object("lp_" + stock_name, joined_bmesh(sources, args.skip_fragments))
                reduce_to_budget(ob, budget, src, protect, args.protect_strength)
                triangulate(ob)
            transfer_weights(ob, src)
            entry["colors"] = paint_faces(ob, src, args.palette, args.region_passes)
            shade(ob.data, args.shade, args.sharp_angle)

        single_material(ob.data, args.material)
        entry["triangles"] = tri_count(ob.data)
        entry["vertices"] = len(ob.data.vertices)
        entry["bones_used"] = len([g for g in ob.vertex_groups if g.name in valid])
        results.append((stock_name, ob, entry))
        log("mesh %-14s %7d -> %6d triangles, %d bones used" % (stock_name, src_tris, entry["triangles"], entry["bones_used"]))

    previews = []
    if args.preview:
        previews = render_preview([ob for _n, ob, _e in results], os.path.join(args.out_dir, args.name + "_preview"), arm)
        if args.method == "loft":
            previews += render_pose_test([ob for _n, ob, _e in results], os.path.join(args.out_dir, args.name + "_pose"), arm)

    if args.save_base:
        for stock_name, ob, _e in results:
            ob.name = "lp_" + stock_name
            ob["lp_stock_mesh"] = stock_name
        bpy.context.scene["lp_base"] = json.dumps({
            "name": args.name, "material": args.material, "data_scale": args.data_scale,
            "fbx_colors": args.fbx_colors, "stock_vmdl": os.path.abspath(args.stock_vmdl),
            "meshes": [n for n, _ob, _e in results]})
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(args.save_base), compress=True)
        log("base saved: %s" % args.save_base)

    report["armature_bones_pruned"] = prune_armature(arm, valid)
    report["posed_bones_reset"] = reset_pose(arm)
    bake_scale(arm, [ob for _n, ob, _e in results], args.data_scale)
    for stock_name, ob, entry in results:
        path = os.path.join(args.out_dir, "%s_%s.fbx" % (args.name, stock_name))
        export_fbx(ob, arm, path, args.fbx_colors)
        entry["fbx"] = path
        report["meshes"].append(entry)
    report["previews"] = previews
    report["triangles"] = sum(e["triangles"] for e in report["meshes"])
    with open(os.path.join(args.out_dir, args.name + "_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
    log("PASS %s: %d triangles in %d mesh(es)" % (args.name, report["triangles"], len(report["meshes"])))


if __name__ == "__main__":      # hero_parts.py imports this file for its export functions
    main()
