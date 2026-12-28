"""ARIA setup: installs ARIA on whatever machine it runs on.

Built into setup.exe by build_setup_exe.bat (or run directly: python aria_machine_setup.py).
Place setup.exe in, or next to, the ARIA folder. Nothing here uses a fixed folder path:
the ARIA folder is found from where setup itself is, and every other path comes from the
environment of the machine it runs on.

What it does, in order:
  1. Finds the ARIA folder and a Python (whichever is installed; no version is pinned).
  2. Scans the machine (CPU, RAM, GPU, disk) and writes the hardware profile ARIA uses to
     size its threads, context and model choice.
  3. Installs the Python packages ARIA needs (skipping any already present).
  4. Checks for Ollama and for the suggested models, and offers to fetch what is missing.
  5. Writes ARIA_Start.bat and a desktop shortcut.
Options: --yes (accept the defaults), --dry-run (scan and report only, change nothing),
         --no-packages (skip the pip step, for offline installs).
"""
import os
import shutil
import subprocess
import sys
import threading

MARKER = "ARIA_Desktop_v7_GUI3COL.py"
REQUIRED = [("customtkinter", "customtkinter"), ("psutil", "psutil"), ("requests", "requests"),
            ("pillow", "PIL"), ("numpy", "numpy"), ("pyautogui", "pyautogui"),
            ("pygments", "pygments")]
if os.name == "nt":
    REQUIRED.append(("pywinauto", "pywinauto"))  # Windows only: PC control reads the screen through it
OPTIONAL = [("ufbx", "ufbx"), ("trimesh", "trimesh"), ("pdfplumber", "pdfplumber"), ("python-docx", "docx"), ("pandas", "pandas"),
            ("openpyxl", "openpyxl"), ("ddgs", "ddgs"), ("cryptography", "cryptography"),
            ("SpeechRecognition", "speech_recognition"), ("pyttsx3", "pyttsx3")]

args = set(sys.argv[1:])
YES, DRY = "--yes" in args, "--dry-run" in args
NO_PKG = "--no-packages" in args
LOG = []


def say(msg=""):
    print(msg, flush=True)
    LOG.append(str(msg))


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def find_aria_dir():
    """Walk up from where setup is, then look one level down, for the folder holding ARIA."""
    d = app_dir()
    for _ in range(6):
        if os.path.isfile(os.path.join(d, MARKER)):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    base = app_dir()
    try:
        for name in sorted(os.listdir(base)):
            if os.path.isfile(os.path.join(base, name, MARKER)):
                return os.path.join(base, name)
    except OSError:
        pass
    return None


def find_python():
    """Whichever Python is installed. The py launcher is used first on Windows."""
    cands = []
    if not getattr(sys, "frozen", False):
        cands.append([sys.executable])
    if shutil.which("py"):
        cands.append(["py", "-3"])
    for n in ("python", "python3"):
        if shutil.which(n):
            cands.append([n])
    for c in cands:
        try:
            out = subprocess.run(c + ["-c", "import sys;print(sys.version_info[0]*100+sys.version_info[1])"],
                                 capture_output=True, text=True, timeout=30)
            if out.returncode == 0 and int(out.stdout.strip()) >= 309:
                return c
        except Exception:
            continue
    return None


def remember_python(aria, py):
    """Saves which Python setup used, so ARIA's launchers start with the same one (aria_python.txt)."""
    if os.name != "nt":
        return
    cmd = " ".join(py)
    if cmd.lower().startswith("py "):
        cmd = "pyw " + cmd[3:]
    elif os.path.isfile(py[0]):
        w = os.path.join(os.path.dirname(py[0]), "pythonw.exe")
        cmd = f'"{w}"' if os.path.isfile(w) else f'"{py[0]}"'
    else:
        cmd = py[0].replace("python", "pythonw") if py[0].lower() in ("python", "python3") else py[0]
    try:
        with open(os.path.join(aria, "aria_python.txt"), "w", encoding="utf-8") as f:
            f.write(cmd + "\n")
    except OSError:
        pass


def ask(question, default_yes, seconds=120):
    """Yes/no with a time limit, so setup never sits waiting: the default is taken after the time."""
    if YES:
        return default_yes
    box = {}

    def _read():
        try:
            box["a"] = input(f"{question} [{'Y/n' if default_yes else 'y/N'}] (default in {seconds}s): ")
        except Exception:
            box["a"] = ""
    t = threading.Thread(target=_read, daemon=True)
    t.start()
    t.join(seconds)
    a = box.get("a")
    if a is None:
        say(f"  (no answer, taking the default: {'yes' if default_yes else 'no'})")
        return default_yes
    a = a.strip().lower()
    return default_yes if not a else a.startswith("y")


def run(cmd, timeout=1800):
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)


def have_module(py, mod):
    try:
        return run(py + ["-c", f"import {mod}"], 60).returncode == 0
    except Exception:
        return False


def install_packages(py):
    failed = []
    for group, label in ((REQUIRED, "needed"), (OPTIONAL, "optional")):
        for pkg, mod in group:
            if have_module(py, mod):
                say(f"  {pkg}: already installed")
                continue
            say(f"  {pkg}: installing ({label})...")
            try:
                r = run(py + ["-m", "pip", "install", "--disable-pip-version-check", pkg], 900)
                ok = r.returncode == 0
            except Exception:
                ok = False
            say(f"  {pkg}: {'ok' if ok else 'FAILED'}")
            if not ok and label == "needed":
                failed.append(pkg)
    return failed


def find_ollama():
    p = shutil.which("ollama")
    if p:
        return p
    root = os.environ.get("LOCALAPPDATA")
    if root:
        c = os.path.join(root, "Programs", "Ollama", "ollama.exe")
        if os.path.isfile(c):
            return c
    return None


def installed_models(ollama):
    try:
        out = run([ollama, "list"], 60).stdout
        return [ln.split()[0] for ln in out.splitlines()[1:] if ln.strip()]
    except Exception:
        return []


def write_launcher(aria):
    if os.name != "nt":
        sh = os.path.join(aria, "ARIA_Start.sh")
        if not os.path.isfile(sh):
            with open(sh, "w", newline="\n") as f:
                f.write("#!/bin/sh\ncd \"$(dirname \"$0\")\" || exit 1\n"
                        f"exec python3 {MARKER}\n")
        os.chmod(sh, 0o755)
        return sh
    bat = os.path.join(aria, "ARIA_Start.bat")
    if os.path.isfile(bat):
        return bat
    with open(bat, "w", newline="\r\n") as f:
        f.write("@echo off\n"
                "cd /d \"%~dp0\"\n"
                "where py >nul 2>nul\n"
                f"if %errorlevel%==0 (py -3 {MARKER}) else (python {MARKER})\n"
                "if errorlevel 1 pause\n")
    return bat


def make_shortcut(bat, aria):
    if os.name != "nt":
        # Linux: an application-menu entry, written for this machine at install time.
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
        d = os.path.join(base, "applications")
        try:
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, "aria.desktop")
            if not os.path.isfile(p):
                with open(p, "w", encoding="utf-8") as f:
                    f.write("[Desktop Entry]\nType=Application\nName=ARIA\n"
                            f"Exec=\"{bat}\"\nPath={aria}\nTerminal=false\nCategories=Utility;\n")
            say("  application menu entry: ready")
            return True
        except OSError:
            return False
    ps = ("$d=[Environment]::GetFolderPath('Desktop');"
          "$p=Join-Path $d 'ARIA.lnk';"
          "if(-not(Test-Path $p)){$s=(New-Object -ComObject WScript.Shell).CreateShortcut($p);"
          f"$s.TargetPath='{bat}';$s.WorkingDirectory='{aria}';$s.Save();'made'}} else {{'exists'}}")
    try:
        out = run(["powershell", "-NoProfile", "-Command", ps], 60).stdout.strip()
        say(f"  desktop shortcut: {out or 'not made'}")
        return True
    except Exception:
        return False


def copy_profile_module(aria):
    name = "aria_hardware_profile.py"
    dst = os.path.join(aria, name)
    for base in (getattr(sys, "_MEIPASS", None), os.path.dirname(os.path.abspath(__file__))):
        if base and os.path.isfile(os.path.join(base, name)):
            src = os.path.join(base, name)
            if not os.path.isfile(dst) or os.path.abspath(src) != os.path.abspath(dst):
                shutil.copy2(src, dst)
            return dst
    return dst if os.path.isfile(dst) else None


def main():
    say("ARIA setup")
    say("==========")
    aria = find_aria_dir()
    if not aria:
        say(f"FAILED: could not find {MARKER}. Put setup next to, or inside, the ARIA folder and run it again.")
        return 1
    say(f"ARIA folder found: {os.path.basename(aria)}")
    py = find_python()
    if not py:
        say("FAILED: no Python 3.9 or newer found. Install Python from python.org (tick 'Add to PATH'), then run setup again.")
        return 1
    say("Python: found")
    if os.name != "nt" and not have_module(py, "tkinter"):
        say("  ARIA's window needs tkinter. On Debian or Ubuntu: sudo apt install python3-tk "
            "(Fedora: sudo dnf install python3-tkinter), then run setup again.")

    say("\n[1/4] Scanning this machine")
    mod = copy_profile_module(aria)
    sys.path.insert(0, os.path.dirname(mod) if mod else app_dir())
    import aria_hardware_profile as hw
    prof = hw.build(aria)
    say(hw.describe(prof))
    if not DRY:
        say(f"  profile written: {os.path.basename(hw.save(prof, aria))}")
    s = prof["settings"]

    if DRY:
        say("\n--dry-run: stopping here, nothing was installed.")
        return 0

    say("\n[2/4] Python packages")
    failed = [] if NO_PKG else install_packages(py)
    if NO_PKG:
        say("  skipped (--no-packages)")
    if failed:
        say("  These needed packages did not install: " + ", ".join(failed))

    say("\n[3/4] Ollama and models")
    oll = find_ollama()
    if not oll:
        say("  Ollama is not installed.")
        if os.name != "nt":
            say("  Install Ollama from https://ollama.com/download (it gives the install command for "
                "Linux), then run setup again to fetch models.")
        elif shutil.which("winget") and ask("  Install Ollama now with winget?", True):
            run(["winget", "install", "-e", "--id", "Ollama.Ollama", "--accept-package-agreements",
                 "--accept-source-agreements"], 1800)
            oll = find_ollama()
        if not oll and os.name == "nt":
            say("  Install Ollama from https://ollama.com/download, then run setup again to fetch models.")
    if oll:
        have = installed_models(oll)
        say("  models already installed: " + (", ".join(have) if have else "none"))
        for label, model, default in (("chat", s["chat_model"], True), ("code", s["code_model"], False)):
            if model in have:
                say(f"  {label} model {model}: present")
            elif ask(f"  Download the suggested {label} model {model}?", default):
                say(f"  downloading {model} (this can take a while)...")
                try:
                    r = run([oll, "pull", model], 7200)
                    say(f"  {model}: {'ok' if r.returncode == 0 else 'FAILED'}")
                except Exception as e:
                    say(f"  {model}: FAILED ({e})")
            else:
                say(f"  {label} model {model}: skipped (run: ollama pull {model})")

    remember_python(aria, py)
    say("\n[4/4] Launcher")
    bat = write_launcher(aria)
    say(f"  {os.path.basename(bat)} ready")
    make_shortcut(bat, aria)

    say("\nSetup finished. ARIA adjusts itself to this machine each time it starts.")
    try:
        with open(os.path.join(aria, "setup_log.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(LOG))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except Exception as e:
        say(f"Setup stopped: {e}")
    if not YES and getattr(sys, "frozen", False):
        try:
            input("\nPress Enter to close...")
        except Exception:
            pass
    sys.exit(code)
