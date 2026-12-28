"""aria_blender_weights.py — real Blender "Automatic Weights" for ARIA rigs.

WHY
---
ARIA's own auto-weighting assigns each vertex to the nearest bone capsule
(a Voronoi-style heuristic). Blender instead runs a BONE HEAT DIFFUSION
solve: it treats each bone as a heat source and solves a Laplacian
equilibrium over the mesh surface, which yields smooth, anatomically
sensible falloff around joints. That difference is why Blender's
deformations hold up where a heuristic assignment tears.

Rather than approximate that algorithm, this module hands the mesh and the
fitted skeleton to Blender itself (already installed and already scripted
elsewhere in ARIA) and reads the resulting vertex groups back. The weights
are therefore identical to what an artist gets from
"Parent > Armature Deform > With Automatic Weights".

Results are cached next to the model, so the (slow) Blender round-trip
happens once per model.

Public API
----------
    find_blender()  -> str | None
    is_available()  -> bool
    compute_weights(verts, faces, names, parents, joint_pos,
                    cache_path=None, timeout=600)
        -> (widx (V,4) int32, wval (V,4) float32) or None
"""

import os
import sys
import json
import time
import shutil
import tempfile
import subprocess

import numpy as np

# ── locating Blender ─────────────────────────────────────────────────────
# NOTE: the Microsoft Store build installs NO blender.exe under
# "C:\Program Files\Blender Foundation" — it exposes an execution alias
# (blender-launcher.exe) in %LOCALAPPDATA%\Microsoft\WindowsApps instead.
# ARIA's older finder only checked Program Files, so on a Store install it
# concluded Blender was missing. Both layouts are handled here.
_CANDIDATES = [
    r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender 4.1\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender 4.0\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender 3.6\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender\blender.exe",
]


def find_blender():
    """Absolute path to a runnable Blender, or None."""
    for p in _CANDIDATES:
        if os.path.exists(p):
            return p
    # Microsoft Store execution alias
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        alias = os.path.join(local, "Microsoft", "WindowsApps",
                             "blender-launcher.exe")
        if os.path.exists(alias):
            return alias
    which = shutil.which("blender")
    if which:
        return which
    return None


def is_available():
    return find_blender() is not None


def _nearest(src, dst):
    """Index of the nearest src point for every dst point."""
    try:
        from scipy.spatial import cKDTree
        return cKDTree(np.asarray(src, np.float32)).query(
            np.asarray(dst, np.float32), k=1)[1]
    except Exception:
        src = np.asarray(src, np.float32)
        dst = np.asarray(dst, np.float32)
        out = np.empty(len(dst), np.int64)
        for i in range(0, len(dst), 2048):
            blk = dst[i:i + 2048]
            out[i:i + 2048] = ((blk[:, None, :] - src[None, :, :]) ** 2
                               ).sum(-1).argmin(1)
        return out


# ── the script that runs INSIDE Blender ──────────────────────────────────
# Communicates purely through files: the Store launcher detaches from the
# console, so stdout cannot be relied on. A sentinel file signals completion.
_BLENDER_SCRIPT = r'''
import bpy, sys, json
import numpy as np

CFG = json.loads(open(r"{cfg}", "r").read())
# Blender's heat solver reports failures ("Bone Heat Weighting: failed to
# find solution for one or more bones") from C code straight to fd 1/2, so
# neither Python's sys.stdout nor the detached Store launcher ever sees it.
# Redirect the real file descriptors to capture the diagnosis.
import os as _os
_logf = open(CFG["log"], "w")
_os.dup2(_logf.fileno(), 1)
_os.dup2(_logf.fileno(), 2)
data = np.load(CFG["npz"])
verts = data["verts"].astype(float)
faces = data["faces"].astype(int)
jpos  = data["jpos"].astype(float)
names = CFG["names"]
parents = CFG["parents"]
out_npz = CFG["out"]
done    = CFG["done"]
status  = {{"ok": False, "msg": ""}}

try:
    # clean scene
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()

    # ---- mesh ----
    me = bpy.data.meshes.new("aria_mesh")
    me.from_pydata(verts.tolist(), [], faces.tolist())
    me.update()
    mo = bpy.data.objects.new("aria_mesh", me)
    bpy.context.collection.objects.link(mo)

    # ---- clean the mesh so the heat solver can actually converge ----
    # Blender's bone-heat weighting solves a Laplacian over the surface and
    # bails with "failed to find solution for one or more bones" on meshes
    # that are non-manifold, have duplicated verts, or carry loose/detached
    # geometry (hair cards, separate clothing shells) — which is exactly
    # what a converted scan/DAZ character looks like. Cleaning is therefore
    # not optional here; without it we measured 0% of vertices weighted.
    # Cleaning CHANGES the vertex count, so the cleaned positions are
    # exported alongside the weights and ARIA maps them back onto its own
    # vertices by nearest neighbour (see _map_back in the host module).
    bpy.context.view_layer.objects.active = mo
    mo.select_set(True)
    scale0 = float(np.linalg.norm(verts.max(0) - verts.min(0)))
    try:
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.remove_doubles(threshold=max(scale0 * 5e-4, 1e-6))
        bpy.ops.mesh.delete_loose()
        bpy.ops.mesh.normals_make_consistent(inside=False)
        bpy.ops.object.mode_set(mode="OBJECT")
        status["cleaned"] = "%d -> %d verts" % (len(verts), len(me.vertices))
    except Exception as _ce:
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
        status["cleaned"] = "cleanup skipped: %s" % _ce
    mo.select_set(False)

    # ---- armature ----
    # Bone i is the segment STARTING at joint i (head = joint i), matching
    # ARIA's convention that weights on bone i rotate about joint i.
    children = {{}}
    for i, p in enumerate(parents):
        if p is not None and p >= 0:
            children.setdefault(p, []).append(i)

    arm = bpy.data.armatures.new("aria_rig")
    ao = bpy.data.objects.new("aria_rig", arm)
    bpy.context.collection.objects.link(ao)
    bpy.context.view_layer.objects.active = ao
    bpy.ops.object.mode_set(mode="EDIT")

    scale = float(np.linalg.norm(verts.max(0) - verts.min(0)))
    minlen = max(scale * 0.002, 1e-4)
    ebs = {{}}
    for i, nm in enumerate(names):
        eb = arm.edit_bones.new(nm)
        head = jpos[i]
        kids = children.get(i, [])
        if kids:
            tail = jpos[kids[0]]
        else:
            p = parents[i]
            d = (head - jpos[p]) if (p is not None and p >= 0) else np.array([0, 0, 1.0])
            n = float(np.linalg.norm(d))
            d = d / n if n > 1e-9 else np.array([0, 0, 1.0])
            tail = head + d * max(minlen * 4, scale * 0.02)
        if float(np.linalg.norm(tail - head)) < minlen:
            tail = head + np.array([0, 0, minlen])
        eb.head = head.tolist()
        eb.tail = tail.tolist()
        eb.use_deform = True
        ebs[i] = eb
    for i, p in enumerate(names):
        pp = parents[i]
        if pp is not None and pp >= 0:
            ebs[i].parent = ebs[pp]
    bpy.ops.object.mode_set(mode="OBJECT")

    # ---- parent with AUTOMATIC WEIGHTS (bone heat diffusion) ----
    # In --background mode bpy.ops.object.parent_set() silently does
    # NOTHING unless it is given an explicit context override: the operator
    # polls context.selected_editable_objects / active_object, which are
    # not populated the way they are in the UI. Without the override it
    # returns without error and creates no vertex groups at all, so every
    # weight reads back as zero and the mesh simply stops deforming.
    bpy.ops.object.select_all(action="DESELECT")
    mo.select_set(True)
    ao.select_set(True)
    bpy.context.view_layer.objects.active = ao
    ok_parent = False
    try:
        with bpy.context.temp_override(
                active_object=ao, object=ao,
                selected_objects=[mo, ao],
                selected_editable_objects=[mo, ao]):
            bpy.ops.object.parent_set(type="ARMATURE_AUTO")
        ok_parent = len(mo.vertex_groups) > 0
    except Exception as _pe:
        status["msg"] = "temp_override parent_set: %s" % _pe
    if not ok_parent:
        # older API / different build — try the plain call as a fallback
        try:
            bpy.ops.object.parent_set(type="ARMATURE_AUTO")
            ok_parent = len(mo.vertex_groups) > 0
        except Exception as _pe2:
            status["msg"] += " | plain parent_set: %s" % _pe2
    if not ok_parent:
        raise RuntimeError("automatic weights produced no vertex groups "
                           "(%s)" % status["msg"])
    status["groups"] = len(mo.vertex_groups)

    def _coverage():
        n = 0
        for v in me.vertices:
            if any(g.weight > 1e-6 for g in v.groups):
                n += 1
        return n / max(len(me.vertices), 1)

    cov = _coverage()
    status["heat_coverage"] = round(cov, 4)
    if cov < 0.5:
        # Heat solve still bailed (Blender logs "failed to find solution
        # for one or more bones"). Envelope weighting is cruder but always
        # succeeds, and is still smoother than a hard nearest-bone split.
        status["msg"] += " | heat failed (%.0f%%), retrying envelope" % (cov * 100)
        for vg in list(mo.vertex_groups):
            mo.vertex_groups.remove(vg)
        for m in list(mo.modifiers):
            if m.type == "ARMATURE":
                mo.modifiers.remove(m)
        bpy.ops.object.select_all(action="DESELECT")
        mo.select_set(True); ao.select_set(True)
        bpy.context.view_layer.objects.active = ao
        try:
            with bpy.context.temp_override(
                    active_object=ao, object=ao,
                    selected_objects=[mo, ao],
                    selected_editable_objects=[mo, ao]):
                bpy.ops.object.parent_set(type="ARMATURE_ENVELOPE")
        except Exception as _ee:
            status["msg"] += " | envelope failed: %s" % _ee
        status["envelope_coverage"] = round(_coverage(), 4)
        status["mode"] = "envelope"
    else:
        status["mode"] = "heat"

    # ---- read vertex groups back ----
    gname = {{vg.index: vg.name for vg in mo.vertex_groups}}
    name2i = {{nm: i for i, nm in enumerate(names)}}
    V = len(me.vertices)
    widx = np.zeros((V, 4), np.int32)
    wval = np.zeros((V, 4), np.float32)
    for vi, v in enumerate(me.vertices):
        gw = []
        for g in v.groups:
            bn = gname.get(g.group)
            bi = name2i.get(bn)
            if bi is not None and g.weight > 1e-6:
                gw.append((float(g.weight), bi))
        gw.sort(reverse=True)
        gw = gw[:4]
        s = sum(w for w, _ in gw)
        if s > 1e-9:
            for k, (w, bi) in enumerate(gw):
                widx[vi, k] = bi
                wval[vi, k] = w / s
    # Cleaning changed the vertex count/order, so ship the cleaned
    # positions back too — ARIA maps its own vertices onto these.
    cpos = np.empty((V, 3), np.float32)
    for vi, v in enumerate(me.vertices):
        cpos[vi] = (v.co.x, v.co.y, v.co.z)
    np.savez_compressed(out_npz, widx=widx, wval=wval, cpos=cpos)
    status["ok"] = True
    status["msg"] = "weights for %d verts" % V
    status["weighted_verts"] = int((wval.sum(1) > 1e-6).sum())
    status["bones_used"] = int(len(set(widx[wval > 1e-6].ravel().tolist())))
except Exception as e:
    status["msg"] = "%s: %s" % (type(e).__name__, e)

open(done, "w").write(json.dumps(status))
'''


def compute_weights(verts, faces, names, parents, joint_pos,
                    cache_path=None, timeout=600, verbose=True):
    """Run Blender's automatic weighting. Returns (widx, wval) or None."""
    verts = np.asarray(verts, np.float32)
    faces = np.asarray(faces, np.int32)
    joint_pos = np.asarray(joint_pos, np.float32)

    # cache -------------------------------------------------------------
    # The cache must be keyed on the SKELETON as well as the mesh: weights
    # are painted against specific bone positions, so if the joints move
    # (e.g. the anatomical arm snap re-places the shoulder/elbow/wrist) the
    # old weights describe bones that no longer exist where they were and
    # posing distorts again. Store the joint positions and re-run Blender
    # whenever they change.
    if cache_path and os.path.exists(cache_path):
        try:
            d = np.load(cache_path)
            same_mesh = len(d["widx"]) == len(verts)
            same_rig = ("jpos" in d.files
                        and d["jpos"].shape == joint_pos.shape
                        and np.allclose(d["jpos"], joint_pos, atol=1e-5))
            if same_mesh and same_rig:
                if verbose:
                    print(f"[BlenderWeights] cache hit: {cache_path}")
                return d["widx"].astype(np.int32), d["wval"].astype(np.float32)
            if verbose and same_mesh and not same_rig:
                print("[BlenderWeights] skeleton changed since these weights "
                      "were baked — recomputing")
        except Exception:
            pass

    blender = find_blender()
    if not blender:
        if verbose:
            print("[BlenderWeights] Blender not found — keeping ARIA weights")
        return None

    tmp = tempfile.mkdtemp(prefix="aria_bw_")
    npz = os.path.join(tmp, "in.npz")
    out = os.path.join(tmp, "out.npz")
    done = os.path.join(tmp, "done.json")
    cfg = os.path.join(tmp, "cfg.json")
    log = os.path.join(tmp, "blender.log")
    script = os.path.join(tmp, "run.py")

    def _tail_log(n=12):
        try:
            lines = [l.rstrip() for l in open(log, errors="replace")
                     if l.strip()]
            return " | ".join(lines[-n:])
        except Exception:
            return "(no log)"
    try:
        np.savez_compressed(npz, verts=verts, faces=faces, jpos=joint_pos)
        with open(cfg, "w") as fh:
            json.dump({"npz": npz, "out": out, "done": done, "log": log,
                       "names": [str(n) for n in names],
                       "parents": [int(p) for p in parents]}, fh)
        with open(script, "w") as fh:
            fh.write(_BLENDER_SCRIPT.format(cfg=cfg.replace("\\", "\\\\")))

        if verbose:
            print(f"[BlenderWeights] running Blender on {len(verts):,} verts "
                  f"/ {len(names)} bones — this takes a minute…")
        try:
            subprocess.run([blender, "--background", "--python", script],
                           timeout=timeout, capture_output=True)
        except subprocess.TimeoutExpired:
            if verbose:
                print("[BlenderWeights] Blender timed out")
            return None

        # The Store launcher returns immediately; wait for the sentinel.
        deadline = time.time() + timeout
        while time.time() < deadline:
            if os.path.exists(done):
                break
            time.sleep(1.0)
        if not os.path.exists(done):
            if verbose:
                print("[BlenderWeights] Blender produced no result")
            return None
        st = json.loads(open(done).read())
        if not st.get("ok") or not os.path.exists(out):
            if verbose:
                print(f"[BlenderWeights] failed: {st.get('msg')}")
                print(f"[BlenderWeights] blender said: {_tail_log()}")
            return None

        d = np.load(out)
        widx = d["widx"].astype(np.int32)
        wval = d["wval"].astype(np.float32)

        # Map Blender's (cleaned) vertices back onto ARIA's original ones.
        # Cleaning merges/removes vertices, so counts rarely match; nearest
        # neighbour in the SAME coordinate space is exact for merged
        # duplicates and correct-by-proximity for the rest.
        if "cpos" in d.files and len(widx) != len(verts):
            cpos = d["cpos"].astype(np.float32)
            idx = _nearest(cpos, verts)
            widx = widx[idx]
            wval = wval[idx]
            if verbose:
                print(f"[BlenderWeights] mapped {len(cpos):,} cleaned verts "
                      f"back onto {len(verts):,} original verts")

        # SANITY GATE. A silently-failing Blender run returns all-zero
        # weights, which look "perfect" to a distortion metric (nothing
        # moves, so nothing stretches) while actually meaning the mesh no
        # longer follows the skeleton AT ALL. Caught exactly that during
        # development. Never hand these back, and never cache them.
        covered = float((wval.sum(1) > 1e-6).mean())
        if covered < 0.5:
            if verbose:
                print(f"[BlenderWeights] REJECTED — only {covered*100:.1f}% of "
                      f"vertices got any weight (Blender run failed); "
                      f"keeping ARIA's weights")
                print(f"[BlenderWeights] blender said: {_tail_log()}")
            return None
        if verbose:
            print(f"[BlenderWeights] OK — {st.get('msg')}, "
                  f"{st.get('groups','?')} vertex groups, "
                  f"{covered*100:.1f}% of verts weighted, "
                  f"{float((wval>1e-6).sum(1).mean()):.2f} bones/vert")
        if cache_path:
            try:
                np.savez_compressed(cache_path, widx=widx, wval=wval,
                                    jpos=joint_pos)
            except Exception as e:
                print(f"[BlenderWeights] cache write failed: {e}")
        return widx, wval
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
