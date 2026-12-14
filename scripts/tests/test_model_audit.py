"""Regression tests for model_audit.py.

  python -I test_model_audit.py [<release pak with one hero>] [<work folder>]

Defaults: out\\release\\pak06_dir.vpk (Victor) and work\\audit\\test. Read-only on the pak and the game.

Part 1 needs nothing but the script: the text parser, the comparison helper, the two buffer decoders.
Part 2 needs the game, Source 2 Viewer and the pak (it is skipped, and says so, when one is missing):
  - the stock model audited against itself must produce no FAIL, WARN or ERROR in any comparison check;
  - the shipped hero must decode and agree with the bounds the compiler wrote (an independent check of the
    vertex decoder), and keep the verdicts recorded in docs\\AUDIT.md;
  - deliberate damage to the parsed hero (a renamed bone, a turned pelvis, a moved hitbox, a moved
    attachment, a fatter collision capsule, a soft body) must each be reported as FAIL by the right check.
"""
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)
import model_audit as A  # noqa: E402

RESULTS = []


def case(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, ("  -- " + detail) if (detail and not ok) else ""))


def statuses(rep, check):
    return [r["status"] for r in rep.rows if r["check"] == check]


def quiet_report():
    rep = A.Report()
    rep.quiet = True
    return rep


# ------------------------------------------------------------------------------------------------ part 1

def part1():
    kv = A.parse_kv3('''<!-- kv3 encoding:text:version{e21c7f3c} format:generic:version{7412167c} -->
{
    m_name = "a \\"quoted\\" name"
    m_flag = true
    m_none = null
    m_list = [ 1, -2.5, 3e2, ]
    m_nested = { m_ref = resource:"materials/x.vmat" "odd key" = 18446744073709551615 }
    m_rows = [ [ 0.0, -0.0, 1.0 ], [ 2.0, 3.0, 4.0 ], ]
    m_blob = #[ 00 FF 10 ]
    m_enum = RENDER_PRIM_TRIANGLES
}''')
    case("kv3: strings, numbers, flags", kv["m_name"] == 'a "quoted" name' and kv["m_flag"] is True and kv["m_none"] is None
         and kv["m_list"] == [1, -2.5, 300.0])
    case("kv3: nested object, resource reference, big integer",
         kv["m_nested"] == {"m_ref": "materials/x.vmat", "odd key": 18446744073709551615})
    case("kv3: arrays of arrays, blob, bare word", kv["m_rows"][1] == [2.0, 3.0, 4.0] and kv["m_blob"].startswith("#[")
         and kv["m_enum"] == "RENDER_PRIM_TRIANGLES")
    secs = A.split_sections('junk\n--- Data for block "DATA" ---\n{ a = 1 }\n--- Data for block "PHYS" ---\n{ b = 2 }\n')
    case("sections split in order", [s[0] for s in secs] == ["DATA", "PHYS"] and A.parse_kv3(secs[1][1]) == {"b": 2})

    case("diff: equal within tolerance", A.deep_diff({"a": [1.0, 2.00001]}, {"a": [1.0, 2.0]}) == [])
    case("diff: value, missing key, length", len(A.deep_diff({"a": 1, "b": [1], "c": 2.5}, {"a": 2, "b": [1, 2], "d": 0, "c": 2.5})) == 3)
    case("diff: skipped keys are ignored at depth", A.deep_diff({"x": {"skip": 1, "k": 1}}, {"x": {"skip": 2, "k": 1}}, skip=("skip",)) == [])
    soft = []
    d = A.deep_diff({"l": [{"n": "a"}, {"n": "b"}]}, {"l": [{"n": "b"}, {"n": "a"}]}, soft=soft)
    case("diff: same entries in another order is a soft note, not a difference", d == [] and len(soft) == 1)
    soft = []
    d = A.deep_diff({"l": [{"n": "a"}, {"n": "b"}]}, {"l": [{"n": "b"}, {"n": "c"}]}, soft=soft)
    case("diff: different entries are still differences", len(d) == 2 and soft == [])

    # vertex codec, version 0, every group stored raw: 20 vertices of 4 bytes, all deltas from a zero tail
    n, size = 20, 4
    verts = [[(3 * i + k) & 0xFF for k in range(size)] for i in range(n)]
    stream = bytearray([0xA0])
    for k in range(size):
        prev = 0
        zig = []
        for i in range(n):
            delta = (verts[i][k] - prev) & 0xFF
            zig.append(((delta << 1) & 0xFF) ^ (0xFF if delta & 0x80 else 0))
            prev = verts[i][k]
        zig += [0] * (32 - n)
        stream += bytes([0x0F])                 # two groups, both "8 bits": raw
        stream += bytes(zig)
    stream += bytes(32)                         # tail: previous vertex = zeros, padded to 32 bytes
    try:
        got = A.decode_vertex_buffer(bytes(stream), n, size).tolist()
    except A.AuditError as exc:
        got = str(exc)
    case("vertex codec v0 round trip", got == verts, str(got)[:120])
    try:
        A.decode_vertex_buffer(bytes(stream[:-3]), n, size)
        case("vertex codec rejects a cut stream", False)
    except A.AuditError:
        case("vertex codec rejects a cut stream", True)
    # 1-bit groups are stored lowest bit first (the bug that made every later vertex garbage)
    out, pos = A._decode_bytes(bytes([0x01, 0x01, 0x80, 0x55, 0x66]), 0, 5, 16, (0, 1, 2, 4))
    case("vertex codec: 1-bit group order", list(out) == [0x55] + [0] * 14 + [0x66] and pos == 5, str(list(out)))
    out, pos = A._decode_bytes(bytes([0x02, 0xC0, 0x00, 0x00, 0x01, 0x77]), 0, 6, 16, (0, 1, 2, 4))
    case("vertex codec: 2-bit group order", list(out) == [0x77] + [0] * 14 + [1] and pos == 6, str(list(out)))

    # index codec: two "new triangle" codes, each resetting the counter
    stream = bytes([0xE1, 0xFE, 0xFE, 0x00, 0x00]) + bytes(16)
    try:
        got = A.decode_index_buffer(stream, 6, 3)
    except A.AuditError as exc:
        got = str(exc)
    case("index codec: minimal stream", got == [0, 1, 2, 0, 1, 2], str(got))
    try:
        A.decode_index_buffer(stream, 6, 2)
        case("index codec rejects an index past the vertex buffer", False)
    except A.AuditError:
        case("index codec rejects an index past the vertex buffer", True)

    # value taken from the stock game: the hash the compiler stores next to the bone name "head" of a hitbox
    case("name hash matches the compiler's", A.name_hash("head") == 1237665725 and A.name_hash("HEAD") == 1237665725)

    sk = A.Skeleton(dict(m_boneName=["root", "a", "b"], m_nParent=[-1, 0, 1], m_nFlag=[0, 0, 0],
                         m_bonePosParent=[[0, 0, 0], [1, 0, 0], [1, 0, 0]],
                         m_boneRotParent=[[0, 0, 0, 1], [0, 0, 0.7071068, 0.7071068], [0, 0, 0, 1]], m_boneScaleParent=[1, 1, 1]))
    wq, wp = sk.world(2)
    case("skeleton: model-space bind pose follows the parent chain", abs(wp[0] - 1.0) < 1e-5 and abs(wp[1] - 1.0) < 1e-5
         and A.quat_angle(wq, [0, 0, 0.7071068, 0.7071068]) < 1e-3, str(wp))


# ------------------------------------------------------------------------------------------------ part 2

COMPARISONS = ("skeleton.bones", "skeleton.parents", "skeleton.bindpose", "skeleton.flags", "skeleton.animskel", "mesh.binding",
               "attachments", "hitboxes", "hitboxes.names", "model.keyvalues", "bodygroups", "skins", "lod", "physics.shapes",
               "physics.hulls", "animation.blocks", "references", "size.bounds")


def run_compare(ours, stock, ctx):
    rep = quiet_report()
    A.check_skeleton(rep, ours, stock)
    A.check_anim_skeleton(rep, ours, stock, ctx)
    A.check_mesh_binding(rep, ours, stock)
    A.check_attachments(rep, ours, stock)
    A.check_hitboxes(rep, ours, stock)
    A.check_model_data(rep, ours, stock)
    A.check_groups(rep, ours, stock)
    A.check_physics(rep, ours, stock, "hero")
    A.check_animation(rep, ours, stock)
    A.check_bounds(rep, ours, stock)
    return rep


def part2(pak_path, work):
    s2v = os.path.join(A.PROJECT, "tools", "s2v", "Source2Viewer-CLI.exe")
    game_pak, core_pak, _build = A.find_deadlock()
    if not (game_pak and os.path.isfile(game_pak) and os.path.isfile(s2v) and os.path.isfile(pak_path)):
        print("SKIP  part 2: needs the game (%s), Source 2 Viewer (%s) and the pak (%s)" % (game_pak, s2v, pak_path))
        return
    ctx = A.Context(A.Tools(s2v, work), [A.Vpk(game_pak)] + ([A.Vpk(core_pak)] if core_pak else []))
    pak = A.Vpk(pak_path)
    heroes = sorted(p for p in pak.entries if p.endswith(".vmdl_c") and A.model_class(p) == "hero")
    if not heroes:
        print("SKIP  part 2: no hero model in %s" % pak_path)
        return
    path = heroes[0]
    name = A.base(path) + ".vmdl_c"
    data, sdata = pak.read(path), ctx.stock_read(path)
    if sdata is None:
        print("SKIP  part 2: stock has no %s" % path)
        return

    def ours():
        return A.Model(data, name, ctx.tools)

    def stock():
        return A.Model(sdata, name, ctx.tools)

    # the stock file against itself
    rep = run_compare(stock(), stock(), ctx)
    bad = [(r["check"], r["status"]) for r in rep.rows if r["status"] in ("FAIL", "WARN", "ERROR")
           and r["check"] != "physics.cloth"]
    case("stock against itself: no FAIL, WARN or ERROR in %d comparison rows" % len(rep.rows), not bad, str(bad))

    # the shipped hero
    full = quiet_report()
    A.audit_model(full, path, data, pak, ctx)
    case("shipped hero: no check stopped with ERROR", "ERROR" not in [r["status"] for r in full.rows])
    case("shipped hero: buffers decode and agree with the compiler's bounds and bone tables", statuses(full, "vertex.skin") == ["PASS"],
         str([r["message"][:200] for r in full.rows if r["check"] == "vertex.skin"]))
    for check, want in (("skeleton.parents", "PASS"), ("skeleton.bindpose", "PASS"), ("mesh.binding", "PASS"),
                        ("attachments", "PASS"), ("hitboxes", "PASS"), ("physics.shapes", "PASS"), ("triangles", "PASS"),
                        ("materials.count", "PASS"), ("materials.textures", "PASS"), ("vertex.colour", "PASS"),
                        ("materials.outline", "FAIL")):
        case("shipped hero: %s is %s" % (check, want), statuses(full, check) == [want], str(statuses(full, check)))

    # deliberate damage, one at a time
    def damaged(mutate, check, label):
        o, s = ours(), stock()
        mutate(o)
        rep = run_compare(o, s, ctx)
        case("damage: %s -> %s FAIL" % (label, check), "FAIL" in statuses(rep, check), str(statuses(rep, check)))

    def reskel(o, fn):
        kv = copy.deepcopy(o.data_kv["m_modelSkeleton"])
        fn(kv)
        o.skeleton = A.Skeleton(kv)

    def rename(kv):
        kv["m_boneName"][kv["m_boneName"].index("head")] = "head_renamed"

    def turn(kv):
        i = kv["m_boneName"].index("pelvis")
        x, y, z, w = kv["m_boneRotParent"][i]
        kv["m_boneRotParent"][i] = [y, -x, w, -z]            # 90 degrees about another axis

    def reparent(kv):
        kv["m_nParent"][kv["m_boneName"].index("head")] = kv["m_boneName"].index("pelvis")

    def shift(kv):
        i = kv["m_boneName"].index("head")
        kv["m_bonePosParent"][i] = [v + 0.5 for v in kv["m_bonePosParent"][i]]

    damaged(lambda o: reskel(o, rename), "skeleton.bones", "a bone renamed")
    damaged(lambda o: reskel(o, turn), "skeleton.bindpose", "pelvis turned 90 degrees")
    damaged(lambda o: reskel(o, reparent), "skeleton.parents", "head hung on the pelvis")
    damaged(lambda o: reskel(o, shift), "skeleton.bindpose", "head moved half a unit")
    damaged(lambda o: reskel(o, shift), "mesh.binding", "head moved half a unit (mesh no longer bound to the skeleton)")

    def hitbox_radius(o):
        o.meshes[0].hitboxsets[0][1]["m_HitBoxes"][0]["m_flShapeRadius"] += 1.0

    def hitbox_bone(o):
        o.meshes[0].hitboxsets[0][1]["m_HitBoxes"][0]["m_sBoneName"] = "pelvis_other"

    def hitbox_gone(o):
        o.meshes[0].hitboxsets[0][1]["m_HitBoxes"].pop()

    def hitbox_all_gone(o):
        for m in o.meshes:
            m.hitboxsets = []

    def attachment_moved(o):
        o.meshes[0].attachments[0][1]["m_vInfluenceOffsets"][0][2] += 1.0

    def attachment_gone(o):
        for m in o.meshes:
            m.attachments = m.attachments[1:]

    damaged(hitbox_radius, "hitboxes", "a hitbox one unit fatter")
    damaged(hitbox_bone, "hitboxes", "a hitbox on another bone")
    damaged(hitbox_gone, "hitboxes", "a hitbox removed")
    damaged(hitbox_all_gone, "hitboxes", "every hitbox set removed")
    damaged(attachment_moved, "attachments", "an attachment moved one unit")
    damaged(attachment_gone, "attachments", "an attachment removed")

    def capsule(o):
        phys = o.block("PHYS")
        for part in phys["m_parts"]:
            caps = part["m_rnShape"].get("m_capsules") or []
            if caps:
                caps[0]["m_Capsule"]["m_flRadius"] += 1.0
                return
        raise AssertionError("no capsule to damage")

    def soft_body(o):
        o.block("PHYS")["m_pFeModel"] = dict(m_nNodeCount=3, m_nStaticNodes=1, m_CtrlName=["pelvis", "head", "nobone"])

    def keyvalue(o):
        o.data_kv["m_modelInfo"] = dict(o.data_kv["m_modelInfo"], m_vEyePosition=[0.0, 0.0, 99.0])

    def group_mask(o):
        o.data_kv["m_nDefaultMeshGroupMask"] = 2

    def lod_gap(o):
        o.data_kv["m_lodGroupSwitchDistances"] = [0.0, 20.0]
        for m in o.meshes:
            m.lod_mask = 1

    if (ours().block("PHYS") or {}).get("m_parts"):
        damaged(capsule, "physics.shapes", "a collision capsule one unit fatter")
        damaged(soft_body, "physics.cloth", "a soft body added")
    damaged(keyvalue, "model.keyvalues", "eye position changed")
    damaged(group_mask, "bodygroups", "default body-group mask changed")
    damaged(lod_gap, "lod", "meshes drawn at the nearest LOD level only")

    def grow(o):
        for m in o.meshes:
            if m.bounds:
                m.bounds[1][2] += 20.0

    damaged(grow, "size.bounds", "20 units taller")

    def clip_root(o):
        clip = o.block("ANIM")["m_animArray"][0]
        clip["m_vecRootMin"] = [clip["m_vecRootMin"][0], clip["m_vecRootMin"][1], clip["m_vecRootMin"][2] - 10.0]

    def clip_gone(o):
        o.block("ANIM")["m_animArray"].pop()

    if ours().raw("ANIM") != stock().raw("ANIM") and (ours().block("ANIM") or {}).get("m_animArray"):
        damaged(clip_root, "animation.extents", "an embedded clip's root 10 units lower")
        damaged(clip_gone, "animation.blocks", "an embedded clip removed")


def main():
    pak = sys.argv[1] if len(sys.argv) > 1 else os.path.join(A.PROJECT, "out", "release", "pak06_dir.vpk")
    work = sys.argv[2] if len(sys.argv) > 2 else os.path.join(A.PROJECT, "work", "audit", "test")
    part1()
    part2(pak, work)
    failed = [n for n, ok in RESULTS if not ok]
    print("")
    print("%s: %d of %d cases pass" % ("PASS" if not failed else "FAIL", len(RESULTS) - len(failed), len(RESULTS)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
