"""
ARIA Fix — Ensures CAPABILITY_MAP is correctly inside SelfExpansionEngine class.

This script targets the ARIA folder\\aria_expansion.py (the main file ARIA imports from).
Run with:  python fix_aria_expansion.py

Bug-fix log (vs previous version of this script)
──────────────────────────────────────────────────
Fix A  re.sub() replacement was a raw string containing CAPABILITY_MAP_BLOCK.
       If that block ever contained \\1–\\9 or \\n, Python's re.sub would
       silently mangle them.  Now uses a lambda — completely safe.
Fix B  No backup was made before writing the file.  If the write failed
       mid-way aria_expansion.py would be corrupted with no recovery path.
       Now creates PATH.bak before any write.
Fix C  Verify step printed a bare [ERROR] on ImportError / SyntaxError with
       no guidance.  Now runs py_compile first so a SyntaxError is caught
       explicitly and the .bak is restored automatically.
Fix D  CAPABILITY_MAP keys now use underscore format (matching the class) and
       all module values are importable names — not search strings.
Fix E  Spot-check asserts verify that stdlib-only modules (smtplib → yagmail)
       are not present, confirming gap detection will actually fire.
"""

import os
_ARIA_ROOT = (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))).lower() == "modules" else os.path.dirname(os.path.abspath(__file__)))  # the ARIA folder, found from this file
import re
import sys
import shutil
import importlib
import py_compile

PATH = os.path.join(_ARIA_ROOT, 'aria_expansion.py')
BAK  = PATH + ".bak"

# ── Sanity check ─────────────────────────────────────────────────────────────
if not os.path.exists(PATH):
    print(f"[ERROR] File not found: {PATH}")
    sys.exit(1)

with open(PATH, encoding="utf-8") as f:
    content = f.read()

# Check if CAPABILITY_MAP is already correctly indented inside the class
lines            = content.splitlines()
inside_class     = False
cap_map_indented = False
for line in lines:
    if line.strip().startswith("class SelfExpansionEngine"):
        inside_class = True
    if inside_class and re.match(r"^    CAPABILITY_MAP\s*=", line):
        cap_map_indented = True
        break

if cap_map_indented:
    print("[OK] CAPABILITY_MAP is already correctly inside the class. No fix needed.")
else:
    print("[FIX] CAPABILITY_MAP not found inside class — rewriting file...")

    # IMPORTANT: All module values must be importable names (not search strings).
    # Keys use underscores; detect_gap() converts them to spaces via replace("_"," ").
    CAPABILITY_MAP_BLOCK = '''\
    CAPABILITY_MAP: dict[str, tuple[str, str]] = {
        # key                  description                                 importable module to probe
        "send_email":          ("Email sending",                           "yagmail"),
        "whatsapp":            ("WhatsApp messaging",                      "selenium"),
        "twitter":             ("Twitter/X posting",                       "tweepy"),
        "excel_charts":        ("Excel chart generation",                  "openpyxl"),
        "ocr":                 ("OCR text extraction from images",         "pytesseract"),
        "speech_to_text":      ("Offline speech recognition",             "faster_whisper"),
        "database":            ("Local database management",               "sqlalchemy"),
        "web_server":          ("Local web server hosting",                "flask"),
        "qr_code":             ("QR code generation",                      "qrcode"),
        "compress_files":      ("File compression and ZIP creation",       "py7zr"),
        "image_edit":          ("Image editing and manipulation",          "PIL"),
        "pdf_to_word":         ("PDF to Word conversion",                  "pdf2docx"),
        "translate":           ("Language translation",                    "deep_translator"),
        "currency":            ("Live currency conversion",                "forex_python"),
        "barcode":             ("Barcode generation",                      "barcode"),
        "map":                 ("Map and geolocation",                     "folium"),
        "calendar":            ("Calendar integration",                    "caldav"),
        "cloud_backup":        ("Cloud backup to Google Drive",            "googleapiclient"),
        "network_scan":        ("Network device discovery",                "nmap"),
        "system_cleanup":      ("System cleanup automation",               "psutil"),
        "screenshot_text":     ("Screenshot OCR",                          "pytesseract"),
        "calendar_sync":       ("Google Calendar sync",                    "googleapiclient"),
        "cloud_upload":        ("Cloud file upload",                       "googleapiclient"),
        "video_download":      ("Video downloader",                        "yt_dlp"),
        "web_scrape_table":    ("HTML table scraper",                      "pandas"),
        "face_detect":         ("Face detection",                          "cv2"),
        "audio_record":        ("Audio recording",                         "sounddevice"),
        "notification":        ("Windows toast notification",              "plyer"),
        "task_schedule":       ("Task scheduler",                          "schedule"),
        "file_watch":          ("File system watcher",                     "watchdog"),
        "clipboard":           ("Clipboard manager",                       "pyperclip"),
        "hotkey":              ("Global hotkeys",                          "keyboard"),
    }
'''

    # ── Backup before any write (Fix B) ──────────────────────────────────────
    shutil.copy2(PATH, BAK)
    print(f"[BACKUP] Created {BAK}")

    # ── Patch: inject CAPABILITY_MAP right after the class definition line ───
    # Fix A: use lambda so Python never interprets backslash sequences inside
    # CAPABILITY_MAP_BLOCK as re.sub back-references.
    new_content = re.sub(
        r"(class SelfExpansionEngine[^:]*:)\s*\n",
        lambda m: m.group(1) + "\n" + CAPABILITY_MAP_BLOCK + "\n",
        content,
        count=1,
    )

    # ── Write (with rollback on failure) ─────────────────────────────────────
    try:
        with open(PATH, "w", encoding="utf-8") as f:
            f.write(new_content)
        print("[DONE] File rewritten with correct CAPABILITY_MAP.")
    except Exception as e:
        print(f"[ERROR] Write failed: {e}")
        print(f"  → Restoring original from {BAK}")
        shutil.copy2(BAK, PATH)
        sys.exit(1)

# ── Syntax check (Fix C) ──────────────────────────────────────────────────────
print("\n[CHECK] Running syntax check…")
try:
    py_compile.compile(PATH, doraise=True)
    print("[SYNTAX] File compiles without errors.")
except py_compile.PyCompileError as e:
    print(f"[SYNTAX ERROR] {e}")
    if os.path.exists(BAK):
        print(f"  → Restoring original from {BAK}")
        shutil.copy2(BAK, PATH)
    sys.exit(1)

# ── Import verify ─────────────────────────────────────────────────────────────
print("[CHECK] Importing SelfExpansionEngine…")
sys.path.insert(0, _ARIA_ROOT)

# Force fresh import (in case module was imported earlier in same session)
if "aria_expansion" in sys.modules:
    del sys.modules["aria_expansion"]

try:
    from aria_expansion import SelfExpansionEngine
    engine = SelfExpansionEngine()

    # 1. Map must exist as instance attribute
    assert hasattr(engine, "CAPABILITY_MAP"), \
        "CAPABILITY_MAP attribute not found — check indentation inside class"

    # 2. Underscore key format (Fix D)
    assert "send_email" in engine.CAPABILITY_MAP, \
        "'send_email' key missing — keys must use underscores not spaces"

    # 3. Module must not be a stdlib that always imports (Fix E)
    smtp_module = engine.CAPABILITY_MAP["send_email"][1]
    assert smtp_module != "smtplib", (
        f"send_email module is '{smtp_module}' (stdlib — gap can never fire). "
        f"Expected 'yagmail' or another third-party library."
    )

    # 4. Barcode fix verified (Fix from Bug 06)
    barcode_module = engine.CAPABILITY_MAP.get("barcode", (None, None))[1]
    assert barcode_module == "barcode", (
        f"barcode module is '{barcode_module}', expected 'barcode' (not 'python_barcode')"
    )

    print(
        f"[VERIFIED] CAPABILITY_MAP OK — {len(engine.CAPABILITY_MAP)} entries, "
        f"all checks passed.  Fix successful!"
    )

except AssertionError as ae:
    print(f"[ASSERT FAIL] {ae}")
    sys.exit(1)
except Exception as ex:
    print(f"[ERROR] Could not import after fix: {ex}")
    print(f"  → Inspect {PATH} for issues, or restore from {BAK}")
    sys.exit(1)
