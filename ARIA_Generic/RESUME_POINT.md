# ARIA — Resume Point (checkpoint)

_Saved: Wed 29 Jul 2026, ~18:20. Pick up here._

Guiding rule for all work below: follow **ARIA_SYSTEM_PROMPT.md** coding
principles — understand first, one change at a time, **test for real** (run it,
don't just compile), never claim success without proof.

---

## ▶ NEXT UP (in priority order)

### 1. Finish the vision-model upgrade  (Task #32)
- A background download of **`llama3.2-vision`** (~7.8 GB) was started.
  Progress log: `D:\ARIA\_vpull.log`. It may already be finished.
- On resume:
  1. Confirm it's done: `ollama list` (look for `llama3.2-vision`).
  2. Edit **`aria_agent.py` line 59**: `OLLAMA_VISION_MODEL = "llava:13b"`
     → `"llama3.2-vision"`.
     (Optional: the router in `ARIA_Desktop_v7_GUI3COL.py` also references
     `llava:7b`/`llava:13b` around lines 2450, 2504, 8300 — update if you
     want the "use llava" shortcut to point at the new model.)
  3. Restart ARIA, paste/analyse an image, confirm the description is sharper
     than the old `llava` (which said vague things like "a violin or guitar").
- User already authorised the ~6–8 GB download.

### 2. GPU renderer for the Model Editor  (Task #33 — do WITH user present)
- **Feasibility PROVEN**: moderngl 5.12 opens an offscreen OpenGL 3.3 context
  on the Radeon iGPU and renders (verified via saved PNG, colour std 32.5).
- Plan: build `modules/aria_gl_render.py` — offscreen moderngl mesh renderer
  (MVP camera matching the current software rasterizer, per-vertex colour +
  simple diffuse light + depth test). Verify headlessly by rendering a real
  model to PNG and inspecting it. THEN wire it as an *optional* fast path in
  `aria_skin_patch_3d._render_once`, keeping the software rasterizer as a
  fallback. It's a large, interaction-heavy change — verify live together.

---

## ✔ DONE THIS SESSION (all compiled; most verified live)

- **Multi-material GLB/FBX load grey — FIXED & verified live.** Genesis-8
  characters (e.g. Asian Girl, 24 parts) now bake each part's PBR
  baseColorTexture → per-vertex colour and render in colour (red pants + skin
  visible on screen). Files: `modules/aria_studio.py`
  (`_bake_part_vertex_colors` + multi-material rebuild in `_load_mesh_from_file`),
  `aria_skin_patch_3d.py` (`load_model`/`_finish_load`/`_rebake_colors` now
  carry `vert_colors`). Single-material models unaffected.
- **`.ply` "Couldn't load A" — FIXED.** It's a Gaussian splat; Compare Load
  A/B now detect that and point to the Model Viewer.
- **My Models loader — DONE & verified live.** Dropdown next to Load A/B and
  Open Model, scans Desktop\models etc. (bounded os.walk), found 134 models,
  one-click load confirmed.
- **Ollama speed fix — DONE.** `ARIA_Launch.vbs` `OLLAMA_NUM_THREAD` 8 → 16
  (7950X was running quarter-throttled). Live after restart.
- **TripoSR clay/colour fix + texture-safe cleanup — DONE & verified.**
- **Photo→3D: Depth→Open3D engine + MeshLib/pymeshlab/libigl cleanup +
  photo-reprojection — BUILT.** Note: reprojection is poor on dramatic-lit
  renders; for those, use TripoSR baked texture (colour fix) — or better, load
  the real source model (which is why My Models exists).
- **System integrity checked:** `ARIA_system.py` untouched (unchanged since
  30 May, identical root/modules copies).

## Key facts
- ARIA runs on **system Python 3.11** (`%LOCALAPPDATA%\Programs\Python\
  Python311`), launched by `ARIA_Launch.vbs`. Deps live there.
- Hardware: Ryzen 9 7950X (16c/32t), 63 GB RAM, **AMD Radeon iGPU** (no CUDA;
  OpenGL 3.3 works). torch is CPU-only.
- Vision currently: `llava` (weak). Chat: `llama3.1:8b`. Code: `qwen2.5-coder`.
- Restart pattern: taskkill python/pythonw → `start "" D:\ARIA\ARIA_Launch.vbs`.
  Host compile check: `python -m py_compile <file>`.
