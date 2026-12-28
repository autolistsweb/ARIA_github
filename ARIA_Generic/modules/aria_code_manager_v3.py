"""
ARIA Code Manager v3 — Production Grade
========================================
✅ Multi-pass analysis for 7000+ line files
✅ Intelligent section identification
✅ Mistral (32K tokens) + Llama support (auto-detect)
✅ AST-based code structure analysis
✅ Validation & reassembly
✅ Handles complex modifications across entire codebase

How it works:
  PASS 1: Parse file structure (functions, classes, docstrings)
  PASS 2: Identify affected sections based on modification request
  PASS 3: Extract sections with context, modify with full understanding
  PASS 4: Validate syntax, reassemble into complete file
"""

import os, json, datetime, re, hashlib, requests, zipfile, ast, sys
_ARIA_ROOT = (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))).lower() == "modules" else os.path.dirname(os.path.abspath(__file__)))  # the ARIA folder, found from this file
from typing import Dict, List, Optional, Tuple, Set
from pathlib import Path
from dataclasses import dataclass, field

ARIA_DIR      = _ARIA_ROOT
OUTPUT_DIR    = os.path.join(ARIA_DIR, "code_manager_output")
os.makedirs(OUTPUT_DIR, exist_ok=True)


@dataclass
class CodeSection:
    """Represents a logical section of code (function, class, etc)."""
    type: str              # 'function', 'class', 'import', 'top_level', 'standalone'
    name: str              # Function/class name or "line_X-Y"
    start_line: int
    end_line: int
    content: str
    docstring: str = ""
    dependencies: List[str] = field(default_factory=list)
    relevance_score: float = 0.0  # How relevant to the modification request
    
    def __hash__(self):
        return hash((self.type, self.name, self.start_line))


@dataclass
class CodeFile:
    path: str
    name: str
    lines: int
    content: str
    language: str
    hash: str
    last_modified: str
    functions: List[str] = field(default_factory=list)
    classes: List[str] = field(default_factory=list)
    imports: List[str] = field(default_factory=list)
    dependencies: List[str] = field(default_factory=list)
    sections: List[CodeSection] = field(default_factory=list)


# ═══════════════════════════════════════════════════════════════════════════════
# PASS 1: STRUCTURE ANALYSIS (AST-based)
# ═══════════════════════════════════════════════════════════════════════════════
class StructureAnalyzer:
    """Parse code structure using Python AST."""

    @staticmethod
    def parse_python(content: str) -> List[CodeSection]:
        """Extract functions, classes, imports using AST."""
        sections = []
        lines = content.split('\n')
        
        try:
            tree = ast.parse(content)
        except SyntaxError as e:
            # If parsing fails, fall back to regex
            return StructureAnalyzer._parse_fallback(content)
        
        # Extract imports
        import_start = None
        for i, line in enumerate(lines):
            if line.strip().startswith(('import ', 'from ')):
                if import_start is None:
                    import_start = i
            elif import_start is not None and not line.strip().startswith(('import ', 'from ')):
                if line.strip() and not line.strip().startswith('#'):
                    sections.append(CodeSection(
                        type='import',
                        name='imports',
                        start_line=import_start,
                        end_line=i - 1,
                        content='\n'.join(lines[import_start:i])
                    ))
                    import_start = None
        
        if import_start is not None:
            sections.append(CodeSection(
                type='import',
                name='imports',
                start_line=import_start,
                end_line=len(lines) - 1,
                content='\n'.join(lines[import_start:])
            ))
        
        # Extract classes and functions
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                docstring = ast.get_docstring(node) or ""
                sections.append(CodeSection(
                    type='function',
                    name=node.name,
                    start_line=node.lineno - 1,
                    end_line=node.end_lineno - 1 if node.end_lineno else node.lineno,
                    content='\n'.join(lines[node.lineno - 1:node.end_lineno]),
                    docstring=docstring,
                    dependencies=StructureAnalyzer._extract_calls(node)
                ))
            elif isinstance(node, ast.ClassDef):
                docstring = ast.get_docstring(node) or ""
                sections.append(CodeSection(
                    type='class',
                    name=node.name,
                    start_line=node.lineno - 1,
                    end_line=node.end_lineno - 1 if node.end_lineno else node.lineno,
                    content='\n'.join(lines[node.lineno - 1:node.end_lineno]),
                    docstring=docstring,
                    dependencies=StructureAnalyzer._extract_methods(node)
                ))
        
        return sorted(sections, key=lambda s: s.start_line)

    @staticmethod
    def _extract_calls(node) -> List[str]:
        """Extract function calls from an AST node."""
        calls = []
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                if isinstance(child.func, ast.Name):
                    calls.append(child.func.id)
                elif isinstance(child.func, ast.Attribute):
                    calls.append(child.func.attr)
        return list(set(calls))

    @staticmethod
    def _extract_methods(node) -> List[str]:
        """Extract method names from a class."""
        methods = []
        for item in node.body:
            if isinstance(item, ast.FunctionDef):
                methods.append(item.name)
        return methods

    @staticmethod
    def _parse_fallback(content: str) -> List[CodeSection]:
        """Fallback regex-based parsing if AST fails."""
        sections = []
        lines = content.split('\n')
        
        # Find functions: def name(...):
        func_pattern = re.compile(r'^(\s*)def\s+(\w+)\s*\(')
        # Find classes: class name(...):
        class_pattern = re.compile(r'^(\s*)class\s+(\w+)\s*[:(]')
        
        i = 0
        while i < len(lines):
            line = lines[i]
            
            func_match = func_pattern.match(line)
            class_match = class_pattern.match(line)
            
            if func_match:
                indent = len(func_match.group(1))
                func_name = func_match.group(2)
                start = i
                # Find end: next def/class at same or lower indent
                i += 1
                while i < len(lines):
                    if lines[i].strip() and not lines[i].startswith(' ' * (indent + 1)):
                        break
                    i += 1
                sections.append(CodeSection(
                    type='function',
                    name=func_name,
                    start_line=start,
                    end_line=i - 1,
                    content='\n'.join(lines[start:i])
                ))
            elif class_match:
                indent = len(class_match.group(1))
                class_name = class_match.group(2)
                start = i
                i += 1
                while i < len(lines):
                    if lines[i].strip() and not lines[i].startswith(' ' * (indent + 1)):
                        break
                    i += 1
                sections.append(CodeSection(
                    type='class',
                    name=class_name,
                    start_line=start,
                    end_line=i - 1,
                    content='\n'.join(lines[start:i])
                ))
            else:
                i += 1
        
        return sections


# ═══════════════════════════════════════════════════════════════════════════════
# PASS 2: RELEVANCE ANALYSIS
# ═══════════════════════════════════════════════════════════════════════════════
class RelevanceAnalyzer:
    """Identify which sections are relevant to a modification request."""

    @staticmethod
    def score_sections(sections: List[CodeSection], request: str) -> List[CodeSection]:
        """Score each section for relevance to the modification request."""
        request_lower = request.lower()
        request_words = set(request_lower.split())
        
        for section in sections:
            score = 0.0
            
            # Exact name match (very relevant)
            if section.name.lower() in request_lower:
                score += 100.0
            
            # Name substring match
            if any(section.name.lower().startswith(w) or w in section.name.lower() 
                   for w in request_words if len(w) > 3):
                score += 50.0
            
            # Keyword matches in docstring
            if section.docstring:
                doc_lower = section.docstring.lower()
                score += sum(20.0 for w in request_words if w in doc_lower)
            
            # Section type matches request
            if section.type in request_lower:
                score += 30.0
            
            # Dependency matches
            score += sum(15.0 for dep in section.dependencies 
                        if any(w in dep.lower() for w in request_words if len(w) > 3))
            
            section.relevance_score = score
        
        return sorted(sections, key=lambda s: s.relevance_score, reverse=True)

    @staticmethod
    def identify_affected_sections(sections: List[CodeSection], 
                                   request: str) -> Tuple[List[CodeSection], Set[str]]:
        """Identify sections affected by the modification and their dependencies."""
        sections = RelevanceAnalyzer.score_sections(sections, request)
        
        # Take top 3-5 most relevant sections
        affected = [s for s in sections if s.relevance_score > 0][:5]
        
        # If none found, take sections with functions/classes (not just imports)
        if not affected:
            affected = [s for s in sections if s.type in ('function', 'class')][:3]
        
        # Find dependent sections
        affected_names = {s.name for s in affected}
        dependent_names = set()
        
        for section in sections:
            if section.name not in affected_names:
                if any(dep in affected_names for dep in section.dependencies):
                    dependent_names.add(section.name)
        
        return affected, dependent_names


# ═══════════════════════════════════════════════════════════════════════════════
# OLLAMA INTERFACE WITH MISTRAL SUPPORT
# ═══════════════════════════════════════════════════════════════════════════════
class OllamaInterface:
    """Ollama interface with Mistral (32K) + Llama support."""

    OLLAMA_HOST = "http://localhost:11434"

    def __init__(self, model: str = None):
        self.model   = model or self._detect_model()
        self.timeout = 300  # 5 min for large files
        self.context_size = self._get_context_size()

    def _detect_model(self) -> str:
        """Prefer Mistral (32K tokens), fall back to Llama."""
        priority = ["mistral", "llama3.1:8b", "llama3.1", "llama3:8b", 
                    "llama3", "llama3.2:1b", "phi3"]
        try:
            r = requests.get(f"{self.OLLAMA_HOST}/api/tags", timeout=5)
            available = [m["name"] for m in r.json().get("models", [])]
            for pref in priority:
                for name in available:
                    if pref.lower() in name.lower():
                        return name
            if available: 
                return available[0]
        except: 
            pass
        return "mistral"  # Default to Mistral if Ollama not running

    def _get_context_size(self) -> int:
        """Get context window size for the model."""
        if "mistral" in self.model.lower():
            return 32768  # Mistral
        else:
            return 8192   # Llama/other models

    def is_available(self) -> bool:
        try:
            return requests.get(f"{self.OLLAMA_HOST}/api/tags", timeout=4).status_code == 200
        except: 
            return False

    def chat(self, prompt: str, system: str = None, max_tokens: int = 4096) -> str:
        """Send prompt to Ollama, return response."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        
        try:
            r = requests.post(f"{self.OLLAMA_HOST}/api/chat", json={
                "model":    self.model,
                "messages": messages,
                "stream":   False,
                "options":  {"num_predict": max_tokens, "temperature": 0.3}
            }, timeout=self.timeout)
            
            if r.status_code == 200:
                return r.json().get("message", {}).get("content", "").strip()
            return f"[Error {r.status_code}]"
        except requests.exceptions.Timeout:
            return "[Timeout — file may still be too large]"
        except Exception as e:
            return f"[Error: {e}]"


# ═══════════════════════════════════════════════════════════════════════════════
# PASS 3 & 4: MODIFICATION + VALIDATION
# ═══════════════════════════════════════════════════════════════════════════════
class CodeModifier:
    """Multi-pass modification engine."""

    def __init__(self, ollama: OllamaInterface):
        self.ollama = ollama
        self.analyzer = StructureAnalyzer()

    def modify_large_file(self, filepath: str, instruction: str, 
                         progress_cb=None) -> Tuple[str, str, bool]:
        """
        Multi-pass modification for 7000+ line files.
        
        Returns: (modified_code, analysis_log, success)
        """
        log = []
        
        try:
            with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                original = f.read()
        except Exception as e:
            return "", f"Cannot read file: {e}", False
        
        original_lines = original.split('\n')
        log.append(f"[PASS 1] Analyzing structure ({len(original_lines)} lines)...")
        
        # PASS 1: Parse structure
        sections = self.analyzer.parse_python(original)
        log.append(f"  Found: {len(sections)} sections (functions, classes, imports)")
        for s in sections[:5]:
            log.append(f"    • {s.type:10} {s.name:30} (L{s.start_line+1}-{s.end_line+1})")
        if len(sections) > 5:
            log.append(f"    ... and {len(sections)-5} more")
        
        if progress_cb:
            progress_cb(f"Found {len(sections)} code sections")
        
        # PASS 2: Identify affected sections
        log.append(f"\n[PASS 2] Identifying affected sections for: '{instruction[:60]}...'")
        affected, dependent = RelevanceAnalyzer.identify_affected_sections(sections, instruction)
        log.append(f"  Affected sections: {len(affected)}")
        for s in affected:
            log.append(f"    • {s.type:10} {s.name:30} score={s.relevance_score:.0f}")
        
        if progress_cb:
            progress_cb(f"Identified {len(affected)} affected sections")
        
        # PASS 3: Modify affected sections
        log.append(f"\n[PASS 3] Modifying {len(affected)} section(s) with full context...")
        
        modified_sections = {}
        for i, section in enumerate(affected, 1):
            log.append(f"\n  [{i}/{len(affected)}] Modifying {section.type} '{section.name}'...")
            
            if progress_cb:
                progress_cb(f"Modifying {i}/{len(affected)}: {section.name}")
            
            # Build context: imports + section + brief view of dependencies
            context_parts = []
            
            # Add imports
            imports = [s for s in sections if s.type == 'import']
            if imports:
                context_parts.append("# IMPORTS\n" + imports[0].content)
            
            # Add the section itself
            context_parts.append(f"# {section.type.upper()} {section.name}\n{section.content}")
            
            # Add relevant dependencies (brief)
            if section.dependencies:
                related = [s for s in sections if s.name in section.dependencies][:2]
                if related:
                    context_parts.append("\n# DEPENDENCIES (for context)")
                    for dep in related:
                        context_parts.append(f"# {dep.type.upper()} {dep.name}\n{dep.content[:500]}...")
            
            context = "\n\n".join(context_parts)
            
            # Modify this section
            system_prompt = (
                "You are an expert Python developer. "
                "You will receive a code section and a modification request. "
                "Return ONLY the modified code section in the same language/style. "
                "Do NOT add explanations, markdown, or code fences. "
                "Just the raw code."
            )
            
            modify_prompt = (
                f"Modify this {section.type} according to the request:\n\n"
                f"ORIGINAL:\n{section.content}\n\n"
                f"REQUEST: {instruction}\n\n"
                f"CONTEXT (other parts of the file):\n{context[:3000]}\n\n"
                f"Return the complete modified {section.type}:"
            )
            
            modified = self.ollama.chat(modify_prompt, system_prompt, max_tokens=4096)
            
            if modified.startswith("[Error") or modified.startswith("[Timeout"):
                log.append(f"    ⚠️ Modification failed: {modified}")
                modified_sections[section.name] = section.content  # Keep original
            else:
                log.append(f"    ✓ Modified successfully ({len(modified)} chars)")
                modified_sections[section.name] = modified
        
        # PASS 4: Reassemble and validate
        log.append(f"\n[PASS 4] Reassembling and validating...")
        
        reassembled = self._reassemble_sections(original_lines, sections, modified_sections)
        
        # Validate syntax
        try:
            ast.parse(reassembled)
            log.append("  ✓ Syntax validation passed")
            success = True
        except SyntaxError as e:
            log.append(f"  ⚠️ Syntax error in reassembled code (line {e.lineno}): {e.msg}")
            log.append("  → Returning original code as fallback")
            reassembled = original
            success = False
        
        log.append(f"\n[COMPLETE] Modified file: {len(reassembled.splitlines())} lines")
        
        return reassembled, "\n".join(log), success

    def _reassemble_sections(self, original_lines: List[str], 
                            sections: List[CodeSection],
                            modified: Dict[str, str]) -> str:
        """Reassemble modified sections back into original file."""
        result = original_lines.copy()
        
        # Process sections in reverse order (so line numbers don't shift)
        for section in reversed(sections):
            if section.name in modified:
                new_content = modified[section.name]
                new_lines = new_content.split('\n')
                
                # Replace lines
                result[section.start_line:section.end_line + 1] = new_lines
        
        return '\n'.join(result)


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN: ARIA CODE MANAGER
# ═══════════════════════════════════════════════════════════════════════════════
class ARIACodeManager:
    """Production-grade code manager with multi-pass analysis."""

    def __init__(self, codebase_dir: str = None, model: str = None):
        self.codebase_dir = codebase_dir or ARIA_DIR
        self.output_dir   = OUTPUT_DIR
        self.files: Dict[str, CodeFile] = {}
        self.analyzer  = StructureAnalyzer()
        self.ollama    = OllamaInterface(model=model)
        self.modifier  = CodeModifier(self.ollama)
        os.makedirs(self.output_dir, exist_ok=True)

    def analyse_file(self, filepath: str) -> dict:
        """Detailed analysis of a file using AST."""
        try:
            with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()
        except Exception as e:
            return {"error": f"Cannot read file: {e}"}
        
        lines = content.split('\n')
        sections = self.analyzer.parse_python(content)
        
        return {
            "name":      os.path.basename(filepath),
            "path":      filepath,
            "lines":     len(lines),
            "sections":  len(sections),
            "functions": [s.name for s in sections if s.type == 'function'],
            "classes":   [s.name for s in sections if s.type == 'class'],
            "imports":   [s.content for s in sections if s.type == 'import'],
            "structure": [
                {
                    "type": s.type,
                    "name": s.name,
                    "lines": f"L{s.start_line+1}-{s.end_line+1}",
                    "size": len(s.content.splitlines())
                }
                for s in sections
            ]
        }

    def modify_file(self, filepath: str, instruction: str, 
                   progress_cb=None) -> Tuple[str, str, bool]:
        """
        Modify a file using multi-pass analysis.
        
        Returns: (modified_code, analysis_log, success)
        """
        if not self.ollama.is_available():
            return "", "[ERROR] Ollama not running", False
        
        return self.modifier.modify_large_file(filepath, instruction, progress_cb)

    def save_modified(self, filepath: str, modified_content: str, 
                     suffix: str = "_modified") -> str:
        """Save modified file."""
        base, ext = os.path.splitext(filepath)
        output_path = f"{base}{suffix}{ext}"
        
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(modified_content)
        
        return output_path
