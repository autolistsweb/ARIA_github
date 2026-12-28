"""
ARIA Program Builder
====================
Builds a COMPLETE program instead of one short reply:

  1. PLAN      - the model returns a JSON plan: project name, files, dependencies, entry point.
  2. WRITE     - each file is generated in its own call (so no call comes near the output cap).
                 A file that stops mid-way is detected (syntax error at end of file / ends inside a
                 block) and continued, up to MAX_CONTINUES times.
  3. CHECK     - every .py file must compile; the whole project is smoke-tested in a throwaway
                 sandbox copy (import every module, run `entry --selftest` if the program offers it).
  4. REPAIR    - the exact error is fed back with the failing file; up to MAX_REPAIRS rounds.
  5. DELIVER   - project folder named for what it is, README.md, requirements.txt, run.bat,
                 and a zip next to it. Reports honestly: BUILT (checks passed) or INCOMPLETE (what failed).

Pure stdlib. The model call is injected (`llm(system, prompt) -> str`) so it is testable offline.
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

MAX_CONTINUES = 6
MAX_REPAIRS = 4
MAX_FILES = 14
SMOKE_TIMEOUT = 60

STDLIB = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}

PLAN_SYSTEM = (
    "You are a senior software architect. Reply with ONLY one JSON object, no prose, no code fences. "
    'Keys: "name" (snake_case, what the program IS, e.g. "video_downloader"), "summary" (one sentence), '
    '"files" (list of {"path": relative path, "purpose": what it contains}; at most %d files; '
    'include a main entry file), "entry" (path of the main file), "dependencies" (list of PyPI package '
    'names; [] if only the standard library). Use plain Python 3.11 unless the request says otherwise.' % MAX_FILES)

FILE_SYSTEM = (
    "You write one COMPLETE source file at a time. Output ONLY the file contents inside a single code fence. "
    "No placeholders, no 'rest of code here', no TODO stubs: every function must be fully implemented. "
    "Match the names the plan and the other files use. The program must run on Windows.")


class Result:
    def __init__(self):
        self.ok = False
        self.name = ""
        self.folder = ""
        self.zip_path = ""
        self.setup_path = ""
        self.setup_note = ""
        self.files = []
        self.problems = []
        self.log = []

    def summary(self):
        if self.ok:
            return (f"BUILT {self.name}: {len(self.files)} files, all checks passed.\n"
                    f"Folder: {self.folder}\nZip: {self.zip_path}"
                    + (f"\nInstaller: {self.setup_path}" if self.setup_path else
                       (f"\nInstaller: not built ({self.setup_note})" if self.setup_note else "")))
        return (f"INCOMPLETE {self.name or 'build'}: " + "; ".join(self.problems[:4]) +
                (f"\nPartial files kept in: {self.folder}" if self.folder else ""))


def _fence(text):
    m = re.findall(r"```[\w+\-]*\n(.*?)```", text, re.S)
    if m:
        return max(m, key=len).rstrip() + "\n"
    m = re.search(r"```[\w+\-]*\n(.*)$", text, re.S)       # unterminated fence = cut off mid-file
    if m:
        return m.group(1).rstrip() + "\n"
    return text.strip() + "\n"


def _json_obj(text):
    s = text.find("{")
    if s < 0:
        return None
    depth = 0
    for i in range(s, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[s:i + 1])
                except Exception:
                    return None
    return None


def _slug(s, default="program"):
    s = re.sub(r"[^a-z0-9_]+", "_", (s or "").lower()).strip("_")
    return s[:40] or default


def _safe_rel(p):
    p = (p or "").replace("\\", "/").lstrip("/")
    if not p or ".." in p.split("/") or re.match(r"^[A-Za-z]:", p):
        return None
    return p


def _py_error(code):
    try:
        ast.parse(code)
        return None
    except SyntaxError as e:
        return f"line {e.lineno}: {e.msg}"


def _looks_cut_off(path, code):
    if path.endswith(".py"):
        err = _py_error(code)
        return bool(err) and any(k in err for k in ("EOF", "unexpected end", "was never closed",
                                                     "expected an indented block", "unterminated"))
    open_b = code.count("{") - code.count("}")
    return open_b > 0 and path.endswith((".js", ".css", ".json", ".ts"))


class Builder:
    def __init__(self, llm, out_root, python=None, autonomy=None, progress=None):
        self.llm = llm
        self.out_root = out_root
        self.python = python or sys.executable
        self.autonomy = autonomy
        self.say = progress or (lambda m: None)

    # ------------------------------------------------------------------ steps
    def plan(self, request):
        for _ in range(3):
            raw = self.llm(PLAN_SYSTEM, "Program requested:\n" + request)
            obj = _json_obj(raw)
            if obj and isinstance(obj.get("files"), list) and obj["files"]:
                files = []
                for f in obj["files"][:MAX_FILES]:
                    rel = _safe_rel(f.get("path") if isinstance(f, dict) else str(f))
                    if rel:
                        files.append({"path": rel, "purpose": (f.get("purpose", "") if isinstance(f, dict) else "")})
                if files:
                    entry = _safe_rel(obj.get("entry")) or files[0]["path"]
                    if entry not in [f["path"] for f in files]:
                        files.insert(0, {"path": entry, "purpose": "main entry point"})
                    deps = [d for d in obj.get("dependencies", []) if isinstance(d, str)
                            and re.match(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,60}$", d)]
                    return {"name": _slug(obj.get("name")), "summary": str(obj.get("summary", ""))[:300],
                            "files": files, "entry": entry, "dependencies": deps}
        return None

    def write_file(self, plan, rel, request, written):
        others = "\n".join(f"- {f['path']}: {f['purpose']}" for f in plan["files"])
        done = ""
        for p, c in written.items():
            sig = [ln for ln in c.splitlines() if re.match(r"\s*(def|class|import|from)\s", ln)][:40]
            done += f"\n# {p} (already written) key lines:\n" + "\n".join(sig) + "\n"
        prompt = (f"Overall request:\n{request}\n\nProject: {plan['name']} - {plan['summary']}\nFiles:\n{others}\n"
                  f"{done}\nNow write the COMPLETE file `{rel}`.")
        code = _fence(self.llm(FILE_SYSTEM, prompt))
        for _ in range(MAX_CONTINUES):
            if not _looks_cut_off(rel, code):
                break
            self.say(f"  {rel} was cut off - continuing")
            tail = "\n".join(code.splitlines()[-25:])
            more = _fence(self.llm(FILE_SYSTEM,
                prompt + "\n\nYour previous output stopped part-way. Here are its last lines:\n```\n" + tail +
                "\n```\nContinue EXACTLY from the next line. Output only the remaining lines, no repeats."))
            code = code.rstrip("\n") + "\n" + more
        return code

    # --------------------------------------------------------------- checking
    def _smoke(self, folder, plan):
        """Run in a throwaway copy. Returns list of (file, error)."""
        problems = []
        tmp = tempfile.mkdtemp(prefix="aria_build_")
        try:
            work = os.path.join(tmp, "p")
            shutil.copytree(folder, work)
            for f in plan["files"]:
                rel = f["path"]
                if not rel.endswith(".py"):
                    continue
                err = _py_error(open(os.path.join(work, rel), encoding="utf-8").read())
                if err:
                    problems.append((rel, "syntax error " + err))
            if problems:
                return problems
            for f in plan["files"]:
                rel = f["path"]
                if not rel.endswith(".py"):
                    continue
                mod = rel[:-3].replace("/", ".")
                code = (f"import sys, importlib; sys.path.insert(0, {work!r}); "
                        f"importlib.import_module({mod!r})")
                r = subprocess.run([self.python, "-c", code], cwd=work, capture_output=True,
                                   text=True, timeout=SMOKE_TIMEOUT)
                if r.returncode:
                    lines = r.stderr.strip().splitlines() or ["?"]
                    blame = rel
                    for ln in lines:                      # blame the project file the traceback ends in
                        m = re.search(r'File "([^"]+)", line (\d+)', ln)
                        if m and os.path.abspath(m.group(1)).startswith(os.path.abspath(work) + os.sep):
                            blame = os.path.relpath(m.group(1), work).replace("\\", "/")
                    if blame not in [f["path"] for f in plan["files"]]:
                        blame = rel
                    msg = f"import of {rel} failed: " + lines[-1]
                    if blame != rel:
                        msg += f" (raised in {blame})"
                    if all(blame != b for b, _ in problems):
                        problems.append((blame, msg))
            if not problems:
                entry = plan["entry"]
                if entry.endswith(".py"):
                    src = open(os.path.join(work, entry), encoding="utf-8").read()
                    if "--selftest" in src:
                        r = subprocess.run([self.python, entry, "--selftest"], cwd=work, capture_output=True,
                                           text=True, timeout=SMOKE_TIMEOUT)
                        if r.returncode:
                            problems.append((entry, "selftest failed: " + (r.stderr or r.stdout).strip()[-400:]))
        except subprocess.TimeoutExpired:
            problems.append((plan["entry"], "timed out during smoke test"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return problems

    def _install_deps(self, deps):
        out = []
        for d in deps:
            base = re.split(r"[<>=!~\[]", d)[0].replace("-", "_").lower()
            if base in STDLIB:
                continue
            if self.autonomy is None:
                out.append(f"{d} not installed (no sandbox installer available)")
                continue
            r = self.autonomy.install_package(d)
            self.say(f"  dependency {d}: {r.message}")
            if not r.ok:
                out.append(f"dependency {d} failed: {r.message}")
        return out

    # ------------------------------------------------------------------ build
    def build(self, request):
        res = Result()
        self.say("Planning the program...")
        plan = self.plan(request)
        if not plan:
            res.problems.append("the model did not produce a usable plan")
            return res
        res.name = plan["name"]
        folder = os.path.join(self.out_root, plan["name"])
        n = 2
        while os.path.exists(folder):
            folder = os.path.join(self.out_root, f"{plan['name']}_v{n}")
            n += 1
        os.makedirs(folder)
        res.folder = folder
        self.say(f"Plan: {plan['name']} - {len(plan['files'])} files: " + ", ".join(f['path'] for f in plan['files']))

        written = {}
        for f in plan["files"]:
            rel = f["path"]
            self.say(f"Writing {rel} ...")
            code = self.write_file(plan, rel, request, written)
            written[rel] = code
            dest = os.path.join(folder, rel)
            os.makedirs(os.path.dirname(dest) or folder, exist_ok=True)
            with open(dest, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(code)

        res.problems += self._install_deps(plan["dependencies"])

        for attempt in range(MAX_REPAIRS + 1):
            problems = self._smoke(folder, plan)
            if not problems:
                break
            if attempt == MAX_REPAIRS:
                res.problems += [f"{p}: {e}" for p, e in problems]
                break
            bad, err = problems[0]
            self.say(f"Check failed in {bad} ({err[:80]}) - repair {attempt + 1}/{MAX_REPAIRS}")
            current = open(os.path.join(folder, bad), encoding="utf-8").read()
            fixed = _fence(self.llm(FILE_SYSTEM,
                f"Request:\n{request}\n\nFile `{bad}` fails with:\n{err}\n\nCurrent contents:\n```\n{current}\n```\n"
                "Output the COMPLETE corrected file."))
            written[bad] = fixed
            with open(os.path.join(folder, bad), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(fixed)

        # deliverables
        reqs = sorted({d for d in plan["dependencies"]})
        with open(os.path.join(folder, "requirements.txt"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(reqs) + ("\n" if reqs else ""))
        with open(os.path.join(folder, "README.md"), "w", encoding="utf-8") as fh:
            fh.write(f"# {plan['name']}\n\n{plan['summary']}\n\nRun: `python {plan['entry']}`\n"
                     "Install dependencies first: `pip install -r requirements.txt`\n")
        with open(os.path.join(folder, "run.bat"), "w", encoding="utf-8", newline="\r\n") as fh:
            fh.write("@echo off\r\ncd /d %~dp0\r\n"
                     + ("py -3 -m pip install -r requirements.txt\r\n" if reqs else "")
                     + f"py -3 {plan['entry']} %*\r\npause\r\n")
        res.files = sorted(os.listdir(folder))
        res.zip_path = folder + ".zip"
        with zipfile.ZipFile(res.zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _, names in os.walk(folder):
                for nme in names:
                    full = os.path.join(root, nme)
                    z.write(full, os.path.join(plan["name"], os.path.relpath(full, folder)))
        res.ok = not res.problems
        if res.ok:
            try:
                import aria_installer as _ai
                res.setup_path, res.setup_note = _ai.make_setup_exe(folder, plan["name"], os.path.dirname(folder))
                res.setup_path = res.setup_path or ""
                if res.setup_path: res.setup_note = ""
            except Exception as _e:
                res.setup_note = f"installer module unavailable: {_e}"
        return res


def ollama_llm(model, url="http://localhost:11434/api/chat", num_predict=12000, num_ctx=32768, timeout=3600):
    """Default model caller (Ollama chat API, non-streaming)."""
    import requests

    def call(system, prompt):
        r = requests.post(url, json={
            "model": model, "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "options": {"num_ctx": num_ctx, "num_predict": num_predict, "temperature": 0.2, "repeat_penalty": 1.1},
        }, timeout=timeout)
        r.raise_for_status()
        return r.json()["message"]["content"]
    return call
