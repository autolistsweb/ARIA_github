"""
aria_skin_patch_3d.py — 3D-surface Skin Patch (clone-stamp) editor for ARIA
Studio.

Same clone-stamp idea as the original flat aria_skin_patch.py (copy a patch
of texture pixels, paste it elsewhere with a feathered blend), but you work
directly on the rendered 3D model instead of a flat unwrapped UV map:

  • Orbit       — left-drag grabs and rotates the model (matches the Model
                  Viewer's "grab" feel), scroll zooms, right-drag pans.
  • Magic Wand  — click a spot on the model's surface; flood-fills outward
                  in TEXTURE space from that point by color similarity
                  (tolerance slider), then highlights the matched area on
                  the 3D surface itself.
  • Box Select  — drag a rectangle over the rendered model; every texel
                  whose surface point projects inside the rectangle (and is
                  actually visible — not on the occluded far side) is added
                  to the selection.
  • Suggest Areas — same hole/flat-patch detector as the flat tool, scanning
                  the underlying texture; candidates are tinted directly on
                  the 3D surface — click a tinted area to auto-load it.
  • Dest (click) — click a surface point to set where a copied/cut patch
                  will be pasted.
  • Stretch (drag) — push/warp brush, now driven by dragging across the
                  rendered surface instead of the flat texture.

Cut / Copy / Paste / Undo / Save Texture / Apply to Model all carry over
unchanged in spirit from the flat tool — they just operate on a mask shaped
by the magic wand / box selection instead of always being a plain rectangle.

How surface-picking works (no GPU, pure numpy):
  Every render pass rasterises the mesh (same z-buffered, Gouraud-shaded
  painter's algorithm the rest of ARIA's Studio uses) and, in the same pass,
  also writes each visible pixel's interpolated UV coordinate into a
  "uv buffer" the same size as the rendered frame. Picking a screen point is
  then just a lookup into that buffer — no separate ray-casting pass needed,
  and it's automatically occlusion-correct because it's built from the same
  z-tested fragments as what you actually see on screen.

Pure PIL + numpy. No GPU, no new heavy dependencies.
"""

import os
import time
import math
import traceback
import datetime
import threading
import tkinter as tk
import customtkinter as ctk
from tkinter import filedialog

import numpy as np
from PIL import Image, ImageTk

_DBG_LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "render_debug.log")


def _dbg(msg):
    """Append a timestamped diagnostic line to render_debug.log. Used to
    pinpoint exactly where the render pipeline stalls (Task #89) without
    relying on screenshots — never raises, so it can't introduce a new
    failure mode."""
    try:
        with open(_DBG_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now().isoformat(timespec='milliseconds')} {msg}\n")
    except Exception:
        pass

# ── theme (matches the rest of ARIA's Studio panels) ────────────────────────
BG_MAIN="#F5F4EF"; BG_HEADER="#EDECE6"; BG_CODE="#1e1b18"; BORDER="#E3E1D9"
TEXT_HI="#1A1815"; TEXT="#4A4742"; TEXT_DIM="#6B6862"
CYAN="#C96442"; GREEN="#3C8C5A"; AMBER="#B8842A"; ERR="#C0392B"; PURPLE="#8A6FA8"

VIEW_W, VIEW_H = 1280, 960    # internal render resolution (raised from 640x480 —
                               # the old fixed low-res buffer was being upscaled
                               # ~2x to fill the actual editor canvas, which is
                               # what caused the blocky/jagged "skin should be
                               # smooth" complaint; matching it closer to real
                               # canvas size removes most of that upscale)
BG_RGB = (9, 12, 16)
HILITE_RGB = np.array([255, 196, 64], np.float32)   # selection tint (amber)
SUGGEST_RGB = np.array([255, 140, 60], np.float32)  # suggestion tint (orange)


# ══════════════════════════════════════════════════════════════════════════
# CAMERA — identical formulas to aria_model_viewer.py so the surface picker
# and the rest of Studio agree on where things are.
# ══════════════════════════════════════════════════════════════════════════
def _ry_mat(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], np.float32)

def _rx_mat(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], np.float32)

def _camera_matrix(angle_y, angle_x):
    return _ry_mat(angle_y) @ _rx_mat(angle_x)


# ══════════════════════════════════════════════════════════════════════════
# TEXTURE <-> UV helpers (match _sample_texture_at_uv's convention exactly:
# uv in 0..1, (0,0) at the bottom-left — standard OBJ/glTF).
# ══════════════════════════════════════════════════════════════════════════
def _uv_to_px(u, v, W, H):
    px = np.clip((u * (W - 1)), 0, W - 1)
    py = np.clip(((1.0 - v) * (H - 1)), 0, H - 1)
    return px, py

def _bake_vertex_colors(tex_arr: np.ndarray, uv: np.ndarray) -> np.ndarray:
    """Nearest-neighbor sample an (H,W,4) uint8 texture at each UV coord
    -> (N,3) float colors, 0..255. Same convention as the Model Viewer."""
    H, W = tex_arr.shape[:2]
    u = np.clip(uv[:, 0], 0.0, 1.0)
    v = np.clip(uv[:, 1], 0.0, 1.0)
    px = np.clip((u * (W - 1)).astype(np.int32), 0, W - 1)
    py = np.clip(((1.0 - v) * (H - 1)).astype(np.int32), 0, H - 1)
    return tex_arr[py, px, :3].astype(np.float32)


def _weld_groups(verts: np.ndarray, decimals: int = 4) -> np.ndarray:
    """Map each vertex to a canonical "same point in space" group id.

    The loader calls trimesh.load(path, process=False, ...) deliberately,
    to keep a strict 1:1 vertex<->UV correspondence (process=True would
    re-index/merge vertices and silently break that mapping). But most
    exported meshes ALSO duplicate vertices at every UV seam — and some
    exporters duplicate them at ordinary triangle boundaries too — so two
    triangles that are visually adjacent on the smooth body surface often
    don't share a vertex INDEX, only a vertex POSITION. Averaging face
    normals per index (as the old code did) then only smooths within each
    little island of shared-index vertices, leaving a hard normal
    discontinuity at every one of those split seams — visible as the
    faceted/"hex block" look on skin that should be smooth. Welding by
    rounded position (not index) lets the lighting pass treat all of those
    split-but-coincident vertices as one point for normal-averaging
    purposes only — geometry, UVs, and vertex/face indices are untouched."""
    keys = np.round(verts, decimals)
    _, inverse = np.unique(keys, axis=0, return_inverse=True)
    return inverse.astype(np.int32)


def _smooth_vnorm(verts: np.ndarray, faces: np.ndarray,
                   vgroup: np.ndarray = None) -> np.ndarray:
    """Per-vertex smooth normals, averaged across weld-groups (see
    _weld_groups) rather than raw vertex indices, so shading is smooth
    across split/duplicated vertices instead of faceted at every seam."""
    n_verts = len(verts)
    fnorm = np.cross(verts[faces[:, 1]] - verts[faces[:, 0]],
                      verts[faces[:, 2]] - verts[faces[:, 0]]).astype(np.float32)
    if vgroup is None:
        vgroup = np.arange(n_verts, dtype=np.int32)
    n_groups = int(vgroup.max()) + 1 if n_verts else 0
    gnorm = np.zeros((n_groups, 3), np.float32)
    np.add.at(gnorm, vgroup[faces[:, 0]], fnorm)
    np.add.at(gnorm, vgroup[faces[:, 1]], fnorm)
    np.add.at(gnorm, vgroup[faces[:, 2]], fnorm)
    glens = np.linalg.norm(gnorm, axis=1, keepdims=True)
    glens[glens < 1e-9] = 1.0
    gnorm /= glens
    return gnorm[vgroup]


def _compute_vlight(verts: np.ndarray, faces: np.ndarray,
                     angle_y: float, angle_x: float,
                     vgroup: np.ndarray = None) -> np.ndarray:
    """Per-vertex three-light (key/fill/rim) intensity, factored out of
    _render_surface so a second pass can multiply it against a freshly
    re-sampled REAL texture color (Task #95) instead of a baked-and-blurred
    per-vertex color. Identical lighting rig/constants as _render_surface —
    keep both in sync if the lighting model ever changes."""
    R = _camera_matrix(angle_y, angle_x)
    vnorm = _smooth_vnorm(verts, faces, vgroup)
    vn = (vnorm @ R.T).astype(np.float32)

    key  = np.array([ 0.45,  0.65, -0.62], np.float32); key  /= np.linalg.norm(key)
    fill = np.array([-0.70,  0.10, -0.40], np.float32); fill /= np.linalg.norm(fill)
    rim  = np.array([ 0.10,  0.30,  0.95], np.float32); rim  /= np.linalg.norm(rim)
    # abs() = TWO-SIDED diffuse: on a single-sided mesh the back faces we now
    # draw have normals pointing away from the lights; without this they'd
    # render near-black and the filled gaps would look like shadow instead of
    # surface. |n·L| lights a face by its plane regardless of normal sign, so
    # front and back read as one continuous surface.
    d_key  = np.clip(np.abs(vn @ key),  0, 1)
    d_fill = np.clip(np.abs(vn @ fill), 0, 1)
    d_rim  = np.clip(vn @ rim,  0, 1) ** 3
    lit_r = 0.16 + 0.78*d_key + 0.22*d_fill*0.9 + 0.35*d_rim
    lit_g = 0.16 + 0.74*d_key + 0.24*d_fill      + 0.35*d_rim
    lit_b = 0.18 + 0.66*d_key + 0.30*d_fill*1.1  + 0.40*d_rim
    return np.stack([lit_r, lit_g, lit_b], axis=1).astype(np.float32)


# ══════════════════════════════════════════════════════════════════════════
# CORE RASTERISER — renders the mesh AND writes a per-pixel UV buffer in the
# same pass, so picking a screen point is just a lookup (occlusion-correct
# for free, since it comes from the same z-tested fragments as the frame).
# ══════════════════════════════════════════════════════════════════════════
def _render_surface(verts, faces, vert_colors, tex_uv, W, H,
                     angle_y, angle_x, zoom, pan, bg_rgb=BG_RGB, vgroup=None,
                     tint=None):
    """Returns (frame_rgb uint8 (H,W,3), uv_buffer float32 (H,W,2) filled
    with -1 where there's no mesh, vid_buffer int32 (H,W) filled with -1
    where there's no mesh — the nearest-vertex id visible at each pixel,
    occlusion-correct since it's built from the same z-tested fragments,
    light_buf float32 (H,W,3) filled with -1 where there's no mesh — the
    per-pixel BARYCENTRIC-INTERPOLATED lighting intensity, same w0/w1/w2
    weights as uv_buf/color use).
    `vgroup` (see _weld_groups) lets normal-smoothing average across
    split/duplicated vertices that occupy the same point in space, instead
    of faceting at every seam — pass the cached weld map so skin/cloth
    render smooth instead of "hex block"-faceted.

    NOTE on light_buf vs. vid_buf: vid_buf stores the single NEAREST
    vertex id per pixel (used for picking/occlusion lookups, where a
    discrete id is required). Task #95's real-texture compose step used
    to relight with `vlight[vid_buf]` — i.e. take the lighting value of
    whichever vertex is nearest. That looks fine on paper (smooth
    per-vertex normals -> smoothly-varying light per vertex) but nearest-
    neighbor sampling of a smooth field across a dense mesh (~200k verts)
    produces a Voronoi-cell mosaic: every pixel snaps to one of a handful
    of nearby vertices' exact light value, with a hard edge wherever the
    nearest vertex changes. With small, fairly uniform triangles, Voronoi
    cells are dominated by hexagons -- this was the actual "hex block"
    bug, not a normal-smoothing problem (confirmed: the source texture
    file itself is a flat smooth gradient with no such pattern, and
    Task #97's vertex welding alone did not fix the visible artifact).
    light_buf fixes this by interpolating lighting continuously across
    each triangle, the same way color/uv already were.

    Also returns tint_buf float32 (H,W,3), defaulting to 1.0 (no-op
    multiplier) everywhere. `tint` is an optional (N,3) per-vertex
    multiplier (e.g. base_vcol/pristine_vcol ratio for recolored/edited
    vertices) that gets barycentric-interpolated the same way as light_buf
    and returned per-pixel, so _render_once can apply per-vertex color
    edits (recolor, patch) ON TOP of full-detail per-pixel texture
    sampling instead of excluding edited regions from it entirely (the
    old approach left edited regions looking blotchy/coarse — see Task
    history near _render_once's real-texture compose step).
    """
    R = _camera_matrix(angle_y, angle_x)

    n_verts = len(verts)
    fnorm = np.cross(verts[faces[:, 1]] - verts[faces[:, 0]],
                      verts[faces[:, 2]] - verts[faces[:, 0]]).astype(np.float32)
    vnorm = _smooth_vnorm(verts, faces, vgroup)

    v = (verts @ R.T).astype(np.float32)
    vn = (vnorm @ R.T).astype(np.float32)
    v[:, 0] += pan[0]
    v[:, 1] += pan[1]
    v[:, 2] += 3.2 / max(zoom, 0.05)

    fov = H / 1.4
    safe_z = np.where(np.abs(v[:, 2]) < 0.05, 0.05, v[:, 2])
    px = ((v[:, 0] / safe_z) * fov + W / 2).astype(np.float32)
    py = ((-v[:, 1] / safe_z) * fov + H / 2).astype(np.float32)

    key  = np.array([ 0.45,  0.65, -0.62], np.float32); key  /= np.linalg.norm(key)
    fill = np.array([-0.70,  0.10, -0.40], np.float32); fill /= np.linalg.norm(fill)
    rim  = np.array([ 0.10,  0.30,  0.95], np.float32); rim  /= np.linalg.norm(rim)
    # abs() = TWO-SIDED diffuse: on a single-sided mesh the back faces we now
    # draw have normals pointing away from the lights; without this they'd
    # render near-black and the filled gaps would look like shadow instead of
    # surface. |n·L| lights a face by its plane regardless of normal sign, so
    # front and back read as one continuous surface.
    d_key  = np.clip(np.abs(vn @ key),  0, 1)
    d_fill = np.clip(np.abs(vn @ fill), 0, 1)
    d_rim  = np.clip(vn @ rim,  0, 1) ** 3
    # Energy-balanced 3-point rig. The old gains summed to ~1.5, so on any
    # light surface (skin ~0.8) base*light blew past 1.0 and clipped to pure
    # white — the washed-out, blotchy, "shading way off" highlights. Keep a
    # soft ambient for smooth shadow falloff, and cap the total so a fully
    # lit surface shows its TRUE colour (light ≈ 1.0) instead of overexposing.
    # Fill/rim are attenuated where the key already lights the surface so they
    # only fill shadows / catch silhouettes rather than stacking to a blowout.
    key_amt = 0.60 * d_key
    fill_amt = 0.16 * d_fill * (1.0 - 0.7 * d_key)
    rim_amt = 0.12 * d_rim * (1.0 - 0.6 * d_key)
    lit_r = 0.32 + key_amt + fill_amt * 0.92 + rim_amt
    lit_g = 0.32 + key_amt * 0.98 + fill_amt + rim_amt
    lit_b = 0.33 + key_amt * 0.94 + fill_amt * 1.08 + rim_amt
    vlight = np.stack([lit_r, lit_g, lit_b], axis=1).astype(np.float32)
    # Hard ceiling at 1.0: diffuse light can never make a surface brighter
    # than its own colour, so highlights keep their detail instead of
    # clipping to flat white patches.
    vlight = np.clip(vlight, 0.0, 1.0)

    if vert_colors is None:
        # No baked vertex colors (e.g. bake failed) — fall back to a flat
        # mid-gray so the mesh is still visible instead of raising inside
        # np.asarray(None, ...)[:, :3], which used to be silently swallowed
        # by _render_once's bare except and left the canvas black forever.
        base = np.full((n_verts, 3), 0.75, np.float32)
    else:
        base = np.asarray(vert_colors, np.float32)[:, :3]
        if base.max() > 1.001:
            base = base / 255.0
    vcol = np.clip(base * vlight, 0, 1.0)

    if tint is None:
        tint_v = np.ones((n_verts, 3), np.float32)
    else:
        tint_v = np.asarray(tint, np.float32)
        if tint_v.shape != (n_verts, 3):
            tint_v = np.ones((n_verts, 3), np.float32)

    zbuf  = np.full((H, W), np.inf, np.float32)
    frame = np.zeros((H, W, 3), np.uint8)
    frame[:, :] = bg_rgb
    uv_buf = np.full((H, W, 2), -1.0, np.float32)
    vid_buf = np.full((H, W), -1, np.int32)
    light_buf = np.full((H, W, 3), -1.0, np.float32)
    tint_buf = np.full((H, W, 3), 1.0, np.float32)

    cam_fwd = np.array([0, 0, 1], np.float32)
    face_vis = (fnorm @ R.T) @ cam_fwd

    # ──────────────────────────────────────────────────────────────────────
    # HISTORY (do not reintroduce stride-dropping — three attempts at it all
    # failed in different ways, confirmed against live renders, not just
    # visual impression):
    #   - 70000-face cap, uncapped tri_expand ~2.82x -> "exploded shard" look
    #   - 250000-face cap (stride often 1, i.e. nothing dropped) -> visually
    #     correct but 8.97-23.18s/frame per render_debug.log -> unusable
    #   - 50000-face cap, tri_expand hard-capped at 1.3x -> black speckled
    #     holes/gaps at every zoom level (dilation insufficient at stride~4)
    # Root cause: under perspective projection, the screen-space gap between
    # stride-dropped neighbouring triangles scales with the triangles' own
    # footprint as zoom changes, so a single fixed dilation factor can never
    # simultaneously avoid holes (too low) and shards (too high) across all
    # strides/zoom levels/fine-detail areas (fingers, joints, fabric folds).
    # Fix: stop dropping triangles. Rasterize EVERY front-facing, non-clipped
    # face every frame — made fast not via a per-face Python loop (that's
    # what made the full-mesh pass take 8-23s) but by batching thousands of
    # faces into single vectorized numpy ops. Small faces (the overwhelming
    # majority on a dense mesh — fingers, joints, fabric) are rasterized via
    # a fixed-size per-face sample grid, all faces at once, with a
    # sort-by-depth-and-overwrite trick to resolve the z-buffer correctly
    # across faces sharing pixels. Rare large-footprint faces (silhouette
    # edges, big flat quads) fall back to the original exact per-face loop,
    # since there are always very few of them — fast either way.
    # ──────────────────────────────────────────────────────────────────────
    # Render DOUBLE-SIDED. This mesh is a single-sided scan surface, so
    # culling back-facing triangles (the old `face_vis <= 0` filter) left
    # black holes wherever the surface wraps away from the camera — the back,
    # shoulder blades and the top/back of the arms. Draw EVERY face: the
    # z-buffer still shows the nearest surface, and closed/solid meshes are
    # unaffected because their back faces are simply occluded by the front.
    visible_idx = np.arange(len(faces), dtype=np.int64)

    has_uv = tex_uv is not None and len(tex_uv) == n_verts

    # Drop faces that touch the near-plane clip (same behaviour as before —
    # exact clipping isn't implemented, such faces are simply skipped).
    vi0 = faces[visible_idx, 0]; vi1 = faces[visible_idx, 1]; vi2 = faces[visible_idx, 2]
    near_ok = (v[vi0, 2] >= 0.05) & (v[vi1, 2] >= 0.05) & (v[vi2, 2] >= 0.05)
    visible_idx = visible_idx[near_ok]

    if len(visible_idx) > 0:
        fi0 = faces[visible_idx, 0]; fi1 = faces[visible_idx, 1]; fi2 = faces[visible_idx, 2]
        fxs = np.stack([px[fi0], px[fi1], px[fi2]], axis=1)   # (F,3)
        fys = np.stack([py[fi0], py[fi1], py[fi2]], axis=1)   # (F,3)
        fzs = np.stack([v[fi0, 2], v[fi1, 2], v[fi2, 2]], axis=1)  # (F,3)

        bx0 = np.clip(np.floor(fxs.min(axis=1)), 0, W - 1)
        bx1 = np.clip(np.ceil (fxs.max(axis=1)), 0, W - 1)
        by0 = np.clip(np.floor(fys.min(axis=1)), 0, H - 1)
        by1 = np.clip(np.ceil (fys.max(axis=1)), 0, H - 1)
        bw = bx1 - bx0
        bh = by1 - by0

        LARGE_THRESH = 14.0   # px, in either bbox dimension
        small_m = (bw <= LARGE_THRESH) & (bh <= LARGE_THRESH)
        small_face_idx = visible_idx[small_m]
        large_face_idx = visible_idx[~small_m]

        # ── batched vectorized pass: every "small" face at once ──────────
        if len(small_face_idx) > 0:
            si0 = faces[small_face_idx, 0]; si1 = faces[small_face_idx, 1]; si2 = faces[small_face_idx, 2]
            sxs = fxs[small_m]; sys = fys[small_m]; szs = fzs[small_m]
            sx0 = bx0[small_m]; sx1 = bx1[small_m]
            sy0 = by0[small_m]; sy1 = by1[small_m]

            # PIXEL-EXACT sampling (not a fractional grid): sample at every
            # integer pixel coordinate in each face's own bbox, padded to a
            # fixed-size array so all faces can be batched together, then
            # masked back down to the real (variable-size) bbox per face.
            #
            # HISTORY: an earlier version of this batch pass used a fixed
            # GRID=10x10 set of samples spaced as *fractions* of each face's
            # bbox width/height. That worked for roughly-square faces, but
            # for thin/elongated faces (very common in cloth/fabric meshes,
            # where perspective + folds stretch triangles into slivers) the
            # fixed-fraction spacing could land samples so that some pixel
            # columns inside the bbox were never sampled at all. Because
            # cloth triangle strips run in a consistent direction across the
            # mesh, the skipped columns lined up face-to-face into visible
            # thin vertical streaks down the dress -- confirmed by user
            # side-by-side comparison against the Windows 3D Viewer
            # reference, which showed no such lines. Fix: sample the actual
            # integer pixel grid (same coordinates the exact per-face loop
            # below uses), so coverage is pixel-exact and matches the
            # reference rasterization exactly, not just approximately.
            PAD = int(LARGE_THRESH) + 2  # covers any small-face bbox (<=14px) with margin
            F = len(small_face_idx)
            xoff = np.arange(PAD, dtype=np.float32)
            ix = sx0[:, None] + xoff[None, :]   # (F,PAD) integer-valued x coords
            iy = sy0[:, None] + xoff[None, :]   # (F,PAD) integer-valued y coords
            x_ok = ix <= sx1[:, None]           # (F,PAD) within this face's actual bbox
            y_ok = iy <= sy1[:, None]           # (F,PAD)

            gx = np.broadcast_to(ix[:, None, :], (F, PAD, PAD)).reshape(-1)
            gy = np.broadcast_to(iy[:, :, None], (F, PAD, PAD)).reshape(-1)
            ok = np.broadcast_to((x_ok[:, None, :] & y_ok[:, :, None]), (F, PAD, PAD)).reshape(-1)
            fid_full = np.broadcast_to(np.arange(F, dtype=np.int64)[:, None], (F, PAD * PAD)).reshape(-1)

            gx = gx[ok]; gy = gy[ok]; fid_full = fid_full[ok]

            denom = ((sys[:, 1] - sys[:, 2]) * (sxs[:, 0] - sxs[:, 2])
                      + (sxs[:, 2] - sxs[:, 1]) * (sys[:, 0] - sys[:, 2]))
            denom_safe = np.where(np.abs(denom) < 1e-6, 1e-6, denom)
            inv = (1.0 / denom_safe)[fid_full]

            w0 = ((sys[:, 1] - sys[:, 2])[fid_full] * (gx - sxs[:, 2][fid_full])
                  + (sxs[:, 2] - sxs[:, 1])[fid_full] * (gy - sys[:, 2][fid_full])) * inv
            w1 = ((sys[:, 2] - sys[:, 0])[fid_full] * (gx - sxs[:, 2][fid_full])
                  + (sxs[:, 0] - sxs[:, 2])[fid_full] * (gy - sys[:, 2][fid_full])) * inv
            w2 = 1.0 - w0 - w1

            mask = (w0 >= 0) & (w1 >= 0) & (w2 >= 0) & (np.abs(denom)[fid_full] >= 1e-6)
            if mask.any():
                fid_m = fid_full[mask]
                w0m, w1m, w2m = w0[mask], w1[mask], w2[mask]
                gxm, gym = gx[mask], gy[mask]

                zm = w0m*szs[:, 0][fid_m] + w1m*szs[:, 1][fid_m] + w2m*szs[:, 2][fid_m]
                pxi = np.clip(np.round(gxm), 0, W - 1).astype(np.int64)
                pyi = np.clip(np.round(gym), 0, H - 1).astype(np.int64)
                flat = pyi * W + pxi

                c0 = vcol[si0]; c1 = vcol[si1]; c2 = vcol[si2]   # (F,3) each
                rr = (w0m*c0[fid_m, 0] + w1m*c1[fid_m, 0] + w2m*c2[fid_m, 0]) * 255.0
                gg = (w0m*c0[fid_m, 1] + w1m*c1[fid_m, 1] + w2m*c2[fid_m, 1]) * 255.0
                bb = (w0m*c0[fid_m, 2] + w1m*c1[fid_m, 2] + w2m*c2[fid_m, 2]) * 255.0

                wstack = np.stack([w0m, w1m, w2m], axis=1)
                nearest = np.argmax(wstack, axis=1)
                vids = np.where(nearest == 0, si0[fid_m],
                        np.where(nearest == 1, si1[fid_m], si2[fid_m]))

                if has_uv:
                    u0 = tex_uv[si0]; u1u = tex_uv[si1]; u2 = tex_uv[si2]
                    uu = w0m*u0[fid_m, 0] + w1m*u1u[fid_m, 0] + w2m*u2[fid_m, 0]
                    vv = w0m*u0[fid_m, 1] + w1m*u1u[fid_m, 1] + w2m*u2[fid_m, 1]

                l0 = vlight[si0]; l1 = vlight[si1]; l2 = vlight[si2]   # (F,3) each
                lr = w0m*l0[fid_m, 0] + w1m*l1[fid_m, 0] + w2m*l2[fid_m, 0]
                lg = w0m*l0[fid_m, 1] + w1m*l1[fid_m, 1] + w2m*l2[fid_m, 1]
                lb = w0m*l0[fid_m, 2] + w1m*l1[fid_m, 2] + w2m*l2[fid_m, 2]

                t0 = tint_v[si0]; t1 = tint_v[si1]; t2 = tint_v[si2]   # (F,3) each
                tr = w0m*t0[fid_m, 0] + w1m*t1[fid_m, 0] + w2m*t2[fid_m, 0]
                tg = w0m*t0[fid_m, 1] + w1m*t1[fid_m, 1] + w2m*t2[fid_m, 1]
                tb = w0m*t0[fid_m, 2] + w1m*t1[fid_m, 2] + w2m*t2[fid_m, 2]

                # Resolve the z-buffer across ALL surviving candidates
                # (possibly from many different faces sharing a pixel) by
                # sorting far-to-near and relying on numpy's documented
                # last-write-wins semantics for repeated fancy-index
                # assignment: the nearest candidate per pixel ends up
                # written last, so it's the one that survives.
                order = np.argsort(-zm)
                flat_o   = flat[order]
                z_o      = zm[order]
                rr_o, gg_o, bb_o = rr[order], gg[order], bb[order]
                vids_o   = vids[order]

                batch_z = np.full(H * W, np.inf, np.float32)
                batch_r = np.zeros(H * W, np.float32)
                batch_g = np.zeros(H * W, np.float32)
                batch_b = np.zeros(H * W, np.float32)
                batch_vid = np.full(H * W, -1, np.int64)
                batch_z[flat_o]   = z_o
                batch_r[flat_o]   = rr_o
                batch_g[flat_o]   = gg_o
                batch_b[flat_o]   = bb_o
                batch_vid[flat_o] = vids_o

                if has_uv:
                    uu_o, vv_o = uu[order], vv[order]
                    batch_u = np.full(H * W, -1.0, np.float32)
                    batch_v = np.full(H * W, -1.0, np.float32)
                    batch_u[flat_o] = uu_o
                    batch_v[flat_o] = vv_o

                lr_o, lg_o, lb_o = lr[order], lg[order], lb[order]
                batch_lr = np.full(H * W, -1.0, np.float32)
                batch_lg = np.full(H * W, -1.0, np.float32)
                batch_lb = np.full(H * W, -1.0, np.float32)
                batch_lr[flat_o] = lr_o
                batch_lg[flat_o] = lg_o
                batch_lb[flat_o] = lb_o

                tr_o, tg_o, tb_o = tr[order], tg[order], tb[order]
                batch_tr = np.full(H * W, 1.0, np.float32)
                batch_tg = np.full(H * W, 1.0, np.float32)
                batch_tb = np.full(H * W, 1.0, np.float32)
                batch_tr[flat_o] = tr_o
                batch_tg[flat_o] = tg_o
                batch_tb[flat_o] = tb_o

                batch_z2d = batch_z.reshape(H, W)
                upd = batch_z2d < zbuf
                zbuf[upd] = batch_z2d[upd]
                upd_flat = upd.reshape(-1)
                frame_flat = frame.reshape(-1, 3)
                frame_flat[upd_flat, 0] = np.clip(batch_r[upd_flat], 0, 255).astype(np.uint8)
                frame_flat[upd_flat, 1] = np.clip(batch_g[upd_flat], 0, 255).astype(np.uint8)
                frame_flat[upd_flat, 2] = np.clip(batch_b[upd_flat], 0, 255).astype(np.uint8)
                vid_buf.reshape(-1)[upd_flat] = batch_vid[upd_flat]
                if has_uv:
                    uv_buf.reshape(-1, 2)[upd_flat, 0] = batch_u[upd_flat]
                    uv_buf.reshape(-1, 2)[upd_flat, 1] = batch_v[upd_flat]
                light_buf.reshape(-1, 3)[upd_flat, 0] = batch_lr[upd_flat]
                light_buf.reshape(-1, 3)[upd_flat, 1] = batch_lg[upd_flat]
                light_buf.reshape(-1, 3)[upd_flat, 2] = batch_lb[upd_flat]
                tint_buf.reshape(-1, 3)[upd_flat, 0] = batch_tr[upd_flat]
                tint_buf.reshape(-1, 3)[upd_flat, 1] = batch_tg[upd_flat]
                tint_buf.reshape(-1, 3)[upd_flat, 2] = batch_tb[upd_flat]
    else:
        large_face_idx = np.array([], dtype=np.int64)

    # ── exact per-face loop: only the rare large-footprint faces ─────────
    if len(large_face_idx) > 0:
        ldepth = (v[faces[large_face_idx, 0], 2] + v[faces[large_face_idx, 1], 2]
                  + v[faces[large_face_idx, 2], 2])
        lorder = large_face_idx[np.argsort(-ldepth)]
    else:
        lorder = large_face_idx

    for fi in lorder:
        i0, i1, i2 = int(faces[fi, 0]), int(faces[fi, 1]), int(faces[fi, 2])

        xs = np.array([px[i0], px[i1], px[i2]])
        ys = np.array([py[i0], py[i1], py[i2]])
        zs = np.array([v[i0, 2], v[i1, 2], v[i2, 2]])

        x0 = max(0,   int(math.floor(xs.min())))
        x1 = min(W-1, int(math.ceil (xs.max())))
        y0 = max(0,   int(math.floor(ys.min())))
        y1 = min(H-1, int(math.ceil (ys.max())))
        if x0 > x1 or y0 > y1 or (x1-x0) > W or (y1-y0) > H:
            continue

        gx, gy = np.meshgrid(np.arange(x0, x1+1, dtype=np.float32),
                              np.arange(y0, y1+1, dtype=np.float32))

        denom = ((ys[1]-ys[2])*(xs[0]-xs[2]) + (xs[2]-xs[1])*(ys[0]-ys[2]))
        if abs(denom) < 1e-6:
            continue
        inv = 1.0 / denom
        w0 = ((ys[1]-ys[2])*(gx-xs[2]) + (xs[2]-xs[1])*(gy-ys[2])) * inv
        w1 = ((ys[2]-ys[0])*(gx-xs[2]) + (xs[0]-xs[2])*(gy-ys[2])) * inv
        w2 = 1.0 - w0 - w1

        mask = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if not mask.any():
            continue

        fz  = w0*zs[0] + w1*zs[1] + w2*zs[2]
        gyr = gy[mask].astype(np.int32)
        gxr = gx[mask].astype(np.int32)
        fzr = fz[mask]
        dm  = fzr < zbuf[gyr, gxr]
        if not dm.any():
            continue
        gyw, gxw = gyr[dm], gxr[dm]
        w0w, w1w, w2w = w0[mask][dm], w1[mask][dm], w2[mask][dm]

        c0, c1, c2 = vcol[i0], vcol[i1], vcol[i2]
        rr = (w0w*c0[0] + w1w*c1[0] + w2w*c2[0]) * 255.0
        gg = (w0w*c0[1] + w1w*c1[1] + w2w*c2[1]) * 255.0
        bb = (w0w*c0[2] + w1w*c1[2] + w2w*c2[2]) * 255.0

        zbuf [gyw, gxw]   = fzr[dm]
        frame[gyw, gxw,0] = np.clip(rr, 0, 255).astype(np.uint8)
        frame[gyw, gxw,1] = np.clip(gg, 0, 255).astype(np.uint8)
        frame[gyw, gxw,2] = np.clip(bb, 0, 255).astype(np.uint8)

        if has_uv:
            u0, u1u, u2 = tex_uv[i0], tex_uv[i1], tex_uv[i2]
            uu = w0w*u0[0] + w1w*u1u[0] + w2w*u2[0]
            vv = w0w*u0[1] + w1w*u1u[1] + w2w*u2[1]
            uv_buf[gyw, gxw, 0] = uu
            uv_buf[gyw, gxw, 1] = vv

        l0, l1, l2 = vlight[i0], vlight[i1], vlight[i2]
        light_buf[gyw, gxw, 0] = w0w*l0[0] + w1w*l1[0] + w2w*l2[0]
        light_buf[gyw, gxw, 1] = w0w*l0[1] + w1w*l1[1] + w2w*l2[1]
        light_buf[gyw, gxw, 2] = w0w*l0[2] + w1w*l1[2] + w2w*l2[2]

        t0, t1, t2 = tint_v[i0], tint_v[i1], tint_v[i2]
        tint_buf[gyw, gxw, 0] = w0w*t0[0] + w1w*t1[0] + w2w*t2[0]
        tint_buf[gyw, gxw, 1] = w0w*t0[1] + w1w*t1[1] + w2w*t2[1]
        tint_buf[gyw, gxw, 2] = w0w*t0[2] + w1w*t1[2] + w2w*t2[2]

        wstack = np.stack([w0w, w1w, w2w], axis=1)
        nearest = np.argmax(wstack, axis=1)
        vids = np.choose(nearest, [i0, i1, i2])
        vid_buf[gyw, gxw] = vids

    return frame, uv_buf, vid_buf, light_buf, tint_buf


# ══════════════════════════════════════════════════════════════════════════
# FLOOD FILL (magic wand) — color-threshold mask, then grown to the
# connected component containing the seed via iterative numpy dilation
# (no Python-level per-pixel loop, so it stays fast on big textures).
# ══════════════════════════════════════════════════════════════════════════
def _flood_fill_mask(arr: np.ndarray, sx: int, sy: int, tolerance: float,
                      max_iters: int = 4000) -> np.ndarray:
    H, W = arr.shape[:2]
    sx = int(np.clip(sx, 0, W - 1))
    sy = int(np.clip(sy, 0, H - 1))
    seed_color = arr[sy, sx, :3].astype(np.float32)
    diff = np.linalg.norm(arr[:, :, :3].astype(np.float32) - seed_color, axis=2)
    color_ok = diff <= tolerance

    comp = np.zeros((H, W), bool)
    comp[sy, sx] = True
    if not color_ok[sy, sx]:
        return comp  # seed itself didn't pass its own threshold (shouldn't happen)

    for _ in range(max_iters):
        grown = comp.copy()
        grown[1:, :]  |= comp[:-1, :]
        grown[:-1, :] |= comp[1:, :]
        grown[:, 1:]  |= comp[:, :-1]
        grown[:, :-1] |= comp[:, 1:]
        grown &= color_ok
        if np.array_equal(grown, comp):
            break
        comp = grown
    return comp


def _mask_bbox(mask: np.ndarray):
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _feather_mask(h: int, w: int, feather: int) -> np.ndarray:
    mask = np.ones((h, w), np.float32)
    if feather <= 0:
        return mask
    feather = min(feather, h // 2, w // 2) or 1
    ramp = np.linspace(0, 1, feather, dtype=np.float32)
    mask[:feather, :]  *= ramp[:, None]
    mask[-feather:, :] *= ramp[::-1, None]
    mask[:, :feather]  *= ramp[None, :]
    mask[:, -feather:] *= ramp[None, ::-1]
    return mask


def _bilinear_sample(arr: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    H, W = arr.shape[:2]
    xs = np.clip(xs, 0, W - 1.001)
    ys = np.clip(ys, 0, H - 1.001)
    x0 = np.floor(xs).astype(np.int32)
    y0 = np.floor(ys).astype(np.int32)
    x1 = np.clip(x0 + 1, 0, W - 1)
    y1 = np.clip(y0 + 1, 0, H - 1)
    fx = (xs - x0)[..., None]
    fy = (ys - y0)[..., None]
    Ia = arr[y0, x0].astype(np.float32)
    Ib = arr[y0, x1].astype(np.float32)
    Ic = arr[y1, x0].astype(np.float32)
    Id = arr[y1, x1].astype(np.float32)
    top = Ia * (1 - fx) + Ib * fx
    bot = Ic * (1 - fx) + Id * fx
    return top * (1 - fy) + bot * fy


def _apply_warp_push(arr: np.ndarray, cx: float, cy: float, dx: float,
                      dy: float, radius: float, strength: float) -> None:
    if dx == 0 and dy == 0:
        return
    H, W = arr.shape[:2]
    r = max(2, int(radius))
    x0 = max(0, int(cx - r)); x1 = min(W, int(cx + r) + 1)
    y0 = max(0, int(cy - r)); y1 = min(H, int(cy + r) + 1)
    if x1 <= x0 or y1 <= y0:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    w = (np.clip(1.0 - dist / r, 0.0, 1.0) ** 2) * float(strength)
    src_x = xx - w * dx
    src_y = yy - w * dy
    sampled = _bilinear_sample(arr, src_x, src_y)
    arr[y0:y1, x0:x1] = np.clip(sampled, 0, 255).astype(np.uint8)


# ══════════════════════════════════════════════════════════════════════════
# SUGGEST AREAS — same texture-space algorithm as the flat tool, unchanged.
# ══════════════════════════════════════════════════════════════════════════
def _compute_suggestions(arr: np.ndarray, max_suggestions: int = 6) -> list:
    if arr is None:
        return []
    H, W = arr.shape[:2]
    block = max(24, min(96, min(H, W) // 10))
    rgb = arr[:, :, :3].astype(np.float32)
    alpha = arr[:, :, 3].astype(np.float32) if arr.shape[2] == 4 \
        else np.full((H, W), 255.0, np.float32)
    gray = rgb.mean(axis=2)

    xs = list(range(0, W, block))
    ys = list(range(0, H, block))
    rects, mean_rgb, var, mean_alpha = [], [], [], []
    for y0 in ys:
        y1 = min(H, y0 + block)
        for x0 in xs:
            x1 = min(W, x0 + block)
            rects.append((x0, y0, x1, y1))
            mean_rgb.append(rgb[y0:y1, x0:x1].reshape(-1, 3).mean(axis=0))
            var.append(gray[y0:y1, x0:x1].var())
            mean_alpha.append(alpha[y0:y1, x0:x1].mean())
    if not rects:
        return []
    rects = np.array(rects, np.int32)
    mean_rgb = np.stack(mean_rgb).astype(np.float32)
    var = np.array(var, np.float32)
    mean_alpha = np.array(mean_alpha, np.float32)
    bw = rects[:, 2] - rects[:, 0]
    bh = rects[:, 3] - rects[:, 1]

    median_var = float(np.median(var))
    flag_flat = median_var >= 4.0
    is_hole = mean_alpha < 40
    is_flat = (var < median_var * 0.12) if flag_flat else np.zeros_like(is_hole)
    flagged_idx = np.nonzero(is_hole | is_flat)[0]
    if len(flagged_idx) == 0:
        return []

    candidate_mask = var >= median_var * 0.6
    cand_idx = np.nonzero(candidate_mask)[0]
    if len(cand_idx) == 0:
        return []

    diff = mean_rgb[flagged_idx][:, None, :] - mean_rgb[cand_idx][None, :, :]
    dist = np.linalg.norm(diff, axis=2)

    fx0 = rects[flagged_idx, 0][:, None]
    fy0 = rects[flagged_idx, 1][:, None]
    cx0 = rects[cand_idx, 0][None, :]
    cy0 = rects[cand_idx, 1][None, :]
    too_close = (np.abs(cx0 - fx0) < bw[flagged_idx][:, None]) & \
                (np.abs(cy0 - fy0) < bh[flagged_idx][:, None])
    same = cand_idx[None, :] == flagged_idx[:, None]
    dist = np.where(too_close | same, np.inf, dist)

    best_cand_col = np.argmin(dist, axis=1)
    best_dist = dist[np.arange(len(flagged_idx)), best_cand_col]
    best_idx = cand_idx[best_cand_col]

    suggestions = []
    for row, fi in enumerate(flagged_idx):
        if not np.isfinite(best_dist[row]):
            continue
        bi = int(best_idx[row])
        suggestions.append({
            "problem": tuple(int(x) for x in rects[fi]),
            "source": tuple(int(x) for x in rects[bi]),
            "reason": "transparent hole" if is_hole[fi] else "flat/missing detail",
        })
    suggestions.sort(key=lambda s: 0 if s["reason"] == "transparent hole" else 1)
    return suggestions[:max_suggestions]


# ══════════════════════════════════════════════════════════════════════════
# POSE — rotation-based LBS helpers
# ══════════════════════════════════════════════════════════════════════════
def _rotation_from_vectors(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """3×3 rotation matrix (float32) that rotates unit vector a onto b."""
    a = np.asarray(a, np.float32)
    b = np.asarray(b, np.float32)
    c = float(np.dot(a, b))
    if c >= 1.0 - 1e-7:
        return np.eye(3, dtype=np.float32)
    if c <= -1.0 + 1e-7:
        perp = np.array([0.0, 1.0, 0.0], np.float32)
        if abs(float(a[1])) > 0.9:
            perp = np.array([1.0, 0.0, 0.0], np.float32)
        axis = np.cross(a, perp)
        axis = axis / (np.linalg.norm(axis) + 1e-12)
    else:
        axis = np.cross(a, b)
        axis = axis / (np.linalg.norm(axis) + 1e-12)
    angle = float(np.arccos(np.clip(c, -1.0, 1.0)))
    s  = float(np.sin(angle))
    c2 = 1.0 - c
    x, y, z = float(axis[0]), float(axis[1]), float(axis[2])
    return np.array([
        [c + x*x*c2,    x*y*c2 - z*s,  x*z*c2 + y*s],
        [y*x*c2 + z*s,  c + y*y*c2,    y*z*c2 - x*s],
        [z*x*c2 - y*s,  z*y*c2 + x*s,  c + z*z*c2  ],
    ], dtype=np.float32)


def _points_in_polygon(x, y, poly):
    """Vectorized point-in-polygon test (even-odd ray casting).

    x, y: (N,) arrays of query point coordinates (e.g. pixel centres).
    poly: (M,2) array of polygon vertices in order — need not be closed,
          the last-vertex-to-first-vertex edge is included automatically.
    Returns an (N,) bool array, True where the point is inside poly.

    Used by the Compare section's freehand Lasso select (Task #60) to test
    which rasterized-pixel vertex IDs fall inside an arbitrary hand-drawn
    loop, the same way _compare_box_select already tests an axis-aligned
    rectangle — this is just the general-polygon version of that same idea.
    """
    x = np.asarray(x, np.float64)
    y = np.asarray(y, np.float64)
    poly = np.asarray(poly, np.float64)
    n = len(poly)
    inside = np.zeros(len(x), bool)
    px, py = poly[:, 0], poly[:, 1]
    j = n - 1
    for i in range(n):
        xi, yi = px[i], py[i]
        xj, yj = px[j], py[j]
        cond = (yi > y) != (yj > y)
        denom = yj - yi
        denom_safe = denom if denom != 0 else 1e-12
        x_intersect = xi + (y - yi) * (xj - xi) / denom_safe
        cond &= (x < x_intersect)
        inside ^= cond
        j = i
    return inside


# ══════════════════════════════════════════════════════════════════════════
class SkinPatch3DPanel(ctk.CTkFrame):
    """3D-surface clone-stamp texture editor. Embed like any Studio panel."""

    def __init__(self, master, models_dir: str = None, output_dir: str = None,
                 **kwargs):
        super().__init__(master, fg_color=BG_MAIN, corner_radius=0, **kwargs)
        self.models_dir = models_dir or os.getcwd()
        self.output_dir = output_dir or os.getcwd()

        # mesh + texture state
        self.verts = self.faces = None
        self._vgroup = None         # position-welded normal-smoothing groups
        self.tex_uv = None          # (N,2) aligned with verts
        self.tex_image = None       # PIL.Image RGBA — the editable texture
        self.tex_path = None        # set when loaded from a model file path
        self.model_name = "(none)"
        self.arr = None             # working (H,W,4) uint8 texture array
        self._base_vcol = None      # (N,3) baked-from-texture vertex colors, no tint
        self._pristine_vcol = None  # (N,3) snapshot right after baking, never
                                     # touched by recolor/removal edits — used
                                     # only to detect which vertices have been
                                     # manually edited (Task #95)
        self._brightness = 1.0      # Task #56: global skin-tone Light/Dark
                                     # multiplier (1.0 = neutral/as-loaded).
                                     # Applied to _base_vcol only, never to
                                     # _pristine_vcol, so it rides the exact
                                     # same tint-ratio pipeline as a manual
                                     # recolor edit (see _on_brightness_change)
                                     # instead of needing its own render path.
        self._undo_stack = []
        self._apply_callback = None
        self._source_label = None

        # camera
        self.rot_y, self.rot_x = 0.5, 0.15
        self.zoom = 1.0
        self.pan_x, self.pan_y = 0.0, 0.0

        # render cache (rebuilt whenever camera/texture/selection changes)
        self._frame_rgb = None
        self._uv_buf = None
        self._render_scale = 1.0
        self._canvas_w, self._canvas_h = VIEW_W, VIEW_H
        # fast-interaction rendering (half-res while orbit/pan/zoom is live)
        self._fast_render = False
        self._fast_timer = None
        self._rendering = False
        # GPU (OpenGL/moderngl) renderer — optional, off by default. The
        # software rasteriser stays the fallback for compare/pose and on any
        # GPU error, so this can never break the editor.
        self._gpu_render = False
        self._gl = None
        self._gl_size = None
        self._render_pending = False
        # Which renderer actually drew the last frame, and why. Reported in
        # the status bar and render_debug.log so the silent software fallback
        # can never be mistaken for the GPU path.
        self._render_backend = None
        self._render_secs = 0.0
        self._render_why = ""

        # tool state
        self._mode = "orbit"        # orbit | wand | box | dest | stretch
        self._drag_btn = 1
        self._last_xy = (0, 0)
        self._drag_start_xy = None
        self._stretch_last_tex = None

        self._sel_mask = None       # (H,W) bool in TEXTURE space, or None
        self._clip = None           # (h,w,4) uint8 cropped patch
        self._clip_mask = None      # (h,w) bool, aligned with _clip
        self._dest_pt = None        # (x,y) texture pixel — top-left anchor

        self._suggestions = []      # list of {"problem","source","reason"}

        self._tk_img = None
        self._uv_buf = None
        self._vid_buf = None

        # ── Pose section state ──────────────────────────────────────
        self._rig = None            # HeuristicAutoRig instance once built
        self._drag_joint = None
        self._drag_vz = 3.2
        self._joint_screen = {}     # name -> (sx, sy) from last render, for hit-testing
        # Task #103: joint-drag throttle state. set_joint_position() does an
        # O(verts x joints) skin-weight recompute over the WHOLE mesh
        # (200k+ verts on real models), and each call also queues a full
        # per-pixel-texture render. Running both on EVERY raw Motion event
        # (which can fire dozens of times/sec on a fast drag) backs up the
        # Tk main thread faster than it can drain and produces a genuine
        # "Not Responding" hang. Fix: accumulate deltas from Motion events
        # and flush at a capped ~30fps via self.after, instead of doing the
        # expensive work inline on every event.
        self._pending_drag_dx = 0.0
        self._pending_drag_dy = 0.0
        self._drag_flush_pending = False

        # Pose fast-preview state (Task #118/#120):
        # _pose_bg_pil  — last rendered frame WITHOUT joint dots (cached so
        #                 joint drag can composite instantly without an 11-second
        #                 full re-render of the 400k-face mesh).
        # _pose_rest_joints — {name: xyz} captured once when Pose section opens;
        #                 used by LBS deformation to compute per-joint deltas.
        # _pose_preview_verts — LBS-deformed vertex array produced by "Preview
        #                 Pose"; _render_once uses these instead of self.verts so
        #                 the mesh actually changes when joints are moved.
        self._pose_bg_pil = None
        self._pose_rest_joints = None
        self._pose_preview_verts = None

        # ── Clothing section state ──────────────────────────────────
        self._adj = None            # scipy.sparse vertex-adjacency matrix
        self._cloth_mask = None     # (N,) bool — current clothing selection
        self._cloth_drag_start = None
        # Wand flood-fill depth (max adjacency hops): S=30, M=80, L=200, XL=500
        self._cloth_wand_depth = 200
        # Airbrush (colour-smoothing brush) state.
        self._airbrush_radius = 30   # brush radius in canvas-buffer pixels
        self._airbrush_active = False
        # PER-TOOL sizes: each tool remembers its own S/M/L/XL choice.
        # wand/shell store flood-fill hop depth; airbrush/paint store radius
        # in buffer px; clone/heal store radius in MODEL units (unit sphere).
        self._tool_sizes = {"wand": 200, "shell": 200,
                            "airbrush": 30, "paint": 30,
                            "clone": 0.15, "heal": 0.12}
        # Clone-stamp state (ported from Mesh3D Studio's tools.py CloneStamp,
        # extended to work ACROSS models A↔B in Compare).
        self._clone_src = None       # ("A"|"B", np.array point in that model's space)
        self._clone_tanchor = None   # target anchor for running stroke delta
        self._clone_active = False
        # Parts (connected shells of model A) — hide / delete pieces.
        self._layers = None          # list of dicts {name, vmask, visible}
        self._layer_hidden = None    # bool per-vertex: True = hidden
        self._layers_panel = None
        # ── True non-destructive EDIT LAYERS (Photoshop-style) ──
        # Original mesh is locked at the bottom; each layer stores colour +
        # position DELTAS with its own visibility & opacity. Tools write to
        # the active layer via stroke-folding; render composites every frame.
        self._edit_layers = None     # list {name, visible, opacity, dpos, dcol}
        self._active_layer = 0
        self._orig_verts = None      # pristine bottom (positions)
        self._orig_vcol = None       # pristine bottom (colours)
        self._editlayers_panel = None
        self._stroke_v0 = None       # snapshot at stroke start (fold on release)
        self._stroke_c0 = None
        self._suppress_base_undo = False   # during edit-layer strokes

        self._section = "texture"   # texture | pose | clothing

        self._build_ui()

    # ══════════════════════════════════════════════════════════════════
    # UI
    # ══════════════════════════════════════════════════════════════════
    def _build_ui(self):
        self.grid_rowconfigure(3, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # ── section selector (Texture / Pose / Clothing) ────────────
        sec = ctk.CTkFrame(self, fg_color=BG_HEADER, corner_radius=0, height=40)
        sec.grid(row=0, column=0, sticky="ew"); sec.grid_propagate(False)
        secrow = ctk.CTkFrame(sec, fg_color="transparent")
        secrow.pack(fill="x", padx=14, pady=6)
        ctk.CTkLabel(secrow, text="🧊  MODEL EDITOR · 3D",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=CYAN).pack(side="left", padx=(0, 16))
        self._section_seg = ctk.CTkSegmentedButton(
            secrow, values=["Texture Patch", "Pose", "Clothing", "Compare"],
            command=self._on_section_change, width=400, height=26,
            font=ctk.CTkFont("Consolas", 9))
        self._section_seg.set("Texture Patch")
        self._section_seg.pack(side="left")

        self._harden_segmented(self._section_seg, self._on_section_change,
                               "section")

        # Task #56: Light/Dark — lives in the always-visible section-selector
        # row (not one of the per-section toolbars below) so it stays reachable
        # and applies no matter which of the 4 sections is active, and works
        # on whichever model is currently loaded as the primary (A) model.
        bright_frame = ctk.CTkFrame(secrow, fg_color="transparent")
        bright_frame.pack(side="right", padx=(0, 4))
        ctk.CTkLabel(bright_frame, text="☀ Light/Dark", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(0, 6))
        self.brightness_var = tk.DoubleVar(value=1.0)
        ctk.CTkSlider(bright_frame, from_=0.3, to=1.7, number_of_steps=28,
            width=110, variable=self.brightness_var,
            command=self._on_brightness_change).pack(side="left")
        self._bright_val_lbl = ctk.CTkLabel(bright_frame, text="100%",
            font=ctk.CTkFont("Consolas", 9), text_color=TEXT_DIM, width=34)
        self._bright_val_lbl.pack(side="left", padx=(6, 0))

        # Texture / Pose / Clothing each get their own toolbar stack,
        # all gridded into the same row=1/row=2 cells; _on_section_change
        # shows the active one and grid_remove()s the other two.
        self._texture_tb1 = ctk.CTkFrame(self, fg_color=BG_HEADER,
                                          corner_radius=0, height=56)
        self._texture_tb1.grid(row=1, column=0, sticky="ew")
        self._texture_tb1.grid_propagate(False)
        tb = self._texture_tb1
        row = ctk.CTkFrame(tb, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=9)

        ctk.CTkLabel(row, text="🩹  Texture",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=CYAN).pack(side="left")

        ctk.CTkButton(row, text="📂 Open Model…", width=130, height=32,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT, hover_color="#EAE8E0",
            corner_radius=4, command=self._open_model).pack(
            side="left", padx=(14, 6))

        # "Import Texture…" further along this row only fills the copy/paste
        # CLIPBOARD, so an image can be stamped onto PART of the model. That
        # is the wrong tool when you have a library of full-body texture
        # TEMPLATES (skin maps, outfit maps) and just want to wear one —
        # there was no way to replace the model's texture map wholesale.
        # This does that.
        #
        # Packed HERE, near the front, deliberately: this row already
        # overflows the Studio pane at its default width and Tk silently
        # clips whatever doesn't fit off the right edge (the same thing that
        # hid Preview Pose). Put the new primary action where it is always
        # reachable rather than where it reads most logically.
        self.apply_tex_btn = ctk.CTkButton(row, text="🎨 Apply Texture File…",
            width=170, height=32, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#E0F0F5", text_color=CYAN, hover_color="#D2E8F0",
            corner_radius=4, command=self._apply_texture_template)
        self.apply_tex_btn.pack(side="left", padx=(0, 6))

        # One-click loader for the user's own model library — no file dialog.
        self._build_my_models_menu(row)

        # Photo → 3D: pick one or more photos of the same subject and turn
        # them into a colored mesh (TripoSR via aria_photo3d), loaded right
        # back into this editor.
        ctk.CTkButton(row, text="📷 Photo → 3D", width=120, height=32,
            font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#EAE1F2", text_color=PURPLE, hover_color="#E0D4EE",
            corner_radius=4, command=self._open_photo3d).pack(
            side="left", padx=(0, 6))

        # Bring a standalone texture/pattern image file (not a full 3D
        # model) in as the Copy/Paste clipboard, so it can be pasted onto
        # the loaded model's own surface with the existing feathered
        # blend + Apply to Model, exactly like a copied patch would be.
        # Previously the ONLY way pixels got onto a model was "Open
        # Model…" (which only accepts mesh files) or sampling a patch
        # from the model's own already-loaded texture — an external
        # image file (e.g. a skin/pattern swatch sitting in a folder)
        # had no way in at all.
        ctk.CTkButton(row, text="🖼 Import Texture…", width=140, height=32,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT, hover_color="#EAE8E0",
            corner_radius=4, command=self._import_texture_file).pack(
            side="left", padx=(0, 6))


        self.cut_btn = ctk.CTkButton(row, text="✂ Cut", width=70,
            height=32, font=ctk.CTkFont("Consolas", 9),
            fg_color="#F2E4E4", text_color=ERR, hover_color="#F2E4E4",
            corner_radius=4, state="disabled", command=self._cut_patch)
        self.cut_btn.pack(side="left", padx=(8, 0))

        self.copy_btn = ctk.CTkButton(row, text="⧉ Copy", width=80,
            height=32, font=ctk.CTkFont("Consolas", 9),
            fg_color="#E4EFE7", text_color=GREEN, hover_color="#D6E8DB",
            corner_radius=4, state="disabled", command=self._copy_patch)
        self.copy_btn.pack(side="left", padx=(8, 0))

        self.paste_btn = ctk.CTkButton(row, text="📋 Paste", width=80,
            height=32, font=ctk.CTkFont("Consolas", 9),
            fg_color="#ECE4F2", text_color=PURPLE, hover_color="#ECE4F2",
            corner_radius=4, state="disabled", command=self._paste_patch)
        self.paste_btn.pack(side="left", padx=(8, 0))

        self.undo_btn = ctk.CTkButton(row, text="↶ Undo", width=80,
            height=32, font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT, hover_color="#EAE8E0",
            corner_radius=4, state="disabled", command=self._undo)
        self.undo_btn.pack(side="left", padx=(8, 0))

        self.save_btn = ctk.CTkButton(row, text="💾 Save Texture", width=120,
            height=32, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#F2E9D8", text_color=AMBER, hover_color="#F2E9D8",
            corner_radius=4, state="disabled", command=self._save_texture)
        self.save_btn.pack(side="right")

        self.apply_btn = ctk.CTkButton(row, text="🧊 Apply to Model",
            width=130, height=32, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#E0F0F5", text_color=CYAN, hover_color="#E0F0F5",
            corner_radius=4, state="disabled", command=self._apply_to_model)
        self.apply_btn.pack(side="right", padx=(0, 8))

        feather_frame = ctk.CTkFrame(row, fg_color="transparent")
        feather_frame.pack(side="right", padx=(0, 16))
        ctk.CTkLabel(feather_frame, text="Feather", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(0, 6))
        self.feather_var = tk.IntVar(value=12)
        ctk.CTkSlider(feather_frame, from_=0, to=48, number_of_steps=48,
            width=100, variable=self.feather_var).pack(side="left")

        # ── toolbar row 2: mode + wand tolerance + stretch + suggest ──
        self._texture_tb2 = ctk.CTkFrame(self, fg_color=BG_HEADER,
                                          corner_radius=0, height=48)
        self._texture_tb2.grid(row=2, column=0, sticky="ew")
        self._texture_tb2.grid_propagate(False)
        tb2 = self._texture_tb2
        row2 = ctk.CTkFrame(tb2, fg_color="transparent")
        row2.pack(fill="x", padx=14, pady=8)

        ctk.CTkLabel(row2, text="Tool:", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(0, 6))
        self._mode_seg = ctk.CTkSegmentedButton(
            row2, values=["Orbit", "Magic Wand", "Box Select",
                          "Dest (click)", "Stretch (drag)"],
            command=self._on_mode_change, width=420, height=26,
            font=ctk.CTkFont("Consolas", 9))
        self._mode_seg.set("Orbit")
        self._mode_seg.pack(side="left")
        self._harden_segmented(self._mode_seg, self._on_mode_change, "texture-mode")

        wand_frame = ctk.CTkFrame(row2, fg_color="transparent")
        wand_frame.pack(side="left", padx=(18, 0))
        ctk.CTkLabel(wand_frame, text="Wand tolerance", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(0, 6))
        self.tolerance_var = tk.IntVar(value=28)
        ctk.CTkSlider(wand_frame, from_=4, to=80, number_of_steps=38,
            width=90, variable=self.tolerance_var).pack(side="left")

        self.suggest_btn = ctk.CTkButton(row2, text="🔍 Suggest Areas",
            width=140, height=30, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#FBEFD9", text_color=AMBER, hover_color="#F6E6C4",
            corner_radius=4, state="disabled", command=self._suggest_areas)
        self.suggest_btn.pack(side="right")

        stretch_frame = ctk.CTkFrame(row2, fg_color="transparent")
        stretch_frame.pack(side="right", padx=(0, 18))
        ctk.CTkLabel(stretch_frame, text="strength", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(12, 6))
        self.stretch_strength_var = tk.DoubleVar(value=0.6)
        ctk.CTkSlider(stretch_frame, from_=0.1, to=1.0, number_of_steps=18,
            width=80, variable=self.stretch_strength_var).pack(side="left")
        ctk.CTkLabel(stretch_frame, text="radius", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(12, 6))
        self.stretch_radius_var = tk.IntVar(value=40)
        ctk.CTkSlider(stretch_frame, from_=10, to=120, number_of_steps=22,
            width=80, variable=self.stretch_radius_var).pack(side="left")

        # ── Pose toolbar (row 1) ───────────────────────────────────────
        self._pose_tb1 = ctk.CTkFrame(self, fg_color=BG_HEADER,
                                       corner_radius=0, height=56)
        self._pose_tb1.grid(row=1, column=0, sticky="ew")
        self._pose_tb1.grid_propagate(False)
        prow = ctk.CTkFrame(self._pose_tb1, fg_color="transparent")
        prow.pack(fill="x", padx=14, pady=9)
        ctk.CTkLabel(prow, text="🦴  Pose",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=CYAN).pack(side="left")
        ctk.CTkButton(prow, text="📂 Open Model…", width=130, height=32,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT, hover_color="#EAE8E0",
            corner_radius=4, command=self._open_model).pack(
            side="left", padx=(14, 6))
        # The rig auto-fits the moment you open this Pose tab; this button
        # is for re-fitting on demand (e.g. after loading a new model, or
        # if you want to re-run the fit).
        self.fit_rig_btn = ctk.CTkButton(prow, text="🦴 Fit Rig",
            width=100, height=32, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#EAE1F2", text_color=PURPLE, hover_color="#E0D4EE",
            corner_radius=4, command=self._refit_rig)
        self.fit_rig_btn.pack(side="left", padx=(10, 0))
        # "Preview Pose" is the one button this whole mode exists for — it is
        # the only way to see a drag actually deform the mesh. It used to be
        # packed side="right", so when the Studio pane is narrow (its default
        # on a 1080p-class screen) Tk simply clipped it off the edge along
        # with Save Rig and Apply to Model: no wrap, no scroll, no way to
        # reach it. Dragging a joint then told the user to "click Preview
        # Pose" for a button that was not on screen. Pack it on the LEFT next
        # to Fit Rig so the primary action is always visible; the optional
        # ones can be the ones that clip.
        # NOT state="disabled". A CustomTkinter button in the disabled state
        # swallows the click silently — no command, no feedback, nothing in
        # the log. Whenever the enable step was missed for any reason, the
        # symptom was "Preview Pose does nothing", which is indistinguishable
        # from a broken feature and is exactly what was reported. Confirmed
        # by binding a raw <Button-1> probe on the toplevel: the click DID
        # land on this widget (…!ctkframe4.!ctkframe.!ctkbutton3.!label) and
        # the command still never ran.
        #
        # The handler already guards properly — _preview_pose returns with
        # "No rig — open a model first." when there is nothing to pose — so
        # keeping the button live costs nothing and always tells the user
        # what is going on instead of ignoring them.
        self.preview_pose_btn = ctk.CTkButton(prow, text="▶ Preview Pose",
            width=120, height=32, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#E3F0E8", text_color=GREEN, hover_color="#D0E5D8",
            corner_radius=4, command=self._preview_pose)
        self.preview_pose_btn.pack(side="left", padx=(10, 0))
        ctk.CTkLabel(prow, text="Auto-fits on open. Drag dots, then Preview Pose.",
            font=ctk.CTkFont("Consolas", 9), text_color=TEXT_DIM).pack(
            side="left", padx=(14, 0))
        self.fingers_btn = ctk.CTkButton(prow, text="🖐 Fingers", width=90,
            height=32, font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT, hover_color="#EAE8E0",
            corner_radius=4, command=self._toggle_pose_fingers)
        self.fingers_btn.pack(side="left", padx=(10, 0))
        self.reset_pose_btn = ctk.CTkButton(prow, text="↺ Reset",
            width=80, height=32, font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT, hover_color="#EAE8E0",
            corner_radius=4, state="disabled", command=self._reset_pose)
        self.reset_pose_btn.pack(side="right", padx=(0, 8))
        self.save_rig_btn = ctk.CTkButton(prow, text="💾 Save Rig",
            width=110, height=32, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#F2E9D8", text_color=AMBER, hover_color="#F2E9D8",
            corner_radius=4, state="disabled", command=self._save_rig)
        self.save_rig_btn.pack(side="right", padx=(0, 8))
        self.apply_pose_btn = ctk.CTkButton(prow, text="🧊 Apply to Model",
            width=130, height=32, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#E0F0F5", text_color=CYAN, hover_color="#E0F0F5",
            corner_radius=4, state="disabled", command=self._apply_pose_to_model)
        self.apply_pose_btn.pack(side="right", padx=(0, 8))

        # DIAGNOSTIC: Preview Pose / Fit Rig never fire their command, while
        # "Open Model…" — same parent, same row, same pack side — fires every
        # time. Log every raw Button-1 that Tk delivers anywhere under this
        # row, with the widget it landed on, so we can tell whether the event
        # reaches the button at all or is being routed somewhere else.
        # ── surface swallowed callback errors ────────────────────────────
        # Tk's default report_callback_exception prints to stderr, and ARIA
        # runs with a hidden console (WindowStyle 0 in ARIA_Launch.vbs), so
        # ANY exception raised inside a widget callback vanished completely:
        # the widget would visually respond (a segmented button even moves
        # its highlight) while the handler died silently. That is how
        # "Preview Pose does nothing" and "the mode tab highlights but the
        # toolbar doesn't change" both looked like dead UI rather than
        # errors. Route it into render_debug.log instead.
        try:
            _top = self.winfo_toplevel()

            def _report_cb_exc(exc, val, tb, _t=_top):
                import traceback as _tbm
                _dbg("CALLBACK EXCEPTION:\n"
                     + "".join(_tbm.format_exception(exc, val, tb)))
            _top.report_callback_exception = _report_cb_exc
            _dbg("callback-exception hook installed")
        except Exception as _hook_err:
            _dbg(f"could not install callback-exception hook: {_hook_err}")

        # ── make the Pose buttons actually fire ──────────────────────────
        # Measured, not guessed: a <Button-1> probe bound on the toplevel
        # showed that clicking "Fit Rig" or "Preview Pose" DOES deliver the
        # event to the right widget —
        #     …!skinpatch3dpanel.!ctkframe4.!ctkframe.!ctkbutton3.!label
        # — and yet neither command ever ran (no log line, no status change,
        # no render request), while "📂 Open Model…", a sibling CTkButton in
        # this same row, fired every time. So CustomTkinter's own click
        # binding on these two buttons is not reaching their command.
        #
        # Rather than leave the one control this whole mode exists for at
        # the mercy of that, bind the handlers straight onto the button's
        # internal canvas and label. Guarded, because CTk's internals are
        # private and vary by version — if they ever move, the button just
        # falls back to CTk's own (possibly working) binding instead of
        # taking the panel down.
        def _force_click(btn, handler):
            bound = []
            for attr in ("_canvas", "_text_label"):
                w = getattr(btn, attr, None)
                if w is None:
                    continue
                try:
                    w.bind("<Button-1>", lambda _ev, h=handler: h(), add="+")
                    bound.append(attr)
                except Exception as _be:
                    _dbg(f"_force_click: {attr} bind failed ({_be})")
            _dbg(f"_force_click: bound {bound} on {btn.cget('text') if hasattr(btn,'cget') else btn}")

        try:
            _force_click(self.preview_pose_btn, self._preview_pose)
            _force_click(self.fit_rig_btn, self._refit_rig)
        except Exception as _fc_err:
            _dbg(f"_force_click: unavailable ({_fc_err})")

        # ── Clothing toolbar (row 1) ────────────────────────────────────
        self._cloth_tb1 = ctk.CTkFrame(self, fg_color=BG_HEADER,
                                        corner_radius=0, height=56)
        self._cloth_tb1.grid(row=1, column=0, sticky="ew")
        self._cloth_tb1.grid_propagate(False)
        crow = ctk.CTkFrame(self._cloth_tb1, fg_color="transparent")
        crow.pack(fill="x", padx=14, pady=9)
        ctk.CTkLabel(crow, text="👕  Clothing",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=CYAN).pack(side="left")
        ctk.CTkButton(crow, text="📂 Open Model…", width=130, height=32,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT, hover_color="#EAE8E0",
            corner_radius=4, command=self._open_model).pack(
            side="left", padx=(14, 6))
        self.cloth_remove_btn = ctk.CTkButton(crow, text="🗑 Remove",
            width=90, height=32, font=ctk.CTkFont("Consolas", 9),
            fg_color="#F2E4E4", text_color=ERR, hover_color="#F2E4E4",
            corner_radius=4, state="disabled", command=self._cloth_remove)
        self.cloth_remove_btn.pack(side="left", padx=(8, 0))
        self.cloth_recolor_btn = ctk.CTkButton(crow, text="🎨 Recolor",
            width=100, height=32, font=ctk.CTkFont("Consolas", 9),
            fg_color="#E4EFE7", text_color=GREEN, hover_color="#D6E8DB",
            corner_radius=4, state="disabled", command=self._cloth_recolor)
        self.cloth_recolor_btn.pack(side="left", padx=(8, 0))
        self.cloth_swap_btn = ctk.CTkButton(crow, text="🔁 Swap…",
            width=90, height=32, font=ctk.CTkFont("Consolas", 9),
            fg_color="#ECE4F2", text_color=PURPLE, hover_color="#ECE4F2",
            corner_radius=4, state="disabled", command=self._cloth_swap)
        self.cloth_swap_btn.pack(side="left", padx=(8, 0))
        self.cloth_undo_btn = ctk.CTkButton(crow, text="↶ Undo", width=80,
            height=32, font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT, hover_color="#EAE8E0",
            corner_radius=4, state="disabled", command=self._cloth_undo)
        self.cloth_undo_btn.pack(side="left", padx=(8, 0))
        self.apply_cloth_btn = ctk.CTkButton(crow, text="🧊 Apply to Model",
            width=130, height=32, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#E0F0F5", text_color=CYAN, hover_color="#E0F0F5",
            corner_radius=4, state="disabled", command=self._apply_cloth_to_model)
        self.apply_cloth_btn.pack(side="right", padx=(0, 8))

        # ── Clothing toolbar row 2: mode + tolerance + brush size ────────
        # Two sub-rows stacked inside a taller frame so buttons don't clip.
        self._cloth_tb2 = ctk.CTkFrame(self, fg_color=BG_HEADER,
                                        corner_radius=0, height=86)
        self._cloth_tb2.grid(row=2, column=0, sticky="ew")
        self._cloth_tb2.grid_propagate(False)

        # Sub-row A: tool selector + wand tolerance
        crow2 = ctk.CTkFrame(self._cloth_tb2, fg_color="transparent")
        crow2.pack(fill="x", padx=14, pady=(6, 0))
        ctk.CTkLabel(crow2, text="Tool:", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(0, 6))
        # BUILD-1338: "Shell" = Blender-style Select Linked. Selects by mesh
        # CONNECTIVITY only (ignores color entirely), so one click grabs an
        # entire garment shell — patterned/floral textures fragment the
        # color-based Magic Wand into useless 3-to-400-vertex selections.
        self._cloth_mode_seg = ctk.CTkSegmentedButton(
            crow2, values=["Orbit", "Magic Wand", "Shell", "Move (drag)",
                           "Airbrush", "Paint", "Clone", "Heal"],
            command=self._on_cloth_mode_change, width=560, height=26,
            font=ctk.CTkFont("Consolas", 9))
        self._cloth_mode_seg.set("Orbit")
        self._cloth_mode_seg.pack(side="left")
        self._harden_segmented(self._cloth_mode_seg, self._on_cloth_mode_change, "cloth-mode")
        cwand_frame = ctk.CTkFrame(crow2, fg_color="transparent")
        cwand_frame.pack(side="left", padx=(10, 0))
        ctk.CTkLabel(cwand_frame, text="Tolerance", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(0, 4))
        self.cloth_tolerance_var = tk.IntVar(value=24)
        ctk.CTkSlider(cwand_frame, from_=4, to=80, number_of_steps=38,
            width=70, variable=self.cloth_tolerance_var).pack(side="left")

        # Sub-row B: brush size buttons (S/M/L/XL control flood-fill depth)
        crow2b = ctk.CTkFrame(self._cloth_tb2, fg_color="transparent")
        crow2b.pack(fill="x", padx=14, pady=(2, 4))
        ctk.CTkLabel(crow2b, text="Brush:", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(0, 6))
        self._wand_size_btns = {}
        for _lbl, _depth in [("S", 30), ("M", 80), ("L", 200), ("XL", 500)]:
            btn = ctk.CTkButton(crow2b, text=_lbl, width=36, height=22,
                font=ctk.CTkFont("Consolas", 9),
                fg_color=BORDER, text_color=TEXT, hover_color="#EAE8E0",
                corner_radius=4,
                command=lambda d=_depth: self._set_wand_depth(d)
            )
            btn.pack(side="left", padx=2)
            self._wand_size_btns[_lbl] = btn

        # Skin-tone palette for the Paint tool (click a swatch, then drag on
        # the model to lay that tone down; the Airbrush blends, Paint applies).
        ctk.CTkLabel(crow2b, text="   Skin:", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(8, 4))
        self._skin_swatches = [
            ("Porcelain", (247, 224, 201)),
            ("Fair",      (238, 202, 176)),
            ("Light",     (224, 180, 150)),
            ("Medium",    (206, 158, 123)),
            ("Tan",       (181, 133, 97)),
            ("Brown",     (146, 102, 70)),
            ("Deep",      (104, 71, 49)),
        ]
        self._paint_color = self._skin_swatches[3][1]   # default: Medium
        self._skin_btns = []
        for _name, _rgb in self._skin_swatches:
            hexc = "#%02X%02X%02X" % _rgb
            b = ctk.CTkButton(crow2b, text="", width=20, height=20,
                fg_color=hexc, hover_color=hexc, corner_radius=3,
                border_width=2,
                border_color=("#FFFFFF" if _rgb == self._paint_color else BORDER),
                command=lambda c=_rgb: self._set_paint_color(c))
            b.pack(side="left", padx=1)
            self._skin_btns.append((b, _rgb))

        # BUILD-1338: "Apply to Model" only works for models handed over
        # in-memory by the Model Viewer (it needs an apply_callback); a
        # model opened from disk via "Open Model…" left NO way to persist
        # mesh edits at all. Save Model… exports the current edited
        # geometry (verts/UVs/faces) to a new .obj next to the original.
        # Lives on this row because row 1 is full — packing it there
        # clipped it off the right edge.
        self.save_model_btn = ctk.CTkButton(crow2b, text="💾 Save Model…",
            width=120, height=22, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#E4EFE7", text_color=GREEN, hover_color="#D6E8DB",
            corner_radius=4, command=self._save_model_obj)
        self.save_model_btn.pack(side="right", padx=(0, 8))

        self._cloth_mode = "orbit"

        # ── Compare toolbar (row 1): two models side by side + transfer ──
        # Model A is the one already open (left). "Load B" opens a second
        # model (right). Box-drag over a part of A selects it; Copy Part →
        # Paste → B grafts that geometry (with its colours) onto B.
        self._compare_tb1 = ctk.CTkFrame(self, fg_color=BG_HEADER,
                                          corner_radius=0, height=94)
        self._compare_tb1.grid(row=1, column=0, sticky="ew")
        self._compare_tb1.grid_propagate(False)
        # Row 1: title + loaders + A|B|Both toggle.
        cmp_row = ctk.CTkFrame(self._compare_tb1, fg_color="transparent")
        cmp_row.pack(fill="x", padx=14, pady=(8, 2))
        ctk.CTkLabel(cmp_row, text="🔀  Compare / Transfer",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=CYAN).pack(side="left")
        ctk.CTkButton(cmp_row, text="📂 Load A…", width=95, height=32,
            font=ctk.CTkFont("Consolas", 9), fg_color=BORDER, text_color=TEXT,
            hover_color="#EAE8E0", corner_radius=4,
            command=self._compare_load_a).pack(side="left", padx=(14, 4))
        ctk.CTkButton(cmp_row, text="📂 Load B…", width=95, height=32,
            font=ctk.CTkFont("Consolas", 9), fg_color=BORDER, text_color=TEXT,
            hover_color="#EAE8E0", corner_radius=4,
            command=self._compare_load_b).pack(side="left", padx=(0, 6))
        self._build_my_models_menu(cmp_row)   # one-click loader (also here)
        import tkinter as _tkg
        self._gpu_var = _tkg.BooleanVar(value=False)
        ctk.CTkCheckBox(cmp_row, text="⚡ GPU", variable=self._gpu_var,
            width=20, checkbox_width=15, checkbox_height=15,
            font=ctk.CTkFont("Consolas", 9, "bold"), text_color=GREEN,
            command=self._toggle_gpu).pack(side="left", padx=(10, 0))
        # View toggle: flip between one model and two (A | B | Both).
        self._cmp_view = "both"
        self._cmp_view_seg = ctk.CTkSegmentedButton(
            cmp_row, values=["A", "B", "Both"],
            command=self._compare_set_view, width=180, height=30,
            font=ctk.CTkFont("Consolas", 11, "bold"))
        self._cmp_view_seg.set("Both")
        self._cmp_view_seg.pack(side="left", padx=(12, 0))
        self._harden_segmented(self._cmp_view_seg, self._compare_set_view, "compare-view")
        # Manual orientation fix — one click rights an upside-down import
        # (some FBX/glTF conversions come in flipped). Flips A and B together.
        ctk.CTkButton(cmp_row, text="⭥ Flip", width=64, height=30,
            font=ctk.CTkFont("Consolas", 10, "bold"),
            fg_color=BORDER, text_color=TEXT, hover_color="#EAE8E0",
            corner_radius=4, command=self._compare_flip).pack(
            side="left", padx=(10, 0))
        # Row 2: hint (left) + Copy / Cut / Paste / Save action buttons (right).
        cmp_row2 = ctk.CTkFrame(self._compare_tb1, fg_color="transparent")
        cmp_row2.pack(fill="x", padx=14, pady=(0, 8))
        ctk.CTkLabel(cmp_row2,
            text="Drag part of A:",
            font=ctk.CTkFont("Consolas", 9), text_color=TEXT_DIM).pack(
            side="left", padx=(2, 0))
        # Task #60: Rectangle (the original box-drag) or freehand Lasso —
        # both end up in the same self._cmp_sel_verts mask, so Copy/Cut/
        # Paste -> B work identically afterward no matter which shape made
        # the selection (see _compare_lasso_select's docstring).
        self._cmp_select_seg = ctk.CTkSegmentedButton(
            cmp_row2, values=["Rectangle", "Lasso"],
            command=self._compare_set_select_mode, width=150, height=24,
            font=ctk.CTkFont("Consolas", 9))
        self._cmp_select_seg.set("Rectangle")
        self._cmp_select_seg.pack(side="left", padx=(6, 0))
        self._harden_segmented(self._cmp_select_seg, self._compare_set_select_mode, "compare-select")
        ctk.CTkLabel(cmp_row2, text="or",
            font=ctk.CTkFont("Consolas", 9), text_color=TEXT_DIM).pack(
            side="left", padx=(8, 0))
        # One-click whole-limb selection on model A (no rig needed — selects
        # by region of A's own bounding box; refine with a box-drag after).
        self._cmp_limb_menu = ctk.CTkOptionMenu(
            cmp_row2, values=["Head", "Torso", "Left arm", "Right arm",
                              "Both arms", "Left leg", "Right leg",
                              "Both legs", "Whole body"],
            command=self._compare_select_limb, width=120, height=28,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT, button_color=CYAN,
            button_hover_color="#C96442")
        self._cmp_limb_menu.set("🦴 Select limb")
        self._cmp_limb_menu.pack(side="left", padx=(8, 0))
        self.cmp_save_btn = ctk.CTkButton(cmp_row2, text="💾 Save B…",
            width=100, height=32, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#E4EFE7", text_color=GREEN, hover_color="#D6E8DB",
            corner_radius=4, state="disabled", command=self._compare_save_b)
        self.cmp_save_btn.pack(side="right", padx=(0, 2))
        self.cmp_paste_btn = ctk.CTkButton(cmp_row2, text="📋 Paste → B",
            width=110, height=32, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#ECE4F2", text_color=PURPLE, hover_color="#ECE4F2",
            corner_radius=4, state="disabled", command=self._compare_paste)
        self.cmp_paste_btn.pack(side="right", padx=(0, 8))
        self.cmp_cut_btn = ctk.CTkButton(cmp_row2, text="✂ Cut Part",
            width=100, height=32, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#F2E4E4", text_color=ERR, hover_color="#F2E4E4",
            corner_radius=4, state="disabled", command=self._compare_cut_part)
        self.cmp_cut_btn.pack(side="right", padx=(0, 8))
        self.cmp_copy_btn = ctk.CTkButton(cmp_row2, text="⧉ Copy Part",
            width=110, height=32, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#E4EFE7", text_color=GREEN, hover_color="#D6E8DB",
            corner_radius=4, state="disabled", command=self._compare_copy_part)
        self.cmp_copy_btn.pack(side="right", padx=(0, 8))

        # side-by-side state: model B lives beside A; copy a part of A → B.
        self._mb_verts = None
        self._mb_faces = None
        self._mb_vcol  = None
        self._mb_label = None
        self._part_clip = None      # copied part {verts,faces,vcol,rel}
        self._cmp_sel_verts = None  # bool mask over A's verts
        self._cmp_nA = 0
        self._CMP_GAP = 2.4         # world-X gap between A (left) and B (right)
        self._cmp_select_mode = "rect"   # "rect" | "lasso" (Task #60)
        self._cmp_lasso_pts = []         # freehand canvas (x,y) points mid-drag

        # ── canvas + status ──────────────────────────────────────────
        self.canvas = tk.Canvas(self, bg=BG_CODE, highlightthickness=0,
                                 cursor="crosshair")
        self.canvas.grid(row=3, column=0, sticky="nsew")
        self.canvas.bind("<ButtonPress-1>",   lambda e: self._on_press(e, 1))
        self.canvas.bind("<B1-Motion>",       lambda e: self._on_drag(e, 1))
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._on_release(e, 1))
        self.canvas.bind("<ButtonPress-3>",   lambda e: self._on_press(e, 3))
        self.canvas.bind("<B3-Motion>",       lambda e: self._on_drag(e, 3))
        self.canvas.bind("<ButtonRelease-3>", lambda e: self._on_release(e, 3))
        self.canvas.bind("<MouseWheel>", self._on_scroll)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        # ── nav pad: pan arrows + rotate-left/right buttons ────────────
        # Discrete click-to-nudge controls for orbiting/panning the model,
        # for anyone who'd rather click than drag on the canvas itself.
        # Mirrors the nav pad already shipped in the Model Viewer.
        navpad = ctk.CTkFrame(self, fg_color="#23211D", corner_radius=8,
            border_width=1, border_color="#3A372F")
        navpad.place(in_=self.canvas, relx=0.0, rely=1.0, anchor="sw",
                      x=14, y=-14)

        def _navbtn(parent, text, cmd, col, row):
            b = ctk.CTkButton(parent, text=text, width=30, height=28,
                font=ctk.CTkFont("Consolas", 13, "bold"),
                fg_color="#3A372F", text_color="#D8D5CC",
                hover_color="#4A4638", corner_radius=5,
                command=cmd)
            b.grid(row=row, column=col, padx=2, pady=2)
            return b

        nav_pan_grid = ctk.CTkFrame(navpad, fg_color="transparent")
        nav_pan_grid.pack(side="left", padx=(6, 4), pady=6)
        ctk.CTkLabel(nav_pan_grid, text="move", font=ctk.CTkFont("Consolas", 8),
            text_color="#8A8676").grid(row=0, column=0, columnspan=3)
        _navbtn(nav_pan_grid, "▲", lambda: self._nudge_pan(0, 1),  1, 1)
        _navbtn(nav_pan_grid, "◀", lambda: self._nudge_pan(-1, 0), 0, 2)
        _navbtn(nav_pan_grid, "▶", lambda: self._nudge_pan(1, 0),  2, 2)
        _navbtn(nav_pan_grid, "▼", lambda: self._nudge_pan(0, -1), 1, 3)

        # Full two-axis spin pad (Task #96 follow-up): up/down arrows pitch
        # the model (rotate on the X axis, like tipping it forward/back),
        # left/right arrows yaw it (rotate on the Y axis) — together giving
        # a full 360-degree spin on both axes via clicks, separate from the
        # move (pan) pad above. Matches the reference control scheme the
        # user pointed to (4-way spin + 4-way move, as distinct pads).
        nav_rot_grid = ctk.CTkFrame(navpad, fg_color="transparent")
        nav_rot_grid.pack(side="left", padx=(4, 6), pady=6)
        ctk.CTkLabel(nav_rot_grid, text="spin", font=ctk.CTkFont("Consolas", 8),
            text_color="#8A8676").grid(row=0, column=0, columnspan=3)
        _navbtn(nav_rot_grid, "▲", lambda: self._nudge_pitch(1),  1, 1)
        _navbtn(nav_rot_grid, "◀", lambda: self._nudge_rotate(1),  0, 2)
        _navbtn(nav_rot_grid, "▶", lambda: self._nudge_rotate(-1), 2, 2)
        _navbtn(nav_rot_grid, "▼", lambda: self._nudge_pitch(-1), 1, 3)

        # ── FLOATING TOOL PALETTE (Photoshop-style) ────────────────────
        # A slim, dark, draggable icon toolbar floating over the viewport:
        # grip row to drag it anywhere, «» toggles single ↔ double column
        # (like Photoshop's toolbar), one icon per tool, per-tool S/M/L/XL
        # size row underneath. Icons switch section + tool in one click.
        self._build_float_palette()

        status_row = ctk.CTkFrame(self, fg_color="transparent")
        status_row.grid(row=4, column=0, sticky="ew", padx=12, pady=(2, 8))
        status_row.grid_columnconfigure(0, weight=1)
        self.status_var = tk.StringVar(
            value="  Open a model to start. Orbit to find an angle, then "
                  "switch tool to Magic Wand or Box Select.")
        self.status = tk.Entry(
            status_row, textvariable=self.status_var,
            font=("Consolas", 9), fg=TEXT_DIM, bg=BG_MAIN, relief="flat",
            borderwidth=0, highlightthickness=0, state="readonly",
            readonlybackground=BG_MAIN)
        self.status.grid(row=0, column=0, sticky="ew")

    def _on_mode_change(self, choice):
        self._mode = {
            "Orbit": "orbit", "Magic Wand": "wand", "Box Select": "box",
            "Dest (click)": "dest", "Stretch (drag)": "stretch",
        }.get(choice, "orbit")
        cursor = "fleur" if self._mode == "orbit" else "crosshair"
        self.canvas.configure(cursor=cursor)

    def _on_cloth_mode_change(self, choice):
        self._cloth_mode = {
            "Orbit": "orbit", "Magic Wand": "wand", "Shell": "shell",
            "Move (drag)": "move", "Airbrush": "airbrush", "Paint": "paint",
            "Clone": "clone", "Heal": "heal",
        }.get(choice, "orbit")
        cursor = "fleur" if self._cloth_mode == "orbit" else "crosshair"
        self.canvas.configure(cursor=cursor)
        if self._cloth_mode == "airbrush":
            self._set_status(
                "Airbrush: drag over patchy skin — it samples the nearby "
                "surface colour and blends it smooth. Brush S/M/L/XL = size.",
                CYAN)
        elif self._cloth_mode == "paint":
            self._set_status(
                "Paint: pick a skin swatch, then drag on the model to lay that "
                "tone down. Brush S/M/L/XL = size; Undo reverts.", CYAN)
        elif self._cloth_mode == "clone":
            self._set_status(
                "Clone stamp: Ctrl+click sets the SOURCE (crosshair origin) — "
                "on A or B. Then drag anywhere (same model or the other one) "
                "to stamp the source's shape + colour there. S/M/L/XL = size.",
                CYAN)
        elif self._cloth_mode == "heal":
            self._set_status(
                "Heal: drag over a rough patch/seam — the surface relaxes "
                "into its surroundings (shape and colour). S/M/L/XL = size.",
                CYAN)

    def _set_paint_color(self, rgb):
        """Choose the active Paint skin tone, highlight its swatch, and enter
        Paint mode so a swatch click is immediately usable."""
        self._paint_color = tuple(rgb)
        for b, c in getattr(self, "_skin_btns", []):
            try:
                b.configure(border_color=("#FFFFFF" if tuple(c) == tuple(rgb)
                                          else BORDER))
            except Exception:
                pass
        # Enter Paint mode DIRECTLY — don't depend on the segmented button's
        # .set() succeeding. Previously the mode-switch sat after .set() inside
        # one try/except, so if .set() ever hiccuped the mode stayed on Orbit
        # and dragging rotated the model instead of painting.
        self._cloth_mode = "paint"
        try:
            self._cloth_mode_seg.set("Paint")
        except Exception:
            pass
        try:
            self.canvas.configure(cursor="crosshair")
        except Exception:
            pass
        self._set_status(
            "Skin tone set, Paint tool active — drag on the model to paint.",
            GREEN)

    def _on_section_change(self, choice):
        self._section = {
            "Texture Patch": "texture", "Pose": "pose", "Clothing": "clothing",
            "Compare": "compare",
        }.get(choice, "texture")

        for w in (self._texture_tb1, self._texture_tb2):
            w.grid_remove()
        for w in (self._pose_tb1,):
            w.grid_remove()
        for w in (self._cloth_tb1, self._cloth_tb2):
            w.grid_remove()
        for w in (self._compare_tb1,):
            w.grid_remove()

        if self._section == "texture":
            self._texture_tb1.grid()
            self._texture_tb2.grid()
        elif self._section == "pose":
            self._pose_tb1.grid()
            self._ensure_rig_built()
        elif self._section == "clothing":
            self._cloth_tb1.grid()
            self._cloth_tb2.grid()
            self._ensure_adjacency_built()
        elif self._section == "compare":
            self._compare_tb1.grid()
            self._cmp_sel_verts = None
            self.cmp_paste_btn.configure(
                state="normal" if (self._part_clip is not None
                                   and self._mb_verts is not None)
                else "disabled")
            self._set_status(
                "Compare: A is the model you have open (left). Load B to place "
                "a second model on the right, then box-drag a part of A, "
                "Copy/Cut → Paste → B.", AMBER)
        # If a second model (B) is loaded, make it clear that the single-model
        # tabs only show/edit model A — B has not been lost, it is just only
        # rendered in the Compare tab (where two models sit side by side).
        if self._section != "compare" and self._mb_verts is not None:
            self._set_status(
                f"'{choice}' edits one model (A) only — model B is safe, it is "
                "just shown in the Compare tab. Switch back to Compare to see "
                "both side by side.", AMBER)
        self._request_render()

    def _set_status(self, msg: str, colour: str = TEXT_DIM):
        """THE root cause behind 'magic wand/remove does nothing': this
        method is called ~44 times throughout this class (every wand
        selection, every Remove/Recolor/Swap, every load/error message)
        but was never defined anywhere in this file — every sibling panel
        (aria_model_viewer.py, aria_skin_patch.py) defines an equivalent
        _set_status, this one alone omitted it. Every call site raised
        AttributeError, and since they're invoked from inside Tkinter
        event callbacks and background threads, Tkinter/the thread just
        swallows the exception silently (prints to a console the user
        never sees). Concretely: _cloth_on_press called _set_status BEFORE
        self._request_render() on the success path, so the crash meant
        the selection was made internally (mask set, buttons enabled) but
        the screen never repainted to show it. _cloth_remove called
        _set_status BEFORE its own _request_render() too, so Remove
        actually mutated the mesh (dropped faces, collapsed boundary
        verts) but, again, the view never refreshed — exactly matching
        '...i even clicked on remove and nothing'. This single missing
        method, not just the missing highlight/drag-guard fixes above,
        is the primary explanation for both reported symptoms.
        Uses StringVar + plain tk.Entry (this panel's actual status
        widget, set up in _build_ui) rather than aria_model_viewer.py's
        CTkLabel pattern (.configure(text=..., text_color=...)) — that
        signature doesn't apply to a tk.Entry, which takes `fg` for color."""
        def _do():
            try:
                self.status_var.set(f"  {msg}")
            except Exception:
                pass
            try:
                self.status.configure(fg=colour)
            except Exception:
                pass
        try:
            self.after(0, _do)
        except Exception:
            pass

    # ══════════════════════════════════════════════════════════════════
    # LOADING
    # ══════════════════════════════════════════════════════════════════
    def _open_photo3d(self):
        """Pick 1+ photos and turn them into a colored 3D mesh via the
        TripoSR pipeline (aria_photo3d), then load the result here.

        One photo → a plausible single-view reconstruction. Several photos
        of the SAME subject/pose from different angles → the backend fuses
        them (and auto-falls back to the clearest single photo if they look
        pose-inconsistent). Colors come from the photos themselves."""
        try:
            import aria_photo3d
        except Exception as e:
            self._set_status(f"Photo → 3D engine unavailable: {e}", ERR)
            return
        if not aria_photo3d.is_available():
            self._set_status(
                "Photo → 3D needs the TripoSR model files, which aren't "
                "installed. Run aria_tripo_fetch.bat, then try again.", ERR)
            return
        paths = filedialog.askopenfilenames(
            title="Pick one or more photos of the same subject",
            filetypes=[("Images", "*.jpg *.jpeg *.png *.bmp *.webp"),
                       ("All files", "*.*")])
        if not paths:
            return
        paths = list(paths)
        n = len(paths)
        self._set_status(
            f"Building 3D model from {n} photo{'s' if n != 1 else ''}… "
            f"this runs on CPU and can take a few minutes.", AMBER)

        def _progress(msg):
            try:
                self.after(0, lambda m=msg: self._set_status(f"Photo → 3D: {m}", AMBER))
            except Exception:
                pass

        def _do():
            try:
                used, verify = [], {}
                # bake_texture=True → a real UV atlas painted with the
                # photo's own colors, so the mesh loads into this editor
                # already showing (and editable in) the photo colours.
                out_path = aria_photo3d.images_to_mesh(
                    paths, bake_texture=True, progress_cb=_progress,
                    used_paths_out=used, verification_out=verify)
            except Exception as e:
                self.after(0, lambda e=e: self._set_status(
                    f"Photo → 3D failed: {e}", ERR))
                return
            if not out_path or not os.path.exists(out_path):
                self.after(0, lambda: self._set_status(
                    "Photo → 3D produced no mesh — try a clearer, "
                    "single-subject photo on a plain background.", ERR))
                return
            used_n = len(used) if used else n
            note = (f"Built {os.path.basename(out_path)} from {used_n} "
                    f"photo{'s' if used_n != 1 else ''}. Opening…")
            if verify and not verify.get("ok", True):
                note += " (auto-checks flagged it — review the shape.)"
            self.after(0, lambda note=note: self._set_status(note, GREEN))
            # Load the colored mesh straight into this editor.
            self.after(0, lambda p=out_path: self.load_model(p))

        threading.Thread(target=_do, daemon=True).start()

    def _open_model(self):
        path = filedialog.askopenfilename(
            title="Open a textured model",
            filetypes=[
                ("3D models",
                 "*.obj *.glb *.gltf *.fbx *.ply *.stl *.dae "
                 "*.blend *.mtl *.atlo *.c4d *.max"),
                ("Common meshes", "*.obj *.glb *.gltf *.fbx *.ply *.stl"),
                ("Blender", "*.blend"),
                ("All files", "*.*")])
        if path:
            self.load_model(path)

    def _apply_texture_template(self):
        """Replace the model's ENTIRE texture map with an image file.

        This is the "I have a folder full of templates, put that one on"
        operation. It is deliberately different from _import_texture_file,
        which only loads an image into the patch clipboard for stamping a
        region: here the chosen image becomes the model's texture map, so
        the whole body re-skins at once.

        Two details make it actually work rather than appear to do nothing:

        * The image is resampled to the model's CURRENT texture dimensions.
          UVs address the map in 0..1, so a template of any size lands
          correctly as long as it is laid out for the same UV atlas.
        * self._loaded_vcol is cleared. Multi-material models (Genesis-8
          style .glb/.fbx) carry per-vertex colours baked at load time, and
          _rebake_colors returns those in preference to sampling the texture
          — so without clearing it, the new texture would be stored but the
          render would keep showing the old baked colours and the button
          would look broken.
        """
        if self.verts is None:
            self._set_status("Open a model first, then apply a texture.", AMBER)
            return
        if self.tex_uv is None:
            self._set_status(
                "This model has no UV map, so a texture template can't be "
                "wrapped onto it. Use the paint/airbrush tools instead.", ERR)
            return
        path = filedialog.askopenfilename(
            title="Choose a texture template",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp *.webp *.tga"),
                       ("All files", "*.*")])
        if not path:
            return
        try:
            img = Image.open(path).convert("RGBA")
        except Exception as e:
            self._set_status(f"Couldn't open that image: {e}", ERR)
            return

        old_w = old_h = None
        if self.arr is not None:
            old_h, old_w = self.arr.shape[:2]
            if img.size != (old_w, old_h):
                img = img.resize((old_w, old_h), Image.LANCZOS)

        if self.arr is not None:
            self._undo_stack.append(self.arr.copy())
            self.undo_btn.configure(state="normal")

        self.tex_image = img
        self.arr = np.array(img, dtype=np.uint8)
        self._loaded_vcol = None          # force a real texture re-sample
        self._rebake_colors()
        self._request_render()
        name = os.path.basename(path)
        size_note = (f" (resampled to {old_w}×{old_h} to match the model's "
                     f"UV map)" if old_w else "")
        self._set_status(
            f"Applied texture template '{name}'{size_note}. "
            f"Undo reverts it; 'Save Model…' bakes it in.", GREEN)

    def _import_texture_file(self):
        """Load a standalone image file (a texture/pattern swatch sitting
        in a folder, not a full 3D model) straight into the Copy/Paste
        clipboard — same _clip/_clip_mask that Copy fills from an
        on-model selection — so Dest (click) + Paste + Apply to Model
        work on it completely unchanged. This is what makes an external
        texture file usable at all; before this there was no way to get
        one onto a model short of it already being baked into a mesh
        file opened via Open Model…"""
        path = filedialog.askopenfilename(
            title="Import a texture image",
            filetypes=[("Images", "*.jpg *.jpeg *.png *.bmp *.webp *.tga"),
                       ("All files", "*.*")])
        if not path:
            return
        try:
            img = Image.open(path).convert("RGBA")
        except Exception as e:
            self._set_status(f"Couldn't open that image: {e}", ERR)
            return

        w, h = img.size
        if self.arr is not None:
            H, W = self.arr.shape[:2]
            # Leave room to actually position the paste — cap to 90% of
            # the model's own texture size, preserving aspect ratio,
            # instead of letting an oversized import immediately fail
            # every Dest point with "would go off the edge".
            max_w, max_h = max(int(W * 0.9), 8), max(int(H * 0.9), 8)
            if w > max_w or h > max_h:
                scale = min(max_w / w, max_h / h)
                img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))),
                                  Image.LANCZOS)
                w, h = img.size

        self._clip = np.array(img, dtype=np.uint8)
        self._clip_mask = np.ones((h, w), bool)
        self.paste_btn.configure(
            state="normal" if self._dest_pt is not None else "disabled")
        self._set_status(
            f"Imported {os.path.basename(path)} ({w}×{h}px) as the clipboard "
            f"patch — switch tool to 'Dest (click)', click where it should "
            f"go on the model, then Paste.", GREEN)

    # ══════════════════════════════════════════════════════════════════
    # MY MODELS — one-click loader over the user's own model library, so
    # they never fight the file dialog to open a real asset.
    # ══════════════════════════════════════════════════════════════════
    _MY_MODEL_ROOTS = [
        os.path.expanduser(r"~\Desktop\models"),
        os.path.expanduser(r"~\Desktop\3d models"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "modules", "assets", "models"),
    ]
    _MY_MODEL_EXTS = (".obj", ".fbx", ".glb", ".gltf", ".blend")

    def _build_my_models_menu(self, row):
        import customtkinter as _ctk
        if not hasattr(self, "_my_models_menus"):
            self._my_models_menus = []
            self._my_models_map = {}
        menu = _ctk.CTkOptionMenu(
            row, values=["📁 My Models…"], width=175, height=32,
            font=_ctk.CTkFont("Consolas", 9),
            dropdown_font=_ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT, button_color="#D8D3C8",
            button_hover_color="#C9C3B6", command=self._my_models_load)
        menu.set("📁 My Models…")
        menu.pack(side="left", padx=(0, 6))
        self._my_models_menus.append(menu)
        self._my_models_menu = menu
        # scan once (first menu built); later menus reuse the cached map
        if len(self._my_models_menus) == 1:
            threading.Thread(target=self._scan_my_models_bg,
                             daemon=True).start()
        elif self._my_models_map:
            vals = (["📁 My Models…", "🔄 Rescan"]
                    + list(self._my_models_map.keys()))
            menu.configure(values=vals)
            menu.set(f"📁 My Models ({len(self._my_models_map)})")

    def _scan_my_models(self):
        # Bounded os.walk (not recursive glob) so a huge/OneDrive tree can't
        # hang the scan: hard caps on dirs visited and models collected.
        found = {}
        MAX_DIRS = 4000
        MAX_MODELS = 300
        dirs_seen = 0
        for r in self._MY_MODEL_ROOTS:
            if not os.path.isdir(r):
                continue
            for base, subdirs, files in os.walk(r):
                dirs_seen += 1
                if dirs_seen > MAX_DIRS or len(found) >= MAX_MODELS:
                    break
                for fn in files:
                    if os.path.splitext(fn)[1].lower() not in self._MY_MODEL_EXTS:
                        continue
                    b = fn.lower()
                    if b.startswith(("photo3d_", "depth3d_", "_match",
                                     "_rp", "_tmp", "template", "models.")):
                        continue
                    f = os.path.join(base, fn)
                    try:
                        sz = os.path.getsize(f)
                    except OSError:
                        continue
                    if sz < 200 * 1024:            # skip stubs
                        continue
                    name = os.path.splitext(fn)[0]
                    parent = os.path.basename(base)
                    label = f"{name}  · {parent} · {sz/1048576.0:.0f}MB"
                    if label not in found:
                        found[label] = f
                        if len(found) >= MAX_MODELS:
                            break
        return dict(sorted(found.items(), key=lambda kv: kv[0].lower()))

    def _scan_my_models_bg(self):
        found = self._scan_my_models()
        self._my_models_map = found
        vals = ["📁 My Models…", "🔄 Rescan"] + list(found.keys())
        def _apply():
            for menu in getattr(self, "_my_models_menus", []):
                try:
                    menu.configure(values=vals)
                    menu.set(f"📁 My Models ({len(found)})")
                except Exception:
                    pass
        try:
            self.after(0, _apply)
        except Exception:
            pass

    def _my_models_load(self, choice):
        if not choice or choice.startswith("📁"):
            return
        if choice.startswith("🔄"):
            self._my_models_menu.set("📁 My Models (scanning…)")
            threading.Thread(target=self._scan_my_models_bg,
                             daemon=True).start()
            return
        path = self._my_models_map.get(choice)
        try:
            self._my_models_menu.set(f"📁 My Models ({len(self._my_models_map)})")
        except Exception:
            pass
        if path and os.path.isfile(path):
            self.load_model(path)
        else:
            self._set_status("That model file has moved or been deleted.",
                             AMBER)

    def load_model(self, path: str):
        """Load a model file directly (standalone use of this tool)."""
        try:
            size_mb = os.path.getsize(path) / (1024 * 1024)
        except OSError:
            size_mb = 0
        ext = os.path.splitext(path)[1].lower()
        if ext == ".blend":
            self._set_status(
                f"Converting {os.path.basename(path)} via Blender… "
                f"(first time can take a minute; result is cached).", AMBER)
        elif size_mb > 40:
            # Large OBJ/FBX files can take well over a minute to parse with
            # the pure-Python loader. Without this, the status bar just sat
            # on "Loading…" indistinguishably from being stuck, which is
            # exactly what looked like "won't open another model."
            self._set_status(
                f"Loading {os.path.basename(path)} ({size_mb:.0f} MB)… "
                f"large file, this can take a minute or more.", AMBER)
        else:
            self._set_status(f"Loading {os.path.basename(path)}…", AMBER)
        def _do():
            try:
                from aria_studio import (_load_mesh_from_file,
                                         _extract_uv_texture, prepare_model_path)
                # Resolve format first so we can surface a precise message
                # (Blender conversion note, companion-file redirect, or an
                # actionable error for proprietary .c4d/.max) instead of a
                # generic "unsupported or unreadable".
                try:
                    resolved, note = prepare_model_path(path)
                except ValueError as pe:
                    self.after(0, lambda pe=pe: self._set_status(str(pe), ERR))
                    return
                if note:
                    self.after(0, lambda note=note: self._set_status(note, AMBER))
                v, f, _c = _load_mesh_from_file(path)
                if v is not None and f is None and _c is not None:
                    # (points, None, splat_dict) — a Gaussian-splat point
                    # cloud. The editor is mesh/texture-based and can't edit
                    # a splat; the Model Viewer renders these instead.
                    self.after(0, lambda: self._set_status(
                        f"{os.path.basename(path)} is a Gaussian-splat point "
                        f"cloud, not an editable mesh — open it in the Model "
                        f"Viewer tab to see it.", AMBER))
                    return
                if v is None or f is None:
                    self.after(0, lambda: self._set_status(
                        f"Failed to load {os.path.basename(path)} — "
                        f"unsupported or unreadable.", ERR))
                    return
                img, uv = _extract_uv_texture(path)
                use_vcol = None
                if img is None or uv is None or len(uv) != len(v):
                    # No single editable texture (e.g. multi-material Genesis-8
                    # characters with separate body/hair/clothing textures).
                    # If the loader baked real PER-VERTEX colour from those
                    # parts, USE it so the model shows in full colour instead
                    # of the old grey placeholder. Texture-Patch painting then
                    # works on the per-vertex colour; a single UV atlas can't.
                    if _c is not None and getattr(_c, "ndim", 0) == 2 \
                            and len(_c) == len(v):
                        use_vcol = np.asarray(_c, np.float32)[:, :3]
                        img = Image.new("RGBA", (64, 64), (172, 172, 178, 255))
                        uv = np.zeros((len(v), 2), np.float32)
                        self.after(0, lambda: self._set_status(
                            f"{os.path.basename(path)} loaded in full colour "
                            f"(baked from its material textures).", GREEN))
                    else:
                        # BUILD-1340: untextured meshes must still LOAD.
                        img = Image.new("RGBA", (64, 64), (172, 172, 178, 255))
                        uv = np.zeros((len(v), 2), np.float32)
                        self.after(0, lambda: self._set_status(
                            f"{os.path.basename(path)} has no texture — loaded "
                            f"untextured (grey). Pose & Clothing tools work; "
                            f"Texture Patch has nothing to edit.", AMBER))
            except Exception as e:
                self.after(0, lambda e=e: self._set_status(f"Failed to load: {e}", ERR))
                return
            self.tex_path = path
            self._apply_callback = None
            self._source_label = None
            label = os.path.basename(path)
            self.after(0, lambda: self._finish_load(v, f, img, uv, label, None,
                                                    vert_colors=use_vcol))
        threading.Thread(target=_do, daemon=True).start()

    def load_model_data(self, verts, faces, tex_image, tex_uv, label,
                         apply_callback):
        """Fed in-memory from the Model Viewer's 'Send to Skin Patch'."""
        self.tex_path = None
        self._apply_callback = apply_callback
        self._source_label = label
        self._finish_load(verts, faces, tex_image.convert("RGBA"), tex_uv,
                           label, apply_callback)

    def _finish_load(self, verts, faces, tex_image, tex_uv, label, apply_cb,
                     vert_colors=None):
        self.verts = np.asarray(verts, np.float32)
        # Real per-vertex colour baked from a multi-material model's textures
        # (Genesis-8-style). When present it's used instead of sampling the
        # grey placeholder, so the model shows in full colour.
        self._loaded_vcol = (None if vert_colors is None
                             else np.asarray(vert_colors, np.float32)[:, :3])
        self.faces = np.asarray(faces, np.int32)
        # Position-welded vertex groups for smooth-normal lighting (fixes
        # the faceted/"hex block" look — see _weld_groups docstring).
        # Computed once at load, not per-frame: np.unique over ~200k rows
        # is too slow to redo on every render.
        self._vgroup = _weld_groups(self.verts)
        self.tex_uv = np.asarray(tex_uv, np.float32)
        self.tex_image = tex_image
        self.arr = np.array(tex_image, dtype=np.uint8)
        self.model_name = label
        self.apply_btn.configure(state="normal" if apply_cb else "disabled")
        self._undo_stack.clear()
        self._sel_mask = None
        self._clip = None
        self._clip_mask = None
        # PER-MODEL VERTEX STATE — must be cleared or it is applied to the
        # NEXT model's vertices. The Parts panel keeps a boolean vmask per
        # part and a combined _layer_hidden mask, and the edit-layer stack
        # keeps dpos/dcol deltas — all sized to the model they were built
        # from. Loading a different model left them in place, so the render
        # tried to index e.g. 212,866 vertices with a 34,642-long boolean
        # mask and every single render failed with
        #   "boolean index did not match indexed array along axis 0"
        # for EVERY model loaded after the first. Reset them here.
        self._layers = None
        self._layer_hidden = None
        self._edit_layers = None
        self._active_layer = 0
        # The Clothing tool's per-vertex selection is the one that actually
        # broke every load: _rebake_colors does out[self._cloth_mask], so a
        # 34,642-long mask left over from an earlier model was indexed
        # against the new model's 102,325 vertices and the render died on
        # EVERY frame ("size of axis is 102325 but size of corresponding
        # boolean axis is 34642"), for every model opened afterwards.
        self._cloth_mask = None
        # THE RIG IS PER-MODEL STATE TOO — and it was the one thing this
        # cleanup missed. _ensure_rig_built() begins with
        #     if self._rig is not None or self.verts is None: return
        # so once ANY model had been rigged, opening a different model kept
        # the FIRST model's skeleton: 66 joints at the first model's world
        # coordinates, drawn over and skinned onto a completely different
        # mesh. Visible as joint dots that don't touch the body at all —
        # floating above the head, none on the legs — and as poses that
        # deform the wrong region, because every capsule/weight belongs to
        # the previous character's proportions. "Fit Rig" fixed it only
        # because it explicitly sets self._rig = None first.
        #
        # Reset the rig and every snapshot derived from it, so the next
        # entry into the Pose section rebuilds against THIS model.
        self._rig = None
        self._pose_preview_verts = None
        self._pose_rest_pos = {}
        self._pose_rest_joints = None
        self._pose_rest_widx = None
        self._pose_rest_wval = None
        self._pose_rest_R = None
        self._drag_joint = None
        # Deliberately NOT disabling preview_pose_btn here — see the comment
        # on its construction. Disabling it made a missed re-enable look like
        # a dead button. The handlers guard on self._rig themselves.
        for _pb in ("reset_pose_btn", "save_rig_btn", "apply_pose_btn"):
            try:
                getattr(self, _pb).configure(state="disabled")
            except Exception:
                pass
        try:
            if getattr(self, "_layers_panel", None) is not None:
                self._layers_panel.destroy()
        except Exception:
            pass
        self._layers_panel = None
        # New model (A) → old vertex selection invalid; clipboard + B persist.
        self._cmp_sel_verts = None
        self._cmp_lasso_pts = []
        if hasattr(self, "cmp_paste_btn"):
            self.cmp_paste_btn.configure(
                state="normal" if (self._part_clip is not None
                                   and self._mb_verts is not None)
                else "disabled")
        for _b in ("cmp_copy_btn", "cmp_cut_btn"):
            if hasattr(self, _b):
                getattr(self, _b).configure(state="disabled")
        self._dest_pt = None
        self._suggestions = []
        self._adj = None          # reset adjacency for new model
        self.cut_btn.configure(state="disabled")
        self.copy_btn.configure(state="disabled")
        self.paste_btn.configure(state="disabled")
        self.undo_btn.configure(state="disabled")
        self.save_btn.configure(state="normal")
        self.suggest_btn.configure(state="normal")
        self.rot_y, self.rot_x = 0.5, 0.15
        # Auto-fit zoom so the figure fills the view instead of opening as a
        # tiny dot. The loader normalises the WHOLE scene bounding box, so a
        # .blend that ships a floor plane / scattered props leaves the actual
        # character tiny in the middle. Frame on the figure's own extent —
        # the 92nd-percentile radius from the centroid ignores stray floor/
        # prop verts. zoom ≈ 1.88/r puts that radius at ~0.42·view-height
        # (see the render projection: offset_px = r·zoom·H/4.48).
        try:
            ctr = (self.verts.max(0) + self.verts.min(0)) * 0.5
            rad = np.linalg.norm(self.verts - ctr, axis=1)
            # Fit the WHOLE model (head, feet, hands) with a margin. The old
            # 92nd-percentile radius left the outer ~8% of the mesh — exactly
            # the head top, feet and fingertips — outside the view, so they
            # got sliced off at the edges. Use the near-max (99.5th pct, still
            # robust to a stray vertex) so nothing is clipped.
            r_char = float(np.percentile(rad, 99.5))
            self.zoom = float(np.clip(1.9 / max(r_char, 0.05), 0.15, 40.0))
        except Exception:
            self.zoom = 1.6
        self.pan_x = self.pan_y = 0.0
        self._rebake_colors()
        # Task #56: each newly loaded model starts at its own true baked
        # colours — reset the Light/Dark slider (state + widget) to neutral
        # rather than carrying over the previous model's multiplier, which
        # would leave the slider showing e.g. 150% while the freshly baked
        # _base_vcol/_pristine_vcol pair (equal, ratio 1.0) actually renders
        # at neutral brightness — a display/state mismatch.
        self._brightness = 1.0
        if hasattr(self, "brightness_var"):
            self.brightness_var.set(1.0)
        if hasattr(self, "_bright_val_lbl"):
            self._bright_val_lbl.configure(text="100%")
        self._set_status(
            f"[BUILD-1340] {label} · {self.tex_image.width}×{self.tex_image.height} "
            f"texture — orbit to find an angle, then pick a tool.", GREEN)
        self._request_render()
        # Build adjacency now if we're already in the Clothing section so
        # Magic Wand works immediately without needing a tab-switch first.
        if self._section == "clothing":
            self.after(200, self._ensure_adjacency_built)
        elif self._section == "pose":
            # The Pose toolbar promises "Auto-fits on open". That only ever
            # happened via _set_section() when SWITCHING into Pose — opening
            # a model while already in Pose left the rig unbuilt (and, before
            # the reset above, left the PREVIOUS model's rig on screen).
            self.after(200, self._ensure_rig_built)

    def _rebake_colors(self):
        # Prefer real per-vertex colour from a multi-material bake, if any.
        lv = getattr(self, "_loaded_vcol", None)
        if lv is not None and self.verts is not None and len(lv) == len(self.verts):
            self._base_vcol = np.asarray(lv, np.float32)[:, :3].copy()
            self._pristine_vcol = self._base_vcol.copy()
            return
        if self.arr is None or self.tex_uv is None:
            return
        self._base_vcol = _bake_vertex_colors(self.arr, self.tex_uv)
        self._pristine_vcol = self._base_vcol.copy()

    def _on_brightness_change(self, value):
        """Task #56: Light/Dark slider. Multiplies the model's CURRENT
        skin-tone colours (_base_vcol) by the ratio between the new and
        previous brightness, so it layers on top of whatever colour is
        already there — the original bake, or any prior paint/patch/
        airbrush edit — rather than discarding it.

        Deliberately does NOT touch _pristine_vcol (the Task #95 snapshot
        used to detect edited vertices). That means brightness reads as a
        uniform tint = base_vcol / pristine_vcol, exactly like a manual
        recolor edit already does — so it automatically rides through
        BOTH render paths for free:
          1. the coarse per-vertex path (_selection_tinted_colors ->
             _render_surface's vert_colors), used in Compare/fast-render;
          2. the full-resolution real-per-pixel-texture compose in
             _render_once (composed = tex_rgb * light_px * tint_px), which
             is what a normal single-model view actually shows on screen.
        No changes were needed to either render path — both already
        existed to support local recolor edits (Task #95/#98/#100); this
        just applies the same ratio uniformly across every vertex.
        """
        try:
            new_b = max(0.3, min(1.7, float(value)))
        except Exception:
            return
        old_b = getattr(self, "_brightness", 1.0)
        if abs(new_b - old_b) < 1e-4:
            return
        if self._base_vcol is not None and old_b > 1e-6:
            ratio = new_b / old_b
            self._base_vcol = np.clip(
                self._base_vcol.astype(np.float32) * ratio, 0, 255)
        self._brightness = new_b
        # Keep the slider's own bound variable in sync with the CLAMPED
        # value. A real drag already sets this before command fires, so
        # this only visibly matters for programmatic callers (the #55/#56
        # verification script's direct calls found this gap: the % label
        # updated correctly but brightness_var stayed stale) -- but every
        # caller, UI or code, should see consistent state afterward.
        if hasattr(self, "brightness_var"):
            self.brightness_var.set(new_b)
        if hasattr(self, "_bright_val_lbl"):
            self._bright_val_lbl.configure(text=f"{int(round(new_b * 100))}%")
        self._request_render()

    # ══════════════════════════════════════════════════════════════════
    # RENDER
    # ══════════════════════════════════════════════════════════════════
    def _on_canvas_configure(self, e):
        self._canvas_w, self._canvas_h = e.width, e.height
        self._request_render()

    def _request_render(self):
        if self._rendering:
            self._render_pending = True
            _dbg("_request_render: already rendering, queued pending=True")
            return
        self._rendering = True
        _dbg(f"_request_render: starting thread (verts={None if self.verts is None else len(self.verts)}, "
             f"faces={None if self.faces is None else len(self.faces)}, section={self._section})")
        threading.Thread(target=self._render_once, daemon=True).start()

    def _selection_tinted_colors(self):
        """Blend the base baked vertex colors toward an amber/orange tint
        wherever that vertex's UV falls inside the current selection or
        an active suggestion box — the "highlight projected onto the
        surface" feedback."""
        vcol = self._base_vcol
        if vcol is None:
            return None
        tint_applied = False
        out = vcol.copy()
        # Clothing Magic Wand selection (_cloth_mask) is already in vertex
        # space — no UV lookup needed, unlike _sel_mask below which is in
        # texture-pixel space. Without this, a successful flood-fill wand
        # selection on the Clothing tab produced zero visible change on
        # screen: the mask was set internally (status text + button
        # enable/disable did update) but nothing was ever tinted, so a
        # working selection looked indistinguishable from a failed one.
        # Length guard: a per-vertex mask belongs to the model it was made
        # on. If one ever survives into a different model (see the reset in
        # _finish_load), drop it here rather than letting numpy raise and
        # kill the whole render — a stale mask should cost a highlight, not
        # the ability to open models.
        if self._cloth_mask is not None and len(self._cloth_mask) != len(out):
            print(f"[SkinPatch3D] stale clothing mask "
                  f"({len(self._cloth_mask)} verts vs {len(out)}) — discarded")
            self._cloth_mask = None
        if self._cloth_mask is not None and self._cloth_mask.any():
            out[self._cloth_mask] = (out[self._cloth_mask] * 0.45
                                      + HILITE_RGB * 0.55)
            tint_applied = True
        if self._sel_mask is not None and self._sel_mask.any():
            H, W = self._sel_mask.shape
            px, py = _uv_to_px(self.tex_uv[:, 0], self.tex_uv[:, 1], W, H)
            sel_at_v = self._sel_mask[py.astype(np.int32), px.astype(np.int32)]
            out[sel_at_v] = out[sel_at_v] * 0.45 + HILITE_RGB * 0.55
            tint_applied = True
        if self._suggestions and self.arr is not None:
            H, W = self.arr.shape[:2]
            px, py = _uv_to_px(self.tex_uv[:, 0], self.tex_uv[:, 1], W, H)
            pxi, pyi = px.astype(np.int32), py.astype(np.int32)
            in_any = np.zeros(len(self.tex_uv), bool)
            for sug in self._suggestions:
                x0, y0, x1, y1 = sug["problem"]
                in_any |= (pxi >= x0) & (pxi < x1) & (pyi >= y0) & (pyi < y1)
            if in_any.any():
                out[in_any] = out[in_any] * 0.4 + SUGGEST_RGB * 0.6
                tint_applied = True
        return out if tint_applied else vcol

    def _toggle_gpu(self):
        self._gpu_render = bool(self._gpu_var.get())
        self._set_status(
            f"GPU rendering {'ON' if self._gpu_render else 'off'} — software "
            f"rasteriser stays as fallback.",
            GREEN if self._gpu_render else AMBER)
        self._request_render()

    def _get_gl(self, w, h):
        """Lazily build/reuse the GPU renderer at the given buffer size."""
        try:
            import aria_gl_render
        except Exception:
            return None
        if not aria_gl_render.is_available():
            return None
        try:
            if self._gl is None:
                # ThreadedGLRenderer, not GLRenderer: this call happens on a
                # per-frame background thread, and an OpenGL context only
                # works on the thread that made it. See the class docstring.
                self._gl = aria_gl_render.ThreadedGLRenderer(w, h)
                self._gl_size = (w, h)
            elif self._gl_size != (w, h):
                self._gl.resize(w, h)
                self._gl_size = (w, h)
            return self._gl
        except Exception as e:
            _dbg(f"_get_gl failed: {e}")
            return None

    def _render_once(self):
        _dbg("_render_once: thread entered")
        try:
            _cmp_has_b = (self._section == "compare"
                          and self._mb_verts is not None)
            if (self.verts is None or self.faces is None) and not _cmp_has_b:
                _dbg("_render_once: verts/faces is None, aborting early "
                     "(self._rendering left True — this is a latent stuck-flag bug "
                     "if this branch is ever hit while a render was requested)")
                self._rendering = False
                return
            cw = max(self._canvas_w, 64)
            ch = max(self._canvas_h, 64)
            _dbg(f"_render_once: about to call _render_surface, canvas={cw}x{ch}")
            t0 = time.time()
            vcol = self._selection_tinted_colors()
            # Task #100: per-vertex tint ratio for recolored/patched verts
            # (base_vcol vs. the untouched pristine snapshot), so edited
            # regions can still get full per-pixel texture detail in the
            # real-texture compose below instead of being excluded from
            # it wholesale (see that block's comment for the full story).
            if self._pristine_vcol is not None and self._base_vcol is not None \
                    and len(self._pristine_vcol) == len(self._base_vcol):
                pristine_safe = np.clip(self._pristine_vcol.astype(np.float32), 1.0, None)
                tint_v = np.clip(self._base_vcol.astype(np.float32) / pristine_safe, 0.0, 4.0)
            else:
                tint_v = None
            # Task #118: use LBS-deformed vertices for pose preview if available
            render_verts = (self._pose_preview_verts
                            if self._section == "pose"
                               and self._pose_preview_verts is not None
                               and len(self._pose_preview_verts) == len(self.verts)
                            else self.verts)
            r_faces = self._faces_visible(self.faces)   # layer visibility
            r_uv = self.tex_uv
            r_vgroup = getattr(self, "_vgroup", None)
            r_tint = tint_v
            _compare_active = (self._section == "compare"
                               and (self.verts is not None
                                    or self._mb_verts is not None))
            if _compare_active:
                # A|B|Both view. A's selected part is tinted amber. Skip the
                # texture re-sample so vertex-colour highlight is visible.
                render_verts, r_faces, vcol = self._compare_combined(vcol)
                r_uv = np.zeros((len(render_verts), 2), np.float32)
                r_vgroup = None
                r_tint = None
            # FAST MODE (render-speed fix): while the user is actively
            # orbiting/panning/zooming, render at HALF resolution (4× fewer
            # pixels for the software rasterizer) and skip the per-pixel
            # texture compose below. A full-quality frame is automatically
            # re-rendered ~0.3s after the interaction stops.
            _fast = bool(getattr(self, "_fast_render", False))
            # RENDER AT THE CANVAS'S OWN SHAPE, not a fixed 4:3 frame.
            # The frame used to be a hard-coded 1280x960 that was then
            # letterboxed into whatever the canvas actually is. Measured on
            # the real window (canvas 1975x859 in render_debug.log): the
            # frame was scaled by min(1975/1280, 859/960) = 0.895 and shown
            # at 1146x859 — so 42% of the canvas width sat empty AND the
            # image was downsampled on the way in. Both cost visible detail.
            #
            # Matching the canvas aspect means scale ~= 1.0: no resample,
            # full width used. Framing is unchanged because the projection's
            # field of view is H/1.4, so apparent size relative to frame
            # height stays constant whatever H is.
            # Hold the PIXEL BUDGET at what it was (1280x960 = 1.23 Mpx) and
            # spend it in the canvas's aspect ratio. Simply rendering at the
            # canvas size would have been 1975x859 = 1.70 Mpx — 38% more work
            # for the software rasteriser, i.e. slower frames — and slower is
            # not an acceptable price for sharper while the GPU path is still
            # unproven on this machine. Same cost, better shape: on that
            # canvas this gives 1681x731 shown full width instead of 1146x859
            # letterboxed.
            _budget = float(VIEW_W * VIEW_H)
            _ar = max(cw / float(ch), 1e-3)
            _rh = int(min(max(round((_budget / _ar) ** 0.5), 480), 1400))
            _rw = int(min(max(round(_rh * _ar), 640), 2400))
            if _fast:
                _rw, _rh = max(320, _rw // 2), max(240, _rh // 2)
            # Every screen<->world conversion (joint dots, joint drags, the
            # Clothing move tool) derives its focal length from the render
            # height. They all read the VIEW_H constant, which was already
            # wrong by 2x in half-res fast mode; now that the height is
            # dynamic they must read the height actually used.
            self._render_h = _rh
            # ── GPU path (optional) ──────────────────────────────────────
            # When GPU rendering is on and we're in a straightforward single-
            # model view, render the frame + vertex-id buffer on the Radeon
            # iGPU (fast, cleaner lighting). Anything unusual (compare view,
            # or ANY error) falls straight back to the software rasteriser, so
            # the editor can never break. uv_buf/light_buf/tint_buf are None on
            # the GPU path, which correctly skips the per-pixel texture recompose
            # (multi-material / vertex-coloured models don't use it anyway).
            # SELF-VERIFYING RENDER PATH. "It feels faster" is not evidence —
            # the GPU path falls back to software silently by design, so
            # without this you cannot tell which one actually drew the frame.
            # Every frame now records WHICH renderer produced it and how long
            # it took, into self._render_backend / self._render_secs (shown in
            # the status bar) and into render_debug.log.
            frame = uv_buf = vid_buf = light_buf = tint_buf = None
            backend = "software"
            why = ""
            _tr = time.time()
            if (self._gpu_render and not _compare_active
                    and render_verts is not None and r_faces is not None):
                gl = self._get_gl(_rw, _rh)
                if gl is None:
                    why = "moderngl/GL context unavailable"
                else:
                    try:
                        frame, vid_buf = gl.render_frame(
                            render_verts, r_faces, vcol,
                            rot_x=self.rot_x, rot_y=self.rot_y,
                            zoom=self.zoom, pan=(self.pan_x, self.pan_y))
                        backend = "GPU"
                    except Exception as ge:
                        why = f"GPU render raised {ge!r}"
                        _dbg(f"_render_once: GPU render failed, software "
                             f"fallback: {ge!r}")
                        frame = None
            elif self._gpu_render and _compare_active:
                why = "compare view — GPU path deliberately skipped"
            elif not self._gpu_render:
                why = "GPU toggle off"
            if frame is None:
                frame, uv_buf, vid_buf, light_buf, tint_buf = _render_surface(
                    render_verts, r_faces, vcol, r_uv,
                    _rw, _rh, self.rot_y, self.rot_x, self.zoom,
                    (self.pan_x, self.pan_y), vgroup=r_vgroup,
                    tint=r_tint)
                backend = "software"
            _secs = time.time() - _tr
            self._render_backend = backend
            self._render_secs = _secs
            self._render_why = why
            _dbg(f"[RENDERER] {backend.upper()} produced this frame in "
                 f"{_secs:.3f}s at {_rw}x{_rh}"
                 + (f"  (software because: {why})" if backend == "software"
                    and why else ""))
            _dbg(f"_render_once: _render_surface returned after {time.time()-t0:.2f}s, "
                 f"frame shape={getattr(frame, 'shape', None)}, "
                 f"frame max={frame.max() if frame is not None else None}")

            # ── Task #95: real per-pixel texture sampling ──────────────
            # _render_surface above colors pixels by interpolating BAKED
            # per-vertex texture samples (_bake_vertex_colors took one
            # nearest-neighbor lookup per vertex, once, at load time).
            # With a far denser texture than vertex count that throws
            # away nearly all fine pattern detail between vertices —
            # the "blotchy, missing detail vs. the original file" the
            # user flagged. Fix: re-sample the ORIGINAL texture image at
            # every pixel's own UV (uv_buf is already pixel-accurate,
            # built by the same rasterizer pass) and relight it with the
            # per-vertex lighting rig, the same way GPU texture mapping
            # works in the Windows 3D Viewer reference. Vertices that have
            # been permanently edited (clothing recolor, patch paste) used
            # to be detected by diffing _base_vcol against the untouched
            # _pristine_vcol snapshot and EXCLUDED wholesale from the real-
            # texture compose, falling back to the old coarse per-vertex
            # baked color there instead — meant to protect edits, but it
            # left every edited/recolored/patched region visibly blotchy
            # again (confirmed live: hip/thigh/shoulder patches stayed
            # coarse after the hex-block fix). Task #100 fix: instead of
            # excluding those pixels, multiply the real per-pixel texture
            # sample by a per-vertex tint ratio (base_vcol/pristine_vcol),
            # barycentric-interpolated into tint_buf by _render_surface the
            # same way light_buf is. Edits still show (tint != 1.0 there)
            # but ride on top of full per-pixel texture detail instead of
            # replacing it. Selection/suggestion tints are then re-applied
            # pixel-exact via uv_buf, on top of whatever the pixel now holds.
            try:
                if self.arr is not None and uv_buf is not None \
                        and not _compare_active and not _fast:
                    valid = uv_buf[:, :, 0] >= 0
                    if valid.any():
                        texH, texW = self.arr.shape[:2]
                        u = np.clip(uv_buf[:, :, 0], 0.0, 1.0)
                        v = np.clip(uv_buf[:, :, 1], 0.0, 1.0)
                        tex_px = u * (texW - 1)
                        tex_py = (1.0 - v) * (texH - 1)
                        tex_rgb = _bilinear_sample(self.arr[:, :, :3], tex_px, tex_py)

                        # Task #98: use the BARYCENTRIC-INTERPOLATED light_buf
                        # from _render_surface, not a nearest-vertex lookup.
                        # vlight[vid_buf] (the old approach) sampled the exact
                        # lighting value of whichever single vertex was
                        # nearest each pixel -- on a dense mesh that produces
                        # a Voronoi-cell mosaic (hexagon-dominated, since that's
                        # what Voronoi tessellations of fairly uniform points
                        # look like), which was the actual "hex block" bug.
                        # light_buf already varies continuously across each
                        # triangle the same way uv_buf/color do, so this
                        # composes a smooth result instead.
                        light_px = np.clip(light_buf, 0, None)
                        # Task #100: tint_buf is 1.0 (no-op) everywhere except
                        # vertices that were recolored/patched, where it's the
                        # barycentric-interpolated base_vcol/pristine_vcol
                        # ratio — so edits ride on top of full per-pixel
                        # texture detail instead of replacing it outright.
                        tint_px = np.where(tint_buf >= 0, tint_buf, 1.0)
                        composed = np.clip(tex_rgb * light_px * tint_px, 0, 255).astype(np.uint8)

                        frame[valid] = composed[valid]

                        # Re-apply the clothing wand highlight on top of the
                        # real-texture compose, same reason _sel_mask is
                        # re-applied just below: the line above just blew
                        # away the vcol-based tint from
                        # _selection_tinted_colors() for every pixel that has
                        # real per-pixel texture data (i.e. most textured
                        # models). Without this, the Clothing Magic Wand
                        # highlight was invisible specifically on textured
                        # models even after the vcol-tint fix, since vid_buf
                        # already gives a pixel-accurate vertex id per pixel
                        # — no UV lookup needed.
                        if self._cloth_mask is not None and self._cloth_mask.any() \
                                and vid_buf is not None:
                            cloth_here = np.zeros(valid.shape, bool)
                            vb_valid = vid_buf >= 0
                            vb_clamped = np.where(vb_valid, vid_buf, 0)
                            cloth_here[vb_valid] = self._cloth_mask[vb_clamped[vb_valid]]
                            if cloth_here.any():
                                frame[cloth_here] = np.clip(
                                    frame[cloth_here].astype(np.float32) * 0.45
                                    + HILITE_RGB * 0.55, 0, 255).astype(np.uint8)

                        if self._sel_mask is not None and self._sel_mask.any():
                            sh, sw = self._sel_mask.shape
                            spx, spy = _uv_to_px(uv_buf[:, :, 0], uv_buf[:, :, 1], sw, sh)
                            sel_here = np.zeros(valid.shape, bool)
                            sel_here[valid] = self._sel_mask[
                                spy[valid].astype(np.int32), spx[valid].astype(np.int32)]
                            frame[sel_here] = np.clip(
                                frame[sel_here].astype(np.float32) * 0.45
                                + HILITE_RGB * 0.55, 0, 255).astype(np.uint8)
                        if self._suggestions:
                            spx, spy = _uv_to_px(uv_buf[:, :, 0], uv_buf[:, :, 1], texW, texH)
                            in_any = np.zeros(valid.shape, bool)
                            for sug in self._suggestions:
                                x0, y0, x1, y1 = sug["problem"]
                                in_any |= valid & (spx >= x0) & (spx < x1) & (spy >= y0) & (spy < y1)
                            if in_any.any():
                                frame[in_any] = np.clip(
                                    frame[in_any].astype(np.float32) * 0.4
                                    + SUGGEST_RGB * 0.6, 0, 255).astype(np.uint8)
                        _dbg(f"_render_once: real-texture compose applied to "
                             f"{int(valid.sum())} mesh px "
                             f"after {time.time()-t0:.2f}s total")
            except Exception as e:
                _dbg(f"_render_once: real-texture compose FAILED, falling back to "
                     f"baked colors: {e!r}\n{traceback.format_exc()}")

            if self._section == "pose" and self._rig is not None:
                # Task #120: cache background WITHOUT dots so _fast_pose_overlay
                # can composite instantly during drag (no 11-second re-render).
                _bg_for_cache = frame.copy()
                self._draw_joint_overlay(frame)
            img = Image.fromarray(frame, "RGB")
            # scale from the frame's ACTUAL size (half-res in fast mode)
            scale = min(cw / _rw, ch / _rh)
            disp_w, disp_h = max(1, int(_rw * scale)), max(1, int(_rh * scale))
            img = img.resize((disp_w, disp_h),
                             Image.BILINEAR if _fast else Image.LANCZOS)
            _dbg(f"_render_once: image built ({disp_w}x{disp_h}), scheduling _show on UI thread")
            # Store pose background (resized, no dots) for fast drag composite
            if self._section == "pose" and self._rig is not None:
                _pose_bg = Image.fromarray(_bg_for_cache, "RGB").resize(
                    (disp_w, disp_h), Image.LANCZOS)
            else:
                _pose_bg = None

            def _show(im=img, w=cw, h=ch, scale=scale, ub=uv_buf, vb=vid_buf,
                      pbg=_pose_bg):
                _dbg("_show: running on UI thread")
                self._tk_img = ImageTk.PhotoImage(im)
                self.canvas.delete("all")
                ox = (w - im.width) // 2
                oy = (h - im.height) // 2
                self.canvas.create_image(ox, oy, anchor="nw", image=self._tk_img)
                self._render_scale = scale
                self._render_off = (ox, oy)
                self._uv_buf = ub
                self._vid_buf = vb
                # Say plainly which renderer drew this frame. Without it the
                # silent software fallback is indistinguishable from the GPU
                # path, and "it feels faster" is not evidence.
                try:
                    _b = getattr(self, "_render_backend", None)
                    if _b:
                        _s = getattr(self, "_render_secs", 0.0)
                        _w = getattr(self, "_render_why", "")
                        if _b == "GPU":
                            self._set_status(
                                f"⚡ Rendered on GPU in {_s:.2f}s "
                                f"({im.width}×{im.height}).", GREEN)
                        else:
                            self._set_status(
                                f"Rendered by software rasteriser in {_s:.2f}s"
                                + (f" — {_w}." if _w else "."),
                                AMBER if self._gpu_render else CYAN)
                except Exception:
                    pass
                # Cache pose background for fast overlay during drag
                if pbg is not None:
                    self._pose_bg_pil = pbg
                self._rendering = False
                _dbg("_show: canvas image set, _rendering cleared")
                if self._render_pending:
                    self._render_pending = False
                    _dbg("_show: pending render queued, re-requesting")
                    self._request_render()
            try:
                self.after(0, _show)
            except Exception as e:
                _dbg(f"_render_once: self.after(0, _show) raised: {e!r}")
        except Exception as e:
            import traceback
            _dbg(f"_render_once: EXCEPTION {e!r}\n{traceback.format_exc()}")
            print(f"[SkinPatch3D] render failed: {e}")
            self._rendering = False
            self._render_pending = False
            try:
                self.after(0, lambda: self._set_status(
                    f"Render failed: {e} — try a lower-poly model or "
                    f"report this.", ERR))
            except Exception:
                pass

    # ══════════════════════════════════════════════════════════════════
    # SCREEN <-> TEXTURE PICKING
    # ══════════════════════════════════════════════════════════════════
    def _pick_uv(self, cx, cy):
        """Canvas pixel -> (u,v) on the model surface, or None if the
        click missed the mesh (background)."""
        if self._uv_buf is None:
            return None
        ox, oy = getattr(self, "_render_off", (0, 0))
        scale = self._render_scale or 1.0
        ix = int((cx - ox) / scale)
        iy = int((cy - oy) / scale)
        if ix < 0 or iy < 0 or iy >= self._uv_buf.shape[0] or ix >= self._uv_buf.shape[1]:
            return None
        u, v = self._uv_buf[iy, ix]
        if u < 0:
            return None
        return float(u), float(v)

    def _pick_tex_px(self, cx, cy):
        uv = self._pick_uv(cx, cy)
        if uv is None or self.arr is None:
            return None
        H, W = self.arr.shape[:2]
        px, py = _uv_to_px(uv[0], uv[1], W, H)
        return int(px), int(py)

    def _hit_suggestion(self, tx, ty):
        for sug in self._suggestions:
            x0, y0, x1, y1 = sug["problem"]
            if x0 <= tx < x1 and y0 <= ty < y1:
                return sug
        return None

    def _apply_suggestion(self, sug):
        px0, py0, px1, py1 = sug["problem"]
        sx0, sy0, sx1, sy1 = sug["source"]
        ph, pw = py1 - py0, px1 - px0
        clip = self.arr[sy0:sy1, sx0:sx1].copy()
        if clip.size and (clip.shape[0] != ph or clip.shape[1] != pw):
            clip = np.array(
                Image.fromarray(clip, "RGBA").resize((pw, ph), Image.BILINEAR))
        self._clip = clip
        self._clip_mask = np.ones((ph, pw), bool)
        self._dest_pt = (px0, py0)
        self._sel_mask = None
        self.cut_btn.configure(state="disabled")
        self.copy_btn.configure(state="disabled")
        self.paste_btn.configure(state="normal")
        self._set_status(
            f"Suggested patch loaded ({sug['reason']}) — click Paste, or "
            f"pick your own source via Magic Wand / Box Select instead.",
            PURPLE)
        self._request_render()

    # ══════════════════════════════════════════════════════════════════
    # INTERACTION
    # ══════════════════════════════════════════════════════════════════
    def _on_press(self, e, btn):
        _dbg(f"_on_press: ENTRY btn={btn} xy=({e.x},{e.y}) "
             f"verts={'None' if self.verts is None else 'set'} "
             f"section={getattr(self, '_section', '?')}")
        if self.verts is None:
            return
        if self._section == "pose":
            self._pose_on_press(e, btn)
            return
        if self._section == "clothing":
            self._cloth_on_press(e, btn)
            return
        self._drag_start_xy = (e.x, e.y)
        self._last_xy = (e.x, e.y)
        self._drag_btn = btn
        if self._section == "compare":
            # left-drag = rectangle- or lasso-select a part of A (Task #60
            # added Lasso alongside the original Rectangle); right-drag = orbit.
            self._cmp_box = (btn == 1)
            if btn == 1 and self._cmp_select_mode == "lasso":
                self._cmp_lasso_pts = [(e.x, e.y)]
            return

        if btn == 1 and self._suggestions:
            tp = self._pick_tex_px(e.x, e.y)
            if tp is not None:
                hit = self._hit_suggestion(*tp)
                if hit is not None:
                    self._apply_suggestion(hit)
                    return

        if self._mode == "dest" and btn == 1:
            tp = self._pick_tex_px(e.x, e.y)
            if tp is not None:
                self._dest_pt = tp
                self.paste_btn.configure(
                    state="normal" if self._clip is not None else "disabled")
                self._set_status(f"Destination anchor set at {tp}.", PURPLE)
            else:
                self._set_status("That click missed the model surface.", AMBER)
            return

        if self._mode == "wand" and btn == 1:
            tp = self._pick_tex_px(e.x, e.y)
            if tp is None:
                self._set_status("That click missed the model surface.", AMBER)
                return
            self._sel_mask = _flood_fill_mask(
                self.arr, tp[0], tp[1], float(self.tolerance_var.get()))
            n = int(self._sel_mask.sum())
            self.copy_btn.configure(state="normal" if n else "disabled")
            self.cut_btn.configure(state="normal" if n else "disabled")
            self._set_status(
                f"Magic Wand selected {n:,}px from ({tp[0]},{tp[1]}) — "
                f"Cut or Copy, then Dest (click) + Paste.", GREEN)
            self._request_render()
            return

        if self._mode == "stretch" and btn == 1:
            tp = self._pick_tex_px(e.x, e.y)
            if tp is None:
                return
            self._undo_stack.append(self.arr.copy())
            if len(self._undo_stack) > 20:
                self._undo_stack.pop(0)
            self.undo_btn.configure(state="normal")
            self._stretch_last_tex = tp
            self._set_status("Stretching — drag to pull the skin.", PURPLE)
            return
        # box / orbit: nothing else to do on press, handled in drag/release

    def _on_drag(self, e, btn):
        if self.verts is None:
            return
        if self._section == "compare":
            if btn == 1 and getattr(self, "_cmp_box", False) \
                    and self._drag_start_xy:
                self.canvas.delete("dragrect")
                if self._cmp_select_mode == "lasso":
                    # Throttle: only keep a new point once the mouse has
                    # moved a few px, so a slow drag doesn't pile up
                    # thousands of near-duplicate polygon vertices.
                    lp = self._cmp_lasso_pts
                    if not lp or abs(e.x - lp[-1][0]) + abs(e.y - lp[-1][1]) >= 3:
                        lp.append((e.x, e.y))
                    if len(lp) > 1:
                        flat = [c for pt in lp for c in pt]
                        self.canvas.create_line(*flat, fill=GREEN, width=2,
                                                 tags="dragrect")
                else:
                    x0, y0 = self._drag_start_xy
                    self.canvas.create_rectangle(x0, y0, e.x, e.y, outline=GREEN,
                                                  width=2, tags="dragrect")
            else:                                 # right-drag orbits
                dx = e.x - self._last_xy[0]; dy = e.y - self._last_xy[1]
                self._last_xy = (e.x, e.y)
                self.rot_y -= dx * 0.011; self.rot_x -= dy * 0.011
                self._kick_fast_render()
                self._request_render()
            return
        if self._section == "pose":
            self._pose_on_drag(e, btn)
            return
        if self._section == "clothing":
            self._cloth_on_drag(e, btn)
            return
        dx = e.x - self._last_xy[0]
        dy = e.y - self._last_xy[1]
        self._last_xy = (e.x, e.y)

        if self._mode == "stretch" and btn == 1:
            if self._stretch_last_tex is None:
                return
            tp = self._pick_tex_px(e.x, e.y)
            if tp is None:
                return
            lx, ly = self._stretch_last_tex
            tdx, tdy = tp[0] - lx, tp[1] - ly
            if tdx or tdy:
                _apply_warp_push(
                    self.arr, lx, ly, tdx, tdy,
                    radius=int(self.stretch_radius_var.get()),
                    strength=float(self.stretch_strength_var.get()))
                self._stretch_last_tex = tp
                self._rebake_colors()
                self._request_render()
            return

        if self._mode == "box" and btn == 1:
            self.canvas.delete("dragrect")
            x0, y0 = self._drag_start_xy
            self.canvas.create_rectangle(x0, y0, e.x, e.y, outline=GREEN,
                                          width=2, tags="dragrect")
            return

        if self._mode == "orbit" or btn == 1:
            # left-drag rotates (grab-and-rotate feel, same as Model Viewer);
            # used as the orbit behavior whenever not in a click-tool mode.
            if btn == 1 and self._mode in ("wand", "dest"):
                return  # those modes are click-only, no drag-orbit
            self.rot_y -= dx * 0.011
            self.rot_x -= dy * 0.011
        else:
            self.pan_x += dx * 0.004 / self.zoom
            self.pan_y -= dy * 0.004 / self.zoom
        self._kick_fast_render()
        self._request_render()

    def _on_release(self, e, btn):
        if self.verts is None:
            return
        if self._section == "compare":
            if btn == 1 and getattr(self, "_cmp_box", False) \
                    and self._drag_start_xy:
                self.canvas.delete("dragrect")
                x0, y0 = self._drag_start_xy
                self._drag_start_xy = None
                self._cmp_box = False
                if self._cmp_select_mode == "lasso":
                    pts = self._cmp_lasso_pts
                    self._cmp_lasso_pts = []
                    if len(pts) < 3:
                        self._set_status(
                            "Lasso too short — drag out a bigger loop.", AMBER)
                        return
                    self._compare_lasso_select(pts)
                else:
                    if abs(e.x - x0) < 4 or abs(e.y - y0) < 4:
                        self._set_status("Drag a bigger box over part of A.", AMBER)
                        return
                    self._compare_box_select(x0, y0, e.x, e.y)
            return
        if self._section == "pose":
            self._pose_on_release(e, btn)
            return
        if self._section == "clothing":
            self._cloth_on_release(e, btn)
            return
        if self._mode == "stretch":
            self._stretch_last_tex = None
            self._set_status(
                "Stretch applied — Undo reverts the stroke, or keep "
                "blending.", GREEN)
            return
        if self._mode == "box" and btn == 1 and self._drag_start_xy:
            self.canvas.delete("dragrect")
            x0, y0 = self._drag_start_xy
            x1, y1 = e.x, e.y
            self._drag_start_xy = None
            if abs(x1 - x0) < 4 or abs(y1 - y0) < 4:
                self._set_status("Box too small — drag a bigger rectangle.",
                                  AMBER)
                return
            self._box_select(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
            return
        self._drag_start_xy = None

    def _on_scroll(self, e):
        if self._section == "pose" and self._drag_joint is not None:
            direction = 1 if e.delta > 0 else -1
            self._drag_vz = max(0.3, self._drag_vz - 0.12 * direction)
            self._pose_apply_drag_position()
            return
        steps = max(1, round(abs(e.delta) / 120))
        factor = 1.12 ** steps
        # Wide zoom range: out to 0.08 (see a model that overflows the view)
        # and in to 40× (zoom right into a hand/foot for precise selection).
        self.zoom = max(0.08, min(40.0, self.zoom * (factor if e.delta > 0 else 1/factor)))
        self._kick_fast_render()
        self._request_render()

    # ══════════════════════════════════════════════════════════════════
    # FLOATING TOOL PALETTE — Photoshop-style overlay toolbar
    # ══════════════════════════════════════════════════════════════════
    _PALETTE_TOOLS = [
        # (icon, tooltip, kind, arg)   kind: tool→clothing mode,
        #                              sect→section switch, act→method call
        ("🖐", "Orbit (drag to rotate)",              "tool", "Orbit"),
        ("🪄", "Magic Wand select (colour flood)",     "tool", "Magic Wand"),
        ("🐚", "Shell select (whole connected piece)", "tool", "Shell"),
        ("✥",  "Move selected part (drag)",           "tool", "Move (drag)"),
        ("💨", "Airbrush — blend/smooth colour",       "tool", "Airbrush"),
        ("🖌", "Paint — lay down skin tone",           "tool", "Paint"),
        ("⎘",  "Clone stamp — Ctrl+click source, drag to stamp (works A↔B)",
                                                       "tool", "Clone"),
        ("🩹", "Heal — relax bumps/seams into the surrounding surface",
                                                       "tool", "Heal"),
        ("🧩", "Parts — hide/delete separate mesh pieces (body, garments)",
                                                       "act",  "_toggle_layers_panel"),
        ("🎚", "Edit Layers — non-destructive paint/sculpt stack over the original",
                                                       "act",  "_toggle_editlayers_panel"),
        (None, None, None, None),                     # ── separator ──
        ("⭥",  "Flip model upright ↔ upside-down",    "act",  "_compare_flip"),
        ("🎨", "Texture Patch section",               "sect", "Texture Patch"),
        ("🦴", "Pose section (rig & pose)",           "sect", "Pose"),
        ("👕", "Clothing section",                    "sect", "Clothing"),
        ("🔀", "Compare / Transfer section",          "sect", "Compare"),
    ]

    def _build_float_palette(self):
        self._pal_xy = [12, 12]
        self._pal_cols = 1
        self._pal_drag = None
        self._pal_tip = None
        self._pal_tool_btns = {}
        self.palette = ctk.CTkFrame(self, fg_color="#23211D", corner_radius=8,
                                    border_width=1, border_color="#3A372F")
        self.palette.place(in_=self.canvas, x=self._pal_xy[0],
                           y=self._pal_xy[1], anchor="nw")
        # grip row: drag handle + column toggle
        grip = ctk.CTkFrame(self.palette, fg_color="transparent")
        grip.pack(fill="x", padx=4, pady=(4, 0))
        gl = ctk.CTkLabel(grip, text="⠿", font=ctk.CTkFont("Consolas", 12),
                          text_color="#8A8676", cursor="fleur")
        gl.pack(side="left", padx=(4, 0))
        self._pal_cols_btn = ctk.CTkButton(grip, text="»", width=20,
            height=18, font=ctk.CTkFont("Consolas", 11, "bold"),
            fg_color="transparent", text_color="#8A8676",
            hover_color="#3A372F", corner_radius=4,
            command=self._pal_toggle_cols)
        self._pal_cols_btn.pack(side="right", padx=(0, 2))
        for w in (grip, gl):
            w.bind("<ButtonPress-1>", self._pal_drag_start)
            w.bind("<B1-Motion>", self._pal_drag_move)
        # tool icon grid
        self._pal_grid = ctk.CTkFrame(self.palette, fg_color="transparent")
        self._pal_grid.pack(padx=4, pady=2)
        for icon, tip, kind, arg in self._PALETTE_TOOLS:
            if icon is None:
                self._pal_tool_btns[len(self._pal_tool_btns)] = None
                continue
            b = ctk.CTkButton(self._pal_grid, text=icon, width=34, height=30,
                font=ctk.CTkFont("Segoe UI Emoji", 14),
                fg_color="#3A372F", text_color="#D8D5CC",
                hover_color="#4A4638", corner_radius=5,
                command=lambda k=kind, a=arg: self._pal_activate(k, a))
            b.bind("<Enter>", lambda e, t=tip: self._pal_tip_show(e, t))
            b.bind("<Leave>", lambda _e: self._pal_tip_hide())
            b.bind("<ButtonPress-1>", lambda _e: self._pal_tip_hide())
            self._pal_tool_btns[len(self._pal_tool_btns)] = (b, kind, arg)
        # per-tool size row (S/M/L/XL for the ACTIVE tool)
        srow = ctk.CTkFrame(self.palette, fg_color="transparent")
        srow.pack(padx=4, pady=(0, 4))
        for lbl, depth in (("S", 30), ("M", 80), ("L", 200), ("XL", 500)):
            ctk.CTkButton(srow, text=lbl, width=17 if lbl != "XL" else 22,
                height=18, font=ctk.CTkFont("Consolas", 8, "bold"),
                fg_color="#3A372F", text_color="#B8B4A8",
                hover_color="#4A4638", corner_radius=3,
                command=lambda d=depth: self._set_wand_depth(d)
            ).pack(side="left", padx=1)
        self._pal_regrid()

    def _pal_regrid(self):
        cols = self._pal_cols
        r = c = 0
        for item in self._pal_tool_btns.values():
            if item is None:                    # separator: force new row
                if c:
                    r += 1; c = 0
                continue
            b = item[0]
            b.grid_configure(row=r, column=c, padx=1, pady=1)
            c += 1
            if c >= cols:
                r += 1; c = 0

    def _pal_toggle_cols(self):
        self._pal_cols = 2 if self._pal_cols == 1 else 1
        self._pal_cols_btn.configure(text="«" if self._pal_cols == 2 else "»")
        self._pal_regrid()

    def _pal_drag_start(self, e):
        self._pal_drag = (e.x_root, e.y_root,
                          self._pal_xy[0], self._pal_xy[1])

    def _pal_drag_move(self, e):
        if not self._pal_drag:
            return
        sx, sy, ox, oy = self._pal_drag
        self._pal_xy[0] = max(0, ox + (e.x_root - sx))
        self._pal_xy[1] = max(0, oy + (e.y_root - sy))
        self.palette.place_configure(x=self._pal_xy[0], y=self._pal_xy[1])

    def _pal_tip_show(self, event, text):
        """Little help popup next to a palette icon on hover."""
        self._pal_tip_hide()
        self._set_status("  " + text, TEXT_DIM)     # keep status echo too
        try:
            tip = tk.Toplevel(self)
            tip.wm_overrideredirect(True)            # no title bar/border
            tip.wm_attributes("-topmost", True)
            try:
                tip.wm_attributes("-alpha", 0.96)
            except Exception:
                pass
            frame = tk.Frame(tip, bg="#0E0D0B", bd=0,
                             highlightbackground="#C96442",
                             highlightthickness=1)
            frame.pack()
            tk.Label(frame, text=text, bg="#0E0D0B", fg="#EDEAE2",
                     font=("Segoe UI", 9), padx=8, pady=4,
                     justify="left", wraplength=240).pack()
            # place just to the RIGHT of the icon, vertically centred
            wx = event.widget.winfo_rootx() + event.widget.winfo_width() + 8
            wy = event.widget.winfo_rooty() - 2
            tip.wm_geometry(f"+{wx}+{wy}")
            self._pal_tip = tip
        except Exception:
            self._pal_tip = None

    def _pal_tip_hide(self):
        tip = getattr(self, "_pal_tip", None)
        if tip is not None:
            try:
                tip.destroy()
            except Exception:
                pass
            self._pal_tip = None

    def _pal_activate(self, kind, arg):
        """One click = switch to the right section AND the right tool."""
        try:
            if kind == "act":
                getattr(self, arg)()
                return
            if kind == "sect":
                self._section_seg.set(arg)
                self._on_section_change(arg)
                return
            # tool → belongs to the Clothing toolset; jump there if needed
            if self._section != "clothing":
                self._section_seg.set("Clothing")
                self._on_section_change("Clothing")
            self._cloth_mode_seg.set(arg)
            self._on_cloth_mode_change(arg)
            # highlight the active tool icon
            for item in self._pal_tool_btns.values():
                if item is None:
                    continue
                b, k, a = item
                b.configure(fg_color=("#C96442" if (k == "tool" and a == arg)
                                      else "#3A372F"))
        except Exception as ex:
            print(f"[palette] activate failed: {ex}")

    def _kick_fast_render(self):
        """Enter half-res fast mode for the duration of an interaction;
        a full-quality frame re-renders ~0.3s after the last input."""
        self._fast_render = True
        try:
            if self._fast_timer is not None:
                self.after_cancel(self._fast_timer)
        except Exception:
            pass
        self._fast_timer = self.after(320, self._end_fast_render)

    def _end_fast_render(self):
        self._fast_timer = None
        if self._fast_render:
            self._fast_render = False
            self._request_render()

    def _nudge_pan(self, dx_dir: int, dy_dir: int):
        """One click of a nav-pad pan arrow (Task #96). dx_dir/dy_dir are
        -1/0/+1, not pixels — same sign convention as the right-drag pan."""
        step = 0.06 / max(self.zoom, 0.05)
        self.pan_x += dx_dir * step
        self.pan_y += dy_dir * step
        self._request_render()

    def _nudge_rotate(self, direction: int):
        """One click of a nav-pad spin-pad yaw arrow (Task #96) — rotates
        around the Y axis (left/right spin). direction=+1 is '◀', -1 is '▶'."""
        self.rot_y += direction * 0.18
        self._request_render()

    def _nudge_pitch(self, direction: int):
        """One click of a nav-pad spin-pad pitch arrow (Task #96 follow-up)
        — rotates around the X axis (tip up/back), giving the second axis
        needed for a full 360-degree two-axis spin via arrow clicks, to
        match the reference control scheme the user described. direction=+1
        is '▲' (tip back/look from below), -1 is '▼' (tip forward/look from
        above). No clamp, matching the free-grab drag behaviour (Task #59
        removed the old pitch clamp for full 360 rotation)."""
        self.rot_x += direction * 0.18
        self._request_render()

    def _box_select(self, x0, y0, x1, y1):
        """Sample every internal-render pixel inside the dragged screen
        rectangle, look up its surface UV, and mark the corresponding
        texel — i.e. the box-suggestion mode "projected onto the 3D
        surface" the manual asked for, occlusion-correct because it reads
        straight from the same uv buffer the visible frame was built from."""
        if self._uv_buf is None or self.arr is None:
            return
        ox, oy = getattr(self, "_render_off", (0, 0))
        scale = self._render_scale or 1.0
        ix0 = max(0, int((x0 - ox) / scale))
        iy0 = max(0, int((y0 - oy) / scale))
        ix1 = min(self._uv_buf.shape[1], int((x1 - ox) / scale) + 1)
        iy1 = min(self._uv_buf.shape[0], int((y1 - oy) / scale) + 1)
        if ix1 <= ix0 or iy1 <= iy0:
            self._set_status("Box select missed the model.", AMBER)
            return
        region = self._uv_buf[iy0:iy1, ix0:ix1]
        valid = region[:, :, 0] >= 0
        if not valid.any():
            self._set_status("Box select missed the model — drag over "
                              "the rendered surface.", AMBER)
            return
        H, W = self.arr.shape[:2]
        u = region[:, :, 0][valid]
        v = region[:, :, 1][valid]
        px, py = _uv_to_px(u, v, W, H)
        mask = np.zeros((H, W), bool)
        mask[py.astype(np.int32), px.astype(np.int32)] = True
        # light dilation so the selection isn't a sparse speckle pattern —
        # the sampled screen pixels map to a scattered set of texels, not
        # a filled region, until closed up by one grow step.
        for _ in range(2):
            grown = mask.copy()
            grown[1:, :] |= mask[:-1, :]; grown[:-1, :] |= mask[1:, :]
            grown[:, 1:] |= mask[:, :-1]; grown[:, :-1] |= mask[:, 1:]
            mask = grown
        self._sel_mask = mask
        n = int(mask.sum())
        self.copy_btn.configure(state="normal" if n else "disabled")
        self.cut_btn.configure(state="normal" if n else "disabled")
        self._set_status(
            f"Box Select marked {n:,}px on the surface — Cut or Copy, "
            f"then Dest (click) + Paste.", GREEN)
        self._request_render()

    # ══════════════════════════════════════════════════════════════════
    # POSE — reuses ARIA's existing HeuristicAutoRig (same rig the Model
    # Viewer's joint-drag + Save Rig button use), so a pose saved here
    # shows up everywhere else in ARIA that reads the sidecar file.
    # ══════════════════════════════════════════════════════════════════
    def _refit_rig(self):
        """Re-fit the rig from scratch (the 🦴 Fit Rig button). Clears the
        current rig and rebuilds it against the loaded mesh."""
        _dbg("_refit_rig: COMMAND FIRED")
        if self.verts is None:
            self._set_status("Open a model first, then fit the rig.", AMBER)
            return
        self._rig = None
        self._pose_preview_verts = None
        self._set_status("Fitting rig to this model…", AMBER)
        self.after(30, self._ensure_rig_built)

    def _ensure_rig_built(self):
        if self._rig is not None or self.verts is None:
            return
        try:
            # 118-bone template rig first (fixed pivots, rotation-only
            # pose, template bone proportions auto-scaled to this model);
            # falls back to the 19-joint heuristic rig if the template
            # file is missing or landmark detection fails.
            self._rig = None
            # 1) BEST: if the model came already rigged (a .blend/.fbx/.glb
            #    with a real armature + painted skin weights), use THOSE
            #    weights — posing then matches the source app (Blender)
            #    exactly instead of ARIA re-inventing weights. The converted
            #    .glb carries the skin; resolve it via prepare_model_path.
            try:
                from aria_studio import prepare_model_path
                from aria_embedded_rig import build_embedded_rig, has_embedded_skin
                resolved, _n = prepare_model_path(self.tex_path)
                if resolved and resolved.lower().endswith(".glb") \
                        and has_embedded_skin(resolved):
                    self._rig = build_embedded_rig(
                        self.verts, resolved, self.model_name)
            except Exception as _ee:
                print(f"[SkinPatch] embedded-rig attempt skipped: {_ee}")
            # 2) else fit the template rig (fixed pivots, auto-scaled).
            if self._rig is None:
                try:
                    from aria_motion import build_template_rig
                    self._rig = build_template_rig(self.verts, self.model_name,
                                                    model_path=self.tex_path)
                except ImportError:
                    pass
            # 3) else the 19-joint heuristic rig.
            if self._rig is None:
                from aria_motion import build_auto_rig
                self._rig = build_auto_rig(self.verts, self.model_name,
                                            model_path=self.tex_path)
            # 4) UPGRADE the skin weights using Blender's own automatic
            #    weighting (bone heat diffusion). ARIA's fallback weighting
            #    assigns each vertex to its nearest bone capsule, which
            #    tears where limbs meet the body; Blender solves a proper
            #    heat equilibrium over the surface. Only meaningful for
            #    rigs ARIA had to invent weights for — a model that shipped
            #    its own artist-painted skin (EmbeddedRig) already has the
            #    real thing, so it is left alone. Runs off the UI thread
            #    and is cached per model, so it costs nothing on reload.
            if self._rig is not None and not getattr(
                    self._rig, "_artist_weights", False):
                self._start_blender_weight_upgrade()
        except Exception as e:
            self._set_status(f"Could not build a rig for this model: {e}", ERR)
            self._rig = None
            return
        if self._rig is None:
            self._set_status(
                "Couldn't detect a humanoid skeleton on this mesh — pose "
                "editing needs a recognizable body shape.", AMBER)
            return
        self.save_rig_btn.configure(state="normal")
        self.reset_pose_btn.configure(state="normal")
        self.apply_pose_btn.configure(
            state="normal" if self._apply_callback else "disabled")
        self.preview_pose_btn.configure(state="normal")
        self._pose_rest_pos = {n: np.array(p, np.float32)
                                for n, p in self._iter_rig_joints()}
        # Snapshot ALL joint positions AND skinning weights at rest pose.
        # Weights must be captured NOW because set_joint_position() calls
        # _recompute_from_joint_pos() which rebuilds widx/wval in-place —
        # so by Preview Pose time the weights reflect the dragged rig, not
        # the rest pose. The rotation-LBS in _compute_lbs_deformed uses
        # these rest weights to avoid blending artifacts.
        rig = self._rig
        if rig is not None and hasattr(rig, "sem") and hasattr(rig, "joint_pos"):
            self._pose_rest_joints = {n: rig.joint_pos[i].copy()
                                       for n, i in rig.sem.items()}
        if rig is not None and hasattr(rig, "widx") and hasattr(rig, "wval"):
            self._pose_rest_widx = rig.widx.copy()
            self._pose_rest_wval = rig.wval.copy()
        # Baseline accumulated-rotation snapshot: true-rotation LBS poses
        # relative to whatever rotation each joint had at rest-capture time,
        # so R_rel = joint_R[now] @ rest_R[rest].T is the rotation SINCE rest.
        self._pose_rest_R = None
        if rig is not None and hasattr(rig, "joint_R") and hasattr(rig, "sem"):
            self._pose_rest_R = {n: rig.joint_R[i].copy()
                                 for n, i in rig.sem.items()}
        self._pose_preview_verts = None   # clear any stale preview
        # BUILD-1340 diagnostic: dump fitted joints + mesh bounds so rig/mesh
        # scale mismatches can be diagnosed outside the app.
        try:
            import json as _json
            with open(r"D:\ARIA\_rig_fit_dump.json", "w") as _f:
                _json.dump({
                    "model": str(self.model_name),
                    "verts_min": self.verts.min(0).tolist(),
                    "verts_max": self.verts.max(0).tolist(),
                    "n_joints": len(self._rig.names),
                    "is_template": bool(getattr(self._rig, "is_template", False)),
                    "joints": {str(self._rig.names[i]): self._rig.joint_pos[i].tolist()
                               for i in range(len(self._rig.names))},
                }, _f, indent=1)
        except Exception:
            pass
        if getattr(self._rig, "is_template", False):
            n_bones = int((self._rig.parents >= 0).sum())
            self._set_status(
                f"118-bone template rig fitted — {len(self._rig.names)} joints / "
                f"{n_bones} bones scaled to this model. Drags rotate about the "
                f"parent pivot (bone lengths locked). Click Preview Pose to "
                f"render.", GREEN)
        else:
            self._set_status(
                f"Rig ready — {len(self._pose_rest_pos)} joints. "
                f"Drag dots to position, then click Preview Pose to see the "
                f"deformation (saves you the 10-second wait per drag).", GREEN)
        self._request_render()

    # Joints actually shown/draggable in the pose editor overlay. The
    # auto-rig internally tracks 19 joints (it needs all of them for the
    # FK/skinning math), but showing every one as a dot made the overlay
    # dense and fiddly to grab the right point on. This curates it down to
    # the landmarks a person would actually reach for: wrists, elbows,
    # shoulders, hips (both the L/R hip pivots AND the central pelvis as
    # "bottom of lower back"), knees, mid-back ("spine"), neck, and head.
    # l_/r_upperarm, spine2, and l_/r_foot are dropped from the OVERLAY
    # only — the underlying rig and recompute are unaffected, so existing
    # saved sidecars/poses still apply correctly.
    _POSE_OVERLAY_JOINTS = {
        "hips", "spine", "neck", "head",
        "l_shoulder", "r_shoulder",
        "l_forearm", "r_forearm",   # elbows
        "l_hand", "r_hand",         # wrists
        "l_upleg", "r_upleg",       # hips (L/R)
        "l_leg", "r_leg",           # knees
    }

    # Template-rig equivalents of the user's fixed pivot list: bottom of
    # lower back (hip), spine, neck, head, ball-joint shoulders, elbows,
    # wrists, ball-joint hips, knees, ankles, toe bases. Finger knuckles
    # are behind the 🖐 toggle so the overlay stays grabbable.
    _POSE_OVERLAY_TEMPLATE = {
        "hip", "abdomen", "chest", "neck", "head",
        "lShldr", "rShldr",          # shoulder ball joints
        "lForeArm", "rForeArm",      # elbows
        "lHand", "rHand",            # wrists
        "lThigh", "rThigh",          # hip ball joints
        "lShin", "rShin",            # knees
        "lFoot", "rFoot",            # ankles
        "lToe", "rToe",              # toe bases
    }
    _POSE_OVERLAY_FINGERS = {
        f"{s}{f}{k}" for s in ("l", "r")
        for f in ("Thumb", "Index", "Mid", "Ring", "Pinky")
        for k in ("1", "2", "3")
    }

    # ── Blender-quality skin weights (bone heat diffusion) ───────────────
    def _start_blender_weight_upgrade(self):
        """Ask Blender for 'Automatic Weights' on this mesh + fitted
        skeleton, in the background, and swap them in when they arrive.

        ARIA's own weighting is a nearest-bone-capsule heuristic. Blender
        runs a heat-diffusion solve that produces smooth falloff around
        joints — visibly better where a limb meets the body. Blender is
        driven head-less (it is already used elsewhere in ARIA for format
        conversion) and the result is cached beside the model, so this
        only ever runs once per model.

        Deliberately non-blocking: the heat solve on a 200k-vertex mesh
        takes ~a minute, and freezing the editor for that would be worse
        than posing with the heuristic weights for a moment. The user can
        pose immediately; when Blender finishes, the weights are swapped
        and the status line invites a re-preview.
        """
        rig = self._rig
        if rig is None or self.verts is None or self.faces is None:
            return
        if getattr(self, "_bw_running", False):
            return
        try:
            import aria_blender_weights as BW
        except Exception:
            return
        if not BW.is_available():
            print("[SkinPatch] Blender not installed — keeping ARIA weights")
            return
        if not (hasattr(rig, "widx") and hasattr(rig, "names")):
            return

        self._bw_running = True
        cache = None
        try:
            if self.tex_path:
                cache = self.tex_path + ".aria_bweights.npz"
        except Exception:
            cache = None
        verts = np.asarray(self.verts, np.float32).copy()
        faces = np.asarray(self.faces, np.int32).copy()
        names = [str(n) for n in rig.names]
        parents = [int(p) for p in rig.parents]
        jpos = np.asarray(rig.joint_pos, np.float32).copy()
        nverts = len(verts)

        def worker():
            res = None
            try:
                res = BW.compute_weights(verts, faces, names, parents, jpos,
                                          cache_path=cache, timeout=900)
            except Exception as e:
                print(f"[SkinPatch] Blender weighting failed: {e}")
            self.after(0, lambda: self._apply_blender_weights(res, nverts))

        threading.Thread(target=worker, daemon=True).start()
        self._set_status(
            "Computing Blender-quality skin weights in the background — "
            "you can keep posing; I'll say when they're ready.", AMBER)

    def _apply_blender_weights(self, res, nverts):
        """UI-thread callback: swap in Blender's weights if they arrived."""
        self._bw_running = False
        rig = self._rig
        if res is None or rig is None:
            return
        widx, wval = res
        # Guard: the mesh may have been edited (or another model loaded)
        # while Blender was working — stale weights would corrupt posing.
        if (self.verts is None or len(self.verts) != nverts
                or len(widx) != nverts):
            print("[SkinPatch] mesh changed while Blender ran — weights dropped")
            return
        try:
            rig.widx = np.asarray(widx, np.int32)
            rig.wval = np.asarray(wval, np.float32)
            # the rest-pose snapshots were taken with the OLD weights
            self._pose_rest_widx = rig.widx.copy()
            self._pose_rest_wval = rig.wval.copy()
        except Exception as e:
            print(f"[SkinPatch] could not apply Blender weights: {e}")
            return
        self._set_status(
            "Blender-quality skin weights applied — click Preview Pose to "
            "see the improved deformation.", GREEN)

    def _iter_rig_joints(self):
        """Yields (name, xyz) for each CURATED joint in the current rig,
        regardless of whether the rig exposes `.sem`/`.joint_pos`
        (HeuristicAutoRig / TemplateRig118) — kept as a single seam in
        case the rig API differs across ARIA versions."""
        rig = self._rig
        if rig is None:
            return
        sem = getattr(rig, "sem", None)
        jp = getattr(rig, "joint_pos", None)
        if sem is None or jp is None:
            return
        # Embedded rig (model's own skeleton, arbitrary bone names) curates
        # its own major-bone dot list via overlay_indices().
        if hasattr(rig, "overlay_indices"):
            names = getattr(rig, "names", None)
            if names is not None:
                for idx in rig.overlay_indices():
                    yield str(names[idx]), jp[idx]
                return
        if getattr(rig, "is_template", False):
            show = self._POSE_OVERLAY_TEMPLATE
            if getattr(self, "_pose_show_fingers", False):
                show = show | self._POSE_OVERLAY_FINGERS
        else:
            show = self._POSE_OVERLAY_JOINTS
        for name, idx in sem.items():
            if name in show:
                yield name, jp[idx]

    def _toggle_pose_fingers(self):
        self._pose_show_fingers = not getattr(self, "_pose_show_fingers", False)
        btn = getattr(self, "fingers_btn", None)
        if btn is not None:
            btn.configure(fg_color="#5B8FA8" if self._pose_show_fingers else BORDER,
                          text_color="#FFFFFF" if self._pose_show_fingers else TEXT)
        if self._pose_bg_pil is not None:
            self._fast_pose_overlay()      # instant dot refresh
        else:
            self._request_render()

    def _draw_joint_overlay(self, frame: np.ndarray):
        """Burn small joint markers into the rendered frame (cheap — this
        runs on the background render thread, before the frame is handed
        to Tk) and record their screen positions for click hit-testing."""
        rig = self._rig
        if rig is None:
            self._joint_screen = {}
            return
        R = _camera_matrix(self.rot_y, self.rot_x)
        H, W = frame.shape[:2]
        fov = H / 1.4
        screen = {}
        for name, pos in self._iter_rig_joints():
            p = (np.asarray(pos, np.float32) @ R.T)
            p[0] += self.pan_x; p[1] += self.pan_y
            p[2] += 3.2 / max(self.zoom, 0.05)
            z = p[2] if abs(p[2]) > 0.05 else 0.05
            sx = int((p[0] / z) * fov + W / 2)
            sy = int((-p[1] / z) * fov + H / 2)
            screen[name] = (sx, sy, float(z))
            if 0 <= sx < W and 0 <= sy < H:
                hl = name == self._drag_joint
                col = np.array([255, 196, 64] if hl else [80, 220, 255], np.uint8)
                r = 10 if hl else 7
                x0, x1 = max(0, sx - r), min(W, sx + r + 1)
                y0, y1 = max(0, sy - r), min(H, sy + r + 1)
                frame[y0:y1, x0:x1] = col
        self._joint_screen = screen

    def _hit_joint(self, cx, cy, radius=30):
        ox, oy = getattr(self, "_render_off", (0, 0))
        scale = self._render_scale or 1.0
        ix = (cx - ox) / scale
        iy = (cy - oy) / scale
        best, best_d = None, radius
        for name, (sx, sy, _z) in self._joint_screen.items():
            d = math.hypot(sx - ix, sy - iy)
            if d <= best_d:
                best, best_d = name, d
        return best

    def _pose_on_press(self, e, btn):
        if btn != 1 or self._rig is None:
            self._last_xy = (e.x, e.y)
            return
        hit = self._hit_joint(e.x, e.y)
        if hit is not None:
            self._drag_joint = hit
            _sx, _sy, z = self._joint_screen[hit]
            self._drag_vz = z if z > 0.05 else 3.2
            self._set_status(f"Dragging joint '{hit}'.", PURPLE)
        else:
            self._drag_joint = None
        self._last_xy = (e.x, e.y)

    def _pose_on_drag(self, e, btn):
        dx = e.x - self._last_xy[0]
        dy = e.y - self._last_xy[1]
        self._last_xy = (e.x, e.y)
        if btn == 1 and self._drag_joint is not None:
            # Task #103: coalesce rapid Motion events instead of running
            # the expensive recompute+render chain on every single one —
            # see _pending_drag_dx comment in __init__ for why.
            self._pending_drag_dx += dx
            self._pending_drag_dy += dy
            if not self._drag_flush_pending:
                self._drag_flush_pending = True
                self.after(33, self._flush_drag_recompute)
            return
        if btn == 1:
            self.rot_y -= dx * 0.011
            self.rot_x -= dy * 0.011
        else:
            self.pan_x += dx * 0.004 / self.zoom
            self.pan_y -= dy * 0.004 / self.zoom
        self._kick_fast_render()
        self._request_render()

    def _flush_drag_recompute(self):
        """Runs at most ~30x/sec while a joint is being dragged (Task #103),
        applying the SUM of whatever deltas accumulated since the last
        flush instead of one recompute+render per raw mouse-move event."""
        self._drag_flush_pending = False
        dx, dy = self._pending_drag_dx, self._pending_drag_dy
        self._pending_drag_dx = 0.0
        self._pending_drag_dy = 0.0
        if self._drag_joint is None or (dx == 0 and dy == 0):
            return
        self._pose_apply_drag_position(dx, dy)
        # More motion may have queued up during this flush's own work
        # (recompute + render can take noticeably longer than 33ms on a
        # dense mesh) — if so, schedule another flush rather than relying
        # on a Motion event that may not come if the mouse has stopped.
        if (self._pending_drag_dx or self._pending_drag_dy) and self._drag_joint is not None:
            self._drag_flush_pending = True
            self.after(33, self._flush_drag_recompute)

    @staticmethod
    def _harden_segmented(seg, command, label=""):
        """Make a CTkSegmentedButton's command actually fire.

        This CustomTkinter build intermittently fails to dispatch a widget's
        command: the segment highlights (the widget repaints itself) but the
        callback never runs. On the section selector that showed up as the
        tab reading "Texture Patch" while the toolbar underneath still said
        "Compare / Transfer". Verified with the callback-exception hook —
        nothing is raised, the command is simply never invoked, and a raw
        <Button-1> probe confirmed the click reaches the right widget.

        Bind each segment's internal canvas and label directly and drive
        .set() + the command ourselves. Guarded: CTk's _buttons_dict is
        private, so if it ever moves we leave the widget on its own
        dispatch rather than breaking the panel.
        """
        try:
            names = []
            for val, btn in getattr(seg, "_buttons_dict", {}).items():
                for attr in ("_canvas", "_text_label"):
                    w = getattr(btn, attr, None)
                    if w is None:
                        continue
                    w.bind("<Button-1>",
                           lambda _e, v=val: (seg.set(v), command(v)),
                           add="+")
                names.append(val)
            _dbg(f"segmented '{label}': direct-bound {names}")
        except Exception as e:
            _dbg(f"segmented '{label}': could not direct-bind ({e})")

    # Which foot belongs to which knee and which thigh. The chain in the
    # 118-bone template is  lHipJ -> lThigh -> lShin(knee) -> lFoot(ankle).
    _LEG_IK_CHAINS = {"lFoot": ("lThigh", "lShin"),
                      "rFoot": ("rThigh", "rShin")}

    def _pose_leg_ik(self, joint, target):
        """Two-bone IK for a leg: drag the foot, the WHOLE leg follows.

        Posing is forward-kinematic, so dragging the ankle rotated the shin
        about the knee and left the thigh exactly where it was — the leg
        "bends from the knee, not the hip". Correct FK, wrong expectation:
        every posing tool moves the whole limb when you pull its end.

        Solve the classic 2-bone problem instead. With the thigh's pivot P
        fixed and bone lengths L1 (P->knee) and L2 (knee->ankle), place the
        knee K on the circle where the two bones can still meet the target,
        then let the existing rotate_joint_to do the actual moving — first
        aiming the shin at K (which swings the thigh, and carries the foot
        with it), then aiming the foot at the target. Going through
        rotate_joint_to matters: it is the path that preserves bone lengths
        exactly and accumulates joint_R, so the skinning stays rigid.

        The bend plane is taken from where the knee currently is, so the
        knee keeps pointing the way it already points instead of snapping
        to some arbitrary axis. Returns True if it handled the drag.
        """
        rig = self._rig
        chain = self._LEG_IK_CHAINS.get(joint)
        if rig is None or chain is None or not hasattr(rig, "rotate_joint_to"):
            return False
        thigh, shin = chain
        pos = dict(self._iter_rig_joints())
        if not all(n in pos for n in (thigh, shin, joint)):
            return False
        try:
            P = np.asarray(pos[thigh], np.float32)
            K = np.asarray(pos[shin], np.float32)
            A = np.asarray(pos[joint], np.float32)
            T = np.asarray(target, np.float32)

            L1 = float(np.linalg.norm(K - P))
            L2 = float(np.linalg.norm(A - K))
            if L1 < 1e-6 or L2 < 1e-6:
                return False

            v = T - P
            d = float(np.linalg.norm(v))
            if d < 1e-6:
                return False
            # Keep the target reachable: a leg cannot stretch, and at full
            # extension the knee solution degenerates.
            d = float(np.clip(d, abs(L1 - L2) + 1e-4, (L1 + L2) - 1e-4))
            u = v / float(np.linalg.norm(v))
            T = P + u * d

            # Knee lies a along P->T, h off to the side.
            a = (L1 * L1 - L2 * L2 + d * d) / (2.0 * d)
            h = float(np.sqrt(max(L1 * L1 - a * a, 0.0)))

            # POLE VECTOR — a fixed forward direction, NOT the knee's current
            # one. Deriving the bend plane from where the knee already is
            # picks the minimum-change solution: as the foot moves, the
            # offset direction quietly counter-rotates and the knee lands
            # almost exactly where it started (measured 4.6mm of knee travel
            # for a 40cm foot move). Valid geometry, but it is precisely the
            # "bends from the knee, not the hip" behaviour being complained
            # about — the thigh never goes anywhere.
            #
            # A knee is a hinge that points forward, so pin the bend plane to
            # the body's forward axis. The thigh then has to swing to follow
            # the foot, which is what a leg does.
            pole = np.zeros(3, np.float32)
            pole[int(getattr(rig, "depth_axis", 2))] = 1.0
            perp = pole - float(np.dot(pole, u)) * u
            n = float(np.linalg.norm(perp))
            if n < 1e-5:
                # Foot dragged straight along the forward axis — fall back to
                # the current bend plane rather than giving up.
                cur = K - P
                perp = cur - float(np.dot(cur, u)) * u
                n = float(np.linalg.norm(perp))
                if n < 1e-5:
                    return False
            K_new = P + a * u + h * (perp / n)

            rig.rotate_joint_to(shin, K_new)     # swings thigh + shin + foot
            rig.rotate_joint_to(joint, T)        # then settle the ankle
        except Exception as e:
            _dbg(f"_pose_leg_ik failed, falling back to FK: {e!r}")
            return False
        return True

    def _pose_apply_drag_position(self, dx=0, dy=0):
        rig = self._rig
        if rig is None or self._drag_joint is None:
            return
        scale = self._render_scale or 1.0
        fov = getattr(self, '_render_h', VIEW_H) / 1.4
        dpx, dpy = dx / scale, dy / scale
        vz = self._drag_vz
        dvx, dvy = dpx * vz / fov, -dpy * vz / fov
        R = _camera_matrix(self.rot_y, self.rot_x)
        dp = np.array([dvx, dvy, 0.0], np.float32) @ R
        cur = dict(self._iter_rig_joints()).get(self._drag_joint)
        if cur is None:
            return
        newpos = np.asarray(cur, np.float32) + dp
        # Dragging the FOOT should move the whole leg, not just bend the knee.
        if self._pose_leg_ik(self._drag_joint, newpos):
            self._fast_pose_overlay()
            return
        try:
            if hasattr(rig, "rotate_joint_to"):
                # Fixed-pivot rig: the drag becomes a rotation about the
                # parent joint — bone length (and every descendant's
                # distance from the pivot) is preserved exactly, so no
                # radial stretch is possible no matter how it's dragged.
                rig.rotate_joint_to(self._drag_joint, newpos)
            else:
                rig.set_joint_position(self._drag_joint, newpos)
        except Exception as e:
            self._set_status(f"Joint move failed: {e}", ERR)
            return
        # Task #120: fast overlay only — no 11-second re-render during drag.
        # User clicks "Preview Pose" when satisfied to trigger the full LBS render.
        self._fast_pose_overlay()

    def _pose_on_release(self, e, btn):
        if self._drag_joint is not None:
            self._set_status(
                f"Joint '{self._drag_joint}' moved — click 'Preview Pose' "
                f"to render the deformed mesh, or Reset to undo.", AMBER)
        self._drag_joint = None

    # ── Task #120: fast joint-dot overlay (no full re-render during drag) ──
    def _fast_pose_overlay(self):
        """Redraw joint dots on the cached background instantly (no 3D render).
        Called every drag tick so dots feel responsive even on a 400k-face mesh
        that takes 11 seconds for a full render."""
        bg = self._pose_bg_pil
        if bg is None:
            return
        arr = np.array(bg, dtype=np.uint8)
        H, W = arr.shape[:2]
        ox, oy = getattr(self, "_render_off", (0, 0))
        scale = self._render_scale or 1.0
        R = _camera_matrix(self.rot_y, self.rot_x)
        fov = getattr(self, '_render_h', VIEW_H) / 1.4 * scale
        screen = {}
        for name, pos in self._iter_rig_joints():
            p = (np.asarray(pos, np.float32) @ R.T)
            p[0] += self.pan_x; p[1] += self.pan_y
            p[2] += 3.2 / max(self.zoom, 0.05)
            z = p[2] if abs(p[2]) > 0.05 else 0.05
            sx = int((p[0] / z) * fov + W / 2)
            sy = int((-p[1] / z) * fov + H / 2)
            screen[name] = (sx, sy, float(z))
            if 0 <= sx < W and 0 <= sy < H:
                hl = (name == self._drag_joint)
                col = np.array([255, 196, 64] if hl else [80, 220, 255], np.uint8)
                r = 5 if hl else 3
                arr[max(0, sy - r):min(H, sy + r + 1),
                    max(0, sx - r):min(W, sx + r + 1)] = col
        self._joint_screen = screen
        try:
            img = Image.fromarray(arr, "RGB")
            tk_img = ImageTk.PhotoImage(img)
            self._tk_img = tk_img        # keep Tk reference alive
            self.canvas.delete("all")
            self.canvas.create_image(ox, oy, anchor="nw", image=self._tk_img)
        except Exception:
            pass

    # ── Task #118: rotation-based LBS pose deformation ──────────────────────
    def _compute_lbs_deformed(self) -> np.ndarray:
        """Rotation-based LBS: preserves bone lengths exactly.

        For each bone (parent→child):
          1. Compute the rotation R that takes the rest-pose bone direction
             to the effective current direction.
          2. Apply: v_posed = R @ (v - rest_parent) + rest_parent + parent_delta
          3. Blend vertex displacements by rest-pose skin weights.

        "Effective" joint positions propagate parent deltas down the hierarchy
        so that dragging the shoulder moves the whole arm rigidly rather than
        stretching it: the elbow/wrist stay fixed relative to the shoulder even
        though rig.set_joint_position() only updates the one dragged joint.
        """
        rig = self._rig
        if rig is None or self._pose_rest_joints is None or self.verts is None:
            return None
        if not (hasattr(rig, "names") and hasattr(rig, "joint_pos")
                and hasattr(rig, "parents") and hasattr(rig, "widx")
                and hasattr(rig, "wval")):
            return None

        names   = rig.names    # index → joint name (array-like)
        parents = rig.parents  # index → parent index (-1 for roots)
        n       = len(names)
        rest    = self._pose_rest_joints  # {name: np.float32 (3,)}

        # ── Step 1: effective joint positions ────────────────────────────
        # TemplateRig118.rotate_joint_to() already FK-rotates every
        # descendant, so rig.joint_pos IS the posed skeleton — use it
        # directly (propagating parent deltas again would double-apply).
        # The heuristic rig's set_joint_position() moves ONLY the dragged
        # joint, so there we still propagate each parent's delta down the
        # chain so the whole limb moves without shearing.
        if getattr(rig, "fk_propagates", False):
            eff = np.asarray(rig.joint_pos, np.float32).copy()
        else:
            eff = np.empty((n, 3), np.float32)
            for i in range(n):
                nm  = str(names[i])
                raw = rig.joint_pos[i].copy()
                p   = int(parents[i])
                if p >= 0 and rest.get(str(names[p])) is not None:
                    parent_delta = eff[p] - np.asarray(rest[str(names[p])], np.float32)
                    eff[i] = raw + parent_delta
                else:
                    eff[i] = raw

        # ── Step 2: rest-pose weights (captured at rig build time) ───────
        widx = getattr(self, "_pose_rest_widx", rig.widx)   # (V, K) int
        wval = getattr(self, "_pose_rest_wval", rig.wval)   # (V, K) float32

        verts      = self.verts                             # (V, 3)
        total_disp = np.zeros_like(verts)

        # ── Preferred path: TRUE per-joint accumulated-rotation LBS ──────
        # Each bone i carries its real FK rotation-since-rest (joint_R).
        # A skinned vertex is rotated RIGIDLY about its joint's rest head by
        # that rotation, then the head is moved to its posed position:
        #     v_posed = Σ_i w_i · ( R_rel_i @ (v_rest − rest_head_i) + posed_head_i )
        # Because each contribution is a rigid rotation about the joint pivot,
        # limb cross-sections are preserved exactly — this is what fixes the
        # arm/hand "thinning" the old direction-swing approximation produced
        # (it re-derived rotation from the bone→child direction, which loses
        # twist and collapses at terminal bones like hands/feet).
        joint_R = getattr(rig, "joint_R", None)
        rest_R  = getattr(self, "_pose_rest_R", None)

        # ── VOLUME-PRESERVING PATH (dual-quaternion skinning) ────────────
        # Linear blending averages per-bone POSITIONS, and the average of two
        # rigid results is NOT rigid — it cuts the corner, so a limb loses
        # cross-section as it swings ("the leg mass should never change").
        # DQS blends the bone TRANSFORMS as unit dual quaternions and applies
        # the single blended rigid motion, so volume is preserved by
        # construction. This is what Blender's "Preserve Volume" does.
        # Measured on body_female with Blender weights, whole-mesh volume
        # change vs rest:  25° LBS +0.07% / DQS +0.26%;  45° LBS −0.45% /
        # DQS +0.11%;  70° LBS −1.55% / DQS −0.36%. DQS is ~4x better at the
        # sharp angles where the artifact actually shows, and never worse.
        # Falls straight through to linear blending if anything is missing.
        if joint_R is not None and rest_R is not None:
            try:
                from aria_dqs import dqs_pose
                bR, bt = {}, {}
                for i in range(n):
                    nm = str(names[i])
                    rh = rest.get(nm)
                    rr = rest_R.get(nm)
                    if rh is None or rr is None:
                        continue
                    R_rel = (np.asarray(joint_R[i], np.float32)
                             @ np.asarray(rr, np.float32).T)
                    rh = np.asarray(rh, np.float32)
                    bR[i] = R_rel
                    bt[i] = eff[i] - R_rel @ rh
                dq = dqs_pose(verts, widx, wval, bR, bt)
                if dq is not None and dq.shape == verts.shape \
                        and np.isfinite(dq).all():
                    return dq
            except Exception as e:
                print(f"[SkinPatch3D] DQS unavailable, using linear blend: {e}")

        if joint_R is not None and rest_R is not None:
            posed = np.zeros_like(verts)
            wsum  = np.zeros(len(verts), np.float32)
            for i in range(n):
                nm = str(names[i])
                w_i = (wval * (widx == i)).sum(axis=1)      # (V,)
                if float(w_i.max()) < 1e-6:
                    continue
                rest_head = rest.get(nm)
                rr = rest_R.get(nm)
                if rest_head is None or rr is None:
                    continue
                rest_head = np.asarray(rest_head, np.float32)
                R_rel = (np.asarray(joint_R[i], np.float32)
                         @ np.asarray(rr, np.float32).T).astype(np.float32)
                contrib = (verts - rest_head[None, :]) @ R_rel.T + eff[i][None, :]
                posed += w_i[:, None] * contrib
                wsum  += w_i
            good = wsum > 1e-6
            if good.any():
                posed[good] /= wsum[good][:, None]
            posed[~good] = verts[~good]                     # unweighted → stay
            return posed.astype(np.float32)

        # ── Fallback (rigs without rotation tracking): direction-swing ───
        # Step 3: per-bone rotation + translation blend
        for i in range(n):
            nm = str(names[i])
            p  = int(parents[i])

            # Vertices influenced by bone i
            bone_mask = (widx == i)                    # (V, K) bool
            w_i = (wval * bone_mask).sum(axis=1)       # (V,) float32
            if float(w_i.max()) < 1e-6:
                continue

            rest_child = rest.get(nm)
            if rest_child is None:
                continue
            rest_child = np.asarray(rest_child, np.float32)

            if p < 0:
                # Root joint: pure translation only
                delta = eff[i] - rest_child
                total_disp += w_i[:, None] * delta[None, :]
                continue

            parent_nm  = str(names[p])
            rest_par   = rest.get(parent_nm)
            if rest_par is None:
                continue
            rest_par = np.asarray(rest_par, np.float32)

            rest_dir = rest_child - rest_par
            rest_len = float(np.linalg.norm(rest_dir))
            if rest_len < 1e-6:
                continue

            curr_par   = eff[p]
            curr_child = eff[i]
            curr_dir   = curr_child - curr_par
            curr_len   = float(np.linalg.norm(curr_dir))
            if curr_len < 1e-6:
                continue

            # Rotation from rest bone direction to current bone direction
            R = _rotation_from_vectors(rest_dir / rest_len, curr_dir / curr_len)

            # Translation of this bone's pivot (parent joint movement)
            parent_delta = curr_par - rest_par  # (3,)

            # displacement = (R − I) @ (v − rest_par) + parent_delta
            v_c  = verts - rest_par[None, :]          # (V, 3) centred at rest parent
            disp = (v_c @ R.T - v_c) + parent_delta[None, :]  # (V, 3)

            total_disp += w_i[:, None] * disp

        return (verts + total_disp).astype(np.float32)

    def _preview_pose(self):
        """Button handler: compute LBS deformation and trigger a full render
        so the user sees the mesh actually deformed (not just dots moved)."""
        _dbg("_preview_pose: COMMAND FIRED")
        if self._rig is None:
            self._set_status("No rig — open a model first.", ERR)
            return
        self._set_status("Computing pose deformation…", AMBER)
        posed = self._compute_lbs_deformed()
        if posed is None:
            self._set_status(
                "Pose preview failed — rig may not expose LBS weights.", ERR)
            return
        self._pose_preview_verts = posed
        self._pose_bg_pil = None   # force re-cache on next render
        self._request_render()
        self._set_status("Rendering posed mesh… (this takes ~10 s on large models)", AMBER)

    def _reset_pose(self):
        if self._rig is None or not hasattr(self, "_pose_rest_pos"):
            return
        for name, pos in self._pose_rest_pos.items():
            try:
                self._rig.set_joint_position(name, pos.copy())
            except Exception:
                pass
        # Restore the accumulated-rotation baseline so the true-rotation LBS
        # returns to rest (R_rel → identity); otherwise joint_R keeps its
        # posed rotation and the mesh stays deformed after a reset.
        if hasattr(self._rig, "joint_R") and getattr(self, "_pose_rest_R", None) \
                and hasattr(self._rig, "sem"):
            for nm, i in self._rig.sem.items():
                rr = self._pose_rest_R.get(nm)
                if rr is not None:
                    self._rig.joint_R[i] = rr.copy()
        self._pose_preview_verts = None   # clear LBS preview
        self._pose_bg_pil = None          # force fresh background on next render
        self._set_status("Pose reset to rest position.", AMBER)
        self._request_render()

    def _save_rig(self):
        if self._rig is None:
            return
        path = self.tex_path or os.path.join(
            self.output_dir, f"{self.model_name}.tmp")
        try:
            self._rig.save_sidecar(path)
        except Exception as e:
            self._set_status(f"Save Rig failed: {e}", ERR)
            return
        self._set_status(
            f"✅ Rig saved ({os.path.basename(path)}.autorig_sidecar.json) — "
            f"the Model Viewer will pick up this pose too.", GREEN)

    def _apply_pose_to_model(self):
        """Pose doesn't move texture pixels, only joints, so there's no new
        texture to hand back — instead we ask the rig itself for its
        currently-posed vertex positions (FK-applied) and let the caller
        decide what to do with them. Falls back to a friendly explanation
        if the rig doesn't expose posed verts directly."""
        if self._rig is None or self._apply_callback is None:
            return
        posed = getattr(self._rig, "posed_points", None)
        if posed is None and hasattr(self._rig, "apply_pose_to_points"):
            try:
                posed = self._rig.apply_pose_to_points(self.verts)
            except Exception:
                posed = None
        if posed is None:
            self._set_status(
                "This rig doesn't expose posed vertex output to apply "
                "live — use Save Rig, then re-open the model in the Model "
                "Viewer to see the pose.", AMBER)
            return
        self._set_status(
            f"✅ Posed mesh ready — re-open {self._source_label or 'the model'} "
            f"in the Model Viewer to see it (rig sidecar saved automatically).",
            GREEN)
        try:
            self._rig.save_sidecar(self.tex_path or self.model_name)
        except Exception:
            pass

    # ══════════════════════════════════════════════════════════════════
    # CLOTHING — since ARIA's loader fuses body+outfit into one mesh with
    # no retained per-piece identity (confirmed: trimesh scenes get
    # force-concatenated on load), there's no ready-made "this is the
    # shirt" index. Magic Wand here instead flood-fills across the mesh's
    # own vertex-adjacency graph by color similarity — same idea as the
    # texture-space wand, just walking mesh topology instead of pixels.
    # This correctly isolates a contiguous, differently-colored garment
    # in one click on most models; deeply fused/same-colored geometry is
    # a known limit of this best-effort approach (no ground-truth piece
    # boundaries exist to fall back on).
    # ══════════════════════════════════════════════════════════════════
    def _set_wand_depth(self, depth: int):
        """S/M/L/XL applies to the CURRENTLY SELECTED tool only — each tool
        remembers its own size (wand/shell = flood-fill depth; airbrush/paint
        = brush radius)."""
        mode = getattr(self, "_cloth_mode", "wand")
        radius = {30: 16, 80: 26, 200: 40, 500: 62}.get(depth, 30)
        if mode in ("airbrush", "paint"):
            self._tool_sizes[mode] = radius
            self._airbrush_radius = radius      # legacy fallback
        elif mode in ("clone", "heal"):
            # model-space radius (mesh normalised to ~1.4-unit sphere)
            self._tool_sizes[mode] = {30: 0.05, 80: 0.09,
                                      200: 0.15, 500: 0.24}.get(depth, 0.15)
        else:
            self._cloth_wand_depth = depth
            self._tool_sizes["wand"] = depth
            self._tool_sizes["shell"] = depth
        labels = {30: "S", 80: "M", 200: "L", 500: "XL"}
        lbl = labels.get(depth, str(depth))
        # Highlight active button, reset others
        active_color = "#5B8FA8"   # teal-ish active
        for k, btn in getattr(self, "_wand_size_btns", {}).items():
            if k == lbl:
                btn.configure(fg_color=active_color, text_color="#FFFFFF")
            else:
                btn.configure(fg_color=BORDER, text_color=TEXT)
        self._set_status(
            f"Wand brush: {lbl} ({depth} hops) — click model surface to select.", AMBER)

    def _ensure_adjacency_built(self):
        if self._adj is not None or self.verts is None or self.faces is None:
            return
        try:
            import scipy.sparse as sp
        except Exception as e:
            self._set_status(
                f"Clothing tools need scipy (not installed: {e}).", ERR)
            return
        n = len(self.verts)
        f = self.faces
        i = np.concatenate([f[:, 0], f[:, 1], f[:, 2], f[:, 1], f[:, 2], f[:, 0]])
        j = np.concatenate([f[:, 1], f[:, 2], f[:, 0], f[:, 0], f[:, 1], f[:, 2]])
        data = np.ones(len(i), np.float32)
        self._adj = sp.csr_matrix((data, (i, j)), shape=(n, n))
        self._set_status(
            "Clothing tools ready — Magic Wand a garment region, then "
            "Remove / Recolor / Swap, or Move (drag) to nudge it.", GREEN)

    def _cloth_flood_fill(self, seed_idx: int, tolerance: float) -> np.ndarray:
        n = len(self.verts)
        if self._base_vcol is None:
            # No texture baked — treat every vertex as the same color; select by
            # connectivity only (all vertices reachable within depth hops)
            seed_color = np.zeros(3, np.float32)
            vcol = np.zeros((n, 3), np.float32)
        else:
            vcol = self._base_vcol.astype(np.float32)
            seed_color = vcol[seed_idx]
        diff = np.linalg.norm(vcol - seed_color, axis=1)
        color_ok = diff <= tolerance
        comp = np.zeros(n, bool)
        comp[seed_idx] = True
        max_hops = getattr(self, "_cloth_wand_depth", 200)
        for _ in range(max_hops):
            grown = (self._adj.dot(comp.astype(np.float32)) > 0) | comp
            grown &= color_ok
            if not (grown ^ comp).any():
                break
            comp = grown
        return comp

    # BUILD-1338: Shell select — Blender-style "Select Linked". Returns the
    # ENTIRE connected mesh component containing the clicked vertex,
    # ignoring color completely. Garments on game-style models are almost
    # always separate closed shells floating just above the body mesh
    # (verified on body_female.obj: dress = its own 22k-vert component,
    # body fully modeled underneath), so this selects a whole dress in one
    # click where the color wand fragments on patterned fabric.
    def _cloth_shell_select(self, seed_idx: int) -> np.ndarray:
        # Connectivity is computed in WELD space (position-welded groups,
        # see _weld_groups), not raw index space. The loader keeps every
        # UV-seam-duplicated vertex separate, so in raw index space one
        # dress fragments into a shell per UV island (observed live:
        # 9,003-vert hem, 650-vert panel, ...). Welding coincident
        # positions first reconnects those islands, matching what Blender
        # shows for the same mesh — one click = the whole garment.
        try:
            import scipy.sparse as _sp
            from scipy.sparse.csgraph import connected_components
            vg = getattr(self, "_vgroup", None)
            if vg is None or len(vg) != len(self.verts):
                vg = _weld_groups(self.verts)
                self._vgroup = vg
            ng = int(vg.max()) + 1
            F = self.faces
            ga, gb, gc = vg[F[:, 0]], vg[F[:, 1]], vg[F[:, 2]]
            rows = np.concatenate([ga, gb, gc])
            cols = np.concatenate([gb, gc, ga])
            A = _sp.coo_matrix(
                (np.ones(len(rows), np.float32), (rows, cols)),
                shape=(ng, ng))
            _, labels = connected_components(A, directed=False)
            return labels[vg] == labels[vg[seed_idx]]
        except Exception:
            # scipy unavailable — fall back to raw-index hop growth on the
            # wand adjacency (still selects the clicked UV island).
            n = len(self.verts)
            comp = np.zeros(n, bool)
            comp[seed_idx] = True
            while True:
                grown = (self._adj.dot(comp.astype(np.float32)) > 0) | comp
                if not (grown ^ comp).any():
                    return comp
                comp = grown

    def _cloth_on_press(self, e, btn):
        self._last_xy = (e.x, e.y)
        self._drag_start_xy = (e.x, e.y)
        _dbg(f"_cloth_on_press: btn={btn}, mode={self._cloth_mode}, "
             f"xy=({e.x},{e.y}), vid_buf={'set' if self._vid_buf is not None else None}")
        if btn != 1:
            return
        # Edit-layer stroke: snapshot now, fold into the active layer on
        # release (tools below edit the displayed arrays exactly as usual).
        if self._editlayers_active() and self._cloth_mode in (
                "paint", "airbrush", "clone", "heal", "move"):
            self._editlayer_stroke_begin()
        if self._cloth_mode in ("wand", "shell"):
            if self._vid_buf is None:
                self._set_status(
                    "Still rendering — wait a moment and click again.", AMBER)
                return
            ox, oy = getattr(self, "_render_off", (0, 0))
            scale = self._render_scale or 1.0
            ix = int((e.x - ox) / scale)
            iy = int((e.y - oy) / scale)
            _dbg(f"_cloth_on_press: mapped to ix={ix}, iy={iy}, "
                 f"buf_shape={self._vid_buf.shape}")
            if iy < 0 or ix < 0 or iy >= self._vid_buf.shape[0] or ix >= self._vid_buf.shape[1]:
                self._set_status("That click landed outside the canvas image.", AMBER)
                return
            vid = int(self._vid_buf[iy, ix])
            _dbg(f"_cloth_on_press: vid={vid}")
            if vid < 0:
                self._set_status("That click missed the model surface.", AMBER)
                return
            if self._adj is None:
                self._ensure_adjacency_built()
            if self._adj is None:
                self._set_status(
                    "Adjacency not built — scipy may be missing.", ERR)
                return
            try:
                if self._cloth_mode == "shell":
                    # BUILD-1338: whole connected component, color-blind
                    self._cloth_mask = self._cloth_shell_select(vid)
                else:
                    self._cloth_mask = self._cloth_flood_fill(
                        vid, float(self.cloth_tolerance_var.get()))
            except Exception as ex:
                self._set_status(f"Wand flood-fill error: {ex}", ERR)
                return
            n = int(self._cloth_mask.sum())
            for b in (self.cloth_remove_btn, self.cloth_recolor_btn,
                      self.cloth_swap_btn):
                b.configure(state="normal" if n else "disabled")
            tool_lbl = ("Shell" if self._cloth_mode == "shell"
                        else "Magic Wand")
            self._set_status(
                f"{tool_lbl} selected {n:,} vertices — Remove / Recolor / "
                f"Swap, or switch to Move (drag).", GREEN)
            self._request_render()
        elif self._cloth_mode == "move" and self._cloth_mask is not None:
            self._cloth_undo_stack_push()
        elif self._cloth_mode == "airbrush":
            # One undo snapshot per stroke, then start painting.
            self._cloth_undo_stack_push_vcol()
            self._airbrush_active = True
            self._airbrush_paint(e.x, e.y)
        elif self._cloth_mode == "paint":
            self._cloth_undo_stack_push_vcol()
            self._airbrush_active = True
            self._paint_apply(e.x, e.y)
        elif self._cloth_mode == "clone":
            pick = self._pick_model_vertex(e.x, e.y)
            if pick is None:
                self._set_status("That click missed the model surface.", AMBER)
                return
            ctrl_held = bool(getattr(e, "state", 0) & 0x4)
            if ctrl_held or self._clone_src is None:
                self._clone_src = (pick[0], pick[2].copy())
                self._clone_tanchor = None
                self._set_status(
                    f"Clone source set on model {pick[0]} — now drag over the "
                    f"target (same model or the other one) to stamp.", GREEN)
                return
            self._cloth_undo_push_full()
            self._clone_tanchor = None          # new stroke → re-anchor delta
            self._clone_active = True
            self._clone_apply(e.x, e.y)
        elif self._cloth_mode == "heal":
            self._cloth_undo_push_full()
            self._airbrush_active = True
            self._heal_apply(e.x, e.y)

    def _cloth_on_drag(self, e, btn):
        dx = e.x - self._last_xy[0]
        dy = e.y - self._last_xy[1]
        self._last_xy = (e.x, e.y)
        if btn == 1 and self._cloth_mode == "airbrush":
            self._airbrush_paint(e.x, e.y)
            return
        if btn == 1 and self._cloth_mode == "paint":
            self._paint_apply(e.x, e.y)
            return
        if btn == 1 and self._cloth_mode == "clone" and self._clone_active:
            self._clone_apply(e.x, e.y)
            return
        if btn == 1 and self._cloth_mode == "heal":
            self._heal_apply(e.x, e.y)
            return
        if btn == 1 and self._cloth_mode == "move" and self._cloth_mask is not None \
                and self._cloth_mask.any():
            scale = self._render_scale or 1.0
            fov = getattr(self, '_render_h', VIEW_H) / 1.4
            vz = 3.2 / max(self.zoom, 0.05)
            dpx, dpy = dx / scale, dy / scale
            dvx, dvy = dpx * vz / fov, -dpy * vz / fov
            R = _camera_matrix(self.rot_y, self.rot_x)
            dp = (np.array([dvx, dvy, 0.0], np.float32) @ R)
            self.verts[self._cloth_mask] += dp
            self._request_render()
            return
        # Magic Wand is click-only, same as the texture-patch "wand"/"dest"
        # modes (see _on_drag's equivalent guard). Without this, the tiny
        # sub-pixel mouse jitter that happens during almost any real human
        # click fires a B1-Motion event right after ButtonPress-1, and that
        # fell straight into the rotate branch below — so a wand click that
        # DID select something also rotated the camera, on top of which the
        # selection previously had no visible highlight at all (see
        # _selection_tinted_colors). Together those two bugs made a working
        # selection indistinguishable from "nothing happened, camera moved."
        if btn == 1 and self._cloth_mode == "wand":
            return
        if btn == 1:
            self.rot_y -= dx * 0.011
            self.rot_x -= dy * 0.011
        else:
            self.pan_x += dx * 0.004 / self.zoom
            self.pan_y -= dy * 0.004 / self.zoom
        self._kick_fast_render()
        self._request_render()

    def _cloth_on_release(self, e, btn):
        if self._cloth_mode == "move" and self._cloth_mask is not None and self._cloth_mask.any():
            self._set_status(
                "Garment moved — Apply to Model to push the change live, "
                "or Undo to revert.", AMBER)
        elif self._cloth_mode == "airbrush" and self._airbrush_active:
            self._airbrush_active = False
            self._set_status(
                "Airbrushed — nearby surface colour blended in to smooth the "
                "patchiness. Keep brushing, Undo, or Save/Apply to keep it.",
                GREEN)
        elif self._cloth_mode == "paint" and self._airbrush_active:
            self._airbrush_active = False
            self._set_status(
                "Painted skin tone on. Keep brushing to build it up, pick "
                "another swatch, Undo, or Save/Apply to keep it.", GREEN)
        elif self._cloth_mode == "clone" and self._clone_active:
            self._clone_active = False
            self._set_status(
                "Clone stroke done — keep stamping, Ctrl+click a new source, "
                "Undo, or Save/Apply to keep it.", GREEN)
        elif self._cloth_mode == "heal" and self._airbrush_active:
            self._airbrush_active = False
            self._set_status(
                "Healed — surface relaxed into its surroundings. Keep "
                "brushing, Undo, or Save/Apply to keep it.", GREEN)
        # Fold this stroke into the active edit layer (if any).
        if self._editlayers_active() and self._stroke_v0 is not None:
            self._editlayer_stroke_commit()
        self._drag_start_xy = None

    def _cloth_undo_stack_push_vcol(self):
        """Snapshot vertex colours before an airbrush stroke, for Undo."""
        if self._suppress_base_undo:
            return
        if self._base_vcol is not None:
            self._undo_stack.append(("vcol", self._base_vcol.copy()))
            if len(self._undo_stack) > 20:
                self._undo_stack.pop(0)
            try:
                self.cloth_undo_btn.configure(state="normal")
            except Exception:
                pass

    def _airbrush_paint(self, sx, sy):
        """Smart airbrush: for every vertex under the brush, blend its colour
        toward the average colour of its immediate neighbours (one Laplacian
        smoothing step) plus the mean of the brushed patch. That samples the
        very-near surrounding surface and evens out mottled/patchy skin while
        keeping large-scale gradients — the shading itself is added later by
        the lighting pass, so only the flat albedo noise gets smoothed."""
        if self._base_vcol is None or self._vid_buf is None or self.verts is None:
            return
        if self._adj is None:
            self._ensure_adjacency_built()
        if self._adj is None:
            return
        ox, oy = getattr(self, "_render_off", (0, 0))
        scale = self._render_scale or 1.0
        ix = int((sx - ox) / scale)
        iy = int((sy - oy) / scale)
        r = int(self._tool_sizes.get("airbrush",
                                     getattr(self, "_airbrush_radius", 30)))
        H, W = self._vid_buf.shape
        y0 = max(0, iy - r); y1 = min(H, iy + r + 1)
        x0 = max(0, ix - r); x1 = min(W, ix + r + 1)
        if y1 <= y0 or x1 <= x0:
            return
        yy, xx = np.ogrid[y0:y1, x0:x1]
        disc = (yy - iy) ** 2 + (xx - ix) ** 2 <= r * r
        region = self._vid_buf[y0:y1, x0:x1]
        ids = region[disc & (region >= 0)]
        if ids.size == 0:
            return
        vids = np.unique(ids)
        base = self._base_vcol.astype(np.float32)
        # Neighbour-average colour across the whole mesh (fast sparse dot),
        # then apply ONLY to the brushed vertices.
        nb_sum = self._adj.dot(base)                       # (n, 3)
        deg = np.asarray(self._adj.sum(1)).ravel().astype(np.float32)
        deg[deg < 1e-6] = 1.0
        nb_mean = nb_sum / deg[:, None]
        region_mean = base[vids].mean(axis=0)              # (3,)
        target = 0.7 * nb_mean[vids] + 0.3 * region_mean[None, :]
        s = 0.5                                            # blend strength/stroke
        base[vids] = (1.0 - s) * base[vids] + s * target
        self._base_vcol = base
        # DO NOT copy the new colour into _pristine_vcol. That snapshot is the
        # UNTOUCHED baseline, and the renderer shows every edit by computing
        #     tint = base_vcol / pristine_vcol
        # and multiplying the per-pixel texture sample by it. Writing the
        # brushed colour into pristine forces tint == 1.0 on exactly the
        # vertices just painted, so the real-texture compose puts the ORIGINAL
        # texture straight back over the stroke and the work vanishes — while
        # still flashing up briefly in the fast preview, which skips that
        # compose. That was the "airbrush and paint don't work" bug.
        self._request_render()

    def _paint_apply(self, sx, sy):
        """Skin paintbrush: lay the selected skin tone onto every vertex under
        the brush, softly (so repeated strokes build up and edges feather into
        the surrounding colour). Same brush footprint as the airbrush."""
        if self._base_vcol is None or self._vid_buf is None or self.verts is None:
            return
        ox, oy = getattr(self, "_render_off", (0, 0))
        scale = self._render_scale or 1.0
        ix = int((sx - ox) / scale)
        iy = int((sy - oy) / scale)
        r = int(self._tool_sizes.get("paint",
                                     getattr(self, "_airbrush_radius", 30)))
        H, W = self._vid_buf.shape
        y0 = max(0, iy - r); y1 = min(H, iy + r + 1)
        x0 = max(0, ix - r); x1 = min(W, ix + r + 1)
        if y1 <= y0 or x1 <= x0:
            return
        yy, xx = np.ogrid[y0:y1, x0:x1]
        disc = (yy - iy) ** 2 + (xx - ix) ** 2 <= r * r
        region = self._vid_buf[y0:y1, x0:x1]
        ids = region[disc & (region >= 0)]
        if ids.size == 0:
            return
        vids = np.unique(ids)
        base = self._base_vcol.astype(np.float32)
        col = np.asarray(self._paint_color, np.float32)     # 0..255
        s = 0.55                                            # opacity per stroke
        base[vids] = (1.0 - s) * base[vids] + s * col[None, :]
        self._base_vcol = base
        # See _airbrush_paint: _pristine_vcol must stay the untouched baseline
        # or tint == 1.0 and the per-pixel texture compose erases the stroke.
        self._request_render()

    # ══════════════════════════════════════════════════════════════════
    # CLONE STAMP + HEAL — ported from Mesh3D Studio tools.py, extended
    # to work across models (A ↔ B in Compare) and to carry colour.
    # ══════════════════════════════════════════════════════════════════
    def _pick_model_vertex(self, sx, sy):
        """Screen point → ("A"|"B", local vertex id, position). Uses the
        occlusion-correct vid buffer; in Compare, ids ≥ nA belong to B."""
        if self._vid_buf is None:
            return None
        ox, oy = getattr(self, "_render_off", (0, 0))
        scale = self._render_scale or 1.0
        ix = int((sx - ox) / scale)
        iy = int((sy - oy) / scale)
        H, W = self._vid_buf.shape
        if not (0 <= ix < W and 0 <= iy < H):
            return None
        vid = int(self._vid_buf[iy, ix])
        if vid < 0:
            return None
        nA = getattr(self, "_cmp_nA", 0) or (
            len(self.verts) if self.verts is not None else 0)
        if self._section == "compare" and self._mb_verts is not None \
                and vid >= nA:
            lid = vid - nA
            if lid < len(self._mb_verts):
                return ("B", lid, self._mb_verts[lid].copy())
            return None
        if self.verts is not None and vid < len(self.verts):
            return ("A", vid, self.verts[vid].copy())
        return None

    def _model_arrays(self, which):
        """(verts, vcol) for model id "A"/"B"."""
        if which == "B":
            return self._mb_verts, self._mb_vcol
        return self.verts, self._base_vcol

    def _cloth_undo_push_full(self):
        """Full geometry+colour snapshot of A and B — used by clone/heal
        (they can touch either model's shape AND colour)."""
        if self._suppress_base_undo:
            return
        snap = (None if self.verts is None else self.verts.copy(),
                None if self._base_vcol is None else self._base_vcol.copy(),
                None if self._mb_verts is None else self._mb_verts.copy(),
                None if getattr(self, "_mb_vcol", None) is None
                     else self._mb_vcol.copy())
        self._undo_stack.append(("full", snap))
        if len(self._undo_stack) > 20:
            self._undo_stack.pop(0)
        try:
            self.cloth_undo_btn.configure(state="normal")
        except Exception:
            pass

    @staticmethod
    def _smoothstep_falloff(dist, radius):
        t = np.clip(1.0 - dist / max(radius, 1e-9), 0.0, 1.0)
        return t * t * (3 - 2 * t)

    def _clone_apply(self, sx, sy):
        """Photoshop-style clone: the offset pattern (shape detail relative
        to the source centre) AND colour around the running source point are
        stamped onto the region under the cursor. Source and target may be
        the same model or different ones (A↔B) — both live in the same
        normalised unit space, so the relative mapping transfers directly."""
        pick = self._pick_model_vertex(sx, sy)
        if pick is None or self._clone_src is None:
            return
        try:
            from scipy.spatial import cKDTree
        except Exception:
            self._set_status("Clone needs scipy (pip install scipy).", ERR)
            return
        twhich, _tvid, tpoint = pick
        swhich, s_anchor = self._clone_src
        sverts, svcol = self._model_arrays(swhich)
        tverts, tvcol = self._model_arrays(twhich)
        if sverts is None or tverts is None:
            return
        if self._clone_tanchor is None:
            self._clone_tanchor = tpoint.copy()
        delta = tpoint - self._clone_tanchor      # stroke movement so far
        src_center = s_anchor + delta
        radius = float(self._tool_sizes.get("clone", 0.15))

        s_tree = cKDTree(sverts)
        t_tree = cKDTree(tverts)
        src_idx = s_tree.query_ball_point(src_center, radius * 1.5)
        tgt_idx = t_tree.query_ball_point(tpoint, radius)
        if not src_idx or not tgt_idx:
            return
        src_idx = np.asarray(src_idx)
        tgt_idx = np.asarray(tgt_idx)
        src_pts = sverts[src_idx]
        src_reg_tree = cKDTree(src_pts)

        dist = np.linalg.norm(tverts[tgt_idx] - tpoint, axis=1)
        w = self._smoothstep_falloff(dist, radius) * 0.85

        # relative-offset correspondence (classic clone-stamp mapping)
        rel = tverts[tgt_idx] - tpoint
        _, nn = src_reg_tree.query(src_center + rel)
        matched = src_pts[nn]
        # GEOMETRY: move target verts toward source detail REBASED onto the
        # target centre (works cross-model; same-model behaves like PS).
        goal = (matched - src_center) + tpoint
        tverts[tgt_idx] = (tverts[tgt_idx] * (1 - w[:, None])
                           + goal * w[:, None])
        # COLOUR: carry the source colours across with the same falloff.
        if svcol is not None and tvcol is not None:
            src_cols = svcol[src_idx][nn]
            tvcol[tgt_idx] = (tvcol[tgt_idx] * (1 - w[:, None])
                              + src_cols * w[:, None])
            # NOTE: do NOT copy the stamped colour into _pristine_vcol.
            # The renderer shows edits as tint = _base_vcol / _pristine_vcol
            # multiplied into the texture sample; writing pristine here makes
            # tint == 1.0 and the original texture is composited straight back
            # over the stamp, so the clone looks like it did nothing.
        if twhich == "A":
            self._vgroup = None                  # geometry changed
        self._request_render()

    def _heal_apply(self, sx, sy):
        """Heal brush (Mesh3D Studio): relax geometry toward the local
        neighbourhood centroid and blend colour toward the local mean —
        smooths seams, paste boundaries and clumsy edits into the surface."""
        pick = self._pick_model_vertex(sx, sy)
        if pick is None:
            return
        try:
            from scipy.spatial import cKDTree
        except Exception:
            self._set_status("Heal needs scipy (pip install scipy).", ERR)
            return
        which, _vid, point = pick
        verts, vcol = self._model_arrays(which)
        if verts is None:
            return
        radius = float(self._tool_sizes.get("heal", 0.12))
        tree = cKDTree(verts)
        idx = tree.query_ball_point(point, radius)
        if len(idx) < 4:
            return
        idx = np.asarray(idx)
        dist = np.linalg.norm(verts[idx] - point, axis=1)
        w = self._smoothstep_falloff(dist, radius) * 0.55
        local = verts[idx]
        loc_tree = cKDTree(local)
        # neighbourhood centroid per vertex (Laplacian-ish, kdtree-based so
        # it works on A or B without needing an adjacency matrix)
        nbrs = loc_tree.query_ball_point(local, radius * 0.5)
        cent = np.array([local[n].mean(axis=0) if len(n) > 1 else local[k]
                         for k, n in enumerate(nbrs)], np.float32)
        verts[idx] = local + (cent - local) * w[:, None]
        if vcol is not None:
            ccols = np.array([vcol[idx][n].mean(axis=0) if len(n) > 1
                              else vcol[idx][k]
                              for k, n in enumerate(nbrs)], np.float32)
            vcol[idx] = vcol[idx] * (1 - w[:, None]) + ccols * w[:, None]
            # NOTE: _pristine_vcol is deliberately NOT updated here. It is the
            # untouched baseline, and the renderer shows edits via
            #     tint = base_vcol / pristine_vcol
            # applied to the per-pixel texture sample. Writing the healed
            # colour into pristine forces tint == 1.0 and the real-texture
            # compose puts the original texture back over the heal — the same
            # bug that made the paint and airbrush tools appear to do nothing.
        if which == "A":
            self._vgroup = None
        self._request_render()

    # ══════════════════════════════════════════════════════════════════
    # LAYERS — connected shells of model A, Photoshop-layers style:
    # most clothed characters are body mesh + separate garment meshes, so
    # each connected shell ≈ one "layer". Hide it (eye) or delete it —
    # that's how you remove a clothing item that is its own mesh piece.
    # ══════════════════════════════════════════════════════════════════
    def _ensure_layers(self):
        if self._layers is not None or self.verts is None \
                or self.faces is None:
            return
        try:
            import scipy.sparse as sp
            from scipy.sparse.csgraph import connected_components
        except Exception:
            self._set_status("Layers need scipy (pip install scipy).", ERR)
            return
        n = len(self.verts)
        f = self.faces
        i = np.concatenate([f[:, 0], f[:, 1], f[:, 2]])
        j = np.concatenate([f[:, 1], f[:, 2], f[:, 0]])
        g = sp.csr_matrix((np.ones(len(i), np.int8), (i, j)), shape=(n, n))
        n_comp, labels = connected_components(g, directed=False)
        sizes = np.bincount(labels, minlength=n_comp)
        order = np.argsort(sizes)[::-1]
        self._layers = []
        misc = np.zeros(n, bool)
        for rank, comp in enumerate(order):
            vmask = labels == comp
            if rank < 12 and sizes[comp] >= 50:
                self._layers.append({
                    "name": f"Layer {rank + 1}  ({int(sizes[comp]):,} v)",
                    "vmask": vmask, "visible": True})
            else:
                misc |= vmask
        if misc.any():
            self._layers.append({
                "name": f"tiny bits  ({int(misc.sum()):,} v)",
                "vmask": misc, "visible": True})
        self._layer_hidden = np.zeros(n, bool)

    def _toggle_layers_panel(self):
        if self._layers_panel is not None:
            try:
                self._layers_panel.destroy()
            except Exception:
                pass
            self._layers_panel = None
            return
        if self.verts is None:
            self._set_status("Load a model first, then open Layers.", AMBER)
            return
        self._ensure_layers()
        if self._layers is None:
            return
        self._layers_panel = ctk.CTkFrame(self, fg_color="#23211D",
            corner_radius=8, border_width=1, border_color="#3A372F")
        self._layers_panel.place(in_=self.canvas, relx=1.0, y=12, x=-12,
                                 anchor="ne")
        hdr = ctk.CTkFrame(self._layers_panel, fg_color="transparent")
        hdr.pack(fill="x", padx=6, pady=(4, 0))
        ctk.CTkLabel(hdr, text="🧩 Parts (mesh pieces)",
            font=ctk.CTkFont("Consolas", 10, "bold"),
            text_color="#D8D5CC").pack(side="left")
        ctk.CTkButton(hdr, text="✕", width=20, height=18,
            font=ctk.CTkFont("Consolas", 10), fg_color="transparent",
            text_color="#8A8676", hover_color="#3A372F", corner_radius=4,
            command=self._toggle_layers_panel).pack(side="right")
        self._layers_rows = ctk.CTkFrame(self._layers_panel,
                                         fg_color="transparent")
        self._layers_rows.pack(padx=6, pady=(2, 6))
        self._layers_render_rows()

    def _layers_render_rows(self):
        if self._layers_panel is None:
            return
        for w in self._layers_rows.winfo_children():
            w.destroy()
        for li, lay in enumerate(self._layers or []):
            row = ctk.CTkFrame(self._layers_rows, fg_color="#2B2925",
                               corner_radius=5)
            row.pack(fill="x", pady=1)
            ctk.CTkButton(row, text=("👁" if lay["visible"] else "―"),
                width=26, height=22, font=ctk.CTkFont("Consolas", 11),
                fg_color="transparent",
                text_color=("#D8D5CC" if lay["visible"] else "#6B675D"),
                hover_color="#3A372F", corner_radius=4,
                command=lambda i=li: self._layer_set_vis(i)).pack(side="left")
            ctk.CTkLabel(row, text=lay["name"],
                font=ctk.CTkFont("Consolas", 9),
                text_color=("#D8D5CC" if lay["visible"] else "#6B675D")
                ).pack(side="left", padx=4)
            ctk.CTkButton(row, text="🗑", width=26, height=22,
                font=ctk.CTkFont("Consolas", 10), fg_color="transparent",
                text_color="#B0685C", hover_color="#3A372F", corner_radius=4,
                command=lambda i=li: self._layer_delete(i)).pack(
                side="right", padx=(4, 2))

    def _layer_set_vis(self, li):
        lay = self._layers[li]
        lay["visible"] = not lay["visible"]
        self._layer_hidden = np.zeros(len(self.verts), bool)
        for l in self._layers:
            if not l["visible"]:
                self._layer_hidden |= l["vmask"]
        self._layers_render_rows()
        self._set_status(
            f"{lay['name']} {'shown' if lay['visible'] else 'hidden'}.",
            AMBER)
        self._request_render()

    def _layer_delete(self, li):
        lay = self._layers[li]
        keep = ~lay["vmask"]
        if keep.sum() < 3:
            self._set_status("Won't delete the last remaining layer.", AMBER)
            return
        self._undo_stack.append(("layerdel",
            (self.verts.copy(), self.faces.copy(),
             None if self._base_vcol is None else self._base_vcol.copy(),
             None if getattr(self, "_pristine_vcol", None) is None
                  else self._pristine_vcol.copy(),
             None if self.tex_uv is None else self.tex_uv.copy())))
        if len(self._undo_stack) > 20:
            self._undo_stack.pop(0)
        try:
            self.cloth_undo_btn.configure(state="normal")
        except Exception:
            pass
        remap = -np.ones(len(self.verts), np.int64)
        remap[keep] = np.arange(int(keep.sum()))
        fmask = keep[self.faces].all(axis=1)
        self.faces = remap[self.faces[fmask]].astype(np.int32)
        self.verts = self.verts[keep]
        if self._base_vcol is not None:
            self._base_vcol = self._base_vcol[keep]
        if getattr(self, "_pristine_vcol", None) is not None \
                and len(self._pristine_vcol) == len(keep):
            self._pristine_vcol = self._pristine_vcol[keep]
        if self.tex_uv is not None and len(self.tex_uv) == len(keep):
            self.tex_uv = self.tex_uv[keep]
        self._vgroup = None
        self._adj = None
        self._layers = None
        self._layer_hidden = None
        self._ensure_layers()
        self._layers_render_rows()
        self._set_status(
            f"Deleted {lay['name']} — Undo restores it; Save/Apply keeps it.",
            GREEN)
        self._request_render()

    def _faces_visible(self, faces_arr):
        """Filter A's faces by layer visibility (any hidden vert hides the
        face). No layers / nothing hidden → unchanged."""
        lh = getattr(self, "_layer_hidden", None)
        if lh is None or faces_arr is None or not lh.any() \
                or len(lh) != (len(self.verts) if self.verts is not None
                               else -1):
            return faces_arr
        try:
            return faces_arr[~lh[faces_arr].any(axis=1)]
        except Exception:
            return faces_arr

    # ══════════════════════════════════════════════════════════════════
    # TRUE NON-DESTRUCTIVE EDIT LAYERS (Photoshop-style)
    # The original mesh is the locked bottom layer. Each edit layer holds
    # only its CHANGES (position + colour deltas) with visibility + opacity.
    # Paint/Clone/Heal/Airbrush/Move edit the displayed arrays as usual; at
    # stroke-end the change is FOLDED into the active layer, then the frame
    # is re-composited (base + Σ visible layers). Toggle, opacity, delete or
    # flatten — the original underneath is never touched until you flatten.
    # ══════════════════════════════════════════════════════════════════
    def _editlayers_active(self):
        return bool(self._edit_layers)

    def _editlayers_ensure(self):
        """Capture the pristine bottom and create the first empty layer."""
        if self.verts is None:
            return False
        if self._orig_verts is None:
            self._orig_verts = self.verts.copy()
            self._orig_vcol = (None if self._base_vcol is None
                               else self._base_vcol.copy())
        if not self._edit_layers:
            self._edit_layers = []
            self._editlayer_new(select=True)
        return True

    def _editlayer_new(self, name=None, select=True):
        n = len(self.verts)
        lay = {"name": name or f"Layer {len(self._edit_layers) + 1}",
               "visible": True, "opacity": 1.0,
               "dpos": np.zeros((n, 3), np.float32),
               "dcol": np.zeros((n, 3), np.float32)}
        self._edit_layers.append(lay)
        if select:
            self._active_layer = len(self._edit_layers) - 1

    def _editlayer_composite(self):
        """Rebuild the displayed mesh = original + Σ (visible layer × opacity)."""
        if self._orig_verts is None:
            return
        v = self._orig_verts.astype(np.float32).copy()
        c = (None if self._orig_vcol is None
             else self._orig_vcol.astype(np.float32).copy())
        for L in self._edit_layers:
            if not L["visible"]:
                continue
            op = float(L["opacity"])
            if L["dpos"] is not None:
                v += op * L["dpos"]
            if c is not None and L["dcol"] is not None:
                c += op * L["dcol"]
        self.verts = v.astype(np.float32)
        if c is not None:
            self._base_vcol = np.clip(c, 0, 255).astype(np.float32)
        self._vgroup = None
        self._request_render()

    def _editlayer_stroke_begin(self):
        """Snapshot the displayed arrays so the stroke can be folded into the
        active layer on release. Suppresses the tools' own base-undo pushes."""
        if not self._editlayers_active():
            return
        self._stroke_v0 = None if self.verts is None else self.verts.copy()
        self._stroke_c0 = (None if self._base_vcol is None
                           else self._base_vcol.copy())
        self._suppress_base_undo = True

    def _editlayer_stroke_commit(self):
        """Fold the just-made change into the active layer + push one undo."""
        self._suppress_base_undo = False
        if not self._editlayers_active() or self._stroke_v0 is None:
            self._stroke_v0 = self._stroke_c0 = None
            return
        if not (0 <= self._active_layer < len(self._edit_layers)):
            self._stroke_v0 = self._stroke_c0 = None
            return
        L = self._edit_layers[self._active_layer]
        changed = False
        if self.verts is not None and len(self.verts) == len(self._stroke_v0):
            dv = self.verts - self._stroke_v0
            if np.any(dv):
                op = max(float(L["opacity"]), 1e-3)
                dpos0 = L["dpos"].copy()
                L["dpos"] = L["dpos"] + dv / op     # store un-scaled delta
                changed = True
            else:
                dpos0 = L["dpos"]
        else:
            dpos0 = L["dpos"]
        if (self._base_vcol is not None and self._stroke_c0 is not None
                and len(self._base_vcol) == len(self._stroke_c0)):
            dc = self._base_vcol - self._stroke_c0
            if np.any(dc):
                op = max(float(L["opacity"]), 1e-3)
                dcol0 = L["dcol"].copy()
                L["dcol"] = L["dcol"] + dc / op
                changed = True
            else:
                dcol0 = L["dcol"]
        else:
            dcol0 = L["dcol"]
        if changed:
            self._undo_stack.append(
                ("layeredit", (self._active_layer, dpos0, dcol0)))
            if len(self._undo_stack) > 20:
                self._undo_stack.pop(0)
            try:
                self.cloth_undo_btn.configure(state="normal")
            except Exception:
                pass
        self._stroke_v0 = self._stroke_c0 = None
        self._editlayer_composite()
        if self._editlayers_panel is not None:
            self._editlayers_render_rows()

    def _editlayer_activate(self, i):
        if 0 <= i < len(self._edit_layers):
            self._active_layer = i
            self._editlayers_render_rows()
            self._set_status(
                f"Active layer → {self._edit_layers[i]['name']}. New "
                f"paint/sculpt strokes land here.", CYAN)

    def _editlayer_set_vis(self, i):
        L = self._edit_layers[i]
        L["visible"] = not L["visible"]
        self._editlayer_composite()
        self._editlayers_render_rows()
        self._set_status(
            f"{L['name']} {'shown' if L['visible'] else 'hidden'}.", AMBER)

    def _editlayer_bump_opacity(self, i, delta):
        L = self._edit_layers[i]
        L["opacity"] = float(np.clip(L["opacity"] + delta, 0.0, 1.0))
        self._editlayer_composite()
        self._editlayers_render_rows()
        self._set_status(f"{L['name']} opacity {int(L['opacity']*100)}%.", AMBER)

    def _editlayer_delete(self, i):
        if not (0 <= i < len(self._edit_layers)):
            return
        name = self._edit_layers[i]["name"]
        self._undo_stack.append(("layerlist", ([dict(l) for l in
            self._edit_layers], self._active_layer)))
        if len(self._undo_stack) > 20:
            self._undo_stack.pop(0)
        del self._edit_layers[i]
        self._active_layer = max(0, min(self._active_layer,
                                        len(self._edit_layers) - 1))
        self._editlayer_composite()
        self._editlayers_render_rows()
        self._set_status(f"Deleted {name}. The original underneath is intact.",
                         GREEN)

    def _editlayer_flatten(self):
        """Bake all visible layers into the original, then clear the stack."""
        if not self._editlayers_active():
            return
        self._editlayer_composite()          # ensure current look is baked
        self._orig_verts = self.verts.copy()
        self._orig_vcol = (None if self._base_vcol is None
                           else self._base_vcol.copy())
        self._edit_layers = []
        self._active_layer = 0
        self._editlayer_new(select=True)     # fresh empty layer on top
        self._editlayers_render_rows()
        self._set_status(
            "Flattened — all layers baked into the base. Started a fresh "
            "empty layer on top.", GREEN)

    def _toggle_editlayers_panel(self):
        if self._editlayers_panel is not None:
            try:
                self._editlayers_panel.destroy()
            except Exception:
                pass
            self._editlayers_panel = None
            return
        if self.verts is None:
            self._set_status("Load a model first, then open Edit Layers.",
                             AMBER)
            return
        self._editlayers_ensure()
        self._editlayers_panel = ctk.CTkFrame(self, fg_color="#1E1C19",
            corner_radius=8, border_width=1, border_color="#C96442")
        self._editlayers_panel.place(in_=self.canvas, relx=1.0, y=12, x=-12,
                                     anchor="ne")
        hdr = ctk.CTkFrame(self._editlayers_panel, fg_color="transparent")
        hdr.pack(fill="x", padx=6, pady=(4, 0))
        ctk.CTkLabel(hdr, text="🎚 Edit Layers",
            font=ctk.CTkFont("Consolas", 10, "bold"),
            text_color="#EDE7DD").pack(side="left")
        ctk.CTkButton(hdr, text="✕", width=20, height=18,
            font=ctk.CTkFont("Consolas", 10), fg_color="transparent",
            text_color="#8A8676", hover_color="#3A372F", corner_radius=4,
            command=self._toggle_editlayers_panel).pack(side="right")
        self._editlayers_rows = ctk.CTkFrame(self._editlayers_panel,
                                             fg_color="transparent")
        self._editlayers_rows.pack(padx=6, pady=(2, 2))
        btns = ctk.CTkFrame(self._editlayers_panel, fg_color="transparent")
        btns.pack(fill="x", padx=6, pady=(0, 6))
        ctk.CTkButton(btns, text="＋ New layer", height=22,
            font=ctk.CTkFont("Consolas", 9), fg_color="#3A372F",
            hover_color="#4A4638", corner_radius=5,
            command=lambda: (self._editlayer_new(select=True),
                             self._editlayers_render_rows())).pack(
            side="left", expand=True, fill="x", padx=(0, 2))
        ctk.CTkButton(btns, text="⬇ Flatten", height=22,
            font=ctk.CTkFont("Consolas", 9), fg_color="#3A372F",
            hover_color="#4A4638", corner_radius=5,
            command=self._editlayer_flatten).pack(
            side="left", expand=True, fill="x", padx=(2, 0))
        self._editlayers_render_rows()

    def _editlayers_render_rows(self):
        if self._editlayers_panel is None:
            return
        for w in self._editlayers_rows.winfo_children():
            w.destroy()
        # layers listed TOP-most first (visually like Photoshop)
        for li in range(len(self._edit_layers) - 1, -1, -1):
            L = self._edit_layers[li]
            active = (li == self._active_layer)
            row = ctk.CTkFrame(self._editlayers_rows,
                fg_color=("#3A2E27" if active else "#2B2925"),
                corner_radius=5, border_width=(1 if active else 0),
                border_color="#C96442")
            row.pack(fill="x", pady=1)
            ctk.CTkButton(row, text=("👁" if L["visible"] else "―"),
                width=24, height=22, font=ctk.CTkFont("Consolas", 11),
                fg_color="transparent",
                text_color=("#EDE7DD" if L["visible"] else "#6B675D"),
                hover_color="#3A372F", corner_radius=4,
                command=lambda i=li: self._editlayer_set_vis(i)).pack(side="left")
            ctk.CTkButton(row, text=L["name"], height=22, width=70,
                font=ctk.CTkFont("Consolas", 9),
                anchor="w", fg_color="transparent",
                text_color=("#EDE7DD" if active else "#B8B4AA"),
                hover_color="#3A372F", corner_radius=4,
                command=lambda i=li: self._editlayer_activate(i)).pack(
                side="left", padx=(2, 2))
            ctk.CTkButton(row, text="－", width=18, height=22,
                font=ctk.CTkFont("Consolas", 11), fg_color="transparent",
                text_color="#8A8676", hover_color="#3A372F", corner_radius=4,
                command=lambda i=li: self._editlayer_bump_opacity(i, -0.2)
                ).pack(side="left")
            ctk.CTkLabel(row, text=f"{int(L['opacity']*100):>3}%",
                font=ctk.CTkFont("Consolas", 8), width=28,
                text_color="#B8B4AA").pack(side="left")
            ctk.CTkButton(row, text="＋", width=18, height=22,
                font=ctk.CTkFont("Consolas", 11), fg_color="transparent",
                text_color="#8A8676", hover_color="#3A372F", corner_radius=4,
                command=lambda i=li: self._editlayer_bump_opacity(i, 0.2)
                ).pack(side="left")
            ctk.CTkButton(row, text="🗑", width=22, height=22,
                font=ctk.CTkFont("Consolas", 10), fg_color="transparent",
                text_color="#B0685C", hover_color="#3A372F", corner_radius=4,
                command=lambda i=li: self._editlayer_delete(i)).pack(
                side="right", padx=(2, 2))
        # locked original at the very bottom
        base = ctk.CTkFrame(self._editlayers_rows, fg_color="#242220",
                            corner_radius=5)
        base.pack(fill="x", pady=(3, 1))
        ctk.CTkLabel(base, text="🔒 Original (locked)",
            font=ctk.CTkFont("Consolas", 9), text_color="#8A8676").pack(
            side="left", padx=6, pady=2)

    def _cloth_undo_stack_push(self):
        if self._suppress_base_undo:
            return
        self._undo_stack.append(("verts", self.verts.copy()))
        if len(self._undo_stack) > 20:
            self._undo_stack.pop(0)
        self.cloth_undo_btn.configure(state="normal")

    def _cloth_remove(self):
        if self._cloth_mask is None or not self._cloth_mask.any():
            return
        self._cloth_undo_stack_push()
        # Task #92 history: dropping every face that TOUCHES the selection
        # (not just faces fully inside it) was the original fix for a
        # spike/thorn artifact — a face with only 1-2 vertices in the mask
        # still has an edge anchored on the removed-garment geometry, so
        # keeping it stretched a sliver triangle off the body surface.
        # But dropping those boundary faces entirely just traded the spike
        # for a different bug: a jagged hole, since nothing fills the gap
        # those faces used to cover (confirmed live: a hip/torso seam where
        # a garment had been removed showed straight through to the black
        # background instead of skin).
        # Real fix: only DROP faces that are fully inside the mask (pure
        # interior garment geometry — safe to delete, nothing exposed by
        # deleting them since the surrounding boundary faces still cover
        # the seam). For boundary faces (some but not all vertices masked),
        # keep the face but COLLAPSE each masked vertex onto the average
        # position of the unmasked vertices it shares a boundary face
        # with. That degenerates the stretched edge down to ~zero length
        # instead of either leaving it stretched (spike) or deleting the
        # face (hole) — the seam blends flush into the surface either way.
        mask = self._cloth_mask
        face_mask_count = mask[self.faces].sum(axis=1)
        all_masked = face_mask_count == 3
        some_masked = (face_mask_count > 0) & (face_mask_count < 3)

        if some_masked.any():
            new_verts = self.verts.copy()
            collapse_sum = {}   # vid -> [running sum (3,), count]
            for f in self.faces[some_masked]:
                unmasked_in_face = [int(vid) for vid in f if not mask[vid]]
                if not unmasked_in_face:
                    continue
                avg_pos = self.verts[unmasked_in_face].mean(axis=0)
                avg_col = (self._base_vcol[unmasked_in_face].mean(axis=0)
                           if self._base_vcol is not None else None)
                for vid in f:
                    vid = int(vid)
                    if mask[vid]:
                        entry = collapse_sum.setdefault(vid, [np.zeros(3, np.float32), 0,
                                                               np.zeros(3, np.float32)])
                        entry[0] += avg_pos
                        entry[1] += 1
                        if avg_col is not None:
                            entry[2] += avg_col
            for vid, (pos_sum, cnt, col_sum) in collapse_sum.items():
                new_verts[vid] = pos_sum / cnt
                if self._base_vcol is not None:
                    self._base_vcol[vid] = col_sum / cnt
                    # Keep the pristine snapshot in sync for collapsed
                    # boundary vertices so the real-texture/tint compose
                    # (see _render_once) treats them as a normal blended
                    # edit rather than comparing against stale pre-removal
                    # pristine color.
                    if self._pristine_vcol is not None:
                        self._pristine_vcol[vid] = self._base_vcol[vid]
            self.verts = new_verts

        keep_face = ~all_masked
        self.faces = self.faces[keep_face]
        self._cloth_mask = None
        # BUILD-1338: faces changed, so the vertex-adjacency graph is stale —
        # drop it so the next wand/shell click rebuilds it lazily. Without
        # this, Shell select after a removal can re-select geometry through
        # edges that no longer exist.
        self._adj = None
        for b in (self.cloth_remove_btn, self.cloth_recolor_btn, self.cloth_swap_btn):
            b.configure(state="disabled")
        self.apply_cloth_btn.configure(
            state="normal" if self._apply_callback else "disabled")
        self._set_status(
            "Garment removed (boundary blended into surface) — "
            "Apply to Model to push live.",
            GREEN)
        self._request_render()

    def _cloth_recolor(self):
        if self._cloth_mask is None or not self._cloth_mask.any():
            return
        from tkinter import colorchooser
        rgb, _ = colorchooser.askcolor(title="Recolor garment")
        if rgb is None:
            return
        self._cloth_undo_stack_push()
        self._base_vcol[self._cloth_mask] = np.array(rgb, np.float32)
        self.apply_cloth_btn.configure(
            state="normal" if self._apply_callback else "disabled")
        self._set_status("Garment recolored — Apply to Model to push live.", GREEN)
        self._request_render()

    def _cloth_swap(self):
        if self._cloth_mask is None or not self._cloth_mask.any():
            return
        path = filedialog.askopenfilename(
            title="Pick a replacement garment mesh",
            filetypes=[("3D models", "*.obj *.glb *.gltf *.fbx"), ("All", "*.*")])
        if not path:
            return
        try:
            from aria_studio import _load_mesh_from_file
            nv, nf, ncol = _load_mesh_from_file(path)
            if nv is None:
                self._set_status("Couldn't load that replacement mesh.", ERR)
                return
        except Exception as e:
            self._set_status(f"Couldn't load that replacement mesh: {e}", ERR)
            return
        self._cloth_undo_stack_push()
        old_pts = self.verts[self._cloth_mask]
        old_centroid = old_pts.mean(axis=0)
        old_size = float(np.linalg.norm(old_pts.max(0) - old_pts.min(0))) or 1.0
        new_centroid = nv.mean(axis=0)
        new_size = float(np.linalg.norm(nv.max(0) - nv.min(0))) or 1.0
        nv2 = (nv - new_centroid) * (old_size / new_size) + old_centroid

        keep_face = ~np.all(self._cloth_mask[self.faces], axis=1)
        self.faces = self.faces[keep_face]
        offset = len(self.verts)
        self.verts = np.vstack([self.verts, nv2.astype(np.float32)])
        self.faces = np.vstack([self.faces, (nf + offset).astype(np.int32)])
        if ncol is not None and len(ncol) == len(nv2):
            new_col = ncol.astype(np.float32)
        else:
            new_col = np.tile(old_pts.mean(axis=0) * 0 + 200.0, (len(nv2), 1))
        self._base_vcol = np.vstack([self._base_vcol, new_col])
        self._cloth_mask = None
        self.apply_cloth_btn.configure(
            state="normal" if self._apply_callback else "disabled")
        self._set_status(
            f"Swapped in {os.path.basename(path)}, scaled/centered to the "
            f"old garment's footprint — Apply to Model to push live.", GREEN)
        self._request_render()

    def _cloth_undo(self):
        if not self._undo_stack:
            return
        if not isinstance(self._undo_stack[-1], tuple):
            return self._undo()          # a 2D texture entry — see _undo()
        kind, data = self._undo_stack.pop()
        if kind == "verts":
            self.verts = data
        elif kind == "vcol":
            self._base_vcol = data
        elif kind == "full":
            av, ac, bv, bc = data
            if av is not None: self.verts = av
            if ac is not None: self._base_vcol = ac
            if bv is not None: self._mb_verts = bv
            if bc is not None: self._mb_vcol = bc
            self._vgroup = None
        elif kind == "layerdel":
            (self.verts, self.faces, self._base_vcol,
             self._pristine_vcol, self.tex_uv) = data
            self._vgroup = None
            self._adj = None
            self._layers = None
            self._layer_hidden = None
            if self._layers_panel is not None:
                self._layers_render_rows()
        elif kind == "layeredit":
            idx, dpos0, dcol0 = data
            if self._edit_layers and 0 <= idx < len(self._edit_layers):
                self._edit_layers[idx]["dpos"] = dpos0
                self._edit_layers[idx]["dcol"] = dcol0
                self._editlayer_composite()
                if self._editlayers_panel is not None:
                    self._editlayers_render_rows()
        elif kind == "layerlist":
            self._edit_layers, self._active_layer = data
            self._editlayer_composite()
            if self._editlayers_panel is not None:
                self._editlayers_render_rows()
        if not self._undo_stack:
            self.cloth_undo_btn.configure(state="disabled")
        self._set_status("Undid last clothing edit.", AMBER)
        self._request_render()

    def _apply_cloth_to_model(self):
        """Clothing edits change geometry (verts/faces), not just texture,
        so this can't reuse the texture-only apply_patched_texture path —
        it needs a geometry-aware callback. Falls back to an honest status
        message if the host only wired up the texture callback."""
        if self._apply_callback is None:
            return
        try:
            import inspect
            sig = inspect.signature(self._apply_callback)
            if len(sig.parameters) >= 3:
                self._apply_callback(self.verts.copy(), self.faces.copy(),
                                      self._base_vcol.copy())
                self._set_status(
                    f"✅ Geometry applied to {self._source_label or 'model'}.",
                    GREEN)
                return
        except Exception:
            pass
        self._set_status(
            "This model was opened in texture-only mode, so geometry "
            "changes can't be pushed back live — use 📂 Open Model… to "
            "load it directly here, edit, then re-export.", AMBER)

    # ══════════════════════════════════════════════════════════════════
    # CUT / COPY / PASTE / UNDO / SAVE
    # ══════════════════════════════════════════════════════════════════
    def _copy_patch(self):
        if self.arr is None or self._sel_mask is None or not self._sel_mask.any():
            return
        bbox = _mask_bbox(self._sel_mask)
        if bbox is None:
            return
        x0, y0, x1, y1 = bbox
        self._clip = self.arr[y0:y1, x0:x1].copy()
        self._clip_mask = self._sel_mask[y0:y1, x0:x1].copy()
        self.paste_btn.configure(
            state="normal" if self._dest_pt is not None else "disabled")
        self._set_status(
            f"Copied {x1-x0}×{y1-y0}px (masked to the selection shape) — "
            f"switch tool to 'Dest (click)' and click where it should go.",
            GREEN)

    def _cut_patch(self):
        if self.arr is None or self._sel_mask is None or not self._sel_mask.any():
            return
        self._copy_patch()
        self._undo_stack.append(self.arr.copy())
        if len(self._undo_stack) > 20:
            self._undo_stack.pop(0)
        self.undo_btn.configure(state="normal")
        self.arr[self._sel_mask, 3] = 0   # punch a transparent hole
        self._rebake_colors()
        self._set_status(
            f"Cut — selection copied and cleared to transparent. "
            f"Dest (click) + Paste to relocate it, or Suggest Areas to "
            f"fill the new hole from elsewhere.", AMBER)
        self._request_render()

    def _paste_patch(self):
        if self.arr is None or self._clip is None or self._dest_pt is None:
            return
        ph, pw = self._clip.shape[:2]
        dx, dy = self._dest_pt
        H, W = self.arr.shape[:2]
        if dx + pw > W or dy + ph > H:
            self._set_status(
                "Destination would go off the edge of the texture — pick "
                "an anchor further from the border.", ERR)
            return

        self._undo_stack.append(self.arr.copy())
        if len(self._undo_stack) > 20:
            self._undo_stack.pop(0)

        feather = int(self.feather_var.get())
        fmask = _feather_mask(ph, pw, feather)
        cmask = self._clip_mask.astype(np.float32) if self._clip_mask is not None \
            else np.ones((ph, pw), np.float32)
        mask = (fmask * cmask)[:, :, None]
        dest_region = self.arr[dy:dy+ph, dx:dx+pw, :3].astype(np.float32)
        src_region  = self._clip[:, :, :3].astype(np.float32)
        blended = src_region * mask + dest_region * (1 - mask)
        self.arr[dy:dy+ph, dx:dx+pw, :3] = blended.astype(np.uint8)
        # restore alpha where the pasted patch had real (non-cut) pixels
        a_mask = mask[:, :, 0]
        dest_a = self.arr[dy:dy+ph, dx:dx+pw, 3].astype(np.float32)
        src_a  = self._clip[:, :, 3].astype(np.float32)
        self.arr[dy:dy+ph, dx:dx+pw, 3] = np.clip(
            src_a * a_mask + dest_a * (1 - a_mask), 0, 255).astype(np.uint8)

        self.undo_btn.configure(state="normal")
        self._rebake_colors()
        self._set_status(
            f"Pasted {pw}×{ph}px at ({dx},{dy}), feather={feather}px — "
            f"Save Texture / Apply to Model when happy.", GREEN)
        self._request_render()

    def _undo(self):
        if not self._undo_stack:
            return
        # The 2D texture editor and the 3D model tools share one undo stack.
        # 2D entries are bare arrays; 3D entries are (kind, data) tuples.
        # Hand a 3D entry back to the 3D undo instead of assigning a tuple to
        # self.arr (which used to blow up in _rebake_colors with
        # "'tuple' object has no attribute 'shape'").
        if isinstance(self._undo_stack[-1], tuple):
            return self._cloth_undo()
        self.arr = self._undo_stack.pop()
        if not self._undo_stack:
            self.undo_btn.configure(state="disabled")
        self._rebake_colors()
        self._set_status("Undid last edit.", AMBER)
        self._request_render()

    # ══════════════════════════════════════════════════════════════════
    # COMPARE / TRANSFER — two models side by side (A left, B right);
    # copy / cut a part of A and paste it onto B.
    # ══════════════════════════════════════════════════════════════════
    def _compare_flip(self):
        """Flip loaded model(s) upright <-> upside-down: 180° about X (negate
        Y and Z, so up/down and front/back invert together while left/right
        and handedness stay correct). One click rights a flipped import."""
        did = False
        for attr in ("verts", "_mb_verts"):
            arr = getattr(self, attr, None)
            if arr is not None and len(arr):
                arr[:, 1] *= -1.0
                arr[:, 2] *= -1.0
                did = True
        if did:
            self._pose_preview_verts = None
            self._set_status("Flipped orientation (upside-down ↔ upright).",
                             GREEN)
            self._request_render()
        else:
            self._set_status("Load a model first, then Flip.", AMBER)

    @staticmethod
    def _auto_orient_upright(v):
        """Best-effort auto-right for a humanoid that imported upside-down.
        Heuristic: in a standing figure the FEET end is wider in X (two feet
        apart) than the HEAD end (one head). If the current TOP is clearly
        wider than the bottom, the mesh is inverted → flip 180° about X.
        Only fires on a strong signal and only for tall (figure-like) meshes,
        so upright/ non-figure models are left untouched."""
        try:
            if v is None or len(v) < 200:
                return v
            y = v[:, 1]
            h = float(y.max() - y.min())
            w = float(v[:, 0].max() - v[:, 0].min())
            if h < 1e-6 or h < w:            # not clearly a standing figure
                return v
            lo = v[y < np.percentile(y, 12)]
            hi = v[y > np.percentile(y, 88)]
            if len(lo) < 20 or len(hi) < 20:
                return v
            s_lo = float(np.std(lo[:, 0]))
            s_hi = float(np.std(hi[:, 0]))
            if s_hi > s_lo * 1.6:            # top clearly wider → inverted
                v = v.copy()
                v[:, 1] *= -1.0
                v[:, 2] *= -1.0
        except Exception:
            pass
        return v

    def _compare_set_view(self, choice):
        """Flip between showing one model and two (A | B | Both)."""
        self._cmp_view = {"A": "a", "B": "b", "Both": "both"}.get(choice, "both")
        # Re-fit the zoom to whatever's now shown.
        try:
            if self._cmp_view == "a" and self.verts is not None:
                pts = self.verts
            elif self._cmp_view == "b" and self._mb_verts is not None:
                pts = self._mb_verts
            else:
                parts = []
                if self.verts is not None:
                    a = self.verts.copy(); a[:, 0] -= self._CMP_GAP * 0.5
                    parts.append(a)
                if self._mb_verts is not None:
                    b = self._mb_verts.copy(); b[:, 0] += self._CMP_GAP * 0.5
                    parts.append(b)
                pts = np.vstack(parts) if parts else None
            if pts is not None:
                ctr = (pts.max(0) + pts.min(0)) * 0.5
                # Near-max radius + margin so both models fit whole (no head/
                # feet clipped at the edges); user can scroll-zoom in after.
                r = float(np.percentile(np.linalg.norm(pts - ctr, axis=1), 99.5))
                self.zoom = float(np.clip(1.9 / max(r, 0.05), 0.12, 40.0))
                self.pan_x = self.pan_y = 0.0
        except Exception:
            pass
        self._request_render()

    def _compare_combined(self, a_vcol):
        """One combined mesh honouring the A | B | Both view toggle. In
        Both, A is shifted left and B right, side by side. Records
        self._cmp_nA so hit-tests know A's verts (id < nA) from B's."""
        gap = self._CMP_GAP
        have_a = self.verts is not None and self.faces is not None
        have_b = self._mb_verts is not None
        view = getattr(self, "_cmp_view", "both")
        # Resolve to an effective view given what's actually loaded.
        if view == "a" and not have_a:
            view = "b"
        if view == "b" and not have_b:
            view = "a"
        # Single-model views (and the fallback when only one is loaded).
        if view == "b" or (not have_a and have_b):
            self._cmp_nA = 0
            bv = self._mb_verts.astype(np.float32)
            bc = (self._mb_vcol if self._mb_vcol is not None
                  else np.full((len(bv), 3), 150, np.float32))
            return bv, self._mb_faces.astype(np.int32), bc.astype(np.float32)
        if view == "a" or (have_a and not have_b):
            nA = len(self.verts); self._cmp_nA = nA
            ac = (a_vcol if a_vcol is not None else self._base_vcol)
            ac = (ac.copy() if ac is not None
                  else np.full((nA, 3), 180, np.float32))
            if self._cmp_sel_verts is not None \
                    and len(self._cmp_sel_verts) == nA \
                    and self._cmp_sel_verts.any():
                ac[self._cmp_sel_verts] = (ac[self._cmp_sel_verts] * 0.4
                                            + HILITE_RGB * 0.6)
            return (self.verts.astype(np.float32),
                    self._faces_visible(self.faces).astype(np.int32),
                    ac.astype(np.float32))
        # Both, side by side.
        av = self.verts.copy(); av[:, 0] -= gap * 0.5
        bv = self._mb_verts.copy(); bv[:, 0] += gap * 0.5
        nA = len(av); self._cmp_nA = nA
        ac = (a_vcol if a_vcol is not None else self._base_vcol)
        ac = (ac.copy() if ac is not None else np.full((nA, 3), 180, np.float32))
        if self._cmp_sel_verts is not None and len(self._cmp_sel_verts) == nA \
                and self._cmp_sel_verts.any():
            ac[self._cmp_sel_verts] = (ac[self._cmp_sel_verts] * 0.4
                                        + HILITE_RGB * 0.6)
        bc = (self._mb_vcol if self._mb_vcol is not None
              else np.full((len(bv), 3), 150, np.float32))
        verts = np.vstack([av, bv]).astype(np.float32)
        faces = np.vstack([self._faces_visible(self.faces),
                           (self._mb_faces + nA)]).astype(np.int32)
        vcol = np.vstack([ac, bc]).astype(np.float32)
        return verts, faces, vcol

    _CMP_FILETYPES = [("3D models",
                       "*.obj *.glb *.gltf *.fbx *.ply *.stl *.dae "
                       "*.blend *.mtl *.atlo *.c4d *.max"),
                      ("All files", "*.*")]

    def _compare_load_a(self):
        """Load model A (left) INTO the compare view — deliberately NOT via
        the main model-load path, which resets the view out of side-by-side.
        Keeps the section in Compare and re-renders A + B together."""
        path = filedialog.askopenfilename(
            title="Open model A (left side)", filetypes=self._CMP_FILETYPES)
        if not path:
            return
        self._set_status(f"Loading A: {os.path.basename(path)}…", AMBER)

        def _do():
            try:
                from aria_studio import _load_mesh_from_file
                v, f, c = _load_mesh_from_file(path)
                if v is not None and f is None:
                    # (points, None, splat_dict) — a 3-D Gaussian splat. The
                    # Model Editor is mesh-based and can't edit/compare a
                    # splat cloud; the Model Viewer renders these.
                    self.after(0, lambda: self._set_status(
                        f"{os.path.basename(path)} is a Gaussian-splat point "
                        f"cloud, not an editable mesh — open it in the Model "
                        f"Viewer tab to view it.", AMBER))
                    return
                if v is None or f is None:
                    self.after(0, lambda: self._set_status(
                        f"Couldn't load A ({os.path.basename(path)}).", ERR))
                    return
                if c is None:
                    c = np.full((len(v), 3), 175, np.float32)
                self.verts = self._auto_orient_upright(
                    np.asarray(v, np.float32))
                self.faces = np.asarray(f, np.int32)
                self._base_vcol = np.asarray(c, np.float32)[:, :3]
                self._pristine_vcol = self._base_vcol.copy()
                self.tex_uv = np.zeros((len(v), 2), np.float32)
                self.arr = None                    # no texture in compare
                self.model_name = os.path.basename(path)
                self._cmp_sel_verts = None
                try:
                    self._vgroup = _weld_groups(self.verts)
                except Exception:
                    self._vgroup = None
                self.after(0, self._compare_loaded_ui)
            except Exception as e:
                self.after(0, lambda e=e: self._set_status(
                    f"Load A failed: {e}", ERR))
        threading.Thread(target=_do, daemon=True).start()

    def _compare_load_b(self):
        path = filedialog.askopenfilename(
            title="Open model B (right side)", filetypes=self._CMP_FILETYPES)
        if not path:
            return
        self._set_status(f"Loading B: {os.path.basename(path)}…", AMBER)

        def _do():
            try:
                from aria_studio import _load_mesh_from_file
                v, f, c = _load_mesh_from_file(path)
                if v is not None and f is None:
                    self.after(0, lambda: self._set_status(
                        f"{os.path.basename(path)} is a Gaussian-splat point "
                        f"cloud, not an editable mesh — open it in the Model "
                        f"Viewer tab to view it.", AMBER))
                    return
                if v is None or f is None:
                    self.after(0, lambda: self._set_status(
                        f"Couldn't load B ({os.path.basename(path)}).", ERR))
                    return
                if c is None:
                    c = np.full((len(v), 3), 170, np.float32)
                self._mb_verts = self._auto_orient_upright(
                    np.asarray(v, np.float32))
                self._mb_faces = np.asarray(f, np.int32)
                self._mb_vcol = np.asarray(c, np.float32)[:, :3]
                self._mb_label = os.path.basename(path)
                self.after(0, self._compare_loaded_ui)
            except Exception as e:
                self.after(0, lambda e=e: self._set_status(
                    f"Load B failed: {e}", ERR))
        threading.Thread(target=_do, daemon=True).start()

    def _compare_loaded_ui(self):
        self.cmp_save_btn.configure(state="normal")
        if self._part_clip is not None:
            self.cmp_paste_btn.configure(state="normal")
        # Fit the zoom to A+B together so both sit in view side by side.
        try:
            allpts = self._mb_verts if self.verts is None else np.vstack(
                [self.verts, self._mb_verts])
            av = self.verts.copy() if self.verts is not None else None
            pts = []
            if av is not None:
                a = av.copy(); a[:, 0] -= self._CMP_GAP * 0.5; pts.append(a)
            b = self._mb_verts.copy(); b[:, 0] += self._CMP_GAP * 0.5; pts.append(b)
            allpts = np.vstack(pts)
            ctr = (allpts.max(0) + allpts.min(0)) * 0.5
            # Near-max radius + margin → both models fully in view, unclipped.
            r = float(np.percentile(np.linalg.norm(allpts - ctr, axis=1), 99.5))
            self.zoom = float(np.clip(1.9 / max(r, 0.05), 0.12, 40.0))
            self.pan_x = self.pan_y = 0.0
        except Exception:
            pass
        if self.verts is None:
            self._set_status(
                f"B loaded: {self._mb_label}. Open a model too (Texture Patch "
                f"→ Open Model…) so A appears on the left to copy from.", AMBER)
        else:
            self._set_status(
                f"B loaded: {self._mb_label}. Box-drag a part of A (left), "
                f"then Copy/Cut → Paste → B.", GREEN)
        self._request_render()

    def _compare_set_select_mode(self, choice):
        """Task #60: toggle between Rectangle (box-drag) and freehand Lasso
        for selecting a part of model A to Copy/Cut -> Paste -> B."""
        self._cmp_select_mode = "lasso" if choice == "Lasso" else "rect"
        self._cmp_lasso_pts = []
        self.canvas.delete("dragrect")
        self._set_status(
            "Lasso mode — drag a freehand outline around part of A."
            if self._cmp_select_mode == "lasso" else
            "Rectangle mode — drag a box over part of A.", CYAN)

    def _compare_lasso_select(self, pts):
        """Mark A's vertices (left model) whose projection falls inside the
        freehand loop the user just dragged. Mirrors _compare_box_select
        exactly (same self._vid_buf pixel-ID lookup from the last rendered
        frame, same self._cmp_sel_verts output, same button/status wiring)
        — the only difference is an arbitrary-polygon containment test
        instead of an axis-aligned-rectangle one, so Copy Part/Cut Part/
        Paste -> B need no changes at all to support either shape."""
        vb = self._vid_buf
        nA = getattr(self, "_cmp_nA", 0)
        if vb is None or self.verts is None or nA <= 0 or len(pts) < 3:
            return
        ox, oy = getattr(self, "_render_off", (0, 0))
        scale = self._render_scale or 1.0
        poly = np.array([((px - ox) / scale, (py - oy) / scale)
                          for px, py in pts], np.float64)
        ix0 = max(0, int(np.floor(poly[:, 0].min())))
        iy0 = max(0, int(np.floor(poly[:, 1].min())))
        ix1 = min(vb.shape[1], int(np.ceil(poly[:, 0].max())) + 1)
        iy1 = min(vb.shape[0], int(np.ceil(poly[:, 1].max())) + 1)
        if ix1 <= ix0 or iy1 <= iy0:
            return
        yy, xx = np.mgrid[iy0:iy1, ix0:ix1]
        inside = _points_in_polygon(
            xx.ravel() + 0.5, yy.ravel() + 0.5, poly).reshape(yy.shape)
        region = vb[iy0:iy1, ix0:ix1]
        ids = region[inside]
        ids = ids[ids >= 0]
        ids = ids[ids < nA]                       # A verts only (left)
        sel = np.zeros(len(self.verts), bool)
        if len(ids):
            sel[np.unique(ids)] = True
        self._cmp_sel_verts = sel
        n = int(sel.sum())
        st = "normal" if n else "disabled"
        self.cmp_copy_btn.configure(state=st)
        self.cmp_cut_btn.configure(state=st)
        self._set_status(
            f"Lasso-selected {n:,} vertices on A. Copy or Cut → Paste → B."
            if n else "Nothing under that loop — drag over model A (left).",
            GREEN if n else AMBER)
        self._request_render()

    def _compare_box_select(self, x0, y0, x1, y1):
        """Mark A's vertices (left model) whose projection is in the box."""
        vb = self._vid_buf
        nA = getattr(self, "_cmp_nA", 0)
        if vb is None or self.verts is None or nA <= 0:
            return
        ox, oy = getattr(self, "_render_off", (0, 0))
        scale = self._render_scale or 1.0
        ix0 = max(0, int((min(x0, x1) - ox) / scale))
        iy0 = max(0, int((min(y0, y1) - oy) / scale))
        ix1 = min(vb.shape[1], int((max(x0, x1) - ox) / scale) + 1)
        iy1 = min(vb.shape[0], int((max(y0, y1) - oy) / scale) + 1)
        if ix1 <= ix0 or iy1 <= iy0:
            return
        region = vb[iy0:iy1, ix0:ix1]
        ids = region[region >= 0]
        ids = ids[ids < nA]                       # A verts only (left)
        sel = np.zeros(len(self.verts), bool)
        if len(ids):
            sel[np.unique(ids)] = True
        self._cmp_sel_verts = sel
        n = int(sel.sum())
        st = "normal" if n else "disabled"
        self.cmp_copy_btn.configure(state=st)
        self.cmp_cut_btn.configure(state=st)
        self._set_status(
            f"Selected {n:,} vertices on A. Copy or Cut → Paste → B."
            if n else "Nothing under that box — drag over model A (left).",
            GREEN if n else AMBER)
        self._request_render()

    def _compare_select_limb(self, choice):
        """Select a whole limb / region of model A in one click, by position
        within A's own bounding box. Works on any mesh (no rig required) and
        gives an instant coarse selection the user can refine with a box-drag.
        Assumes an upright figure (Y up); left/right are the viewer's."""
        try:
            self._cmp_limb_menu.set("🦴 Select limb")   # reset the label
        except Exception:
            pass
        v = self.verts
        if v is None or len(v) == 0:
            self._set_status("Load model A first (Load A…).", AMBER)
            return
        x = v[:, 0].astype(np.float64)
        y = v[:, 1].astype(np.float64)
        xmin, xmax = float(x.min()), float(x.max())
        ymin, ymax = float(y.min()), float(y.max())
        W = max(xmax - xmin, 1e-6)
        H = max(ymax - ymin, 1e-6)
        xc = 0.5 * (xmin + xmax)
        fy = (y - ymin) / H          # 0 = feet, 1 = top of head
        fx = (x - xc) / W            # −0.5 … +0.5  (screen-left is negative)
        c = choice.lower()
        if c == "head":
            sel = fy > 0.80
        elif c == "torso":
            sel = (fy > 0.42) & (fy <= 0.80) & (np.abs(fx) < 0.24)
        elif c == "left arm":
            sel = (fx < -0.15) & (fy > 0.42)
        elif c == "right arm":
            sel = (fx > 0.15) & (fy > 0.42)
        elif c == "both arms":
            sel = (np.abs(fx) > 0.15) & (fy > 0.42)
        elif c == "left leg":
            sel = (fy < 0.46) & (fx < 0.0)
        elif c == "right leg":
            sel = (fy < 0.46) & (fx >= 0.0)
        elif c == "both legs":
            sel = fy < 0.46
        else:                                    # Whole body
            sel = np.ones(len(v), bool)
        sel = np.asarray(sel, bool)
        self._cmp_sel_verts = sel
        n = int(sel.sum())
        st = "normal" if n else "disabled"
        self.cmp_copy_btn.configure(state=st)
        self.cmp_cut_btn.configure(state=st)
        self._set_status(
            f"Selected {choice} on A — {n:,} vertices. Copy or Cut → Paste → B "
            f"(refine with a box-drag if needed)." if n else
            f"No vertices found for '{choice}' on this model — try a box-drag.",
            GREEN if n else AMBER)
        self._request_render()

    def _compare_extract_part(self):
        """Build the part clipboard from A's current selection."""
        sel = self._cmp_sel_verts
        if sel is None or not sel.any():
            return False
        keep_v = np.where(sel)[0]
        remap = -np.ones(len(self.verts), np.int64)
        remap[keep_v] = np.arange(len(keep_v))
        fmask = sel[self.faces].all(axis=1)
        sub_faces = remap[self.faces[fmask]]
        pv = self.verts[keep_v].copy()
        pc = (self._base_vcol[keep_v].copy()
              if self._base_vcol is not None
              else np.full((len(keep_v), 3), 180, np.float32))
        src_ctr = (self.verts.max(0) + self.verts.min(0)) * 0.5
        self._part_clip = {"verts": pv, "faces": sub_faces.astype(np.int32),
                           "vcol": pc, "rel": pv - src_ctr}
        self.cmp_paste_btn.configure(
            state="normal" if self._mb_verts is not None else "disabled")
        return True

    def _compare_copy_part(self):
        if not self._compare_extract_part():
            return
        c = self._part_clip
        self._set_status(
            f"Copied a part of A: {len(c['verts']):,} verts / "
            f"{len(c['faces']):,} faces. Paste → B.", GREEN)

    def _compare_cut_part(self):
        """Copy the selected part AND remove it from A."""
        if not self._compare_extract_part():
            return
        sel = self._cmp_sel_verts
        keep = ~sel                                # A verts to KEEP
        remap = -np.ones(len(self.verts), np.int64)
        remap[np.where(keep)[0]] = np.arange(int(keep.sum()))
        fmask = keep[self.faces].all(axis=1)       # faces fully in the kept part
        self.verts = self.verts[keep].astype(np.float32)
        self.faces = remap[self.faces[fmask]].astype(np.int32)
        if self._base_vcol is not None:
            self._base_vcol = self._base_vcol[keep]
            self._pristine_vcol = self._base_vcol.copy()
        if self.tex_uv is not None and len(self.tex_uv) == len(keep):
            self.tex_uv = self.tex_uv[keep]
        try:
            self._vgroup = _weld_groups(self.verts)
        except Exception:
            pass
        self._cmp_sel_verts = None
        self.cmp_copy_btn.configure(state="disabled")
        self.cmp_cut_btn.configure(state="disabled")
        c = self._part_clip
        self._set_status(
            f"Cut a part from A ({len(c['verts']):,} verts) — it's on the "
            f"clipboard. Paste → B.", GREEN)
        self._request_render()

    def _compare_paste(self):
        """Graft the copied/cut part onto B, placed the same way (relative to
        centre, broadly scaled to B's size) it sat on A."""
        if self._part_clip is None or self._mb_verts is None:
            return
        clip = self._part_clip
        dst_ctr = (self._mb_verts.max(0) + self._mb_verts.min(0)) * 0.5
        src_r = float(np.linalg.norm(clip["rel"], axis=1).max()) or 1.0
        dst_r = float(np.linalg.norm(
            self._mb_verts - dst_ctr, axis=1).max()) or 1.0
        scale = float(np.clip(dst_r / max(src_r, 1e-6), 0.5, 2.0))
        pv = (clip["rel"] * scale + dst_ctr).astype(np.float32)
        nB = len(self._mb_verts)
        self._mb_verts = np.vstack([self._mb_verts, pv]).astype(np.float32)
        self._mb_faces = np.vstack([self._mb_faces,
                                    (clip["faces"] + nB)]).astype(np.int32)
        self._mb_vcol = np.vstack([self._mb_vcol,
                                   clip["vcol"]]).astype(np.float32)
        self._set_status(
            f"Pasted the part onto B (+{len(pv):,} verts). Save B… to keep it.",
            GREEN)
        self._request_render()

    def _compare_save_b(self):
        if self._mb_verts is None:
            return
        path = filedialog.asksaveasfilename(
            title="Save model B", defaultextension=".obj",
            filetypes=[("OBJ", "*.obj")])
        if not path:
            return
        try:
            with open(path, "w") as f:
                for v in self._mb_verts:
                    f.write(f"v {v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n")
                for tri in self._mb_faces + 1:
                    f.write(f"f {int(tri[0])} {int(tri[1])} {int(tri[2])}\n")
            self._set_status(f"Saved B → {os.path.basename(path)}", GREEN)
        except Exception as e:
            self._set_status(f"Save B failed: {e}", ERR)

    def _suggest_areas(self):
        if self.arr is None:
            return
        self._suggestions = _compute_suggestions(self.arr)
        if not self._suggestions:
            self._set_status(
                "No obvious problem areas found — texture looks evenly "
                "detailed.", GREEN)
        else:
            n = len(self._suggestions)
            self._set_status(
                f"Found {n} candidate area{'s' if n != 1 else ''}, tinted "
                f"orange on the model — click a tinted area to auto-load "
                f"it, then Paste.", AMBER)
        self._request_render()

    def _save_texture(self):
        if self.arr is None:
            return
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        if self.tex_path:
            base, ext = os.path.splitext(os.path.basename(self.tex_path))
            out_dir = os.path.dirname(self.tex_path) or self.output_dir
        else:
            base, ext = os.path.splitext(self.model_name or "texture")
            out_dir = self.output_dir
        out_path = os.path.join(out_dir, f"{base}_patched3d_{ts}{ext or '.png'}")
        try:
            Image.fromarray(self.arr, "RGBA").save(out_path)
        except Exception as e:
            self._set_status(f"Save failed: {e}", ERR)
            return
        self._set_status(f"✅ Saved: {os.path.basename(out_path)} "
                          f"(original texture left untouched)", GREEN)

    # BUILD-1338: export the current (possibly edited) mesh to a new .obj.
    # This is the missing persistence path for models opened from disk —
    # "Apply to Model" needs an in-memory apply_callback from the Model
    # Viewer and stays disabled for file-opened models, and _save_texture
    # only writes the texture PNG. Writes v/vt/f plus the original
    # mtllib/usemtl lines so the texture still binds; the original file
    # is never touched.
    def _save_model_obj(self):
        if self.verts is None or self.faces is None:
            self._set_status("No model loaded — nothing to save.", AMBER)
            return
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        if self.tex_path:
            base = os.path.splitext(os.path.basename(self.tex_path))[0]
            out_dir = os.path.dirname(self.tex_path) or self.output_dir
        else:
            base = os.path.splitext(self.model_name or "model")[0]
            out_dir = self.output_dir
        out_path = os.path.join(out_dir, f"{base}_edited_{ts}.obj")
        mtl_lines = []
        if self.tex_path and self.tex_path.lower().endswith(".obj"):
            try:
                with open(self.tex_path, "r", errors="ignore") as src:
                    for line in src:
                        if line.startswith(("mtllib", "usemtl")):
                            mtl_lines.append(line.rstrip("\n"))
                        elif line.startswith("f "):
                            break
            except Exception:
                mtl_lines = []
        self._set_status(f"Saving model… ({len(self.verts):,} verts, "
                         f"{len(self.faces):,} faces)", AMBER)
        verts = self.verts.astype(np.float32)
        faces = np.asarray(self.faces, np.int64) + 1   # OBJ is 1-based
        uv = self.tex_uv
        src_path = self.tex_path

        def _do():
            try:
                # The loader normalises every mesh to a unit sphere
                # (see _load_mesh_from_file: pos = (pos-centre)/r * 1.4)
                # and throws the transform away. Recover centre/r from the
                # ORIGINAL file's vertices and invert, so the export lands
                # at the source file's true coordinate scale (Blender etc.
                # see the same size as the original). Falls back to
                # normalised coords if the source can't be re-parsed.
                out_verts = verts
                if src_path and src_path.lower().endswith(".obj"):
                    try:
                        pts = []
                        with open(src_path, "r", errors="ignore") as sf:
                            for line in sf:
                                if line.startswith("v "):
                                    p = line.split()
                                    pts.append((float(p[1]), float(p[2]),
                                                float(p[3])))
                        P = np.asarray(pts, np.float32)
                        centre = (P.max(0) + P.min(0)) * 0.5
                        r = float(np.linalg.norm(P - centre, axis=1).max())
                        if r > 0:
                            out_verts = verts / 1.4 * r + centre
                    except Exception:
                        out_verts = verts
                chunks = ["# ARIA Model Editor export (BUILD-1338)"]
                chunks += mtl_lines
                chunks.append("\n".join(
                    f"v {a:.6f} {b:.6f} {c:.6f}" for a, b, c in out_verts))
                if uv is not None and len(uv) == len(verts):
                    chunks.append("\n".join(
                        f"vt {a:.6f} {b:.6f}" for a, b in
                        np.asarray(uv, np.float32)[:, :2]))
                    chunks.append("\n".join(
                        f"f {a}/{a} {b}/{b} {c}/{c}"
                        for a, b, c in faces))
                else:
                    chunks.append("\n".join(
                        f"f {a} {b} {c}" for a, b, c in faces))
                with open(out_path, "w") as out:
                    out.write("\n".join(chunks) + "\n")
                self.after(0, lambda: self._set_status(
                    f"✅ Model saved: {os.path.basename(out_path)} "
                    f"(next to the original — original untouched)", GREEN))
            except Exception as e:
                self.after(0, lambda e=e: self._set_status(
                    f"Model save failed: {e}", ERR))
        threading.Thread(target=_do, daemon=True).start()

    def _apply_to_model(self):
        if self.arr is None or self._apply_callback is None:
            return
        try:
            self._apply_callback(self.arr.copy())
        except Exception as e:
            self._set_status(f"Apply to model failed: {e}", ERR)
            return
        self._set_status(
            f"✅ Applied to {self._source_label or 'model'} — check the "
            f"Model Viewer tab.", GREEN)

    # ══════════════════════════════════════════════════════════════════
    # NOTE: a duplicate, non-thread-safe _set_status used to live here and
    # silently shadowed the real (thread-safe, self.after(0,...)-wrapped)
    # definition near line 1180 — Python keeps the LAST def of a given
    # name in a class body, so every call to self._set_status() in the
    # whole file was actually hitting THIS stale copy instead of the
    # fixed one. Background-thread callers (render thread, _cloth_remove,
    # etc.) calling straight into a Tkinter widget from off the UI thread
    # is exactly the kind of thing Tkinter swallows silently — matching
    # "selection/removal happened internally but the screen never updated."
    # Removed; the real fix at line ~1180 is now the only _set_status.
