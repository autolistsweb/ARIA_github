"""aria_edit.py - edit-in-place engine for ARIA.

WHY THIS EXISTS
---------------
ARIA used to "edit" a file by re-typing the WHOLE thing from whatever was in
her context window. A small local model re-typing a file drops code, invents
code, or - when it never saw the real file - writes a brand new shorter
program (an 18-line "complete file" replacing a 570-line app).

The fix is to stop asking the model to retype anything it is not changing:

  1. find_reference_file()  - open the REAL file from disk when the user names it
  2. the model emits only small SEARCH/REPLACE blocks
  3. apply_blocks()         - Python applies them to the real file text
  4. regression_report()    - refuse results that silently lost functions/classes
  5. syntax_error()         - refuse results that do not even compile

Pure functions, no GUI, no network, standard library only, so every rule here
can be unit-tested (see test_aria_edit.py).
"""

from __future__ import annotations

import ast
import difflib
import os
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

SEARCH_REPLACE_RE = re.compile(
    r"<<<<<<< SEARCH\n(.*?)\n=======\n(.*?)>>>>>>> REPLACE", re.DOTALL)

CODE_EXTS = (".py", ".js", ".ts", ".html", ".css", ".sh", ".sql", ".json",
             ".java", ".c", ".cpp", ".cs", ".go", ".rb", ".php", ".txt")

# Ollama runs ARIA at ~32K tokens of context (~4 chars/token). A file bigger
# than this cannot be loaded whole alongside the conversation, so we load an
# outline instead and say so honestly rather than silently truncating.
MAX_FULL_CHARS = 100_000

_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/]|(?<![\w:/.])/)[^\s\"'<>|?*]+?\.[A-Za-z0-9]{1,5}(?=[\s\"'.,;:)]|$)")
_NAME_RE = re.compile(
    r"(?<![\w\\/.-])([\w\-. ]*?[\w\-]+\.(?:py|js|ts|html|css|sh|sql|json|java|"
    r"c|cpp|cs|go|rb|php|txt))(?![\w])", re.IGNORECASE)

# The user explicitly wants something REMOVED / replaced wholesale, so a
# vanished function is not a regression.
_REMOVAL_INTENT_RE = re.compile(
    r"\b(remove|delete|drop|get rid of|rename|replace|rewrite|refactor|"
    r"restructure|split|merge|consolidate|deprecate)\b", re.IGNORECASE)


# --------------------------------------------------------------------------
# 1. Parsing
# --------------------------------------------------------------------------

def parse_blocks(reply: str) -> List[Tuple[str, str]]:
    """Return [(search, replace), ...] for every well-formed block."""
    out = []
    for search, replace in SEARCH_REPLACE_RE.findall(reply or ""):
        if replace.endswith("\n"):
            replace = replace[:-1]
        out.append((search, replace))
    return out


def looks_malformed(reply: str) -> bool:
    """SEARCH marker present but no valid block (missing ======= divider...)."""
    return (not parse_blocks(reply)) and bool(re.search(r"<{5,}\s*SEARCH", reply or ""))


# --------------------------------------------------------------------------
# 2. Applying
# --------------------------------------------------------------------------

@dataclass
class ApplyResult:
    content: str
    applied: int = 0
    total: int = 0
    reports: List[str] = field(default_factory=list)
    hints: List[str] = field(default_factory=list)   # closest-real-text for failed blocks


def _closest_hint(content: str, search: str, idx: int) -> Optional[str]:
    """Line-based nearest match: cheap even on 10,000-line files."""
    lines = content.splitlines()
    wanted = [l.strip() for l in search.splitlines() if l.strip()]
    if not wanted or not lines:
        return None
    stripped = [l.strip() for l in lines]
    best = difflib.get_close_matches(wanted[0], stripped, n=1, cutoff=0.5)
    if not best:
        return None
    at = stripped.index(best[0])
    lo, hi = max(0, at - 3), min(len(lines), at + max(len(wanted), 1) + 4)
    return (f"block {idx} - closest real content (lines {lo + 1}-{hi}):\n"
            + "\n".join(lines[lo:hi]))


def _whitespace_tolerant_replace(content: str, search: str, replace: str):
    """Match ignoring trailing whitespace and leading/trailing blank lines.

    Small models routinely get trailing spaces or a stray blank line wrong
    while the real code is right. Indentation is NOT relaxed - it is
    meaningful in Python. Returns new content, or None if not exactly one match.
    """
    c_lines = content.split("\n")
    s_lines = [l.rstrip() for l in search.split("\n")]
    while s_lines and not s_lines[0].strip():
        s_lines.pop(0)
    while s_lines and not s_lines[-1].strip():
        s_lines.pop()
    if not s_lines:
        return None
    n = len(s_lines)
    c_norm = [l.rstrip() for l in c_lines]
    hits = [i for i in range(len(c_norm) - n + 1) if c_norm[i:i + n] == s_lines]
    if len(hits) != 1:
        return None
    i = hits[0]
    r_lines = replace.split("\n")
    return "\n".join(c_lines[:i] + r_lines + c_lines[i + n:])


def apply_blocks(content: str, blocks: List[Tuple[str, str]]) -> ApplyResult:
    """Apply SEARCH/REPLACE blocks to `content` in order. Never raises."""
    res = ApplyResult(content=content, total=len(blocks))
    for i, (search, replace) in enumerate(blocks, 1):
        if not search.strip():
            res.reports.append(f"block {i}: EMPTY SEARCH - nothing to anchor on.")
            continue
        count = res.content.count(search)
        if count == 1:
            res.content = res.content.replace(search, replace, 1)
            res.applied += 1
            res.reports.append(f"block {i}: applied OK.")
        elif count > 1:
            res.reports.append(f"block {i}: {count} MATCHES - not unique, include "
                               "more surrounding lines in SEARCH.")
        else:
            tolerant = _whitespace_tolerant_replace(res.content, search, replace)
            if tolerant is not None:
                res.content = tolerant
                res.applied += 1
                res.reports.append(f"block {i}: applied OK (ignored trailing "
                                   "whitespace / blank-line differences).")
            else:
                res.reports.append(f"block {i}: NO MATCH - the SEARCH text wasn't "
                                   "found verbatim (check indentation and blank "
                                   "lines against the real file).")
                hint = _closest_hint(res.content, search, i)
                if hint:
                    res.hints.append(hint)
    return res


# --------------------------------------------------------------------------
# 3. Checks on the RESULT
# --------------------------------------------------------------------------

def syntax_error(code: str, filename: str) -> Optional[str]:
    """None if fine (or not Python); otherwise a one-line description."""
    if not filename.lower().endswith(".py"):
        return None
    try:
        compile(code, filename, "exec")
    except SyntaxError as e:
        return f"SyntaxError at line {e.lineno}: {e.msg} :: {(e.text or '').strip()[:100]}"
    except Exception as e:  # pragma: no cover
        return f"{type(e).__name__}: {e}"
    return None


def _definitions(code: str) -> Optional[set]:
    """Module-level functions/classes and class methods, or None if unparseable."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.ClassDef):
            names.add(node.name)
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    names.add(f"{node.name}.{sub.name}")
    return names


@dataclass
class Regression:
    lost: List[str] = field(default_factory=list)
    added: List[str] = field(default_factory=list)
    old_lines: int = 0
    new_lines: int = 0
    shrink_pct: float = 0.0

    @property
    def blocked(self) -> bool:
        return bool(self.lost)

    def summary(self) -> str:
        parts = [f"{self.old_lines} -> {self.new_lines} lines"]
        if self.added:
            parts.append("added: " + ", ".join(sorted(self.added)[:8]))
        if self.lost:
            parts.append("LOST: " + ", ".join(sorted(self.lost)[:8]))
        return " | ".join(parts)


def regression_report(old: str, new: str, filename: str,
                      user_request: str = "") -> Regression:
    """Compare before/after. `lost` is empty when the user asked for removal."""
    r = Regression(old_lines=len(old.splitlines()), new_lines=len(new.splitlines()))
    if r.old_lines:
        r.shrink_pct = max(0.0, (r.old_lines - r.new_lines) / r.old_lines * 100)
    if filename.lower().endswith(".py"):
        before, after = _definitions(old), _definitions(new)
        if before is not None and after is not None:
            r.added = sorted(after - before)
            lost = sorted(before - after)
            if lost and not _REMOVAL_INTENT_RE.search(user_request or ""):
                r.lost = lost
    return r


# --------------------------------------------------------------------------
# 4. Finding the real file
# --------------------------------------------------------------------------

def _walk_for(basename: str, root: str, max_depth: int = 5) -> List[str]:
    hits = []
    if not root or not os.path.isdir(root):
        return hits
    root = os.path.normpath(root)
    base_depth = root.count(os.sep)
    for dirpath, dirnames, filenames in os.walk(root):
        if dirpath.count(os.sep) - base_depth >= max_depth:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames
                       if d not in ("__pycache__", ".git", "node_modules", "venv", ".venv")]
        for fn in filenames:
            if fn.lower() == basename.lower():
                hits.append(os.path.join(dirpath, fn))
    return hits


def find_reference_file(user_text: str, search_dirs: List[str]) -> Optional[dict]:
    """If the message names a real file on disk, return
    {"filename","path","content","lines"}; otherwise None.

    An explicit full path wins. A bare filename is searched for in
    `search_dirs` and the most recently modified match is used.
    """
    candidates: List[str] = []
    for m in _PATH_RE.finditer(user_text or ""):
        p = m.group(0).rstrip(".,;:)")
        if os.path.isfile(p):
            candidates.append(p)
    if not candidates:
        names = []
        for m in _NAME_RE.finditer(user_text or ""):
            nm = m.group(1).strip()
            # keep only the last whitespace-free token (the filename itself)
            nm = nm.split()[-1] if nm.split() else nm
            if nm.lower().endswith(CODE_EXTS) and nm not in names:
                names.append(nm)
        for nm in names:
            for d in search_dirs:
                candidates.extend(_walk_for(nm, d))
            if candidates:
                break
    if not candidates:
        return None
    best = max(candidates, key=lambda p: os.path.getmtime(p))
    if not best.lower().endswith(CODE_EXTS):
        return None
    try:
        with open(best, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except OSError:
        return None
    return {"filename": os.path.basename(best), "path": best,
            "content": content, "lines": len(content.splitlines())}


# --------------------------------------------------------------------------
# 5. What the model is told
# --------------------------------------------------------------------------

def outline(content: str, limit: int = 400) -> str:
    out = []
    for i, line in enumerate(content.splitlines(), 1):
        s = line.lstrip()
        if s.startswith(("def ", "class ", "async def ")):
            out.append(f"{i:>6}: {line.rstrip()}")
            if len(out) >= limit:
                out.append("   ... (outline truncated)")
                break
    return "\n".join(out) or "(no def/class lines found)"


SR_INSTRUCTIONS = (
    "Do NOT retype or restate the file. Reply with ONLY SEARCH/REPLACE blocks, "
    "exactly in this format:\n"
    "<<<<<<< SEARCH\n(exact existing lines, copied verbatim from the file)\n"
    "=======\n(the replacement lines)\n>>>>>>> REPLACE\n"
    "All three marker lines are required in every block. The SEARCH text must "
    "match the file character-for-character including indentation and be "
    "unique in the file. A pure INSERTION uses the unchanged anchor line(s) as "
    "SEARCH and the same anchor line(s) plus the new lines as REPLACE. Use "
    "several blocks for several changes. Never describe the change in prose "
    "instead of a block, and never delete existing functions or classes unless "
    "the user asked for that. FIRST check whether the requested change is "
    "already present in the file; if it is, reply with exactly one line "
    "'NO CHANGE NEEDED - <where it already is>' and nothing else (no code, no "
    "blocks, no plan). The program applies your blocks to the real file, "
    "checks it still compiles, and saves the complete result - you never need "
    "to reproduce unchanged code.")


def build_context_messages(ref: dict) -> List[dict]:
    """The two invisible history messages that ground the next reply in the
    REAL file. Returns [] if there is nothing sensible to say."""
    name, content = ref["filename"], ref["content"]
    n = ref.get("lines") or len(content.splitlines())
    if len(content) > MAX_FULL_CHARS:
        return [
            {"role": "user", "content":
                f"[Reference file: {name}, {n} lines - TOO LARGE to load whole "
                f"({len(content):,} chars). Outline of its definitions follows. "
                f"You do NOT have the file's text. Do not guess or invent code "
                f"for it: ask the user which function/class to change and to "
                f"paste that part, then answer with SEARCH/REPLACE blocks.\n"
                f"{SR_INSTRUCTIONS}]\n{outline(content)}"},
            {"role": "assistant", "content":
                f"I found {name} ({n} lines) but it is too large to load in "
                f"full; I only have its outline. I'll ask for the exact part to "
                f"change rather than guess."},
        ]
    return [
        {"role": "user", "content":
            f"[Reference file: {name}, {n} lines - this is the exact, real, "
            f"current content read from disk. {SR_INSTRUCTIONS}]\n"
            f"```python\n{content}\n```"},
        {"role": "assistant", "content":
            f"Loaded {name} ({n} lines) from disk. I'll make any change as "
            f"SEARCH/REPLACE blocks against this exact text and never retype "
            f"the file."},
    ]


# --------------------------------------------------------------------------
# 6. Reasoning-model support (<think> ... </think>)
# --------------------------------------------------------------------------
# Reasoning models (Qwen3-Thinking, DeepSeek-R1, QwQ ...) write their working
# out before the answer. Left alone, that working-out floods the chat, gets
# saved into history (eating context) and any code inside it is mistaken for
# the real file. ThinkFilter removes it from the stream.
#
# Qwen3-4B-Thinking-2507's chat template ends the prompt with an OPEN <think>
# tag, so its output contains only a closing </think>. Models whose name says
# "thinking" are therefore assumed to start INSIDE a think block; all other
# reasoning-capable models start in answer mode and enter think mode only if
# they open with <think>.

_REASONING_NAME_RE = re.compile(r"thinking|qwen3|deepseek-r1|qwq|reasoner", re.I)
_ALWAYS_THINKS_RE = re.compile(r"thinking|deepseek-r1|qwq|reasoner", re.I)
_OPEN, _CLOSE = "<think>", "</think>"


class ThinkFilter:
    """Streaming filter: feed() tokens in, get answer-only text out."""

    def __init__(self, assume_open: bool = False):
        self.in_think = bool(assume_open)
        self.thought = ""          # everything that was hidden (for debugging)
        self._buf = ""             # unemitted tail (may hold a partial tag)
        self._seen_any = False

    @classmethod
    def for_model(cls, name: str) -> Optional["ThinkFilter"]:
        if not name or not _REASONING_NAME_RE.search(name):
            return None
        return cls(assume_open=bool(_ALWAYS_THINKS_RE.search(name)))

    def feed(self, token: str) -> str:
        self._buf += token
        out = []
        while True:
            if self.in_think:
                i = self._buf.find(_CLOSE)
                if i >= 0:
                    self.thought += self._buf[:i]
                    self._buf = self._buf[i + len(_CLOSE):].lstrip("\n")
                    self.in_think = False
                    continue
                # keep a possible partial "</think>" at the end; hide the rest
                keep = self._partial_tail(self._buf, _CLOSE)
                self.thought += self._buf[:len(self._buf) - keep]
                self._buf = self._buf[len(self._buf) - keep:]
                # a stray opening tag at the very start of a think block
                if self.thought.startswith(_OPEN):
                    self.thought = self.thought[len(_OPEN):]
                break
            i = self._buf.find(_OPEN)
            if i >= 0:
                out.append(self._buf[:i])
                self._buf = self._buf[i + len(_OPEN):]
                self.in_think = True
                continue
            keep = self._partial_tail(self._buf, _OPEN)
            out.append(self._buf[:len(self._buf) - keep])
            self._buf = self._buf[len(self._buf) - keep:]
            break
        text = "".join(out)
        if not self._seen_any:
            text = text.lstrip()              # no leading blank lines
            if text:
                self._seen_any = True
        return text

    def finish(self) -> str:
        """End of stream. If the model never closed its think block it never
        produced a separate answer - hand back what it wrote rather than
        showing the user nothing."""
        rest, self._buf = self._buf, ""
        if self.in_think:
            text = (self.thought + rest).strip()
            if text.startswith(_OPEN):
                text = text[len(_OPEN):].lstrip()
            self.in_think = False
            return text
        return rest

    @staticmethod
    def _partial_tail(buf: str, tag: str) -> int:
        """Length of the longest suffix of buf that is a proper prefix of tag."""
        for n in range(min(len(tag) - 1, len(buf)), 0, -1):
            if tag.startswith(buf[-n:]):
                return n
        return 0


def stream_options(base: dict, model_name: str) -> dict:
    """Request options for `model_name`. Reasoning models get the sampling
    Qwen publishes for them and room to think: ARIA's normal 4096-token cap
    and 1.3 repeat penalty would cut the answer off / damage the reasoning."""
    if model_name and _ALWAYS_THINKS_RE.search(model_name):
        o = dict(base)
        o.update({"temperature": 0.6, "top_p": 0.95, "top_k": 20,
                  "repeat_penalty": 1.05, "num_predict": 12288})
        return o
    return base
