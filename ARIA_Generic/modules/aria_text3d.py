"""aria_text3d.py - Text -> 3D model for ARIA.

    text prompt --(Stable Diffusion Turbo)--> clean full-body image
                --(TripoSR via aria_photo3d)--> textured 3D mesh (.obj)

HONEST SCOPE
------------
This chains two existing, local models; it is not a native text-to-3D model.
The picture is generated in a TripoSR-friendly way (one subject, full body,
neutral standing pose, plain background), which gives far better meshes than
an arbitrary photo, but the back and sides are still TripoSR's guess from a
single view. Expect a decent rough figure/object, not a production asset.

The image model downloads once from Hugging Face on first use (sd-turbo about
2 GB, sdxl-turbo about 7 GB), then runs offline. Runs on CPU (slow: minutes)
or CUDA (seconds).

PUBLIC API
----------
  is_available() -> bool
  build_prompt(text, wrap=True) -> str
  generate_image(text, seed=None, wrap=True, progress_cb=None) -> str
      Returns the path of the saved .png (in ARIA's models dir).
  text_to_mesh(text, seed=None, wrap=True, progress_cb=None,
               used_image_out=None) -> str
      Generates the image, then runs aria_photo3d.images_to_mesh on it.
"""
import os
import re
import time
import random

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
MODELS_OUT_DIR = os.path.join(_THIS_DIR, "assets", "models")

_PIPE = None
_PIPE_ID = None


def is_available() -> bool:
    """Libraries for the image step are importable. (Weights download on
    first real use, so they are not required here.)"""
    try:
        import importlib.util as u
        return all(u.find_spec(m) is not None
                   for m in ("torch", "diffusers", "transformers", "PIL"))
    except Exception:
        return False


def build_prompt(text: str, wrap: bool = True) -> str:
    text = (text or "").strip()
    if not wrap:
        return text
    return (f"full body 3D character render of {text}, standing straight in "
            f"a neutral A-pose, front view, entire body visible from head to "
            f"feet, arms slightly away from the body, plain solid light grey "
            f"background, soft even studio lighting, single subject, "
            f"highly detailed")


def _p(cb, m):
    if cb:
        try:
            cb(m)
            return
        except Exception:
            pass
    print(m, flush=True)


def _model_order():
    """sdxl-turbo only when there is a CUDA card with >= 8 GB; otherwise the
    much smaller sd-turbo first (CPU / small GPUs)."""
    import torch
    big = False
    try:
        if torch.cuda.is_available():
            big = torch.cuda.get_device_properties(0).total_memory >= 8 * 1024 ** 3
    except Exception:
        pass
    ids = ["stabilityai/sdxl-turbo", "stabilityai/sd-turbo"]
    return ids if big else ids[::-1]


def _load_pipe(progress_cb=None):
    global _PIPE, _PIPE_ID
    if _PIPE is not None:
        return _PIPE
    import torch
    from diffusers import AutoPipelineForText2Image
    cuda = torch.cuda.is_available()
    last = None
    for mid in _model_order():
        try:
            _p(progress_cb, f"Loading image model {mid} (first run "
                            f"downloads it once)...")
            kw = {"torch_dtype": torch.float16, "variant": "fp16"} if cuda \
                else {"torch_dtype": torch.float32}
            try:
                pipe = AutoPipelineForText2Image.from_pretrained(mid, **kw)
            except Exception:
                kw.pop("variant", None)         # some repos lack fp16 files
                pipe = AutoPipelineForText2Image.from_pretrained(mid, **kw)
            if cuda:
                try:
                    pipe = pipe.to("cuda")
                except Exception:
                    pipe.enable_model_cpu_offload()   # low-VRAM fallback
            try:
                pipe.set_progress_bar_config(disable=True)
            except Exception:
                pass
            _PIPE, _PIPE_ID = pipe, mid
            _p(progress_cb, f"Image model ready: {mid}")
            return pipe
        except Exception as e:
            last = e
            _p(progress_cb, f"  ({mid} unavailable: {e})")
    raise RuntimeError(f"Could not load an image model. Last error: {last}")


def generate_image(text, seed=None, wrap=True, progress_cb=None) -> str:
    if not (text or "").strip():
        raise ValueError("Type a description first.")
    import torch
    os.makedirs(MODELS_OUT_DIR, exist_ok=True)
    pipe = _load_pipe(progress_cb)
    prompt = build_prompt(text, wrap)
    if seed is None:
        seed = random.randint(0, 2 ** 31 - 1)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    gen = torch.Generator(device=dev).manual_seed(int(seed))
    _p(progress_cb, f"Generating image from your text (seed {seed})"
                    + ("; on CPU this can take a few minutes..."
                       if dev == "cpu" else "..."))
    # Turbo models are distilled for 1-4 steps with guidance disabled.
    img = pipe(prompt=prompt, num_inference_steps=4, guidance_scale=0.0,
               width=512, height=512, generator=gen).images[0]
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:32] or "text"
    out = os.path.join(MODELS_OUT_DIR, f"text3d_{slug}_{int(time.time())}.png")
    img.save(out)
    _p(progress_cb, f"Image saved -> {out}")
    return out


def text_to_mesh(text, seed=None, wrap=True, progress_cb=None,
                 used_image_out=None) -> str:
    import aria_photo3d
    img = generate_image(text, seed=seed, wrap=wrap, progress_cb=progress_cb)
    if used_image_out is not None:
        used_image_out.append(img)
    return aria_photo3d.images_to_mesh([img], bake_texture=True,
                                       progress_cb=progress_cb)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print('Usage: py -3 aria_text3d.py "a medieval knight in armour"')
        sys.exit(1)
    try:
        print("SUCCESS:", text_to_mesh(" ".join(sys.argv[1:])))
    except Exception as e:
        import traceback
        print("FAILED:", e)
        traceback.print_exc()
        sys.exit(1)
