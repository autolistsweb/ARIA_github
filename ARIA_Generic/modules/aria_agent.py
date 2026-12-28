"""
ARIA — Local Coding Agent (v2)
==============================
v2 upgrades for LARGE FILES (10,000+ lines):
  * num_ctx explicitly set — fixes Ollama's silent ~4k-token truncation
  * <<READ_OUTLINE>>  — class/function map of any file with line numbers
  * <<READ_FILE: f :: 480-620>> — ranged reads, so huge files never flood context
  * <<EDIT_FILE>>     — exact SEARCH/REPLACE surgical edits applied by the
        harness to the COMPLETE file on disk. The full corrected file is
        guaranteed byte-for-byte (only the approved edits change), then a
        syntax check runs automatically and the result is fed back to Aria.

Also (from v1):
  * Chats with a LOCAL Ollama model (free, offline)
  * [ASK CLAUDE] button — DORMANT pay-per-use escalation to the Anthropic API
  * [INTERNET] toggle   — OFF by default; per-fetch approval when ON
  * Writes/commands always require your approval — one change at a time

Conventions: Path(__file__).parent, curl via subprocess, auto-sizing GUI,
.env for secrets. No pip dependencies.
"""

from tkinter import *
from tkinter import messagebox, scrolledtext, simpledialog
import subprocess
import json
import re
import ast
import os
import sys
import sqlite3
import base64
import shutil
import threading
from datetime import datetime
from pathlib import Path

try:
    from PIL import Image, ImageGrab, ImageTk
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

# ---------------------------------------------------------------- paths / config
# When frozen into an .exe by PyInstaller, __file__ points inside a TEMP
# extraction dir that vanishes — use the exe's real directory instead so
# .env, the memory DB, and the system prompt live next to Aria.exe.
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).parent
else:
    BASE_DIR = Path(__file__).parent
ENV_FILE = BASE_DIR / ".env"
SYSTEM_PROMPT_FILE = BASE_DIR / "ARIA_SYSTEM_PROMPT.md"
DB_FILE = BASE_DIR / "aria_memory.db"       # permanent session/message log
PROJECT_DIR = BASE_DIR                      # root Aria is allowed to work in

OLLAMA_URL = "http://localhost:11434/api/chat"
OLLAMA_MODEL = "qwen2.5-coder:14b"          # change to any installed model
OLLAMA_VISION_MODEL = "llava:13b"           # for the Paste Screenshot feature.
                                            # This is a SEPARATE model — coding
                                            # models like qwen2.5-coder cannot
                                            # see images. Pulled by aria_setup.py.
SCREENSHOTS_DIR = BASE_DIR / "screenshots"
EXPORTS_DIR = BASE_DIR / "aria_exports"     # every completed edit auto-copies
                                            # here — guaranteed complete file,
                                            # any size, always retrievable
OLLAMA_NUM_CTX = 32768                      # CRITICAL: without this Ollama
                                            # silently truncates to ~4k tokens.
                                            # 32768 ≈ ~2,500 lines in context.
                                            # Lower to 16384 if VRAM is tight.
CLAUDE_URL = "https://api.anthropic.com/v1/messages"
CLAUDE_MODEL = "claude-sonnet-4-6"
CURL_TIMEOUT = 600
MAX_FULL_READ_LINES = 400                   # bigger files must use outline+ranges

# ------------------------- FULL-RESOURCE MODE (always on) -------------------
# GPU is used 100% automatically by Ollama; these squeeze everything else.
NUM_THREAD = os.cpu_count() or 8            # every CPU core for spilled layers
NUM_BATCH = 512                             # faster prompt ingestion
KEEP_ALIVE = -1                             # model stays in RAM/VRAM forever:
                                            # zero reload lag between turns.
                                            # Set to "5m" to free memory when
                                            # idle instead.


def load_env():
    """Read simple KEY=VALUE pairs from .env (no python-dotenv dependency)."""
    env = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, val = line.partition("=")
                env[key.strip()] = val.strip().strip('"').strip("'")
    return env


def load_system_prompt():
    if SYSTEM_PROMPT_FILE.exists():
        return SYSTEM_PROMPT_FILE.read_text(encoding="utf-8")
    return "You are Aria, a careful coding assistant. Work one change at a time."


def curl_json(url, payload, headers=None, timeout=CURL_TIMEOUT):
    """POST JSON via curl (project convention). Returns (dict|None, error|None)."""
    cmd = ["curl", "-sS", "--max-time", str(timeout),
           "-X", "POST", url, "-H", "Content-Type: application/json"]
    for h in (headers or []):
        cmd += ["-H", h]
    cmd += ["-d", "@-"]     # payload via stdin: avoids Windows arg-length limits
    try:
        result = subprocess.run(cmd, input=json.dumps(payload),
                                capture_output=True, text=True,
                                timeout=timeout + 10, encoding="utf-8")
    except subprocess.TimeoutExpired:
        return None, "Request timed out."
    except FileNotFoundError:
        return None, "curl not found on this system."
    if result.returncode != 0:
        return None, f"curl error: {result.stderr.strip() or result.returncode}"
    try:
        return json.loads(result.stdout), None
    except json.JSONDecodeError:
        return None, f"Non-JSON response: {result.stdout[:300]}"


def curl_get_text(url, timeout=60):
    """GET a URL as text via curl. Used only by the Internet toggle."""
    try:
        result = subprocess.run(["curl", "-sSL", "--max-time", str(timeout), url],
                                capture_output=True, text=True,
                                timeout=timeout + 10, encoding="utf-8",
                                errors="replace")
    except subprocess.TimeoutExpired:
        return None, "Fetch timed out."
    except FileNotFoundError:
        return None, "curl not found on this system."
    if result.returncode != 0:
        return None, f"curl error: {result.stderr.strip() or result.returncode}"
    return result.stdout, None


def safe_project_path(rel_path):
    """Resolve a path Aria asked for; refuse anything outside PROJECT_DIR."""
    candidate = (PROJECT_DIR / rel_path).resolve()
    root = PROJECT_DIR.resolve()
    if root != candidate and root not in candidate.parents:
        return None
    return candidate


# ---------------------------------------------------------------- file helpers
def build_outline(path):
    """Class/function map with line numbers. AST for .py, regex fallback."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return f"error reading file: {e}"
    lines = text.splitlines()
    header = f"{path.name}: {len(lines)} lines total"
    entries = []
    if path.suffix == ".py":
        try:
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                     ast.ClassDef)):
                    kind = "class" if isinstance(node, ast.ClassDef) else "def"
                    end = getattr(node, "end_lineno", node.lineno)
                    entries.append((node.lineno,
                                    f"  L{node.lineno}-{end}: {kind} {node.name}"))
            entries.sort()
            entries = [e[1] for e in entries]
        except SyntaxError as e:
            entries = [f"  (file has a SYNTAX ERROR at line {e.lineno}: {e.msg} "
                       "— outline via regex fallback)"]
            entries += _regex_outline(lines)
    else:
        entries = _regex_outline(lines)
    if not entries:
        entries = ["  (no functions/classes detected)"]
    return header + "\n" + "\n".join(entries)


def _regex_outline(lines):
    pat = re.compile(r"^\s*(def |class |function |sub |public |private "
                     r"|func )(\w+)", re.IGNORECASE)
    out = []
    for i, line in enumerate(lines, 1):
        m = pat.match(line)
        if m:
            out.append(f"  L{i}: {line.strip()[:90]}")
    return out


def read_ranged(path, start, end):
    lines = path.read_text(encoding="utf-8",
                           errors="replace").splitlines()
    total = len(lines)
    start = max(1, start)
    end = min(total, end)
    if start > total:
        return f"range starts past end of file ({total} lines)."
    chunk = "\n".join(lines[start - 1:end])
    return (f"{path.name} lines {start}-{end} of {total}:\n"
            f"```\n{chunk}\n```")


def syntax_check(path):
    """Auto-verify after any write/edit. Returns a result string."""
    if path.suffix != ".py":
        return "no automatic syntax check for this file type."
    proc = subprocess.run([sys.executable, "-m", "py_compile", str(path)],
                          capture_output=True, text=True, timeout=60)
    if proc.returncode == 0:
        return "SYNTAX CHECK PASSED (py_compile clean)."
    return ("SYNTAX CHECK FAILED — your edit broke the file:\n"
            + proc.stderr.strip()[-1500:]
            + "\nRe-read the region and fix it with another EDIT_FILE.")


def sandbox_test(path, timeout=60):
    """ACTUALLY RUNS the code (not just a syntax check). If a matching
    test file exists (test_<name>.py or <name>_test.py in the same or a
    tests/ folder), runs that with pytest if available, else unittest.
    Otherwise runs the file itself. Returns a report string.
    This executes real code — the caller must get user approval first."""
    if path.suffix != ".py":
        return (f"SANDBOX_TEST: only .py execution is supported right now. "
                f"For other file types, use RUN with an explicit command.")

    candidates = [
        path.parent / f"test_{path.stem}.py",
        path.parent / f"{path.stem}_test.py",
        path.parent / "tests" / f"test_{path.stem}.py",
    ]
    test_file = next((c for c in candidates if c.exists()), None)

    if test_file:
        if shutil.which("pytest") or _module_available("pytest"):
            cmd = [sys.executable, "-m", "pytest", str(test_file), "-v"]
        else:
            cmd = [sys.executable, "-m", "unittest",
                  str(test_file.relative_to(PROJECT_DIR)).replace("/", ".")
                  .replace("\\", ".").removesuffix(".py")]
        label = f"test suite {test_file.name}"
    else:
        cmd = [sys.executable, str(path)]
        label = f"{path.name} directly (no test file found alongside it)"

    try:
        proc = subprocess.run(cmd, cwd=str(PROJECT_DIR), capture_output=True,
                              text=True, timeout=timeout)
        out = (proc.stdout + proc.stderr)[-6000:]
        status = "PASSED (exit 0)" if proc.returncode == 0 \
            else f"FAILED (exit {proc.returncode})"
        return (f"SANDBOX_TEST — ran {label}. {status}\n```\n{out}\n```")
    except subprocess.TimeoutExpired:
        return (f"SANDBOX_TEST — ran {label}. TIMED OUT after {timeout}s "
                "(likely waiting on input, an infinite loop, or a network "
                "call — check the code for blocking operations).")


def _module_available(name):
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def export_snapshot(path):
    """Copies the CURRENT COMPLETE file to aria_exports/ with a timestamp —
    the guaranteed 'here is the whole corrected file, whatever its size'
    handoff. Mirrors the file's subfolder structure so two files with the
    same name in different folders (e.g. two utils.py) never collide.
    Returns (dest_path, line_count) or (None, 0) on failure."""
    try:
        rel_parent = path.resolve().relative_to(PROJECT_DIR.resolve()).parent
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest_dir = EXPORTS_DIR / rel_parent
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{path.stem}_{ts}{path.suffix}"
        shutil.copy2(path, dest)
        lines = len(path.read_text(encoding="utf-8",
                                   errors="replace").splitlines())
        return dest, lines
    except (OSError, ValueError):
        return None, 0


def apply_search_replace(path, blocks_text):
    """Apply SEARCH/REPLACE blocks to the complete file on disk.
    Returns (report_string, changed_bool)."""
    block_re = re.compile(
        r"<<<<<<< SEARCH\n(.*?)\n=======\n(.*?)>>>>>>> REPLACE", re.DOTALL)
    blocks = []
    for m in block_re.finditer(blocks_text):
        search = m.group(1)
        replace = m.group(2)
        if replace.endswith("\n"):
            replace = replace[:-1]
        blocks.append((search, replace))
    if not blocks:
        return ("EDIT_FILE: no valid SEARCH/REPLACE blocks found. Use the "
                "exact markers: '<<<<<<< SEARCH', '=======', "
                "'>>>>>>> REPLACE'."), False

    content = path.read_text(encoding="utf-8")
    reports, applied = [], 0
    for i, (search, replace) in enumerate(blocks, 1):
        count = content.count(search)
        if count == 0:
            reports.append(f"block {i}: NO MATCH — the SEARCH text was not "
                           "found. Re-read that region with READ_FILE and copy "
                           "it exactly (watch indentation and blank lines).")
        elif count > 1:
            reports.append(f"block {i}: {count} MATCHES — not unique. Include "
                           "more surrounding lines in SEARCH.")
        else:
            content = content.replace(search, replace, 1)
            applied += 1
            reports.append(f"block {i}: applied OK.")
    if applied:
        path.write_text(content, encoding="utf-8")
    summary = (f"EDIT_FILE {path.name}: {applied}/{len(blocks)} block(s) "
               "applied. " + " | ".join(reports))
    return summary, applied > 0


# ---------------------------------------------------------------- memory DB
class MemoryDB:
    """Permanent SQLite log of sessions, messages, and file edits.
    Every operation is wrapped so a database problem can NEVER crash Aria —
    logging degrades silently to off."""

    SCHEMA = """
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL, label TEXT);
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL, ts TEXT NOT NULL,
            role TEXT NOT NULL, content TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS file_edits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER, ts TEXT NOT NULL,
            file_path TEXT NOT NULL, action TEXT NOT NULL, detail TEXT);
        CREATE INDEX IF NOT EXISTS idx_messages_session
            ON messages(session_id);
    """

    def __init__(self):
        self.session_id = None
        try:
            conn = sqlite3.connect(DB_FILE)
            conn.executescript(self.SCHEMA)
            cur = conn.execute(
                "INSERT INTO sessions (started_at) VALUES (?)",
                (datetime.now().isoformat(timespec="seconds"),))
            conn.commit()
            self.session_id = cur.lastrowid
            conn.close()
        except sqlite3.Error:
            self.session_id = None      # logging off; Aria carries on

    def _exec(self, sql, params):
        if self.session_id is None:
            return
        try:
            conn = sqlite3.connect(DB_FILE)
            conn.execute(sql, params)
            conn.commit()
            conn.close()
        except sqlite3.Error:
            pass                        # never let logging break the app

    def log_message(self, role, content):
        self._exec("INSERT INTO messages (session_id, ts, role, content) "
                   "VALUES (?, ?, ?, ?)",
                   (self.session_id,
                    datetime.now().isoformat(timespec="seconds"),
                    role, content))

    def log_edit(self, file_path, action, detail):
        self._exec("INSERT INTO file_edits (session_id, ts, file_path, "
                   "action, detail) VALUES (?, ?, ?, ?, ?)",
                   (self.session_id,
                    datetime.now().isoformat(timespec="seconds"),
                    str(file_path), action, detail[:2000]))

    def search(self, term, limit=8):
        """Search ALL past sessions (messages + file edits) for a term.
        Returns a formatted report string. Read-only; crash-proof."""
        if self.session_id is None:
            return "RECALL: memory database unavailable."
        term = term.strip()
        if len(term) < 3:
            return "RECALL: search term too short (3+ characters)."
        like = f"%{term}%"
        try:
            conn = sqlite3.connect(DB_FILE)
            msgs = conn.execute(
                "SELECT id, session_id, ts, role, content FROM messages "
                "WHERE content LIKE ? AND session_id != ? "
                "ORDER BY id DESC LIMIT ?",
                (like, self.session_id, limit)).fetchall()
            edits = conn.execute(
                "SELECT session_id, ts, file_path, action, detail "
                "FROM file_edits WHERE (file_path LIKE ? OR detail LIKE ?) "
                "AND session_id != ? ORDER BY id DESC LIMIT ?",
                (like, like, self.session_id, limit)).fetchall()
            # for each matched message, also grab the reply that followed it
            # in the same session — that's usually where the FIX lives
            followups = {}
            for mid, sid, _, _, _ in msgs:
                row = conn.execute(
                    "SELECT role, content FROM messages WHERE session_id = ? "
                    "AND id > ? ORDER BY id ASC LIMIT 1",
                    (sid, mid)).fetchone()
                if row:
                    followups[mid] = row
            conn.close()
        except sqlite3.Error as e:
            return f"RECALL: database error ({e})."
        if not msgs and not edits:
            return (f"RECALL '{term}': nothing found in past sessions. "
                    "Try a different keyword.")
        out = [f"RECALL '{term}' — matches from past sessions "
               "(newest first):"]
        for mid, sid, ts, role, content in msgs:
            entry = (f"[session {sid} | {ts} | {role}] "
                     f"{self._snippet(content, term)}")
            if mid in followups:
                frole, fcontent = followups[mid]
                entry += (f"\n  -> followed by [{frole}]: "
                          f"{self._snippet(fcontent, term, radius=300)}")
            out.append(entry)
        for sid, ts, fp, action, detail in edits:
            out.append(f"[session {sid} | {ts} | FILE {action}] {fp}: "
                       f"{(detail or '')[:200]}")
        return "\n\n".join(out)

    @staticmethod
    def _snippet(text, term, radius=220):
        idx = text.lower().find(term.lower())
        if idx == -1:
            idx = 0
        start = max(0, idx - radius)
        end = min(len(text), idx + len(term) + radius)
        prefix = "..." if start > 0 else ""
        suffix = "..." if end < len(text) else ""
        return prefix + text[start:end].strip() + suffix


# ---------------------------------------------------------------- tool protocol
TOOL_OUTLINE = re.compile(r"<<READ_OUTLINE:\s*(.+?)\s*>>")
TOOL_READ = re.compile(r"<<READ_FILE:\s*(.+?)\s*>>")
TOOL_LIST = re.compile(r"<<LIST_DIR:\s*(.+?)\s*>>")
TOOL_RUN = re.compile(r"<<RUN:\s*(.+?)\s*>>")
TOOL_FETCH = re.compile(r"<<FETCH_URL:\s*(.+?)\s*>>")
TOOL_RECALL = re.compile(r"<<RECALL:\s*(.+?)\s*>>")
TOOL_SANDBOX = re.compile(r"<<SANDBOX_TEST:\s*(.+?)\s*>>")
TOOL_WRITE = re.compile(r"<<WRITE_FILE:\s*(.+?)\s*>>\s*```[a-zA-Z0-9]*\n(.*?)```",
                        re.DOTALL)
TOOL_EDIT = re.compile(r"<<EDIT_FILE:\s*(.+?)\s*>>\s*```[a-zA-Z0-9]*\n(.*?)```",
                       re.DOTALL)
RANGE_SPEC = re.compile(r"^(.*?)\s*::\s*(\d+)\s*-\s*(\d+)$")

INTERNET_NOTE = ("\n\nADDITIONAL TOOL (currently ENABLED by the user):\n"
                 "<<FETCH_URL: https://example.com/page>>\n"
                 "Fetches a web page as readable text. Use only when web info "
                 "is genuinely needed. One fetch per reply.")


def redact_for_display(text):
    """Collapse code blocks inside WRITE_FILE/EDIT_FILE markers to short
    placeholders — DISPLAY ONLY. The harness always parses the original,
    unredacted reply for actual tool execution; this never touches that.
    This is what makes 'don't show me code walls in chat' possible while
    the text-marker tool protocol still works underneath."""
    def _edit(m):
        rel, blocks = m.group(1), m.group(2)
        n = blocks.count("<<<<<<< SEARCH")
        return (f"<<EDIT_FILE: {rel}>>\n"
                f"[{n} surgical edit(s) proposed — approve to apply]")

    def _write(m):
        rel, content = m.group(1), m.group(2)
        n = len(content.splitlines())
        return (f"<<WRITE_FILE: {rel}>>\n"
                f"[{n}-line file proposed — approve to apply]")

    text = TOOL_EDIT.sub(_edit, text)
    text = TOOL_WRITE.sub(_write, text)
    return text


class AriaApp:
    def __init__(self, root):
        self.root = root
        root.title("Aria — Local Coding Agent v2")

        self.env = load_env()
        self.system_prompt = load_system_prompt()
        self.history = []                 # [{"role":..., "content":...}]
        self.internet_on = BooleanVar(value=False)
        self.autonomous_on = BooleanVar(value=False)   # OFF by default
        self.busy = False
        self.db = MemoryDB()
        self.test_failures = {}    # str(path) -> consecutive SANDBOX_TEST fails

        self._build_gui()
        self._refresh_statusbar()
        mem = (f"memory DB session #{self.db.session_id}"
               if self.db.session_id else "memory DB unavailable")
        self._append("system", f"Aria v2 ready (large-file mode). "
                               f"Full-resource mode: {NUM_THREAD} CPU threads, "
                               f"GPU auto-max, model pinned in memory. {mem}. "
                               "Local-only — nothing leaves this machine unless "
                               "you press ASK CLAUDE or enable INTERNET.")

    # ------------------------------------------------------------ GUI
    def _build_gui(self):
        top = Frame(self.root)
        top.pack(fill=X, padx=8, pady=(8, 4))

        self.claude_btn = Button(top, text="🧠 ASK CLAUDE (dormant)",
                                 bg="#e8e0f7", command=self.ask_claude)
        self.claude_btn.pack(side=LEFT, padx=(0, 6))

        self.screenshot_btn = Button(top, text="📋 Paste Screenshot "
                                     "(Ctrl+Shift+V)",
                                     command=self.paste_screenshot)
        self.screenshot_btn.pack(side=LEFT, padx=(0, 6))

        self.net_btn = Checkbutton(top, text="🌐 INTERNET: OFF",
                                   variable=self.internet_on,
                                   indicatoron=False, padx=10, pady=4,
                                   command=self._toggle_internet)
        self.net_btn.pack(side=LEFT, padx=(0, 6))

        self.auto_btn = Checkbutton(top, text="🤖 AUTONOMOUS: OFF",
                                    variable=self.autonomous_on,
                                    indicatoron=False, padx=10, pady=4,
                                    command=self._toggle_autonomous)
        self.auto_btn.pack(side=LEFT, padx=(0, 6))

        Button(top, text="🗑 Clear chat", command=self.clear_chat).pack(side=RIGHT)

        self.chat = scrolledtext.ScrolledText(self.root, wrap=WORD, width=100,
                                              height=30, state=DISABLED,
                                              font=("Consolas", 10))
        self.chat.pack(fill=BOTH, expand=True, padx=8, pady=4)
        self.chat.tag_config("user", foreground="#0a5d00")
        self.chat.tag_config("aria", foreground="#1a1a8c")
        self.chat.tag_config("claude", foreground="#7a2ea0")
        self.chat.tag_config("tool", foreground="#8a5a00")
        self.chat.tag_config("system", foreground="#666666")

        bottom = Frame(self.root)
        bottom.pack(fill=X, padx=8, pady=(0, 4))
        self.entry = Text(bottom, height=3, font=("Consolas", 10), wrap=WORD)
        self.entry.pack(side=LEFT, fill=X, expand=True)
        self.entry.bind("<Control-Return>", lambda e: self.send() or "break")
        self.root.bind("<Control-Shift-KeyPress-V>",
                       lambda e: self.paste_screenshot() or "break")
        self.image_refs = []       # keep PhotoImage refs alive (Tk requirement)
        Button(bottom, text="Send ▶\n(Ctrl+Enter)",
               command=self.send).pack(side=RIGHT, padx=(6, 0))

        self.status = Label(self.root, anchor=W, relief=SUNKEN, fg="#333333")
        self.status.pack(fill=X, side=BOTTOM)

    def _status(self, text):
        self.status.config(text=" " + text)

    def _append(self, who, text):
        labels = {"user": "YOU", "aria": "ARIA", "claude": "CLAUDE",
                  "tool": "TOOL", "system": "*"}
        display_text = redact_for_display(text) if who == "aria" else text
        self.chat.config(state=NORMAL)
        self.chat.insert(END, f"\n{labels.get(who, who)}: ", who)
        self.chat.insert(END, display_text.rstrip() + "\n")
        self.chat.config(state=DISABLED)
        self.chat.see(END)
        if who != "system":
            self.db.log_message(who, text)     # full text logged, not redacted

    def _toggle_internet(self):
        on = self.internet_on.get()
        self.net_btn.config(text="🌐 INTERNET: ON" if on else "🌐 INTERNET: OFF",
                            bg="#d1f0d1" if on else self.root.cget("bg"))
        self._append("system", "Internet access " +
                     ("ENABLED — Aria may request web fetches (you approve each)."
                      if on else "disabled — Aria is fully offline again."))
        self._refresh_statusbar()

    def _toggle_autonomous(self):
        on = self.autonomous_on.get()
        self.auto_btn.config(text="🤖 AUTONOMOUS: ON" if on else "🤖 AUTONOMOUS: OFF",
                             bg="#ffe0b3" if on else self.root.cget("bg"))
        if on:
            self._append("system",
                "AUTONOMOUS MODE ON — EDIT_FILE, WRITE_FILE, and SANDBOX_TEST "
                "will apply without a popup for each one. Still ALWAYS "
                "enforced regardless of this toggle: edits confined to the "
                "project folder, no WRITE_FILE overwrite of files over 150 "
                "lines, an automatic syntax check after every change, a hard "
                "stop after 3 consecutive test failures on the same file, "
                "and a full auto-exported copy of every changed file. RUN "
                "(shell commands) and FETCH_URL always still ask you first — "
                "no exceptions.")
        else:
            self._append("system", "Autonomous mode off — back to approving "
                                   "each edit, write, and test individually.")
        self._refresh_statusbar()

    def _refresh_statusbar(self):
        self._status(f"Local: {OLLAMA_MODEL} (ctx {OLLAMA_NUM_CTX}, "
                     f"⚡{NUM_THREAD} threads, pinned)  |  Claude: DORMANT  |  "
                     f"Internet: {'ON' if self.internet_on.get() else 'OFF'}  |  "
                     f"Autonomous: {'ON' if self.autonomous_on.get() else 'OFF'}")

    def clear_chat(self):
        self.history = []
        self.chat.config(state=NORMAL)
        self.chat.delete("1.0", END)
        self.chat.config(state=DISABLED)
        self._append("system", "Conversation cleared.")

    # ------------------------------------------------------------ local model
    def send(self):
        if self.busy:
            return
        text = self.entry.get("1.0", END).strip()
        if not text:
            return
        self.entry.delete("1.0", END)
        self._append("user", text)
        self.history.append({"role": "user", "content": text})
        self._run_bg(self._local_turn)

    # ------------------------------------------------------------ screenshots
    def paste_screenshot(self):
        """REAL clipboard-image capture. Uses PIL.ImageGrab, NOT pyperclip
        (pyperclip is text-only and cannot read image data)."""
        if self.busy:
            return
        if not PIL_AVAILABLE:
            messagebox.showerror(
                "Missing dependency",
                "Pillow is not installed.\n\nRun:  pip install pillow\n"
                "(or re-run aria_setup.py, which installs it automatically.)")
            return
        try:
            img = ImageGrab.grabclipboard()
        except Exception as e:
            messagebox.showerror("Clipboard error", str(e))
            return
        if img is None or not isinstance(img, Image.Image):
            messagebox.showinfo(
                "No image on clipboard",
                "The clipboard doesn't contain an image.\n\n"
                "Take a screenshot first (Win+Shift+S captures straight to "
                "the clipboard), then press this button again.")
            return
        SCREENSHOTS_DIR.mkdir(exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = SCREENSHOTS_DIR / f"screenshot_{ts}.png"
        try:
            img.save(path, "PNG")
        except OSError as e:
            messagebox.showerror("Save error", f"Could not save screenshot: {e}")
            return
        self._append_image_thumbnail(path)
        question = simpledialog.askstring(
            "Screenshot pasted",
            "What should Aria look for? (blank = general description)",
            parent=self.root)
        if question is None:
            question = ""
        self._run_bg(self._analyze_image, path, question.strip())

    def _append_image_thumbnail(self, path, max_width=380):
        """Show a small inline preview in the chat. If thumbnailing fails for
        any reason, fall back to just naming the file — never crash the UI
        over a preview."""
        try:
            img = Image.open(path)
            ratio = min(1.0, max_width / img.width)
            thumb = img.resize((max(1, int(img.width * ratio)),
                                max(1, int(img.height * ratio))))
            photo = ImageTk.PhotoImage(thumb)
            self.image_refs.append(photo)      # Tk drops images with no ref
            self.chat.config(state=NORMAL)
            self.chat.insert(END, f"\nYOU: [pasted screenshot — {path.name}]\n",
                             "user")
            self.chat.image_create(END, image=photo)
            self.chat.insert(END, "\n")
            self.chat.config(state=DISABLED)
            self.chat.see(END)
        except Exception as e:
            self._append("user", f"[pasted screenshot — {path.name}] "
                                 f"(preview unavailable: {e})")

    def _analyze_image(self, path, question):
        """Sends the screenshot to a VISION-capable local model. Coding
        models (qwen2.5-coder etc.) cannot see images — this is a separate
        model (OLLAMA_VISION_MODEL, default llava:13b)."""
        try:
            b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        except OSError as e:
            self.root.after(0, self._append, "system",
                            f"Could not read screenshot file: {e}")
            return
        prompt = question or (
            "Describe what's shown in this screenshot. If it contains an "
            "error message, dialog, or code, transcribe the exact relevant "
            "text so it can be acted on.")
        payload = {
            "model": OLLAMA_VISION_MODEL,
            "stream": False,
            "keep_alive": KEEP_ALIVE,
            "messages": [{"role": "user", "content": prompt,
                          "images": [b64]}],
        }
        data, err = curl_json(OLLAMA_URL, payload, timeout=180)
        if err or not data:
            self.root.after(
                0, self._append, "system",
                f"Vision model error: {err or 'empty response'}. Is "
                f"'{OLLAMA_VISION_MODEL}' installed? Run aria_setup.py, or: "
                f"ollama pull {OLLAMA_VISION_MODEL}")
            return
        if data.get("error"):
            self.root.after(
                0, self._append, "system",
                f"Ollama error: {data['error']}. If it mentions the model "
                f"not existing, run: ollama pull {OLLAMA_VISION_MODEL}")
            return
        reply = (data.get("message") or {}).get("content", "").strip()
        if not reply:
            self.root.after(0, self._append, "system",
                            "Vision model returned no description.")
            return
        self.root.after(0, self._append, "aria", f"(screenshot analysis)\n"
                                                  f"{reply}")
        self.db.log_message("tool", f"screenshot analyzed: {path.name}")
        self.history.append({
            "role": "user",
            "content": f"[A screenshot ({path.name}) was pasted and analyzed "
                       f"by the vision model. Its description:]\n{reply}\n"
                       "[Continue the task using this description as ground "
                       "truth about what's on screen.]"})
        self.root.after(0, lambda: self._run_bg(self._local_turn))

    def _run_bg(self, fn, *args):
        self.busy = True
        self._status("Working...")
        threading.Thread(target=self._bg_wrapper, args=(fn,) + args,
                         daemon=True).start()

    def _bg_wrapper(self, fn, *args):
        try:
            fn(*args)
        finally:
            self.busy = False
            self.root.after(0, self._refresh_statusbar)

    def _current_system_prompt(self):
        prompt = self.system_prompt
        if self.internet_on.get():
            prompt += INTERNET_NOTE
        return prompt

    def _local_turn(self):
        payload = {
            "model": OLLAMA_MODEL,
            "stream": False,
            "keep_alive": KEEP_ALIVE,                  # model never unloads
            "options": {"num_ctx": OLLAMA_NUM_CTX,     # fixes silent truncation
                        "num_thread": NUM_THREAD,      # all CPU cores
                        "num_batch": NUM_BATCH},       # fast prompt processing
            "messages": ([{"role": "system",
                           "content": self._current_system_prompt()}]
                         + self.history),
        }
        data, err = curl_json(OLLAMA_URL, payload)
        if err or not data:
            self.root.after(0, self._append, "system",
                            f"Ollama error: {err or 'empty response'}. "
                            "Is Ollama running? (ollama serve)")
            return
        reply = (data.get("message") or {}).get("content", "").strip()
        if not reply:
            self.root.after(0, self._append, "system",
                            "Ollama returned an empty reply.")
            return
        self.history.append({"role": "assistant", "content": reply})
        self.root.after(0, self._append, "aria", reply)
        self.root.after(0, self._handle_tools, reply)

    # ------------------------------------------------------------ tool handling
    def _handle_tools(self, reply):
        results = []

        # EDIT_FILE and WRITE_FILE share the ```...``` capture; make sure a
        # READ_FILE marker inside an edit's SEARCH text can't double-fire:
        edit_spans = [m.span() for m in TOOL_EDIT.finditer(reply)]
        write_spans = [m.span() for m in TOOL_WRITE.finditer(reply)]

        def outside_blocks(match):
            s = match.start()
            return not any(a <= s < b for a, b in edit_spans + write_spans)

        for m in TOOL_RECALL.finditer(reply):
            if not outside_blocks(m):
                continue
            results.append(self.db.search(m.group(1)))

        for m in TOOL_SANDBOX.finditer(reply):
            if not outside_blocks(m):
                continue
            rel = m.group(1)
            path = safe_project_path(rel)
            if path is None or not path.exists():
                results.append(f"SANDBOX_TEST {rel}: file not found / denied.")
                continue
            approved = self.autonomous_on.get() or messagebox.askyesno(
                "Aria wants to run/test a file",
                f"This ACTUALLY EXECUTES code (not just a syntax check):\n"
                f"{path}\n\nApprove?")
            if not approved:
                results.append(f"SANDBOX_TEST {rel}: user declined.")
                continue
            outcome = sandbox_test(path)
            key = str(path)
            if "PASSED" in outcome:
                self.test_failures[key] = 0
            else:
                self.test_failures[key] = self.test_failures.get(key, 0) + 1
                if self.test_failures[key] >= 3:
                    outcome += (
                        "\n\n⚠️ STOP — this file has now failed 3 times in a "
                        "row. Do not attempt another guess. Either escalate "
                        "with ASK CLAUDE, or tell the user plainly what you tried "
                        "and what still fails so a human can look at it.")
            results.append(outcome)

        for m in TOOL_OUTLINE.finditer(reply):
            if not outside_blocks(m):
                continue
            rel = m.group(1)
            path = safe_project_path(rel)
            if path is None or not path.exists():
                results.append(f"READ_OUTLINE {rel}: file not found / denied.")
            else:
                results.append(f"OUTLINE of {rel}:\n{build_outline(path)}")

        for m in TOOL_READ.finditer(reply):
            if not outside_blocks(m):
                continue
            spec = m.group(1)
            rng = RANGE_SPEC.match(spec)
            rel = rng.group(1) if rng else spec
            path = safe_project_path(rel)
            if path is None:
                results.append(f"READ_FILE {rel}: DENIED (outside project).")
                continue
            if not path.exists():
                results.append(f"READ_FILE {rel}: file not found.")
                continue
            try:
                if rng:
                    results.append(read_ranged(path, int(rng.group(2)),
                                               int(rng.group(3))))
                else:
                    lines = path.read_text(encoding="utf-8",
                                           errors="replace").splitlines()
                    if len(lines) > MAX_FULL_READ_LINES:
                        results.append(
                            f"READ_FILE {rel}: file is {len(lines)} lines — too "
                            f"large for a full read. Use <<READ_OUTLINE: {rel}>> "
                            f"then <<READ_FILE: {rel} :: start-end>> ranges.")
                    else:
                        results.append(f"READ_FILE {rel} ({len(lines)} lines):\n"
                                       "```\n" + "\n".join(lines) + "\n```")
            except OSError as e:
                results.append(f"READ_FILE {rel}: error {e}")

        for m in TOOL_LIST.finditer(reply):
            if not outside_blocks(m):
                continue
            rel = m.group(1)
            path = safe_project_path(rel)
            if path is None or not path.is_dir():
                results.append(f"LIST_DIR {rel}: not a valid project directory.")
            else:
                names = sorted(p.name + ("/" if p.is_dir() else "")
                               for p in path.iterdir())
                results.append(f"LIST_DIR {rel}:\n" + "\n".join(names))

        for rel, blocks_text in TOOL_EDIT.findall(reply):
            path = safe_project_path(rel)
            if path is None:
                results.append(f"EDIT_FILE {rel}: DENIED (outside project).")
                continue
            if not path.exists():
                results.append(f"EDIT_FILE {rel}: file not found — use "
                               "WRITE_FILE to create new files.")
                continue
            n_blocks = blocks_text.count("<<<<<<< SEARCH")
            approved = self.autonomous_on.get() or messagebox.askyesno(
                "Aria wants to edit a file",
                f"Apply {n_blocks} SEARCH/REPLACE block(s) to:\n{path}\n\n"
                "The rest of the file is untouched. Approve?")
            if not approved:
                results.append(f"EDIT_FILE {rel}: user declined.")
                continue
            try:
                report, changed = apply_search_replace(path, blocks_text)
                if changed:
                    report += "\n" + syntax_check(path)
                    dest, n = export_snapshot(path)
                    if dest:
                        report += (f"\nCOMPLETE FILE EXPORTED ({n} lines): "
                                   f"{dest.relative_to(PROJECT_DIR)}")
                    self.db.log_edit(path, "edit", report)
                results.append(report)
            except OSError as e:
                results.append(f"EDIT_FILE {rel}: error {e}")

        for rel, content in TOOL_WRITE.findall(reply):
            path = safe_project_path(rel)
            if path is None:
                results.append(f"WRITE_FILE {rel}: DENIED (outside project).")
                continue
            if (path.exists() and
                    len(path.read_text(encoding="utf-8",
                                       errors="replace").splitlines()) > 150):
                results.append(f"WRITE_FILE {rel}: REFUSED — existing file is "
                               "over 150 lines. Use EDIT_FILE with "
                               "SEARCH/REPLACE blocks instead (never retype "
                               "large files).")
                continue
            approved = self.autonomous_on.get() or messagebox.askyesno(
                "Aria wants to write a file",
                f"Write {len(content)} chars to:\n{path}\n\nApprove?")
            if approved:
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(content, encoding="utf-8")
                    self.db.log_edit(path, "write", f"{len(content)} chars")
                    write_report = f"WRITE_FILE {rel}: written. " + syntax_check(path)
                    dest, n = export_snapshot(path)
                    if dest:
                        write_report += (f"\nCOMPLETE FILE EXPORTED ({n} lines): "
                                        f"{dest.relative_to(PROJECT_DIR)}")
                    results.append(write_report)
                except OSError as e:
                    results.append(f"WRITE_FILE {rel}: error {e}")
            else:
                results.append(f"WRITE_FILE {rel}: user declined.")

        for m in TOOL_RUN.finditer(reply):
            if not outside_blocks(m):
                continue
            cmd = m.group(1)
            ok = messagebox.askyesno("Aria wants to run a command",
                                     f"Command:\n\n{cmd}\n\nApprove?")
            if not ok:
                results.append(f"RUN: user declined: {cmd}")
                continue
            try:
                proc = subprocess.run(cmd, shell=True, capture_output=True,
                                      text=True, timeout=120,
                                      cwd=str(PROJECT_DIR))
                out = (proc.stdout + proc.stderr)[-6000:]
                results.append(f"RUN `{cmd}` (exit {proc.returncode}):\n"
                               f"```\n{out}\n```")
            except subprocess.TimeoutExpired:
                results.append(f"RUN `{cmd}`: timed out after 120s.")

        for m in TOOL_FETCH.finditer(reply):
            if not outside_blocks(m):
                continue
            url = m.group(1)
            if not self.internet_on.get():
                results.append(f"FETCH_URL {url}: DENIED — Internet toggle is OFF.")
                continue
            ok = messagebox.askyesno("Aria wants to fetch a web page",
                                     f"URL:\n{url}\n\nApprove?")
            if not ok:
                results.append(f"FETCH_URL {url}: user declined.")
                continue
            text, err = curl_get_text("https://r.jina.ai/" + url)
            if err:
                results.append(f"FETCH_URL {url}: {err}")
            else:
                results.append(f"FETCH_URL {url} (truncated):\n{text[:20000]}")

        if results:
            block = "\n\n".join(results)
            self._append("tool", block[:4000] +
                         ("\n... (truncated in display)" if len(block) > 4000
                          else ""))
            self.history.append({"role": "user",
                                 "content": "TOOL RESULTS:\n" + block})
            self._run_bg(self._local_turn)

    # ------------------------------------------------------------ Claude escalation
    def ask_claude(self):
        """DORMANT until pressed. Sends the recent conversation to the
        Anthropic API for a second opinion. Pay-per-use."""
        if self.busy:
            return
        api_key = self.env.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            messagebox.showwarning(
                "No API key",
                "Add ANTHROPIC_API_KEY=sk-ant-... to the .env file next to "
                "this script.\n\nKeys: https://console.anthropic.com\n"
                "Note: API usage is pay-per-use (only when this button is "
                "pressed).")
            return
        question = simpledialog.askstring(
            "Ask Claude",
            "What should Claude look at?\n(Leave blank to review the recent "
            "conversation and Aria's latest approach.)",
            parent=self.root)
        if question is None:
            return
        if not messagebox.askyesno(
                "Confirm escalation",
                "This sends the recent conversation to the Anthropic API "
                "(pay-per-use). Proceed?"):
            return
        self._append("system", "Escalating to Claude...")
        self._run_bg(self._claude_turn, question.strip())

    def _claude_turn(self, question):
        recent = self.history[-12:]
        convo = "\n\n".join(f"[{m['role'].upper()}]\n{m['content'][:4000]}"
                            for m in recent) or "(no conversation yet)"
        ask = question or ("Review Aria's latest reasoning and code. Point out "
                           "any bugs, hallucinated APIs, or a better approach. "
                           "Be concise and concrete.")
        payload = {
            "model": CLAUDE_MODEL,
            "max_tokens": 2000,
            "system": ("You are Claude, acting as a senior reviewer for a "
                       "local coding agent called Aria. Give precise, "
                       "actionable feedback. Flag anything Aria may have "
                       "hallucinated."),
            "messages": [{"role": "user",
                          "content": f"CONVERSATION WITH ARIA:\n{convo}\n\n"
                                     f"REQUEST:\n{ask}"}],
        }
        headers = [f"x-api-key: {self.env['ANTHROPIC_API_KEY']}",
                   "anthropic-version: 2023-06-01"]
        data, err = curl_json(CLAUDE_URL, payload, headers=headers)
        if err or not data:
            self.root.after(0, self._append, "system", f"Claude error: {err}")
            return
        if data.get("type") == "error":
            msg = (data.get("error") or {}).get("message", "unknown API error")
            self.root.after(0, self._append, "system", f"Claude API: {msg}")
            return
        text = "\n".join(b.get("text", "") for b in data.get("content", [])
                         if b.get("type") == "text").strip()
        if not text:
            self.root.after(0, self._append, "system",
                            "Claude returned no text.")
            return
        self.root.after(0, self._append, "claude", text)
        self.history.append({"role": "user",
                             "content": "SENIOR REVIEW FROM CLAUDE (treat as "
                                        "authoritative guidance):\n" + text})


if __name__ == "__main__":
    root = Tk()
    app = AriaApp(root)
    root.mainloop()
