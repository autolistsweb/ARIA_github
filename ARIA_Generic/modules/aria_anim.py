"""
ARIA Animation Engine
=====================
Plays real skeletal animations from rigged FBX models (Renderpeople,
RenderHub, Mixamo, TurboSquid free section, etc.) fully locally.

Pipeline:
  FBX --[ufbx]--> skeleton + animation clips
      --[bake subprocess]--> posed vertex frames (.npz cache)
      --[aria_studio renderer v2]--> lifelike MP4 / live viewer frames

Why subprocess baking: the ufbx python bindings have a GC double-free
bug when topology iteration and scene evaluation mix in one process.
Each bake runs in an isolated python process that hard-exits cleanly.
Bakes are cached in assets/anim_cache so each model+clip bakes ONCE.

Install requirement (one time):  py -3 -m pip install ufbx

Model sources that work with this engine (drop files in assets/models):
  • renderhub.com  — free section: FBX with textures
  • renderpeople.com — free animated people (like Sophia)
  • mixamo.com     — free rigged+animated characters (FBX)
  • sketchfab.com  — CC0 filter, GLB/FBX
  • turbosquid.com / cgtrader.com — free sections
ARIA watches assets/models — any FBX/GLB dropped there appears in the
Model Viewer dropdown automatically.
"""

import os
_ARIA_ROOT = (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))).lower() == "modules" else os.path.dirname(os.path.abspath(__file__)))  # the ARIA folder, found from this file
import re
import sys
import json
import math
import hashlib
import datetime
import subprocess
import numpy as np

_BASE       = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR  = os.path.join(_BASE, "assets", "models")
CACHE_DIR   = os.path.join(_BASE, "assets", "anim_cache")
OUTPUT_DIR  = os.path.join(os.path.dirname(_BASE), "studio_output")
if os.path.basename(_BASE).lower() != "modules":
    OUTPUT_DIR = os.path.join(_BASE, "studio_output")

os.makedirs(MODELS_DIR, exist_ok=True)
os.makedirs(CACHE_DIR,  exist_ok=True)


def _file_sig(path: str) -> str:
    """Short signature of a file (path+size+mtime) for cache keys."""
    try:
        st = os.stat(path)
        key = f"{path}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        key = path
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def ufbx_available() -> bool:
    try:
        import ufbx  # noqa
        return True
    except ImportError:
        return False


# ══════════════════════════════════════════════════════════════════════════════
# SUBPROCESS BAKER
# Each operation type (info / topo / poses) runs in its own python process
# to dodge the ufbx GC double-free. Helper script is written to cache dir.
# ══════════════════════════════════════════════════════════════════════════════
_BAKER_SRC = r'''
import sys, os, json
import zipfile, io, struct      # preload BEFORE ufbx — np.savez imports
import numpy as np              # zipfile lazily and ufbx corrupts the
import numpy.lib.format         # allocator, crashing any later import
import gc
import ufbx

mode    = sys.argv[1]            # info | topo | poses
fbx     = sys.argv[2]
out     = sys.argv[3]

# GC WARNING (mirrors the proven-safe fix in aria_studio.py's
# _load_fbx_via_ufbx): ufbx's node graph creates reference cycles that
# the cyclic collector can crash on when it later sweeps them. Disabling
# gc up front and NEVER re-enabling it is the fix that survived isolated
# bisection on a 9-part, 162k-vert asset. This whole script exits via
# os._exit(0), which skips interpreter shutdown/finalizers entirely, so
# there is no later point where gc needs to be re-enabled.
gc.disable()

scene = ufbx.load_file(fbx, load_external_files=True, evaluate_skinning=True)

if mode == "info":
    info = {"meshes": [], "clips": []}
    for i in range(len(scene.meshes)):
        m = scene.meshes[i]
        info["meshes"].append({"verts": len(m.vertices),
                                "faces": m.num_faces,
                                "skinned": len(m.skin_deformers) > 0})
    for i in range(len(scene.anim_stacks)):
        a = scene.anim_stacks[i]
        info["clips"].append({"name": a.name,
                               "start": float(a.time_begin),
                               "end": float(a.time_end)})
    with open(out, "w") as f:
        json.dump(info, f)
    print("OK")
    os._exit(0)

# NOTE: many character FBX exports (e.g. CC3/iClone) split the body into
# MANY meshes (body, eyes, teeth, tongue, hair, clothes, shoes...). Using
# only scene.meshes[0] bakes whichever submesh happens to be first — often
# a tiny one (tongue/eye) — producing a single "dancing dot" instead of the
# full character. We must concatenate ALL meshes, in the same fixed scene
# order, for both topology and posed frames so indices line up.

if mode == "topo":
    all_tri, all_vert_uv, all_rest = [], [], []
    all_vcolor, all_valpha = [], []
    voffset = 0
    tex_cache = {}

    # Embedded-diffuse-texture decode, ported from aria_studio.py's
    # proven _decode_material_diffuse. CC3/CC4 exports (Maya, Nami,
    # 3ds Max CC models, etc.) ship their REAL skin/hair/clothing
    # bitmaps embedded directly inside the FBX -- any loose textures/
    # folder shipped alongside them is usually just secondary PBR maps
    # (ao/roughness/metallic/SSS/mask), which is why the old fallback
    # (_find_diffuse_texture's folder-name glob) found nothing for these
    # models and every vertex rendered at the flat default gray,
    # losing all color and surface detail.
    def _decode_material_diffuse(mat):
        name = mat.name
        if name in tex_cache:
            return tex_cache[name]
        img_arr = None
        try:
            dc = mat.fbx.diffuse_color
            if dc.has_value:
                tex = dc.texture
                if tex is not None:
                    from PIL import Image
                    content = bytes(tex.content)
                    if content:
                        im = Image.open(io.BytesIO(content)).convert("RGBA")
                        img_arr = np.array(im, dtype=np.uint8)
                    else:
                        for cand in (tex.filename, tex.relative_filename,
                                     tex.absolute_filename):
                            if cand and os.path.isfile(cand):
                                im = Image.open(cand).convert("RGBA")
                                img_arr = np.array(im, dtype=np.uint8)
                                break
        except Exception as e:
            print("[Anim] texture decode failed for material '%s': %s"
                  % (name, e))
            img_arr = None
        tex_cache[name] = img_arr
        return img_arr

    for mi in range(len(scene.meshes)):
        mesh = scene.meshes[mi]
        n_verts = len(mesh.vertices)
        if n_verts == 0:
            continue
        pos_idx = np.array(list(mesh.vertex_position.indices), dtype=np.int64)
        faces = []
        for fi in range(mesh.num_faces):
            fc = mesh.faces[fi]
            o, n = fc.index_begin, fc.num_indices
            for k in range(1, n - 1):
                faces.append((o, o + k, o + k + 1))
        if faces:
            tri = pos_idx[np.array(faces, dtype=np.int64)].astype(np.int64)
            all_tri.append(tri + voffset)

        # per-vertex UVs (first corner wins)
        vert_uv = np.zeros((n_verts, 2), np.float32)
        has_uv = mesh.vertex_uv.exists
        if has_uv:
            uv_vals = np.array(mesh.vertex_uv.values,
                               dtype=np.float32).reshape(-1, 2).copy(order="C")
            uv_idx  = np.array(list(mesh.vertex_uv.indices), dtype=np.int64)
            seen = np.zeros(n_verts, bool)
            for c in range(len(pos_idx)):
                v = pos_idx[c]
                if not seen[v]:
                    vert_uv[v] = uv_vals[uv_idx[c]]
                    seen[v] = True
        all_vert_uv.append(vert_uv)

        # rest-pose vertices (for orientation detection)
        rest = np.array(mesh.vertices,
                        dtype=np.float32).reshape(-1, 3).copy(order="C")
        all_rest.append(rest)

        # Per-material embedded-diffuse images for THIS mesh part, in
        # mesh-local material order (matches mesh.face_material indices).
        # Direct iteration only -- storing mesh.materials in a list and
        # indexing afterward is a confirmed silent native crash in this
        # ufbx binding (see aria_studio.py's _load_fbx_via_ufbx_impl).
        mat_images = []
        for mat in mesh.materials:
            mat_images.append(_decode_material_diffuse(mat))

        vcolor = np.full((n_verts, 3), 200.0, dtype=np.float32)
        valpha = np.ones(n_verts, dtype=np.float32)
        if has_uv and any(im is not None for im in mat_images):
            vcolor_set = np.zeros(n_verts, dtype=bool)
            try:
                face_mat = mesh.face_material
                for fi in range(mesh.num_faces):
                    fmi = face_mat[fi] if fi < len(face_mat) else 0
                    img = mat_images[fmi] if 0 <= fmi < len(mat_images) else None
                    if img is None:
                        continue
                    h, w = img.shape[0], img.shape[1]
                    has_alpha = img.shape[2] > 3
                    fc = mesh.faces[fi]
                    o, n = fc.index_begin, fc.num_indices
                    for k in range(n):
                        corner = o + k
                        v = pos_idx[corner]
                        if vcolor_set[v]:
                            continue
                        uv = uv_vals[uv_idx[corner]]
                        u, vv_ = float(uv[0]), float(uv[1])
                        px = int(u * w) % w
                        py = int((1.0 - vv_) * h) % h
                        px_data = img[py, px]
                        vcolor[v] = px_data[:3].astype(np.float32)
                        if has_alpha:
                            valpha[v] = float(px_data[3]) / 255.0
                        vcolor_set[v] = True
            except Exception as e:
                print("[Anim] UV color sampling failed for a mesh part: %s" % e)
        all_vcolor.append(vcolor)
        all_valpha.append(valpha)

        voffset += n_verts

    tri     = (np.concatenate(all_tri, axis=0).astype(np.int32)
               if all_tri else np.zeros((0, 3), np.int32))
    vert_uv     = np.concatenate(all_vert_uv, axis=0)
    rest        = np.concatenate(all_rest, axis=0)
    vert_colors = np.concatenate(all_vcolor, axis=0) if all_vcolor \
                  else np.zeros((0, 3), np.float32)
    vert_alpha  = np.concatenate(all_valpha, axis=0) if all_valpha \
                  else np.zeros((0,), np.float32)
    has_baked_colors = any(im is not None for im in tex_cache.values())

    np.savez(out, tri=tri, vert_uv=vert_uv, rest=rest,
             vert_colors=vert_colors, vert_alpha=vert_alpha,
             has_baked_colors=np.array(has_baked_colors))
    print("OK")
    os._exit(0)

if mode == "poses":
    times = json.loads(sys.argv[4])
    anim_index = int(sys.argv[5]) if len(sys.argv) > 5 else 0
    anim = scene.anim_stacks[anim_index].anim
    out_arrays = {}
    for i, t in enumerate(times):
        posed = ufbx.evaluate_scene(scene, anim, float(t),
                                     evaluate_skinning=True)
        parts = []
        for mi in range(len(posed.meshes)):
            pm = posed.meshes[mi]
            if len(pm.vertices) == 0:
                continue
            arr = np.array(pm.skinned_position.values,
                           dtype=np.float32).reshape(-1, 3).copy(order="C")
            parts.append(arr)
        combined = (np.concatenate(parts, axis=0) if parts
                    else np.zeros((0, 3), np.float32))
        out_arrays[f"f{i}"] = combined
        posed = None      # free each clone — poses-only mode is GC-safe
    np.savez(out, n=len(times), times=np.array(times, np.float32),
             **out_arrays)
    print("OK")
    os._exit(0)
'''


def _run_baker(mode: str, fbx: str, out: str, extra: list = None,
               timeout: int = 300) -> bool:
    """Run one isolated baker operation. Returns True on success."""
    helper = os.path.join(CACHE_DIR, "_baker.py")
    try:
        with open(helper, "w", encoding="utf-8") as f:
            f.write(_BAKER_SRC)
        cmd = [sys.executable, "-u", helper, mode, fbx, out] + (extra or [])
        r = subprocess.run(cmd, capture_output=True, text=True,
                            timeout=timeout)
        ok = "OK" in (r.stdout or "") and os.path.exists(out)
        if not ok:
            print(f"[AnimBake] {mode} failed: {(r.stderr or '')[-300:]}")
        return ok
    except Exception as e:
        print(f"[AnimBake] {mode} error: {e}")
        return False


# ══════════════════════════════════════════════════════════════════════════════
# ANIMATED MODEL
# ══════════════════════════════════════════════════════════════════════════════
class AnimatedModel:
    """A rigged FBX model with baked animation frames, ready to render.

    Usage:
        am = AnimatedModel(os.path.join(_ARIA_ROOT, 'modules', 'assets', 'models', 'sophia.fbx'))
        am.bake(fps=15, seconds=6)        # once — cached afterwards
        verts = am.frame(i)               # posed verts for frame i
        am.tri, am.vert_colors            # static topology + texture colors
    """

    def __init__(self, fbx_path: str):
        self.fbx        = fbx_path
        self.name       = os.path.splitext(os.path.basename(fbx_path))[0]
        self.sig        = _file_sig(fbx_path)
        self.tri        = None
        self.vert_uv    = None
        self.vert_colors= None
        self.vert_alpha = None       # per-vertex 0..1 alpha, baked alongside colors
        self.rest       = None       # bind-pose verts (static fallback)
        self.frames     = []         # list of (N,3) float32 posed verts
        self.times      = []
        self.clips      = []
        self._zup       = False
        self._centre    = None
        self._scale     = None

    # ── info ────────────────────────────────────────────────────────────────
    def load_info(self) -> dict:
        out = os.path.join(CACHE_DIR, f"{self.sig}_info.json")
        if not os.path.exists(out):
            if not _run_baker("info", self.fbx, out):
                return {}
        try:
            with open(out) as f:
                info = json.load(f)
            self.clips = info.get("clips", [])
            return info
        except Exception:
            return {}

    # ── topology + texture ──────────────────────────────────────────────────
    def load_topology(self) -> bool:
        # "_topo2" (not "_topo"): the cache schema gained baked embedded-
        # texture colors (vert_colors/vert_alpha/has_baked_colors) — bump
        # the filename so pre-existing caches from before that fix don't
        # get loaded as if they already contain those keys.
        out = os.path.join(CACHE_DIR, f"{self.sig}_topo2.npz")
        if not os.path.exists(out):
            if not _run_baker("topo", self.fbx, out):
                return False
        d = np.load(out)
        self.tri     = d["tri"]
        self.vert_uv = d["vert_uv"]
        rest         = d["rest"]
        self.rest    = rest          # bind-pose verts — used for static FBX
        # Z-up detection: if Z extent dwarfs Y extent, it's a Z-up export
        ext = rest.max(0) - rest.min(0)
        self._zup = bool(ext[2] > ext[1] * 1.5)

        # Prefer colors baked from the FBX's OWN embedded diffuse texture
        # (decoded in-process by the baker, same logic proven correct in
        # aria_studio.py). CC3/CC4 exports (Maya, Nami, 3ds Max CC
        # models...) embed their real skin/hair/clothing bitmaps directly
        # in the FBX — any loose textures/ folder shipped alongside is
        # usually just secondary PBR maps with no recognizable "diffuse"
        # filename, which is what made the old folder-glob fallback find
        # nothing and render everything at the flat default gray.
        if "has_baked_colors" in d.files and bool(d["has_baked_colors"]):
            self.vert_colors = d["vert_colors"]
            self.vert_alpha  = d["vert_alpha"]
            print("[Anim] texture baked from embedded FBX bitmap")
        else:
            self._bake_colors()
        return True

    def _bake_colors(self):
        """Sample the model's diffuse texture at vertex UVs.

        Fallback path only — used when the topo baker found no embedded
        diffuse texture in the FBX itself (load_topology() tries that
        first). Loads as RGBA (not RGB) and keeps the alpha channel as
        ``self.vert_alpha`` (0..1 per vertex). Hair/fur/foliage on
        stylized characters is commonly built from flat cards with an
        alpha-cutout strand texture; dropping alpha here made every
        such card render fully opaque, which is what was producing the
        spiky/blob look on hair-heavy models instead of soft strands.
        """
        tex_path = self._find_diffuse_texture()
        if not tex_path or self.vert_uv is None:
            self.vert_colors = None
            self.vert_alpha  = None
            return
        try:
            from PIL import Image
            tex = np.array(Image.open(tex_path).convert("RGBA"))
            th, tw = tex.shape[:2]
            uu = np.clip((self.vert_uv[:, 0] % 1.0) * (tw - 1),
                          0, tw - 1).astype(np.int32)
            vv = np.clip(((1.0 - self.vert_uv[:, 1]) % 1.0) * (th - 1),
                          0, th - 1).astype(np.int32)
            sampled = tex[vv, uu].astype(np.float32)
            self.vert_colors = sampled[:, :3]
            self.vert_alpha  = sampled[:, 3] / 255.0
            print(f"[Anim] texture baked: {os.path.basename(tex_path)}")
        except Exception as e:
            print(f"[Anim] texture bake failed: {e}")
            self.vert_colors = None
            self.vert_alpha  = None

    def get_diffuse_texture_path(self) -> str | None:
        """Public accessor — the diffuse texture file (if any) found next
        to this FBX, for callers (like the Model Viewer's Skin Patch
        bridge) that need the raw texture image + self.vert_uv rather
        than the already-baked per-vertex self.vert_colors."""
        return self._find_diffuse_texture()

    def _find_diffuse_texture(self) -> str | None:
        """Look for a diffuse texture near the FBX (tex/ subfolder etc.)."""
        root = os.path.dirname(self.fbx)
        candidates = []
        for folder in (root, os.path.join(root, "tex"),
                       os.path.join(root, "textures")):
            if not os.path.isdir(folder):
                continue
            for fn in os.listdir(folder):
                lo = fn.lower()
                if lo.endswith((".jpg", ".jpeg", ".png")) and any(
                        k in lo for k in ("dif", "diffuse", "albedo",
                                           "basecolor", "base_color", "col")):
                    candidates.append(os.path.join(folder, fn))
        if candidates:
            # biggest file = most detailed
            return max(candidates, key=os.path.getsize)
        return None

    # ── animation frames ─────────────────────────────────────────────────────
    def bake(self, fps: int = 15, seconds: float = None,
             clip_index: int = 0) -> bool:
        """Bake posed vertex frames for a clip. Cached per model+clip+fps."""
        if not self.clips:
            self.load_info()
        if not self.clips:
            return False
        clip  = self.clips[min(clip_index, len(self.clips) - 1)]
        start = clip["start"]
        end   = clip["end"]
        if seconds is not None:
            end = min(end, start + seconds)
        n      = max(2, int((end - start) * fps))
        times  = [start + (end - start) * i / (n - 1) for i in range(n)]

        cache = os.path.join(
            CACHE_DIR, f"{self.sig}_c{clip_index}_f{fps}_n{n}.npz")
        if not os.path.exists(cache):
            print(f"[Anim] baking {n} frames of '{clip['name']}'…")
            if not self._bake_poses_chunked(times, clip_index, cache):
                return False
        d = np.load(cache)
        n_baked = int(d["n"])
        # Orientation: detect from the first BAKED frame (the rest pose can
        # differ from animated poses — e.g. Renderpeople exports).
        f0  = d["f0"]
        ext = f0.max(0) - f0.min(0)
        self._zup = bool(ext[2] > ext[1] * 1.5)
        self.frames = []
        for i in range(n_baked):
            fr = d[f"f{i}"]
            if self._zup:
                fr = np.stack([fr[:, 0], fr[:, 2], -fr[:, 1]], axis=1)
            self.frames.append(fr.astype(np.float32))
        self.times = list(d["times"])

        # global normalisation across ALL frames (stable framing, no popping)
        allv = np.concatenate(self.frames, axis=0)
        self._centre = (allv.max(0) + allv.min(0)) * 0.5
        self._scale  = float(np.linalg.norm(allv - self._centre,
                                             axis=1).max())
        print(f"[Anim] {len(self.frames)} frames ready "
              f"({'Z-up corrected' if self._zup else 'Y-up'})")
        return True

    def _bake_poses_chunked(self, times: list, clip_index: int,
                             final_cache: str,
                             chunk: int = 1, retries: int = 4) -> bool:
        """Bake poses in small subprocess chunks with retries.

        The ufbx python bindings segfault non-deterministically; one
        frame per isolated process with retries makes baking ~100%%
        reliable. Slow-ish (~1s/frame) but it happens ONCE per
        model+clip and is cached forever after.
        """
        all_arrays: dict = {}
        n_total = len(times)
        for c0 in range(0, n_total, chunk):
            sub = times[c0:c0 + chunk]
            part = os.path.join(CACHE_DIR,
                                 f"{self.sig}_part_{c0}.npz")
            ok = False
            for attempt in range(retries):
                if _run_baker("poses", self.fbx, part,
                               extra=[json.dumps(sub), str(clip_index)],
                               timeout=300):
                    ok = True
                    break
                pass  # silent retry — flaky ufbx GC
            if not ok:
                print(f"[Anim] chunk {c0} failed after {retries} attempts")
                return False
            d = np.load(part)
            for i in range(int(d["n"])):
                all_arrays[f"f{c0 + i}"] = d[f"f{i}"]
            try:
                os.remove(part)
            except OSError:
                pass
            if (c0 // chunk) % 10 == 0:
                print(f"[Anim]   {min(c0 + chunk, n_total)}/{n_total} frames")
        np.savez(final_cache, n=n_total,
                 times=np.array(times, np.float32), **all_arrays)
        return True

    def frame(self, i: int) -> np.ndarray:
        """Posed + normalised verts for frame i (loops)."""
        fr = self.frames[i % len(self.frames)]
        v  = (fr - self._centre) / self._scale * 2.05
        return v.astype(np.float32)

    def n_frames(self) -> int:
        return len(self.frames)


# ══════════════════════════════════════════════════════════════════════════════
# HIGH-LEVEL API
# ══════════════════════════════════════════════════════════════════════════════

# Directories ufbx/trimesh would happily try (and fail) to read into — never
# real model content, just packaging noise. Skipped during the walk below.
_SKIP_DIR_NAMES = {"__MACOSX", "textures", "Textures"}


def _walk_models(exts: tuple[str, ...]) -> list[dict]:
    """Recursively scan MODELS_DIR for files matching exts.

    A previous version only did os.listdir(MODELS_DIR) — a single,
    non-recursive level. That silently hid every model dropped inside its
    own subfolder, which is the NORMAL way models arrive (Mixamo/Sketchfab/
    DAZ exports almost always come as 'CharacterName/character.fbx' plus a
    textures/ subfolder, not as a single loose file). A user could drop
    'Maya/maya.fbx' into assets/models, see it load fine via the Model
    Viewer's own "Open file..." dialog (which browses anywhere), and still
    have every chat-driven command ('make maya walk', 'show maya') resolve
    to a completely different model — because the chat path's lookup never
    even saw the file. os.walk fixes that: every file at any depth under
    assets/models is now discoverable the same way.

    'file' in the returned dict is the path RELATIVE to MODELS_DIR (e.g.
    'Maya/maya.fbx'), used both for display (so the dropdown/list shows
    which folder a model came from when names collide) and as the stem
    source for prompt-matching.
    """
    out = []
    if not os.path.isdir(MODELS_DIR):
        return out
    for root, dirs, files in os.walk(MODELS_DIR):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIR_NAMES]
        for fn in sorted(files):
            if fn.lower().endswith(exts):
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, MODELS_DIR).replace(os.sep, "/")
                out.append({"file": rel,
                             "path": full,
                             "size_mb": os.path.getsize(full) / 1048576})
    out.sort(key=lambda d: d["file"].lower())
    return out


def list_animated_models() -> list[dict]:
    """All FBX files anywhere under assets/models (any subfolder depth)."""
    return _walk_models((".fbx",))


def _stem_words(rel_path: str) -> set[str]:
    """Word-set used for prompt matching — pulled from BOTH the filename
    stem and every parent folder name in the relative path, so a model
    whose real identity lives in its folder (e.g. 'Eve cute/model.fbx')
    is still matched by name, not just by its (often generic) filename."""
    parts = re.split(r"[\\/]", rel_path)
    parts[-1] = os.path.splitext(parts[-1])[0]
    words = set()
    for part in parts:
        words |= set(w for w in re.split(r"[\W_]+", part.lower())
                      if len(w) > 2)
    return words


_EXT_NAME_RE = re.compile(
    r"([a-z0-9_\-. ]+?\.(?:fbx|obj|glb|gltf|ply|stl))\b", re.IGNORECASE)


def _exact_filename_match(prompt: str, models: list[dict]) -> str | None:
    """If the prompt explicitly names a file WITH an extension (e.g.
    'body_female.obj'), prefer an exact basename match over the fuzzy
    word-overlap scoring below.

    Without this, 'body_female.obj' and 'body_female.fbx' produce the
    IDENTICAL stem-word set {'body','female'} (the extension is stripped
    before scoring), so on a tie the word-overlap matcher just returns
    whichever file _walk_models() happened to sort first — which is
    alphabetical, so '.fbx' silently wins over '.obj' even when the user
    (or the dropdown) named the '.obj' file specifically. That caused a
    real crash: selecting 'body_female.obj' resolved to 'body_female.fbx'
    and ARIA tried to load a totally different file. Same stem-collision
    risk exists for 'Juliette', 'Nami OP 4.0', 'character', and any other
    name that exists under multiple extensions.
    """
    m = _EXT_NAME_RE.search(prompt.lower())
    if not m:
        return None
    named = m.group(1).strip()
    for model in models:
        if os.path.basename(model["file"]).lower() == named:
            return model["path"]
    return None


def find_model_for_prompt(prompt: str) -> str | None:
    """Match prompt words against FBX files anywhere under assets/models."""
    models = list_animated_models()
    exact = _exact_filename_match(prompt, models)
    if exact:
        return exact
    pl = set(w for w in re.split(r"[\W_]+", prompt.lower()) if len(w) > 2)
    best, score = None, 0
    for m in models:
        s = len(pl & _stem_words(m["file"]))
        if s > score:
            best, score = m["path"], s
    return best if score > 0 else None


# Every model format the Model Viewer / static-orbit renderer can load.
# Kept as one constant so this list never drifts out of sync with
# aria_model_viewer.py's own dropdown filter.
ALL_MODEL_EXTS = (".fbx", ".obj", ".glb", ".gltf", ".ply", ".stl")


def list_all_models() -> list[dict]:
    """Every model file (any supported format) anywhere under assets/models
    — unlike list_animated_models(), not restricted to FBX, and (like it)
    not restricted to the top level either. Used for requests that aren't
    rig/animation-specific (e.g. 'show <model>', 360° turntables), so a
    freshly-generated OBJ/GLB mesh — or one buried in its own subfolder —
    is just as discoverable as a loose top-level FBX."""
    return _walk_models(ALL_MODEL_EXTS)


def find_any_model_for_prompt(prompt: str) -> str | None:
    """Same word-overlap matching as find_model_for_prompt, but scanned
    against ALL supported formats, not just FBX. This is what fixed a real
    bug: 'show photo3d_nami_single' was resolving to 'Nami OP 4.0.fbx'
    because find_model_for_prompt only ever considered FBX files, so a
    newly-generated OBJ mesh was invisible to it regardless of how exact
    the name match would have been."""
    models = list_all_models()
    exact = _exact_filename_match(prompt, models)
    if exact:
        return exact
    pl = set(w for w in re.split(r"[\W_]+", prompt.lower()) if len(w) > 2)
    best, score = None, 0
    for m in models:
        s = len(pl & _stem_words(m["file"]))
        if s > score:
            best, score = m["path"], s
    return best if score > 0 else None


def render_animation_video(fbx_path: str, out_path: str = None,
                            fps: int = 15, seconds: float = 6,
                            size=(960, 540), camera_y: float = math.pi,
                            orbit: bool = False,
                            clip_index: int = 0,
                            progress_cb=None) -> str:
    """Render a rigged FBX performing its animation to MP4.

    camera_y defaults to pi (face the camera — most rigs face -Z).
    orbit=True adds a slow 360° camera orbit on top of the animation.
    Returns the MP4 path or '' on failure.
    """
    import imageio.v2 as imageio
    from aria_studio import _numpy_render_frame

    if not ufbx_available():
        print("[Anim] ufbx not installed: py -3 -m pip install ufbx")
        return ""

    am = AnimatedModel(fbx_path)
    am.load_info()
    if not am.load_topology():
        return ""
    if not am.bake(fps=fps, seconds=seconds, clip_index=clip_index):
        return ""

    if out_path is None:
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        ts   = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = os.path.join(OUTPUT_DIR,
                                 f"video_{ts}_{am.name[:24]}_anim.mp4")

    W, H = size
    n    = am.n_frames()
    writer = imageio.get_writer(out_path, fps=fps, codec="libx264",
                                 quality=8, macro_block_size=None)
    try:
        for i in range(n):
            cam = camera_y + (2 * math.pi * i / n if orbit else 0.0)
            fr = _numpy_render_frame(
                am.frame(i), am.tri, W, H,
                angle_y=cam, angle_x=0.04,
                color_rgb=(185, 150, 125), bg_rgb=(7, 9, 20),
                vert_colors=am.vert_colors, vert_alpha=am.vert_alpha)
            writer.append_data(fr)
            if progress_cb and i % 5 == 0:
                progress_cb(i / n)
    finally:
        writer.close()
    print(f"[Anim] video saved: {out_path}")
    return out_path if os.path.exists(out_path) else ""


def get_animated_model(fbx_path: str, fps: int = 12,
                        seconds: float = 6) -> AnimatedModel | None:
    """Fully-loaded AnimatedModel for the live viewer (baked + textured)."""
    if not ufbx_available():
        return None
    am = AnimatedModel(fbx_path)
    am.load_info()
    if not am.load_topology():
        return None
    if not am.bake(fps=fps, seconds=seconds):
        return None
    return am


def get_static_model(fbx_path: str) -> AnimatedModel | None:
    """Topology + texture only, no animation — for FBX files with no
    clips (static props/scans) or a rig ufbx can't evaluate. Goes
    through the same ufbx baker as get_animated_model, just skips the
    pose-baking step, so it works even when trimesh has no FBX reader
    at all. Returns an AnimatedModel with .rest/.tri/.vert_colors set
    and an empty .frames list — callers should render .rest directly
    rather than calling .frame(i)."""
    if not ufbx_available():
        return None
    am = AnimatedModel(fbx_path)
    am.load_info()
    if not am.load_topology() or am.rest is None:
        return None
    return am
