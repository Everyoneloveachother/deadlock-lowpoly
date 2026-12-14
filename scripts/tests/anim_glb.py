"""Put a compiled hero glb into poses from the stock model's own animations and render it: the check for how
parts and joins behave in motion (the rest-pose sheets cannot show it).

The stock glb with animations is made once per game build (reads the game pak, writes into cache):
  Source2Viewer-CLI.exe -i <game>\\citadel\\pak01_dir.vpk -f models/<path>/<hero>.vmdl_c -d --gltf_export_format glb
      --gltf_animation_list "weapon_run_n,weapon_crouch_run_n,weapon_crouch_idle,weapon_stand_idle" -o cache\\<build>\\stock\\glb_anim

blender -b --factory-startup --python anim_glb.py -- --stock <anim glb> --cand <check glb> --out <absolute base>
   --shots action:frame,action:frame [--views back,rq,lq,front,side,rside,fq,low,hi_back,hi_rback,hi_fq,hi_rfq,hi_side,hi_rside] [--who cand,stock]
   [--zoom=dx,dy,dz,scale  (centre offset from the pelvis, picture height in metres)] [--grey] [--res 900]
   [--light rim.sl  (hard light: creases and panels show as they do in the game)]
Without --shots it only lists the actions and their frame ranges."""
import argparse, sys
import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
ap = argparse.ArgumentParser()
ap.add_argument("--stock", required=True)
ap.add_argument("--cand", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--shots", default="")
ap.add_argument("--views", default="back,rq,lq,front")
ap.add_argument("--who", default="cand")
ap.add_argument("--zoom", default="")
ap.add_argument("--grey", action="store_true")
ap.add_argument("--res", type=int, default=760)
ap.add_argument("--light", default="", help="a Workbench studio light, e.g. rim.sl: hard light that shows creases")
args = ap.parse_args(argv)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=args.stock, bone_heuristic="BLENDER", guess_original_bind_pose=True)
s_arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
s_obs = [o for o in bpy.data.objects if o.type == "MESH" and "Icosphere" not in o.name]
before = set(bpy.data.objects)
bpy.ops.import_scene.gltf(filepath=args.cand, bone_heuristic="BLENDER", guess_original_bind_pose=True)
new = [o for o in bpy.data.objects if o not in before]
c_arm = [o for o in new if o.type == "ARMATURE"][0]
c_obs = [o for o in new if o.type == "MESH" and "Icosphere" not in o.name]
worst = 0.0
for b in c_arm.data.bones:
    sb = s_arm.data.bones.get(b.name)
    if sb is not None:
        worst = max(worst, ((c_arm.matrix_world @ b.head_local) - (s_arm.matrix_world @ sb.head_local)).length)
print("ANIM rest pose difference between the two skeletons: %.5f" % worst)
for o in c_obs:
    me = o.data
    src = me.color_attributes.active_color
    if src is not None:
        tmp = me.color_attributes.new("lp_preview", "BYTE_COLOR", src.domain)
        for i, d in enumerate(me.color_attributes[0].data):
            tmp.data[i].color_srgb = d.color
        me.color_attributes.active_color = tmp
    for m in list(o.modifiers):
        if m.type == "ARMATURE":
            o.modifiers.remove(m)
    o.parent = None
    o.matrix_world = o.matrix_world
    m = o.modifiers.new("a", "ARMATURE")
    m.object = s_arm
acts = {a.name: a for a in bpy.data.actions}
print("ANIM actions:", ", ".join("%s[%d-%d]" % (a.name, a.frame_range[0], a.frame_range[1]) for a in bpy.data.actions))
scene = bpy.context.scene
scene.render.engine = "BLENDER_WORKBENCH"
sh = scene.display.shading
sh.light = "STUDIO"
if args.light:
    sh.studio_light = args.light
sh.show_cavity = False
sh.show_specular_highlight = bool(args.grey)
scene.display.render_aa = "8"
scene.view_settings.view_transform = "Standard"
scene.world = bpy.data.worlds.new("w")
scene.world.color = (0.35, 0.35, 0.38)
scene.render.resolution_x = args.res
scene.render.resolution_y = args.res
cd = bpy.data.cameras.new("c")
cd.type = "ORTHO"
cam = bpy.data.objects.new("c", cd)
scene.collection.objects.link(cam)
scene.camera = cam
VIEWS = {"back": (0.0, 1.0, 0.25), "rq": (-0.75, 0.75, 0.3), "lq": (0.75, 0.75, 0.3), "front": (0.0, -1.0, 0.1),
         "side": (1.0, 0.0, 0.1), "rside": (-1.0, 0.0, 0.1), "fq": (0.7, -0.7, 0.2), "low": (0.5, -0.8, -0.3),
         # the game camera: behind or in front, well above the shoulder
         "hi_back": (0.35, 1.0, 0.75), "hi_rback": (-0.35, 1.0, 0.75), "hi_fq": (0.7, -0.7, 0.8), "hi_rfq": (-0.7, -0.7, 0.8),
         "hi_side": (1.0, -0.15, 0.6), "hi_rside": (-1.0, -0.15, 0.6)}
if not args.shots:
    sys.exit(0)
for shot in args.shots.split(","):
    name, frame = shot.split(":")
    act = acts.get(name) or [a for n, a in acts.items() if n.endswith(name)][0]
    s_arm.animation_data_create()
    s_arm.animation_data.action = act
    if hasattr(s_arm.animation_data, "action_slot") and act.slots:
        s_arm.animation_data.action_slot = act.slots[0]
    scene.frame_set(int(frame))
    bpy.context.view_layer.update()
    hip = s_arm.matrix_world @ s_arm.pose.bones["pelvis"].head
    centre, scale = Vector((hip.x, hip.y, hip.z + 0.35)), 3.0
    if args.zoom:
        z = [float(x) for x in args.zoom.split(",")]
        centre, scale = Vector((hip.x + z[0], hip.y + z[1], hip.z + z[2])), z[3]
    for who in args.who.split(","):
        for o in bpy.data.objects:
            o.hide_render = o not in (c_obs if who == "cand" else s_obs)
        sh.color_type = "SINGLE" if (args.grey or who == "stock") else "VERTEX"
        sh.single_color = (0.6, 0.6, 0.6)
        for v in args.views.split(","):
            dv = Vector(VIEWS[v]).normalized()
            cd.ortho_scale = scale
            cam.location = centre + dv * 8.0
            cam.rotation_euler = (centre - cam.location).to_track_quat("-Z", "Y").to_euler()
            scene.render.filepath = "%s_%s%s_%s_%s%s.png" % (args.out, name, frame, who, v, "_grey" if args.grey else "")
            bpy.ops.render.render(write_still=True)
            print("ANIM wrote", scene.render.filepath)
