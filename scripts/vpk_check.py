"""Strict check of the paks this project installs. Read-only, standard library only.

  python -I vpk_check.py <pak_dir.vpk> [more paks ...] [--stock-index index.json] [--json] [--full]
  python -I vpk_check.py --build-stock-index index.json <game pak01_dir.vpk> [<core pak01_dir.vpk> ...]

One pak:   PASS only if every rule below holds.
Many paks: the same per pak, plus a cross-pak path check (two paks carrying the same path with different
           bytes is a conflict; identical bytes is reported as a harmless duplicate).

Rules (CLAUDE.md hard rule 5 and the compile recipe):
  container   VPK v2 signature; the file is exactly as long as its header says; every byte of every entry is
              inside the file (no external archive parts); the three whole-file checksums match
  payload     every entry's CRC32 matches its bytes; every entry is a Source 2 compiled resource
  types       only .vmdl_c, .vmat_c, .vtex_c
  paths       lower case, forward slashes, no '..', nothing under maps/, no duplicate path inside one pak
  required    at least one .vmdl_c; every material a model refers to and every texture a material refers to
              exists in the same pak or (with --stock-index) in the stock game

Exit code: 0 PASS, 1 FAIL, 3 usage error.
"""
import argparse
import hashlib
import json
import os
import struct
import sys
import zlib

SIGNATURE = 0x55AA1234
EMBEDDED = 0x7FFF
ALLOWED = ("vmdl_c", "vmat_c", "vtex_c")
# A reference of one of these kinds must resolve, or the model renders wrong (error material, dark, missing).
REQUIRED_REF_EXT = {"vmdl_c": ("vmat",), "vmat_c": ("vtex",), "vtex_c": ()}


class VpkError(Exception):
    pass


def _cstring(buf, pos):
    end = buf.find(b"\x00", pos)
    if end < 0:
        raise VpkError("directory tree: unterminated string at offset %d" % pos)
    return buf[pos:end].decode("utf-8", errors="replace"), end + 1


def read_tree(tree):
    """Yields (path, ext, crc, preload_bytes, archive, offset, length)."""
    pos = 0
    out = []
    try:
        while True:
            ext, pos = _cstring(tree, pos)
            if ext == "":
                break
            while True:
                folder, pos = _cstring(tree, pos)
                if folder == "":
                    break
                while True:
                    name, pos = _cstring(tree, pos)
                    if name == "":
                        break
                    crc, preload, archive, offset, length, term = struct.unpack_from("<IHHIIH", tree, pos)
                    pos += 18
                    if term != 0xFFFF:
                        raise VpkError("directory tree: bad entry terminator at offset %d" % pos)
                    pre = tree[pos:pos + preload]
                    if len(pre) != preload:
                        raise VpkError("directory tree: preload data of %r runs past the tree" % name)
                    pos += preload
                    path = ("" if folder == " " else folder + "/") + name + ("" if ext == " " else "." + ext)
                    out.append(dict(path=path, ext="" if ext == " " else ext, crc=crc, preload=pre,
                                    archive=archive, offset=offset, length=length))
    except struct.error:
        raise VpkError("directory tree: truncated entry")
    return out


def resource_refs(data):
    """External references (RERL block) of a compiled Source 2 resource. Raises VpkError if `data` is not one."""
    if len(data) < 16:
        raise VpkError("too short to be a compiled resource (%d bytes)" % len(data))
    file_size, header_version, _version, block_offset, block_count = struct.unpack_from("<IHHII", data, 0)
    if header_version != 12:
        raise VpkError("not a compiled resource (header version %d)" % header_version)
    if file_size > len(data) or file_size < 16:
        raise VpkError("resource header says %d bytes, entry holds %d" % (file_size, len(data)))
    if block_count == 0 or block_count > 64:
        raise VpkError("implausible resource block count %d" % block_count)
    refs = []
    kinds = []
    pos = 8 + block_offset
    for _ in range(block_count):
        if pos + 12 > len(data):
            raise VpkError("resource block table runs past the entry")
        kind, off, size = struct.unpack_from("<4sII", data, pos)
        start = pos + 4 + off
        if start + size > len(data):
            raise VpkError("resource block %s runs past the entry" % kind.decode("ascii", "replace"))
        kinds.append(kind.decode("ascii", "replace"))
        if kind == b"RERL" and size >= 8:
            roff, count = struct.unpack_from("<II", data, start)
            ent = start + roff
            for i in range(count):
                p = ent + 16 * i
                (noff,) = struct.unpack_from("<q", data, p + 8)
                s = p + 8 + noff
                e = data.find(b"\x00", s)
                if s < 0 or e < 0:
                    raise VpkError("RERL name runs past the entry")
                refs.append(data[s:e].decode("utf-8", errors="replace"))
        pos += 12
    if "DATA" not in kinds:
        raise VpkError("compiled resource has no DATA block")
    return refs, kinds


def check_pak(path, stock=None):
    """Returns a report dict; report['problems'] is empty when the pak passes."""
    rep = dict(vpk=path, bytes=0, sha256=None, entries=[], problems=[], notes=[])
    prob = rep["problems"].append
    try:
        with open(path, "rb") as fh:
            blob = fh.read()
    except OSError as exc:
        prob("cannot read: %s" % exc)
        return rep
    rep["bytes"] = len(blob)
    rep["sha256"] = hashlib.sha256(blob).hexdigest().upper()
    if len(blob) < 28:
        prob("file shorter than a VPK v2 header (%d bytes)" % len(blob))
        return rep
    sig, version, tree_size, data_size, amd5_size, omd5_size, sig_size = struct.unpack_from("<7I", blob, 0)
    if sig != SIGNATURE:
        prob("bad signature 0x%08X" % sig)
        return rep
    if version != 2:
        prob("unsupported VPK version %d" % version)
        return rep
    expected = 28 + tree_size + data_size + amd5_size + omd5_size + sig_size
    if len(blob) != expected:
        prob("file is %d bytes but its header describes %d (tree %d + data %d + checksums %d): %s" % (
            len(blob), expected, tree_size, data_size, amd5_size + omd5_size + sig_size,
            "payload missing or truncated" if len(blob) < expected else "trailing bytes"))
    tree = blob[28:28 + tree_size]
    if len(tree) != tree_size:
        prob("directory tree truncated")
        return rep
    try:
        entries = read_tree(tree)
    except VpkError as exc:
        prob(str(exc))
        return rep
    if not entries:
        prob("pak has no entries")
    data0 = 28 + tree_size
    # whole-file checksums (VPK v2 "other MD5" section): tree, archive-MD5 section, everything before the last one
    o0 = data0 + data_size + amd5_size
    if omd5_size == 48 and o0 + 48 <= len(blob):
        if blob[o0:o0 + 16] != hashlib.md5(tree).digest():
            prob("directory tree checksum mismatch")
        if blob[o0 + 16:o0 + 32] != hashlib.md5(blob[data0 + data_size:o0]).digest():
            prob("archive checksum section mismatch")
        if blob[o0 + 32:o0 + 48] != hashlib.md5(blob[:o0 + 32]).digest():
            prob("whole-file checksum mismatch")
    elif len(blob) == expected:
        prob("pak carries no whole-file checksums (other-MD5 section is %d bytes)" % omd5_size)
    seen = {}
    models = 0
    payloads = {}
    for e in entries:
        p = e["path"]
        ext = e["ext"].lower()
        row = dict(path=p, ext=ext, size=len(e["preload"]) + e["length"], crc="%08X" % e["crc"], ok=True)
        rep["entries"].append(row)

        def bad(msg, row=row, p=p):
            row["ok"] = False
            prob("%s: %s" % (p, msg))

        if p in seen:
            bad("listed twice in this pak")
        seen[p] = row
        if ext not in ALLOWED:
            bad("file type .%s is not allowed (only %s)" % (ext or "(none)", ", ".join("." + a for a in ALLOWED)))
        if p != p.lower() or "\\" in p or ".." in p.split("/") or p.startswith("/"):
            bad("path must be lower case with forward slashes and no '..'")
        if p.lower().startswith("maps/"):
            bad("nothing may be shipped under maps/")
        if e["archive"] != EMBEDDED:
            bad("data lives in external archive part %d, which is not part of this file" % e["archive"])
            continue
        if e["offset"] + e["length"] > data_size or data0 + e["offset"] + e["length"] > len(blob):
            bad("payload missing: needs bytes %d..%d of a %d-byte data section (%d present)" % (
                e["offset"], e["offset"] + e["length"], data_size, max(0, len(blob) - data0)))
            continue
        data = e["preload"] + blob[data0 + e["offset"]:data0 + e["offset"] + e["length"]]
        crc = zlib.crc32(data) & 0xFFFFFFFF
        if crc != e["crc"]:
            bad("payload CRC %08X does not match the directory's %08X" % (crc, e["crc"]))
            continue
        if ext in ALLOWED:
            try:
                refs, _kinds = resource_refs(data)
            except (VpkError, struct.error) as exc:
                bad(str(exc))
                continue
            row["refs"] = refs
            payloads[p] = (ext, refs)
            if ext == "vmdl_c":
                models += 1
    if entries and models == 0:
        prob("no .vmdl_c in the pak (a hero pak must carry its model)")
    # required assets: what each model/material refers to must exist here or in the stock game
    local = set(seen)
    for p, (ext, refs) in sorted(payloads.items()):
        for r in refs:
            rext = r.rsplit(".", 1)[-1].lower() if "." in r else ""
            target = r.lower().replace("\\", "/") + "_c"
            if target in local:
                continue
            if stock is not None and target in stock:
                continue
            if rext in REQUIRED_REF_EXT.get(ext, ()):
                if stock is None:
                    rep["notes"].append("%s -> %s not in this pak (no stock index given, cannot tell if stock has it)" % (p, r))
                else:
                    seen[p]["ok"] = False
                    prob("%s: refers to %s, which is neither in this pak nor in the stock game" % (p, r))
            elif stock is not None:
                rep["notes"].append("%s -> %s resolves nowhere (optional reference)" % (p, r))
    return rep


def cross_check(reports):
    """Same path in more than one pak. Returns (conflicts, duplicates) as lists of text lines."""
    by_path = {}
    for rep in reports:
        for e in rep["entries"]:
            by_path.setdefault(e["path"], []).append((os.path.basename(rep["vpk"]), e["crc"], e["size"]))
    conflicts, dups = [], []
    for p, owners in sorted(by_path.items()):
        if len(owners) < 2:
            continue
        if len({(c, s) for _n, c, s in owners}) == 1:
            dups.append("%s: identical in %s" % (p, ", ".join(n for n, _c, _s in owners)))
        else:
            winner = sorted(owners)[0][0]
            conflicts.append("%s: differs between %s (the game would use %s)" % (
                p, ", ".join("%s[%s]" % (n, c) for n, c, _s in owners), winner))
    return conflicts, dups


def build_stock_index(out_path, vpks):
    paths = {}
    sources = []
    for v in vpks:
        with open(v, "rb") as fh:
            head = fh.read(28)
            sig, version, tree_size = struct.unpack_from("<3I", head, 0)
            if sig != SIGNATURE or version != 2:
                raise VpkError("%s is not a VPK v2 directory" % v)
            tree = fh.read(tree_size)
        sources.append(dict(vpk=v, tree_sha256=hashlib.sha256(tree).hexdigest().upper(), tree_bytes=tree_size))
        for e in read_tree(tree):
            paths.setdefault(e["path"].lower(), "%08X" % e["crc"])
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(dict(sources=sources, paths=paths), fh)
    return len(paths), sources


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("vpk", nargs="*")
    ap.add_argument("--stock-index", default="", help="json written by --build-stock-index")
    ap.add_argument("--build-stock-index", default="", metavar="OUT.json")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--full", action="store_true", help="list every entry")
    ap.add_argument("--lookup", action="store_true",
                    help="with --stock-index: print 'path<TAB>crc' for each given game-relative path instead of checking paks")
    args = ap.parse_args()

    if args.lookup:
        try:
            with open(args.stock_index, "r", encoding="utf-8") as fh:
                paths = json.load(fh)["paths"]
        except (OSError, ValueError, KeyError) as exc:
            print("FAIL: cannot read stock index: %s" % exc)
            return 1
        for p in args.vpk:
            print("%s\t%s" % (p, paths.get(p.lower().replace("\\", "/"), "")))
        return 0

    if args.build_stock_index:
        if not args.vpk:
            print("FAIL: --build-stock-index needs the game's pak01_dir.vpk")
            return 3
        try:
            n, _src = build_stock_index(args.build_stock_index, args.vpk)
        except (OSError, VpkError) as exc:
            print("FAIL: %s" % exc)
            return 1
        print("PASS: stock index with %d paths -> %s" % (n, args.build_stock_index))
        return 0
    if not args.vpk:
        ap.print_usage()
        return 3
    stock = None
    if args.stock_index:
        try:
            with open(args.stock_index, "r", encoding="utf-8") as fh:
                stock = json.load(fh)["paths"]
        except (OSError, ValueError, KeyError) as exc:
            print("FAIL: cannot read stock index: %s" % exc)
            return 1
    reports = [check_pak(v, stock) for v in args.vpk]
    conflicts, dups = cross_check(reports) if len(reports) > 1 else ([], [])
    ok = all(not r["problems"] for r in reports) and not conflicts
    if args.json:
        print(json.dumps(dict(ok=ok, paks=reports, conflicts=conflicts, duplicates=dups), indent=1))
        return 0 if ok else 1
    for r in reports:
        good = not r["problems"]
        print("%s  %s  %d entries, %d bytes, sha256 %s" % (
            "ok  " if good else "BAD ", os.path.basename(r["vpk"]), len(r["entries"]), r["bytes"], (r["sha256"] or "?")[:16]))
        if args.full:
            for e in sorted(r["entries"], key=lambda x: x["path"]):
                print("    %10d  %s  %s" % (e["size"], e["crc"], e["path"]))
        for p in r["problems"]:
            print("    PROBLEM: %s" % p)
        for n in r["notes"]:
            print("    note: %s" % n)
    for c in conflicts:
        print("CONFLICT: %s" % c)
    for d in dups:
        print("duplicate (harmless): %s" % d)
    if ok:
        print("PASS: %d pak(s): three file types only, payload intact, references resolve%s" % (
            len(reports), "" if stock is not None else " (stock references not checked: no --stock-index)"))
        return 0
    print("FAIL: %d problem(s)%s" % (sum(len(r["problems"]) for r in reports),
                                     ", %d cross-pak conflict(s)" % len(conflicts) if conflicts else ""))
    return 1


if __name__ == "__main__":
    sys.exit(main())
