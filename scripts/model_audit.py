"""Audit of the models this project ships against the current stock game. Read-only.

  python -I model_audit.py <pak_dir.vpk> [more paks ...] [--json out.json] [--work DIR] [--no-glb]
                           [--game-pak <game>\\citadel\\pak01_dir.vpk] [--s2v Source2Viewer-CLI.exe]

Standard library + numpy. Compiled blocks are turned into text by Source 2 Viewer CLI (tools\\s2v) and parsed
here; vertex and index buffers of OUR models are decoded here (meshoptimizer codecs); stock buffers are not
(many are zstd-compressed and this Python has no zstd), so the two geometry comparisons that need stock
vertices (bind-pose silhouette, which stock parts have no counterpart) go through a glb export by the same tool
and are skipped with --no-glb.

For every .vmdl_c in a pak the stock file at the same path is read from the current game and compared.
One line per check:

  PASS         compared, and equal to stock or inside the project's budget
  FAIL         compared, and the content is not stock's where the project promises stock (skeleton, attachments,
               hitboxes, outline switches, size and outline, data carried over such as physics, animation and the
               model's keyvalues), or a budget is exceeded (triangles, materials, texture size, cloth)
  WARN         compared, and it differs from stock in form only (order, naming, re-encoding inside the tolerance) or
               in a way whose effect cannot be decided from files
  INFO         a number worth having, no verdict
  NOT CHECKED  the compiled format (or this script) cannot answer it; nothing is claimed
  ERROR        the check itself broke; treat as not checked

A FAIL says what the files contain. It does not say the difference is visible or matters in a match; docs\\AUDIT.md
lists the in-game check that settles each one.

Exit code: 0 no FAIL and no ERROR, 1 at least one FAIL, 2 ERROR without FAIL, 3 usage error.

What "equal to stock" means here: same game path, stock read from the game install found through the Steam
registry key and library list (the same way scripts\\DeadlockCommon.psm1 does it), CRC-checked on read.
"""
import argparse
import hashlib
import json
import math
import os
import re
import struct
import subprocess
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)          # needed because the interpreter runs with -I
import vpk_check                      # noqa: E402  (VPK tree reader, RERL parser)

try:
    import numpy as np
except ImportError:                   # pragma: no cover
    np = None

PROJECT = os.path.dirname(HERE)
DEADLOCK_APPID = "1422450"

# Budgets (CLAUDE.md)
HERO_TRIS = 2500
HERO_MATERIALS = 1
HERO_TEXTURE_PX = 64
OTHER_TRI_FRACTION = 0.25

# Tolerances
TOL_POS = 0.01        # game units, bind pose position
TOL_ANGLE = 0.1       # degrees, bind pose rotation
TOL_FLOAT = 1e-4      # generic float comparison (absolute, plus 1e-5 relative)
BOUNDS_PASS = (3.0, 0.03)   # bounding box face may move by max(3 units, 3 % of the stock extent)
BOUNDS_FAIL = 0.10          # ...and fails beyond 10 % of the stock extent
SIL_PASS, SIL_FAIL = 0.85, 0.70   # bind-pose silhouette overlap (intersection over union)
COVER_CELL = 3.0      # game units; a stock vertex counts as covered if our surface is within ~1-2 cells

STATUSES = ("PASS", "FAIL", "WARN", "INFO", "NOT CHECKED", "ERROR")

BONE_FLAGS = {
    0x4: "flex_driver", 0x8: "cloth", 0x10: "physics", 0x20: "attachment", 0x40: "animation", 0x80: "mesh",
    0x100: "hitbox", 0x40000: "bonemerge_read", 0x80000: "bonemerge_write", 0x100000: "blend_prealigned",
    0x200000: "rigid_length", 0x400000: "procedural",
}
# bits that legitimately change when the render mesh is replaced: mesh use, vertex use per LOD (0x400..0x20000)
BONE_FLAGS_MESH = 0x80 | 0x3FC00


class AuditError(Exception):
    pass


# --------------------------------------------------------------------------------------------- KV3 text

_KV_TOK = re.compile(r'\s+|<!--.*?-->|("""(?:.|\n)*?"""|"(?:[^"\\]|\\.)*")|([{}\[\]=,])|(#\[[^\]]*\])|([^\s{}\[\]=,"]+)',
                     re.S)
_KV_INT = re.compile(r'^[+-]?\d+$')
_KV_FLOAT = re.compile(r'^[+-]?(\d+\.?\d*([eE][+-]?\d+)?|\.\d+([eE][+-]?\d+)?|inf|nan)$', re.I)


def _kv_tokens(text):
    out = []
    pos = 0
    n = len(text)
    match = _KV_TOK.match
    while pos < n:
        m = match(text, pos)
        if m is None:
            raise AuditError("KV3 text: cannot tokenise at offset %d: %r" % (pos, text[pos:pos + 40]))
        pos = m.end()
        g = m.lastindex
        if g == 1:
            s = m.group(1)
            s = s[3:-3] if s.startswith('"""') else s[1:-1]
            if "\\" in s:
                s = s.replace('\\"', '"').replace("\\n", "\n").replace("\\t", "\t").replace("\\\\", "\\")
            out.append(("s", s))
        elif g == 2:
            out.append((m.group(2), None))
        elif g == 3:
            out.append(("s", m.group(3)))
        elif g == 4:
            out.append(("w", m.group(4)))
    return out


def parse_kv3(text):
    """Parses the KeyValues3 text that Source 2 Viewer prints for a block. Objects -> dict, arrays -> list,
    resource:"x" -> "x"."""
    toks = _kv_tokens(text)
    pos = [0]

    def value():
        kind, val = toks[pos[0]]
        pos[0] += 1
        if kind == "{":
            obj = {}
            while True:
                k, kv = toks[pos[0]]
                pos[0] += 1
                if k == "}":
                    return obj
                if k not in ("w", "s"):
                    raise AuditError("KV3 text: expected a key, got %r" % k)
                if toks[pos[0]][0] != "=":
                    raise AuditError("KV3 text: expected '=' after key %r" % kv)
                pos[0] += 1
                obj[kv] = value()
        if kind == "[":
            arr = []
            while True:
                k, _ = toks[pos[0]]
                if k == "]":
                    pos[0] += 1
                    return arr
                if k == ",":
                    pos[0] += 1
                    continue
                arr.append(value())
        if kind == "s":
            return val
        if kind == "w":
            if val == "true":
                return True
            if val == "false":
                return False
            if val == "null":
                return None
            if _KV_INT.match(val):
                return int(val)
            if _KV_FLOAT.match(val):
                return float(val)
            if val.endswith(":") and pos[0] < len(toks) and toks[pos[0]][0] == "s":
                pos[0] += 1
                return toks[pos[0] - 1][1]
            return val
        raise AuditError("KV3 text: unexpected token %r" % kind)

    if not toks:
        raise AuditError("KV3 text: empty block")
    return value()


_SECTION = re.compile(r'^--- Data for block "([A-Za-z0-9_]+)" ---[ \t]*\r?$', re.M)


def split_sections(text):
    """[(block name, body text)] in the order Source 2 Viewer printed them."""
    marks = list(_SECTION.finditer(text))
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append((m.group(1), text[m.end():end]))
    return out


# --------------------------------------------------------------------------------------------- compiled files

def block_table(data):
    """[(kind, start, size)] of a compiled Source 2 resource."""
    if len(data) < 16:
        raise AuditError("too short to be a compiled resource")
    _size, header_version, _version, block_offset, block_count = struct.unpack_from("<IHHII", data, 0)
    if header_version != 12:
        raise AuditError("not a compiled resource (header version %d)" % header_version)
    out = []
    pos = 8 + block_offset
    for _ in range(block_count):
        kind, off, size = struct.unpack_from("<4sII", data, pos)
        start = pos + 4 + off
        if start + size > len(data):
            raise AuditError("block runs past the end of the file")
        out.append((kind.decode("ascii", "replace"), start, size))
        pos += 12
    return out


def external_refs(data):
    """Names in the RERL block. (vpk_check.resource_refs refuses files with more than 64 blocks; stock heroes
    have 88, so the same layout is read here from the block table.)"""
    refs = []
    for kind, start, size in block_table(data):
        if kind == "RERL" and size >= 8:
            roff, count = struct.unpack_from("<II", data, start)
            ent = start + roff
            for i in range(count):
                p = ent + 16 * i
                (noff,) = struct.unpack_from("<q", data, p + 8)
                s = p + 8 + noff
                e = data.find(b"\x00", s)
                if s < 0 or e < 0:
                    raise AuditError("RERL name runs past the file")
                refs.append(data[s:e].decode("utf-8", errors="replace"))
    return refs


def vtex_size(data):
    """(width, height, depth, mip levels) from a compiled texture's DATA block."""
    for kind, start, size in block_table(data):
        if kind == "DATA" and size >= 28:
            _version, _flags = struct.unpack_from("<HH", data, start)
            width, height, depth, _fmt, mips = struct.unpack_from("<HHHBB", data, start + 20)
            return width, height, depth, mips
    raise AuditError("texture has no DATA block")


class Vpk:
    """Read-only VPK v2 (single file or _dir + numbered parts). Uses vpk_check.read_tree."""

    def __init__(self, path):
        self.path = path
        with open(path, "rb") as fh:
            head = fh.read(28)
            if len(head) < 28:
                raise AuditError("%s: too short for a VPK" % path)
            sig, version, tree_size = struct.unpack_from("<3I", head, 0)
            if sig != vpk_check.SIGNATURE or version != 2:
                raise AuditError("%s: not a VPK v2 directory" % path)
            tree = fh.read(tree_size)
        self.data0 = 28 + tree_size
        self.entries = {}
        for e in vpk_check.read_tree(tree):
            self.entries.setdefault(e["path"].lower(), e)

    def has(self, path):
        return path.lower() in self.entries

    def read(self, path):
        e = self.entries.get(path.lower())
        if e is None:
            return None
        if e["archive"] == vpk_check.EMBEDDED:
            src, off = self.path, self.data0 + e["offset"]
        else:
            if not self.path.lower().endswith("_dir.vpk"):
                raise AuditError("%s: entry in an archive part but the pak is not *_dir.vpk" % self.path)
            src, off = "%s_%03d.vpk" % (self.path[:-8], e["archive"]), e["offset"]
        body = b""
        if e["length"]:
            with open(src, "rb") as fh:
                fh.seek(off)
                body = fh.read(e["length"])
        data = e["preload"] + body
        if zlib.crc32(data) & 0xFFFFFFFF != e["crc"]:
            raise AuditError("%s: CRC mismatch reading %s" % (self.path, path))
        return data


def find_deadlock():
    """(citadel pak01_dir.vpk, core pak01_dir.vpk or None, build id) the way DeadlockCommon.psm1 finds the game."""
    steam = None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = winreg.QueryValueEx(key, "SteamPath")[0]
    except (ImportError, OSError):
        pass
    steam = (steam or r"C:\Program Files (x86)\Steam").replace("/", "\\")
    libs = [steam]
    vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
    if os.path.isfile(vdf):
        with open(vdf, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = re.match(r'^\s*"path"\s+"(.+)"\s*$', line)
                if m:
                    p = m.group(1).replace("\\\\", "\\")
                    if p not in libs:
                        libs.append(p)
    for lib in libs:
        manifest = os.path.join(lib, "steamapps", "appmanifest_%s.acf" % DEADLOCK_APPID)
        if not os.path.isfile(manifest):
            continue
        installdir = build = None
        with open(manifest, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = re.match(r'^\s*"installdir"\s+"(.+)"', line)
                if m:
                    installdir = m.group(1)
                m = re.match(r'^\s*"buildid"\s+"(\d+)"', line)
                if m:
                    build = m.group(1)
        if installdir:
            root = os.path.join(lib, "steamapps", "common", installdir, "game")
            core = os.path.join(root, "core", "pak01_dir.vpk")
            return os.path.join(root, "citadel", "pak01_dir.vpk"), (core if os.path.isfile(core) else None), build
    return None, None, None


class Tools:
    """Source 2 Viewer CLI with a cache keyed by the content hash of the file it is asked about."""

    def __init__(self, s2v, work):
        self.s2v = s2v
        self.work = work
        for sub in ("files", "dump", "glb"):
            os.makedirs(os.path.join(work, sub), exist_ok=True)

    def stash(self, data, name):
        sha = hashlib.sha256(data).hexdigest()[:16]
        folder = os.path.join(self.work, "files", sha)
        path = os.path.join(folder, name)
        if not (os.path.isfile(path) and os.path.getsize(path) == len(data)):
            os.makedirs(folder, exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)
        return path, sha

    def dump(self, data, name, blocks):
        path, sha = self.stash(data, name)
        out = os.path.join(self.work, "dump", "%s.%s.txt" % (sha, "-".join(blocks)))
        if os.path.isfile(out):
            with open(out, "r", encoding="utf-8") as fh:
                return fh.read()
        proc = subprocess.run([self.s2v, "-i", path, "-b", ",".join(blocks)], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
        text = proc.stdout.decode("utf-8", errors="replace")
        if proc.returncode != 0 or "--- Resource Blocks" not in text:
            raise AuditError("Source 2 Viewer could not read %s (exit %d): %s" % (
                name, proc.returncode, proc.stderr.decode("utf-8", "replace")[:200]))
        with open(out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        return text

    def glb(self, data, name, clips=None):
        """glb export of a model; with `clips`, including those embedded animations (separate cache entry)."""
        path, sha = self.stash(data, name)
        tag = "" if not clips else "_" + hashlib.sha256(",".join(clips).encode("utf-8")).hexdigest()[:8]
        folder = os.path.join(self.work, "glb", sha + tag)
        out = os.path.join(folder, os.path.splitext(name)[0] + ".glb")
        if os.path.isfile(out):
            return out
        os.makedirs(folder, exist_ok=True)
        extra = ["--gltf_animation_list", ",".join(clips)] if clips else []
        proc = subprocess.run([self.s2v, "-i", path, "--gltf_export_format", "glb", "-o", folder, "-q"] + extra,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if not os.path.isfile(out):
            raise AuditError("glb export of %s failed (exit %d): %s" % (
                name, proc.returncode, (proc.stdout + proc.stderr).decode("utf-8", "replace")[-200:]))
        return out


# --------------------------------------------------------------------------------------------- meshoptimizer

def _decode_bytes(data, pos, end, count, bits):
    """meshopt decodeBytes: `count` (multiple of 16) bytes, 2-bit header per group of 16."""
    groups = count // 16
    header = pos
    pos += (groups + 3) // 4
    if pos > end:
        raise AuditError("vertex codec: header runs past the buffer")
    out = bytearray(count)
    for g in range(groups):
        b = bits[(data[header + g // 4] >> ((g % 4) * 2)) & 3]
        o = g * 16
        if b == 0:
            continue
        if b == 8:
            out[o:o + 16] = data[pos:pos + 16]
            pos += 16
            continue
        hdr = 16 * b // 8
        sentinel = (1 << b) - 1
        var = pos + hdr
        per = 8 // b
        k = o
        for i in range(hdr):
            byte = data[pos + i]
            for j in range(per):
                # 1-bit groups are stored lowest bit first, 2- and 4-bit groups highest bits first
                enc = ((byte >> j) & 1) if b == 1 else (byte >> (8 - b * (j + 1))) & sentinel
                if enc == sentinel:
                    out[k] = data[var]
                    var += 1
                else:
                    out[k] = enc
                k += 1
        pos = var
        if pos > end:
            raise AuditError("vertex codec: group runs past the buffer")
    return out, pos


def decode_vertex_buffer(buf, count, size):
    """meshoptimizer vertex codec, versions 0 and 1. Returns count*size bytes or raises AuditError."""
    if np is None:
        raise AuditError("numpy is not available")
    if not buf or (buf[0] & 0xF0) != 0xA0:
        raise AuditError("not a meshopt vertex stream (first byte %s)" % (("0x%02X" % buf[0]) if buf else "none"))
    version = buf[0] & 0x0F
    if version > 1:
        raise AuditError("meshopt vertex codec version %d is not supported here" % version)
    if size % 4 or size > 256 or size == 0:
        raise AuditError("vertex size %d is not a multiple of 4" % size)
    end = len(buf)
    tail_size = size + (size // 4 if version else 0)
    tail_pad = max(tail_size, 24 if version else 32)
    if end - 1 < tail_pad:
        raise AuditError("vertex codec: stream shorter than its tail")
    tail = end - tail_size
    last = bytearray(buf[tail:tail + size])
    channels = buf[tail + size:tail + size + size // 4] if version else None
    block_max = min((8192 // size) & ~15, 256)
    result = np.zeros((count, size), dtype=np.uint8)
    pos = 1
    done = 0
    bits0 = (0, 2, 4, 8)
    bits1 = (0, 1, 2, 4, 8)
    while done < count:
        n = min(block_max, count - done)
        aligned = (n + 15) & ~15
        control = None
        if version:
            control = buf[pos:pos + size // 4]
            pos += size // 4
        planes = []
        for k in range(size):
            ctrl = (control[k // 4] >> ((k % 4) * 2)) & 3 if version else 0
            if ctrl == 3:
                planes.append(np.frombuffer(bytes(buf[pos:pos + n]), dtype=np.uint8))
                pos += n
                if pos > end:
                    raise AuditError("vertex codec: literal plane runs past the buffer")
            elif ctrl == 2:
                planes.append(np.zeros(n, dtype=np.uint8))
            else:
                bits = bits1[ctrl:ctrl + 4] if version else bits0
                out, pos = _decode_bytes(buf, pos, end, aligned, bits)
                planes.append(np.frombuffer(bytes(out[:n]), dtype=np.uint8))
        for k in range(0, size, 4):
            channel = channels[k // 4] if version else 0
            mode = channel & 3
            if mode == 0:
                for j in range(4):
                    v = planes[k + j]
                    d = ((v >> 1) ^ (0 - (v & 1)).astype(np.uint8)).astype(np.uint8)
                    col = (np.cumsum(d, dtype=np.uint64) + last[k + j]).astype(np.uint8)
                    result[done:done + n, k + j] = col
            elif mode == 1:
                for j in (0, 2):
                    v = planes[k + j].astype(np.uint16) | (planes[k + j + 1].astype(np.uint16) << 8)
                    d = ((v >> 1) ^ (0 - (v & 1)).astype(np.uint16)).astype(np.uint16)
                    p = last[k + j] | (last[k + j + 1] << 8)
                    col = (np.cumsum(d, dtype=np.uint64) + p).astype(np.uint16)
                    result[done:done + n, k + j] = col & 0xFF
                    result[done:done + n, k + j + 1] = col >> 8
            elif mode == 2:
                rot = (32 - (channel >> 4)) & 31
                v = (planes[k].astype(np.uint32) | (planes[k + 1].astype(np.uint32) << 8)
                     | (planes[k + 2].astype(np.uint32) << 16) | (planes[k + 3].astype(np.uint32) << 24))
                if rot:
                    v = ((v << np.uint32(rot)) | (v >> np.uint32(32 - rot))).astype(np.uint32)
                p = last[k] | (last[k + 1] << 8) | (last[k + 2] << 16) | (last[k + 3] << 24)
                v = v.copy()
                v[0] ^= np.uint32(p)
                col = np.bitwise_xor.accumulate(v)
                for j in range(4):
                    result[done:done + n, k + j] = (col >> np.uint32(8 * j)) & 0xFF
            else:
                raise AuditError("vertex codec: unknown channel mode 3")
        last = bytearray(result[done + n - 1].tobytes())
        done += n
    if end - pos != tail_pad:
        raise AuditError("vertex codec: %d bytes left before the tail, expected %d" % (end - pos, tail_pad))
    return result


def decode_index_buffer(buf, count, vertex_count):
    """meshoptimizer triangle index codec, versions 0 and 1. Returns a list of `count` indices."""
    if not buf or (buf[0] & 0xF0) != 0xE0:
        raise AuditError("not a meshopt triangle index stream (first byte %s)" % (("0x%02X" % buf[0]) if buf else "none"))
    version = buf[0] & 0x0F
    if version > 1:
        raise AuditError("meshopt index codec version %d is not supported here" % version)
    if count % 3 or len(buf) < 1 + count // 3 + 16:
        raise AuditError("index codec: stream too short for %d indices" % count)
    edge = [(0xFFFFFFFF, 0xFFFFFFFF)] * 16
    vert = [0xFFFFFFFF] * 16
    eo = vo = 0
    nxt = last = 0
    fecmax = 13 if version >= 1 else 15
    code = 1
    data = 1 + count // 3
    safe_end = len(buf) - 16
    aux = buf[safe_end:]
    out = []

    def varint(pos, base):
        v = 0
        shift = 0
        while True:
            b = buf[pos]
            pos += 1
            v |= (b & 0x7F) << shift
            shift += 7
            if b < 0x80 or shift > 35:
                break
        d = (v >> 1) ^ -(v & 1)
        return (base + d) & 0xFFFFFFFF, pos

    for _ in range(count // 3):
        if data > safe_end:
            raise AuditError("index codec: data runs into the table")
        ct = buf[code]
        code += 1
        if ct < 0xF0:
            fe = ct >> 4
            a, b = edge[(eo - 1 - fe) & 15]
            fec = ct & 15
            if fec < fecmax:
                if fec == 0:
                    c = nxt
                    nxt += 1
                    vert[vo] = c
                    vo = (vo + 1) & 15
                else:
                    c = vert[(vo - 1 - fec) & 15]
                    vert[vo] = c          # written, offset not advanced (matches the encoder)
            else:
                if fec != 15:
                    c = (last + (fec - (fecmax ^ 3))) & 0xFFFFFFFF
                else:
                    c, data = varint(data, last)
                last = c
                vert[vo] = c
                vo = (vo + 1) & 15
            edge[eo] = (c, b)
            eo = (eo + 1) & 15
            edge[eo] = (a, c)
            eo = (eo + 1) & 15
        else:
            if ct < 0xFE:
                ca = aux[ct & 15]
                feb, fec = ca >> 4, ca & 15
                a = nxt
                nxt += 1
                if feb == 0:
                    b = nxt
                    nxt += 1
                else:
                    b = vert[(vo - feb) & 15]
                if fec == 0:
                    c = nxt
                    nxt += 1
                else:
                    c = vert[(vo - fec) & 15]
                vert[vo] = a
                vo = (vo + 1) & 15
                vert[vo] = b
                vo = (vo + (1 if feb == 0 else 0)) & 15
                vert[vo] = c
                vo = (vo + (1 if fec == 0 else 0)) & 15
            else:
                ca = buf[data]
                data += 1
                fea = 0 if ct == 0xFE else 15
                feb, fec = ca >> 4, ca & 15
                if ca == 0:
                    nxt = 0
                if fea == 0:
                    a = nxt
                    nxt += 1
                else:
                    a = 0
                if feb == 0:
                    b = nxt
                    nxt += 1
                else:
                    b = vert[(vo - feb) & 15]
                if fec == 0:
                    c = nxt
                    nxt += 1
                else:
                    c = vert[(vo - fec) & 15]
                if fea == 15:
                    a, data = varint(data, last)
                    last = a
                if feb == 15:
                    b, data = varint(data, last)
                    last = b
                if fec == 15:
                    c, data = varint(data, last)
                    last = c
                vert[vo] = a
                vo = (vo + 1) & 15
                vert[vo] = b
                vo = (vo + (1 if feb in (0, 15) else 0)) & 15
                vert[vo] = c
                vo = (vo + (1 if fec in (0, 15) else 0)) & 15
            edge[eo] = (b, a)
            eo = (eo + 1) & 15
            edge[eo] = (c, b)
            eo = (eo + 1) & 15
            edge[eo] = (a, c)
            eo = (eo + 1) & 15
        out.extend((a, b, c))
    if data != safe_end:
        raise AuditError("index codec: %d data bytes left over" % (safe_end - data))
    if out and max(out) >= vertex_count:
        raise AuditError("index codec: index %d but the vertex buffer has %d vertices" % (max(out), vertex_count))
    return out


# DXGI format -> (numpy dtype, components, normalised divisor or None)
DXGI = {
    2: ("<f4", 4, None), 6: ("<f4", 3, None), 16: ("<f4", 2, None), 41: ("<f4", 1, None),
    10: ("<f2", 4, None), 34: ("<f2", 2, None),
    11: ("<u2", 4, 65535.0), 12: ("<u2", 4, None), 13: ("<i2", 4, 32767.0), 14: ("<i2", 4, None),
    35: ("<u2", 2, 65535.0), 36: ("<u2", 2, None), 37: ("<i2", 2, 32767.0), 38: ("<i2", 2, None),
    28: ("u1", 4, 255.0), 29: ("u1", 4, 255.0), 30: ("u1", 4, None), 31: ("i1", 4, 127.0), 32: ("i1", 4, None),
    42: ("<u4", 1, None),
}


def vertex_field(raw, layout, semantic):
    """Raw (unnormalised) values of one vertex stream, or None if the layout has no such semantic."""
    want = semantic.lower().rstrip("s")
    for f in layout:
        if str(f.get("m_pSemanticName", "")).lower().rstrip("s") == want and f.get("m_nSemanticIndex", 0) == 0:
            fmt = DXGI.get(f.get("m_Format"))
            if fmt is None:
                raise AuditError("vertex format %r of %s is not known to this script" % (f.get("m_Format"), semantic))
            dtype, n, _norm = fmt
            width = np.dtype(dtype).itemsize * n
            off = f.get("m_nOffset", 0)
            return np.ascontiguousarray(raw[:, off:off + width]).view(dtype).reshape(len(raw), n)
    return None


# --------------------------------------------------------------------------------------------- model view

def _q(v):
    return np.asarray(v, dtype=np.float64)


def quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw,
                     aw * bw - ax * bx - ay * by - az * bz])


def quat_rot(q, v):
    x, y, z, w = q
    u = np.array([x, y, z])
    return v + 2.0 * np.cross(u, np.cross(u, v) + w * v)


def quat_angle(a, b):
    a, b = _q(a), _q(b)
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na == 0 or nb == 0:
        return 180.0
    d = min(1.0, abs(float(np.dot(a, b))) / (na * nb))
    return math.degrees(2.0 * math.acos(d))


def quat_matrix(q):
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


class Skeleton:
    def __init__(self, kv):
        sk = kv or {}
        self.names = list(sk.get("m_boneName") or [])
        n = len(self.names)
        self.parents = list(sk.get("m_nParent") or [])
        self.flags = list(sk.get("m_nFlag") or [])
        self.pos = [_q(p) for p in (sk.get("m_bonePosParent") or [])]
        self.rot = [_q(r) for r in (sk.get("m_boneRotParent") or [])]
        self.scale = list(sk.get("m_boneScaleParent") or [])
        self.sphere = list(sk.get("m_boneSphere") or [])
        for label, arr in (("m_nParent", self.parents), ("m_bonePosParent", self.pos), ("m_boneRotParent", self.rot)):
            if len(arr) != n:
                raise AuditError("skeleton: %s has %d entries for %d bones" % (label, len(arr), n))
        self.index = {}
        for i, name in enumerate(self.names):
            self.index.setdefault(name, i)
        self._world = {}

    def parent_name(self, i):
        p = self.parents[i]
        return self.names[p] if 0 <= p < len(self.names) else None

    def ancestors(self, i):
        out = []
        seen = 0
        p = self.parents[i]
        while 0 <= p < len(self.names) and seen <= len(self.names):
            out.append(self.names[p])
            p = self.parents[p]
            seen += 1
        return out

    def world(self, i):
        """(rotation quaternion, position) of the bind pose in model space; scale is compared separately."""
        if i in self._world:
            return self._world[i]
        chain = []
        j = i
        while j not in self._world and 0 <= j < len(self.names) and len(chain) <= len(self.names):
            chain.append(j)
            j = self.parents[j]
        for k in reversed(chain):
            p = self.parents[k]
            if 0 <= p < len(self.names) and p in self._world:
                pq, pp = self._world[p]
                self._world[k] = (quat_mul(pq, self.rot[k]), pp + quat_rot(pq, self.pos[k]))
            else:
                self._world[k] = (self.rot[k], self.pos[k])
        return self._world[i]


class Mesh:
    def __init__(self, model, em, order):
        self.model = model
        self.name = em.get("m_Name", "?")
        self.index = em.get("m_nMeshIndex", order)
        self.em = em
        self.mdat = model.block_at(em.get("m_nDataBlock", -1))
        d = model.data_kv
        lods = d.get("m_refLODGroupMasks") or []
        groups = d.get("m_refMeshGroupMasks") or []
        self.lod_mask = lods[self.index] if self.index < len(lods) else 0
        self.group_mask = groups[self.index] if self.index < len(groups) else 0
        self.draws = []
        lo = [math.inf] * 3
        hi = [-math.inf] * 3
        for so in self.mdat.get("m_sceneObjects") or []:
            for a in range(3):
                lo[a] = min(lo[a], so["m_vMinBounds"][a])
                hi[a] = max(hi[a], so["m_vMaxBounds"][a])
            for dc in so.get("m_drawCalls") or []:
                tri = dc.get("m_nPrimitiveType") == "RENDER_PRIM_TRIANGLES"
                self.draws.append(dict(material=dc.get("m_material") or "", indices=dc.get("m_nIndexCount", 0),
                                       vertices=dc.get("m_nVertexCount", 0), start=dc.get("m_nStartIndex", 0),
                                       base=dc.get("m_nBaseVertex", 0), prim=dc.get("m_nPrimitiveType"),
                                       tris=(dc.get("m_nIndexCount", 0) // 3) if tri else 0))
        self.bounds = (lo, hi) if self.draws else None
        self.tris = sum(dc["tris"] for dc in self.draws)
        sk = self.mdat.get("m_skeleton") or {}
        self.bones = sk.get("m_bones") or []
        self.weight_count = sk.get("m_nBoneWeightCount")
        self.attachments = [(a.get("key"), a.get("value") or {}) for a in (self.mdat.get("m_attachments") or [])]
        self.hitboxsets = [(h.get("key"), h.get("value") or {}) for h in (self.mdat.get("m_hitboxsets") or [])]

    def remap(self):
        """Model bone index for each of this mesh's bones (the mesh's slice of the model's remap table; the
        slice holds further entries after the bones, which are not interpreted here)."""
        d = self.model.data_kv
        table = d.get("m_remappingTable") or []
        starts = d.get("m_remappingTableStarts") or []
        if self.index >= len(starts):
            return None
        a = starts[self.index]
        later = sorted(s for s in starts if s > a)
        seg = table[a:(later[0] if later else len(table))]
        if len(seg) < len(self.bones):
            return None
        return seg[:len(self.bones)]


class Model:
    WANT = ("DATA", "MDAT", "PHYS", "CTRL", "AGRP", "ASEQ", "ANIM", "RED2")

    def __init__(self, data, name, tools):
        self.data = data
        self.name = name
        self.sha = hashlib.sha256(data).hexdigest().upper()
        self.blocks = block_table(data)
        self.refs = external_refs(data)
        secs = split_sections(tools.dump(data, name, self.WANT))
        idx = [i for i, b in enumerate(self.blocks) if b[0] in self.WANT]
        if [s[0] for s in secs] != [self.blocks[i][0] for i in idx]:
            raise AuditError("%s: Source 2 Viewer printed blocks %s, the file has %s" % (
                name, [s[0] for s in secs][:12], [self.blocks[i][0] for i in idx][:12]))
        self._text = {i: body for i, (_n, body) in zip(idx, secs)}
        self._kv = {}
        self._decoded = {}
        self.data_kv = self.block("DATA") or {}
        self.skeleton = Skeleton(self.data_kv.get("m_modelSkeleton"))
        ctrl = self.block("CTRL")
        self.has_ctrl = ctrl is not None
        self.meshes = [Mesh(self, em, i) for i, em in enumerate((ctrl or {}).get("embedded_meshes") or [])]

    def block_at(self, i):
        if i not in self._text:
            return {}
        if i not in self._kv:
            self._kv[i] = parse_kv3(self._text[i])
        return self._kv[i]

    def block(self, kind):
        for i, b in enumerate(self.blocks):
            if b[0] == kind and i in self._text:
                return self.block_at(i)
        return None

    def raw(self, kind):
        return [self.data[s:s + n] for k, s, n in self.blocks if k == kind]

    def default_mask(self):
        return self.data_kv.get("m_nDefaultMeshGroupMask", 0xFFFFFFFFFFFFFFFF)

    def lod0(self, default_only=True):
        mask = self.default_mask()
        return [m for m in self.meshes if (m.lod_mask & 1) and (not default_only or (m.group_mask & mask))]

    def skinned_bones(self):
        """Names of the skeleton bones that carry at least one vertex, or None if a buffer cannot be decoded."""
        used = set()
        try:
            for m in self.meshes:
                vbs, _indices = self.decode_mesh(m)
                remap = m.remap() or []
                for layout, raw in vbs:
                    bi = vertex_field(raw, layout, "BLENDINDICES")
                    bw = vertex_field(raw, layout, "BLENDWEIGHT")
                    if bi is None:
                        continue
                    vals = np.unique(bi[bw > 0]) if bw is not None else np.unique(bi[:, 0])
                    for u in vals:
                        if int(u) < len(remap) and 0 <= remap[int(u)] < len(self.skeleton.names):
                            used.add(self.skeleton.names[remap[int(u)]])
        except (AuditError, IndexError, struct.error):
            return None
        return used

    def decode_mesh(self, mesh):
        """(list of (layout, raw vertex array)), index list. Raises AuditError when the buffers are not readable."""
        if mesh.index in self._decoded:
            return self._decoded[mesh.index]
        self._decoded[mesh.index] = out = self._decode_mesh(mesh)
        return out

    def _decode_mesh(self, mesh):
        vbs = []
        for vb in mesh.em.get("m_vertexBuffers") or []:
            if vb.get("m_bCompressedZSTD"):
                raise AuditError("vertex buffer is zstd-compressed (no zstd in this Python)")
            kind, start, size = self.blocks[vb["m_nBlockIndex"]]
            buf = self.data[start:start + size]
            count, esize = vb["m_nElementCount"], vb["m_nElementSizeInBytes"]
            if vb.get("m_bMeshoptCompressed"):
                raw = decode_vertex_buffer(buf, count, esize)
            else:
                if len(buf) != count * esize:
                    raise AuditError("raw vertex buffer is %d bytes, expected %d" % (len(buf), count * esize))
                raw = np.frombuffer(buf, dtype=np.uint8).reshape(count, esize)
            vbs.append((vb.get("m_inputLayoutFields") or [], raw))
        indices = []
        for ib in mesh.em.get("m_indexBuffers") or []:
            if ib.get("m_bCompressedZSTD"):
                raise AuditError("index buffer is zstd-compressed (no zstd in this Python)")
            if ib.get("m_bMeshoptIndexSequence"):
                raise AuditError("index buffer uses the meshopt sequence codec (not implemented here)")
            kind, start, size = self.blocks[ib["m_nBlockIndex"]]
            buf = self.data[start:start + size]
            count, esize = ib["m_nElementCount"], ib["m_nElementSizeInBytes"]
            nverts = max((len(r) for _l, r in vbs), default=0)
            if ib.get("m_bMeshoptCompressed"):
                indices.append(decode_index_buffer(buf, count, nverts))
            else:
                indices.append(list(np.frombuffer(buf, dtype="<u2" if esize == 2 else "<u4")[:count]))
        return vbs, indices


# --------------------------------------------------------------------------------------------- reporting

class Report:
    def __init__(self):
        self.rows = []
        self.pak = ""
        self.model = ""
        self.quiet = False

    def add(self, status, check, message, **data):
        assert status in STATUSES
        row = dict(pak=self.pak, model=self.model, check=check, status=status, message=message)
        if data:
            row["data"] = data
        self.rows.append(row)
        if not self.quiet:
            print("%-11s  %-22s  %s" % (status, check, message))

    def head(self, text):
        if not self.quiet:
            print("")
            print(text)

    def counts(self, pak=None, model=None):
        c = dict((s, 0) for s in STATUSES)
        for r in self.rows:
            if (pak is None or r["pak"] == pak) and (model is None or r["model"] == model):
                c[r["status"]] += 1
        return c


def short(items, n=6):
    items = list(items)
    if len(items) <= n:
        return ", ".join(str(i) for i in items)
    return ", ".join(str(i) for i in items[:n]) + " (+%d more)" % (len(items) - n)


def base(path):
    return path.rsplit("/", 1)[-1].rsplit(".", 1)[0] if path else "(none)"


def _canon(v):
    if isinstance(v, float):
        return round(v, 3) + 0.0
    if isinstance(v, dict):
        return {k: _canon(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_canon(x) for x in v]
    return v


def deep_diff(a, b, path="", out=None, limit=40, tol=TOL_FLOAT, soft=None, skip=()):
    """Differences between two parsed KV3 values as text lines (at most `limit`). Keys named in `skip` are
    ignored at any depth. With `soft` (a list), two arrays holding the same entries in another order are
    noted there instead of being reported entry by entry."""
    if out is None:
        out = []
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in a:
            if k in skip:
                continue
            if k not in b:
                out.append("%s.%s: only in ours" % (path, k))
            else:
                deep_diff(a[k], b[k], "%s.%s" % (path, k), out, limit, tol, soft, skip)
            if len(out) >= limit:
                return out
        for k in b:
            if k not in a and k not in skip:
                out.append("%s.%s: only in stock" % (path, k))
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append("%s: %d entries, stock %d" % (path, len(a), len(b)))
            return out
        sub = []
        for i, (x, y) in enumerate(zip(a, b)):
            deep_diff(x, y, "%s[%d]" % (path, i), sub, limit, tol, soft, skip)
            if len(sub) >= limit:
                break
        if sub and soft is not None and len(a) > 1:
            ca = sorted(json.dumps(_canon(x), sort_keys=True, default=str) for x in a)
            cb = sorted(json.dumps(_canon(x), sort_keys=True, default=str) for x in b)
            if ca == cb:
                soft.append("%s: the same %d entries in a different order" % (path, len(a)))
                return out
        out.extend(sub[:max(0, limit - len(out))])
        return out
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None:
        if a is not b and a != b:
            out.append("%s: %r, stock %r" % (path, a, b))
        return out
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if isinstance(a, int) and isinstance(b, int):
            if a != b:
                out.append("%s: %r, stock %r" % (path, a, b))
        elif not (abs(a - b) <= tol + 1e-5 * max(abs(a), abs(b)) or (a != a and b != b)):
            out.append("%s: %r, stock %r" % (path, a, b))
        return out
    if a != b:
        sa, sb = str(a), str(b)
        out.append("%s: %s, stock %s" % (path, sa if len(sa) < 60 else sa[:57] + "...",
                                         sb if len(sb) < 60 else sb[:57] + "..."))
    return out


# --------------------------------------------------------------------------------------------- checks

def check_skeleton(rep, ours, stock):
    so, ss = ours.skeleton, stock.skeleton
    if not so.names and not ss.names:
        rep.add("PASS", "skeleton.bones", "neither file has a skeleton")
        return
    missing = [n for n in ss.names if n not in so.index]
    extra = [n for n in so.names if n not in ss.index]
    if so.names == ss.names:
        rep.add("PASS", "skeleton.bones", "%d bones, same names in the same order as stock" % len(so.names))
    else:
        common_o = [n for n in so.names if n in ss.index]
        common_s = [n for n in ss.names if n in so.index]
        parts = ["%d bones, stock has %d" % (len(so.names), len(ss.names))]
        if missing:
            generated = [n for n in missing if n.startswith("$")]
            parts.append("%d stock bones missing (%s)%s" % (len(missing), short(missing), (
                "; all of them are compiler-generated cloth nodes ($...), none is a rig bone" if len(generated) == len(missing)
                else "; %d of them are compiler-generated ($...), %d are rig bones (%s)" % (
                    len(generated), len(missing) - len(generated), short([n for n in missing if not n.startswith("$")])))))
        if extra:
            parts.append("%d bones stock does not have (%s)" % (len(extra), short(extra)))
        moved = [n for n in common_o if so.index[n] != ss.index[n]]
        if moved:
            first = min(ss.index[n] for n in moved)
            parts.append("%d of %d shared bones sit at a different index (from stock index %d on: stock %s, ours %s)" % (
                len(moved), len(common_o), first, short(ss.names[first:first + 3], 3), short(so.names[first:first + 3], 3)))
        if missing or extra:
            rep.add("FAIL", "skeleton.bones", "; ".join(parts), missing=missing, extra=extra, moved=len(moved))
        else:
            rep.add("WARN", "skeleton.bones", "same %d bone names as stock, but %s. Names, parents and bind pose are checked "
                    "below; a different numbering only matters to things that address bones by number, which the files "
                    "cannot show (in-game: does every animation play on the right limbs)" % (len(so.names), parts[-1]),
                    moved=len(moved))
    common = [n for n in ss.names if n in so.index]
    if not common:
        rep.add("FAIL", "skeleton.parents", "no bone name is shared with stock")
        return
    bad = []
    for n in common:
        po, ps = so.parent_name(so.index[n]), ss.parent_name(ss.index[n])
        if po != ps:
            bad.append("%s: parent %s, stock %s" % (n, po, ps))
    if bad:
        rep.add("FAIL", "skeleton.parents", "%d of %d shared bones have another parent: %s" % (
            len(bad), len(common), short(bad, 4)), differing=bad)
    else:
        rep.add("PASS", "skeleton.parents", "parent of each of the %d shared bones is the same bone as in stock" % len(common))
    rows = []
    for n in common:
        i, j = so.index[n], ss.index[n]
        dp = float(np.linalg.norm(so.pos[i] - ss.pos[j]))
        da = quat_angle(so.rot[i], ss.rot[j])
        wq_o, wp_o = so.world(i)
        wq_s, wp_s = ss.world(j)
        wdp = float(np.linalg.norm(wp_o - wp_s))
        wda = quat_angle(wq_o, wq_s)
        ds = abs((so.scale[i] if i < len(so.scale) else 1.0) - (ss.scale[j] if j < len(ss.scale) else 1.0))
        rows.append((n, dp, da, wdp, wda, ds))
    off = [r for r in rows if r[1] > TOL_POS or r[2] > TOL_ANGLE or r[5] > TOL_FLOAT]
    woff = [r for r in rows if r[3] > TOL_POS or r[4] > TOL_ANGLE]
    mx = lambda k: max(r[k] for r in rows)
    if not off and not woff:
        rep.add("PASS", "skeleton.bindpose", "bind pose of %d shared bones matches stock (largest difference %.4f units, "
                "%.3f deg relative to parent; %.4f units, %.3f deg in model space; tolerance %g units, %g deg)" % (
                    len(rows), mx(1), mx(2), mx(3), mx(4), TOL_POS, TOL_ANGLE))
    else:
        worst = sorted(rows, key=lambda r: -(r[3] + r[4] + r[1] + r[2]))[:5]
        rep.add("FAIL", "skeleton.bindpose", "%d of %d shared bones differ relative to their parent, %d in model space "
                "(largest: %.3f units / %.2f deg local, %.3f units / %.2f deg model space). Worst: %s" % (
                    len(off), len(rows), len(woff), mx(1), mx(2), mx(3), mx(4),
                    "; ".join("%s local %.3fu %.2fdeg, model %.3fu %.2fdeg" % (r[0], r[1], r[2], r[3], r[4]) for r in worst)),
                differing=[dict(bone=r[0], local_units=round(r[1], 5), local_deg=round(r[2], 4),
                                model_units=round(r[3], 5), model_deg=round(r[4], 4)) for r in sorted(off + woff)[:400]])
    if len(so.flags) == len(so.names) and len(ss.flags) == len(ss.names):
        diff = []
        for n in common:
            fo, fs = so.flags[so.index[n]] & ~BONE_FLAGS_MESH, ss.flags[ss.index[n]] & ~BONE_FLAGS_MESH
            if fo != fs:
                x = fo ^ fs
                names = [BONE_FLAGS.get(bit, "0x%X" % bit) for bit in (1 << k for k in range(32)) if x & bit]
                diff.append("%s (%s)" % (n, "+".join(names)))
        if diff:
            rep.add("WARN", "skeleton.flags", "%d shared bones carry different role flags than stock (mesh-use bits "
                    "ignored): %s" % (len(diff), short(diff, 5)), differing=diff)
        else:
            rep.add("PASS", "skeleton.flags", "role flags (cloth, physics, attachment, animation, hitbox, bone merge, "
                    "procedural) equal stock on all %d shared bones; mesh-use bits not compared" % len(common))
    else:
        rep.add("NOT CHECKED", "skeleton.flags", "flag array missing in one of the files")


def check_anim_skeleton(rep, ours, stock, ctx):
    """The stock animation skeleton (.vnmskel, used by the animation graph) against our model skeleton."""
    refs = [r for r in stock.refs if r.endswith(".vnmskel")]
    if not refs:
        rep.add("INFO", "skeleton.animskel", "stock refers to no animation skeleton (.vnmskel); nothing to compare")
        return
    for ref in refs:
        data = ctx.stock_read(ref.lower() + "_c")
        if data is None:
            rep.add("NOT CHECKED", "skeleton.animskel", "%s is not in the stock game" % ref)
            continue
        secs = dict(split_sections(ctx.tools.dump(data, base(ref) + ".vnmskel_c", ("DATA",))))
        kv = parse_kv3(secs.get("DATA", "{}"))
        ids = kv.get("m_boneIDs") or []
        parents = kv.get("m_parentIndices") or []
        pose = kv.get("m_modelSpaceReferencePose") or []
        if not ids or len(parents) != len(ids):
            rep.add("NOT CHECKED", "skeleton.animskel", "%s: bone list not readable" % ref)
            continue
        so, ss = ours.skeleton, stock.skeleton

        def against(sk):
            """How a model skeleton relates to the animation skeleton: (missing, wrong ancestor, pose off)."""
            missing, parent, off = [], [], []
            for i, b in enumerate(ids):
                if b not in sk.index:
                    missing.append(b)
                    continue
                p = ids[parents[i]] if 0 <= parents[i] < len(ids) else None
                if p is not None and p not in sk.ancestors(sk.index[b]):
                    parent.append("%s under %s" % (b, p))
                if i < len(pose) and isinstance(pose[i], list) and len(pose[i]) == 8:
                    wq, wp = sk.world(sk.index[b])
                    if float(np.linalg.norm(wp - _q(pose[i][:3]))) > 0.05 or quat_angle(wq, _q(pose[i][4:8])) > 0.5:
                        off.append(b)
            return missing, parent, off
        mo, po_, oo = against(so)
        ms, ps_, os_ = against(ss)
        new_missing = [b for b in mo if b not in ms]
        new_parent = [b for b in po_ if b not in ps_]
        new_off = [b for b in oo if b not in os_]
        in_stock = [b for b in ids if b in ss.index]
        moved_stock = sum(1 for a, b in zip(in_stock, sorted(in_stock, key=lambda b: ss.index[b])) if a != b)
        ours_in = [b for b in ids if b in so.index]
        moved_ours = sum(1 for a, b in zip(ours_in, sorted(ours_in, key=lambda b: so.index[b])) if a != b)
        msg = ("%s names %d bones; the stock model has %d of them, ours has %d. Against that animation skeleton the stock "
               "model itself has %d bones under another ancestor and %d with another rest pose; ours has %d and %d. "
               "Numbering: in the STOCK model %d of the %d shared bones come in another order than in the animation "
               "skeleton (ours: %d), so the stock game already has to match the two by name, not by number" % (
                   base(ref) + ".vnmskel", len(ids), len(ids) - len(ms), len(ids) - len(mo), len(ps_), len(os_), len(po_), len(oo),
                   moved_stock, len(in_stock), moved_ours))
        if new_missing or new_parent or new_off:
            rep.add("FAIL", "skeleton.animskel", msg + ". Worse than stock: %s%s%s" % (
                ("missing %s; " % short(new_missing)) if new_missing else "",
                ("ancestor %s; " % short(new_parent, 4)) if new_parent else "",
                ("rest pose %s" % short(new_off)) if new_off else ""), missing=new_missing, parent=new_parent, pose=new_off)
        else:
            rep.add("PASS", "skeleton.animskel", msg + ". Ours is no different from stock in any of these")


def check_mesh_binding(rep, ours, stock):
    """Each mesh of ours: its own bone list must be the model skeleton's bones in bind pose."""
    if not ours.meshes:
        rep.add("NOT CHECKED", "mesh.binding", "no embedded meshes listed (no CTRL block)")
        return
    sk = ours.skeleton
    stock_inv = {}
    for m in stock.lod0(False):
        for b in m.bones:
            stock_inv.setdefault(b.get("m_boneName"), b.get("m_invBindPose"))
    problems = []
    checked = 0
    worst = 0.0
    worst_stock = 0.0
    compared_stock = 0
    for m in ours.meshes:
        remap = m.remap()
        if remap is None:
            problems.append("mesh %s: the model's remap table has no slice of %d entries for this mesh" % (m.name, len(m.bones)))
        for bi, b in enumerate(m.bones):
            name = b.get("m_boneName")
            if name not in sk.index:
                problems.append("mesh %s: bone %s is not in the model skeleton" % (m.name, name))
                continue
            i = sk.index[name]
            if remap is not None and remap[bi] != i:
                problems.append("mesh %s: remap entry %d points at bone %d, %s is bone %d" % (m.name, bi, remap[bi], name, i))
            parent = b.get("m_parentName") or None
            if parent is not None and parent not in sk.ancestors(i):
                problems.append("mesh %s: %s has parent %s, not an ancestor in the model skeleton" % (m.name, name, parent))
            inv = b.get("m_invBindPose")
            if not inv or len(inv) != 12:
                problems.append("mesh %s: %s has no inverse bind matrix" % (m.name, name))
                continue
            wq, wp = sk.world(i)
            w = np.eye(4)
            w[:3, :3] = quat_matrix(wq)
            w[:3, 3] = wp
            mi = np.eye(4)
            mi[:3, :] = np.asarray(inv, dtype=np.float64).reshape(3, 4)
            dev = np.abs(mi.dot(w) - np.eye(4))
            dev[:3, :3] *= 50.0          # a rotation error of 0.002 counts like 0.1 unit
            d = float(dev.max())
            worst = max(worst, d)
            checked += 1
            if d > 0.1:
                problems.append("mesh %s: inverse bind of %s is not the inverse of the skeleton's bind pose (error %.3f)" % (
                    m.name, name, d))
            sinv = stock_inv.get(name)
            if sinv and len(sinv) == 12:
                compared_stock += 1
                ds = float(np.abs(np.asarray(inv, dtype=np.float64) - np.asarray(sinv, dtype=np.float64)).max())
                worst_stock = max(worst_stock, ds)
                if ds > 0.05:
                    problems.append("mesh %s: inverse bind of %s differs from stock's by %.3f" % (m.name, name, ds))
    if problems:
        rep.add("FAIL", "mesh.binding", "%d problem(s): %s" % (len(problems), short(problems, 4)), problems=problems[:200])
    else:
        rep.add("PASS", "mesh.binding", "%d mesh bones in %d mesh(es): each is a model-skeleton bone, the remap table "
                "points at it, and its inverse bind matrix inverts the skeleton's bind pose (worst error %.4f); "
                "%d of them also match stock's inverse bind matrix (largest difference %.4f)" % (
                    checked, len(ours.meshes), worst, compared_stock, worst_stock))


def _attachment_norm(v):
    n = v.get("m_nInfluences", 0)
    names = v.get("m_influenceNames") or []
    rots = v.get("m_vInfluenceRotations") or []
    offs = v.get("m_vInfluenceOffsets") or []
    wts = v.get("m_influenceWeights") or []
    roots = v.get("m_bInfluenceRootTransform") or []
    inf = []
    for i in range(n):
        inf.append((names[i] if i < len(names) else None, rots[i] if i < len(rots) else None,
                    offs[i] if i < len(offs) else None, wts[i] if i < len(wts) else None,
                    roots[i] if i < len(roots) else None))
    return dict(influences=inf, ignore_rotation=v.get("m_bIgnoreRotation"))


def _attachment_diff(a, b):
    out = []
    if len(a["influences"]) != len(b["influences"]):
        return ["%d influences, stock %d" % (len(a["influences"]), len(b["influences"]))]
    if a["ignore_rotation"] != b["ignore_rotation"]:
        out.append("ignore-rotation %s, stock %s" % (a["ignore_rotation"], b["ignore_rotation"]))
    for (na, ra, oa, wa, ta), (nb, rb, ob, wb, tb) in zip(a["influences"], b["influences"]):
        if na != nb:
            out.append("bone %s, stock %s" % (na, nb))
        if ra is not None and rb is not None and quat_angle(ra, rb) > TOL_ANGLE:
            out.append("rotation off by %.2f deg" % quat_angle(ra, rb))
        if oa is not None and ob is not None:
            d = float(np.linalg.norm(_q(oa) - _q(ob)))
            if d > TOL_POS:
                out.append("offset moved %.3f units" % d)
        if wa is not None and wb is not None and abs(wa - wb) > TOL_FLOAT:
            out.append("weight %.3f, stock %.3f" % (wa, wb))
        if ta != tb:
            out.append("root-transform flag %s, stock %s" % (ta, tb))
    return out


def _collect(meshes, attr):
    """name -> (value, mesh name) from the first mesh that defines it, plus the meshes that disagree with it."""
    first = {}
    order = []
    for m in meshes:
        for key, val in getattr(m, attr):
            if key not in first:
                first[key] = (val, m.name)
                order.append(key)
    return first, order


def check_attachments(rep, ours, stock):
    if not ours.meshes or not stock.meshes:
        rep.add("NOT CHECKED", "attachments", "embedded mesh data not available in one of the files")
        return
    fo, order_o = _collect(ours.meshes, "attachments")
    fs, order_s = _collect(stock.meshes, "attachments")
    missing = [n for n in order_s if n not in fo]
    extra = [n for n in order_o if n not in fs]
    changed = []
    for n in order_s:
        if n in fo:
            d = _attachment_diff(_attachment_norm(fo[n][0]), _attachment_norm(fs[n][0]))
            if d:
                changed.append("%s: %s" % (n, ", ".join(d)))
    # every mesh of ours that carries attachments must agree with the first definition
    for m in ours.meshes:
        for key, val in m.attachments:
            if key in fs:
                d = _attachment_diff(_attachment_norm(val), _attachment_norm(fs[key][0]))
                if d and ("%s: %s" % (key, ", ".join(d))) not in changed:
                    changed.append("%s (mesh %s): %s" % (key, m.name, ", ".join(d)))
    if missing or changed:
        parts = []
        if missing:
            parts.append("%d stock attachments missing (%s)" % (len(missing), short(missing)))
        if changed:
            parts.append("%d changed (%s)" % (len(changed), short(changed, 4)))
        if extra:
            parts.append("%d added (%s)" % (len(extra), short(extra)))
        rep.add("FAIL", "attachments", "; ".join(parts), missing=missing, changed=changed, extra=extra)
        return
    if extra:
        rep.add("WARN", "attachments", "all %d stock attachments present and equal; %d added (%s)" % (
            len(order_s), len(extra), short(extra)), extra=extra)
        return
    note = "" if order_o == order_s else "; listed in a different order than stock"
    rep.add("PASS" if order_o == order_s else "WARN", "attachments",
            "%d attachments: same names, parent bones, offsets, rotations and weights as stock%s" % (len(order_s), note))


HITBOX_FIELDS = ("m_sBoneName", "m_sSurfaceProperty", "m_vMinBounds", "m_vMaxBounds", "m_flShapeRadius", "m_nGroupId",
                 "m_nShapeType", "m_bTranslationOnly", "m_nHitBoxIndex", "m_nBoneNameHash")


def check_hitboxes(rep, ours, stock):
    if not ours.meshes or not stock.meshes:
        rep.add("NOT CHECKED", "hitboxes", "embedded mesh data not available in one of the files")
        return
    fs, order_s = _collect(stock.meshes, "hitboxsets")
    fo, order_o = _collect(ours.meshes, "hitboxsets")
    problems = []
    total = 0
    largest = 0.0
    crc = 0
    copies = 0
    renamed = []
    unknown = set()
    for set_name in order_s:
        sboxes = fs[set_name][0].get("m_HitBoxes") or []
        total += len(sboxes)
        carriers = [(m.name, dict(m.hitboxsets)[set_name]) for m in ours.meshes if set_name in dict(m.hitboxsets)]
        if not carriers:
            problems.append("hitbox set %s (%d boxes) is missing" % (set_name, len(sboxes)))
            continue
        for mesh_name, oset in carriers:
            oboxes = oset.get("m_HitBoxes") or []
            if len(oboxes) != len(sboxes):
                problems.append("set %s in mesh %s: %d boxes (%s), stock %d (%s)" % (
                    set_name, mesh_name, len(oboxes), short([b.get("m_name") for b in oboxes], 4),
                    len(sboxes), short([b.get("m_name") for b in sboxes], 4)))
                continue
            copies += len(sboxes)
            for ob, sb in zip(oboxes, sboxes):
                if ob.get("m_name") != sb.get("m_name"):
                    text = "%s/#%d on %s: named %s, stock %s" % (set_name, sb.get("m_nHitBoxIndex", -1), sb.get("m_sBoneName"),
                                                               ob.get("m_name"), sb.get("m_name"))
                    if text not in renamed:
                        renamed.append(text)
                for f in HITBOX_FIELDS:
                    d = deep_diff(ob.get(f), sb.get(f), f, limit=3)
                    if d:
                        problems.append("%s/%s (mesh %s) %s" % (set_name, ob.get("m_name"), mesh_name, d[0]))
                for f in ("m_vMinBounds", "m_vMaxBounds"):
                    if ob.get(f) and sb.get(f) and len(ob[f]) == len(sb[f]):
                        largest = max(largest, max(abs(x - y) for x, y in zip(ob[f], sb[f])))
                largest = max(largest, abs((ob.get("m_flShapeRadius") or 0.0) - (sb.get("m_flShapeRadius") or 0.0)))
                if ob.get("m_CRC") != sb.get("m_CRC"):
                    crc += 1
                unknown.update(k for k in list(ob) + list(sb) if k not in HITBOX_FIELDS and k not in ("m_name", "m_CRC", "m_cRenderColor"))
    for set_name in order_o:
        if set_name not in fs:
            problems.append("hitbox set %s does not exist in stock" % set_name)
    # stock's own meshes must agree with each other, or "stock" is ambiguous
    amb = 0
    for m in stock.meshes:
        for key, val in m.hitboxsets:
            if deep_diff(val, fs[key][0], limit=1):
                amb += 1
    if problems:
        rep.add("FAIL", "hitboxes", "%d difference(s): %s" % (len(problems), short(problems, 4)), problems=problems[:200])
    elif total == 0:
        rep.add("PASS", "hitboxes", "stock has no hitboxes and neither has ours")
    else:
        if unknown:
            rep.add("NOT CHECKED", "hitboxes.fields", "hitbox fields this script does not know: %s" % short(sorted(unknown)))
        rep.add("PASS", "hitboxes", "%d hitboxes in %d set(s), compared box by box in stock's order: bone, bounds, radius, "
                "group, shape, surface and index equal stock in every mesh that carries them (largest size difference "
                "%.5f units)%s" % (total, len(order_s), largest,
                                   "" if not amb else "; stock's own LOD meshes disagree with each other in %d set copies" % amb))
        if renamed:
            rep.add("WARN", "hitboxes.names", "%d hitbox(es) carry another name than in stock, everything else equal: %s. "
                    "Stock uses one name for two boxes; the recompile made the names unique. Matters only if the game "
                    "looks a hitbox up by name" % (len(renamed), "; ".join(renamed)), renamed=renamed)
        if crc:
            rep.add("INFO", "hitboxes.crc", "the compiler's per-hitbox checksum (m_CRC) differs on %d of %d box copies although "
                    "every compared field is equal; what the checksum covers and whether the game reads it is not known "
                    "from files" % (crc, copies))


DATA_SEPARATE = ("m_modelSkeleton", "m_refMeshGroupMasks", "m_refLODGroupMasks", "m_lodGroupSwitchDistances",
                 "m_remappingTable", "m_remappingTableStarts", "m_materialGroups", "m_meshGroups",
                 "m_nDefaultMeshGroupMask")


def name_hash(name):
    """The engine's 32-bit token of a name (MurmurHash2 of the lower-cased text, seed 0x31415926). Checked against
    the m_nBoneNameHash the compiler stores next to each hitbox's bone name."""
    data = name.lower().encode("utf-8")
    m = 0x5BD1E995
    h = (0x31415926 ^ len(data)) & 0xFFFFFFFF
    i = 0
    while len(data) - i >= 4:
        k = (int.from_bytes(data[i:i + 4], "little") * m) & 0xFFFFFFFF
        k ^= k >> 24
        k = (k * m) & 0xFFFFFFFF
        h = ((h * m) & 0xFFFFFFFF) ^ k
        i += 4
    rest = len(data) - i
    if rest == 3:
        h ^= data[i + 2] << 16
    if rest >= 2:
        h ^= data[i + 1] << 8
    if rest >= 1:
        h ^= data[i]
        h = (h * m) & 0xFFFFFFFF
    h ^= h >> 13
    h = (h * m) & 0xFFFFFFFF
    h ^= h >> 15
    return h


def check_model_data(rep, ours, stock):
    known = {name_hash(n) for n in stock.skeleton.names}
    dangling = {"ours": 0, "stock": 0}

    def expand(d, who):
        d = {k: v for k, v in d.items() if k not in DATA_SEPARATE}
        info = d.get("m_modelInfo")
        if isinstance(info, dict) and isinstance(info.get("m_keyValueText"), str) and "kv3" in info["m_keyValueText"][:80]:
            info = dict(info)
            kvt = parse_kv3(info["m_keyValueText"])     # the model's game keyvalues, as data
            # Bone constraints name their bones by hash. An entry whose hash is no bone of the STOCK skeleton
            # does nothing in the stock game either; such entries are counted and left out of the comparison.
            for con in kvt.get("BoneConstraintList") or []:
                for key in ("m_slaves", "m_targets"):
                    items = con.get(key)
                    if isinstance(items, list):
                        keep = [x for x in items if not (isinstance(x, dict) and "m_nBoneHash" in x and x["m_nBoneHash"] not in known)]
                        dangling[who] += len(items) - len(keep)
                        con[key] = keep
            info["m_keyValueText"] = kvt
            d["m_modelInfo"] = info
        return d
    do, ds = expand(ours.data_kv, "ours"), expand(stock.data_kv, "stock")
    soft = []
    diff = deep_diff(do, ds, "", soft=soft)
    keys = sorted(set(list(do) + list(ds)))
    kvt = ds.get("m_modelInfo", {}).get("m_keyValueText")
    inner = (" Game keyvalues compared entry by entry: %s." % short(sorted(kvt), 12)) if isinstance(kvt, dict) else ""
    if dangling["stock"] or dangling["ours"]:
        rep.add("INFO", "model.constraints", "%d bone-constraint entries in the stock file name bones (by hash) that the stock "
                "skeleton does not contain, so they drive nothing in the stock game; ours keeps %d of them. They are left out "
                "of the comparison below" % (dangling["stock"], dangling["ours"]))
    if diff:
        rep.add("FAIL", "model.keyvalues", "%d difference(s) in the model's own data (hull, eye, camera, hero game data, "
                "constraints, references): %s%s" % (len(diff), short(diff, 4), ("; also reordered: %s" % short(soft, 3)) if soft else ""),
                differing=diff, reordered=soft)
    elif soft:
        rep.add("WARN", "model.keyvalues", "every value equals stock, but %d list(s) hold their entries in another order: %s. "
                "Order matters only if the game picks an entry by position.%s" % (len(soft), short(soft, 4), inner), reordered=soft)
    else:
        rep.add("PASS", "model.keyvalues", "%d top-level entries equal stock (model info, hull and view box, "
                "animation-graph and skeleton references, ...); skeleton, mesh groups, LOD and skins are checked "
                "separately.%s" % (len(keys), inner))


def check_groups(rep, ours, stock):
    do, ds = ours.data_kv, stock.data_kv
    go, gs = do.get("m_meshGroups") or [], ds.get("m_meshGroups") or []
    if go != gs or ours.default_mask() != stock.default_mask():
        rep.add("FAIL", "bodygroups", "mesh groups %s default mask %d; stock %s default mask %d" % (
            go, ours.default_mask(), gs, stock.default_mask()))
    elif not ours.meshes or not stock.meshes:
        rep.add("NOT CHECKED", "bodygroups", "group names equal stock; which meshes fill them is not readable (no CTRL)")
    else:
        empty = []
        for bit, name in enumerate(gs):
            s_tris = sum(m.tris for m in stock.meshes if (m.lod_mask & 1) and (m.group_mask >> bit) & 1)
            o_tris = sum(m.tris for m in ours.meshes if (m.lod_mask & 1) and (m.group_mask >> bit) & 1)
            if s_tris and not o_tris:
                empty.append("%s%s (stock %d triangles)" % (name, " [shown by default]" if (stock.default_mask() >> bit) & 1 else "", s_tris))
        if empty:
            rep.add("WARN", "bodygroups", "%d group names and the default mask equal stock, but %d group(s) that draw "
                    "something in stock draw nothing in ours: %s" % (len(gs), len(empty), "; ".join(empty)), empty=empty)
        else:
            rep.add("PASS", "bodygroups", "%d mesh groups %s and default mask %d equal stock; every group that draws "
                    "something in stock also draws something in ours" % (len(gs), gs if gs else "(none)", stock.default_mask()))
    # skins
    mo, ms = do.get("m_materialGroups") or [], ds.get("m_materialGroups") or []
    names_o, names_s = [g.get("m_name") for g in mo], [g.get("m_name") for g in ms]
    if names_o != names_s:
        rep.add("FAIL", "skins", "material groups %s, stock %s" % (names_o, names_s))
    elif not ms:
        rep.add("PASS", "skins", "stock has no material groups (skins) and neither has ours")
    else:
        dead = []
        for go_, gs_ in zip(mo[1:], ms[1:]):
            swaps = [(a, b) for a, b in zip(ms[0].get("m_materials") or [], gs_.get("m_materials") or []) if a != b]
            if swaps and (go_.get("m_materials") or []) == (mo[0].get("m_materials") or []):
                dead.append("%s: stock swaps %s; ours swaps nothing" % (
                    go_.get("m_name"), ", ".join("%s -> %s" % (base(a), base(b)) for a, b in swaps)))
        if dead:
            rep.add("WARN", "skins", "%d skin names equal stock, but %d skin(s) that change the look in stock do "
                    "nothing in ours: %s" % (len(ms), len(dead), "; ".join(dead)), dead=dead)
        else:
            rep.add("PASS", "skins", "%d material groups, same names, and each one that swaps materials in stock "
                    "also swaps in ours" % len(ms))
    # LOD
    if not ours.meshes or not stock.meshes:
        rep.add("NOT CHECKED", "lod", "per-mesh LOD masks are not readable (no CTRL)")
        return
    s_levels = len(ds.get("m_lodGroupSwitchDistances") or []) or 1
    o_levels = len(do.get("m_lodGroupSwitchDistances") or []) or 1
    gaps = []
    for bit in range(max(len(gs), 1)):
        in_group = [m for m in ours.meshes if (m.group_mask >> bit) & 1 or not gs]
        if not in_group:
            continue
        cover = 0
        for m in in_group:
            cover |= m.lod_mask
        need = (1 << o_levels) - 1
        if cover & need != need:
            gaps.append("group %s has no mesh for LOD levels mask 0x%X" % (gs[bit] if gs else "(all)", need & ~cover))
    if gaps:
        rep.add("FAIL", "lod", "; ".join(gaps))
    else:
        rep.add("PASS", "lod", "%d LOD level(s) (stock %d, switch distances %s); every mesh group of ours has a mesh "
                "at every level, so nothing disappears with distance. One level is this project's design." % (
                    o_levels, s_levels, ds.get("m_lodGroupSwitchDistances") or []))


class Materials:
    """Resolves and caches material and texture facts: this pak first, then the stock game."""

    def __init__(self, ctx, pak):
        self.ctx = ctx
        self.pak = pak
        self.cache = {}

    def read(self, ref):
        path = ref.lower().replace("\\", "/") + "_c"
        data = self.pak.read(path) if self.pak is not None else None
        if data is not None:
            return data, "pak"
        data = self.ctx.stock_read(path)
        return (data, "stock") if data is not None else (None, None)

    def info(self, ref):
        if ref in self.cache:
            return self.cache[ref]
        data, origin = self.read(ref)
        info = dict(ref=ref, origin=origin, shader=None, ints={}, textures=[], dynamic=[], attributes=[])
        if data is not None:
            secs = dict(split_sections(self.ctx.tools.dump(data, base(ref) + ".vmat_c", ("DATA",))))
            kv = parse_kv3(secs["DATA"]) if "DATA" in secs else {}
            info["shader"] = kv.get("m_shaderName")
            info["ints"] = {p.get("m_name"): p.get("m_nValue") for p in kv.get("m_intParams") or []}
            info["dynamic"] = sorted(p.get("m_name") for p in (kv.get("m_dynamicParams") or []) + (kv.get("m_dynamicTextureParams") or []))
            info["attributes"] = list(kv.get("m_renderAttributesUsed") or [])
            for p in kv.get("m_textureParams") or []:
                tref = p.get("m_pValue") or ""
                tdata, torigin = self.read(tref) if tref else (None, None)
                size = None
                if tdata is not None:
                    try:
                        size = vtex_size(tdata)[:2]
                    except (AuditError, struct.error):
                        size = None
                info["textures"].append(dict(param=p.get("m_name"), ref=tref, origin=torigin, size=size))
        self.cache[ref] = info
        return info


OUTLINE_FLAGS = ("F_DISABLE_NPR_OUTLINE", "F_SOLID_COLOR_OUTLINE", "F_USE_NPR_LIGHTING", "F_USE_STATUS_EFFECTS_PROXY")
# switches that make a stock part see-through, cut-out or additive: such a part is an effect, not a body surface
EFFECT_FLAGS = ("F_TRANSLUCENT", "F_ADDITIVE_BLEND", "F_ALPHA_TEST", "F_UNLIT", "F_GLASS", "F_OVERLAY", "F_BLEND_MODE",
                "F_REFRACT", "F_JITTER_VERTICES")
GLOW_FLAGS = ("F_SELF_ILLUM", "F_MASKED_SELF_ILLUM")
EFFECT_NAME = re.compile(r"smoke|glow|vine|energy|emiss|fire|flame|spirit|ghost|aura|trail|invis|holo", re.I)


def material_usage(model, default_only=True):
    """material ref -> triangles at LOD 0 (default mesh groups unless default_only is False)."""
    use = {}
    for m in model.lod0(default_only):
        for dc in m.draws:
            use[dc["material"]] = use.get(dc["material"], 0) + dc["tris"]
    return use


def check_materials(rep, ours, stock, mats, klass):
    if not ours.meshes:
        rep.add("NOT CHECKED", "materials", "draw calls are not readable (no CTRL block)")
        return
    use = material_usage(ours)
    use_all = material_usage(ours, False)
    draws = sum(len(m.draws) for m in ours.lod0())
    names = sorted(use_all)
    if len(names) <= HERO_MATERIALS:
        rep.add("PASS", "materials.count", "%d material (%s) on all meshes; %d draw call(s) with the default groups" % (
            len(names), short(names), draws), materials=names)
    else:
        rep.add("FAIL", "materials.count", "%d materials (%s); budget is %d" % (len(names), short(names), HERO_MATERIALS),
                materials=names)
    unresolved = []
    big = []
    sizes = []
    for ref in names:
        info = mats.info(ref)
        if info["origin"] is None:
            unresolved.append(ref)
            continue
        for t in info["textures"]:
            if t["size"] is None:
                unresolved.append("%s -> %s" % (base(ref), t["ref"]))
                continue
            sizes.append("%s %dx%d (%s)" % (t["param"], t["size"][0], t["size"][1], t["origin"]))
            if max(t["size"]) > HERO_TEXTURE_PX:
                big.append("%s %s %dx%d" % (t["param"], base(t["ref"]), t["size"][0], t["size"][1]))
    if unresolved:
        rep.add("FAIL", "materials.textures", "cannot read: %s" % short(unresolved, 4), unresolved=unresolved)
    elif big:
        rep.add("FAIL", "materials.textures", "%d texture(s) over %d px: %s" % (len(big), HERO_TEXTURE_PX, short(big, 4)),
                textures=sizes)
    else:
        rep.add("PASS", "materials.textures", "%d texture slots, all <= %d px: %s" % (len(sizes), HERO_TEXTURE_PX, short(sizes, 8)),
                textures=sizes)
    # outline / lighting / status-effect switches against the stock materials of this model
    s_use = material_usage(stock) if stock.meshes else {}
    s_total = sum(s_use.values()) or 1
    lines = []
    verdict = "PASS"
    for flag in OUTLINE_FLAGS:
        s_on = sum(t for ref, t in s_use.items() if (mats.info(ref)["ints"].get(flag) or 0) != 0)
        o_vals = sorted({(mats.info(ref)["ints"].get(flag) or 0) for ref in names})
        s_share = 100.0 * s_on / s_total
        lines.append("%s ours %s, stock set on %.0f%% of LOD0 triangles" % (flag, "/".join(str(v) for v in o_vals), s_share))
        o_on = any(v != 0 for v in o_vals)
        if (o_on and s_share < 50.0) or (not o_on and s_share >= 50.0):
            if flag == "F_DISABLE_NPR_OUTLINE":
                verdict = "FAIL"
            elif verdict == "PASS":
                verdict = "WARN"
    if not s_use:
        rep.add("NOT CHECKED", "materials.outline", "stock draw calls not readable")
    else:
        rep.add(verdict, "materials.outline", "; ".join(lines) + (
            "" if verdict == "PASS" else ". The outline switches are not stock's (FAIL when the outline is turned off where "
            "stock draws it on most of the model). Which outline this is on screen, and whether the enemy/ally highlight "
            "depends on it, is an in-game check"), flags=lines)
        glow = sum(t for ref, t in s_use.items() if any((mats.info(ref)["ints"].get(f) or 0) != 0 for f in GLOW_FLAGS))
        o_glow = any((mats.info(ref)["ints"].get(f) or 0) != 0 for ref in names for f in GLOW_FLAGS)
        if glow and not o_glow:
            who = sorted(base(ref) for ref in s_use if any((mats.info(ref)["ints"].get(f) or 0) != 0 for f in GLOW_FLAGS))
            rep.add("WARN", "materials.glow", "stock materials with self-illumination (glowing areas painted by a mask) cover "
                    "%.0f%% of the LOD0 triangles (%s); ours has none, so nothing on the low-poly body glows. Files cannot "
                    "say whether any of that glow marks a state the enemy should see" % (100.0 * glow / s_total, short(who, 8)),
                    materials=who)
        else:
            rep.add("PASS", "materials.glow", "stock uses no self-illumination on this model" if not glow else
                    "stock and ours both use self-illumination")
    # what stock materials react to that ours cannot
    s_dyn = {}
    for ref, t in s_use.items():
        info = mats.info(ref)
        for a in info["attributes"] + info["dynamic"]:
            s_dyn.setdefault(str(a), []).append(base(ref))
    o_dyn = set()
    for ref in names:
        info = mats.info(ref)
        o_dyn.update(str(a) for a in info["attributes"] + info["dynamic"])
    lost = sorted(a for a in s_dyn if a not in o_dyn)
    if lost:
        rep.add("WARN", "materials.dynamic", "stock materials react to %d game-driven input(s) that ours ignores: %s" % (
            len(lost), short(["%s (%s)" % (a, short(sorted(set(s_dyn[a])), 2)) for a in lost], 8)), lost=lost)
    else:
        rep.add("PASS", "materials.dynamic", "stock materials of this model use no game-driven material inputs that ours lacks")


def check_triangles(rep, ours, stock, mats, klass):
    if not ours.meshes:
        rep.add("NOT CHECKED", "triangles", "draw calls are not readable (no CTRL block)")
        return
    o_def = sum(m.tris for m in ours.lod0())
    o_all = sum(m.tris for m in ours.lod0(False))
    s_def = sum(m.tris for m in stock.lod0()) if stock.meshes else None
    per_mesh = ", ".join("%s %d" % (m.name, m.tris) for m in ours.meshes)
    if klass == "hero":
        budget = HERO_TRIS
        label = "hero budget %d" % budget
    else:
        budget = int(OTHER_TRI_FRACTION * s_def) if s_def else None
        label = "budget 25%% of stock = %s" % budget
    worst = max(o_def, o_all)
    msg = "%d triangles with the default groups, %d over all groups (%s); stock LOD0 %s; %s" % (
        o_def, o_all, per_mesh, s_def, label)
    if budget is None:
        rep.add("NOT CHECKED", "triangles", msg)
    else:
        rep.add("PASS" if worst <= budget else "FAIL", "triangles", msg, ours=o_def, ours_all=o_all, stock=s_def)
    # vertex colour stream
    missing = []
    for m in ours.meshes:
        sems = [str(f.get("m_pSemanticName", "")).lower() for vb in m.em.get("m_vertexBuffers") or []
                for f in vb.get("m_inputLayoutFields") or []]
        if "color" not in sems:
            missing.append(m.name)
    flags = {ref: mats.info(ref)["ints"].get("F_VERTEX_COLOR") for ref in material_usage(ours, False)}
    off = [base(r) for r, v in flags.items() if not v]
    if missing or off:
        rep.add("FAIL", "vertex.colour", "%s%s" % (
            ("no COLOR stream in mesh(es) %s; " % short(missing)) if missing else "",
            ("material(s) %s do not set F_VERTEX_COLOR" % short(off)) if off else ""))
    else:
        rep.add("PASS", "vertex.colour", "every mesh has a COLOR vertex stream and its material sets F_VERTEX_COLOR 1")


def check_vertices(rep, ours, stock):
    """Decodes our vertex and index buffers: positions, colours, skin weights."""
    if not ours.meshes:
        rep.add("NOT CHECKED", "vertex.decode", "no embedded meshes listed (no CTRL block)")
        return
    sk = ours.skeleton
    stock_names = set(stock.skeleton.names)
    problems = []
    warns = []
    notes = []
    total_v = 0
    total_unweighted = 0
    hist = {}
    used_bones = set()
    decoded = 0
    colour_notes = []
    for m in ours.meshes:
        try:
            vbs, indices = ours.decode_mesh(m)
        except (AuditError, IndexError, struct.error) as exc:
            rep.add("NOT CHECKED", "vertex.decode", "mesh %s: %s" % (m.name, exc))
            continue
        decoded += 1
        idx = indices[0] if indices else []
        for dc in m.draws:
            if dc["start"] + dc["indices"] > len(idx):
                problems.append("mesh %s: a draw call reads indices %d..%d of %d" % (
                    m.name, dc["start"], dc["start"] + dc["indices"], len(idx)))
        tri = np.asarray(idx, dtype=np.int64).reshape(-1, 3) if len(idx) % 3 == 0 and idx else np.zeros((0, 3), dtype=np.int64)
        degenerate = int(((tri[:, 0] == tri[:, 1]) | (tri[:, 1] == tri[:, 2]) | (tri[:, 0] == tri[:, 2])).sum()) if len(tri) else 0
        if degenerate:
            notes.append("mesh %s: %d degenerate triangles" % (m.name, degenerate))
        for layout, raw in vbs:
            n = len(raw)
            total_v += n
            pos = vertex_field(raw, layout, "POSITION")
            if pos is not None and m.bounds and n:
                lo, hi = pos.min(0), pos.max(0)
                d = max(float(np.abs(lo - np.asarray(m.bounds[0])).max()), float(np.abs(hi - np.asarray(m.bounds[1])).max()))
                if not np.isfinite(pos).all():
                    problems.append("mesh %s: non-finite vertex positions" % m.name)
                elif d > 0.05:
                    problems.append("mesh %s: decoded positions span %s..%s, the mesh header says %s..%s" % (
                        m.name, np.round(lo, 2).tolist(), np.round(hi, 2).tolist(), m.bounds[0], m.bounds[1]))
            col = vertex_field(raw, layout, "COLOR")
            if col is not None and n:
                uniq = len(np.unique(col[:, :3], axis=0))
                black = int((col[:, :3].max(1) == 0).sum())
                colour_notes.append("%s: %d colours" % (m.name, uniq))
                if black == n:
                    warns.append("mesh %s: every vertex colour is pure black (%d vertices)" % (m.name, n))
            bi = vertex_field(raw, layout, "BLENDINDICES")
            bw = vertex_field(raw, layout, "BLENDWEIGHT")
            remap = m.remap() or []
            if bi is None:
                if sk.names:
                    notes.append("mesh %s: no blend indices (rigid mesh)" % m.name)
                continue
            if bw is None:
                active = np.zeros(bi.shape, dtype=bool)
                active[:, 0] = True
                sums_bad = 0
                unweighted = 0
            else:
                w = bw.astype(np.int64)
                active = w > 0
                sums = w.sum(1)
                full = 255 if bw.dtype.itemsize == 1 else 65535
                unweighted = int((sums == 0).sum())
                sums_bad = int(((np.abs(sums - full) > max(2, full // 100)) & (sums != 0)).sum())
            total_unweighted += unweighted
            if unweighted:
                problems.append("mesh %s: %d of %d vertices have no skin weight" % (m.name, unweighted, n))
            if sums_bad:
                warns.append("mesh %s: weights of %d vertices do not add up to 1" % (m.name, sums_bad))
            used = np.unique(bi[active]) if active.any() else np.zeros(0, dtype=np.int64)
            if len(used) and int(used.max()) >= len(remap):
                problems.append("mesh %s: blend index %d but the mesh has %d bones" % (m.name, int(used.max()), len(remap)))
            for u in used:
                if int(u) < len(remap):
                    b = remap[int(u)]
                    if 0 <= b < len(sk.names):
                        used_bones.add(sk.names[b])
                    else:
                        problems.append("mesh %s: remap entry %d points at bone %d of %d" % (m.name, int(u), b, len(sk.names)))
            per = active.sum(1)
            for k in np.unique(per):
                hist[int(k)] = hist.get(int(k), 0) + int((per == k).sum())
            if m.weight_count and len(per) and int(per.max()) > m.weight_count:
                problems.append("mesh %s: %d influences on a vertex, header says %d" % (m.name, int(per.max()), m.weight_count))
    if not decoded:
        return
    foreign = sorted(b for b in used_bones if b not in stock_names)
    if foreign:
        problems.append("%d bones that carry vertices do not exist in the stock skeleton (%s)" % (len(foreign), short(foreign)))
    hist_text = ", ".join("%d bone%s: %d" % (k, "" if k == 1 else "s", v) for k, v in sorted(hist.items()))
    msg = "%d of %d mesh(es) decoded, %d vertices; influences per vertex {%s}; %d skeleton bones carry vertices; %d unweighted" % (
        decoded, len(ours.meshes), total_v, hist_text, len(used_bones), total_unweighted)
    if colour_notes:
        msg += "; vertex colours " + ", ".join(colour_notes)
    if notes:
        msg += "; " + "; ".join(notes)
    if problems:
        rep.add("FAIL", "vertex.skin", "%s. Problems: %s" % (msg, short(problems, 4)), problems=problems)
    elif warns:
        rep.add("WARN", "vertex.skin", "%s. %s" % (msg, short(warns, 4)), warnings=warns)
    else:
        rep.add("PASS", "vertex.skin", msg + "; every blend index resolves to a skeleton bone that stock also has; "
                "index buffers decode and stay inside the vertex buffers", used_bones=len(used_bones))


TOL_PHYS = 0.005
HULL_INTERNAL = ("m_Vertices", "m_VertexPositions", "m_Edges", "m_Faces", "m_Planes", "m_FacePlanes", "m_pRegionSVM",
                 "m_vOrthographicAreas", "m_MassProperties", "m_flVolume", "m_flSurfaceArea")


def _blob_floats(text):
    """A '#[ AA BB ... ]' blob of float32 triples as an (n, 3) array, or None."""
    if isinstance(text, list) and text and all(isinstance(v, list) and len(v) == 3 for v in text):
        return np.asarray(text, dtype=np.float64)
    if not isinstance(text, str) or not text.startswith("#["):
        return None
    try:
        raw = bytes.fromhex("".join(text[2:-1].split()))
    except ValueError:
        return None
    if not raw or len(raw) % 12:
        return None
    return np.frombuffer(raw, dtype="<f4").reshape(-1, 3).astype(np.float64)


def _shape_counts(phys):
    c = dict(parts=0, spheres=0, capsules=0, hulls=0, meshes=0)
    for part in phys.get("m_parts") or []:
        c["parts"] += 1
        shape = part.get("m_rnShape") or {}
        for k in ("spheres", "capsules", "hulls", "meshes"):
            c[k] += len(shape.get("m_" + k) or [])
    return c


def check_physics(rep, ours, stock, klass):
    ro, rs = ours.raw("PHYS"), stock.raw("PHYS")
    po, ps = ours.block("PHYS"), stock.block("PHYS")
    if po is None and ps is None:
        rep.add("PASS", "physics.shapes", "stock has no compiled physics and neither has ours")
        rep.add("PASS", "physics.cloth", "no compiled physics, so no soft body")
        return
    if (po is None) != (ps is None):
        rep.add("FAIL", "physics.shapes", "compiled physics block %s in ours, %s in stock" % (
            "present" if po is not None else "missing", "present" if ps is not None else "missing"))
        if po is None:
            rep.add("PASS", "physics.cloth", "no compiled physics in ours, so no soft body")
            return
    fe_o = (po or {}).get("m_pFeModel")
    fe_s = (ps or {}).get("m_pFeModel")
    if po is not None and ps is not None:
        a = {k: v for k, v in po.items() if k != "m_pFeModel"}
        b = {k: v for k, v in ps.items() if k != "m_pFeModel"}
        # A convex hull is rebuilt by the compiler: its internal tables (vertex order, edges, faces, planes,
        # region tree, derived areas and mass numbers) change even when the shape does not. Those are left out
        # of the field-by-field comparison and the hull's corner points are compared as a set instead.
        diff = deep_diff(a, b, "", tol=TOL_PHYS, skip=HULL_INTERNAL)
        hull_notes = [("WARN", "%s (a hull's flag word; what its bits mean is not known here)" % d.lstrip("."))
                      for d in diff if ".m_Hull.m_nFlags:" in d]
        diff = [d for d in diff if ".m_Hull.m_nFlags:" not in d]
        hulls = 0
        for pi, (pa, pb) in enumerate(zip(a.get("m_parts") or [], b.get("m_parts") or [])):
            ha = (pa.get("m_rnShape") or {}).get("m_hulls") or []
            hb = (pb.get("m_rnShape") or {}).get("m_hulls") or []
            for hi, (x, y) in enumerate(zip(ha, hb)):
                hulls += 1
                va = _blob_floats((x.get("m_Hull") or {}).get("m_VertexPositions"))
                vb = _blob_floats((y.get("m_Hull") or {}).get("m_VertexPositions"))
                if va is None or vb is None:
                    hull_notes.append(("NOT CHECKED", "body %d hull %d: corner points are not readable" % (pi, hi)))
                    continue
                d1 = np.sqrt(((va[:, None, :] - vb[None, :, :]) ** 2).sum(2))
                far = max(float(d1.min(1).max()), float(d1.min(0).max()))
                if far > 0.05:
                    diff.append("body %d hull %d: corner points differ from stock by up to %.3f units (%d points, stock %d)" % (
                        pi, hi, far, len(va), len(vb)))
                elif len(va) != len(vb) or far > TOL_PHYS:
                    hull_notes.append(("INFO", "body %d hull %d rebuilt: %d corner points (stock %d), all within %.4f units of stock's" % (
                        pi, hi, len(va), len(vb), far)))
        c = _shape_counts(po)
        desc = "%d bodies: %d spheres, %d capsules, %d hulls, %d meshes; %d joints" % (
            c["parts"], c["spheres"], c["capsules"], c["hulls"], c["meshes"], len(po.get("m_joints") or []))
        if diff:
            rep.add("FAIL", "physics.shapes", "%d difference(s) from stock (%s): %s" % (len(diff), desc, short(diff, 4)), differing=diff)
        else:
            rep.add("PASS", "physics.shapes", "collision bodies, spheres, capsules, joints, bind pose and collision attributes equal "
                    "stock within %g units (%s)%s%s" % (TOL_PHYS, desc, "; block is byte-identical" if ro == rs else "",
                                                       "; %d hull(s) compared by their corner points" % hulls if hulls and ro != rs else ""))
        for status, text in hull_notes:
            rep.add(status, "physics.hulls", text)

    def fe_desc(fe):
        return "%d nodes (%d static), %d rods, %d quads, %d tapered capsules, %d sphere colliders" % (
            fe.get("m_nNodeCount", 0), fe.get("m_nStaticNodes", 0), len(fe.get("m_Rods") or []), len(fe.get("m_Quads") or []),
            len(fe.get("m_TaperedCapsuleRigids") or []), len(fe.get("m_SphereRigids") or []))

    if fe_o is None:
        rep.add("PASS", "physics.cloth", "no soft-body data in ours%s" % (
            "" if fe_s is None else "; stock has %s" % fe_desc(fe_s)))
    else:
        if fe_s is None:
            versus = "stock has none"
        elif not deep_diff(fe_o, fe_s, "", limit=1):
            versus = "identical to stock's"
        elif fe_desc(fe_o) == fe_desc(fe_s):
            versus = "same counts as stock's, rebuilt by the compile (tables differ in detail)"
        else:
            versus = "stock's has " + fe_desc(fe_s)
        ctrl = [c for c in (fe_o.get("m_CtrlName") or []) if isinstance(c, str)]
        nodes, static = fe_o.get("m_nNodeCount", 0), fe_o.get("m_nStaticNodes", 0)
        lost = [c for c in ctrl if c not in ours.skeleton.index]
        lost_stock = [c for c in ctrl if c not in stock.skeleton.index]
        used = ours.skinned_bones()
        visible = None
        if len(ctrl) != nodes or not (0 <= static <= nodes):
            moving = "which control points are simulated is NOT CHECKED (%d control names for %d nodes)" % (len(ctrl), nodes)
        else:
            # the node table lists the static (anchor) nodes first; the rest are simulated
            dyn = ctrl[static:]
            dyn_bones = [c for c in dyn if c in ours.skeleton.index]
            if used is None:
                moving = "%d simulated nodes, %d of them bones of our skeleton; which carry vertices is NOT CHECKED" % (len(dyn), len(dyn_bones))
            else:
                visible = sorted(b for b in dyn_bones if b in used)
                moving = "of its %d simulated nodes %d are bones of our skeleton and %d of those carry vertices of our mesh%s" % (
                    len(dyn), len(dyn_bones), len(visible),
                    (" (%s)" % short(visible, 8)) if visible else ": the simulation moves nothing that is drawn")
        rep.add("FAIL" if klass == "hero" else "WARN", "physics.cloth",
                "compiled soft-body (cloth) data is still in the file: %s; %s. By the file's node order (anchors first), %s. "
                "%d of its %d control points name bones our skeleton does not have (in the stock file: %d). Budget says "
                "no cloth. Whether the game runs the simulation, and what it costs, is an in-game measurement" % (
                    fe_desc(fe_o), versus, moving, len(lost), len(ctrl), len(lost_stock)),
                nodes=nodes, static_nodes=static, simulated_bones_with_vertices=visible,
                control_points=len(ctrl), control_points_without_bone=len(lost), control_points_without_bone_stock=len(lost_stock))


def check_animation_extents(rep, ours, stock):
    """Every embedded clip stores, per animated bone, the box its model-space position sweeps over the whole clip,
    and the same for the root. Comparing those boxes covers every clip and every frame without decoding one."""
    if ours.raw("ANIM") == stock.raw("ANIM"):
        return

    def table(model):
        key = ((model.block("AGRP") or {}).get("m_decodeKey") or {}).get("m_boneArray") or []
        names = [b.get("m_name") for b in key]
        out = {}
        for a in (model.block("ANIM") or {}).get("m_animArray") or []:
            lo, hi = a.get("m_vecBoneWorldMin"), a.get("m_vecBoneWorldMax")
            if not (isinstance(lo, list) and isinstance(hi, list) and len(lo) == len(names) == len(hi)):
                return None
            out[a.get("m_name")] = (dict(zip(names, zip(lo, hi))), a.get("m_vecRootMin"), a.get("m_vecRootMax"))
        return out
    to, ts = table(ours), table(stock)
    if to is None or ts is None or not ts:
        rep.add("NOT CHECKED", "animation.extents", "the clips carry no per-bone extent tables that line up with the decode key")
        return
    off = []
    bones = 0
    largest = 0.0
    shared = [c for c in ts if c in to]
    for clip in shared:
        (bo, rlo_o, rhi_o), (bs, rlo_s, rhi_s) = to[clip], ts[clip]
        worst = (0.0, "")
        for name, (lo_s, hi_s) in bs.items():
            if name not in bo:
                continue
            bones += 1
            lo_o, hi_o = bo[name]
            d = max(max(abs(x - y) for x, y in zip(lo_o, lo_s)), max(abs(x - y) for x, y in zip(hi_o, hi_s)))
            if d > worst[0]:
                worst = (d, name)
        root = 0.0
        if rlo_o and rlo_s and rhi_o and rhi_s:
            root = max(max(abs(x - y) for x, y in zip(rlo_o, rlo_s)), max(abs(x - y) for x, y in zip(rhi_o, rhi_s)))
        largest = max(largest, worst[0], root)
        if worst[0] > 0.5 or root > 0.5:
            off.append((max(worst[0], root), "%s (%s%.2f units at %s)" % (
                clip, ("root moved %.2f, " % root) if root > 0.5 else "", worst[0], worst[1])))
    off.sort(reverse=True)
    msg = "%d shared clips, %d bone extents compared (the box each bone sweeps over the whole clip, and the root's)" % (len(shared), bones)
    if off:
        rep.add("FAIL", "animation.extents", "%s: %d clip(s) differ from stock by more than 0.5 units: %s" % (
            msg, len(off), short([t for _d, t in off], 6)), clips=[t for _d, t in off])
    else:
        rep.add("PASS", "animation.extents", "%s: all within 0.5 units of stock (largest difference %.3f)" % (msg, largest))


def check_animation(rep, ours, stock):
    rank = {"PASS": 0, "WARN": 1, "FAIL": 2}
    results = []
    worst = "PASS"

    def bump(status):
        nonlocal worst
        if rank[status] > rank[worst]:
            worst = status

    def anim_list(kv):
        out = []
        for a in (kv or {}).get("m_animArray") or []:
            pd = a.get("m_pData") or {}
            out.append((a.get("m_name"), pd.get("m_nFrames"), round(float(a.get("fps") or 0.0), 3),
                        json.dumps(a.get("m_flags"), sort_keys=True)))
        return out

    def decode_bones(kv):
        arr = ((kv or {}).get("m_decodeKey") or {}).get("m_boneArray") or []
        out = {}
        for b in arr:
            p = b.get("m_parent", -1)
            out[b.get("m_name")] = dict(parent=arr[p].get("m_name") if isinstance(p, int) and 0 <= p < len(arr) else None,
                                        pos=b.get("m_pos"), quat=b.get("m_quat"), scale=b.get("m_scale"), flags=b.get("m_flags"))
        return out, [b.get("m_name") for b in arr]

    def seq_norm(kv):
        """Sequence block with bone masks keyed by bone name instead of by position in the local name list."""
        out = dict(kv)
        names = kv.get("m_localBoneNameArray") or []
        out["m_localBoneNameArray"] = sorted(names)
        masks = []
        for m in kv.get("m_localBoneMaskArray") or []:
            mm = {k: v for k, v in m.items() if k not in ("m_nLocalBoneArray", "m_flBoneWeightArray")}
            mm["bones"] = {(names[i] if isinstance(i, int) and 0 <= i < len(names) else "#%s" % i): w
                           for i, w in zip(m.get("m_nLocalBoneArray") or [], m.get("m_flBoneWeightArray") or [])}
            masks.append(mm)
        out["m_localBoneMaskArray"] = masks
        out["m_sName_block"] = out.pop("m_sName", None)      # carries the model's own path; compared in model.keyvalues
        return out

    for kind, label in (("ANIM", "embedded animations"), ("ASEQ", "sequences"), ("AGRP", "animation group")):
        ro, rs = ours.raw(kind), stock.raw(kind)
        if not ro and not rs:
            results.append("%s: none in either" % label)
            continue
        if ro == rs:
            results.append("%s: byte-identical to stock" % label)
            continue
        ko, ks = ours.block(kind), stock.block(kind)
        if ko is None or ks is None:
            bump("FAIL")
            results.append("%s: block %s in ours, %s in stock" % (label, "present" if ko is not None else "missing",
                                                                 "present" if ks is not None else "missing"))
            continue
        if kind == "ANIM":
            lo, ls = anim_list(ko), anim_list(ks)
            if lo != ls:
                bump("FAIL")
                gone = [a[0] for a in ls if a[0] not in [x[0] for x in lo]]
                new = [a[0] for a in lo if a[0] not in [x[0] for x in ls]]
                changed = [a[0] for a in lo if a not in ls and a[0] not in new]
                results.append("%s: %d clips, stock %d; missing %s; added %s; frame count, rate or flags changed on %s" % (
                    label, len(lo), len(ls), short(gone, 4) or "none", short(new, 4) or "none", short(changed, 4) or "none"))
            else:
                bump("WARN")
                results.append("%s: the same %d clips (names, frame counts, rate, flags) but the stored frames were "
                               "re-encoded by the compile, so the bytes differ; that the motion is the same is NOT CHECKED" % (label, len(lo)))
        elif kind == "AGRP":
            (bo, order_o), (bs, order_s) = decode_bones(ko), decode_bones(ks)
            added = sorted(n for n in bo if n not in bs)
            d = deep_diff({n: v for n, v in bo.items() if n in bs}, bs, "bones", tol=TOL_POS, limit=8)
            rest = deep_diff({k: v for k, v in ko.items() if k != "m_decodeKey"}, {k: v for k, v in ks.items() if k != "m_decodeKey"}, "", limit=8)
            if d or rest:
                bump("FAIL")
                results.append("%s: %s" % (label, short(d + rest, 4)))
            elif added:
                bump("WARN")
                results.append("%s: every stock animated bone is in the decode key with the same parent and rest pose; "
                               "%d bone(s) are animated in ours that stock leaves alone (%s)" % (label, len(added), short(added, 6)))
            else:
                chan = deep_diff((ko.get("m_decodeKey") or {}).get("m_dataChannelArray"), (ks.get("m_decodeKey") or {}).get("m_dataChannelArray"), "", limit=4)
                if order_o != order_s or chan:
                    bump("WARN")
                    results.append("%s: decode key lists the same %d bones with the same parents and rest pose%s%s" % (
                        label, len(bs), ", in a different order" if order_o != order_s else "",
                        "; its channel tables differ (they follow the bone numbering; NOT CHECKED beyond that)" if chan else ""))
                else:
                    results.append("%s: same content as stock" % label)
        else:
            no, ns = seq_norm(ko), seq_norm(ks)
            soft = []
            diff = deep_diff(no, ns, "", limit=12, soft=soft, skip=("m_sName_block", "faceposer_folders"))
            tools_o = ((ko.get("m_keyValues") or {}).get("faceposer_folders"))
            tools_s = ((ks.get("m_keyValues") or {}).get("faceposer_folders"))
            tool_note = "" if not deep_diff(tools_o, tools_s, "", limit=1) else "; the editor-only folder list (faceposer_folders) differs"
            count = len(ks.get("m_localSequenceNameArray") or [])
            if diff:
                bump("FAIL")
                results.append("%s: %d%s difference(s): %s%s" % (label, len(diff), "+" if len(diff) >= 12 else "", short(diff, 3), tool_note))
            else:
                results.append("%s: the same %d sequences, with the same settings and bone masks (masks compared by bone name)%s" % (
                    label, count, tool_note))
    rep.add(worst, "animation.blocks", "; ".join(results))
    check_animation_extents(rep, ours, stock)
    mo_, ms_ = len(ours.raw("MRPH")), len(stock.raw("MRPH"))
    if ms_ or mo_:
        rep.add("INFO", "morphs", "stock has %d morph-target block(s) (face shapes), ours %d. A low-poly face without morph "
                "targets does not change expression; no gameplay data hangs on them" % (ms_, mo_))
    # external references
    def split(refs):
        mats = sorted(r for r in refs if r.endswith(".vmat"))
        rest = sorted(r for r in refs if not r.endswith(".vmat"))
        return mats, rest
    _mo, xo = split(ours.refs)
    _ms, xs = split(stock.refs)
    morph = [r for r in xs if r not in xo and r.endswith("_vmorf.vtex")]
    xs = [r for r in xs if r not in morph]
    missing = [r for r in xs if r not in xo]
    extra = [r for r in xo if r not in xs]
    if morph:
        rep.add("INFO", "references.morph", "%d morph-target texture reference(s) of stock are not in ours (%s); they belong to the "
                "morph targets above" % (len(morph), short([base(m) for m in morph], 4)))
    if missing:
        rep.add("FAIL", "references", "%d stock reference(s) are gone: %s%s" % (
            len(missing), short(missing, 4), ("; %d added: %s" % (len(extra), short(extra, 3))) if extra else ""),
                missing=missing, extra=extra)
    elif extra:
        rep.add("WARN", "references", "all %d stock non-material references kept; %d added: %s" % (len(xs), len(extra), short(extra, 4)),
                extra=extra)
    else:
        rep.add("PASS", "references", "%d non-material external references (animation graphs, skeleton, particles, "
                "snapshots) equal stock" % len(xs))


def union_bounds(meshes):
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    any_ = False
    for m in meshes:
        if m.bounds:
            any_ = True
            for a in range(3):
                lo[a] = min(lo[a], m.bounds[0][a])
                hi[a] = max(hi[a], m.bounds[1][a])
    return (lo, hi) if any_ else None


def check_bounds(rep, ours, stock):
    bo, bs = union_bounds(ours.lod0()), union_bounds(stock.lod0())
    if bo is None or bs is None:
        rep.add("NOT CHECKED", "size.bounds", "mesh bounds are not readable in one of the files")
        return
    axes = ("X front/back", "Y left/right", "Z height")
    worst = 0.0
    verdict = "PASS"
    parts = []
    for a in range(3):
        ext = bs[1][a] - bs[0][a]
        allowed = max(BOUNDS_PASS[0], BOUNDS_PASS[1] * ext)
        for d in (bo[0][a] - bs[0][a], bo[1][a] - bs[1][a]):
            worst = max(worst, abs(d))
            if abs(d) > max(BOUNDS_PASS[0], BOUNDS_FAIL * ext):
                verdict = "FAIL"
            elif abs(d) > allowed and verdict == "PASS":
                verdict = "WARN"
        parts.append("%s %.1f..%.1f (stock %.1f..%.1f, size %+.1f%%)" % (
            axes[a], bo[0][a], bo[1][a], bs[0][a], bs[1][a],
            100.0 * ((bo[1][a] - bo[0][a]) / ext - 1.0) if ext > 0 else 0.0))
    rep.add(verdict, "size.bounds", "bind-pose box of the default LOD0 meshes, game units: %s. Largest shift of a box face "
            "%.1f units (pass: each face within %g units or %g%% of the stock size on that axis; fail: beyond %g%%). "
            "A box only proves overall size in the bind pose, not the outline and not any animated pose" % (
                "; ".join(parts), worst, BOUNDS_PASS[0], 100 * BOUNDS_PASS[1], 100 * BOUNDS_FAIL),
            ours=bo, stock=bs)


def check_provenance(rep, ours):
    red = ours.block("RED2") or {}
    paths = {}
    for dep in red.get("m_InputDependencies") or []:
        paths.setdefault(dep.get("m_SearchPath"), []).append(dep.get("m_RelativeFilename"))
    known = ("csgo_addons/deadlock_lowpoly", "citadel", "core", "csgo", "csgo_core", "csgo_imported")
    foreign = sorted(p for p in paths if p and p not in known)
    summary = ", ".join("%s (%d)" % (p, len(v)) for p, v in sorted(paths.items(), key=lambda kv: str(kv[0])))
    if foreign:
        rep.add("WARN", "provenance", "compiled from sources outside this project's addon: %s. The file was not built by "
                "this pipeline; it is shipped as received" % summary, search_paths=sorted(str(p) for p in paths))
    else:
        rep.add("INFO", "provenance", "compiled from: %s" % (summary or "(no input list)"))


# --------------------------------------------------------------------------------------------- glb geometry

_GLB_COMP = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
_GLB_N = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
GLB_SCALE = 0.0254


def glb_primitives(path):
    """[(mesh name, positions in game units as (n,3) [x, y, z], triangles (m,3))] in file order."""
    with open(path, "rb") as fh:
        blob = fh.read()
    magic, _version, length = struct.unpack_from("<4sII", blob, 0)
    if magic != b"glTF":
        raise AuditError("%s is not a glb" % path)
    pos = 12
    doc = None
    binary = b""
    while pos < length:
        clen, ctype = struct.unpack_from("<I4s", blob, pos)
        chunk = blob[pos + 8:pos + 8 + clen]
        if ctype == b"JSON":
            doc = json.loads(chunk.decode("utf-8"))
        elif ctype == b"BIN\x00":
            binary = chunk
        pos += 8 + clen

    def accessor(i):
        acc = doc["accessors"][i]
        view = doc["bufferViews"][acc["bufferView"]]
        dt = np.dtype(_GLB_COMP[acc["componentType"]])
        n = _GLB_N[acc["type"]]
        start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        stride = view.get("byteStride") or dt.itemsize * n
        if stride == dt.itemsize * n:
            return np.frombuffer(binary, dtype=dt, count=acc["count"] * n, offset=start).reshape(acc["count"], n)
        raw = np.frombuffer(binary, dtype=np.uint8, count=stride * (acc["count"] - 1) + dt.itemsize * n, offset=start)
        rows = np.lib.stride_tricks.as_strided(raw, shape=(acc["count"], dt.itemsize * n), strides=(stride, 1))
        return np.ascontiguousarray(rows).view(dt).reshape(acc["count"], n)

    out = []
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            if prim.get("mode", 4) != 4:
                continue
            p = accessor(prim["attributes"]["POSITION"]).astype(np.float64) / GLB_SCALE
            p = np.stack([p[:, 2], p[:, 0], p[:, 1]], axis=1)      # glTF (x, y, z) = game (y, z, x)
            if "indices" in prim:
                tri = accessor(prim["indices"]).astype(np.int64).reshape(-1, 3)
            else:
                tri = np.arange(len(p), dtype=np.int64).reshape(-1, 3)
            out.append((mesh.get("name", "?"), p, tri))
    return out


def glb_poses(path):
    """{clip name: {bone name: (model-space position at the first key, at the last key)}} in game units, from a glb
    exported with animations. Bones without keys keep their rest transform."""
    with open(path, "rb") as fh:
        blob = fh.read()
    pos = 12
    doc = None
    binary = b""
    while pos < len(blob):
        clen, ctype = struct.unpack_from("<I4s", blob, pos)
        chunk = blob[pos + 8:pos + 8 + clen]
        if ctype == b"JSON":
            doc = json.loads(chunk.decode("utf-8"))
        elif ctype == b"BIN\x00":
            binary = chunk
        pos += 8 + clen
    nodes = doc.get("nodes") or []
    parent = {}
    for i, n in enumerate(nodes):
        for c in n.get("children") or []:
            parent[c] = i
    joints = set()
    for skin in doc.get("skins") or []:
        joints.update(skin.get("joints") or [])

    def accessor(i):
        acc = doc["accessors"][i]
        view = doc["bufferViews"][acc["bufferView"]]
        dt = np.dtype(_GLB_COMP[acc["componentType"]])
        n = _GLB_N[acc["type"]]
        start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        return np.frombuffer(binary, dtype=dt, count=acc["count"] * n, offset=start).reshape(acc["count"], n).astype(np.float64)

    out = {}
    for anim in doc.get("animations") or []:
        keys = {}
        for ch in anim.get("channels") or []:
            target = ch.get("target") or {}
            if target.get("path") in ("rotation", "translation") and "node" in target:
                values = accessor(anim["samplers"][ch["sampler"]]["output"])
                if len(values):
                    keys[(target["node"], target["path"])] = (values[0], values[-1])
        poses = {}
        for which in (0, 1):
            memo = {}

            def world(j):
                if j in memo:
                    return memo[j]
                node = nodes[j]
                r = keys.get((j, "rotation"))
                t = keys.get((j, "translation"))
                r = r[which] if r is not None else _q(node.get("rotation") or [0, 0, 0, 1])
                t = t[which] if t is not None else _q(node.get("translation") or [0, 0, 0])
                if j in parent:
                    pq, pp = world(parent[j])
                    memo[j] = (quat_mul(pq, r), pp + quat_rot(pq, t))
                else:
                    memo[j] = (r, t)
                return memo[j]
            for j in sorted(joints):
                name = nodes[j].get("name")
                if name is not None:
                    poses.setdefault(name, [None, None])[which] = world(j)[1] / GLB_SCALE
        out[anim.get("name")] = poses
    return out


def check_animation_pose(rep, ours, stock, ctx):
    """Samples embedded animations: where every shared bone is at the first and at the last key, ours against stock."""
    def clips(model):
        return [a.get("m_name") for a in ((model.block("ANIM") or {}).get("m_animArray") or []) if a.get("m_name")]
    if ours.raw("ANIM") == stock.raw("ANIM"):
        return
    shared = sorted(c for c in clips(ours) if c in clips(stock))
    if ctx.no_glb or not shared:
        rep.add("NOT CHECKED", "animation.pose", "glb comparison turned off (--no-glb)" if ctx.no_glb else "no shared embedded clip")
        return
    pick = shared if len(shared) <= 3 else [shared[0], shared[len(shared) // 2], shared[-1]]
    pick = [c for c in pick if re.match(r"^[A-Za-z0-9_@.\-]+$", c)]
    try:
        po = glb_poses(ctx.tools.glb(ours.data, ours.name, pick))
        ps = glb_poses(ctx.tools.glb(stock.data, stock.name, pick))
    except (AuditError, OSError, KeyError, ValueError, IndexError, struct.error) as exc:
        rep.add("NOT CHECKED", "animation.pose", "glb export with animations not usable: %s" % exc)
        return
    worst = (0.0, "", "", "")
    compared = 0
    bones = 0
    for clip in pick:
        a, b = po.get(clip), ps.get(clip)
        if not a or not b:
            continue
        compared += 1
        common = [n for n in b if n in a]
        bones = max(bones, len(common))
        for n in common:
            for which, label in ((0, "first key"), (1, "last key")):
                if a[n][which] is None or b[n][which] is None:
                    continue
                d = float(np.linalg.norm(a[n][which] - b[n][which]))
                if d > worst[0]:
                    worst = (d, clip, n, label)
    if not compared:
        rep.add("NOT CHECKED", "animation.pose", "the exports hold none of the sampled clips (%s)" % short(pick, 3))
        return
    msg = ("%d of %d embedded clips sampled (%s): model-space position of up to %d shared bones at the first and the last key, "
           "ours against stock; largest difference %.3f units%s. The frames between, and the clips not sampled, are NOT CHECKED" % (
               compared, len(shared), short(pick, 3), bones, worst[0],
               (" (%s, bone %s, %s)" % worst[1:]) if worst[0] > 0 else ""))
    rep.add("PASS" if worst[0] <= 0.5 else "FAIL", "animation.pose", msg, sampled=pick, worst_units=round(worst[0], 4))


def sample_surface(p, tri, spacing):
    """Points on the triangles, no gap larger than `spacing` (regular barycentric lattice). Deterministic."""
    if not len(tri):
        return np.zeros((0, 3))
    a, b, c = p[tri[:, 0]], p[tri[:, 1]], p[tri[:, 2]]
    longest = np.maximum(np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), np.linalg.norm(a - c, axis=1))
    k = np.clip(np.ceil(longest / spacing), 1, 400).astype(np.int64)
    chunks = [p]
    for kk in np.unique(k):
        sel = k == kk
        i, j = np.meshgrid(np.arange(kk + 1), np.arange(kk + 1), indexing="ij")
        keep = (i + j) <= kk
        u = (i[keep] / float(kk))[None, :, None]
        v = (j[keep] / float(kk))[None, :, None]
        pts = a[sel][:, None, :] * (1 - u - v) + b[sel][:, None, :] * u + c[sel][:, None, :] * v
        chunks.append(pts.reshape(-1, 3))
    return np.concatenate(chunks, axis=0)


def _cells(points, cell, axes):
    q = np.floor(points[:, axes] / cell).astype(np.int64) + 20000
    key = q[:, 0]
    for a in range(1, q.shape[1]):
        key = key * 40000 + q[:, a]
    return np.unique(key)


def check_geometry(rep, ours, stock, mats, ctx):
    """Bind-pose silhouette overlap and stock parts with no counterpart. Uses glb exports of both files."""
    if ctx.no_glb:
        rep.add("NOT CHECKED", "silhouette.bindpose", "glb comparison turned off (--no-glb)")
        rep.add("NOT CHECKED", "geometry.stock_parts", "glb comparison turned off (--no-glb)")
        return
    try:
        po = glb_primitives(ctx.tools.glb(ours.data, ours.name))
        ps = glb_primitives(ctx.tools.glb(stock.data, stock.name))
    except (AuditError, OSError, KeyError, ValueError, struct.error) as exc:
        rep.add("NOT CHECKED", "silhouette.bindpose", "glb export not usable: %s" % exc)
        rep.add("NOT CHECKED", "geometry.stock_parts", "glb export not usable: %s" % exc)
        return
    # the exporter writes the LOD0 meshes; tie its primitives to draw calls by order and triangle count
    def tie(model, prims, default_only):
        calls = [(m, dc) for m in model.lod0(default_only) for dc in m.draws if dc["tris"]]
        if [dc["tris"] for _m, dc in calls] == [len(t) for _n, _p, t in prims]:
            return calls
        return None
    co = tie(ours, po, False) or tie(ours, po, True)
    cs = tie(stock, ps, False) or tie(stock, ps, True)
    if co is None or cs is None:
        rep.add("NOT CHECKED", "silhouette.bindpose", "glb primitives do not line up with the draw calls (ours %s, stock %s)" % (
            "ok" if co else [len(t) for _n, _p, t in po][:8], "ok" if cs else [len(t) for _n, _p, t in ps][:8]))
        rep.add("NOT CHECKED", "geometry.stock_parts", "same reason")
        return
    mask_o, mask_s = ours.default_mask(), stock.default_mask()
    sel_o = [(pr, c) for pr, c in zip(po, co) if c[0].group_mask & mask_o]
    sel_s = [(pr, c) for pr, c in zip(ps, cs) if c[0].group_mask & mask_s]
    if not sel_o or not sel_s:
        rep.add("NOT CHECKED", "silhouette.bindpose", "no default-group geometry in one of the exports")
        rep.add("NOT CHECKED", "geometry.stock_parts", "same reason")
        return
    so_pts = np.concatenate([sample_surface(p, t, 0.5) for (_n, p, t), _c in sel_o], axis=0)
    ss_pts = np.concatenate([sample_surface(p, t, 0.5) for (_n, p, t), _c in sel_s], axis=0)
    # sanity: the export must be in the same space as the compiled bounds
    bo = union_bounds([c[0] for _pr, c in sel_o])
    if bo is not None:
        d = max(float(np.abs(so_pts.min(0) - np.asarray(bo[0])).max()), float(np.abs(so_pts.max(0) - np.asarray(bo[1])).max()))
        if d > 1.0:
            rep.add("NOT CHECKED", "silhouette.bindpose", "glb export is not in the compiled mesh's space (off by %.1f units)" % d)
            rep.add("NOT CHECKED", "geometry.stock_parts", "same reason")
            return
    views = (("front", (1, 2)), ("side", (0, 2)), ("top", (0, 1)))
    parts = []
    verdict = "PASS"
    data = {}
    for label, axes in views:
        ko, ks = _cells(so_pts, 1.0, axes), _cells(ss_pts, 1.0, axes)
        inter = len(np.intersect1d(ko, ks, assume_unique=True))
        union = len(ko) + len(ks) - inter
        iou = inter / float(union) if union else 1.0
        lost = 100.0 * (len(ks) - inter) / max(len(ks), 1)
        added = 100.0 * (len(ko) - inter) / max(len(ks), 1)
        parts.append("%s overlap %.2f (area %+.0f%%, %.0f%% of stock's outline area empty in ours, %.0f%% new)" % (
            label, iou, 100.0 * (len(ko) / max(len(ks), 1) - 1.0), lost, added))
        data[label] = dict(iou=round(iou, 4), ours_cells=int(len(ko)), stock_cells=int(len(ks)), lost_pct=round(lost, 1), added_pct=round(added, 1))
        if label != "top":
            if iou < SIL_FAIL:
                verdict = "FAIL"
            elif iou < SIL_PASS and verdict == "PASS":
                verdict = "WARN"
    rep.add(verdict, "silhouette.bindpose", "%s. Outline of the default LOD0 geometry in the bind pose on a 1-unit grid, "
            "stock outline includes its smoke/glow cards (pass >= %.2f front and side, fail < %.2f). Proves the standing "
            "outline only; animated poses and in-game outline rendering are not covered" % ("; ".join(parts), SIL_PASS, SIL_FAIL),
            views=data)
    # which stock parts (by material) have none of our surface near them
    ours_all = np.concatenate([sample_surface(p, t, 1.0) for _n, p, t in po], axis=0)
    q = np.floor(ours_all / COVER_CELL).astype(np.int64) + 20000
    occ = []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                occ.append(((q[:, 0] + dx) * 40000 + (q[:, 1] + dy)) * 40000 + (q[:, 2] + dz))
    occ = np.unique(np.concatenate(occ))
    by_mat = {}
    for (_n, p, t), (m, dc) in zip(ps, cs):
        used = np.unique(t)
        pts = p[used]
        qq = np.floor(pts / COVER_CELL).astype(np.int64) + 20000
        key = (qq[:, 0] * 40000 + qq[:, 1]) * 40000 + qq[:, 2]
        hit = int(np.isin(key, occ).sum())
        e = by_mat.setdefault(dc["material"], dict(tris=0, verts=0, hit=0, default=False, meshes=set()))
        e["tris"] += dc["tris"]
        e["verts"] += len(pts)
        e["hit"] += hit
        e["default"] = e["default"] or bool(m.group_mask & mask_s)
        e["meshes"].add(m.name)
    rows = []
    effects = []
    left = []
    for ref, e in sorted(by_mat.items(), key=lambda kv: -kv[1]["tris"]):
        info = mats.info(ref)
        flags = [f for f in EFFECT_FLAGS if (info["ints"].get(f) or 0) != 0]
        effect = bool(flags) or bool(EFFECT_NAME.search(base(ref))) or (info["shader"] not in (None, "pbr.vfx"))
        cover = 100.0 * e["hit"] / max(e["verts"], 1)
        row = dict(material=ref, shader=info["shader"], flags=flags, triangles=e["tris"], covered_pct=round(cover, 1),
                   default_group=e["default"], meshes=sorted(e["meshes"]), effect_like=effect)
        rows.append(row)
        where = "" if e["default"] else ", only in a non-default body group"
        if effect:
            effects.append("%s (%d triangles%s, %s; %.0f%% of it has our opaque surface within ~%g units%s)" % (
                base(ref), e["tris"], where, "+".join(flags) if flags else "named like an effect", cover, 2 * COVER_CELL,
                "" if cover >= 50.0 else ": mostly nothing there in ours"))
        elif cover < 50.0:
            left.append("%s (%d triangles%s, %.0f%% near our surface)" % (base(ref), e["tris"], where, cover))
    table = "; ".join("%s %d tris %.0f%%" % (base(r["material"]), r["triangles"], r["covered_pct"]) for r in rows)
    if effects or left:
        text = ""
        if effects:
            text += ("%d stock part(s) are effects (cut-out, see-through, additive or jittering surfaces, or named so). Ours draws "
                     "everything with one opaque material, so the effect itself is not reproduced even where low-poly surface "
                     "fills the same place: %s. " % (len(effects), "; ".join(effects)))
        if left:
            text += "%d ordinary stock part(s) have no low-poly surface near most of them: %s. " % (len(left), "; ".join(left))
        rep.add("WARN", "geometry.stock_parts", text + "All stock parts with the share of their vertices that have our surface "
                "within ~%g units: %s" % (2 * COVER_CELL, table), parts=rows)
    else:
        rep.add("PASS", "geometry.stock_parts", "no stock part of this model is an effect surface, and every stock material's "
                "geometry has our surface within ~%g units of at least half its vertices: %s" % (2 * COVER_CELL, table), parts=rows)
    # which stock part reaches furthest on each side where our box is clearly smaller
    bs_ = union_bounds([c[0] for _pr, c in sel_s])
    if bo is not None and bs_ is not None:
        notes = []
        for a, axis in enumerate(("X front/back", "Y left/right", "Z height")):
            for side, sign in (("low", -1), ("high", 1)):
                ours_v = bo[0][a] if sign < 0 else bo[1][a]
                stock_v = bs_[0][a] if sign < 0 else bs_[1][a]
                if sign * (stock_v - ours_v) > BOUNDS_PASS[0]:
                    best = None
                    for (_n, p, t), (m, dc) in sel_s:
                        used = np.unique(t)
                        if not len(used):
                            continue
                        ext = float(p[used][:, a].min()) if sign < 0 else float(p[used][:, a].max())
                        if best is None or sign * ext > sign * best[0]:
                            best = (ext, base(dc["material"]))
                    if best:
                        notes.append("%s %s side: stock reaches %.1f, ours %.1f; the stock part reaching furthest is %s" % (
                            axis, side, stock_v, ours_v, best[1]))
        if notes:
            rep.add("INFO", "size.extremes", "; ".join(notes))


# --------------------------------------------------------------------------------------------- driver

class Context:
    def __init__(self, tools, stock_vpks, no_glb=False):
        self.tools = tools
        self.stock_vpks = stock_vpks
        self.no_glb = no_glb

    def stock_read(self, path):
        for v in self.stock_vpks:
            data = v.read(path)
            if data is not None:
                return data
        return None


CHECKS = (
    ("provenance", lambda rep, o, s, mats, klass, ctx: check_provenance(rep, o)),
    ("skeleton", lambda rep, o, s, mats, klass, ctx: check_skeleton(rep, o, s)),
    ("skeleton.animskel", lambda rep, o, s, mats, klass, ctx: check_anim_skeleton(rep, o, s, ctx)),
    ("mesh.binding", lambda rep, o, s, mats, klass, ctx: check_mesh_binding(rep, o, s)),
    ("attachments", lambda rep, o, s, mats, klass, ctx: check_attachments(rep, o, s)),
    ("hitboxes", lambda rep, o, s, mats, klass, ctx: check_hitboxes(rep, o, s)),
    ("model.keyvalues", lambda rep, o, s, mats, klass, ctx: check_model_data(rep, o, s)),
    ("bodygroups", lambda rep, o, s, mats, klass, ctx: check_groups(rep, o, s)),
    ("materials", lambda rep, o, s, mats, klass, ctx: check_materials(rep, o, s, mats, klass)),
    ("triangles", lambda rep, o, s, mats, klass, ctx: check_triangles(rep, o, s, mats, klass)),
    ("vertex", lambda rep, o, s, mats, klass, ctx: check_vertices(rep, o, s)),
    ("physics", lambda rep, o, s, mats, klass, ctx: check_physics(rep, o, s, klass)),
    ("animation", lambda rep, o, s, mats, klass, ctx: check_animation(rep, o, s)),
    ("animation.pose", lambda rep, o, s, mats, klass, ctx: check_animation_pose(rep, o, s, ctx)),
    ("size", lambda rep, o, s, mats, klass, ctx: check_bounds(rep, o, s)),
    ("geometry", lambda rep, o, s, mats, klass, ctx: check_geometry(rep, o, s, mats, ctx)),
)


def note_limits(rep, ours, stock):
    """What no check above can answer, said once per model so that silence is never read as a pass."""
    if ours.raw("ANIM") != stock.raw("ANIM"):
        rep.add("NOT CHECKED", "limits.motion", "the frames of the embedded animations are not decoded here; names, lengths and "
                "rates were compared for every clip, the motion only where animation.pose sampled it")
    rep.add("NOT CHECKED", "limits.poses", "size and outline were compared in the bind pose only; how the low-poly body sits "
            "around its hitboxes while it runs, crouches, slides or uses an ability needs the game")
    rep.add("NOT CHECKED", "limits.stock_skin", "stock vertex buffers are not decoded here (zstd), so our skin weights were "
            "checked for validity, not compared bone by bone with stock's")
    rep.add("NOT CHECKED", "limits.external", "animation graphs, animation clips, particles and sounds are stock files outside "
            "the pak; that the references to them are unchanged was checked, how they look on the low-poly model was not")


def model_class(path):
    return "hero" if re.match(r"models/heroes[^/]*/", path) else "other"


def audit_model(rep, path, data, pak, ctx):
    klass = model_class(path)
    rep.model = path
    rep.head("--- %s  [%s]" % (path, "hero body" if klass == "hero" else "extra model: budget 25% of stock triangles"))
    sdata = ctx.stock_read(path)
    if sdata is None:
        rep.add("WARN", "stock.file", "the stock game has no file at this path: the model replaces nothing and nothing can be compared")
        return
    if sdata == data:
        rep.add("WARN", "stock.file", "byte-identical to the stock file (%d bytes): it changes nothing, and no budget applies to it" % len(data))
        return
    try:
        ours = Model(data, base(path) + ".vmdl_c", ctx.tools)
        stock = Model(sdata, base(path) + ".vmdl_c", ctx.tools)
    except (AuditError, vpk_check.VpkError, struct.error, OSError) as exc:
        rep.add("ERROR", "read", "cannot read the model pair: %s" % exc)
        return
    rep.add("INFO", "stock.file", "ours %d bytes (%d blocks, %d meshes), stock %d bytes (%d blocks, %d meshes, %d at LOD0)" % (
        len(data), len(ours.blocks), len(ours.meshes), len(sdata), len(stock.blocks), len(stock.meshes), len(stock.lod0(False))))
    if not ours.has_ctrl:
        rep.add("NOT CHECKED", "meshes", "the file has no CTRL block listing embedded meshes; mesh, material, triangle and "
                "vertex checks cannot run")
    mats = Materials(ctx, pak)
    for name, fn in CHECKS:
        try:
            fn(rep, ours, stock, mats, klass, ctx)
        except Exception as exc:  # a broken check must never read as a pass
            rep.add("ERROR", name, "check stopped: %s: %s" % (type(exc).__name__, exc))
    note_limits(rep, ours, stock)


def audit_pak(rep, pak_path, ctx):
    rep.pak = os.path.basename(pak_path)
    rep.model = ""
    rep.head("=== %s" % pak_path)
    fmt = vpk_check.check_pak(pak_path)
    if fmt["problems"]:
        rep.add("FAIL", "pak.format", "%d problem(s) from vpk_check: %s" % (len(fmt["problems"]), short(fmt["problems"], 3)))
    else:
        rep.add("PASS", "pak.format", "vpk_check: %d entries, %d bytes, sha256 %s" % (len(fmt["entries"]), fmt["bytes"], (fmt["sha256"] or "")[:12]))
    try:
        pak = Vpk(pak_path)
    except (AuditError, vpk_check.VpkError, OSError, struct.error) as exc:
        rep.add("ERROR", "pak.read", str(exc))
        return
    models = sorted(p for p in pak.entries if p.endswith(".vmdl_c"))
    heroes = [p for p in models if model_class(p) == "hero"]
    extras = [p for p in models if model_class(p) != "hero"]
    rep.add("INFO", "pak.models", "%d model(s): %s%s" % (len(models), short(heroes), ("; extra (non-hero) models: %s" % short(extras)) if extras else ""))
    for p in models:
        try:
            data = pak.read(p)
        except (AuditError, OSError) as exc:
            rep.model = p
            rep.add("ERROR", "read", str(exc))
            continue
        audit_model(rep, p, data, pak, ctx)
    rep.model = ""


def main(argv=None):
    ap = argparse.ArgumentParser(description="Audit packed models against the stock game.")
    ap.add_argument("pak", nargs="+")
    ap.add_argument("--json", default="", help="write every result row to this file")
    ap.add_argument("--work", default=os.path.join(PROJECT, "work", "audit", "run"), help="cache folder for dumps and exports")
    ap.add_argument("--game-pak", default="", help="stock pak01_dir.vpk (default: found through Steam)")
    ap.add_argument("--s2v", default=os.path.join(PROJECT, "tools", "s2v", "Source2Viewer-CLI.exe"))
    ap.add_argument("--no-glb", action="store_true", help="skip the two comparisons that need a glb export")
    args = ap.parse_args(argv)
    if np is None:
        print("FAIL: numpy is not available in this Python")
        return 3
    if not os.path.isfile(args.s2v):
        print("FAIL: Source 2 Viewer CLI not found at %s" % args.s2v)
        return 3
    game_pak, core_pak, build = (args.game_pak, None, None) if args.game_pak else find_deadlock()
    if not game_pak or not os.path.isfile(game_pak):
        print("FAIL: stock pak01_dir.vpk not found (%s)" % (game_pak or "Deadlock is not installed in any Steam library"))
        return 3
    for p in args.pak:
        if not os.path.isfile(p):
            print("FAIL: no such pak: %s" % p)
            return 3
    try:
        stock_vpks = [Vpk(game_pak)] + ([Vpk(core_pak)] if core_pak else [])
    except (AuditError, vpk_check.VpkError, OSError) as exc:
        print("FAIL: cannot read the stock game: %s" % exc)
        return 3
    ctx = Context(Tools(args.s2v, args.work), stock_vpks, args.no_glb)
    rep = Report()
    print("model audit: stock = %s (build %s, %d files)" % (game_pak, build or "?", len(stock_vpks[0].entries)))
    for p in args.pak:
        audit_pak(rep, p, ctx)
    print("")
    print("=== summary")
    print("%-18s %-52s %5s %5s %5s %5s %5s" % ("pak", "model", "PASS", "FAIL", "WARN", "NOCHK", "ERROR"))
    seen = []
    for r in rep.rows:
        key = (r["pak"], r["model"])
        if key not in seen:
            seen.append(key)
    for pak, model in seen:
        c = rep.counts(pak, model)
        print("%-18s %-52s %5d %5d %5d %5d %5d" % (pak, model or "(pak)", c["PASS"], c["FAIL"], c["WARN"], c["NOT CHECKED"], c["ERROR"]))
    total = rep.counts()
    for status in ("FAIL", "ERROR"):
        for r in rep.rows:
            if r["status"] == status:
                print("%s  %s  %s  %s" % (status, r["pak"], base(r["model"]) if r["model"] else "(pak)", r["check"]))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(dict(stock=game_pak, build=build, totals=total, rows=rep.rows), fh, indent=1, default=str)
    verdict = "FAIL" if total["FAIL"] else ("ERROR" if total["ERROR"] else "PASS")
    print("%s: %d pass, %d fail, %d warn, %d not checked, %d error" % (
        verdict, total["PASS"], total["FAIL"], total["WARN"], total["NOT CHECKED"], total["ERROR"]))
    return 1 if total["FAIL"] else (2 if total["ERROR"] else 0)


if __name__ == "__main__":
    sys.exit(main())
