"""
aria_pyenv.py — interpreter-mismatch detector.

The recurring ARIA bug: a package (ufbx, trimesh, pyaudio...) fails to
`import` in the *running* ARIA process, and the code used to assume that
meant "not installed" and tell the user to pip-install it. But pip-install
under one Python (e.g. `py -3.11 -m pip install ufbx`) does nothing for a
*different* Python actually running the app (e.g. whatever `python`/`py`
defaults to, which on this machine has drifted to 3.12+/3.14 before).

This module checks: is the package importable under `py -3.11` even though
it just failed to import here? If so, the real problem is "wrong
interpreter launched ARIA," not "package missing," and we say so honestly
instead of sending the user on a pip-install loop that can never work.
"""
import subprocess
import sys
import functools

# Candidate launchers to test, in order, for "the Python that almost
# certainly has these packages." `py -3.11` is the one ARIA has always
# targeted; the bare commands are fallbacks for non-Windows / non-py-launcher
# setups.
_CANDIDATES = [
    ["py", "-3.11"],
    ["python3.11"],
    ["python3"],
    ["python"],
]


@functools.lru_cache(maxsize=32)
def _importable_under(launcher_key: tuple, pkg: str) -> bool:
    launcher = list(launcher_key)
    try:
        r = subprocess.run(
            launcher + ["-c", f"import {pkg}"],
            capture_output=True, timeout=15,
        )
        return r.returncode == 0
    except Exception:
        return False


def find_working_interpreter(pkg: str):
    """Return (launcher_list, version_str) for the first candidate Python
    that can import `pkg`, or (None, None) if none can."""
    for launcher in _CANDIDATES:
        key = tuple(launcher)
        if _importable_under(key, pkg):
            try:
                r = subprocess.run(
                    launcher + ["-c",
                                "import sys; print('%d.%d.%d' % "
                                "sys.version_info[:3])"],
                    capture_output=True, timeout=10, text=True,
                )
                ver = r.stdout.strip() or "unknown"
            except Exception:
                ver = "unknown"
            return launcher, ver
    return None, None


def mismatch_message(pkg: str) -> str:
    """If `pkg` is genuinely missing everywhere we can check, return "" so
    the caller falls back to its normal "please install" message. If it IS
    importable somewhere else, return an honest, actionable diagnostic
    naming the actual cause: wrong interpreter launched ARIA."""
    here_ver = "%d.%d.%d" % sys.version_info[:3]
    launcher, found_ver = find_working_interpreter(pkg)
    if not launcher:
        return ""  # genuinely not installed anywhere we checked

    launcher_str = " ".join(launcher)
    return (
        f"{pkg} is NOT importable on the Python actually running ARIA "
        f"right now (Python {here_ver}), but it IS installed under "
        f"`{launcher_str}` (Python {found_ver}). This isn't a missing "
        f"package — re-installing it won't help. ARIA was started with "
        f"the wrong Python. Fix: always launch ARIA via ARIA_Launch.bat "
        f"(in the Aria folder), which pins `{launcher_str}` every time, "
        f"instead of double-clicking the .py file directly."
    )
