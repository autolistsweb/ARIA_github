"""
ARIA Model Viewer
=================
Live interactive 3-D model viewer for ARIA's Studio tab.

  • Left-drag   — grab and rotate the model (it turns the way you drag,
                  not an orbiting camera)
  • Scroll      — zoom
  • Right-drag  — pan
  • Dropdown    — pick any model in the assets/models folder
  • 🎬 Send to Video — renders a 360° orbit of the current model to MP4
                       in studio_output (appears in the video library)

Rendering goes through aria_studio's numpy rasteriser v2 (Gouraud shading,
texture-baked vertex colors) — fully local, no GPU, no new dependencies.
"""

import os
import json
import math
import threading
import datetime
import tkinter as tk
import customtkinter as ctk
from tkinter import filedialog

import numpy as np
from PIL import Image, ImageTk

from aria_studio import (_numpy_render_frame, _numpy_render_splats,
                          _load_mesh_from_file, _humanoid_mesh_posed,
                          _extract_uv_texture)
from aria_motion import build_auto_rig


def _sample_texture_at_uv(tex_arr: np.ndarray, uv: np.ndarray) -> np.ndarray:
    """Nearest-neighbor sample an (H,W,4) uint8 texture at each UV coord
    in (N,2) — uv in the standard 0..1 range, (0,0) at the bottom-left
    (OBJ/glTF convention). Returns (N,3) float colors, 0..255."""
    H, W = tex_arr.shape[:2]
    u = np.clip(uv[:, 0], 0.0, 1.0)
    v = np.clip(uv[:, 1], 0.0, 1.0)
    px = np.clip((u * (W - 1)).astype(np.int32), 0, W - 1)
    py = np.clip(((1.0 - v) * (H - 1)).astype(np.int32), 0, H - 1)
    return tex_arr[py, px, :3].astype(np.float32)

# ── theme ─────────────────────────────────────────────────────────────────────
BG_MAIN="#F5F4EF"; BG_HEADER="#EDECE6"; BG_CODE="#1e1b18"; BORDER="#E3E1D9"
TEXT_HI="#1A1815"; TEXT="#4A4742"; TEXT_DIM="#6B6862"
CYAN="#C96442"; GREEN="#3C8C5A"; AMBER="#B8842A"; ERR="#C0392B"; PURPLE="#8A6FA8"
BONE_COL="#5EC8E0"; JOINT_COL="#F2A33A"; JOINT_DRAG_COL="#F25A3A"
# Rotation-gizmo arrows (the "which way can I rotate this" hand-holds that
# ring the model). Idle / hovered / actively-grabbed each get their own
# color so the affordance is obvious before, during, and while dragging.
GIZMO_COL="#8A8F98"; GIZMO_HOVER_COL="#5EC8E0"; GIZMO_DRAG_COL="#F2A33A"

VIEW_W, VIEW_H = 760, 560          # internal render resolution
SKEL_BG = (9, 12, 16)              # must match the bg_rgb used for the render


# ══════════════════════════════════════════════════════════════════════════════
# Camera projection — mirrors aria_studio._numpy_render_frame's camera model
# exactly, so skeleton joints land on the same pixels as the rendered mesh.
# ══════════════════════════════════════════════════════════════════════════════
def _ry_mat(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], np.float32)

def _rx_mat(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], np.float32)

def _camera_matrix(angle_y, angle_x):
    return _ry_mat(angle_y) @ _rx_mat(angle_x)

def _project_world(pts, R, zoom, pan, W=VIEW_W, H=VIEW_H):
    """pts: (N,3) world-space points → (px, py, vz) in internal render-
    space pixels + camera-space depth (vz), using the identical formula
    aria_studio uses to rasterise the mesh/splats."""
    pts = np.atleast_2d(np.asarray(pts, np.float32))
    v = pts @ R.T
    v = v.copy()
    v[:, 0] += pan[0]
    v[:, 1] += pan[1]
    v[:, 2] += 3.2 / max(zoom, 0.05)
    fov = H / 1.4
    safe_z = np.where(np.abs(v[:, 2]) < 0.05, 0.05, v[:, 2])
    px = (v[:, 0] / safe_z) * fov + W / 2
    py = (-v[:, 1] / safe_z) * fov + H / 2
    return px, py, v[:, 2]


class ModelViewerPanel(ctk.CTkFrame):
    """Interactive 3-D viewer. Embed anywhere with .pack/.grid."""

    def __init__(self, master, models_dir: str, output_dir: str,
                 on_video_done=None, on_send_to_skin_patch=None, **kwargs):
        super().__init__(master, fg_color=BG_MAIN, corner_radius=0, **kwargs)
        self.models_dir    = models_dir
        self.output_dir    = output_dir
        self.on_video_done = on_video_done      # callback(path) after MP4 render
        self.on_send_to_skin_patch = on_send_to_skin_patch  # callback(image, label)

        # mesh state
        self.verts = self.faces = self.colors = None
        self.alpha = None   # per-vertex 0..1 alpha (hair/cutout cards), or None
        self.model_name = "(none)"
        self.model_path = None        # full path, needed for sidecar saves
        self.outfit_path = None       # last garment fitted via "Add Outfit"
        self.tex_image  = None        # PIL.Image (RGBA) — raw UV texture, if any
        self.tex_uv     = None        # (N,2) float array aligned with self.verts

        # skeleton-overlay editor state (heuristic auto-rig only — FBX
        # models with a real embedded skeleton are out of scope here)
        self.skeleton_on   = False
        self._autorig      = None
        self._joint_screen = {}       # name -> (canvas_x, canvas_y)
        self._joint_vz     = {}       # name -> camera-space depth (cached)
        self._drag_joint   = None
        self._drag_vz      = 0.0
        self._drag_moved   = False
        self._last_scale   = 1.0
        self._last_w = self._last_h  = 1

        # gaussian-splat state (set when a .ply is a splat cloud, not a mesh)
        self.is_splat    = False
        self.splat_extra = None      # dict: color, opacity, scale, rot

        # camera state
        self.rot_y, self.rot_x = 0.5, 0.15
        self.zoom              = 1.0
        self.pan_x, self.pan_y = 0.0, 0.0

        # animation state
        self.anim_model   = None      # aria_anim.AnimatedModel when FBX loaded
        self._anim_frame  = 0
        self._anim_playing = False

        # interaction state
        self._drag_btn   = 0
        self._last_xy    = (0, 0)
        self._render_pending = False
        self._rendering      = False
        self._video_busy     = False

        # rotation-gizmo overlay state — the four arrow handles ringing the
        # model that show (and constrain) which way it can be rotated.
        # _gizmo_anchors is rebuilt every render from the current canvas
        # size: {"left"/"right"/"up"/"down": (x, y)}. _gizmo_hover is the
        # arrow currently under the mouse (None when not hovering one);
        # _gizmo_drag is the arrow currently grabbed (None otherwise).
        self._gizmo_anchors = {}
        self._gizmo_hover   = None
        self._gizmo_drag    = None

        self._build_ui()
        self._refresh_model_list()
        self._load_procedural()        # something on screen immediately
        self._start_gizmo_pulse()      # begin the idle-arrow fade animation

    # ══════════════════════════════════════════════════════════════════════════
    # UI
    # ══════════════════════════════════════════════════════════════════════════
    def _build_ui(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # ── toolbar ──────────────────────────────────────────────────────────
        # Kept as thin as the buttons allow — every pixel here is a pixel the
        # 3D canvas below doesn't get. User explicitly asked for the canvas
        # to dominate the panel rather than the chrome around it.
        tb = ctk.CTkFrame(self, fg_color=BG_HEADER, corner_radius=0, height=38)
        tb.grid(row=0, column=0, sticky="ew"); tb.grid_propagate(False)
        row = ctk.CTkFrame(tb, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=3)

        ctk.CTkLabel(row, text="🧊  MODEL VIEWER",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=CYAN).pack(side="left")

        self._model_var = ctk.StringVar(value="(procedural humanoid)")
        self.model_menu = ctk.CTkOptionMenu(row,
            variable=self._model_var, values=["(procedural humanoid)"],
            width=240, height=32, font=ctk.CTkFont("Consolas", 10),
            fg_color=BORDER, button_color="#EAE8E0",
            text_color=TEXT_HI, dropdown_fg_color=BG_HEADER,
            command=self._on_model_pick)
        self.model_menu.pack(side="left", padx=(14, 6))

        ctk.CTkButton(row, text="⟳", width=32, height=32,
            font=ctk.CTkFont("Consolas", 13),
            fg_color="transparent", text_color=TEXT_DIM,
            hover_color=BORDER, corner_radius=4,
            command=self._refresh_model_list).pack(side="left", padx=(0, 6))

        ctk.CTkButton(row, text="＋ Open file…", width=104, height=32,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT,
            hover_color="#EAE8E0", corner_radius=4,
            command=self._open_external).pack(side="left")

        self.play_btn = ctk.CTkButton(row, text="▶ Play",
            width=70, height=32,
            font=ctk.CTkFont("Consolas", 10),
            fg_color="#E4EFE7", text_color=GREEN,
            hover_color="#D6E8DB", corner_radius=4,
            state="disabled", command=self._toggle_play)
        self.play_btn.pack(side="left", padx=(8, 0))

        self.skeleton_btn = ctk.CTkButton(row, text="🦴 Skeleton",
            width=92, height=32,
            font=ctk.CTkFont("Consolas", 10),
            fg_color=BORDER, text_color=TEXT,
            hover_color="#EAE8E0", corner_radius=4,
            state="disabled", command=self._toggle_skeleton)
        self.skeleton_btn.pack(side="left", padx=(8, 0))

        self.reset_rig_btn = ctk.CTkButton(row, text="↺ Reset rig",
            width=88, height=32,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT_DIM,
            hover_color="#EAE8E0", corner_radius=4,
            state="disabled", command=self._reset_rig)
        self.reset_rig_btn.pack(side="left", padx=(4, 0))

        # Explicit save action — joint drags already auto-save on release,
        # but that's a quiet status-bar flash that's easy to miss while
        # working through several corrections. This button lets the user
        # force a save on demand and get an unambiguous confirmation,
        # rather than wondering whether their edits ever persisted.
        self.save_rig_btn = ctk.CTkButton(row, text="💾 Save rig",
            width=88, height=32,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT_DIM,
            hover_color="#EAE8E0", corner_radius=4,
            state="disabled", command=self._save_rig)
        self.save_rig_btn.pack(side="left", padx=(4, 0))

        self.outfit_btn = ctk.CTkButton(row, text="👗 Add Outfit…",
            width=104, height=32,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT,
            hover_color="#EAE8E0", corner_radius=4,
            state="disabled", command=self._add_outfit)
        self.outfit_btn.pack(side="left", padx=(8, 0))

        self.skin_patch_btn = ctk.CTkButton(row, text="🩹 Send to Skin Patch",
            width=150, height=32,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT,
            hover_color="#EAE8E0", corner_radius=4,
            state="disabled", command=self._send_to_skin_patch)
        self.skin_patch_btn.pack(side="right", padx=(4, 0))

        self.video_btn = ctk.CTkButton(row, text="🎬  Send to Video",
            width=140, height=32,
            font=ctk.CTkFont("Consolas", 10, "bold"),
            fg_color="#ECE4F2", text_color=PURPLE,
            hover_color="#ECE4F2", corner_radius=4,
            command=self._send_to_video)
        self.video_btn.pack(side="right")

        ctk.CTkButton(row, text="⌂ Reset view", width=100, height=32,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT_DIM,
            hover_color="#EAE8E0", corner_radius=4,
            command=self._reset_view).pack(side="right", padx=(0, 8))

        # ── canvas ───────────────────────────────────────────────────────────
        self.canvas = tk.Canvas(self, bg=BG_CODE, highlightthickness=0,
                                 cursor="fleur")
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self._tk_img  = None
        self._img_id  = None
        # Cached canvas size, updated ONLY on the main thread (via <Configure>).
        # _render_once runs in a background thread and must never call
        # winfo_width()/winfo_height() directly — Tcl/Tk is not thread-safe,
        # and a Tk call from a worker thread can corrupt interpreter state
        # and crash the whole process with an access violation rather than
        # raising a catchable Python exception. Read these cached plain ints
        # instead.
        self._canvas_w = VIEW_W
        self._canvas_h = VIEW_H

        self.canvas.bind("<ButtonPress-1>",   lambda e: self._drag_start(e, 1))
        self.canvas.bind("<B1-Motion>",       self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", self._drag_end)
        self.canvas.bind("<ButtonPress-3>",   lambda e: self._drag_start(e, 3))
        self.canvas.bind("<B3-Motion>",       self._drag_move)
        self.canvas.bind("<MouseWheel>",      self._on_scroll)          # Windows
        self.canvas.bind("<Button-4>",        lambda e: self._scroll_handler(1))
        self.canvas.bind("<Button-5>",        lambda e: self._scroll_handler(-1))
        self.canvas.bind("<Configure>",       self._on_canvas_configure)
        self.canvas.bind("<Motion>",          self._on_hover)

        # ── nav pad: plain pan arrows + rotate-left/right buttons ──────────────
        # Click-to-nudge controls, separate from the curved drag-gizmo (which
        # constrains a free-drag rotation) and from right-drag pan. These are
        # discrete, repeatable steps for people who'd rather click than drag.
        # Floats over the canvas's bottom-left corner via place(in_=...) so it
        # doesn't take a layout row away from the 3D view.
        pad = ctk.CTkFrame(self, fg_color="#23211D", corner_radius=8,
            border_width=1, border_color="#3A372F")
        pad.place(in_=self.canvas, relx=0.0, rely=1.0, anchor="sw",
                  x=14, y=-14)

        def _navbtn(parent, text, cmd, col, row, tip=None):
            b = ctk.CTkButton(parent, text=text, width=30, height=28,
                font=ctk.CTkFont("Consolas", 13, "bold"),
                fg_color="#3A372F", text_color="#D8D5CC",
                hover_color=GIZMO_HOVER_COL, corner_radius=5,
                command=cmd)
            b.grid(row=row, column=col, padx=2, pady=2)
            return b

        pan_grid = ctk.CTkFrame(pad, fg_color="transparent")
        pan_grid.pack(side="left", padx=(6, 4), pady=6)
        _navbtn(pan_grid, "▲", lambda: self._nudge_pan(0, 1),  1, 0)
        _navbtn(pan_grid, "◀", lambda: self._nudge_pan(-1, 0), 0, 1)
        _navbtn(pan_grid, "▶", lambda: self._nudge_pan(1, 0),  2, 1)
        _navbtn(pan_grid, "▼", lambda: self._nudge_pan(0, -1), 1, 2)

        rot_grid = ctk.CTkFrame(pad, fg_color="transparent")
        rot_grid.pack(side="left", padx=(4, 6), pady=6)
        ctk.CTkLabel(rot_grid, text="rotate", font=ctk.CTkFont("Consolas", 8),
            text_color="#8A8676").grid(row=0, column=0, columnspan=2)
        _navbtn(rot_grid, "↺", lambda: self._nudge_rotate(1),  0, 1)
        _navbtn(rot_grid, "↻", lambda: self._nudge_rotate(-1), 1, 1)

        # ── status strip ─────────────────────────────────────────────────────
        self.status = ctk.CTkLabel(self,
            text="  Left-drag rotate (or grab an arrow) · scroll zoom · "
                 "right-drag pan",
            font=ctk.CTkFont("Consolas", 9), text_color=TEXT_DIM, anchor="w")
        self.status.grid(row=2, column=0, sticky="ew", padx=12, pady=(1, 3))

    # ══════════════════════════════════════════════════════════════════════════
    # MODEL LOADING
    # ══════════════════════════════════════════════════════════════════════════
    def _refresh_model_list(self):
        names = ["(procedural humanoid)"]
        exts = (".glb", ".gltf", ".obj", ".ply", ".stl", ".fbx")
        skip_dirs = {"__MACOSX", "textures", "Textures"}
        if os.path.isdir(self.models_dir):
            for root, dirs, files in os.walk(self.models_dir):
                dirs[:] = [d for d in dirs if d not in skip_dirs]
                for fn in sorted(files):
                    if fn.lower().endswith(exts):
                        rel = os.path.relpath(os.path.join(root, fn),
                                               self.models_dir).replace(os.sep, "/")
                        names.append(rel)
            names = [names[0]] + sorted(names[1:], key=str.lower)
        self.model_menu.configure(values=names)

    def _on_model_pick(self, choice: str):
        if choice == "(procedural humanoid)":
            self._load_procedural()
        else:
            self._load_file(os.path.join(self.models_dir, choice))

    def _open_external(self):
        path = filedialog.askopenfilename(
            initialdir=self.models_dir,
            filetypes=[("3D models", "*.glb *.gltf *.obj *.ply *.stl *.fbx"),
                       ("All", "*.*")])
        if path:
            self._load_file(path)

    def _load_procedural(self):
        self.anim_model = None
        self._anim_playing = False
        self.model_path = None
        self._set_skeleton_available(False)
        try:
            self.play_btn.configure(state="disabled", text="▶ Play")
        except Exception:
            pass
        v, f = _humanoid_mesh_posed(math.pi * 0.5, "dance")
        self.verts, self.faces, self.colors = v, f, None
        self.alpha = None
        self.is_splat, self.splat_extra = False, None
        self.model_name = "procedural humanoid"
        self.tex_image, self.tex_uv = None, None
        self._set_skin_patch_available(False)
        self._set_status(f"procedural humanoid · {len(f)} faces", TEXT_DIM)
        self._request_render()

    def _load_file(self, path: str):
        if path.lower().endswith(".fbx"):
            self._load_fbx(path)
            return
        self.anim_model = None
        self._anim_playing = False
        self.play_btn.configure(state="disabled", text="▶ Play")
        self._set_skeleton_available(False)
        self._set_status(f"Loading {os.path.basename(path)}…", AMBER)
        def _do():
            try:
                v, f, c = _load_mesh_from_file(path)
            except Exception as e:
                self._set_status(
                    f"Failed to load {os.path.basename(path)} — {e}", ERR)
                return
            if v is None:
                self._set_status(
                    f"Failed to load {os.path.basename(path)} — "
                    f"unsupported or unreadable file "
                    f"(check console for details)", ERR)
                return
            self.model_name = os.path.basename(path)
            self.model_path = path
            self.tex_image, self.tex_uv = None, None
            self.alpha = None
            if f is None:
                # Gaussian splat cloud — c is the splat-extra dict
                self.verts      = v
                self.faces      = None
                self.colors     = None
                self.is_splat   = True
                self.splat_extra = c
                n = len(v)
                self._set_status(
                    f"{self.model_name} · {n:,} splats · gaussian splat",
                    GREEN)
            else:
                self.verts, self.faces, self.colors = v, f, c
                self.is_splat, self.splat_extra = False, None
                try:
                    tex_img, tex_uv = _extract_uv_texture(path)
                    if tex_img is not None and tex_uv is not None \
                            and len(tex_uv) == len(self.verts):
                        self.tex_image, self.tex_uv = tex_img, tex_uv
                except Exception as e:
                    print(f"[ModelViewer] texture extraction skipped: {e}")
                self._set_skin_patch_available(self.verts is not None)
                tex = "textured" if c is not None else "untextured"
                self._set_status(
                    f"{self.model_name} · {len(f):,} faces · {tex}", GREEN)
            self._set_skeleton_available(len(self.verts) >= 16)
            self._request_render()
        threading.Thread(target=_do, daemon=True).start()

    def _set_skin_patch_available(self, ok: bool):
        def _do():
            try:
                self.skin_patch_btn.configure(state="normal" if ok else "disabled")
            except Exception:
                pass
        try:
            self.after(0, _do)
        except Exception:
            _do()

    def _send_to_skin_patch(self):
        if self.on_send_to_skin_patch is None:
            return
        if self.verts is None:
            self._set_status("No model loaded to send.", AMBER)
            return
        # Pass full 3D mesh data so Model Editor can render Clothing/Pose tabs
        self.on_send_to_skin_patch(
            self.tex_image,   # may be None for vertex-coloured / untextured
            self.model_name,
            self.verts,
            self.faces,
            self.tex_uv)
        self._set_status(
            f"Sent {self.model_name} to Model Editor.", PURPLE)

    def apply_patched_texture(self, arr: np.ndarray):
        """Called back by the Skin Patch tool's 'Apply to Model' button
        with the edited texture (H,W,4 uint8). Re-samples it at each
        vertex's UV and updates the live model colors."""
        if self.tex_uv is None or self.verts is None:
            self._set_status(
                "No model loaded to apply the patched texture to.", ERR)
            return
        try:
            self.colors = _sample_texture_at_uv(arr, self.tex_uv)
            self.tex_image = Image.fromarray(arr, "RGBA")
        except Exception as e:
            self._set_status(f"Could not apply patched texture: {e}", ERR)
            return
        # Force the skeleton overlay off before showing the patched result.
        # If it was left on from an earlier toggle (state persists across
        # tab switches), _render_once would fade this freshly-patched skin
        # to 35% opacity and draw bone lines over it — i.e. exactly the
        # "stick figure" look the user comes back to after patching skin.
        # Applying a patch means "show me the real skin", so always clear it.
        if self.skeleton_on:
            self.skeleton_on = False
            try:
                self.skeleton_btn.configure(fg_color=BORDER, text_color=TEXT)
                self.reset_rig_btn.configure(state="disabled")
                self.save_rig_btn.configure(state="disabled")
            except Exception:
                pass
            self._joint_screen = {}
            self.canvas.delete("skel")
        self._set_status(
            f"Patched texture applied to {self.model_name}.", GREEN)
        self._request_render()

    # ══════════════════════════════════════════════════════════════════════════
    # SKELETON OVERLAY EDITOR (heuristic auto-rig models only)
    # ══════════════════════════════════════════════════════════════════════════
    def _set_skeleton_available(self, ok: bool):
        def _do():
            self.skeleton_btn.configure(state="normal" if ok else "disabled")
            if not ok:
                self.skeleton_on = False
                self.reset_rig_btn.configure(state="disabled")
                self.save_rig_btn.configure(state="disabled")
                self.skeleton_btn.configure(fg_color=BORDER, text_color=TEXT)
            # Outfit attach needs a real mesh too (same gate as skeleton);
            # an animated FBX also qualifies (self.verts is set there as
            # the current posed frame), so this covers both rig styles.
            self.outfit_btn.configure(
                state="normal" if (ok or self.anim_model is not None)
                else "disabled")
        try:
            self.after(0, _do)
        except Exception:
            _do()

    def _toggle_skeleton(self):
        if self.anim_model is not None or self.verts is None:
            self._set_status(
                "Skeleton overlay is only for models with no embedded "
                "skeleton — this one already has/needs a real rig.", AMBER)
            return
        if self.skeleton_on:
            self.skeleton_on = False
            self.skeleton_btn.configure(fg_color=BORDER, text_color=TEXT)
            self.reset_rig_btn.configure(state="disabled")
            self.save_rig_btn.configure(state="disabled")
            self._joint_screen = {}
            self.canvas.delete("skel")
            self._request_render()
            return

        def _do():
            rig = self._autorig
            if rig is None:
                name = os.path.splitext(self.model_name)[0]
                rig = build_auto_rig(self.verts, name, model_path=self.model_path)
                if rig is None:
                    self._set_status(
                        "Could not build a skeleton for this model (too "
                        "few points).", ERR)
                    return
                self._autorig = rig
            self.skeleton_on = True
            def _ui():
                self.skeleton_btn.configure(fg_color="#E0F0F5", text_color=CYAN)
                self.reset_rig_btn.configure(state="normal")
                self.save_rig_btn.configure(state="normal")
            self.after(0, _ui)
            self._set_status(
                "Skeleton on — drag a joint for left/right/up/down, scroll "
                "while dragging to push/pull it toward or away from the "
                "camera; release to save.", CYAN)
            self._request_render()
        threading.Thread(target=_do, daemon=True).start()

    def _reset_rig(self):
        if self.model_path:
            sidecar = os.path.splitext(self.model_path)[0]
            path = self.model_path + ".autorig_sidecar.json"
            try:
                if os.path.exists(path):
                    os.remove(path)
            except Exception:
                pass
        name = os.path.splitext(self.model_name)[0]
        self._autorig = build_auto_rig(self.verts, name)   # no sidecar reload
        self._set_status("Rig reset to the default heuristic placement.", AMBER)
        self._request_render()

    def _save_rig(self):
        """Force-save the current joint positions now, on demand. Dragging
        a joint already auto-saves on release, but that confirmation is a
        quiet status-bar flash that's easy to miss mid-edit — this gives
        an explicit, unambiguous 'save my corrections' action with a
        confirmation that names the file and joint count, so there's never
        doubt about whether a correction actually persisted."""
        if not self._autorig:
            self._set_status("No rig to save — turn Skeleton on first.", AMBER)
            return
        if not self.model_path:
            self._set_status(
                "Can't save this rig — the current model has no file on "
                "disk to attach the sidecar to (try Save/Export the model "
                "first).", ERR)
            return
        try:
            self._autorig.save_sidecar(self.model_path)
        except Exception as e:
            self._set_status(f"Rig save failed — {e}", ERR)
            return
        n = len(getattr(self._autorig, "names", []) or [])
        sidecar_name = os.path.basename(
            self._autorig.sidecar_path_for(self.model_path))
        self._set_status(
            f"✔ Rig saved — {n} joint positions written to {sidecar_name}. "
            f"They'll reload automatically next time this model is opened.",
            GREEN)

    def _add_outfit(self):
        """Visually clothe the current model: scale/overlay a garment
        mesh onto it and merge the two into one mesh for display here.
        Also drops a "<model>.outfit.json" sidecar next to the model
        file so the text-to-action motion engine (aria_motion's
        MotionRig.attach_outfit) can skin-weight-transfer the SAME
        garment onto the rig whenever this model is animated from chat —
        clothing the live viewer and the rendered motion stay in sync."""
        if self.verts is None or self.is_splat:
            self._set_status(
                "No clothable mesh loaded — splats and empty viewers "
                "can't take an outfit.", AMBER)
            return
        path = filedialog.askopenfilename(
            initialdir=self.models_dir,
            title="Choose an outfit/garment mesh",
            filetypes=[("3D models", "*.glb *.gltf *.obj *.ply *.stl"),
                       ("All", "*.*")])
        if not path:
            return
        self._set_status(f"Fitting {os.path.basename(path)}…", AMBER)

        def _do():
            try:
                ov, of, oc = _load_mesh_from_file(path)
            except Exception as e:
                self._set_status(f"Outfit load failed — {e}", ERR)
                return
            if ov is not None and of is None and isinstance(oc, dict):
                # Gaussian-splat garment scan (e.g. exported from a
                # gaussian-splatting/photogrammetry pipeline) — splats have
                # no faces/topology to merge onto the body mesh directly.
                # Reconstruct an approximate wearable surface via a convex
                # hull over the splat positions (after dropping near-
                # transparent floater points, which are common splat-cloud
                # noise and would otherwise balloon the hull outward),
                # colored from each hull vertex's own splat color. This
                # loses fine cloth folds but gives a real, riggable,
                # mesh-merge-compatible garment shape instead of failing.
                try:
                    from scipy.spatial import ConvexHull
                    pos = ov
                    opa = oc.get("opacity")
                    col = oc.get("color")
                    if opa is not None:
                        keep = opa > 0.15
                        if keep.sum() >= 50:
                            pos, col = pos[keep], col[keep]
                    hull = ConvexHull(pos)
                    hv = hull.vertices
                    remap = {int(old): new for new, old in enumerate(hv)}
                    of = np.array(
                        [[remap[int(i)] for i in tri] for tri in hull.simplices],
                        dtype=np.int32)
                    ov = pos[hv].astype(np.float32)
                    oc = (col[hv] * 255.0).astype(np.float32) \
                        if col is not None else None
                    self._set_status(
                        f"{os.path.basename(path)} is a Gaussian-splat scan "
                        f"({len(pos):,} pts) — approximating it as a "
                        f"{len(of):,}-face hull mesh to fit…", AMBER)
                except Exception as e:
                    self._set_status(
                        f"Outfit splat→mesh conversion failed — {e}", ERR)
                    return
            if ov is None or of is None:
                self._set_status(
                    f"Outfit load failed — unsupported or unreadable "
                    f"file (check console).", ERR)
                return
            body = self.verts
            b_lo, b_hi = body.min(0), body.max(0)
            o_lo, o_hi = ov.min(0), ov.max(0)
            b_h, o_h = float(b_hi[1] - b_lo[1]), float(o_hi[1] - o_lo[1])
            if o_h > 1e-6:
                ov = ov * (b_h / o_h)
                o_lo, o_hi = ov.min(0), ov.max(0)
            ov = ov - (o_lo + o_hi) * 0.5 + (b_lo + b_hi) * 0.5

            n0 = len(body)
            colors = self.colors
            if colors is None:
                colors = np.tile(np.array([196., 152., 118.], np.float32),
                                  (n0, 1))
            if oc is None:
                oc = np.tile(np.array([224., 212., 186.], np.float32),
                             (len(ov), 1))
            self.verts  = np.vstack([body, ov.astype(np.float32)])
            self.faces  = np.vstack([self.faces,
                                      of.astype(np.int32) + n0])
            self.colors = np.vstack([colors, oc.astype(np.float32)])
            self.tex_image, self.tex_uv = None, None   # mixed-source now
            self._set_skin_patch_available(False)
            self._autorig = None                        # rebuild over merge
            self.outfit_path = path

            if self.model_path:
                sidecar = self.model_path + ".outfit.json"
                try:
                    with open(sidecar, "w") as f:
                        json.dump({"outfit_path": path}, f)
                except Exception as e:
                    print(f"[ModelViewer] outfit sidecar write failed: {e}")

            self._set_status(
                f"👗 {os.path.basename(path)} fitted onto "
                f"{self.model_name} ({len(ov):,} verts added). Text-to-"
                f"action motion on this model will now render her "
                f"clothed too.", GREEN)
            self._request_render()
        threading.Thread(target=_do, daemon=True).start()

    def _hit_test_joint(self, x, y):
        if not self._joint_screen:
            return None
        for name, (cx, cy) in self._joint_screen.items():
            if (x - cx) ** 2 + (y - cy) ** 2 <= 9 ** 2:
                return name
        return None

    # ══════════════════════════════════════════════════════════════════════════
    # INTERACTION
    # ══════════════════════════════════════════════════════════════════════════
    def _gizmo_hit_test(self, x, y, radius=16):
        """Which gizmo arrow (if any) is under (x, y)? Generous radius since
        these are meant to be easy, obvious grab targets."""
        for name, (ax, ay) in self._gizmo_anchors.items():
            if (x - ax) ** 2 + (y - ay) ** 2 <= radius ** 2:
                return name
        return None

    def _on_hover(self, e):
        """Track which gizmo arrow the mouse is over (when not dragging
        anything) so it can be highlighted before the user even grabs it."""
        if self._drag_joint is not None or self._gizmo_drag is not None:
            return
        hit = self._gizmo_hit_test(e.x, e.y)
        if hit != self._gizmo_hover:
            self._gizmo_hover = hit
            self._request_render()

    def _drag_start(self, e, btn):
        if btn == 1 and self.skeleton_on:
            hit = self._hit_test_joint(e.x, e.y)
            if hit is not None:
                self._drag_joint = hit
                self._drag_vz    = self._joint_vz.get(hit, 3.2)
                self._drag_moved = False
                self._last_xy = (e.x, e.y)
                return
        if btn == 1:
            gizmo_hit = self._gizmo_hit_test(e.x, e.y)
            if gizmo_hit is not None:
                self._gizmo_drag = gizmo_hit
                self._drag_joint = None
                self._last_xy = (e.x, e.y)
                return
        self._drag_joint = None
        self._gizmo_drag = None
        self._drag_btn = btn
        self._last_xy  = (e.x, e.y)

    def _drag_move(self, e):
        dx = e.x - self._last_xy[0]
        dy = e.y - self._last_xy[1]
        self._last_xy = (e.x, e.y)
        if self._drag_joint is not None:
            rig = self._autorig
            if rig is None:
                return
            scale = self._last_scale or 1.0
            fov   = VIEW_H / 1.4
            dpx, dpy = dx / scale, dy / scale
            vz = self._drag_vz
            dvx, dvy = dpx * vz / fov, -dpy * vz / fov
            R = _camera_matrix(self.rot_y, self.rot_x)
            dp = np.array([dvx, dvy, 0.0], np.float32) @ R
            idx = rig.sem.get(self._drag_joint)
            if idx is not None:
                newpos = rig.joint_pos[idx] + dp
                rig.set_joint_position(self._drag_joint, newpos)
                self._drag_moved = True
                self._request_render()
            return
        if self._gizmo_drag in ("left", "right"):
            # Yaw-only — grabbing a side arrow locks out vertical drift so
            # the rotation does exactly what the arrow promised.
            self.rot_y -= dx * 0.011
            self._request_render()
            return
        if self._gizmo_drag in ("up", "down"):
            # Pitch-only — locked to the vertical axis. Unclamped on purpose:
            # the top/bottom arrows are meant to let you flip all the way
            # head-to-toe and back, a full 360° view, not just tilt up/down.
            self.rot_x -= dy * 0.011
            self._request_render()
            return
        if self._drag_btn == 1:                      # grab-and-rotate
            # Inverted from a plain orbit camera on purpose: the point
            # under the cursor should follow your hand (drag right ->
            # the side you grabbed swings right), not get left behind
            # by a camera orbiting the other way.
            # Pitch unclamped here too — free-drag grab-and-rotate should be
            # able to flip the model fully head-to-toe, same as the gizmo.
            self.rot_y -= dx * 0.011
            self.rot_x -= dy * 0.011
        else:                                        # pan
            self.pan_x += dx * 0.004 / self.zoom
            self.pan_y -= dy * 0.004 / self.zoom
        self._request_render()

    def _drag_end(self, e):
        if self._drag_joint is not None:
            if self._drag_moved and self.model_path and self._autorig:
                self._autorig.save_sidecar(self.model_path)
                self._set_status("Rig tweak saved.", GREEN)
            self._drag_joint = None
            self._drag_moved = False
        if self._gizmo_drag is not None:
            self._gizmo_drag = None
            self._request_render()

    def _on_scroll(self, e):
        # e.delta carries magnitude on Windows (multiples of 120), but the
        # old code only looked at its sign — a single large wheel gesture
        # (or a synthetic/injected scroll event that arrives as one big
        # delta instead of many small ticks) therefore zoomed by just one
        # fixed step no matter how far the user scrolled, making zoom feel
        # flaky/inconsistent. Convert magnitude into an explicit step count.
        steps = max(1, round(abs(e.delta) / 120))
        self._scroll_handler(1 if e.delta > 0 else -1, steps)

    def _scroll_handler(self, direction, steps=1):
        """Scroll wheel: normally zoom. While dragging a skeleton joint,
        it instead pushes/pulls that joint toward or away from the
        camera — the depth axis the left/right/up/down drag can't reach."""
        if self._drag_joint is not None and self._autorig is not None:
            for _ in range(steps):
                self._nudge_joint_depth(direction)
            return
        factor = 1.12 ** steps
        self._zoom_by(factor if direction > 0 else 1 / factor)

    def _nudge_joint_depth(self, direction):
        rig = self._autorig
        idx = rig.sem.get(self._drag_joint)
        if idx is None:
            return
        R = _camera_matrix(self.rot_y, self.rot_x)
        # scroll "up"/forward pulls the joint toward the camera (dz<0);
        # world delta = dz * R[2,:] (camera-space z axis, in world coords)
        dz = -0.035 * direction / max(self.zoom, 0.2)
        dp = dz * R[2, :]
        newpos = rig.joint_pos[idx] + dp
        rig.set_joint_position(self._drag_joint, newpos)
        self._drag_moved = True
        self._request_render()

    def _zoom_by(self, factor):
        self.zoom = max(0.15, min(8.0, self.zoom * factor))
        self._request_render()

    def _reset_view(self):
        self.rot_y, self.rot_x = 0.5, 0.15
        self.zoom = 1.0
        self.pan_x = self.pan_y = 0.0
        self._request_render()

    def _nudge_pan(self, dx_dir: int, dy_dir: int):
        """One click of a nav-pad pan arrow. Same sign convention as the
        right-drag pan in _drag_move (dx_dir/dy_dir are -1/0/+1, not pixels),
        so clicking repeatedly feels like the same control, just discrete."""
        step = 0.06 / max(self.zoom, 0.05)
        self.pan_x += dx_dir * step
        self.pan_y += dy_dir * step
        self._request_render()

    def _nudge_rotate(self, direction: int):
        """One click of a nav-pad rotate arrow — yaw only, fixed step.
        direction=+1 is 'rotate left' (↺), -1 is 'rotate right' (↻)."""
        self.rot_y += direction * 0.18
        self._request_render()

    # ══════════════════════════════════════════════════════════════════════════
    # RENDERING (throttled background thread)
    # ══════════════════════════════════════════════════════════════════════════
    def _request_render(self):
        """Coalesce rapid interaction events into single renders."""
        if self._rendering:
            self._render_pending = True
            return
        self._rendering = True
        threading.Thread(target=self._render_once, daemon=True).start()

    def _on_canvas_configure(self, e):
        """Main-thread-only Tk callback. Cache the new size as plain ints
        so the background render thread never touches the widget itself."""
        self._canvas_w = e.width
        self._canvas_h = e.height
        self._request_render()

    def _render_once(self):
        try:
            if self.verts is None:
                return
            cw = max(self._canvas_w, 64)
            ch = max(self._canvas_h, 64)
            # Render at fixed internal res, letterboxed to canvas aspect
            if self.is_splat and self.splat_extra is not None:
                ex = self.splat_extra
                # interactive drag/zoom redraws downsample for responsiveness;
                # a settled view (no pending re-render queued) renders full quality
                max_n = 140_000 if self._render_pending else None
                frame = _numpy_render_splats(
                    self.verts, ex["color"], ex["opacity"], ex["scale"], ex["rot"],
                    VIEW_W, VIEW_H,
                    angle_y=self.rot_y, angle_x=self.rot_x,
                    bg_rgb=(9, 12, 16),
                    zoom=self.zoom, pan=(self.pan_x, self.pan_y),
                    max_splats=max_n)
            else:
                frame = _numpy_render_frame(
                    self.verts, self.faces, VIEW_W, VIEW_H,
                    angle_y=self.rot_y, angle_x=self.rot_x,
                    color_rgb=(196, 152, 118), bg_rgb=(9, 12, 16),
                    vert_colors=self.colors, vert_alpha=self.alpha,
                    zoom=self.zoom, pan=(self.pan_x, self.pan_y))
            skel_on = self.skeleton_on and self._autorig is not None
            if skel_on:
                # "transparent skin" — fade the rendered mesh toward the
                # background so the overlaid skeleton reads clearly on top
                bg = np.array(SKEL_BG, dtype=np.float32)
                frame = (frame.astype(np.float32) * 0.35 + bg * 0.65
                          ).astype(np.uint8)
            img = Image.fromarray(frame, "RGB")
            # scale to canvas
            scale = min(cw / VIEW_W, ch / VIEW_H)
            img = img.resize((max(1, int(VIEW_W * scale)),
                              max(1, int(VIEW_H * scale))),
                             Image.BILINEAR)
            joints_screen = joints_vz = None
            if skel_on:
                rig = self._autorig
                R = _camera_matrix(self.rot_y, self.rot_x)
                px, py, vz = _project_world(
                    rig.joint_pos, R, self.zoom, (self.pan_x, self.pan_y))
                ox = cw / 2 - (VIEW_W * scale) / 2
                oy = ch / 2 - (VIEW_H * scale) / 2
                cx = ox + px * scale
                cy = oy + py * scale
                joints_screen = {n: (float(cx[i]), float(cy[i]))
                                  for i, n in enumerate(rig.names)}
                joints_vz = {n: float(vz[i]) for i, n in enumerate(rig.names)}
            def _show(im=img, w=cw, h=ch, scale=scale,
                      jscreen=joints_screen, jvz=joints_vz):
                self._tk_img = ImageTk.PhotoImage(im)
                if self._img_id is None:
                    self._img_id = self.canvas.create_image(
                        w // 2, h // 2, image=self._tk_img)
                else:
                    self.canvas.itemconfigure(self._img_id, image=self._tk_img)
                    self.canvas.coords(self._img_id, w // 2, h // 2)
                self._last_scale, self._last_w, self._last_h = scale, w, h
                self.canvas.delete("skel")
                self._joint_screen = jscreen or {}
                self._joint_vz     = jvz or {}
                if jscreen:
                    rig = self._autorig
                    for i, name in enumerate(rig.names):
                        p = int(rig.parents[i])
                        if p < 0:
                            continue
                        pname = rig.names[p]
                        if name in jscreen and pname in jscreen:
                            x1, y1 = jscreen[pname]
                            x2, y2 = jscreen[name]
                            self.canvas.create_line(
                                x1, y1, x2, y2, fill=BONE_COL, width=2,
                                tags="skel")
                    for name, (x, y) in jscreen.items():
                        col = (JOINT_DRAG_COL if name == self._drag_joint
                               else JOINT_COL)
                        r = 6
                        self.canvas.create_oval(
                            x - r, y - r, x + r, y + r,
                            fill=col, outline="#1A1815", width=1,
                            tags="skel")
                self._draw_gizmo(w, h)
            try:
                self.after(0, _show)
            except RuntimeError:
                # Found live 14/11/2026 (PowerShell): the very first render is
                # started from __init__, BEFORE the app's mainloop is running,
                # and Tk refuses calls from a worker thread then ("main thread
                # is not in main loop"). The frame used to be lost with a
                # traceback. Flag it; _gizmo_tick (main thread, every 60 ms)
                # re-requests the render as soon as Tk is ready.
                self._rerender_needed = True
        finally:
            self._rendering = False
            if self._render_pending:
                self._render_pending = False
                self._request_render()

    @staticmethod
    def _gizmo_tangent(theta):
        """Unit tangent vector at angle theta on the gizmo's circle, in the
        same (x = cx+R cos θ, y = cy-R sin θ) convention used below — this
        is what lets an arrowhead sit flush against the curve instead of
        pointing off at a random angle."""
        dx, dy = -math.sin(theta), -math.cos(theta)
        n = math.hypot(dx, dy) or 1.0
        return dx / n, dy / n

    @staticmethod
    def _gizmo_fade(hex_color, alpha):
        """Blend hex_color toward the canvas background by alpha (1.0 =
        full color, 0.0 = invisible against the background) — this is what
        produces the fade-in/fade-out pulse on idle arrows, since tkinter
        canvas items have no real alpha channel of their own."""
        bg = (0x1E, 0x1B, 0x18)  # BG_CODE
        c = hex_color.lstrip("#")
        r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
        r = int(bg[0] + (r - bg[0]) * alpha)
        g = int(bg[1] + (g - bg[1]) * alpha)
        b = int(bg[2] + (b - bg[2]) * alpha)
        return f"#{r:02x}{g:02x}{b:02x}"

    def _start_gizmo_pulse(self):
        """Kick off (once) a lightweight timer that redraws just the gizmo
        layer every 60ms to animate the idle fade in/out — cheap because it
        never touches the numpy mesh render, only canvas.delete('gizmo') +
        a handful of create_arc/create_polygon calls."""
        if getattr(self, "_gizmo_pulse_running", False):
            return
        self._gizmo_pulse_running = True
        self._gizmo_phase = 0.0
        self._gizmo_tick()

    def _gizmo_tick(self):
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        if getattr(self, "_rerender_needed", False):
            self._rerender_needed = False
            self._request_render()
        self._gizmo_phase += 0.10
        if self._gizmo_anchors:
            self._draw_gizmo(self._last_w, self._last_h)
        self.after(60, self._gizmo_tick)

    def _draw_gizmo(self, cw, ch):
        """Draw the four rotation-arrow handles ringing the model, plus a
        faint guide ring connecting them, so it's obvious at a glance that
        (and which way) the model can be rotated — not just discoverable by
        accidentally dragging on it. Arrows are curved (arcs tangent to the
        guide ring, with arrowheads on both ends) rather than straight, to
        read as "rotate this way" rather than "push this way". Idle arrows
        gently fade in and out to draw the eye; hovering or grabbing one
        locks it to a solid highlight color (GIZMO_HOVER_COL /
        GIZMO_DRAG_COL) so feedback during interaction is unambiguous.
        Left/right grabs yaw-only, up/down grabs pitch-only (see
        _drag_move); dragging the model body itself still free-rotates
        both axes as before — the gizmo adds a constrained option, it
        doesn't replace the existing free drag."""
        self.canvas.delete("gizmo")
        cx, cy = cw / 2, ch / 2
        R = max(40, min(cw, ch) * 0.40)
        thetas = {"right": 0.0, "up": math.pi / 2,
                  "left": math.pi, "down": -math.pi / 2}
        anchors = {name: (cx + R * math.cos(t), cy - R * math.sin(t))
                   for name, t in thetas.items()}
        self._gizmo_anchors = anchors

        # faint dashed guide ring hinting "you can orbit around here"
        self.canvas.create_oval(
            cx - R, cy - R, cx + R, cy + R,
            outline=GIZMO_COL, width=1, dash=(3, 5), tags="gizmo")

        # idle arrows breathe between dim and bright; hover/drag is solid.
        idle_alpha = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(self._gizmo_phase))
        half_span = math.radians(24)
        arrow_len, arrow_half = 10, 6.5

        for name, theta0 in thetas.items():
            ax, ay = anchors[name]
            if self._gizmo_drag == name:
                col, width = GIZMO_DRAG_COL, 3
            elif self._gizmo_hover == name:
                col, width = GIZMO_HOVER_COL, 3
            else:
                col, width = self._gizmo_fade(GIZMO_COL, idle_alpha), 2

            t_start_deg = math.degrees(theta0 - half_span)
            self.canvas.create_arc(
                cx - R, cy - R, cx + R, cy + R,
                start=t_start_deg, extent=math.degrees(2 * half_span),
                style=tk.ARC, outline=col, width=width, tags="gizmo")

            # arrowheads on both ends of the arc, tangent to the curve —
            # this is what reads as "you can drag this either direction".
            for theta_end, sign in ((theta0 - half_span, -1.0),
                                     (theta0 + half_span, 1.0)):
                ex = cx + R * math.cos(theta_end)
                ey = cy - R * math.sin(theta_end)
                tx, ty = self._gizmo_tangent(theta_end)
                tx, ty = tx * sign, ty * sign
                tip  = (ex + tx * arrow_len * 0.6, ey + ty * arrow_len * 0.6)
                base = (ex - tx * arrow_len * 0.4, ey - ty * arrow_len * 0.4)
                px, py = -ty, tx
                b1 = (base[0] + px * arrow_half, base[1] + py * arrow_half)
                b2 = (base[0] - px * arrow_half, base[1] - py * arrow_half)
                self.canvas.create_polygon(
                    tip[0], tip[1], b1[0], b1[1], b2[0], b2[1],
                    fill=col, outline="#1A1815", width=1, tags="gizmo")

    # ══════════════════════════════════════════════════════════════════════════
    # FBX SKELETAL ANIMATION (via aria_anim)
    # ══════════════════════════════════════════════════════════════════════════
    def _load_fbx(self, path: str):
        self._set_skeleton_available(False)
        self._set_status(
            f"Loading {os.path.basename(path)} — first time bakes the "
            f"animation (≈1 min), then it's cached…", AMBER)
        def _do():
            try:
                import aria_anim
                am = None
                if aria_anim.ufbx_available():
                    am = aria_anim.get_animated_model(path, fps=12, seconds=6)
                if am is not None and am.n_frames() > 0:
                    self.anim_model = am
                    self._anim_frame = 0
                    self.verts  = am.frame(0)
                    self.faces  = am.tri
                    self.colors = am.vert_colors
                    self.alpha  = am.vert_alpha
                    self.is_splat, self.splat_extra = False, None
                    self.model_name = os.path.basename(path)
                    self.model_path = path
                    self.rot_y = math.pi      # face the camera (rigs face -Z)
                    clip = am.clips[0]["name"] if am.clips else "clip"
                    tex  = "textured" if am.vert_colors is not None else "untextured"
                    def _enable():
                        self.play_btn.configure(state="normal", text="▶ Play")
                    self.after(0, _enable)
                    # The early self._set_skeleton_available(False) call above
                    # (line 781) was scheduled via after(0,...) BEFORE this
                    # thread set self.anim_model — whether it later read
                    # anim_model as None or as `am` was a race with the Tk
                    # main loop, which made the outfit/skeleton/skin-patch
                    # buttons enable only sometimes. Explicitly re-enable now
                    # that anim_model is definitely set, so rigged/animated
                    # FBX loads reliably unlock "Add Outfit" etc.
                    self._set_skeleton_available(True)
                    self._set_status(
                        f"{self.model_name} · {len(am.tri):,} tris · {tex} · "
                        f"'{clip}' {am.n_frames()} frames — press ▶ Play", GREEN)
                    self._request_render()
                    return
                # No skeletal animation found (static FBX, no clips, or no
                # rig ufbx can evaluate) — fall back to loading it as a
                # plain static mesh via the same ufbx topology reader
                # (trimesh has no FBX support at all, so it can't help here).
                self.anim_model = None
                self._anim_playing = False
                self.play_btn.configure(state="disabled", text="▶ Play")
                self._set_status(
                    f"No skeletal animation in {os.path.basename(path)} — "
                    f"loading as a static mesh…", AMBER)
                v = f = c = None
                a = None
                try:
                    static = aria_anim.get_static_model(path)
                    if static is not None:
                        v, f, c = static.rest, static.tri, static.vert_colors
                        a = static.vert_alpha
                except Exception as e:
                    print(f"[ModelViewer] ufbx static load failed: {e}")
                if v is None:
                    try:
                        v, f, c = _load_mesh_from_file(path)
                        a = None      # _load_mesh_from_file doesn't bake alpha
                    except Exception as e:
                        self._set_status(
                            f"Failed to load {os.path.basename(path)} — {e}",
                            ERR)
                        return
                if v is None:
                    self._set_status(
                        f"Failed to load {os.path.basename(path)} — "
                        f"unsupported or unreadable file "
                        f"(check console for details)", ERR)
                    return
                self.model_name = os.path.basename(path)
                self.model_path = path
                self.tex_image, self.tex_uv = None, None
                self.alpha = a
                if f is None:
                    self.verts, self.faces, self.colors = v, None, None
                    self.is_splat, self.splat_extra = True, c
                    self._set_status(
                        f"{self.model_name} · {len(v):,} splats · "
                        f"gaussian splat", GREEN)
                else:
                    self.verts, self.faces, self.colors = v, f, c
                    self.is_splat, self.splat_extra = False, None
                    # trimesh has no FBX reader, so _extract_uv_texture()
                    # (trimesh-based) can never recover a raw UV texture
                    # for an FBX file — pull it from the ufbx-baked
                    # AnimatedModel instead (vert_uv + the diffuse texture
                    # file it already located), which is what makes
                    # "Send to Skin Patch" available for FBX models at all.
                    try:
                        if static is not None and static.vert_uv is not None \
                                and len(static.vert_uv) == len(self.verts):
                            tex_path = static.get_diffuse_texture_path()
                            if tex_path:
                                from PIL import Image as _Image
                                self.tex_image = _Image.open(tex_path).convert("RGBA")
                                self.tex_uv = static.vert_uv
                    except Exception as e:
                        print(f"[ModelViewer] ufbx texture/UV extraction skipped: {e}")
                    if self.tex_image is None:
                        try:
                            tex_img, tex_uv = _extract_uv_texture(path)
                            if tex_img is not None and tex_uv is not None \
                                    and len(tex_uv) == len(self.verts):
                                self.tex_image, self.tex_uv = tex_img, tex_uv
                        except Exception as e:
                            print(f"[ModelViewer] texture extraction skipped: {e}")
                    self._set_skin_patch_available(self.verts is not None)
                    tex = "textured" if c is not None else "untextured"
                    self._set_status(
                        f"{self.model_name} · {len(f):,} faces · {tex} "
                        f"(static — no rig/animation found)", GREEN)
                self._set_skeleton_available(
                    self.verts is not None and len(self.verts) >= 16)
                self._request_render()
            except Exception as e:
                self._set_status(f"FBX load failed: {e}", ERR)
        threading.Thread(target=_do, daemon=True).start()

    def _toggle_play(self):
        if self.anim_model is None:
            return
        self._anim_playing = not self._anim_playing
        self.play_btn.configure(
            text="⏸ Pause" if self._anim_playing else "▶ Play")
        if self._anim_playing:
            self._anim_tick()

    def _anim_tick(self):
        if not self._anim_playing or self.anim_model is None:
            return
        self._anim_frame = (self._anim_frame + 1) % self.anim_model.n_frames()
        self.verts = self.anim_model.frame(self._anim_frame)
        self._request_render()
        self.after(83, self._anim_tick)      # ~12 fps playback

    # ══════════════════════════════════════════════════════════════════════════
    # SEND TO VIDEO — 360° orbit MP4
    # ══════════════════════════════════════════════════════════════════════════
    def _send_to_video(self):
        if self.verts is None or self._video_busy:
            return
        self._video_busy = True
        self.video_btn.configure(text="⏳ Rendering…", state="disabled")
        self._set_status("Rendering 360° orbit to MP4…", PURPLE)

        def _do():
            try:
                # Animated FBX → render the real animation, not an orbit
                if self.anim_model is not None:
                    import aria_anim
                    self._set_status("Rendering animation to MP4…", PURPLE)
                    path = aria_anim.render_animation_video(
                        self.anim_model.fbx,
                        fps=15, seconds=6, size=(960, 540),
                        camera_y=self.rot_y,
                        progress_cb=lambda p: self._set_status(
                            f"Rendering animation… {int(p*100)}%", PURPLE))
                    if path:
                        sz = os.path.getsize(path) / 1048576
                        self._set_status(
                            f"✅ Animation video: {os.path.basename(path)} "
                            f"({sz:.1f} MB)", GREEN)
                        if self.on_video_done:
                            try: self.on_video_done(path)
                            except Exception: pass
                    else:
                        self._set_status("Animation render failed", ERR)
                    return
                import imageio.v2 as imageio
                os.makedirs(self.output_dir, exist_ok=True)
                ts   = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                safe = "".join(c if c.isalnum() else "_"
                               for c in os.path.splitext(self.model_name)[0])[:30]
                path = os.path.join(self.output_dir,
                                     f"video_{ts}_{safe}_orbit.mp4")
                fps, secs = 20, 6
                n = fps * secs
                writer = imageio.get_writer(path, fps=fps, codec="libx264",
                                             quality=8, macro_block_size=None)
                try:
                    for i in range(n):
                        ang = self.rot_y + 2 * math.pi * i / n
                        tilt = self.rot_x + 0.08 * math.sin(
                            2 * math.pi * i / n * 2)
                        if self.is_splat and self.splat_extra is not None:
                            ex = self.splat_extra
                            frame = _numpy_render_splats(
                                self.verts, ex["color"], ex["opacity"],
                                ex["scale"], ex["rot"], 960, 540,
                                angle_y=ang, angle_x=tilt,
                                bg_rgb=(7, 9, 20),
                                zoom=self.zoom, pan=(self.pan_x, self.pan_y))
                        else:
                            frame = _numpy_render_frame(
                                self.verts, self.faces, 960, 540,
                                angle_y=ang, angle_x=tilt,
                                color_rgb=(196, 152, 118), bg_rgb=(7, 9, 20),
                                vert_colors=self.colors, vert_alpha=self.alpha,
                                zoom=self.zoom, pan=(self.pan_x, self.pan_y))
                        writer.append_data(frame)
                        if i % 10 == 0:
                            pct = int(100 * i / n)
                            self._set_status(
                                f"Rendering orbit… {pct}%", PURPLE)
                finally:
                    writer.close()
                sz = os.path.getsize(path) / (1024 * 1024)
                self._set_status(
                    f"✅ Orbit video saved: {os.path.basename(path)} "
                    f"({sz:.1f} MB)", GREEN)
                if self.on_video_done:
                    try:
                        self.on_video_done(path)
                    except Exception:
                        pass
            except Exception as e:
                self._set_status(f"Video render failed: {e}", ERR)
            finally:
                self._video_busy = False
                def _restore():
                    self.video_btn.configure(text="🎬  Send to Video",
                                              state="normal")
                self.after(0, _restore)

        threading.Thread(target=_do, daemon=True).start()

    # ══════════════════════════════════════════════════════════════════════════
    def _set_status(self, msg: str, colour: str = TEXT_DIM):
        def _do():
            self.status.configure(text=f"  {msg}", text_color=colour)
        try:
            self.after(0, _do)
        except Exception:
            pass
