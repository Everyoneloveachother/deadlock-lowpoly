"""Report the cost of a .glb exported by Source 2 Viewer: vertices, triangles,
materials (draw calls), bones, vertex attributes, and vertex-colour statistics.

Standard library only:
  python -I glb_info.py model.glb [--json] [--colors]
"""
import argparse
import json
import struct
import sys

COMPONENT = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def load_glb(path):
    with open(path, "rb") as fh:
        data = fh.read()
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF":
        raise ValueError("not a glb file")
    pos = 12
    doc = None
    binary = b""
    while pos < length:
        clen, ctype = struct.unpack_from("<I4s", data, pos)
        chunk = data[pos + 8:pos + 8 + clen]
        if ctype == b"JSON":
            doc = json.loads(chunk.decode("utf-8"))
        elif ctype == b"BIN\x00":
            binary = chunk
        pos += 8 + clen
    return doc, binary


def read_accessor(doc, binary, index):
    acc = doc["accessors"][index]
    view = doc["bufferViews"][acc["bufferView"]]
    fmt, size = COMPONENT[acc["componentType"]]
    n = NCOMP[acc["type"]]
    stride = view.get("byteStride") or size * n
    base = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    out = []
    unpack = struct.Struct("<" + fmt * n).unpack_from
    for i in range(acc["count"]):
        out.append(unpack(binary, base + i * stride))
    return out, acc


def normalise(values, acc):
    ct = acc["componentType"]
    if ct == 5121:
        return [tuple(c / 255.0 for c in v) for v in values]
    if ct == 5123:
        return [tuple(c / 65535.0 for c in v) for v in values]
    return values


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("glb")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--colors", action="store_true", help="print the most common vertex colours per primitive")
    args = ap.parse_args()

    try:
        doc, binary = load_glb(args.glb)
    except (OSError, ValueError) as exc:
        print("FAIL: %s" % exc)
        return 1

    materials = [m.get("name", "?") for m in doc.get("materials", [])]
    report = {"file": args.glb, "meshes": [], "bones": 0, "vertices": 0, "triangles": 0, "materials": []}
    used_materials = set()
    for skin in doc.get("skins", []):
        report["bones"] = max(report["bones"], len(skin.get("joints", [])))

    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            pos_acc = doc["accessors"][attrs["POSITION"]]
            verts = pos_acc["count"]
            if "indices" in prim:
                tris = doc["accessors"][prim["indices"]]["count"] // 3
            else:
                tris = verts // 3
            mat = materials[prim["material"]] if "material" in prim and prim["material"] < len(materials) else None
            used_materials.add(mat)
            entry = {
                "mesh": mesh.get("name", "?"),
                "material": mat,
                "vertices": verts,
                "triangles": tris,
                "attributes": sorted(attrs.keys()),
            }
            positions, _pacc = read_accessor(doc, binary, attrs["POSITION"])
            if positions:
                lo = [min(p[i] for p in positions) for i in range(3)]
                hi = [max(p[i] for p in positions) for i in range(3)]
                mean = [sum(p[i] for p in positions) / len(positions) for i in range(3)]
                entry["bounds_min"] = [round(x, 4) for x in lo]
                entry["bounds_max"] = [round(x, 4) for x in hi]
                entry["centroid"] = [round(x, 4) for x in mean]
            if "COLOR_0" in attrs:
                values, acc = read_accessor(doc, binary, attrs["COLOR_0"])
                values = normalise(values, acc)
                rgb = [v[:3] for v in values]
                counts = {}
                for c in rgb:
                    key = tuple(round(x, 3) for x in c)
                    counts[key] = counts.get(key, 0) + 1
                lum = [0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2] for c in rgb]
                entry["color"] = {
                    "unique": len(counts),
                    "mean_luminance": round(sum(lum) / len(lum), 4),
                    "min_luminance": round(min(lum), 4),
                    "max_luminance": round(max(lum), 4),
                    "top": [[list(k), n] for k, n in sorted(counts.items(), key=lambda kv: -kv[1])[:8]],
                }
            if "JOINTS_0" in attrs and "WEIGHTS_0" in attrs and doc.get("skins"):
                joints, _ja = read_accessor(doc, binary, attrs["JOINTS_0"])
                weights, wacc = read_accessor(doc, binary, attrs["WEIGHTS_0"])
                weights = normalise(weights, wacc)
                skin = doc["skins"][0]
                names = [doc["nodes"][j].get("name", str(j)) for j in skin.get("joints", [])]
                totals = {}
                for jv, wv in zip(joints, weights):
                    for j, w in zip(jv, wv):
                        if w > 0.0 and j < len(names):
                            totals[names[j]] = totals.get(names[j], 0.0) + w
                entry["bone_weight"] = {k: round(v, 3) for k, v in totals.items()}
            report["meshes"].append(entry)
            report["vertices"] += verts
            report["triangles"] += tris
    report["materials"] = sorted(m for m in used_materials if m)

    if args.json:
        print(json.dumps(report, indent=1))
        return 0

    print("file      : %s" % args.glb)
    print("vertices  : %d" % report["vertices"])
    print("triangles : %d" % report["triangles"])
    print("materials : %d  (%s)" % (len(report["materials"]), ", ".join(report["materials"])))
    print("bones     : %d" % report["bones"])
    for e in report["meshes"]:
        print("  mesh %-28s v=%-7d t=%-7d mat=%s" % (e["mesh"], e["vertices"], e["triangles"], e["material"]))
        print("       attributes: %s" % ", ".join(e["attributes"]))
        if "bounds_min" in e:
            print("       bounds: min %s  max %s  centroid %s" % (e["bounds_min"], e["bounds_max"], e["centroid"]))
        if "color" in e:
            c = e["color"]
            print("       vertex colour: %d unique, luminance mean %.3f (min %.3f, max %.3f)" % (
                c["unique"], c["mean_luminance"], c["min_luminance"], c["max_luminance"]))
            if args.colors:
                for rgb, n in c["top"]:
                    print("         %5d x  (%.3f, %.3f, %.3f)" % (n, rgb[0], rgb[1], rgb[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
