"""List the contents of a Valve VPK v2 directory file without extracting it.

Read-only. Standard library only, so it runs under Blender's bundled Python:
  python -I vpk_list.py <pak_dir.vpk> [--full] [--json] [--allow ext,ext,...]

Exit code 0 = parsed and every entry has an allowed extension.
Exit code 2 = parsed, but entries with extensions outside the allow list exist.
Exit code 1 = not a valid VPK v2 / parse error.
"""
import argparse
import json
import struct
import sys

SIGNATURE = 0x55AA1234

# Extensions an asset-only visual mod may contain.
DEFAULT_ALLOW = {
    "vmdl_c", "vmat_c", "vtex_c", "vmesh_c", "vmorf_c", "vphys_c",
    "vagrp_c", "vanim_c", "vseq_c",
}
# Never acceptable in a pak we install.
ALWAYS_FLAG = {
    "exe", "dll", "bat", "cmd", "ps1", "vbs", "js", "lua", "py", "gi", "cfg",
    "vdata_c", "vjs_c", "vts_c", "vxml_c", "vcss_c", "vpk",
}


def read_cstring(buf, pos):
    end = buf.index(b"\x00", pos)
    return buf[pos:end].decode("utf-8", errors="replace"), end + 1


def parse(path):
    with open(path, "rb") as fh:
        header = fh.read(28)
        if len(header) < 28:
            raise ValueError("file shorter than a VPK v2 header")
        sig, version, tree_size, data_size, md5a, md5o, sigsz = struct.unpack("<7I", header)
        if sig != SIGNATURE:
            raise ValueError("bad signature 0x%08X" % sig)
        if version != 2:
            raise ValueError("unsupported VPK version %d" % version)
        tree = fh.read(tree_size)
        if len(tree) != tree_size:
            raise ValueError("truncated directory tree")
    entries = []
    pos = 0
    while True:
        ext, pos = read_cstring(tree, pos)
        if ext == "":
            break
        while True:
            folder, pos = read_cstring(tree, pos)
            if folder == "":
                break
            while True:
                name, pos = read_cstring(tree, pos)
                if name == "":
                    break
                crc, preload, archive, offset, length, term = struct.unpack_from("<IHHIIH", tree, pos)
                pos += 18
                if term != 0xFFFF:
                    raise ValueError("bad entry terminator at tree offset %d" % pos)
                pos += preload
                folder_part = "" if folder == " " else folder + "/"
                ext_part = "" if ext == " " else "." + ext
                entries.append({
                    "path": folder_part + name + ext_part,
                    "ext": "" if ext == " " else ext.lower(),
                    "size": preload + length,
                    "archive": archive,
                    "crc": "%08x" % crc,
                })
    return {
        "tree_size": tree_size,
        "data_size": data_size,
        "entries": entries,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("vpk")
    ap.add_argument("--full", action="store_true", help="print every entry")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--allow", default="", help="extra allowed extensions, comma separated")
    args = ap.parse_args()

    allow = set(DEFAULT_ALLOW)
    allow.update(e.strip().lower() for e in args.allow.split(",") if e.strip())

    try:
        info = parse(args.vpk)
    except (ValueError, OSError, struct.error) as exc:
        print("FAIL: %s: %s" % (args.vpk, exc))
        return 1

    entries = info["entries"]
    by_ext = {}
    for e in entries:
        slot = by_ext.setdefault(e["ext"], [0, 0])
        slot[0] += 1
        slot[1] += e["size"]
    outside = [e for e in entries if e["ext"] not in allow]
    flagged = [e for e in entries if e["ext"] in ALWAYS_FLAG]
    external = sorted({e["archive"] for e in entries if e["archive"] != 0x7FFF})

    if args.json:
        print(json.dumps({
            "vpk": args.vpk,
            "count": len(entries),
            "by_ext": {k: {"count": v[0], "bytes": v[1]} for k, v in by_ext.items()},
            "outside_allow": [e["path"] for e in outside],
            "flagged": [e["path"] for e in flagged],
            "external_archives": external,
            "entries": entries if args.full else None,
        }, indent=1))
    else:
        print("VPK: %s" % args.vpk)
        print("entries: %d, tree %d bytes, embedded data %d bytes" % (len(entries), info["tree_size"], info["data_size"]))
        if external:
            print("references external archive parts: %s" % external)
        print("%-12s %8s %14s" % ("ext", "count", "bytes"))
        for ext in sorted(by_ext, key=lambda k: -by_ext[k][1]):
            print("%-12s %8d %14d" % (ext or "(none)", by_ext[ext][0], by_ext[ext][1]))
        if args.full:
            for e in sorted(entries, key=lambda x: x["path"]):
                print("%12d  %s" % (e["size"], e["path"]))
        if flagged:
            print("FLAGGED (never allowed):")
            for e in flagged:
                print("  " + e["path"])
        if outside:
            exts = sorted({e["ext"] or "(none)" for e in outside})
            print("outside allow list: %d entries, extensions: %s" % (len(outside), ", ".join(exts)))

    if outside:
        print("RESULT: REVIEW (entries outside the allow list)")
        return 2
    print("RESULT: PASS (asset-only)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
