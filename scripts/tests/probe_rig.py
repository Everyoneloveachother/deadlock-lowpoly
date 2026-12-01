"""Print a glb's bone tree with the surface area each bone dominates, per mesh object and material,
and optionally render the textured stock model for reference (Blender headless).
  blender -b --factory-startup --python probe_rig.py -- model.glb [out_png_base]
"""
import math
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=argv[0], bone_heuristic="BLENDER", guess_original_bind_pose=True)
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
area = {}
per_obj = {}
for ob in bpy.data.objects:
    if ob.type != "MESH":
        continue
    me = ob.data
    names = [g.name for g in ob.vertex_groups]
    dom = []
    for v in me.vertices:
        best = None
        for g in v.groups:
            if best is None or g.weight > best[0]:
                best = (g.weight, names[g.group])
        dom.append(best[1] if best else None)
    lo = Vector((1e9, 1e9, 1e9)); hi = -lo
    for v in me.vertices:
        w = ob.matrix_world @ v.co
        lo = Vector((min(lo.x, w.x), min(lo.y, w.y), min(lo.z, w.z)))
        hi = Vector((max(hi.x, w.x), max(hi.y, w.y), max(hi.z, w.z)))
    mats = {}
    for p in me.polygons:
        votes = {}
        for vi in p.vertices:
            votes[dom[vi]] = votes.get(dom[vi], 0) + 1
        b = max(votes.items(), key=lambda kv: kv[1])[0]
        area[b] = area.get(b, 0.0) + p.area
        per_obj.setdefault(ob.name, {})
        per_obj[ob.name][b] = per_obj[ob.name].get(b, 0.0) + p.area
        mn = me.materials[p.material_index].name if me.materials else "?"
        mats[mn] = mats.get(mn, 0.0) + p.area
    print("RIG object %-22s polys=%-7d min=(%.2f %.2f %.2f) max=(%.2f %.2f %.2f)" % (
        ob.name, len(me.polygons), lo.x, lo.y, lo.z, hi.x, hi.y, hi.z))
    for mn, a in sorted(mats.items(), key=lambda kv: -kv[1]):
        print("RIG    material %-40s area=%.4f" % (mn, a))


def walk(b, depth):
    h = arm.matrix_world @ b.head_local
    owners = ",".join(sorted(o.split(".")[-1] for o, d in per_obj.items() if d.get(b.name, 0.0) > 0.0))
    print("RIG bone %s%-34s head=(%6.3f %6.3f %6.3f) area=%.4f %s" % (
        "  " * depth, b.name, h.x, h.y, h.z, area.get(b.name, 0.0), owners))
    for c in b.children:
        walk(c, depth + 1)


for b in arm.data.bones:
    if b.parent is None:
        walk(b, 0)

if len(argv) > 1:
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "FLAT"
    sh.color_type = "TEXTURE"
    pts = []
    for ob in bpy.data.objects:
        if ob.type == "MESH":
            pts.extend(ob.matrix_world @ v.co for v in ob.data.vertices)
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    cam_data = bpy.data.cameras.new("c"); cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("c", cam_data); scene.collection.objects.link(cam); scene.camera = cam
    scene.render.resolution_x = 700; scene.render.resolution_y = 900
    if scene.world is None:
        scene.world = bpy.data.worlds.new("w")
    scene.world.color = (0.35, 0.35, 0.38)
    views = [("front", -25.0, None), ("back", 155.0, None), ("side", 90.0, None), ("left", -90.0, None),
             ("head", -20.0, "head")]
    for label, angle, focus in views:
        mid = (lo + hi) / 2.0
        size = max((hi - lo).z, (hi - lo).x, (hi - lo).y)
        if focus:
            hb = arm.data.bones.get(focus)
            if hb is None:
                continue
            mid = arm.matrix_world @ hb.head_local + Vector((0, 0, 0.08))
            size = 0.45
        cam_data.ortho_scale = size * 1.15
        rad = math.radians(angle)
        d = Vector((math.sin(rad), -math.cos(rad), 0.25 if not focus else 0.05)).normalized()
        cam.location = mid + d * 5.0
        cam.rotation_euler = (mid - cam.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = "%s_%s.png" % (argv[1], label)
        bpy.ops.render.render(write_still=True)
