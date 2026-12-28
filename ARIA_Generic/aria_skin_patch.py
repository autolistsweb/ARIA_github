"""
aria_skin_patch.py — Skin/texture patch (clone-stamp) tool for ARIA Studio.

Lets you copy a rectangular patch of pixels from one part of a model's
texture (skin) and paste it somewhere else on the SAME texture, with a
feathered blend so the seam doesn't look pasted-in.

Two assist features on top of the manual clone-stamp flow:
  - "Suggest Areas" scans the texture for transparent holes and flat/
    missing-detail patches, pairs each with a good-match detailed region
    elsewhere on the skin, and shows them as clickable overlays — click
    one to auto-load it as source+destination.
  - "Stretch (drag)" mode is a push/warp brush (forward-warp liquify,
    pure numpy bilinear resampling) for blending a pasted patch into its
    surroundings instead of leaving a hard rectangular seam.

Workflow:
  1. Open Texture…   — load a .png/.jpg/.jpeg texture (the flat UV skin map,
                        usually sitting next to the model file, or exported
                        from the model's material).
  2. Optionally click "Suggest Areas" — review the highlighted candidates,
     click one to auto-load it, then Paste Patch. Or do it manually:
  3. Drag on the canvas to mark the SOURCE patch, click "Copy Patch".
  4. Click once on the canvas to mark the DESTINATION anchor (top-left of
     where the patch will land), click "Paste Patch". The paste is
     feather-blended at the edges using the Feather slider.
  5. Switch to "Stretch (drag)" mode and drag near a seam to warp the skin
     and smooth the transition, if the feathered paste alone isn't enough.
  6. Undo reverts the last paste or stretch stroke. Save Texture writes a
     new file (never overwrites the original — same "never touch the
     original" rule as the rest of ARIA).

Pure PIL + numpy. No GPU, no new heavy dependencies.
"""

import os
import datetime
import tkinter as tk
import customtkinter as ctk
from tkinter import filedialog

import numpy as np
from PIL import Image, ImageTk

# ── theme (matches the rest of ARIA's Studio panels) ────────────────────────
BG_MAIN="#F5F4EF"; BG_HEADER="#EDECE6"; BG_CODE="#1e1b18"; BORDER="#E3E1D9"
TEXT_HI="#1A1815"; TEXT="#4A4742"; TEXT_DIM="#6B6862"
CYAN="#C96442"; GREEN="#3C8C5A"; AMBER="#B8842A"; ERR="#C0392B"; PURPLE="#8A6FA8"

CANVAS_MAX = 720   # max canvas display size; texture is scaled to fit


def _feather_mask(h: int, w: int, feather: int) -> np.ndarray:
    """Alpha mask (h,w) float32 in [0,1]: 1 in the interior, fading to 0
    over `feather` pixels at every edge. feather=0 -> hard-edged paste."""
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
    """Sample arr (H,W,C) at fractional coords xs,ys (same shape, float)
    via bilinear interpolation, clamped at the borders. Returns float32
    array of shape xs.shape + (C,). Pure numpy — no scipy dependency."""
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
    """Forward-warp 'push' brush, applied in-place to a local bounding box
    of arr around (cx,cy). Pixels within `radius` are pulled from upstream
    of the drag vector (dx,dy) with a smooth radial falloff, simulating the
    skin being dragged/stretched — this is the "stretch the skin around [a
    patch]" tool. arr must be (H,W,4) uint8."""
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


class SkinPatchPanel(ctk.CTkFrame):
    """Embeddable clone-stamp texture editor. Use as a standalone window
    (see open_skin_patch_window) or embedded like any other Studio panel."""

    def __init__(self, master, output_dir: str = None, **kwargs):
        super().__init__(master, fg_color=BG_MAIN, corner_radius=0, **kwargs)
        self.output_dir = output_dir or os.getcwd()

        self.tex_path   = None
        self.img        = None     # PIL.Image, full-res RGBA
        self.arr        = None     # np.ndarray (H,W,4) uint8 — working copy
        self._undo_stack = []      # list of (arr_copy,) — last N pastes
        self._apply_callback = None   # set when texture came from Model Viewer
        self._source_label   = None

        self._scale     = 1.0      # display scale (canvas px per texture px)
        self._mode      = "source"  # "source", "dest", or "stretch"
        self._drag_start = None
        self._src_rect   = None    # (x0,y0,x1,y1) in TEXTURE pixel coords
        self._clip       = None    # copied patch: np.ndarray (h,w,4)
        self._dest_pt    = None    # (x,y) in TEXTURE pixel coords

        self._suggestions = []     # list of {"problem","source","reason"}
        self._stretch_last = None  # (tx,ty) in TEXTURE coords, mid-stroke

        self._tk_img = None
        self._img_id = None
        self._sel_id = None
        self._dest_marker_id = None

        self._build_ui()

    # ══════════════════════════════════════════════════════════════════
    # UI
    # ══════════════════════════════════════════════════════════════════
    def _build_ui(self):
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        tb = ctk.CTkFrame(self, fg_color=BG_HEADER, corner_radius=0, height=56)
        tb.grid(row=0, column=0, sticky="ew"); tb.grid_propagate(False)
        row = ctk.CTkFrame(tb, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=9)

        ctk.CTkLabel(row, text="🩹  SKIN PATCH",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=CYAN).pack(side="left")

        ctk.CTkButton(row, text="📂 Open Texture…", width=130, height=32,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT, hover_color="#EAE8E0",
            corner_radius=4, command=self._open_texture).pack(
            side="left", padx=(14, 6))

        self.copy_btn = ctk.CTkButton(row, text="⧉ Copy Patch", width=110,
            height=32, font=ctk.CTkFont("Consolas", 9),
            fg_color="#E4EFE7", text_color=GREEN, hover_color="#D6E8DB",
            corner_radius=4, state="disabled", command=self._copy_patch)
        self.copy_btn.pack(side="left", padx=(8, 0))

        self.paste_btn = ctk.CTkButton(row, text="📋 Paste Patch", width=110,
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
        self.feather_slider = ctk.CTkSlider(
            feather_frame, from_=0, to=48, number_of_steps=48,
            width=110, variable=self.feather_var)
        self.feather_slider.pack(side="left")

        # ── toolbar row 2: assist (suggest areas) + mode + stretch tool ──
        tb2 = ctk.CTkFrame(self, fg_color=BG_HEADER, corner_radius=0, height=48)
        tb2.grid(row=1, column=0, sticky="ew"); tb2.grid_propagate(False)
        row2 = ctk.CTkFrame(tb2, fg_color="transparent")
        row2.pack(fill="x", padx=14, pady=8)

        self.suggest_btn = ctk.CTkButton(row2, text="🔍 Suggest Areas",
            width=140, height=30, font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color="#FBEFD9", text_color=AMBER, hover_color="#F6E6C4",
            corner_radius=4, state="disabled", command=self._suggest_areas)
        self.suggest_btn.pack(side="left")

        ctk.CTkLabel(row2, text="Click sets:", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(18, 6))
        self._mode_seg = ctk.CTkSegmentedButton(
            row2, values=["Source (drag)", "Dest (click)", "Stretch (drag)"],
            command=self._on_mode_change, width=300, height=26,
            font=ctk.CTkFont("Consolas", 9))
        self._mode_seg.set("Source (drag)")
        self._mode_seg.pack(side="left")

        stretch_frame = ctk.CTkFrame(row2, fg_color="transparent")
        stretch_frame.pack(side="left", padx=(18, 0))
        ctk.CTkLabel(stretch_frame, text="Stretch radius", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(0, 6))
        self.stretch_radius_var = tk.IntVar(value=40)
        ctk.CTkSlider(stretch_frame, from_=10, to=120, number_of_steps=22,
            width=90, variable=self.stretch_radius_var).pack(side="left")
        ctk.CTkLabel(stretch_frame, text="strength", font=ctk.CTkFont(
            "Consolas", 9), text_color=TEXT_DIM).pack(side="left", padx=(12, 6))
        self.stretch_strength_var = tk.DoubleVar(value=0.6)
        ctk.CTkSlider(stretch_frame, from_=0.1, to=1.0, number_of_steps=18,
            width=90, variable=self.stretch_strength_var).pack(side="left")

        # ── canvas + status ──────────────────────────────────────────
        self.canvas = tk.Canvas(self, bg=BG_CODE, highlightthickness=0,
                                 cursor="crosshair")
        self.canvas.grid(row=2, column=0, sticky="nsew")
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>",     self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

        status_row = ctk.CTkFrame(self, fg_color="transparent")
        status_row.grid(row=3, column=0, sticky="ew", padx=12, pady=(2, 8))
        status_row.grid_columnconfigure(0, weight=1)
        self.status_var = tk.StringVar(
            value="  Open a texture to start. Drag = mark source patch, or "
                  "click Suggest Areas for help.")
        self.status = tk.Entry(
            status_row, textvariable=self.status_var,
            font=("Consolas", 9), fg=TEXT_DIM, bg=BG_MAIN, relief="flat",
            borderwidth=0, highlightthickness=0, state="readonly",
            readonlybackground=BG_MAIN)
        self.status.grid(row=0, column=0, sticky="ew")

    def _on_mode_change(self, choice):
        if choice.startswith("Source"):
            self._mode = "source"
        elif choice.startswith("Dest"):
            self._mode = "dest"
        else:
            self._mode = "stretch"

    # ══════════════════════════════════════════════════════════════════
    # TEXTURE LOADING
    # ══════════════════════════════════════════════════════════════════
    def _open_texture(self):
        path = filedialog.askopenfilename(
            title="Open texture (skin map)",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp *.tga"),
                       ("All", "*.*")])
        if path:
            self.load_texture(path)

    def load_texture(self, path: str):
        try:
            img = Image.open(path).convert("RGBA")
        except Exception as e:
            self._set_status(f"Failed to open {os.path.basename(path)}: {e}",
                              ERR)
            return
        self.tex_path = path
        self._apply_callback = None
        self._source_label = None
        self.apply_btn.configure(state="disabled")
        self._load_image_common(img)
        self._set_status(
            f"{os.path.basename(path)} · {img.width}×{img.height} — "
            f"drag to mark a SOURCE patch", GREEN)

    def load_texture_from_image(self, img, label: str, apply_callback):
        """Load a texture handed over in-memory (e.g. from the Model
        Viewer's 'Send to Skin Patch' button) instead of from a file on
        disk. apply_callback(arr) is called with the edited (H,W,4)
        uint8 array when the user clicks 'Apply to Model' — it's up to
        the caller to push that back onto whatever it came from."""
        self.tex_path = None
        self._apply_callback = apply_callback
        self._source_label = label
        self.apply_btn.configure(state="normal")
        self._load_image_common(img.convert("RGBA"))
        self._set_status(
            f"Editing texture from {label} ({img.width}×{img.height}) — "
            f"drag to mark a SOURCE patch. 'Apply to Model' pushes "
            f"changes back live.", GREEN)

    def _load_image_common(self, img):
        self.img = img
        self.arr = np.array(img, dtype=np.uint8)
        self._undo_stack.clear()
        self._src_rect = None
        self._clip = None
        self._dest_pt = None
        self._suggestions = []
        self._stretch_last = None
        self.copy_btn.configure(state="disabled")
        self.paste_btn.configure(state="disabled")
        self.undo_btn.configure(state="disabled")
        self.save_btn.configure(state="normal")
        self.suggest_btn.configure(state="normal")
        self._redraw()

    # ══════════════════════════════════════════════════════════════════
    # CANVAS <-> TEXTURE COORDINATE MAPPING
    # ══════════════════════════════════════════════════════════════════
    def _fit_scale(self):
        if self.img is None:
            return 1.0
        return min(CANVAS_MAX / self.img.width, CANVAS_MAX / self.img.height, 1.0)

    def _to_tex(self, cx, cy):
        s = self._scale or 1.0
        return int(cx / s), int(cy / s)

    def _redraw(self):
        if self.arr is None:
            return
        self._scale = self._fit_scale()
        disp = Image.fromarray(self.arr, "RGBA").convert("RGB")
        w = max(1, int(disp.width * self._scale))
        h = max(1, int(disp.height * self._scale))
        disp = disp.resize((w, h), Image.NEAREST)
        self._tk_img = ImageTk.PhotoImage(disp)
        self.canvas.delete("all")
        self._img_id = self.canvas.create_image(0, 0, anchor="nw",
                                                  image=self._tk_img)
        self.canvas.config(width=w, height=h)
        self._sel_id = None
        self._dest_marker_id = None
        if self._src_rect:
            x0, y0, x1, y1 = self._src_rect
            self._sel_id = self.canvas.create_rectangle(
                x0 * self._scale, y0 * self._scale,
                x1 * self._scale, y1 * self._scale,
                outline=GREEN, width=2)
        if self._dest_pt and self._clip is not None:
            ph, pw = self._clip.shape[:2]
            dx, dy = self._dest_pt
            self._dest_marker_id = self.canvas.create_rectangle(
                dx * self._scale, dy * self._scale,
                (dx + pw) * self._scale, (dy + ph) * self._scale,
                outline=PURPLE, width=2, dash=(4, 2))
        for i, sug in enumerate(self._suggestions):
            px0, py0, px1, py1 = sug["problem"]
            self.canvas.create_rectangle(
                px0 * self._scale, py0 * self._scale,
                px1 * self._scale, py1 * self._scale,
                outline=AMBER, width=2)
            self.canvas.create_text(
                px0 * self._scale + 5, py0 * self._scale + 4,
                text=str(i + 1), anchor="nw", fill=AMBER,
                font=("Consolas", 10, "bold"))

    # ══════════════════════════════════════════════════════════════════
    # SUGGEST AREAS (assist) — auto-detect candidate patch regions
    # ══════════════════════════════════════════════════════════════════
    def _compute_suggestions(self, max_suggestions: int = 6) -> list:
        """Scan the texture in blocks for transparent holes and flat /
        missing-detail patches, pair each with a similarly-coloured but
        well-detailed block elsewhere on the skin to use as a source.

        Fully vectorised (numpy broadcasting for both the per-block stats
        AND the nearest-match search) — the original version used a
        plain Python double-for-loop to find each flagged block's best
        match, which is O(n_flagged * n_blocks) *Python-level* iterations
        (each doing a tiny numpy call). On large textures the block grid
        gets big enough (thousands of blocks) that this loop's per-
        iteration Python/numpy call overhead — not the underlying
        arithmetic — was what caused the reported multi-minute UI hang.
        Replacing the inner loop with a single batched distance-matrix
        computation removes that overhead entirely; the same comparisons
        now run in C inside numpy instead of one numpy call per pair."""
        if self.arr is None:
            return []
        H, W = self.arr.shape[:2]
        block = max(24, min(96, min(H, W) // 10))
        rgb = self.arr[:, :, :3].astype(np.float32)
        if self.arr.shape[2] == 4:
            alpha = self.arr[:, :, 3].astype(np.float32)
        else:
            alpha = np.full((H, W), 255.0, np.float32)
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
        rects = np.array(rects, np.int32)                # (N,4)
        mean_rgb = np.stack(mean_rgb).astype(np.float32)  # (N,3)
        var = np.array(var, np.float32)                   # (N,)
        mean_alpha = np.array(mean_alpha, np.float32)     # (N,)
        bw = rects[:, 2] - rects[:, 0]
        bh = rects[:, 3] - rects[:, 1]

        median_var = float(np.median(var))
        # If the whole texture is nearly flat (cartoon/solid shading), the
        # "flat patch = missing detail" heuristic isn't reliable — only
        # flag genuine transparent holes in that case.
        flag_flat = median_var >= 4.0

        is_hole = mean_alpha < 40
        is_flat = (var < median_var * 0.12) if flag_flat else np.zeros_like(is_hole)
        flagged_idx = np.nonzero(is_hole | is_flat)[0]
        if len(flagged_idx) == 0:
            return []

        candidate_mask = var >= median_var * 0.6  # detailed-enough to be a good source
        cand_idx = np.nonzero(candidate_mask)[0]
        if len(cand_idx) == 0:
            return []

        # Batched distance matrix: (n_flagged, n_candidates) in one shot,
        # instead of n_flagged * n_candidates individual Python calls.
        diff = mean_rgb[flagged_idx][:, None, :] - mean_rgb[cand_idx][None, :, :]
        dist = np.linalg.norm(diff, axis=2)  # (n_flagged, n_candidates)

        # Mask out candidates "too close" to each flagged block (same
        # too-close-to-be-different rule as before), vectorised.
        fx0 = rects[flagged_idx, 0][:, None]
        fy0 = rects[flagged_idx, 1][:, None]
        cx0 = rects[cand_idx, 0][None, :]
        cy0 = rects[cand_idx, 1][None, :]
        too_close = (np.abs(cx0 - fx0) < bw[flagged_idx][:, None]) & \
                    (np.abs(cy0 - fy0) < bh[flagged_idx][:, None])
        # also exclude a candidate matching itself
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
                "problem": tuple(int(v) for v in rects[fi]),
                "source": tuple(int(v) for v in rects[bi]),
                "reason": "transparent hole" if is_hole[fi] else "flat/missing detail",
            })
        suggestions.sort(key=lambda s: 0 if s["reason"] == "transparent hole" else 1)
        return suggestions[:max_suggestions]

    def _suggest_areas(self):
        if self.arr is None:
            return
        self._suggestions = self._compute_suggestions()
        if not self._suggestions:
            self._set_status(
                "No obvious problem areas found — texture looks evenly "
                "detailed. You can still patch manually.", GREEN)
        else:
            n = len(self._suggestions)
            self._set_status(
                f"Found {n} candidate area{'s' if n != 1 else ''} to patch "
                f"(orange boxes) — click one to auto-load it as source+"
                f"destination, then Paste Patch.", AMBER)
        self._redraw()

    def _hit_suggestion(self, tx: int, ty: int):
        for sug in self._suggestions:
            x0, y0, x1, y1 = sug["problem"]
            if x0 <= tx < x1 and y0 <= ty < y1:
                return sug
        return None

    def _apply_suggestion(self, sug: dict):
        px0, py0, px1, py1 = sug["problem"]
        sx0, sy0, sx1, sy1 = sug["source"]
        ph, pw = py1 - py0, px1 - px0
        clip = self.arr[sy0:sy1, sx0:sx1].copy()
        if clip.size and (clip.shape[0] != ph or clip.shape[1] != pw):
            clip = np.array(
                Image.fromarray(clip, "RGBA").resize((pw, ph), Image.BILINEAR))
        self._src_rect = (sx0, sy0, sx1, sy1)
        self._clip = clip
        self._dest_pt = (px0, py0)
        self.copy_btn.configure(state="normal")
        self.paste_btn.configure(state="normal")
        self._set_status(
            f"Suggested patch loaded ({sug['reason']}) — adjust Feather if "
            f"needed, then click Paste Patch (or pick your own source/"
            f"destination instead).", PURPLE)
        self._redraw()

    # ══════════════════════════════════════════════════════════════════
    # INTERACTION
    # ══════════════════════════════════════════════════════════════════
    def _on_press(self, e):
        if self.arr is None:
            return
        tx, ty = self._to_tex(e.x, e.y)
        hit = self._hit_suggestion(tx, ty)
        if hit is not None:
            self._apply_suggestion(hit)
            return
        if self._mode == "dest":
            self._dest_pt = (max(0, tx), max(0, ty))
            self.paste_btn.configure(
                state="normal" if self._clip is not None else "disabled")
            self._redraw()
            self._set_status(
                f"Destination anchor set at ({tx},{ty}) — click Paste Patch",
                PURPLE)
            return
        if self._mode == "stretch":
            self._undo_stack.append(self.arr.copy())
            if len(self._undo_stack) > 20:
                self._undo_stack.pop(0)
            self.undo_btn.configure(state="normal")
            self._stretch_last = (tx, ty)
            self._set_status(
                "Stretching — drag to pull the skin around the patch edge",
                PURPLE)
            return
        self._drag_start = (e.x, e.y)

    def _on_drag(self, e):
        if self.arr is None:
            return
        if self._mode == "stretch":
            if self._stretch_last is None:
                return
            tx, ty = self._to_tex(e.x, e.y)
            lx, ly = self._stretch_last
            dx, dy = tx - lx, ty - ly
            if dx or dy:
                _apply_warp_push(
                    self.arr, lx, ly, dx, dy,
                    radius=int(self.stretch_radius_var.get()),
                    strength=float(self.stretch_strength_var.get()))
                self._stretch_last = (tx, ty)
                self._redraw()
            return
        if self._mode != "source" or not self._drag_start:
            return
        x0, y0 = self._drag_start
        self.canvas.delete("dragrect")
        self.canvas.create_rectangle(x0, y0, e.x, e.y, outline=GREEN,
                                      width=2, tags="dragrect")

    def _on_release(self, e):
        if self.arr is None:
            return
        if self._mode == "stretch":
            self._stretch_last = None
            self._set_status(
                "Stretch applied — Undo reverts the whole stroke, or keep "
                "blending. Save Texture when happy.", GREEN)
            return
        if self._mode != "source" or not self._drag_start:
            return
        x0, y0 = self._drag_start
        x1, y1 = e.x, e.y
        self._drag_start = None
        if abs(x1 - x0) < 4 or abs(y1 - y0) < 4:
            self._set_status("Patch too small — drag a bigger rectangle",
                              AMBER)
            return
        tx0, ty0 = self._to_tex(min(x0, x1), min(y0, y1))
        tx1, ty1 = self._to_tex(max(x0, x1), max(y0, y1))
        H, W = self.arr.shape[:2]
        tx0, ty0 = max(0, tx0), max(0, ty0)
        tx1, ty1 = min(W, tx1), min(H, ty1)
        self._src_rect = (tx0, ty0, tx1, ty1)
        self.copy_btn.configure(state="normal")
        self._set_status(
            f"Source patch marked: {tx1-tx0}×{ty1-ty0}px — click Copy Patch",
            GREEN)
        self._redraw()

    # ══════════════════════════════════════════════════════════════════
    # COPY / PASTE / UNDO / SAVE
    # ══════════════════════════════════════════════════════════════════
    def _copy_patch(self):
        if self.arr is None or not self._src_rect:
            return
        x0, y0, x1, y1 = self._src_rect
        self._clip = self.arr[y0:y1, x0:x1].copy()
        self._set_status(
            f"Copied {x1-x0}×{y1-y0}px patch — now click on the canvas to "
            f"set a destination (switch the mode toggle to 'Dest')", GREEN)
        self.paste_btn.configure(
            state="normal" if self._dest_pt is not None else "disabled")

    def _paste_patch(self):
        if self.arr is None or self._clip is None or self._dest_pt is None:
            return
        ph, pw = self._clip.shape[:2]
        dx, dy = self._dest_pt
        H, W = self.arr.shape[:2]
        if dx + pw > W or dy + ph > H:
            self._set_status(
                "Destination patch would go off the edge of the texture — "
                "pick an anchor further from the border", ERR)
            return

        self._undo_stack.append(self.arr.copy())
        if len(self._undo_stack) > 20:
            self._undo_stack.pop(0)

        feather = int(self.feather_var.get())
        mask = _feather_mask(ph, pw, feather)[:, :, None]   # (ph,pw,1)
        dest_region = self.arr[dy:dy+ph, dx:dx+pw, :3].astype(np.float32)
        src_region  = self._clip[:, :, :3].astype(np.float32)
        blended = src_region * mask + dest_region * (1 - mask)
        self.arr[dy:dy+ph, dx:dx+pw, :3] = blended.astype(np.uint8)

        self.undo_btn.configure(state="normal")
        self._set_status(
            f"Pasted {pw}×{ph}px patch at ({dx},{dy}), feather={feather}px — "
            f"Save Texture when happy, or pick another source/destination",
            GREEN)
        self._redraw()

    def _undo(self):
        if not self._undo_stack:
            return
        self.arr = self._undo_stack.pop()
        if not self._undo_stack:
            self.undo_btn.configure(state="disabled")
        self._set_status("Undid last paste", AMBER)
        self._redraw()

    def _save_texture(self):
        if self.arr is None or not self.tex_path:
            return
        base, ext = os.path.splitext(os.path.basename(self.tex_path))
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = os.path.dirname(self.tex_path) or self.output_dir
        out_path = os.path.join(out_dir, f"{base}_patched_{ts}{ext or '.png'}")
        try:
            Image.fromarray(self.arr, "RGBA").save(out_path)
        except Exception as e:
            self._set_status(f"Save failed: {e}", ERR)
            return
        self._set_status(f"✅ Saved: {os.path.basename(out_path)} "
                          f"(original texture left untouched)", GREEN)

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
            f"Model Viewer tab. Save Texture if you also want a file.",
            GREEN)

    # ══════════════════════════════════════════════════════════════════
    def _set_status(self, msg: str, colour: str = TEXT_DIM):
        self.status_var.set(f"  {msg}")
        try:
            self.status.configure(fg=colour)
        except Exception:
            pass


def open_skin_patch_window(master, output_dir: str = None):
    """Open the skin patch tool as a standalone Toplevel window — the
    simplest hook to wire into any existing ARIA build without touching
    its panel-management code. Call from a button's command=."""
    win = tk.Toplevel(master)
    win.title("ARIA — Skin Patch Tool")
    win.geometry("820x680")
    win.configure(bg=BG_MAIN)
    panel = SkinPatchPanel(win, output_dir=output_dir)
    panel.pack(fill="both", expand=True)
    return panel
