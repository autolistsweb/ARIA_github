"""aria_gl_render.py — GPU (OpenGL/moderngl) offscreen mesh renderer for ARIA.

A hardware-accelerated replacement for the pure-Python software rasteriser used
by the Model Editor. Renders a triangle mesh (verts + faces + optional
per-vertex colour) to an RGB image using the Radeon iGPU via an offscreen
OpenGL 3.3 context — no window required, so it also works head-less and its
output can be verified by saving a PNG.

Feasibility confirmed on this machine: moderngl 5.12, GL_RENDERER "AMD Radeon(TM)
Graphics", GL 3.3 Core.

Public API
----------
  is_available() -> bool
  GLRenderer(width, height)          # reuse one instance; contexts are costly
      .render(verts, faces, colors=None, rot_x=.., rot_y=.., zoom=..,
              pan=(0,0), bg=(r,g,b)) -> np.uint8 (H,W,3)
  render_once(verts, faces, colors, size, ...) -> np.uint8   # convenience

Camera model matches the editor's orbit convention: the model is rotated by
rot_y (azimuth, radians) then rot_x (elevation), the camera sits back on +Z,
and a perspective projection is applied. Lighting is a camera headlight
(diffuse) plus ambient, giving smooth shaded colour like the software path.
"""

import numpy as np

_VERT_SHADER = """
#version 330
uniform mat4 mvp;
uniform mat4 model;
in vec3 in_pos;
in vec3 in_norm;
in vec3 in_col;
out vec3 v_norm;
out vec3 v_col;
out vec3 v_wpos;
void main() {
    v_col = in_col;
    v_norm = mat3(model) * in_norm;
    v_wpos = (model * vec4(in_pos, 1.0)).xyz;
    gl_Position = mvp * vec4(in_pos, 1.0);
}
"""

_FRAG_SHADER = """
#version 330
in vec3 v_norm;
in vec3 v_col;
in vec3 v_wpos;
uniform vec3 cam_pos;
out vec4 f_color;
void main() {
    vec3 N = normalize(v_norm);
    vec3 L = normalize(cam_pos - v_wpos);      // headlight from the camera
    float diff = max(dot(N, L), 0.0);
    // two-sided so back-facing tris (open meshes) still light
    diff = max(diff, max(dot(-N, L), 0.0));
    float ambient = 0.35;
    float shade = ambient + 0.75 * diff;
    f_color = vec4(clamp(v_col * shade, 0.0, 1.0), 1.0);
}
"""


# ── ID / picking pass ────────────────────────────────────────────────────
# Each fragment reports the vertex (of its triangle) with the largest
# barycentric weight — i.e. the nearest vertex — with its index encoded into
# RGB8 (24-bit). Reading the buffer back and decoding gives a per-pixel vertex
# id that matches the software rasteriser's _vid_buf, so the Magic Wand /
# Paint / Clone click-tools keep working under GPU rendering. Background is
# left white (0xFFFFFF) and decoded to -1.
_ID_VERT = """
#version 330
uniform mat4 mvp;
in vec3 in_pos;
in vec3 in_ids;    // the 3 real vertex indices of this triangle (same per corner)
in vec3 in_bary;   // (1,0,0)/(0,1,0)/(0,0,1) at the 3 corners
flat out vec3 f_ids;
out vec3 v_bary;
void main() {
    f_ids = in_ids;
    v_bary = in_bary;
    gl_Position = mvp * vec4(in_pos, 1.0);
}
"""

_ID_FRAG = """
#version 330
flat in vec3 f_ids;
in vec3 v_bary;
out vec4 f_color;
void main() {
    int k = 0;
    if (v_bary.y >= v_bary.x && v_bary.y >= v_bary.z) k = 1;
    else if (v_bary.z >= v_bary.x && v_bary.z >= v_bary.y) k = 2;
    float idf = (k == 0) ? f_ids.x : ((k == 1) ? f_ids.y : f_ids.z);
    int id = int(idf + 0.5);
    float r = float(id & 255) / 255.0;
    float g = float((id >> 8) & 255) / 255.0;
    float b = float((id >> 16) & 255) / 255.0;
    f_color = vec4(r, g, b, 1.0);
}
"""


def is_available():
    try:
        import moderngl  # noqa: F401
        return True
    except Exception:
        return False


class ThreadedGLRenderer:
    """A GLRenderer that lives on ONE thread and is driven from any other.

    An OpenGL context is bound to the thread that created it. The editor
    renders each frame on a fresh background thread, and built the renderer
    lazily inside that thread — so the context belonged to whichever worker
    happened to draw the first frame, and every later frame came from a
    different thread and could touch nothing. That is what produced

        _get_gl failed: cannot create renderbuffer
        GPU render failed, software fallback: Error('cannot create buffer')

    including at 640x480, where size plainly was not the problem. The GPU
    path therefore almost always fell through to the software rasteriser,
    which is why frames cost 1.4-11s instead of ~0.15s.

    Fix: create the context once on a dedicated long-lived thread and
    marshal every GL call to it. Callers keep the same simple synchronous
    API (`render_frame`, `resize`) and block until the owning thread has
    done the work.
    """

    def __init__(self, width, height, timeout=60.0):
        import threading, queue
        self._timeout = float(timeout)
        self._q_in = queue.Queue()
        self._q_out = queue.Queue()
        self._lock = threading.Lock()      # one in-flight call at a time
        self._ready = threading.Event()
        self._init_err = None
        self._size = (int(width), int(height))
        self._thread = threading.Thread(
            target=self._loop, name="ARIA-GL", daemon=True)
        self._thread.start()
        if not self._ready.wait(self._timeout):
            raise RuntimeError("GL thread did not start")
        if self._init_err is not None:
            raise RuntimeError(self._init_err)

    def _loop(self):
        try:
            self._r = GLRenderer(*self._size)
        except Exception as e:
            self._init_err = f"{type(e).__name__}: {e}"
            self._ready.set()
            return
        self._ready.set()
        while True:
            item = self._q_in.get()
            if item is None:
                break
            name, args, kw = item
            try:
                self._q_out.put((getattr(self._r, name)(*args, **kw), None))
            except Exception as e:
                self._q_out.put((None, e))

    def _call(self, name, *args, **kw):
        with self._lock:
            if not self._thread.is_alive():
                raise RuntimeError("GL thread died")
            self._q_in.put((name, args, kw))
            try:
                result, err = self._q_out.get(timeout=self._timeout)
            except Exception:
                raise RuntimeError(f"GL call {name!r} timed out")
        if err is not None:
            raise err
        return result

    def render_frame(self, *args, **kw):
        return self._call("render_frame", *args, **kw)

    def render(self, *args, **kw):
        return self._call("render", *args, **kw)

    def render_ids(self, *args, **kw):
        return self._call("render_ids", *args, **kw)

    def resize(self, width, height):
        return self._call("resize", width, height)

    def close(self):
        try:
            self._q_in.put(None)
        except Exception:
            pass


def _perspective(fovy_deg, aspect, near, far):
    f = 1.0 / np.tan(np.radians(fovy_deg) / 2.0)
    m = np.zeros((4, 4), np.float32)
    m[0, 0] = f / aspect
    m[1, 1] = f
    m[2, 2] = (far + near) / (near - far)
    m[2, 3] = (2 * far * near) / (near - far)
    m[3, 2] = -1.0
    return m


def _rot_x(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[1, 0, 0, 0], [0, c, -s, 0], [0, s, c, 0], [0, 0, 0, 1]],
                    np.float32)


def _rot_y(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0, s, 0], [0, 1, 0, 0], [-s, 0, c, 0], [0, 0, 0, 1]],
                    np.float32)


def _vertex_normals(verts, faces):
    norms = np.zeros(verts.shape, np.float64)
    tris = verts[faces]
    fn = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    for i in range(3):
        np.add.at(norms, faces[:, i], fn)
    ln = np.linalg.norm(norms, axis=1, keepdims=True)
    ln[ln == 0] = 1.0
    return (norms / ln).astype(np.float32)


class GLRenderer:
    def __init__(self, width=800, height=600):
        import moderngl
        self.w, self.h = int(width), int(height)
        self.ctx = moderngl.create_standalone_context()
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.prog = self.ctx.program(vertex_shader=_VERT_SHADER,
                                     fragment_shader=_FRAG_SHADER)
        self.id_prog = self.ctx.program(vertex_shader=_ID_VERT,
                                        fragment_shader=_ID_FRAG)
        self.fbo = self.ctx.simple_framebuffer((self.w, self.h))
        self.id_fbo = self.ctx.simple_framebuffer((self.w, self.h))

    def resize(self, width, height):
        w, h = int(width), int(height)
        if (w, h) != (self.w, self.h):
            self.w, self.h = w, h
            self.fbo = self.ctx.simple_framebuffer((w, h))
            self.id_fbo = self.ctx.simple_framebuffer((w, h))

    def _camera(self, rot_x, rot_y, zoom, pan):
        model = _rot_x(rot_x) @ _rot_y(rot_y)
        cam_z = 3.0 / max(zoom, 1e-3)
        cam_pos = np.array([-pan[0], -pan[1], cam_z], np.float32)
        view = np.eye(4, dtype=np.float32)
        view[0, 3] = pan[0]
        view[1, 3] = pan[1]
        view[2, 3] = -cam_z
        proj = _perspective(40.0, self.w / float(self.h), 0.05, 100.0)
        mvp = (proj @ view @ model).astype(np.float32)
        return mvp, model, cam_pos

    def render_ids(self, verts, faces, rot_x=0.15, rot_y=0.5, zoom=1.0,
                   pan=(0.0, 0.0)):
        """Return an (H,W) int32 vertex-id buffer (nearest vertex per pixel,
        -1 for background) — the GPU equivalent of the software _vid_buf."""
        import moderngl
        v = np.asarray(verts, np.float32)
        f = np.asarray(faces, np.int32)
        mvp, _, _ = self._camera(rot_x, rot_y, zoom, pan)
        self.id_prog["mvp"].write(mvp.T.tobytes())
        self.id_fbo.use()
        self.id_fbo.clear(1.0, 1.0, 1.0, 1.0)              # white = background

        # THIS PASS IS WHY GPU RENDERING KEPT DYING.
        # It cannot use an index buffer — each fragment needs to see all
        # three of its triangle's vertex ids — so every triangle is expanded
        # to three standalone vertices carrying pos+ids+barycentric: 9 floats
        # per corner, 108 bytes per face. That is ~12x the indexed size.
        #
        # As ONE buffer that is fine on a small mesh and fatal on a real one:
        #     21,556 verts /  34,112 faces ->  3.7 MB  -> worked (0.13-0.18s)
        #    212,866 verts / 399,451 faces -> 43.1 MB  -> moderngl raised
        #                                     Error('cannot create buffer')
        # Confirmed against render_debug.log: every success in the log is the
        # small mesh, every failure is the large one. On a shared-memory
        # integrated GPU a single 43 MB VBO simply fails to allocate, and the
        # editor silently fell back to the software rasteriser — which is why
        # frames took 1.5-8s instead of 0.15s.
        #
        # Draw it in bounded chunks instead. Depth testing is already on, so
        # accumulating successive chunks into the same framebuffer gives the
        # identical result, and no single allocation is large enough to fail.
        BYTES_PER_FACE = 3 * 9 * 4
        CHUNK_BYTES = 8 * 1024 * 1024
        step = max(1, CHUNK_BYTES // BYTES_PER_FACE)
        eye3 = np.eye(3, dtype=np.float32)
        for start in range(0, len(f), step):
            fc = f[start:start + step]
            tri_pos = v[fc].reshape(-1, 3)                    # (3m,3)
            tri_ids = np.repeat(fc.astype(np.float32), 3, axis=0)
            bary = np.tile(eye3, (len(fc), 1))
            inter = np.hstack([tri_pos, tri_ids, bary]).astype(np.float32)
            vbo = vao = None
            try:
                vbo = self.ctx.buffer(inter.tobytes())
                vao = self.ctx.vertex_array(
                    self.id_prog,
                    [(vbo, "3f 3f 3f", "in_pos", "in_ids", "in_bary")])
                vao.render(moderngl.TRIANGLES)
            finally:
                # Release even if the draw raised, or a failed frame leaks
                # VRAM and makes the NEXT frame fail too.
                if vao is not None:
                    vao.release()
                if vbo is not None:
                    vbo.release()
        raw = np.frombuffer(self.id_fbo.read(components=3), np.uint8)
        raw = np.flipud(raw.reshape(self.h, self.w, 3)).astype(np.int32)
        vid = raw[:, :, 0] + (raw[:, :, 1] << 8) + (raw[:, :, 2] << 16)
        vid[vid == 0xFFFFFF] = -1
        return vid

    def render_frame(self, verts, faces, colors=None, **kw):
        """Convenience: (rgb image, id buffer) sharing one camera."""
        img = self.render(verts, faces, colors, **kw)
        ids = self.render_ids(verts, faces,
                              rot_x=kw.get("rot_x", 0.15),
                              rot_y=kw.get("rot_y", 0.5),
                              zoom=kw.get("zoom", 1.0),
                              pan=kw.get("pan", (0.0, 0.0)))
        return img, ids

    def render(self, verts, faces, colors=None, rot_x=0.15, rot_y=0.5,
               zoom=1.0, pan=(0.0, 0.0), bg=(0.04, 0.04, 0.05)):
        import moderngl
        v = np.asarray(verts, np.float32)
        f = np.asarray(faces, np.int32)
        if colors is None:
            c = np.full(v.shape, 0.7, np.float32)
        else:
            c = np.asarray(colors, np.float32)[:, :3]
            if c.max() > 1.001:
                c = c / 255.0
        n = _vertex_normals(v, f)

        mvp, model, cam_pos = self._camera(rot_x, rot_y, zoom, pan)

        inter = np.hstack([v, n, c]).astype(np.float32)
        vbo = ibo = vao = None
        try:
            vbo = self.ctx.buffer(inter.tobytes())
            ibo = self.ctx.buffer(f.tobytes())
            vao = self.ctx.vertex_array(
                self.prog,
                [(vbo, "3f 3f 3f", "in_pos", "in_norm", "in_col")],
                ibo)
            self.prog["mvp"].write(mvp.T.tobytes())
            self.prog["model"].write(model.T.tobytes())
            self.prog["cam_pos"].value = tuple(float(x) for x in cam_pos)

            self.fbo.use()
            self.fbo.clear(bg[0], bg[1], bg[2], 1.0)
            vao.render(moderngl.TRIANGLES)
            data = self.fbo.read(components=3)
            img = np.frombuffer(data, np.uint8).reshape(self.h, self.w, 3)
            img = np.flipud(img).copy()      # GL origin is bottom-left
        finally:
            # Buffers must go back even when the draw raises: this pass is
            # indexed (v: 9 floats/vertex, f: 3 ints/face) so it is far
            # smaller than the id pass, but a leak here would still starve
            # the next frame's allocation on a shared-memory GPU.
            for _b in (vao, ibo, vbo):
                if _b is not None:
                    try:
                        _b.release()
                    except Exception:
                        pass
        return img


_SINGLETON = {}


def render_once(verts, faces, colors=None, size=(800, 600), **kw):
    key = (int(size[0]), int(size[1]))
    r = _SINGLETON.get("r")
    if r is None:
        r = GLRenderer(*key)
        _SINGLETON["r"] = r
    else:
        r.resize(*key)
    return r.render(verts, faces, colors, **kw)


if __name__ == "__main__":
    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from aria_studio import _load_mesh_from_file
    path = sys.argv[1]
    v, f, c = _load_mesh_from_file(path)
    if v is None or f is None:
        print("not a mesh (splat or load fail)"); sys.exit(1)
    # normalise like the editor does
    v = np.asarray(v, np.float32)
    v = v - np.median(v, axis=0)
    s = np.percentile(np.linalg.norm(v, axis=1), 97) or 1.0
    v = v / s * 1.0
    from PIL import Image
    img = render_once(v, f, c, size=(700, 700), rot_x=0.1, rot_y=0.7, zoom=1.0)
    out = os.path.join(os.path.dirname(path), "_glrender_test.png")
    Image.fromarray(img).save(out)
    print("saved", out, "colour std", round(float(img.std()), 1))
