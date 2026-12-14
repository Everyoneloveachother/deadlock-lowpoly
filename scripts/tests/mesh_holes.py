"""Holes in a compiled hero: open edges, edges two faces walk the same way, edges with more than two faces.

The game draws one side of each face, so two missing triangles are a hole one sees straight through, and no
rest-pose picture taken with Blender's default settings shows it (Warden v5-v7 had one under the collar; the
owner found it in the game). Vertices are welded by position first. The biggest connected piece is the skin;
its open loops are listed with their corners. One open edge with no loop is a crack between faces that do not
share a vertex there. Edges with more than two faces are faces left inside a limb (hidden, harmless).
A third argument N checks the N biggest pieces: 3 for a hero whose arms are pieces of their own (Warden v9).

blender -b --factory-startup --python mesh_holes.py -- <check glb> [mesh name fragment, default body] [pieces]"""
import sys, collections
import bpy
import numpy as np
argv = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=argv[0], bone_heuristic="BLENDER", guess_original_bind_pose=True)
frag = argv[1] if len(argv) > 1 else "body"
for o in [o for o in bpy.data.objects if o.type == "MESH" and frag in o.name and "Icosphere" not in o.name]:
    me = o.data; mw = o.matrix_world
    V = np.array([(mw @ v.co)[:] for v in me.vertices])
    key = {}; g = np.zeros(len(V), dtype=np.int64)
    for i, v in enumerate(V):
        g[i] = key.setdefault(tuple(np.round(v, 4)), i)
    T = np.array([[g[i] for i in p.vertices] for p in me.polygons if len(p.vertices) == 3])
    # connected components by shared welded vertices: the body skin is the biggest one
    parent = list(range(len(V)))
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    for t in T:
        a, b, c = (find(int(x)) for x in t)
        parent[b] = a; parent[find(c)] = a
    comp = np.array([find(int(t[0])) for t in T])
    cnt = collections.Counter(comp.tolist())
    print("HOLES mesh %s: %d triangles, %d components; biggest %s" % (o.name, len(T), len(cnt), cnt.most_common(4)))
    for rank, (main, _n) in enumerate(cnt.most_common(int(argv[2]) if len(argv) > 2 else 1)):
        Tm = T[comp == main]
        und = collections.defaultdict(list)
        for ti, t in enumerate(Tm):
            for k in range(3):
                a, b = int(t[k]), int(t[(k + 1) % 3])
                und[(min(a, b), max(a, b))].append((ti, a < b))
        openE = [e for e, fs in und.items() if len(fs) == 1]
        flipE = [e for e, fs in und.items() if len(fs) == 2 and fs[0][1] == fs[1][1]]
        multi = [e for e, fs in und.items() if len(fs) > 2]
        print("HOLES " + ("main skin" if rank == 0 else "piece %d around %s" % (rank + 1, np.round(V[np.unique(Tm)].mean(axis=0), 2).tolist())) + ": %d triangles, open edges %d, edges walked the same way by both faces %d, edges with >2 faces %d" % (len(Tm), len(openE), len(flipE), len(multi)))
        # group open edges into loops
        adj = collections.defaultdict(set)
        for a, b in openE:
            adj[a].add(b); adj[b].add(a)
        seen = set()
        for s in sorted(adj):
            if s in seen: continue
            loop, stack = [], [s]
            while stack:
                x = stack.pop()
                if x in seen: continue
                seen.add(x); loop.append(x); stack.extend(adj[x] - seen)
            P = V[loop]
            print("HOLES   open loop of %d vertices: centre %s, size %s" % (len(loop), np.round(P.mean(axis=0), 3).tolist(), np.round(P.max(axis=0) - P.min(axis=0), 3).tolist()))
            if len(loop) <= 8:
                for x in loop: print("HOLES       ", np.round(V[x], 4).tolist())
        for a, b in flipE[:20]:
            print("HOLES   same-way edge", np.round(V[a], 3).tolist(), np.round(V[b], 3).tolist())
        for a, b in multi[:20]:
            print("HOLES   >2 faces edge", np.round(V[a], 3).tolist(), np.round(V[b], 3).tolist())
