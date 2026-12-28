"""
ARIA Studio
===========
The capability module ARIA auto-loads from its modules folder. ARIA imports:

    from aria_studio import ImageGenerator, VideoCreator, ReportGenerator

and instantiates them as self.imggen / self.vidcreate / self.reports.
The interfaces below match exactly how ARIADesktop calls them:

    self.imggen.generate(prompt)            -> image file path (or None)
    self.vidcreate.generate(prompt)         -> mp4 file path  (or None)
    self.reports.word(title, content_dict)  -> .docx path
    self.reports.powerpoint(title, slides)  -> .pptx path
    self.reports.pdf(title, content_dict)   -> .pdf path

All outputs are written to ./studio_output (created on demand) and the path
is returned so ARIA can display / open the result.
"""

import os
import re
import math
import datetime
import urllib.parse
import urllib.request

# GPU rasteriser (optional) — falls back to the numpy software rasteriser
# in _numpy_render_frame if unavailable or if it errors at runtime.
try:
    import moderngl
    MODERNGL_OK = True
except ImportError:
    MODERNGL_OK = False

OUTPUT_DIR = os.path.join(os.getcwd(), "studio_output")


def _ensure_dir(d=None):
    d = d or OUTPUT_DIR
    os.makedirs(d, exist_ok=True)
    return d


def _stamp():
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")


# ════════════════════════════════════════════════════════════════════════════
#  IMAGE
# ════════════════════════════════════════════════════════════════════════════
class ImageGenerator:
    """Generate an image from a text prompt.

    Tries the free Pollinations endpoint for a real AI image (needs internet,
    no API key). Falls back to a clean local placeholder card if offline or on
    any error, so it never crashes the caller.
    """

    def __init__(self, vault=None, output_dir=None):
        self.vault = vault
        self.output_dir = output_dir or OUTPUT_DIR

    def generate(self, prompt: str) -> str:
        _ensure_dir(self.output_dir)
        path = os.path.join(self.output_dir, f"image_{_stamp()}.jpg")
        data = self._fetch_online(prompt)
        if data:
            try:
                with open(path, "wb") as f:
                    f.write(data)
                return path
            except Exception:
                pass
        return self._placeholder(prompt, path)

    def _fetch_online(self, prompt: str, timeout: int = 30):
        try:
            enc = urllib.parse.quote(prompt[:300])
            url = f"https://image.pollinations.ai/prompt/{enc}?width=768&height=768&nologo=true"
            req = urllib.request.Request(url, headers={"User-Agent": "ARIA/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if data and len(data) > 1024:
                return data
        except Exception:
            return None
        return None

    def _placeholder(self, prompt: str, path: str) -> str:
        from PIL import Image, ImageDraw, ImageFont

        w, h = 768, 768
        img = Image.new("RGB", (w, h))
        px = img.load()
        for y in range(h):
            t = y / h
            r = int(20 + 40 * t)
            g = int(24 + 70 * t)
            b = int(48 + 120 * t)
            for x in range(w):
                px[x, y] = (r, g, b)
        d = ImageDraw.Draw(img)
        font, small = _load_fonts(34, 20)
        d.text((40, 40), "ARIA · placeholder image", font=small, fill=(120, 200, 255))
        y = 320
        for line in _wrap(prompt, 32)[:8]:
            d.text((40, y), line, font=font, fill=(235, 240, 255))
            y += 46
        img.save(path, format="JPEG", quality=90)
        return path


# ════════════════════════════════════════════════════════════════════════════
#  3-D RENDERING HELPERS  (numpy software rasteriser — zero extra deps)
# ════════════════════════════════════════════════════════════════════════════

# Keywords that bypass the gradient path and trigger the 3-D renderer
_3D_KEYWORDS = (
    "3d", "3-d", "three d", "danc", "walk", "run", "jump",
    "animat", "character", "figure", "human", "person",
    "avatar", "female", "male", "sphere", "cube", "torus",
    "spin", "rotat", "render", "3d model",
)

_COLOR_PALETTE = {
    "red":    (220, 60,  60),  "green":  (60,  200, 80),
    "blue":   (60,  120, 230), "cyan":   (0,   213, 255),
    "purple": (189, 147, 249), "orange": (255, 184, 108),
    "white":  (230, 230, 230), "gold":   (230, 180, 40),
    "pink":   (255, 110, 170), "yellow": (255, 220, 60),
}


def _is_3d_request(prompt: str) -> bool:
    pl = prompt.lower()
    return any(kw in pl for kw in _3D_KEYWORDS)


def _extract_motion(prompt: str) -> str:
    pl = prompt.lower()
    if "run" in pl:  return "run"
    if "walk" in pl: return "walk"
    return "dance"


def _extract_color_rgb(prompt: str) -> tuple:
    pl = prompt.lower()
    for k, v in _COLOR_PALETTE.items():
        if k in pl:
            return v
    return (180, 140, 100)   # warm skin-tone default for humanoid


def _sphere_mesh_vf(subdivisions: int = 1):
    """Icosphere centred at origin, unit radius. Returns (verts, faces)."""
    import numpy as np
    t = (1.0 + math.sqrt(5.0)) / 2.0
    v = np.array([
        [-1, t, 0], [1, t, 0], [-1, -t, 0], [1, -t, 0],
        [0, -1, t], [0,  1, t], [0, -1, -t], [0,  1, -t],
        [t,  0,-1], [t,  0, 1], [-t, 0, -1], [-t, 0,  1],
    ], dtype=np.float32)
    v /= np.linalg.norm(v[0])
    f = np.array([
        [0,11,5],[0,5,1],[0,1,7],[0,7,10],[0,10,11],
        [1,5,9],[5,11,4],[11,10,2],[10,7,6],[7,1,8],
        [3,9,4],[3,4,2],[3,2,6],[3,6,8],[3,8,9],
        [4,9,5],[2,4,11],[6,2,10],[8,6,7],[9,8,1],
    ], dtype=np.int32)
    for _ in range(subdivisions):
        nv = list(v); nf = []; mid = {}
        def _m(a, b, _nv=nv, _mid=mid):
            k = (min(a, b), max(a, b))
            if k not in _mid:
                m = (np.array(_nv[a]) + np.array(_nv[b])) / 2.0
                m /= np.linalg.norm(m)
                _mid[k] = len(_nv); _nv.append(m)
            return _mid[k]
        for tri in f:
            a, b, c = int(tri[0]), int(tri[1]), int(tri[2])
            ab, bc, ca = _m(a, b), _m(b, c), _m(c, a)
            nf += [[a,ab,ca],[b,bc,ab],[c,ca,bc],[ab,bc,ca]]
        v = np.array(nv, dtype=np.float32)
        f = np.array(nf,  dtype=np.int32)
    return v, f


def _cylinder_segment(p1, p2, r: float = 0.07, n_sides: int = 8):
    """Cylinder mesh from 3-D point p1 to p2 with radius r.
    Returns (verts float32, faces int32).
    """
    import numpy as np
    p1 = np.asarray(p1, dtype=np.float32)
    p2 = np.asarray(p2, dtype=np.float32)
    axis = p2 - p1
    length = float(np.linalg.norm(axis))
    if length < 1e-6:
        return (np.zeros((0, 3), dtype=np.float32),
                np.zeros((0, 3), dtype=np.int32))
    axis_n = axis / length
    up = np.array([0., 1., 0.], dtype=np.float32)
    if abs(float(np.dot(axis_n, up))) > 0.9:
        up = np.array([1., 0., 0.], dtype=np.float32)
    perp1 = np.cross(axis_n, up);  perp1 /= np.linalg.norm(perp1)
    perp2 = np.cross(axis_n, perp1)
    verts = []
    for i in range(n_sides):
        a   = 2.0 * math.pi * i / n_sides
        off = r * (math.cos(a) * perp1 + math.sin(a) * perp2)
        verts.append(p1 + off)   # bottom ring vertex
        verts.append(p2 + off)   # top ring vertex
    verts = np.array(verts, dtype=np.float32)
    faces = []
    for i in range(n_sides):
        b0 = i * 2;  b1 = ((i + 1) % n_sides) * 2
        faces.append([b0, b1,     b1 + 1])
        faces.append([b0, b1 + 1, b0 + 1])
    return verts, np.array(faces, dtype=np.int32)


def _humanoid_mesh_posed(phase: float, motion: str = "dance"):
    """Build a procedural humanoid skeleton posed at animation phase (0..2π).

    Returns (verts float32, faces int32) for the full figure.
    All body parts are cylinder segments + one icosphere head.
    """
    import numpy as np

    all_v, all_f, offset = [], [], 0

    def _merge(v, f):
        nonlocal offset
        if len(v) == 0:
            return
        all_v.append(v)
        all_f.append(f + offset)
        offset += len(v)

    def _rx(a):
        c, s = math.cos(a), math.sin(a)
        return np.array([[1,0,0],[0,c,-s],[0,s,c]], dtype=np.float32)

    si, co = math.sin(phase), math.cos(phase)
    m = motion.lower()

    # ── per-motion joint angles & body bob ───────────────────────────────
    if "run" in m:
        bob  = 0.18 * abs(si);  lean  = 0.25
        l_sh = 0.9  * si;       r_sh  = -0.9  * si
        l_hp = 1.0  * si;       r_hp  = -1.0  * si
        l_kn = 0.8  * max(0, -si);  r_kn = 0.8 * max(0,  si)
    elif "walk" in m:
        bob  = 0.07 * abs(si);  lean  = 0.05
        l_sh = 0.5  * si;       r_sh  = -0.5  * si
        l_hp = 0.6  * si;       r_hp  = -0.6  * si
        l_kn = 0.5  * max(0, -si);  r_kn = 0.5 * max(0,  si)
    else:   # dance (default for any humanoid / character request)
        bob  = 0.10 * abs(si);  lean  = 0.12 * si
        l_sh = 0.80 * si;       r_sh  = -0.60 * co
        l_hp = 0.50 * co;       r_hp  = -0.50 * co
        l_kn = 0.40 * max(0,  co);  r_kn = 0.40 * max(0, -co)

    # ── skeleton joint world positions ───────────────────────────────────
    # Root centred near world origin so figure sits in middle of frame
    ry   = -0.10 + bob
    sb   = np.array([0.,           ry,       0.], np.float32)   # spine base (hips)
    st   = np.array([0.10 * lean,  ry + 0.7, 0.], np.float32)   # spine top (chest)
    neck = st   + np.array([0., 0.12, 0.], np.float32)
    hd   = neck + np.array([0., 0.24, 0.], np.float32)           # head centre
    shl  = st   + np.array([-0.40,  0.05, 0.], np.float32)       # shoulder L
    shr  = st   + np.array([ 0.40,  0.05, 0.], np.float32)       # shoulder R
    hpl  = sb   + np.array([-0.18,  0.,   0.], np.float32)       # hip joint L
    hpr  = sb   + np.array([ 0.18,  0.,   0.], np.float32)       # hip joint R

    # ── arm FK (forward kinematics from shoulder) ─────────────────────────
    def _arm(sh, ang):
        el = sh + (_rx(ang)        @ np.array([0., -0.34, 0.], np.float32))
        ha = el + (_rx(ang * 0.5)  @ np.array([0., -0.32, 0.], np.float32))
        return el, ha

    # ── leg FK ────────────────────────────────────────────────────────────
    def _leg(hp, swing, bend):
        kn = hp + (_rx(swing)        @ np.array([0., -0.42, 0.], np.float32))
        an = kn + (_rx(swing + bend) @ np.array([0., -0.40, 0.], np.float32))
        return kn, an

    el_l, ha_l = _arm(shl, l_sh);  el_r, ha_r = _arm(shr, r_sh)
    kn_l, an_l = _leg(hpl, l_hp, l_kn);  kn_r, an_r = _leg(hpr, r_hp, r_kn)
    ft_l = an_l + np.array([0., -0.06,  0.12], np.float32)
    ft_r = an_r + np.array([0., -0.06,  0.12], np.float32)

    # ── assemble mesh from cylinder segments + head sphere ────────────────
    cyl = _cylinder_segment
    _merge(*cyl(sb,   st,   0.15))      # torso
    _merge(*cyl(neck, hd,   0.07))      # neck
    hv, hf = _sphere_mesh_vf(1)         # head (fast: 1 subdivision = 80 faces)
    _merge(hv * 0.22 + hd, hf)
    _merge(*cyl(shl,  shr,  0.05))      # shoulder cross-bar
    _merge(*cyl(shl,  el_l, 0.065))     # upper arm L
    _merge(*cyl(shr,  el_r, 0.065))     # upper arm R
    _merge(*cyl(el_l, ha_l, 0.050))     # lower arm L
    _merge(*cyl(el_r, ha_r, 0.050))     # lower arm R
    _merge(*cyl(hpl,  hpr,  0.08))      # hip cross-bar
    _merge(*cyl(hpl,  kn_l, 0.085))     # upper leg L
    _merge(*cyl(hpr,  kn_r, 0.085))     # upper leg R
    _merge(*cyl(kn_l, an_l, 0.065))     # lower leg L
    _merge(*cyl(kn_r, an_r, 0.065))     # lower leg R
    _merge(*cyl(an_l, ft_l, 0.055))     # foot L
    _merge(*cyl(an_r, ft_r, 0.055))     # foot R

    if not all_v:                        # safety fallback: plain cube
        v = np.array([[-1,-1,-1],[1,-1,-1],[1,1,-1],[-1,1,-1],
                      [-1,-1, 1],[1,-1, 1],[1,1, 1],[-1,1, 1]], np.float32)
        f = np.array([[0,1,2],[0,2,3],[4,5,6],[4,6,7],[0,1,5],[0,5,4],
                      [2,3,7],[2,7,6],[0,3,7],[0,7,4],[1,2,6],[1,6,5]], np.int32)
        return v, f

    return np.concatenate(all_v, 0), np.concatenate(all_f, 0)


def _decimate_mesh_for_render(verts, faces, vert_colors=None, max_faces=20000):
    """Collapse a high-poly mesh down to roughly `max_faces` triangles via
    grid-based vertex clustering (nearby vertices snapped to the same cell
    and averaged together), so ``_numpy_render_frame``'s pure-Python
    per-triangle loop stays fast.

    Without this, a multi-part body export with several hundred thousand
    triangles (e.g. body_female.fbx: ~399k faces) makes a single frame take
    minutes in that rasterizer, and a full text-to-motion clip with dozens
    of frames effectively hangs for hours. This is a preview renderer, not
    an exporter, so losing fine detail is an acceptable trade for "the
    motion actually finishes and plays."

    Returns (verts2, faces2, vert_colors2). Falls through unchanged (same
    arrays) if already under the budget.
    """
    import numpy as np
    n_faces = len(faces)
    if n_faces <= max_faces:
        return verts, faces, vert_colors

    # Multi-part exports (a merged body + hair-card + held-weapon mesh, for
    # example) routinely place TOPOLOGICALLY DISCONNECTED geometry right
    # next to each other in 3-D space (a sword blade resting against a hip,
    # a hair strand brushing a shoulder). Position-only grid clustering used
    # to ignore that and would average a sword vertex together with a hip
    # vertex just because they were spatially close, snapping disconnected
    # parts onto each other and visibly shattering the mesh into stray
    # shards/panels once posed. Tag every vertex with its connected
    # component (via face adjacency) first, and fold that into the grid key,
    # so clustering only ever merges vertices that were actually joined by
    # mesh topology — never across unrelated parts.
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    n_verts_total = len(verts)
    ei = np.concatenate([faces[:, 0], faces[:, 1], faces[:, 2]])
    ej = np.concatenate([faces[:, 1], faces[:, 2], faces[:, 0]])
    adj = coo_matrix((np.ones(len(ei), np.uint8), (ei, ej)),
                      shape=(n_verts_total, n_verts_total))
    n_comp, comp_id = connected_components(adj, directed=False)

    # Pick a grid cell size that should land us near max_faces triangles,
    # assuming triangle count scales with vertex-cluster count.
    target_verts = max(64, int(len(verts) * (max_faces / n_faces) ** 0.5 * 1.4))
    extent = verts.max(0) - verts.min(0)
    extent = np.where(extent < 1e-9, 1e-9, extent)
    volume = float(extent[0] * extent[1] * extent[2])
    cell = max((volume / max(target_verts, 1)) ** (1.0 / 3.0), 1e-6)

    grid = np.floor((verts - verts.min(0)) / cell).astype(np.int64)
    key = (grid[:, 0] * 73856093) ^ (grid[:, 1] * 19349663) ^ (grid[:, 2] * 83492791)
    key = key * np.int64(n_comp + 1) + comp_id.astype(np.int64)
    uniq, inverse = np.unique(key, return_inverse=True)
    n_new = len(uniq)

    sums = np.zeros((n_new, 3), np.float64)
    counts = np.zeros(n_new, np.float64)
    np.add.at(sums, inverse, verts.astype(np.float64))
    np.add.at(counts, inverse, 1.0)
    new_verts = (sums / counts[:, None]).astype(np.float32)

    new_colors = None
    if vert_colors is not None and len(vert_colors) == len(verts):
        vc = np.asarray(vert_colors, np.float64)
        csum = np.zeros((n_new, vc.shape[1]), np.float64)
        np.add.at(csum, inverse, vc)
        new_colors = (csum / counts[:, None]).astype(np.float32)

    new_faces_idx = inverse[faces]
    a, b, c = new_faces_idx[:, 0], new_faces_idx[:, 1], new_faces_idx[:, 2]
    keep = (a != b) & (b != c) & (a != c)
    new_faces = new_faces_idx[keep].astype(np.int32)

    print(f"[Render] decimated mesh for preview: {len(verts):,} verts/"
          f"{n_faces:,} faces -> {n_new:,} verts/{len(new_faces):,} faces")
    return new_verts, new_faces, new_colors


def _numpy_render_frame(verts, faces, W, H,
                        angle_y, angle_x,
                        color_rgb, bg_rgb,
                        vert_colors=None, zoom=1.0, pan=(0.0, 0.0),
                        vert_alpha=None):
    """Software z-buffer rasteriser v2 — lifelike output.

    Improvements over v1:
      • GOURAUD SHADING — per-vertex normals interpolated across each
        triangle via barycentric weights → smooth, rounded surfaces
        instead of flat facets.
      • PER-VERTEX COLORS — if ``vert_colors`` (N×3 uint8/float) is given
        (e.g. baked from a GLB's texture), colors are interpolated across
        triangles so real models keep their skin/cloth/material tones.
      • THREE-LIGHT RIG — warm key light, cool fill, rim light + ambient,
        the standard portrait setup, so figures look lit, not flat.
      • zoom / pan support for the interactive viewer.
      • ALPHA CUTOUT — if ``vert_alpha`` (N,) 0..1 is given (e.g. baked
        from a texture's alpha channel), pixels whose interpolated alpha
        falls below 0.5 are discarded instead of drawn. Hair/fur/foliage
        cards are typically a flat quad with a strand-shaped alpha mask;
        without this, the whole quad draws solid and any model built
        from such cards renders as an opaque spiky mess instead of soft
        hair.

    Returns an RGB numpy array (H × W × 3, uint8). numpy only — no GPU.
    """
    import numpy as np

    def _ry(a):
        c, s = math.cos(a), math.sin(a)
        return np.array([[c,0,s],[0,1,0],[-s,0,c]], np.float32)
    def _rx(a):
        c, s = math.cos(a), math.sin(a)
        return np.array([[1,0,0],[0,c,-s],[0,s,c]], np.float32)

    R = _ry(angle_y) @ _rx(angle_x)

    # ── per-vertex normals (area-weighted average of face normals) ──────────
    n_verts = len(verts)
    fnorm = np.cross(verts[faces[:,1]] - verts[faces[:,0]],
                     verts[faces[:,2]] - verts[faces[:,0]]).astype(np.float32)
    vnorm = np.zeros((n_verts, 3), np.float32)
    np.add.at(vnorm, faces[:,0], fnorm)
    np.add.at(vnorm, faces[:,1], fnorm)
    np.add.at(vnorm, faces[:,2], fnorm)
    lens = np.linalg.norm(vnorm, axis=1, keepdims=True)
    lens[lens < 1e-9] = 1.0
    vnorm /= lens

    # Rotate geometry + normals into camera space
    v  = (verts @ R.T).astype(np.float32)
    vn = (vnorm @ R.T).astype(np.float32)
    v[:, 0] += pan[0]
    v[:, 1] += pan[1]
    v[:, 2] += 3.2 / max(zoom, 0.05)

    fov = H / 1.4
    safe_z = np.where(np.abs(v[:, 2]) < 0.05, 0.05, v[:, 2])
    px = ((v[:, 0] / safe_z) * fov + W / 2).astype(np.float32)
    py = ((-v[:, 1] / safe_z) * fov + H / 2).astype(np.float32)

    # ── per-vertex lighting (3-light portrait rig, computed once) ──────────
    key  = np.array([ 0.45,  0.65, -0.62], np.float32); key  /= np.linalg.norm(key)
    fill = np.array([-0.70,  0.10, -0.40], np.float32); fill /= np.linalg.norm(fill)
    rim  = np.array([ 0.10,  0.30,  0.95], np.float32); rim  /= np.linalg.norm(rim)

    d_key  = np.clip(vn @ key,  0, 1)
    d_fill = np.clip(vn @ fill, 0, 1)
    d_rim  = np.clip(vn @ rim,  0, 1) ** 3          # tight rim highlight

    # warm key, cool fill, white rim, ambient floor
    lit_r = 0.16 + 0.78*d_key + 0.22*d_fill*0.9 + 0.35*d_rim
    lit_g = 0.16 + 0.74*d_key + 0.24*d_fill      + 0.35*d_rim
    lit_b = 0.18 + 0.66*d_key + 0.30*d_fill*1.1  + 0.40*d_rim
    vlight = np.stack([lit_r, lit_g, lit_b], axis=1).astype(np.float32)

    # ── per-vertex base colors ───────────────────────────────────────────────
    if vert_colors is not None and len(vert_colors) == n_verts:
        base = np.asarray(vert_colors, np.float32)[:, :3]
        if base.max() > 1.001:
            base = base / 255.0
    else:
        base = np.tile(np.array(color_rgb, np.float32) / 255.0, (n_verts, 1))

    vcol = np.clip(base * vlight, 0, 1.0)   # lit per-vertex color (0..1)

    has_alpha = vert_alpha is not None and len(vert_alpha) == n_verts
    if has_alpha:
        valpha = np.asarray(vert_alpha, np.float32)
        if valpha.max() > 1.001:
            valpha = valpha / 255.0

    zbuf  = np.full((H, W), np.inf, np.float32)
    frame = np.zeros((H, W, 3), np.uint8)
    frame[:, :] = bg_rgb

    # ── painter loop with barycentric Gouraud interpolation ────────────────
    cam_fwd = np.array([0, 0, 1], np.float32)
    face_vis = (fnorm @ R.T) @ cam_fwd            # back-face test per face
    order = np.argsort(-(v[faces[:,0],2] + v[faces[:,1],2] + v[faces[:,2],2]))

    for fi in order:
        if face_vis[fi] > 0:
            continue
        i0, i1, i2 = int(faces[fi,0]), int(faces[fi,1]), int(faces[fi,2])
        if v[i0,2] < 0.05 or v[i1,2] < 0.05 or v[i2,2] < 0.05:
            continue

        xs = np.array([px[i0], px[i1], px[i2]])
        ys = np.array([py[i0], py[i1], py[i2]])
        zs = np.array([v[i0,2], v[i1,2], v[i2,2]])

        x0 = max(0,   int(math.floor(xs.min())))
        x1 = min(W-1, int(math.ceil (xs.max())))
        y0 = max(0,   int(math.floor(ys.min())))
        y1 = min(H-1, int(math.ceil (ys.max())))
        if x0 > x1 or y0 > y1:
            continue
        if (x1-x0) > W or (y1-y0) > H:
            continue

        gx, gy = np.meshgrid(np.arange(x0, x1+1, dtype=np.float32),
                             np.arange(y0, y1+1, dtype=np.float32))

        denom = ((py[i1]-py[i2])*(px[i0]-px[i2])
               + (px[i2]-px[i1])*(py[i0]-py[i2]))
        if abs(denom) < 1e-6:
            continue
        inv = 1.0 / denom
        w0 = ((py[i1]-py[i2])*(gx-px[i2]) + (px[i2]-px[i1])*(gy-py[i2])) * inv
        w1 = ((py[i2]-py[i0])*(gx-px[i2]) + (px[i0]-px[i2])*(gy-py[i2])) * inv
        w2 = 1.0 - w0 - w1

        mask = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if has_alpha:
            a0, a1, a2 = valpha[i0], valpha[i1], valpha[i2]
            if (a0 + a1 + a2) < 0.015:        # whole face essentially transparent
                continue
            mask = mask & ((w0*a0 + w1*a1 + w2*a2) >= 0.5)
        if not mask.any():
            continue

        fz   = w0*zs[0] + w1*zs[1] + w2*zs[2]
        gyr  = gy[mask].astype(np.int32)
        gxr  = gx[mask].astype(np.int32)
        fzr  = fz[mask]
        dm   = fzr < zbuf[gyr, gxr]
        if not dm.any():
            continue
        gyw, gxw = gyr[dm], gxr[dm]
        w0w, w1w, w2w = w0[mask][dm], w1[mask][dm], w2[mask][dm]

        # Gouraud: interpolate the LIT vertex colors across the triangle
        c0, c1, c2 = vcol[i0], vcol[i1], vcol[i2]
        rr = (w0w*c0[0] + w1w*c1[0] + w2w*c2[0]) * 255.0
        gg = (w0w*c0[1] + w1w*c1[1] + w2w*c2[1]) * 255.0
        bb = (w0w*c0[2] + w1w*c1[2] + w2w*c2[2]) * 255.0

        zbuf [gyw, gxw]   = fzr[dm]
        frame[gyw, gxw,0] = np.clip(rr, 0, 255).astype(np.uint8)
        frame[gyw, gxw,1] = np.clip(gg, 0, 255).astype(np.uint8)
        frame[gyw, gxw,2] = np.clip(bb, 0, 255).astype(np.uint8)

    return frame


class _ModernGLFrameRenderer:
    """GPU-accelerated drop-in replacement for the per-frame rasterisation
    loop in ``_numpy_render_frame``.

    Design goal: pixel-consistency, not just "a GPU render". The lighting /
    coloring math below is a deliberate line-for-line copy of the CPU
    version's formulas (3-light portrait rig, Gouraud per-vertex color,
    alpha cutout) computed here with numpy exactly as before. Only the
    expensive part — transform, triangle fill, z-test, per-pixel color
    interpolation — is handed to the GPU, since that per-face Python loop
    is what actually makes numpy slow across dozens of video frames.

    One instance is created once per video (context creation is ~tens of
    ms — too slow to pay per-frame) and reused across all frames of that
    video via ``render_frame()``. Buffers are re-uploaded every call since
    vertex positions/poses change frame-to-frame (e.g. humanoid animation).
    """

    _VERT_SHADER = """
        #version 330
        in vec3 in_pos;      // x,y in NDC [-1,1], z = mapped depth [-1,1]
        in vec3 in_color;    // lit color, 0..1
        in float in_alpha;   // 0..1
        out vec3 v_color;
        out float v_alpha;
        void main() {
            gl_Position = vec4(in_pos, 1.0);
            v_color = in_color;
            v_alpha = in_alpha;
        }
    """

    _FRAG_SHADER = """
        #version 330
        in vec3 v_color;
        in float v_alpha;
        out vec4 f_color;
        void main() {
            if (v_alpha < 0.5) discard;
            f_color = vec4(v_color, 1.0);
        }
    """

    def __init__(self):
        if not MODERNGL_OK:
            raise RuntimeError("moderngl not installed")
        self.ctx = moderngl.create_standalone_context()
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.prog = self.ctx.program(vertex_shader=self._VERT_SHADER,
                                      fragment_shader=self._FRAG_SHADER)
        self._size = None
        self.fbo = None

    def _ensure_fbo(self, W, H):
        if self._size == (W, H) and self.fbo is not None:
            return
        if self.fbo is not None:
            self.fbo.release()
        self.fbo = self.ctx.framebuffer(
            color_attachments=[self.ctx.texture((W, H), 4)],
            depth_attachment=self.ctx.depth_renderbuffer((W, H)))
        self._size = (W, H)

    def render_frame(self, verts, faces, W, H,
                      angle_y, angle_x, color_rgb, bg_rgb,
                      vert_colors=None, zoom=1.0, pan=(0.0, 0.0),
                      vert_alpha=None):
        """Same signature/contract as ``_numpy_render_frame``: returns an
        RGB uint8 (H, W, 3) numpy array."""
        import numpy as np

        def _ry(a):
            c, s = math.cos(a), math.sin(a)
            return np.array([[c,0,s],[0,1,0],[-s,0,c]], np.float32)
        def _rx(a):
            c, s = math.cos(a), math.sin(a)
            return np.array([[1,0,0],[0,c,-s],[0,s,c]], np.float32)

        R = _ry(angle_y) @ _rx(angle_x)
        n_verts = len(verts)

        # ── per-vertex normals — identical to _numpy_render_frame ──────────
        fnorm = np.cross(verts[faces[:,1]] - verts[faces[:,0]],
                         verts[faces[:,2]] - verts[faces[:,0]]).astype(np.float32)
        vnorm = np.zeros((n_verts, 3), np.float32)
        np.add.at(vnorm, faces[:,0], fnorm)
        np.add.at(vnorm, faces[:,1], fnorm)
        np.add.at(vnorm, faces[:,2], fnorm)
        lens = np.linalg.norm(vnorm, axis=1, keepdims=True)
        lens[lens < 1e-9] = 1.0
        vnorm /= lens

        v  = (verts @ R.T).astype(np.float32)
        vn = (vnorm @ R.T).astype(np.float32)
        v[:, 0] += pan[0]
        v[:, 1] += pan[1]
        v[:, 2] += 3.2 / max(zoom, 0.05)

        fov = H / 1.4
        safe_z = np.where(np.abs(v[:, 2]) < 0.05, 0.05, v[:, 2])
        px = ((v[:, 0] / safe_z) * fov + W / 2).astype(np.float32)
        py = ((-v[:, 1] / safe_z) * fov + H / 2).astype(np.float32)

        # ── identical 3-light portrait rig ──────────────────────────────────
        key  = np.array([ 0.45,  0.65, -0.62], np.float32); key  /= np.linalg.norm(key)
        fill = np.array([-0.70,  0.10, -0.40], np.float32); fill /= np.linalg.norm(fill)
        rim  = np.array([ 0.10,  0.30,  0.95], np.float32); rim  /= np.linalg.norm(rim)

        d_key  = np.clip(vn @ key,  0, 1)
        d_fill = np.clip(vn @ fill, 0, 1)
        d_rim  = np.clip(vn @ rim,  0, 1) ** 3

        lit_r = 0.16 + 0.78*d_key + 0.22*d_fill*0.9 + 0.35*d_rim
        lit_g = 0.16 + 0.74*d_key + 0.24*d_fill      + 0.35*d_rim
        lit_b = 0.18 + 0.66*d_key + 0.30*d_fill*1.1  + 0.40*d_rim
        vlight = np.stack([lit_r, lit_g, lit_b], axis=1).astype(np.float32)

        if vert_colors is not None and len(vert_colors) == n_verts:
            base = np.asarray(vert_colors, np.float32)[:, :3]
            if base.max() > 1.001:
                base = base / 255.0
        else:
            base = np.tile(np.array(color_rgb, np.float32) / 255.0, (n_verts, 1))

        vcol = np.clip(base * vlight, 0, 1.0)

        has_alpha = vert_alpha is not None and len(vert_alpha) == n_verts
        if has_alpha:
            valpha = np.asarray(vert_alpha, np.float32)
            if valpha.max() > 1.001:
                valpha = valpha / 255.0
        else:
            valpha = np.ones(n_verts, np.float32)

        # ── drop triangles that are behind the near plane (no clip support) ─
        near_ok = v[:, 2] >= 0.05
        tri_ok = near_ok[faces[:,0]] & near_ok[faces[:,1]] & near_ok[faces[:,2]]
        draw_faces = faces[tri_ok].astype(np.int32)
        if len(draw_faces) == 0:
            frame = np.zeros((H, W, 3), np.uint8)
            frame[:, :] = bg_rgb
            return frame

        # ── screen px,py -> GL NDC; camera z -> monotonic depth for z-test ──
        ndc_x = (px / W) * 2.0 - 1.0
        ndc_y = 1.0 - (py / H) * 2.0
        near, far = 0.05, 100.0
        z_clamped = np.clip(v[:, 2], near, far)
        ndc_z = ((z_clamped - near) / (far - near)) * 2.0 - 1.0

        pos_buf = np.stack([ndc_x, ndc_y, ndc_z], axis=1).astype(np.float32)
        vertex_data = np.hstack([pos_buf, vcol, valpha[:, None]]).astype(np.float32)

        self._ensure_fbo(W, H)
        self.fbo.use()
        self.ctx.viewport = (0, 0, W, H)
        br, bgc, bb2 = [c / 255.0 for c in bg_rgb]
        self.ctx.clear(br, bgc, bb2, 1.0)

        vbo = self.ctx.buffer(vertex_data.tobytes())
        ibo = self.ctx.buffer(draw_faces.tobytes())
        vao = self.ctx.vertex_array(
            self.prog, [(vbo, "3f 3f 1f", "in_pos", "in_color", "in_alpha")], ibo)
        vao.render(moderngl.TRIANGLES)
        vao.release(); vbo.release(); ibo.release()

        raw = self.fbo.color_attachments[0].read()
        frame = np.frombuffer(raw, dtype=np.uint8).reshape(H, W, 4)[::-1, :, :3]
        return np.ascontiguousarray(frame)

    def release(self):
        try:
            if self.fbo is not None:
                self.fbo.release()
            self.ctx.release()
        except Exception:
            pass


def _numpy_render_splats(pos, color, opacity, scale, rot, W, H,
                          angle_y, angle_x, bg_rgb,
                          zoom=1.0, pan=(0.0, 0.0),
                          n_batches=12, max_splats=None, kernel_n=7):
    """Software rasteriser for a Gaussian-splat point cloud.

    Each splat is a real oriented 3-D Gaussian (from scale + rot), not a
    flat dot: we project its 3-D covariance into screen space (the same
    Jacobian-based approximation real splat renderers use), eigendecompose
    it to get the on-screen ellipse's axes, and stamp a small ring-shaped
    kernel of samples per splat scaled/rotated to match that ellipse —
    so limbs/edges keep their soft, correctly-oriented blob shape instead
    of looking like a flat circle.

    Splats are depth-sorted and processed in back-to-front batches that
    are alpha-composited over the frame in order, approximating proper
    per-pixel alpha blending without an unvectorisable per-splat loop.

    max_splats: if set and the cloud is denser than this, randomly
    downsample for speed (use a small value for fast interactive
    drag-preview, None/large for a final still or video frame).

    Returns an RGB numpy array (H × W × 3, uint8).
    """
    import numpy as np

    N = len(pos)
    if max_splats and N > max_splats:
        idx = np.random.choice(N, max_splats, replace=False)
        pos, color, opacity, scale, rot = (pos[idx], color[idx],
                                            opacity[idx], scale[idx], rot[idx])
        N = max_splats

    def _ry(a):
        c, s = math.cos(a), math.sin(a)
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], np.float32)
    def _rx(a):
        c, s = math.cos(a), math.sin(a)
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], np.float32)
    R = _ry(angle_y) @ _rx(angle_x)

    Rq  = _quat_to_rotmat(rot)                              # (N,3,3) world orient
    s2  = (scale ** 2).astype(np.float32)                   # (N,3)
    cov_world = np.einsum('nij,nj,nkj->nik', Rq, s2, Rq)     # (N,3,3)

    v = (pos @ R.T).astype(np.float32)
    v[:, 0] += pan[0]; v[:, 1] += pan[1]; v[:, 2] += 3.2 / max(zoom, 0.05)

    fov = H / 1.4
    safe_z = np.where(np.abs(v[:, 2]) < 0.05, 0.05, v[:, 2])
    px = (v[:, 0] / safe_z) * fov + W / 2
    py = (-v[:, 1] / safe_z) * fov + H / 2

    cov_cam = np.einsum('ij,njk,lk->nil', R, cov_world, R)   # rotate into camera space

    z = safe_z
    Jx = np.stack([fov / z, np.zeros_like(z), -fov * v[:, 0] / (z * z)], axis=1)
    Jy = np.stack([np.zeros_like(z), -fov / z, fov * v[:, 1] / (z * z)], axis=1)
    J  = np.stack([Jx, Jy], axis=1)                          # (N,2,3) projection jacobian
    tmp   = np.einsum('nij,nkj->nik', cov_cam, J)             # cov_cam @ J^T  (N,3,2)
    cov2d = np.einsum('nij,njk->nik', J, tmp)                 # J @ tmp        (N,2,2)
    cov2d = 0.5 * (cov2d + cov2d.transpose(0, 2, 1))          # enforce symmetry

    eigval, eigvec = np.linalg.eigh(cov2d)                    # batched, ascending
    eigval = np.clip(eigval, 1e-10, None)
    sig = np.sqrt(eigval)                                     # (N,2) px std-dev per axis

    order      = np.argsort(-v[:, 2])                         # back→front (painter's algo)
    batch_idx  = np.array_split(order, max(1, n_batches))

    frame = np.empty((H, W, 3), np.float32)
    frame[:, :] = bg_rgb

    ang = np.linspace(0, 2 * math.pi, kernel_n, endpoint=False)
    ku = np.concatenate([[0.0], 1.4 * np.cos(ang), 0.7 * np.cos(ang)])
    kv = np.concatenate([[0.0], 1.4 * np.sin(ang), 0.7 * np.sin(ang)])
    kw = np.exp(-0.5 * (ku ** 2 + kv ** 2))
    kw /= kw.sum()
    M = len(ku)

    for bidx in batch_idx:
        if len(bidx) == 0:
            continue
        bpx, bpy   = px[bidx], py[bidx]
        bsig       = sig[bidx]
        bvec       = eigvec[bidx]
        bcol, bop  = color[bidx], opacity[bidx]
        e1, e2     = bvec[:, :, 0], bvec[:, :, 1]
        s1, s2_    = bsig[:, 0], bsig[:, 1]

        bat_color = np.zeros((H, W, 3), np.float32)
        bat_alpha = np.zeros((H, W), np.float32)

        for m in range(M):
            offx = ku[m] * s1 * e1[:, 0] + kv[m] * s2_ * e2[:, 0]
            offy = ku[m] * s1 * e1[:, 1] + kv[m] * s2_ * e2[:, 1]
            gx = np.round(bpx + offx).astype(np.int32)
            gy = np.round(bpy + offy).astype(np.int32)
            valid = (gx >= 0) & (gx < W) & (gy >= 0) & (gy < H)
            if not valid.any():
                continue
            gxv, gyv = gx[valid], gy[valid]
            w = kw[m] * bop[valid]
            c = bcol[valid]
            np.add.at(bat_alpha, (gyv, gxv), w)
            np.add.at(bat_color, (gyv, gxv, slice(None)), c * w[:, None])

        nz = bat_alpha > 1e-6
        avg_color = np.zeros_like(bat_color)
        avg_color[nz] = bat_color[nz] / bat_alpha[nz][:, None]
        a = np.clip(bat_alpha, 0, 1)[..., None]
        frame = frame * (1 - a) + (avg_color * 255.0) * a

    return np.clip(frame, 0, 255).astype(np.uint8)


# ════════════════════════════════════════════════════════════════════════════
#  MODEL DOWNLOADER  (Sketchfab CC0 → trimesh loader → numpy render)
# ════════════════════════════════════════════════════════════════════════════

# Default model store — lives alongside ARIA on the user's machine
_MODELS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "assets", "models")

# CC0 reference models hosted directly on GitHub (no auth needed)
_FALLBACK_MODELS = [
    {
        "keywords": ("human", "person", "danc", "walk", "run",
                     "character", "figure", "female", "male", "avatar"),
        "url":  ("https://raw.githubusercontent.com/KhronosGroup/"
                 "glTF-Sample-Models/master/2.0/CesiumMan/"
                 "glTF-Binary/CesiumMan.glb"),
        "file": "CesiumMan.glb",
        "desc": "CesiumMan — CC0 animated walking figure",
    },
    {
        "keywords": ("robot", "mech", "android", "brainstem"),
        "url":  ("https://raw.githubusercontent.com/KhronosGroup/"
                 "glTF-Sample-Models/master/2.0/BrainStem/"
                 "glTF-Binary/BrainStem.glb"),
        "file": "BrainStem.glb",
        "desc": "BrainStem — CC0 animated robot arm",
    },
    {
        "keywords": ("fox", "animal", "creature"),
        "url":  ("https://raw.githubusercontent.com/KhronosGroup/"
                 "glTF-Sample-Models/master/2.0/Fox/"
                 "glTF-Binary/Fox.glb"),
        "file": "Fox.glb",
        "desc": "Fox — CC0 animated fox",
    },
]


class ModelDownloader:
    """Download CC0 3-D models and cache them locally.

    Priority order:
      1. Already-cached file in assets/models/
      2. Sketchfab API (if 'sketchfab_api_key' is stored in ARIA's Vault)
      3. Known CC0 GitHub-hosted GLB fallbacks (no auth needed)

    Usage:
        dl = ModelDownloader(vault=self.vault)
        path = dl.get_model("dancing female character")
        # path → "…/assets/models/SomeModel.glb"  or  None
    """

    SKETCHFAB_SEARCH   = "https://api.sketchfab.com/v3/models"
    SKETCHFAB_DOWNLOAD = "https://api.sketchfab.com/v3/models/{uid}/download"

    def __init__(self, vault=None, models_dir: str = None):
        self.vault      = vault
        self.models_dir = models_dir or _MODELS_DIR
        os.makedirs(self.models_dir, exist_ok=True)

    def get_model(self, query: str, timeout: int = 30) -> str | None:
        """Return a local path to the best matching CC0 model, or None."""
        # ── 1. Sketchfab API ─────────────────────────────────────────────
        api_key = self._vault_key("sketchfab_api_key")
        if api_key:
            path = self._sketchfab(query, api_key, timeout)
            if path:
                return path

        # ── 2. Known CC0 GitHub fallbacks ────────────────────────────────
        pl = query.lower()
        for entry in _FALLBACK_MODELS:
            if any(kw in pl for kw in entry["keywords"]):
                path = self._direct_download(entry["url"],
                                             entry["file"], timeout)
                if path:
                    print(f"[ModelDL] Using fallback: {entry['desc']}")
                    return path

        # ── generic human fallback ────────────────────────────────────────
        path = self._direct_download(
            _FALLBACK_MODELS[0]["url"],
            _FALLBACK_MODELS[0]["file"], timeout)
        return path   # None if download fails

    # ── Sketchfab ────────────────────────────────────────────────────────
    def _sketchfab(self, query: str, api_key: str,
                   timeout: int) -> str | None:
        """Search Sketchfab for a CC0 downloadable model and grab the GLB."""
        try:
            import requests, zipfile, io

            headers = {"Authorization": f"Token {api_key}"}

            # Search
            resp = requests.get(
                self.SKETCHFAB_SEARCH,
                params={"q": query, "license": "cc0",
                        "downloadable": "true", "count": 1,
                        "sort_by": "-likeCount"},
                headers=headers, timeout=timeout)
            resp.raise_for_status()
            results = resp.json().get("results", [])
            if not results:
                return None

            uid  = results[0]["uid"]
            name = re.sub(r"[^a-z0-9_]", "_",
                          results[0].get("name", uid).lower())[:40]
            cached = os.path.join(self.models_dir, f"sf_{name}.glb")
            if os.path.exists(cached):
                print(f"[ModelDL] Cache hit: {cached}")
                return cached

            # Get download link
            dl_resp = requests.get(
                self.SKETCHFAB_DOWNLOAD.format(uid=uid),
                headers=headers, timeout=timeout)
            dl_resp.raise_for_status()
            dl_data = dl_resp.json()

            # Prefer GLB → GLTF → OBJ
            for fmt in ("glb", "gltf", "obj"):
                url = dl_data.get(fmt, {}).get("url")
                if not url:
                    continue
                ext = ".glb" if fmt in ("glb", "gltf") else ".obj"
                print(f"[ModelDL] Downloading Sketchfab model ({fmt}): {url[:60]}…")
                raw = requests.get(url, timeout=120).content
                # Sketchfab wraps models in a ZIP
                if raw[:2] == b"PK":
                    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                        for name_z in zf.namelist():
                            if name_z.lower().endswith((".glb", ".gltf", ".obj")):
                                raw = zf.read(name_z)
                                ext = os.path.splitext(name_z)[1]
                                break
                out = os.path.join(self.models_dir, f"sf_{name}{ext}")
                with open(out, "wb") as f:
                    f.write(raw)
                print(f"[ModelDL] Saved: {out}  ({len(raw)//1024} KB)")
                return out

        except Exception as e:
            print(f"[ModelDL] Sketchfab error: {e}")
        return None

    # ── direct URL ───────────────────────────────────────────────────────
    def _direct_download(self, url: str, filename: str,
                          timeout: int) -> str | None:
        """Download a file from a direct URL (with local cache)."""
        cached = os.path.join(self.models_dir, filename)
        if os.path.exists(cached) and os.path.getsize(cached) > 1024:
            print(f"[ModelDL] Cache hit: {cached}")
            return cached
        try:
            print(f"[ModelDL] Downloading: {url}")
            req = urllib.request.Request(url,
                                         headers={"User-Agent": "ARIA/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            with open(cached, "wb") as f:
                f.write(data)
            print(f"[ModelDL] Saved: {cached}  ({len(data)//1024} KB)")
            return cached
        except Exception as e:
            print(f"[ModelDL] Download failed ({url[:50]}): {e}")
            if os.path.exists(cached):
                os.remove(cached)
            return None

    # ── vault helper ─────────────────────────────────────────────────────
    def _vault_key(self, key: str) -> str | None:
        try:
            if self.vault and getattr(self.vault, "unlocked", False):
                return self.vault.retrieve(key)
        except Exception:
            pass
        return None


def _read_ply_gaussian_splat(path: str):
    """Parse a binary-little-endian PLY exported by a Gaussian-Splatting
    pipeline (gaussian-splatting / nerfstudio / Polycam / Luma, etc.).

    These files store each "splat" as: position (x,y,z), a normal we
    ignore, a base color baked as a degree-0 spherical-harmonic term
    (f_dc_0..2), higher-order SH terms for view-dependent shimmer
    (f_rest_*, skipped here — subtle, large complexity jump for the
    visual gain), an opacity stored in logit space, a per-axis scale
    stored as a log, and a rotation quaternion (rot_0..3 = w,x,y,z).

    Returns a dict {pos, color, opacity, scale, rot} (all float32 numpy
    arrays) or None if this PLY doesn't have the splat-specific fields
    (i.e. it's an ordinary point cloud or mesh — caller should fall back
    to the regular trimesh path).
    """
    import numpy as np

    with open(path, "rb") as f:
        header_lines = []
        while True:
            line = f.readline()
            if not line:
                return None
            header_lines.append(line)
            if line.strip() == b"end_header":
                break
        data_start = f.tell()
    header_text = b"".join(header_lines).decode("ascii", errors="replace")

    _DTYPE_MAP = {"float": "f4", "float32": "f4", "double": "f8",
                  "uchar": "u1", "uint8": "u1", "int": "i4", "int32": "i4",
                  "short": "i2", "ushort": "u2"}
    fmt = None
    props = []
    n_vert = 0
    in_vertex = False
    for line in header_text.splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "format":
            fmt = parts[1]
        elif parts[0] == "element":
            in_vertex = (parts[1] == "vertex")
            if in_vertex:
                n_vert = int(parts[2])
        elif parts[0] == "property" and in_vertex:
            ptype, pname = parts[1], parts[2]
            props.append((pname, _DTYPE_MAP.get(ptype, "f4")))

    if fmt != "binary_little_endian" or n_vert == 0:
        return None

    names_present = {p[0] for p in props}
    required = ("x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity",
                "scale_0", "scale_1", "scale_2",
                "rot_0", "rot_1", "rot_2", "rot_3")
    if not all(n in names_present for n in required):
        return None     # ordinary point cloud / mesh PLY — not a splat file

    dt = np.dtype(props)
    with open(path, "rb") as f:
        f.seek(data_start)
        arr = np.fromfile(f, dtype=dt, count=n_vert)
    if len(arr) < n_vert:
        return None     # truncated/corrupt file

    pos = np.stack([arr["x"], arr["y"], arr["z"]], 1).astype(np.float32)
    SH_C0 = 0.28209479177387814          # 0th-order real spherical harmonic
    color = 0.5 + SH_C0 * np.stack(
        [arr["f_dc_0"], arr["f_dc_1"], arr["f_dc_2"]], 1).astype(np.float32)
    color = np.clip(color, 0, 1)
    opacity = 1.0 / (1.0 + np.exp(-arr["opacity"].astype(np.float32)))   # sigmoid
    scale = np.exp(np.stack(
        [arr["scale_0"], arr["scale_1"], arr["scale_2"]], 1).astype(np.float32))
    rot = np.stack(
        [arr["rot_0"], arr["rot_1"], arr["rot_2"], arr["rot_3"]], 1).astype(np.float32)
    rot /= np.clip(np.linalg.norm(rot, axis=1, keepdims=True), 1e-9, None)

    print(f"[ModelLoad] {os.path.basename(path)} — Gaussian splat, "
          f"{n_vert:,} splats")
    return dict(pos=pos, color=color, opacity=opacity, scale=scale, rot=rot)


def _quat_to_rotmat(q):
    """Batched unit-quaternion (N,4 = w,x,y,z) → rotation matrices (N,3,3)."""
    import numpy as np
    w, x, y, z = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    R = np.empty((len(q), 3, 3), np.float32)
    R[:, 0, 0] = 1 - 2*(y*y+z*z); R[:, 0, 1] = 2*(x*y-w*z);   R[:, 0, 2] = 2*(x*z+w*y)
    R[:, 1, 0] = 2*(x*y+w*z);     R[:, 1, 1] = 1 - 2*(x*x+z*z); R[:, 1, 2] = 2*(y*z-w*x)
    R[:, 2, 0] = 2*(x*z-w*y);     R[:, 2, 1] = 2*(y*z+w*x);   R[:, 2, 2] = 1 - 2*(x*x+y*y)
    return R


# Deliberately leak ufbx scene objects rather than ever let their native
# destructor run. Confirmed via isolated bisection (multiple rounds of
# diagnostics on a 9-part, 162k-vert asset): calling the destructor on an
# already-processed ufbx Scene crashes the process with zero exception/
# output, regardless of whether all dependent Python references (mesh,
# UV-view, face-material-view objects, etc.) were already cleared first.
# Keeping a permanent strong reference here prevents the destructor from
# ever firing. This leaks the underlying native memory for each FBX load,
# which is an accepted tradeoff versus a process crash for an interactive,
# occasional-load workflow.
_ufbx_scene_keepalive = []


def _fbx_subprocess_worker(path, conn):
    """Module-level entry point for _load_fbx_via_ufbx_isolated's child
    process. Must stay at module level (not nested) so multiprocessing's
    spawn start method on Windows can pickle/locate it by qualified name.
    """
    try:
        v, f, c = _load_fbx_via_ufbx(path)
        conn.send((v, f, c))
    except Exception as e:
        conn.send(("__error__", str(e)))
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _load_fbx_via_ufbx_isolated(path: str, timeout: float = 90.0):
    """Runs _load_fbx_via_ufbx in a separate process.

    Confirmed (Task #88, body_female.fbx): certain FBX files trigger a
    native, in-process crash inside the ufbx Python binding — no
    exception, no traceback, the entire ARIA process just dies. Every
    `except Exception` wrapped around the in-process call is powerless
    against that, because the process executing the except block is the
    one that gets killed. Running the loader in a child process means a
    native crash there only kills the child; this function detects that
    (non-zero/absent exit code) and returns (None, None, None) instead of
    propagating it, so the user gets a "couldn't load" status rather than
    ARIA closing entirely. Same return shape as _load_fbx_via_ufbx.
    """
    import multiprocessing as mp

    try:
        ctx = mp.get_context("spawn")
        parent_conn, child_conn = ctx.Pipe()
        proc = ctx.Process(target=_fbx_subprocess_worker,
                            args=(path, child_conn), daemon=True)
        proc.start()
    except Exception as e:
        print(f"[ModelLoad] Could not start isolated FBX worker: {e} — "
              f"falling back to in-process load (not crash-isolated).")
        return _load_fbx_via_ufbx(path)

    proc.join(timeout)
    if proc.is_alive():
        print(f"[ModelLoad] FBX worker timed out (>{timeout}s) loading "
              f"{os.path.basename(path)} — terminating.")
        proc.terminate()
        proc.join(3)
        return None, None, None

    if proc.exitcode != 0:
        print(f"[ModelLoad] FBX worker crashed (exit code {proc.exitcode}) "
              f"loading {os.path.basename(path)} — native ufbx crash, "
              f"isolated from the main ARIA process. Skipping this file.")
        return None, None, None

    try:
        if parent_conn.poll(2.0):
            result = parent_conn.recv()
            if (isinstance(result, tuple) and len(result) >= 2
                    and result[0] == "__error__"):
                print(f"[ModelLoad] FBX worker reported error: {result[1]}")
                return None, None, None
            return result
    except (EOFError, OSError) as e:
        print(f"[ModelLoad] FBX worker pipe error: {e}")
    return None, None, None


def _load_fbx_via_ufbx(path: str):
    """Fallback FBX loader used when trimesh can't read the file (this
    environment's trimesh build has no FBX importer at all — it raises
    'file_type fbx not supported' for every FBX, rigged or not). ufbx
    reads the raw mesh data directly.

    IMPORTANT — world transform per part: multi-part exports (a body +
    hair + held weapon + clothing merged into one FBX, for example) store
    each part's raw vertices in that part's OWN local coordinate space,
    and routinely use wildly different per-part scale/rotation/translation
    (confirmed on one model: per-part local scale ranged from ~1.6x to
    ~270x across parts). A previous version of this function concatenated
    mesh.vertices directly, skipping each part's node transform entirely
    on the theory that touching node.node_to_world would crash the
    process (a crash that was previously attributed to "evaluated"
    transform properties). That theory was re-tested directly: accessing
    node_to_world does NOT crash the process — the only segfault
    reproducible with this ufbx build happens during Python interpreter
    shutdown/scene-object finalization, unrelated to which properties were
    read, and it does not occur during normal use (loading inside a
    long-running app and returning the result is completely clean). Going
    without the transform, however, was a real and severe bug: it scattered
    every part into its own unrelated local frame, which is what produced
    the "shattered/exploded" renders. Apply each part's node_to_world
    (precomputed by ufbx at load time, not a live evaluation) before
    merging so every part lands in its correct, shared world position.

    Also triangulates every face via a simple fan (v0,v1,v2),(v0,v2,v3)...
    instead of dropping any face whose index count isn't already a
    multiple of 3 — the old code silently discarded whole parts (e.g.
    eyes/eyelashes/belt/shoes on one model) just because they were
    authored with quads.

    Vertex color / skin-tone sampling: CC4-exported FBX assets (e.g. the
    Maya/Nami models) do NOT ship their diffuse/albedo bitmaps as separate
    files on disk — diagnostics confirmed every "diffuse_color" material
    map resolves to a flat white constant (value_vec4 = 1,1,1,1, the CC4
    "texture is bound, ignore this constant" sentinel) and every texture's
    absolute_filename points at the original artist's now-nonexistent
    machine path. The real bitmap data (confirmed up to ~12.5MB per skin
    region) is embedded directly inside the FBX and is only reachable via
    ufbx.Texture.content. This function now decodes that embedded content
    per material (cached) and samples it per-vertex using the mesh's UV
    set + face_material index, producing a real (verts, faces, vert_colors)
    triple instead of always returning vert_colors=None.

    NATIVE-CRASH WARNING (confirmed via isolated diagnostics, do not
    "clean up" the access pattern below without re-testing): storing a
    mesh's `.materials` list in a variable and then indexing into it
    afterward (e.g. `mats = mesh.materials; mat0 = mats[0]; mat0.name`)
    reliably causes a silent native crash in this ufbx Python binding —
    no exception, zero output, process just dies. Iterating directly
    (`for mat in mesh.materials: ...mat.name...`) and using the loop
    variable immediately, in the same pass, is safe and was verified
    crash-free. Keep material access in that shape.

    Returns (verts, faces, vert_colors) or (None, None, None) on failure.

    GC WARNING (confirmed via isolated, multi-round diagnostic bisection on
    a 9-part, 162k-vert asset that crashed every time with zero exception/
    output): disabling gc for the duration of this load is necessary but
    re-enabling it afterward is itself fatal. With gc disabled, ufbx
    node-graph reference cycles from earlier mesh parts in the loop are
    never swept (only refcounting runs) and pile up as orphaned cyclic
    garbage; the moment `gc.enable()` (or any later collection) runs, the
    collector sweeps that pile and crashes the native binding. The fix
    proven crash-free end-to-end: disable gc here and never re-enable it
    for the rest of the process. This is a deliberate, permanent,
    process-wide tradeoff (some memory is never reclaimed by the cyclic
    collector) in exchange for a stable loader. Do not add a `gc.enable()`
    call anywhere in this path without re-testing against a large
    multi-part FBX (small single-part assets like Maya never triggered
    this, which is why it was easy to miss).
    """
    import io
    import gc
    import numpy as np
    import ufbx
    gc.disable()
    return _load_fbx_via_ufbx_impl(path, io, np, ufbx)


def _load_fbx_via_ufbx_impl(path, io, np, ufbx):
    scene = ufbx.load_file(path, load_external_files=False)
    all_verts, all_faces, all_colors = [], [], []
    offset = 0

    # Cache decoded diffuse images (numpy uint8 H,W,3) keyed by material
    # name so each ~12MB embedded bitmap is only decoded once even though
    # several mesh parts can share the same material.
    tex_cache = {}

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
                        # CC4-style exports (Maya, etc.): bitmap is
                        # embedded directly in the FBX.
                        im = Image.open(io.BytesIO(content)).convert("RGB")
                        img_arr = np.array(im, dtype=np.uint8)
                    else:
                        # Other exports (e.g. Nami): the FBX only stores a
                        # filename reference, no embedded bytes. ufbx still
                        # resolves `tex.filename` against the FBX's own
                        # folder, which — when the asset ships its bitmaps
                        # alongside it (confirmed for Nami's textures/
                        # folder) — points at a real local file even
                        # though `tex.absolute_filename` (the original
                        # artist's machine path) does not exist. Try the
                        # resolved local candidates in order.
                        for cand in (tex.filename, tex.relative_filename,
                                     tex.absolute_filename):
                            if cand and os.path.isfile(cand):
                                im = Image.open(cand).convert("RGB")
                                img_arr = np.array(im, dtype=np.uint8)
                                break
        except Exception as e:
            print(f"[ModelLoad] texture decode failed for material '{name}': {e}")
            img_arr = None
        tex_cache[name] = img_arr
        return img_arr

    for mesh in scene.meshes:
        v_local = np.array(mesh.vertices, dtype=np.float64).reshape(-1, 3)
        if len(v_local) == 0:
            continue

        node = mesh.instances[0] if mesh.instances else None
        if node is not None:
            m = node.node_to_world
            c0 = np.array([m.c0.x, m.c0.y, m.c0.z])
            c1 = np.array([m.c1.x, m.c1.y, m.c1.z])
            c2 = np.array([m.c2.x, m.c2.y, m.c2.z])
            c3 = np.array([m.c3.x, m.c3.y, m.c3.z])
            R = np.stack([c0, c1, c2], axis=1)
            v_world = v_local @ R.T + c3
        else:
            v_world = v_local

        idx = np.array(mesh.vertex_indices, dtype=np.int64)

        # Per-material diffuse images for THIS mesh part, in mesh-local
        # material order (matches the indices used by mesh.face_material).
        # Direct iteration only — see native-crash warning above.
        mat_images = []
        for mat in mesh.materials:
            mat_images.append(_decode_material_diffuse(mat))

        n_verts_local = len(v_world)
        vcolor = np.full((n_verts_local, 3), 200.0, dtype=np.float64)
        vcolor_set = np.zeros(n_verts_local, dtype=bool)

        has_uv = len(mesh.uv_sets) > 0 and mesh.uv_sets[0].vertex_uv.exists
        if has_uv and any(im is not None for im in mat_images):
            try:
                vuv = mesh.uv_sets[0].vertex_uv
                uv_vals = vuv.values
                uv_idxs = vuv.indices
                face_mat = mesh.face_material

                for face_i, face in enumerate(mesh.faces):
                    n = face.num_indices
                    if n < 3:
                        continue
                    mi = face_mat[face_i] if face_i < len(face_mat) else 0
                    img = mat_images[mi] if 0 <= mi < len(mat_images) else None
                    if img is None:
                        continue
                    h, w = img.shape[0], img.shape[1]
                    b = face.index_begin
                    for k in range(n):
                        corner = b + k
                        vidx = idx[corner]
                        if vcolor_set[vidx]:
                            continue
                        uv = list(uv_vals[uv_idxs[corner]])
                        u, v = float(uv[0]), float(uv[1])
                        px = int(u * w) % w
                        py = int((1.0 - v) * h) % h
                        vcolor[vidx] = img[py, px].astype(np.float64)
                        vcolor_set[vidx] = True
            except Exception as e:
                print(f"[ModelLoad] UV color sampling failed for a mesh part: {e}")

        tri_list = []
        for face in mesh.faces:
            n = face.num_indices
            if n < 3:
                continue
            b = face.index_begin
            v0 = idx[b]
            for k in range(1, n - 1):
                tri_list.append((v0, idx[b + k], idx[b + k + 1]))
        if not tri_list:
            continue
        f = np.array(tri_list, dtype=np.int64) + offset

        all_verts.append(v_world.astype(np.float32))
        all_faces.append(f)
        all_colors.append(vcolor.astype(np.float32))
        offset += len(v_world)
    if not all_verts:
        return None, None, None
    verts = np.concatenate(all_verts, axis=0)
    faces = np.concatenate(all_faces, axis=0).astype(np.int32)
    vert_colors = np.concatenate(all_colors, axis=0)
    n_textured = sum(1 for v in tex_cache.values() if v is not None)
    n_materials = len(tex_cache)
    print(f"[ModelLoad] ufbx fallback: {os.path.basename(path)}  "
          f"verts={len(verts)}  faces={len(faces)}  "
          f"({len(all_verts)} mesh parts merged)  "
          f"textured_materials={n_textured}/{n_materials}")

    # Explicit, dependency-ordered cleanup of every local that may wrap a
    # live ufbx native object, performed BEFORE returning rather than left
    # to implicit frame-teardown. Confirmed via isolated bisection that
    # letting CPython's normal frame-exit destroy these (in whatever order
    # it picks) crashes the process; doing it ourselves in this order (raw
    # buffer-view objects like vuv/uv_vals/uv_idxs/face_mat first, then the
    # mesh that owns their backing memory, then the scene last — and never
    # actually freeing the scene at all, see the keepalive append below)
    # does not crash. Each `del` is a literal statement wrapped in its own
    # try/except NameError — mutating the dict returned by locals() does
    # NOT delete CPython's real fast-locals slot, so that approach (tried
    # and rejected during diagnosis) cannot be used here. Not every mesh
    # part takes every branch (e.g. parts with no UV/material match never
    # bind vuv/uv_vals/uv_idxs/face_mat), hence NameError is expected and
    # harmless for some of these on some loads.
    try:
        del vuv
    except NameError:
        pass
    try:
        del uv_vals
    except NameError:
        pass
    try:
        del uv_idxs
    except NameError:
        pass
    try:
        del face_mat
    except NameError:
        pass
    try:
        del idx
    except NameError:
        pass
    try:
        del mat_images
    except NameError:
        pass
    try:
        del dc
    except NameError:
        pass
    try:
        del tex
    except NameError:
        pass
    try:
        del im
    except NameError:
        pass
    try:
        del content
    except NameError:
        pass
    try:
        del img_arr
    except NameError:
        pass
    try:
        del img
    except NameError:
        pass
    try:
        del face
    except NameError:
        pass
    try:
        del mat
    except NameError:
        pass
    try:
        del node
    except NameError:
        pass
    try:
        del m
    except NameError:
        pass
    try:
        del c0
    except NameError:
        pass
    try:
        del c1
    except NameError:
        pass
    try:
        del c2
    except NameError:
        pass
    try:
        del c3
    except NameError:
        pass
    try:
        del R
    except NameError:
        pass
    try:
        del v_local, v_world
    except NameError:
        pass
    try:
        del vcolor, vcolor_set
    except NameError:
        pass
    try:
        del tri_list, f
    except NameError:
        pass
    try:
        del all_verts, all_faces, all_colors
    except NameError:
        pass
    try:
        del tex_cache
    except NameError:
        pass
    try:
        del mesh
    except NameError:
        pass
    # Never let the scene's native destructor run (confirmed fatal even
    # after every dependent reference above is gone) — keep it alive
    # forever instead of deleting it.
    _ufbx_scene_keepalive.append(scene)
    del scene

    return verts, faces, vert_colors


# ── multi-format import prep ────────────────────────────────────────────────
# Kept in sync with the copy in D:\ARIA\aria_studio.py. trimesh (+ the ufbx
# fallback) reads .obj/.glb/.gltf/.ply/.stl/.fbx/.dae directly. The rest need
# help: .blend is converted via a headless Blender export, .mtl/.atlo are
# companion files that carry no geometry (redirect to the sibling mesh), and
# .c4d/.max are proprietary formats with no open reader.

_DIRECT_LOAD_EXTS = {".obj", ".glb", ".gltf", ".ply", ".stl", ".fbx",
                     ".dae", ".off", ".3mf", ".xaml"}
# Companion / host-app-only files that carry no directly-loadable geometry.
# For each, we first try a sibling exported mesh with the same stem; only
# if none exists do we fall back to guidance. .c4d/.max have no open reader
# (Cinema 4D / 3ds Max), but people usually keep an exported .fbx/.obj/.glb
# right next to them, so the sibling redirect quietly does the right thing.
_COMPANION_EXTS   = {".mtl", ".atlo"}
_PROPRIETARY_EXTS = {".c4d", ".max"}
_SIBLING_MESH_PREF = (".obj", ".glb", ".gltf", ".fbx", ".ply", ".stl")
_IMAGE_EXTS       = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
# extension → Blender importer kind for _fbx_to_glb. Only .fbx: trimesh
# has no FBX importer and ufbx crashes, so FBX must go through Blender.
# .dae is NOT here — Blender 5.1 removed bpy.ops.wm.collada_import, so DAE
# stays on the direct trimesh path (trimesh reads Collada via pycollada).
_BLENDER_IMPORT_KIND = {".fbx": "fbx"}


def _find_blender_exe():
    """Locate a headless-capable Blender executable. Handles classic
    installers (Program Files\\Blender Foundation\\<ver>\\blender.exe),
    Steam, and Microsoft Store installs (which expose an app-execution
    alias in %LOCALAPPDATA%\\Microsoft\\WindowsApps). Prefers blender.exe
    over blender-launcher.exe — the launcher spawns a detached GUI child
    and returns immediately, which breaks --background piping."""
    import shutil, glob
    w = shutil.which("blender")
    if w:
        return w
    wa = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WindowsApps")
    ordered = [
        r"C:\Program Files\Blender Foundation\*\blender.exe",
        r"C:\Program Files (x86)\Blender Foundation\*\blender.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Blender Foundation\*\blender.exe"),
        os.path.expandvars(r"%ProgramFiles%\Blender Foundation\*\blender.exe"),
        r"C:\Program Files\Steam\steamapps\common\Blender\blender.exe",
        r"D:\SteamLibrary\steamapps\common\Blender\blender.exe",
        os.path.join(wa, "blender.exe"),            # Store alias (preferred)
        os.path.join(wa, "blender-launcher.exe"),   # Store alias (fallback)
    ]
    for pat in ordered:
        if "*" in pat:
            hits = sorted(glob.glob(pat), reverse=True)  # newest version first
            if hits:
                return hits[0]
        elif os.path.exists(pat):
            return pat
    return None


_BLEND_EXPORT_SCRIPT = r'''
import bpy, time, traceback, mathutils
OUT = {out!r}
STATUS = {status!r}
BAKELOG = STATUS + ".bakelog.txt"
_bakelog_lines = []
def _bl(s):
    _bakelog_lines.append(str(s))

def _bake_material_colors(objs, max_res=2048, min_res=512, samples=6,
                          time_budget=480):
    # WHY THIS EXISTS (found 08/08/2026, pharah-bodyhack-401): Blender's own
    # glTF exporter can only translate a Principled BSDF wired DIRECTLY (or
    # through a couple of trivial nodes) to Base Color. Hand-authored
    # character shaders routinely use Mix Shader (blending several BSDFs),
    # Node Groups (a "Skin adjustment" group hid the ACTUAL diffuse texture
    # two levels deep here), RGB Curves and Hue/Sat nodes. The exporter
    # doesn't error on these — it silently exports something close to
    # black, so the model loads fine and renders as a dark silhouette with
    # no visible error anywhere. Every material in this file used at least
    # one of those constructs; this isn't a one-off bad material.
    #
    # The fix is the standard one for "flatten an arbitrary shader graph
    # into a texture a simple viewer can use": bake it. A Cycles DIFFUSE
    # bake restricted to pass_filter={{'COLOR'}} asks "what color does this
    # surface actually show", evaluated through the FULL node graph —
    # Mix Shader, Groups, Curves, everything — with no scene lighting
    # involved, so it is exactly a base-color texture. The target image is
    # created with alpha=True; Cycles bakes real opacity into that alpha
    # channel wherever a Transparent BSDF is mixed in (eyebrow/eyelash
    # cutout cards), which a plain color-only export would have dropped.
    scn = bpy.context.scene
    prev_engine = scn.render.engine
    prev_samples = getattr(scn.cycles, "samples", None)
    prev_denoise = getattr(scn.cycles, "use_denoising", None)
    scn.render.engine = "CYCLES"
    scn.cycles.samples = samples
    scn.cycles.use_denoising = False
    t0 = time.time()
    baked, skipped, timed_out = 0, 0, False
    done_mats = set()
    last_err = ""
    try:
        for obj in objs:
            if timed_out:
                break
            if obj.type != "MESH" or not obj.data.uv_layers:
                continue
            for slot_i, slot in enumerate(obj.material_slots):
                mat = slot.material
                if mat is None or not mat.use_nodes:
                    continue
                if mat.name in done_mats:
                    continue          # shared datablock, already flattened
                if time.time() - t0 > time_budget:
                    timed_out = True
                    break
                nt = mat.node_tree
                _bl("obj=%s slot=%d mat=%s verts=%d" % (
                    obj.name, slot_i, mat.name, len(obj.data.vertices)))
                try:
                    out_node = None
                    for n in nt.nodes:
                        if n.bl_idname == "ShaderNodeOutputMaterial" and n.is_active_output:
                            out_node = n
                            break
                    if out_node is None or not out_node.inputs["Surface"].is_linked:
                        _bl("  -> SKIP: no linked Surface output")
                        continue
                    res = min_res
                    for n in nt.nodes:
                        if n.bl_idname == "ShaderNodeTexImage" and n.image:
                            res = max(res, min(max(n.image.size[:]), max_res))
                    res = int(res)
                    had_transparency = any(
                        n.bl_idname == "ShaderNodeBsdfTransparent" for n in nt.nodes)

                    img = bpy.data.images.new(
                        name=("BAKE_" + mat.name)[:63], width=res, height=res,
                        alpha=had_transparency, float_buffer=False)
                    # Found 08/08/2026, first attempt: every bake "succeeded"
                    # (no exception, bpy.ops.object.bake returned) and still
                    # exported pure black (0,0,0) textures. Root cause: a
                    # freshly created bpy.data.images.new() defaults its
                    # colorspace to 'Non-Color' in recent Blender, but the
                    # values a COLOR-pass diffuse bake writes are sRGB-
                    # encoded albedo. Baking correct data into a buffer
                    # tagged as non-colour data, then having the glTF
                    # exporter re-encode it under that same wrong tag,
                    # crushes it to near/exactly zero. Must be set BEFORE
                    # the bake, not after — the operator reads it.
                    img.colorspace_settings.name = "sRGB"
                    bake_node = nt.nodes.new("ShaderNodeTexImage")
                    bake_node.image = img
                    bake_node.select = True
                    nt.nodes.active = bake_node

                    for o2 in list(bpy.context.selected_objects):
                        o2.select_set(False)
                    obj.select_set(True)
                    bpy.context.view_layer.objects.active = obj
                    obj.active_material_index = slot_i

                    _bl("  res=%d active_material_index=%d had_transparency=%s"
                        % (res, obj.active_material_index, had_transparency))
                    bake_result = bpy.ops.object.bake(
                        type="DIFFUSE", pass_filter={{"COLOR"}}, margin=4)
                    _bl("  bake_result=%r" % (bake_result,))
                    if "FINISHED" not in bake_result:
                        # The operator can decline (wrong context, no
                        # active image, poll() failure) WITHOUT raising —
                        # the first version of this code treated that as
                        # success because no exception was thrown, and
                        # shipped blank textures as if they were correct.
                        raise RuntimeError(
                            "bake operator returned %r, not FINISHED" % (bake_result,))

                    # Deselect this material's bake node the instant its own
                    # bake() call is done. Found 08/08/2026 via an isolated
                    # single-material repro: baking+exporting ONE material
                    # in isolation gave a perfect result (30% UV coverage,
                    # real skin tone, matching the in-Blender capture
                    # exactly), but the real multi-material loop produced a
                    # 100% black export for that SAME material, despite an
                    # identical bake+rewire. The one structural difference
                    # is that this object gets bake()'d again for its OTHER
                    # material slots afterwards -- and every earlier
                    # iteration leaves its bake_node selected+active in its
                    # OWN material's tree. Cycles bakes a multi-material
                    # object by writing into whichever image is the
                    # selected/active node in EACH material a face uses, in
                    # one pass -- so by the 2nd and 3rd bake() call on this
                    # object, 2-3 images are simultaneously "live" targets
                    # at once, and the earlier ones stop coming out right.
                    # Deselecting here keeps exactly one target live per
                    # call, matching the isolated repro that worked.
                    bake_node.select = False

                    # Cheap in-Blender sanity check on what was actually
                    # written, BEFORE trusting it. MUST sample across the
                    # WHOLE image, not a contiguous prefix — found live on
                    # 08/08/2026: a first version sampled only pixels[:4000]
                    # (under one row of a 2048x2048 image) and flagged
                    # BODY--eyebrows as blank purely because its painted
                    # detail sits elsewhere in the canvas; most of a small
                    # facial-feature card's UV space is legitimately unused/
                    # transparent, so an unrepresentative sample reads as
                    # "blank" even when the bake worked. A strided sample
                    # spread across the full flat buffer catches sparse
                    # content wherever it lands.
                    total = len(img.pixels)
                    stride = max(4, (total // 6000) // 4 * 4)  # stay on RGBA boundaries
                    px = list(img.pixels[0:total:stride])
                    peak = max(px) if px else 0.0
                    meanv = (sum(px) / len(px)) if px else 0.0
                    bright_frac = (sum(1 for v in px if v > 0.10) / len(px)) if px else 0.0
                    _bl("  post-bake sample: peak=%.4f mean=%.4f bright(>0.10)=%.1f%% "
                        "over %d/%d texels"
                        % (peak, meanv, bright_frac * 100, len(px), total))
                    # Debug artefact: dump the raw bake to disk so a mostly-
                    # black-with-one-bright-fleck image (which passes a
                    # peak-only check) can be told apart from a genuinely
                    # correct bake, by eye and by full-image stats, outside
                    # whatever the glTF export step does to it afterwards.
                    try:
                        dbgdir = STATUS + ".bakedebug"
                        import os as _os
                        _os.makedirs(dbgdir, exist_ok=True)
                        # NOTE: tried saving a img.copy() here instead of
                        # img directly, on the theory that touching img's
                        # own filepath/source would confuse the exporter.
                        # Found 08/08/2026: the .copy() came back BLANK
                        # (0% non-black) even though the source image's
                        # own pixels sampled correctly moments earlier --
                        # Image.copy() is not reliably carrying over a
                        # live Cycles bake result. Save img itself; the
                        # real black-export bug was proven (via the
                        # Surface-link trace) to be the dropped rewire
                        # link, not this.
                        img.filepath_raw = _os.path.join(
                            dbgdir, ("%02d_%s.png" % (slot_i, mat.name)).replace("/", "_"))
                        img.file_format = "PNG"
                        img.save()
                    except Exception as _se:
                        _bl("  (debug PNG save failed: %s)" % _se)
                    if peak < 0.004:                # ~1/255 in 0..1 float
                        raise RuntimeError(
                            "baked image is blank (peak sampled channel "
                            "value %.4f over %d/%d texels sampled) -- bake "
                            "ran but wrote nothing" % (peak, len(px), total))

                    # Replace the graph the exporter chokes on with a plain
                    # Principled BSDF fed only by the bake, for export only —
                    # this Blender instance is never saved back to the .blend.
                    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
                    nt.links.new(bake_node.outputs["Color"], bsdf.inputs["Base Color"])
                    # This is the link that actually makes the bake take
                    # effect. Found 08/08/2026: a later instrumentation
                    # edit accidentally dropped this line while
                    # restructuring the Alpha wiring below it, which left
                    # the ORIGINAL unsupported graph (Mix nodes, Node
                    # Groups, an SS texture as a Mix factor) still driving
                    # Surface -- the new BSDF and its correct bake sat in
                    # the tree completely disconnected and had zero effect
                    # on the export. Caught via a Surface-link trace
                    # dumped right before export, not by assumption.
                    nt.links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])
                    if had_transparency:
                        # Only wire Alpha -- and only ask the exporter to
                        # honour it -- for materials that actually need a
                        # cutout. Found 08/08/2026: linking Alpha
                        # unconditionally meant an opaque material (e.g.
                        # the main skin) still carried a mostly-empty
                        # alpha channel (0 outside its UV island, exactly
                        # like the RGB) into the exporter; that alpha
                        # channel is what turned the whole exported
                        # texture black even though the in-Blender bake
                        # itself was correct (confirmed by dumping the
                        # raw bake to PNG: real skin tone, 30% UV
                        # coverage, matching an ordinary character UV
                        # layout -- the export was the only broken step).
                        if "Alpha" in bsdf.inputs:
                            nt.links.new(bake_node.outputs["Alpha"], bsdf.inputs["Alpha"])
                        try:
                            mat.blend_method = "CLIP"
                            mat.alpha_threshold = 0.5
                        except Exception as _bme:
                            _bl("  blend_method=CLIP set FAILED: %s" % _bme)
                    else:
                        try:
                            mat.blend_method = "OPAQUE"
                        except Exception as _bme:
                            _bl("  blend_method=OPAQUE set FAILED: %s" % _bme)
                        try:
                            mat.shadow_method = "OPAQUE"
                        except Exception:
                            pass
                        try:
                            mat.surface_render_method = "DITHERED"
                        except Exception:
                            pass
                    # NOTE: previously called img.pack() here on the theory
                    # that an unambiguous packed data source would help the
                    # exporter. Found 08/08/2026: after adding pack(), the
                    # export trace showed the correct node wired
                    # correctly (Base Color <- BAKE_BODY, packed=True) yet
                    # the exported texture was STILL 100% black -- so
                    # pack() was not helping and is a suspect, not a fix.
                    # Left out; img.save() above already gives Blender a
                    # concrete, verified-correct file to fall back to.
                    done_mats.add(mat.name)
                    baked += 1
                    _bl("  -> BAKED OK: image=%s assigned to mat=%s "
                        "(obj=%s slot=%d) blend_method=%s"
                        % (img.name, mat.name, obj.name, slot_i, mat.blend_method))
                except Exception as _be:
                    skipped += 1
                    last_err = "%s: %s" % (mat.name, _be)
                    _bl("  -> SKIP/FAIL: %s: %s" % (mat.name, _be))
                    continue
    finally:
        scn.render.engine = prev_engine
        if prev_samples is not None:
            scn.cycles.samples = prev_samples
        if prev_denoise is not None:
            scn.cycles.use_denoising = prev_denoise
    return baked, skipped, timed_out, last_err

def _focus_on_model():
    # Export the CHARACTER, not the whole scene: keep the armature and every
    # mesh skinned or parented to it, then pull in loose parts (eyes, teeth)
    # that sit inside the character's cluster — and drop faraway props like
    # floor planes and scattered coins. Returns how many objects got picked
    # (0 => couldn't isolate anything, caller exports the whole scene).
    try:
        bpy.ops.object.select_all(action="DESELECT")
    except Exception:
        pass
    # Only ever consider objects actually visible right now. A character
    # asset library like this carries every alternate outfit/hair/prop as
    # siblings parented to the same armature (all "skinned"), with only
    # the currently-worn set left visible and the rest hidden -- without
    # this check every variant, plus every Rigify WGT- bone-widget helper
    # mesh (also parented to the armature), would qualify and get
    # exported stacked on top of each other.
    def _is_visible(o):
        try:
            return o.visible_get()
        except Exception:
            return not (getattr(o, "hide_viewport", False)
                        or getattr(o, "hide_get", lambda: False)())

    keep = set()
    for o in bpy.data.objects:
        if not _is_visible(o):
            continue
        if o.type == "ARMATURE":
            keep.add(o.name)
        elif o.type == "MESH":
            skinned = any(m.type == "ARMATURE" for m in o.modifiers)
            par_arm = (o.parent is not None and o.parent.type == "ARMATURE")
            if skinned or par_arm:
                keep.add(o.name)
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and _is_visible(o)]
    if not keep and meshes:
        keep.add(max(meshes, key=lambda o: len(o.data.vertices)).name)
    def corners(o):
        return [o.matrix_world @ mathutils.Vector(c) for c in o.bound_box]
    kept_m = [bpy.data.objects[n] for n in list(keep)
              if bpy.data.objects[n].type == "MESH"]
    if kept_m:
        allc = [p for o in kept_m for p in corners(o)]
        mn = mathutils.Vector((min(p.x for p in allc),
                               min(p.y for p in allc),
                               min(p.z for p in allc)))
        mx = mathutils.Vector((max(p.x for p in allc),
                               max(p.y for p in allc),
                               max(p.z for p in allc)))
        tol = (mx - mn).length * 0.06
        # Add a non-skinned mesh ONLY if it fits INSIDE the character's
        # bounding box (eyes, teeth, tongue). A wide floor plane or coins
        # scattered across the scene spill outside it and are dropped —
        # that's what was blowing the bbox up and crushing the figure.
        for o in meshes:
            if o.name in keep:
                continue
            if all(mn.x - tol <= p.x <= mx.x + tol
                   and mn.y - tol <= p.y <= mx.y + tol
                   and mn.z - tol <= p.z <= mx.z + tol
                   for p in corners(o)):
                keep.add(o.name)
    n = 0
    for name in keep:
        try:
            bpy.data.objects[name].select_set(True)
            n = n + 1
        except Exception:
            pass
    return n

def do_export(with_materials, selection):
    kw = dict(filepath=OUT, export_format="GLB", use_selection=selection,
              # Rigify-style rigs stack MORE than 4 real deform influences
              # on plenty of vertices near joints (main bone + kneepad/
              # tweak/twist correctives). glTF's default of 4 slots per
              # vertex silently drops whichever bones lose that top-4 cut
              # -- and if a bone loses it for EVERY one of its vertices,
              # that bone reads back as 0% weighted and simply doesn't
              # move the mesh at all when posed. Confirmed on
              # pharah-bodyhack-401: DEF-shin/-foot/-toe all exported at
              # 0.00 total weight despite having real, painted vertex
              # groups in the source .blend -- which is why the shin/foot
              # stayed frozen in place while the thigh swung. This tells
              # Blender to emit extra JOINTS_1/WEIGHTS_1 (etc.) sets
              # instead of truncating, so nothing painted by the artist
              # gets lost on export. aria_embedded_rig.load_skin() reads
              # every JOINTS_N/WEIGHTS_N set it finds to match.
              export_all_influences=True)
    if not with_materials:
        kw["export_materials"] = "NONE"
    bpy.ops.export_scene.gltf(**kw)

try:
    n_sel = _focus_on_model()
except Exception:
    n_sel = 0
use_sel = n_sel > 0

bake_note = ""
if use_sel:
    try:
        kept = [o for o in bpy.data.objects if o.select_get()]
        b, s, to, le = _bake_material_colors(kept)
        bake_note = " bake:%d-ok/%d-skip%s" % (b, s, "/TIMED-OUT" if to else "")
        if s and le:
            bake_note += " last-skip-reason:[%s]" % le[:160]
    except Exception:
        bake_note = " bake:FAILED(%s)" % traceback.format_exc().splitlines()[-1][:120]
        _bl("_bake_material_colors RAISED: %s" % traceback.format_exc())
    finally:
        # Write the per-material log unconditionally, even if the bake
        # step raised, so a failure is still explained instead of leaving
        # an empty file behind.
        try:
            with open(BAKELOG, "w", encoding="utf-8") as _f:
                _f.write("\n".join(_bakelog_lines))
        except Exception:
            pass

    # Restore the FULL focus selection before export. Found 08/08/2026,
    # same day and same root cause shape as the bake-node-selection bug:
    # _bake_material_colors() deselects everything and selects only the
    # ONE object/material it is working on, for every material it
    # processes, and never puts the original selection back. By the time
    # the loop above finishes, only the LAST object it touched (e.g. just
    # "BODY") is still selected -- so use_selection=True export below was
    # silently exporting a single mesh, dropping the armature and
    # everything else _focus_on_model() actually chose. Confirmed via a
    # standalone isolated export (BODY + rig.pharah selected together):
    # skin data comes through fine (743 joints) when selection isn't
    # clobbered first. This is why posing ever worked for the model this
    # was invented weights for, but not for a model that shipped its own
    # real, better rig -- the real rig was being thrown away on export.
    try:
        bpy.ops.object.select_all(action="DESELECT")
        for _o in kept:
            try:
                _o.select_set(True)
            except Exception:
                pass
    except Exception:
        pass

    # Ground-truth trace, right before export: for every material on the
    # objects about to be exported, walk what the Surface input is
    # ACTUALLY connected to at this exact moment (not what we intended
    # to wire it to earlier). Written to disk unconditionally, since this
    # is precisely the step that will tell us whether the rewrite in
    # _bake_material_colors truly stuck going into bpy.ops.export_scene.gltf.
    try:
        trace = []
        def _describe(sock, depth=0, seen=None):
            if seen is None:
                seen = set()
            pad = "    " * depth
            if not sock.is_linked:
                trace.append(pad + "(unlinked, default=%r)" % (
                    getattr(sock, "default_value", None),))
                return
            for lk in sock.links:
                fn = lk.from_node
                key = id(fn)
                trace.append(pad + "<- %s (%s)" % (fn.name, fn.bl_idname))
                if fn.bl_idname == "ShaderNodeTexImage" and fn.image:
                    im = fn.image
                    trace.append(pad + "     image=%r size=%s source=%s "
                                 "filepath=%r packed=%s"
                                 % (im.name, tuple(im.size), im.source,
                                    im.filepath, bool(im.packed_file)))
                if depth < 3 and key not in seen:
                    seen.add(key)
                    for inp in fn.inputs:
                        if inp.is_linked:
                            trace.append(pad + "  [%s]" % inp.name)
                            _describe(inp, depth + 1, seen)
        for o in bpy.data.objects:
            if not o.select_get() or o.type != "MESH":
                continue
            for slot_i, slot in enumerate(o.material_slots):
                m = slot.material
                if m is None or not m.use_nodes:
                    continue
                trace.append("object=%s slot=%d material=%s blend_method=%s"
                             % (o.name, slot_i, m.name,
                                getattr(m, "blend_method", "?")))
                outn = None
                for n in m.node_tree.nodes:
                    if n.bl_idname == "ShaderNodeOutputMaterial" and n.is_active_output:
                        outn = n
                        break
                if outn is None:
                    trace.append("  (no active Material Output node)")
                    continue
                _describe(outn.inputs["Surface"], depth=1)
        with open(STATUS + ".exporttrace.txt", "w", encoding="utf-8") as _f:
            _f.write("\n".join(trace))
    except Exception:
        try:
            with open(STATUS + ".exporttrace.txt", "w", encoding="utf-8") as _f:
                _f.write("TRACE FAILED:\n" + traceback.format_exc())
        except Exception:
            pass

ok, mode, err = False, "", ""
for with_materials in (True, False):
    try:
        do_export(with_materials, use_sel)
        ok = True
        base = "with-materials" if with_materials else "geometry-only"
        mode = base + (" model-only" if use_sel else " whole-scene") + bake_note
        break
    except Exception:
        err += "\n--- with_materials=%s ---\n%s" % (with_materials,
                                                    traceback.format_exc())
with open(STATUS, "w", encoding="utf-8") as f:
    f.write(("OK " + mode) if ok else ("FAIL" + err[-1800:]))
'''


def _blend_to_glb(path: str):
    """Export a .blend to .glb via headless Blender, cached by mtime next
    to the source. Returns the .glb path, or raises with guidance.

    Runs a Blender-side Python script that writes success/traceback to a
    sidecar file (the MS-Store launcher swallows stdout, so this is the
    only way to see real errors), and retries with materials disabled to
    dodge Blender 5.1's export_specular glTF bug — geometry + UVs still
    come across for rigging even when materials can't be exported."""
    blender = _find_blender_exe()
    if not blender:
        # BUILD-1339: no Blender installed — extract the geometry directly
        # with the pure-python .blend parser instead of giving up. Meshes,
        # faces and UVs come across (materials don't), which is enough for
        # rigging/posing/clothing editing.
        try:
            from aria_blend_import import blend_to_obj
            out_path, note = blend_to_obj(path)
            print(f"[ModelLoad] {note}")
            return out_path
        except Exception as pe:
            raise ValueError(
                "This is a Blender .blend file and blender.exe isn't "
                f"installed. Direct extraction also failed ({pe}) — open it "
                "in Blender and use File ▸ Export ▸ glTF 2.0 (.glb), then "
                "load that .glb here.")
    cache_dir = os.path.join(os.path.dirname(path), "_aria_converted")
    os.makedirs(cache_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(path))[0]
    try:
        sig = str(int(os.path.getmtime(path)))
    except OSError:
        sig = "0"
    # cache VERSION tag — bump to invalidate old conversions.
    # v2: earlier caches baked a different orientation that mis-fit the rig.
    # v3: export now focuses on the character (armature + skinned/nearby
    #     meshes), dropping floor planes / scattered props that were
    #     crushing the figure to a dot and breaking rig landmark detection.
    # v4: found 08/08/2026 (pharah-bodyhack-401) — hand-authored character
    #     shaders built from Mix Shader / Node Group / RGB Curves cannot be
    #     translated by Blender's own glTF exporter; it doesn't error, it
    #     silently exports near-black, so the model loaded fine and rendered
    #     as a dark silhouette with no skin tone and no error anywhere.
    #     Every material now gets Cycles-baked (COLOR-only diffuse pass,
    #     which evaluates the FULL node graph regardless of complexity) to a
    #     flat texture before export, with alpha preserved for cutout cards
    #     (eyebrows/lashes) that use a mixed-in Transparent BSDF.
    sig = f"{sig}_v4"
    out = os.path.join(cache_dir, f"{base}_{sig}.glb")
    if os.path.exists(out) and os.path.getsize(out) > 0:
        return out
    status = os.path.join(cache_dir, f"{base}_{sig}.status.txt")
    script = os.path.join(cache_dir, f"{base}_{sig}.export.py")
    with open(script, "w", encoding="utf-8") as f:
        f.write(_BLEND_EXPORT_SCRIPT.format(out=out, status=status))
    try:
        os.remove(status)
    except OSError:
        pass
    import subprocess, time as _time
    # BUG FOUND 08/08/2026, independent of the bake fix above: this machine's
    # only Blender is the Microsoft Store package, which exposes ONLY
    # blender-launcher.exe (confirmed — no blender.exe alias, no classic
    # install). The launcher detaches its real, --background, headless
    # Blender process and returns almost immediately — subprocess.run()
    # comes back in well under a second regardless of how long the actual
    # conversion takes. The code that used to be here checked for the
    # status/output file THE MOMENT subprocess.run() returned, which on this
    # install meant it always found nothing and always reported failure —
    # even for a plain geometry export with no baking involved. This exact
    # detach behaviour, and the fix (poll for a sentinel file instead of
    # trusting subprocess.run's return), is already documented and proven in
    # aria_blender_weights.py's Blender-automatic-weights path; applying the
    # same fix here.
    TIMEOUT = 1500      # 25 min: per-material Cycles baking needs more room
                        # than a plain export, especially uncached.
    try:
        subprocess.run([blender, "--background", path, "--python", script],
                       capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise ValueError(
            f"Blender took too long (>25 min) converting "
            f"{os.path.basename(path)}. It may be a very heavy scene — try "
            f"exporting it to .glb or .obj manually from Blender.")
    deadline = _time.time() + TIMEOUT
    while _time.time() < deadline:
        if os.path.exists(status) and os.path.exists(out) and os.path.getsize(out) > 0:
            break
        if os.path.exists(status):
            # status file exists but either OUT isn't written yet or export
            # failed outright — give a FAIL a moment to finish flushing,
            # then stop waiting; a genuine OK also lands here once OUT
            # shows up on the next 1s tick.
            try:
                with open(status, encoding="utf-8", errors="replace") as f:
                    _peek = f.read()
                if _peek.startswith("FAIL"):
                    break
            except OSError:
                pass
        _time.sleep(1.0)
    st = ""
    if os.path.exists(status):
        with open(status, encoding="utf-8", errors="replace") as f:
            st = f.read()
    if os.path.exists(out) and os.path.getsize(out) > 0 and st.startswith("OK"):
        mode = st[3:].strip() or "ok"
        for tmp in (script, status):        # keep only the .glb in the cache
            try:
                os.remove(tmp)
            except OSError:
                pass
        print(f"[ModelLoad] converted {os.path.basename(path)} -> "
              f"{os.path.basename(out)} via Blender ({mode})")
        return out
    detail = st[4:].strip() if st.startswith("FAIL") else st.strip()
    last = ""
    for line in reversed(detail.splitlines()):
        if line.strip() and ("Error" in line or "Exception" in line):
            last = line.strip()
            break
    raise ValueError(
        f"Blender couldn't export {os.path.basename(path)} to glTF, even "
        f"with materials disabled. {last or 'See Blender log.'} — try "
        f"exporting it manually from Blender as .glb or .obj.")


# Self-contained FBX/DAE → glTF converter (kept separate from _blend_to_glb
# so it doesn't disturb the .blend path). This environment's trimesh has no
# FBX importer and the ufbx fallback crashes natively (0xC0000005), so FBX
# won't load any other way here — Blender's importer is robust.
_FBX_IMPORT_SCRIPT = r'''
import bpy, traceback
OUT = {out!r}
STATUS = {status!r}
SRC = {src!r}
KIND = {kind!r}
try:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if KIND == "fbx":
        bpy.ops.import_scene.fbx(filepath=SRC)
    elif KIND == "dae":
        bpy.ops.wm.collada_import(filepath=SRC)
except Exception:
    with open(STATUS, "w", encoding="utf-8") as f:
        f.write("FAIL(import)" + traceback.format_exc()[-1800:])
    raise SystemExit
def do_export(with_materials):
    # export_all_influences=True: see the long comment on the other
    # do_export() in this module -- without it, bones that lose glTF's
    # default 4-influence-per-vertex cap on EVERY one of their vertices
    # (common on imported rigs with tweak/twist correctives) silently
    # export at 0% weight and don't move the mesh when posed.
    kw = dict(filepath=OUT, export_format="GLB", use_selection=False,
              export_all_influences=True)
    if not with_materials:
        kw["export_materials"] = "NONE"
    bpy.ops.export_scene.gltf(**kw)
ok, mode, err = False, "", ""
for with_materials in (True, False):
    try:
        do_export(with_materials)
        ok = True
        mode = "with-materials" if with_materials else "geometry-only"
        break
    except Exception:
        err += "\n--- with_materials=%s ---\n%s" % (with_materials,
                                                    traceback.format_exc())
with open(STATUS, "w", encoding="utf-8") as f:
    f.write(("OK " + mode) if ok else ("FAIL" + err[-1800:]))
'''


def _fbx_to_glb(path: str):
    """Convert a .fbx / .dae to .glb via headless Blender, cached by mtime.
    Returns the .glb path or raises with guidance. See _blend_to_glb for
    the shared robustness rationale (sidecar status file, material retry)."""
    ext = os.path.splitext(path)[1].lower()
    kind = _BLENDER_IMPORT_KIND.get(ext, "fbx")
    blender = _find_blender_exe()
    if not blender:
        raise ValueError(
            f"{ext} needs Blender to convert and blender.exe wasn't found. "
            f"Open it in Blender and File ▸ Export ▸ glTF 2.0 (.glb), then "
            f"load that .glb here.")
    cache_dir = os.path.join(os.path.dirname(path), "_aria_converted")
    os.makedirs(cache_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(path))[0]
    try:
        sig = str(int(os.path.getmtime(path)))
    except OSError:
        sig = "0"
    out = os.path.join(cache_dir, f"{base}_{ext[1:]}_{sig}.glb")
    if os.path.exists(out) and os.path.getsize(out) > 0:
        return out
    status = os.path.join(cache_dir, f"{base}_{ext[1:]}_{sig}.status.txt")
    script = os.path.join(cache_dir, f"{base}_{ext[1:]}_{sig}.export.py")
    with open(script, "w", encoding="utf-8") as f:
        f.write(_FBX_IMPORT_SCRIPT.format(out=out, status=status,
                                          src=path, kind=kind))
    try:
        os.remove(status)
    except OSError:
        pass
    import subprocess, time as _time
    # See _blend_to_glb for why this polls instead of trusting
    # subprocess.run()'s return: on this machine's Store-only Blender
    # install, blender-launcher.exe detaches its real --background process
    # and returns in well under a second regardless of conversion time.
    TIMEOUT = 900
    try:
        subprocess.run([blender, "--background", "--python", script],
                       capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise ValueError(
            f"Blender took too long (>15 min) converting "
            f"{os.path.basename(path)}. Try exporting it to .glb manually.")
    deadline = _time.time() + TIMEOUT
    while _time.time() < deadline:
        if os.path.exists(out) and os.path.getsize(out) > 0:
            break
        if os.path.exists(status):
            try:
                with open(status, encoding="utf-8", errors="replace") as f:
                    if f.read().startswith("FAIL"):
                        break
            except OSError:
                pass
        _time.sleep(1.0)
    st = ""
    if os.path.exists(status):
        with open(status, encoding="utf-8", errors="replace") as f:
            st = f.read()
    if os.path.exists(out) and os.path.getsize(out) > 0 and st.startswith("OK"):
        mode = st[3:].strip() or "ok"
        for tmp in (script, status):
            try:
                os.remove(tmp)
            except OSError:
                pass
        print(f"[ModelLoad] converted {os.path.basename(path)} -> "
              f"{os.path.basename(out)} via Blender ({mode})")
        return out
    last = ""
    for line in reversed(st.strip().splitlines()):
        if line.strip() and ("Error" in line or "Exception" in line):
            last = line.strip()
            break
    raise ValueError(
        f"Blender couldn't convert {os.path.basename(path)} to glTF. "
        f"{last or 'See Blender log.'} — try exporting it manually as .glb.")


def _sibling_geometry(path: str):
    """For a companion/proprietary file, find a loadable mesh in the same
    folder. Tries the exact stem first; then (ARIA's fix) strips a trailing
    render-engine/variant suffix — exports are often named Girl_native.c4d
    next to Girl.fbx — and retries; finally falls back to the mesh whose stem
    is the longest prefix of ours, covering any suffix we didn't enumerate."""
    stem = os.path.splitext(path)[0]

    def _try(s):
        for ext in _SIBLING_MESH_PREF:
            for cand in (s + ext, s + ext.upper()):
                if os.path.exists(cand):
                    return cand
        return None

    hit = _try(stem)
    if hit:
        return hit
    for suffix in ("_native", "_corona", "_octane", "_vray", "_redshift",
                   "_arnold", "_render", "_export", "_mesh"):
        if stem.lower().endswith(suffix):
            hit = _try(stem[:-len(suffix)])
            if hit:
                return hit
    try:
        folder = os.path.dirname(path) or "."
        base = os.path.basename(stem).lower()
        best, best_len = None, 0
        for f in os.listdir(folder):
            fstem, fext = os.path.splitext(f)
            fp = os.path.join(folder, f)
            if fext.lower() in _SIBLING_MESH_PREF and os.path.isfile(fp):
                fl = fstem.lower()
                if len(fl) >= 4 and base.startswith(fl) and len(fl) > best_len:
                    best, best_len = fp, len(fl)
        if best:
            return best
    except Exception:
        pass
    return None


def prepare_model_path(path: str):
    """Resolve any supported model path to something the mesh loader can
    read. Returns (loadable_path, note_or_None). Raises ValueError with a
    human-readable, actionable message for formats that can't be loaded."""
    ext = os.path.splitext(path)[1].lower()
    # Images aren't models — point the user at the Photo → 3D feature.
    if ext in _IMAGE_EXTS:
        raise ValueError(
            f"{os.path.basename(path)} is a photo, not a 3D model. Use "
            f"“Photo → 3D” to turn it into a colored mesh, then open that.")
    # FBX/DAE can't be read natively here (no trimesh FBX importer; ufbx
    # crashes) — convert through Blender when it's available, else fall
    # through to the native attempt.
    if ext in _BLENDER_IMPORT_KIND:
        if _find_blender_exe():
            return _fbx_to_glb(path), f"converted from {ext} via Blender"
        return path, None
    if ext in _DIRECT_LOAD_EXTS or ext == "":
        return path, None
    if ext == ".blend":
        return _blend_to_glb(path), "converted from .blend via Blender"
    if ext in _COMPANION_EXTS:
        sib = _sibling_geometry(path)
        if sib:
            return sib, (f"{ext} carries no geometry — loaded "
                         f"{os.path.basename(sib)} from the same folder instead.")
        raise ValueError(
            f"{ext} is a companion file (materials/scene data), not a mesh. "
            f"I couldn't find a matching .obj/.glb/.fbx next to it — point me "
            f"at the actual model file.")
    if ext in _PROPRIETARY_EXTS:
        app = "Cinema 4D" if ext == ".c4d" else "3ds Max"
        # BUILD-1340: before giving up on a proprietary project file, look
        # for an export of the same model sitting next to it (Girl.c4d has
        # Girl.fbx/.obj/.blend siblings; rp_sophia_*.c4d has the .fbx) and
        # load that instead.
        sib = _sibling_geometry(path)
        if sib:
            return prepare_model_path(sib)[0], (
                f"{os.path.basename(path)} is a proprietary {app} file — "
                f"loaded {os.path.basename(sib)} from the same folder instead.")
        raise ValueError(
            f"{ext} is a proprietary {app} project file with no open reader. "
            f"Export it from {app} as .fbx or .glb (or .obj) and load that — "
            f"those bring the mesh across intact.")
    return path, None


def _bake_part_vertex_colors(g):
    """Sample ONE scene part's PBR baseColorTexture (or diffuse image) at its
    own UVs -> (N,3) uint8 per-vertex colour. Genesis-8-style characters ship
    as many parts (body/hair/eyes/teeth/clothing), each with its own texture;
    trimesh.concatenate can't merge those into one texture, so we colour each
    part here and stack them. Falls back to the solid baseColorFactor, then a
    neutral tone, so it never throws."""
    import numpy as np
    vt = np.asarray(g.vertices)
    n = len(vt)
    col = np.full((n, 3), 170, np.uint8)
    vis = getattr(g, "visual", None)
    if vis is None:
        return col
    uv = getattr(vis, "uv", None)
    mat = getattr(vis, "material", None)
    tex = None
    if mat is not None:
        tex = getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None)
    if tex is not None and uv is not None and len(uv) == n:
        try:
            timg = np.asarray(tex.convert("RGB"))
            th, tw = timg.shape[:2]
            uvv = np.asarray(uv, float)
            uu = np.clip((uvv[:, 0] % 1.0) * (tw - 1), 0, tw - 1).astype(int)
            vv = np.clip(((1.0 - uvv[:, 1]) % 1.0) * (th - 1), 0, th - 1).astype(int)
            return timg[vv, uu][:, :3].astype(np.uint8)
        except Exception:
            pass
    if mat is not None:
        bcf = getattr(mat, "baseColorFactor", None)
        if bcf is not None:
            try:
                b = np.asarray(bcf[:3], float)
                col[:] = ((b * 255) if b.max() <= 1.0 else b).astype(np.uint8)
            except Exception:
                pass
    return col


def _load_mesh_from_file(path: str):
    """Load a 3-D model.

    Returns one of:
      • (verts, faces, vert_colors)  — ordinary triangle mesh.
        vert_colors is an N×3 float array (0..255) baked from the model's
        texture/material via trimesh, or None if unavailable.
      • (positions, None, splat_dict) — a Gaussian-splat point cloud.
        splat_dict has keys {color, opacity, scale, rot} (see
        _read_ply_gaussian_splat); faces is None, which the viewer uses
        to tell splats apart from meshes.
      • (None, None, None) — load failed.

    Mesh / splat positions are normalised to a unit sphere either way.
    """
    try:
        path, _note = prepare_model_path(path)
    except ValueError as e:
        print(f"[ModelLoad] {e}")
        return None, None, None

    if path.lower().endswith(".ply"):
        try:
            splat = _read_ply_gaussian_splat(path)
        except Exception as e:
            print(f"[ModelLoad] splat probe failed, falling back to mesh load: {e}")
            splat = None
        if splat is not None:
            import numpy as np
            pos = splat["pos"]
            centre = (pos.max(0) + pos.min(0)) * 0.5
            pos = pos - centre
            scale_n = float(np.linalg.norm(pos, axis=1).max())
            if scale_n > 0:
                pos = pos / scale_n * 1.4
            splat["pos"] = pos
            return pos, None, splat

    try:
        import trimesh
        import numpy as np

        loaded = trimesh.load(path, process=False, force="mesh")

        parts = None
        # Scene (multiple sub-meshes) → concatenate, keeping visuals
        if hasattr(loaded, "geometry"):
            parts = [g for g in loaded.geometry.values()
                     if hasattr(g, "vertices") and len(g.vertices) > 0]
            if not parts:
                return None, None, None
            # BUILD-1340: drop tiny helper/backdrop parts before merging.
            # Katie.glb ships a 22-vertex backdrop plane ~4 units wide —
            # concatenated in, it blew up the unit-sphere normalisation
            # (model rendered tiny), flipped the up-axis guess, and threw
            # every rig landmark off the body ("dots all over the place").
            # Rule: keep parts with ≥64 verts or ≥0.5% of the biggest part.
            if len(parts) > 1:
                biggest = max(len(g.vertices) for g in parts)
                kept = [g for g in parts
                        if len(g.vertices) >= 64
                        or len(g.vertices) >= biggest * 0.005]
                if kept:
                    parts = kept
            loaded = trimesh.util.concatenate(parts)

        verts = np.array(loaded.vertices, dtype=np.float32)
        faces = np.array(loaded.faces,    dtype=np.int32)
        if len(verts) == 0 or len(faces) == 0:
            return None, None, None

        # ── bake texture/material → per-vertex colors ────────────────────────
        vert_colors = None
        try:
            vis = loaded.visual
            # TextureVisuals → convert to vertex colors (samples the texture)
            if hasattr(vis, "to_color"):
                cv = vis.to_color()
                if hasattr(cv, "vertex_colors") and cv.vertex_colors is not None \
                        and len(cv.vertex_colors) == len(verts):
                    vert_colors = np.array(cv.vertex_colors,
                                            dtype=np.float32)[:, :3]
            elif hasattr(vis, "vertex_colors") and vis.vertex_colors is not None \
                    and len(vis.vertex_colors) == len(verts):
                vert_colors = np.array(vis.vertex_colors,
                                        dtype=np.float32)[:, :3]
            # Reject degenerate bakes (all one color / all black)
            if vert_colors is not None:
                if vert_colors.std() < 2.0:
                    vert_colors = None
        except Exception as ce:
            print(f"[ModelLoad] color bake skipped: {ce}")
            vert_colors = None

        # Multi-material scene (Genesis-8-style: separate body/hair/eyes/
        # clothing textures). The load above used force="mesh", which merges
        # the scene and drops the per-part textures, so the bake comes back
        # empty and the model loads grey. Re-open the file as a SCENE (no
        # force) to reach each part's own baseColorTexture, sample it at that
        # part's UVs, and rebuild verts/faces/colours together (aligned).
        if vert_colors is None:
            try:
                scene = trimesh.load(path, process=False)
                sparts = []
                if hasattr(scene, "geometry"):
                    sparts = [g for g in scene.geometry.values()
                              if hasattr(g, "vertices") and len(g.vertices) > 0
                              and hasattr(g, "faces") and len(g.faces) > 0]
                if len(sparts) > 1:
                    biggest = max(len(g.vertices) for g in sparts)
                    sparts = [g for g in sparts
                              if len(g.vertices) >= 64
                              or len(g.vertices) >= biggest * 0.005] or sparts
                if len(sparts) >= 1:
                    allv, allf, allc, off = [], [], [], 0
                    for g in sparts:
                        gv = np.asarray(g.vertices, np.float32)
                        gf = np.asarray(g.faces, np.int64)
                        if len(gv) == 0 or len(gf) == 0:
                            continue
                        allc.append(_bake_part_vertex_colors(g))
                        allv.append(gv)
                        allf.append(gf + off)
                        off += len(gv)
                    if allv:
                        cand_c = np.vstack(allc).astype(np.float32)
                        if float(cand_c.std()) >= 2.0:
                            verts = np.vstack(allv).astype(np.float32)
                            faces = np.vstack(allf).astype(np.int32)
                            vert_colors = cand_c
                            print(f"[ModelLoad] multi-material bake: "
                                  f"{len(sparts)} parts -> per-vertex colour "
                                  f"(std {cand_c.std():.0f})")
            except Exception as mbe:
                print(f"[ModelLoad] multi-material bake skipped: {mbe}")

        # Centre and scale to unit sphere — ROBUSTLY. Using the absolute
        # min/max/farthest vertex means a .blend that ships a big floor
        # plane or props scattered far from the figure (e.g. the belly-
        # dancer's coins) blows the bounding box up ~50x and crushes the
        # actual character to a dot. Centre on the vertex median and scale
        # by the 97th-percentile radius so the bulk of the model (the
        # figure) fills the unit sphere; a few far-flung prop verts simply
        # land outside it. For clean single-object models this is
        # indistinguishable from the old min/max normalisation.
        centre = np.median(verts, axis=0)
        verts -= centre
        d = np.linalg.norm(verts, axis=1)
        scale = float(np.percentile(d, 97))
        if scale <= 1e-9:
            scale = float(d.max())
        if scale > 0:
            verts /= scale
            verts *= 1.4

        print(f"[ModelLoad] {os.path.basename(path)}  verts={len(verts)}  "
              f"faces={len(faces)}  colors={'baked' if vert_colors is not None else 'none'}")
        return verts, faces, vert_colors

    except ImportError:
        print("[ModelLoad] trimesh not installed — pip install trimesh")
        return None, None, None
    except Exception as e:
        print(f"[ModelLoad] Failed to load {path}: {e}")
        if path.lower().endswith(".fbx"):
            try:
                import numpy as np
                fverts, ffaces, fcolors = _load_fbx_via_ufbx_isolated(path)
                if fverts is not None:
                    centre = (fverts.max(axis=0) + fverts.min(axis=0)) * 0.5
                    fverts = fverts - centre
                    scale = float(np.linalg.norm(fverts, axis=1).max())
                    if scale > 0:
                        fverts = fverts / scale * 1.4
                    return fverts, ffaces, fcolors
            except Exception as e2:
                print(f"[ModelLoad] ufbx fallback also failed: {e2}")
        return None, None, None


def _extract_uv_texture(path: str):
    """Best-effort extraction of a model's raw UV texture image, for
    tools (like the Skin Patch editor) that need to edit the actual
    texture rather than the per-vertex baked colors _load_mesh_from_file()
    returns. Returns (image, uv):
      • image — PIL.Image (RGBA), the model's texture map.
      • uv    — (N,2) float array, aligned 1:1 with the vertices
                _load_mesh_from_file() returns for the same path.
    Returns (None, None) if there's no raw texture to recover — Gaussian
    splat clouds, vertex-colored models, and some embedded/PBR materials
    don't expose one.
    """
    try:
        path, _note = prepare_model_path(path)
    except ValueError:
        return None, None
    if path.lower().endswith(".ply"):
        return None, None
    try:
        import trimesh
        import numpy as np

        loaded = trimesh.load(path, process=False, force="mesh")
        if hasattr(loaded, "geometry"):
            parts = [g for g in loaded.geometry.values()
                     if hasattr(g, "vertices") and len(g.vertices) > 0]
            if not parts:
                return None, None
            loaded = trimesh.util.concatenate(parts)

        vis = loaded.visual
        uv = getattr(vis, "uv", None)
        if uv is None or len(uv) != len(loaded.vertices):
            return None, None

        img = None
        mat = getattr(vis, "material", None)
        if mat is not None:
            img = getattr(mat, "image", None)
            if img is None:
                img = getattr(mat, "baseColorTexture", None)
        if img is None:
            return None, None
        return img.convert("RGBA"), np.asarray(uv, dtype=np.float32)
    except Exception as e:
        print(f"[ModelLoad] texture extraction skipped: {e}")
        return None, None

# ════════════════════════════════════════════════════════════════════════════
#  VIDEO
# ════════════════════════════════════════════════════════════════════════════
class VideoCreator:
    """Create a short animated MP4 from a text prompt.

    Routes to the numpy 3-D humanoid renderer when the prompt contains
    motion / character keywords (dance, walk, run, 3d, figure …).
    Falls back to the animated gradient + text card for all other prompts.
    Both paths use imageio + imageio-ffmpeg for encoding.
    """

    def __init__(self, output_dir=None, fps=24, seconds=5,
                 size=(1280, 720), vault=None):
        self.output_dir = output_dir or OUTPUT_DIR
        self.fps        = fps
        self.seconds    = seconds
        self.size       = size
        self.vault      = vault
        self._downloader = ModelDownloader(vault=vault)

    # ── public entry point ────────────────────────────────────────────────
    def generate(self, prompt: str) -> str:
        if _is_3d_request(prompt):
            try:
                result = self._render_3d_video(prompt)
                if result:
                    return result
            except Exception as e:
                print(f"[VideoCreator] 3D render failed: {e} — using gradient fallback")
        return self._gradient_video(prompt)

    # ── 3-D renderer: tries real model download first, then procedural ────
    def _render_3d_video(self, prompt: str) -> str:
        """Render an animated 3-D video.

        Priority:
          1. Download a real CC0 GLB model (Sketchfab or GitHub fallback)
             → trimesh load → numpy rasterise (slowly rotating)
          2. Procedural humanoid skeleton (always works, no downloads)
        """
        import numpy as np
        import imageio.v2 as imageio
        from PIL import Image, ImageDraw

        motion    = _extract_motion(prompt)
        color_rgb = _extract_color_rgb(prompt)

        W, H     = 960, 540
        fps      = 15
        seconds  = self.seconds
        n_frames = fps * seconds

        _ensure_dir(self.output_dir)
        path = os.path.join(self.output_dir, f"video_{_stamp()}.mp4")
        _, small = _load_fonts(28, 18)

        # ── try to get a real model ───────────────────────────────────────
        model_verts = model_faces = model_colors = None
        model_label = "procedural"

        try:
            model_path = self._downloader.get_model(prompt, timeout=25)
            if model_path:
                mv, mf, mc = _load_mesh_from_file(model_path)
                if mv is not None and len(mv) > 0:
                    model_verts  = mv
                    model_faces  = mf
                    model_colors = mc
                    model_label = os.path.splitext(
                        os.path.basename(model_path))[0]
                    print(f"[VideoCreator] Rendering real model: {model_label}")
        except Exception as e:
            print(f"[VideoCreator] Model load skipped: {e}")

        # ── GPU rasteriser: one context per video, reused across frames ────
        # Falls back permanently to the numpy path for the rest of this
        # video (not retried per-frame) the moment it fails once, so a
        # broken GPU driver costs one exception, not n_frames of them.
        gpu = None
        if MODERNGL_OK:
            try:
                gpu = _ModernGLFrameRenderer()
                print("[VideoCreator] 3D render tier: moderngl GPU")
            except Exception as e:
                print(f"[VideoCreator] moderngl init failed ({e}) — using numpy CPU rasteriser")
        else:
            print("[VideoCreator] 3D render tier: numpy CPU (moderngl not installed)")

        print(f"[VideoCreator] mode={motion}  model={model_label}  "
              f"frames={n_frames}  {W}x{H}@{fps}fps")

        writer = imageio.get_writer(path, fps=fps, codec="libx264",
                                    quality=8, macro_block_size=None)
        try:
            for i in range(n_frames):
                phase = 2.0 * math.pi * i / n_frames

                if model_verts is not None:
                    # Real model: slow full rotation + gentle tilt sway
                    cam_y = 2.0 * math.pi * i / n_frames          # full 360° orbit
                    cam_x = 0.15 * math.sin(phase * 2)            # slight tilt
                    verts, faces = model_verts, model_faces
                else:
                    # Procedural humanoid with FK dance/walk/run animation
                    cam_y = 0.35 + 0.20 * math.sin(phase)
                    cam_x = 0.0
                    verts, faces = _humanoid_mesh_posed(phase, motion)

                vcolors = model_colors if model_verts is not None else None

                frame = None
                if gpu is not None:
                    try:
                        frame = gpu.render_frame(
                            verts, faces, W, H,
                            angle_y=cam_y, angle_x=cam_x,
                            color_rgb=color_rgb, bg_rgb=(7, 9, 20),
                            vert_colors=vcolors)
                    except Exception as e:
                        print(f"[VideoCreator] GPU frame render failed ({e}) "
                              "— falling back to numpy for remaining frames")
                        try:
                            gpu.release()
                        except Exception:
                            pass
                        gpu = None

                if frame is None:
                    frame = _numpy_render_frame(
                        verts, faces, W, H,
                        angle_y=cam_y, angle_x=cam_x,
                        color_rgb=color_rgb, bg_rgb=(7, 9, 20),
                        vert_colors=vcolors)

                img = Image.fromarray(frame, "RGB")
                d   = ImageDraw.Draw(img)

                header = (f"ARIA · 3D STUDIO  [{model_label}]"
                          if model_verts is not None
                          else "ARIA · 3D STUDIO  [procedural]")
                try:
                    d.text((W//2, 24), header,
                           font=small, fill=(0, 213, 255), anchor="mm")
                    d.text((W//2, H-22),
                           f"{motion.upper()} · {prompt[:52]}",
                           font=small, fill=(150, 185, 220), anchor="mm")
                except Exception:
                    d.text((20, 8),  header,            font=small, fill=(0, 213, 255))
                    d.text((20, H-30), prompt[:52],     font=small, fill=(150, 185, 220))

                writer.append_data(np.asarray(img))
        finally:
            writer.close()
            if gpu is not None:
                gpu.release()

        return path if os.path.exists(path) else ""

    # ── gradient fallback (original behaviour) ────────────────────────────
    def _gradient_video(self, prompt: str) -> str:
        import numpy as np
        import imageio.v2 as imageio
        from PIL import Image, ImageDraw

        _ensure_dir(self.output_dir)
        path     = os.path.join(self.output_dir, f"video_{_stamp()}.mp4")
        w, h     = self.size
        n_frames = self.fps * self.seconds
        font, small = _load_fonts(56, 26)
        lines    = _wrap(prompt, 30)[:6]

        gx, gy = np.meshgrid(np.linspace(0, 1, w), np.linspace(0, 1, h))
        A = np.sin(gx * 2 * math.pi) + np.cos(gy * 2 * math.pi)
        B = np.cos(gx * 2 * math.pi) + np.sin(gy * 2 * math.pi)

        writer = imageio.get_writer(path, fps=self.fps, codec="libx264",
                                    quality=8, macro_block_size=None)
        try:
            for i in range(n_frames):
                phase   = i / n_frames
                cp, sp  = math.cos(2 * math.pi * phase), math.sin(2 * math.pi * phase)
                v       = A * cp + B * sp
                r = np.clip(30 + 30 * (v + 2) / 4 + 30 * phase, 0, 255)
                g = np.clip(40 + 80 * (v + 2) / 4, 0, 255)
                b = np.clip(80 + 120 * (v + 2) / 4, 0, 255)
                frame = np.stack([r, g, b], axis=-1).astype(np.uint8)
                img   = Image.fromarray(frame, "RGB")
                d     = ImageDraw.Draw(img)
                d.text((50, 40), "ARIA Studio", font=small, fill=(150, 210, 255))
                alpha = min(1.0, i / max(1, self.fps))
                shade = int(120 + 135 * alpha)
                yy    = h // 2 - (len(lines) * 36)
                for line in lines:
                    d.text((60, yy), line, font=font, fill=(shade, shade, 255))
                    yy += 72
                writer.append_data(np.asarray(img))
        finally:
            writer.close()
        return path


# ════════════════════════════════════════════════════════════════════════════
#  REPORTS
# ════════════════════════════════════════════════════════════════════════════
class ReportGenerator:
    """Generate Word / PowerPoint / PDF reports.

    content is a dict of {section_title: body_text}.
    slides is a list of {"title": ..., "content": ...}.
    """

    def __init__(self, output_dir=None):
        self.output_dir = output_dir or OUTPUT_DIR

    def word(self, title: str, content: dict) -> str:
        from docx import Document
        from docx.shared import Pt, RGBColor

        _ensure_dir(self.output_dir)
        path = os.path.join(self.output_dir, f"report_{_stamp()}.docx")
        doc  = Document()
        normal = doc.styles["Normal"]
        normal.font.name = "Calibri"
        normal.font.size = Pt(11)

        doc.add_heading(title, level=0)
        for k, v in (content or {}).items():
            doc.add_heading(str(k), level=1)
            doc.add_paragraph(str(v))
        doc.add_paragraph()
        footer = doc.add_paragraph(
            f"Generated by ARIA · {datetime.datetime.now():%Y-%m-%d %H:%M}")
        footer.runs[0].font.size      = Pt(8)
        footer.runs[0].font.color.rgb = RGBColor(0x88, 0x88, 0x88)
        doc.save(path)
        return path

    def powerpoint(self, title: str, slides: list) -> str:
        from pptx import Presentation
        from pptx.util import Pt

        _ensure_dir(self.output_dir)
        path = os.path.join(self.output_dir, f"deck_{_stamp()}.pptx")
        prs  = Presentation()

        slide = prs.slides.add_slide(prs.slide_layouts[0])
        slide.shapes.title.text = title
        if len(slide.placeholders) > 1:
            slide.placeholders[1].text = (
                f"Generated by ARIA · {datetime.datetime.now():%Y-%m-%d}")

        for s in (slides or []):
            sl = prs.slides.add_slide(prs.slide_layouts[1])
            sl.shapes.title.text = str(s.get("title", ""))
            tf = sl.placeholders[1].text_frame
            tf.text = str(s.get("content", ""))
            for p in tf.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(18)
        prs.save(path)
        return path

    def pdf(self, title: str, content: dict) -> str:
        from reportlab.lib.pagesizes import LETTER
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib.units import inch

        _ensure_dir(self.output_dir)
        path = os.path.join(self.output_dir, f"report_{_stamp()}.pdf")
        doc  = SimpleDocTemplate(path, pagesize=LETTER,
                                 topMargin=inch, bottomMargin=inch,
                                 leftMargin=inch, rightMargin=inch)
        styles = getSampleStyleSheet()
        flow   = [Paragraph(title, styles["Title"]), Spacer(1, 12)]
        for k, v in (content or {}).items():
            flow.append(Paragraph(str(k), styles["Heading2"]))
            flow.append(Paragraph(str(v).replace("\n", "<br/>"), styles["BodyText"]))
            flow.append(Spacer(1, 10))
        flow.append(Spacer(1, 18))
        flow.append(Paragraph(
            f"<font size=8 color='#888888'>Generated by ARIA · "
            f"{datetime.datetime.now():%Y-%m-%d %H:%M}</font>",
            styles["Normal"]))
        doc.build(flow)
        return path


# ── shared helpers ───────────────────────────────────────────────────────────
def _load_fonts(big, small):
    from PIL import ImageFont
    for name in ("arial.ttf", "DejaVuSans.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, big), ImageFont.truetype(name, small)
        except Exception:
            continue
    f = ImageFont.load_default()
    return f, f


def _wrap(text, width):
    words, lines, cur = str(text).split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if len(test) > width:
            if cur:
                lines.append(cur)
            cur = w
        else:
            cur = test
    if cur:
        lines.append(cur)
    return lines or [""]
