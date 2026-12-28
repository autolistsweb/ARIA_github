"""aria_mesh_cleanup.py — post-reconstruction mesh cleanup for ARIA.

A finishing stage that runs AFTER either photo→3D engine (TripoSR or
Depth→Open3D) to turn a raw reconstruction into a tidy, watertight, evenly
tessellated mesh. It is NOT a reconstructor — it only improves an existing
mesh.

Each operation picks the best backend that is actually importable, in this
priority order, and falls back automatically if one is missing or errors:

    pymeshlab  (MeshLab's engine — strongest, covers everything)
    meshlib    (fast C++ mesh ops)
    igl        (libigl geometry processing)
    open3d     (built-in decimate/smooth)
    trimesh    (last-resort repair)

PyMesh is deliberately not used: its only Windows wheel (pymesh2 0.1.6) is
broken on Python 3.11 (`from time import clock`), so importing it fails. The
five backends above more than cover its functionality.

OPERATIONS
----------
  repair   : remove duplicate/unreferenced verts, fix non-manifold edges,
             close small holes → watertight-ish.
  smooth   : Taubin/HC smoothing (removes stair-stepping without shrinking).
  remesh   : isotropic remesh to even triangle size.
  decimate : reduce to a target face count for performance.

PUBLIC API
----------
  available_backends() -> dict[str,bool]
  clean(in_path, ops=("repair","smooth"), out_path=None,
        target_faces=None, smooth_iters=12, progress_cb=None) -> str
      Applies ops in order, returns the path to the cleaned mesh (a new
      *_clean.obj next to the input unless out_path is given).
"""

import os

_BACKENDS = ("pymeshlab", "meshlib", "igl", "open3d", "trimesh")


def _is_textured(in_path):
    """True if the mesh carries a UV texture we must not destroy — either an
    OBJ that references a texture image (map_Kd) or a sibling *_texture.png."""
    try:
        stem, _ = os.path.splitext(in_path)
        if os.path.isfile(stem + "_texture.png"):
            return True
        # scan the obj + its mtllib for map_Kd
        if in_path.lower().endswith(".obj"):
            with open(in_path, "r", encoding="utf-8", errors="ignore") as f:
                head = f.read(20000)
            if "map_Kd" in head:
                return True
            for line in head.splitlines():
                if line.lower().startswith("mtllib"):
                    mtl = os.path.join(os.path.dirname(in_path),
                                       line.split(None, 1)[1].strip())
                    if os.path.isfile(mtl):
                        with open(mtl, "r", errors="ignore") as mf:
                            if "map_Kd" in mf.read():
                                return True
    except Exception:
        pass
    return False


def available_backends() -> dict:
    import importlib.util as u
    out = {}
    for b in _BACKENDS:
        mod = "meshlib" if b == "meshlib" else b
        try:
            spec = u.find_spec(mod)
            ok = spec is not None
            # meshlib / pymesh can import-fail even when "present"
            if ok and b in ("meshlib",):
                import importlib
                importlib.import_module("meshlib")
            out[b] = ok
        except Exception:
            out[b] = False
    return out


# ── pymeshlab helpers (primary backend) ───────────────────────────────────
def _relink_texture(src_obj, dst_obj, _p):
    """pymeshlab's OBJ writer replaces the material with 'map_Kd dummy.png',
    which silently turns a photo-textured mesh into a grey one. Find the real
    texture the SOURCE mesh used and point the cleaned OBJ back at it."""
    try:
        sdir = os.path.dirname(os.path.abspath(src_obj))
        tex = None
        with open(src_obj, "r", encoding="utf-8", errors="ignore") as f:
            head = f.read(20000)
        for line in head.splitlines():
            if line.lower().startswith("mtllib"):
                mtl = os.path.join(sdir, line.split(None, 1)[1].strip())
                if os.path.isfile(mtl):
                    for ml in open(mtl, "r", errors="ignore"):
                        if ml.strip().lower().startswith("map_kd"):
                            cand = os.path.join(
                                sdir, ml.strip().split(None, 1)[1].strip())
                            if os.path.isfile(cand):
                                tex = cand
                break
        if tex is None:
            stem = os.path.splitext(src_obj)[0]
            if os.path.isfile(stem + "_texture.png"):
                tex = stem + "_texture.png"
        if tex is None:
            _p("  (could not find the source texture to re-link)")
            return False
        ddir = os.path.dirname(os.path.abspath(dst_obj))
        mtl_name = os.path.splitext(os.path.basename(dst_obj))[0] + ".mtl"
        with open(os.path.join(ddir, mtl_name), "w") as mf:
            mf.write("newmtl material_0\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\n"
                     f"d 1\nillum 1\nmap_Kd {os.path.basename(tex)}\n")
        with open(dst_obj, "r", encoding="utf-8", errors="ignore") as f:
            body = [ln for ln in f.readlines()
                    if not ln.lower().startswith(("mtllib", "usemtl"))]
        with open(dst_obj, "w", encoding="utf-8") as f:
            f.write(f"mtllib {mtl_name}\nusemtl material_0\n")
            f.writelines(body)
        _p(f"  re-linked texture -> {os.path.basename(tex)}")
        return True
    except Exception as e:
        _p(f"  (texture re-link failed: {e})")
        return False


def _pml_run(in_path, out_path, ops, target_faces, smooth_iters, _p,
             textured=False):
    import pymeshlab
    ms = pymeshlab.MeshSet()
    ms.load_new_mesh(in_path)
    for op in ops:
        try:
            if op == "repair":
                if textured:
                    # Vertex-merging / hole-closing rebuild wedge UVs and
                    # would drop the texture -> only do the UV-safe bits.
                    _p("  [pymeshlab] repair (texture-safe): unref + null")
                    for f in ("meshing_remove_unreferenced_vertices",
                              "meshing_remove_null_faces"):
                        try:
                            ms.apply_filter(f)
                        except Exception:
                            pass
                else:
                    _p("  [pymeshlab] repair: dup/unref/non-manifold + holes")
                    for f in ("meshing_remove_duplicate_vertices",
                              "meshing_remove_duplicate_faces",
                              "meshing_remove_unreferenced_vertices",
                              "meshing_remove_null_faces"):
                        try:
                            ms.apply_filter(f)
                        except Exception:
                            pass
                    try:
                        ms.apply_filter("meshing_repair_non_manifold_edges")
                    except Exception:
                        pass
                    try:
                        ms.apply_filter("meshing_close_holes", maxholesize=60)
                    except Exception:
                        pass
            elif op == "smooth":
                _p(f"  [pymeshlab] smooth: Taubin x{smooth_iters}"
                   + (" (UVs preserved)" if textured else ""))
                ms.apply_filter("apply_coord_taubin_smoothing",
                                stepsmoothnum=int(smooth_iters))
            elif op == "remesh":
                if textured:
                    _p("  [pymeshlab] remesh SKIPPED (would strip texture)")
                    continue
                _p("  [pymeshlab] isotropic remesh")
                ms.apply_filter("meshing_isotropic_explicit_remeshing")
            elif op == "decimate" and target_faces:
                if textured:
                    _p("  [pymeshlab] decimate SKIPPED (would strip texture)")
                    continue
                _p(f"  [pymeshlab] decimate -> {target_faces} faces")
                ms.apply_filter(
                    "meshing_decimation_quadric_edge_collapse_decimation",
                    targetfacenum=int(target_faces),
                    preserveboundary=True, preservenormal=True)
        except Exception as e:
            _p(f"  [pymeshlab] {op} skipped ({e})")
    # save_textures keeps map_Kd + copies the image next to the output.
    try:
        ms.save_current_mesh(out_path, save_textures=True)
    except TypeError:
        ms.save_current_mesh(out_path)
    return out_path


# ── open3d helpers (smooth / decimate fallback) ───────────────────────────
def _o3d_run(in_path, out_path, ops, target_faces, smooth_iters, _p):
    import open3d as o3d
    m = o3d.io.read_triangle_mesh(in_path)
    for op in ops:
        try:
            if op == "repair":
                _p("  [open3d] repair: remove dup/degenerate/unreferenced")
                m.remove_duplicated_vertices()
                m.remove_duplicated_triangles()
                m.remove_degenerate_triangles()
                m.remove_unreferenced_vertices()
                m.remove_non_manifold_edges()
            elif op == "smooth":
                _p(f"  [open3d] Taubin smooth x{smooth_iters}")
                m = m.filter_smooth_taubin(number_of_iterations=int(smooth_iters))
            elif op == "decimate" and target_faces:
                _p(f"  [open3d] decimate -> {target_faces} faces")
                m = m.simplify_quadric_decimation(int(target_faces))
            # 'remesh' has no direct open3d equivalent — skipped here.
        except Exception as e:
            _p(f"  [open3d] {op} skipped ({e})")
    m.compute_vertex_normals()
    o3d.io.write_triangle_mesh(out_path, m, write_vertex_colors=True)
    return out_path


# ── meshlib helper (repair / remesh) ──────────────────────────────────────
def _meshlib_run(in_path, out_path, ops, target_faces, smooth_iters, _p):
    import meshlib.mrmeshpy as mr
    mesh = mr.loadMesh(in_path)
    for op in ops:
        try:
            if op == "repair":
                _p("  [meshlib] fill holes + fix degeneracies")
                try:
                    holes = mesh.topology.findHoleRepresentiveEdges()
                    for e in holes:
                        mr.fillHole(mesh, e)
                except Exception:
                    pass
            elif op == "remesh":
                _p("  [meshlib] remesh")
                s = mr.RemeshSettings()
                mr.remesh(mesh, s)
            elif op == "decimate" and target_faces:
                _p(f"  [meshlib] decimate -> {target_faces} faces")
                s = mr.DecimateSettings()
                s.maxDeletedFaces = max(
                    0, mesh.topology.numValidFaces() - int(target_faces))
                mr.decimateMesh(mesh, s)
        except Exception as e:
            _p(f"  [meshlib] {op} skipped ({e})")
    mr.saveMesh(mesh, out_path)
    return out_path


# ── igl helper (smooth via Laplacian) ─────────────────────────────────────
def _igl_run(in_path, out_path, ops, target_faces, smooth_iters, _p):
    import numpy as np
    import igl
    import trimesh
    tm = trimesh.load(in_path, process=False)
    v = np.asarray(tm.vertices, np.float64)
    f = np.asarray(tm.faces, np.int32)
    for op in ops:
        try:
            if op == "smooth":
                _p(f"  [igl] Laplacian smooth x{smooth_iters}")
                l = igl.cotmatrix(v, f)
                m = igl.massmatrix(v, f, igl.MASSMATRIX_TYPE_VORONOI)
                for _ in range(int(smooth_iters)):
                    import scipy.sparse.linalg as sla
                    import scipy.sparse as sp
                    v = sla.spsolve(sp.csc_matrix(m - 0.001 * l),
                                    m.dot(v))
        except Exception as e:
            _p(f"  [igl] {op} skipped ({e})")
    trimesh.Trimesh(vertices=v, faces=f,
                    vertex_colors=getattr(tm.visual, "vertex_colors", None)
                    ).export(out_path)
    return out_path


def _trimesh_run(in_path, out_path, ops, target_faces, smooth_iters, _p):
    import trimesh
    m = trimesh.load(in_path, process=True)
    if "repair" in ops:
        _p("  [trimesh] fill holes + merge + fix normals")
        try:
            m.fill_holes()
            m.merge_vertices()
            m.fix_normals()
        except Exception:
            pass
    if "decimate" in ops and target_faces and hasattr(m, "simplify_quadric_decimation"):
        try:
            _p(f"  [trimesh] decimate → {target_faces} faces")
            m = m.simplify_quadric_decimation(int(target_faces))
        except Exception:
            pass
    m.export(out_path)
    return out_path


# per-op backend priority
_PRIORITY = {
    "repair":   ["pymeshlab", "meshlib", "open3d", "trimesh"],
    "smooth":   ["pymeshlab", "open3d", "igl"],
    "remesh":   ["pymeshlab", "meshlib"],
    "decimate": ["pymeshlab", "open3d", "meshlib", "trimesh"],
}

_RUNNERS = {
    "pymeshlab": _pml_run, "open3d": _o3d_run, "meshlib": _meshlib_run,
    "igl": _igl_run, "trimesh": _trimesh_run,
}


def clean(in_path, ops=("repair", "smooth"), out_path=None,
          target_faces=None, smooth_iters=12, progress_cb=None) -> str:
    """Apply the requested ops using the best available backend for each.

    We group consecutive ops by the single backend able to serve the most of
    them, but the simplest correct approach — and what we do — is: for the
    whole op list, choose one backend that can do the *first* op, run every op
    it supports, then hand off. In practice pymeshlab (if present) handles all
    four, so it's a single pass; otherwise we fall through the priority list.
    """
    def _p(m):
        if progress_cb:
            try:
                progress_cb(m)
            except Exception:
                pass
        else:
            print(m, flush=True)

    if not os.path.isfile(in_path):
        raise FileNotFoundError(in_path)
    ops = [o for o in ops if o in _PRIORITY]
    if not ops:
        return in_path
    if out_path is None:
        stem, _ = os.path.splitext(in_path)
        out_path = stem + "_clean.obj"

    avail = available_backends()
    _p(f"Cleanup backends available: "
       f"{', '.join(b for b, ok in avail.items() if ok) or 'none'}")

    # TEXTURED meshes (e.g. TripoSR's baked photo texture): topology-changing
    # ops rebuild UVs and would strip the texture down to flat grey ("clay").
    # Restrict to UV-safe ops and route to pymeshlab, which preserves map_Kd.
    textured = _is_textured(in_path)
    if textured:
        safe = [o for o in ops if o in ("repair", "smooth")]
        dropped = [o for o in ops if o not in safe]
        if dropped:
            _p(f"Textured mesh -> skipping {', '.join(dropped)} to keep the "
               f"photo texture (they'd rebuild UVs).")
        ops = safe
        if not ops:
            _p("Nothing texture-safe to do — leaving the textured mesh as is.")
            return in_path
        if not avail.get("pymeshlab"):
            _p("No texture-preserving backend (pymeshlab) — leaving mesh "
               "unchanged so the texture survives.")
            return in_path
        try:
            cur = _pml_run(in_path, out_path, ops, target_faces,
                           smooth_iters, _p, textured=True)
            if os.path.isfile(out_path):
                _relink_texture(in_path, out_path, _p)
            _p(f"Cleanup done (texture kept) -> {out_path}")
            return out_path if os.path.isfile(out_path) else in_path
        except Exception as e:
            _p(f"Texture-safe cleanup failed ({e}) — keeping original mesh.")
            return in_path

    # Choose the backend covering the MOST requested ops (pymeshlab usually).
    def coverage(b):
        return sum(1 for o in ops if b in _PRIORITY[o] and avail.get(b))
    best = max(_RUNNERS.keys(), key=coverage)
    if coverage(best) == 0:
        _p("No cleanup backend available — returning the mesh unchanged.")
        return in_path

    _p(f"Running cleanup ({', '.join(ops)}) via '{best}' "
       f"(others fill gaps)...")
    # Primary pass with the best backend for the ops it supports.
    primary_ops = [o for o in ops if best in _PRIORITY[o]]
    cur = in_path
    try:
        cur = _RUNNERS[best](cur, out_path, primary_ops,
                             target_faces, smooth_iters, _p)
    except Exception as e:
        _p(f"Primary backend '{best}' failed ({e}) — trying fallbacks.")
        cur = in_path

    # Any ops the primary couldn't do → run through their own priority lists.
    leftover = [o for o in ops if o not in primary_ops]
    for op in leftover:
        for b in _PRIORITY[op]:
            if avail.get(b) and b != best:
                try:
                    cur = _RUNNERS[b](cur, out_path, [op],
                                      target_faces, smooth_iters, _p)
                    break
                except Exception as e:
                    _p(f"  [{b}] {op} failed ({e})")
    _p(f"Cleanup done -> {out_path}")
    return out_path if os.path.isfile(out_path) else cur


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: py -3 aria_mesh_cleanup.py <mesh> [op1 op2 ...]")
        print("Backends:", available_backends())
        sys.exit(0)
    ops = sys.argv[2:] or ["repair", "smooth"]
    print("SUCCESS:", clean(sys.argv[1], ops=ops))
