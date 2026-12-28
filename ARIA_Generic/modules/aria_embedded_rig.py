"""
ARIA embedded-rig loader
========================
When a model file already ships with a proper armature + hand-painted skin
weights (e.g. the belly-dancer .blend, or any rigged FBX/glTF), the RIGHT
thing to do is USE those weights — not throw them away and auto-weight from
scratch. Blender poses such a model perfectly (foot rotates only from the
ankle, the whole leg swings from the hip, etc.) precisely because the artist
weighted every vertex to the correct bone.

ARIA already converts .blend/.fbx to a binary glTF (.glb) for loading, and
that glb carries the full skin: a `skins` block (bone list + inverse-bind
matrices), the bone node hierarchy, and per-vertex JOINTS_0 / WEIGHTS_0.
This module parses that skin straight out of the .glb and builds an
`EmbeddedRig` that is drop-in compatible with the pose editor (same
.names/.parents/.joint_pos/.widx/.wval/.rotate_joint_to interface as the
heuristic/template rigs) — but driven by the real weights, so posing matches
Blender instead of smearing the mesh.
"""

import os
import struct
import json
import numpy as np

_COMP = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2),
         5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
_NPT  = {"b": np.int8, "B": np.uint8, "h": np.int16, "H": np.uint16,
         "I": np.uint32, "f": np.float32}
_NUM  = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _glb_chunks(path):
    with open(path, "rb") as f:
        magic, ver, length = struct.unpack("<III", f.read(12))
        if magic != 0x46546C67:
            raise ValueError("not a binary glTF (.glb)")
        js = None
        bin_ = None
        while f.tell() < length:
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            clen, ctype = struct.unpack("<II", hdr)
            data = f.read(clen)
            if ctype == 0x4E4F534A:      # 'JSON'
                js = json.loads(data)
            elif ctype == 0x004E4942:    # 'BIN\0'
                bin_ = data
    if js is None:
        raise ValueError("glb has no JSON chunk")
    return js, bin_


def _accessor(js, bin_, idx):
    acc = js["accessors"][idx]
    bv = js["bufferViews"][acc["bufferView"]]
    off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    n = acc["count"]
    ncomp = _NUM[acc["type"]]
    ch, sz = _COMP[acc["componentType"]]
    stride = bv.get("byteStride", 0) or ncomp * sz
    out = np.empty((n, ncomp), dtype=_NPT[ch])
    fmt = "<" + ch * ncomp
    for i in range(n):
        out[i] = struct.unpack_from(fmt, bin_, off + i * stride)
    return out


def has_embedded_skin(glb_path):
    """Cheap check: does this .glb carry a skin with per-vertex weights?"""
    try:
        js, _ = _glb_chunks(glb_path)
        if not js.get("skins"):
            return False
        for m in js.get("meshes", []):
            for pr in m.get("primitives", []):
                if "JOINTS_0" in pr.get("attributes", {}):
                    return True
    except Exception:
        pass
    return False


def load_skin(glb_path):
    """Parse the skin out of a .glb. Returns a dict:
        jname   : list[str]         bone names
        jparent : (B,) int          parent bone index (-1 = root)
        jhead   : (B,3) float       bone rest head position (world)
        verts   : (V,3) float       skinned vertex positions (world-ish/local)
        widx    : (V,4) int         bone indices per vertex (into jname)
        wval    : (V,4) float       weights per vertex (rows ~sum to 1)
    """
    js, bin_ = _glb_chunks(glb_path)
    nodes = js["nodes"]
    parent = [-1] * len(nodes)
    for i, nd in enumerate(nodes):
        for c in nd.get("children", []):
            parent[c] = i

    def local_T(nd):
        if "matrix" in nd:
            return np.array(nd["matrix"], float).reshape(4, 4).T
        M = np.eye(4)
        t = nd.get("translation", [0, 0, 0])
        r = nd.get("rotation", [0, 0, 0, 1])
        s = nd.get("scale", [1, 1, 1])
        x, y, z, w = r
        R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                      [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        M[:3, :3] = R * np.array(s)
        M[:3, 3] = t
        return M

    world = {}

    def W(i):
        if i in world:
            return world[i]
        M = local_T(nodes[i])
        if parent[i] >= 0:
            M = W(parent[i]) @ M
        world[i] = M
        return M

    skin = js["skins"][0]
    joints = skin["joints"]
    jname = [nodes[j].get("name", "bone%d" % j) for j in joints]
    jhead = np.array([W(j)[:3, 3] for j in joints], np.float64)
    node2ji = {j: k for k, j in enumerate(joints)}
    jparent = []
    for j in joints:
        p = parent[j]
        while p >= 0 and p not in node2ji:
            p = parent[p]
        jparent.append(node2ji.get(p, -1))

    allV, allJ, allW = [], [], []
    for m in js["meshes"]:
        for pr in m["primitives"]:
            at = pr["attributes"]
            if "JOINTS_0" not in at:
                continue
            allV.append(_accessor(js, bin_, at["POSITION"]).astype(np.float32))
            j_cols = [_accessor(js, bin_, at["JOINTS_0"]).astype(np.int32)]
            w_cols = [_accessor(js, bin_, at["WEIGHTS_0"]).astype(np.float32)]
            # Rigify-style rigs routinely have MORE than 4 real influences
            # per vertex near joints (tweak/twist correctives stacked on
            # top of the main deform bone). Blender's exporter only emits
            # a second JOINTS_1/WEIGHTS_1 set when "Include All Bone
            # Influences" is on (now set in aria_studio.py's do_export);
            # without reading it here, any bone that loses the top-4 slot
            # for ALL of its vertices reads back as 0% weighted and
            # silently vanishes from posing — this is what was making
            # whole limb segments (e.g. the shin/foot chain) not move at
            # all when the thigh was posed. Concatenate every JOINTS_N/
            # WEIGHTS_N set glTF defines (spec allows more than 2, so walk
            # until one is missing) so nothing painted by the artist is
            # dropped just because it didn't make an arbitrary top-4 cut.
            n_set = 1
            while f"JOINTS_{n_set}" in at and f"WEIGHTS_{n_set}" in at:
                j_cols.append(_accessor(js, bin_, at[f"JOINTS_{n_set}"]).astype(np.int32))
                w_cols.append(_accessor(js, bin_, at[f"WEIGHTS_{n_set}"]).astype(np.float32))
                n_set += 1
            if n_set > 1:
                print(f"[EmbeddedRig] load_skin: primitive has {n_set} "
                      f"JOINTS_N/WEIGHTS_N sets ({n_set * 4} influences/vert) "
                      f"-- reading all of them, not just JOINTS_0")
            allJ.append(np.concatenate(j_cols, axis=1))
            allW.append(np.concatenate(w_cols, axis=1))
    if not allV:
        raise ValueError("glb skin has no skinned primitives")
    # Different primitives can have different influence counts (e.g. one
    # mesh part needed a JOINTS_1 set, another didn't) -- pad the narrower
    # ones with zero-weight dummy columns so every primitive's array has
    # the same width before stacking them all into one (V, K) array.
    max_k = max(j.shape[1] for j in allJ)
    for i in range(len(allJ)):
        k = allJ[i].shape[1]
        if k < max_k:
            pad = max_k - k
            allJ[i] = np.pad(allJ[i], ((0, 0), (0, pad)))
            allW[i] = np.pad(allW[i], ((0, 0), (0, pad)))
    V = np.concatenate(allV)
    J = np.concatenate(allJ)
    Wt = np.concatenate(allW)
    return dict(jname=jname, jparent=np.array(jparent, np.int32),
                jhead=jhead, verts=V, widx=J, wval=Wt)


def _umeyama_similarity(src, dst):
    """Least-squares similarity transform (uniform scale + rotation +
    translation) mapping src → dst for corresponded point pairs
    (src[i] ↔ dst[i]). Returns a 4×4 float32 matrix, or None on failure.
    Umeyama (1991). Used to align a glb's skin frame onto the editor's
    mesh frame so joints, weights and mesh share one coordinate space."""
    try:
        X = np.asarray(src, np.float64)
        Y = np.asarray(dst, np.float64)
        if X.shape != Y.shape or len(X) < 4:
            return None
        # subsample for speed on dense meshes — the transform is global
        if len(X) > 8000:
            step = len(X) // 8000
            X = X[::step]; Y = Y[::step]
        mx = X.mean(0); my = Y.mean(0)
        Xc = X - mx; Yc = Y - my
        cov = (Yc.T @ Xc) / len(X)
        U, S, Vt = np.linalg.svd(cov)
        D = np.eye(3)
        if np.linalg.det(U) * np.linalg.det(Vt) < 0:
            D[2, 2] = -1.0
        R = U @ D @ Vt
        var_x = (Xc ** 2).sum() / len(X)
        if var_x < 1e-12:
            return None
        s = float(np.trace(np.diag(S) @ D) / var_x)
        t = my - s * (R @ mx)
        T = np.eye(4, dtype=np.float32)
        T[:3, :3] = (s * R).astype(np.float32)
        T[:3, 3] = t.astype(np.float32)
        return T
    except Exception:
        return None


def _rot_between(a, b):
    a = np.asarray(a, np.float64); b = np.asarray(b, np.float64)
    v = np.cross(a, b); c = float(a @ b)
    if c > 1.0 - 1e-12:
        return np.eye(3, dtype=np.float32)
    if c < -1.0 + 1e-9:
        p = np.array([1.0, 0, 0]) if abs(a[0]) < 0.9 else np.array([0, 1.0, 0])
        axis = np.cross(a, p); axis /= np.linalg.norm(axis)
        return (2.0 * np.outer(axis, axis) - np.eye(3)).astype(np.float32)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return (np.eye(3) + K + K @ K * (1.0 / (1.0 + c))).astype(np.float32)


# Major bones to show as draggable dots (German EMILY names + generic).
_MAJOR = ("becken", "bauch", "brust", "hals", "kopf", "schulter", "oberarm",
          "unterarm", "hand", "huefte", "oberschenkel", "schienbein", "fuss",
          "hip", "spine", "chest", "neck", "head", "shoulder", "arm",
          "thigh", "leg", "shin", "foot", "hand", "pelvis")


class EmbeddedRig:
    """Rig driven by a model's OWN skin weights. Drop-in for the pose editor.

    Built against `points` — the editor's already-normalised vertices — plus
    the source .glb. The artist weights are transferred onto `points` (exact
    index match when the counts line up, else nearest-vertex), and the bone
    rest positions are normalised into the same space, so posing uses the
    real weights and matches Blender."""
    is_template = True       # editor treats it like the template rig
    fk_propagates = True     # rotate_joint_to already FK-moves descendants
    _artist_weights = True   # weights came from the model's creator — the
                             # editor must NOT overwrite them with Blender's
                             # auto-weighting; artist weights are better.

    def __init__(self, points, glb_path, source_name="model"):
        self.ok = False
        self.fbx = None
        pts = np.asarray(points, np.float32)
        sk = load_skin(glb_path)

        # Normalise the glb's raw skin verts + bone heads the SAME way the
        # loader normalised `points` (median centre + 97th-pct radius), so
        # both live in roughly one space.
        sv = sk["verts"].astype(np.float64)
        c = np.median(sv, axis=0)
        sv0 = sv - c
        scale = float(np.percentile(np.linalg.norm(sv0, axis=1), 97))
        if scale <= 1e-9:
            scale = float(np.linalg.norm(sv0, axis=1).max())
        sv0 = (sv0 / scale * 1.4).astype(np.float32)
        jhead = ((sk["jhead"] - c) / scale * 1.4).astype(np.float32)

        # ── FRAME ALIGNMENT (fixes the multi-material "blade" distortion) ──
        # The two median/97th-pct normalisations above are only identical
        # when `points` is the SAME vertex set as the glb's skin verts
        # (single-object models). For a Genesis-style multi-material model
        # the editor's loader REBUILDS/RESAMPLES the mesh (tiny parts
        # dropped, per-part texture re-bake) before handing us `points`, so
        # its median-centre and 97th-pct radius differ from the raw skin's.
        # Result: sv0 and pts — and therefore the joint heads (jhead) and
        # the mesh — end up in slightly different frames. LBS then rotates
        # each vertex about a joint whose rest head sits in the WRONG place
        # relative to the mesh: (verts − rest_head) is a bad lever arm, so
        # posing (especially the far-rotated forearm/hand) smears the mesh
        # into a flat blade. Rest looks fine only because the error cancels
        # at identity rotation. Fix: fit a similarity transform mapping the
        # skin frame onto the editor `points` frame and push jhead + sv0
        # through it, so joints, weights and mesh all share ONE frame.
        n = len(pts)
        wid = sk["widx"]; wvl = sk["wval"]
        # MATCHING COUNT DOES NOT MEAN MATCHING ORDER. The loader rebuilds
        # multi-material models part-by-part to bake per-part textures, and
        # that rebuild can preserve the vertex COUNT while permuting the
        # ORDER. Index-copying the artist weights then pastes each vertex's
        # weights onto some unrelated vertex — observed on Asian Girl v3,
        # where head/hair vertices ended up 0.87 weighted to DEF-upper_arm.R
        # and erupted as a huge blade the moment the arm was posed, while
        # the arm itself deformed fine. Verify the order by actually
        # comparing positions before trusting a 1:1 mapping.
        same_order = False
        if len(sv0) == n:
            d_idx = float(np.median(np.linalg.norm(sv0 - pts, axis=1)))
            same_order = d_idx < 0.01          # pts are normalised to ~1.4
            if not same_order:
                print(f"[EmbeddedRig] vertex count matches but ORDER differs "
                      f"(median offset {d_idx:.3f}) — transferring weights "
                      f"spatially instead of by index")
        if same_order:
            widx, wval = wid.copy(), wvl.copy()      # true 1:1 correspondence
            src_pairs, dst_pairs = sv0, pts
        else:
            idx = self._nearest(sv0, pts)            # nearest skin vert per editor vert
            widx, wval = wid[idx], wvl[idx]
            src_pairs, dst_pairs = sv0[idx], pts     # corresponded pairs
        # Robust similarity (scale+rot+trans). Identity for single-object
        # models (src==dst) → zero behaviour change there. Guarded so a
        # degenerate fit can never make things worse than the old code.
        T = (None if os.environ.get("ARIA_EMBED_NOALIGN")
             else _umeyama_similarity(src_pairs, dst_pairs))
        if T is not None:
            sc = float(np.cbrt(abs(np.linalg.det(T[:3, :3]))))
            if 0.5 <= sc <= 2.0:                     # sane scale only
                sv0 = (sv0 @ T[:3, :3].T + T[:3, 3]).astype(np.float32)
                jhead = (jhead @ T[:3, :3].T + T[:3, 3]).astype(np.float32)
                # Re-do the weight transfer in the now-aligned frame for a
                # cleaner nearest match. Keyed on ORDER, not count: a mesh
                # whose vertex order was permuted by the loader also needs
                # the spatial re-match even though its count is unchanged.
                if not same_order:
                    idx = self._nearest(sv0, pts)
                    widx, wval = wid[idx], wvl[idx]

        self.names = list(sk["jname"])
        self.parents = sk["jparent"].astype(np.int32)
        self.joint_pos = jhead.astype(np.float32)
        self.rest = pts.copy()
        self.sem = {nm: i for i, nm in enumerate(self.names)}
        self.up_axis, self.side_axis, self.depth_axis = 1, 0, 2
        self.deform = np.ones(len(self.names), bool)
        # Per-joint accumulated WORLD rotation since rest (identity at build).
        # rotate_joint_to() left-multiplies each rotated joint's matrix, so
        # joint_R[i] is the true FK rotation of bone i — used by the editor's
        # LBS to rotate skin rigidly about each joint (preserves limb volume,
        # unlike deriving rotation from the bone's child direction).
        self.joint_R = np.tile(np.eye(3, dtype=np.float32),
                               (len(self.names), 1, 1))
        # Frozen snapshot of joint_pos at build time -- NEVER mutated
        # again after this line. rotate_joint_to() needs each bone's
        # fixed rest-pose offset from its parent to pivot correctly (see
        # that method for why): many bones here are "disconnected" from
        # their parent (their own rest position is not the same point as
        # the parent's rest position -- e.g. DEF-thigh.L's parent is
        # ORG-spine, a central spine bone ~0.166 units away from
        # thigh.L's own laterally-offset hip position), so the parent's
        # raw CURRENT position is not, by itself, the bone's true
        # attachment point.
        self._rest_joint_pos = self.joint_pos.copy()

        # Renormalise weights. Width-agnostic (K columns, not hardcoded to
        # 4) -- load_skin() now concatenates every JOINTS_N/WEIGHTS_N set
        # the glb has, so K can be 8+ for meshes that needed more than 4
        # real influences per vertex.
        widx = widx.astype(np.int32); wval = wval.astype(np.float32)
        s = wval.sum(1, keepdims=True); s[s < 1e-9] = 1.0
        self.widx = widx
        self.wval = wval / s

        children = [[] for _ in range(len(self.names))]
        for i, p in enumerate(self.parents):
            if p >= 0:
                children[int(p)].append(i)
        self._children = children
        # Cache for _codependent_bones() -- keyed by root joint index, see
        # that method for why this exists (Task #62 hip-crease kink fix).
        self._codep_cache = {}
        # Draggable overlay dots — WEIGHTED bones only. Rigify-style rigs
        # ship hundreds of helper bones (ORG-/MCH-/VIS-/IK/FK/tweak) that
        # carry NO skin weight and overlap the real DEF- bones at every
        # joint. A name-only filter used to surface those too, and the
        # drag hit-test would grab whichever dot was on top — rotating a
        # helper's subtree moves only SOME of the weighted bones, so half
        # the limb follows and half stays: the mesh tears into the long
        # flat "blade" seen when posing the arm. Restricting the overlay
        # to bones that actually deform skin makes every draggable dot a
        # bone whose FK subtree was verified to pose cleanly.
        wtot = np.zeros(len(self.names), np.float64)
        np.add.at(wtot, self.widx.ravel().astype(np.int64),
                  self.wval.ravel().astype(np.float64))
        self.bone_weight_total = wtot
        weighted = wtot > 0.5          # ≥ half a vertex of total influence
        cand = set(i for i, nm in enumerate(self.names)
                   if weighted[i] and any(k in nm.lower() for k in _MAJOR))
        if not cand:                   # unusual naming — fall back to names
            cand = set(i for i, nm in enumerate(self.names)
                       if any(k in nm.lower() for k in _MAJOR))

        # Collapse same-limb "split for bend" chains (e.g. Rigify's
        # DEF-thigh.L -> DEF-thigh.L.001 -> DEF-shin.L, where one visual
        # limb segment is divided into two bones in SERIES purely so it
        # deforms more smoothly under rotation — not because a person
        # would ever want to grab the midpoint separately). Both halves
        # pass the weighted+name-match test above, so without this they
        # show as two almost-touching dots on screen (e.g. a "thigh" dot
        # near the hip AND another a few cm below it). FK propagation
        # (rotate_joint_to walks the whole child subtree, see below)
        # already means dragging the PROXIMAL dot moves the distal half
        # correctly — but if the DISTAL dot gets grabbed by mistake
        # (easy to do — they're close together), only it rotates: the
        # parent segment stays put, the child segment swings on its own,
        # and the vertices whose weight is BLENDED across that internal
        # boundary get linearly averaged between two now-very-different
        # transforms — the classic LBS pinch/tear. Reproduced against
        # pharah-bodyhack-401: posing the leg from the hip pinched
        # exactly at the DEF-thigh.L / .001 boundary, consistent with
        # the .001 dot having been grabbed instead of the true hip.
        # Fix: keep only the proximal-most bone of each such chain as a
        # draggable dot. The rest of the chain still poses correctly via
        # FK — it just isn't independently grabbable, so this class of
        # mis-grab can't happen. Checked against the ORIGINAL candidate
        # set (not the one being mutated) so a 3+-segment chain collapses
        # all the way down to its root, not just one link at a time.
        orig_cand = set(cand)
        collapsed = []
        for i in orig_cand:
            p = int(self.parents[i])
            if p < 0 or p not in orig_cand:
                continue
            nm_i, nm_p = self.names[i], self.names[p]
            if nm_i.startswith(nm_p + "."):
                suffix = nm_i[len(nm_p) + 1:]
                if suffix.isdigit():
                    cand.discard(i)
                    collapsed.append(nm_i)
        if collapsed:
            print(f"[EmbeddedRig] {source_name}: collapsed {len(collapsed)} "
                  f"same-limb split-bone dots into their parent joint so "
                  f"they can't be grabbed by mistake: {sorted(collapsed)}")

        self._overlay = cand
        self.ok = True
        n_bones = int((self.parents >= 0).sum())
        print(f"[EmbeddedRig] {source_name}: using model's OWN skin — "
              f"{len(self.names)} bones / {n_bones} joints, {n} verts, "
              f"artist weights.")

    @staticmethod
    def _nearest(src, dst):
        """For each dst point, index of nearest src point."""
        try:
            from scipy.spatial import cKDTree
            return cKDTree(src).query(dst, k=1)[1]
        except Exception:
            # chunked brute force (no scipy)
            out = np.empty(len(dst), np.int64)
            for i in range(0, len(dst), 2048):
                blk = dst[i:i + 2048]
                d = ((blk[:, None, :] - src[None, :, :]) ** 2).sum(-1)
                out[i:i + 2048] = d.argmin(1)
            return out

    # ── interface parity with TemplateRig118 ─────────────────────────────
    def overlay_indices(self):
        return self._overlay

    def set_joint_position(self, name, xyz):
        i = self.sem.get(name)
        if i is None:
            return False
        self.joint_pos[i] = np.asarray(xyz, np.float32)
        return True

    def _subtree(self, root_idx):
        """All joint indices in root_idx's own FK subtree (itself included)."""
        out = []
        stack = [root_idx]
        while stack:
            j = stack.pop()
            out.append(j)
            stack.extend(self._children[j])
        return out

    def _ancestors(self, idx):
        """idx's parent, grandparent, ... up to the rig root (idx excluded).
        Used to keep _codependent_bones from grabbing the very joint it
        pivots around."""
        out = []
        seen = set()
        j = int(self.parents[idx])
        while j >= 0 and j not in seen:
            seen.add(j)
            out.append(j)
            j = int(self.parents[j])
        return out

    def _codependent_bones(self, root_idx, weight_thresh=0.15, min_coverts=5):
        """Bones OUTSIDE root_idx's own FK subtree that should nonetheless
        rotate along with it.

        Rigify-style rigs carry corrective/helper bones (pelvis sub-bones,
        a "butt-bone", etc.) whose skin weight blends into the TOP of a
        limb even though they sit elsewhere in the raw bone hierarchy
        (parented to the pelvis/spine, not to the thigh) -- in Blender
        they're driven by constraints tied to the limb bone, but
        EmbeddedRig only has the static parent hierarchy, so pure FK
        propagation never touches them. Left frozen at rest while the
        limb rotates away from under them, they produce exactly the
        visible crease/kink reported at the hip: confirmed numerically
        (a 90 degree jump in mean vertex-displacement direction between
        the hip-crease band and the rest of the thigh) and visually in
        rendered poses -- see _diagnose_kink.py.

        Heuristic (v2 -- see history below for why v1 wasn't enough): a
        bone B (not in the subtree) is "codependent" if it CO-OCCURS with
        the subtree on a real region of the mesh -- at least `min_coverts`
        vertices carry weight > weight_thresh on BOTH B and the subtree
        at once. That's a direct test of "is B a real second contributor
        to the blend right where the subtree's own influence starts",
        which is the actual mechanism that produces a kink, regardless of
        what B does with the rest of its weight budget elsewhere in the
        mesh. Side-matched only (an ".L" bone can only be pulled in by an
        ".L" subtree, ".R" by ".R", unsided bones never pulled in) so
        this can't accidentally couple the two legs, or a limb to shared
        torso/spine bones. Results are cached per root joint -- weights
        never change after the rig is built, and this is O(bones) so it's
        worth not redoing on every mouse-move event of a live drag.

        v1 history: the first version gated on "> 50% of B's OWN total
        weight mass, summed across the WHOLE mesh, overlaps the subtree".
        Checked against pharah-bodyhack-401's hip crease (DEF-thigh.L 0.42
        avg weight vs. DEF-pelvis.L 0.04, DEF-pelvis.L.001 0.35, butt-
        bone.L 0.17 avg weight, all frozen): that test pulled in only
        butt-bone.L and a minor pelvis sub-bone, and MISSED DEF-
        pelvis.L.001 -- the single largest non-thigh contributor right at
        the seam -- because most of ITS weight budget is spent elsewhere
        in the general pelvis, so the seam-local 0.35 got diluted into a
        33.7% whole-bone overlap fraction, under the 50% bar. Verified
        (_verify_kink_fix.py) the fix did almost nothing: the bucket-angle
        jump only dropped from 90.3 to 84.2 degrees. v2's co-occurrence
        test looks at the seam itself rather than each bone's global
        weight budget, and correctly catches DEF-pelvis.L.001 too.

        v2 bug, caught by a broader sanity check across other joints
        before shipping (_verify_kink_fix3.py): co-occurrence alone also
        matched each limb's OWN proximal split-segment -- e.g. dragging
        DEF-shin.L (the knee) flagged DEF-thigh.L.001 (the knee's own
        parent/pivot bone) as "codependent", because the two blend
        together right at the knee crease exactly the same shape as the
        hip case. But DEF-thigh.L.001 is shin.L's ANCESTOR, not an
        unrelated cousin bone -- it's the very joint the rotation pivots
        around. Rotating it too would silently turn "bend the knee" into
        "swing the whole lower leg from the hip". Same failure mode
        flagged DEF-shoulder.L/DEF-back.L as codependent with
        DEF-upper_arm.L. Fix: exclude root_idx's own ancestor chain
        (_ancestors) from the candidate set -- only TRUE siblings/cousins
        like the pelvis/butt-bone case (whose nearest common ancestor
        with the subtree is several joints further up, e.g. thigh.L's
        parent is ORG-spine, not any pelvis bone) can qualify.
        """
        cached = self._codep_cache.get(root_idx)
        if cached is not None:
            return cached

        subtree = set(self._subtree(root_idx))
        ancestors = set(self._ancestors(root_idx))
        root_name = str(self.names[root_idx])
        side = None
        for suf in (".L", ".R"):
            if suf in root_name:
                side = suf
                break

        extra = []
        if side is not None:
            in_subtree = np.isin(self.widx, list(subtree))
            subtree_w_per_vert = (self.wval * in_subtree).sum(1)
            subtree_sig = subtree_w_per_vert > weight_thresh
            sel_rows = np.where(subtree_sig)[0]
            if len(sel_rows):
                sub_widx = self.widx[sel_rows]
                sub_wval = self.wval[sel_rows]
                sig_mask = sub_wval > weight_thresh
                counts = np.zeros(len(self.names), np.int64)
                np.add.at(counts, sub_widx[sig_mask], 1)
                for b in range(len(self.names)):
                    if b in subtree or b in ancestors or counts[b] < min_coverts:
                        continue
                    nm = str(self.names[b])
                    if side not in nm:
                        continue
                    extra.append(b)

        self._codep_cache[root_idx] = extra
        if extra:
            print(f"[EmbeddedRig] '{root_name}': {len(extra)} codependent "
                  f"helper bone(s) will rotate WITH this subtree to avoid "
                  f"a hip/joint-crease kink: "
                  f"{[self.names[b] for b in extra]}")
        return extra

    def rotate_joint_to(self, name, target_xyz):
        i = self.sem.get(name)
        if i is None:
            return False
        p = int(self.parents[i])
        target = np.asarray(target_xyz, np.float32)
        if p < 0:
            self.joint_pos += (target - self.joint_pos[i])[None, :]
            return True

        children = self._children[i]
        if not children:
            # Leaf bone (e.g. a fingertip/toe-tip) -- no descendant to use
            # as a non-degenerate rotation reference, so fall back to the
            # original parent-position pivot.
            pivot = self.joint_pos[p].copy()
            v0 = self.joint_pos[i] - pivot
            v1 = target - pivot
        else:
            # User caught this with an on-screen annotation (drew a line
            # to where the true hip socket sits) and it checks out
            # numerically: this bone's TRUE attachment point is not
            # necessarily its parent's own position. Many bones in this
            # rig are "disconnected" from their parent -- e.g.
            # DEF-thigh.L's parent is ORG-spine, a central spine bone
            # whose rest position sits ~0.166 units away from thigh.L's
            # own rest position (the real, laterally-offset hip socket).
            # The old "pivot = parent's raw position" swung the hip
            # socket itself around the spine centre as the leg was
            # posed -- for a single rotation that drifts the true hip by
            # ~30% of the thigh's own length, which is exactly the "not
            # moving from a fixed hip" complaint, just at a larger scale
            # than the codependent-bone seam fixed for task #62.
            #
            # Correct fixed pivot = the parent's CURRENT position plus
            # this bone's fixed rest-pose offset from the parent (tracks
            # correctly if an ancestor gets posed first; reduces to the
            # old pivot for genuinely connected bones, where that offset
            # is ~0). That pivot sits almost exactly where joint_pos[i]
            # itself already is, though -- which means joint_pos[i] minus
            # the pivot is ~zero, too degenerate to derive a rotation
            # axis/angle from. So derive the rotation from this bone's
            # own CHILD position instead (a point that's actually far
            # from the pivot), applying the same 3-D delta the caller
            # wanted for joint i to that reference point instead. This
            # also means joint_pos[i] itself now stays correctly pinned
            # at the fixed socket rather than drifting with the drag.
            rest_offset = self._rest_joint_pos[i] - self._rest_joint_pos[p]
            pivot = self.joint_pos[p].copy() + rest_offset
            dp = target - self.joint_pos[i]
            child_pos = np.mean([self.joint_pos[c] for c in children], axis=0)
            v0 = child_pos - pivot
            v1 = (child_pos + dp) - pivot

        L0, L1 = float(np.linalg.norm(v0)), float(np.linalg.norm(v1))
        if L0 < 1e-9 or L1 < 1e-9:
            return False
        R = _rot_between(v0 / L0, v1 / L1)
        stack = [i]
        # Task #62 kink fix: also drag along any codependent helper bone
        # (weight-linked but not a literal FK descendant of this joint --
        # see _codependent_bones) so it doesn't stay frozen at rest and
        # tear the mesh where its blended weight meets the subtree's.
        stack.extend(self._codependent_bones(i))
        while stack:
            j = stack.pop()
            self.joint_pos[j] = pivot + (self.joint_pos[j] - pivot) @ R.T
            # Accumulate the world rotation onto every joint in the subtree so
            # the LBS can rotate skin about each joint by its true FK rotation.
            self.joint_R[j] = (R @ self.joint_R[j]).astype(np.float32)
            stack.extend(self._children[j])
        return True

    def to_sidecar_dict(self):
        return {"n_points": int(len(self.rest)), "rig_type": "embedded",
                "joints": {n: self.joint_pos[i].tolist()
                           for i, n in enumerate(self.names)}}

    def save_sidecar(self, model_path):
        try:
            with open(model_path + ".autorig_sidecar.json", "w") as f:
                json.dump(self.to_sidecar_dict(), f, indent=1)
        except Exception as e:
            print(f"[EmbeddedRig] sidecar save failed: {e}")

    def semantic_report(self):
        n_bones = int((self.parents >= 0).sum())
        return (f"{len(self.names)} bones / {n_bones} joints "
                f"(model's own artist-painted skin weights)")


def build_embedded_rig(points, glb_path, source_name="model"):
    """Factory: build an EmbeddedRig if `glb_path` carries a skin, else None
    (caller falls back to the template/heuristic auto-rig)."""
    try:
        if not glb_path or not os.path.exists(glb_path):
            return None
        if not has_embedded_skin(glb_path):
            return None
        rig = EmbeddedRig(points, glb_path, source_name)
        return rig if rig.ok else None
    except Exception as e:
        print(f"[EmbeddedRig] build failed: {e}")
        return None
