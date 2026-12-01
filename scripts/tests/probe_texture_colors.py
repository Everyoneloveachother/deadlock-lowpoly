"""Print the average colour of every base-colour texture a glb uses (Blender headless).
  blender -b --factory-startup --python probe_texture_colors.py -- model.glb
Values are the stored sRGB bytes / 255, averaged over texels (alpha-weighted when present).
"""
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=argv[0])
seen = set()
for ob in bpy.data.objects:
    if ob.type != "MESH":
        continue
    me = ob.data
    counts = {}
    for p in me.polygons:
        counts[p.material_index] = counts.get(p.material_index, 0) + p.area
    total = sum(counts.values()) or 1.0
    for idx, mat in enumerate(me.materials):
        if mat is None:
            continue
        img = None
        flat = None
        if mat.use_nodes:
            for node in mat.node_tree.nodes:
                if node.type == "BSDF_PRINCIPLED":
                    inp = node.inputs["Base Color"]
                    flat = tuple(round(v, 3) for v in inp.default_value[:3])
                    if inp.links:
                        src = inp.links[0].from_node
                        hops = 0
                        while src and src.type != "TEX_IMAGE" and hops < 6:
                            nxt = None
                            for i2 in src.inputs:
                                if i2.links:
                                    nxt = i2.links[0].from_node
                                    break
                            src = nxt
                            hops += 1
                        if src and src.type == "TEX_IMAGE":
                            img = src.image
        line = "TEXPROBE %-18s mat=%-34s area=%4.1f%%" % (ob.name, mat.name, 100.0 * counts.get(idx, 0.0) / total)
        if img is not None and img.size[0] > 0:
            w, h = img.size
            buf = np.empty(w * h * img.channels, dtype=np.float32)
            img.pixels.foreach_get(buf)
            arr = buf.reshape(-1, img.channels)
            rgb = arr[:, :3]
            mean = rgb.mean(axis=0)
            med = np.median(rgb, axis=0)
            line += " image=%s %dx%d mean=(%.3f, %.3f, %.3f) median=(%.3f, %.3f, %.3f)" % (
                img.name, w, h, mean[0], mean[1], mean[2], med[0], med[1], med[2])
        else:
            line += " no image, base colour %s" % (flat,)
        print(line)
