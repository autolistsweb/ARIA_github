"""aria_meshroom.py - turn a folder of photos into a 3D model with Meshroom.

Standard library only. Runs the portable Meshroom's command-line runner
(meshroom_batch) with the built-in "photogrammetryDraft" pipeline, which skips
the depth-map step (the only step that needs an NVIDIA/CUDA card). It runs on a
CPU-only PC; the price is a lower-quality mesh than Meshroom's full pipeline.
Nothing here uses the internet. The chat command lives in Aria's main file and
is added by patch_meshroom.py.
"""
import os, re, shutil, subprocess, sys, threading, time, json

DEFAULT_DIR = os.path.join(os.path.expanduser("~"), "Desktop", "Meshroom-2023.3.0")
PIPELINE = "photogrammetryDraft"
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp")
MIN_PHOTOS, GOOD_PHOTOS, SLOW_PHOTOS = 3, 20, 80
MESH_EXTS = (".obj", ".glb", ".gltf", ".ply")

STAGES = ["CameraInit", "FeatureExtraction", "ImageMatching", "FeatureMatching",
          "StructureFromMotion", "Meshing", "MeshFiltering", "Texturing", "Publish"]
_STAGE_RE = re.compile(r"^\s*\[\d+/\d+\]\s+([A-Za-z]+)\s*$")
_LOGFILE_RE = re.compile(r"logFile:\s*(.+?)\s*$")


def _batch_names():
    return ("meshroom_batch.exe", "meshroom_batch")


def find_meshroom(config_dir=None):
    """Return the path of meshroom_batch, or None. Order: aria_meshroom.json
    ({"meshroom_dir": ...}) next to this file, env ARIA_MESHROOM_DIR, default."""
    cands = []
    cfg = os.path.join(config_dir or os.path.dirname(os.path.abspath(__file__)),
                       "aria_meshroom.json")
    try:
        with open(cfg, encoding="utf-8") as f:
            cands.append(json.load(f).get("meshroom_dir", ""))
    except Exception:
        pass
    cands += [os.environ.get("ARIA_MESHROOM_DIR", ""), DEFAULT_DIR]
    for base in cands:
        if not base or not os.path.isdir(base):
            continue
        base = base.rstrip("\\/")
        for depth_root, dirs, files in os.walk(base):
            if depth_root[len(base):].count(os.sep) > 2:
                dirs[:] = []
                continue
            for n in _batch_names():
                if n in files:
                    return os.path.join(depth_root, n)
    return None


def list_images(folder):
    try:
        return sorted(f for f in os.listdir(folder)
                      if f.lower().endswith(IMAGE_EXTS))
    except OSError:
        return []


def parse_folder(rest):
    """Pull a folder path out of the text after the command word. Accepts a
    "quoted path" or a bare Windows/Unix path (trailing words are dropped)."""
    rest = (rest or "").strip()
    if not rest:
        return None
    m = re.match(r'^["\u201c\']([^"\u201d\']+)["\u201d\']', rest)
    if m:
        return m.group(1).strip()
    m = re.match(r"^([A-Za-z]:[\\/][^\r\n]*?)(?=\s+(?:please|now|and|then|with|using)\b|$)", rest, re.I)
    if m:
        return m.group(1).strip()
    m = re.match(r"^(/\S[^\r\n]*?)(?=\s+(?:please|now|and|then|with|using)\b|$)", rest, re.I)
    return m.group(1).strip() if m else None


def check_photos(n):
    """-> (ok, warning_or_error_text)"""
    if n < MIN_PHOTOS:
        return False, (f"I found {n} photo(s). Meshroom needs at least {MIN_PHOTOS}, "
                       f"and works best with {GOOD_PHOTOS}+ overlapping shots of the "
                       f"same object from different angles.")
    if n < GOOD_PHOTOS:
        return True, (f"Only {n} photos - it will run, but results are usually poor "
                      f"below {GOOD_PHOTOS}.")
    if n > SLOW_PHOTOS:
        return True, (f"{n} photos is a lot for a CPU-only run - expect hours. "
                      f"Try about 30-60 if you can.")
    return True, ""


def build_command(exe, img_dir, out_dir, cache_dir):
    return [exe, "-i", img_dir, "-p", PIPELINE, "-o", out_dir, "--cache", cache_dir]


def stage_in(line):
    """Stage name from a Meshroom header line like '[5/10] StructureFromMotion'.
    File paths and command lines that merely contain a stage name are ignored."""
    m = _STAGE_RE.match(line or "")
    return m.group(1) if m and m.group(1) in STAGES + ["PrepareDenseScene", "DepthMapFilter", "DepthMap"] else None


def log_excerpt(path, n=25):
    """Last lines of a node's own log file (where Meshroom writes the real error)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = [l.rstrip() for l in f if l.strip()]
    except OSError:
        return ""
    return "\n".join(lines[-n:])


def sfm_summary(cache_dir):
    """(calibrated, total) photos from the newest StructureFromMotion log, or None."""
    best = None
    root = os.path.join(cache_dir, "StructureFromMotion")
    try:
        for d in os.listdir(root):
            p = os.path.join(root, d, "log")
            if os.path.isfile(p) and (best is None or os.path.getmtime(p) > os.path.getmtime(best)):
                best = p
        if not best:
            return None
        txt = open(best, encoding="utf-8", errors="replace").read()
    except OSError:
        return None
    cal = re.findall(r"# cameras calibrated:\s*(\d+)", txt)
    tot = re.findall(r"# input images:\s*(\d+)", txt)
    return (int(cal[-1]), int(tot[-1])) if cal and tot else None


def explain_failure(cache_dir):
    """Plain-English reason when Meshroom could not match the photos, else ''."""
    s = sfm_summary(cache_dir)
    if s and s[1] and s[0] < max(3, s[1] // 2):
        return ("Meshroom could only place %d of your %d photos, so there was nothing to "
                "build a 3D shape from. The photos need much more overlap: 30+ sharp shots "
                "of one still object, moving around it in small steps, with every photo "
                "sharing most of its view with the next." % s)
    return ""


def find_result(*roots):
    """Best mesh under the given folders: textured OBJ first, then any OBJ
    in a Texturing/MeshFiltering/Meshing folder, then anything else."""
    found = []
    for root in roots:
        for r, _d, files in os.walk(root):
            for fn in files:
                if fn.lower().endswith(MESH_EXTS):
                    found.append(os.path.join(r, fn))
    if not found:
        return None
    def score(p):
        low = p.lower().replace("\\", "/")
        s = 0
        if "texturedmesh" in low: s += 100
        if "/texturing/" in low: s += 40
        if "/meshfiltering/" in low: s += 20
        if "/meshing/" in low: s += 10
        if low.endswith(".obj"): s += 5
        return (s, os.path.getmtime(p))
    return max(found, key=score)


def _safe(name):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "photos"


def install_result(mesh, models_dir, job_name):
    """Copy the mesh plus its .mtl and texture images into
    <models_dir>/<job_name>/ and return the path relative to models_dir."""
    dst_dir = os.path.join(models_dir, job_name)
    os.makedirs(dst_dir, exist_ok=True)
    src_dir = os.path.dirname(mesh)
    stem = os.path.splitext(os.path.basename(mesh))[0]
    for fn in os.listdir(src_dir):
        low = fn.lower()
        keep = (fn == os.path.basename(mesh)
                or (low.endswith(".mtl") and fn.startswith(stem))
                or low.endswith((".png", ".jpg", ".jpeg", ".exr")))
        if keep:
            try:
                shutil.copy2(os.path.join(src_dir, fn), os.path.join(dst_dir, fn))
            except OSError:
                pass
    return (job_name + "/" + os.path.basename(mesh))


def _kill_tree(proc):
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, creationflags=0x08000000)
        else:
            proc.kill()
    except Exception:
        try: proc.kill()
        except Exception: pass


class MeshroomJob:
    """Runs one Meshroom job in background threads. Talk to it only through
    the queue `q`: ("stage", name) / ("log", line) / ("done", result_dict)."""

    def __init__(self, exe, img_dir, models_dir, work_root, q):
        self.exe, self.img_dir, self.models_dir, self.q = exe, img_dir, models_dir, q
        self.name = "meshroom_%s_%s" % (_safe(os.path.basename(img_dir.rstrip("\\/"))),
                                        time.strftime("%Y%m%d_%H%M%S"))
        n = 1
        while os.path.exists(os.path.join(work_root, self.name)) or \
                os.path.exists(os.path.join(models_dir, self.name)):
            n += 1
            self.name = "%s_%d" % (self.name.rsplit("_", 1)[0] if n > 2 else self.name, n)
        self.work = os.path.join(work_root, self.name)
        os.makedirs(self.work, exist_ok=True)   # reserve the name
        self.proc = None
        self.cancelled = False
        self.started = time.time()
        self.stage = None
        self.last_log = None
        self.tail = []

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def cancel(self):
        self.cancelled = True
        if self.proc and self.proc.poll() is None:
            _kill_tree(self.proc)

    def _done(self, ok, msg, rel=None):
        self.q.put(("done", {"ok": ok, "cancelled": self.cancelled, "message": msg,
                             "model": rel, "seconds": time.time() - self.started,
                             "tail": "\n".join(self.tail[-30:])}))

    def _run(self):
        try:
            out_dir = os.path.join(self.work, "out"); cache = os.path.join(self.work, "cache")
            os.makedirs(out_dir, exist_ok=True); os.makedirs(cache, exist_ok=True)
            kw = {}
            if os.name == "nt":   # no console window, and low priority so Aria stays usable
                kw["creationflags"] = 0x08000000 | 0x00004000
            self.proc = subprocess.Popen(
                build_command(self.exe, self.img_dir, out_dir, cache),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                encoding="utf-8", errors="replace", cwd=os.path.dirname(self.exe), **kw)
            for line in self.proc.stdout:
                line = line.rstrip()
                if not line:
                    continue
                lm = _LOGFILE_RE.search(line)
                if lm:
                    self.last_log = lm.group(1).strip('"')
                if "commandLine:" not in line and "logFile:" not in line:
                    self.tail.append(line); self.tail = self.tail[-30:]
                st = stage_in(line)
                if st and st != self.stage:
                    self.stage = st; self.q.put(("stage", st))
                self.q.put(("log", line))
            rc = self.proc.wait()
            if self.cancelled:
                return self._done(False, "Stopped.")
            mesh = find_result(out_dir, cache)
            if rc != 0 and not mesh:
                hint = ""
                blob = " ".join(self.tail).lower()
                if "cuda" in blob or "nvidia" in blob:
                    hint = (" It mentions CUDA/NVIDIA - the draft pipeline should avoid that, "
                            "so this Meshroom build may not have the draft pipeline.")
                where = (" while running %s" % self.stage) if self.stage else ""
                if self.last_log:
                    ex = log_excerpt(self.last_log)
                    if ex:
                        self.tail.append("--- log of the last step (%s) ---" % self.last_log)
                        self.tail.extend(ex.split("\n"))
                why = explain_failure(cache)
                return self._done(False, "%sMeshroom stopped with error code %s%s.%s" % (
                    (why + "\n\n") if why else "", rc, where, hint))
            if not mesh:
                return self._done(False, explain_failure(cache) or
                                  "Meshroom finished but produced no 3D file. Usually the "
                                  "photos did not overlap enough to be matched.")
            rel = install_result(mesh, self.models_dir, self.name)
            self._done(True, "ok", rel)
        except FileNotFoundError:
            self._done(False, "Could not start Meshroom at %s" % self.exe)
        except Exception as e:
            self._done(False, "Unexpected error: %s" % e)
