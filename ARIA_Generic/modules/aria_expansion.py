"""
ARIA Self-Expansion Engine
==========================
When ARIA can't do something she:
  1. Checks her local skills folder (the ARIA folder\\skills\\*.md) for matching instructions.
  2. If no skill found, offers to search the web (uses the existing Research engine).
  3. If user permits neither, proposes writing a new capability module.

All self-modifications require explicit permission from the user.
All changes are logged, sandboxed, tested, and only integrated on approval.

Skill file format (same as Claude's own SKILL.md format):
  ---
  name: skill_name
  description: "Plain-English description, includes trigger phrases."
  license: optional
  ---

  # Full skill documentation in markdown…

Skills live in the ARIA folder\\skills\\  — drop any .md file there and ARIA picks it up.
"""

import os
import re
import datetime
import subprocess
import shutil
import importlib
import sys

# ── paths ─────────────────────────────────────────────────────────────────────
_BASE = os.path.dirname(os.path.abspath(__file__))
MODULES_DIR   = os.path.join(_BASE, "modules")
STAGING_DIR   = os.path.join(_BASE, "sandbox", "staging")
EXPANSION_LOG = os.path.join(_BASE, "logs", "self_expansion.log")
SKILLS_DIR    = os.path.join(_BASE, "skills")          # folder of *.md skill files


# ════════════════════════════════════════════════════════════════════════════
#  SKILL LIBRARY
# ════════════════════════════════════════════════════════════════════════════
class SkillLibrary:
    """Read and search ARIA's local skill documentation folder.

    Each skill is a markdown file with a YAML frontmatter block:

        ---
        name: docx
        description: "Use this skill whenever the user wants to create or
                      edit Word documents (.docx). Triggers: word doc,
                      docx, report, letter."
        ---

        # Full skill body...

    ARIA checks this folder automatically whenever she detects a
    capability gap. Skills are cached in memory; the cache is
    invalidated when any file's mtime changes.
    """

    def __init__(self, skills_dir: str = None):
        self.skills_dir = skills_dir or SKILLS_DIR
        self._cache: dict[str, dict] = {}   # filename → parsed skill
        self._mtimes: dict[str, float] = {}

    # ── public API ────────────────────────────────────────────────────────
    def exists(self) -> bool:
        return os.path.isdir(self.skills_dir)

    def skill_count(self) -> int:
        return len(self._all_skill_files())

    def all_names(self) -> list[str]:
        self._refresh()
        return [s["name"] for s in self._cache.values()]

    def find_skill(self, request: str) -> dict | None:
        """Return the best-matching skill dict or None.

        Returned dict keys:
            name         – skill name
            description  – YAML description field
            body         – full markdown body (usage instructions)
            score        – match confidence (higher = better)
            filepath     – path to the .md file
        """
        self._refresh()
        if not self._cache:
            return None

        req_lo = request.lower()
        req_words = set(w for w in re.split(r'\W+', req_lo) if len(w) >= 4)

        best, best_score = None, 0
        for skill in self._cache.values():
            score = self._score(skill, req_lo, req_words)
            if score > best_score:
                best_score = score
                best = skill

        # Require a minimum confidence — avoids spurious matches
        if best_score >= 3:
            return {**best, "score": best_score}
        return None

    def get_skill_by_name(self, name: str) -> dict | None:
        self._refresh()
        lo = name.lower().strip()
        for skill in self._cache.values():
            if skill["name"].lower() == lo:
                return skill
        return None

    def save_new_skill(self, name: str, description: str, body: str) -> str:
        """Write a new skill .md file to the skills folder.
        Returns the path of the saved file.
        """
        os.makedirs(self.skills_dir, exist_ok=True)
        filename = re.sub(r'[^a-z0-9_]', '_', name.lower()) + ".md"
        path = os.path.join(self.skills_dir, filename)
        content = (
            f"---\n"
            f"name: {name}\n"
            f"description: \"{description}\"\n"
            f"---\n\n"
            f"{body}\n"
        )
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        # Invalidate cache for this file
        self._mtimes.pop(path, None)
        self._cache.pop(path, None)
        return path

    # ── internal ─────────────────────────────────────────────────────────
    def _all_skill_files(self) -> list[str]:
        if not os.path.isdir(self.skills_dir):
            return []
        return [
            os.path.join(self.skills_dir, f)
            for f in os.listdir(self.skills_dir)
            if f.endswith(".md")
        ]

    def _refresh(self):
        """Reload any .md file whose mtime has changed."""
        for path in self._all_skill_files():
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            if self._mtimes.get(path) != mtime:
                parsed = self._parse_file(path)
                if parsed:
                    self._cache[path] = parsed
                    self._mtimes[path] = mtime

    def _parse_file(self, path: str) -> dict | None:
        """Parse a skill .md file → dict with name/description/body/triggers."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = f.read()
        except Exception:
            return None

        name = os.path.splitext(os.path.basename(path))[0]
        description = ""
        body = raw

        # ── YAML frontmatter (between --- markers) ────────────────────────
        fm_match = re.match(r'^---\s*\n(.*?)\n---\s*\n(.*)', raw, re.DOTALL)
        if fm_match:
            fm_text = fm_match.group(1)
            body    = fm_match.group(2).strip()

            # name: value
            nm = re.search(r'^name:\s*(.+)$', fm_text, re.MULTILINE)
            if nm:
                name = nm.group(1).strip().strip('"\'')

            # description: "value" or description: value
            dm = re.search(r'^description:\s*(.+?)(?=\n\w|\Z)', fm_text,
                           re.MULTILINE | re.DOTALL)
            if dm:
                description = dm.group(1).strip().strip('"').strip("'")

        # ── extract trigger keywords ──────────────────────────────────────
        triggers = self._extract_triggers(name, description)

        return {
            "name":        name,
            "description": description,
            "body":        body,
            "triggers":    triggers,
            "filepath":    path,
        }

    def _extract_triggers(self, name: str, description: str) -> list[str]:
        """Pull trigger keywords from name and the explicit Triggers section only.

        Does NOT pull all description words — that produces false positives
        on common words like 'from', 'this', 'with'.
        """
        triggers = set()

        # Skill name words
        for word in re.split(r'[\s_\-]+', name.lower()):
            if len(word) > 2:
                triggers.add(word)

        # Explicit trigger section: "Triggers include: x, y" or "Triggers: x, y"
        trig_block = re.search(
            r'[Tt]riggers?\s*(?:include\s*)?:\s*(.+?)(?:\.\s|\Z)',
            description, re.DOTALL)
        if trig_block:
            chunk = trig_block.group(1)
            for phrase in re.split(r'[,;]|\bor\b', chunk):
                phrase = re.sub(r"['\".]", "", phrase).strip().lower()
                phrase = re.sub(
                    r'^(any mention of|requests? to|request)\s+', '',
                    phrase).strip()
                if phrase and 2 < len(phrase) < 50:
                    triggers.add(phrase)

        # Quoted / backtick terms in the description
        for quoted in re.findall(r"['`]([^'`]{2,30})['`]", description):
            triggers.add(quoted.lower().strip())

        # Remove noise words
        _noise = {"the", "this", "that", "with", "from", "when", "also",
                  "into", "like", "read", "edit", "find", "page", "file",
                  "files", "use", "skill", "user", "will", "have",
                  "any", "not", "for", "and", "are"}
        triggers -= _noise
        return list(triggers)

    def _score(self, skill: dict, req_lo: str, req_words: set) -> int:
        score = 0
        name_lo = skill["name"].lower()

        # Direct name substring in request
        if name_lo in req_lo:
            score += 6
        else:
            for word in re.split(r'[\s_\-]+', name_lo):
                if len(word) > 3 and word in req_lo:
                    score += 2

        # Trigger matches — phrases score higher than single words
        for trigger in skill.get("triggers", []):
            if not trigger or len(trigger) < 3:
                continue
            if trigger in req_lo:
                score += 5 if ' ' in trigger else 2

        # Overlap of long words (> 4 chars) to avoid common-word noise
        desc_words = set(
            w for w in re.split(r'\W+', skill["description"].lower())
            if len(w) >= 4
        )
        overlap = len(req_words & desc_words)
        score += min(overlap, 3)

        return score



# ════════════════════════════════════════════════════════════════════════════
#  KNOWN CAPABILITY MAP  (unchanged from original)
# ════════════════════════════════════════════════════════════════════════════
CAPABILITY_MAP = {
    "send_email":     ("Email sending capability",            "smtplib"),
    "whatsapp":       ("WhatsApp messaging",                  "selenium"),
    "twitter":        ("Twitter/X posting",                   "tweepy"),
    "excel_charts":   ("Excel chart generation",              "openpyxl"),
    "ocr":            ("OCR text extraction from images",     "pytesseract"),
    "speech_to_text": ("Offline speech recognition",          "faster_whisper"),
    "database":       ("Local database management",           "sqlite3"),
    "web_server":     ("Local web server hosting",            "flask"),
    "qr_code":        ("QR code generation",                  "qrcode"),
    "compress_files": ("File compression and ZIP creation",   "zipfile"),
    "image_edit":     ("Image editing and manipulation",      "PIL"),
    "pdf_to_word":    ("PDF to Word conversion",              "pdf2docx"),
    "translate":      ("Language translation",                "deep_translator"),
    "currency":       ("Live currency conversion",            "forex_python"),
    "barcode":        ("Barcode generation",                  "python_barcode"),
    "map":            ("Map and geolocation",                 "folium"),
    "calendar":       ("Calendar integration",                "caldav"),
    "cloud_backup":   ("Cloud backup to Google Drive",        "googleapiclient"),
    "network_scan":   ("Network device discovery",            "nmap"),
    "system_cleanup": ("System cleanup automation",           "winreg"),
}


# ════════════════════════════════════════════════════════════════════════════
#  SELF-EXPANSION ENGINE
# ════════════════════════════════════════════════════════════════════════════
class SelfExpansionEngine:

    CAPABILITY_MAP = CAPABILITY_MAP

    def __init__(self, sandbox_mgr=None, skills_dir: str = None):
        self.sandbox          = sandbox_mgr
        self.pending_proposals = []
        self.skill_library    = SkillLibrary(skills_dir)

    # ── logging ───────────────────────────────────────────────────────────
    def _log(self, msg: str):
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            os.makedirs(os.path.dirname(EXPANSION_LOG), exist_ok=True)
            with open(EXPANSION_LOG, "a", encoding="utf-8") as f:
                f.write(f"[{ts}] {msg}\n")
        except Exception:
            pass

    # ── gap detection ─────────────────────────────────────────────────────
    def detect_gap(self, user_request: str) -> dict | None:
        """Detect if the user is asking for something ARIA doesn't have.

        Uses WORD-BOUNDARY matching so short capability names like 'map'
        only fire on the actual word — never inside 'maps', 'roadmap',
        'texture maps', 'mapping', etc.

        Returns a gap dict if a missing-module gap is detected, else None.
        """
        req_lower = user_request.lower()

        # NEVER gate a CODING request. Found live on 04/08/2026: a bug report
        # containing "Use calendar.monthrange instead" matched the "calendar"
        # capability (the '.' satisfies the word-boundary test), caldav failed
        # to import, and ARIA answered "I don't currently have the capability
        # to Calendar integration" instead of fixing the SyntaxError she was
        # asked to fix. Mentioning a PYTHON STANDARD LIBRARY module must not
        # make her refuse to write code. Two guards:
        #   (a) the message is obviously about code, or
        #   (b) the capability word is used as a code token (calendar.x,
        #       import calendar, `calendar`).
        _code_ctx = re.search(
            r"\b(syntaxerror|traceback|nameerror|typeerror|valueerror|"
            r"importerror|indentationerror|def |import |lambda |argparse|"
            r"openpyxl|numpy|pandas|stacktrace|line \d+|\.py\b|compile|"
            r"debug|refactor|fix (all|these|the) )\b", req_lower) \
            or "```" in user_request
        if _code_ctx:
            return None

        for capability, (description, module) in self.CAPABILITY_MAP.items():
            phrase = capability.replace("_", " ")
            # used as a code token rather than a request for the feature?
            if re.search(r"(?<![a-z0-9_])" + re.escape(phrase) +
                         r"\s*(\.|\(|`)", req_lower) or \
               re.search(r"\bimport\s+" + re.escape(phrase) + r"\b", req_lower):
                continue
            # Word-boundary regex: phrase must stand alone as whole words
            pattern = r"(?<![a-z0-9_])" + re.escape(phrase) + r"(?![a-z0-9_])"
            if not re.search(pattern, req_lower):
                continue
            try:
                importlib.import_module(module)
                return None   # Module already present
            except ImportError:
                return {
                    "capability": capability,
                    "description": description,
                    "module": module,
                    "request": user_request,
                }
        return None

    # ── proposal (3-tier: SKILL.md → internet → self-write) ──────────────
    def propose(self, gap: dict) -> str:
        """Generate a response for a detected capability gap.

        Lookup order:
          1. Skills folder (the ARIA folder\\skills\\*.md)
             → If found: show the skill instructions directly.
          2. Internet not yet tried
             → Offer to use the Research engine ("search the web for …").
          3. Self-write
             → Offer to build a new Python module (original behaviour).
        """
        capability  = gap.get("capability", "unknown")
        description = gap.get("description", capability.replace("_", " "))
        request     = gap.get("request", description)

        self._log(f"GAP DETECTED: {capability} — {description}")

        # ── 1. Check skills folder ─────────────────────────────────────
        if self.skill_library.exists():
            skill = self.skill_library.find_skill(request)
            if skill:
                self._log(f"SKILL FOUND: {skill['name']} "
                          f"(score={skill['score']}, "
                          f"file={os.path.basename(skill['filepath'])})")
                # Trim body to a readable length for the chat window
                body = skill["body"]
                if len(body) > 1200:
                    body = body[:1200] + "\n\n*(… skill doc truncated — full file in skills folder)*"
                return (
                    f"📖 **Skill found:** `{skill['name']}`\n\n"
                    f"{body}\n\n"
                    f"---\n"
                    f"Say **'ARIA do it'** to apply this now, or "
                    f"**'ARIA write {capability} capability'** to build a dedicated module."
                )

            # Skills folder exists but no match
            self._log(f"SKILL NOT FOUND in {self.skill_library.skills_dir}")
            skill_list = self.skill_library.all_names()
            skills_note = (
                f"\n*(My skills folder has {len(skill_list)} skill(s): "
                + ", ".join(f"`{n}`" for n in skill_list[:8])
                + ("…" if len(skill_list) > 8 else "")
                + ")*"
                if skill_list else
                f"\n*(Skills folder is empty — drop `.md` files into "
                f"`{self.skill_library.skills_dir}` and I'll use them.)*"
            )

            return (
                f"I don't have a skill for **{description}** yet."
                f"{skills_note}\n\n"
                f"🌐 **Want me to look it up online?**\n"
                f"Type: `search the web for how to {description.lower()} in Python`\n"
                f"and I'll research it — just make sure internet access is enabled.\n\n"
                f"🔧 Or say **'ARIA write {capability} capability'** and I'll build "
                f"a module from scratch."
            )

        else:
            # No skills folder at all
            self._log(f"SKILLS DIR NOT FOUND: {self.skill_library.skills_dir}")
            return (
                f"I don't currently have the capability to **{description}**.\n\n"
                f"💡 **Create a skills folder** at:\n"
                f"`{self.skill_library.skills_dir}`\n"
                f"Drop `.md` skill files there (same format as Claude's SKILL.md) "
                f"and I'll check them automatically.\n\n"
                f"🌐 **Or search online:**\n"
                f"Type: `search the web for how to {description.lower()} in Python`\n\n"
                f"🔧 **Or let me build it:**\n"
                f"Say **'ARIA write {capability} capability'** and I'll write, "
                f"test and integrate a new module — you review it in the Sandbox tab first."
            )

    # ── write capability (unchanged) ──────────────────────────────────────
    def write_capability(self, capability: str, description: str,
                          code: str, purpose: str) -> dict:
        """Stage a new capability module for review."""
        self._log(f"WRITING CAPABILITY: {capability} — {purpose}")
        if self.sandbox:
            item = self.sandbox.stage(capability, code, description)
            self._log(f"STAGED: {item['filename']} (lint: {item['lint_score']})")
            return item
        return {}

    # ── expand: the orchestrator the GUI's password-gated flow calls ──────
    def expand(self, capability: str, description: str, search_hint: str = "",
               progress_callback=None, model: str = "qwen2.5-coder:32b",
               ollama_url: str = "http://localhost:11434/api/chat") -> dict:
        """Full self-expansion pipeline: generate code via the LLM, then
        stage it in the sandbox for review. This is what
        ARIADesktop._run_expansion() calls (as self.expander.expand(...))
        once the master password has authorised the request — it did not
        exist before, so that authorised flow crashed with AttributeError
        every time it actually ran.

        Nothing here auto-integrates into the running app: the result only
        lands in the Sandbox tab. integrate_approved() is a separate, later
        step the user triggers explicitly after reviewing the staged code —
        matching the master-password rule's "only for that purpose, only
        after review" intent.
        """
        def _report(msg: str):
            if progress_callback:
                try:
                    progress_callback(msg)
                except Exception:
                    pass

        self._log(f"EXPAND START: {capability} — {description}")
        _report(f"Writing code for '{capability}'...")
        code = self.generate_module_code(capability, model, ollama_url)

        if not code or code.startswith("# Code generation failed"):
            self._log(f"EXPAND FAILED (codegen): {capability}")
            return {"filename": "", "lint_score": 0,
                    "error": code or "Code generation returned nothing."}

        _report("Staging for review in the Sandbox tab...")
        item = self.write_capability(capability, description, code,
                                      purpose=description)
        if not item:
            self._log(f"EXPAND FAILED (no sandbox manager): {capability}")
            return {"filename": "", "lint_score": 0,
                    "error": "No sandbox manager available to stage the "
                             "module — expansion needs SandboxManager "
                             "wired in to SelfExpansionEngine(sandbox_mgr=...)."}

        _report(f"Staged as {item.get('filename', 'unknown')}.")
        self._log(f"EXPAND COMPLETE: {item.get('filename')}")
        return item

    def integrate_approved(self, filename: str) -> bool:
        """Move an approved capability from sandbox to active modules."""
        src = os.path.join(STAGING_DIR, filename)
        dst = os.path.join(MODULES_DIR, filename)
        if os.path.exists(src):
            shutil.copy2(src, dst)
            if MODULES_DIR not in sys.path:
                sys.path.insert(0, MODULES_DIR)
            self._log(f"INTEGRATED: {filename}")
            return True
        return False

    def list_active_modules(self) -> list:
        if not os.path.exists(MODULES_DIR):
            return []
        return [f for f in os.listdir(MODULES_DIR) if f.endswith(".py")]

    def install_package(self, package: str) -> bool:
        try:
            result = subprocess.run(
                ["pip", "install", package, "--quiet"],
                capture_output=True, text=True, timeout=120)
            success = result.returncode == 0
            self._log(f"PIP INSTALL {package}: {'OK' if success else 'FAILED'}")
            return success
        except Exception as e:
            self._log(f"PIP INSTALL {package} ERROR: {e}")
            return False

    def generate_module_code(self, capability: str, model: str,
                              ollama_url: str) -> str:
        """Ask ARIA's LLM to write the capability module code."""
        import requests as _req
        prompt = (
            f"Write a complete, well-documented Python module that implements "
            f"the '{capability}' capability. The module should:\n"
            f"1. Be a self-contained class named "
            f"{capability.title().replace('_','')}Manager\n"
            f"2. Have clear method names and docstrings\n"
            f"3. Handle all errors gracefully\n"
            f"4. Work on Windows 11\n"
            f"5. Include a simple test at the bottom under "
            f"if __name__ == '__main__'\n\n"
            f"Write ONLY the Python code, no explanation."
        )
        try:
            resp = _req.post(ollama_url, json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "options": {"num_predict": 2048}
            }, timeout=180)
            content = resp.json()["message"]["content"]
            match = re.search(r"```python\n([\s\S]*?)```", content)
            return match.group(1) if match else content
        except Exception as e:
            return f"# Code generation failed: {e}\n"

    # ── skill file management ─────────────────────────────────────────────
    def save_researched_skill(self, name: str, description: str,
                               body: str) -> str:
        """Save a newly-researched skill to the skills folder.
        Called after ARIA researches a capability online.
        Returns the saved file path.
        """
        path = self.skill_library.save_new_skill(name, description, body)
        self._log(f"SKILL SAVED: {path}")
        return path

    def list_skills(self) -> list[dict]:
        """Return a list of all available skills (name + description)."""
        self.skill_library._refresh()
        return [
            {"name": s["name"], "description": s["description"][:120],
             "file": os.path.basename(s["filepath"])}
            for s in self.skill_library._cache.values()
        ]
