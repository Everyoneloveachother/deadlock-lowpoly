"""Re-point a decompiled stock hero .vmdl at new low-poly meshes.

Everything else in the stock model is kept as-is: skeleton, attachments, hitboxes,
physics, game data, animation graph references. Only three things change:
  * RenderMeshFile nodes: kept ones get a new filename, the rest are removed
  * BodyGroupChoice mesh lists: removed mesh names are dropped
  * LODGroupList: collapsed to one LOD group holding the kept meshes

Standard library only (runs under Blender's bundled Python):
  python -I rehost_vmdl.py --stock in.vmdl --out out.vmdl --mesh frank=models/x/frank_low.dmx [--mesh ...]

The .vmdl files written by Source 2 Viewer are KV3 text with one token per line,
so the edits are done on lines with brace matching rather than a full parser.
"""
import argparse
import re
import sys

CLASS_RE = re.compile(r'^\s*_class = "([^"]+)"\s*$')
NAME_RE = re.compile(r'^(\s*)name = "([^"]*)"\s*$')
FILE_RE = re.compile(r'^(\s*)filename = "([^"]*)"\s*$')


def strip_strings(line):
    return re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)


def depth_delta(line):
    code = strip_strings(line)
    return code.count("{") + code.count("[") - code.count("}") - code.count("]")


def node_span(lines, class_line):
    """Given the index of a `_class = "X"` line, return (start, end) of its node:
    the `{` line just above and the matching `}` / `},` line."""
    start = class_line - 1
    if lines[start].strip() != "{":
        raise ValueError("line %d: expected '{' above _class" % (class_line + 1))
    depth = 0
    for i in range(start, len(lines)):
        depth += depth_delta(lines[i])
        if depth == 0:
            return start, i
    raise ValueError("line %d: unbalanced node" % (class_line + 1))


def find_classes(lines, wanted):
    out = []
    for i, line in enumerate(lines):
        m = CLASS_RE.match(line)
        if m and m.group(1) == wanted:
            out.append(i)
    return out


def node_name(lines, start, end):
    """Value of the node's own `name = "..."` key (depth 1 inside the node)."""
    depth = 0
    for i in range(start, end + 1):
        if depth == 1:
            m = NAME_RE.match(lines[i])
            if m:
                return m.group(2)
        depth += depth_delta(lines[i])
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stock", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--mesh", action="append", default=[], metavar="NAME=FILE",
                    help="stock mesh name to keep and the content-relative mesh file to use for it")
    args = ap.parse_args()

    keep = {}
    for spec in args.mesh:
        if "=" not in spec:
            print("FAIL: --mesh needs NAME=FILE, got %r" % spec)
            return 1
        name, path = spec.split("=", 1)
        keep[name] = path.replace("\\", "/")
    if not keep:
        print("FAIL: at least one --mesh is required")
        return 1

    with open(args.stock, "r", encoding="utf-8", newline="") as fh:
        raw = fh.read()
    newline = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.split(newline)

    # 1. RenderMeshFile nodes ------------------------------------------------
    stock_meshes = []
    removed = []
    # walk from the bottom so deletions do not shift pending indexes
    for cls_idx in reversed(find_classes(lines, "RenderMeshFile")):
        start, end = node_span(lines, cls_idx)
        name = node_name(lines, start, end)
        stock_meshes.append(name)
        if name in keep:
            hit = False
            for i in range(start, end + 1):
                m = FILE_RE.match(lines[i])
                if m:
                    lines[i] = '%sfilename = "%s"' % (m.group(1), keep[name])
                    hit = True
                    break
            if not hit:
                print("FAIL: RenderMeshFile %r has no filename key" % name)
                return 1
        else:
            removed.append(name)
            del lines[start:end + 1]
    stock_meshes.reverse()
    missing = [n for n in keep if n not in stock_meshes]
    if missing:
        print("FAIL: mesh name(s) not in the stock model: %s (stock has: %s)" % (", ".join(missing), ", ".join(stock_meshes)))
        return 1

    # 2. BodyGroupChoice mesh lists -------------------------------------------
    emptied = []
    for cls_idx in reversed(find_classes(lines, "BodyGroupChoice")):
        start, end = node_span(lines, cls_idx)
        choice = node_name(lines, start, end)
        i = start
        while i <= end:
            if lines[i].strip().startswith("meshes ="):
                # entries sit between the following '[' and its ']'
                j = i + 1
                while lines[j].strip() != "[":
                    j += 1
                k = j + 1
                kept_any = False
                while lines[k].strip() not in ("]", "],"):
                    m = re.match(r'^\s*"([^"]*)",?\s*$', lines[k])
                    if m and m.group(1) not in keep:
                        del lines[k]
                        end -= 1
                        continue
                    if m:
                        kept_any = True
                    k += 1
                if not kept_any:
                    emptied.append(choice)
                i = k
            i += 1

    # 3. LODGroupList ----------------------------------------------------------
    lod_lists = find_classes(lines, "LODGroupList")
    if len(lod_lists) > 1:
        print("FAIL: more than one LODGroupList")
        return 1
    if lod_lists:
        start, end = node_span(lines, lod_lists[0])
        indent = re.match(r"^\s*", lines[start]).group(0)
        tail = "," if lines[end].strip().endswith(",") else ""
        t = "\t"
        block = [
            indent + "{",
            indent + t + '_class = "LODGroupList"',
            indent + t + "children = ",
            indent + t + "[",
            indent + t * 2 + "{",
            indent + t * 3 + '_class = "LODGroup"',
            indent + t * 3 + "switch_threshold = 0.0",
            indent + t * 3 + "mesh_references = ",
            indent + t * 3 + "[",
        ]
        for name in stock_meshes:
            if name in keep:
                block += [indent + t * 4 + "{", indent + t * 5 + 'mesh_name = "%s"' % name, indent + t * 4 + "},"]
        block += [
            indent + t * 3 + "]",
            indent + t * 2 + "},",
            indent + t + "]",
            indent + "}" + tail,
        ]
        lines[start:end + 1] = block

    # ---- sanity ----------------------------------------------------------------
    total = sum(depth_delta(l) for l in lines)
    if total != 0:
        print("FAIL: brace balance is %d after editing" % total)
        return 1
    leftovers = []
    for name in removed:
        pat = '"%s"' % name
        hits = [i + 1 for i, l in enumerate(lines) if pat in l]
        if hits:
            leftovers.append("%s (lines %s)" % (name, ", ".join(str(h) for h in hits[:5])))

    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        fh.write(newline.join(lines))

    print("stock meshes : %s" % ", ".join(stock_meshes))
    print("kept         : %s" % ", ".join("%s -> %s" % (n, keep[n]) for n in stock_meshes if n in keep))
    print("removed      : %s" % (", ".join(removed) or "(none)"))
    if emptied:
        print("WARNING: body group choices left with no mesh: %s" % ", ".join(str(e) for e in emptied))
    if leftovers:
        print("WARNING: removed mesh names still referenced: %s" % "; ".join(leftovers))
    print("PASS: wrote %s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
