"""Side-by-side pictures of several versions of one hero, each from exactly the same cameras.

  blender -b --factory-startup --python compare_sheet.py -- --out <path base>
          --col stock=<stock glb with materials>:texture --col current=<glb>:vertex --col candidate=<glb>:vertex
          [--views front,threeq,back,side,head_front,head_34,head_side,torso,gun]
          [--view neck=0,-1,0:0,0,2.3:0.9 ...]   (extra cameras; name them in --views to render them)

Every column is a glb exported by Source 2 Viewer (the stock model, or a compiled .vmdl_c of ours), so all are in
the same bind pose, at the same scale, lit by the same lamp. Cameras are framed on the FIRST column only, so a
model that is too big, too small or shifted shows as such. Columns appear left to right in the order given.
Writes <out>_<view>.png. "texture" shows a model's textures, "vertex" its vertex colours as the game reads them,
"grey" plain grey with highlights (shape and lighting only).
"""
import argparse
import sys

import bpy
import numpy as np
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True)
ap.add_argument("--col", action="append", required=True)
ap.add_argument("--views", default="front,threeq,back,side,head_front,head_34,head_side,torso,gun")
ap.add_argument("--view", action="append", default=[],
                help="an extra camera: name=dx,dy,dz:cx,cy,cz:size[:cut] (side the camera is on, centre, width in metres; "
                     "cut = a section through the centre)")
ap.add_argument("--skip", default="Icosphere")
ap.add_argument("--width", type=int, default=640)
ap.add_argument("--height", type=int, default=820)
args = ap.parse_args(argv)
skip = [s for s in args.skip.split(",") if s]

bpy.ops.wm.read_factory_settings(use_empty=True)
cols = []
for spec in args.col:
    label, rest = spec.split("=", 1)
    path, _, mode = rest.rpartition(":")
    if mode not in ("texture", "vertex", "grey"):
        path, mode = rest, "vertex"
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path, bone_heuristic="BLENDER", guess_original_bind_pose=True)
    new = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in new if o.type == "MESH" and not any(s in o.name for s in skip)]
    arms = [o for o in new if o.type == "ARMATURE"]
    if not meshes:
        raise SystemExit("SHEET FAIL: no mesh in %s" % path)
    if mode == "vertex":
        for o in meshes:        # glb colours arrive as sRGB bytes read as linear: show them as the game does
            me = o.data
            src = me.color_attributes.active_color
            if src is not None and src.domain in ("CORNER", "POINT"):
                tmp = me.color_attributes.new("lp_preview", "BYTE_COLOR", src.domain)
                for i, d in enumerate(me.color_attributes[0].data):
                    tmp.data[i].color_srgb = d.color
                me.color_attributes.active_color = tmp
    cols.append({"label": label, "meshes": meshes, "arm": arms[0] if arms else None, "mode": mode,
                 "tris": sum(len(p.vertices) - 2 for o in meshes for p in o.data.polygons)})
    print("SHEET column %-10s %-7s %7d triangles in %d mesh object(s)" % (label, mode, cols[-1]["tris"], len(meshes)))


def bounds(objs):
    pts = np.array([(o.matrix_world @ v.co)[:] for o in objs for v in o.data.vertices])
    return Vector(pts.min(axis=0)), Vector(pts.max(axis=0))


ref = cols[0]
lo, hi = bounds(ref["meshes"])
mid = (lo + hi) / 2.0
size = max(hi - lo)
views = {
    "front": ((0.0, -1.0, 0.0), mid, size),
    "threeq": ((0.62, -0.78, 0.12), mid, size),
    "back": ((0.0, 1.0, 0.0), mid, size),
    "side": ((1.0, 0.0, 0.0), mid, size),
}
arm = ref["arm"]
if arm is not None and arm.data.bones.get("head") is not None:
    hj = arm.matrix_world @ arm.data.bones["head"].head_local
    span = max(size * 0.14, hi.z - hj.z)
    hp = Vector((hj.x, hj.y, hj.z + 0.38 * span))
    views["head_front"] = ((0.0, -1.0, 0.0), hp, span * 1.75)
    views["head_34"] = ((0.6, -0.8, 0.12), hp, span * 1.75)
    views["head_side"] = ((1.0, 0.0, 0.0), hp, span * 1.75)
if arm is not None and arm.data.bones.get("spine_1") is not None:
    cp = arm.matrix_world @ arm.data.bones["spine_1"].head_local
    views["torso"] = ((0.0, -1.0, 0.0), Vector((0.0, cp.y, cp.z + 0.06 * size)), size * 0.5)
    views["torso_back"] = ((0.0, 1.0, 0.0), Vector((0.0, cp.y, cp.z + 0.06 * size)), size * 0.5)
guns = [o for o in ref["meshes"] if "gun" in o.name.lower()]
if guns:
    glo, ghi = bounds(guns)
    views["gun"] = ((-1.0, -0.25, 0.1), (glo + ghi) / 2.0, max(ghi - glo) * 1.15)

cuts = set()
for spec in args.view:
    vname, rest = spec.split("=", 1)
    f = rest.split(":")
    views[vname] = (tuple(float(x) for x in f[0].split(",")), Vector([float(x) for x in f[1].split(",")]), float(f[2]) / 1.12)
    if len(f) > 3 and f[3] == "cut":                 # a section: hide everything in front of the centre
        cuts.add(vname)

scene = bpy.context.scene
scene.render.engine = "BLENDER_WORKBENCH"
sh = scene.display.shading
sh.light = "STUDIO"
sh.show_cavity = False
sh.show_specular_highlight = False
scene.display.render_aa = "8"
scene.view_settings.view_transform = "Standard"
scene.world = bpy.data.worlds.new("w")
scene.world.color = (0.35, 0.35, 0.38)
scene.render.film_transparent = False
scene.render.resolution_x = args.width
scene.render.resolution_y = args.height
cam_data = bpy.data.cameras.new("c")
cam_data.type = "ORTHO"
cam = bpy.data.objects.new("c", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam

all_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
for name in [v.strip() for v in args.views.split(",") if v.strip()]:
    if name not in views:
        print("SHEET note: view %s is not available for this model" % name)
        continue
    d, centre, vsize = views[name]
    direction = Vector(d).normalized()
    cam_data.ortho_scale = vsize * 1.12
    cam.location = Vector(centre) + direction * size * 3.0
    cam_data.clip_start = size * 3.0 if name in cuts else 0.1
    cam.rotation_euler = (Vector(centre) - cam.location).to_track_quat("-Z", "Y").to_euler()
    tiles = []
    for col in cols:
        for o in all_meshes:
            o.hide_render = o not in col["meshes"]
        sh.color_type = {"texture": "TEXTURE", "vertex": "VERTEX", "grey": "SINGLE"}[col["mode"]]
        sh.single_color = (0.6, 0.6, 0.6)
        sh.show_specular_highlight = col["mode"] == "grey"
        path = "%s_%s_%s.png" % (args.out, name, col["label"])
        scene.render.filepath = path
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(path)
        w, h = img.size
        buf = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        tiles.append(buf.reshape(h, w, 4))
        bpy.data.images.remove(img)
    gap = np.ones((tiles[0].shape[0], 6, 4), dtype=np.float32)
    row = []
    for i, t in enumerate(tiles):
        if i:
            row.append(gap)
        row.append(t)
    both = np.concatenate(row, axis=1)
    out = bpy.data.images.new("sheet", width=both.shape[1], height=both.shape[0], alpha=True)
    out.pixels.foreach_set(both.reshape(-1))
    out.filepath_raw = "%s_%s.png" % (args.out, name)
    out.file_format = "PNG"
    out.save()
    bpy.data.images.remove(out)
    print("SHEET wrote %s_%s.png" % (args.out, name))
print("SHEET done: columns left to right: %s" % ", ".join(c["label"] for c in cols))
