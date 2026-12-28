"""
ARIA Autonomy Core
==================
One sandbox-first pipeline for everything ARIA adds to herself:

    install_package()    pip package   -> throwaway venv -> import/smoke test -> real install
    write_capability()   new .py module-> static checks   -> sandbox run/tests -> atomic promote
    register_skill()     SKILL.md file -> frontmatter validation -> skills dir + registry
    register_connector() connector spec-> URL/secret validation  -> registry
    rollback()           undo the last promote/install of a named item

Design rules (deliberate, do not weaken):
  * Nothing reaches the live environment until it has passed in a sandbox.
  * Every action is written to an audit log (SQLite) and is reversible.
  * Hard-blocked code patterns are refused; risky ones return "needs_approval"
    and only proceed when the caller passes approve=True (the GUI shows the
    reasons to the user first).
  * Downloaded executables (.exe/.msi) are NEVER auto-run; only PyPI packages
    and ARIA's own generated modules are auto-promoted.
  * Secrets are never stored in the registry - connectors reference an
    environment-variable NAME, not a value.
  * The master password (MasterAuth) is outside this module and unaffected.

Pure stdlib. Python 3.10+.
"""
from __future__ import annotations

import ast
import datetime as _dt
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.parse
from dataclasses import dataclass, field

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
_VER_RE = re.compile(r"^[0-9A-Za-z.+!*_-]{1,40}$")
_MOD_RE = re.compile(r"^[a-z_][a-z0-9_]{0,60}$")

# ── static-check policy ────────────────────────────────────────────────────
BLOCK_CALLS = {"eval", "exec", "os.system", "os.popen", "os.startfile"}
REVIEW_IMPORTS = {"ctypes", "winreg", "socket", "pickle", "marshal"}
REVIEW_CALLS = {"shutil.rmtree", "os.remove", "os.unlink", "os.rmdir",
                "os.removedirs", "pathlib.Path.unlink"}

SANDBOX_ENV_KEEP = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT",
                    "TEMP", "TMP", "HOMEDRIVE", "HOMEPATH", "USERPROFILE",
                    "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "LANG", "HOME")


@dataclass
class Result:
    ok: bool
    status: str                     # promoted | failed | needs_approval | rejected
    message: str
    details: dict = field(default_factory=dict)

    def __bool__(self):
        return self.ok


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def _dotted(node: ast.AST) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


# ══════════════════════════════════════════════════════════════════════════
class Registry:
    """SQLite registry of everything ARIA has added, plus the audit log."""

    def __init__(self, path: str):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.path = path
        with self._c() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS items(
                kind TEXT, name TEXT, version TEXT, status TEXT,
                source TEXT, notes TEXT, updated TEXT,
                PRIMARY KEY(kind, name));
            CREATE TABLE IF NOT EXISTS audit(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT, action TEXT, target TEXT, outcome TEXT, detail TEXT);
            """)

    def _c(self):
        con = sqlite3.connect(self.path)
        return _Ctx(con)

    def upsert(self, kind, name, version="", status="active", source="", notes=""):
        with self._c() as c:
            c.execute("INSERT INTO items VALUES(?,?,?,?,?,?,?) "
                      "ON CONFLICT(kind,name) DO UPDATE SET version=excluded.version,"
                      "status=excluded.status,source=excluded.source,"
                      "notes=excluded.notes,updated=excluded.updated",
                      (kind, name, version, status, source, notes, _now()))

    def set_status(self, kind, name, status):
        with self._c() as c:
            c.execute("UPDATE items SET status=?, updated=? WHERE kind=? AND name=?",
                      (status, _now(), kind, name))

    def list(self, kind=None):
        with self._c() as c:
            q = "SELECT kind,name,version,status,source,notes,updated FROM items"
            args = ()
            if kind:
                q += " WHERE kind=?"
                args = (kind,)
            return [dict(zip(("kind", "name", "version", "status", "source",
                              "notes", "updated"), r))
                    for r in c.execute(q + " ORDER BY kind,name", args)]

    def log(self, action, target, outcome, detail=""):
        with self._c() as c:
            c.execute("INSERT INTO audit(ts,action,target,outcome,detail) "
                      "VALUES(?,?,?,?,?)",
                      (_now(), action, target, outcome, str(detail)[:2000]))

    def audit(self, limit=50):
        with self._c() as c:
            return [dict(zip(("ts", "action", "target", "outcome", "detail"), r))
                    for r in c.execute(
                        "SELECT ts,action,target,outcome,detail FROM audit "
                        "ORDER BY id DESC LIMIT ?", (limit,))]


class _Ctx:
    def __init__(self, con):
        self.con = con

    def __enter__(self):
        return self.con

    def __exit__(self, et, ev, tb):
        if et is None:
            self.con.commit()
        self.con.close()
        return False


# ══════════════════════════════════════════════════════════════════════════
class Autonomy:
    """root = ARIA's folder (contains modules/, skills/, sandbox/, logs/)."""

    def __init__(self, root: str, target_python: str | None = None,
                 pip_timeout: int = 900, run_timeout: int = 60):
        self.root = os.path.abspath(root)
        self.modules = os.path.join(self.root, "modules")
        self.skills = os.path.join(self.root, "skills")
        self.staging = os.path.join(self.root, "sandbox", "staging")
        self.testing = os.path.join(self.root, "sandbox", "testing")
        self.backups = os.path.join(self.root, "sandbox", "backups")
        for d in (self.modules, self.skills, self.staging, self.testing, self.backups):
            os.makedirs(d, exist_ok=True)
        self.reg = Registry(os.path.join(self.root, "logs", "aria_registry.db"))
        self.py = self._console_python(target_python or sys.executable)
        if not os.path.exists(self.py):
            raise FileNotFoundError(f"target_python not found: {self.py}")
        self.pip_timeout = pip_timeout
        self.run_timeout = run_timeout

    # ── helpers ────────────────────────────────────────────────────────────
    @staticmethod
    def _console_python(path: str) -> str:
        """ARIA is often launched with pythonw.exe (no console). Sandbox work
        needs the console interpreter that lives next to it."""
        d, f = os.path.split(path)
        if f.lower() == "pythonw.exe" and os.path.exists(os.path.join(d, "python.exe")):
            return os.path.join(d, "python.exe")
        return path

    @staticmethod
    def _clean_env() -> dict:
        env = {k: os.environ[k] for k in SANDBOX_ENV_KEEP if k in os.environ}
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    def _run(self, argv, timeout, cwd=None):
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                               cwd=cwd, env=self._clean_env(), creationflags=flags)
            return p.returncode, (p.stdout + p.stderr)[-4000:]
        except subprocess.TimeoutExpired:
            return 124, f"timed out after {timeout}s"
        except Exception as e:  # noqa: BLE001 - report, never crash the caller
            return 1, f"{type(e).__name__}: {e}"

    @staticmethod
    def _venv_python(venv_dir: str) -> str:
        sub = "Scripts" if os.name == "nt" else "bin"
        exe = "python.exe" if os.name == "nt" else "python"
        return os.path.join(venv_dir, sub, exe)

    def _freeze(self, py) -> set:
        rc, out = self._run([py, "-m", "pip", "freeze", "--disable-pip-version-check"], 120)
        return {l.strip().lower() for l in out.splitlines() if "==" in l} if rc == 0 else set()

    # ══ 1. pip packages ═══════════════════════════════════════════════════
    def install_package(self, name: str, version: str | None = None,
                        import_name: str | None = None,
                        smoke_code: str | None = None) -> Result:
        """PyPI only. Sandbox venv first; identical pinned version goes live
        only if import (and optional smoke code) pass there."""
        if not _NAME_RE.match(name or "") or (version and not _VER_RE.match(version)):
            self.reg.log("install_package", name, "rejected", "invalid name/version")
            return Result(False, "rejected", "Invalid package name or version.")
        spec = f"{name}=={version}" if version else name
        imp = import_name or re.sub(r"[-.]", "_", name)
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_.]*$", imp):
            return Result(False, "rejected", "Invalid import name.")

        tmp = tempfile.mkdtemp(prefix="aria_sbx_", dir=self.testing)
        try:
            venv = os.path.join(tmp, "venv")
            rc, out = self._run([self.py, "-m", "venv", venv], 180)
            if rc:
                self.reg.log("install_package", spec, "failed", "venv: " + out)
                return Result(False, "failed", "Could not create sandbox venv.", {"output": out})
            vpy = self._venv_python(venv)
            rc, out = self._run([vpy, "-m", "pip", "install", spec,
                                 "--disable-pip-version-check", "--no-input"],
                                self.pip_timeout)
            if rc:
                self.reg.log("install_package", spec, "failed", "sandbox pip: " + out)
                return Result(False, "failed", f"{spec} failed to install in the sandbox.",
                              {"output": out})
            test = f"import {imp}\n" + (smoke_code or "")
            rc, out = self._run([vpy, "-c", test], self.run_timeout, cwd=tmp)
            if rc:
                self.reg.log("install_package", spec, "failed", "sandbox test: " + out)
                return Result(False, "failed",
                              f"{spec} installed but failed its sandbox test; not installed.",
                              {"output": out})
            rc, out = self._run([vpy, "-m", "pip", "show", name], 60)
            m = re.search(r"^Version:\s*(\S+)", out, re.M)
            pinned = m.group(1) if m else (version or "")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

        before = self._freeze(self.py)
        rc, out = self._run([self.py, "-m", "pip", "install", f"{name}=={pinned}",
                             "--disable-pip-version-check", "--no-input"], self.pip_timeout)
        if rc:
            self._rollback_freeze(before)
            self.reg.log("install_package", spec, "failed", "live pip: " + out)
            return Result(False, "failed", "Live install failed; rolled back.", {"output": out})
        rc, out = self._run([self.py, "-c", f"import {imp}"], self.run_timeout)
        if rc:
            self._rollback_freeze(before)
            self.reg.log("install_package", spec, "failed", "live import: " + out)
            return Result(False, "failed", "Live import check failed; rolled back.", {"output": out})
        self.reg.upsert("package", name, pinned, "active", "pypi", f"import {imp}")
        self.reg.log("install_package", f"{name}=={pinned}", "promoted")
        return Result(True, "promoted", f"{name} {pinned} installed (sandbox-tested).",
                      {"version": pinned})

    def _rollback_freeze(self, before: set):
        added = {l.split("==")[0] for l in self._freeze(self.py) - before}
        for pkg in sorted(added):
            self._run([self.py, "-m", "pip", "uninstall", "-y", pkg], 180)

    # ══ 2. self-written modules ═══════════════════════════════════════════
    def static_check(self, code: str):
        """Returns (blocked: list[str], review: list[str])."""
        blocked, review = [], []
        try:
            tree = ast.parse(code)
        except SyntaxError as e:
            return [f"syntax error line {e.lineno}: {e.msg}"], []
        for n in ast.walk(tree):
            if isinstance(n, ast.Call):
                d = _dotted(n.func)
                if d in BLOCK_CALLS:
                    blocked.append(f"line {n.lineno}: call to {d}()")
                if d == "__import__":
                    blocked.append(f"line {n.lineno}: __import__()")
                if d in REVIEW_CALLS:
                    review.append(f"line {n.lineno}: {d}() deletes files")
                if d.startswith("subprocess."):
                    for kw in n.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value:
                            blocked.append(f"line {n.lineno}: subprocess shell=True")
            elif isinstance(n, ast.Import):
                for a in n.names:
                    if a.name.split(".")[0] in REVIEW_IMPORTS:
                        review.append(f"line {n.lineno}: imports {a.name}")
            elif isinstance(n, ast.ImportFrom) and n.module:
                if n.module.split(".")[0] in REVIEW_IMPORTS:
                    review.append(f"line {n.lineno}: imports {n.module}")
        return blocked, review

    def write_capability(self, module_name: str, code: str, tests: str | None = None,
                         description: str = "", approve: bool = False) -> Result:
        """Stage -> static check -> sandbox import (+ tests) -> atomic promote.
        An existing module of the same name is backed up and restored if the
        post-promote import fails."""
        if not _MOD_RE.match(module_name or ""):
            return Result(False, "rejected", "Module name must be lowercase letters, digits, underscores.")
        blocked, review = self.static_check(code)
        if blocked:
            self.reg.log("write_capability", module_name, "rejected", "; ".join(blocked))
            return Result(False, "rejected", "Blocked by static check.", {"blocked": blocked})
        if review and not approve:
            self.reg.log("write_capability", module_name, "needs_approval", "; ".join(review))
            return Result(False, "needs_approval",
                          "Needs your approval before it can be installed.", {"review": review})

        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        stage = os.path.join(self.staging, f"{module_name}_{stamp}.py")
        with open(stage, "w", encoding="utf-8") as f:
            f.write(code)

        run_dir = tempfile.mkdtemp(prefix="aria_mod_", dir=self.testing)
        try:
            shutil.copy(stage, os.path.join(run_dir, f"{module_name}.py"))
            rc, out = self._run([self.py, "-I", "-c",
                                 f"import sys; sys.path.insert(0, {run_dir!r}); import {module_name}"],
                                self.run_timeout, cwd=run_dir)
            if rc:
                self.reg.log("write_capability", module_name, "failed", "import: " + out)
                return Result(False, "failed", "Module failed to import in the sandbox.", {"output": out})
            if tests:
                tpath = os.path.join(run_dir, f"test_{module_name}.py")
                with open(tpath, "w", encoding="utf-8") as f:
                    f.write(tests)
                runner = ("import sys, runpy; sys.path.insert(0, %r); "
                          "runpy.run_path(%r, run_name='__main__')" % (run_dir, tpath))
                rc, out = self._run([self.py, "-I", "-c", runner], self.run_timeout, cwd=run_dir)
                if rc:
                    self.reg.log("write_capability", module_name, "failed", "tests: " + out)
                    return Result(False, "failed", "Module's tests failed in the sandbox.", {"output": out})
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

        live = os.path.join(self.modules, f"{module_name}.py")
        backup = None
        if os.path.exists(live):
            backup = os.path.join(self.backups, f"{module_name}_{stamp}.py.bak")
            shutil.copy2(live, backup)
        tmp_live = live + ".new"
        shutil.copy(stage, tmp_live)
        os.replace(tmp_live, live)                       # atomic on same volume

        rc, out = self._run([self.py, "-I", "-c",
                             f"import sys; sys.path.insert(0, {self.modules!r}); import {module_name}"],
                            self.run_timeout, cwd=self.root)
        if rc:
            if backup:
                os.replace(backup, live)
            else:
                os.remove(live)
            self.reg.log("write_capability", module_name, "failed", "post-promote: " + out)
            return Result(False, "failed", "Post-install check failed; restored previous state.", {"output": out})
        self.reg.upsert("module", module_name, stamp, "active", "self-written",
                        (description or "")[:200] + (f" | backup={backup}" if backup else ""))
        self.reg.log("write_capability", module_name, "promoted",
                     f"tests={'yes' if tests else 'no'} review={review}")
        return Result(True, "promoted", f"{module_name} installed (sandbox-tested).",
                      {"path": live, "backup": backup})

    # ══ 3. skills & connectors ════════════════════════════════════════════
    def register_skill(self, name: str, description: str, body: str) -> Result:
        if not _NAME_RE.match(name or "") or not description.strip() or not body.strip():
            return Result(False, "rejected", "Skill needs a valid name, description and body.")
        text = f'---\nname: {name}\ndescription: "{description.replace(chr(34), chr(39))}"\n---\n\n{body.strip()}\n'
        path = os.path.join(self.skills, f"{name}.md")
        tmp = path + ".new"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
        self.reg.upsert("skill", name, "", "active", "self-written", description[:200])
        self.reg.log("register_skill", name, "promoted")
        return Result(True, "promoted", f"Skill '{name}' saved.", {"path": path})

    def register_connector(self, name: str, base_url: str, auth_env_var: str | None = None,
                           description: str = "") -> Result:
        if not _NAME_RE.match(name or ""):
            return Result(False, "rejected", "Invalid connector name.")
        u = urllib.parse.urlparse(base_url or "")
        local = u.hostname in ("localhost", "127.0.0.1", "::1")
        if u.scheme not in ("https", "http") or not u.hostname or (u.scheme == "http" and not local):
            return Result(False, "rejected", "Connector URL must be https (http only for localhost).")
        if auth_env_var and not re.match(r"^[A-Z][A-Z0-9_]{1,60}$", auth_env_var):
            return Result(False, "rejected",
                          "auth_env_var must be an environment-variable NAME, never the secret itself.")
        spec = {"base_url": base_url, "auth_env_var": auth_env_var, "description": description}
        self.reg.upsert("connector", name, "", "active", base_url, json.dumps(spec))
        self.reg.log("register_connector", name, "promoted", base_url)
        return Result(True, "promoted", f"Connector '{name}' registered.", spec)

    # ══ 4. undo ═══════════════════════════════════════════════════════════
    def rollback(self, kind: str, name: str) -> Result:
        if kind == "module":
            live = os.path.join(self.modules, f"{name}.py")
            baks = sorted(f for f in os.listdir(self.backups) if f.startswith(name + "_"))
            if baks:
                shutil.copy2(os.path.join(self.backups, baks[-1]), live)
                self.reg.log("rollback", name, "restored", baks[-1])
                return Result(True, "promoted", f"{name} restored to previous version.")
            if os.path.exists(live):
                os.remove(live)
                self.reg.set_status("module", name, "removed")
                self.reg.log("rollback", name, "removed")
                return Result(True, "promoted", f"{name} removed.")
        elif kind == "package":
            rc, out = self._run([self.py, "-m", "pip", "uninstall", "-y", name], 180)
            if rc == 0:
                self.reg.set_status("package", name, "removed")
                self.reg.log("rollback", name, "removed")
                return Result(True, "promoted", f"{name} uninstalled.")
            return Result(False, "failed", "Uninstall failed.", {"output": out})
        elif kind in ("skill", "connector"):
            if kind == "skill":
                p = os.path.join(self.skills, f"{name}.md")
                if os.path.exists(p):
                    os.remove(p)
            self.reg.set_status(kind, name, "removed")
            self.reg.log("rollback", name, "removed")
            return Result(True, "promoted", f"{kind} '{name}' removed.")
        return Result(False, "failed", "Nothing to roll back.")
