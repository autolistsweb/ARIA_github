"""
ARIA SETUP — one-click bootstrap installer
==========================================
Run:  python aria_setup.py

Installs and verifies everything Aria needs, step by step, asking before
each install:

  1. System report        (OS, Python, CPU cores, GPU + VRAM via nvidia-smi)
  2. curl check           (required by Aria's HTTP convention)
  3. Ollama               (installs via winget on Windows / brew on macOS /
                           official script on Linux if missing)
  4. Ollama server        (starts it if not running)
  5. Coding model         (recommends by detected VRAM, pulls it)
  6. Aider (optional)     (pip install aider-chat — a second, terminal-based
                           coding agent that uses the same local model)
  7. Memory database      (SQLite aria_memory.db — permanent log of every
                           session, message, and file edit)
  8. Performance env vars (flash attention, KV cache quantisation, dedicated
                           capacity — via setx on Windows, printed elsewhere)
  9. .env file            (created from template if missing)
 10. LIVE VERIFICATION    (sends a real test message to the model)

Safe to re-run any time — every step detects what's already done and skips.
No secrets are touched. Nothing is sent anywhere except localhost and the
official install sources you approve.
"""

import os
import sys
import json
import shutil
import sqlite3
import platform
import subprocess
import time
from pathlib import Path

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).parent   # next to AriaSetup.exe
else:
    BASE_DIR = Path(__file__).parent
DB_FILE = BASE_DIR / "aria_memory.db"
ENV_FILE = BASE_DIR / ".env"
OLLAMA_URL = "http://localhost:11434"

IS_WINDOWS = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"

MODEL_BY_VRAM = [
    (20, "qwen2.5-coder:32b", "best free coding model"),
    (10, "qwen2.5-coder:14b", "recommended balance"),
    (6,  "qwen2.5-coder:7b",  "for lighter GPUs"),
    (0,  "qwen2.5-coder:7b",  "CPU-only will be slow but works"),
]

OLLAMA_ENV_VARS = {
    "OLLAMA_FLASH_ATTENTION": "1",
    "OLLAMA_KV_CACHE_TYPE": "q8_0",
    "OLLAMA_NUM_PARALLEL": "1",
    "OLLAMA_MAX_LOADED_MODELS": "1",
}


# ---------------------------------------------------------------- helpers
def banner(step, title):
    print(f"\n{'=' * 62}\n  STEP {step}: {title}\n{'=' * 62}")


def ok(msg):
    print(f"  [OK]   {msg}")


def warn(msg):
    print(f"  [!]    {msg}")


def fail(msg):
    print(f"  [FAIL] {msg}")


def ask(question, default_yes=True):
    suffix = " [Y/n] " if default_yes else " [y/N] "
    answer = input(f"  {question}{suffix}").strip().lower()
    if not answer:
        return default_yes
    return answer.startswith("y")


def run(cmd, stream=False, timeout=None, shell=False):
    """Run a command. stream=True prints output live (for long installs).
    Returns (returncode, combined_output)."""
    try:
        if stream:
            proc = subprocess.Popen(cmd, shell=shell, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True,
                                    encoding="utf-8", errors="replace")
            lines = []
            for line in proc.stdout:
                print("    " + line.rstrip())
                lines.append(line)
            proc.wait(timeout=timeout)
            return proc.returncode, "".join(lines)
        proc = subprocess.run(cmd, shell=shell, capture_output=True,
                              text=True, timeout=timeout,
                              encoding="utf-8", errors="replace")
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        return 1, "timed out"
    except FileNotFoundError:
        return 127, "command not found"


def have(cmd):
    return shutil.which(cmd) is not None


def curl_get(url, timeout=5):
    code, out = run(["curl", "-sS", "--max-time", str(timeout), url])
    return out if code == 0 else None


# ---------------------------------------------------------------- steps
def step_system_report():
    banner(1, "SYSTEM REPORT")
    ok(f"OS: {platform.system()} {platform.release()}")
    ok(f"Python: {platform.python_version()} at {sys.executable}")
    ok(f"CPU cores: {os.cpu_count()}")
    vram = detect_vram_gb()
    if vram is None:
        warn("No NVIDIA GPU detected via nvidia-smi (AMD/Intel/none). "
             "Model will run on CPU or non-NVIDIA acceleration.")
    else:
        ok(f"GPU VRAM: {vram} GB")
    if sys.version_info < (3, 8):
        fail("Python 3.8+ required. Please upgrade Python first.")
        sys.exit(1)
    return vram


def detect_vram_gb():
    code, out = run(["nvidia-smi", "--query-gpu=memory.total",
                     "--format=csv,noheader,nounits"], timeout=15)
    if code != 0:
        return None
    try:
        return round(max(int(v.strip()) for v in out.splitlines()
                         if v.strip()) / 1024)
    except ValueError:
        return None


def step_curl():
    banner(2, "CURL CHECK")
    if have("curl"):
        ok("curl is available.")
        return True
    if IS_WINDOWS:
        fail("curl not found — it ships with Windows 10 (1803+) and 11. "
             "Update Windows, or install from https://curl.se/windows/")
    else:
        fail("curl not found — install it with your package manager "
             "(apt install curl / brew install curl).")
    return False


def step_ollama_install():
    banner(3, "OLLAMA")
    if have("ollama"):
        code, out = run(["ollama", "--version"], timeout=15)
        ok(f"Ollama already installed: {out.strip() or 'version unknown'}")
        return True
    warn("Ollama is not installed.")
    if not ask("Install Ollama now?"):
        warn("Skipped. Aria cannot run without it. "
             "Manual download: https://ollama.com/download")
        return False
    if IS_WINDOWS:
        if have("winget"):
            print("  Installing via winget (approve any Windows prompts)...")
            code, _ = run(["winget", "install", "--id", "Ollama.Ollama",
                           "-e", "--accept-source-agreements",
                           "--accept-package-agreements"],
                          stream=True, timeout=1200)
            if code == 0:
                ok("Ollama installed. You may need to reopen this terminal "
                   "for PATH to update — re-run this script if step 4 fails.")
                return True
            fail("winget install failed.")
        warn("winget unavailable — download the installer manually from "
             "https://ollama.com/download and re-run this script.")
        return False
    if IS_MAC:
        if have("brew"):
            code, _ = run(["brew", "install", "ollama"], stream=True,
                          timeout=1200)
            return code == 0
        warn("Install manually: https://ollama.com/download")
        return False
    # Linux — official install script
    if ask("Run the official Linux install script "
           "(curl https://ollama.com/install.sh | sh)?"):
        code, _ = run("curl -fsSL https://ollama.com/install.sh | sh",
                      stream=True, shell=True, timeout=1200)
        return code == 0
    return False


def step_ollama_running():
    banner(4, "OLLAMA SERVER")
    if curl_get(OLLAMA_URL) is not None:
        ok("Ollama server is running on localhost:11434.")
        return True
    warn("Server not responding — attempting to start it...")
    if not have("ollama"):
        fail("ollama command not found in PATH. Reopen your terminal after "
             "installing, then re-run this script.")
        return False
    if IS_WINDOWS:
        subprocess.Popen("start /min ollama serve", shell=True)
    else:
        subprocess.Popen(["ollama", "serve"],
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    for _ in range(15):
        time.sleep(1)
        if curl_get(OLLAMA_URL) is not None:
            ok("Server started.")
            return True
    fail("Server did not come up. Start it manually: ollama serve")
    return False


def step_pull_model(vram):
    banner(5, "CODING MODEL")
    vram_val = vram if vram is not None else 0
    model, note = next((m, n) for threshold, m, n in MODEL_BY_VRAM
                       if vram_val >= threshold)
    code, out = run(["ollama", "list"], timeout=30)
    if code == 0 and model.split(":")[0] in out:
        installed = [l.split()[0] for l in out.splitlines()[1:] if l.strip()]
        matches = [m for m in installed if m.startswith(model.split(":")[0])]
        if any(m == model for m in matches):
            ok(f"{model} already pulled.")
            return model
        warn(f"Related models found: {', '.join(matches)}")
    print(f"  Recommended for your hardware: {model}  ({note})")
    chosen = input(f"  Press Enter to accept, or type a different model tag: "
                   ).strip() or model
    print(f"  Pulling {chosen} — this is a large download, be patient...")
    code, _ = run(["ollama", "pull", chosen], stream=True, timeout=7200)
    if code == 0:
        ok(f"{chosen} ready.")
        if chosen != "qwen2.5-coder:14b":
            warn(f"Remember to set OLLAMA_MODEL = \"{chosen}\" at the top "
                 "of aria_agent.py")
        return chosen
    fail("Model pull failed — check your connection and retry.")
    return None


def python_cmd():
    """Return a command list that reaches a real Python interpreter.
    When frozen into an exe, sys.executable is the exe itself — find the
    system Python instead."""
    if not getattr(sys, "frozen", False):
        return [sys.executable]
    if shutil.which("python"):
        return ["python"]
    if shutil.which("py"):
        return ["py", "-3"]
    return None


def step_aider(model):
    banner(6, "AIDER (optional second coding agent)")
    if have("aider"):
        ok("Aider already installed.")
    elif ask("Install Aider (terminal pair-programmer, uses the same free "
             "local model)?", default_yes=False):
        py = python_cmd()
        if py is None:
            fail("No system Python found in PATH — install Python from "
                 "https://python.org (tick 'Add to PATH'), then re-run.")
            return
        code, _ = run(py + ["-m", "pip", "install", "--upgrade",
                            "aider-chat"], stream=True, timeout=1800)
        if code == 0:
            ok("Aider installed.")
        else:
            fail("pip install aider-chat failed — see output above.")
            return
    else:
        warn("Skipped Aider.")
        return
    if model:
        print(f"\n  To use Aider with your local model, run inside a project:")
        print(f"    aider --model ollama/{model}")
        print("  (If that model prefix errors, check the current syntax at "
              "https://aider.chat/docs/llms/ollama.html)")


def step_database():
    banner(7, "MEMORY DATABASE (SQLite)")
    conn = sqlite3.connect(DB_FILE)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL,
            label TEXT
        );
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            ts TEXT NOT NULL,
            role TEXT NOT NULL,          -- user / aria / claude / tool / system
            content TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(id)
        );
        CREATE TABLE IF NOT EXISTS file_edits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER,
            ts TEXT NOT NULL,
            file_path TEXT NOT NULL,
            action TEXT NOT NULL,        -- edit / write
            detail TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_messages_session
            ON messages(session_id);
    """)
    conn.commit()
    conn.close()
    ok(f"Database ready: {DB_FILE.name} (sessions, messages, file_edits). "
       "Aria logs every conversation and edit here automatically.")


def step_env_vars():
    banner(8, "PERFORMANCE ENVIRONMENT VARIABLES")
    for key, val in OLLAMA_ENV_VARS.items():
        current = os.environ.get(key)
        if current == val:
            ok(f"{key}={val} already set.")
            continue
        if IS_WINDOWS:
            if ask(f"Set {key}={val} permanently (setx)?"):
                code, _ = run(["setx", key, val], timeout=30)
                ok(f"{key} set.") if code == 0 else fail(f"setx {key} failed.")
        else:
            warn(f"Add to your shell profile:  export {key}={val}")
    if IS_WINDOWS:
        warn("setx changes apply to NEW terminals — restart Ollama afterwards "
             "(quit it from the system tray, then it restarts on demand).")


def step_env_file():
    banner(9, ".ENV FILE")
    if ENV_FILE.exists():
        ok(".env exists (leave ANTHROPIC_API_KEY blank for 100% local).")
        return
    ENV_FILE.write_text(
        "# Optional — only needed for the ASK CLAUDE button (pay-per-use).\n"
        "# Keys: https://console.anthropic.com\n"
        "ANTHROPIC_API_KEY=\n", encoding="utf-8")
    ok(".env created (Claude button dormant until you add a key).")


def step_verify(model):
    banner(10, "LIVE VERIFICATION")
    if not model:
        warn("No model pulled — skipping live test.")
        return
    print("  Sending a real test message to the model...")
    payload = json.dumps({
        "model": model, "stream": False,
        "options": {"num_ctx": 4096},
        "messages": [{"role": "user",
                      "content": "Reply with exactly: ARIA SYSTEM READY"}],
    })
    code, out = run(["curl", "-sS", "--max-time", "300", "-X", "POST",
                     f"{OLLAMA_URL}/api/chat",
                     "-H", "Content-Type: application/json",
                     "-d", payload], timeout=320)
    if code != 0:
        fail(f"Request failed: {out[:200]}")
        return
    try:
        reply = json.loads(out).get("message", {}).get("content", "")
        ok(f"Model replied: {reply.strip()[:80]}")
        print("\n  *** ALL SYSTEMS GO — launch with:  python aria_agent.py ***")
    except json.JSONDecodeError:
        fail(f"Unexpected response: {out[:200]}")


# ---------------------------------------------------------------- main
def main():
    print("\nARIA SETUP — bootstrap installer")
    print("Every install asks first. Safe to re-run any time.\n")
    vram = step_system_report()
    if not step_curl():
        sys.exit(1)
    if not step_ollama_install():
        warn("Continuing, but Aria will not work until Ollama is installed.")
    server_up = step_ollama_running()
    model = step_pull_model(vram) if server_up else None
    step_aider(model)
    step_database()
    step_env_vars()
    step_env_file()
    step_verify(model)
    print("\nSetup finished.\n")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\nSetup cancelled — safe to re-run later.")
