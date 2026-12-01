"""Print what this Blender build offers for the pipeline. Run:
  blender -b --factory-startup --python probe_blender.py -- <optional.glb>
"""
import sys

import bpy

print("PROBE blender", bpy.app.version_string)
for op in ("import_scene.gltf", "export_scene.fbx", "export_scene.gltf", "wm.obj_export", "wm.fbx_import", "import_scene.fbx"):
    mod, name = op.split(".")
    print("PROBE op %-22s %s" % (op, hasattr(getattr(bpy.ops, mod), name) and name in dir(getattr(bpy.ops, mod))))

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if argv:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=argv[0])
    for ob in bpy.data.objects:
        line = "PROBE obj %-34s type=%-9s parent=%s" % (ob.name, ob.type, ob.parent.name if ob.parent else None)
        if ob.type == "MESH":
            me = ob.data
            line += " verts=%d polys=%d vgroups=%d colors=%s uv=%d mats=%s" % (
                len(me.vertices), len(me.polygons), len(ob.vertex_groups),
                [(a.name, a.domain, a.data_type) for a in me.color_attributes],
                len(me.uv_layers), [m.name if m else None for m in me.materials])
            line += " scale=%s loc=%s rot=%s" % (tuple(round(v, 4) for v in ob.scale), tuple(round(v, 3) for v in ob.location), tuple(round(v, 3) for v in ob.rotation_euler))
            xs = [v.co.x for v in me.vertices]; ys = [v.co.y for v in me.vertices]; zs = [v.co.z for v in me.vertices]
            line += " bounds=(%.3f..%.3f, %.3f..%.3f, %.3f..%.3f)" % (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))
        if ob.type == "ARMATURE":
            line += " bones=%d scale=%s rot=%s" % (len(ob.data.bones), tuple(round(v, 4) for v in ob.scale), tuple(round(v, 3) for v in ob.rotation_euler))
        print(line)
    print("PROBE unit scale_length=%s system=%s" % (bpy.context.scene.unit_settings.scale_length, bpy.context.scene.unit_settings.system))
