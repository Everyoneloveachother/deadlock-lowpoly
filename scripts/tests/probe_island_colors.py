"""Mean colour, size and place of every separate piece (island) of the surface owned by a set of bones,
read the same way the loft generator reads it (lowpoly_loft.LoftSource).
  blender -b --factory-startup --python probe_island_colors.py -- model.glb stock.vmdl "objA+objB" "head,neck_0"
"""
import os
import re
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import lowpoly_loft  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=argv[0], bone_heuristic="BLENDER", guess_original_bind_pose=True)
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
valid = set()
lines = open(argv[1], encoding="utf-8").read().splitlines()
for i, line in enumerate(lines):
    if line.strip() == '_class = "Bone"':
        for j in range(i + 1, min(i + 4, len(lines))):
            m = re.match(r'^\s*name = "([^"]+)"', lines[j])
            if m:
                valid.add(m.group(1))
                break
objs = [bpy.data.objects[n] for n in argv[2].split("+")]
src = lowpoly_loft.LoftSource(objs, arm, valid, ["smoke", "glow", "ghost", "trail", "_fx"])
want = [i for i, n in enumerate(src.bone_names) if n in set(argv[3].split(","))]
S = src.samples(1e-4, np.random.default_rng(1))
keep = np.isin(S["bone"], want)
isl = src.island[S["tri"]][keep]
P, C, W = S["P"][keep], S["C"][keep], S["w"][keep]
rows = []
for k in np.unique(isl):
    m = isl == k
    a = W[m].sum()
    col = (C[m] * W[m][:, None]).sum(axis=0) / a
    lo, hi = P[m].min(axis=0), P[m].max(axis=0)
    mat = src.mat_names[int(np.bincount(src.mat[S["tri"][keep][m]]).argmax())]
    rows.append((a, col, lo, hi, mat))
for a, col, lo, hi, mat in sorted(rows, key=lambda r: -r[0])[:30]:
    print("ISLC area=%.4f colour=(%.2f %.2f %.2f) min=(%.2f %.2f %.2f) max=(%.2f %.2f %.2f) %s" % (
        a, col[0], col[1], col[2], lo[0], lo[1], lo[2], hi[0], hi[1], hi[2], mat))
