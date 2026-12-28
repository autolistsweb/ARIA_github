"""
ARIA Motion Engine
==================
Turns TEXT into MOVEMENT on any rigged model the user downloads.

    "make sophia wave"            → she waves
    "have the dancer spin"        → she spins
    "sophia bow then jump"        → composed motions

How it works (fully local, numpy only):
  1. The model's skeleton, bone weights and bind matrices are baked
     out of the FBX via an isolated subprocess (ufbx).
  2. Bone names are matched to semantic slots (head, spine, l_arm …)
     with regex — works across naming conventions (Renderpeople,
     Mixamo "mixamorig:LeftArm", generic rigs).
  3. A motion library maps words → parametric joint curves.
  4. Forward kinematics + linear-blend skinning pose the mesh per
     frame; ARIA's lifelike renderer produces the MP4.

GAP ADVISORY: if a movement word isn't in the library, ARIA tells the
user and offers to write the new motion as a downloadable patch.
If a model format isn't supported, ARIA names the exact fix.
"""

import os
import re
import sys
import json
import math
import hashlib
import datetime
import subprocess
import numpy as np

_BASE      = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(_BASE, "assets", "models")
CACHE_DIR  = os.path.join(_BASE, "assets", "anim_cache")
OUTPUT_DIR = os.path.join(os.path.dirname(_BASE), "studio_output")
if os.path.basename(_BASE).lower() != "modules":
    OUTPUT_DIR = os.path.join(_BASE, "studio_output")
os.makedirs(CACHE_DIR, exist_ok=True)


def _file_sig(path: str) -> str:
    try:
        st = os.stat(path)
        key = f"{path}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        key = path
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def ufbx_available_motion() -> bool:
    try:
        import ufbx  # noqa
        return True
    except ImportError:
        return False


# ══════════════════════════════════════════════════════════════════════════════
# SKIN BAKER — skeleton, weights, bind matrices (isolated subprocess)
# ══════════════════════════════════════════════════════════════════════════════
_SKIN_BAKER_SRC = r'''
import sys, os, json
import zipfile, io, struct      # preload BEFORE ufbx (allocator bug fix)
import numpy as np
import numpy.lib.format
import ufbx

fbx = sys.argv[1]
out = sys.argv[2]

scene = ufbx.load_file(fbx, load_external_files=False)
mesh  = scene.meshes[0]
sk    = mesh.skin_deformers[0]

def mat44(m):
    a = np.eye(4, dtype=np.float32)
    a[:3, 0] = (m.c0.x, m.c0.y, m.c0.z)
    a[:3, 1] = (m.c1.x, m.c1.y, m.c1.z)
    a[:3, 2] = (m.c2.x, m.c2.y, m.c2.z)
    a[:3, 3] = (m.c3.x, m.c3.y, m.c3.z)
    return a

# ── node hierarchy ────────────────────────────────────────────────────────────
nodes      = list(scene.nodes)
node_index = {n.element_id: i for i, n in enumerate(nodes)}
names      = [n.name for n in nodes]
parents    = np.array(
    [node_index.get(n.parent.element_id, -1) if n.parent else -1
     for n in nodes], dtype=np.int32)
local_rest = np.stack([mat44(n.node_to_parent) for n in nodes])

# ── clusters: bone → bind matrix + per-vertex weights ────────────────────────
n_verts   = len(mesh.vertices)
K         = len(sk.clusters)
bone_node = np.zeros(K, np.int32)
g2b       = np.zeros((K, 4, 4), np.float32)
w_acc     = [[] for _ in range(n_verts)]          # (weight, cluster) pairs

for k in range(K):
    cl = sk.clusters[k]
    bone_node[k] = node_index[cl.bone_node.element_id]
    g2b[k]       = mat44(cl.geometry_to_bone)
    vid = np.array(list(cl.vertices), dtype=np.int64)
    wts = np.array(list(cl.weights),  dtype=np.float32)
    for v, w in zip(vid, wts):
        if w > 1e-5:
            w_acc[v].append((float(w), k))

# top-4 weights per vertex, normalised
widx = np.zeros((n_verts, 4), np.int32)
wval = np.zeros((n_verts, 4), np.float32)
for v in range(n_verts):
    pairs = sorted(w_acc[v], reverse=True)[:4]
    tot = sum(w for w, _ in pairs) or 1.0
    for j, (w, k) in enumerate(pairs):
        widx[v, j] = k
        wval[v, j] = w / tot

rest_verts = np.array(mesh.vertices,
                      dtype=np.float32).reshape(-1, 3).copy(order="C")

np.savez(out,
         names=np.array(names, dtype=object), parents=parents,
         local_rest=local_rest, bone_node=bone_node, g2b=g2b,
         widx=widx, wval=wval, rest=rest_verts)
print("OK")
os._exit(0)
'''


def _bake_skin(fbx: str, out: str, retries: int = 4) -> bool:
    helper = os.path.join(CACHE_DIR, "_skin_baker.py")
    with open(helper, "w", encoding="utf-8") as f:
        f.write(_SKIN_BAKER_SRC)
    for _ in range(retries):
        try:
            r = subprocess.run([sys.executable, "-u", helper, fbx, out],
                                capture_output=True, text=True, timeout=600)
            if "OK" in (r.stdout or "") and os.path.exists(out):
                return True
        except Exception:
            pass
    return False


# ══════════════════════════════════════════════════════════════════════════════
# SEMANTIC BONE MAPPING — regex across naming conventions
# ══════════════════════════════════════════════════════════════════════════════
# Side detected anywhere in the name (prefix l_/left OR suffix _l):
#   Renderpeople: upperarm_l   Mixamo: mixamorig:LeftArm   generic: L_Arm
_SIDE_L = re.compile(r"(^|[\W_])(l|left)([\W_]|$)|left", re.IGNORECASE)
_SIDE_R = re.compile(r"(^|[\W_])(r|right)([\W_]|$)|right", re.IGNORECASE)

_PART_PATTERNS = {       # central bones: (pattern, needs_side=None)
    "hips":   (r"(hip|pelvis)s?($|[\W_]*\d*$)", None),
    "spine":  (r"spine([\W_]*0?1)?$", None),
    "spine2": (r"spine[\W_]*0?[23]$|chest", None),
    "neck":   (r"neck", None),
    "head":   (r"head$", None),
    # limb parts: matched once per side
    "shoulder": (r"shoulder|clavicle|collar", "side"),
    "upperarm": (r"upper[\W_]*arm|(?<!fore)(?<!lower)(?<!under)arm$", "side"),
    "forearm":  (r"fore[\W_]*arm|lower[\W_]*arm|elbow", "side"),
    "hand":     (r"hand", "side"),
    "upleg":    (r"up(per)?[\W_]*leg|thigh", "side"),
    "leg":      (r"lower[\W_]*leg|calf|shin|knee|(?<!up)(?<!upper)leg$", "side"),
    "foot":     (r"foot", "side"),
}

_SKIP = re.compile(r"twist|end|ctrl|_grp|geo|root", re.IGNORECASE)


def map_semantics(names: list) -> dict:
    """bone-name list → {semantic: node_index}. Handles side markers as
    prefix (l_arm, LeftArm) or suffix (upperarm_l)."""
    sem = {}
    for part, (pat, sided) in _PART_PATTERNS.items():
        rx = re.compile(pat, re.IGNORECASE)
        for i, n in enumerate(names):
            tail = n.split(":")[-1]
            if _SKIP.search(tail):
                continue
            if not rx.search(tail):
                continue
            if sided is None:
                sem.setdefault(part, i)
            else:
                if _SIDE_L.search(tail):
                    sem.setdefault(f"l_{part}", i)
                elif _SIDE_R.search(tail):
                    sem.setdefault(f"r_{part}", i)
    # aliases used by the motion library
    for a, b in (("l_upleg", "l_upleg"), ("r_upleg", "r_upleg")):
        pass
    return sem


# ══════════════════════════════════════════════════════════════════════════════
# MOTION LIBRARY — words → parametric joint curves
# Each motion: phase (0..1, loops) → {semantic: (rx, ry, rz) radians}
# Axes are bone-local; amplitudes tuned on a Renderpeople rig and kept
# moderate so they read correctly on most humanoid rigs.
# ══════════════════════════════════════════════════════════════════════════════
def _m_wave(p):
    s = math.sin(p * 2 * math.pi * 2)
    return {"r_upperarm": (0, 0, -2.2),
            "r_forearm":  (0, 0, -0.6 + 0.5 * s),
            "r_hand":     (0, 0, 0.4 * s),
            "head":       (0, 0.15 * math.sin(p * 2 * math.pi), 0)}

def _m_wave_both(p):
    s = math.sin(p * 2 * math.pi * 2)
    return {"r_upperarm": (0, 0, -2.2), "r_forearm": (0, 0, -0.6 + 0.5 * s),
            "l_upperarm": (0, 0,  2.2), "l_forearm": (0, 0,  0.6 - 0.5 * s)}

def _m_spin(p):
    return {"hips": (0, p * 2 * math.pi, 0)}

def _m_bow(p):
    bend = 0.9 * math.sin(min(p, 0.5) * math.pi) if p < 0.7 else \
           0.9 * math.sin(0.5 * math.pi) * max(0, (1 - (p - 0.7) / 0.3))
    return {"spine":  (bend * 0.5, 0, 0),
            "spine2": (bend * 0.5, 0, 0),
            "head":   (bend * 0.3, 0, 0)}

def _m_nod(p):
    return {"head": (0.35 * math.sin(p * 2 * math.pi * 2), 0, 0)}

def _m_shake_head(p):
    return {"head": (0, 0.45 * math.sin(p * 2 * math.pi * 2), 0)}

def _m_jump(p):
    # root lift handled via _ROOT_MOTION; legs tuck
    tuck = max(0.0, math.sin(p * 2 * math.pi)) * 0.7
    return {"l_upleg": (-tuck, 0, 0), "r_upleg": (-tuck, 0, 0),
            "l_leg":   ( tuck * 1.2, 0, 0), "r_leg": (tuck * 1.2, 0, 0),
            "l_upperarm": (0, 0,  0.6 * tuck),
            "r_upperarm": (0, 0, -0.6 * tuck)}

def _m_dance(p):
    s1 = math.sin(p * 2 * math.pi * 2)
    s2 = math.cos(p * 2 * math.pi * 2)
    # NOTE (Task #86 fix): head used to rotate on the COS phase (s2) while
    # spine rotates on the SIN phase (s1) — 90 degrees out of phase. Long
    # hair on rp_sophia is LBS-weighted across head/neck/spine2, so every
    # cycle the head and spine transforms swing in opposite directions at
    # their fastest rate simultaneously (sin/cos quadrature), producing
    # the worst-case divergence between the two bone transforms a hair
    # vertex blends between. Live-rendered dance frames showed this as
    # flat, rigid, detached strip-shaped fragments behind the head/neck —
    # classic LBS "candy-wrapper" collapse onto the straight line between
    # two far-apart bone-transformed points, confirmed against the
    # pre-existing dance_check_grid.png top-down diagnostic from the
    # original bug report. Putting head back on the SAME phase as spine
    # (s1, reduced amplitude) keeps a natural head/torso counter-sway
    # without ever letting the two bones race apart at the same instant.
    # (This copy in the ARIA folder\modules\ is the one actually imported at
    # runtime — the earlier edit to the top-level the ARIA folder\aria_motion.py
    # never took effect; ported the same fix here.)
    return {"hips":       (0, 0.25 * s1, 0.12 * s2),
            "spine":      (0, -0.2 * s1, 0.08 * s1),
            "head":       (0, 0.12 * s1, 0),
            "l_upperarm": (0.3 * s2, 0, 1.0 + 0.5 * s1),
            "r_upperarm": (-0.3 * s2, 0, -1.0 + 0.5 * s1),
            "l_forearm":  (0, 0,  0.6 + 0.3 * s2),
            "r_forearm":  (0, 0, -0.6 + 0.3 * s2),
            "l_upleg":    (0.25 * max(0,  s1), 0, 0),
            "r_upleg":    (0.25 * max(0, -s1), 0, 0)}

def _m_walk(p):
    s = math.sin(p * 2 * math.pi * 2)
    # Knee flexion must be IN PHASE with its own leg's forward hip swing
    # (the swinging/airborne leg bends at the knee to clear the ground),
    # and near zero when that leg is swung back (stance/push-off, knee
    # locked straight). Previously this was inverted: the trailing/stance
    # leg got the knee bend and the forward-swinging leg stayed ramrod
    # straight, which reads as "bends the thigh, knee stays straight."
    return {"l_upleg": (0.55 * s, 0, 0),  "r_upleg": (-0.55 * s, 0, 0),
            "l_leg":   (0.6 * max(0,  s), 0, 0),
            "r_leg":   (0.6 * max(0, -s), 0, 0),
            # ankle dorsiflexes a touch on the same swing leg (ground
            # clearance) instead of staying rigidly fixed to the shin
            "l_foot":  (-0.25 * max(0,  s), 0, 0),
            "r_foot":  (-0.25 * max(0, -s), 0, 0),
            "l_upperarm": (-0.45 * s, 0, 0), "r_upperarm": (0.45 * s, 0, 0),
            "spine": (0.05, 0.06 * s, 0)}

def _m_squat(p):
    d = 0.8 * math.sin(p * 2 * math.pi)
    d = max(0.0, d)
    return {"l_upleg": (-d, 0, 0), "r_upleg": (-d, 0, 0),
            "l_leg":   (d * 1.6, 0, 0), "r_leg": (d * 1.6, 0, 0),
            "spine":   (d * 0.3, 0, 0),
            "l_upperarm": (-d * 0.9, 0, 0), "r_upperarm": (-d * 0.9, 0, 0)}

def _m_kick(p):
    k = math.sin(min(p * 2, 1.0) * math.pi)
    return {"r_upleg": (-1.1 * k, 0, 0), "r_leg": (0.4 * k, 0, 0),
            "spine": (-0.15 * k, 0, 0),
            "l_upperarm": (0, 0, 0.5 * k), "r_upperarm": (0, 0, -0.5 * k)}

def _m_arms_up(p):
    r = math.sin(min(p * 2, 1.0) * math.pi * 0.5)
    return {"l_upperarm": (0, 0,  2.6 * r), "r_upperarm": (0, 0, -2.6 * r)}

def _m_stretch(p):
    r = math.sin(p * math.pi)
    return {"l_upperarm": (0, 0,  2.6 * r), "r_upperarm": (0, 0, -2.6 * r),
            "spine": (-0.18 * r, 0, 0), "head": (-0.2 * r, 0, 0)}

def _m_clap(p):
    s = abs(math.sin(p * 2 * math.pi * 2))
    return {"l_upperarm": (1.2, 0,  0.9 - 0.55 * s),
            "r_upperarm": (1.2, 0, -0.9 + 0.55 * s),
            "l_forearm":  (0, 0,  0.8), "r_forearm": (0, 0, -0.8)}

def _m_lookaround(p):
    return {"head": (0.06 * math.sin(p * 2 * math.pi),
                      0.7 * math.sin(p * 2 * math.pi), 0),
            "spine2": (0, 0.2 * math.sin(p * 2 * math.pi), 0)}

# root translation (in normalised units) per motion, fn(phase)->(dx,dy,dz)
_ROOT_MOTION = {
    "jump":  lambda p: (0, 0.35 * max(0.0, math.sin(p * 2 * math.pi)), 0),
    "dance": lambda p: (0, 0.05 * abs(math.sin(p * 2 * math.pi * 2)), 0),
    "walk":  lambda p: (0, 0.04 * abs(math.sin(p * 2 * math.pi * 2)), 0),
}

MOTIONS = {
    "wave":        _m_wave,
    "wave both":   _m_wave_both,
    "spin":        _m_spin,
    "turn":        _m_spin,
    "twirl":       _m_spin,
    "bow":         _m_bow,
    "nod":         _m_nod,
    "shake head":  _m_shake_head,
    "jump":        _m_jump,
    "hop":         _m_jump,
    "dance":       _m_dance,
    "walk":        _m_walk,
    "march":       _m_walk,
    "squat":       _m_squat,
    "crouch":      _m_squat,
    "kick":        _m_kick,
    "arms up":     _m_arms_up,
    "hands up":    _m_arms_up,
    "raise arms":  _m_arms_up,
    "stretch":     _m_stretch,
    "clap":        _m_clap,
    "look around": _m_lookaround,
    "look":        _m_lookaround,
}


def parse_motions(text: str) -> tuple[list, list]:
    """text → ([(name, fn)…] in order of appearance, [unknown verb words])"""
    tl = text.lower()
    found = []
    for name, fn in MOTIONS.items():
        m = re.search(r"\b" + name.replace(" ", r"\s+") + r"\w*", tl)
        if m:
            found.append((m.start(), name, fn))
    found.sort()
    motions = [(n, f) for _, n, f in found]

    # candidate verbs we don't know (gap advisory)
    known = set()
    for n, _ in motions:
        known.update(n.split())
    unknown = []
    verbs = re.findall(
        r"\b(backflip|flip|cartwheel|salute|punch|run|sprint|sit|lie|"
        r"crawl|swim|fly|skip|moonwalk|breakdance|salsa|ballet|spin[\w]*)\b",
        tl)
    for v in verbs:
        if v not in known and not any(v.startswith(k) for k in known):
            unknown.append(v)
    return motions, sorted(set(unknown))


def parse_camera_angle(text: str):
    """Detect a requested camera viewing angle in free text.

    Looks for phrases like "from the side", "side view", "profile view",
    "left side"/"right side" and returns a camera_y angle (radians) to
    use instead of the default front-facing render, plus a CLEANED copy
    of the text with the camera-positioning phrase removed.

    Stripping it matters: phrases like "turn the camera" contain the
    word "turn", which parse_motions() would otherwise misread as a
    request to spin the CHARACTER'S BODY 360° (the "turn"/"spin"/"twirl"
    motion) — exactly the bug where asking for a side-view camera made
    the model do a full body turn and end up facing front again instead
    of holding a side profile.

    Returns (angle_or_None, cleaned_text).
    """
    tl = text.lower()
    angle = None

    side_m = (re.search(r"\b(left|right)\b[^.,;]{0,15}\b(side|profile)\b", tl)
              or re.search(r"\b(side|profile)\b[^.,;]{0,15}\b(left|right)\b", tl)
              or re.search(r"\b(side|profile)\s*(?:view|on|angle)?\b", tl))
    if side_m:
        g = side_m.groups()
        side = "right" if "right" in g else ("left" if "left" in g else None)
        # Either profile satisfies "from her side" — a quarter-turn off
        # the default front-facing angle. A named side mirrors it.
        angle = -math.pi / 2 if side == "right" else math.pi / 2
    elif re.search(r"\bfront(?:al)?\s*(?:view|on)\b|"
                   r"\bface[s]?\s+(?:us|me|the camera)\b", tl):
        angle = math.pi
    elif re.search(r"\bback\b[^.,;]{0,10}\bview\b|\bfrom\s+behind\b", tl):
        angle = 0.0

    cleaned = text
    if angle is not None:
        cleaned = re.sub(
            r"\b(?:turn|rotate|move|position|swing|pan)\w*\s+(?:the\s+)?"
            r"camera\b(?:\s+(?:so|to|that|until)[^,.;]*)?",
            "", cleaned, flags=re.I)
    return angle, cleaned


# ══════════════════════════════════════════════════════════════════════════════
# MOTION RIG — FK + linear-blend skinning
# ══════════════════════════════════════════════════════════════════════════════
def _rot_xyz(rx, ry, rz):
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    Rx = np.array([[1,0,0],[0,cx,-sx],[0,sx,cx]], np.float32)
    Ry = np.array([[cy,0,sy],[0,1,0],[-sy,0,cy]], np.float32)
    Rz = np.array([[cz,-sz,0],[sz,cz,0],[0,0,1]], np.float32)
    M = np.eye(4, dtype=np.float32)
    M[:3, :3] = Rz @ Ry @ Rx
    return M


class MotionRig:
    """A rigged model ARIA can pose from text. Caches skin bake."""

    def __init__(self, fbx_path: str):
        self.fbx = fbx_path
        self.sig = _file_sig(fbx_path)
        self.ok  = False
        self._load()

    def _load(self):
        cache = os.path.join(CACHE_DIR, f"{self.sig}_skin.npz")
        if not os.path.exists(cache):
            print(f"[Motion] baking skeleton/weights for "
                  f"{os.path.basename(self.fbx)}…")
            if not _bake_skin(self.fbx, cache):
                print("[Motion] skin bake failed")
                return
        d = np.load(cache, allow_pickle=True)
        self.names      = list(d["names"])
        self.parents    = d["parents"]
        self.local_rest = d["local_rest"].astype(np.float32)
        self.bone_node  = d["bone_node"]
        self.g2b        = d["g2b"].astype(np.float32)
        self.widx       = d["widx"]
        self.wval       = d["wval"].astype(np.float32)
        self.rest       = d["rest"].astype(np.float32)
        self.sem        = map_semantics(self.names)
        self._zup       = False   # set during neutral-pose calibration
        # topology + texture from aria_anim's topo bake (shared cache)
        try:
            import aria_anim
            am = aria_anim.AnimatedModel(self.fbx)
            if am.load_topology():
                self.tri         = am.tri
                self.vert_colors = am.vert_colors
            else:
                return
        except Exception as e:
            print(f"[Motion] topo via aria_anim failed: {e}")
            return
        # normalisation calibrated from an ACTUAL neutral skinned pose
        # (skinned world space ≠ rest geometry space on many rigs)
        self._centre = np.zeros(3, np.float32)
        self._scale  = 1.0
        neutral = self._pose_raw({})
        ext = neutral.max(0) - neutral.min(0)
        self._zup = bool(ext[2] > ext[1] * 1.5)
        if self._zup:
            neutral = np.stack([neutral[:, 0], neutral[:, 2],
                                 -neutral[:, 1]], 1)
        self._centre = (neutral.max(0) + neutral.min(0)) * 0.5
        self._scale  = float(np.linalg.norm(neutral - self._centre,
                                             axis=1).max())
        self.ok = len(self.sem) >= 6
        miss = [k for k in ("head", "l_upperarm", "r_upperarm")
                if k not in self.sem]
        print(f"[Motion] rig ready: {len(self.sem)} semantic bones mapped"
              + (f" (missing: {miss})" if miss else ""))

    def semantic_report(self) -> str:
        got = sorted(self.sem.keys())
        return f"{len(got)} bones mapped: {', '.join(got)}"

    def _pose_raw(self, joint_rots: dict) -> np.ndarray:
        """FK + LBS → raw world-space vertices (no orientation/normalise)."""
        n = len(self.names)
        local = self.local_rest.copy()
        for semantic, rot in joint_rots.items():
            ni = self.sem.get(semantic)
            if ni is not None:
                local[ni] = local[ni] @ _rot_xyz(*rot)
        # FK chain (parents always come before children in ufbx node order;
        # guard with explicit loop anyway)
        world = np.zeros_like(local)
        for i in range(n):
            p = self.parents[i]
            world[i] = local[i] if p < 0 else world[p] @ local[i]
        # skinning matrices per cluster
        skin_m = np.einsum("kij,kjl->kil",
                            world[self.bone_node], self.g2b)
        # LBS: gather per-vertex top-4
        vh = np.concatenate([self.rest,
                              np.ones((len(self.rest), 1), np.float32)], 1)
        out = np.zeros((len(self.rest), 3), np.float32)
        for j in range(4):
            M = skin_m[self.widx[:, j]]                  # (n,4,4)
            w = self.wval[:, j:j+1]
            out += w * np.einsum("nij,nj->ni", M, vh)[:, :3]
        return out

    def pose(self, joint_rots: dict, root_offset=(0, 0, 0)) -> np.ndarray:
        """Apply {semantic: (rx,ry,rz)} → render-ready vertices."""
        out = self._pose_raw(joint_rots)
        if self._zup:
            out = np.stack([out[:, 0], out[:, 2], -out[:, 1]], 1)
        v = (out - self._centre) / self._scale * 2.0
        v[:, 0] += root_offset[0]
        v[:, 1] += root_offset[1]
        v[:, 2] += root_offset[2]
        return v.astype(np.float32)

    def attach_outfit(self, outfit_path: str) -> bool:
        """Clothe this rig with a garment mesh via skin-weight TRANSFER —
        the same trick 3-D tools use to dress a rigged body without
        manually re-weighting every garment vertex: for each outfit
        vertex, copy the bone weights of whichever body vertex it sits
        closest to in the neutral bind pose. The garment then deforms
        with whatever body part (torso, arm, leg…) it's nearest to —
        no real cloth physics, but it moves with her, not through her.

        Permanently extends self.rest/widx/wval/tri/vert_colors, so any
        later self.pose(...) call animates body + outfit together."""
        if not self.ok:
            return False
        try:
            from aria_studio import _load_mesh_from_file
            ov, of, oc = _load_mesh_from_file(outfit_path)
        except Exception as e:
            print(f"[Motion] outfit load failed: {e}")
            return False
        if ov is None or of is None:
            print(f"[Motion] outfit has no usable mesh: {outfit_path}")
            return False

        neutral = self.pose({})          # oriented, normalised, Y-up verts

        # fit the outfit's bounding box onto the body's (uniform scale
        # by height, then overlay bbox centres) — both meshes already
        # come out of _load_mesh_from_file unit-sphere normalised, so
        # this is a light proportional correction, not a guess from raw units.
        b_lo, b_hi = neutral.min(0), neutral.max(0)
        o_lo, o_hi = ov.min(0), ov.max(0)
        b_h, o_h = float(b_hi[1] - b_lo[1]), float(o_hi[1] - o_lo[1])
        if o_h > 1e-6:
            ov = ov * (b_h / o_h)
            o_lo, o_hi = ov.min(0), ov.max(0)
        ov = ov - (o_lo + o_hi) * 0.5 + (b_lo + b_hi) * 0.5

        # nearest-body-vertex lookup, chunked (no scipy available) —
        # body vertex counts can be 100k+, so query in batches to keep
        # the pairwise-distance temp array small.
        idx = np.empty(len(ov), dtype=np.int64)
        chunk = 200
        for c0 in range(0, len(ov), chunk):
            blk = ov[c0:c0 + chunk]                       # (k,3)
            d2 = ((blk[:, None, :] - neutral[None, :, :]) ** 2).sum(-1)
            idx[c0:c0 + chunk] = d2.argmin(axis=1)

        new_widx = self.widx[idx]
        new_wval = self.wval[idx]

        # undo pose()'s zup-swap + normalise to get the outfit back into
        # self.rest's raw rest-pose space (pose({}) ≈ identity FK, so this
        # is a clean inverse of the transform pose() just applied above)
        raw = ov * self._scale * 0.5 + self._centre
        if self._zup:
            raw = np.stack([raw[:, 0], -raw[:, 2], raw[:, 1]], 1)

        n0 = len(self.rest)
        if oc is None:
            oc = np.tile(np.array([224., 212., 186.], np.float32), (len(ov), 1))
        if self.vert_colors is None:
            self.vert_colors = np.tile(
                np.array([196., 152., 118.], np.float32), (n0, 1))

        self.rest        = np.vstack([self.rest, raw.astype(np.float32)])
        self.widx         = np.vstack([self.widx, new_widx])
        self.wval         = np.vstack([self.wval, new_wval])
        self.tri          = np.vstack(
            [self.tri, of.astype(np.int32) + n0])
        self.vert_colors  = np.vstack(
            [self.vert_colors, oc.astype(np.float32)])
        print(f"[Motion] outfit attached: {os.path.basename(outfit_path)} "
              f"({len(ov)} verts, {len(of)} faces) onto {n0}-vert body")
        return True


# ══════════════════════════════════════════════════════════════════════════════
# HEURISTIC AUTO-RIG — for any model with NO embedded skeleton
# (plain mesh from .obj/.glb/.ply/.stl, or a Gaussian-splat point cloud).
#
# A true ML auto-rigger (Mixamo/RigNet-style) isn't something that can run
# locally with no GPU/training data — this is the agreed trade-off instead:
# place a standard humanoid joint set proportionally from the model's own
# bounding box, skin it by inverse-distance weighting, and reuse exactly
# the same FK+LBS math and MOTIONS library as a real FBX rig. Quality on
# any one model depends on how well its proportions match "average human"
# — that's what the skeleton overlay / draggable-joint editor (separate
# feature) is for: fine-tune limb length/placement per model afterward.
# ══════════════════════════════════════════════════════════════════════════════

# (semantic name, parent name, height-fraction 0=feet..1=head-top,
#  side: 0 centred / +1 "l_" / -1 "r_", side-offset multiplier of the
#  measured half-width at that height band)
_AUTORIG_TEMPLATE = [
    ("hips",        None,         0.50, 0,  0.00),
    ("spine",       "hips",       0.60, 0,  0.00),
    ("spine2",      "spine",      0.72, 0,  0.00),
    ("neck",        "spine2",     0.84, 0,  0.00),
    ("head",        "neck",       0.90, 0,  0.00),
    ("l_shoulder",  "spine2",     0.80, +1, 0.85),
    ("r_shoulder",  "spine2",     0.80, -1, 0.85),
    ("l_upperarm",  "l_shoulder", 0.80, +1, 1.00),
    ("r_upperarm",  "r_shoulder", 0.80, -1, 1.00),
    ("l_forearm",   "l_upperarm", 0.63, +1, 1.05),
    ("r_forearm",   "r_upperarm", 0.63, -1, 1.05),
    ("l_hand",      "l_forearm",  0.47, +1, 1.05),
    ("r_hand",      "r_forearm",  0.47, -1, 1.05),
    ("l_upleg",     "hips",       0.50, +1, 0.45),
    ("r_upleg",     "hips",       0.50, -1, 0.45),
    ("l_leg",       "l_upleg",    0.27, +1, 0.45),
    ("r_leg",       "r_upleg",    0.27, -1, 0.45),
    ("l_foot",      "l_leg",      0.03, +1, 0.45),
    ("r_foot",      "r_leg",      0.03, -1, 0.45),
]


# ══════════════════════════════════════════════════════════════════════════════
# SKELETON RETARGETING (Task #87) — instead of relying solely on the fixed
# fractional guesses in _AUTORIG_TEMPLATE above, prefer copying PROPORTIONS
# from a real, hand-authored skeleton (rp_sophia's 88-bone rig by default)
# onto whatever unrigged model is being auto-rigged — the same idea Mixamo
# uses: a real rig's bone-length ratios are a much better prior for "where
# does the elbow actually sit" than one flat height-fraction tuned on a
# single reference body shape.
#
# This stays a TEMPLATE-LEVEL change only: the derived (frac, side,
# width_k) tuples feed into the exact same slice_stats() placement,
# T-pose detection, geometric pivot refine, and capsule-based LBS skinning
# that HeuristicAutoRig already uses — so retargeting only ever changes
# *where* a joint's proportional starting guess lands, never how skinning,
# posing, the sidecar save/load, or the joint-drag editor work. If the
# reference rig is missing, fails to load, or doesn't have enough
# semantic bones mapped, every caller falls back to the static template
# automatically (see build_auto_rig below) — retargeting is strictly an
# upgrade, never a hard requirement.
# ══════════════════════════════════════════════════════════════════════════════
_REFERENCE_RIG_FBX = os.path.join(MODELS_DIR, "rp_sophia_animated_003_idling.fbx")
_reference_rig_cache: dict = {}


def _get_reference_rig(fbx_path: str = None):
    """Load (and cache) a real rigged FBX to use as a retargeting SOURCE.
    Returns None — never raises — if the file is missing or won't load,
    so callers can fall back to the plain heuristic template."""
    path = fbx_path or _REFERENCE_RIG_FBX
    if not path or not os.path.exists(path):
        return None
    cached = _reference_rig_cache.get(path)
    if cached is not None:
        return cached
    try:
        rig = MotionRig(path)
    except Exception as e:
        print(f"[AutoRig] reference rig load failed ({path}): {e}")
        return None
    if not rig.ok:
        return None
    _reference_rig_cache[path] = rig
    return rig


def _bind_world_positions(rig) -> np.ndarray:
    """Node world-space translations in the rig's BIND pose (no
    joint_rots applied) — the same FK loop _pose_raw() runs internally,
    stopped one step earlier (translation only, before LBS), so the
    result is in the exact same coordinate space as rig.rest."""
    local = rig.local_rest
    n = len(rig.names)
    world = np.zeros_like(local)
    for i in range(n):
        p = rig.parents[i]
        world[i] = local[i] if p < 0 else world[p] @ local[i]
    return world[:, :3, 3].astype(np.float32)


def _derive_retarget_template(source_rig, base_template=_AUTORIG_TEMPLATE):
    """Build a (name, parent, frac, side, width_k) template from a real
    rig's own bind-pose proportions, in the exact format _AUTORIG_TEMPLATE
    uses. `frac` is read off the source rig's actual joint height (as a
    fraction of its own total height) instead of a fixed guess; `width_k`
    is read off how far out (as a fraction of the LOCAL cross-section
    half-width at that height) the source's joint actually sits, instead
    of a fixed guess. The anatomical left/right SIGN (`side`) is kept
    from the base template — both rigs use the same left/right naming
    convention (via map_semantics), but the source rig's own coordinate
    handedness for "which way is +side_axis" isn't guaranteed to match
    the target's, so direction stays a fixed convention while magnitude
    becomes data-driven.

    Any joint the source rig has no semantic match for (sparse/unusual
    rig) keeps its original template entry untouched — a partial source
    rig degrades gracefully rather than failing outright. Returns
    (template, n_matched) so the caller can decide whether enough bones
    matched to be worth using at all.
    """
    pts_src = source_rig.rest
    ext = pts_src.max(0) - pts_src.min(0)
    up_axis, side_axis, depth_axis = (int(a) for a in np.argsort(-ext))
    up_min, up_max = float(pts_src[:, up_axis].min()), float(pts_src[:, up_axis].max())
    height = max(up_max - up_min, 1e-6)
    joint_world = _bind_world_positions(source_rig)

    out, matched = [], 0
    for name, parent, frac0, side0, width_k0 in base_template:
        ni = source_rig.sem.get(name)
        frac, width_k = frac0, width_k0
        if ni is not None:
            jpos = joint_world[ni]
            frac = float(np.clip((jpos[up_axis] - up_min) / height, 0.0, 1.0))
            band = height * 0.07
            lo, hi = jpos[up_axis] - band, jpos[up_axis] + band
            m = (pts_src[:, up_axis] >= lo) & (pts_src[:, up_axis] <= hi)
            if m.sum() < 8:
                m = np.ones(len(pts_src), bool)
            band_pts = pts_src[m]
            half_w = max(float((band_pts[:, side_axis].max() -
                                  band_pts[:, side_axis].min()) * 0.5),
                          height * 0.02)
            if half_w > 1e-6 and side0 != 0:
                side_off = abs(float(jpos[side_axis] -
                                      band_pts[:, side_axis].mean()))
                width_k = side_off / half_w
            matched += 1
        out.append((name, parent, frac, side0, width_k))
    return out, matched


# ══════════════════════════════════════════════════════════════════════════════
# GEOMETRIC PIVOT REFINEMENT — find real joint centres from surface
# curvature, instead of trusting a fixed height-fraction guess.
#
# Reference: a set of hand-annotated photos of one model from front, side,
# and back, marking where each joint's pivot actually sits relative to the
# skin surface:
#   - knees / elbows / wrists: the limb visibly NARROWS at the joint from
#     the front, and (seen from the side) the front bulges convex while
#     the back caves in concave at the same height.
#   - ankles: a bilateral BULGE (the malleoli) just above the foot.
#   - hips: the ball joint sits INBOARD and slightly ABOVE the visible
#     gluteal crease — the crease is a skin fold, not the joint itself.
#   - shoulders: no clean single-surface signal (the deltoid muscle mass
#     obscures it) — left on the proportional estimate.
#
# This pass scans one-sided cross-section bands (so a limb's own profile
# isn't smeared together with its mirror twin or the torso) across a
# window around each joint's proportional estimate, and looks for a
# genuine interior local min/max. If the mesh is too sparse in that band,
# or the window never produces a clean extremum (baggy clothing, low-poly,
# non-humanoid proportions), the refinement is skipped for that joint and
# the original proportional position is kept exactly as-is — this is a
# best-effort nudge, never a hard requirement.
# ══════════════════════════════════════════════════════════════════════════════
_GEOM_REFINE_RULES = {
    "leg":     dict(mode="width_min",  win=0.09),   # knee
    "forearm": dict(mode="width_min",  win=0.08),   # elbow
    "hand":    dict(mode="width_min",  win=0.06),   # wrist
    "foot":    dict(mode="width_max",  win=0.06),   # ankle (malleoli bulge)
    "upleg":   dict(mode="hip_crease", win=0.10),   # hip ball joint
}


def _one_sided_band(pts, up_axis, side_axis, depth_axis, h, half_band, side_sign):
    """Cross-section stats for points within [h-half_band, h+half_band],
    restricted to one side of the body centreline (side_sign +1/-1) so a
    limb's own narrowing/bulge isn't smeared out by its mirror-image
    counterpart or by the torso. Returns None if too few points fall in
    the band (sparse mesh / outside the model's extent) — the caller
    treats None as "no signal here", not zero."""
    m = (pts[:, up_axis] >= h - half_band) & (pts[:, up_axis] <= h + half_band)
    if side_sign > 0:
        m = m & (pts[:, side_axis] >= 0)
    elif side_sign < 0:
        m = m & (pts[:, side_axis] <= 0)
    if m.sum() < 6:
        return None
    bp = pts[m]
    sv, dv = bp[:, side_axis], bp[:, depth_axis]
    depth_centre = float(dv.mean())
    return dict(
        half_w       = float((sv.max() - sv.min()) * 0.5),
        centre_side  = float(sv.mean()),
        depth_centre = depth_centre,
        depth_front  = float(dv.max() - depth_centre),   # protrusion, "front" side
        depth_back   = float(depth_centre - dv.min()),    # protrusion, "back" side
    )


def _scan_band_profiles(pts, up_axis, side_axis, depth_axis, h_centre, height,
                         side_sign, win_frac, n=13):
    """Sample `n` one-sided band profiles across a height window of
    +/-win_frac (in fraction-of-total-height units) centred on h_centre."""
    half_band = height * win_frac / max(n - 1, 1) * 1.5
    out = []
    for k in range(n):
        t = -1.0 + 2.0 * k / max(n - 1, 1)
        h = h_centre + t * win_frac * height
        out.append((h, _one_sided_band(pts, up_axis, side_axis, depth_axis,
                                        h, half_band, side_sign)))
    return out


def _local_extremum(samples, key, want_min):
    """Find a genuine interior local min/max of `key` across `samples`
    (list of (height, profile-or-None)). Returns (height, profile) or
    None if there isn't enough valid data, or the best value sits at the
    edge of the window (inconclusive — likely still inside a neighbouring
    segment, not an actual extremum) rather than strictly between its
    neighbours."""
    valid = [(h, p) for h, p in samples if p is not None]
    if len(valid) < 5:
        return None
    vals = np.array([p[key] for _, p in valid])
    idx = int(np.argmin(vals) if want_min else np.argmax(vals))
    if idx == 0 or idx == len(vals) - 1:
        return None
    lo, hi = vals[idx - 1], vals[idx + 1]
    if want_min and not (vals[idx] < lo and vals[idx] < hi):
        return None
    if (not want_min) and not (vals[idx] > lo and vals[idx] > hi):
        return None
    return valid[idx]


def _detect_and_place_tpose_arm(pts, up_axis, side_axis, depth_axis, height,
                                 shoulder_h, shoulder_side, side_sign,
                                 torso_halfw):
    """The proportional template above places forearm/hand by walking
    DOWN from the shoulder by a fixed height fraction — correct for an
    arms-at-sides rest pose (typical of body scans), where the elbow
    really does sit around waist height. It is badly wrong for a T-pose
    (or A-pose) rigged export — the industry-standard bind pose for FBX
    biped rigs — where the whole arm is held out roughly horizontal at
    shoulder height. In that case the height-fraction guess lands the
    "elbow"/"wrist" joints down near the hip, nowhere near the actual
    arm geometry, which sits far out to the side at shoulder height. The
    capsule skinning then welds almost the entire arm to the upperarm
    bone, so any swing motion (e.g. a walk cycle) flaps the whole rigid
    arm like a wing instead of bending naturally at the elbow — exactly
    the "wings" artifact seen on the 3ds Max ("eve") model's walk render.

    v2: self-calibrating. The template's fixed height-fraction guess for
    "shoulder" can itself be wrong for a raised T/Y/A-pose arm (confirmed
    on the eve.Fbx model: the real armpit/shoulder break sits around
    height-fraction ~0.55-0.58, not the template's assumed 0.80 — likely
    because that bind pose angles the arms up-and-out rather than
    perfectly horizontal). So instead of trusting shoulder_h, this scans
    the whole upper-body height range for where the one-sided
    cross-section width jumps far above the torso baseline, then walks
    the actual outstretched-arm point cloud via its own Euclidean
    principal direction (anchor = nearest-to-centreline arm point, tip =
    farthest point from that anchor) — this tolerates a diagonal Y/A-pose
    arm too, not just a perfectly horizontal T-pose.

    `torso_halfw` must be a ONE-SIDED half-width (e.g. from
    _one_sided_band at hip height with this same side_sign) — comparing
    a one-sided arm measurement against a two-sided torso measurement
    was the original bug here: the two-sided number runs ~2x the
    one-sided number for symmetric geometry, so the detection threshold
    was effectively ~2x too strict and silently never fired.

    Returns None if no such extension is detected (proportional default
    stands).
    """
    up_min = float(pts[:, up_axis].min())
    fracs = np.linspace(0.50, 0.95, 24)
    halfbandh = height * 0.035
    profs = []
    for f in fracs:
        h = up_min + f * height
        p = _one_sided_band(pts, up_axis, side_axis, depth_axis,
                             h, halfbandh, side_sign)
        profs.append(p["half_w"] if p is not None else 0.0)
    profs = np.array(profs)
    baseline = max(float(np.median(profs[:6])), height * 0.02)
    spike = profs > max(baseline * 2.2, height * 0.10)
    if not spike.any():
        return None  # no arm-width spike anywhere — arms-down rest pose

    lo_i = int(np.argmax(spike))
    arm_h_lo = up_min + fracs[lo_i] * height - halfbandh

    m = (pts[:, up_axis] >= arm_h_lo)
    if side_sign > 0:
        m = m & (pts[:, side_axis] >= torso_halfw * 1.2)
    else:
        m = m & (pts[:, side_axis] <= -torso_halfw * 1.2)
    arm_pts = pts[m]
    if len(arm_pts) < 10:
        return None

    sv_abs = np.abs(arm_pts[:, side_axis])
    anchor = arm_pts[np.argmin(sv_abs)].astype(np.float64)
    d = np.linalg.norm(arm_pts - anchor, axis=1)
    tip = arm_pts[np.argmax(d)].astype(np.float64)
    arm_len = float(np.linalg.norm(tip - anchor))
    if arm_len < height * 0.18:
        return None  # too short to be a real outstretched arm

    direction = (tip - anchor) / arm_len

    def at_frac(frac):
        target_pt = anchor + frac * arm_len * direction
        dist = np.linalg.norm(arm_pts - target_pt, axis=1)
        order = np.argsort(dist)
        sel = arm_pts[order[:max(6, len(arm_pts) // 10)]]
        p = sel.mean(axis=0).astype(np.float32)
        rel = sel - sel.mean(axis=0)
        along = rel @ direction
        perp = rel - along[:, None] * direction[None, :]
        halfw = float(np.linalg.norm(perp, axis=1).max()) if len(perp) else height * 0.01
        return p, max(halfw, height * 0.01)

    forearm = at_frac(0.58)
    # WRIST, not fingertips. This used to be at_frac(0.92), which measured
    # out at ~90% of the shoulder->fingertip span — i.e. among the FINGERS.
    # The hand bone therefore started past the palm, so the real hand stayed
    # welded to the forearm while the sliver beyond the joint was stretched,
    # which is what flattened the hand into a spike when the wrist was posed.
    # A human wrist sits at ~78% of shoulder->fingertip; against this
    # function's anchor (which starts outboard of the torso, not at the
    # socket) that corresponds to ~0.80 here.
    hand    = at_frac(0.80)

    # ---- TRUE ARM ROOT (shoulder socket) ----------------------------------
    # The proportional template places the shoulder with
    #     side = centre + half_w * width_k
    # where half_w comes from a HORIZONTAL slice at shoulder height. In a
    # T-pose that slice spans the outstretched ARMS, so half_w is roughly an
    # arm-span rather than a torso width and the "shoulder" lands part-way
    # down the upper arm (measured: 9% along the arm on body_female). The
    # shoulder was never re-placed by the T-pose correction either, so the
    # error survived. Find the socket properly: sweep outward along the side
    # axis — the torso has a large VERTICAL extent, the arm is a thin tube,
    # and the socket is where that extent collapses.
    sv = np.abs(pts[:, side_axis]) * (1.0 if side_sign > 0 else 1.0)
    same = pts[(pts[:, side_axis] * side_sign) > 0]
    shoulder = None
    if len(same) > 50:
        s_abs = np.abs(same[:, side_axis])
        tip_abs = float(s_abs.max())
        exts, xs = [], []
        for fr in np.linspace(0.04, 0.92, 30):
            xv = tip_abs * fr
            band = np.abs(s_abs - xv) < tip_abs * 0.025
            if band.sum() < 25:
                continue
            u = same[band][:, up_axis]
            exts.append(float(np.percentile(u, 97) - np.percentile(u, 3)))
            xs.append(xv)
        if len(exts) >= 4:
            exts = np.array(exts); xs = np.array(xs)
            torso_ext = float(exts.max())
            narrow = np.where(exts < torso_ext * 0.25)[0]
            if len(narrow):
                root_abs = float(xs[narrow[0]])
                # Pull slightly INBOARD: the glenohumeral joint sits inside
                # the deltoid, in the upper torso, not on the arm surface.
                sh_side = root_abs * 0.88 * side_sign
                near_root = arm_pts[np.abs(np.abs(arm_pts[:, side_axis])
                                           - root_abs) < tip_abs * 0.06]
                ref = near_root if len(near_root) >= 5 else arm_pts
                sp = np.zeros(3, np.float32)
                sp[side_axis]  = sh_side
                sp[up_axis]    = float(np.median(ref[:, up_axis]))
                sp[depth_axis] = float(np.median(ref[:, depth_axis]))
                sh_hw = max(float(np.percentile(
                    np.abs(ref[:, up_axis] - sp[up_axis]), 90)), height * 0.01)
                shoulder = (sp, sh_hw)
    return forearm, hand, shoulder


class HeuristicAutoRig(MotionRig):
    """Synthetic humanoid skeleton + skin for a point set with no embedded
    rig. Drop-in compatible with MotionRig — `.pose(joint_rots)` and
    `.sem`/`.semantic_report()` work the same way, so the existing
    MOTIONS library / parse_motions() drives it identically to a real
    FBX rig.

    `points` must already be in the model's final render space — i.e.
    exactly what aria_studio._load_mesh_from_file() returns (mesh verts
    or Gaussian-splat centre positions, unit-sphere normalised). Works
    for both, since it only ever looks at point positions.
    """

    def __init__(self, points: np.ndarray, source_name: str = "model",
                 template=None, retarget_source: str = None):
        self.fbx = None
        self.ok  = False
        self.retarget_source = retarget_source
        self.sig = hashlib.sha1(
            f"autorig|{source_name}|{len(points)}|"
            f"{retarget_source or ''}".encode()).hexdigest()[:12]
        self._points = np.asarray(points, dtype=np.float32)
        self._build(source_name, template=template)

    def _build(self, source_name: str, template=None):
        pts = self._points
        if len(pts) < 16:
            print(f"[AutoRig] {source_name}: too few points to rig")
            return

        ext = pts.max(0) - pts.min(0)
        up_axis, side_axis, depth_axis = (int(a) for a in np.argsort(-ext))
        up_min, up_max = float(pts[:, up_axis].min()), float(pts[:, up_axis].max())
        height = max(up_max - up_min, 1e-6)

        def slice_stats(frac: float, band: float = 0.07):
            lo = up_min + max(0.0, frac - band) * height
            hi = up_min + min(1.0, frac + band) * height
            m = (pts[:, up_axis] >= lo) & (pts[:, up_axis] <= hi)
            if m.sum() < 8:
                m = np.ones(len(pts), bool)        # fallback: whole cloud
            band_pts = pts[m]
            centre  = float(band_pts[:, side_axis].mean())
            half_w  = float((band_pts[:, side_axis].max() -
                              band_pts[:, side_axis].min()) * 0.5)
            depth_c = float(band_pts[:, depth_axis].mean())
            return centre, max(half_w, height * 0.02), depth_c

        names, parents_l, pos, halfw_l = [], [], [], []
        index = {}
        for name, parent, frac, side, width_k in (template or _AUTORIG_TEMPLATE):
            centre, half_w, depth_c = slice_stats(frac)
            p = np.zeros(3, np.float32)
            p[up_axis]    = up_min + frac * height
            p[side_axis]  = centre + side * half_w * width_k
            p[depth_axis] = depth_c
            index[name] = len(names)
            names.append(name)
            parents_l.append(-1 if parent is None else index[parent])
            pos.append(p)
            halfw_l.append(half_w)

        # T-pose / A-pose detection — see _detect_and_place_tpose_arm for
        # why this has to run BEFORE the curvature-based geometric refine
        # (which assumes an arms-down rest pose and would scan the wrong
        # height bands entirely for an outstretched arm).
        tpose_done = set()
        hip_h = up_min + 0.50 * height
        for side_sign, prefix in ((+1, "l_"), (-1, "r_")):
            sh_name = f"{prefix}shoulder"
            if sh_name not in index:
                continue
            sh_i = index[sh_name]
            # one-sided hip half-width (NOT slice_stats, which is two-sided
            # and made the old detection threshold ~2x too strict)
            hip_prof = _one_sided_band(pts, up_axis, side_axis, depth_axis,
                                        hip_h, height * 0.07, side_sign)
            hip_halfw = hip_prof["half_w"] if hip_prof else slice_stats(0.50)[1] * 0.5
            result = _detect_and_place_tpose_arm(
                pts, up_axis, side_axis, depth_axis, height,
                float(pos[sh_i][up_axis]), float(pos[sh_i][side_axis]),
                side_sign, hip_halfw)
            if result is None:
                continue
            (fa_pos, fa_hw), (hd_pos, hd_hw), sh_res = result
            fa_name, hd_name = f"{prefix}forearm", f"{prefix}hand"
            if fa_name in index:
                j = index[fa_name]; pos[j] = fa_pos; halfw_l[j] = fa_hw
                tpose_done.add(fa_name)
            if hd_name in index:
                j = index[hd_name]; pos[j] = hd_pos; halfw_l[j] = hd_hw
                tpose_done.add(hd_name)
            # Re-place the SHOULDER at the measured arm root too. Without
            # this it kept the slice-based template guess, which in a T-pose
            # lands part-way down the upper arm — so the arm pivoted from
            # mid-humerus and tore the mesh no matter how good the weights.
            if sh_res is not None:
                sh_pos, sh_hw = sh_res
                pos[sh_i] = sh_pos
                halfw_l[sh_i] = sh_hw
                tpose_done.add(sh_name)
        if tpose_done:
            print(f"[AutoRig] {source_name}: T-pose arm detected, "
                  f"re-placed {sorted(tpose_done)} along arm extent")

        self._geometric_pivot_refine(pts, up_axis, side_axis, depth_axis,
                                      height, index, pos, halfw_l,
                                      skip=tpose_done)

        self.names      = names
        self.parents    = np.array(parents_l, np.int32)
        self.joint_pos  = np.stack(pos).astype(np.float32)
        self.joint_halfw = np.array(halfw_l, np.float32)
        self.rest       = pts.copy()
        self.sem        = {name: i for i, name in enumerate(names)}
        self._zup       = False
        self._centre    = np.zeros(3, np.float32)
        self._scale     = 1.0
        self.up_axis, self.side_axis, self.depth_axis = (
            up_axis, side_axis, depth_axis)
        # topology (parents only) never changes after build, so the
        # children/leaf lists are computed once here and reused by every
        # _recompute_from_joint_pos() call (joint *positions* may move via
        # the overlay editor, but who-is-whose-child never does).
        n_j = len(names)
        children: list = [[] for _ in range(n_j)]
        for i, p in enumerate(self.parents):
            if p >= 0:
                children[p].append(i)
        self._children = children
        self._leaf      = [i for i in range(n_j) if not children[i]]
        self._recompute_from_joint_pos()
        self.ok = True
        print(f"[AutoRig] {source_name}: {len(names)} joints, {len(pts):,} "
              f"points/verts skinned (heuristic, no embedded skeleton)")

    def _geometric_pivot_refine(self, pts, up_axis, side_axis, depth_axis,
                                 height, index, pos, halfw_l, skip=()):
        """Apply _GEOM_REFINE_RULES to nudge knee/elbow/wrist/ankle/hip
        joints from the proportional estimate already in `pos` to a
        curvature-detected pivot. Mutates `pos`/`halfw_l` IN PLACE for
        whichever joints get a confident match; everything else (and any
        joint where the signal is inconclusive) is left untouched. See
        the module-level comment above _GEOM_REFINE_RULES for the
        reasoning behind each rule.

        `skip` is the set of joint names already placed by
        _detect_and_place_tpose_arm — those scan along the OUTSTRETCHED
        arm's own axis, not an up_axis height band, so re-running the
        ordinary height-band rule on them would clobber a good placement
        with a meaningless scan."""
        for full_name, j in list(index.items()):
            if full_name in skip:
                continue
            for side_sign, prefix in ((+1, "l_"), (-1, "r_")):
                if not full_name.startswith(prefix):
                    continue
                rule = _GEOM_REFINE_RULES.get(full_name[len(prefix):])
                if rule is None:
                    continue
                h_centre = float(pos[j][up_axis])
                samples = _scan_band_profiles(
                    pts, up_axis, side_axis, depth_axis, h_centre, height,
                    side_sign, rule["win"])

                if rule["mode"] in ("width_min", "width_max"):
                    found = _local_extremum(
                        samples, "half_w", want_min=(rule["mode"] == "width_min"))
                    if found is None:
                        continue
                    h, prof = found
                    pos[j][up_axis]    = h
                    pos[j][side_axis]  = prof["centre_side"]
                    pos[j][depth_axis] = prof["depth_centre"]
                    halfw_l[j] = max(prof["half_w"], height * 0.01)

                elif rule["mode"] == "hip_crease":
                    # The glute crease (peak posterior bulge, "depth_back")
                    # is the strongest detectable landmark near the hip —
                    # but per the reference photos it's a skin fold, not
                    # the ball joint. The true pivot is inboard (toward
                    # the body centreline) and slightly above the crease.
                    # These two offset fractions are a qualitative
                    # approximation of that description, not a measured
                    # anatomical constant.
                    found = _local_extremum(samples, "depth_back", want_min=False)
                    if found is None:
                        continue
                    h, prof = found
                    up_offset    = height * 0.045   # "slightly above"
                    inboard_keep = 0.55              # "inboard" — pull toward centreline
                    pos[j][up_axis]    = h + up_offset
                    pos[j][side_axis]  = prof["centre_side"] * inboard_keep
                    pos[j][depth_axis] = prof["depth_centre"]
                    halfw_l[j] = max(prof["half_w"], height * 0.01)

    def _recompute_from_joint_pos(self):
        """Rebuild local_rest / world_rest / inverse-bind / skin weights
        from self.joint_pos against the UNCHANGED self.rest point cloud.
        Called once at build time, and again every time a joint is
        dragged in the skeleton overlay editor. Rest-pose reconstruction
        (pose({})) stays mathematically exact regardless of how the
        joints are placed — only the skin-weight assignment shifts."""
        names, parents, pos, pts = self.names, self.parents, self.joint_pos, self.rest
        n = len(names)
        # Per-joint accumulated WORLD rotation since rest (identity at
        # build). rotate_joint_to() left-multiplies each posed joint's
        # matrix so the pose editor can rotate skin RIGIDLY about each
        # joint — its volume-preserving path — instead of falling back to
        # direction-swing skinning, which flattens terminal bones (hands,
        # feet, head) into a blade. Created once and preserved across the
        # re-fits this method performs on every joint drag.
        if getattr(self, "joint_R", None) is None or len(self.joint_R) != n:
            self.joint_R = np.tile(np.eye(3, dtype=np.float32), (n, 1, 1))
        local_rest = np.zeros((n, 4, 4), np.float32)
        world_rest = np.zeros((n, 4, 4), np.float32)
        for i in range(n):
            local_rest[i] = np.eye(4, dtype=np.float32)
            p = parents[i]
            offset = pos[i] if p < 0 else pos[i] - pos[p]
            local_rest[i][:3, 3] = offset
            world_rest[i] = (local_rest[i] if p < 0
                              else world_rest[p] @ local_rest[i])

        # 1:1 node↔bone mapping; inverse-bind so rest pose is identity
        bone_node = np.arange(n, dtype=np.int32)
        g2b = np.stack([np.linalg.inv(world_rest[i])
                        for i in range(n)]).astype(np.float32)

        # skinning: distance to each BONE's rigid capsule, not distance to
        # joint POINTS. Earlier versions blended by inverse-distance² to
        # the nearest 4 joint *positions*. That has two failure modes:
        #
        #  1. cross-side crossover — both feet sit close together near
        #     the centreline at rest, so a sole-area vertex binds nearly
        #     equally to l_foot AND r_foot; once the legs spread apart
        #     for a walk cycle the vertex gets dragged into a long
        #     "blade" connecting both feet (fixed previously with a
        #     side-axis distance bias, kept below).
        #  2. candy-wrapper bending — a vertex in the MIDDLE of the thigh
        #     is roughly equidistant between the hip joint and the knee
        #     joint, so it blends between l_upleg and l_leg. Those two
        #     bones rotate independently (hip swing vs knee flex), so
        #     the "rigid" thigh visibly shears/twists mid-segment instead
        #     of swinging as one straight rigid piece — exactly the
        #     distorted-leg artifact seen in the side-view walk render.
        #
        # Fix: model each bone as a CAPSULE (a line segment from a joint
        # to its parent — by the FK math in pose(), rotating joint P's
        # own local R only ever swings the rigid subtree FROM P onward,
        # so the physical segment between P and any one of P's children
        # belongs entirely to bone P) and bind each vertex to the nearest
        # capsule's bone, not the nearest joint point. A vertex in the
        # middle of the thigh is now close to the hip→knee capsule the
        # whole way along and far from every other bone's capsule, so it
        # stays (almost) 100% rigid to l_upleg; blending only kicks in
        # within the small zone right at a joint, which is exactly where
        # a real skeleton bends. Leaf bones (head/hands/feet) have no
        # child to anchor a capsule, so they instead get a capture SPHERE
        # at the joint position sized from the model's own local cross-
        # section (joint_halfw) — this is what lets the actual foot/hand/
        # head mesh bind to its own bone (l_foot's ankle-flex rotation)
        # rather than being treated as the tail end of the shin/forearm.
        axis_bias = np.ones(3, np.float32)
        axis_bias[self.side_axis] = 3.0     # ~3x linear distance penalty
        joint_world = world_rest[:, :3, 3]
        pts_s   = pts * axis_bias[None, :]
        joint_s = joint_world * axis_bias[None, :]

        # NOTE on a regression caught by live render inspection: an
        # earlier version of this fix picked the single NEAREST capsule
        # per vertex (hard nearest-bone assignment, like a Voronoi cell)
        # and only blended the top-4 nearest BONES by inverse-square
        # distance. That produces near-binary region boundaries with no
        # gradient across them, which rendered as a faceted, shelf-
        # stepped torso/pelvis and a cone-shaped head — worse than the
        # candy-wrapper bug it was meant to fix. The actual requirement
        # (rigid straight segments, all bend at the joints) doesn't need
        # hard partitioning at all: it just needs each vertex to blend
        # smoothly between a capsule's OWNER bone and its CHILD-joint
        # bone, proportional to how far along the capsule (parameter t,
        # 0 at the parent joint .. 1 at the child joint) the vertex sits.
        # Deep in the middle of a thigh, t is nowhere near 0 or 1, so the
        # vertex stays ~100% rigid on the owner bone; right at a joint,
        # t→0 or t→1 and the weight hands off continuously to the next
        # bone. Blending the K nearest CAPSULES (not bones) by inverse-
        # square distance, each split owner/child by its own t, keeps
        # this continuous everywhere instead of creating hard facets.
        seg_owner, seg_child, seg_d2, seg_t = [], [], [], []

        # Template rigs mark IK/pole helper joints as non-deform: they sit
        # off the body surface or duplicate a real joint's position, so
        # letting them own capsules would steal skin weight from the real
        # bones. None for the plain heuristic rig -> no behavior change.
        deform = getattr(self, "_deform", None)

        def seg_dist_t(a, b):
            ab = b - a
            ab2 = float(ab @ ab)
            if ab2 < 1e-12:
                d2 = ((pts_s - a) ** 2).sum(-1)
                return d2, np.ones(len(pts_s), np.float32)
            t_raw = ((pts_s - a) @ ab) / ab2
            t = np.clip(t_raw, 0.0, 1.0).astype(np.float32)
            closest = a[None, :] + t[:, None] * ab[None, :]
            d2 = ((pts_s - closest) ** 2).sum(-1)
            return d2, t

        for i, p in enumerate(parents):
            if p >= 0:
                if deform is not None and not (deform[i] and deform[p]):
                    continue
                # thigh/shin/upper-arm/forearm/torso segment — owner is
                # the PARENT bone (see FK reasoning above), handing off
                # to the child joint's own bone as t -> 1.
                d2, t = seg_dist_t(joint_s[p], joint_s[i])
                seg_owner.append(p)
                seg_child.append(i)
                seg_d2.append(d2)
                seg_t.append(t)
        for i in self._leaf:
            if deform is not None and not deform[i]:
                continue
            radius = max(self.joint_halfw[i] * 1.6, 1e-4) * axis_bias[self.side_axis]
            d_pt = np.sqrt(((pts_s - joint_s[i]) ** 2).sum(-1))
            d_cap = np.maximum(d_pt - radius, 0.0)
            seg_owner.append(i)
            seg_child.append(i)               # leaf: t fixed at 1, so the
            seg_d2.append(d_cap * d_cap)       # capsule binds wholly to i
            seg_t.append(np.ones(len(pts), np.float32))

        seg_owner = np.array(seg_owner, np.int32)
        seg_child = np.array(seg_child, np.int32)
        seg_d2    = np.stack(seg_d2, axis=1)           # (n_pts, n_capsules)
        seg_t     = np.stack(seg_t,  axis=1)           # (n_pts, n_capsules)

        # NOTE 2 (replaces the compact-support multi-capsule falloff that
        # used to live here): that scheme summed weight over EVERY capsule
        # within its own radius, which still let a vertex split real,
        # non-negligible weight between two capsules whose far (distal)
        # ends rotate independently — e.g. a vertex near the ankle could
        # carry meaningful weight on both the shin capsule (owner=knee
        # bone) and have its t-parameter near 1 (handing toward the ankle
        # bone's OWN extra local rotation). At an extreme stride pose the
        # knee-applied transform and the ankle-applied transform of that
        # SAME rest vertex land far apart (the ankle bone's chain adds an
        # independent local rotation on top), and the weighted blend
        # between two far-apart posed positions is a straight-line average
        # — i.e. exactly the thin, perfectly straight "stilt" stretching
        # past the real foot that live video inspection caught. Any
        # scheme that lets a vertex split real weight across MULTIPLE
        # capsules has this failure mode at large joint angles, no matter
        # how the weight is computed (top-K, inverse-distance, compact
        # support all tried — all three regressed for this reason).
        #
        # The actual fix: a vertex belongs to exactly ONE capsule (the
        # nearest one — plain Voronoi assignment, no top-K of BONES
        # involved so no facet risk), and within that one capsule it only
        # ever blends between that capsule's OWN owner/child bone, using
        # the capsule's rest-pose t-parameter (not distance) in a narrow
        # band right at the distal joint. Deep in a segment (t far from
        # 1) weight is exactly 1.0 on the owner bone — no other bone can
        # contribute, so no blend, no stretch, ever, regardless of pose.
        # Adjacent capsules never create a seam at their shared boundary
        # either: e.g. the thigh capsule (owner=hip, child=knee) and the
        # shin capsule (owner=knee, child=ankle) meet right at the knee
        # joint, where the thigh capsule's t→1 and the shin capsule's
        # t→0 — both converge to ~100% weight on the SAME knee bone
        # exactly at the boundary, so switching which capsule "owns" a
        # vertex there causes no jump in the resulting bone weights.
        nearest_cap = np.argmin(seg_d2, axis=1)                 # (n_pts,)
        rows   = np.arange(len(pts))
        t_sel  = seg_t[rows, nearest_cap]
        owner_b = seg_owner[nearest_cap]
        child_b = seg_child[nearest_cap]

        band = 0.15   # fraction of capsule length, right at the distal
                       # joint, over which authority hands off owner->child
        u = np.clip((t_sel - (1.0 - band)) / band, 0.0, 1.0)
        w_child = u * u * (3.0 - 2.0 * u)        # smoothstep, 0..1
        w_owner = 1.0 - w_child

        w_bone = np.zeros((len(pts), n), np.float32)
        np.add.at(w_bone, (rows, owner_b), w_owner)
        np.add.at(w_bone, (rows, child_b), w_child)

        K = min(4, n)
        nn_idx = np.argpartition(-w_bone, K - 1, axis=1)[:, :K]
        nn_w   = np.maximum(np.take_along_axis(w_bone, nn_idx, axis=1), 0.0)
        wsum2  = nn_w.sum(1, keepdims=True)
        wsum2[wsum2 < 1e-9] = 1.0
        w = nn_w / wsum2
        widx = np.zeros((len(pts), 4), np.int32)
        wval = np.zeros((len(pts), 4), np.float32)
        widx[:, :K] = nn_idx
        wval[:, :K] = w

        self.local_rest = local_rest
        self.world_rest = world_rest
        self.bone_node  = bone_node
        self.g2b        = g2b
        self.widx       = widx
        self.wval       = wval
        # per-point dominant bone — for a future splat-orientation hook
        # (rotating each splat's own ellipsoid to follow its bone)
        self.dominant_bone = nn_idx[np.arange(len(pts)),
                                     np.argmax(w, axis=1)]

    def set_joint_position(self, name: str, xyz) -> bool:
        """Move one joint to a new world-rest position (skeleton-overlay
        drag-to-edit). Descendants move rigidly with it via the FK
        rebuild; the mesh/splat points themselves never change, and
        pose({}) still reconstructs them exactly."""
        idx = self.sem.get(name)
        if idx is None:
            return False
        self.joint_pos[idx] = np.asarray(xyz, np.float32)
        self._recompute_from_joint_pos()
        return True

    def to_sidecar_dict(self) -> dict:
        return {"n_points": int(len(self.rest)),
                "joints": {n: self.joint_pos[i].tolist()
                           for i, n in enumerate(self.names)}}

    def apply_sidecar(self, data: dict) -> bool:
        """Apply previously-saved joint tweaks. Ignored (returns False)
        if the point count doesn't match — the underlying model likely
        changed and the saved positions would no longer make sense."""
        if not data or data.get("n_points") != len(self.rest):
            return False
        changed = False
        for name, xyz in data.get("joints", {}).items():
            i = self.sem.get(name)
            if i is not None:
                self.joint_pos[i] = np.asarray(xyz, np.float32)
                changed = True
        if changed:
            self._recompute_from_joint_pos()
        return changed

    @staticmethod
    def sidecar_path_for(model_path: str) -> str:
        return model_path + ".autorig_sidecar.json"

    def save_sidecar(self, model_path: str):
        try:
            with open(self.sidecar_path_for(model_path), "w") as f:
                json.dump(self.to_sidecar_dict(), f, indent=1)
        except Exception as e:
            print(f"[AutoRig] sidecar save failed: {e}")

    def load_sidecar(self, model_path: str) -> bool:
        path = self.sidecar_path_for(model_path)
        if not os.path.exists(path):
            return False
        try:
            with open(path) as f:
                data = json.load(f)
            return self.apply_sidecar(data)
        except Exception as e:
            print(f"[AutoRig] sidecar load failed: {e}")
            return False

    def semantic_report(self) -> str:
        if not self.ok:
            return "auto-rig failed — too few points"
        if self.retarget_source:
            return (f"{len(self.names)} joints mapped (skeleton "
                    f"retargeted from {self.retarget_source}'s real rig, "
                    f"proportionally scaled — no embedded skeleton on "
                    f"this model)")
        return (f"{len(self.names)} joints mapped (heuristic auto-rig, "
                f"proportional placement — no embedded skeleton)")

    def pose(self, joint_rots: dict, root_offset=(0, 0, 0)) -> np.ndarray:
        """Points are already in final render space (unit-sphere
        normalised by the loader) — unlike MotionRig, skip the extra
        centre/scale/2x calibration that's specific to baked FBX rigs."""
        out = self._pose_raw(joint_rots).copy()
        out[:, 0] += root_offset[0]
        out[:, 1] += root_offset[1]
        out[:, 2] += root_offset[2]
        return out.astype(np.float32)


def build_auto_rig(points: np.ndarray, source_name: str = "model",
                    model_path: str = None,
                    reference_fbx: str = None) -> "HeuristicAutoRig | None":
    """Convenience factory: build a skeleton for any point set with no
    embedded rig, or return None if there aren't enough points to make a
    sensible one.

    Prefers RETARGETING a real rigged FBX's skeleton proportions onto
    this model (Task #87 — same idea Mixamo uses: scale a real rig's
    bone-length ratios onto the target instead of guessing fixed height
    fractions) when a usable reference rig is available; falls back to
    the plain _AUTORIG_TEMPLATE heuristic automatically if no reference
    rig loads, or if too few of its bones have a usable semantic match.
    Either way the result is a normal HeuristicAutoRig — same `.pose()`,
    `.sem`, sidecar save/load, and joint-drag editing behaviour.

    If `model_path` is given and a `<model_path>.autorig_sidecar.json`
    file exists with a matching point count, any manually-tweaked joint
    positions saved from the skeleton overlay editor are applied — this
    works identically regardless of which template built the rig."""
    rig = None
    ref_rig = _get_reference_rig(reference_fbx)
    if ref_rig is not None:
        template, matched = _derive_retarget_template(ref_rig)
        if matched >= 6:        # enough real semantic joints to trust it
            ref_name = os.path.splitext(os.path.basename(ref_rig.fbx))[0]
            cand = HeuristicAutoRig(points, source_name, template=template,
                                     retarget_source=ref_name)
            if cand.ok:
                rig = cand
                print(f"[AutoRig] {source_name}: retargeted skeleton "
                      f"proportions from {ref_name} "
                      f"({matched}/{len(template)} joints matched)")
    if rig is None:
        rig = HeuristicAutoRig(points, source_name)
    if rig.ok and model_path:
        if rig.load_sidecar(model_path):
            print(f"[AutoRig] {source_name}: applied saved joint tweaks "
                  f"from sidecar")
    return rig if rig.ok else None


# ═══════════════════════════════════════════════════════════════════════
# 118-BONE TEMPLATE RIG (fixed-pivot pose rig) — keep in sync with the
# copy in the ARIA folder\aria_motion.py (the app can import either, depending
# on sys.path order at first import).
#
# A real humanoid skeleton (119 joints / 118 bones, extracted from the
# DAZ-style rig in uploads_files_6978041_Girl.fbx into
# assets/models/rig_template_118.json) fitted onto ANY loaded model:
# the template's major pivots (shoulders, elbows, wrists, hips, knees,
# ankles, spine, neck, head) snap to the landmarks HeuristicAutoRig
# detects on the mesh, and every other joint (fingers, toes, jaw, eyes,
# collars, ...) is carried along by a per-region frame so bone LENGTH
# RATIOS from the template are preserved, just rescaled to this model's
# own limb lengths.
#
# Pose editing on this rig is ROTATION-ONLY (rotate_joint_to): dragging
# a joint swings it in an arc about its parent pivot and FK-carries all
# descendants. Bone lengths are mathematically invariant, so the mesh
# always stays the same distance from every pivot.
# ═══════════════════════════════════════════════════════════════════════

# Prefer the artist-made "EMILY" belly-dancer rig (the user's pick — a clean
# 64-bone humanoid, renamed to this fitter's convention) when present,
# falling back to the 118-bone extracted rig. Both are drop-in templates.
def _pick_template_rig():
    cands = []
    for base in (os.path.join(_BASE, "modules", "assets", "models"), MODELS_DIR):
        cands += [os.path.join(base, "rig_template_emily.json"),
                  os.path.join(base, "rig_template_118.json")]
    for p in cands:
        if os.path.exists(p):
            return p
    return os.path.join(MODELS_DIR, "rig_template_118.json")

TEMPLATE_RIG_PATH = _pick_template_rig()

# template joint  ->  heuristic landmark that anchors it
_TEMPLATE_ANCHORS = {
    "hip":      "hips",
    "abdomen":  "spine",
    "chest":    "spine2",
    "neck":     "neck",
    "head":     "head",
    # NOTE: lShldr/rShldr and the collars are NOT anchored to the
    # heuristic's l_upperarm/l_shoulder — on T-pose models those land
    # mid-arm (the 0.80-height slice half-width spans the outstretched
    # arms). Shoulder balls are derived from the elbow+wrist detections
    # in _build; collars ride the torso region.
    "lForeArm": "l_forearm",   "rForeArm": "r_forearm",    # elbows
    "lHand":    "l_hand",      "rHand":    "r_hand",       # wrists
    "lThigh":   "l_upleg",     "rThigh":   "r_upleg",      # ball joints
    "lShin":    "l_leg",       "rShin":    "r_leg",        # knees
    "lFoot":    "l_foot",      "rFoot":    "r_foot",       # ankles
}


def _rot_between(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Minimal rotation matrix taking unit vector a to unit vector b."""
    a = np.asarray(a, np.float64); b = np.asarray(b, np.float64)
    v = np.cross(a, b); c = float(a @ b)
    if c > 1.0 - 1e-12:
        return np.eye(3, dtype=np.float32)
    if c < -1.0 + 1e-9:            # antiparallel: rotate 180° about any ⟂
        p = np.array([1.0, 0, 0]) if abs(a[0]) < 0.9 else np.array([0, 1.0, 0])
        axis = np.cross(a, p); axis /= np.linalg.norm(axis)
        return (2.0 * np.outer(axis, axis) - np.eye(3)).astype(np.float32)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    R = np.eye(3) + K + K @ K * (1.0 / (1.0 + c))
    return R.astype(np.float32)


def _frame_map(t1, t2, m1, m2) -> np.ndarray:
    """Rotation mapping template directions (t1 primary, t2 secondary)
    onto model directions (m1, m2) via Gram-Schmidt frames."""
    def basis(p, s):
        p = np.asarray(p, np.float64); p = p / max(np.linalg.norm(p), 1e-12)
        s = np.asarray(s, np.float64)
        s = s - (s @ p) * p
        n = np.linalg.norm(s)
        if n < 1e-9:               # degenerate secondary: pick any ⟂
            s = np.array([1.0, 0, 0]) if abs(p[0]) < 0.9 else np.array([0, 1.0, 0])
            s = s - (s @ p) * p; n = np.linalg.norm(s)
        s = s / n
        return np.stack([p, s, np.cross(p, s)], axis=1)   # columns
    Bt = basis(t1, t2); Bm = basis(m1, m2)
    return (Bm @ Bt.T).astype(np.float32)


class TemplateRig118(HeuristicAutoRig):
    """118-bone template skeleton fitted to an arbitrary humanoid mesh.

    Drop-in compatible with HeuristicAutoRig (.sem/.names/.parents/
    .joint_pos/.widx/.wval/.pose()/save_sidecar()), plus:
      .is_template / .fk_propagates  — feature flags for the pose editor
      .deform                        — bool per joint (IK helpers False)
      .rotate_joint_to(name, xyz)    — fixed-pivot rotation drag
    """
    is_template   = True
    fk_propagates = True

    def __init__(self, points: np.ndarray, source_name: str = "model",
                 template_path: str = None):
        self.fbx = None
        self.ok = False
        self.sig = hashlib.sha1(
            f"tmpl118|{source_name}|{len(points)}".encode()).hexdigest()[:12]
        self._points = np.asarray(points, dtype=np.float32)
        try:
            with open(template_path or TEMPLATE_RIG_PATH) as f:
                self._template = json.load(f)
        except Exception as e:
            print(f"[TemplateRig] template load failed: {e}")
            return
        self._build(source_name)

    def _build(self, source_name: str):
        pts = self._points
        if len(pts) < 16:
            print(f"[TemplateRig] {source_name}: too few points")
            return

        # 1. landmark detection — reuse the heuristic rig's placement,
        #    with its (expensive, 19-bone) skinning pass stubbed out.
        class _LandmarksOnly(HeuristicAutoRig):
            def _recompute_from_joint_pos(self):
                pass
        try:
            lm = _LandmarksOnly(pts, source_name)
        except Exception as e:
            print(f"[TemplateRig] landmark detection failed: {e}")
            return
        if not getattr(lm, "ok", False):
            print(f"[TemplateRig] {source_name}: no humanoid landmarks")
            return
        lm_pos = {n: lm.joint_pos[i].astype(np.float64)
                  for n, i in lm.sem.items()}

        tj    = self._template["bones"]
        order = self._template["order"]
        t_pos = {n: np.array(tj[n]["head"], np.float64) for n in order}
        t_par = {n: tj[n]["parent"] for n in order}
        t_def = {n: bool(tj[n].get("deform", True)) for n in order}

        # 2. model-space global frame from the landmark rig's axes
        up  = np.zeros(3); up[lm.up_axis] = 1.0
        # heuristic places l_* joints at POSITIVE side offsets -> +side = left
        left = np.zeros(3); left[lm.side_axis] = 1.0
        # forward: toes stick out in front of the ankles — compare the
        # depth centre of the lowest 8% of the body to the whole body's
        h = pts[:, lm.up_axis]
        lo_m = h <= (h.min() + 0.08 * (h.max() - h.min()))
        fsign = float(np.sign(pts[lo_m, lm.depth_axis].mean()
                              - pts[:, lm.depth_axis].mean()) or 1.0)
        fwd = np.zeros(3); fwd[lm.depth_axis] = fsign
        # template: +x = character's left, +y = up, +z = forward
        Mg = np.stack([left, up, fwd], axis=1).astype(np.float32)

        def t_len(a, b): return float(np.linalg.norm(t_pos[a] - t_pos[b]))
        def m_len(a, b): return float(np.linalg.norm(lm_pos[a] - lm_pos[b]))
        s_torso = m_len("hips", "neck") / max(t_len("hip", "neck"), 1e-9)

        # 3. anchored joints snap to their landmarks
        fitted = {t: lm_pos[l].copy() for t, l in _TEMPLATE_ANCHORS.items()}

        # 3b. shoulder ball joints. Two placement strategies, each good for
        # one arm pose, chosen by how vertical the forearm hangs:
        #   • T-pose  (arm ≈ horizontal): the heuristic l_shoulder landmark
        #     sits far out on the outstretched arm, so instead walk inboard
        #     from the reliable elbow along the arm axis by the template's
        #     scaled upper-arm length.
        #   • A-pose / arms-down (arm ≈ vertical): extrapolating the forearm
        #     direction overshoots (forearm and upper-arm point different
        #     ways once the arm bends down), landing the shoulder halfway
        #     down the arm. Here the heuristic's own l_shoulder landmark —
        #     the arm-root torso slice — is far more accurate.
        # (Earlier builds always extrapolated, which put A-pose shoulders
        # ~0.45 units off the mesh — the "dots all over the place" bug.)
        up_v = np.zeros(3); up_v[lm.up_axis] = 1.0
        for side in ("l", "r"):
            sh, el, wr = f"{side}Shldr", f"{side}ForeArm", f"{side}Hand"
            me, mw_ = f"{side}_forearm", f"{side}_hand"
            lm_sh = f"{side}_shoulder"
            arm = lm_pos[me] - lm_pos[mw_]
            alen = float(np.linalg.norm(arm))
            vertical = abs(float(arm @ up_v) / alen) if alen > 1e-9 else 1.0
            if alen > 1e-9 and vertical < 0.5:
                # horizontal forearm → T-pose → extrapolate from elbow
                s_arm = m_len(me, mw_) / max(t_len(el, wr), 1e-9)
                fitted[sh] = lm_pos[me] + arm / alen * (t_len(sh, el) * s_arm)
            elif lm_sh in lm_pos:
                # arm hangs → trust the torso arm-root landmark
                fitted[sh] = lm_pos[lm_sh].copy()
            elif alen > 1e-9:
                s_arm = m_len(me, mw_) / max(t_len(el, wr), 1e-9)
                fitted[sh] = lm_pos[me] + arm / alen * (t_len(sh, el) * s_arm)
            else:
                fitted[sh] = lm_pos[me].copy()

        # 3c. GEOMETRY-BASED elbow/wrist centring. The height-band
        # heuristic gets arm joints NEAR the limb but often a limb-radius
        # off its axis (A-pose elbows landed d≈0.15 off the mesh; wrists
        # d≈0.14). Re-centre each on the centroid of the mesh points
        # surrounding its station along the limb:
        #   • elbow — points in a tube around the shoulder→wrist line,
        #     within ±8% of the elbow's projection along it;
        #   • wrist — same but along the (refined) elbow→wrist direction,
        #     with a wider lateral net since a bent arm puts the hand
        #     fully off the original axis.
        # Verified offline: Katie A-pose elbow 0.153→0.010, wrist
        # 0.137→0.004; body_female T-pose unchanged (≤0.037).
        def _centre_on_limb(a, target, axis_end, frac_band, lat_frac):
            a32 = a.astype(np.float32)
            axis = (axis_end - a).astype(np.float32)
            L = float(np.linalg.norm(axis))
            if L < 1e-6:
                return target, False
            axis = axis / L
            rel = pts - a32
            proj = rel @ axis
            lat = np.linalg.norm(rel - proj[:, None] * axis[None, :], axis=1)
            t_j = float((target.astype(np.float32) - a32) @ axis)
            band = ((np.abs(proj - t_j) < frac_band * L)
                    & (lat < lat_frac * L)
                    & (proj > -0.05 * L) & (proj < 1.25 * L))
            if int(band.sum()) >= 12:
                return pts[band].mean(axis=0).astype(np.float64), True
            return target, False

        for side in ("l", "r"):
            sh, el, wr = f"{side}Shldr", f"{side}ForeArm", f"{side}Hand"
            fitted[el], _ = _centre_on_limb(
                fitted[sh], fitted[el], fitted[wr], 0.08, 0.20)
            new_wr, ok = _centre_on_limb(
                fitted[el], fitted[wr],
                fitted[wr] + (fitted[wr] - fitted[el]), 0.12, 0.45)
            if not ok:
                new_wr, _ = _centre_on_limb(
                    fitted[el], fitted[wr],
                    fitted[wr] + (fitted[wr] - fitted[el]), 0.20, 0.80)
            fitted[wr] = new_wr

        # root: on the floor directly under the hip
        f_root = fitted["hip"].copy()
        f_root[lm.up_axis] = float(pts[:, lm.up_axis].min())
        fitted["root"] = f_root

        # Snapshot of the ANCHORED joints — region_of must test against
        # this, not the growing `fitted` dict, or joints placed earlier
        # in the fill loop would terminate the walk and send their own
        # descendants to the global/torso region (that bug put fingers
        # and toes at torso scale, well past the mesh).
        anchors0 = frozenset(fitted)

        # 4. per-region frames for everything else
        def region_of(name):
            n = name
            while n is not None:
                if n in ("lHand", "rHand", "lFoot", "rFoot", "head"):
                    return n
                if n in anchors0:
                    return "global"
                n = t_par[n]
            return "global"

        regions = {}
        for side in ("l", "r"):
            wrist, elbow = f"{side}Hand", f"{side}ForeArm"
            mw = ("l_hand", "l_forearm") if side == "l" else ("r_hand", "r_forearm")
            R = _frame_map(t_pos[wrist] - t_pos[elbow], [0, 0, 1],
                           lm_pos[mw[0]] - lm_pos[mw[1]], fwd)
            # hand scale: measure the mesh's ACTUAL extent past the wrist
            # along the arm axis (98th pct of a tube of points around the
            # hand), so fingers end where this model's fingers end. Falls
            # back to the forearm-length ratio when the mesh has no hand.
            s = m_len(*mw) / max(t_len(wrist, elbow), 1e-9)
            try:
                adir = (lm_pos[mw[0]] - lm_pos[mw[1]]).astype(np.float32)
                adir /= max(float(np.linalg.norm(adir)), 1e-12)
                rel   = pts - lm_pos[mw[0]].astype(np.float32)
                t_prj = rel @ adir
                lat   = np.linalg.norm(rel - t_prj[:, None] * adir[None, :],
                                        axis=1)
                armlen = m_len(mw[1], mw[0])
                hsel = (t_prj > 0) & (lat < 0.6 * armlen)
                t_hand = t_len(wrist, f"{side}Mid3_end")
                if int(hsel.sum()) > 50 and t_hand > 1e-9:
                    s = float(np.percentile(t_prj[hsel], 98)) / t_hand
            except Exception:
                pass
            regions[wrist] = (wrist, R, s)
            ankle = f"{side}Foot"
            mk = ("l_foot", "l_leg") if side == "l" else ("r_foot", "r_leg")
            s_leg = m_len(*mk) / max(t_len(ankle, f"{side}Shin"), 1e-9)
            # foot scale: measure the mesh's actual forward extent past
            # the ankle (toe tips), like the hand — only ever shrinks,
            # so template feet can't poke out in front of short feet.
            try:
                hgt = float(pts[:, lm.up_axis].max() - pts[:, lm.up_axis].min())
                ank = lm_pos[mk[0]].astype(np.float32)
                low = pts[pts[:, lm.up_axis] < ank[lm.up_axis] + 0.05 * hgt]
                fproj = (low - ank) @ fwd.astype(np.float32)
                t_fwd = float((t_pos[f"{side}BigToe_end"] - t_pos[ankle])
                              @ np.array([0.0, 0.0, 1.0]))
                if len(fproj) > 50 and t_fwd > 1e-9 and float(fproj.max()) > 0:
                    s_meas = float(np.percentile(fproj[fproj > 0], 98)) / t_fwd
                    s_leg = min(s_leg, s_meas)
            except Exception:
                pass
            regions[ankle] = (ankle, Mg, s_leg)
        R_head = _frame_map(t_pos["head"] - t_pos["neck"], [0, 0, 1],
                            lm_pos["head"] - lm_pos["neck"], fwd)
        s_head = m_len("head", "neck") / max(t_len("head", "neck"), 1e-9)
        regions["head"]   = ("head", R_head, s_head)
        regions["global"] = (None, Mg, s_torso)

        def nearest_fitted_ancestor(name):
            n = t_par[name]
            while n is not None and n not in fitted:
                n = t_par[n]
            return n if n is not None else "hip"

        for name in order:                      # order = hierarchy depth order
            if name in fitted:
                continue
            reg = region_of(name)
            anchor_t, R, s = regions[reg]
            if anchor_t is None:                # global region
                anchor_t = nearest_fitted_ancestor(name)
            base = fitted.get(anchor_t)
            if base is None:                    # anchor itself unfitted yet
                anchor_t = nearest_fitted_ancestor(name)
                base = fitted[anchor_t]
            off = (t_pos[name] - t_pos[anchor_t]).astype(np.float32)
            fitted[name] = base + (R @ off) * s

        # 5. assemble rig arrays in template order
        names = list(order)
        index = {n: i for i, n in enumerate(names)}
        parents_l = [(-1 if t_par[n] is None else index[t_par[n]]) for n in names]
        self.names     = names
        self.parents   = np.array(parents_l, np.int32)
        self.joint_pos = np.stack([fitted[n] for n in names]).astype(np.float32)
        self.rest      = pts.copy()
        self.sem       = {n: i for i, n in enumerate(names)}
        self._zup      = False
        self._centre   = np.zeros(3, np.float32)
        self._scale    = 1.0
        self.up_axis, self.side_axis, self.depth_axis = (
            lm.up_axis, lm.side_axis, lm.depth_axis)
        self._deform   = np.array([t_def[n] for n in names], bool)
        self.deform    = self._deform

        n_j = len(names)
        children: list = [[] for _ in range(n_j)]
        for i, p in enumerate(self.parents):
            if p >= 0:
                children[p].append(i)
        self._children = children
        self._leaf     = [i for i in range(n_j) if not children[i]]

        # leaf capture-sphere radius. Used to be "half the distance to
        # the parent joint", on the assumption a leaf's parent bone is
        # always a short terminal segment (true for finger/toe tips).
        # That's false for lFoot/rFoot: their "parent" bone is the WHOLE
        # SHIN, so the old formula measured half the shin length (0.473
        # on body_female.fbx) as the foot's capture radius. After the
        # 1.6x expansion + 3x side-axis bias applied in
        # _recompute_from_joint_pos, that produced a sphere with radius
        # 1.135 -- 64% of the model's total height, centred at the
        # ankle -- confirmed by direct measurement (_diagnose_bf_leaves.py
        # / _diagnose_bf_capsules.py). That single sphere swallowed most
        # of the pelvis/thigh region on both sides (every hip-height test
        # vertex bound 100% to "lFoot" regardless of which leg it was on
        # -- the reported "drag one leg, both legs move" bug) and reached
        # as far as the chest/shoulder area, winning against the correct
        # torso capsules by a hair (the reported torso crumpling).
        #
        # Fix: measure the leaf's TRUE local half-width from the model's
        # own nearby surface (its N nearest mesh vertices) instead of
        # inferring it from an unrelated bone's length. Verified against
        # body_female.fbx (_probe_leaf_fix.py): fingertip/jaw leaves --
        # already correct -- barely move (~0.5-1% of height either way);
        # lFoot/rFoot drop from 13.4% to ~1.0% of height, right in line
        # with the other extremities instead of dwarfing the whole body.
        NEAR_N = 300
        halfw = np.empty(n_j, np.float32)
        height = float(pts[:, self.up_axis].max() - pts[:, self.up_axis].min())
        for i in range(n_j):
            d_local = np.linalg.norm(pts - self.joint_pos[i], axis=1)
            k = min(NEAR_N, len(d_local))
            nearest = np.partition(d_local, k - 1)[:k]
            halfw[i] = max(float(np.percentile(nearest, 60)), height * 0.005)
        self.joint_halfw = halfw

        # Snap the arm chain onto measured anatomy BEFORE skinning. The
        # template fit derives arm joints from template proportions, which
        # overrode the landmark rig's T-pose correction entirely — so any
        # fix applied there silently had no effect here.
        try:
            self._anatomical_arm_snap(pts, source_name)
        except Exception as _e:
            print(f"[TemplateRig] arm snap skipped: {_e}")
        try:
            self._anatomical_hip_snap(pts, source_name)
        except Exception as _e:
            print(f"[TemplateRig] hip snap skipped: {_e}")

        self._recompute_from_joint_pos()
        self.ok = True
        n_bones = int((self.parents >= 0).sum())
        print(f"[TemplateRig] {source_name}: {n_j} joints / {n_bones} bones "
              f"fitted from template, {len(pts):,} points skinned")

    # ── anatomical arm placement ─────────────────────────────────────────
    # Calibrated against joint positions marked by hand on a real character
    # (back view, T-pose). Measured against the fingertip half-span:
    #     shoulder ball joint  0.136   elbow 0.559   wrist 0.798
    # The template fit was putting them at 0.36 / 0.65 / 0.93 — the shoulder
    # a third of the way down the humerus and the "wrist" out among the
    # fingers, so the arm pivoted from mid-upper-arm and the hand flattened
    # into a spike no matter how good the skin weights were.
    #
    # Expressed against landmarks the code can measure on any mesh:
    #   ARM ROOT (where the torso's vertical extent collapses to arm-sized)
    #   and FINGERTIP (furthest vertex along the side axis).
    #     shoulder = 0.45 * arm_root      (inboard — the ball joint sits
    #                                      INSIDE the torso, not on the arm)
    #     elbow    = root + 0.37 * (tip - root)
    #     wrist    = root + 0.71 * (tip - root)
    _ARM_SHOULDER_OF_ROOT = 0.45
    _ARM_ELBOW_FRAC       = 0.37
    _ARM_WRIST_FRAC       = 0.71

    def _anatomical_arm_snap(self, pts, source_name="model"):
        S, U, D = self.side_axis, self.up_axis, self.depth_axis
        moved = []
        for side, sgn in (("l", 1.0), ("r", -1.0)):
            same = pts[(pts[:, S] * sgn) > 0]
            if len(same) < 200:
                continue
            s_abs = np.abs(same[:, S])
            tip = float(s_abs.max())
            # sweep outward: torso has a big vertical extent, arm is a tube
            xs, exts = [], []
            for fr in np.linspace(0.04, 0.92, 30):
                xv = tip * fr
                band = np.abs(s_abs - xv) < tip * 0.025
                if band.sum() < 25:
                    continue
                u = same[band][:, U]
                exts.append(float(np.percentile(u, 97) - np.percentile(u, 3)))
                xs.append(xv)
            if len(exts) < 4:
                continue
            exts = np.array(exts); xs = np.array(xs)
            narrow = np.where(exts < exts.max() * 0.25)[0]
            if not len(narrow):
                continue
            root = float(xs[narrow[0]])
            span = tip - root
            if span <= 1e-6:
                continue
            arm = same[s_abs > root]
            if len(arm) < 30:
                continue
            arm_u = float(np.median(arm[:, U]))
            arm_d = float(np.median(arm[:, D]))

            targets = {
                f"{side}Shldr":   root * self._ARM_SHOULDER_OF_ROOT,
                f"{side}ForeArm": root + self._ARM_ELBOW_FRAC * span,
                f"{side}Hand":    root + self._ARM_WRIST_FRAC * span,
            }
            for nm, side_val in targets.items():
                i = self.sem.get(nm)
                if i is None:
                    continue
                p = self.joint_pos[i].copy()
                p[S] = side_val * sgn
                # keep arm joints on the arm's own axis line
                if nm != f"{side}Shldr":
                    seg = arm[np.abs(np.abs(arm[:, S]) - side_val) < tip * 0.05]
                    if len(seg) >= 5:
                        p[U] = float(np.median(seg[:, U]))
                        p[D] = float(np.median(seg[:, D]))
                else:
                    p[U] = arm_u
                    p[D] = arm_d
                self.joint_pos[i] = p.astype(np.float32)
                moved.append(nm)
        if moved:
            print(f"[TemplateRig] {source_name}: arm joints snapped to "
                  f"measured anatomy -> {sorted(set(moved))}")

    # ── anatomical hip-socket placement ──────────────────────────────────
    # The template fit put the hip chain in two wrong places at once:
    #
    #  1. lHipJ / rHipJ — the joints that lThigh rotates ABOUT, i.e. the
    #     actual ball-joint pivot for a leg swing — were left sitting on
    #     top of the pelvis root, ON THE BODY MIDLINE. Swinging a leg
    #     therefore pivoted it about the centre of the body instead of
    #     about the hip socket, which drags the whole upper thigh across
    #     the crotch and smears it (the "noodle" leg).
    #  2. lThigh / rThigh were ASYMMETRIC — measured on body_female.fbx at
    #     (+0.0599, 0.8472) and (-0.0527, 0.8177): 7mm apart laterally and
    #     30mm apart vertically. A pelvis is symmetric; one leg pivoting
    #     3cm lower than the other is a straight bug.
    #
    # Calibrated against sockets marked by hand on a real character (back
    # view, T-pose), expressed against landmarks measurable on any mesh —
    # the CROTCH (highest level where the two legs still separate) and the
    # PELVIS WIDTH just above it:
    #     socket lateral = 0.20 * pelvis_width   from the midline
    #     socket height  = crotch + 0.53 * pelvis_width
    # On body_female.fbx that reproduces the marked socket (0.075, 0.935)
    # to within a millimetre, and independently agrees with the standard
    # anthropometric figure for hip-joint centre height (~0.52 * stature;
    # 0.935 / 1.770 = 0.528).
    _HIP_LATERAL_OF_PELVIS_W = 0.20
    _HIP_RISE_OF_PELVIS_W    = 0.53
    # lThigh is kept a short way down the femur from the socket so it is a
    # distinct point (a zero-length bone makes rotate_joint_to degenerate).
    _HIP_THIGH_DOWN_FRAC     = 0.08

    @staticmethod
    def _find_crotch(pts, S, U, D, lo_u, H):
        """Height of the crotch — the level where the two legs merge.

        The obvious implementation ("highest level where a gap splits the
        silhouette in two") is wrong on most characters: an A-pose or
        arms-down model has a gap between arm and ribcage at hip height,
        and a T-pose has one at the armpit, so the "crotch" is found up at
        the chest. Measured across the converted-model library that put the
        hip socket at 0.90-0.93 of body height, outside the mesh entirely.

        So TRACK THE LEGS UPWARD FROM THE FEET instead. Seed one cluster
        per side at the bottom of the mesh (unambiguously feet), then walk
        up in thin slices keeping only vertices near the previous slice's
        centre. An arm can never join a cluster seeded at a foot, whatever
        the pose; and because each cluster follows its own centre rather
        than a fixed vertical line, it tracks bent, spread or lifted legs.

        Two details matter:
        * The capture radius is measured ACROSS the leg (side axis) and is
          hard-clamped to under half the distance between the two legs.
          Using a full 3D radius let a foot's LENGTH set the radius (0.13
          on body_female, vs 0.11 between the ankles), so both trackers
          swallowed both ankles, both centres collapsed onto the midline
          and the crotch came out at ankle height.
        * The crotch is the HIGHEST level with a gap, not the first level
          where the gap closes. Feet and ankles often touch in a standing
          T-pose, so stopping at the first closure reports the ankles.
        """
        u = pts[:, U]
        # Ignore anything far out to the side of the figure: a ground plane
        # or prop shipped in the same file spreads much wider than a body
        # and would drag the seed centres off the feet.
        mid_all = float(np.median(pts[:, S]))
        near = pts[np.abs(pts[:, S] - mid_all) < 0.35 * H]
        if len(near) < 200:
            near = pts
        un = near[:, U]

        # Seed on the feet, with an adaptive slab: a figure standing on one
        # leg (dancer / pole-dance poses) has only ONE foot in the bottom
        # few percent, so a fixed slab finds nothing on the other side.
        foot, mid_s = None, mid_all
        for grow in (0.04, 0.07, 0.11, 0.16, 0.22, 0.30):
            cand = near[un < lo_u + grow * H]
            if len(cand) < 40:
                continue
            m = float(np.median(cand[:, S]))
            if min(int(((cand[:, S] - m) >= 0).sum()),
                   int(((cand[:, S] - m) < 0).sum())) >= 20:
                foot, mid_s = cand, m
                break
        if foot is None:
            return None

        ctr, rad = {}, {}
        for sgn in (1.0, -1.0):
            f = foot[(foot[:, S] - mid_s) * sgn >= 0.0]
            if len(f) < 20:
                return None
            ctr[sgn] = np.array([float(np.median(f[:, S])),
                                 float(np.median(f[:, D]))], np.float64)
            # ACROSS the leg only — never the foot's length
            rad[sgn] = max(float(np.percentile(
                np.abs(f[:, S] - ctr[sgn][0]), 85)), 0.015 * H)

        levels, gaps = [], []
        miss = 0
        for frac in np.arange(0.03, 0.75, 0.01):
            lvl = lo_u + frac * H
            band = pts[np.abs(u - lvl) < 0.008 * H]
            if len(band) < 20:
                continue
            sep = abs(ctr[1.0][0] - ctr[-1.0][0])
            cap = max(0.015 * H, min(0.45 * sep, 0.12 * H)) if sep > 1e-9 \
                else 0.05 * H
            got = {}
            # Split the slice at the running midline and let each tracker
            # see ONLY its own side. Without this the two capture windows
            # merge the moment the legs come close — which is most standing
            # poses — both centres collapse onto the same leg, and the
            # measured leg separation drops to ~0 (0.001 on Sheela, exactly
            # 0.000 on Katie), taking the socket placement with it.
            midline = 0.5 * (ctr[1.0][0] + ctr[-1.0][0])
            for sgn in (1.0, -1.0):
                c = ctr[sgn]
                r = min(max(rad[sgn] * 1.6, 0.015 * H), cap)
                half = band[(band[:, S] - midline) * sgn >= 0.0]
                if len(half) < 8:
                    got = {}
                    break
                for attempt in (1.0, 2.0, 3.0):
                    d = np.hypot(half[:, S] - c[0], half[:, D] - c[1])
                    sel = half[d < r * attempt]
                    if len(sel) >= 8:
                        break
                if len(sel) < 8:
                    got = {}
                    break
                ctr[sgn] = np.array([float(sel[:, S].mean()),
                                     float(sel[:, D].mean())], np.float64)
                rad[sgn] = max(float(np.percentile(
                    np.abs(sel[:, S] - ctr[sgn][0]), 85)), 0.01 * H)
                got[sgn] = sel
            if not got:
                # A single thin slice can miss (a gap in the mesh, a seam,
                # a sandal strap). Aborting the whole sweep on the first
                # miss ended the scan half way up the shin and reported
                # that as the crotch. Tolerate a short run of misses.
                miss += 1
                if miss > 6:
                    break
                continue
            miss = 0
            # Is there MESH between the two legs at this level? Comparing
            # the two tracked clusters' own extents is useless: the capture
            # radius is clamped to under half their separation, so the two
            # discs never overlap by construction and a "gap" is reported
            # all the way up through the torso. Sample the midline strip
            # directly instead — empty between the legs, solid at the
            # pelvis and everywhere above it.
            mid = 0.5 * (ctr[1.0][0] + ctr[-1.0][0])
            dlo = min(ctr[1.0][1], ctr[-1.0][1]) - cap
            dhi = max(ctr[1.0][1], ctr[-1.0][1]) + cap
            # Keep the strip NARROW. The real gap between two adjacent
            # thighs is only a few centimetres, so a wide strip clips the
            # inner-thigh surfaces and reads "solid" all the way down to
            # the calves (reported the crotch at 0.16 of body height).
            halfw = min(0.07 * max(sep, 1e-9), 0.010 * H)
            strip = band[(np.abs(band[:, S] - mid) < halfw)
                         & (band[:, D] > dlo) & (band[:, D] < dhi)]
            levels.append(lvl)
            gaps.append(0.0 if len(strip) >= 4 else 1.0)

        if not levels:
            return None
        # Neither "first level where the gap closes" nor "highest level with
        # a gap" is the crotch. The first closure catches ankles/calves
        # touching in a standing pose (reported the crotch at 8% of body
        # height); the highest gap catches the trackers drifting apart again
        # above the pelvis (reported 0.74). The crotch is where the gap
        # closes AND STAYS CLOSED — so look for the first sustained run of
        # closed levels and take the last separated level below it.
        thr = 0.5      # gaps[] is 1.0 = legs separated, 0.0 = merged
        run = max(4, int(round(0.06 * H / max(levels[1] - levels[0], 1e-9)))
                  ) if len(levels) > 1 else 4
        for i in range(len(gaps)):
            if all(g <= thr for g in gaps[i:i + run]):
                return levels[i - 1] if i > 0 else levels[0]
        sep_lv = [l for l, g in zip(levels, gaps) if g > thr]
        return sep_lv[-1] if sep_lv else None

    def _anatomical_hip_snap(self, pts, source_name="model"):
        S, U, D = self.side_axis, self.up_axis, self.depth_axis
        u = pts[:, U]
        lo, hi = float(u.min()), float(u.max())
        H = hi - lo
        if H <= 1e-6:
            return

        crotch_u = self._find_crotch(pts, S, U, D, lo, H)
        if crotch_u is None:
            return

        # ---- pelvis width, measured just above the crotch
        pel = pts[(u >= crotch_u) & (u <= crotch_u + 0.15 * H)]
        if len(pel) < 50:
            return
        # Percentile, not max: on an arms-down or A-pose figure the band
        # just above the crotch also contains the hands and forearms, and
        # on a scene file it can contain props. Taking the raw extreme let
        # those set the "pelvis width", which then pushed the socket up to
        # chest height (0.74 of stature on Female_hunter, 1.83 on Katie).
        # Arms and props are a thin minority of the vertices in that band,
        # so a high percentile of |S| tracks the pelvis itself.
        half = float(np.percentile(np.abs(pel[:, S]), 92))
        PW = 2.0 * half
        if PW <= 1e-6:
            return
        # Anatomical sanity clamp. Hip-joint-centre height is one of the
        # most stable anthropometric ratios there is (~0.52 of stature),
        # and the socket must sit above the crotch but below the waist.
        # Whatever the mesh measurement says, refuse to place it outside
        # that band — that is what produced sockets at the neck.
        # TWO INDEPENDENT ESTIMATORS, AVERAGED, THEN CLAMPED.
        # The mesh measurement (crotch + a fraction of pelvis width) is the
        # only one that adapts to an individual build, but it degrades
        # whenever the pelvis band picks up arms or props — measured drift
        # to 0.58 of stature on Sheela and right out of range on Katie_v3.
        # Hip-joint-centre height is meanwhile one of the most stable
        # figures in anthropometry at ~0.52 of stature. Neither alone is
        # trustworthy on every mesh; their average is, and clamping to
        # 0.46-0.56 means no single bad measurement can put a hip at the
        # navel or the knee.
        est_mesh = crotch_u + self._HIP_RISE_OF_PELVIS_W * PW
        est_anthro = lo + 0.52 * H
        socket_u = float(np.clip(0.5 * (est_mesh + est_anthro),
                                 lo + 0.46 * H, lo + 0.56 * H))
        socket_u = max(socket_u, crotch_u + 0.05 * PW)   # never below the crotch
        # Same treatment for the sideways offset, for the same reason: a
        # pelvis width inflated by arms put the socket 0.28 out on a 1.88m
        # figure (15% of stature — outside the body). Half-separation of the
        # hip joints is ~0.043 of stature; average the two and clamp.
        lat = float(np.clip(
            0.5 * (self._HIP_LATERAL_OF_PELVIS_W * PW + 0.043 * H),
            0.030 * H, 0.055 * H))

        # PLAUSIBILITY GATE — do not ship a guess.
        # The measurement above is reliable on a plain standing figure but
        # still not on every model in the library: a dancer standing on one
        # leg, or a scene file with props inflating the bounding box, can
        # still yield a "hip" at 0.26 or 0.86 of the figure's height. Those
        # are anatomically impossible (the hip joint centre sits at ~0.52 of
        # stature on every human being ever measured), so rather than move
        # the joints to a wrong place, leave the template placement alone
        # and let the user hit Fit Rig / drag manually. A known-approximate
        # default beats a confident error.
        frac = (socket_u - lo) / H
        if not (0.44 <= frac <= 0.60):
            print(f"[TemplateRig] {source_name}: hip snap SKIPPED — measured "
                  f"socket at {frac:.3f} of height is outside the anatomical "
                  f"range 0.44-0.60; keeping template placement")
            return

        band = pts[np.abs(u - socket_u) < 0.02 * H]
        socket_d = float(np.median(band[:, D])) if len(band) >= 10 else \
                   float(np.median(pel[:, D]))

        moved = []
        for side, sgn in (("l", 1.0), ("r", -1.0)):
            socket = np.zeros(3, np.float32)
            socket[S] = lat * sgn
            socket[U] = socket_u
            socket[D] = socket_d

            # the pivot the leg swings about
            i = self.sem.get(f"{side}HipJ")
            if i is not None:
                self.joint_pos[i] = socket
                moved.append(f"{side}HipJ")

            # top of the femur, a short way down toward the knee
            it = self.sem.get(f"{side}Thigh")
            ik = self.sem.get(f"{side}Shin")
            if it is not None:
                if ik is not None:
                    knee = self.joint_pos[ik].astype(np.float32)
                    p = socket + self._HIP_THIGH_DOWN_FRAC * (knee - socket)
                else:
                    p = socket.copy()
                self.joint_pos[it] = p.astype(np.float32)
                moved.append(f"{side}Thigh")

        if moved:
            print(f"[TemplateRig] {source_name}: hip sockets snapped to "
                  f"measured anatomy (pelvis_w={PW:.4f}, "
                  f"crotch={crotch_u:.4f}) -> {sorted(set(moved))}")

    # ── fixed-pivot pose editing ─────────────────────────────────────────
    def set_joint_position(self, name: str, xyz) -> bool:
        """Direct joint move WITHOUT the skin-weight recompute: template
        pose editing is rotation-only, so rest-pose weights stay valid.
        (Used by Reset; interactive drags go through rotate_joint_to.)"""
        idx = self.sem.get(name)
        if idx is None:
            return False
        self.joint_pos[idx] = np.asarray(xyz, np.float32)
        return True

    def rotate_joint_to(self, name: str, target_xyz) -> bool:
        """Swing joint `name` toward target_xyz in an arc about its PARENT
        joint (the fixed pivot), preserving its distance to the parent
        exactly, and rigidly FK-rotate every descendant joint with it.
        Root joint: pure translation of the whole skeleton."""
        i = self.sem.get(name)
        if i is None:
            return False
        p = int(self.parents[i])
        target = np.asarray(target_xyz, np.float32)
        if p < 0:
            delta = target - self.joint_pos[i]
            self.joint_pos += delta[None, :]
            return True
        pivot = self.joint_pos[p].copy()
        v0 = self.joint_pos[i] - pivot
        v1 = target - pivot
        L0, L1 = float(np.linalg.norm(v0)), float(np.linalg.norm(v1))
        if L0 < 1e-9 or L1 < 1e-9:
            return False
        R = _rot_between(v0 / L0, v1 / L1)
        stack = [i]
        while stack:
            j = stack.pop()
            self.joint_pos[j] = pivot + (self.joint_pos[j] - pivot) @ R.T
            # Accumulate this joint's TRUE world rotation since rest.
            # Without this the pose editor cannot use its rotation-LBS
            # path (which needs .joint_R) and silently falls back to the
            # legacy "direction-swing" skinning that re-derives a bone's
            # rotation from the direction to its CHILD. Terminal bones
            # (hand, foot, head) have no child, so that fallback collapses
            # them flat — the long thin "blade" hand seen when posing an
            # arm. Tracking joint_R here makes every rig type take the
            # volume-preserving rigid-rotation path, like the embedded
            # (artist-weighted) rig already did.
            self.joint_R[j] = (R @ self.joint_R[j]).astype(np.float32)
            stack.extend(self._children[j])
        return True

    def to_sidecar_dict(self) -> dict:
        d = super().to_sidecar_dict()
        d["rig_type"] = "template118"
        return d

    def semantic_report(self) -> str:
        if not self.ok:
            return "template rig failed"
        n_bones = int((self.parents >= 0).sum())
        return (f"{len(self.names)} joints / {n_bones} bones "
                f"(118-bone template, fixed pivots, rotation-only pose)")


def build_template_rig(points: np.ndarray, source_name: str = "model",
                        model_path: str = None,
                        template_path: str = None) -> "TemplateRig118 | None":
    """Factory: fit the 118-bone template rig to any point set. Returns
    None if the template file is missing or landmark detection fails —
    callers should fall back to build_auto_rig()."""
    try:
        rig = TemplateRig118(points, source_name, template_path)
    except Exception as e:
        print(f"[TemplateRig] build failed: {e}")
        return None
    if rig.ok and model_path:
        try:
            if rig.load_sidecar(model_path):
                print(f"[TemplateRig] {source_name}: applied saved joint "
                      f"positions from sidecar")
        except Exception:
            pass
    return rig if rig.ok else None


# ══════════════════════════════════════════════════════════════════════════════
# HIGH-LEVEL: text → MP4
# ══════════════════════════════════════════════════════════════════════════════
def render_text_motion(fbx_path: str, text: str, out_path: str = None,
                        fps: int = 15, seconds_per_motion: float = 3.0,
                        size=(960, 540), camera_y: float = math.pi,
                        progress_cb=None, outfit_path: str = None) -> dict:
    """Render the model performing the motions described in `text`.

    If `outfit_path` is given (or a "<fbx_path>.outfit.json" sidecar
    exists from the Model Viewer's "Add Outfit" button), the garment is
    skin-weight-transferred onto the rig first (see MotionRig.attach_outfit)
    so the rendered motion shows the CLOTHED model, not the bare body.

    Returns {"path": mp4_or_empty, "motions": [names], "unknown": [verbs],
             "advisory": str_or_None}
    """
    from aria_studio import _numpy_render_frame
    import imageio.v2 as imageio

    cam_override, text = parse_camera_angle(text)
    if cam_override is not None:
        camera_y = cam_override

    motions, unknown = parse_motions(text)
    advisory = None
    if unknown:
        advisory = (
            f"I don't have these movements in my motion library yet: "
            f"{', '.join(unknown)}. I can write them — say "
            f"\"ARIA write motion {unknown[0]}\" and I'll produce the "
            f"parametric joint curves as a patch file for you to review "
            f"and install.")
    if not motions:
        if unknown:
            return {"path": "", "motions": [], "unknown": unknown,
                    "advisory": advisory}
        motions = [("dance", MOTIONS["dance"])]   # sensible default

    rig = MotionRig(fbx_path)
    if not rig.ok:
        return {"path": "", "motions": [], "unknown": unknown,
                "advisory": "Rig could not be loaded — is ufbx installed "
                            "(py -3 -m pip install ufbx) and is the "
                            "model a rigged FBX?"}

    if outfit_path is None:
        sidecar = fbx_path + ".outfit.json"
        if os.path.exists(sidecar):
            try:
                with open(sidecar) as f:
                    outfit_path = json.load(f).get("outfit_path")
            except Exception as e:
                print(f"[Motion] outfit sidecar read failed: {e}")
    if outfit_path and os.path.exists(outfit_path):
        if not rig.attach_outfit(outfit_path):
            advisory = ((advisory + " ") if advisory else "") + (
                f"(Couldn't attach the outfit {os.path.basename(outfit_path)} "
                f"— rendering the bare rig instead.)")

    if out_path is None:
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        ts   = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = "_".join(n.replace(" ", "") for n, _ in motions)[:24]
        name = os.path.splitext(os.path.basename(fbx_path))[0][:18]
        out_path = os.path.join(OUTPUT_DIR,
                                 f"video_{ts}_{name}_{slug}.mp4")

    W, H = size
    n_per  = int(fps * seconds_per_motion)
    total  = n_per * len(motions)
    writer = imageio.get_writer(out_path, fps=fps, codec="libx264",
                                 quality=8, macro_block_size=None)
    print(f"[Motion] rendering {[n for n, _ in motions]} "
          f"({total} frames)…")
    try:
        fi = 0
        for mname, mfn in motions:
            rootfn = _ROOT_MOTION.get(mname.split()[0], lambda p: (0, 0, 0))
            for i in range(n_per):
                phase = i / max(1, n_per - 1)
                verts = rig.pose(mfn(phase), rootfn(phase))
                fr = _numpy_render_frame(
                    verts, rig.tri, W, H,
                    angle_y=camera_y, angle_x=0.04,
                    color_rgb=(185, 150, 125), bg_rgb=(7, 9, 20),
                    vert_colors=rig.vert_colors)
                writer.append_data(fr)
                fi += 1
                if progress_cb and fi % 5 == 0:
                    progress_cb(fi / total)
    finally:
        writer.close()

    ok = os.path.exists(out_path)
    print(f"[Motion] {'saved: ' + out_path if ok else 'FAILED'}")
    return {"path": out_path if ok else "", "motions": [n for n, _ in motions],
            "unknown": unknown, "advisory": advisory}


def render_autorig_motion(model_path: str, text: str, out_path: str = None,
                           fps: int = 15, seconds_per_motion: float = 3.0,
                           size=(960, 540), camera_y: float = math.pi,
                           orbit: bool = True,
                           progress_cb=None) -> dict:
    """Text-to-motion for a model with NO embedded skeleton.

    Builds a heuristic auto-rig on the fly from the model's own mesh
    vertices or Gaussian-splat centres, then drives it with the exact
    same MOTIONS library used for real FBX rigs — so "wave"/"dance"/
    "walk" etc. work on any model dropped in the Studio folder, rigged
    or not, with no manual setup.

    Returns the same shape as render_text_motion(). On failure (too few
    points to rig, no parametric motion requested, or the file won't
    load) returns {"path": ""} so the caller can fall back to a plain
    orbit render.
    """
    from aria_studio import (_load_mesh_from_file, _numpy_render_frame,
                              _numpy_render_splats, _decimate_mesh_for_render)
    import imageio.v2 as imageio

    cam_override, text = parse_camera_angle(text)
    if cam_override is not None:
        # an explicit "from the side"/"front view"/etc. request always
        # wins — hold that angle, don't orbit away from it.
        camera_y = cam_override
        orbit = False

    motions, unknown = parse_motions(text)
    advisory = None
    if unknown:
        advisory = (
            f"I don't have these movements in my motion library yet: "
            f"{', '.join(unknown)}. I can write them — say "
            f"\"ARIA write motion {unknown[0]}\" and I'll produce the "
            f"parametric joint curves as a patch file for you to review "
            f"and install.")
    if not motions:
        # nothing parametric to animate — let the caller fall back to orbit
        return {"path": "", "motions": [], "unknown": unknown,
                "advisory": advisory}

    verts, faces, extra = _load_mesh_from_file(model_path)
    if verts is None:
        return {"path": "", "motions": [], "unknown": unknown,
                "advisory": None}
    is_splat = faces is None
    if not is_splat:
        # The renderer below rasterises one triangle at a time in a plain
        # Python loop — fine for a few thousand faces, but a multi-part
        # body export (hundreds of thousands of triangles) turns a short
        # clip into an hours-long hang. Collapse to a render-friendly
        # triangle budget up front; this is a preview, not an export.
        verts, faces, extra = _decimate_mesh_for_render(
            verts, faces, extra, max_faces=20000)

    name = os.path.splitext(os.path.basename(model_path))[0]
    rig = build_auto_rig(verts, name, model_path=model_path)
    if rig is None:
        # too few points for a sensible skeleton — fall back to orbit
        return {"path": "", "motions": [], "unknown": unknown,
                "advisory": None}

    if out_path is None:
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        ts   = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = "_".join(n.replace(" ", "") for n, _ in motions)[:24]
        out_path = os.path.join(
            OUTPUT_DIR, f"video_{ts}_{name[:18]}_{slug}_autorig.mp4")

    W, H = size
    n_per  = int(fps * seconds_per_motion)
    total  = n_per * len(motions)
    writer = imageio.get_writer(out_path, fps=fps, codec="libx264",
                                 quality=8, macro_block_size=None)
    print(f"[Motion] auto-rig rendering {[n for n, _ in motions]} on "
          f"{name} ({total} frames, {'splat' if is_splat else 'mesh'})…")
    try:
        fi = 0
        for mname, mfn in motions:
            rootfn = _ROOT_MOTION.get(mname.split()[0], lambda p: (0, 0, 0))
            for i in range(n_per):
                phase = i / max(1, n_per - 1)
                posed = rig.pose(mfn(phase), rootfn(phase))
                # Slow 360 deg orbit across the whole clip by default, so
                # the side/back of the motion is always visible at some
                # point instead of only ever showing the fixed front-on
                # angle (the "why can't I see it from the side" gap an
                # explicit camera_y/cam_override always overrides this).
                cam = (camera_y + 2 * math.pi * fi / max(1, total)
                       if orbit else camera_y)
                if is_splat:
                    fr = _numpy_render_splats(
                        posed, extra["color"], extra["opacity"],
                        extra["scale"], extra["rot"], W, H,
                        angle_y=cam, angle_x=0.04, bg_rgb=(7, 9, 20))
                else:
                    fr = _numpy_render_frame(
                        posed, faces, W, H,
                        angle_y=cam, angle_x=0.04,
                        color_rgb=(185, 150, 125), bg_rgb=(7, 9, 20),
                        vert_colors=extra)
                writer.append_data(fr)
                fi += 1
                if progress_cb and fi % 5 == 0:
                    progress_cb(fi / total)
    finally:
        writer.close()

    ok = os.path.exists(out_path)
    print(f"[Motion] {'saved: ' + out_path if ok else 'FAILED'}")
    return {"path": out_path if ok else "", "motions": [n for n, _ in motions],
            "unknown": unknown, "advisory": advisory}


# ══════════════════════════════════════════════════════════════════════════════
# UNIVERSAL MODEL SUPPORT — every format gets an answer
# ══════════════════════════════════════════════════════════════════════════════
def _inspect_fbx_rigging(path: str) -> dict:
    """Isolated-subprocess probe: does this FBX actually have a skeleton?
    Returns {rigged, meshes, vertices, bones, clips}. Never crashes the app
    (ufbx GC bug is contained in the subprocess)."""
    helper = os.path.join(CACHE_DIR, "_rig_probe.py")
    out    = os.path.join(CACHE_DIR, f"{_file_sig(path)}_rigprobe.json")
    src = (
        "import sys, os, json\n"
        "import zipfile, io, struct\n"
        "import numpy as np\n"
        "import numpy.lib.format\n"
        "import ufbx\n"
        "p=sys.argv[1]; out=sys.argv[2]\n"
        "scene=ufbx.load_file(p, load_external_files=False)\n"
        "skinned=0; bones=0\n"
        "for i in range(len(scene.meshes)):\n"
        "    m=scene.meshes[i]\n"
        "    if len(m.skin_deformers)>0:\n"
        "        skinned+=1\n"
        "        if bones==0: bones=len(m.skin_deformers[0].clusters)\n"
        "tv=sum(len(scene.meshes[i].vertices) for i in range(len(scene.meshes)))\n"
        "info={'rigged': skinned>0 and bones>0,'meshes':len(scene.meshes),\n"
        "      'vertices':tv,'bones':bones,'clips':len(scene.anim_stacks)}\n"
        "json.dump(info, open(out,'w'))\n"
        "print('OK'); os._exit(0)\n"
    )
    try:
        with open(helper, "w", encoding="utf-8") as f:
            f.write(src)
        r = subprocess.run([sys.executable, "-u", helper, path, out],
                           capture_output=True, text=True, timeout=180)
        if "OK" in (r.stdout or "") and os.path.exists(out):
            with open(out) as f:
                return json.load(f)
    except Exception as e:
        print(f"[Motion] rig probe failed: {e}")
    return {"rigged": False, "meshes": 0, "vertices": 0,
            "bones": 0, "clips": 0, "probe_failed": True}


FORMAT_SUPPORT = {
    ".fbx":  ("full",   "rigged animation + text-to-motion (ufbx)"),
    ".glb":  ("static", "static render + orbit (trimesh)"),
    ".gltf": ("static", "static render + orbit (trimesh)"),
    ".obj":  ("static", "static render + orbit (trimesh)"),
    ".ply":  ("static", "static render + orbit (trimesh)"),
    ".stl":  ("static", "static render + orbit (trimesh)"),
    ".dae":  ("static", "static render + orbit (trimesh)"),
    ".blend":("none",   "Blender-only format — open it in free Blender "
                         "(blender.org) and File→Export→FBX, or re-download "
                         "the model in FBX"),
    ".c4d":  ("none",   "Cinema4D proprietary — most packs (like "
                         "Renderpeople) also include an FBX: use that file"),
    ".max":  ("none",   "3ds Max proprietary — needs Max to export FBX; "
                         "look for an FBX/OBJ version of the same model"),
    ".ma":   ("none",   "Maya format — look for the FBX version"),
    ".mb":   ("none",   "Maya format — look for the FBX version"),
}


def model_capability(path: str, deep: bool = True) -> dict:
    """What ARIA can do with this file, with an honest advisory.

    For FBX, when deep=True we INSPECT the file for an actual skeleton — an
    FBX without bones is a static mesh, not an animatable character, and is
    reported as such (this is why some 'FBX' uploads showed a stick figure:
    they had no rig to drive)."""
    ext = os.path.splitext(path)[1].lower()
    level, note = FORMAT_SUPPORT.get(
        ext, ("none", f"unknown format '{ext}' — convert to FBX or GLB"))
    result = {"path": path, "ext": ext, "level": level, "note": note,
              "rigged": (ext == ".fbx"), "vertices": 0, "bones": 0,
              "clips": 0, "meshes": 0}

    if ext == ".fbx" and deep and ufbx_available_motion():
        info = _inspect_fbx_rigging(path)
        n_bones = info.get("bones", 0)
        # RIGGED requires actual bones — never trust a flag that says rigged
        # with 0 bones (that contradiction caused mislabelled models before).
        really_rigged = bool(info.get("rigged")) and n_bones > 0
        result.update({"vertices": info.get("vertices", 0),
                       "bones": n_bones,
                       "clips": info.get("clips", 0),
                       "meshes": info.get("meshes", 0),
                       "rigged": really_rigged})
        if info.get("probe_failed"):
            result["level"] = "static"
            result["rigged"] = False
            result["note"] = (
                "Could not fully inspect this FBX (it may be very large or "
                "use an unusual export). I'll treat it as static — render "
                "turntable only. If it should animate, fit a rig locally in "
                "the Model Editor → Pose tab.")
        elif really_rigged:
            result["level"] = "full"
            result["note"] = (f"rigged FBX — {n_bones} bones, "
                              f"{info.get('clips', 0)} clip(s): full "
                              f"text-to-motion")
        else:
            # FBX present but NO skeleton → static only, explain honestly
            result["level"] = "static"
            result["note"] = (
                f"FBX with {info.get('vertices', 0):,} verts but NO skeleton "
                f"({n_bones} bones) — I can render it static/orbit, but body "
                f"motion (walk, dance) needs a rig — fit one locally in the "
                f"Model Editor → Pose tab.")
    return result


def render_static_orbit(model_path: str, out_path: str = None,
                         fps: int = 15, seconds: float = 6,
                         size=(960, 540), progress_cb=None) -> str:
    """Render an UNRIGGED model (OBJ/FBX/GLB/PLY/STL) as a lifelike video,
    slowly orbiting the camera 360°. Multi-mesh models are merged and
    textured automatically. This is what plays instead of a stick figure
    when a model has no skeleton to animate.
    Returns the MP4 path or '' on failure.
    """
    import imageio.v2 as imageio
    from aria_studio import _numpy_render_frame, _load_mesh_from_file

    verts, faces, vert_colors = _load_mesh_from_file(model_path)
    if verts is None or faces is None:
        print(f"[Motion] static render: could not load {model_path}")
        return ""

    # Decimate very dense meshes so CPU rasterising stays practical.
    # >60k faces → keep a representative subset (visual quality holds well
    # at video resolution; full mesh would be minutes-per-frame).
    MAX_FACES = 120000
    if len(faces) > MAX_FACES:
        import numpy as np
        step = int(np.ceil(len(faces) / MAX_FACES))
        faces = faces[::step]
        print(f"[Motion] decimated {model_path} to {len(faces):,} faces "
              f"(every {step}th) for practical render speed")

    name = os.path.splitext(os.path.basename(model_path))[0]
    if out_path is None:
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = os.path.join(OUTPUT_DIR,
                                 f"video_{ts}_{name[:24]}_orbit.mp4")

    W, H = size
    n    = max(2, int(fps * seconds))
    writer = imageio.get_writer(out_path, fps=fps, codec="libx264",
                                 quality=8, macro_block_size=None)
    print(f"[Motion] static orbit render: {name} "
          f"({len(verts):,} verts, {n} frames)…")
    try:
        for i in range(n):
            ang = 2 * math.pi * i / n
            fr = _numpy_render_frame(
                verts, faces, W, H,
                angle_y=ang, angle_x=0.05,
                color_rgb=(185, 150, 125), bg_rgb=(7, 9, 20),
                vert_colors=vert_colors)
            writer.append_data(fr)
            if progress_cb and i % 5 == 0:
                progress_cb(i / n)
    finally:
        writer.close()
    print(f"[Motion] {'saved: ' + out_path if os.path.exists(out_path) else 'FAILED'}")
    return out_path if os.path.exists(out_path) else ""


def render_model_request(model_path: str, text: str, **kw) -> dict:
    """Smart entry: rig-aware. If the model is rigged → text-to-motion.
    If unrigged → static orbit + honest explanation. Never a silent
    stick-figure swap.
    Returns {"path", "mode", "message"}.
    """
    cap = model_capability(model_path, deep=True)
    if cap["level"] == "full" and cap.get("rigged"):
        res = render_text_motion(model_path, text, **kw)
        return {"path": res.get("path", ""), "mode": "motion",
                "message": (f"Rendered '{', '.join(res.get('motions', []))}' "
                            f"on the rigged model."
                            if res.get("path") else
                            res.get("advisory", "Motion render failed.")),
                "advisory": res.get("advisory")}
    elif cap["level"] == "static":
        # No embedded skeleton — try the heuristic auto-rig first so a
        # requested movement ("wave", "dance"…) gets REAL body motion
        # instead of just a turntable. Any model dropped in the Studio
        # folder gets this automatically; no manual rigging step needed.
        mk = {}
        if "fps" in kw: mk["fps"] = kw["fps"]
        if "size" in kw: mk["size"] = kw["size"]
        if "progress_cb" in kw: mk["progress_cb"] = kw["progress_cb"]
        if "seconds" in kw: mk["seconds_per_motion"] = kw["seconds"]
        res = render_autorig_motion(model_path, text, **mk)
        if res.get("path"):
            return {"path": res["path"], "mode": "autorig_motion",
                    "message": (
                        f"{os.path.basename(model_path)} has no embedded "
                        f"skeleton, so I built a heuristic one on the fly "
                        f"and animated "
                        f"'{', '.join(res.get('motions', []))}' on it."),
                    "advisory": res.get("advisory")}
        sk = {k: v for k, v in kw.items()
              if k in ("fps", "seconds", "size", "progress_cb")}
        path = render_static_orbit(model_path, **sk)
        msg = (f"{os.path.basename(model_path)} has "
               f"{cap.get('vertices', 0):,} vertices but no skeleton, so I "
               f"rendered it as a turning 360° view. For body motion "
               f"(walk, dance, wave) fit a rig locally in the Model "
               f"Editor → Pose tab, then pose/animate it here.")
        return {"path": path, "mode": "orbit",
                "message": (res.get("advisory") or "") + ("\n" if res.get("advisory") else "") + msg
                if res.get("advisory") else msg}
    else:
        return {"path": "", "mode": "none", "message": cap["note"]}
