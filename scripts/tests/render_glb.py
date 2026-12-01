"""Render a glb (for example the one Source 2 Viewer exports from a compiled .vmdl_c) the way the game lights
it: with the normals stored in the file. Used to confirm that the generator's lighting survives the compile.

  blender -b --factory-startup --python render_glb.py -- model.glb out_base [skip_name_fragment,...]

Writes out_base_shade_front.png, _shade_back.png, _shade_side.png (plain grey, highlights on) and
out_base_colour_front.png (vertex colours shown as the game reads them).
"""
import math
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
skip = [f for f in (argv[2].split(",") if len(argv) > 2 else ["Icosphere"]) if f]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=argv[0], bone_heuristic="BLENDER", guess_original_bind_pose=True)
objs = [o for o in bpy.data.objects if o.type == "MESH" and not any(f in o.name for f in skip)]
for o in bpy.data.objects:
    if o.type == "MESH":
        o.hide_render = o not in objs
scene = bpy.context.scene
scene.render.engine = "BLENDER_WORKBENCH"
sh = scene.display.shading
sh.light = "STUDIO"
sh.show_cavity = False
scene.display.render_aa = "8"
scene.view_settings.view_transform = "Standard"
pts = []
for o in objs:
    pts.extend(o.matrix_world @ v.co for v in o.data.vertices)
lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
size = max((hi - lo).z, (hi - lo).x, (hi - lo).y)
upper = Vector(((lo.x + hi.x) / 2.0, (lo.y + hi.y) / 2.0, lo.z + 0.74 * (hi - lo).z))
cam_data = bpy.data.cameras.new("c")
cam_data.type = "ORTHO"
cam = bpy.data.objects.new("c", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam
scene.render.resolution_x = 700
scene.render.resolution_y = 900
if scene.world is None:
    scene.world = bpy.data.worlds.new("w")
scene.world.color = (0.35, 0.35, 0.38)
for o in objs:      # glb colours arrive as sRGB bytes read as linear: show them as the game does
    me = o.data
    src = me.color_attributes.active_color
    if src is not None and src.domain in ("CORNER", "POINT"):
        tmp = me.color_attributes.new("lp_preview", "BYTE_COLOR", src.domain)
        for i, d in enumerate(me.color_attributes[0].data):
            tmp.data[i].color_srgb = d.color
        me.color_attributes.active_color = tmp
for label, angle, mid, vsize, plain in (("shade_front", -20.0, upper, size * 0.42, True),
                                        ("shade_back", 160.0, upper, size * 0.42, True),
                                        ("shade_side", -75.0, upper, size * 0.42, True),
                                        ("colour_front", -25.0, (lo + hi) / 2.0, size, False)):
    sh.color_type = "SINGLE" if plain else "VERTEX"
    sh.single_color = (0.75, 0.75, 0.75)
    sh.show_specular_highlight = plain
    cam_data.ortho_scale = vsize * 1.15
    rad = math.radians(angle)
    d = Vector((math.sin(rad), -math.cos(rad), 0.25)).normalized()
    cam.location = mid + d * size * 3.0
    cam.rotation_euler = (mid - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = "%s_%s.png" % (argv[1], label)
    bpy.ops.render.render(write_still=True)
print("RENDER_GLB done")
