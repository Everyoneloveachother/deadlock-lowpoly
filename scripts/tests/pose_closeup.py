"""Close-up of a compiled hero, at rest or in a stock animation pose, as the game draws it: back faces hidden,
so a missing triangle shows as a hole, and with the triangle edges drawn unless --nowire.

The centre and the camera directions are given in rest-pose coordinates (Z up, the hero faces -Y, his left is
+X) and are carried into the pose by one bone (--frame, default spine_3), so "from behind the left shoulder"
stays that whatever way the animation turns the body. For a part on a limb, name a bone of that limb.
anim_glb.py is the whole-body check; this is for looking at one join, badge or strap.

blender -b --factory-startup --python pose_closeup.py -- --cand <check glb> --out <absolute base>
        --centre=x,y,z --scale <picture height> --views=name=dx/dy/dz,name=dx/dy/dz
        [--stock <anim glb> --shot action:frame] [--frame bone] [--nowire] [--res 1100] [--skin-only]
        [--light rim.sl --exposure 1.6  (hard light, brightened: folds show as they do in the game)]
Write --centre= and --views= with the equals sign: a value starting with a minus is otherwise read as an option."""
import argparse, sys
import bpy
from mathutils import Vector
argv = sys.argv[sys.argv.index("--") + 1:]
ap = argparse.ArgumentParser()
ap.add_argument("--cand", required=True); ap.add_argument("--out", required=True)
ap.add_argument("--centre", required=True); ap.add_argument("--scale", type=float, default=1.0)
ap.add_argument("--views", required=True); ap.add_argument("--stock", default=""); ap.add_argument("--shot", default="")
ap.add_argument("--res", type=int, default=1100); ap.add_argument("--nowire", action="store_true")
ap.add_argument("--light", default=""); ap.add_argument("--frame", default="spine_3"); ap.add_argument("--exposure", type=float, default=0.0)
ap.add_argument("--skin-only", action="store_true", help="show only the biggest connected piece of each mesh (the skin, without the parts lying on it)")
ap.add_argument("--pieces", type=int, default=1, help="with --skin-only: keep this many of the biggest pieces (3 = trunk and both arms of a hero whose arms are split off)")
a = ap.parse_args(argv)
bpy.ops.wm.read_factory_settings(use_empty=True)
s_arm = None
if a.stock:
    bpy.ops.import_scene.gltf(filepath=a.stock, bone_heuristic="BLENDER", guess_original_bind_pose=True)
    s_arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
    for o in bpy.data.objects:
        if o.type == "MESH":
            o.hide_render = True
before = set(bpy.data.objects)
bpy.ops.import_scene.gltf(filepath=a.cand, bone_heuristic="BLENDER", guess_original_bind_pose=True)
new = [o for o in bpy.data.objects if o not in before]
obs = [o for o in new if o.type == "MESH" and "Icosphere" not in o.name]
for o in new:
    if o.type == "MESH" and o not in obs:
        o.hide_render = True
if a.skin_only:
    import bmesh
    for o in obs:
        if "body" not in o.name:
            o.hide_render = True
            continue
        bm = bmesh.new(); bm.from_mesh(o.data)
        key, group = {}, {}
        for v in bm.verts:
            group[v.index] = key.setdefault(tuple(round(c, 4) for c in v.co), v.index)
        parent = {g: g for g in set(group.values())}
        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]; x = parent[x]
            return x
        for f in bm.faces:
            g = [find(group[v.index]) for v in f.verts]
            for x in g[1:]:
                parent[find(x)] = find(g[0])
        size = {}
        for f in bm.faces:
            r = find(group[f.verts[0].index]); size[r] = size.get(r, 0) + 1
        keep = set(sorted(size, key=size.get, reverse=True)[:a.pieces])
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if find(group[f.verts[0].index]) not in keep], context="FACES")
        bm.to_mesh(o.data); bm.free()
    obs = [o for o in obs if not o.hide_render]
black = bpy.data.materials.new("black")
for o in obs:
    me = o.data
    src = me.color_attributes.active_color
    if src is not None:
        tmp = me.color_attributes.new("lp_preview", "BYTE_COLOR", src.domain)
        for i, d in enumerate(me.color_attributes[0].data):
            tmp.data[i].color_srgb = d.color
        me.color_attributes.active_color = tmp
    if s_arm is not None:
        for m in list(o.modifiers):
            if m.type == "ARMATURE":
                o.modifiers.remove(m)
        o.parent = None
        o.matrix_world = o.matrix_world
        o.modifiers.new("a", "ARMATURE").object = s_arm
    if not a.nowire:
        w = o.copy(); w.data = o.data.copy()
        bpy.context.scene.collection.objects.link(w)
        wm = w.modifiers.new("w", "WIREFRAME"); wm.thickness = 0.0025; wm.use_replace = True
        w["wire"] = 1
scene = bpy.context.scene
if s_arm is not None and a.shot:
    name, frame = a.shot.split(":")
    acts = {x.name: x for x in bpy.data.actions}; act = acts.get(name) or [x for n, x in acts.items() if n.endswith(name)][0]
    s_arm.animation_data_create(); s_arm.animation_data.action = act
    if hasattr(s_arm.animation_data, "action_slot") and act.slots:
        s_arm.animation_data.action_slot = act.slots[0]
    scene.frame_set(int(frame))
scene.render.engine = "BLENDER_WORKBENCH"
sh = scene.display.shading
sh.light = "STUDIO"
if a.light:
    sh.studio_light = a.light
sh.show_cavity = False; sh.show_specular_highlight = False; sh.show_backface_culling = True
sh.color_type = "VERTEX"
scene.display.render_aa = "8"
scene.view_settings.view_transform = "Standard"; scene.view_settings.exposure = a.exposure
scene.world = bpy.data.worlds.new("w"); scene.world.color = (0.55, 0.55, 0.58)
scene.render.resolution_x = scene.render.resolution_y = a.res
for o in bpy.data.objects:
    if o.get("wire"):
        me = o.data
        for attr in list(me.color_attributes):
            me.color_attributes.remove(attr)
        c = me.color_attributes.new("lp_preview", "BYTE_COLOR", "CORNER")
        for d in c.data:
            d.color = (0.0, 0.0, 0.0, 1.0)
        me.color_attributes.active_color = c
cd = bpy.data.cameras.new("c"); cd.type = "ORTHO"; cd.ortho_scale = a.scale
cam = bpy.data.objects.new("c", cd); scene.collection.objects.link(cam); scene.camera = cam
centre = Vector([float(x) for x in a.centre.split(",")])
M = None
if s_arm is not None and a.shot:
    pb = s_arm.pose.bones[a.frame]
    M = s_arm.matrix_world @ pb.matrix @ pb.bone.matrix_local.inverted() @ s_arm.matrix_world.inverted()
    centre = M @ centre
for v in a.views.split(","):
    name, d = v.split("=")
    dv = Vector([float(x) for x in d.split("/")]).normalized()
    if M is not None:
        dv = (M.to_3x3() @ dv).normalized()
    cam.location = centre + dv * 8.0
    cam.rotation_euler = (centre - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = "%s_%s.png" % (a.out, name)
    bpy.ops.render.render(write_still=True)
    print("WIRE wrote", scene.render.filepath)
