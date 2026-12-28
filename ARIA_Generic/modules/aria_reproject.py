"""aria_reproject.py — bake the ORIGINAL photo onto a mesh's texture.

TripoSR gives a good SHAPE but a soft, smoothed albedo — so the model looks
like clay even once its texture is showing. This module makes the model look
like the PHOTO: it projects the real photograph straight onto the mesh's
front-facing surface and writes it into the UV texture atlas at full image
resolution, so the detail comes from the photo's pixels (pores, fabric,
face) rather than from the mesh's vertex density.

HOW IT WORKS
------------
1. Load the mesh (needs per-vertex UVs — TripoSR's xatlas bake provides them).
2. Remove the photo's background (rembg) to get the subject + its silhouette.
3. Assign axes from the mesh's own proportions (a standing figure is tallest
   along "up", thinnest along "depth"), so we don't depend on an exported
   camera. The photo is an orthographic front view along the depth axis.
4. Auto-pick which side faces the camera by correlating each candidate side's
   existing TripoSR colour against the projected photo colour.
5. For every triangle whose normal faces the camera, rasterise it in UV/texel
   space, back-project each texel to its 3-D point, project that to the photo,
   and copy the photo pixel in. Back-facing / silhouette texels keep TripoSR's
   original texture, so the unseen back still has plausible colour.

PUBLIC API
----------
  reproject_photo(mesh_path, photo_path, out_path=None, tex_size=2048,
                  base_texture=None, progress_cb=None, front_sign=None,
                  flip_u=False) -> out_obj_path
      Writes <stem>_photo.obj + .mtl + <stem>_photo_tex.png and returns the
      OBJ path, ready to load in the Model Editor.
"""

import os
import numpy as np


def _pp(cb, m):
    if cb:
        try:
            cb(m)
            return
        except Exception:
            pass
    print(m, flush=True)


def _load_photo(photo_path):
    from PIL import Image
    img = Image.open(photo_path).convert("RGB")
    try:
        import rembg
        cut = np.asarray(rembg.remove(img.convert("RGBA")))
        alpha = cut[:, :, 3] > 20
        rgb = cut[:, :, :3].astype(np.float32) / 255.0
    except Exception:
        rgb = np.asarray(img, np.float32) / 255.0
        alpha = np.ones(rgb.shape[:2], bool)
    return rgb, alpha


def reproject_photo(mesh_path, photo_path, out_path=None, tex_size=2048,
                    base_texture=None, progress_cb=None, front_sign=None,
                    flip_u=False):
    import trimesh
    from PIL import Image

    _pp(progress_cb, "Loading mesh + UVs...")
    m = trimesh.load(mesh_path, process=False, force="mesh")
    if hasattr(m, "geometry"):
        parts = [g for g in m.geometry.values()
                 if hasattr(g, "vertices") and len(g.vertices)]
        m = trimesh.util.concatenate(parts)
    V = np.asarray(m.vertices, np.float64)
    F = np.asarray(m.faces, np.int64)
    uv = getattr(m.visual, "uv", None)
    if uv is None or len(uv) != len(V):
        raise RuntimeError("mesh has no per-vertex UVs to bake into — build "
                           "it with TripoSR (bake_texture) first.")
    uv = np.asarray(uv, np.float64)
    FN = np.asarray(m.face_normals, np.float64)

    _pp(progress_cb, "Removing photo background + finding the subject...")
    rgb, alpha = _load_photo(photo_path)
    H, W = alpha.shape
    ys, xs = np.where(alpha)
    if len(xs) < 50:
        raise RuntimeError("photo foreground too small to project")
    px0, px1 = int(xs.min()), int(xs.max())
    py0, py1 = int(ys.min()), int(ys.max())

    # Base texture (TripoSR's) — kept on texels the photo can't see, and used
    # to auto-pick which way the mesh faces the camera.
    base = None
    if base_texture and os.path.isfile(base_texture):
        base = (np.asarray(Image.open(base_texture).convert("RGB")
                           .resize((tex_size, tex_size)), np.float32) / 255.0)
    if base is not None:
        vu = np.clip(uv[:, 0] * (tex_size - 1), 0, tex_size - 1).astype(int)
        vv = np.clip((1 - uv[:, 1]) * (tex_size - 1), 0, tex_size - 1).astype(int)
        base_vcol = base[vv, vu]
    else:
        base_vcol = None
    VN = np.asarray(m.vertex_normals, np.float64)
    lo = V.min(0)
    span = np.maximum(V.max(0) - lo, 1e-9)

    def make_to_photo(width, up, flip):
        def to_photo(P):
            u = (P[:, width] - lo[width]) / span[width]
            if flip:
                u = 1.0 - u
            v = (P[:, up] - lo[up]) / span[up]
            return (px0 + u * (px1 - px0), py1 - v * (py1 - py0))
        return to_photo

    # Full search: which axis faces the camera (depth), which is up, the sign,
    # and horizontal flip — pick the layout whose front-facing vertices best
    # match the photo's colours (and actually land inside the silhouette).
    def score(depth, up, sign, flip):
        width = 3 - up - depth
        facing = VN[:, depth] * sign > 0.15
        if facing.sum() < 30 or base_vcol is None:
            return -1e9
        tp = make_to_photo(width, up, flip)
        pu, pv = tp(V[facing])
        pui = np.clip(pu, 0, W - 1).astype(int)
        pvi = np.clip(pv, 0, H - 1).astype(int)
        fg = alpha[pvi, pui]
        if fg.sum() < max(30, 0.2 * facing.sum()):
            return -1e9            # projects mostly off the subject -> wrong
        diff = np.abs(rgb[pvi, pui][fg] - base_vcol[facing][fg]).mean()
        return float(fg.mean()) - float(diff)   # coverage bonus - colour error

    if front_sign is None or True:
        best = None
        for depth in (0, 1, 2):
            for up in (0, 1, 2):
                if up == depth:
                    continue
                for sign in (1.0, -1.0):
                    for fl in (False, True):
                        sc = score(depth, up, sign, fl)
                        if best is None or sc > best[0]:
                            best = (sc, depth, up, sign, fl)
        _, depth, up, front_sign, flip_u = best
        width = 3 - up - depth
        _pp(progress_cb, f"Best layout: depth(view)={depth} up={up} "
                         f"width={width} sign={front_sign:+.0f} "
                         f"flip_u={flip_u} score={best[0]:.3f}")
    to_photo_sel = make_to_photo(3 - up - depth, up, flip_u)

    def to_photo(P, flip=None):
        return to_photo_sel(P)

    # Texel canvas — start from TripoSR texture so the back stays plausible.
    if base is not None:
        tex = base.copy()
    else:
        tex = np.full((tex_size, tex_size, 3), 0.5, np.float32)
    written = np.zeros((tex_size, tex_size), bool)

    # UV -> texel pixel coords (flip V for image space).
    UVpx = np.empty_like(uv)
    UVpx[:, 0] = uv[:, 0] * (tex_size - 1)
    UVpx[:, 1] = (1.0 - uv[:, 1]) * (tex_size - 1)

    _pp(progress_cb, f"Baking photo into a {tex_size}px texture "
                     f"({len(F):,} triangles)...")
    # Only strongly camera-facing triangles get the photo — grazing (side)
    # faces would smear a single pixel into a streak. FACE_MIN sets the cone;
    # the projection is feathered by how square-on the face is, and dark
    # shadow / background pixels are rejected so they don't muddy the skin.
    FACE_MIN = 0.35          # cos angle: ~69deg cone around the camera axis
    DARK_MIN = 0.14          # reject near-black (shadow/background) pixels
    facing_all = FN[:, depth] * front_sign
    front = facing_all > FACE_MIN
    fidx = np.where(front)[0]
    step = max(1, len(fidx) // 8)
    for k, fi in enumerate(fidx):
        if k % step == 0:
            _pp(progress_cb, f"  ...{int(100*k/max(len(fidx),1))}%")
        a, b, c = F[fi]
        t = UVpx[[a, b, c]]
        p3 = V[[a, b, c]]
        # feather weight: 0 at the grazing cutoff, 1 when fully square-on
        wf = float(np.clip((facing_all[fi] - FACE_MIN) / (1.0 - FACE_MIN),
                           0.0, 1.0))
        minx = int(np.floor(t[:, 0].min())); maxx = int(np.ceil(t[:, 0].max()))
        miny = int(np.floor(t[:, 1].min())); maxy = int(np.ceil(t[:, 1].max()))
        minx = max(minx, 0); miny = max(miny, 0)
        maxx = min(maxx, tex_size - 1); maxy = min(maxy, tex_size - 1)
        if maxx < minx or maxy < miny:
            continue
        gx, gy = np.meshgrid(np.arange(minx, maxx + 1),
                             np.arange(miny, maxy + 1))
        qx = gx.ravel().astype(np.float64)
        qy = gy.ravel().astype(np.float64)
        x1, y1 = t[0]; x2, y2 = t[1]; x3, y3 = t[2]
        det = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3)
        if abs(det) < 1e-9:
            continue
        l1 = ((y2 - y3) * (qx - x3) + (x3 - x2) * (qy - y3)) / det
        l2 = ((y3 - y1) * (qx - x3) + (x1 - x3) * (qy - y3)) / det
        l3 = 1.0 - l1 - l2
        inside = (l1 >= -0.002) & (l2 >= -0.002) & (l3 >= -0.002)
        if not inside.any():
            continue
        l1, l2, l3 = l1[inside], l2[inside], l3[inside]
        txi = qx[inside].astype(int); tyi = qy[inside].astype(int)
        P = (l1[:, None] * p3[0] + l2[:, None] * p3[1] + l3[:, None] * p3[2])
        pu, pv = to_photo(P, flip_u)
        pui = np.clip(pu, 0, W - 1).astype(int)
        pvi = np.clip(pv, 0, H - 1).astype(int)
        col = rgb[pvi, pui]
        lum = 0.299 * col[:, 0] + 0.587 * col[:, 1] + 0.114 * col[:, 2]
        keep = alpha[pvi, pui] & (lum > DARK_MIN)
        if not keep.any():
            continue
        tk = tyi[keep]; xk = txi[keep]
        # feathered blend over TripoSR's base so grazing areas stay clean
        tex[tk, xk] = wf * col[keep] + (1.0 - wf) * tex[tk, xk]
        written[tk, xk] = True

    cov = 100.0 * written.mean()
    _pp(progress_cb, f"Photo covered {cov:.1f}% of the texture (strong "
                     f"front only); shadow/back areas kept TripoSR colour.")

    # ---- write OBJ (reuse geometry+UVs) + MTL + new texture ----
    stem = os.path.splitext(out_path or mesh_path)[0]
    if out_path is None:
        out_path = stem + "_photo.obj"
    out_dir = os.path.dirname(out_path)
    tex_name = os.path.basename(stem) + "_photo_tex.png"
    Image.fromarray((np.clip(tex, 0, 1) * 255).astype(np.uint8)).save(
        os.path.join(out_dir, tex_name))
    mtl_name = os.path.basename(stem) + "_photo.mtl"
    with open(os.path.join(out_dir, mtl_name), "w") as mf:
        mf.write("newmtl material_0\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\n"
                 f"d 1\nillum 1\nmap_Kd {tex_name}\n")
    # copy source OBJ body, strip any old material lines, prepend ours
    with open(mesh_path, "r", encoding="utf-8", errors="ignore") as f:
        body = [ln for ln in f.readlines()
                if not ln.lower().startswith(("mtllib", "usemtl"))]
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(f"mtllib {mtl_name}\nusemtl material_0\n")
        f.writelines(body)
    _pp(progress_cb, f"Saved photo-textured mesh -> {out_path}")
    return out_path


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("Usage: py -3 aria_reproject.py <mesh.obj> <photo> "
              "[base_texture.png]")
        sys.exit(1)
    bt = sys.argv[3] if len(sys.argv) > 3 else None
    print("SUCCESS:", reproject_photo(sys.argv[1], sys.argv[2],
                                      base_texture=bt))
