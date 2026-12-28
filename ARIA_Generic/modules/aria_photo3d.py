"""aria_photo3d.py — Photo(s)-to-3D-mesh reconstruction for ARIA.

Wraps a local TripoSR inference pipeline so ARIA can turn one or more
uploaded photographs into a real, textured 3-D mesh (.obj) that lands
straight in the Model Viewer's models folder, exactly like an uploaded
FBX/GLB would.

WHAT THIS ACTUALLY DOES (no overclaiming)
-------------------------------------------
TripoSR (stabilityai/TripoSR) is a single-image-to-3D model: given one
photo of an object/character with a roughly-isolatable foreground, it
predicts a triplane scene representation and extracts a mesh from it via
marching cubes. It is NOT multi-view photogrammetry (no COLMAP-style
camera-pose solving across many photos) — there's no per-photo camera
pose being solved or triangulated against the others.

MULTI-PHOTO MODE (`images_to_mesh`, 2-3 photos)
-------------------------------------------------
TripoSR's triplane is predicted in a canonical, object-centered frame —
not a camera-relative one — so independent triplanes predicted from
different photos of the *same* subject are already roughly aligned with
each other. `images_to_mesh` exploits this: it runs the encoder on each
photo separately (one forward pass per image, batched), then averages
the resulting triplane feature tensors before a single marching-cubes
extraction. This lets occlusions/artifacts visible from one angle get
smoothed out by what the other angle(s) predicted, and is genuinely
better than one photo alone when the photos show clearly different
sides of the subject — but it is still a single learned single-view
model's averaged guess, not true multi-view stereo reconstruction.
Don't expect laser-scan accuracy; expect a more complete single mesh
than any one of the input photos would have produced alone.

DEPENDENCIES (already installed in a prior session)
-----------------------------------------------------
torch, transformers, diffusers, huggingface_hub, rembg, einops, omegaconf,
PyMCubes, xatlas — all installed against the same py -3 interpreter
ARIA's other modules use.

LOCAL ASSETS THIS RELIES ON
-----------------------------
  the ARIA folder\\modules\\triposr_src\\   <- cloned VAST-AI-Research/TripoSR repo (tsr/ package)
  the ARIA folder\\models\\triposr\\        <- config.yaml + model.ckpt (downloaded once, offline after that)

PUBLIC API
-----------
  image_to_mesh(image_path, output_name=None, mc_resolution=256,
                 bake_texture=False, progress_cb=None) -> str
      Single-photo path (unchanged). Returns the absolute path to the
      saved .obj (or .glb) file, already copied into ARIA's models dir
      (aria_studio._MODELS_DIR), ready for the Model Viewer dropdown.

  images_to_mesh(image_paths: list[str], output_name=None,
                 mc_resolution=256, bake_texture=False,
                 foreground_ratio=0.85, progress_cb=None) -> str
      Multi-photo path (2-3 photos recommended; more is accepted but
      diminishing-returns/slower). Same return contract as
      image_to_mesh. Falls back to plain single-image behaviour when
      given a 1-element list.

  is_available() -> bool
      True only if the cloned repo + checkpoint files are actually present
      on disk. Lets callers (chat intercept, capability registry) check
      readiness without throwing.
"""

import os
import sys
import time
import traceback

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TRIPOSR_SRC_DIR = os.path.join(_THIS_DIR, "triposr_src")
WEIGHTS_DIR = os.path.join(os.path.dirname(_THIS_DIR), "models", "triposr")
MODELS_OUT_DIR = os.path.join(_THIS_DIR, "assets", "models")

_CONFIG_NAME = "config.yaml"
_WEIGHT_NAME = "model.ckpt"

# Lazily-constructed singleton so repeated calls don't reload the ~1.6GB
# checkpoint from disk every time.
_MODEL = None
_MODEL_DEVICE = None


def is_available() -> bool:
    """Cheap, honest readiness check — no imports, just file presence."""
    try:
        has_src = os.path.isdir(os.path.join(TRIPOSR_SRC_DIR, "tsr"))
        has_cfg = os.path.isfile(os.path.join(WEIGHTS_DIR, _CONFIG_NAME))
        has_ckpt = os.path.isfile(os.path.join(WEIGHTS_DIR, _WEIGHT_NAME))
        return has_src and has_cfg and has_ckpt
    except Exception:
        return False


def _ensure_src_on_path():
    if TRIPOSR_SRC_DIR not in sys.path:
        sys.path.insert(0, TRIPOSR_SRC_DIR)


def _load_model(progress_cb=None):
    """Build (or return cached) TSR model + pick best available device."""
    global _MODEL, _MODEL_DEVICE
    if _MODEL is not None:
        return _MODEL, _MODEL_DEVICE

    if not is_available():
        raise RuntimeError(
            "TripoSR assets are missing. Need both:\n"
            f"  {TRIPOSR_SRC_DIR}\\tsr\\  (cloned inference code)\n"
            f"  {WEIGHTS_DIR}\\{_CONFIG_NAME} and \\{_WEIGHT_NAME} (checkpoint)\n"
            "Run aria_tripo_fetch.bat first."
        )

    _ensure_src_on_path()

    def _p(msg):
        if progress_cb:
            try:
                progress_cb(msg)
            except Exception:
                pass

    _p("Loading torch...")
    import torch  # noqa: E402

    device = "cuda:0" if torch.cuda.is_available() else "cpu"

    _p(f"Initializing TripoSR model on {device}...")
    from tsr.system import TSR  # noqa: E402

    model = TSR.from_pretrained(
        WEIGHTS_DIR,
        config_name=_CONFIG_NAME,
        weight_name=_WEIGHT_NAME,
    )
    # Smaller chunk size keeps CPU memory/time reasonable; GPUs can take more.
    model.renderer.set_chunk_size(8192 if device.startswith("cuda") else 4096)
    model.to(device)

    _MODEL = model
    _MODEL_DEVICE = device
    _p(f"Model ready on {device}.")
    return model, device


def _preprocess_one(image_path, foreground_ratio, rembg_session):
    """Returns (composited_image, silhouette_bbox) where silhouette_bbox
    is (x0, y0, x1, y1) of the non-transparent foreground region in the
    *post-resize* image, used by _pose_consistency_check to tell whether
    a set of photos plausibly shows the same static pose from different
    angles vs. different poses entirely (e.g. frames from a walking clip).
    """
    import numpy as np
    from PIL import Image
    from tsr.utils import remove_background, resize_foreground

    img = remove_background(Image.open(image_path), rembg_session)
    img = resize_foreground(img, foreground_ratio)
    arr = np.array(img).astype(np.float32) / 255.0

    alpha = arr[:, :, 3]
    ys, xs = np.where(alpha > 0.1)
    if len(xs) > 0:
        bbox = (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))
    else:
        bbox = (0, 0, arr.shape[1] - 1, arr.shape[0] - 1)

    arr = arr[:, :, :3] * arr[:, :, 3:4] + (1 - arr[:, :, 3:4]) * 0.5
    composited = Image.fromarray((arr * 255.0).astype(np.uint8))
    return composited, bbox


def _pose_consistency_check(bboxes):
    """Coarse sanity check that a photo set is plausibly ONE pose seen
    from several angles.

    The old version compared silhouette width/height. That is wrong for
    multi-angle sets: a striding figure is wide from the side and narrow
    from the front, so a genuine turntable set always failed it.

    This version compares silhouette HEIGHT (after every photo has been
    scaled to the same frame fraction). Height of an upright figure does
    not change with camera angle, but it does collapse for a crouch, a
    lying pose, or a different framing. It CANNOT detect two different
    limb arrangements of an upright figure; that needs real pose
    estimation. If it is wrong either way, the 'same pose: fuse all'
    option in the Photo -> 3D tab (force_fuse=True) overrides it.

    Returns (is_consistent: bool, max_relative_spread: float).
    """
    if len(bboxes) < 2:
        return True, 0.0
    heights = [max(1, y1 - y0) for (x0, y0, x1, y1) in bboxes]
    mean_h = sum(heights) / len(heights)
    if mean_h <= 0:
        return True, 0.0
    max_spread = max(abs(h - mean_h) / mean_h for h in heights)
    return max_spread < 0.12, max_spread


def _verify_mesh(mesh):
    """Cheap, honest post-extraction sanity check on a freshly built mesh.

    SCOPE — what this catches and what it doesn't:
    This catches the failure mode that motivated it: a shapeless/melted
    "blob" mesh (e.g. from averaging triplanes of incompatible poses) or
    a degenerate/broken extraction (too few verts, NaN coordinates, a
    flat/collapsed mesh). It does this with two cheap geometric proxies —
    bounding-box aspect ratio (a blob is roughly cube-shaped; an
    upright/lying figure is elongated) and convex-hull fill ratio (a
    solid blob fills most of its own bounding box; a figure with
    separated limbs/gaps does not).

    It does NOT validate that a humanoid figure's pose is anatomically
    plausible — it has no notion of joints, limb-length symmetry, or
    reachable poses, so a mesh with correctly separated but
    impossibly-angled limbs will pass this check. That's a meaningfully
    harder problem (skeleton-aware pose validation) that isn't attempted
    here; don't read a passing result as "this looks like a real person,"
    only as "this isn't a shapeless blob or a broken extraction."

    Returns a dict: {"ok": bool, "notes": [str, ...], "metrics": {...}}.
    """
    import numpy as np
    notes = []
    metrics = {}
    ok = True
    try:
        nv = len(mesh.vertices)
        nf = len(mesh.faces)
        metrics["vertices"] = nv
        metrics["faces"] = nf
        if nv < 200 or nf < 200:
            ok = False
            notes.append(
                f"only {nv} vertices / {nf} faces — looks like a failed "
                f"or degenerate extraction")

        if nv > 0 and not np.isfinite(mesh.vertices).all():
            ok = False
            notes.append("mesh contains non-finite (NaN/Inf) vertex coordinates")

        ext = mesh.bounding_box.extents
        metrics["bbox_extents"] = [float(x) for x in ext]
        if min(ext) <= 1e-6:
            ok = False
            notes.append("mesh is flat/collapsed along at least one axis")
        else:
            aspect = float(max(ext) / min(ext))
            metrics["bbox_aspect"] = aspect
            # Calibrated against real (even badly-posed) single-photo
            # TripoSR outputs, which measured 1.7-2.1; a melted/rounded
            # blob sits much closer to 1.0 (cube/sphere-like).
            if aspect < 1.3:
                ok = False
                notes.append(
                    f"bounding-box aspect ratio is only {aspect:.2f} "
                    f"(roughly cube-shaped) — looks more like a compact "
                    f"blob than an elongated figure")

        bbox_vol = ext[0] * ext[1] * ext[2] if min(ext) > 1e-6 else 0.0
        try:
            hull_vol = float(mesh.convex_hull.volume)
        except Exception:
            hull_vol = None
        if hull_vol is not None and bbox_vol > 0:
            fill_ratio = hull_vol / bbox_vol
            metrics["hull_fill_ratio"] = fill_ratio
            # Real outputs measured 0.20-0.36; a solid/melted mass sits
            # well above that since it has no limb gaps to hollow out
            # its own bounding box.
            if fill_ratio > 0.5:
                ok = False
                notes.append(
                    f"convex-hull fill ratio is {fill_ratio:.2f} (fills "
                    f"most of its own bounding box) — looks like a solid/"
                    f"melted mass rather than a figure with separated limbs")
    except Exception as e:
        ok = False
        notes.append(f"verification check itself errored: {e}")

    return {"ok": ok, "notes": notes, "metrics": metrics}


def _extract_and_save(model, scene_codes, output_name, mc_resolution,
                       bake_texture, progress_cb=None):
    def _p(msg):
        if progress_cb:
            try:
                progress_cb(msg)
            except Exception:
                pass
        else:
            print(msg, flush=True)

    import numpy as np
    from PIL import Image

    os.makedirs(MODELS_OUT_DIR, exist_ok=True)

    t0 = time.time()
    meshes = model.extract_mesh(
        scene_codes, not bake_texture, resolution=mc_resolution
    )
    _p(f"Mesh extracted in {time.time() - t0:.1f}s "
       f"({len(meshes[0].vertices)} verts, {len(meshes[0].faces)} faces).")

    _p("Running sanity checks on the extracted mesh...")
    verification = _verify_mesh(meshes[0])
    if verification["ok"]:
        _p("Sanity checks passed (not a shapeless blob or a degenerate "
           "extraction — this does not confirm anatomical correctness).")
    else:
        for note in verification["notes"]:
            _p(f"⚠ Sanity check failed: {note}")

    out_path = os.path.join(MODELS_OUT_DIR, f"{output_name}.obj")

    if bake_texture:
        _p("Baking texture atlas...")
        import xatlas
        from tsr.bake_texture import bake_texture as _bake
        bake_output = _bake(meshes[0], model, scene_codes[0], 1024)
        xatlas.export(
            out_path,
            meshes[0].vertices[bake_output["vmapping"]],
            bake_output["indices"],
            bake_output["uvs"],
            meshes[0].vertex_normals[bake_output["vmapping"]],
        )
        tex_name = f"{output_name}_texture.png"
        tex_path = os.path.join(MODELS_OUT_DIR, tex_name)
        Image.fromarray(
            (bake_output["colors"] * 255.0).astype(np.uint8)
        ).transpose(Image.FLIP_TOP_BOTTOM).save(tex_path)
        _p(f"Saved texture -> {tex_path}")
        # CRITICAL: xatlas.export writes UVs but NO material link, so every
        # downstream tool (pymeshlab cleanup, other viewers) sees an
        # untextured mesh and falls back to flat grey = "clay". Write a
        # proper .mtl pointing at the baked texture and reference it from the
        # OBJ so the texture actually travels with the mesh.
        mtl_name = f"{output_name}.mtl"
        with open(os.path.join(MODELS_OUT_DIR, mtl_name), "w") as _mf:
            _mf.write(
                "newmtl material_0\n"
                "Ka 1.000 1.000 1.000\nKd 1.000 1.000 1.000\n"
                "Ks 0.000 0.000 0.000\nd 1.0\nillum 1\n"
                f"map_Kd {tex_name}\n")
        try:
            with open(out_path, "r", encoding="utf-8", errors="ignore") as _of:
                _obj = _of.read()
            if "mtllib" not in _obj:
                _obj = (f"mtllib {mtl_name}\nusemtl material_0\n" + _obj)
                with open(out_path, "w", encoding="utf-8") as _of:
                    _of.write(_obj)
        except Exception as _e:
            _p(f"(Could not link material to OBJ: {_e})")
    else:
        meshes[0].export(out_path)

    _p(f"Saved mesh -> {out_path}")
    return out_path, verification


def image_to_mesh(image_path: str, output_name: str = None,
                   mc_resolution: int = 256, bake_texture: bool = False,
                   foreground_ratio: float = 0.85,
                   progress_cb=None) -> str:
    """Turn one photo into a textured/vertex-colored .obj mesh.

    Parameters
    ----------
    image_path : path to the source photo (any PIL-readable format).
    output_name : base filename (without extension) for the saved mesh.
                  Defaults to the input filename + a timestamp.
    mc_resolution : marching-cubes grid resolution. 256 is TripoSR's
                  default and a reasonable CPU-friendly setting; higher
                  is sharper but much slower/more memory.
    bake_texture : if True, bakes a proper UV texture atlas (slower,
                  needs xatlas) instead of per-vertex color (fast,
                  always available, looks fine in the Model Viewer).
    foreground_ratio : how much of the frame the detected subject should
                  fill after background removal/recentering.
    progress_cb : optional callable(str) for status updates (e.g. to
                  stream into ARIA's chat while this runs).

    Returns
    -------
    Absolute path to the saved mesh file inside ARIA's models dir.
    """
    return images_to_mesh(
        [image_path], output_name=output_name, mc_resolution=mc_resolution,
        bake_texture=bake_texture, foreground_ratio=foreground_ratio,
        progress_cb=progress_cb)


def images_to_mesh(image_paths, output_name: str = None,
                    mc_resolution: int = 256, bake_texture: bool = False,
                    foreground_ratio: float = 0.85,
                    force_fuse: bool = False,
                    progress_cb=None, used_paths_out: list = None,
                    verification_out: dict = None,
                    notes_out: list = None) -> str:
    """Turn 1-3 (or more) photos of the same subject into one textured/
    vertex-colored .obj mesh.

    With a single photo this is identical to `image_to_mesh`. With
    multiple photos showing genuinely different *static* angles of the
    same pose (front + back/side), each photo's triplane is predicted
    independently and the triplanes are averaged before mesh extraction
    — see the module docstring's "MULTI-PHOTO MODE" section for what
    this does and doesn't buy you.

    IMPORTANT — pose consistency: averaging only makes sense when every
    photo shows the *same pose*. If the photos are actually frames from
    a moving sequence (e.g. someone walking), each one encodes a
    different limb arrangement, and averaging their triplanes blends
    incompatible geometry into a shapeless blob. Before fusing, this
    function runs a cheap silhouette-aspect-ratio consistency check
    (`_pose_consistency_check`) across all input photos. If the photos
    look pose-inconsistent, it automatically falls back to reconstructing
    from the single clearest photo instead of averaging garbage — unless
    `force_fuse=True` is passed (use this only when you know for certain
    every photo is the same static pose).

    `used_paths_out`, if given an empty list, will be populated (in
    place) with the photo path(s) actually consumed by the build — pass
    this if your caller needs to report which photo(s) actually went into
    the saved mesh, since that can differ from `image_paths` when the
    pose-inconsistency fallback above kicks in.

    `verification_out`, if given an empty dict, will be populated (in
    place) with the post-extraction sanity-check result from
    `_verify_mesh` (keys: "ok", "notes", "metrics") — pass this if your
    caller should report whether the build actually passed basic sanity
    checks instead of just assuming success because no exception was
    raised. See `_verify_mesh`'s docstring for exactly what is and isn't
    checked.

    Parameters mirror `image_to_mesh`; `image_paths` replaces
    `image_path` with a list of 1+ photo paths.
    """
    def _p(msg):
        if progress_cb:
            try:
                progress_cb(msg)
            except Exception:
                pass
        else:
            print(msg, flush=True)

    image_paths = list(image_paths)
    if not image_paths:
        raise ValueError("images_to_mesh needs at least one image path")
    for p in image_paths:
        if not os.path.isfile(p):
            raise FileNotFoundError(f"No such image: {p}")

    # UV texture baking needs moderngl (a standalone GL context). When it
    # isn't installed/usable, fall back to per-vertex colours — the mesh
    # still carries the photo's colours, it just has no UV atlas. Without
    # this downgrade the whole build died with "No module named 'moderngl'"
    # right at the very end, after minutes of inference.
    if bake_texture:
        try:
            import moderngl  # noqa: F401
        except Exception:
            _p("(No moderngl for UV texture baking — using per-vertex "
               "colours from the photo instead.)")
            bake_texture = False

    _ensure_src_on_path()
    _p("Loading model (first call only, then cached)...")
    model, device = _load_model(progress_cb=progress_cb)

    import rembg
    import torch

    auto_name = not output_name
    if not output_name:
        stem = os.path.splitext(os.path.basename(image_paths[0]))[0]
        suffix = f"_+{len(image_paths) - 1}more" if len(image_paths) > 1 else ""
        output_name = f"photo3d_{stem}{suffix}_{int(time.time())}"

    _p(f"Removing background and centering subject "
       f"({len(image_paths)} photo{'s' if len(image_paths) != 1 else ''})...")
    rembg_session = rembg.new_session()
    preprocessed = [_preprocess_one(p, foreground_ratio, rembg_session)
                    for p in image_paths]
    imgs = [pair[0] for pair in preprocessed]
    bboxes = [pair[1] for pair in preprocessed]

    if len(imgs) > 1 and not force_fuse:
        consistent, spread = _pose_consistency_check(bboxes)
        if not consistent:
            # Pick the photo with the largest foreground silhouette area
            # as the single clearest full-body capture, instead of
            # blending pose-incompatible triplanes into a blob.
            areas = [(x1 - x0) * (y1 - y0) for (x0, y0, x1, y1) in bboxes]
            best_idx = max(range(len(areas)), key=lambda i: areas[i])
            _p(f"⚠ These {len(imgs)} photos don't look like the same "
               f"static pose from different angles (silhouette height "
               f"varies {spread*100:.0f}% across them — looks like "
               f"a different pose or framing). Averaging them would blend "
               f"different poses into a shapeless mesh, so I'm "
               f"reconstructing from the clearest single photo instead: "
               f"{os.path.basename(image_paths[best_idx])}.")
            if notes_out is not None:
                notes_out.append(
                    f"Only {os.path.basename(image_paths[best_idx])} was used: "
                    f"the photos' heights differed {spread*100:.0f}% "
                    f"(limit 12%). If they are the same pose from "
                    f"different angles, tick 'same pose: fuse all'.")
            imgs = [imgs[best_idx]]
            image_paths = [image_paths[best_idx]]
            if auto_name:
                _stem = os.path.splitext(os.path.basename(image_paths[0]))[0]
                output_name = f"photo3d_{_stem}_{int(time.time())}"

    _p("Running TripoSR inference per photo "
       "(this can take a while on CPU)...")
    t0 = time.time()
    with torch.no_grad():
        scene_codes = model(imgs, device=device)  # (N, ...) — one per photo
    _p(f"Inference done in {time.time() - t0:.1f}s.")

    if len(imgs) > 1:
        _p(f"Averaging {len(imgs)} predicted triplanes into one fused "
           f"representation...")
        scene_codes = scene_codes.mean(dim=0, keepdim=True)

    if used_paths_out is not None:
        used_paths_out.extend(image_paths)

    _p("Extracting mesh...")
    out_path, verification = _extract_and_save(
        model, scene_codes, output_name, mc_resolution,
        bake_texture, progress_cb=progress_cb)
    if verification_out is not None:
        verification_out.update(verification)
    return out_path


if __name__ == "__main__":
    # Manual smoke test: python aria_photo3d.py path\to\photo.jpg [photo2.jpg ...]
    if len(sys.argv) < 2:
        print("Usage: py -3 aria_photo3d.py <image_path> [image_path2 ...]")
        sys.exit(1)
    img_args = [a for a in sys.argv[1:] if os.path.isfile(a)]
    if not img_args:
        print("Usage: py -3 aria_photo3d.py <image_path> [image_path2 ...]")
        sys.exit(1)
    try:
        result = images_to_mesh(img_args)
        print("SUCCESS:", result)
    except Exception as e:
        print("FAILED:", e)
        traceback.print_exc()
        sys.exit(1)
