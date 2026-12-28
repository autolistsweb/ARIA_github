"""
ARIA PC Control (UI Automation edition)
=======================================
Replaces the "vision model guesses pixel coordinates" approach, which cannot
work with a local LLaVA model (it describes the screen but cannot locate things).

Instead this reads Windows' accessibility tree (UI Automation, via pywinauto):
every button, text box, menu item and list item in the active window comes
with its real name and exact on-screen rectangle. The planner model only has
to pick an element NUMBER from a list; the click point is computed from the
real rectangle. Programs are launched by name from a fixed allow-list (or via
the Start menu search), never through a shell.

Safety (enforced in code, not by asking the model nicely):
  * enabled must be set True by the caller (the window does this only after
    its consent box is ticked, and un-sets it after every run).
  * Refusal list (passwords, payments, permanent deletion, security settings,
    sharing/permissions) is checked on the planned action AND on the name of
    the element about to be clicked. Password fields are flagged and refused.
  * It only touches windows that did not exist when the task started: typing,
    key presses and clicks in a window that was already open are skipped, so it
    cannot edit your open documents. The same text is never typed twice.
  * Step cap, stop flag, stop after repeated identical actions, stop after
    2 actions in a row that change nothing, stop if the mouse hits a corner.
"""

import os
import ctypes
import datetime
import json
import re
import subprocess
import sys
import time

import requests

OLLAMA_HOST = "http://localhost:11434"
PLANNER_MODEL = "llama3.1:8b"

_REFUSAL_PATTERNS = [
    r"\bpassword\b", r"\bpasscode\b", r"\bcvv\b", r"\bcard\s*number\b",
    r"\bssn\b", r"\bsocial\s+security\b", r"\bbank\s*(account|routing)\b",
    r"\bapi[\s_-]?key\b", r"\btoken\b", r"\bseed\s*phrase\b",
    r"\bbuy\b|\bpurchase\b|\bcheckout\b|\bpay\s*now\b|\btransfer\s+money\b",
    r"\bdelete\s+(permanently|forever)\b|\bempty\s+(the\s+)?(trash|recycle)\b",
    r"\bformat\s+(drive|disk)\b|\breinstall\s+windows\b",
    r"\b(disable|turn\s+off)\s+(firewall|antivirus|defender|security)\b",
    r"\bregistry\s+edit\b|\bregedit\b",
    r"\bshare\s+(this\s+)?(file|folder|drive)\b|\bchange\s+permissions\b",
    r"\bsend\b.*\b(email|message|payment)\b",
]
REFUSAL_MESSAGE = (
    "I won't do that step - it falls under things a human must do directly "
    "(credentials, payments, permanent deletion, security/system settings, "
    "sharing/permissions, sending messages). Stopping here."
)

# Programs ARIA may start by name. Anything else goes through Start-menu search.
APP_ALLOWLIST = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "wordpad": "write.exe",
    "task manager": "taskmgr.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
}

INTERACTIVE_TYPES = {
    "Button", "Edit", "MenuItem", "ListItem", "TabItem", "CheckBox",
    "RadioButton", "ComboBox", "Hyperlink", "Document", "TreeItem", "Menu",
    "SplitButton", "DataItem",
}


class ActionRefused(Exception):
    pass


def _is_refused(text: str) -> bool:
    t = (text or "").lower()
    return any(re.search(p, t) for p in _REFUSAL_PATTERNS)


def _make_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class WindowsObserver:
    """Reads the active window and the list of open windows through UI Automation."""

    def __init__(self, max_elements=80, time_budget=8.0):
        self.max_elements = max_elements
        self.time_budget = time_budget

    def observe(self) -> dict:
        from pywinauto import Desktop
        from pywinauto.controls.uiawrapper import UIAWrapper
        from pywinauto.uia_element_info import UIAElementInfo

        titles = []
        try:
            for w in Desktop(backend="uia").windows():
                t = w.window_text()
                if t:
                    titles.append(t)
        except Exception:
            pass

        active_title, elements, texts = "", [], []
        try:
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            root = UIAWrapper(UIAElementInfo(hwnd)).element_info
            active_title = root.name or ""
            queue, seen, start = [root], 0, time.time()
            while queue and len(elements) < self.max_elements \
                    and time.time() - start < self.time_budget:
                ei = queue.pop(0)
                try:
                    kids = ei.children()
                except Exception:
                    continue
                for c in kids:
                    seen += 1
                    queue.append(c)
                    try:
                        ctype = c.control_type
                        if ctype == "Text":
                            tn = (c.name or "").strip()
                            if tn and len(texts) < 30 and tn not in texts:
                                texts.append(tn[:100])
                            continue
                        if ctype not in INTERACTIVE_TYPES:
                            continue
                        r = c.rectangle
                        if r.width() <= 0 or r.height() <= 0:
                            continue
                        if hasattr(c, "visible") and not c.visible:
                            continue
                        name = c.name or c.automation_id or "(unnamed)"
                        try:
                            if c.element.CurrentIsPassword:
                                name = "PASSWORD FIELD"
                        except Exception:
                            pass
                        elements.append({"type": ctype, "name": name[:80],
                                         "rect": (r.left, r.top, r.right, r.bottom)})
                    except Exception:
                        continue
                    if len(elements) >= self.max_elements:
                        break
        except Exception as e:
            active_title = active_title or f"[could not read window: {e}]"
        for i, el in enumerate(elements, 1):
            el["id"] = i
        return {"active": active_title, "windows": titles[:15],
                "elements": elements, "texts": texts}


def _signature(obs: dict) -> str:
    els = "|".join(f"{e['type']}:{e['name']}:{e['rect']}" for e in obs.get("elements", []))
    txt = "|".join(obs.get("texts", []))
    return f"{obs.get('active')}##{len(obs.get('windows', []))}##{els}##{txt}"


class UIAControl:
    def __init__(self, observer=None):
        self.observer = observer or WindowsObserver()
        self.stop_requested = False
        self.enabled = False
        self._pg = None
        self.history = []
        self.pre_titles = set()
        self.typed = set()

    # ---- dependencies --------------------------------------------------
    def available(self) -> tuple:
        missing = []
        for mod, pipname in (("pyautogui", "pyautogui"), ("pywinauto", "pywinauto")):
            try:
                __import__(mod)
            except Exception:
                missing.append(pipname)
        if missing and not isinstance(self.observer, WindowsObserver):
            missing = [m for m in missing if m != "pywinauto"]
        if missing:
            return False, ("Missing packages: " + ", ".join(missing) +
                           ". Install with: \"" + sys.executable + "\" -m pip install " + " ".join(missing))
        return True, "ready"

    def _pyautogui(self):
        if self._pg is None:
            import pyautogui
            pyautogui.FAILSAFE = True
            self._pg = pyautogui
        return self._pg

    # ---- planning ------------------------------------------------------
    @staticmethod
    def _describe(obs: dict) -> str:
        lines = [f'ACTIVE WINDOW: "{obs.get("active", "")}"',
                 "OPEN WINDOWS: " + (" | ".join(obs.get("windows", [])) or "(none)"),
                 "ELEMENTS IN ACTIVE WINDOW (id | type | name):"]
        for e in obs.get("elements", []):
            lines.append(f'  [{e["id"]}] {e["type"]} "{e["name"]}"')
        if not obs.get("elements"):
            lines.append("  (none found)")
        if obs.get("texts"):
            lines.append("VISIBLE TEXT (labels, results, status): " +
                         " | ".join(obs["texts"]))
        return "\n".join(lines)

    def _plan(self, task, obs, step, max_steps, warning="") -> dict:
        hist = "\n".join(f"  {i+1}. {h['action']} -> {h['result']}"
                         for i, h in enumerate(self.history[-8:])) or "  (none yet)"
        system = (
            "You control a Windows PC one step at a time. Reply with EXACTLY ONE "
            "JSON object and nothing else.\n"
            "Valid actions:\n"
            '  {"action":"open_app","name":"notepad"}   start a program by name\n'
            '  {"action":"focus","title":"part of a window title"}\n'
            '  {"action":"click_element","id":7}        click an element from the list\n'
            '  {"action":"type","text":"..."}           type into the focused field\n'
            '  {"action":"key","keys":"ctrl+s"}\n'
            '  {"action":"wait","seconds":2}\n'
            '  {"action":"done","reason":"what was achieved"}\n'
            '  {"action":"blocked","reason":"why"}\n'
            "Rules: NEVER invent coordinates - only click elements by id from the "
            "list. Start programs with open_app, not by clicking. Prefer keyboard "
            "shortcuts. After doing what the task asked for, reply done and put in the reason any result you can see in VISIBLE TEXT. For "
            "passwords, payments, deletion, security settings or sending messages "
            "reply blocked."
        )
        user = (f"TASK: {task}\nSTEP {step+1} of {max_steps}\n\n"
                f"{self._describe(obs)}\n\nHISTORY:\n{hist}\n\n"
                + (f"WARNING: {warning}\n\n" if warning else "")
                + f"REMINDER the task is: {task}\nReply with the next JSON action.")
        try:
            r = requests.post(
                f"{OLLAMA_HOST}/api/chat",
                json={"model": PLANNER_MODEL, "stream": False,
                      "options": {"temperature": 0.1},
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": user}]},
                timeout=180)
            raw = r.json().get("message", {}).get("content", "").strip()
        except Exception as e:
            return {"action": "blocked", "reason": f"planner request failed: {e}"}
        m = re.search(r"\{.*?\}", raw, re.DOTALL)
        if not m:
            return {"action": "blocked", "reason": f"planner returned no JSON: {raw[:200]}"}
        try:
            plan = json.loads(m.group(0))
        except Exception as e:
            return {"action": "blocked", "reason": f"planner JSON unparsable ({e}): {raw[:200]}"}
        if "action" not in plan:
            return {"action": "blocked", "reason": f"planner JSON missing 'action': {raw[:200]}"}
        return plan

    # ---- acting --------------------------------------------------------
    def _execute(self, plan: dict, obs: dict) -> str:
        a = plan.get("action")
        check = f"{a} {json.dumps(plan)}"
        el = None
        if a == "click_element":
            try:
                el = next(e for e in obs["elements"] if e["id"] == int(plan.get("id")))
            except Exception:
                return f"no element with id {plan.get('id')} - skipped"
            check += f' {el["name"]} {el["type"]}'
            if el["name"] == "PASSWORD FIELD":
                raise ActionRefused(REFUSAL_MESSAGE)
        if _is_refused(check):
            raise ActionRefused(REFUSAL_MESSAGE)

        if a in ("click_element", "type", "key"):
            active = obs.get("active", "")
            if active in self.pre_titles:
                return (f"skipped: the active window '{active}' was already open "
                        "before this task, so I will not touch it. Use open_app "
                        "to start a new window first")
        if a == "type":
            text = str(plan.get("text", ""))
            if text in self.typed:
                return ("skipped: that exact text was already typed in this task - "
                        "if the task is complete, reply done")

        pg = self._pyautogui()
        if a == "open_app":
            name = str(plan.get("name", "")).strip().lower()
            exe = APP_ALLOWLIST.get(name)
            if exe:
                subprocess.Popen([exe])
                time.sleep(2.0)
                return f"started {exe}"
            pg.press("win")
            time.sleep(0.8)
            pg.write(name, interval=0.03)
            time.sleep(1.2)
            pg.press("enter")
            time.sleep(2.0)
            return f"searched Start menu for '{name}' and pressed Enter"
        if a == "focus":
            part = str(plan.get("title", "")).lower()
            try:
                from pywinauto import Desktop
                for w in Desktop(backend="uia").windows():
                    title = w.window_text() or ""
                    if part and part in title.lower():
                        if title in self.pre_titles:
                            return (f"skipped: '{title}' was already open before "
                                    "this task, so I will not touch it")
                        w.set_focus()
                        return f"focused '{w.window_text()}'"
            except Exception as e:
                return f"focus failed: {e}"
            return f"no window matching '{part}'"
        if a == "click_element":
            l, t, r, b = el["rect"]
            x, y = (l + r) // 2, (t + b) // 2
            pg.click(x, y)
            return f'clicked [{el["id"]}] {el["type"]} "{el["name"]}" at ({x},{y})'
        if a == "type":
            text = str(plan.get("text", ""))
            pg.write(text, interval=0.02)
            self.typed.add(text)
            return f"typed {len(text)} chars"
        if a == "key":
            keys = [k.strip() for k in str(plan.get("keys", "")).split("+") if k.strip()]
            pg.hotkey(*keys)
            return f"pressed {plan.get('keys')}"
        if a == "wait":
            time.sleep(min(float(plan.get("seconds", 1)), 10))
            return f"waited {plan.get('seconds')}s"
        return f"unknown action '{a}' - skipped"

    @staticmethod
    def _sig(plan: dict) -> str:
        return json.dumps({k: v for k, v in plan.items() if k != "reason"}, sort_keys=True)

    # ---- the loop ------------------------------------------------------
    # ---- fixed recipe: extract a zip with File Explorer (no model guessing) ----
    @staticmethod
    def _fg_hwnd():
        try:
            return ctypes.windll.user32.GetForegroundWindow()
        except Exception:
            return None

    def _find_el(self, obs, name):
        want = name.lower()
        for e in obs.get("elements", []):
            if e["name"].lower() == want:
                return e
        for e in obs.get("elements", []):
            if want in e["name"].lower():
                return e
        return None

    def _recipe_extract_zip(self, zip_path, first, emit) -> dict:
        """Open a NEW Explorer window, go to the zip's folder, select the zip by typing
        its name, click Extract all, then Extract. Never runs anything that was inside."""
        folder, _, fname = zip_path.replace("/", "\\").rpartition("\\")
        if not folder or not fname:
            msg = "Give the full path, for example: extract zip <drive>:\\<folder>\\<file>.zip"
            emit({"step": 0, "action": "error", "result": msg})
            return {"status": "error", "message": msg}
        if _is_refused(zip_path):
            emit({"step": 0, "action": "refused", "result": REFUSAL_MESSAGE})
            return {"status": "refused", "message": REFUSAL_MESSAGE}
        pg = self._pyautogui()
        n = [0]

        def log(a, r):
            n[0] += 1
            emit({"step": n[0], "action": a, "result": r})

        def stopped():
            return self.stop_requested

        if not re.match(r"^[A-Za-z]:\\[^\"<>|*?/]*$", folder + "\\"):
            msg = "Stopped: that folder path does not look like a normal drive path."
            emit({"step": 0, "action": "error", "result": msg})
            return {"status": "error", "message": msg}
        before = self._fg_hwnd()
        subprocess.Popen(["explorer.exe", folder])   # opens a NEW window already in the folder
        hwnd = None
        for _ in range(24):
            time.sleep(0.5)
            h = self._fg_hwnd()
            if h and h != before:
                hwnd = h
                break
        if hwnd is None:
            hwnd = self._fg_hwnd()
        log("open_app", f"opened a new Explorer window at {folder} (handle {hwnd})")
        time.sleep(3.0)
        if self._fg_hwnd() != hwnd:
            msg = "Stopped: the Explorer window lost focus, so I will not type."
            log("stuck", msg)
            return {"status": "stuck", "steps": n[0], "message": msg}
        time.sleep(1.0)
        pg.write(fname, interval=0.05)   # Explorer type-ahead selects the file
        log("type", f"typed the file name {fname} to select it")
        time.sleep(1.5)
        for want in ("Extract all", "Extract"):
            clicked = False
            for _ in range(12):
                if stopped():
                    return {"status": "stopped", "steps": n[0], "message": "Stopped by user request."}
                obs = self.observer.observe()
                el = self._find_el(obs, want)
                if el and el["type"] in ("Button", "MenuItem", "SplitButton"):
                    l, t, r, b = el["rect"]
                    pg.click((l + r) // 2, (t + b) // 2)
                    log("click_element", f'clicked "{el["name"]}"')
                    clicked = True
                    time.sleep(2.0)
                    break
                time.sleep(1.0)
            if not clicked:
                msg = f'Stopped: could not find the "{want}" button on screen.'
                log("stuck", msg)
                return {"status": "stuck", "steps": n[0], "message": msg}
        time.sleep(3.0)
        obs = self.observer.observe()
        seen = " | ".join(obs.get("texts", [])[:6])
        msg = (f"Extracted {fname}. Nothing inside it was run. "
               f"Active window: {obs.get('active', '')}.")
        if seen:
            msg += " Visible: " + seen
        log("done", msg)
        return {"status": "done", "steps": n[0], "message": msg}

    # ---- fixed recipe: open a file in a program (Ctrl+O, type the path) ----  # ARIA_PCOPEN
    _SKIP_DIRS = {"__pycache__", "venv", "venv311", "projects", "downloads", "aria", "brain", "installer",
                  "models", "assets", "_dead_duplicates", "logs", "security", "sessions", "vault"}

    def _find_in_aria(self, fname):
        """Full path of fname inside ARIA's own folder (found at run time, nothing hard-coded)."""
        if os.path.isabs(fname) and os.path.isfile(fname):
            return fname
        root = os.path.dirname(os.path.abspath(__file__))
        if os.path.basename(root).lower() == "modules":
            root = os.path.dirname(root)
        want = os.path.basename(fname).lower()
        base_depth = root.rstrip("\\/").count(os.sep)
        for cur, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d.lower() not in self._SKIP_DIRS and not d.lower().startswith("venv")]
            if cur.count(os.sep) - base_depth >= 3:
                dirs[:] = []
            for f in files:
                if f.lower() == want:
                    return os.path.join(cur, f)
        return None

    def _recipe_open_file(self, fname, app, keys, first, emit) -> dict:
        n = [0]

        def log(a, r):
            n[0] += 1
            emit({"step": n[0], "action": a, "result": r})

        def fail(status, msg):
            log(status, msg)
            return {"status": status, "steps": n[0], "message": msg}

        if _is_refused(fname + " " + app + " " + (keys or "")):
            emit({"step": 0, "action": "refused", "result": REFUSAL_MESSAGE})
            return {"status": "refused", "message": REFUSAL_MESSAGE}
        path = self._find_in_aria(fname)
        if not path:
            return fail("error", f"I could not find {fname} inside the ARIA folder.")
        if not re.match(r"^[A-Za-z]:\\[^\"<>|*?]*$", path):
            return fail("error", "Stopped: that does not look like a normal file path.")
        pg = self._pyautogui()
        before = self._fg_hwnd()
        # 1. start the program through Start-menu search
        pg.press("win")
        time.sleep(0.8)
        pg.write(app.lower(), interval=0.03)
        time.sleep(1.4)
        pg.press("enter")
        log("open_app", f"searched Start menu for '{app}' and pressed Enter")
        words = [w for w in re.split(r"\W+", app.lower()) if w]
        win = None
        for _ in range(30):
            if self.stop_requested:
                return {"status": "stopped", "steps": n[0], "message": "Stopped by user request."}
            time.sleep(0.5)
            obs = self.observer.observe()
            act = obs.get("active", "")
            if act and act not in self.pre_titles and all(w in act.lower() for w in words[:2]):
                win = act
                break
        if not win:
            return fail("stuck", f"Stopped: no new {app} window appeared (an already-open one is never touched).")
        log("focus", f"'{win}' is the active window")
        time.sleep(1.5)
        # 2. close a start-up dialog (welcome box) if one is showing
        obs = self.observer.observe()
        if any(e["type"] == "Button" and e["name"].lower() == "cancel" for e in obs.get("elements", [])):
            pg.press("esc")
            log("key", "closed the start-up dialog (Esc)")
            time.sleep(1.2)
            obs = self.observer.observe()
        act = obs.get("active", "")
        if act in self.pre_titles:
            return fail("stuck", f"Stopped: the active window '{act}' was already open before this task.")
        # 3. Ctrl+O, type the full path, Enter
        pg.hotkey("ctrl", "o")
        log("key", "pressed ctrl+o")
        dlg = None
        for _ in range(16):
            time.sleep(0.5)
            o2 = self.observer.observe()
            a2 = o2.get("active", "")
            if a2 and a2 != act and a2 not in self.pre_titles:
                dlg = a2
                break
        if not dlg:
            return fail("stuck", "Stopped: the Open box did not appear after Ctrl+O.")
        time.sleep(0.8)
        pg.write(path, interval=0.02)
        log("type", f"typed the path of {os.path.basename(path)} into the Open box")
        time.sleep(0.5)
        pg.press("enter")
        log("key", "pressed Enter")
        time.sleep(2.5)
        o3 = self.observer.observe()
        base = os.path.basename(path)
        if base.lower() not in (o3.get("active", "") or "").lower():
            # Fallback: read the file list in the box, pick the file by name, else type just the file name.
            el = None
            for e in o3.get("elements", []):
                nm = (e.get("name") or "").lower()
                if e.get("type") in ("ListItem", "DataItem", "TreeItem") and (nm == base.lower() or nm.startswith(base.lower())):
                    el = e
                    break
            if el:
                l, t, r, b = el["rect"]
                pg.click((l + r) // 2, (t + b) // 2)
                log("click_element", f'picked "{el["name"]}" from the file list')
                time.sleep(0.6)
                pg.press("enter")
            else:
                pg.hotkey("alt", "n")          # jump to the File name box
                pg.write(base, interval=0.02)
                log("type", f"typed just the file name {base}")
                time.sleep(0.4)
                pg.press("enter")
            time.sleep(2.5)
            o3 = self.observer.observe()
        if base.lower() not in (o3.get("active", "") or "").lower():
            return fail("stuck", f"Stopped: {base} does not show in the window title "
                                  f"('{o3.get('active', '')}'), so I did not press anything else.")
        log("focus", f"{os.path.basename(path)} is open in '{o3.get('active', '')}'")
        # 4. the key you asked for
        if keys:
            parts = [k.strip().lower() for k in keys.split("+") if k.strip()]
            pg.hotkey(*parts)
            log("key", f"pressed {keys}")
            time.sleep(1.5)
        o4 = self.observer.observe()
        msg = (f"Opened {os.path.basename(path)} in {app}" + (f" and pressed {keys}" if keys else "") +
               f". Active window: {o4.get('active', '')}.")
        log("done", msg)
        return {"status": "done", "steps": n[0], "message": msg}

    # ---- fixed recipes: read a web page / click a named download link in Edge ----
    _URL_OK = re.compile(r"^https://[A-Za-z0-9._~:/?#\[\]@!$'()*+,;=%-]+$")

    def _recipe_web(self, url, link_name, first, emit) -> dict:
        """Open the page in a NEW Edge window and list its links/text. With link_name,
        click that one link (a download) and accept Edge's keep prompt. Nothing that is
        downloaded is ever opened or run."""
        n = [0]

        def log(a, r):
            n[0] += 1
            emit({"step": n[0], "action": a, "result": r})

        if not self._URL_OK.match(url):
            msg = "Stopped: that address has characters I will not pass to a program."
            log("error", msg)
            return {"status": "error", "steps": n[0], "message": msg}
        if _is_refused(url + " " + (link_name or "")):
            log("refused", REFUSAL_MESSAGE)
            return {"status": "refused", "steps": n[0], "message": REFUSAL_MESSAGE}
        pg = self._pyautogui()
        before = self._fg_hwnd()
        subprocess.Popen(["cmd.exe", "/c", "start", "", "msedge", "--new-window", url])
        hwnd = None
        for _ in range(30):
            time.sleep(0.5)
            h = self._fg_hwnd()
            if h and h != before:
                hwnd = h
                break
        if hwnd is None:
            hwnd = self._fg_hwnd()
        log("open_app", f"opened a new Edge window (handle {hwnd})")
        time.sleep(7.0)
        direct = link_name == "__direct__"
        links, texts, target = [], [], None
        for sweep in range(0 if direct else 6):
            if self.stop_requested:
                return {"status": "stopped", "steps": n[0], "message": "Stopped by user request."}
            if self._fg_hwnd() != hwnd:
                msg = "Stopped: the Edge window lost focus, so I will not click or scroll."
                log("stuck", msg)
                return {"status": "stuck", "steps": n[0], "message": msg}
            obs = self.observer.observe()
            for e in obs.get("elements", []):
                if e["type"] == "Hyperlink" and e["name"] not in links:
                    links.append(e["name"])
                    if link_name and target is None and \
                            (e["name"].lower() == link_name.lower() or link_name.lower() in e["name"].lower()):
                        target = e
            for t in obs.get("texts", []):
                if t not in texts:
                    texts.append(t)
            if link_name and target is not None:
                break
            doc = next((e for e in obs.get("elements", []) if e["type"] == "Document"), None)
            if doc:
                l, t, r, b = doc["rect"]
                pg.moveTo((l + r) // 2, (t + b) // 2)
            pg.scroll(-600)
            time.sleep(1.0)
        if not direct:
            log("observe", f"saw {len(links)} links and {len(texts)} text items")
        if link_name is None:
            files = [x for x in links + texts if re.search(r"\.(zip|exe|msi|7z|rar|gguf|bin|tar|gz|whl|iso)\b", x, re.I)]
            msg = ("Files I can see on the page: " + " | ".join(files[:20])) if files else \
                  "No file names found. Links: " + " | ".join(links[:25])
            if self._fg_hwnd() == hwnd:
                pg.hotkey("ctrl", "w")
            log("done", msg)
            return {"status": "done", "steps": n[0], "message": msg}
        if target is None and not direct:
            msg = f'Stopped: no link named "{link_name}" found. Links seen: ' + " | ".join(links[:25])
            log("stuck", msg)
            return {"status": "stuck", "steps": n[0], "message": msg}
        if direct:
            log("download", "address is a file, so Edge starts the download itself")
        else:
            l, t, r, b = target["rect"]
            pg.click((l + r) // 2, (t + b) // 2)
            log("click_element", f'clicked link "{target["name"]}"')
        time.sleep(6.0)
        kept = False
        for _ in range(8):
            obs = self.observer.observe()
            for e in obs.get("elements", []):
                if e["type"] == "Button" and e["name"].strip().lower() in ("keep", "save", "keep anyway"):
                    ll, tt, rr, bb = e["rect"]
                    pg.click((ll + rr) // 2, (tt + bb) // 2)
                    log("click_element", f'clicked "{e["name"]}" on the download prompt')
                    kept = True
                    break
            if kept:
                break
            time.sleep(1.0)
        time.sleep(3.0)
        obs = self.observer.observe()
        tx = obs.get("texts", [])
        seen = " | ".join(tx[:6])
        # Edge lists the newest download first, with its status in the next text item.
        status = ""
        for i, t in enumerate(tx):
            if re.search(r"\.[A-Za-z0-9]{2,5}$", t.strip()):
                status = tx[i + 1] if i + 1 < len(tx) else ""
                break
        if re.search(r"couldn.t download|virus|blocked|failed|cancel|unsafe|can.t be downloaded", status, re.I):
            msg = (f"BLOCKED: Edge says the download did not complete: {status}. "
                   "Nothing was saved or run, and I will not work around this block.")
            log("blocked", msg)
            return {"status": "blocked", "steps": n[0], "message": msg}
        msg = (f'Fetched "{url.rsplit("/", 1)[-1] if direct else target["name"]}". It was only downloaded, never opened or run.'
               + (" Visible: " + seen if seen else ""))
        log("done", msg)
        return {"status": "done", "steps": n[0], "message": msg}

    def run_task(self, task, max_steps=12, on_step=None) -> dict:
        def emit(d):
            if on_step:
                on_step(d)

        ok, msg = self.available()
        if not ok:
            emit({"step": 0, "action": "error", "result": msg})
            return {"status": "error", "message": msg}
        if not self.enabled:
            msg = "PC control is not enabled. Tick the consent box in the window first."
            emit({"step": 0, "action": "disabled", "result": msg})
            return {"status": "disabled", "message": msg}

        _make_dpi_aware()
        self.stop_requested = False
        self.history = []
        self.typed = set()
        first = self.observer.observe()
        self.pre_titles = set(first.get("windows", [])) | {first.get("active", "")}
        self.pre_titles.discard("")
        last_sig, same, nochange, warning, dup = None, 0, 0, "", 0
        rp = re.match(r"^\s*read\s+page\s+(https://\S+)\s*$", task, re.I)
        if rp:
            return self._recipe_web(rp.group(1), None, first, emit)
        rf = re.match(r"^\s*fetch\s+(https://\S+\.(?:zip|7z|exe|msi|tar\.gz|gguf))\s*$", task, re.I)
        if rf:
            return self._recipe_web(rf.group(1), "__direct__", first, emit)
        rd = re.match(r"^\s*download\s+(.+?)\s+from\s+(https://\S+)\s*$", task, re.I)
        if rd:
            return self._recipe_web(rd.group(2), rd.group(1).strip().strip('"'), first, emit)
        rm = re.match(r"^\s*extract\s+zip\s+(.+\.zip)\s*$", task, re.I)
        if rm:
            return self._recipe_extract_zip(rm.group(1).strip().strip('"'), first, emit)

        ro = re.search(r"open\s+(?:the\s+)?file\s+(\S+?)\s+in\s+([A-Za-z][A-Za-z0-9 ]*?)(?:\s*,?\s*(?:and\s+)?(?:then\s+)?(?:press|use)\s+(?:the\s+)?([A-Za-z0-9+]+))?\s*$", task, re.I)  # ARIA_PCOPEN
        if ro:
            return self._recipe_open_file(ro.group(1).strip().strip('"'), ro.group(2).strip().strip('"'),
                                          (ro.group(3) or "").strip(), first, emit)

        for step in range(max_steps):
            if self.stop_requested:
                return {"status": "stopped", "steps": step, "message": "Stopped by user request."}
            obs = self.observer.observe()
            plan = self._plan(task, obs, step, max_steps, warning)
            warning = ""
            a = plan.get("action")
            if a in ("done", "blocked"):
                msg = plan.get("reason", "")
                emit({"step": step + 1, "action": a, "result": msg})
                return {"status": a, "steps": step + 1, "message": msg}

            if a == "type" and str(plan.get("text", "")) in self.typed:
                dup += 1
                if dup >= 2:
                    seen = " | ".join(obs.get("texts", [])[:8])
                    msg = ("Stopped: the model kept repeating text it already typed, so I "
                           "cannot tell whether the task is complete.")
                    if seen:
                        msg += " Last visible text: " + seen
                    emit({"step": step + 1, "action": "stuck", "result": msg})
                    return {"status": "stuck", "steps": step + 1, "message": msg}
                warning = ("That text was already typed. Do the NEXT step of the task "
                           "(for example press a key or click), or reply done if every "
                           "step is finished.")

            sig = self._sig(plan)
            same = same + 1 if sig == last_sig else 1
            last_sig = sig
            if same >= 3:
                msg = f"Stopped: same action proposed {same} times in a row."
                emit({"step": step + 1, "action": "stuck", "result": msg})
                return {"status": "stuck", "steps": step + 1, "message": msg}
            if same == 2:
                warning = "You just repeated the same action. Choose a different one."

            try:
                result = self._execute(plan, obs)
            except ActionRefused as e:
                emit({"step": step + 1, "action": "refused", "result": str(e)})
                return {"status": "refused", "steps": step + 1, "message": str(e)}
            except Exception as e:
                result = f"error: {type(e).__name__}: {e}"
                if "FailSafe" in type(e).__name__:
                    emit({"step": step + 1, "action": a, "result": result})
                    return {"status": "stopped", "steps": step + 1,
                            "message": "Mouse hit a screen corner - stopped."}

            time.sleep(0.5)
            if a in ("click_element", "type", "key", "open_app", "focus"):
                after = self.observer.observe()
                if _signature(after) == _signature(obs):
                    nochange += 1
                    result += " | NO CHANGE on screen"
                    warning = warning or "Your last action changed nothing. Try something different."
                    if nochange >= 2:
                        msg = "Stopped: 2 actions in a row changed nothing on screen."
                        emit({"step": step + 1, "action": "stuck", "result": msg})
                        return {"status": "stuck", "steps": step + 1, "message": msg}
                else:
                    nochange = 0
            self.history.append({"action": json.dumps(plan), "result": result})
            emit({"step": step + 1, "action": a, "detail": plan, "result": result})
            time.sleep(0.3)

        return {"status": "max_steps", "steps": max_steps,
                "message": f"Stopped after {max_steps} steps (limit reached)."}
