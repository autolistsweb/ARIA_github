"""aria_depth3d.py — Depth-based photo→3D reconstruction for ARIA.

A SECOND, fundamentally different photo→3D engine that sits alongside the
neural TripoSR one in aria_photo3d.py. Where TripoSR *guesses* an entire
closed body (including the unseen back) from a single image via learned
priors, this engine reconstructs the ACTUAL VISIBLE SURFACE the camera saw,
with no hallucination:

    photo → monocular depth map (Depth-Anything) → coloured point cloud
          → Open3D surface reconstruction (Poisson / Ball-Pivoting) → mesh

WHAT YOU GET (no overclaiming)
------------------------------
A 2.5-D "relief" mesh of the front surface: highly faithful to what's in the
photo (real proportions, real folds), but only the side facing the camera —
there is no true back, because a single photo contains no information about
it. This is the right tool when you care about ACCURACY of the visible form
(scanning a face, a garment's drape, a relief/plaque) rather than getting a
full turn-around body. For a complete closed body from one photo, use the
TripoSR engine instead. The two are complementary.

DEPENDENCIES (installed in ARIA's Python 3.11)
----------------------------------------------
torch, transformers (Depth-Anything), open3d, rembg, numpy, pillow, trimesh.
The depth model (~100 MB) downloads once from Hugging Face on first use, then
runs fully offline.

PUBLIC API
----------
  is_available() -> bool
  image_to_mesh(image_path, output_name=None, method="poisson",
                depth_scale=0.35, max_points=120000, progress_cb=None) -> str
      Returns the absolute path to the saved .obj inside ARIA's models dir
      (modules/assets/models), ready for the Model Viewer — same contract as
      aria_photo3d.image_to_mesh.
"""

import os
import sys
import time

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
MODELS_OUT_DIR = os.path.join(_THIS_DIR, "assets", "models")

# Depth models tried in order until one loads (all Hugging Face IDs).
_DEPTH_MODELS = [
    "depth-anything/Depth-Anything-V2-Small-hf",
    "Intel/dpt-hybrid-midas",
    "Intel/dpt-large",
]

_DEPTH_PIPE = None
_DEPTH_MODEL_ID = None


def is_available() -> bool:
    """True if the libraries this engine needs are importable. The depth
    model weights download on first real use, so we don't require them here."""
    try:
        import importlib.util as u
        for mod in ("torch", "transformers", "open3d", "numpy", "PIL"):
            if u.find_spec(mod) is None:
                return False
        return True
    except Exception:
        return False


def _load_depth_pipeline(progress_cb=None):
    """Build (or return cached) a transformers depth-estimation pipeline."""
    global _DEPTH_PIPE, _DEPTH_MODEL_ID
    if _DEPTH_PIPE is not None:
        return _DEPTH_PIPE

    def _p(m):
        if progress_cb:
            try:
                progress_cb(m)
            except Exception:
                pass
        else:
            print(m, flush=True)

    import torch
    from transformers import pipeline

    device = 0 if torch.cuda.is_available() else -1
    last_err = None
    for mid in _DEPTH_MODELS:
        try:
            _p(f"Loading depth model {mid} (first run downloads it once)...")
            pipe = pipeline("depth-estimation", model=mid, device=device)
            _DEPTH_PIPE = pipe
            _DEPTH_MODEL_ID = mid
            _p(f"Depth model ready: {mid}")
            return pipe
        except Exception as e:
            last_err = e
            _p(f"  ({mid} unavailable: {e})")
    raise RuntimeError(
        f"Could not load any depth model. Last error: {last_err}")


def _foreground_mask(pil_img, progress_cb=None):
    """Alpha mask of the subject via rembg; falls back to all-foreground."""
    import numpy as np
    try:
        import rembg
        cut = rembg.remove(pil_img.convert("RGBA"))
        alpha = np.array(cut)[:, :, 3]
        return alpha > 20
    except Exception:
        w, h = pil_img.size
        return np.ones((h, w), bool)


def image_to_mesh(image_path: str, output_name: str = None,
                  method: str = "poisson", depth_scale: float = 0.35,
                  max_points: int = 120000, progress_cb=None) -> str:
    """Reconstruct the visible surface of a single photo as a coloured mesh.

    method : "poisson" (watertight-ish, smoother) or "bpa" (ball-pivoting,
             follows the points more literally).
    depth_scale : how much real depth relief to give the surface (higher =
             more pronounced 3-D, lower = flatter bas-relief).
    max_points : point-cloud budget after downsampling (speed vs detail).
    """
    def _p(m):
        if progress_cb:
            try:
                progress_cb(m)
            except Exception:
                pass
        else:
            print(m, flush=True)

    if not os.path.isfile(image_path):
        raise FileNotFoundError(image_path)

    import numpy as np
    from PIL import Image
    import open3d as o3d

    os.makedirs(MODELS_OUT_DIR, exist_ok=True)
    if not output_name:
        stem = os.path.splitext(os.path.basename(image_path))[0]
        output_name = f"depth3d_{stem}_{int(time.time())}"

    img = Image.open(image_path).convert("RGB")
    W, H = img.size
    # Keep the working resolution sane (depth + point cloud cost scales with it)
    longest = max(W, H)
    if longest > 1024:
        s = 1024.0 / longest
        img = img.resize((int(W * s), int(H * s)), Image.LANCZOS)
        W, H = img.size

    _p("Estimating depth from the photo...")
    pipe = _load_depth_pipeline(progress_cb=progress_cb)
    depth_out = pipe(img)["depth"]
    depth = np.array(depth_out).astype(np.float32)
    if depth.shape[:2] != (H, W):
        depth = np.array(Image.fromarray(depth).resize((W, H), Image.BILINEAR))

    _p("Isolating the subject...")
    fg = _foreground_mask(img, progress_cb=progress_cb)
    if fg.shape != (H, W):
        fg = np.array(Image.fromarray(fg.astype(np.uint8) * 255)
                      .resize((W, H), Image.NEAREST)) > 127

    # Normalise depth to [0,1]; Depth-Anything gives LARGER = NEARER, so we
    # flip it so the near surface bulges toward the camera (+Z).
    d = depth.copy()
    dmin, dmax = float(d[fg].min()), float(d[fg].max()) if fg.any() else (0, 1)
    if dmax - dmin < 1e-6:
        dmax = dmin + 1.0
    dn = (d - dmin) / (dmax - dmin)
    z = (dn - 0.5) * (2.0 * depth_scale)     # centred relief, +Z = nearer

    rgb = np.asarray(img).astype(np.float32) / 255.0
    ys, xs = np.where(fg)
    if len(xs) < 50:
        raise RuntimeError("Foreground too small to reconstruct — is the "
                           "subject clearly separable from the background?")
    # Normalised image-plane coords (square aspect, centred), Y up.
    aspect = W / float(H)
    X = (xs / float(W) - 0.5) * aspect
    Y = (0.5 - ys / float(H))
    Z = z[ys, xs]
    pts = np.stack([X, Y, Z], axis=1).astype(np.float64)
    cols = rgb[ys, xs].astype(np.float64)

    _p(f"Building coloured point cloud ({len(pts):,} points)...")
    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(pts)
    pcd.colors = o3d.utility.Vector3dVector(cols)

    # Downsample to the point budget for speed/quality balance.
    if len(pts) > max_points:
        every = int(np.ceil(len(pts) / max_points))
        pcd = pcd.uniform_down_sample(every)
    pcd = pcd.voxel_down_sample(voxel_size=0.004)
    pcd.remove_statistical_outlier(nb_neighbors=16, std_ratio=2.0)

    _p("Estimating surface normals...")
    pcd.estimate_normals(
        search_param=o3d.geometry.KDTreeSearchParamHybrid(radius=0.03,
                                                          max_nn=30))
    pcd.orient_normals_towards_camera_location(
        camera_location=np.array([0.0, 0.0, 10.0]))

    _p(f"Reconstructing surface ({method})...")
    if method == "bpa":
        dists = pcd.compute_nearest_neighbor_distance()
        avg = float(np.mean(dists)) if len(dists) else 0.01
        radii = [avg * r for r in (1.5, 2.0, 3.0, 4.0)]
        mesh = o3d.geometry.TriangleMesh.create_from_point_cloud_ball_pivoting(
            pcd, o3d.utility.DoubleVector(radii))
    else:
        mesh, densities = \
            o3d.geometry.TriangleMesh.create_from_point_cloud_poisson(
                pcd, depth=9, linear_fit=True)
        # Trim the low-density "balloon" Poisson adds beyond the real points.
        densities = np.asarray(densities)
        keep = densities > np.quantile(densities, 0.06)
        mesh.remove_vertices_by_mask(~keep)

    mesh.remove_degenerate_triangles()
    mesh.remove_duplicated_vertices()
    mesh.remove_unreferenced_vertices()
    mesh.compute_vertex_normals()

    nv = len(mesh.vertices)
    nf = len(mesh.triangles)
    _p(f"Surface built: {nv:,} verts / {nf:,} faces.")
    if nv < 100 or nf < 100:
        raise RuntimeError("Reconstruction produced too little geometry — "
                           "try the TripoSR engine or a clearer photo.")

    out_path = os.path.join(MODELS_OUT_DIR, f"{output_name}.obj")
    o3d.io.write_triangle_mesh(out_path, mesh, write_vertex_colors=True)
    _p(f"Saved mesh -> {out_path}")
    return out_path


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: py -3 aria_depth3d.py <image_path> [poisson|bpa]")
        sys.exit(1)
    meth = sys.argv[2] if len(sys.argv) > 2 else "poisson"
    try:
        print("SUCCESS:", image_to_mesh(sys.argv[1], method=meth))
    except Exception as e:
        import traceback
        print("FAILED:", e)
        traceback.print_exc()
        sys.exit(1)
