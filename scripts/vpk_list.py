"""List the contents of a Valve VPK v2 directory file without extracting it. Read-only, standard library only.

  python -I vpk_list.py <pak_dir.vpk> [--full] [--json]

This is a LISTING tool, for looking at a pak (a download, a reference mod). It never prints PASS.
Whether a pak may be installed is decided by vpk_check.py, which also reads every payload byte:
this script ends by running that check and returns its exit code, so anything that still calls
vpk_list.py as a gate gets the strict answer.

Exit code 0 = the strict check passed, 1 = it failed or the file is not a readable VPK v2.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vpk_check  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("vpk")
    ap.add_argument("--full", action="store_true", help="print every entry")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--stock-index", default="", help="passed on to the strict check")
    args = ap.parse_args()

    stock = None
    if args.stock_index:
        with open(args.stock_index, "r", encoding="utf-8") as fh:
            stock = json.load(fh)["paths"]
    rep = vpk_check.check_pak(args.vpk, stock)
    entries = rep["entries"]
    by_ext = {}
    for e in entries:
        slot = by_ext.setdefault(e["ext"], [0, 0])
        slot[0] += 1
        slot[1] += e["size"]
    ok = not rep["problems"]
    if args.json:
        print(json.dumps({
            "vpk": args.vpk, "count": len(entries), "bytes": rep["bytes"], "sha256": rep["sha256"],
            "by_ext": {k: {"count": v[0], "bytes": v[1]} for k, v in by_ext.items()},
            "entries": entries if args.full else None,
            "installable": ok, "problems": rep["problems"],
        }, indent=1))
        return 0 if ok else 1
    print("VPK: %s (%d bytes on disk)" % (args.vpk, rep["bytes"]))
    print("entries listed in its directory: %d" % len(entries))
    print("%-12s %8s %14s" % ("ext", "count", "bytes"))
    for ext in sorted(by_ext, key=lambda k: -by_ext[k][1]):
        print("%-12s %8d %14d" % (ext or "(none)", by_ext[ext][0], by_ext[ext][1]))
    if args.full:
        for e in sorted(entries, key=lambda x: x["path"]):
            print("%12d  %s" % (e["size"], e["path"]))
    if ok:
        print("RESULT: strict check PASS (three file types, payload intact%s)" % (
            "" if stock is not None else "; stock references not checked"))
        return 0
    for p in rep["problems"][:12]:
        print("PROBLEM: %s" % p)
    if len(rep["problems"]) > 12:
        print("... and %d more" % (len(rep["problems"]) - 12))
    print("RESULT: strict check FAIL (not installable)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
