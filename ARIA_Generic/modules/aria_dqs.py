"""aria_dqs.py — dual-quaternion skinning (volume-preserving) for ARIA.

Linear-blend skinning (LBS) averages per-bone POSITIONS. A weighted average
of two rigid results is NOT itself rigid: it cuts the corner, so a limb
LOSES CROSS-SECTION as it swings — the thigh visibly thins mid-stride and
the elbow/wrist pinch. That is the "leg mass changes" artifact.

DQS blends the bone TRANSFORMS as unit dual quaternions and applies the
single blended motion. A normalised blend of rigid motions is still a rigid
motion, so cross-sections are preserved by construction. This is what
Blender's "Preserve Volume" checkbox switches on.

Only rigid per-bone transforms (rotation + translation) are supported,
which is exactly what the pose editor produces.
"""

import numpy as np


def _quat_from_mat(R):
    """Rotation matrix (3,3) -> unit quaternion (w,x,y,z). Shepperd's method,
    numerically stable for all angles including 180 degrees."""
    m = np.asarray(R, np.float64)
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0.0:
        s = np.sqrt(tr + 1.0) * 2.0
        q = np.array([0.25 * s, (m[2, 1] - m[1, 2]) / s,
                      (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s])
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = np.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2.0
        q = np.array([(m[2, 1] - m[1, 2]) / s, 0.25 * s,
                      (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s])
    elif m[1, 1] > m[2, 2]:
        s = np.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2.0
        q = np.array([(m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s,
                      0.25 * s, (m[1, 2] + m[2, 1]) / s])
    else:
        s = np.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2.0
        q = np.array([(m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s,
                      (m[1, 2] + m[2, 1]) / s, 0.25 * s])
    n = np.linalg.norm(q)
    return (q / n).astype(np.float32) if n > 1e-12 else \
        np.array([1, 0, 0, 0], np.float32)


def _qmul(a, b):
    w1, x1, y1, z1 = [float(t) for t in a]
    w2, x2, y2, z2 = [float(t) for t in b]
    return np.array([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
                     w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
                     w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2], np.float32)


def dqs_pose(verts, widx, wval, bone_R, bone_t):
    """Pose `verts` by blending per-bone rigid transforms as dual quats.

    bone_R : {bone_id: (3,3) rotation since rest}
    bone_t : {bone_id: (3,) translation}, so bone i maps v -> R@v + t
             (the editor passes t = posed_head - R @ rest_head).
    Vertices with no usable weight keep their rest position.
    Returns (V,3) float32, or None if no bones supplied.
    """
    verts = np.asarray(verts, np.float32)
    widx = np.asarray(widx, np.int64)
    wval = np.asarray(wval, np.float32)
    V = len(verts)
    ids = sorted(bone_R.keys())
    if not ids:
        return None
    nmax = int(max(ids)) + 1

    dq = np.zeros((nmax, 8), np.float32)
    has = np.zeros(nmax, bool)
    for i in ids:
        q = _quat_from_mat(bone_R[i])
        t = np.asarray(bone_t[i], np.float32)
        qe = 0.5 * _qmul(np.array([0.0, t[0], t[1], t[2]], np.float32), q)
        dq[i, :4] = q
        dq[i, 4:] = qe
        has[i] = True

    safe = np.clip(widx, 0, nmax - 1)
    valid = (widx >= 0) & (widx < nmax) & has[safe]
    wv = np.where(valid, wval, 0.0).astype(np.float32)
    wsum = wv.sum(1)

    # Antipodal fix: q and -q are the same rotation but cancel when summed.
    # Align every contribution with the vertex's dominant bone first.
    dom = safe[np.arange(V), np.argmax(wv, 1)]
    qref = dq[dom, :4]

    acc = np.zeros((V, 8), np.float32)
    for k in range(widx.shape[1]):
        dqk = dq[safe[:, k]]
        sgn = np.where((qref * dqk[:, :4]).sum(1) < 0.0, -1.0, 1.0).astype(np.float32)
        acc += (wv[:, k] * sgn)[:, None] * dqk

    q0, qe = acc[:, :4], acc[:, 4:]
    nrm = np.linalg.norm(q0, axis=1)
    good = (nrm > 1e-9) & (wsum > 1e-6)
    # Normalising back onto the unit dual-quaternion manifold is the step
    # that guarantees the blended motion is RIGID — hence volume-preserving.
    s = np.where(nrm > 1e-9, nrm, 1.0)[:, None]
    q0 = q0 / s
    qe = qe / s

    w0, x = q0[:, :1], q0[:, 1:]
    ew, ev = qe[:, :1], qe[:, 1:]
    cv = np.cross(x, verts) + w0 * verts
    posed = (verts + 2.0 * np.cross(x, cv)
             + 2.0 * (w0 * ev - ew * x + np.cross(x, ev)))
    return np.where(good[:, None], posed, verts).astype(np.float32)
