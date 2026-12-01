"""List the connected pieces (islands) of the surface a bone set owns, with material and bounds.
  blender -b --factory-startup --python probe_islands.py -- model.glb objectName "head,neck_0"
"""
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=argv[0], bone_heuristic="BLENDER", guess_original_bind_pose=True)
ob = bpy.data.objects[argv[1]]
want = set(argv[2].split(","))
me = ob.data
names = [g.name for g in ob.vertex_groups]
dom = []
for v in me.vertices:
    best = None
    for g in v.groups:
        if best is None or g.weight > best[0]:
            best = (g.weight, names[g.group])
    dom.append(best[1] if best else None)
co = np.array([ob.matrix_world @ v.co for v in me.vertices])
# weld by position so islands split by UV seams count as one
key = {}
weld = np.zeros(len(co), dtype=np.int64)
for i, p in enumerate(co):
    k = tuple(np.round(p / 1e-4).astype(np.int64))
    weld[i] = key.setdefault(k, i)
parent = list(range(len(co)))


def find(a):
    while parent[a] != a:
        parent[a] = parent[parent[a]]
        a = parent[a]
    return a


for p in me.polygons:
    vs = [int(weld[v]) for v in p.vertices]
    for a, b in zip(vs, vs[1:]):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
isl = {}
for p in me.polygons:
    owned = sum(1 for v in p.vertices if dom[v] in want)
    if owned * 2 < len(p.vertices):
        continue
    r = find(int(weld[p.vertices[0]]))
    d = isl.setdefault(r, {"area": 0.0, "mats": {}, "pts": []})
    d["area"] += p.area
    mn = me.materials[p.material_index].name
    d["mats"][mn] = d["mats"].get(mn, 0.0) + p.area
    d["pts"].append(np.array(ob.matrix_world @ p.center))
for r, d in sorted(isl.items(), key=lambda kv: -kv[1]["area"])[:40]:
    pts = np.array(d["pts"])
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    mats = ", ".join("%s %.3f" % (m, a) for m, a in sorted(d["mats"].items(), key=lambda kv: -kv[1]))
    print("ISL area=%.4f polys=%-5d min=(%.2f %.2f %.2f) max=(%.2f %.2f %.2f)  %s" % (
        d["area"], len(pts), lo[0], lo[1], lo[2], hi[0], hi[1], hi[2], mats))
print("ISL total islands %d" % len(isl))
