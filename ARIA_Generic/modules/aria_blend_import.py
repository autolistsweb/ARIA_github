"""Pure-Python .blend mesh importer for ARIA — no Blender install needed.

Parses the .blend DNA directly and extracts every mesh object's geometry
(vertex positions, triangulated faces, one UV layer) with object
transforms applied, merged into a single Wavefront OBJ that ARIA's
existing loader reads. Supports Blender 2.7x-5.x files (legacy
MVert/MPoly/MLoop layout AND the modern CustomData attribute layout).

Materials/textures are not extracted (geometry + UV only) — good enough
for rigging, posing and clothing-shell editing.
"""
import struct, os
import numpy as np

def _align4(p): return (p + 3) & ~3

class _Blend:
    def __init__(self, path):
        f = open(path, "rb")
        hdr = f.read(12)
        if hdr[:7] != b"BLENDER":
            # compressed? gzip magic 1f8b / zstd 28b52ffd
            f.seek(0); magic = f.read(4); f.seek(0)
            if magic[:2] == b"\x1f\x8b":
                import gzip, io
                data = gzip.decompress(f.read()); f = io.BytesIO(data); hdr = f.read(12)
            elif magic == b"\x28\xb5\x2f\xfd":
                try:
                    import zstandard
                except ImportError:
                    raise ValueError(".blend is zstd-compressed and the "
                                     "'zstandard' package is not installed "
                                     "(pip install zstandard)")
                import io
                data = zstandard.ZstdDecompressor().decompress(
                    f.read(), max_output_size=1 << 32)
                f = io.BytesIO(data); hdr = f.read(12)
            else:
                raise ValueError("not a .blend file")
            if hdr[:7] != b"BLENDER":
                raise ValueError("not a .blend file (after decompress)")
        self.psize = 8 if hdr[7:8] == b"-" else 4
        self.en = "<" if hdr[8:9] == b"v" else ">"
        self.blocks = {}      # old_addr -> (code, sdna_idx, count, data)
        dna = None
        while True:
            bh = f.read(16 + self.psize)
            if len(bh) < 16 + self.psize:
                break
            code = bh[:4]
            size, = struct.unpack(self.en + "i", bh[4:8])
            old, = struct.unpack(
                self.en + ("Q" if self.psize == 8 else "I"), bh[8:8 + self.psize])
            sdna, cnt = struct.unpack(self.en + "ii", bh[8 + self.psize:16 + self.psize])
            if code == b"ENDB":
                break
            data = f.read(size)
            self.blocks[old] = (code, sdna, cnt, data)
            if code == b"DNA1":
                dna = data
        if dna is None:
            raise ValueError("no DNA block in .blend")
        self._parse_dna(dna)

    def _read_strings(self, buf, p, n):
        out = []
        for _ in range(n):
            e = buf.index(b"\0", p); out.append(buf[p:e].decode()); p = e + 1
        return out, p

    def _parse_dna(self, dna):
        en = self.en; p = 4
        assert dna[p:p + 4] == b"NAME"; p += 4
        n, = struct.unpack(en + "i", dna[p:p + 4]); p += 4
        self.f_names, p = self._read_strings(dna, p, n); p = _align4(p)
        assert dna[p:p + 4] == b"TYPE"; p += 4
        n, = struct.unpack(en + "i", dna[p:p + 4]); p += 4
        self.t_names, p = self._read_strings(dna, p, n); p = _align4(p)
        assert dna[p:p + 4] == b"TLEN"; p += 4
        self.t_lens = list(struct.unpack(
            en + "%dh" % len(self.t_names), dna[p:p + 2 * len(self.t_names)]))
        p += 2 * len(self.t_names); p = _align4(p)
        assert dna[p:p + 4] == b"STRC"; p += 4
        n, = struct.unpack(en + "i", dna[p:p + 4]); p += 4
        self.structs = []
        for _ in range(n):
            t, fc = struct.unpack(en + "hh", dna[p:p + 4]); p += 4
            fields = []
            for _ in range(fc):
                ft, fn = struct.unpack(en + "hh", dna[p:p + 4]); p += 4
                fields.append((ft, fn))
            self.structs.append((t, fields))
        self.sidx = {self.t_names[t]: i for i, (t, _) in enumerate(self.structs)}
        self._off_cache = {}

    def _name_size(self, nm, base):
        sz = self.psize if nm.startswith("*") else base
        while "[" in nm:
            i = nm.index("["); j = nm.index("]")
            sz *= int(nm[i + 1:j]); nm = nm[:i] + nm[j + 1:]
        return sz

    def offsets(self, sname):
        if sname in self._off_cache:
            return self._off_cache[sname]
        if sname not in self.sidx:
            self._off_cache[sname] = {}
            return {}
        _, fields = self.structs[self.sidx[sname]]
        off = 0; out = {}
        for ft, fn in fields:
            nm = self.f_names[fn]
            sz = self._name_size(nm, self.t_lens[ft])
            key = nm.lstrip("*").split("[")[0]
            out[key] = (off, nm, self.t_names[ft], sz)
            off += sz
        out["__size__"] = (off, "", "", off)
        self._off_cache[sname] = out
        return out

    def struct_of(self, sdna_idx):
        return self.t_names[self.structs[sdna_idx][0]]

    def ptr(self, data, off):
        return struct.unpack(
            self.en + ("Q" if self.psize == 8 else "I"), data[off:off + self.psize])[0]

    def i32(self, data, off):
        return struct.unpack(self.en + "i", data[off:off + 4])[0]

    def cstr(self, data, off, maxlen):
        b = data[off:off + maxlen]; i = b.find(b"\0")
        return b[:i if i >= 0 else maxlen].decode(errors="replace")

    def blocks_of(self, sname):
        for addr, (code, sdna, cnt, data) in self.blocks.items():
            if sdna < len(self.structs) and self.struct_of(sdna) == sname:
                yield addr, cnt, data


def _customdata_layers(B, cd_data, cd_off):
    """Yield (type, name, data_bytes) for each layer of a CustomData."""
    layers_ptr = B.ptr(cd_data, cd_off["layers"][0])
    n = B.i32(cd_data, cd_off["totlayer"][0])
    if not layers_ptr or n <= 0:
        return
    blk = B.blocks.get(layers_ptr)
    if blk is None:
        return
    _, _, _, ldata = blk
    lo = B.offsets("CustomDataLayer")
    lsz = lo["__size__"][0]
    for k in range(min(n, len(ldata) // lsz)):
        base = k * lsz
        ltype = B.i32(ldata, base + lo["type"][0])
        name = B.cstr(ldata, base + lo["name"][0], 68) if "name" in lo else ""
        dptr = B.ptr(ldata, base + lo["data"][0])
        db = B.blocks.get(dptr)
        yield ltype, name, (db[3] if db else None)


def _extract_mesh(B, mdata):
    """Returns (verts(N,3) float32, tris(M,3) int32, uv(loops) or None)."""
    mo = B.offsets("Mesh")
    en = B.en

    def geti(field, default=0):
        return B.i32(mdata, mo[field][0]) if field in mo else default

    totvert = geti("totvert")
    totloop = geti("totloop") or geti("corners_num")
    totpoly = geti("totpoly") or geti("faces_num")
    if totvert <= 0 or totloop <= 0 or totpoly <= 0:
        return None

    verts = None; corner_verts = None; uv = None

    # ── modern attribute layout (3.x/4.x/5.x) ─────────────────────────
    if "vdata" in mo:
        cdo = B.offsets("CustomData")
        for ltype, name, data in _customdata_layers(B, mdata[mo["vdata"][0]:], cdo):
            if data is None:
                continue
            if name == "position" and len(data) >= totvert * 12:
                verts = np.frombuffer(data[:totvert * 12], dtype=en + "f4").reshape(-1, 3).copy()
        for ltype, name, data in _customdata_layers(B, mdata[mo["ldata"][0]:], cdo):
            if data is None:
                continue
            if name == ".corner_vert" and len(data) >= totloop * 4:
                corner_verts = np.frombuffer(data[:totloop * 4], dtype=en + "i4").copy()
            elif uv is None and len(data) == totloop * 8 and not name.startswith("."):
                cand = np.frombuffer(data, dtype=en + "f4").reshape(-1, 2)
                if np.isfinite(cand).all() and abs(cand).max() < 1e4:
                    uv = cand.copy()

    # ── legacy MVert path (<= 2.93 era) ───────────────────────────────
    if verts is None and "mvert" in mo:
        vptr = B.ptr(mdata, mo["mvert"][0])
        blk = B.blocks.get(vptr)
        if blk:
            vo = B.offsets("MVert"); vsz = vo["__size__"][0]
            raw = blk[3]
            n = min(totvert, len(raw) // vsz)
            out = np.empty((n, 3), np.float32)
            co = vo["co"][0]
            for i in range(n):
                out[i] = struct.unpack(en + "3f", raw[i * vsz + co:i * vsz + co + 12])
            verts = out
    if verts is None:
        return None

    # ── faces: modern offsets, or legacy MPoly/MLoop ──────────────────
    polys = None      # list of (start, count)
    if "face_offset_indices" in mo or "poly_offset_indices" in mo:
        f = "face_offset_indices" if "face_offset_indices" in mo else "poly_offset_indices"
        p = B.ptr(mdata, mo[f][0])
        blk = B.blocks.get(p)
        if blk and len(blk[3]) >= (totpoly + 1) * 4:
            offs = np.frombuffer(blk[3][:(totpoly + 1) * 4], dtype=en + "i4")
            polys = np.stack([offs[:-1], offs[1:] - offs[:-1]], axis=1)
    if polys is None and "mpoly" in mo:
        p = B.ptr(mdata, mo["mpoly"][0])
        blk = B.blocks.get(p)
        if blk:
            po = B.offsets("MPoly"); psz = po["__size__"][0]
            raw = blk[3]; n = min(totpoly, len(raw) // psz)
            ls, tl = po["loopstart"][0], po["totloop"][0]
            polys = np.array([(B.i32(raw, i * psz + ls), B.i32(raw, i * psz + tl))
                              for i in range(n)], np.int64)
    if corner_verts is None and "mloop" in mo:
        p = B.ptr(mdata, mo["mloop"][0])
        blk = B.blocks.get(p)
        if blk:
            lo = B.offsets("MLoop"); lsz = lo["__size__"][0]
            raw = blk[3]; n = min(totloop, len(raw) // lsz)
            vf = lo["v"][0]
            corner_verts = np.array([B.i32(raw, i * lsz + vf) for i in range(n)], np.int32)
    if uv is None and "mloopuv" in mo:
        p = B.ptr(mdata, mo["mloopuv"][0])
        blk = B.blocks.get(p)
        if blk:
            uo = B.offsets("MLoopUV"); usz = uo["__size__"][0]
            raw = blk[3]; n = min(totloop, len(raw) // usz)
            uf = uo["uv"][0]
            uv = np.array([struct.unpack(en + "2f", raw[i * usz + uf:i * usz + uf + 8])
                           for i in range(n)], np.float32)
    if polys is None or corner_verts is None:
        return None

    # triangulate (fan) — build loop-index triangles so UV follows
    tri_loops = []
    for start, count in polys:
        if count < 3:
            continue
        for k in range(1, count - 1):
            tri_loops.append((start, start + k, start + k + 1))
    tri_loops = np.array(tri_loops, np.int64)
    tris = corner_verts[tri_loops]
    bad = (tris < 0) | (tris >= len(verts))
    keep = ~bad.any(axis=1)
    return verts, tris[keep], (uv, tri_loops[keep]) if uv is not None else None


def blend_to_obj(path, out_path=None, min_verts=64):
    """Extract all mesh objects from a .blend into one OBJ. Returns
    (obj_path, note)."""
    B = _Blend(path)
    obj_off = B.offsets("Object")
    id_off = B.offsets("ID")

    # Blender Object.type: 1 = mesh
    objects = []
    for addr, cnt, data in B.blocks_of("Object"):
        if B.i32(data, obj_off["type"][0]) != 1:
            continue
        name = B.cstr(data, obj_off["id"][0] + id_off["name"][0], 66)[2:]
        mesh_ptr = B.ptr(data, obj_off["data"][0])
        mat = np.eye(4, dtype=np.float32)
        for mf in ("obmat", "object_to_world"):
            if mf in obj_off:
                o = obj_off[mf][0]
                try:
                    mat = np.frombuffer(data[o:o + 64], dtype=B.en + "f4").reshape(4, 4).copy()
                except ValueError:
                    pass
                break
        objects.append((name, mesh_ptr, mat))

    parts = []
    total_v = 0
    for name, mesh_ptr, mat in objects:
        blk = B.blocks.get(mesh_ptr)
        if blk is None or B.struct_of(blk[1]) != "Mesh":
            continue
        got = _extract_mesh(B, blk[3])
        if got is None:
            continue
        verts, tris, uvpack = got
        if len(verts) < min_verts:
            continue                     # skip helper cubes/circles/etc.
        # apply object matrix (blender stores row-major loc in mat[3][:3])
        v4 = np.concatenate([verts, np.ones((len(verts), 1), np.float32)], axis=1)
        vw = (v4 @ mat)[:, :3]
        # blender is z-up; OBJ convention here y-up: (x, z, -y)
        vw = np.stack([vw[:, 0], vw[:, 2], -vw[:, 1]], axis=1)
        parts.append((name, vw, tris, uvpack))
        total_v += len(verts)
    if not parts:
        raise ValueError(
            f"No usable mesh geometry found in {os.path.basename(path)} "
            f"(files saved by very old/new Blender versions may need manual export).")

    if out_path is None:
        cache = os.path.join(os.path.dirname(path), "_aria_converted")
        os.makedirs(cache, exist_ok=True)
        try:
            sig = str(int(os.path.getmtime(path)))
        except OSError:
            sig = "0"
        base = os.path.splitext(os.path.basename(path))[0]
        out_path = os.path.join(cache, f"{base}_{sig}_pure.obj")

    with open(out_path, "w") as f:
        f.write("# extracted from %s by aria_blend_import (pure python)\n"
                % os.path.basename(path))
        v_base = 1; vt_base = 1
        for name, vw, tris, uvpack in parts:
            f.write("o %s\n" % (name or "mesh"))
            for v in vw:
                f.write("v %.6f %.6f %.6f\n" % (v[0], v[1], v[2]))
            if uvpack is not None:
                uv, tri_loops = uvpack
                for t in uv:
                    f.write("vt %.6f %.6f\n" % (t[0], t[1]))
                for tv, tl in zip(tris, tri_loops):
                    f.write("f %d/%d %d/%d %d/%d\n" % (
                        tv[0] + v_base, tl[0] + vt_base,
                        tv[1] + v_base, tl[1] + vt_base,
                        tv[2] + v_base, tl[2] + vt_base))
                vt_base += len(uv)
            else:
                for tv in tris:
                    f.write("f %d %d %d\n" % (tv[0] + v_base, tv[1] + v_base, tv[2] + v_base))
            v_base += len(vw)
    note = ("converted from .blend without Blender (pure-python importer: "
            "geometry + UVs, %d objects, %s verts; materials not included)"
            % (len(parts), format(total_v, ",")))
    return out_path, note
