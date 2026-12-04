"""Regression tests for vpk_check.py (and the vpk_list.py entry point).

  python -I test_vpk_check.py <a real release pak> <stock index json> <empty work folder>

Builds deliberately broken paks from the real one and requires the checker to reject each for the
right reason. The first case is the bug that started this: a pak cut down to its header and directory
(269 bytes for Warden) used to PASS.
"""
import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import vpk_check  # noqa: E402


def read_entries(path):
    blob = open(path, "rb").read()
    tree_size = struct.unpack_from("<I", blob, 8)[0]
    data0 = 28 + tree_size
    out = []
    for e in vpk_check.read_tree(blob[28:data0]):
        out.append((e["path"], e["preload"] + blob[data0 + e["offset"]:data0 + e["offset"] + e["length"]]))
    return out, blob, tree_size


def write_vpk(path, entries, bad_crc_for=None):
    """Minimal VPK v2 writer: everything embedded, correct checksums."""
    by = {}
    data = b""
    for p, payload in entries:
        folder, _, leaf = p.rpartition("/")
        name, _, ext = leaf.rpartition(".")
        crc = zlib.crc32(payload) & 0xFFFFFFFF
        if bad_crc_for == p:
            crc ^= 0x1
        by.setdefault(ext, {}).setdefault(folder or " ", []).append((name, crc, len(data), len(payload)))
        data += payload
    tree = b""
    for ext, folders in by.items():
        tree += ext.encode() + b"\x00"
        for folder, files in folders.items():
            tree += folder.encode() + b"\x00"
            for name, crc, off, length in files:
                tree += name.encode() + b"\x00" + struct.pack("<IHHIIH", crc, 0, 0x7FFF, off, length, 0xFFFF)
            tree += b"\x00"
        tree += b"\x00"
    tree += b"\x00"
    head = struct.pack("<7I", 0x55AA1234, 2, len(tree), len(data), 0, 48, 0)
    body = head + tree + data
    body += hashlib.md5(tree).digest() + hashlib.md5(b"").digest()
    body += hashlib.md5(body).digest()
    with open(path, "wb") as fh:
        fh.write(body)


def main():
    real, stock_index, work = sys.argv[1:4]
    stock = json.load(open(stock_index, encoding="utf-8"))["paths"]
    entries, blob, tree_size = read_entries(real)
    model = next(e for e in entries if e[0].endswith(".vmdl_c"))
    mats = [e for e in entries if not e[0].endswith(".vmdl_c")]
    tex = next(e for e in entries if e[0].endswith(".vtex_c"))
    fails = 0

    def case(label, path_or_paths, expect_ok, needle=""):
        nonlocal fails
        paths = path_or_paths if isinstance(path_or_paths, list) else [path_or_paths]
        reps = [vpk_check.check_pak(p, stock) for p in paths]
        conflicts, _d = vpk_check.cross_check(reps) if len(reps) > 1 else ([], [])
        ok = all(not r["problems"] for r in reps) and not conflicts
        text = " | ".join(p for r in reps for p in r["problems"]) + " | ".join(conflicts)
        good = (ok == expect_ok) and (needle.lower() in text.lower())
        if not good:
            fails += 1
        print("%s: %-44s expected %s%s, got %s%s" % (
            "PASS" if good else "FAIL", label, "accept" if expect_ok else "reject",
            " (%s)" % needle if needle else "", "accept" if ok else "reject",
            "" if good else " :: " + text[:200]))

    def p(name):
        return os.path.join(work, name)

    # 0. the real pak and a faithful rewrite of it are accepted (the writer used below is sound)
    case("real release pak", real, True)
    write_vpk(p("good_dir.vpk"), entries)
    case("rewritten copy of it", p("good_dir.vpk"), True)

    # 1. header + directory only: the 269-byte Warden case
    open(p("truncated_dir.vpk"), "wb").write(blob[:28 + tree_size])
    case("header and directory only, no payload", p("truncated_dir.vpk"), False, "payload missing")
    # 2. cut in the middle of the payload
    open(p("cut_dir.vpk"), "wb").write(blob[:len(blob) // 2])
    case("cut off half way", p("cut_dir.vpk"), False, "truncated")
    # 3. one payload byte changed
    b2 = bytearray(blob)
    b2[28 + tree_size + 200] ^= 0xFF
    open(p("flipped_dir.vpk"), "wb").write(bytes(b2))
    case("one payload byte flipped", p("flipped_dir.vpk"), False, "CRC")
    # 4. directory CRC wrong although the bytes are fine
    write_vpk(p("badcrc_dir.vpk"), entries, bad_crc_for=model[0])
    case("directory CRC does not match payload", p("badcrc_dir.vpk"), False, "CRC")
    # 5. file types: exactly three are allowed
    for ext in ("vdata_c", "vsnd_c", "vpcf_c", "vmesh_c", "vphys_c", "vanim_c", "txt", "lua"):
        write_vpk(p("type_%s_dir.vpk" % ext), entries + [("scripts/extra." + ext, tex[1])])
        case("extra .%s file" % ext, p("type_%s_dir.vpk" % ext), False, "not allowed")
    # 6. forbidden places and spellings
    write_vpk(p("maps_dir.vpk"), entries + [("maps/thing.vmdl_c", model[1])])
    case("file under maps/", p("maps_dir.vpk"), False, "maps/")
    write_vpk(p("upper_dir.vpk"), entries + [("Materials/Thing.vtex_c", tex[1])])
    case("upper-case path", p("upper_dir.vpk"), False, "lower case")
    write_vpk(p("dotdot_dir.vpk"), entries + [("materials/../x.vtex_c", tex[1])])
    case("path with ..", p("dotdot_dir.vpk"), False, "..")
    # 7. required assets
    write_vpk(p("nomat_dir.vpk"), [model])
    case("model without its material", p("nomat_dir.vpk"), False, "refers to")
    write_vpk(p("nomodel_dir.vpk"), mats)
    case("materials but no model", p("nomodel_dir.vpk"), False, "no .vmdl_c")
    vmat = next(e for e in entries if e[0].endswith(".vmat_c"))
    write_vpk(p("notex_dir.vpk"), [model, vmat])
    case("material without its textures", p("notex_dir.vpk"), False, "refers to")
    # 8. payload that is not a compiled resource, with a perfectly valid CRC
    write_vpk(p("garbage_dir.vpk"), [model] + [(e[0], b"hello" * 100) if e[0] == tex[0] else e for e in mats])
    case("texture replaced by junk bytes", p("garbage_dir.vpk"), False, "not a compiled resource")
    write_vpk(p("empty_dir.vpk"), [])
    case("empty pak", p("empty_dir.vpk"), False, "no entries")
    # 9. cross-pak: same path, different bytes = conflict; same bytes = fine
    other_model = (model[0], model[1][:-1] + bytes([model[1][-1] ^ 1]))
    write_vpk(p("pak98_dir.vpk"), [other_model] + mats)
    case("two paks, same model path, different bytes", [p("good_dir.vpk"), p("pak98_dir.vpk")], False, "differs between")
    write_vpk(p("pak97_dir.vpk"), [("models/other/thing.vmdl_c", model[1])] + mats)
    case("two paks sharing identical material files", [p("good_dir.vpk"), p("pak97_dir.vpk")], True)

    # 10. the old entry point must give the same answer on the truncated pak
    for script, args in (("vpk_list.py", []), ("vpk_check.py", [])):
        r = subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(HERE), script), p("truncated_dir.vpk")] + args,
                           capture_output=True, text=True)
        good = r.returncode != 0 and "RESULT: strict check PASS" not in r.stdout and not r.stdout.strip().startswith("PASS")
        if not good:
            fails += 1
        print("%s: %-44s exit code %d" % ("PASS" if good else "FAIL", script + " rejects the truncated pak", r.returncode))

    print("%s: vpk_check regression, %d failure(s)" % ("PASS" if fails == 0 else "FAIL", fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
