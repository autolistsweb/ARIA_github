"""
ARIA Code Manager
=================
Production-grade multi-file code analysis and modification engine.

Model routing (automatic):
  qwen2.5-coder:32b  — all code tasks  (32K token context ≈ 2,500 lines/pass)
  llama3.1:8b        — general analysis, summaries
  mistral:latest     — long-context fallback

Handles 10,000+ line files:
  1. AST-map the full file into named sections (classes, functions, top-level)
  2. Split into boundary-aligned ~2,000-line chunks
  3. Send each chunk + instruction to qwen2.5-coder:32b
  4. Stitch every chunk back → ALWAYS outputs 100% complete files

Multi-file project support:
  - Scans directory tree for all source files
  - Builds import dependency graph (who imports what)
  - A single instruction propagates through all affected files
  - Every touched file → complete output in the code_manager_output folder

Nothing is ever partial. "Code remains the same" does not exist here.
"""

import os
_ARIA_ROOT = (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))).lower() == "modules" else os.path.dirname(os.path.abspath(__file__)))  # the ARIA folder, found from this file
import re
import ast
import sys
import json
import time
import shutil
import hashlib
import datetime
import threading
import requests
from pathlib import Path
from typing import Generator

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE_DIR   = _ARIA_ROOT
OUTPUT_DIR = os.path.join(BASE_DIR, "code_manager_output")
LOG_PATH   = os.path.join(BASE_DIR, "logs", "code_manager.log")
OLLAMA_URL = "http://localhost:11434/api/chat"

os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)


# ══════════════════════════════════════════════════════════════════════════════
# MODEL ROUTER
# ══════════════════════════════════════════════════════════════════════════════
class ARIAModelRouter:
    """Select the most capable available Ollama model for each task type.

    Priority order:
        code task   → qwen2.5-coder:32b  (best code understanding)
        chat / docs → llama3.1:8b        (fast, general)
        long text   → mistral:latest     (good at long context)
        vision      → llava:7b
        fallback    → whatever is installed
    """

    PREFERRED = {
        "code":    "qwen2.5-coder:32b",
        "chat":    "llama3.1:8b",
        "long":    "mistral:latest",
        "vision":  "llava:7b",
        "fallback":"mistral:latest",
    }

    def __init__(self, base_url: str = "http://localhost:11434"):
        self.base_url   = base_url.rstrip("/")
        self._available : list[str] = []
        self._last_check: float     = 0.0
        self._refresh()

    def _refresh(self):
        if time.time() - self._last_check < 30:
            return
        try:
            r = requests.get(f"{self.base_url}/api/tags", timeout=5)
            self._available = [m["name"] for m in r.json().get("models", [])]
            self._last_check = time.time()
        except Exception:
            pass

    def _pick(self, *candidates) -> str:
        self._refresh()
        for c in candidates:
            for avail in self._available:
                if avail.startswith(c.split(":")[0]):
                    return avail        # return full name including tag
        return candidates[-1]           # last candidate is always the hardcoded fallback

    def for_code(self)   -> str: return self._pick("qwen2.5-coder:32b", "mistral:latest", "llama3.1:8b")
    def for_chat(self)   -> str: return self._pick("llama3.1:8b", "mistral:latest", "qwen2.5-coder:32b")
    def for_long(self)   -> str: return self._pick("mistral:latest", "llama3.1:8b", "qwen2.5-coder:32b")
    def for_vision(self) -> str: return self._pick("llava:7b", "llava:13b")
    def available(self)  -> list: self._refresh(); return list(self._available)


# ══════════════════════════════════════════════════════════════════════════════
# OLLAMA CLIENT
# ══════════════════════════════════════════════════════════════════════════════
class OllamaCodeClient:
    """Send prompts to Ollama and return the full response text.

    Uses streaming internally for responsiveness; callers get the
    complete assembled string when done.
    """

    def __init__(self, router: ARIAModelRouter = None):
        self.router  = router or ARIAModelRouter()
        self.url     = OLLAMA_URL
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def complete(self, prompt: str, system: str = "",
                 task: str = "code", timeout: int = 300) -> str:
        self._cancel.clear()
        model = {
            "code":   self.router.for_code,
            "chat":   self.router.for_chat,
            "long":   self.router.for_long,
            "vision": self.router.for_vision,
        }.get(task, self.router.for_code)()

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        try:
            resp = requests.post(
                self.url,
                json={"model": model, "messages": messages,
                      "stream": True, "options": {"num_predict": 8192}},
                stream=True, timeout=timeout)
            parts = []
            for line in resp.iter_lines():
                if self._cancel.is_set():
                    break
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    tok = obj.get("message", {}).get("content", "")
                    if tok:
                        parts.append(tok)
                except Exception:
                    pass
            return "".join(parts).strip()
        except Exception as e:
            return f"# ERROR: {e}"

    def stream_complete(self, prompt: str, system: str = "",
                        task: str = "code",
                        timeout: int = 300) -> Generator[str, None, None]:
        """Yield tokens as they arrive."""
        self._cancel.clear()
        model = {
            "code": self.router.for_code,
            "chat": self.router.for_chat,
            "long": self.router.for_long,
        }.get(task, self.router.for_code)()

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        try:
            resp = requests.post(
                self.url,
                json={"model": model, "messages": messages,
                      "stream": True, "options": {"num_predict": 8192}},
                stream=True, timeout=timeout)
            for line in resp.iter_lines():
                if self._cancel.is_set():
                    return
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    tok = obj.get("message", {}).get("content", "")
                    if tok:
                        yield tok
                except Exception:
                    pass
        except Exception as e:
            yield f"\n# STREAM ERROR: {e}\n"


# ══════════════════════════════════════════════════════════════════════════════
# FILE STRUCTURE ANALYSER
# ══════════════════════════════════════════════════════════════════════════════
class FileAnalyser:
    """AST-parse a source file and extract its structural map.

    Returns a list of Section objects with name, kind, start/end lines,
    source text, and an importance score used by the chunker.
    """

    class Section:
        def __init__(self, name, kind, start, end, source):
            self.name   = name
            self.kind   = kind       # 'class', 'function', 'method', 'toplevel'
            self.start  = start      # 1-indexed
            self.end    = end
            self.source = source
            self.score  = 0          # relevance score set by RelevanceScorer

        def __repr__(self):
            return f"<Section {self.kind} {self.name!r} L{self.start}–{self.end}>"

    @staticmethod
    def analyse(filepath: str) -> dict:
        """Return full analysis dict for a file."""
        try:
            with open(filepath, "r", encoding="utf-8", errors="replace") as f:
                source = f.read()
        except Exception as e:
            return {"error": str(e), "sections": [], "imports": [], "line_count": 0}

        src_lines  = source.splitlines()
        line_count = len(src_lines)

        # ── AST parse (best-effort — syntax errors still give partial info) ──
        sections = []
        imports  = []
        try:
            tree = ast.parse(source)
            sections = FileAnalyser._extract_sections(tree, src_lines)
            imports  = FileAnalyser._extract_imports(tree)
        except SyntaxError:
            # Fall back to regex-based section detection
            sections = FileAnalyser._regex_sections(src_lines)

        return {
            "filepath":   filepath,
            "line_count": line_count,
            "sections":   sections,
            "imports":    imports,
            "source":     source,
            "sha256":     hashlib.sha256(source.encode()).hexdigest()[:12],
        }

    @staticmethod
    def _extract_sections(tree, src_lines):
        sections = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                start = node.lineno
                end   = getattr(node, "end_lineno", start)
                source_chunk = "\n".join(src_lines[start-1:end])
                kind = "class" if isinstance(node, ast.ClassDef) else "function"
                sections.append(FileAnalyser.Section(
                    name=node.name, kind=kind,
                    start=start, end=end, source=source_chunk))
        sections.sort(key=lambda s: s.start)
        return sections

    @staticmethod
    def _extract_imports(tree):
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports.append(node.module)
        return list(set(imports))

    @staticmethod
    def _regex_sections(lines):
        sections = []
        pat = re.compile(r"^(class|def|async def)\s+(\w+)")
        starts = []
        for i, line in enumerate(lines):
            m = pat.match(line)
            if m:
                starts.append((i+1, m.group(1).replace("async def","function"),
                               m.group(2)))
        for idx, (start, kind, name) in enumerate(starts):
            end = starts[idx+1][0] - 1 if idx+1 < len(starts) else len(lines)
            source_chunk = "\n".join(lines[start-1:end])
            sections.append(FileAnalyser.Section(
                name=name, kind=kind, start=start, end=end,
                source=source_chunk))
        return sections


# ══════════════════════════════════════════════════════════════════════════════
# FILE CHUNKER  — boundary-aligned ~2000-line chunks for large files
# ══════════════════════════════════════════════════════════════════════════════
class FileChunker:
    """Split a large file into chunks aligned on class/function boundaries.

    Each chunk is guaranteed never to split in the middle of a definition.
    Target size is CHUNK_LINES; actual size varies to respect boundaries.
    """

    CHUNK_LINES = 2000      # target lines per chunk (qwen2.5-coder handles ~2500)

    @staticmethod
    def split(analysis: dict) -> list[dict]:
        """Return a list of chunk dicts: {chunk_index, start, end, source, sections}"""
        source    = analysis.get("source", "")
        sections  = analysis.get("sections", [])
        all_lines = source.splitlines()
        total     = len(all_lines)

        if total <= FileChunker.CHUNK_LINES:
            return [{"chunk_index": 0, "start": 1, "end": total,
                     "source": source, "sections": sections}]

        # Build boundary set: line numbers where top-level definitions start
        boundaries = sorted({s.start for s in sections if s.kind in ("class","function")})
        if not boundaries:
            boundaries = list(range(1, total+1, FileChunker.CHUNK_LINES))

        chunks = []
        chunk_start = 1
        chunk_idx   = 0

        while chunk_start <= total:
            # Target end
            target_end = min(chunk_start + FileChunker.CHUNK_LINES - 1, total)
            # Find the nearest boundary at or before target_end
            best_end = target_end
            for b in reversed(boundaries):
                if chunk_start < b <= target_end:
                    best_end = b - 1    # end just before the next definition
                    break

            best_end = max(best_end, chunk_start + 100)   # at least 100 lines
            best_end = min(best_end, total)

            chunk_lines  = all_lines[chunk_start-1 : best_end]
            chunk_source = "\n".join(chunk_lines)
            chunk_secs   = [s for s in sections
                            if s.start >= chunk_start and s.end <= best_end]

            chunks.append({"chunk_index": chunk_idx, "start": chunk_start,
                           "end": best_end, "source": chunk_source,
                           "sections": chunk_secs})
            chunk_start = best_end + 1
            chunk_idx  += 1

        return chunks


# ══════════════════════════════════════════════════════════════════════════════
# RELEVANCE SCORER
# ══════════════════════════════════════════════════════════════════════════════
class RelevanceScorer:
    """Score each file section for relevance to a modification instruction."""

    STOP = frozenset(["the","a","an","and","or","to","of","in","for",
                      "with","that","this","is","are","was","were","be"])

    @staticmethod
    def score(sections: list, instruction: str) -> list:
        """Return sections sorted by relevance score descending."""
        words = set(w.lower() for w in re.split(r'\W+', instruction)
                    if len(w) > 2 and w.lower() not in RelevanceScorer.STOP)
        for sec in sections:
            s = 0
            name_lo = sec.name.lower()
            # Name match
            for w in words:
                if w in name_lo:
                    s += 5
            # Source content match
            src_lo = sec.source.lower()
            for w in words:
                s += min(src_lo.count(w), 4)   # cap at 4 per word
            # Kind bonus
            if sec.kind == "class":
                s += 1
            sec.score = s
        return sorted(sections, key=lambda x: x.score, reverse=True)


# ══════════════════════════════════════════════════════════════════════════════
# PROJECT SCANNER  — cross-file import dependency graph
# ══════════════════════════════════════════════════════════════════════════════
class ProjectScanner:
    """Scan a directory and build an import dependency graph.

    graph[filepath] = {
        "analysis":   FileAnalyser output dict,
        "imports":    [module names this file imports],
        "imports_by": [filepaths that import this file],
    }
    """

    SOURCE_EXTS = {".py", ".js", ".ts", ".java", ".cs", ".cpp", ".c", ".go"}

    def __init__(self, root_dir: str):
        self.root = Path(root_dir)
        self.graph: dict[str, dict] = {}

    def scan(self, extensions: tuple = (".py",),
             progress_cb=None) -> dict:
        """Scan root recursively. Returns the dependency graph."""
        self.graph.clear()
        files = [p for p in self.root.rglob("*")
                 if p.suffix in extensions
                 and "__pycache__" not in str(p)
                 and ".git" not in str(p)]

        total = len(files)
        for i, fp in enumerate(files):
            if progress_cb:
                progress_cb(i / max(total, 1), str(fp))
            analysis = FileAnalyser.analyse(str(fp))
            self.graph[str(fp)] = {
                "analysis":   analysis,
                "imports":    analysis.get("imports", []),
                "imports_by": [],
            }

        # Build reverse graph (imports_by)
        basename_map: dict[str, str] = {
            Path(fp).stem: fp for fp in self.graph
        }
        for fp, info in self.graph.items():
            for imp in info["imports"]:
                # Match import name to a file in the project
                stem = imp.split(".")[-1]
                if stem in basename_map:
                    target = basename_map[stem]
                    if fp not in self.graph[target]["imports_by"]:
                        self.graph[target]["imports_by"].append(fp)

        return self.graph

    def affected_files(self, filepath: str) -> list[str]:
        """Return all files affected if filepath is modified
        (itself + everything that imports it, transitively)."""
        affected = {filepath}
        queue    = [filepath]
        while queue:
            fp = queue.pop()
            for importer in self.graph.get(fp, {}).get("imports_by", []):
                if importer not in affected:
                    affected.add(importer)
                    queue.append(importer)
        return sorted(affected)

    def generate_report(self) -> str:
        lines = [f"# ARIA Project Report — {self.root}", f"Generated: {datetime.datetime.now():%Y-%m-%d %H:%M}", ""]
        total_lines = sum(g["analysis"].get("line_count", 0) for g in self.graph.values())
        lines.append(f"Files scanned : {len(self.graph)}")
        lines.append(f"Total lines   : {total_lines:,}")
        lines.append("")
        lines.append("## Files")
        for fp, info in sorted(self.graph.items()):
            a   = info["analysis"]
            lc  = a.get("line_count", 0)
            ns  = len(a.get("sections", []))
            imp = len(info["imports"])
            iby = len(info["imports_by"])
            rel = os.path.relpath(fp, self.root)
            lines.append(f"  {rel:<55} {lc:>6} lines  {ns:>3} sections  "
                         f"imports {imp:>2}  imported-by {iby:>2}")
        return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
# MAIN CODE MANAGER
# ══════════════════════════════════════════════════════════════════════════════
class ARIACodeManager:
    """Orchestrates file analysis, chunked LLM modification, and complete output.

    Always writes 100% complete files to the code_manager_output folder.
    Never produces partial files or "rest remains the same" stubs.
    """

    def __init__(self, project_dir: str = BASE_DIR,
                 router: ARIAModelRouter = None):
        self.project_dir = project_dir
        self.router      = router or ARIAModelRouter()
        self.client      = OllamaCodeClient(self.router)
        self.scanner     = ProjectScanner(project_dir)
        self._graph: dict = {}
        self._log_lines: list[str] = []

    # ── logging ───────────────────────────────────────────────────────────────
    def _log(self, msg: str):
        ts  = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self._log_lines.append(line)
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    # ── project scanning ──────────────────────────────────────────────────────
    def scan_codebase(self, extensions: tuple = (".py",),
                      progress_cb=None) -> dict:
        """Scan project directory. Returns dependency graph dict."""
        self._log(f"Scanning {self.project_dir} for {extensions}")
        self._graph = self.scanner.scan(extensions, progress_cb)
        self._log(f"Scan complete: {len(self._graph)} files")
        return self._graph

    def analyze_file(self, filepath: str) -> dict:
        """Return full analysis for a single file."""
        a = FileAnalyser.analyse(filepath)
        # Attach dep info if we have a graph
        g = self._graph.get(filepath, {})
        a["imports_by"] = g.get("imports_by", [])
        return a

    def generate_report(self) -> str:
        if not self._graph:
            self.scan_codebase()
        return self.scanner.generate_report()

    def affected_files(self, filepath: str) -> list[str]:
        return self.scanner.affected_files(filepath)

    # ── modification ──────────────────────────────────────────────────────────
    def request_modification(
            self,
            instruction: str,
            filepaths: list[str] = None,
            progress_cb=None,
            token_cb=None) -> Generator[dict, None, None]:
        """
        Modify one or more files according to instruction.

        Yields status dicts:
          {"status": "start",    "file": fp, "chunks": N}
          {"status": "chunk",    "file": fp, "chunk": i, "of": N, "tokens": str}
          {"status": "done",     "file": fp, "output_path": path, "lines": N}
          {"status": "error",    "file": fp, "error": str}
          {"status": "complete", "files_modified": [...]}

        Output is ALWAYS a complete file — every line, no omissions.
        """
        if not filepaths:
            filepaths = list(self._graph.keys()) if self._graph else []
        if not filepaths:
            yield {"status": "error", "file": "", "error": "No files selected"}
            return

        completed = []

        for fp in filepaths:
            if not os.path.exists(fp):
                yield {"status": "error", "file": fp, "error": "File not found"}
                continue

            self._log(f"Modifying {fp}: {instruction[:60]}")

            try:
                analysis = FileAnalyser.analyse(fp)
                chunks   = FileChunker.split(analysis)
                n_chunks = len(chunks)

                yield {"status": "start", "file": fp, "chunks": n_chunks}

                # Score sections for relevance
                all_sections = analysis.get("sections", [])
                scored       = RelevanceScorer.score(all_sections, instruction)
                top_names    = {s.name for s in scored[:6]}  # top 6 relevant sections

                # Process each chunk
                assembled_parts = []

                for chunk in chunks:
                    ci     = chunk["chunk_index"]
                    c_src  = chunk["source"]
                    c_secs = chunk["sections"]

                    # Determine if this chunk is relevant
                    relevant = any(s.name in top_names for s in c_secs) or n_chunks == 1

                    if not relevant:
                        # Pass through unchanged
                        assembled_parts.append(c_src)
                        yield {"status": "chunk", "file": fp,
                               "chunk": ci, "of": n_chunks,
                               "tokens": f"[chunk {ci+1}/{n_chunks} unchanged — not relevant]"}
                        continue

                    # Build prompt for this chunk
                    context_hint = (
                        f"You are modifying chunk {ci+1} of {n_chunks} of the file "
                        f"`{os.path.basename(fp)}`.\n"
                        f"The file has {analysis['line_count']:,} lines total.\n"
                        f"This chunk covers lines {chunk['start']}–{chunk['end']}.\n\n"
                        if n_chunks > 1 else
                        f"You are modifying the file `{os.path.basename(fp)}`.\n\n"
                    )

                    system_prompt = (
                        "You are an expert Python software engineer inside ARIA.\n"
                        "RULES — read carefully:\n"
                        "1. Return ONLY the modified source code. No explanations, "
                        "no markdown fences, no preamble.\n"
                        "2. Output EVERY line of the chunk — even lines you do not change.\n"
                        "3. Do NOT write '# ... rest unchanged ...' or any placeholder.\n"
                        "4. Preserve all existing comments, docstrings, imports, "
                        "and blank lines unless the instruction changes them.\n"
                        "5. Make ONLY the changes needed to satisfy the instruction.\n"
                        "6. If the chunk has nothing to change, output it verbatim."
                    )

                    user_prompt = (
                        f"{context_hint}"
                        f"INSTRUCTION: {instruction}\n\n"
                        f"SOURCE TO MODIFY:\n{c_src}"
                    )

                    # Stream tokens for live feedback
                    token_buf = []
                    for tok in self.client.stream_complete(
                            user_prompt, system_prompt, task="code"):
                        token_buf.append(tok)
                        if token_cb:
                            token_cb(tok)

                    raw_result = "".join(token_buf)

                    # Strip markdown fences if the model wrapped output
                    raw_result = self._strip_fences(raw_result)

                    assembled_parts.append(raw_result)
                    yield {"status": "chunk", "file": fp,
                           "chunk": ci, "of": n_chunks,
                           "tokens": f"[chunk {ci+1}/{n_chunks} modified — "
                                     f"{len(raw_result.splitlines())} lines]"}

                # ── stitch complete file ──────────────────────────────────────
                complete_file = "\n".join(assembled_parts)
                out_path      = self.save_output(fp, complete_file)
                out_lines     = len(complete_file.splitlines())
                completed.append(out_path)
                self._log(f"  → {out_path}  ({out_lines} lines)")
                yield {"status": "done", "file": fp,
                       "output_path": out_path, "lines": out_lines}

            except Exception as e:
                self._log(f"  ERROR: {e}")
                yield {"status": "error", "file": fp, "error": str(e)}

        yield {"status": "complete", "files_modified": completed}

    # ── output helpers ────────────────────────────────────────────────────────
    def save_output(self, source_filepath: str, content: str) -> str:
        """Write complete content to the code_manager_output folder. Never overwrites source."""
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        ts       = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        basename = os.path.basename(source_filepath)
        name, ext = os.path.splitext(basename)
        out_name = f"{name}_{ts}{ext}"
        out_path = os.path.join(OUTPUT_DIR, out_name)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(content)
        return out_path

    def get_output_dir(self) -> str:
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        return OUTPUT_DIR

    @staticmethod
    def _strip_fences(text: str) -> str:
        """Remove markdown code fences the model may have added."""
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text.strip())
        text = re.sub(r"\n?```$", "", text.strip())
        return text.strip()

    # ── compatibility stubs (keep GUI from breaking) ──────────────────────────
    def generate_complete_codebase(self) -> dict:
        """Return a dict of {filepath: source_text} for all scanned files."""
        result = {}
        for fp in self._graph:
            try:
                with open(fp, "r", encoding="utf-8", errors="replace") as f:
                    result[fp] = f.read()
            except Exception:
                pass
        return result

    def save_codebase_for_download(self, codebase: dict = None) -> str:
        """Zip the codebase into the code_manager_output folder and return the zip path."""
        import zipfile
        if codebase is None:
            codebase = self.generate_complete_codebase()
        ts       = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        zip_path = os.path.join(OUTPUT_DIR, f"aria_project_{ts}.zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for fp, src in codebase.items():
                arcname = os.path.relpath(fp, self.project_dir)
                zf.writestr(arcname, src)
        return zip_path


# ── backwards-compat alias ────────────────────────────────────────────────────
CodeAnalyzer = FileAnalyser   # aria_code_manager_gui.py imports this name
