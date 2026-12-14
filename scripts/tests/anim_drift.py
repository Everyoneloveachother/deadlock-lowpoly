"""Two measurements of a candidate put into the stock model's own animation poses.

DRIFT: how far its surface moves away from the stock surface (pose distance minus rest distance). Large drift
means a vertex is skinned to the wrong bones. Small drift is NOT proof of a good skin: weights copied from the
nearest stock layer drift by nothing, yet a belt, a strap and a shirt move differently, so neighbouring
vertices copied from different layers fold against each other.
CREASE: that folding itself. For every edge, how much the angle between its two faces changes from the rest
pose, and how much the edge stretches. This is what the game shows as panels, seams and stretched joins.
Edges shorter than 2 cm or beside a face under 1.5 cm2 are left out. Do not use additive clips (shoot_*).

blender -b --factory-startup --python anim_drift.py -- --stock <anim glb> --cand <check glb>
   --shots action:frame,action:frame [--mesh body] [--worst 30] [--box x0,y0,z0,x1,y1,z1]
Prints both per region of the rest pose (drift in metres, crease in degrees, stretch as a ratio) and the worst
vertices and edges with their rest position. Compare two candidates with the same shots."""
import argparse, sys
import bpy, bmesh
import numpy as np
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:]
ap = argparse.ArgumentParser()
ap.add_argument("--stock", required=True)
ap.add_argument("--cand", required=True)
ap.add_argument("--shots", required=True)
ap.add_argument("--mesh", default="body")
ap.add_argument("--worst", type=int, default=30)
ap.add_argument("--box", default="")
args = ap.parse_args(argv)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=args.stock, bone_heuristic="BLENDER", guess_original_bind_pose=True)
s_arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
s_obs = [o for o in bpy.data.objects if o.type == "MESH" and "Icosphere" not in o.name and args.mesh in o.name]
before = set(bpy.data.objects)
bpy.ops.import_scene.gltf(filepath=args.cand, bone_heuristic="BLENDER", guess_original_bind_pose=True)
new = [o for o in bpy.data.objects if o not in before]
c_obs = [o for o in new if o.type == "MESH" and "Icosphere" not in o.name and args.mesh in o.name]
for o in c_obs:
    for m in list(o.modifiers):
        if m.type == "ARMATURE":
            o.modifiers.remove(m)
    o.parent = None
    o.matrix_world = o.matrix_world
    o.modifiers.new("a", "ARMATURE").object = s_arm
acts = {a.name: a for a in bpy.data.actions}
scene = bpy.context.scene


def posed(obs):
    dg = bpy.context.evaluated_depsgraph_get()
    V, T = [], []
    for o in obs:
        e = o.evaluated_get(dg)
        me = e.to_mesh()
        M = np.array(e.matrix_world)
        v = np.array([x.co[:] for x in me.vertices]) @ M[:3, :3].T + M[:3, 3]
        me.calc_loop_triangles()
        T += [tuple(int(i) + len(V) for i in t.vertices) for t in me.loop_triangles]
        V += [tuple(x) for x in v]
        e.to_mesh_clear()
    return np.array(V), T


def edges_of(V, T):
    """Welded edges with two faces: (a, b, face1, face2), indices into the welded vertex list and T."""
    key = {}
    w = np.array([key.setdefault(tuple(np.round(p, 4)), len(key)) for p in V])
    owner = {}
    for f, t in enumerate(T):
        for k in range(3):
            a, b = int(w[t[k]]), int(w[t[(k + 1) % 3]])
            if a != b:
                owner.setdefault((min(a, b), max(a, b)), []).append(f)
    first = {}
    for i, g in enumerate(w):
        first.setdefault(int(g), i)
    Tn = np.array(T)
    area = 0.5 * np.linalg.norm(np.cross(V[Tn[:, 1]] - V[Tn[:, 0]], V[Tn[:, 2]] - V[Tn[:, 0]]), axis=1)
    out = []                                         # slivers and specks are left out: their angles are noise
    for (a, b), fs in owner.items():
        if len(fs) == 2 and min(area[fs[0]], area[fs[1]]) > 1.5e-4 and np.linalg.norm(V[first[a]] - V[first[b]]) > 0.02:
            out.append((first[a], first[b], fs[0], fs[1]))
    return out


def fold(V, T, E):
    Tn = np.array(T)
    n = np.cross(V[Tn[:, 1]] - V[Tn[:, 0]], V[Tn[:, 2]] - V[Tn[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    f1, f2 = np.array([e[2] for e in E]), np.array([e[3] for e in E])
    ang = np.degrees(np.arccos(np.clip(np.sum(n[f1] * n[f2], axis=1), -1, 1)))
    length = np.linalg.norm(V[[e[0] for e in E]] - V[[e[1] for e in E]], axis=1)
    return ang, length


def dist(cv, sv, st):
    bvh = BVHTree.FromPolygons([tuple(x) for x in sv], st)
    return np.array([bvh.find_nearest(tuple(p))[3] for p in cv])


s_arm.animation_data_clear()
for b in s_arm.pose.bones:
    b.matrix_basis.identity()
bpy.context.view_layer.update()
rest_c, c_tris = posed(c_obs)
E = edges_of(rest_c, c_tris)
a0, l0 = fold(rest_c, c_tris, E)
emid = (rest_c[[e[0] for e in E]] + rest_c[[e[1] for e in E]]) / 2
cr_worst, st_worst, cr_where = np.zeros(len(E)), np.ones(len(E)), [""] * len(E)
sv, st = posed(s_obs)
d0 = dist(rest_c, sv, st)
worst = np.zeros(len(rest_c))
where = [""] * len(rest_c)
for shot in args.shots.split(","):
    name, frame = shot.split(":")
    act = acts.get(name) or [a for n, a in acts.items() if n.endswith("/" + name) or n.endswith(name)][0]
    s_arm.animation_data_create()
    s_arm.animation_data.action = act
    if hasattr(s_arm.animation_data, "action_slot") and act.slots:
        s_arm.animation_data.action_slot = act.slots[0]
    scene.frame_set(int(frame))
    bpy.context.view_layer.update()
    cv, _ = posed(c_obs)
    sv, st = posed(s_obs)
    d = dist(cv, sv, st) - d0
    for i in np.nonzero(d > worst)[0]:
        worst[i], where[i] = d[i], shot
    a1, l1 = fold(cv, c_tris, E)
    da, ds = np.abs(a1 - a0), np.maximum(l1 / np.maximum(l0, 1e-6), l0 / np.maximum(l1, 1e-6))
    for i in np.nonzero(da > cr_worst)[0]:
        cr_worst[i], cr_where[i] = da[i], shot
    st_worst = np.maximum(st_worst, ds)
    print("DRIFT %-24s mean %.4f  95%% %.4f  worst %.4f   CREASE mean %.1f  over 30 deg: %d  over 60: %d   stretch over 1.5x: %d" % (
        shot, d.clip(0).mean(), np.percentile(d, 95), d.max(), da.mean(), int((da > 30).sum()), int((da > 60).sum()), int((ds > 1.5).sum())))
P = rest_c
REG = [("head and neck", P[:, 2] > 1.96), ("shoulders, upper arms", (P[:, 2] > 1.60) & (P[:, 2] <= 1.96) & (np.abs(P[:, 0]) > 0.17)),
       ("chest and upper back", (P[:, 2] > 1.60) & (P[:, 2] <= 1.96) & (np.abs(P[:, 0]) <= 0.17)),
       ("stomach and waist", (P[:, 2] > 1.38) & (P[:, 2] <= 1.60) & (np.abs(P[:, 0]) <= 0.22)),
       ("hips and thigh tops", (P[:, 2] > 1.00) & (P[:, 2] <= 1.38)), ("legs", P[:, 2] <= 1.00)]
print("DRIFT rest pose: %d vertices, mean distance to the stock surface %.4f" % (len(P), d0.mean()))
for name, m in REG:
    if m.any():
        print("DRIFT region %-24s %4d vertices  mean %.4f  worst %.4f" % (name, int(m.sum()), worst[m].mean(), worst[m].max()))
def regions(Q):
    return [("head and neck", Q[:, 2] > 1.96), ("shoulders, upper arms", (Q[:, 2] > 1.60) & (Q[:, 2] <= 1.96) & (np.abs(Q[:, 0]) > 0.17)),
            ("chest and upper back", (Q[:, 2] > 1.60) & (Q[:, 2] <= 1.96) & (np.abs(Q[:, 0]) <= 0.17)),
            ("stomach and waist", (Q[:, 2] > 1.38) & (Q[:, 2] <= 1.60) & (np.abs(Q[:, 0]) <= 0.22)),
            ("hips and thigh tops", (Q[:, 2] > 1.00) & (Q[:, 2] <= 1.38)), ("legs", Q[:, 2] <= 1.00)]


for name, m in regions(emid):
    if m.any():
        print("CREASE region %-24s %4d edges  mean %.1f  over 30 deg: %3d  over 60: %3d  worst %.0f   stretch over 1.5x: %d" % (
            name, int(m.sum()), cr_worst[m].mean(), int((cr_worst[m] > 30).sum()), int((cr_worst[m] > 60).sum()), cr_worst[m].max(), int((st_worst[m] > 1.5).sum())))
print("CREASE all: %d edges, mean %.1f, over 30 deg: %d, over 60: %d, stretched over 1.5x: %d" % (
    len(E), cr_worst.mean(), int((cr_worst > 30).sum()), int((cr_worst > 60).sum()), int((st_worst > 1.5).sum())))
esel = np.ones(len(E), bool)
if args.box:
    b = [float(x) for x in args.box.split(",")]
    esel = np.all((emid >= b[:3]) & (emid <= b[3:]), axis=1)
for i in [j for j in np.argsort(-cr_worst) if esel[j]][:args.worst]:
    print("CREASE  %3.0f deg (rest %3.0f) stretch %.2f at rest (%6.3f %6.3f %6.3f) in %s" % (
        cr_worst[i], a0[i], st_worst[i], emid[i][0], emid[i][1], emid[i][2], cr_where[i]))
print("DRIFT all: mean %.4f, vertices over 0.03: %d, over 0.06: %d" % (worst.mean(), int((worst > 0.03).sum()), int((worst > 0.06).sum())))
sel = np.ones(len(P), bool)
if args.box:
    b = [float(x) for x in args.box.split(",")]
    sel = np.all((P >= b[:3]) & (P <= b[3:]), axis=1)
for i in [j for j in np.argsort(-worst) if sel[j]][:args.worst]:
    print("DRIFT   %.3f at rest (%6.3f %6.3f %6.3f) in %s" % (worst[i], P[i][0], P[i][1], P[i][2], where[i]))
