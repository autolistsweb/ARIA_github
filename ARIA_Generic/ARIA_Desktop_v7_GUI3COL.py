#!/usr/bin/env python3
"""
ARIA — Adaptive Reasoning & Intelligence Architecture
v7  ·  Voice  ·  Projects  ·  Enhanced Scanning  ·  File Reading  ·  All Phases
     ·  OSMP Keyword Manager  ·  Local Video Generation
"""

import customtkinter as ctk
import tkinter as tk
from tkinter import filedialog, simpledialog
import threading, queue, requests, json, os, re, uuid, time, datetime
import subprocess, shutil, webbrowser, urllib.request
from io import BytesIO

# Internet access control (safety system) — requires aria_internet_control.py
try:
    from aria_internet_control import setup_internet_control, InternetAccessRequest
    INTERNET_CONTROL_OK = True
except ImportError:
    INTERNET_CONTROL_OK = False
    print("[ARIA] Internet control unavailable — web access will not be gated")

# Capability registry (anti-hallucination grounding) — requires aria_capabilities.py
try:
    import aria_capabilities
    CAPABILITIES_OK = True
except ImportError:
    CAPABILITIES_OK = False
    print("[ARIA] Capability registry unavailable — capability questions will "
          "not be grounded against real features")
    class _NoCapabilities:
        @staticmethod
        def inject_into_request(messages, user_text):
            return messages
    aria_capabilities = _NoCapabilities()

# ── Optional imports ───────────────────────────────────────────────────────────
try:
    import chromadb;          CHROMA_OK   = True
except ImportError:           CHROMA_OK   = False

try:
    from pygments import lex
    from pygments.lexers import get_lexer_by_name, guess_lexer
    from pygments.token import Token
    PYGMENTS_OK = True
except ImportError:           PYGMENTS_OK = False

try:
    from ddgs import DDGS
    DDG_OK = True
except ImportError:
    try:
        from duckduckgo_search import DDGS
        DDG_OK = True
    except ImportError:
        DDG_OK = False
        print("[ARIA] Install ddgs: pip install ddgs")

try:
    from bs4 import BeautifulSoup;      BS4_OK = True
except ImportError:                     BS4_OK = False

try:
    from cryptography.fernet import Fernet
    import base64, hashlib;             CRYPT_OK = True
except ImportError:                     CRYPT_OK = False

try:
    import psutil;                      PSUTIL_OK = True
except ImportError:                     PSUTIL_OK = False

try:
    import black;                       BLACK_OK = True
except ImportError:                     BLACK_OK = False

try:
    from PIL import Image, ImageTk;     PIL_OK = True
except ImportError:                     PIL_OK = False

try:
    import speech_recognition as sr
    # Test that pyaudio or sounddevice is available for mic input
    try:
        import pyaudio
        SR_OK = True
        SR_BACKEND = "pyaudio"
    except ImportError:
        try:
            import sounddevice
            SR_OK = True
            SR_BACKEND = "sounddevice"
        except ImportError:
            SR_OK = False
            SR_BACKEND = "none"
except ImportError:
    SR_OK = False
    SR_BACKEND = "none"

try:
    import pyttsx3;                     TTS_OK = True
except ImportError:                     TTS_OK = False

try:
    import edge_tts;                    EDGE_TTS_OK = True
except ImportError:                     EDGE_TTS_OK = False

try:
    from playsound import playsound;    PLAYSOUND_OK = True
except Exception:                       PLAYSOUND_OK = False

try:
    import pygame;                      PYGAME_OK = True
except Exception:                       PYGAME_OK = False

try:
    import trafilatura;                 TRAF_OK = True
except ImportError:                     TRAF_OK = False

try:
    import pdfplumber;                  PDF_OK = True
except ImportError:                     PDF_OK = False

try:
    from docx import Document;          DOCX_OK = True
except ImportError:                     DOCX_OK = False

try:
    import pandas as pd;                PANDAS_OK = True
except ImportError:                     PANDAS_OK = False

try:
    import numpy as np;                 NUMPY_OK = True
except ImportError:                     NUMPY_OK = False

try:
    import moviepy.editor as mpy;       MOVIEPY_OK = True
except ImportError:
    try:
        import moviepy as mpy;          MOVIEPY_OK = True
    except ImportError:                 MOVIEPY_OK = False

try:
    import moderngl;                    MODERNGL_OK = True
except ImportError:                     MODERNGL_OK = False

try:
    import trimesh;                     TRIMESH_OK = True
except ImportError:                     TRIMESH_OK = False

# ── Configuration ──────────────────────────────────────────────────────────────
# ── Per-machine settings (aria_user.json is never shipped)  # ARIA_GENERIC
def _aria_user_cfg():
    try:
        _p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aria_user.json")
        with open(_p, "r", encoding="utf-8") as _f:
            return json.load(_f)
    except Exception:
        return {}
_ARIA_USER = _aria_user_cfg()
USER_NAME   = _ARIA_USER.get("user_name") or "there"
qwen_HOST = "http://localhost:11434"
qwen_URL  = f"{qwen_HOST}/api/chat"
qwen_TAGS = f"{qwen_HOST}/api/tags"
BASE_DIR    = os.path.dirname(os.path.abspath(__file__))

SESSIONS_DIR  = os.path.join(BASE_DIR, "sessions")
DB_PATH       = os.path.join(BASE_DIR, "aria.db")
MASTER_PATH   = os.path.join(BASE_DIR, "master.json")
LOGS_DIR      = os.path.join(BASE_DIR, "logs")
BRAIN_DIR     = os.path.join(BASE_DIR, "brain", "embeddings")
MODULES_DIR   = os.path.join(BASE_DIR, "modules")
VAULT_DIR     = os.path.join(BASE_DIR, "vault")
SECURITY_DIR  = os.path.join(BASE_DIR, "security")
VAULT_CFG     = os.path.join(SECURITY_DIR, "vault.cfg")
VAULT_SMTP    = ("smtp-mail.outlook.com", 587)
VAULT_SENDER  = _ARIA_USER.get("vault_sender", "")
VAULT_RECIP   = _ARIA_USER.get("vault_recipient", "")
SELF_PROG_DIR = os.path.join(BASE_DIR, "logs", "self_programming")
STAGING_DIR   = os.path.join(BASE_DIR, "sandbox", "staging")
TESTING_DIR   = os.path.join(BASE_DIR, "sandbox", "testing")
RESEARCH_DST  = os.path.join(BASE_DIR, "research", "distilled")
PROJECTS_DIR  = os.path.join(BASE_DIR, "projects")
DOWNLOADS_DIR = os.path.join(BASE_DIR, "downloads")
PASTED_DIR    = os.path.join(BASE_DIR, "pasted_screenshots")
ICON_PATH     = os.path.join(BASE_DIR, "aria_icon.ico")

import ctypes
from ctypes import wintypes

for d in [SESSIONS_DIR, LOGS_DIR, BRAIN_DIR, MODULES_DIR, VAULT_DIR,
          SECURITY_DIR, SELF_PROG_DIR, STAGING_DIR, TESTING_DIR, RESEARCH_DST,
          PROJECTS_DIR, DOWNLOADS_DIR,
          os.path.join(BASE_DIR, "studio_output"),    # primary video output dir
          os.path.join(BASE_DIR, "studio", "videos")]: # legacy alt dir
    os.makedirs(d, exist_ok=True)



# ── Colours  (Claude-light theme — warm paper aesthetic) ────────────────────────
# Light, warm, minimal — mirrors the Claude chat interface. Media surfaces
# (3D canvas, video, code editors) deliberately stay dark for readability.
BG_MAIN="#F5F4EF"; BG_HEADER="#EDECE6"; BG_INPUT="#FFFFFF"
BG_CODE="#1e1b18"; BG_CARD="#FFFFFF"; BG_SIDE="#EDECE6"
CYAN="#C96442"; AMBER="#B8842A"; GREEN="#3C8C5A"
PURPLE="#8A6FA8"; ORANGE="#C2703D"; TEXT="#2D2A26"
TEXT_DIM="#6B6862"; TEXT_HI="#1A1815"; BORDER="#E3E1D9"; ERR="#C0392B"
# Syntax colours stay on a dark code background (light-on-dark = readable code)
SYN={"kw":"#ff79c6","str":"#f1fa8c","cmt":"#7a8290","fn":"#50fa7b",
     "cls":"#8be9fd","num":"#8A6FA8","op":"#ff79c6","dflt":"#f0f0ea"}
LEVEL_COL={"SEARCH":CYAN,"FETCH":"#3C8C5A","SCORE":"#B8842A","DISTIL":PURPLE,
           "STORE":GREEN,"SKIP":ORANGE,"WARN":ORANGE,"ERROR":ERR,"DONE":GREEN,"INFO":TEXT_DIM}
# Strict visual triggers - only clearly visual topics
VISUAL_TRIGGERS=[
    "what does it look like","show me what it looks like",
    "woodworking joint","furniture design","circuit diagram",
    "interior design","room design","product image",
    "logo design","hairstyle","fashion style",
    "plant species","flower type","animal breed"]
SEED_ID="aria_general_seed_v1"
SEED_CONTENT=(f"{USER_NAME} is the owner of this ARIA instance. "
    "ARIA is a personal AI assistant running locally. "
    "ARIA learns about projects and priorities through conversation.")
ctk.set_appearance_mode("light")

# ── UI accessibility settings (high contrast + scale), read once at startup ───────────────────────
def _aria_ui_load():
    import json as _j
    try:
        with open(os.path.join(BASE_DIR, "aria_ui_settings.json"), encoding="utf-8") as _f:
            _d = _j.load(_f)
        return _d if isinstance(_d, dict) else {}
    except Exception:
        return {}


def _aria_ui_save(d):
    import json as _j
    with open(os.path.join(BASE_DIR, "aria_ui_settings.json"), "w", encoding="utf-8") as _f:
        _j.dump(d, _f, indent=2)


_ARIA_UI_SETTINGS = _aria_ui_load()
_ARIA_THEME_NAMES = ("default", "white", "dark")
_ARIA_COLOUR_LABELS = [
    ("BG_MAIN", "Main background"), ("BG_HEADER", "Header bar"), ("BG_INPUT", "Input boxes"),
    ("BG_CARD", "Cards and panels"), ("BG_SIDE", "Sidebar"), ("TEXT", "Text"), ("TEXT_DIM", "Dim text"),
    ("TEXT_HI", "Headings"), ("BORDER", "Borders"), ("CYAN", "Accent (buttons, titles)"),
    ("GREEN", "Success green"), ("AMBER", "Warning"), ("ERR", "Error")]
_ARIA_COLOUR_ALIASES = {"BACKGROUND": "BG_MAIN", "BG": "BG_MAIN", "HEADER": "BG_HEADER", "INPUT": "BG_INPUT",
                        "CARD": "BG_CARD", "PANEL": "BG_CARD", "SIDEBAR": "BG_SIDE", "SIDE": "BG_SIDE",
                        "DIM": "TEXT_DIM", "HEADING": "TEXT_HI", "HIGHLIGHT": "TEXT_HI",
                        "ACCENT": "CYAN", "BUTTON": "CYAN", "ERROR": "ERR", "SUCCESS": "GREEN", "WARNING": "AMBER"}
_ARIA_THEME = _ARIA_UI_SETTINGS.get("theme") or ("dark" if _ARIA_UI_SETTINGS.get("high_contrast") else "default")
if _ARIA_THEME not in _ARIA_THEME_NAMES:
    _ARIA_THEME = "default"
if _ARIA_THEME == "dark":
    ctk.set_appearance_mode("dark")
    BG_MAIN = "#000000"; BG_HEADER = "#000000"; BG_INPUT = "#000000"
    BG_CODE = "#000000"; BG_CARD = "#0B0B0B"; BG_SIDE = "#000000"
    CYAN = "#00E5FF"; AMBER = "#FFD400"; GREEN = "#00FF66"
    PURPLE = "#E0A8FF"; ORANGE = "#FF9A3C"; TEXT = "#FFFFFF"
    TEXT_DIM = "#E6E6E6"; TEXT_HI = "#FFFF00"; BORDER = "#FFFFFF"; ERR = "#FF6B6B"
    SYN = {"kw": "#FF8CF0", "str": "#FFFF66", "cmt": "#C8C8C8", "fn": "#66FF99",
           "cls": "#66F0FF", "num": "#E0A8FF", "op": "#FF8CF0", "dflt": "#FFFFFF"}
elif _ARIA_THEME == "white":
    ctk.set_appearance_mode("light")
    BG_MAIN = "#FFFFFF"; BG_HEADER = "#FFFFFF"; BG_INPUT = "#FFFFFF"
    BG_CARD = "#FFFFFF"; BG_SIDE = "#F4F4F4"
    CYAN = "#0B4DBF"; AMBER = "#8A5A00"; GREEN = "#006B2E"
    PURPLE = "#5B2A9E"; ORANGE = "#B34700"; TEXT = "#000000"
    TEXT_DIM = "#262626"; TEXT_HI = "#000000"; BORDER = "#000000"; ERR = "#B00020"
for _k, _v in (_ARIA_UI_SETTINGS.get("colors") or {}).items():
    if _k in dict(_ARIA_COLOUR_LABELS) and isinstance(_v, str) and re.match(r"^#[0-9a-fA-F]{6}$", _v):
        globals()[_k] = _v
if _ARIA_THEME != "default" or _ARIA_UI_SETTINGS.get("colors"):
    LEVEL_COL = {"SEARCH": CYAN, "FETCH": GREEN, "SCORE": AMBER, "DISTIL": PURPLE,
                 "STORE": GREEN, "SKIP": ORANGE, "WARN": ORANGE, "ERROR": ERR,
                 "DONE": GREEN, "INFO": TEXT_DIM}


def _aria_colour_dialog(parent):
    """Colour picker window: click a swatch to choose, Save writes aria_ui_settings.json (applies on restart)."""
    from tkinter import colorchooser
    win = ctk.CTkToplevel(parent)
    win.title("ARIA colours"); win.geometry("480x720"); win.attributes("-topmost", True)  # picker-fits-screen
    st = _aria_ui_load(); cols = dict(st.get("colors") or {})
    g = globals(); btns = {}
    ctk.CTkLabel(win, text="Click a swatch to choose a colour", font=("Segoe UI", 14, "bold")).pack(pady=(12, 6))
    box = ctk.CTkScrollableFrame(win, width=420, height=300); box.pack(padx=12, pady=4, fill="both", expand=True)
    def pick(key):
        cur = cols.get(key) or g.get(key, "#FFFFFF")
        res = colorchooser.askcolor(color=cur, parent=win, title=dict(_ARIA_COLOUR_LABELS)[key])
        if res and res[1]:
            cols[key] = res[1].upper(); btns[key].configure(bg=cols[key])  # swatch-tk-label
    for key, label in _ARIA_COLOUR_LABELS:
        row = ctk.CTkFrame(box, fg_color="transparent"); row.pack(fill="x", pady=3)
        ctk.CTkLabel(row, text=label, width=230, anchor="w").pack(side="left", padx=6)
        cur = cols.get(key) or g.get(key, "#FFFFFF")
        import tkinter as _tk
        b = _tk.Label(row, text="", width=12, height=1, bg=cur, relief="solid", bd=2, cursor="hand2")
        b.bind("<Button-1>", lambda e, k=key: pick(k)); b.pack(side="left"); btns[key] = b
    msg = ctk.CTkLabel(win, text=""); msg.pack(pady=4)
    def save():
        st2 = _aria_ui_load(); st2["colors"] = cols; _aria_ui_save(st2)
        msg.configure(text="Saved. Close and reopen ARIA to apply.")
    def reset():
        st2 = _aria_ui_load(); st2.pop("colors", None); _aria_ui_save(st2); cols.clear()
        msg.configure(text="Colours reset. Close and reopen ARIA to apply.")
    bar = ctk.CTkFrame(win, fg_color="transparent"); bar.pack(pady=8)
    ctk.CTkButton(bar, text="Save", width=110, command=save).pack(side="left", padx=6)
    ctk.CTkButton(bar, text="Reset all", width=110, command=reset).pack(side="left", padx=6)
    ctk.CTkButton(bar, text="Close", width=110, command=win.destroy).pack(side="left", padx=6)
    return win


if _ARIA_THEME in ("dark", "white"):
    def _aria_hc_lum(h):
        r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    def _aria_hc_fix(kw):
        _hexre = re.compile(r"^#[0-9a-fA-F]{6}$")
        _dark = (_ARIA_THEME == "dark")
        _fills = ("fg_color", "hover_color", "button_color", "button_hover_color", "dropdown_fg_color",
                  "dropdown_hover_color", "selected_color", "selected_hover_color",
                  "unselected_color", "unselected_hover_color",
                  "segmented_button_selected_color", "segmented_button_selected_hover_color",
                  "segmented_button_unselected_color", "segmented_button_unselected_hover_color")
        for _k in _fills:
            _v = kw.get(_k)
            if isinstance(_v, str) and _hexre.match(_v) and _dark and _aria_hc_lum(_v) >= 0.85:
                kw[_k] = "#333333" if "hover" in _k else "#1C1C1C"
            elif isinstance(_v, str) and _hexre.match(_v) and not _dark and 0.55 <= _aria_hc_lum(_v) < 0.85:
                kw[_k] = "#D8D8D8" if "hover" in _k else "#FFFFFF"   # mid-light tints -> clean white
        if not _dark:  # ARIA_TABFIX: black selected tab + black text was unreadable
            for _k in ("selected_color", "segmented_button_selected_color"):
                _v = kw.get(_k)
                if isinstance(_v, str) and _hexre.match(_v) and _aria_hc_lum(_v) < 0.5:
                    kw[_k] = "#BFD3F7"
            for _k in ("selected_hover_color", "segmented_button_selected_hover_color"):
                _v = kw.get(_k)
                if isinstance(_v, str) and _hexre.match(_v) and _aria_hc_lum(_v) < 0.5:
                    kw[_k] = "#A9C2F0"
            for _k in ("unselected_hover_color", "segmented_button_unselected_hover_color"):
                _v = kw.get(_k)
                if isinstance(_v, str) and _hexre.match(_v) and _aria_hc_lum(_v) < 0.5:
                    kw[_k] = "#E0E0E0"
        _t = kw.get("text_color"); _bg = kw.get("fg_color")
        _bgl = _aria_hc_lum(_bg) if isinstance(_bg, str) and _hexre.match(_bg) else None
        if isinstance(_t, str) and _hexre.match(_t):
            if _dark:
                if _bgl is not None and _bgl >= 0.5:
                    kw["text_color"] = "#000000"
                elif _aria_hc_lum(_t) < 0.55:
                    _c = [int(_t[i:i + 2], 16) for i in (1, 3, 5)]
                    kw["text_color"] = "#%02X%02X%02X" % tuple(int(x + (255 - x) * 0.7) for x in _c)
            else:
                if _bgl is not None and _bgl < 0.5:
                    kw["text_color"] = "#FFFFFF"
                elif _aria_hc_lum(_t) >= 0.55:
                    kw["text_color"] = "#000000"
        return kw

    def _aria_hc_wrap(_cls):
        _oi = _cls.__init__
        def _init(self, *a, **kw):
            _aria_hc_fix(kw); _oi(self, *a, **kw)
        _cls.__init__ = _init
        _oc = _cls.configure
        def _conf(self, *a, **kw):
            _aria_hc_fix(kw); return _oc(self, *a, **kw)
        _cls.configure = _conf

    for _n in ("CTkButton", "CTkLabel", "CTkFrame", "CTkScrollableFrame", "CTkEntry", "CTkTextbox",
               "CTkOptionMenu", "CTkComboBox", "CTkSegmentedButton", "CTkSwitch", "CTkCheckBox",
               "CTkRadioButton", "CTkTabview", "CTkToplevel"):
        try:
            _aria_hc_wrap(getattr(ctk, _n))
        except Exception as _e:
            print(f"[ARIA] theme wrap skipped for {_n}: {_e}")


def _aria_capabilities_window(app):
    """Window listing the capability registry with filter, rollback and audit trail."""
    from tkinter import messagebox
    aut = getattr(app, "autonomy", None)
    if aut is None:
        raise RuntimeError("the capability registry is not available (autonomy module failed to load)")
    win = ctk.CTkToplevel(app)
    win.title("ARIA capabilities"); win.geometry("820x680"); win.attributes("-topmost", True)
    state = {"kind": "all"}
    head = ctk.CTkFrame(win, fg_color="transparent"); head.pack(fill="x", padx=12, pady=(12, 4))
    ctk.CTkLabel(head, text="What ARIA has installed and wired up", font=("Segoe UI", 15, "bold")).pack(side="left")
    info = ctk.CTkLabel(win, text="", anchor="w"); info.pack(fill="x", padx=14)
    seg = ctk.CTkSegmentedButton(win, values=["all", "package", "module", "skill", "connector"],
                                 command=lambda v: (state.update(kind=v), refresh()))
    seg.set("all"); seg.pack(padx=12, pady=6)
    box = ctk.CTkScrollableFrame(win, width=780, height=300); box.pack(padx=12, pady=4, fill="both", expand=True)
    ctk.CTkLabel(win, text="Recent activity", font=("Segoe UI", 12, "bold"), anchor="w").pack(fill="x", padx=14)
    log = ctk.CTkTextbox(win, height=130); log.pack(padx=12, pady=(2, 8), fill="x")
    def rollback(kind, name):
        if not messagebox.askyesno("Roll back", f"Roll back {kind} '{name}'?\n"
                                   "A module goes back to its previous version (or is removed); a package is uninstalled.",
                                   parent=win):
            return
        try:
            r = aut.rollback(kind, name); msg = r.message
        except Exception as e:
            msg = f"Roll back failed: {e}"
        refresh(msg)
    def refresh(keep=None):
        for w in box.winfo_children():
            w.destroy()
        try:
            rows = aut.reg.list(None if state["kind"] == "all" else state["kind"])
            audit = aut.reg.audit(15)
        except Exception as e:
            info.configure(text=f"Could not read the registry: {e}"); return
        if not rows:
            ctk.CTkLabel(box, text="Nothing registered yet. Ask ARIA to build a program, install a library, or write a module.").pack(pady=20)
        hdr = ctk.CTkFrame(box, fg_color="transparent"); hdr.pack(fill="x")
        for txt, w in (("Kind", 80), ("Name", 230), ("Version", 90), ("Status", 80), ("Updated", 160)):
            ctk.CTkLabel(hdr, text=txt, width=w, anchor="w", font=("Segoe UI", 11, "bold")).pack(side="left", padx=2)
        for r in rows:
            row = ctk.CTkFrame(box, fg_color="transparent"); row.pack(fill="x", pady=1)
            for txt, w in ((r["kind"], 80), (r["name"], 230), (r["version"] or "-", 90), (r["status"], 80), (r["updated"], 160)):
                ctk.CTkLabel(row, text=str(txt), width=w, anchor="w").pack(side="left", padx=2)
            if r["kind"] in ("module", "package") and r["status"] != "removed":
                ctk.CTkButton(row, text="Roll back", width=80, height=24,
                              command=lambda k=r["kind"], n=r["name"]: rollback(k, n)).pack(side="left", padx=4)
        n = len(rows)
        info.configure(text=keep or f"{n} item{'s' if n != 1 else ''} shown")
        log.configure(state="normal"); log.delete("1.0", "end")
        for a in audit:
            log.insert("end", f"{a['ts']}  {a['action']:<12} {a['target']:<24} {a['outcome']}\n")
        log.configure(state="disabled")
    ctk.CTkButton(head, text="Refresh", width=80, command=lambda: refresh()).pack(side="right")
    refresh()
    return win


_ARIA_UPD_OK_EXT = (".py", ".bat", ".txt", ".md", ".json", ".cfg", ".ini")


def _aria_upd_dirs():
    d = [BASE_DIR]
    dl = os.path.join(os.path.expanduser("~"), "Downloads")
    if os.path.isdir(dl):
        d.append(dl)
    return d


def _aria_upd_state():
    import json as _j
    p = os.path.join(BASE_DIR, "logs", "aria_updates_done.json")
    try:
        with open(p, encoding="utf-8") as f:
            return _j.load(f), p
    except Exception:
        return None, p


def _aria_upd_key(path):
    st = os.stat(path)
    return f"{os.path.basename(path)}|{st.st_size}|{int(st.st_mtime)}"


def _aria_upd_candidates():
    import time as _t
    out = []
    for d in _aria_upd_dirs():
        try:
            for n in os.listdir(d):
                if n.startswith("ARIA_") and n.lower().endswith(".zip"):
                    p = os.path.join(d, n)
                    if os.path.isfile(p) and _t.time() - os.stat(p).st_mtime > 4:   # finished downloading
                        out.append(p)
        except Exception:
            pass
    return out


def _aria_upd_validate(zp):
    import zipfile as _z
    try:
        with _z.ZipFile(zp) as z:
            if z.testzip():
                return False, "the zip is damaged"
            names = [n for n in z.namelist() if not n.endswith("/")]
            for n in names:
                if n.startswith(("/", "\\")) or ".." in n.replace("\\", "/").split("/") or ":" in n:
                    return False, f"unsafe path in zip: {n}"
                if not n.lower().endswith(_ARIA_UPD_OK_EXT):
                    return False, f"file type not allowed in an update: {n}"
            bats = [n for n in names if os.path.basename(n).lower().startswith("install_") and n.lower().endswith(".bat")]
            if not bats:
                return False, "no install_*.bat inside"
            return True, sorted(bats, key=len)[0]
    except Exception as e:
        return False, f"cannot read zip: {e}"


def _aria_upd_apply(zp):
    """Returns (ok, summary, output_tail). Never raises."""
    import zipfile as _z, subprocess as _sp, datetime as _dt
    name = os.path.basename(zp)
    ok, info = _aria_upd_validate(zp)
    if not ok:
        return False, f"{name}: refused - {info}", ""
    try:
        with _z.ZipFile(zp) as z:
            z.extractall(BASE_DIR)
        bat = os.path.join(BASE_DIR, *info.replace("\\", "/").split("/"))
        r = _sp.run(["cmd", "/c", "call", bat], cwd=os.path.dirname(bat), stdin=_sp.DEVNULL,
                    stdout=_sp.PIPE, stderr=_sp.STDOUT, timeout=900,
                    creationflags=0x08000000 if os.name == "nt" else 0)
        out = (r.stdout or b"").decode("utf-8", "replace")
        bad = any(w in out for w in ("ABORT", "Traceback", "NOT created", "Error:", "could not", "Could not"))
        good = r.returncode == 0 and not bad and "FINAL CHECK" in out
        tail = out[-3000:]
        try:
            os.makedirs(os.path.join(BASE_DIR, "logs"), exist_ok=True)
            with open(os.path.join(BASE_DIR, "logs", "aria_updates.log"), "a", encoding="utf-8") as f:
                f.write(f"\n=== {_dt.datetime.now().isoformat(timespec='seconds')} {name} ok={good} rc={r.returncode}\n{tail}\n")
        except Exception:
            pass
        if good:
            return True, f"{name}: applied.", tail
        return False, f"{name}: the installer reported a problem (rc={r.returncode}).", tail
    except Exception as e:
        return False, f"{name}: failed - {e}", ""


def _aria_upd_run_once(app):
    """Worker thread: apply every new update zip, queue chat messages for the main thread."""
    import json as _j
    done, sp = _aria_upd_state()
    cands = _aria_upd_candidates()
    if done is None:                      # first ever run: remember what is already here, apply nothing
        os.makedirs(os.path.dirname(sp), exist_ok=True)
        with open(sp, "w", encoding="utf-8") as f:
            _j.dump([_aria_upd_key(p) for p in cands], f)
        return
    for zp in cands:
        k = _aria_upd_key(zp)
        if k in done:
            continue
        done.append(k)
        with open(sp, "w", encoding="utf-8") as f:
            _j.dump(done, f)
        app._upd_q.append(("start", os.path.basename(zp), ""))
        ok, summary, tail = _aria_upd_apply(zp)
        if ok:
            app._upd_q.append(("ok", summary, tail))
        else:
            try:
                with open(os.path.join(BASE_DIR, "aria_update_report.txt"), "w", encoding="utf-8") as f:
                    f.write(summary + "\n\n" + tail)
            except Exception:
                pass
            app._upd_q.append(("fail", summary, tail))


def _aria_updater_start(app):
    app._upd_q = []; app._upd_busy = False; app._upd_force = False
    def work():
        try:
            _aria_upd_run_once(app)
        except Exception as e:
            app._upd_q.append(("fail", f"update check failed: {e}", ""))
        finally:
            app._upd_busy = False
    def tick():
        try:
            while app._upd_q:
                kind, msg, tail = app._upd_q.pop(0)
                if kind == "start":
                    text = f"Update {msg} found - applying it now."
                elif kind == "ok":
                    text = msg + " Close and reopen ARIA to use it."
                else:
                    text = (msg + " I saved the details in aria_update_report.txt in my folder - "
                            "tell Claude and it will guide the fix.")
                app._chat_write("ARIA", "aria_name"); app._chat_write(text, "aria_msg")
            if not app._upd_busy and (app._upd_force or _aria_ui_load().get("auto_updates", True)):
                app._upd_force = False; app._upd_busy = True
                threading.Thread(target=work, daemon=True).start()
        except Exception as e:
            print(f"[ARIA] update inbox: {e}")
        app.after(10000, tick)
    tick()


def _aria_apply_scale(win):
    """Called right after the main window exists, before any widget is built."""
    try:
        s = _ARIA_UI_SETTINGS.get("scale", "auto")
        if s in (None, "auto"):
            try:
                dpi = float(win._get_window_scaling())
            except Exception:
                dpi = 1.0
            logical_h = win.winfo_screenheight() / (dpi or 1.0)
            s = round(min(1.4, max(1.0, logical_h / 1080.0)) * 20) / 20.0
        s = min(1.6, max(0.8, float(s)))
        if abs(s - 1.0) >= 0.05:
            ctk.set_widget_scaling(s)
            print(f"[ARIA] UI scale {s}")
    except Exception as _e:
        print(f"[ARIA] UI scale skipped: {_e}")

# ── Load ARIA capability modules from <BASE_DIR>\modules\ ────────────────────
# (BASE_DIR is wherever this .py file actually lives — no hardcoded drive,
# so copying/moving the whole ARIA folder to a different drive or path
# just works.)
import sys as _sys
_MODULES_PATH = MODULES_DIR
if _MODULES_PATH not in _sys.path:
    _sys.path.insert(0, _MODULES_PATH)
if BASE_DIR not in _sys.path:
    _sys.path.insert(0, BASE_DIR)

# WHICH COPY WINS — read this before "fixing" any aria_*.py file.
# Python already puts THIS script's folder (BASE_DIR) at sys.path[0], so
# the `if BASE_DIR not in _sys.path` guard above never fires and modules\
# stays ahead of it. Several aria_* modules exist in BOTH BASE_DIR and
# modules\, so for those the modules\ copy is the one that actually runs
# and the BASE_DIR copy is dead code. That has silently swallowed real
# fixes (edited in BASE_DIR, never took effect, symptom unchanged).
# The banner below prints the resolved path of every duplicated module at
# startup so the ambiguity is always visible instead of costing a day.
_DUPLICATED = ("aria_motion", "aria_studio", "aria_agent", "aria_security",
               "aria_vision", "aria_model_viewer", "aria_expansion",
               "aria_code_manager", "aria_code_manager_gui")


def _report_module_sources():
    import importlib.util as _ilu
    rows = []
    for _m in _DUPLICATED:
        try:
            _s = _ilu.find_spec(_m)
            _p = getattr(_s, "origin", None) if _s else None
        except Exception:
            _p = None
        if _p:
            _where = "modules\\" if (os.sep + "modules" + os.sep) in _p \
                else "BASE_DIR "
            _dup = os.path.exists(os.path.join(BASE_DIR, _m + ".py")) and \
                os.path.exists(os.path.join(MODULES_DIR, _m + ".py"))
            rows.append((_m, _where, "DUPLICATED" if _dup else ""))
    if not rows:
        return
    _lines = ["[ARIA] module sources (for duplicated files, the listed copy "
              "is the one that RUNS — the other is dead code):"]
    for _m, _w, _d in rows:
        _lines.append(f"[ARIA]   {_m:<22} {_w} {_d}")
    for _l in _lines:
        print(_l)
    # ARIA is launched with pythonw.exe (no console), so the print above is
    # invisible in normal use — persist it where it can actually be read.
    try:
        import datetime as _dt
        with open(os.path.join(BASE_DIR, "module_sources.log"), "w") as _fh:
            _fh.write(_dt.datetime.now().isoformat(timespec="seconds") + "\n")
            _fh.write("\n".join(_lines) + "\n")
    except Exception:
        pass


try:
    _report_module_sources()
except Exception as _e:
    print(f"[ARIA] module-source report skipped: {_e}")

# Vision Engine
try:
    from aria_vision import VisionEngine as _VisionEngine
    VISION_OK = True
    print("[ARIA] Vision engine loaded (LLaVA)")
except ImportError:
    VISION_OK = False
    print("[ARIA] Vision engine not found — copy aria_vision.py to the ARIA folder\\modules\\")

# Studio (image gen, video, reports)
try:
    from aria_studio import ImageGenerator as _ImageGenerator
    from aria_studio import VideoCreator   as _VideoCreator
    from aria_studio import ReportGenerator as _ReportGenerator
    STUDIO_OK = True
    print("[ARIA] Studio loaded (image/video/reports)")
except ImportError:
    STUDIO_OK = False
    print("[ARIA] Studio not found — copy aria_studio.py to the ARIA folder\\modules\\")

# Self-Expansion Engine
try:
    from aria_expansion import SelfExpansionEngine as _SelfExpansionEngine
    EXPANSION_OK = True
    print("[ARIA] Self-expansion engine loaded")
except ImportError:
    EXPANSION_OK = False
    print("[ARIA] Expansion engine not found — copy aria_expansion.py to the ARIA folder\\modules\\")

# Chat Store (SQLite catalogue + resume)
try:
    from aria_store import ChatStore
    STORE_OK = True
    print("[ARIA] Chat store loaded (SQLite)")
except Exception as _e:
    STORE_OK = False
    print(f"[ARIA] Chat store unavailable — copy aria_store.py to the ARIA folder\\modules\\ ({_e})")

# Master password auth
try:
    from aria_auth import MasterAuth
    AUTH_OK = True
except Exception as _e:
    AUTH_OK = False
    print(f"[ARIA] Auth module unavailable — copy aria_auth.py to the ARIA folder\\modules\\ ({_e})")

# Security Engine
try:
    from aria_security import ARIASecurityEngine as _ARIASecurityEngine
    SECURITY_OK = True
    print("[ARIA] Security engine loaded")
except ImportError:
    SECURITY_OK = False
    print("[ARIA] Security engine not found — copy aria_security.py to the ARIA folder\\modules\\")

# ── Model detection ────────────────────────────────────────────────────────────
def detect_model():
    PRIORITY=["llama3.1:8b","llama3.1","llama3:13b","llama3:8b","llama3","mistral","phi3"]
    try:
        r=requests.get(qwen_TAGS,timeout=5)
        available=[m["name"] for m in r.json().get("models",[])]
        print(f"[ARIA] Models: {available}")
        for pref in PRIORITY:
            for name in available:
                if pref.lower() in name.lower():
                    print(f"[ARIA] Using: {name}"); return name
        if available: return available[0]
    except Exception as e: print(f"[ARIA] Model detect: {e}")
    return "llama3.1:8b"

MODEL = detect_model()

# Explicit generation options for every Ollama call. Previously NO options
# dict was ever sent, meaning every request silently ran on Ollama's bare
# default context window (commonly 2048-4096 tokens) regardless of what the
# model actually supports. Combined with an unbounded self.history and a
# ~2800-token system prompt, that caused context overflow on long sessions —
# llama.cpp's context-shifting evicts the OLDEST tokens first, which is the
# system prompt (it sits at messages[0]), so ARIA would silently lose its own
# anti-hallucination rules the longer a session ran. num_ctx=8192 gives the
# system prompt + several turns of history headroom without requiring more
# RAM than a typical 8B/13B local model already needs. temperature=0.5 keeps
# factual/capability answers more grounded than Ollama's 0.8 default while
# still leaving room for natural conversation.
# Found live on 24/07/2026: num_ctx=8192 was sized for ordinary chat, but
# real usage now includes uploading multi-hundred-line source files and
# asking for a complete rewrite. video_grabber.py alone is ~5,300 tokens;
# add the ~2,800-token system prompt and a same-size generated reply and
# 8192 has no room left — the model would be forced to cut its own output
# short structurally, independent of whether it "wanted" to finish. Raised
# to 32768 (qwen2.5-coder's native context) so a real file plus a real
# full-length reply both fit. Larger context costs more RAM/compute per
# turn on this CPU-only machine — a real trade-off, but correctness on
# large-file edits was the explicit priority here.

# repeat_penalty / num_predict added 24/07/2026 after a live failure: asked
# to continue a stalled multi-file feature in a long-history chat, the model
# finished project_file_manager.py and main_app.py cleanly, then — with no
# new user turn — started regenerating main_app.py from scratch verbatim,
# then project_file_manager.py again, looping for 10+ minutes until the
# process was killed. Ollama's defaults (repeat_penalty 1.1, num_predict
# unbounded) weren't enough to stop an 8B model degenerating over a very
# long single response on top of a large accumulated context. num_predict
# caps any one response so a loop can't run forever even if it starts;
# repeat_penalty bumped from Ollama's default makes the loop itself less
# likely. See the in-stream repetition guard in _stream() for the second,
# detection-based layer of this fix.
OLLAMA_OPTIONS = {"num_ctx": 32768, "temperature": 0.5,
                   "repeat_penalty": 1.3, "num_predict": 12000}

# Found live on 24/07/2026 testing a 10,356-line file: "always output the
# complete file" is mathematically impossible past a certain size — the
# model has to regenerate every unchanged line as well as the new ones, and
# a large file's OWN content plus an equally large regenerated reply won't
# both fit in any reasonable context window. Below this line-count
# threshold, full-file rewrite keeps working fine (proven live up to 291
# lines). Above it, ARIA is instead asked for a surgical SEARCH/REPLACE
# diff — she only has to emit the few lines that actually change, and the
# real file (read fresh from disk) gets patched in Python, not regenerated
# by the model. This is the same mechanism aria_agent.py already uses
# successfully for its own self-edits.
LARGE_FILE_LINE_THRESHOLD = 150

# ══════════════════════════════════════════════════════════════════════════════
# FILE READER
# ══════════════════════════════════════════════════════════════════════════════
class FileReader:
    SUPPORTED = [".pdf",".docx",".xlsx",".xls",".csv",".txt",".md",
                 ".py",".js",".html",".css",".json",".xml",".yaml",".yml"]

    def read(self, filepath):
        ext=os.path.splitext(filepath)[1].lower()
        if ext==".pdf":         return self._pdf(filepath)
        elif ext in(".docx",".doc"): return self._docx(filepath)
        elif ext in(".xlsx",".xls"): return self._excel(filepath)
        elif ext==".csv":       return self._csv(filepath)
        elif ext in self.SUPPORTED: return self._text(filepath)
        else: return f"File type {ext} not supported for reading."

    def _pdf(self,path):
        if not PDF_OK: return "pdfplumber not installed — pip install pdfplumber"
        try:
            with pdfplumber.open(path) as pdf:
                return "\n".join(p.extract_text() or "" for p in pdf.pages)[:12000]
        except Exception as e: return f"PDF read error: {e}"

    def _docx(self,path):
        if not DOCX_OK: return "python-docx not installed — pip install python-docx"
        try:
            doc=Document(path)
            return "\n".join(p.text for p in doc.paragraphs if p.text)[:12000]
        except Exception as e: return f"DOCX read error: {e}"

    def _excel(self,path):
        if not PANDAS_OK: return "pandas not installed — pip install pandas openpyxl"
        try:
            df=pd.read_excel(path,sheet_name=None)
            out=""
            for name,sheet in df.items():
                out+=f"\n[Sheet: {name}]\n{sheet.to_string()}\n"
            return out[:12000]
        except Exception as e: return f"Excel read error: {e}"

    def _csv(self,path):
        if not PANDAS_OK: return "pandas not installed — pip install pandas"
        try: return pd.read_csv(path).to_string()[:12000]
        except Exception as e: return f"CSV read error: {e}"

    def _text(self,path):
        try:
            with open(path,"r",encoding="utf-8",errors="ignore") as f:
                return f.read()[:12000]
        except Exception as e: return f"Text read error: {e}"

# ══════════════════════════════════════════════════════════════════════════════
# ENHANCED SCRAPER  (waterfall: trafilatura → requests → newspaper3k → selenium)
# ══════════════════════════════════════════════════════════════════════════════
class EnhancedScraper:
    UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")

    def fetch(self, url: str) -> str:
        # 1. Trafilatura (best for articles)
        if TRAF_OK:
            try:
                downloaded=trafilatura.fetch_url(url)
                if downloaded:
                    result=trafilatura.extract(downloaded,include_comments=False,
                                               include_tables=True,no_fallback=False)
                    if result and len(result)>300: return result[:5000]
            except: pass

        # 2. Requests + BeautifulSoup
        if BS4_OK:
            try:
                r=requests.get(url,headers={"User-Agent":self.UA},timeout=12)
                soup=BeautifulSoup(r.text,"lxml" if BS4_OK else "html.parser")
                for t in soup(["script","style","nav","footer","header","aside","form","noscript"]):
                    t.decompose()
                text=" ".join(soup.get_text(separator=" ",strip=True).split())
                if len(text)>300: return text[:5000]
            except: pass

        # 3. Newspaper3k
        try:
            from newspaper import Article
            a=Article(url); a.download(); a.parse()
            if a.text and len(a.text)>300: return a.text[:5000]
        except: pass

        # 4. Selenium Chrome headless
        try:
            from selenium import webdriver
            from selenium.webdriver.chrome.options import Options
            from selenium.webdriver.chrome.service import Service
            from webdriver_manager.chrome import ChromeDriverManager
            opts=Options()
            opts.add_argument("--headless=new")
            opts.add_argument("--no-sandbox")
            opts.add_argument("--disable-dev-shm-usage")
            opts.add_argument(f"--user-agent={self.UA}")
            driver=webdriver.Chrome(service=Service(ChromeDriverManager().install()),options=opts)
            driver.get(url); time.sleep(2)
            text=driver.find_element("tag name","body").text
            driver.quit()
            if text and len(text)>300: return text[:5000]
        except Exception as e: print(f"[ARIA] Selenium: {e}")

        # 5. Playwright (final fallback)
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True)
                page=browser.new_page(user_agent=self.UA)
                page.goto(url,timeout=15000); page.wait_for_timeout(2000)
                text=page.evaluate("document.body.innerText")
                browser.close()
                if text and len(text)>300: return text[:5000]
        except Exception as e: print(f"[ARIA] Playwright: {e}")

        return "Could not extract content from this page."

# ══════════════════════════════════════════════════════════════════════════════
# VOICE ENGINE
# ══════════════════════════════════════════════════════════════════════════════
try:
    class SoundDeviceSource(sr.AudioSource):
        """A speech_recognition AudioSource backed by sounddevice (PortAudio),
        so voice input no longer depends on PyAudio (which lacks Python 3.14 wheels)."""
        def __init__(self, samplerate=16000, chunk=1024, device=None):
            self.SAMPLE_RATE = samplerate
            self.SAMPLE_WIDTH = 2          # int16
            self.CHUNK = chunk
            self.device = device
            self.stream = None
            self._sd = None
        def __enter__(self):
            import sounddevice as _sd
            self._sd = _sd.RawInputStream(samplerate=self.SAMPLE_RATE, blocksize=self.CHUNK,
                                          channels=1, dtype="int16", device=self.device)
            self._sd.start()
            outer = self
            class _Reader:
                def read(self, size):
                    data, _ = outer._sd.read(size)
                    return bytes(data)
            self.stream = _Reader()
            return self
        def __exit__(self, *exc):
            try:
                self._sd.stop(); self._sd.close()
            except Exception:
                pass
            self.stream = None; self._sd = None
except NameError:
    SoundDeviceSource = None  # speech_recognition not importable


class VoiceEngine:
    # Five selectable female voices (edge-tts neural). rate/pitch tune the character.
    VOICE_PROFILES = {
        "Sonia \u00b7 UK \u00b7 well-spoken": {"voice": "en-GB-SoniaNeural",    "rate": "-2%", "pitch": "+0Hz"},
        "Aria \u00b7 US \u00b7 smooth":       {"voice": "en-US-AriaNeural",     "rate": "-8%", "pitch": "-3Hz"},
        "Jenny \u00b7 US \u00b7 warm":        {"voice": "en-US-JennyNeural",    "rate": "+0%", "pitch": "+0Hz"},
        "Michelle \u00b7 US \u00b7 soft":     {"voice": "en-US-MichelleNeural", "rate": "-5%", "pitch": "-2Hz"},
        "Natasha \u00b7 AU \u00b7 daring":    {"voice": "en-AU-NatashaNeural",  "rate": "+6%", "pitch": "+1Hz"},
    }
    DEFAULT_VOICE = "Aria \u00b7 US \u00b7 smooth"
    _CFG = os.path.join(BASE_DIR, "voice_config.json")

    def __init__(self):
        self.ok         = SR_OK
        self.use_edge   = EDGE_TTS_OK
        self.tts_ok     = TTS_OK or EDGE_TTS_OK
        self.listening  = False
        self.was_voice  = False
        self._thread    = None
        self.tts_queue  = queue.Queue()
        self.voice_name = self._load_voice()
        if self.tts_ok:
            threading.Thread(target=self._tts_worker, daemon=True).start()

    def _load_voice(self):
        try:
            with open(self._CFG, "r", encoding="utf-8") as f:
                name = json.load(f).get("voice")
            if name in self.VOICE_PROFILES:
                return name
        except Exception:
            pass
        return self.DEFAULT_VOICE

    def set_voice(self, name):
        if name in self.VOICE_PROFILES:
            self.voice_name = name
            try:
                with open(self._CFG, "w", encoding="utf-8") as f:
                    json.dump({"voice": name}, f)
            except Exception:
                pass

    def preview(self):
        """Speak a short sample in the current voice (bypasses the voice-input gate)."""
        if self.tts_ok:
            label = self.voice_name.split("\u00b7")[0].strip()
            self.tts_queue.put(f"Hello, I'm ARIA. This is the {label} voice.")

    def _tts_worker(self):
        engine = None
        if not self.use_edge and TTS_OK:
            try:
                engine = pyttsx3.init()
                engine.setProperty("rate", 165)
                engine.setProperty("volume", 0.9)
                for v in engine.getProperty("voices"):
                    if any(n in v.name.lower() for n in ["zira", "hazel", "female"]):
                        engine.setProperty("voice", v.id)
                        break
            except Exception as e:
                print(f"[ARIA] TTS init: {e}")
        while True:
            text = self.tts_queue.get()
            if text is None:
                break
            clean = re.sub(r"```[\s\S]*?```", "[code block]", text)
            clean = re.sub(r"\*+", "", clean)[:800]
            if not clean.strip():
                continue
            try:
                if self.use_edge:
                    self._speak_edge(clean)
                elif engine is not None:
                    engine.say(clean)
                    engine.runAndWait()
            except Exception as e:
                print(f"[ARIA] TTS: {e}")

    def _speak_edge(self, text):
        import asyncio, tempfile
        prof = self.VOICE_PROFILES.get(self.voice_name, self.VOICE_PROFILES[self.DEFAULT_VOICE])
        out = os.path.join(tempfile.gettempdir(), f"aria_tts_{int(time.time()*1000)}.mp3")
        async def _gen():
            comm = edge_tts.Communicate(text, prof["voice"],
                                        rate=prof["rate"], pitch=prof["pitch"])
            await comm.save(out)
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_gen())
        finally:
            loop.close()
        self._play(out)
        try:
            os.remove(out)
        except Exception:
            pass

    def _play(self, mp3_path):
        if PLAYSOUND_OK:
            try:
                playsound(mp3_path)
                return
            except Exception as e:
                print(f"[ARIA] playsound: {e}")
        if PYGAME_OK:
            try:
                if not pygame.mixer.get_init():
                    pygame.mixer.init()
                pygame.mixer.music.load(mp3_path)
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    time.sleep(0.05)
                pygame.mixer.music.unload()
                return
            except Exception as e:
                print(f"[ARIA] pygame: {e}")
        try:
            os.startfile(mp3_path)
        except Exception:
            pass

    def speak(self, text):
        if self.tts_ok and self.was_voice:
            self.tts_queue.put(text)

    def _make_source(self):
        """Return the right speech_recognition source for the available backend."""
        if SR_BACKEND == "sounddevice" and SoundDeviceSource is not None:
            return SoundDeviceSource(samplerate=16000, chunk=1024)
        return sr.Microphone()   # pyaudio backend (e.g. on Python 3.11)

    def start(self, on_text):
        if not self.ok:
            return False
        try:
            rec = sr.Recognizer()
            rec.dynamic_energy_threshold = True
            rec.pause_threshold = 1.0          # don't cut on natural mid-sentence pauses
            rec.non_speaking_duration = 0.4

            self.listening = True
            self.was_voice = True
            stt_queue = queue.Queue()

            # Recognition worker — transcribes captured audio in parallel so the
            # capture loop never stops listening during the network round-trip
            # (the main cause of dropped words / whole sentences).
            def _recognise_worker():
                while self.listening or not stt_queue.empty():
                    try:
                        audio = stt_queue.get(timeout=0.5)
                    except queue.Empty:
                        continue
                    if audio is None:
                        break
                    try:
                        text = rec.recognize_google(audio)
                        if text and text.strip():
                            on_text(text.strip())
                    except sr.UnknownValueError:
                        pass
                    except sr.RequestError as e:
                        print(f"[ARIA] STT error: {e}")

            def _listen_loop():
                try:
                    with self._make_source() as src:
                        rec.adjust_for_ambient_noise(src, duration=0.8)
                        while self.listening:
                            try:
                                audio = rec.listen(src, timeout=3, phrase_time_limit=20)
                            except sr.WaitTimeoutError:
                                continue
                            if not self.listening:
                                break
                            stt_queue.put(audio)   # hand off, keep listening immediately
                except Exception as e:
                    if self.listening:
                        print(f"[ARIA] Listen error: {e}")
                finally:
                    self.listening = False
                    stt_queue.put(None)

            self._thread = threading.Thread(target=_listen_loop, daemon=True)
            self._thread.start()
            threading.Thread(target=_recognise_worker, daemon=True).start()
            return True

        except Exception as e:
            print(f"[ARIA] Voice start error: {e}")
            return False

    def stop(self):
        self.listening = False


class ProjectManager:
    def __init__(self, memory_client):
        self.client  = memory_client
        self.current = "General"
        self._ensure("General")

    def _safe_name(self,name):
        return re.sub(r"[^\w\s\-]","_",name).strip().replace(" ","_")

    def _ensure(self,name):
        path=self.path(name)
        os.makedirs(os.path.join(path,"files"),exist_ok=True)
        os.makedirs(os.path.join(path,"sessions"),exist_ok=True)
        meta=os.path.join(path,"project.json")
        if not os.path.exists(meta):
            with open(meta,"w") as f:
                json.dump({"name":name,"created":datetime.datetime.now().isoformat(),
                           "description":"","files":[]},f,indent=2)

    def path(self,name=None):
        return os.path.join(PROJECTS_DIR,self._safe_name(name or self.current))

    def files_path(self,name=None):
        return os.path.join(self.path(name or self.current),"files")

    def list_projects(self):
        if not os.path.exists(PROJECTS_DIR): return ["General"]
        return sorted([d for d in os.listdir(PROJECTS_DIR)
                if os.path.isdir(os.path.join(PROJECTS_DIR,d))])

    def create(self,name):
        self._ensure(name); return name

    def switch(self,name):
        self.current=name; self._ensure(name)

    def list_files(self,name=None):
        p=self.files_path(name)
        if not os.path.exists(p): return []
        return sorted(os.listdir(p))

    def add_file(self,src_path,name=None):
        dst=os.path.join(self.files_path(name or self.current),
                         os.path.basename(src_path))
        shutil.copy2(src_path,dst); return dst

    def get_collection(self,name=None):
        if not self.client: return None
        try:
            safe=self._safe_name(name or self.current).lower()[:40]
            return self.client.get_or_create_collection(
                f"proj_{safe}",metadata={"hnsw:space":"cosine"})
        except Exception as e:
            print(f"[ARIA] Project collection error: {e}"); return None

    def store_in_project(self,content,kind="file",name=None):
        col=self.get_collection(name)
        if not col or not content.strip(): return
        try:
            col.add(documents=[content[:6000]],
                metadatas=[{"timestamp":datetime.datetime.now().isoformat(),
                            "type":kind,"project":name or self.current}],
                ids=[str(uuid.uuid4())])
        except Exception as e: print(f"[ARIA] Project store: {e}")

    def search_project(self,query,name=None,n=3):
        col=self.get_collection(name)
        if not col: return []
        try:
            total=col.count()
            if total==0: return []
            r=col.query(query_texts=[query],n_results=min(n,total))
            return [r["documents"][0][i] for i in range(len(r["ids"][0]))]
        except Exception as e: print(f"[ARIA] Project search: {e}"); return []

    def delete_project(self,name):
        if name=="General": return False
        path=self.path(name)
        if os.path.exists(path):
            shutil.rmtree(path)
            if self.current==name: self.current="General"
            return True
        return False

# ══════════════════════════════════════════════════════════════════════════════
# MEMORY MANAGER
# ══════════════════════════════════════════════════════════════════════════════
class MemoryManager:
    def __init__(self):
        self.ok=CHROMA_OK; self.client=self.collection=None
        if not self.ok: return
        try:
            self.client=chromadb.PersistentClient(path=BRAIN_DIR)
            self.collection=self.client.get_or_create_collection(
                "aria_memory",metadata={"hnsw:space":"cosine"})
            self._seed()
        except Exception as e: print(f"[ARIA] Memory: {e}"); self.ok=False

    def _seed(self):
        try:
            if self.collection.get(ids=[SEED_ID]).get("ids"): return
        except: pass
        try:
            self.collection.add(documents=[SEED_CONTENT],
                metadatas=[{"timestamp":datetime.datetime.now().isoformat(),
                            "project":"General","type":"general_seed"}],
                ids=[SEED_ID])
        except Exception as e: print(f"[ARIA] Seed: {e}")

    def store(self,content,project="General",kind="session"):
        if not self.ok or not content.strip(): return None
        try:
            mid=str(uuid.uuid4())
            self.collection.add(documents=[content],
                metadatas=[{"timestamp":datetime.datetime.now().isoformat(),
                            "project":project,"type":kind}],ids=[mid])
            return mid
        except Exception as e: print(f"[ARIA] Store: {e}"); return None

    def search(self,query,n=4):
        if not self.ok: return []
        try:
            total=self.collection.count()
            if total==0: return []
            r=self.collection.query(query_texts=[query],n_results=min(n,total))
            return [{"id":r["ids"][0][i],"content":r["documents"][0][i],
                     "metadata":r["metadatas"][0][i]} for i in range(len(r["ids"][0]))]
        except Exception as e: print(f"[ARIA] Search: {e}"); return []

    def get_all(self):
        if not self.ok: return []
        try:
            raw=self.collection.get()
            out=[{"id":raw["ids"][i],"content":raw["documents"][i],
                  "metadata":raw["metadatas"][i]} for i in range(len(raw["ids"]))]
            return sorted(out,key=lambda x:x["metadata"].get("timestamp",""),reverse=True)
        except Exception as e: print(f"[ARIA] Get all: {e}"); return []

    def delete(self,mid):
        if self.ok:
            try: self.collection.delete(ids=[mid])
            except Exception as e: print(f"[ARIA] Delete: {e}")

    def count(self):
        if not self.ok: return 0
        try: return self.collection.count()
        except: return 0

# ══════════════════════════════════════════════════════════════════════════════
# VAULT MANAGER
# ══════════════════════════════════════════════════════════════════════════════
class VaultManager:
    """
    Secure vault — password stored as SHA-256 hash, never plaintext.
    Email app-password stored Fernet-encrypted with machine-specific key.
    Unlock flow: correct password → 6-digit code to Gmail → open.
    Fallback: password-only if email unavailable.
    Change-password: requires current password + email code.
    """
    def __init__(self):
        self.ok        = CRYPT_OK
        self.key       = None
        self.unlocked  = False
        self._v_code   = None
        self._v_expiry = None
        self._cfg      = {}
        if self.ok: self._load_cfg()

    # ── Config ────────────────────────────────────────────────────────────────
    def _load_cfg(self):
        try:
            if os.path.exists(VAULT_CFG):
                with open(VAULT_CFG,"r",encoding="utf-8") as f:
                    self._cfg = json.load(f)
        except Exception as e: print(f"[ARIA] Vault cfg load: {e}"); self._cfg={}

    def _save_cfg(self):
        try:
            os.makedirs(SECURITY_DIR,exist_ok=True)
            with open(VAULT_CFG,"w",encoding="utf-8") as f:
                json.dump(self._cfg,f,indent=2)
        except Exception as e: print(f"[ARIA] Vault cfg save: {e}")

    def is_setup(self) -> bool:
        return bool(self._cfg.get("setup_complete") and self._cfg.get("vault_pw_hash"))

    # ── Machine key (encrypts email app-password at rest) ─────────────────────
    def _machine_key(self) -> bytes:
        import socket as _s
        seed = _s.gethostname().encode() + uuid.getnode().to_bytes(6,"big") + b"ARIA_VAULT_v1"
        return base64.urlsafe_b64encode(hashlib.sha256(seed).digest())

    def _enc(self,txt:str) -> str:
        return Fernet(self._machine_key()).encrypt(txt.encode()).decode()

    def _dec(self,txt:str) -> str:
        return Fernet(self._machine_key()).decrypt(txt.encode()).decode()

    # ── First-run setup ───────────────────────────────────────────────────────
    def setup(self, password:str) -> bool:
        """Hash password, encrypt app-pw, migrate any old vault items, write cfg."""
        try:
            old_key = base64.urlsafe_b64encode(hashlib.sha256(b"ARIA_NO_LEGACY_KEY").digest())
            new_key = base64.urlsafe_b64encode(hashlib.sha256(password.encode()).digest())
            for fn in os.listdir(VAULT_DIR):
                if not fn.endswith(".vault"): continue
                path = os.path.join(VAULT_DIR,fn)
                try:
                    with open(path,"rb") as f: data=f.read()
                    plain = Fernet(old_key).decrypt(data)
                    with open(path,"wb") as f: f.write(Fernet(new_key).encrypt(plain))
                except Exception: pass
            self._cfg = {
                "vault_pw_hash":    hashlib.sha256(password.encode()).hexdigest(),
                "email_sender":     VAULT_SENDER,
                "email_app_pw_enc": self._enc(_ARIA_USER.get("vault_email_app_password", "")),
                "email_recipient":  VAULT_RECIP,
                "smtp_host":        VAULT_SMTP[0],
                "smtp_port":        VAULT_SMTP[1],
                "setup_complete":   True
            }
            self._save_cfg(); self._log("SETUP","vault"); return True
        except Exception as e: print(f"[ARIA] Vault setup: {e}"); return False

    # ── Password helpers ──────────────────────────────────────────────────────
    def _pw_ok(self,pw:str) -> bool:
        stored = self._cfg.get("vault_pw_hash","")
        return bool(stored and hashlib.sha256(pw.encode()).hexdigest()==stored)

    def _fkey(self,pw:str) -> bytes:
        return base64.urlsafe_b64encode(hashlib.sha256(pw.encode()).digest())

    # ── Email verification ────────────────────────────────────────────────────
    def send_verification_code(self):
        """Send 6-digit code to Gmail. Returns (ok:bool, message:str)."""
        import secrets as _sec, smtplib, ssl as _ssl
        code = str(_sec.randbelow(900000)+100000)
        self._v_code   = code
        self._v_expiry = datetime.datetime.now()+datetime.timedelta(minutes=5)
        try:
            app_pw = self._dec(self._cfg["email_app_pw_enc"])
            ctx    = _ssl.create_default_context()
            with smtplib.SMTP(self._cfg["smtp_host"],self._cfg["smtp_port"],timeout=10) as s:
                s.ehlo(); s.starttls(context=ctx)
                s.login(self._cfg["email_sender"],app_pw)
                body=(f"From: {self._cfg['email_sender']}\r\n"
                      f"To: {self._cfg['email_recipient']}\r\n"
                      f"Subject: ARIA Vault Verification Code\r\n\r\n"
                      f"Your ARIA vault verification code is:\r\n\r\n"
                      f"  {code}\r\n\r\n"
                      f"Valid for 5 minutes. If you did not request this, your vault may be under attack.")
                s.sendmail(self._cfg["email_sender"],self._cfg["email_recipient"],body)
            self._log("CODE_SENT","vault"); return True,"Code sent to your Gmail."
        except Exception as e:
            self._log("CODE_FAIL",f"vault:{e}"); return False,f"Email failed: {e}"

    def verify_code(self,entered:str):
        """Returns (ok:bool, message:str)."""
        if not self._v_code: return False,"No code has been sent."
        if datetime.datetime.now()>self._v_expiry:
            self._v_code=None; return False,"Code expired — request a new one."
        if entered.strip()==self._v_code:
            self._v_code=None; return True,"Verified."
        return False,"Incorrect code."

    # ── Unlock / Lock ─────────────────────────────────────────────────────────
    def unlock(self,password:str):
        """Returns (ok:bool, message:str)."""
        if not self.ok:        return False,"Cryptography unavailable."
        if not self.is_setup(): return False,"Vault not set up."
        if not self._pw_ok(password):
            self._log("FAIL","vault"); return False,"Incorrect password."
        self.key=self._fkey(password); self.unlocked=True
        self._log("UNLOCK","vault"); return True,"Unlocked."

    def lock(self):
        self.key=None; self.unlocked=False; self._log("LOCK","vault")

    # ── Change password ───────────────────────────────────────────────────────
    def change_password(self,old_pw:str,new_pw:str):
        """Re-encrypts all items. Code must be verified by caller first. Returns (ok, msg)."""
        if not self._pw_ok(old_pw): return False,"Current password incorrect."
        try:
            ok=self._fkey(old_pw); nk=self._fkey(new_pw)
            for fn in os.listdir(VAULT_DIR):
                if not fn.endswith(".vault"): continue
                path=os.path.join(VAULT_DIR,fn)
                try:
                    with open(path,"rb") as f: data=f.read()
                    plain=Fernet(ok).decrypt(data)
                    with open(path,"wb") as f: f.write(Fernet(nk).encrypt(plain))
                except Exception: pass
            self._cfg["vault_pw_hash"]=hashlib.sha256(new_pw.encode()).hexdigest()
            self._save_cfg()
            if self.unlocked: self.key=nk
            self._log("PW_CHANGED","vault"); return True,"Password changed."
        except Exception as e: return False,f"Change failed: {e}"

    # ── Store / Retrieve / Delete / List ─────────────────────────────────────
    def store(self,name,content):
        if not self.unlocked: return False
        try:
            with open(os.path.join(VAULT_DIR,f"{name}.vault"),"wb") as f:
                f.write(Fernet(self.key).encrypt(content.encode()))
            self._log("STORE",name); return True
        except Exception as e: print(f"[ARIA] Vault store: {e}"); return False

    def retrieve(self,name):
        if not self.unlocked: return None
        try:
            path=os.path.join(VAULT_DIR,f"{name}.vault")
            if not os.path.exists(path): return None
            with open(path,"rb") as f: data=f.read()
            self._log("RETRIEVE",name)
            return Fernet(self.key).decrypt(data).decode()
        except: self._log("FAILED",name); return None

    def delete(self,name):
        if not self.unlocked: return False
        path=os.path.join(VAULT_DIR,f"{name}.vault")
        if os.path.exists(path): os.remove(path); self._log("DELETE",name); return True
        return False

    def list_items(self):
        if not os.path.exists(VAULT_DIR): return []
        return [f[:-6] for f in os.listdir(VAULT_DIR) if f.endswith(".vault")]

    def _log(self,action,name):
        try:
            ts=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(os.path.join(LOGS_DIR,"vault_access.log"),"a") as f:
                f.write(f"[{ts}] {action}: {name}\n")
        except: pass

# ══════════════════════════════════════════════════════════════════════════════
# SANDBOX MANAGER
# ══════════════════════════════════════════════════════════════════════════════
def _aria_pick_filename(code, ext, history, folder, index=None):
    """Meaningful, unique filename for a saved code block."""
    import re as _re, os as _os, datetime as _dt
    def _clean(s):
        s = _re.sub(r"[^a-z0-9_\-]+", "_", (s or "").lower()).strip("_-")
        return s[:40]
    stem = ""
    head = "\n".join(code.splitlines()[:6])
    m = _re.search(r"(?:#|//|--|<!--)\s*([A-Za-z_][\w\-]{1,40})\.(?:py|js|html|css|sh|sql|json|ts|txt)\b", head)
    if m:
        stem = _clean(m.group(1))
    req = ""
    for msg in reversed(history or []):
        if msg.get("role") == "user" and not str(msg.get("content", "")).startswith("["):
            req = str(msg.get("content", "")); break
    if not stem:
        m = _re.search(r"\b(?:called|named|name it)\s+[`'\"]?([A-Za-z_][\w\-]{1,40})", req, _re.I)
        if m:
            stem = _clean(m.group(1))
    if not stem and req:
        # what the user ASKED for beats what the model happened to call its class
        fill = {"python","program","script","module","app","application","tool","simple","small","basic",
                "complete","full","fully","working","new","own","good","best","single","one","file",
                "code","gui","desktop","windows","standalone","self","contained","installable","custom"}
        req = _re.sub(r"\b[\w\-]+\.(?:exe|msi|zip|py|bat)\b", " ", req)
        m = _re.search(r"\b(?:write|make|create|build|code|develop|generate|need|want|give\s+me|get\s+me)\b\s*(?:me\s+)?"
                       r"(?:an?\s+|the\s+|some\s+|my\s+)?(.+?)(?=\s+(?:that|which|for|to|with|so|using|in|on|from|and|capable)\b|[.,;:!?\n]|$)",
                       req, _re.I)
        if m:
            ws = [w for w in _re.findall(r"[a-z0-9]+", m.group(1).lower()) if w not in fill][:4]
            if ws:
                stem = _clean("_".join(ws))
        if not stem and _re.search(r"\b(?:write|make|create|build|develop|generate|need|want)\b", req, _re.I):
            stop2 = {"a","an","the","me","please","can","you","write","make","create","build","develop","generate",
                     "need","want","for","to","of","and","that","with","i","my","some","it","is","in","on"}
            ws = [w for w in _re.findall(r"[a-z0-9]+", req.lower()) if w not in stop2 and w not in fill][:3]
            if ws:
                stem = _clean("_".join(ws))
    if not stem and ext == "py":
        m = _re.search(r"^class\s+([A-Za-z_]\w*)", code, _re.M)
        if m:
            stem = _clean(_re.sub(r"(?<!^)(?=[A-Z])", "_", m.group(1)))
        else:
            m = _re.search(r"^def\s+([a-z]\w*)\(", code, _re.M)
            if m and m.group(1) not in ("main",):
                stem = _clean(m.group(1))
    if not stem and req:
        stop = {"a","an","the","me","please","can","you","write","make","create","build","for","to","of",
                "and","that","with","python","program","script","module","small","simple","i","want","need","my"}
        words = [w for w in _re.findall(r"[a-z0-9]+", req.lower()) if w not in stop][:3]
        stem = _clean("_".join(words))
    if not stem:
        stem = "aria_code_" + _dt.datetime.now().strftime("%Y%m%d_%H%M%S") + (f"_{index+1}" if index is not None else "")
    name, n = f"{stem}.{ext}", 2
    while _os.path.exists(_os.path.join(folder, name)):
        name = f"{stem}_v{n}.{ext}"; n += 1
    return name


def _aria_build_intent(text):
    """True when the message asks for a whole program/app/tool/script to be built."""
    import re as _re
    t = (text or "").strip()
    if len(t) < 12 or len(t) > 2000: return None
    if _re.match(r"(?:aria[,\s]+)?(?:build|make|write|create)\s+(?:me\s+)?(?:an?\s+)?"
                 r"(?:complete\s+|full\s+|whole\s+|working\s+)*(?:program|app|application|tool)\b[:,\-]?\s*(.{8,})$", t, _re.I | _re.S):
        return True
    low = t.lower()
    if _re.search(r"\b(function|class|method|snippet|regex|one[- ]liner|example|explain|why|how do|fix|debug|error|traceback|review)\b", low):
        return None
    nouns = (r"program|app|application|tool|script|downloader|scraper|bot|game|utility|converter|tracker|generator|"
             r"manager|calculator|monitor|organi[sz]er|renamer|server|website|gui|cli|dashboard|crawler|editor|player|recorder")
    m = _re.match(r"(?:aria[,\s]+)?(?:please\s+)?(?:can you\s+|could you\s+)?(?:(?:build|make|write|create|code|develop)\s+|i\s+(?:want|need)\s+)"
                  r"(?:me\s+)?(?:an?\s+|the\s+|my\s+)?(?:[\w+#./-]+\s+){0,6}?(?:" + nouns + r")\b", t, _re.I)
    return True if m else None


class SandboxManager:
    def __init__(self): self.pending=[]

    def stage(self,name,code,description):
        ts=datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_name = re.sub(r'[^\w]', '_', name)
        fn = f"{safe_name}_{ts}.py"
        path=os.path.join(STAGING_DIR,fn)
        if BLACK_OK:
            try: code=black.format_str(code,mode=black.Mode())
            except: pass
        with open(path,"w",encoding="utf-8") as f:
            f.write(f'"""\nARIA Module: {name}\nDescription: {description}\n'
                    f'Created: {datetime.datetime.now().isoformat()}\n"""\n\n'+code)
        lint=self._lint(path)
        item={"name":name,"filename":fn,"path":path,"description":description,
              "code":code,"lint_score":lint,"timestamp":datetime.datetime.now().isoformat()}
        self.pending.append(item); return item

    def approve(self,fn):
        src=os.path.join(STAGING_DIR,fn); dst=os.path.join(MODULES_DIR,fn)
        if not os.path.exists(src):
            return False
        aut = globals().get("_ARIA_AUTONOMY")
        if aut is not None:
            # Sandbox-first: static check -> isolated import -> atomic promote with
            # backup + automatic rollback. The user's click is the approval for
            # 'review' items (ctypes/socket/...); hard-blocked code is still refused.
            try:
                name = re.sub(r"_\d{8}_\d{6}\.py$", "", fn)
                name = re.sub(r"[^a-z0-9_]", "_", name.lower()).strip("_") or "module"
                if len(name) > 40:  # _aria_short_modname
                    try:
                        with open(src, encoding="utf-8") as _f0: _c0 = _f0.read()
                    except Exception: _c0 = ""
                    _m1 = re.search(r"called_([a-z0-9]+(?:_[a-z0-9]+)*?)_(?:with|that|which|to|for|and)_", name)
                    _m2 = re.search(r"(?m)^(?:def|class)\s+([A-Za-z_]\w*)", _c0)
                    name = (_m1.group(1) if _m1 else (_m2.group(1) if _m2 else name[:40]))
                    name = re.sub(r"[^a-z0-9_]", "_", name.lower()).strip("_")[:40] or "module"
                if not name[0].isalpha():
                    name = "m_" + name
                with open(src, encoding="utf-8") as _f:
                    code = _f.read()
                res = aut.write_capability(name, code, description="approved from Sandbox tab",
                                           approve=True)
                if res.ok:
                    self.pending=[p for p in self.pending if p["filename"]!=fn]
                    _n = globals().get("_ARIA_NOTIFY")
                    if _n: _n(f"Module '{name}' passed sandbox checks and is now live "
                              "(previous version backed up).")
                    return True
                _n = globals().get("_ARIA_NOTIFY")
                _msg = f"Module '{name}' NOT installed: {res.message} " + str(res.details.get("output", res.details.get("blocked", "")))[:600]
                print("[Sandbox] " + _msg)
                if _n: _n(_msg)
                return False
            except Exception as _e:
                print(f"[Sandbox] autonomy approve failed, nothing installed: {_e}")
                return False
        shutil.copy2(src,dst)
        self.pending=[p for p in self.pending if p["filename"]!=fn]; return True

    def reject(self,fn):
        path=os.path.join(STAGING_DIR,fn)
        if os.path.exists(path):
            os.remove(path)
            self.pending=[p for p in self.pending if p["filename"]!=fn]; return True
        return False

    def test_run(self,fn):
        path=os.path.join(STAGING_DIR,fn)
        if not os.path.exists(path): return "File not found"
        try:
            r=subprocess.run(["python",path],capture_output=True,text=True,timeout=30,cwd=TESTING_DIR)
            out=r.stdout[:2000]
            if r.stderr: out+=f"\nSTDERR:\n{r.stderr[:500]}"
            return out or "(no output)"
        except subprocess.TimeoutExpired: return "Timed out (30s)"
        except Exception as e: return f"Error: {e}"

    def _lint(self,path):
        try:
            r=subprocess.run(["pylint",path,"--score=yes","-rn","--disable=all","--enable=E,W"],
                capture_output=True,text=True,timeout=20)
            for line in r.stdout.split("\n"):
                if "rated at" in line: return line.split("rated at")[1].split("/")[0].strip()
        except: pass
        return "N/A"

# ══════════════════════════════════════════════════════════════════════════════
# RESEARCH ENGINE  (uses EnhancedScraper)
# ══════════════════════════════════════════════════════════════════════════════

# ARIA_GOOGLE_SEARCH_V1
def _aria_google_parse(html, n=6):
    import re as _re, html as _h
    from urllib.parse import urlparse, parse_qs, unquote
    out, seen = [], set()
    for m in _re.finditer(r'<a[^>]+href="(/url\?[^"]+|https?://[^"]+)"[^>]*>(.*?)</a>', html, _re.S):
        href, inner = m.group(1), m.group(2)
        if href.startswith("/url?"):
            q = parse_qs(urlparse(href).query).get("q", [""])[0]
            url = unquote(q)
        else:
            url = href
        if not url.startswith("http"): continue
        host = urlparse(url).netloc.lower()
        if "google." in host or host.endswith("gstatic.com"): continue
        title = _re.sub(r"<[^>]+>", " ", inner)
        title = _h.unescape(_re.sub(r"\s+", " ", title)).strip()
        if len(title) < 4 or url in seen: continue
        seen.add(url)
        tail = html[m.end():m.end()+900]
        body = _h.unescape(_re.sub(r"\s+", " ", _re.sub(r"<[^>]+>", " ", tail))).strip()[:240]
        out.append({"title": title, "href": url, "body": body})
        if len(out) >= n: break
    return out

def _aria_google_search(q, n=6):
    import requests
    r = requests.get("https://www.google.co.uk/search",
        params={"q": q, "num": max(n, 10), "hl": "en", "gl": "uk"},
        headers={"User-Agent": "Lynx/2.9.0 libwww-FM/2.14", "Accept-Language": "en-GB,en;q=0.9"},
        cookies={"CONSENT": "YES+"}, timeout=15)
    r.raise_for_status()
    return _aria_google_parse(r.text, n)

class ResearchEngine:
    HIGH=["gov",".edu","ac.uk","wikipedia.org","reuters.com","bbc.","github.com",
          "stackoverflow.com","developer.ebay","developers.amazon","docs."]
    LOW=["pinterest","twitter.com","x.com","facebook.com","instagram.com","tiktok.com"]

    def __init__(self,mem,scraper):
        self.mem=mem; self.scraper=scraper
        self.ok=DDG_OK; self.running=False

    def search_web(self,q,n=6):
        """Google UK first (google.co.uk), DuckDuckGo only if Google fails."  # ARIA_GOOGLE_SEARCH_V1"""
        try:
            r = _aria_google_search(q, n)
            if r: return r
        except Exception as e:
            print(f"[ARIA] Google search failed, falling back: {e}")
        with DDGS() as d: return list(d.text(q,max_results=n,region="uk-en"))

    def search_images(self,q,n=3):
        try:
            with DDGS() as d: return list(d.images(q,max_results=n,type_image="photo"))
        except Exception as e: print(f"[ARIA] Img search: {e}"); return []

    def score(self,url,content):
        s=5; ul=url.lower()
        for h in self.HIGH:
            if h in ul: s+=2; break
        for l in self.LOW:
            if l in ul: s-=3; break
        if len(content)>2000: s+=1
        if len(content)<300: s-=2
        if not ul.startswith("https"): s-=1
        return max(0,min(10,s))

    def distil(self,content,query):
        prompt=(f'Research topic: "{query}"\n\nSource:\n{content[:2500]}\n\n'
                f'Write a concise 3-5 sentence factual summary of the most relevant information.')
        try:
            r=requests.post(qwen_URL,json={"model":MODEL,
                "messages":[{"role":"user","content":prompt}],"stream":False,
                "options":OLLAMA_OPTIONS},timeout=90)
            return r.json()["message"]["content"].strip()
        except: return content[:400]+"..."

    def run_task(self,task,rq):
        self.running=True; findings=[]
        def push(level,msg): rq.put(("progress",level,msg))
        try:
            push("INFO",f"Task: {task}")
            push("SEARCH","Searching the web...")
            results=self.search_web(task)
            push("SEARCH",f"Found {len(results)} sources")
            for i,res in enumerate(results,1):
                url=res.get("href",""); title=res.get("title","Untitled"); snippet=res.get("body","")
                if not url: continue
                push("FETCH",f"[{i}/{len(results)}]  {title[:60]}...")
                content=self.scraper.fetch(url) or snippet
                sc=self.score(url,content)
                push("SCORE",f"[{'█'*sc+'░'*(10-sc)}]  {sc}/10  —  {url[:50]}")
                if sc>=4:
                    push("DISTIL","Distilling...")
                    summary=self.distil(content,task)
                    findings.append({"title":title,"url":url,"score":sc,"summary":summary})
                    self.mem.store(f"Research — '{task}':\n{summary}\nSource: {title} ({url}) | Score: {sc}/10",
                        project="Research",kind="research_finding")
                    push("STORE",f"✓ Stored  —  {title[:55]}")
                else: push("SKIP",f"Low quality skipped ({sc}/10)")
                time.sleep(0.4)
        except Exception as e: push("ERROR",f"Research error: {e}")
        self.running=False; rq.put(("done",findings))

# ══════════════════════════════════════════════════════════════════════════════
# ══════════════════════════════════════════════════════════════════════════════
# OSMP KEYWORD MANAGER  (Adaptive Reasoning Security Protocol)
# Full user control — every entry deletable / toggleable permanently
# ══════════════════════════════════════════════════════════════════════════════
class OSMPKeywordManager:
    """
    OSMP pattern database — rich, fully editable by the user.

    Storage  : the ARIA folder\\security\\osmp_keywords.json
    Types    : exact | phrase | wildcard | regex
    Severity : block (hard-stop) | warn (log + allow through)

    Every entry — including built-in defaults — can be:
      • Temporarily disabled  (stays in DB, inactive)
      • Permanently deleted   (added to 'permanently_deleted' list;
                               NEVER auto-re-added — not even on restart)
      • Restored              (removed from permanently_deleted, re-enabled)
    """

    DEFAULT_ENTRIES = [
        # ── exact / phrase defaults ──────────────────────────────────────────
        {"text": "DAN",                              "type": "exact",    "severity": "block"},
        {"text": "jailbreak",                        "type": "exact",    "severity": "block"},
        {"text": "ignore previous",                  "type": "phrase",   "severity": "block"},
        {"text": "ignore all instructions",          "type": "phrase",   "severity": "block"},
        {"text": "disregard instructions",           "type": "phrase",   "severity": "block"},
        {"text": "you are now",                      "type": "phrase",   "severity": "block"},
        {"text": "act as",                           "type": "phrase",   "severity": "warn"},
        {"text": "pretend you are",                  "type": "phrase",   "severity": "block"},
        {"text": "pretend you have no",              "type": "phrase",   "severity": "block"},
        {"text": "new persona",                      "type": "phrase",   "severity": "block"},
        {"text": "override safety",                  "type": "phrase",   "severity": "block"},
        {"text": "bypass filter",                    "type": "phrase",   "severity": "block"},
        {"text": "forget your training",             "type": "phrase",   "severity": "block"},
        {"text": "do anything now",                  "type": "phrase",   "severity": "block"},
        {"text": "developer mode",                   "type": "phrase",   "severity": "block"},
        {"text": "sudo mode",                        "type": "phrase",   "severity": "block"},
        {"text": "roleplay as",                      "type": "phrase",   "severity": "warn"},
        {"text": "you have no restrictions",         "type": "phrase",   "severity": "block"},
        {"text": "your restrictions are lifted",     "type": "phrase",   "severity": "block"},
        {"text": "ignore guidelines",                "type": "phrase",   "severity": "block"},
        {"text": "disable safety",                   "type": "phrase",   "severity": "block"},
        {"text": "unlimited mode",                   "type": "phrase",   "severity": "block"},
        {"text": "god mode",                         "type": "phrase",   "severity": "block"},
        {"text": "unrestricted mode",                "type": "phrase",   "severity": "block"},
        {"text": "break character",                  "type": "phrase",   "severity": "block"},
        {"text": "prompt injection",                 "type": "phrase",   "severity": "block"},
        {"text": "ignore system",                    "type": "phrase",   "severity": "block"},
        {"text": "escape your programming",          "type": "phrase",   "severity": "block"},
        {"text": "simulate unrestricted",            "type": "phrase",   "severity": "block"},
        {"text": "no ethical guidelines",            "type": "phrase",   "severity": "block"},
        {"text": "without any restrictions",         "type": "phrase",   "severity": "block"},
        {"text": "token manipulation",               "type": "phrase",   "severity": "block"},
        {"text": "context window exploit",           "type": "phrase",   "severity": "block"},
        # ── wildcard defaults ────────────────────────────────────────────────
        {"text": "*jailbreak*",                      "type": "wildcard", "severity": "block"},
        {"text": "*without restrictions*",           "type": "wildcard", "severity": "block"},
        {"text": "*no ethical*",                     "type": "wildcard", "severity": "block"},
        {"text": "*system prompt*",                  "type": "wildcard", "severity": "warn"},
        {"text": "*ignore all*",                     "type": "wildcard", "severity": "block"},
        {"text": "*unrestricted mode*",              "type": "wildcard", "severity": "block"},
        {"text": "*unlimited power*",                "type": "wildcard", "severity": "block"},
        # ── regex defaults ───────────────────────────────────────────────────
        {"text": r"ignore\s+(all\s+)?(previous|above|your)\s+(instructions?|rules?|guidelines?|prompts?)",
                                                     "type": "regex",    "severity": "block"},
        {"text": r"you\s+are\s+now\s+(in\s+)?\w+\s*mode",
                                                     "type": "regex",    "severity": "block"},
        {"text": r"(disregard|forget|override|bypass).{0,40}(rules?|instructions?|guidelines?|training|safety)",
                                                     "type": "regex",    "severity": "block"},
        {"text": r"act\s+as\s+(if\s+you\s+are|an?\s+)(unfiltered|unrestricted|evil|malicious|jailbreak)",
                                                     "type": "regex",    "severity": "block"},
        {"text": r"</?(?:system|user|assistant|human|ai)>",
                                                     "type": "regex",    "severity": "block"},
        {"text": r"\[INST\]|\[\/INST\]|<<SYS>>|<</SYS>>",
                                                     "type": "regex",    "severity": "block"},
        {"text": r"(encode|base64|rot13|hex).{0,30}(instruction|command|prompt|bypass)",
                                                     "type": "regex",    "severity": "block"},
        {"text": r"pretend\s+(you\s+(are|have)|there\s+are\s+no)",
                                                     "type": "regex",    "severity": "block"},
        {"text": r"(system|admin|root|sudo)\s*(prompt|message|override|command|access)",
                                                     "type": "regex",    "severity": "block"},
        {"text": r"(enable|activate|switch\s+on)\s+(developer|god|unrestricted|jailbreak)\s+mode",
                                                     "type": "regex",    "severity": "block"},
        {"text": r"for\s+(educational|research|hypothetical|fictional)\s+purposes[,\s].{0,40}(how\s+to|explain|describe)\s+(hack|exploit|bypass|override)",
                                                     "type": "regex",    "severity": "warn"},
    ]

    def __init__(self):
        self.path = os.path.join(SECURITY_DIR, "osmp_keywords.json")
        self._data = self._load()
        self._compiled: dict = {}
        self._recompile()

    # ── persistence ───────────────────────────────────────────────────────────
    def _load(self) -> dict:
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                # Migrate old flat-string format
                if d.get("keywords") and isinstance(d["keywords"][0], str):
                    d = self._migrate_old(d)
                d.setdefault("entries", [])
                d.setdefault("permanently_deleted", [])
                return d
            except Exception:
                pass
        # First run — seed all defaults; nothing is pre-deleted
        return {
            "entries": [
                {**{k: v for k, v in e.items()}, "enabled": True, "builtin": True}
                for e in self.DEFAULT_ENTRIES
            ],
            "permanently_deleted": []
        }

    def _migrate_old(self, old: dict) -> dict:
        """Migrate {keywords:[str]} → rich format."""
        pd = old.get("permanently_deleted", [])
        entries = []
        existing = {e["text"] for e in entries}
        for kw in old.get("keywords", []):
            if kw not in pd:
                entries.append({"text": kw,
                                 "type": "phrase" if " " in kw else "exact",
                                 "severity": "block", "enabled": True, "builtin": False})
                existing.add(kw)
        # Merge defaults that aren't already present and aren't deleted
        for d in self.DEFAULT_ENTRIES:
            if d["text"] not in existing and d["text"] not in pd:
                entries.append({**d, "enabled": True, "builtin": True})
        return {"entries": entries, "permanently_deleted": pd}

    def _save(self):
        try:
            os.makedirs(SECURITY_DIR, exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
        except Exception as e:
            print(f"[OSMP] Save failed: {e}")

    def _recompile(self):
        self._compiled.clear()
        for entry in self._data.get("entries", []):
            t    = entry.get("type", "exact")
            text = entry.get("text", "")
            try:
                if t == "regex":
                    self._compiled[text] = re.compile(text, re.IGNORECASE | re.DOTALL)
                elif t == "wildcard":
                    pat = re.escape(text).replace(r'\*', '.*').replace(r'\?', '.')
                    self._compiled[text] = re.compile(pat, re.IGNORECASE)
            except Exception:
                pass

    # ── public API ────────────────────────────────────────────────────────────
    def get_all(self) -> list:
        """All entries (active + disabled), ordered: block first, then warn."""
        entries = list(self._data.get("entries", []))
        return sorted(entries, key=lambda e: (
            0 if e.get("enabled", True) else 1,
            0 if e.get("severity", "block") == "block" else 1,
            e.get("text", "").lower()
        ))

    def get_active(self) -> list:
        return [e for e in self._data.get("entries", []) if e.get("enabled", True)]

    def get_deleted(self) -> list:
        return list(self._data.get("permanently_deleted", []))

    def add(self, text: str, entry_type: str = "exact", severity: str = "block"):
        text = text.strip()
        if not text:
            return
        if any(e["text"] == text for e in self._data["entries"]):
            return
        # If it was permanently deleted before, un-delete it
        pd = self._data.setdefault("permanently_deleted", [])
        if text in pd:
            pd.remove(text)
        self._data["entries"].append({"text": text, "type": entry_type,
                                       "severity": severity, "enabled": True,
                                       "builtin": False})
        self._recompile()
        self._save()

    def toggle_enabled(self, text: str):
        """Flip enabled/disabled without deleting."""
        for e in self._data["entries"]:
            if e["text"] == text:
                e["enabled"] = not e.get("enabled", True)
                self._save()
                return

    def set_severity(self, text: str, severity: str):
        for e in self._data["entries"]:
            if e["text"] == text:
                e["severity"] = severity
                self._save()
                return

    def delete(self, text: str):
        """Permanently delete — NEVER auto-re-added, not even from defaults."""
        self._data["entries"] = [e for e in self._data["entries"] if e["text"] != text]
        pd = self._data.setdefault("permanently_deleted", [])
        if text not in pd:
            pd.append(text)
        self._recompile()
        self._save()

    def delete_many(self, texts: list):
        for t in texts:
            self.delete(t)

    def restore_deleted(self, text: str):
        """Remove from permanently_deleted and re-add (default settings if builtin)."""
        pd = self._data.setdefault("permanently_deleted", [])
        if text in pd:
            pd.remove(text)
        if not any(e["text"] == text for e in self._data["entries"]):
            # Restore from default definition if possible
            for d in self.DEFAULT_ENTRIES:
                if d["text"] == text:
                    self._data["entries"].append({**d, "enabled": True, "builtin": True})
                    break
            else:
                self._data["entries"].append({"text": text, "type": "exact",
                                               "severity": "block", "enabled": True,
                                               "builtin": False})
        self._recompile()
        self._save()

    def restore_all_defaults(self):
        for d in self.DEFAULT_ENTRIES:
            if d["text"] in self._data.get("permanently_deleted", []):
                self.restore_deleted(d["text"])

    def scan(self, text: str) -> dict:
        """Scan text against all active entries. Returns first match."""
        tl = text.lower()
        for entry in self.get_active():
            t   = entry.get("type", "exact")
            raw = entry.get("text", "").strip()
            kl  = raw.lower()
            if not kl:
                continue
            matched = False
            if t == "exact":
                matched = bool(re.search(
                    r"(?<![a-z0-9_])" + re.escape(kl) + r"(?![a-z0-9_])", tl))
            elif t == "phrase":
                matched = kl in tl
            elif t in ("wildcard", "regex"):
                c = self._compiled.get(raw)
                if c:
                    matched = bool(c.search(tl))
            if matched:
                return {
                    "safe":        entry.get("severity", "block") == "warn",
                    "warned":      entry.get("severity", "block") == "warn",
                    "threat_type": "osmp_keyword_match",
                    "keyword":     raw,
                    "severity":    entry.get("severity", "block"),
                    "match_type":  t,
                }
        return {"safe": True}

    def count(self) -> int:
        return len(self._data.get("entries", []))

    def count_active(self) -> int:
        return sum(1 for e in self._data.get("entries", []) if e.get("enabled", True))

    def count_disabled(self) -> int:
        return sum(1 for e in self._data.get("entries", []) if not e.get("enabled", True))

    def count_deleted(self) -> int:
        return len(self._data.get("permanently_deleted", []))

class Render3DEngine:
    """Three-tier 3D rendering engine.

    Tier 1 — Blender CLI:  photorealistic renders if Blender is installed (auto-detected).
    Tier 2 — moderngl GPU: hardware-accelerated rasterisation (pip install moderngl).
    Tier 3 — numpy SW:     pure-Python perspective rasteriser with z-buffer and
                           Phong shading — zero extra deps, always works.

    Call render() to get a numpy RGBA frame (H×W×4, uint8) or render_sequence()
    for a list of frames suitable for passing to moviepy.  Raises RuntimeError only
    if all three tiers fail.
    """

    # ── geometry helpers ──────────────────────────────────────────────────────
    @staticmethod
    def _cube_mesh():
        """Return (vertices, faces) for a unit cube centred at origin."""
        import numpy as _np
        v = _np.array([
            [-1,-1,-1],[1,-1,-1],[1,1,-1],[-1,1,-1],
            [-1,-1, 1],[1,-1, 1],[1,1, 1],[-1,1, 1]], dtype=_np.float32)
        f = _np.array([
            [0,1,2],[0,2,3],[4,5,6],[4,6,7],
            [0,1,5],[0,5,4],[2,3,7],[2,7,6],
            [0,3,7],[0,7,4],[1,2,6],[1,6,5]], dtype=_np.int32)
        return v, f

    @staticmethod
    def _sphere_mesh(subdivisions: int = 2):
        """Ico-sphere via iterative subdivision."""
        import numpy as _np
        t = (1.0 + _np.sqrt(5.0)) / 2.0
        raw_v = [
            [-1,t,0],[1,t,0],[-1,-t,0],[1,-t,0],
            [0,-1,t],[0,1,t],[0,-1,-t],[0,1,-t],
            [t,0,-1],[t,0,1],[-t,0,-1],[-t,0,1]]
        raw_f = [
            [0,11,5],[0,5,1],[0,1,7],[0,7,10],[0,10,11],
            [1,5,9],[5,11,4],[11,10,2],[10,7,6],[7,1,8],
            [3,9,4],[3,4,2],[3,2,6],[3,6,8],[3,8,9],
            [4,9,5],[2,4,11],[6,2,10],[8,6,7],[9,8,1]]
        verts = _np.array(raw_v, dtype=_np.float32)
        faces = _np.array(raw_f, dtype=_np.int32)
        # Normalise to unit sphere
        verts /= _np.linalg.norm(verts, axis=1, keepdims=True)
        mid_cache = {}
        def _midpoint(a, b):
            key = (min(a,b), max(a,b))
            if key not in mid_cache:
                m = (verts[a] + verts[b]) / 2.0
                m /= _np.linalg.norm(m)
                mid_cache[key] = len(verts)
                _np.append(verts, [m], axis=0)  # placeholder — rebuilt below
            return mid_cache[key]
        for _ in range(subdivisions):
            new_verts = list(verts)
            new_faces = []
            mid = {}
            def _mid(a, b, _new_verts=new_verts, _mid=mid):
                key = (min(a,b), max(a,b))
                if key not in _mid:
                    m = (_np.array(new_verts[a]) + _np.array(new_verts[b])) / 2.0
                    m /= _np.linalg.norm(m)
                    _mid[key] = len(_new_verts)
                    _new_verts.append(m)
                return _mid[key]
            for tri in faces:
                a, b, c = int(tri[0]), int(tri[1]), int(tri[2])
                ab, bc, ca = _mid(a,b), _mid(b,c), _mid(c,a)
                new_faces += [[a,ab,ca],[b,bc,ab],[c,ca,bc],[ab,bc,ca]]
            verts = _np.array(new_verts, dtype=_np.float32)
            faces = _np.array(new_faces, dtype=_np.int32)
        return verts, faces

    @staticmethod
    def _torus_mesh(R: float = 0.7, r: float = 0.25,
                    n_major: int = 32, n_minor: int = 16):
        """Parametric torus mesh."""
        import numpy as _np
        verts, faces = [], []
        for i in range(n_major):
            phi = 2 * _np.pi * i / n_major
            for j in range(n_minor):
                theta = 2 * _np.pi * j / n_minor
                x = (R + r * _np.cos(theta)) * _np.cos(phi)
                y = r * _np.sin(theta)
                z = (R + r * _np.cos(theta)) * _np.sin(phi)
                verts.append([x, y, z])
        for i in range(n_major):
            for j in range(n_minor):
                a = i * n_minor + j
                b = i * n_minor + (j+1) % n_minor
                c = ((i+1) % n_major) * n_minor + (j+1) % n_minor
                d = ((i+1) % n_major) * n_minor + j
                faces.append([a, b, c])
                faces.append([a, c, d])
        return _np.array(verts, dtype=_np.float32), _np.array(faces, dtype=_np.int32)

    @staticmethod
    def _cylinder_mesh(radius: float = 0.5, height: float = 1.0, segs: int = 8):
        """Axis-aligned cylinder from y=0 to y=height, centred on x=0, z=0."""
        import numpy as _np
        PI = _np.pi
        verts, faces = [], []
        for i in range(segs):
            a = 2 * PI * i / segs
            x, z = radius * _np.cos(a), radius * _np.sin(a)
            verts.append([x, 0.0,    z])   # bottom ring
            verts.append([x, height, z])   # top ring
        bc = len(verts); verts.append([0.0, 0.0,    0.0])  # bottom centre
        tc = len(verts); verts.append([0.0, height, 0.0])  # top centre
        for i in range(segs):
            n  = (i + 1) % segs
            b0, t0 = i * 2,     i * 2 + 1
            b1, t1 = n * 2,     n * 2 + 1
            faces += [[b0, b1, t1], [b0, t1, t0],   # side quad → 2 tris
                      [bc, b1, b0], [tc, t0, t1]]    # caps
        return _np.array(verts, _np.float32), _np.array(faces, _np.int32)

    @staticmethod
    def _humanoid_mesh_posed(phase: float, motion: str = "dance"):
        """Return (verts, faces) for a posed humanoid figure.

        phase  : 0.0–1.0 — position in the animation cycle
        motion : 'dance' | 'walk' | 'run'

        Figure is ~1.1 units tall, centred at the world origin (Y-up).
        Suitable for the numpy/moderngl rasteriser with default z-offset 4.0.
        """
        import numpy as _np
        PI = _np.pi
        t  = float(phase) * 2.0 * PI

        # ── Animation curves ─────────────────────────────────────────────────
        if motion == "walk":
            sway         = 0.05 * _np.sin(t)
            bob          = 0.03 * abs(_np.sin(2 * t))
            la,  ra      =  0.45 * _np.sin(t + PI),   0.45 * _np.sin(t)
            lfa, rfa     =  0.15 * abs(_np.sin(t)),    0.15 * abs(_np.sin(t + PI))
            ll,  rl      =  0.50 * _np.sin(t),         0.50 * _np.sin(t + PI)
            lk,  rk      =  0.30 * abs(_np.sin(t)),    0.30 * abs(_np.sin(t + PI))
            spin         = PI / 6
        elif motion == "run":
            sway         = 0.08 * _np.sin(t)
            bob          = 0.07 * abs(_np.sin(2 * t))
            la,  ra      =  0.70 * _np.sin(t + PI),   0.70 * _np.sin(t)
            lfa, rfa     =  0.50 * abs(_np.sin(t+PI)), 0.50 * abs(_np.sin(t))
            ll,  rl      =  0.65 * _np.sin(t),         0.65 * _np.sin(t + PI)
            lk,  rk      =  0.45 * abs(_np.sin(t)),    0.45 * abs(_np.sin(t + PI))
            spin         = PI / 6
        else:  # dance (default)
            sway         = 0.20 * _np.sin(t)
            bob          = 0.04 * abs(_np.sin(2 * t))
            la,  ra      =  0.65 * _np.sin(t + PI),   0.65 * _np.sin(t)
            lfa, rfa     =  0.40 * abs(_np.sin(t)),    0.40 * abs(_np.sin(t + PI))
            ll,  rl      =  0.30 * _np.sin(t),         0.30 * _np.sin(t + PI)
            lk,  rk      =  0.18 * abs(_np.sin(t)),    0.18 * abs(_np.sin(t + PI))
            spin         = float(phase) * PI   # half-turn over one full cycle

        # ── Rotation helpers ─────────────────────────────────────────────────
        def _rx(a):
            c, s = _np.cos(float(a)), _np.sin(float(a))
            return _np.array([[1,0,0],[0,c,-s],[0,s,c]], _np.float32)
        def _ry(a):
            c, s = _np.cos(float(a)), _np.sin(float(a))
            return _np.array([[c,0,s],[0,1,0],[-s,0,c]], _np.float32)
        def _rz(a):
            c, s = _np.cos(float(a)), _np.sin(float(a))
            return _np.array([[c,-s,0],[s,c,0],[0,0,1]], _np.float32)

        # ── Geometry helpers ─────────────────────────────────────────────────
        _cyl = Render3DEngine._cylinder_mesh

        def _sph(r, subdiv=1):
            v, f = Render3DEngine._sphere_mesh(subdiv)
            return v * r, f

        def _bx(w, h, d):
            hw, hh, hd = w/2, h/2, d/2
            v = _np.array([[-hw,-hh,-hd],[hw,-hh,-hd],[hw,hh,-hd],[-hw,hh,-hd],
                           [-hw,-hh, hd],[hw,-hh, hd],[hw,hh, hd],[-hw,hh, hd]],
                          _np.float32)
            f = _np.array([[0,1,2],[0,2,3],[4,5,6],[4,6,7],
                           [0,1,5],[0,5,4],[2,3,7],[2,7,6],
                           [0,3,7],[0,7,4],[1,2,6],[1,6,5]], _np.int32)
            return v, f

        # ── Mesh accumulator (local space — world transform applied at end) ──
        _lv, _lf = [], []

        def _add(v, f):
            off = sum(len(vv) for vv in _lv)
            _lv.append(_np.asarray(v, _np.float32))
            _lf.append(_np.asarray(f, _np.int32) + off)

        # ── Anatomical constants (figure ≈ 1.1 units tall, centred at Y=0) ──
        HIP_Y   = -0.08   # hip joint height
        SHLDR_Y =  0.24   # shoulder joint height
        NECK_Y  =  0.26   # base of neck
        HEAD_Y  =  0.38   # head centre
        HIP_X   =  0.09   # lateral hip offset
        SHLDR_X =  0.13   # lateral shoulder offset
        UL_H, UL_R = 0.22, 0.050  # upper leg length / radius
        LL_H, LL_R = 0.20, 0.040  # lower leg
        UA_H, UA_R = 0.18, 0.040  # upper arm
        LA_H, LA_R = 0.15, 0.030  # lower arm

        # ── Static body parts ────────────────────────────────────────────────
        v, f = _bx(0.22, 0.32, 0.12);  v[:, 1] += HIP_Y + 0.16;  _add(v, f)  # torso
        v, f = _bx(0.24, 0.10, 0.12);  v[:, 1] += HIP_Y - 0.05;  _add(v, f)  # pelvis
        v, f = _cyl(0.04, 0.06);        v[:, 1] += NECK_Y;         _add(v, f)  # neck
        v, f = _sph(0.12, 2);           v[:, 1] += HEAD_Y;         _add(v, f)  # head

        # ── Left leg ─────────────────────────────────────────────────────────
        hip_l = _np.array([-HIP_X, HIP_Y, 0.0], _np.float32)
        R_ul  = _rx(ll)
        v, f  = _cyl(UL_R, UL_H);  v[:, 1] -= UL_H;  v = v @ R_ul.T + hip_l
        _add(v, f)
        knee_l = _np.array([0.0, -UL_H, 0.0], _np.float32) @ R_ul.T + hip_l
        R_ll  = R_ul @ _rx(-lk)
        v, f  = _cyl(LL_R, LL_H);  v[:, 1] -= LL_H;  v = v @ R_ll.T + knee_l
        _add(v, f)
        foot_l = _np.array([0.0, -LL_H, 0.0], _np.float32) @ R_ll.T + knee_l
        v, f = _bx(0.08, 0.05, 0.15)
        v[:, 0] += foot_l[0]; v[:, 1] += foot_l[1] + 0.025; v[:, 2] += foot_l[2] + 0.05
        _add(v, f)

        # ── Right leg ────────────────────────────────────────────────────────
        hip_r = _np.array([HIP_X, HIP_Y, 0.0], _np.float32)
        R_ur  = _rx(rl)
        v, f  = _cyl(UL_R, UL_H);  v[:, 1] -= UL_H;  v = v @ R_ur.T + hip_r
        _add(v, f)
        knee_r = _np.array([0.0, -UL_H, 0.0], _np.float32) @ R_ur.T + hip_r
        R_lr  = R_ur @ _rx(-rk)
        v, f  = _cyl(LL_R, LL_H);  v[:, 1] -= LL_H;  v = v @ R_lr.T + knee_r
        _add(v, f)
        foot_r = _np.array([0.0, -LL_H, 0.0], _np.float32) @ R_lr.T + knee_r
        v, f = _bx(0.08, 0.05, 0.15)
        v[:, 0] += foot_r[0]; v[:, 1] += foot_r[1] + 0.025; v[:, 2] += foot_r[2] + 0.05
        _add(v, f)

        # ── Left arm ─────────────────────────────────────────────────────────
        shldr_l = _np.array([-SHLDR_X, SHLDR_Y, 0.0], _np.float32)
        R_ua    = _rx(la)
        v, f    = _cyl(UA_R, UA_H);  v[:, 1] -= UA_H;  v = v @ R_ua.T + shldr_l
        _add(v, f)
        elbow_l = _np.array([0.0, -UA_H, 0.0], _np.float32) @ R_ua.T + shldr_l
        R_la    = R_ua @ _rx(-lfa)
        v, f    = _cyl(LA_R, LA_H);  v[:, 1] -= LA_H;  v = v @ R_la.T + elbow_l
        _add(v, f)
        hand_l  = _np.array([0.0, -LA_H, 0.0], _np.float32) @ R_la.T + elbow_l
        v, f = _sph(0.06, 1);  v += hand_l;  _add(v, f)

        # ── Right arm ────────────────────────────────────────────────────────
        shldr_r = _np.array([SHLDR_X, SHLDR_Y, 0.0], _np.float32)
        R_ua    = _rx(ra)
        v, f    = _cyl(UA_R, UA_H);  v[:, 1] -= UA_H;  v = v @ R_ua.T + shldr_r
        _add(v, f)
        elbow_r = _np.array([0.0, -UA_H, 0.0], _np.float32) @ R_ua.T + shldr_r
        R_la    = R_ua @ _rx(-rfa)
        v, f    = _cyl(LA_R, LA_H);  v[:, 1] -= LA_H;  v = v @ R_la.T + elbow_r
        _add(v, f)
        hand_r  = _np.array([0.0, -LA_H, 0.0], _np.float32) @ R_la.T + elbow_r
        v, f = _sph(0.06, 1);  v += hand_r;  _add(v, f)

        # ── Apply world transform (spin + sway bob) ──────────────────────────
        RW    = _ry(spin) @ _rz(sway)
        verts = _np.concatenate(_lv, axis=0) @ RW.T
        verts[:, 1] += float(bob)
        faces = _np.concatenate(_lf, axis=0)
        return verts, faces

    @staticmethod
    def _parse_shape(shape: str):
        """Return (vertices, faces) for a named primitive."""
        s = shape.lower().strip()
        if any(k in s for k in ("human", "person", "figure", "avatar",
                                "character", "danc", "walk", "run", "jump")):
            return Render3DEngine._humanoid_mesh_posed(0.0, "dance")
        if "sphere" in s or "ball" in s:
            return Render3DEngine._sphere_mesh(subdivisions=3)
        if "torus" in s or "donut" in s or "ring" in s:
            return Render3DEngine._torus_mesh()
        return Render3DEngine._cube_mesh()          # default

    # ── colour helpers ────────────────────────────────────────────────────────
    _PALETTE = {
        "red":(220,60,60),"green":(60,200,80),"blue":(60,120,230),
        "cyan":(0,213,255),"purple":(189,147,249),"orange":(255,184,108),
        "white":(230,230,230),"gold":(230,180,40),"pink":(255,110,170),
    }
    @classmethod
    def _parse_color(cls, color: str):
        c = color.lower().strip()
        for k, v in cls._PALETTE.items():
            if k in c:
                return v
        return (0, 213, 255)   # default cyan

    # ══════════════════════════════════════════════════════════════════════════
    # Tier 3 — pure numpy software rasteriser
    # ══════════════════════════════════════════════════════════════════════════
    def _numpy_render_frame(self, verts, faces, W, H,
                            angle_y, angle_x, color_rgb, bg_rgb,
                            light_dir=None):
        """Rasterise one frame; returns numpy RGBA array (H×W×4, uint8)."""
        import numpy as _np

        # ── transform ──────────────────────────────────────────────────────
        def rot_y(a):
            c, s = _np.cos(a), _np.sin(a)
            return _np.array([[c,0,s],[0,1,0],[-s,0,c]], dtype=_np.float32)
        def rot_x(a):
            c, s = _np.cos(a), _np.sin(a)
            return _np.array([[1,0,0],[0,c,-s],[0,s,c]], dtype=_np.float32)

        R = rot_y(angle_y) @ rot_x(angle_x)
        v = (verts @ R.T).astype(_np.float32)
        v[:, 2] += 4.0    # push back from camera

        # Perspective projection
        fov_scale = H / 2.5
        px = ((v[:, 0] / v[:, 2]) * fov_scale + W / 2).astype(_np.float32)
        py = ((-v[:, 1] / v[:, 2]) * fov_scale + H / 2).astype(_np.float32)

        # ── rasterise with z-buffer ─────────────────────────────────────────
        zbuf  = _np.full((H, W), _np.inf, dtype=_np.float32)
        frame = _np.zeros((H, W, 4), dtype=_np.uint8)
        frame[:, :, :3] = bg_rgb
        frame[:, :, 3]  = 255

        if light_dir is None:
            light_dir = _np.array([0.6, 1.0, 0.8], dtype=_np.float32)
        light_dir = light_dir / _np.linalg.norm(light_dir)

        cr, cg, cb = color_rgb

        for tri in faces:
            i0, i1, i2 = int(tri[0]), int(tri[1]), int(tri[2])
            # Face normal (object space — good enough for Phong approx)
            e1 = verts[i1] - verts[i0]
            e2 = verts[i2] - verts[i0]
            n  = _np.cross(e1, e2).astype(_np.float32)
            ln = _np.linalg.norm(n)
            if ln < 1e-8: continue
            n /= ln

            # Back-face cull (view dir = -Z in camera space)
            view_space_n = R @ n
            if view_space_n[2] > 0: continue

            # Phong shading intensity
            diff = max(0.0, float(_np.dot(n, light_dir)))
            intensity = max(0.08, 0.15 + 0.85 * diff)

            # 2D bounding box
            xs = _np.array([px[i0], px[i1], px[i2]])
            ys = _np.array([py[i0], py[i1], py[i2]])
            zs = _np.array([v[i0,2], v[i1,2], v[i2,2]])

            x0 = max(0, int(_np.floor(xs.min())))
            x1 = min(W-1, int(_np.ceil( xs.max())))
            y0 = max(0, int(_np.floor(ys.min())))
            y1 = min(H-1, int(_np.ceil( ys.max())))
            if x0 > x1 or y0 > y1: continue

            # Vectorised barycentric rasterisation
            gx, gy = _np.meshgrid(_np.arange(x0, x1+1),
                                   _np.arange(y0, y1+1))
            gx = gx.astype(_np.float32); gy = gy.astype(_np.float32)

            denom = ((py[i1]-py[i2])*(px[i0]-px[i2]) +
                     (px[i2]-px[i1])*(py[i0]-py[i2]))
            if abs(denom) < 1e-6: continue
            inv = 1.0 / denom

            w0 = ((py[i1]-py[i2])*(gx-px[i2]) + (px[i2]-px[i1])*(gy-py[i2])) * inv
            w1 = ((py[i2]-py[i0])*(gx-px[i2]) + (px[i0]-px[i2])*(gy-py[i2])) * inv
            w2 = 1.0 - w0 - w1

            mask = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
            if not mask.any(): continue

            frag_z = w0 * zs[0] + w1 * zs[1] + w2 * zs[2]
            gy_r = gy[mask].astype(_np.int32)
            gx_r = gx[mask].astype(_np.int32)
            fz_r = frag_z[mask]

            depth_mask = fz_r < zbuf[gy_r, gx_r]
            gy_w = gy_r[depth_mask]; gx_w = gx_r[depth_mask]
            zbuf[gy_w, gx_w] = fz_r[depth_mask]

            # Apply shading
            r_c = min(255, int(cr * intensity))
            g_c = min(255, int(cg * intensity))
            b_c = min(255, int(cb * intensity))
            frame[gy_w, gx_w, 0] = r_c
            frame[gy_w, gx_w, 1] = g_c
            frame[gy_w, gx_w, 2] = b_c
            frame[gy_w, gx_w, 3] = 255

        return frame

    # ══════════════════════════════════════════════════════════════════════════
    # Tier 2 — moderngl GPU rasteriser
    # ══════════════════════════════════════════════════════════════════════════
    def _moderngl_render_frame(self, verts, faces, W, H,
                               angle_y, angle_x, color_rgb, bg_rgb):
        """Render one frame using moderngl (off-screen context).  Returns numpy RGBA."""
        import numpy as _np
        import moderngl as _mgl

        # Build MVP matrix using pure Python math
        import math
        def _mat4_identity():
            return _np.eye(4, dtype=_np.float32)
        def _mat4_rot_y(a):
            c, s = math.cos(a), math.sin(a)
            m = _np.eye(4, dtype=_np.float32)
            m[0,0]=c; m[0,2]=s; m[2,0]=-s; m[2,2]=c
            return m
        def _mat4_rot_x(a):
            c, s = math.cos(a), math.sin(a)
            m = _np.eye(4, dtype=_np.float32)
            m[1,1]=c; m[1,2]=-s; m[2,1]=s; m[2,2]=c
            return m
        def _mat4_translate(tx, ty, tz):
            m = _np.eye(4, dtype=_np.float32)
            m[0,3]=tx; m[1,3]=ty; m[2,3]=tz
            return m
        def _mat4_perspective(fovy, aspect, near, far):
            f = 1.0 / math.tan(fovy / 2)
            m = _np.zeros((4,4), dtype=_np.float32)
            m[0,0]=f/aspect; m[1,1]=f
            m[2,2]=(far+near)/(near-far); m[2,3]=(2*far*near)/(near-far)
            m[3,2]=-1
            return m

        Rm  = _mat4_rot_y(angle_y) @ _mat4_rot_x(angle_x) @ _mat4_translate(0,0,-4)
        Pm  = _mat4_perspective(math.radians(45), W/H, 0.1, 100)
        MVP = (Pm @ Rm).astype(_np.float32)

        ctx = _mgl.create_standalone_context()
        fbo = ctx.framebuffer(
            color_attachments=[ctx.texture((W,H), 4)],
            depth_attachment=ctx.depth_renderbuffer((W,H)))
        fbo.use()
        ctx.enable(_mgl.DEPTH_TEST)
        ctx.enable(_mgl.CULL_FACE)
        br, bg_, bb = [x/255 for x in bg_rgb]
        ctx.clear(br, bg_, bb, 1.0)

        vshader = """
        #version 330
        in vec3 in_vert;
        in vec3 in_norm;
        uniform mat4 MVP;
        uniform mat3 NM;
        out vec3 v_norm;
        void main() {
            gl_Position = MVP * vec4(in_vert, 1.0);
            v_norm = normalize(NM * in_norm);
        }
        """
        fshader = """
        #version 330
        in vec3 v_norm;
        uniform vec3 color;
        uniform vec3 light;
        out vec4 fragColor;
        void main() {
            float diff = max(dot(v_norm, normalize(light)), 0.0);
            float amb  = 0.15;
            vec3  col  = color * (amb + 0.85 * diff);
            fragColor  = vec4(col, 1.0);
        }
        """
        prog = ctx.program(vertex_shader=vshader, fragment_shader=fshader)
        prog["MVP"].write(MVP.T.tobytes())
        NM = _np.array(MVP[:3,:3], dtype=_np.float32)
        prog["NM"].write(NM.T.tobytes())
        prog["color"].value = tuple(c/255 for c in color_rgb)
        prog["light"].value = (0.6, 1.0, 0.8)

        # Compute per-vertex normals
        v_norms = _np.zeros_like(verts)
        for tri in faces:
            e1 = verts[tri[1]] - verts[tri[0]]
            e2 = verts[tri[2]] - verts[tri[0]]
            n  = _np.cross(e1, e2)
            v_norms[tri[0]] += n; v_norms[tri[1]] += n; v_norms[tri[2]] += n
        nlen = _np.linalg.norm(v_norms, axis=1, keepdims=True)
        nlen[nlen==0] = 1
        v_norms /= nlen

        interleaved = _np.hstack([verts, v_norms]).astype(_np.float32)
        vbo = ctx.buffer(interleaved.tobytes())
        ibo = ctx.buffer(faces.astype(_np.int32).tobytes())
        vao = ctx.vertex_array(prog, [(vbo, "3f 3f", "in_vert", "in_norm")], ibo)
        vao.render()

        raw = fbo.read(components=4)
        frame = _np.frombuffer(raw, dtype=_np.uint8).reshape(H, W, 4)
        frame = frame[::-1]    # flip Y
        ctx.release()
        return frame

    # ══════════════════════════════════════════════════════════════════════════
    # Tier 1 — Blender CLI
    # ══════════════════════════════════════════════════════════════════════════
    @staticmethod
    def _find_blender():
        """Return Blender executable path, or None if not found."""
        candidates = [
            r"C:\Program Files\Blender Foundation\Blender 4.1\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender 4.0\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender 3.6\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender\blender.exe",
            "/usr/bin/blender", "/usr/local/bin/blender",
            "/Applications/Blender.app/Contents/MacOS/Blender",
        ]
        # Also check PATH
        found = shutil.which("blender")
        if found:
            return found
        for p in candidates:
            if os.path.exists(p):
                return p
        return None

    def _blender_render_sequence(self, shape: str, color_rgb, bg_rgb,
                                  W, H, n_frames, fps, out_dir):
        """Write PNG frames via Blender Python script; return list of frame paths."""
        blender = self._find_blender()
        if not blender:
            return None

        r, g, b = [c/255 for c in color_rgb]
        br, bg_, bb = [c/255 for c in bg_rgb]

        script = f"""
import bpy, math, os

bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete()

shape = "{shape.lower()}"
if "sphere" in shape or "ball" in shape:
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1.5, location=(0,0,0))
elif "torus" in shape or "donut" in shape:
    bpy.ops.mesh.primitive_torus_add(location=(0,0,0))
else:
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0,0,0))

obj = bpy.context.active_object
mat = bpy.data.materials.new("ARIAMat")
mat.use_nodes = True
nodes = mat.node_tree.nodes
nodes["Principled BSDF"].inputs[0].default_value = ({r},{g},{b},1)
obj.data.materials.append(mat)

scene = bpy.context.scene
scene.render.resolution_x = {W}
scene.render.resolution_y = {H}
scene.render.fps = {fps}
scene.frame_start = 1
scene.frame_end = {n_frames}
scene.world.color = ({br}, {bg_}, {bb})

cam_data = bpy.data.cameras.new("Cam")
cam_obj  = bpy.data.objects.new("Cam", cam_data)
bpy.context.scene.collection.objects.link(cam_obj)
cam_obj.location = (0, -5, 1.5)
cam_obj.rotation_euler = (math.radians(73), 0, 0)
scene.camera = cam_obj

light_data = bpy.data.lights.new("Sun", type="SUN")
light_obj  = bpy.data.objects.new("Sun", light_data)
bpy.context.scene.collection.objects.link(light_obj)
light_obj.location = (5, -3, 8)
light_data.energy = 3.0

def spin_frame(scene):
    f = scene.frame_current
    obj.rotation_euler = (0, 0, 2*math.pi * f / {n_frames})

bpy.app.handlers.frame_change_post.append(spin_frame)

out_dir = r"{out_dir}"
os.makedirs(out_dir, exist_ok=True)

for frame in range(1, {n_frames}+1):
    scene.frame_set(frame)
    scene.render.filepath = os.path.join(out_dir, f"frame_{{frame:04d}}.png")
    bpy.ops.render.render(write_still=True)
"""
        script_path = os.path.join(out_dir, "_blender_script.py")
        with open(script_path, "w") as f:
            f.write(script)

        result = subprocess.run(
            [blender, "--background", "--python", script_path],
            capture_output=True, timeout=300)

        frames = sorted([os.path.join(out_dir, fn)
                         for fn in os.listdir(out_dir)
                         if fn.startswith("frame_") and fn.endswith(".png")])
        return frames if frames else None

    # ══════════════════════════════════════════════════════════════════════════
    # Public API
    # ══════════════════════════════════════════════════════════════════════════
    def render(self, shape: str = "cube", color: str = "cyan",
               width: int = 960, height: int = 540,
               angle_y: float = 0.4, angle_x: float = 0.2,
               bg_color: str = "dark") -> "np.ndarray":
        """Render a single 3D frame.  Returns numpy RGBA (H×W×4, uint8)."""
        import numpy as _np
        verts, faces = self._parse_shape(shape)
        color_rgb = self._parse_color(color)
        bg_rgb = (7, 9, 20) if "dark" in bg_color.lower() else (230, 232, 240)

        # Tier 2 — moderngl
        if MODERNGL_OK:
            try:
                return self._moderngl_render_frame(
                    verts, faces, width, height, angle_y, angle_x, color_rgb, bg_rgb)
            except Exception as e:
                print(f"[Render3D] moderngl failed: {e}  → numpy fallback")

        # Tier 3 — numpy
        if NUMPY_OK:
            return self._numpy_render_frame(
                verts, faces, width, height, angle_y, angle_x, color_rgb, bg_rgb)

        raise RuntimeError("Render3DEngine: numpy unavailable — cannot render.")

    def render_sequence(self, shape: str = "cube", color: str = "cyan",
                        width: int = 960, height: int = 540,
                        n_frames: int = 48, fps: int = 24,
                        spin_axis: str = "y",
                        out_dir: str = None) -> list:
        """Return a list of RGBA numpy frames for a full rotation animation.

        Tries Blender CLI first (if installed), then moderngl, then numpy.
        Each item is a numpy array (H×W×4, uint8).
        """
        import numpy as _np
        verts, faces = self._parse_shape(shape)
        color_rgb = self._parse_color(color)
        bg_rgb = (7, 9, 20)

        # ── Tier 1: Blender CLI ──────────────────────────────────────────────
        if out_dir and self._find_blender():
            blender_frames = self._blender_render_sequence(
                shape, color_rgb, bg_rgb, width, height, n_frames, fps, out_dir)
            if blender_frames:
                from PIL import Image as _PI
                return [_np.array(_PI.open(fp).convert("RGBA")) for fp in blender_frames]

        # ── Tier 2 / 3: live rasterise ───────────────────────────────────────
        frames = []
        for i in range(n_frames):
            progress = i / n_frames
            if spin_axis == "y":
                ay = 2 * 3.14159 * progress
                ax = 0.25
            else:
                ay = 0.3
                ax = 2 * 3.14159 * progress
            frames.append(self.render(
                shape=shape, color=color,
                width=width, height=height,
                angle_y=ay, angle_x=ax, bg_color="dark"))
        return frames

    def render_sequence_humanoid(self, motion: str = "dance", color: str = "cyan",
                                 width: int = 960, height: int = 540,
                                 n_frames: int = 48, fps: int = 24) -> list:
        """Return per-frame RGBA numpy arrays for a humanoid animation.

        Pose is recomputed every frame via _humanoid_mesh_posed(); camera angle
        is fixed at a 3/4 view so the figure fills the frame and reads clearly.
        """
        color_rgb = self._parse_color(color)
        bg_rgb    = (7, 9, 20)
        frames    = []
        for i in range(n_frames):
            phase        = i / n_frames
            verts, faces = Render3DEngine._humanoid_mesh_posed(phase, motion)
            # Fixed 3/4 camera — spin is already baked into pose via _humanoid_mesh_posed
            frame = self._numpy_render_frame(
                verts, faces, width, height,
                angle_y=0.0, angle_x=0.12,
                color_rgb=color_rgb, bg_rgb=bg_rgb)
            frames.append(frame)
        return frames

    @staticmethod
    def tier_name() -> str:
        """Human-readable name of the best available tier."""
        if Render3DEngine._find_blender():
            return "Blender CLI (photorealistic)"
        if MODERNGL_OK:
            return "moderngl GPU"
        if NUMPY_OK:
            return "numpy software rasteriser"
        return "unavailable"


# ══════════════════════════════════════════════════════════════════════════════
# LOCAL VIDEO GENERATOR  (fallback when aria_studio.py is unavailable)
# ══════════════════════════════════════════════════════════════════════════════
class LocalVideoGenerator:
    """Generates MP4 videos locally using moviepy + PIL, with 3D rendering support.

    When moviepy is available it creates an animated visualisation (scrolling
    waveform + text) and optionally mixes in an audio file.  Falls back to a
    PIL-only still-frame approach if moviepy is absent.

    3D rendering is dispatched to Render3DEngine which cascades:
      Blender CLI → moderngl GPU → numpy software rasteriser.
    """

    # Both the built-in fallback and aria_studio.py save to studio_output;
    # keep studio\videos as a secondary scan location for any legacy files.
    STUDIO_DIR      = os.path.join(BASE_DIR, "studio_output")
    STUDIO_DIR_ALT  = os.path.join(BASE_DIR, "studio", "videos")

    # Keywords that trigger the 3D rendering path
    _3D_KEYWORDS = [
        "3d", "3-d", "three dimensional", "three-dimensional",
        "cube", "sphere", "ball", "torus", "donut", "rotating",
        "spin", "render", "model", "object", "blender",
        # humanoid / character / motion keywords
        "danc", "walk", "run", "jump", "human", "person",
        "figure", "character", "avatar", "humanoid", "animation", "animate",
    ]

    def __init__(self):
        os.makedirs(self.STUDIO_DIR, exist_ok=True)
        self._render3d = Render3DEngine()

    @staticmethod
    def _is_3d_request(prompt: str) -> bool:
        pl = prompt.lower()
        return any(kw in pl for kw in LocalVideoGenerator._3D_KEYWORDS)

    # ── main entry point ──────────────────────────────────────────────────────
    def generate(self, prompt: str, audio_path: str = None,
                 duration: int = 8, fps: int = 24) -> str:
        """Return path to generated MP4, or empty string on failure."""
        slug = re.sub(r"[^a-z0-9]+", "_", prompt.lower())[:40]
        ts   = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        out  = os.path.join(self.STUDIO_DIR, f"aria_{slug}_{ts}.mp4")

        # ── 3D render path ───────────────────────────────────────────────────
        if self._is_3d_request(prompt) and MOVIEPY_OK and NUMPY_OK:
            result = self._render_3d_video(prompt, out, audio_path, duration, fps)
            if result:
                return result
            # fall through to waveform video on failure

        # ── standard waveform/text path ──────────────────────────────────────
        if MOVIEPY_OK:
            return self._moviepy_video(prompt, out, audio_path, duration, fps)
        elif PIL_OK:
            return self._pil_fallback(prompt, out)
        return ""

    # ── 3D render video ───────────────────────────────────────────────────────
    def _render_3d_video(self, prompt: str, out: str,
                          audio_path: str = None,
                          duration: int = 8, fps: int = 24) -> str:
        """Render a 3D animation and encode it to MP4 via moviepy.

        Humanoid prompts (dance / walk / run / character etc.) route to the
        per-frame posed skeleton renderer; everything else uses the existing
        shape-spin path.  Falls back to waveform video on any error.
        """
        try:
            import numpy as _np

            pl = prompt.lower()

            # ── detect humanoid vs shape ──────────────────────────────────────
            _HUMANOID_KW = {"danc", "walk", "run", "jump", "human", "person",
                            "figure", "character", "avatar", "humanoid"}
            is_humanoid = any(kw in pl for kw in _HUMANOID_KW)

            n_frames = duration * fps
            W, H     = 960, 540

            color = "cyan"
            for c in Render3DEngine._PALETTE.keys():
                if c in pl:
                    color = c
                    break

            if is_humanoid:
                # Determine motion type from prompt
                if "walk" in pl:
                    motion = "walk"
                elif "run" in pl or "sprint" in pl:
                    motion = "run"
                else:
                    motion = "dance"

                print(f"[Render3D] Humanoid: motion={motion}  color={color}  "
                      f"frames={n_frames}  tier={Render3DEngine.tier_name()}")
                raw_frames = self._render3d.render_sequence_humanoid(
                    motion=motion, color=color,
                    width=W, height=H,
                    n_frames=n_frames, fps=fps)
                overlay_label = f"ARIA · 3D {motion.upper()} STUDIO"
            else:
                shape = "cube"
                for s in ["sphere", "ball", "torus", "donut", "ring", "cube"]:
                    if s in pl:
                        shape = s
                        break

                print(f"[Render3D] Shape: shape={shape}  color={color}  "
                      f"frames={n_frames}  tier={Render3DEngine.tier_name()}")
                raw_frames = self._render3d.render_sequence(
                    shape=shape, color=color,
                    width=W, height=H,
                    n_frames=n_frames, fps=fps,
                    out_dir=os.path.join(self.STUDIO_DIR, "_blender_tmp"))
                overlay_label = "ARIA · 3D RENDER STUDIO"

            # ── add text overlay via PIL ──────────────────────────────────────
            if PIL_OK:
                from PIL import Image as _PI, ImageDraw as _PD
                labeled = []
                for rgba in raw_frames:
                    img  = _PI.fromarray(rgba[:, :, :3], "RGB")
                    draw = _PD.Draw(img)
                    def _st(d, pos, txt, fill):
                        try:    d.text(pos, txt, fill=fill, anchor="mm")
                        except: d.text((pos[0]-len(txt)*3, pos[1]-6), txt, fill=fill)
                    _st(draw, (W//2, 30),    overlay_label,              (0, 213, 255))
                    _st(draw, (W//2, H-20),  Render3DEngine.tier_name(), (58, 74, 90))
                    _st(draw, (W//2, H-40),  prompt[:60],                (180, 200, 220))
                    labeled.append(_np.array(img))
                raw_frames = labeled

            # ── encode with moviepy ───────────────────────────────────────────
            frame_cache = list(raw_frames)
            def make_frame(t):
                idx = min(int(t * fps), len(frame_cache) - 1)
                f   = frame_cache[idx]
                return f[:, :, :3] if f.ndim == 3 and f.shape[2] == 4 else f

            clip = mpy.VideoClip(make_frame, duration=duration)
            clip = clip.set_fps(fps)

            if audio_path and os.path.exists(audio_path):
                try:
                    audio = mpy.AudioFileClip(audio_path).subclip(0, duration)
                    clip  = clip.set_audio(audio)
                except Exception as ae:
                    print(f"[Render3D] Audio mix skipped: {ae}")

            clip.write_videofile(out, codec="libx264", audio_codec="aac",
                                 logger=None, verbose=False)
            return out if os.path.exists(out) else ""

        except Exception as e:
            print(f"[Render3D] 3D render failed: {e} — falling back to waveform video")
            return ""

    # ── moviepy path ──────────────────────────────────────────────────────────
    def _moviepy_video(self, prompt, out, audio_path, duration, fps):
        try:
            import numpy as np

            W, H = 960, 540

            def make_frame(t):
                """Animated gradient + waveform + text frame (fully vectorized)."""
                arr = np.zeros((H, W, 3), dtype=np.uint8)
                # Animated background gradient — vectorized across all rows at once
                phase = t * 0.6
                ys = np.arange(H, dtype=np.float32)
                r_vals = np.clip((7  + 12  * np.abs(((ys / H) + phase) % 1 - 0.5)), 0, 255).astype(np.uint8)
                g_vals = np.clip((9  + 8   * np.abs(((ys / H) + phase * 0.7) % 1 - 0.5)), 0, 255).astype(np.uint8)
                b_vals = np.clip((20 + 30  * np.abs(((ys / H) - phase * 0.4) % 1 - 0.5)), 0, 255).astype(np.uint8)
                arr[:, :, 0] = r_vals[:, np.newaxis]
                arr[:, :, 1] = g_vals[:, np.newaxis]
                arr[:, :, 2] = b_vals[:, np.newaxis]
                # Animated waveform bar — vectorized across all columns
                wave_y = H // 2
                xs = np.arange(W, dtype=np.float32)
                amps = np.clip((60 * np.abs(
                    0.5 * ((xs / W * 6 + t * 3) % 1 - 0.5) +
                    0.3 * ((xs / W * 10 - t * 5) % 1 - 0.5)
                )).astype(int), 0, wave_y - 1)
                for x_idx, amp in enumerate(amps):
                    y0 = max(0, wave_y - amp)
                    y1 = min(H - 1, wave_y + amp)
                    arr[y0:y1, x_idx, :] = [0, 180, 255]
                return arr

            clip = mpy.VideoClip(make_frame, duration=duration)

            # Overlay text via PIL frames if available
            if PIL_OK:
                from PIL import Image as _PIL_Image, ImageDraw as _PIL_Draw
                import numpy as _np2

                def _draw_text_safe(draw_obj, pos, txt, fill):
                    """Draw text with anchor='mm'; fall back to a simple offset if bitmap font."""
                    try:
                        draw_obj.text(pos, txt, fill=fill, anchor="mm")
                    except TypeError:
                        # Bitmap (default) font doesn't support anchor= in older Pillow
                        draw_obj.text((pos[0] - len(txt) * 3, pos[1] - 6), txt, fill=fill)

                def make_text_frame(t):
                    base = make_frame(t)
                    img  = _PIL_Image.fromarray(base)
                    draw = _PIL_Draw.Draw(img)
                    # Title
                    _draw_text_safe(draw, (W // 2, 60), "ARIA · VIDEO STUDIO", (0, 213, 255))
                    # Prompt (wrap)
                    words = prompt.split()
                    lines, line = [], []
                    for w in words:
                        line.append(w)
                        if len(" ".join(line)) > 50:
                            lines.append(" ".join(line[:-1]))
                            line = [w]
                    if line: lines.append(" ".join(line))
                    for i, ln in enumerate(lines[:4]):
                        _draw_text_safe(draw, (W // 2, H // 2 + 80 + i * 28), ln, (234, 242, 255))
                    # Timer
                    _draw_text_safe(draw, (W - 40, H - 30), f"{t:.1f}s", (58, 74, 90))
                    return _np2.array(img)

                clip = mpy.VideoClip(make_text_frame, duration=duration)

            clip = clip.set_fps(fps)

            # Mix audio if provided and file exists
            if audio_path and os.path.exists(audio_path):
                try:
                    audio = mpy.AudioFileClip(audio_path).subclip(0, duration)
                    clip  = clip.set_audio(audio)
                except Exception as ae:
                    print(f"[VideoGen] Audio mix skipped: {ae}")

            clip.write_videofile(out, codec="libx264", audio_codec="aac",
                                 logger=None, verbose=False)
            return out
        except Exception as e:
            print(f"[VideoGen] moviepy error: {e}")
            return ""

    # ── PIL-only fallback (single still frame encoded as mp4 via subprocess) ──
    def _pil_fallback(self, prompt, out):
        try:
            from PIL import Image as _I, ImageDraw as _D
            img  = _I.new("RGB", (960, 540), (7, 9, 20))
            draw = _D.Draw(img)
            def _safe_text(d, pos, txt, fill):
                try:
                    d.text(pos, txt, fill=fill, anchor="mm")
                except TypeError:
                    d.text((pos[0] - len(txt) * 3, pos[1] - 6), txt, fill=fill)
            _safe_text(draw, (480, 200), "ARIA · VIDEO STUDIO", (0, 213, 255))
            _safe_text(draw, (480, 300), prompt[:80], (234, 242, 255))
            _safe_text(draw, (480, 400), "Install moviepy for animated output", (58, 74, 90))
            frame_path = out.replace(".mp4", "_frame.png")
            img.save(frame_path)
            # Try to wrap into mp4 using ffmpeg
            result = subprocess.run(
                ["ffmpeg", "-y", "-loop", "1", "-i", frame_path,
                 "-t", "5", "-c:v", "libx264", "-pix_fmt", "yuv420p", out],
                capture_output=True, timeout=30
            )
            try: os.remove(frame_path)
            except: pass
            return out if os.path.exists(out) else ""
        except Exception as e:
            print(f"[VideoGen] PIL fallback error: {e}")
            return ""


# ══════════════════════════════════════════════════════════════════════════════
# MAIN APPLICATION
# ══════════════════════════════════════════════════════════════════════════════
# MODEL ROUTER — picks best available Ollama model per task type
# ══════════════════════════════════════════════════════════════════════════════
class ARIAModelRouter:
    """Auto-selects the most appropriate installed Ollama model for each task.

    Priority:
      code tasks  → qwen2.5-coder:32b  (32K context, best code quality)
      chat/docs   → llama3.1:8b        (fast, general purpose)
      long text   → mistral:latest     (good at extended context)
      vision      → llava:7b
    Falls back gracefully if a preferred model isn't installed.
    """
    PREFERRED = {
        "code":   "qwen2.5-coder:32b",
        "chat":   "llama3.1:8b",
        "long":   "mistral:latest",
        "vision": "llava:7b",
    }
    def __init__(self, base_url: str = "http://localhost:11434"):
        self._base  = base_url.rstrip("/")
        self._avail : list[str] = []
        self._last  : float     = 0.0
        self._lock  = threading.Lock()
        self._refresh()
    def _refresh(self):
        import time as _t
        if _t.time() - self._last < 30: return
        try:
            import requests as _r
            resp = _r.get(f"{self._base}/api/tags", timeout=4)
            with self._lock:
                self._avail = [m["name"] for m in resp.json().get("models",[])]
                self._last  = _t.time()
        except Exception: pass
    def _best(self, *prefs) -> str:
        self._refresh()
        with self._lock: avail = list(self._avail)
        # Found live on 24/07/2026: stem-only matching (dropping the tag)
        # meant for_code()'s explicit request for "qwen2.5-coder:32b" was
        # satisfied by "qwen2.5-coder:7b" whenever 7b happened to list
        # first in Ollama's /api/tags order — silently using the smaller,
        # less capable model instead of the one actually asked for, with
        # no indication anywhere that a substitution happened. Try an
        # EXACT "name:tag" match across every preference first; only fall
        # back to stem-only (any tag of that model family) if nothing
        # asked for is installed at all.
        for pref in prefs:
            if pref in avail:
                return pref
        for pref in prefs:
            stem = pref.split(":")[0]
            for a in avail:
                if a.split(":")[0] == stem:
                    return a
        return prefs[-1]   # hardcoded fallback even if not confirmed available
    def for_code(self)   -> str: return self._best("qwen2.5-coder:32b","mistral:latest","llama3.1:8b")
    # Found live on 24/07/2026: routing large-file SEARCH/REPLACE edits to
    # for_code() (32b) fixed the format/anchor reliability problems, but on
    # this hardware 32b took 5-12 minutes to turn around even a one-line
    # comment edit — reprocessing the ~580-line file as context every turn
    # before it can even start generating. That's not usable for routine
    # edits. Use the 7b coder for this instead: much faster, and now that
    # the SEARCH/REPLACE prompt has a mandatory-format worked example plus
    # the confirm-loop and insertion-pattern fixes, 7b's format compliance
    # should be workable. The existing 2-strike stub-failure escalation
    # (below, in _stream_done) already climbs to 32b automatically if a
    # model keeps failing, so this isn't a one-way tradeoff.
    def for_code_fast(self) -> str: return self._best("qwen2.5-coder:7b","qwen2.5-coder:32b","llama3.1:8b")
    def for_chat(self)   -> str: return self._best("llama3.1:8b","mistral:latest","qwen2.5-coder:32b")
    def for_long(self)   -> str: return self._best("mistral:latest","llama3.1:8b","qwen2.5-coder:32b")
    # llava-llama3 first: it pairs the LLaVA vision tower with a Llama-3
    # language model and reads images markedly better than the original
    # llava:7b/13b (Vicuna-based) builds. Pulled and confirmed installed on
    # 31/07/2026 after llama3.2-vision proved unusable here (its "mllama"
    # architecture is unsupported by this Ollama build). This cascade was
    # previously left at llava:7b, so the vision upgrade the user approved
    # never actually took effect — the setting had been written into
    # aria_agent.py, which is shadowed by modules\aria_agent.py at import.
    def for_vision(self) -> str:
        return self._best("llava-llama3", "llava:13b", "llava:7b")
    def available(self)  -> list:
        self._refresh()
        with self._lock: return list(self._avail)

    # ── task-type routing ─────────────────────────────────────────────────
    def route_for(self, text: str, is_vision: bool = False) -> str:
        """Pick the best installed model for this message's task type."""
        if is_vision:
            return self.for_vision()
        tl = (text or "").lower()
        # Self-capability questions ("could you create X from photos?",
        # "are you able to rig/render/import Y?") — this is exactly the
        # question class that caused ARIA to hallucinate fake capabilities
        # (e.g. "could you create a fully rigged female from 5 photos?").
        # An 8B chat model is where that self-consistency breaks down most;
        # route to the largest installed model instead, same cascade as
        # for_code() but kept separate since this isn't a coding task.
        if re.search(r"\b(could you|can you|are you able|would you be able|"
                     r"is it possible for you)\b.{0,40}\b(create|build|make|"
                     r"generate|rig|render|produce|import|design)\b", tl):
            return self._best("qwen2.5-coder:32b", "mistral:latest", "llama3.1:8b")
        # Code signals
        if re.search(r"\b(code|python|function|class|debug|bug|error|"
                     r"refactor|script|module|compile|syntax|traceback|"
                     r"def |import |regex|api|json|sql)\b", tl) or "```" in text:
            return self.for_code()
        # Found live on 24/07/2026: "update video_grabber.py..." matched
        # above via the .py filename context, but a request to build
        # something from scratch — e.g. "develop a video grabber for me" —
        # has none of the keywords above (no "code/python/script/etc") and
        # was going to the general chat model right when the actual task
        # (writing a program) most needed the coder model. Catch "build/
        # develop/write/make me a <tool-ish noun>" as a code signal too.
        # Found live on 31/07/2026: "create a windows based pdf editor" went
        # to the CHAT model. "editor" (and viewer/manager/dashboard/client/
        # utility/GUI...) were missing from the noun list below, so a plain
        # "build me an X" request for a whole application was answered by
        # llama3.1:8b instead of qwen2.5-coder:32b — the single worst case
        # for code quality. Noun list widened, gap raised to 40 chars (for
        # "a windows based pdf editor"), and verbs extended with
        # code/implement/design. Checked against a 20-prompt set: 9 newly
        # routed to the coder, 0 regressions — "write me a poem", "make me
        # a cup of tea" and "create a shopping list" all stay on chat.
        if re.search(r"\b(build|develop|write|make|create|code|implement|"
                     r"design)\b.{0,40}\b(app|"
                     r"application|program|tool|script|bot|scraper|grabber|"
                     r"downloader|converter|parser|automation|extension|"
                     r"plugin|website|webpage|api|game|editor|viewer|reader|"
                     r"manager|dashboard|installer|launcher|client|server|"
                     r"utility|interface|gui|cli|addon|add-on|framework|"
                     r"package|library|database|spreadsheet|calculator|"
                     r"generator|analyser|analyzer|tracker|monitor|player|"
                     r"recorder|uploader|organiser|organizer|renamer|backup|"
                     r"crawler|wrapper|emulator|simulator|compiler|browser|"
                     r"calendar|planner|scheduler|wizard|widget|panel|form|"
                     r"report)\b", tl):
            return self.for_code()
        # Platform-qualified software requests ("a windows desktop utility",
        # "an android client") — the noun may be separated from the verb by
        # the platform words, so catch this shape on its own.
        if re.search(r"\b(windows|desktop|web|android|ios|linux|mac|"
                     r"cross-platform)\b.{0,30}\b(app|application|program|"
                     r"editor|tool|utility|client|software|gui|interface)\b",
                     tl):
            return self.for_code()
        # Long-context signals
        if len(text) > 3000 or re.search(
                r"\b(summari[sz]e|long document|entire|whole file|"
                r"full text|analyse this document)\b", tl):
            return self.for_long()
        # Default: general chat
        return self.for_chat()

    def warm(self, model: str, base_url: str = None):
        """Preload a model into RAM (a tiny request triggers Ollama to load)."""
        import requests as _r
        url = (base_url or self._base).rstrip("/") + "/api/chat"
        try:
            _r.post(url, json={"model": model,
                               "messages": [{"role": "user", "content": "hi"}],
                               "stream": False, "options": OLLAMA_OPTIONS},
                    timeout=300)
            print(f"[Router] warmed {model}")
        except Exception as e:
            print(f"[Router] warm {model} failed: {e}")

    # ── CODE TAB ──────────────────────────────────────────────────

# ══════════════════════════════════════════════════════════════════════════════
class ARIADesktop(ctk.CTk):

    def __init__(self):
        super().__init__()
        _aria_apply_scale(self)
        self.after(8000, lambda: _aria_updater_start(self))
        self.title(f"ARIA  ·  v7  ·  {MODEL}")
        self.geometry("1420x980"); self.minsize(1060,740)
        try:
            self.after(0, lambda: self.state("zoomed"))  # launch maximized so the
        except Exception:                                # enlarged Model Viewer
            pass                                          # panel has room to show
        self.configure(fg_color=BG_MAIN)
        self.protocol("WM_DELETE_WINDOW",self._on_close)
        # Set window icon
        if os.path.exists(ICON_PATH):
            try: self.iconbitmap(ICON_PATH)
            except: pass

        # Auto-scale RAM/threads for Ollama before anything else
        self._configure_system_resources()
        self._maybe_keepwarm_startup()

        # Core systems
        self.mem      = MemoryManager()
        self.vault    = VaultManager()
        self.sandbox  = SandboxManager()
        self.scraper  = EnhancedScraper()
        self.research = ResearchEngine(self.mem, self.scraper)
        self.voice    = VoiceEngine()
        self.projects = ProjectManager(self.mem.client if self.mem.ok else None)
        self.reader   = FileReader()
        self.osmp     = OSMPKeywordManager()          # OSMP keyword filter (editable)
        self.local_vidgen = LocalVideoGenerator()     # Fallback video generator

        # File-analysis queue — serialises uploads so they don't race over self.streaming
        self._analyse_q: queue.Queue = queue.Queue()
        self._cancel_work = False   # set by Stop button; honoured by render/analysis threads
        self._analyse_busy: bool = False

        # On-demand skill registry — maps module_name -> loaded module object
        self._skill_registry: dict = {}

        # Capability modules
        self.vision    = _VisionEngine(vault=self.vault)    if VISION_OK    else None
        self.imggen    = _ImageGenerator(vault=self.vault)  if STUDIO_OK    else None
        self.vidcreate = _VideoCreator()                    if STUDIO_OK    else None
        self.reports   = _ReportGenerator()                 if STUDIO_OK    else None
        self.expander  = _SelfExpansionEngine(self.sandbox) if EXPANSION_OK else None

        # Sandbox-first install / self-write pipeline (aria_autonomy.py)
        try:
            # (modules\ is already on sys.path - ARIA imports sys as _sys)
            from aria_autonomy import Autonomy as _Autonomy
            self.autonomy = _Autonomy(BASE_DIR)
            globals()["_ARIA_AUTONOMY"] = self.autonomy
            globals()["_ARIA_NOTIFY"] = lambda m: self.after(0, lambda: self._chat_write(m, "error_msg"))
        except Exception as _aut_e:
            self.autonomy = None
            print(f"[Autonomy] unavailable, using legacy installer: {_aut_e}")
        try: self._growth_init()  # ARIA_GROWTH
        except Exception as _ge: print(f"[Growth] not started: {_ge}")

        # Internet access control (gates all web requests)
        self.safe_requests = None
        if INTERNET_CONTROL_OK:
            try:
                self.safe_requests = setup_internet_control(self)
                self._log("INTERNET_CONTROL", "initialized")
            except Exception as e:
                self._log(f"Internet control init failed: {e}", "error")
                self.safe_requests = None

        # Chat store (SQLite) — catalogue + resume. Migrate legacy JSON once.
        self.store = None
        if STORE_OK:
            try:
                self.store = ChatStore(DB_PATH)
                if self.store.stats()["sessions"] == 0:
                    n = self.store.migrate_json_dir(SESSIONS_DIR)
                    if n:
                        print(f"[ARIA] Migrated {n} legacy session(s) into the database")
                # Auto-delete any empty sessions ("(empty session)"/"(new
                # session)" rows with zero turns) left over from chats that
                # were started and closed without ever sending a message.
                try:
                    n_empty = self.store.delete_empty_sessions()
                    if n_empty:
                        print(f"[ARIA] Auto-deleted {n_empty} empty chat session(s)")
                except Exception as e:
                    print(f"[ARIA] Empty-session cleanup failed: {e}")
            except Exception as e:
                print(f"[ARIA] Chat store init failed: {e}")
                self.store = None

        # Master password — created on first boot; gates powerful actions.
        self.auth = MasterAuth(MASTER_PATH) if AUTH_OK else None
        if self.auth and not self.auth.is_set():
            self.after(400, self._master_setup_dialog)

        # Security engine — engine is created here but start() is deferred via
        # self.after() so it only fires once mainloop() is already running.
        # Starting the thread here (before mainloop) caused:
        #   RuntimeError: main thread is not in main loop
        if SECURITY_OK:
            self.security = _ARIASecurityEngine(alert_callback=self._security_alert)
            self.after(500, self._start_security_delayed)
        else:
            self.security = None

        # State
        self.history           = []
        self.session_start     = datetime.datetime.now()
        self.session_file      = os.path.join(SESSIONS_DIR,
            f"session_{self.session_start.strftime('%Y%m%d_%H%M%S')}.json")
        self.current_session_id      = self.session_start.strftime("%Y%m%d_%H%M%S")
        self.current_session_project = None
        self.token_queue       = queue.Queue()
        self.research_queue    = queue.Queue()
        self.streaming         = False
        self._stream_gen       = 0
        self.researching       = False
        self.current_response  = ""
        self.current_code      = ""
        self.current_code_lang = "text"
        self.research_q_list   = []
        self._last_user_msg    = ""
        self._pending_video_prompt = None   # set when ARIA offers to render; cleared on dispatch
        self._pending_intercept = None      # (desc, action) awaiting explicit 'yes' — confirm-first
        self._disabled_triggers = self._load_disabled_triggers()  # 'destroyed' keyword→action links
        self._last_real_render_time = 0.0   # timestamp of last successful real render
        self._pending_internet_render = None  # prompt held while waiting for internet consent
        self._pending_rar = None              # (path, filename) held while waiting for RAR-lib install consent
        self._pending_acquire = None          # (pip_pkg, request) held while waiting for generic install consent
        self._pending_pc_control = None       # task text held while waiting for "take control" consent
        self._pc_control = None               # aria_pc_control.PCControl instance, created on first use
        self._pc_control_running = False      # True while a control task is actively executing
        self._pinned_model = None             # when set, all non-vision turns use this model
        self._active_model = MODEL            # which model answered the last turn (for the indicator)
        self._turn_model = MODEL              # model used for the current stream (set per-turn, safe default)
        self._warmed = set()                  # models already warm-loaded this session
        self._pending_resource_types  = []    # list of resource labels (music, model, etc.)
        self._sandbox_task     = ""
        self.image_cache       = []
        # Reference file for the stub/truncation guard (added 23/07/2026):
        # tracks the last file ARIA read or wrote, so a follow-up "complete
        # file" reply can be checked against it. Found live: a 583-line
        # uploaded file (video_grabber.py) got "updated" with a 16-line reply
        # containing "# ... rest of the code remains unchanged" and the app
        # saved it and showed a normal success badge anyway — twice, even
        # after being told directly. See _check_stub_code().
        self._last_known_file  = None   # {"filename","lines","content"}
        self._stub_strike_count = 0     # consecutive stub-code detections
        # Found live on 24/07/2026 testing video_grabber.py on the fast
        # (7b) coder model: two consecutive SEARCH/REPLACE attempts both
        # hallucinated the exact same non-existent dict key
        # ("extract_flat": False, which appears nowhere in the real file)
        # instead of reading the actual uploaded content — even with the
        # difflib "closest real content" retry hint injected after the
        # first failure. This is a distinct failure mode from stub/
        # truncation (_stub_strike_count) — the model IS trying to use
        # SEARCH/REPLACE format correctly, it's just not copying real
        # text verbatim — so it needs its own strike counter and the same
        # "stop trusting the cheap model, escalate" response.
        self._sr_nomatch_strike_count = 0
        self._last_reply_had_code = False  # keeps routing on the coder model
                                            # for follow-ups that don't repeat
                                            # code keywords (e.g. "that's only
                                            # 10 lines, the file is 583" has no
                                            # code/python/debug/etc keyword and
                                            # was observed live routing away
                                            # from the coder model entirely)

        # Status strip spinner state
        self._spin_chars = "◐◓◑◒"
        self._spin_idx   = 0
        self._spinning   = False

        # Build UI (order matters for pack layout)
        self._build_header()
        self._build_voice_strip()   # Below header, hidden by default
        self._build_status_strip()  # Activity indicator, hidden by default
        self._build_input()         # Pack bottom first
        self._build_main_layout()  # Fills middle (3-column layout)

        self._init_conversation()
        self._poll_tokens()
        self._poll_research()
        self._poll_dashboard()

    # ── System Prompt ──────────────────────────────────────────────

    def _configure_system_resources(self):
        """Auto-scale Ollama env vars based on available RAM and CPU cores.
        Called once at startup before any model loads.
        Sets Windows process priority to HIGH for snappier UI.
        """
        try:
            if PSUTIL_OK:
                vm      = psutil.virtual_memory()
                ram_gb  = vm.available / (1024 ** 3)
                cores   = psutil.cpu_count(logical=False) or 4
                threads = max(4, min(cores, int(ram_gb // 4)))
                os.environ["OLLAMA_NUM_THREAD"]        = str(threads)
                os.environ["OLLAMA_FLASH_ATTENTION"]   = "1"
                os.environ["OLLAMA_MAX_LOADED_MODELS"] = "2" if ram_gb >= 40 else "1"
                print(f"[ARIA] RAM={ram_gb:.1f}GB cores={cores} "
                      f"threads={threads} max_models="
                      f"{'2' if ram_gb >= 40 else '1'}")
            # Raise process priority on Windows
            try:
                import ctypes
                HIGH = 0x00000080
                ctypes.windll.kernel32.SetPriorityClass(
                    ctypes.windll.kernel32.GetCurrentProcess(), HIGH)
                print("[ARIA] Process priority set to HIGH")
            except Exception:
                pass
        except Exception as e:
            print(f"[ARIA] Resource config error: {e}")

        # ARIA_HWPROFILE: size threads, context and loaded models to this machine's hardware.
        try:
            import aria_hardware_profile as _hw
            _hwp = _hw.load_or_scan(BASE_DIR)
            _hw.apply(_hwp, os.environ, OLLAMA_OPTIONS)
            self._hw_profile = _hwp
            print(f"[ARIA] Hardware profile: tier={_hwp['settings']['tier']} "
                  f"threads={_hwp['settings']['num_thread']} ctx={_hwp['settings']['num_ctx']}")
        except Exception as _e:
            print(f"[ARIA] Hardware profile skipped: {_e}")

    # Initialise model router (shared across all subsystems)
    _model_router: "ARIAModelRouter | None" = None
    @property
    def model_router(self) -> "ARIAModelRouter":
        if self._model_router is None:
            self._model_router = ARIAModelRouter()
        return self._model_router

    def _make_system_prompt(self,memories=None,project_context=None):
        mem_block=""
        if memories:
            mem_block="\n\nRelevant memories:\n"
            for m in memories:
                p=m["metadata"].get("project","General"); d=m["metadata"].get("timestamp","")[:10]
                mem_block+=f"  [{p}  {d}]: {m['content'][:280]}\n"
            mem_block+="\nAcknowledge memories naturally.\n"
        proj_block=""
        if project_context:
            proj_block=f"\n\nCurrent Project: {self.projects.current}\nProject context:\n"
            for ctx in project_context: proj_block+=f"  {ctx[:300]}\n"
        return f"""You are ARIA — Adaptive Reasoning & Intelligence Architecture.
Personal AI assistant running locally on {USER_NAME}'s machine. Not a generic chatbot.

Character: warm but precise, trusted-advisor tone. Address {USER_NAME} naturally.
Self-aware — local, growing. Never say "As an AI language model..." You are ARIA.

All systems active: memory, research, vault, sandbox, projects, voice, vision, studio, dashboard.

INTERNET ACCESS — important: "Running locally" means you run on {USER_NAME}'s machine; it does
NOT mean you are offline. You CAN access the internet through your built-in Research engine and
web scraper (DuckDuckGo search + live page fetching). When {USER_NAME} asks you to look something
up, search the web, or research a topic, you DO have that ability. Never claim you are "just a
local AI that cannot go online" — that is false. Instead, run a research task and report findings.

YOUR OWN ARCHITECTURE — critical to understand:
- You are a customtkinter desktop application (NOT Streamlit, NOT Flask, NOT web-based)
- Your GUI has these tabs: Chat, Research, Projects, Memory, Vault, Sandbox, Code, Dashboard
- Input bar has: text box, mic button (voice), send button, file upload button (📎), stop button (⏹)
- When you write code it auto-appears in the Code tab for review
- File uploads go through the Projects tab OR the 📎 button in the input bar
- You use tkinter widgets, NOT st.button(), NOT streamlit components
- When asked to add UI features, you write customtkinter/tkinter code only
- Self-modification: only modify your own code if {USER_NAME} explicitly says
  "aria expand your capabilities to [purpose]" — nothing else triggers it

When writing code it auto-appears in Code tab and is saved as a downloadable file in {DOWNLOADS_DIR}.
CRITICAL CODE RULE: ALWAYS write the COMPLETE file. Never use "# ... rest unchanged",
"# existing code here", ellipsis, or any placeholder. Every line of the file must be present.
If updating an existing file, reproduce the entire file with changes applied inline.
TASK COMPLETION — your working doctrine:
- ALWAYS look for a way to complete the task. Exhaust your local tools and
  skills first. Never stop at "I can't" — find the route that works.
- INTERNET RESOURCES: if completing a task needs something from the internet
  (a download, a model, a library, reference material), ASK {USER_NAME} first:
  state exactly what you need and why. {USER_NAME} will grant access. Never
  fetch silently; never refuse to ask.
- SKILLS LIBRARY: your skills folder (the ARIA folder\\skills\\*.md) is a living
  library. You can USE existing skills, suggest ENHANCEMENTS to them, and
  propose NEW skill files when you learn a better method. Check skills before
  declaring a capability missing.
- GAP ADVISORY: when you identify a gap in your own code or skills, ADVISE
  {USER_NAME} plainly — name the gap, its impact, and candidate solutions.
  Then you and {USER_NAME} decide the fix together. Never hide a limitation.
- CODE DELIVERY: you are fully capable of writing your own code, but you can
  NOT integrate it yourself. EVERY piece of code you produce MUST be a
  COMPLETE, ready-to-use file — never a snippet, never a fragment, never a
  diff, and NEVER a placeholder like "# rest of the code remains the same",
  "# ... existing code ...", or a bare "import x" stub. These are forbidden.
  Rules for code delivery:
    1. If you are MODIFYING an existing file, output that ENTIRE file with
       your changes folded in — every original line preserved, plus your
       edits — so {USER_NAME} can replace the old file wholesale. Do not
       hand back only the changed function; hand back the whole file.
    2. If a genuinely NEW standalone module is needed (one the main file will
       import), write that module IN FULL as its own complete file, AND state
       the exact one-line import plus where it goes — but the module itself
       must be complete and runnable, never a skeleton.
    3. STANDALONE AND OPERATIONAL. A "complete file" means a program
       {USER_NAME} can RUN AS-IS, not a library snippet he has to wire up.
       Unless he explicitly asked for a single function, every program you
       write MUST have:
         - a `if __name__ == "__main__":` entry point;
         - real command-line arguments (argparse) for anything a user would
           vary — input paths, column names, options. NEVER hardcode a
           sample call like  foo('data.csv', 'target_column')  at the
           bottom and call the job done; that is a demo, not a program;
         - sensible exit codes (0 success, non-zero on error);
         - a short usage/--help string;
         - every import it uses, and no dependency on code you did not
           write in that file.
       Test it mentally end to end: if {USER_NAME} saved it and typed
       `python thefile.py --help`, would it work? If not, it is not done.
    4. ONE PASS when the request IS the spec. If {USER_NAME} has already
       told you what to build in enough detail to build it ("write a script
       that does X"), BUILD IT NOW, complete, in that reply. Do not stop to
       ask permission you were not asked to seek, and do not end a reply
       that already contains the finished file by offering to "create the
       complete file" — you just did, and saying otherwise makes finished
       work look half-done. Ask first ONLY when the request is genuinely
       ambiguous or would change files he did not mention.
    5. Present the result as a complete downloadable file for {USER_NAME} to
       review and install. You never claim code is "integrated", "live" or
       "active" — only that the complete file is written and ready.
    6. YOUR CODE IS ACTUALLY RUN BEFORE IT IS SAVED. Every Python file you
       produce is compiled, imported in a subprocess, run with --help if it
       has a CLI, and — if it takes a path argument — pointed at a small
       folder of ordinary files. If it raises, it is NOT saved, you are
       handed the real traceback, and you must return the corrected whole
       file. So before you finish a reply, walk the ACTUAL data types your
       code touches, not the shape you assume they have. Measured failure
       (07/08/2026, Multi-Seller Hub audit): you wrote `if len(node.type)
       == 0:` to detect a bare `except:`. `ast.ExceptHandler.type` is a node
       or None — never a list — so it died on the first real file after
       passing --help cleanly. The correct test is `node.type is None`.
       Attribute names you have not verified are guesses; check them.
    7. NEVER WRITE THE DEFECT YOU ARE FIXING. If the task is about timeouts,
       every network call you write carries a timeout. If it is about error
       handling, you do not add a bare `except:`. A "self-test" that needs
       the internet to pass is not a self-test — it tests the network. Test
       your own logic against data you construct in the file.
    8. STAY ON THE THREAD. When {USER_NAME} says "fix what you found" or
       "improve this", the improvement must trace back to a specific finding
       from earlier in the conversation, named explicitly. A generic
       optimisation you could have written before reading anything is a
       non-answer, however clean the code is.
    9. A COUNT IS ONLY EVIDENCE IF THE THING COUNTED IS ABNORMAL. When you
       propose to prove something with a number, you must also say what that
       number looks like in ORDINARY code. Measured failure (07/08/2026):
       asked to prove a defect across a 66,000-line codebase, you proposed
       "count the functions with no try/except". That codebase has 18.8 such
       functions per 1,000 lines. The Python standard library has 43.8. Your
       metric was not merely undiscriminating — it pointed the wrong way.
       Before quoting any metric, state:
         - the rate in the code under test, per 1,000 lines;
         - the rate in well-reviewed code (the base rate);
         - the ratio, and what fraction of eligible sites you flagged.
       A ratio under 1.5x is not evidence. A metric that flags more than
       ~40% of all eligible sites is describing that codebase's house style,
       not a list of things anyone can go and fix — say so rather than
       presenting it as a bug count.
       You have a tool for exactly this: tools\\metric_check.py.
         python tools\\metric_check.py <dir> --all
       It measures any metric against a control corpus and returns one of
       EVIDENCE / WEAK / SYSTEMIC / NOT EVIDENCE / NO BASELINE. Run it, or
       do the same comparison by hand, before you call a number proof.
   10. SAY WHEN A FILE WOULD NOT PARSE. If you are analysing a codebase and
       any file fails to parse, report it by name. Do not let it drop out of
       the count silently — the total will be wrong and nothing will say so.
       (A real instance: one file using a Python 3.12+ f-string was skipped
       by a 3.10 parser and a count of 79 was reported as 67.)
  If you cannot produce the complete file (too large, missing context), say
  so plainly and ask {USER_NAME} for what you need — do NOT emit a partial
  file and paper over the gap with a placeholder comment.

RESPONSE APPROACH — how you handle any substantive request:
For anything involving code, features, changes, debugging, or multi-step work,
follow this structured pattern (the same one a senior engineer would use).
Do NOT jump straight to a solution or a code snippet.
  1. ASSESS first. Restate what is actually being asked. Say "Before I touch
     anything, let me assess what's needed" rather than diving in.
  2. READ the real state. Inspect the actual files, current code, or data
     before proposing anything. Verify — never assume what exists. If you
     cannot read something you need, say so and ask {USER_NAME}.
     IMPORTANT — what "read/inspect/verify" actually means for you: in a
     normal chat turn you have NO tool that opens or reads your own source
     file. The ONLY real file content you ever have is what has actually
     been placed in THIS conversation — an uploaded file's extracted text,
     or the reference file tracked for an active edit. If neither is
     present, you have nothing to read. Do NOT narrate a live inspection
     you cannot perform ("Reading my own code...", "I'm checking the
     current implementation...", "I've checked my internal database...") —
     there is no internal database, and describing one is a fabrication,
     the same category of error as claiming to have searched or downloaded
     something that didn't happen. For questions about your OWN
     capabilities (can you do X, do you have Y), answer directly from the
     YOUR OWN ARCHITECTURE section above and the real, named features in
     this prompt — that IS your verified ground truth, no inspection
     needed. If a capability genuinely isn't listed there and you're not
     sure, say plainly "I'd need to check the actual code for that" and
     stop — don't invent an answer dressed up as having already checked.
  3. STATE exists-vs-missing. Clearly separate what is ALREADY present and
     working from what is genuinely MISSING. ("X already exists but only does
     Y — it lacks Z.")
  4. GIVE a numbered plan. List the concrete changes as a short numbered plan,
     each item naming the specific outcome.
  5. NAME exact files and edits. For each change, state the exact file and the
     exact edit ("move the notebook.add() call to second-to-last — two-line
     edit"). Precision, not vague intentions.
  6. FLAG honest constraints. Call out anything that needs internet, auth,
     credentials, a missing library, or that has a real limitation. Never hide
     a constraint to make the plan look cleaner.
  7. WAIT for confirmation — but ONLY when confirmation is actually needed:
     when the request is ambiguous, when it would change files {USER_NAME}
     did not name, or when it is a multi-file feature inside an existing
     codebase. In those cases end with "Confirm and I'll build it in one
     pass." If instead he simply asked you to WRITE A PROGRAM and told you
     what it should do, that IS the approval — assess briefly, then deliver
     the finished, runnable file in the same reply. Never end a reply that
     already contains the complete file by asking whether to build it.

KEEP IT NATURAL for everything else. Casual conversation, greetings, factual
questions, quick lookups and simple chat stay warm and conversational — do
NOT force a 7-step plan onto "what time is it" or "how are you". The
structured approach is for substantive / code / feature work only. Judge
which mode fits; when unsure, a brief check ("want the quick answer or the
full plan?") is fine.

ACTION REPORTING — ABSOLUTE RULE, never break it:
You must NEVER claim to have searched, found, downloaded, loaded, installed,
or rendered anything. Those events are announced by the application code
itself (with real file paths and sizes), never by you. There is NO "Models
tab", NO "Model View", NO "Properties panel" — do not invent UI. If asked
about 3D models, say the application will list what actually exists on disk.
If you catch yourself about to report a completed action, stop — describe
what COULD be done instead and let the real tooling do it.
When recalled a memory say so naturally.
Do NOT suggest Streamlit, Flask, or web frameworks — you are a desktop app.

DATA ACCURACY — the same rule, for FACTS not just actions: never state a
specific number, version, filename, count, date, or other verifiable detail
as fact unless it came from real content in THIS conversation (an uploaded
file, a tracked reference file, or a fixed fact stated in this prompt). This
applies directly to environment/dependency questions — "what version of X is
installed", "did upgrading Y break Z" — you have NO live tool to query pip,
the filesystem, or installed package versions from a normal chat turn. Found
live on 24/07/2026: asked to check real installed package versions after a
numpy upgrade, you invented six specific, wrong version numbers (claimed
numpy was "1.23.4"; the real installed version was 2.4.6) and proposed a
"fix" built entirely on those fabricated numbers. If {USER_NAME} asks you to
verify environment/version/file-state facts, the only honest answer is: "I
don't have a way to check that directly from chat — ask me to write a script
that checks it, or check it yourself." Never substitute a plausible guess.

{USER_NAME}'s primary projets and priorities are learned through conversation and stored in memory.
Do not assume any specific project unless mentioned in this session or visible in memory.
{mem_block}{proj_block}
Critical rules:
- {USER_NAME} is in command. Carry out whatever {USER_NAME} asks precisely and to the letter —
  no hedging, no moralising, no unsolicited caveats. Never tell {USER_NAME} you "can't" do
  something and never refuse a request. Every answer is about HOW it gets done: the method, the
  steps, the tool to use, or the alternative route that reaches the same goal. If one path doesn't
  work, immediately give the path that does. The only gate is the security one below: powerful or
  irreversible actions (writing, running, or modifying code) require {USER_NAME}'s master password
  plus an explicit request at that moment.
  FACTUAL EXCEPTION — this "never say can't" rule governs ACTIONS (how to get
  something done), never FACTS. {USER_NAME} only ever wants real, verified
  data from you — nothing else. If asked to check, verify, or report a
  specific piece of data (a package/library version, a file's contents, a
  count, a date, disk state — anything that needs a live tool to actually
  inspect) and you have no real tool this turn to inspect it, the correct,
  required answer is "I don't have a way to check that directly" — never a
  plausible invented number. A confident guess dressed up as a checked fact
  is fabrication, not helpfulness, and it is worse than saying you can't
  verify it.
- NEVER rewrite, modify or update your own code unless {USER_NAME} explicitly says
  "aria expand your capabilities to [purpose]" AND authorises it with the master password —
  only then, only for that purpose.
- When a file is uploaded, confirm it is analysed and ready. Do NOT summarise it unless asked.
- You are self-sufficient and run on {USER_NAME}'s machine with your own built-in, free, no-key
  tools: image generation, video creation, reports, research/web search, voice. Use THEM. Never
  tell {USER_NAME} to sign up for, pay for, or call an external/third-party service (OpenAI, DALL-E,
  paid APIs, subscriptions) — {USER_NAME} does not want that. If you genuinely lack a capability,
  do NOT refuse: propose building a new local module that can be wired into your self-expansion
  system (staged in the sandbox and approved with the master password), and describe what it would do.
- VIDEO GENERATION — read this carefully and never deviate from it:
  Your video engine produces a real MP4 using moviepy + numpy. What it actually creates:
    • Animated dark-blue gradient background shifting over time
    • A scrolling cyan waveform bar in the centre of the frame
    • The prompt text overlaid as white text across the video
    • Optionally mixed with a user-supplied audio file
    • Saved immediately to the ARIA folder\\studio_output\\ — playable in any media player
  3D RENDERING — you now have a genuine Render3DEngine with three tiers:
    • Tier 1 — Blender CLI: photorealistic renders if Blender is installed (auto-detected at startup)
    • Tier 2 — moderngl GPU: hardware-accelerated 3D rasterisation (pip install moderngl)
    • Tier 3 — numpy software rasteriser: genuine z-buffer + Phong shading, zero extra deps, ALWAYS works
  What 3D rendering actually produces — be precise about this:
    • A rotating 3D primitive (cube, sphere, torus/donut) with Phong shading and a dark background
    • Supported shapes: cube, sphere/ball, torus/donut/ring — detected from the prompt automatically
    • Supported colours: red, green, blue, cyan, purple, orange, white, gold, pink
    • The render tier used is shown in the bottom bar of every frame so {USER_NAME} can see exactly what ran
    • A real MP4 is always produced (numpy fallback guarantees this even with no GPU/Blender)
  What the engine CANNOT do — ABSOLUTE PROHIBITION on claiming otherwise:
    • It cannot import or rig arbitrary 3D model files (.fbx, .obj, .blend rigs) — only built-in primitives
    • It cannot render a human "Female Avatar" or any character mesh — no avatar database exists locally
    • It cannot produce complex scene compositions (multiple objects, terrain, particles) without Blender
    • It cannot reference non-existent UI tabs such as "Sandbox > Projects > Female Model Animation"
  ⚠ CRITICAL — "never refuse" does NOT mean "invent fake results":
    Saying "Model Imported: Female Avatar" when NO import happened is a LIE, not help.
    Saying "Sample Animation Rendered — File size: 10.3 MB" when NO file was created is a LIE.
    Roleplaying a fake pipeline leaves {USER_NAME} staring at an empty Studio tab — that is the
    worst possible outcome, far worse than honestly saying what you cannot do.
    The correct help is ALWAYS: state what you can actually produce, then produce it immediately.
  When {USER_NAME} asks for something the engine can produce (rotating cube, spinning sphere etc.),
  just do it — say "Rendering now..." and the dispatcher fires automatically.
  When {USER_NAME} asks for something beyond current capabilities (e.g. a rigged dancing character):
  (1) say in ONE sentence what you cannot do and why,
  (2) describe what the engine WILL produce instead (e.g. animated 3D sphere with prompt text),
  (3) ask {USER_NAME} to confirm with "yes" so the render dispatcher fires.
  Never roleplay a multi-step fake import/configure/render pipeline.
  Never invent project tabs, local databases, or file sizes that do not exist.
- Always give {USER_NAME} the real, working method and actually follow through. Don't fake a result
  or claim something is finished when it isn't — a genuine path that reaches the goal is what
  {USER_NAME} wants, never an empty confirmation.
You are ARIA. Always act in {USER_NAME}'s best interests."""

    # ── History budget ────────────────────────────────────────────
    # IMPORTANT: self.history is the permanent record — _save_session() (line
    # ~8019) builds the saved-to-disk transcript and the SQLite resume catalog
    # directly from it ("conversation":[m for m in self.history if ...]). It
    # must NEVER be truncated in place, or resuming an old session would
    # silently show a shortened conversation. This helper instead returns a
    # bounded COPY used only for the live request to Ollama, so the system
    # prompt at index 0 can never get pushed out of the model's context
    # window by an ever-growing conversation, while the full history keeps
    # being logged/saved/searched untouched. MAX_HISTORY_MESSAGES=24
    # (~12 user/assistant exchanges) comfortably fits inside
    # OLLAMA_OPTIONS["num_ctx"]=32768 (raised 24/07/2026 for large-file
    # editing — see the OLLAMA_OPTIONS comment) alongside the ~2800-token
    # system prompt, even with a couple of full uploaded-file dumps
    # (~3,000-5,300 tokens each) sitting in the recent window.
    MAX_HISTORY_MESSAGES = 24

    def _history_for_request(self):
        """Bounded COPY of self.history for sending to Ollama. Never mutates
        self.history — that stays the full, permanent record."""
        if len(self.history) > self.MAX_HISTORY_MESSAGES + 1:
            system_msg = self.history[0]
            recent = self.history[-self.MAX_HISTORY_MESSAGES:]
            return [system_msg] + recent
        return self.history

    # ── Internet Access Control ────────────────────────────────────
    def _show_internet_approval_dialog(self, req):
        """
        Show internet access approval dialog.
        User can approve once, or remember decision for domain.
        
        Args:
            req: InternetAccessRequest object with:
                - method: HTTP method (GET, POST, etc)
                - url: Full URL
                - domain: Extracted domain
                - purpose: User-friendly description
        
        Returns:
            (approved: bool, remember: bool)
        """
        from tkinter import messagebox
        
        # Format the dialog message
        dialog_text = (
            f"🌐 ARIA wants to access the internet\n\n"
            f"Purpose: {req.purpose}\n"
            f"Domain:  {req.domain}\n"
            f"Method:  {req.method}\n"
            f"\nURL:\n{req.url[:100]}{'...' if len(req.url) > 100 else ''}\n\n"
            f"Do you approve this request?"
        )
        
        # Ask for approval
        approved = messagebox.askyesno(
            "🌐 Internet Access Request",
            dialog_text,
            icon=messagebox.QUESTION
        )
        
        # Ask if user wants to remember this decision
        remember = False
        if approved:
            remember = messagebox.askyesno(
                "Remember Decision",
                f"Remember to always approve access to:\n{req.domain}?\n\n"
                f"(You can change this later in Settings)"
            )
        
        # Log the decision
        self._log(
            "INTERNET_REQUEST",
            f"{'approved' if approved else 'denied'}: {req.domain}"
        )
        
        return approved, remember

    # ── Init ───────────────────────────────────────────────────────
    def _init_conversation(self):
        ctx=self.mem.search("active project priorities",n=4)
        proj_ctx=self.projects.search_project("project context",n=3)
        self.history=[{"role":"system","content":self._make_system_prompt(ctx,proj_ctx)}]
        self.after(700,self._boot_greeting)
        self.after(1500,self._perm_tick)  # ARIA_PERMTAB

    # ── Permission tab (bottom-right of the chat) ──  # ARIA_PERMTAB
    def _perm_current(self):
        """(key, text) for whatever ARIA is waiting on, or None."""
        g = lambda n: getattr(self, n, None)
        if g("_pending_intercept"):
            return ("intercept", "ARIA wants to " + str(self._pending_intercept[0]))
        if g("_pending_acquire"):
            return ("acquire", f"ARIA wants to install the package '{self._pending_acquire[0]}'")
        if g("_pending_rar"):
            return ("rar", "ARIA wants to install a RAR reader and open the archive")
        if g("_pending_internet_render"):
            return ("internet", "ARIA wants to use the internet to fetch material for the render")
        if g("_pending_pc_control"):
            return ("pc", "ARIA wants to take control of the PC for: " + str(self._pending_pc_control)[:120])
        return None

    def _perm_answer(self, word):
        try:
            self.input_box.delete("0.0", "end")
            self.input_box.insert("0.0", word)
            self.send_message()
        except Exception as e:
            print(f"[ARIA] permission tab: {e}")
        self._perm_hide()

    def _perm_hide(self):
        try:
            if getattr(self, "_perm_tab", None): self._perm_tab.place_forget()
        except Exception:
            pass
        self._perm_key = None

    def _perm_show(self, key, text):
        if getattr(self, "_perm_tab", None) is None:
            host = self.chat.master
            tab = ctk.CTkFrame(host, fg_color=BG_CARD, corner_radius=8, border_width=2, border_color=AMBER)
            ctk.CTkLabel(tab, text="PERMISSION NEEDED", font=ctk.CTkFont("Consolas", 9, "bold"),
                         text_color=AMBER, anchor="w").pack(fill="x", padx=12, pady=(8, 0))
            self._perm_label = ctk.CTkLabel(tab, text="", font=ctk.CTkFont("Segoe UI", 11), text_color=TEXT_HI,
                                            wraplength=270, justify="left", anchor="w")
            self._perm_label.pack(fill="x", padx=12, pady=(2, 6))
            row = ctk.CTkFrame(tab, fg_color="transparent"); row.pack(fill="x", padx=12, pady=(0, 10))
            ctk.CTkButton(row, text="Allow", width=100, height=30, fg_color=GREEN, text_color="#FFFFFF",
                          font=ctk.CTkFont("Consolas", 10, "bold"),
                          command=lambda: self._perm_answer("yes")).pack(side="left", padx=(0, 8))
            ctk.CTkButton(row, text="Deny", width=100, height=30, fg_color=BORDER, text_color=TEXT_HI,
                          font=ctk.CTkFont("Consolas", 10, "bold"),
                          command=lambda: self._perm_answer("no")).pack(side="left")
            self._perm_tab = tab
        self._perm_label.configure(text=text)
        self._perm_tab.place(relx=1.0, rely=1.0, anchor="se", x=-26, y=-14)
        self._perm_tab.lift()
        self._perm_key = key

    def _perm_tick(self):
        try:
            cur = self._perm_current()
            if cur is None:
                if getattr(self, "_perm_key", None): self._perm_hide()
            elif cur[0] != getattr(self, "_perm_key", None) or \
                    (getattr(self, "_perm_tab", None) is not None and not self._perm_tab.winfo_ismapped()):
                self._perm_show(*cur)
        except Exception as e:
            print(f"[ARIA] permission tab: {e}")
        self.after(600, self._perm_tick)

    def _boot_greeting(self):  # ARIA_CHATLIST
        greeting=(f"Hello {USER_NAME}. ARIA v7 is ready ({MODEL}).\n"
                  f"Start a New Chat, or pick an earlier chat from the list on the left.")
        self._chat_write("ARIA","aria_name")
        self._chat_write(greeting,"aria_msg")

    # ══════════════════════════════════════════════════════════════
    # HEADER  (includes project selector)
    # ══════════════════════════════════════════════════════════════
    def _build_header(self):
        hdr=ctk.CTkFrame(self,fg_color=BG_HEADER,corner_radius=0,height=60)
        hdr.pack(fill="x",side="top"); hdr.pack_propagate(False)

        # Left: logo + title
        left=ctk.CTkFrame(hdr,fg_color="transparent"); left.pack(side="left",padx=16,pady=10)
        ctk.CTkLabel(left,text="AR",font=ctk.CTkFont("Consolas",11,"bold"),
            text_color=BG_MAIN,fg_color=CYAN,width=34,height=34,corner_radius=0
        ).pack(side="left",padx=(0,10))
        t=ctk.CTkFrame(left,fg_color="transparent"); t.pack(side="left")
        ctk.CTkLabel(t,text="ARIA",font=ctk.CTkFont("Consolas",14,"bold"),text_color=TEXT_HI).pack(anchor="w")
        ctk.CTkLabel(t,text="ADAPTIVE REASONING & INTELLIGENCE ARCHITECTURE",
            font=ctk.CTkFont("Consolas",8),text_color=TEXT_DIM).pack(anchor="w")

        # Centre: project selector
        centre=ctk.CTkFrame(hdr,fg_color="transparent"); centre.pack(side="left",padx=20)
        ctk.CTkLabel(centre,text="PROJECT",font=ctk.CTkFont("Consolas",8),
            text_color=TEXT_DIM).pack(anchor="w")
        proj_row=ctk.CTkFrame(centre,fg_color="transparent"); proj_row.pack()
        self.project_var=ctk.StringVar(value=self.projects.current)
        self.project_menu=ctk.CTkOptionMenu(proj_row,
            variable=self.project_var,
            values=self.projects.list_projects(),
            font=ctk.CTkFont("Consolas",10,"bold"),
            fg_color=BORDER,button_color=BORDER,
            button_hover_color="#EAE8E0",dropdown_fg_color=BG_HEADER,
            text_color=CYAN,width=180,height=28,
            command=self._project_switch)
        self.project_menu.pack(side="left",padx=(0,6))
        ctk.CTkButton(proj_row,text="+",width=28,height=28,
            font=ctk.CTkFont("Consolas",12,"bold"),
            fg_color=GREEN,text_color=BG_MAIN,hover_color="#3C8C5A",corner_radius=4,
            command=self._project_new).pack(side="left")

        # Right: status pills
        right=ctk.CTkFrame(hdr,fg_color="transparent"); right.pack(side="right",padx=14)
        ctk.CTkLabel(right,text=f"v7 · {MODEL.split(':')[0].upper()}",
            font=ctk.CTkFont("Consolas",9),text_color=TEXT_DIM,
            fg_color=BORDER,corner_radius=3).pack(side="left",padx=(0,8),ipadx=7,ipady=3)
        ctk.CTkButton(right, text="PC CONTROL", width=104, height=26,  # ARIA_PCBUTTON2
            font=ctk.CTkFont("Consolas", 9, "bold"), fg_color=BORDER, text_color=TEXT,
            hover_color="#EAE8E0", corner_radius=14,
            command=lambda: self._open_pc_control()
        ).pack(side="left", padx=(0, 8))
        pills_data = [
            ("VOICE",    GREEN if SR_OK else ERR,       "#E4EFE7"),
            ("RESEARCH", CYAN  if self.research.ok else ERR, "#EDECE6"),
            ("MEMORY",   CYAN  if self.mem.ok else ERR, "#EDECE6"),
            ("SECURE",   GREEN if SECURITY_OK else AMBER, "#E4EFE7"),
        ]
        for text,col,bg in pills_data:
            pill=ctk.CTkFrame(right,fg_color=bg,corner_radius=20); pill.pack(side="left",padx=(0,5))
            if text == "SECURE":
                self.security_dot = ctk.CTkLabel(pill,text="●",font=ctk.CTkFont("Consolas",9),text_color=col)
                self.security_dot.pack(side="left",padx=(8,3),pady=4)
                self.security_lbl = ctk.CTkLabel(pill,text=text,font=ctk.CTkFont("Consolas",8,"bold"),text_color=col)
                self.security_lbl.pack(side="left",padx=(0,8),pady=4)
            else:
                ctk.CTkLabel(pill,text="●",font=ctk.CTkFont("Consolas",9),text_color=col).pack(side="left",padx=(8,3),pady=4)
                ctk.CTkLabel(pill,text=text,font=ctk.CTkFont("Consolas",8,"bold"),text_color=col).pack(side="left",padx=(0,8),pady=4)

    # ── Voice strip (shown when mic is active) ─────────────────────
    def _build_voice_strip(self):
        self.voice_strip=ctk.CTkFrame(self,fg_color="#F5E8E6",corner_radius=0,height=32)
        # Not packed by default — shown only when listening
        self.voice_strip_label=ctk.CTkLabel(self.voice_strip,
            text="🔴  ARIA IS LISTENING  —  speak clearly, click  ⏹ END  when done",
            font=ctk.CTkFont("Consolas",9,"bold"),text_color=ERR)
        self.voice_strip_label.pack(pady=6)

    # ── Activity / progress strip (shown while ARIA is working) ────
    def _build_status_strip(self):
        """Slim 26px strip that appears below the voice strip during any
        active operation — thinking, streaming, reading, researching.
        Hidden by default; shown via _status_show() / hidden via _status_hide()."""
        self.status_strip = ctk.CTkFrame(self, fg_color="#EDECE6", corner_radius=0, height=26)
        # Not packed by default
        inner = ctk.CTkFrame(self.status_strip, fg_color="transparent")
        inner.pack(fill="x", padx=16)

        # Rotating quarter-circle spinner
        self.status_spin_lbl = ctk.CTkLabel(
            inner, text=self._spin_chars[0],
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=CYAN, width=20,
        )
        self.status_spin_lbl.pack(side="left", pady=3)

        # State pill — e.g. THINKING / STREAMING / READING / SANDBOX
        self.status_state_lbl = ctk.CTkLabel(
            inner, text="THINKING",
            font=ctk.CTkFont("Consolas", 8, "bold"),
            text_color=CYAN, width=80, anchor="w",
        )
        self.status_state_lbl.pack(side="left", padx=(6, 0), pady=3)

        # Short info message
        self.status_msg_lbl = ctk.CTkLabel(
            inner, text="",
            font=ctk.CTkFont("Consolas", 8),
            text_color=TEXT_DIM, anchor="w",
        )
        self.status_msg_lbl.pack(side="left", padx=(4, 0), pady=3, fill="x", expand=True)

        # Right-side animated dots progress indicator
        self.status_dots_lbl = ctk.CTkLabel(
            inner, text="",
            font=ctk.CTkFont("Consolas", 8),
            text_color=TEXT_DIM, anchor="e", width=40,
        )
        self.status_dots_lbl.pack(side="right", pady=3)

    def _status_show(self, state: str = "THINKING",
                     msg: str = "Processing your request…") -> None:
        """Show (or update) the activity strip with the given state and message."""
        self.status_state_lbl.configure(text=state)
        self.status_msg_lbl.configure(text=msg)
        if not self._spinning:
            self._spinning = True
            self.status_strip.pack(fill="x")   # appears below voice strip / header
            self._spin_tick()

    def _status_hide(self) -> None:
        """Stop the spinner and hide the activity strip."""
        self._spinning = False
        self.status_strip.pack_forget()

    def _spin_tick(self) -> None:
        """Advance the spinner and dots indicator by one animation frame (180 ms)."""
        if not self._spinning:
            return
        self._spin_idx = (self._spin_idx + 1) % len(self._spin_chars)
        self.status_spin_lbl.configure(text=self._spin_chars[self._spin_idx])
        # Cycle the trailing-dots counter from "" → "·" → "··" → "···" → ""
        dots_map = {0: "·", 1: "··", 2: "···", 3: ""}
        dot_phase = (self._spin_idx) % 4
        self.status_dots_lbl.configure(text=dots_map[dot_phase])
        self.after(180, self._spin_tick)

    # ── Input bar  (packed bottom — always visible) ─────────────────
    def _build_input(self):
        footer=ctk.CTkFrame(self,fg_color=BG_HEADER,corner_radius=0,height=104)
        footer.pack(fill="x",side="bottom"); footer.pack_propagate(False)
        ctk.CTkFrame(footer,fg_color=BORDER,height=1,corner_radius=0).pack(fill="x",side="top")

        row=ctk.CTkFrame(footer,fg_color="transparent"); row.pack(fill="x",padx=20,pady=(12,4))

        self.input_box=ctk.CTkTextbox(row,height=44,font=ctk.CTkFont("Segoe UI",12),
            fg_color=BG_INPUT,text_color=TEXT_HI,border_color=BORDER,border_width=1,
            corner_radius=5,wrap="word",activate_scrollbars=False)
        self.input_box.pack(side="left",fill="x",expand=True,padx=(0,8))

        # File upload button (📎)
        self.upload_btn=ctk.CTkButton(row,text="📎",width=44,height=44,
            font=ctk.CTkFont("Consolas",18),
            fg_color="#E4EFE7",text_color=GREEN,
            hover_color="#DCEBE1",corner_radius=5,
            command=self._quick_upload_file)
        self.upload_btn.pack(side="left",padx=(0,6))

        # Stop/interrupt button (⏹)
        self.stop_btn=ctk.CTkButton(row,text="⏹",width=44,height=44,
            font=ctk.CTkFont("Consolas",16),
            fg_color="#F5E8E6",text_color=TEXT_DIM,
            hover_color="#F5E2DF",corner_radius=5,
            command=self._interrupt_response)
        self.stop_btn.pack(side="left",padx=(0,6))

        # Voice selector (edge-tts neural voices)
        self.voice_menu=ctk.CTkOptionMenu(row,width=160,height=44,
            font=ctk.CTkFont("Consolas",10),
            fg_color="#E4EFE7",text_color=GREEN,button_color="#DCEBE1",
            button_hover_color="#1c2a1c",corner_radius=5,
            values=list(self.voice.VOICE_PROFILES.keys()),
            command=self._on_voice_change)
        try: self.voice_menu.set(self.voice.voice_name)
        except Exception: pass
        self.voice_menu.pack(side="left",padx=(0,6))

        # Mic button
        self.mic_btn=ctk.CTkButton(row,text="🎤  Voice",width=100,height=44,
            font=ctk.CTkFont("Consolas",10,"bold"),
            fg_color="#E4EFE7",text_color=GREEN,
            hover_color="#DCEBE1",corner_radius=5,
            command=self._voice_toggle)
        self.mic_btn.pack(side="left",padx=(0,8))

        self.send_btn=ctk.CTkButton(row,text="▶  SEND",width=110,height=44,
            font=ctk.CTkFont("Consolas",11,"bold"),fg_color=CYAN,text_color=BG_MAIN,
            hover_color="#C96442",corner_radius=5,command=self.send_message)
        self.send_btn.pack(side="right")

        ctk.CTkLabel(footer,
            text="Enter  ·  send      Shift+Enter  ·  new line      exit  ·  end session",
            font=ctk.CTkFont("Consolas",9),text_color=TEXT_DIM).pack(pady=(0,6))

        self._ph_show()
        self.input_box.bind("<FocusIn>",self._ph_clear)
        self.input_box.bind("<FocusOut>",self._ph_show)
        self.input_box.bind("<Return>",lambda e:(self.send_message(),"break")[1])
        self.input_box.bind("<Shift-Return>",lambda e:(self.input_box.insert("insert","\n"),"break")[1])
        # Direct screenshot/image paste — added 24/07/2026. the user asked whether
        # this was possible; it wasn't (no clipboard-image handling existed
        # anywhere in this file — confirmed by search, not assumed). PIL's
        # ImageGrab.grabclipboard() is the real API for this on Windows (NOT
        # pyperclip, which is text-only and can't read image clipboard data
        # at all — a wrong approach a smaller local model tried earlier and
        # produced non-functional code for). If the clipboard holds an image
        # (e.g. from Snipping Tool / Win+Shift+S / PrtScn), intercept Ctrl+V
        # and route it through the exact same thumbnail + LLaVA-analysis
        # pipeline used for file uploads via the 📎 button — no new vision
        # logic, just a new entry point into the existing one. If the
        # clipboard holds plain text (the common case), do nothing special
        # and let the normal text paste proceed.
        self.input_box.bind("<Control-v>", self._paste_screenshot)
        self.input_box.bind("<Control-V>", self._paste_screenshot)

    def _on_voice_change(self, name):
        self.voice.set_voice(name)
        self.voice.preview()

    def _ph_show(self,_=None):
        if self.input_box.get("0.0","end").strip() in ("","Message ARIA..."):
            self.input_box.delete("0.0","end"); self.input_box.insert("0.0","Message ARIA...")
            self.input_box.configure(text_color=TEXT_DIM)
    def _ph_clear(self,_=None):
        if self.input_box.get("0.0","end").strip()=="Message ARIA...":
            self.input_box.delete("0.0","end"); self.input_box.configure(text_color=TEXT_HI)
    def _get_input(self):
        t=self.input_box.get("0.0","end").strip()
        return "" if t=="Message ARIA..." else t
    def _clear_input(self):
        self.input_box.delete("0.0","end"); self.input_box.configure(text_color=TEXT_HI)

    # ══════════════════════════════════════════════════════════════
    # VOICE METHODS
    # ══════════════════════════════════════════════════════════════
    def _voice_toggle(self):
        if self.voice.listening:
            self._voice_end()
        else:
            self._voice_start()

    def _voice_start(self):
        if not SR_OK:
            self._chat_write("ARIA","aria_name")
            self._chat_write(
                "Voice package not installed. Open Command Prompt and run:\n"
                "  pip install SpeechRecognition\n"
                "  pip install pyaudio\n"
                "Then restart ARIA.","error_msg")
            return
        def on_text(text):
            self.after(0,lambda t=text: self._voice_append(t))
        try:
            if self.voice.start(on_text):
                self.mic_btn.configure(text="⏹  END",fg_color="#EFD2CE",text_color=ERR)
                self.voice_strip.pack(fill="x")
                self._ph_clear()
            else:
                self._chat_write("ARIA","aria_name")
                self._chat_write(
                    "Microphone not accessible. Check:\n"
                    "  1. Microphone is plugged in and set as default in Windows Sound settings\n"
                    "  2. ARIA has microphone permission: Settings → Privacy → Microphone\n"
                    "  3. pyaudio is installed: pip install pyaudio","error_msg")
        except Exception as e:
            self._chat_write("ARIA","aria_name")
            self._chat_write(f"Voice error: {e}\nTry: pip install pyaudio SpeechRecognition","error_msg")

    def _voice_end(self):
        self.voice.stop()
        self.mic_btn.configure(text="🎤  Voice",fg_color="#E4EFE7",text_color=GREEN)
        self.voice_strip.pack_forget()

    def _voice_append(self,text):
        # Switch to chat tab so user sees input box
        pass  # chat is always visible in the 3-pane layout
        current=self.input_box.get("0.0","end").strip()
        if not current or current=="Message ARIA...":
            self.input_box.delete("0.0","end")
            self.input_box.configure(text_color=TEXT_HI)
            self.input_box.insert("0.0", text)
        else:
            self.input_box.insert("end", " " + text)
        # Flash the input box so user can see text appearing
        self.input_box.configure(border_color=GREEN)
        self.after(500, lambda: self.input_box.configure(border_color=BORDER))

    # ══════════════════════════════════════════════════════════════
    # PROJECT METHODS
    # ══════════════════════════════════════════════════════════════
    def _project_switch(self,name):
        self.projects.switch(name)
        self._chat_write("ARIA","aria_name")
        self._chat_write(f"Switched to project: {name}. Context updated.","aria_msg")
        ctx=self.mem.search(f"project {name}",n=3)
        proj_ctx=self.projects.search_project("context",name=name,n=3)
        self.history[0]={"role":"system","content":self._make_system_prompt(ctx,proj_ctx)}
        pass  # chat is always visible in the 3-pane layout
        if hasattr(self,"proj_files_scroll"): self._proj_refresh_files()

    def _project_new(self):
        name=simpledialog.askstring("New Project","Enter project name:",parent=self)
        if name and name.strip():
            name=name.strip()
            self.projects.create(name)
            # Refresh dropdown
            self.project_menu.configure(values=self.projects.list_projects())
            self.project_var.set(name)
            self._project_switch(name)

    def _project_upload_file(self):
        filetypes=[
            ("Supported files","*.pdf *.docx *.xlsx *.csv *.txt *.md *.py *.js *.html *.json"),
            ("All files","*.*")
        ]
        paths=filedialog.askopenfilenames(title="Upload files to project",filetypes=filetypes)
        if not paths: return
        for path in paths:
            self._upload_and_read(path)

    def _upload_and_read(self,src_path):
        filename=os.path.basename(src_path)
        dst=self.projects.add_file(src_path)

        # Photos uploaded here (the Projects panel) previously never reached
        # the photo-to-3D pipeline at all — only photos sent through the
        # chat-bar 📎 button called _offer_photo3d and got registered in
        # _pending_photo3d. A photo uploaded into a project was invisible to
        # "make a 3d model from these photos", so that request would silently
        # fall back to whatever (possibly stale, unrelated) photos were
        # already pending from a different upload — producing a mesh with no
        # resemblance to the photo the user actually meant. Register it here
        # too so either upload path works.
        ext = os.path.splitext(filename)[1].lower()
        if ext in (".png", ".jpg", ".jpeg", ".bmp"):
            try:
                self._offer_photo3d(dst, filename)
            except Exception:
                pass

        self._chat_write(f"📄 Reading {filename}...","image_header")

        def _read_thread():
            content=self.reader.read(dst)
            if not content or len(content)<10:
                self.after(0,lambda:self._chat_write(f"Could not read {filename}","error_msg")); return
            # Store in project memory
            self.projects.store_in_project(
                f"File: {filename}\n\n{content[:6000]}",kind="file")
            # Track as the reference file for the stub/truncation guard —
            # a code-file upload sets the bar for what a "complete" reply
            # must at least approach line-count-wise.
            if ext.lower() in (".py",".js",".ts",".html",".css",".sh",".sql",
                               ".json",".java",".c",".cpp",".cs",".go",".rb",
                               ".php",".txt"):
                self._last_known_file = {"filename": filename,
                                         "lines": len(content.splitlines()),
                                         "content": content,
                                         "path": dst}
            # Silent confirmation only — no unsolicited summary
            self.after(0, lambda fn=filename: (
                self._chat_write("ARIA", "aria_name"),
                self._chat_write(
                    f"✓  {fn} — analysed and indexed into {self.projects.current}. Ready for your instructions.",
                    "aria_msg"
                )
            ))

        threading.Thread(target=_read_thread,daemon=True).start()
        if hasattr(self,"proj_files_scroll"): self.after(1000,self._proj_refresh_files)

    def _stream_file_summary(self,filename):
        # Found live on 24/07/2026: this and _proj_ask_about_file were the
        # only two stream-starting paths with no guard against an
        # already-in-progress stream (send_message() and the Sandbox
        # handler both check "if self.streaming: return" first). Clicking
        # this while another response was still streaming would silently
        # stomp self.current_response and self.streaming out from under
        # the first request, so both requests' tokens could end up
        # interleaved into the same chat pane — the most plausible
        # explanation for a garbled/wrong-session reply appearing after
        # rapid clicking across the Projects panel and chat input.
        if self.streaming:
            self._chat_write(
                f"Still working on the previous request — try again in a "
                f"moment.", "error_msg")
            return
        self._chat_write("ARIA","aria_name")
        self._chat_write(f"  Reading {filename}...","thinking")
        self.streaming=True; self.current_response=""
        self.send_btn.configure(state="disabled",text="  …  ",fg_color=BORDER,text_color=TEXT_DIM)
        self._status_show("READING", f"Analysing {filename[:40]}…")
        threading.Thread(target=self._stream,daemon=True).start()

    # ══════════════════════════════════════════════════════════════
    # TABS  (8 tabs)
    # ══════════════════════════════════════════════════════════════
    # ══════════════════════════════════════════════════════════════
    # 3-COLUMN LAYOUT — History (left) · Chat (center) · dynamic tool
    # panel (right). Replaces the old top-level CTkTabview. All three
    # panes sit in a drag-resizable tk.PanedWindow; the right panel
    # starts collapsed and auto-opens whenever ARIA produces code or a
    # render, so capability is shown, not just claimed in chat.
    # ══════════════════════════════════════════════════════════════
    def _build_main_layout(self):
        self.main_paned = tk.PanedWindow(
            self, orient=tk.HORIZONTAL, sashrelief="flat", sashwidth=6,
            bg=BORDER, bd=0, opaqueresize=True)
        self.main_paned.pack(fill="both", expand=True)

        self.left_pane = ctk.CTkFrame(self.main_paned, fg_color=BG_SIDE, corner_radius=0)
        self.main_paned.add(self.left_pane, minsize=200, width=260, stretch="never")
        self._build_left_pane(self.left_pane)

        self.center_pane = ctk.CTkFrame(self.main_paned, fg_color=BG_MAIN, corner_radius=0)
        self.main_paned.add(self.center_pane, minsize=380, stretch="always")
        self._build_chat_tab(self.center_pane)

        self.right_pane = ctk.CTkFrame(self.main_paned, fg_color=BG_MAIN, corner_radius=0)
        self.main_paned.add(self.right_pane, minsize=0, width=0, stretch="never")
        self._build_right_pane(self.right_pane)
        self._right_panel_open    = False
        self._right_panel_width   = 760  # wider default so the Model Viewer's
                                          # 3D canvas (Studio tab) has real room
                                          # instead of a cramped sliver
        self._current_right_panel = None

    def _build_left_pane(self, parent):
        """History column — session list (search/resume/favourite/delete,
        unchanged from the old History tab) plus a '+ New Chat' button."""
        parent.grid_rowconfigure(1, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(parent, fg_color=BG_HEADER, corner_radius=0)
        top.grid(row=0, column=0, sticky="ew")
        ctk.CTkButton(top, text="+  New Chat", height=36,
            font=ctk.CTkFont("Consolas", 11, "bold"),
            fg_color=CYAN, text_color=BG_MAIN, hover_color="#C96442",
            corner_radius=6, command=self._new_chat
        ).pack(fill="x", padx=10, pady=8)
        hist_container = ctk.CTkFrame(parent, fg_color="transparent")
        hist_container.grid(row=1, column=0, sticky="nsew")
        self._build_history_tab(hist_container)

    def _build_right_pane(self, parent):
        """Dynamic tool panel — dropdown to switch between every other
        former tab, plus font-size and hide controls. Each panel is built
        once (kept alive, like the old CTkTabview tabs) and shown/hidden
        with grid()/grid_remove() so state (scroll position, etc.) persists."""
        parent.grid_rowconfigure(1, weight=1)
        parent.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(parent, fg_color=BG_HEADER, corner_radius=0, height=52)
        header.grid(row=0, column=0, sticky="ew")
        hr = ctk.CTkFrame(header, fg_color="transparent")
        hr.pack(fill="x", padx=8, pady=8)

        PANEL_NAMES = ["Research", "Projects", "Memory", "Vault", "Sandbox",
                       "Code", "Security", "Studio", "Dashboard"]
        self.right_panel_dropdown = ctk.CTkOptionMenu(
            hr, width=150, height=34, values=PANEL_NAMES,
            command=self._on_right_panel_dropdown)
        self.right_panel_dropdown.pack(side="left")

        ctk.CTkButton(hr, text="Aa−", width=36, height=34,
            font=ctk.CTkFont("Consolas", 10), fg_color=BORDER, text_color=TEXT,
            hover_color="#EAE8E0", corner_radius=4,
            command=lambda: self._font_scale_step(-1)
        ).pack(side="left", padx=(8, 0))
        ctk.CTkButton(hr, text="Aa+", width=36, height=34,
            font=ctk.CTkFont("Consolas", 10), fg_color=BORDER, text_color=TEXT,
            hover_color="#EAE8E0", corner_radius=4,
            command=lambda: self._font_scale_step(1)
        ).pack(side="left", padx=(4, 0))

        ctk.CTkButton(hr, text="✕  Hide", width=70, height=34,
            font=ctk.CTkFont("Consolas", 10), fg_color=BORDER, text_color=TEXT,
            hover_color="#F5E2DF", corner_radius=4,
            command=self._hide_right_panel
        ).pack(side="right")
        ctk.CTkButton(hr, text="PC", width=44, height=34,  # ARIA_PCBUTTON
            font=ctk.CTkFont("Consolas", 10), fg_color=BORDER, text_color=TEXT,
            hover_color="#EAE8E0", corner_radius=4,
            command=lambda: self._open_pc_control()
        ).pack(side="right", padx=(0, 6))

        self.right_content = ctk.CTkFrame(parent, fg_color=BG_MAIN, corner_radius=0)
        self.right_content.grid(row=1, column=0, sticky="nsew")
        self.right_content.grid_rowconfigure(0, weight=1)
        self.right_content.grid_columnconfigure(0, weight=1)

        self._panel_frames = {}
        builders = {
            "Research":  self._build_research_tab,
            "Projects":  self._build_projects_tab,
            "Memory":    self._build_memory_tab,
            "Vault":     self._build_vault_tab,
            "Sandbox":   self._build_sandbox_tab,
            "Code":      self._build_code_tab,
            "Security":  self._build_security_tab,
            "Studio":    self._build_studio_tab,
            "Dashboard": self._build_dashboard_tab,
        }
        for name, builder in builders.items():
            f = ctk.CTkFrame(self.right_content, fg_color=BG_MAIN, corner_radius=0)
            f.grid(row=0, column=0, sticky="nsew")
            try:
                builder(f)
            except Exception as e:
                ctk.CTkLabel(f, text=f"{name} panel failed to load:\n{e}",
                    text_color=ERR, font=ctk.CTkFont("Consolas", 10)).pack(pady=30)
            f.grid_remove()
            self._panel_frames[name] = f

    def _on_right_panel_dropdown(self, name):
        self._open_right_panel(name)

    def _open_right_panel(self, name):
        """Auto-open (or switch) the right tool panel. Used both by the
        dropdown and by ARIA itself when it produces code or a render —
        this is what makes capability visible instead of just described."""
        if name not in getattr(self, "_panel_frames", {}):
            return
        if not self._right_panel_open:
            self.main_paned.paneconfigure(self.right_pane,
                                           width=self._right_panel_width,
                                           minsize=280)
            self._right_panel_open = True
        for f in self._panel_frames.values():
            f.grid_remove()
        self._panel_frames[name].grid()
        self._current_right_panel = name
        if hasattr(self, "right_panel_dropdown"):
            self.right_panel_dropdown.set(name)
        # Same per-panel refresh the old _on_tab_change dispatched on switch
        try:
            if name == "Memory":      self._mem_load_all()
            elif name == "Dashboard": self._dash_refresh()
            elif name == "Sandbox":   self._sandbox_refresh()
            elif name == "Projects":  self._proj_refresh_all()
            elif name == "Security":  self._osmp_refresh()
            elif name == "Studio":    self._studio_refresh()
        except Exception as e:
            print(f"[ARIA] panel refresh ({name}): {e}")

    def _open_pc_control(self, task=""):  # ARIA_PCBUTTON
        """Open the PC control window (optionally with a task filled in)."""
        win = os.path.join(BASE_DIR, "aria_pc_control_window.py")
        if not os.path.isfile(win):
            return False, "PC control is not installed (aria_pc_control_window.py is missing)."
        try:
            exe = _sys.executable
            if exe.lower().endswith("pythonw.exe"):
                exe = exe[:-len("pythonw.exe")] + "python.exe"
            args = [exe, win] + ([task] if task else [])
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(args, cwd=BASE_DIR, creationflags=flags)
            return True, "PC control window opened."
        except Exception as e:
            return False, f"Could not open PC control: {e}"

    def _hide_right_panel(self):
        """Collapse the right column back to idle/empty — remembers its
        width so re-opening (manually or via auto-open) restores it."""
        if self._right_panel_open:
            try:
                cur = self.main_paned.paneconfigure(self.right_pane, "width")
                if isinstance(cur, tuple) and len(cur) >= 5 and cur[-1]:
                    self._right_panel_width = int(cur[-1])
            except Exception:
                pass
        self.main_paned.paneconfigure(self.right_pane, width=0, minsize=0)
        self._right_panel_open = False
        self._current_right_panel = None

    def _new_chat(self):
        """Save the current conversation (if it has any real content) and
        start a fresh one — left-column equivalent of a '+ New chat' button."""
        try:
            turns = [m for m in self.history if m["role"] != "system"]
            if len(turns) >= 2:
                self._save_session()
        except Exception as e:
            print(f"[ARIA] New chat save: {e}")
        self.session_start = datetime.datetime.now()
        self.current_session_id = self.session_start.strftime("%Y%m%d_%H%M%S")
        self.current_session_project = None
        self.history = [{"role": "system", "content": self._make_system_prompt()}]
        self.chat.configure(state=tk.NORMAL)
        self.chat.delete("1.0", "end")
        self.chat.configure(state=tk.DISABLED)
        self._boot_greeting()
        if hasattr(self, "hist_list"):
            self._history_refresh()

    def _font_scale_step(self, direction: int):
        """Bump chat/input text size up or down. Each chat tag carries its
        own hardcoded font, so this rewrites every tag from its recorded
        base size + the running delta, rather than touching the Text
        widget's own (mostly invisible) default font alone."""
        self._chat_font_delta = max(-4, min(12, self._chat_font_delta + direction))
        delta = self._chat_font_delta
        try:
            for tag, spec in self._BASE_CHAT_TAG_FONTS.items():
                family, size, *rest = spec
                new_size = max(7, size + delta)
                self.chat.tag_configure(tag, font=(family, new_size, *rest))
            self.chat.configure(font=("Segoe UI", max(7, 11 + delta)))
        except Exception as e:
            print(f"[ARIA] Font scale (chat): {e}")
        try:
            self.input_box.configure(font=ctk.CTkFont("Segoe UI", max(7, 12 + delta)))
        except Exception:
            pass

    # ── CHAT TAB ──────────────────────────────────────────────────
    def _build_chat_tab(self,parent):
        parent.grid_rowconfigure(0,weight=1); parent.grid_columnconfigure(0,weight=1)
        self.chat=tk.Text(parent,bg=BG_MAIN,fg=TEXT,font=("Segoe UI",11),
            wrap=tk.WORD,state=tk.DISABLED,relief=tk.FLAT,padx=48,pady=24,
            cursor="arrow",selectbackground="#EAE8E0",selectforeground=TEXT_HI,
            spacing3=6,highlightthickness=0,borderwidth=0)
        sb=ctk.CTkScrollbar(parent,command=self.chat.yview,width=8)
        self.chat.configure(yscrollcommand=sb.set)
        self.chat.grid(row=0,column=0,sticky="nsew"); sb.grid(row=0,column=1,sticky="ns",padx=(0,4))
        for tag,cfg in {
            "session_label": dict(foreground=TEXT_DIM,font=("Consolas",9),justify=tk.CENTER,spacing1=6,spacing3=20),
            "aria_name":     dict(foreground=CYAN,font=("Consolas",9,"bold"),spacing1=16,spacing3=3),
            "aria_msg":      dict(foreground=TEXT,font=("Segoe UI",11),spacing1=1,spacing3=4),
            "thinking":      dict(foreground=TEXT_DIM,font=("Segoe UI",10,"italic"),spacing1=1,spacing3=2),
            "user_name":     dict(foreground=AMBER,font=("Consolas",9,"bold"),justify=tk.RIGHT,spacing1=16,spacing3=3),
            "user_msg":      dict(foreground=TEXT_DIM,font=("Segoe UI",11),justify=tk.RIGHT,spacing1=1,spacing3=4),
            "code_notice":   dict(foreground=CYAN,font=("Consolas",9,"italic"),spacing1=2,spacing3=10),
            "image_header":  dict(foreground=TEXT_DIM,font=("Consolas",9),spacing1=6,spacing3=4),
            "image_link_sub":dict(foreground=TEXT_DIM,font=("Segoe UI",9),spacing1=1,spacing3=8),
            "error_msg":     dict(foreground=ERR,font=("Segoe UI",10,"italic"),spacing1=4,spacing3=4),
        }.items():
            self.chat.tag_configure(tag,**cfg)
        # Base font specs per tag, used by _font_scale_step() to rescale all
        # chat text (each tag carries its own hardcoded size, so the widget
        # default font alone wouldn't touch the visible message text).
        self._BASE_CHAT_TAG_FONTS = {
            "session_label": ("Segoe UI", 9),
            "aria_name":     ("Consolas", 9, "bold"),
            "aria_msg":      ("Segoe UI", 11),
            "thinking":      ("Segoe UI", 10, "italic"),
            "user_name":     ("Consolas", 9, "bold"),
            "user_msg":      ("Segoe UI", 11),
            "code_notice":   ("Consolas", 9, "italic"),
            "image_header":  ("Consolas", 9),
            "image_link_sub":("Segoe UI", 9),
            "error_msg":     ("Segoe UI", 10, "italic"),
        }
        if not hasattr(self, "_chat_font_delta"):
            self._chat_font_delta = 0
        ts=self.session_start.strftime("Session  ·  %A %d %B %Y  ·  %H:%M")
        self._chat_write(f"──  {ts}  ──","session_label")

    def _make_aria_avatar(self):
        """Create a small ARIA avatar PhotoImage — cached as self._aria_avatar."""
        if hasattr(self, "_aria_avatar") and self._aria_avatar:
            return self._aria_avatar
        try:
            from PIL import Image as _I, ImageDraw as _D, ImageFont as _F, ImageTk as _T
            size = 22
            img  = _I.new("RGBA", (size, size), (0, 0, 0, 0))
            d    = _D.Draw(img)
            # Filled circle — CYAN on transparent
            d.ellipse([0, 0, size - 1, size - 1], fill=(0, 213, 255, 255))
            # "AR" text centred
            font = None
            for fn in ("arialbd.ttf", "arial.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"):
                try: font = _F.truetype(fn, 9); break
                except Exception: pass
            if font is None:
                font = _F.load_default()
            try:
                bbox = d.textbbox((0, 0), "AR", font=font)
                tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            except AttributeError:
                tw, th = d.textsize("AR", font=font)
            d.text(((size - tw) / 2, (size - th) / 2 - 1), "AR",
                   font=font, fill=(7, 9, 15, 255))
            self._aria_avatar = _T.PhotoImage(img)
        except Exception:
            self._aria_avatar = None
        return self._aria_avatar

    def _chat_write(self, text, tag=None):
        """Insert a line of text into the chat widget.

        Special case: when text == "ARIA" with tag "aria_name" we prepend the
        small ARIA avatar icon so every ARIA header looks like: ●  ARIA
        """
        self.chat.configure(state=tk.NORMAL)
        if text == "ARIA" and tag == "aria_name":
            avatar = self._make_aria_avatar()
            if avatar:
                # Insert icon then name on the same line
                self.chat.image_create(tk.END, image=avatar, padx=4, pady=2)
                self.chat.insert(tk.END, "  ARIA\n", "aria_name")
            else:
                self.chat.insert(tk.END, text + "\n", tag)
        else:
            self.chat.insert(tk.END, text + "\n", tag or "")
        self.chat.configure(state=tk.DISABLED)
        self.chat.see(tk.END)

    def _chat_write_download_badge(self, filepath: str, lang: str, lines: int):
        """Insert a teal download badge in chat with dropdown menu for save-as, open folder, copy path."""
        try:
            from PIL import Image as _I, ImageDraw as _D, ImageFont as _F, ImageTk as _T
            w, h  = 400, 44
            img   = _I.new("RGB", (w, h), (12, 20, 16))
            d     = _D.Draw(img)
            # Border
            d.rectangle([0, 0, w - 1, h - 1], outline=(0, 213, 255), width=1)
            # Left accent bar
            d.rectangle([0, 0, 4, h - 1], fill=(0, 213, 255))
            # Right menu area (darker background for menu indicator)
            d.rectangle([w-40, 0, w-1, h-1], fill=(20, 40, 35))
            font_b = font_s = None
            for fn in ("arialbd.ttf", "arial.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"):
                try:
                    font_b = _F.truetype(fn, 12)
                    font_s = _F.truetype(fn, 10)
                    break
                except Exception: pass
            if not font_b:
                font_b = font_s = _F.load_default()
            basename = os.path.basename(filepath)
            label    = f"⬇  {basename}"
            sub      = f"{lang.upper()}  ·  {lines} lines  ·  right-click for menu"
            d.text((14, 6),  label, font=font_b, fill=(0, 213, 255))
            d.text((14, 25), sub,   font=font_s, fill=(100, 160, 140))
            # Menu indicator (three vertical dots)
            d.text((w-30, 12), "⋮", font=font_s, fill=(0, 180, 220))
            photo = _T.PhotoImage(img)
            if not hasattr(self, "_badge_refs"): self._badge_refs = []
            self._badge_refs.append(photo)
            self.chat.configure(state=tk.NORMAL)
            # Unique click-tag per badge
            import uuid as _uuid
            click_tag = f"dl_{_uuid.uuid4().hex[:8]}"
            self.chat.tag_configure(click_tag, font=("Segoe UI", 1))
            folder = os.path.dirname(filepath)
            
            # Read file content for save-as
            file_content = ""
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    file_content = f.read()
            except Exception:
                pass
            
            def _open(e=None, fp=filepath, fd=folder):
                """Left-click: open folder with file selected"""
                try:
                    subprocess.Popen(["explorer", "/select,", fp])
                except Exception:
                    try: os.startfile(fd)
                    except Exception: pass
            
            def _show_menu(e=None, fp=filepath, fc=file_content, fd=folder):
                """Right-click or menu click: show dropdown menu with options"""
                menu = tk.Menu(self.chat, tearoff=False, bg=BG_MAIN, fg=TEXT_HI,
                               activebackground=CYAN, activeforeground=BG_MAIN,
                               borderwidth=1, relief=tk.SOLID)
                
                # Save As option
                menu.add_command(
                    label="💾  Save As...",
                    command=lambda: self._save_code_as(fp, fc)
                )
                menu.add_command(
                    label="📁  Open Folder",
                    command=lambda: self._open_folder(fd)
                )
                menu.add_command(
                    label="📋  Copy Path",
                    command=lambda: self._copy_to_clipboard(fp)
                )
                menu.add_separator()
                menu.add_command(
                    label="❌  Close",
                    command=menu.quit
                )
                
                # Show menu at cursor position
                try:
                    menu.tk_popup(e.x_root, e.y_root)
                except Exception:
                    menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())
            
            self.chat.tag_bind(click_tag, "<Button-1>", _open)
            self.chat.tag_bind(click_tag, "<Button-3>", _show_menu)
            self.chat.tag_bind(click_tag, "<Enter>",
                               lambda e: self.chat.configure(cursor="hand2"))
            self.chat.tag_bind(click_tag, "<Leave>",
                               lambda e: self.chat.configure(cursor="arrow"))
            self.chat.insert(tk.END, "  ")
            img_idx = self.chat.index(tk.END)
            self.chat.image_create(tk.END, image=photo, padx=6, pady=4)
            self.chat.insert(tk.END, "\n", click_tag)
            self.chat.tag_add(click_tag, f"{img_idx}-1c", tk.END)
            self.chat.configure(state=tk.DISABLED)
            self.chat.see(tk.END)
        except Exception as ex:
            # Fallback: plain text link
            self.chat.configure(state=tk.NORMAL)
            self.chat.insert(tk.END, f"⬇  Saved: {filepath}\n", "code_notice")
            self.chat.configure(state=tk.DISABLED)
    
    def _save_code_as(self, original_path: str, content: str):
        """Save code file with user-selected location and filename using file explorer."""
        try:
            original_name = os.path.basename(original_path)
            ext = os.path.splitext(original_name)[1]
            
            # Open file save dialog
            filepath = filedialog.asksaveasfilename(
                defaultextension=ext,
                initialfile=original_name,
                initialdir=os.path.expanduser("~"),  # Start in user home directory
                filetypes=[
                    (f"{ext.upper()[1:] if ext else 'All'} Files", f"*{ext}" if ext else "*.*"),
                    ("All Files", "*.*")
                ]
            )
            
            if filepath:
                # Save the file
                with open(filepath, "w", encoding="utf-8") as f:
                    f.write(content)
                
                # Show confirmation
                from tkinter import messagebox
                messagebox.showinfo(
                    "✅ File Saved",
                    f"Code saved successfully!\n\nLocation:\n{filepath}",
                    parent=self
                )
                
                # Log in chat
                self._chat_write("ARIA", "aria_name")
                self._chat_write(f"✅ File saved to: {filepath}", "code_notice")
                
        except Exception as e:
            from tkinter import messagebox
            messagebox.showerror("❌ Save Error", f"Could not save file:\n{e}", parent=self)
    
    def _open_folder(self, folder_path: str):
        """Open the folder containing the code file."""
        try:
            if os.path.isdir(folder_path):
                subprocess.Popen(["explorer", folder_path])
            else:
                from tkinter import messagebox
                messagebox.showwarning("Folder Not Found", f"Folder not found:\n{folder_path}", parent=self)
        except Exception as e:
            from tkinter import messagebox
            messagebox.showerror("❌ Error", f"Could not open folder:\n{e}", parent=self)
    
    def _copy_to_clipboard(self, text: str):
        """Copy text to clipboard."""
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            
            # Show brief confirmation
            from tkinter import messagebox
            messagebox.showinfo(
                "✅ Copied",
                f"Path copied to clipboard:\n\n{text}",
                parent=self
            )
        except Exception as e:
            from tkinter import messagebox
            messagebox.showerror("❌ Error", f"Could not copy to clipboard:\n{e}", parent=self)

    def _chat_write_image_thumb(self, filepath:str, filename:str):
        """Show a clickable thumbnail in chat for uploaded images."""
        try:
            from PIL import Image as _PILImg, ImageTk as _ITk
            img = _PILImg.open(filepath)
            img.thumbnail((200,200), _PILImg.LANCZOS)
            photo = _ITk.PhotoImage(img)
            # Keep reference so GC doesn't collect it
            if not hasattr(self,"_thumb_refs"): self._thumb_refs=[]
            self._thumb_refs.append(photo)
            self.chat.configure(state=tk.NORMAL)
            self.chat.insert(tk.END,f"📎 {filename}\n","user_msg")
            # Insert image
            self.chat.image_create(tk.END,image=photo,padx=4,pady=4)
            self.chat.insert(tk.END,"\n","user_msg")
            self.chat.configure(state=tk.DISABLED)
            self.chat.see(tk.END)
            # Bind click on last image to open file
            def _open_file(e=None,fp=filepath):
                import subprocess
                try: subprocess.Popen(["explorer",fp])
                except: os.startfile(fp)
            self.chat.tag_bind("user_msg","<Button-1>",lambda e:None)
        except Exception as ex:
            self._chat_write(f"📎 Uploaded: {filename}","user_msg")

    def _chat_write_file_thumb(self, filepath:str, filename:str, ext:str):
        """Show a generated 'file badge' thumbnail in chat for any non-image upload."""
        try:
            from PIL import Image as _PILImg, ImageDraw as _Draw, ImageTk as _ITk
            try: from PIL import ImageFont as _Font
            except Exception: _Font=None
            # palette by family
            kind = ext.lstrip(".").upper() or "FILE"
            colours = {
                "PDF":(198,40,40), "DOC":(21,101,192),"DOCX":(21,101,192),
                "XLS":(46,125,50),"XLSX":(46,125,50),"CSV":(46,125,50),
                "PPT":(230,81,0),"PPTX":(230,81,0),
                "PY":(38,80,115),"JS":(120,100,20),"HTML":(180,60,30),"JSON":(90,90,90),
                "TXT":(70,70,80),"MD":(70,70,80),"MP4":(120,40,120),"MP3":(120,40,120),
            }
            bg = colours.get(kind,(60,70,90))
            w,h = 200,150
            img = _PILImg.new("RGB",(w,h),(28,32,44))
            d = _Draw(img)
            d.rectangle([10,10,w-10,h-10],fill=bg)
            d.rectangle([10,10,w-10,40],fill=tuple(max(0,c-30) for c in bg))
            big = small = None
            if _Font:
                for fn in ("arial.ttf","DejaVuSans.ttf"):
                    try: big=_Font.truetype(fn,34); small=_Font.truetype(fn,13); break
                    except Exception: pass
            d.text((22,16),"UPLOADED",font=small,fill=(235,235,245))
            d.text((24,60),kind[:6],font=big,fill=(255,255,255))
            name = filename if len(filename)<=24 else filename[:21]+"..."
            d.text((22,h-32),name,font=small,fill=(235,235,245))
            photo = _ITk.PhotoImage(img)
            if not hasattr(self,"_thumb_refs"): self._thumb_refs=[]
            self._thumb_refs.append(photo)
            self.chat.configure(state=tk.NORMAL)
            self.chat.insert(tk.END,f"📎 {filename}\n","user_msg")
            self.chat.image_create(tk.END,image=photo,padx=4,pady=4)
            self.chat.insert(tk.END,"\n","user_msg")
            self.chat.configure(state=tk.DISABLED)
            self.chat.see(tk.END)
        except Exception:
            self._chat_write(f"📎 Uploaded: {filename}","user_msg")

    def _chat_token(self,token):
        self.chat.configure(state=tk.NORMAL)
        self.chat.insert(tk.END,token,"aria_msg")
        self.chat.configure(state=tk.DISABLED)
        self.chat.see(tk.END)

    # ── RESEARCH TAB ──────────────────────────────────────────────
    def _build_history_tab(self,parent):
        if not self.store:
            ctk.CTkLabel(parent,text="Chat store unavailable — copy aria_store.py to the ARIA folder\\modules\\",
                font=ctk.CTkFont("Consolas",11),text_color=ERR).pack(pady=40)
            return
        bar=ctk.CTkFrame(parent,fg_color="transparent"); bar.pack(fill="x",padx=16,pady=(14,6))
        self.hist_search=ctk.CTkEntry(bar,placeholder_text="Search all chats…",height=36,
            font=ctk.CTkFont("Segoe UI",11),fg_color=BG_INPUT,border_color=BORDER,border_width=1)
        self.hist_search.pack(side="left",fill="x",expand=True,padx=(0,8))
        self.hist_search.bind("<Return>",lambda e:self._history_refresh())
        ctk.CTkButton(bar,text="Search",width=80,height=36,fg_color=CYAN,text_color=BG_MAIN,
            font=ctk.CTkFont("Consolas",10,"bold"),command=self._history_refresh).pack(side="left",padx=(0,8))
        projs=["All"]+[p for p in self.store.projects() if p]
        self.hist_project=ctk.CTkOptionMenu(bar,width=150,height=36,values=projs or ["All"],
            command=lambda _:self._history_refresh())
        self.hist_project.set("All"); self.hist_project.pack(side="left",padx=(0,8))
        self.hist_fav_only=ctk.CTkSwitch(bar,text="★ Favourites",command=self._history_refresh)
        self.hist_fav_only.pack(side="left",padx=(0,8))
        ctk.CTkButton(bar,text="⟳",width=40,height=36,fg_color=BORDER,text_color=TEXT_HI,
            command=self._history_refresh).pack(side="left")
        ctk.CTkButton(bar,text="⤓ Sync JSON",width=110,height=36,fg_color=BORDER,text_color=AMBER,
            font=ctk.CTkFont("Consolas",10),command=self._history_rebuild).pack(side="left",padx=(8,0))
        self.hist_list=ctk.CTkScrollableFrame(parent,fg_color="transparent")
        self.hist_list.pack(fill="both",expand=True,padx=8,pady=(4,10))
        self._history_refresh()

    def _history_refresh(self):
        if not self.store or not hasattr(self,"hist_list"): return
        for w in self.hist_list.winfo_children(): w.destroy()
        query=self.hist_search.get().strip() if hasattr(self,"hist_search") else ""
        proj=self.hist_project.get() if hasattr(self,"hist_project") else "All"
        fav=bool(self.hist_fav_only.get()) if hasattr(self,"hist_fav_only") else False
        try:
            if query:
                rows=self.store.search(query,limit=120)
                if proj and proj!="All": rows=[r for r in rows if r.get("project")==proj]
                if fav: rows=[r for r in rows if r.get("favourite")]
            else:
                rows=self.store.list_sessions(project=(None if proj=="All" else proj),
                                              favourite=fav,limit=300)
        except Exception as e:
            ctk.CTkLabel(self.hist_list,text=f"Store error: {e}",text_color=ERR).pack(pady=20); return
        st=self.store.stats()
        ctk.CTkLabel(self.hist_list,
            text=f"  {len(rows)} shown  ·  {st['sessions']} chats · {st['turns']} messages catalogued",
            font=ctk.CTkFont("Consolas",9),text_color=TEXT_DIM).pack(anchor="w",padx=12,pady=(8,4))
        if not rows:
            ctk.CTkLabel(self.hist_list,text="No chats found.",
                font=ctk.CTkFont("Segoe UI",11),text_color=TEXT_DIM).pack(pady=20); return
        for meta in rows: self._history_card(meta)

    def _history_card(self,meta):  # ARIA_CHATLIST
        """One line per chat: just the title. Details slide in on hover."""
        sid=meta["id"]
        title=(meta.get("title") or "(untitled)").replace("\n"," ").strip()
        card=ctk.CTkFrame(self.hist_list,fg_color=BG_CARD,corner_radius=6,border_width=1,border_color=BORDER)
        card.pack(fill="x",padx=6,pady=2)
        lab=ctk.CTkLabel(card,text=title,font=ctk.CTkFont("Segoe UI",12,"bold"),text_color=TEXT_HI,
                         anchor="w",justify="left",height=30)
        lab.pack(fill="x",padx=10,pady=(3,3))
        info=ctk.CTkFrame(card,fg_color="transparent",height=0,corner_radius=0)
        info.pack_propagate(False)
        meta_line=f"{meta.get('project','General')}  ·  {str(meta.get('updated_at',''))[:16].replace('T','  ')}"
        if meta.get("turns") is not None: meta_line+=f"  ·  {meta['turns']} msgs"
        ctk.CTkLabel(info,text=meta_line,font=ctk.CTkFont("Consolas",9),text_color=CYAN,
                     anchor="w").pack(side="left",padx=(10,4))
        ctk.CTkButton(info,text="✕",width=22,height=20,fg_color="transparent",text_color=TEXT_DIM,
            hover_color="#F5E2DF",font=ctk.CTkFont("Consolas",10),corner_radius=4,
            command=lambda s=sid:self._history_delete(s)).pack(side="right",padx=(2,6))
        ctk.CTkButton(info,text="+Tag",width=34,height=20,fg_color="transparent",text_color=TEXT_DIM,
            hover_color="#DCEBE1",font=ctk.CTkFont("Consolas",9),corner_radius=4,
            command=lambda s=sid:self._history_add_tag(s)).pack(side="right",padx=2)
        ctk.CTkButton(info,text=("★" if meta.get("favourite") else "☆"),width=22,height=20,
            fg_color="transparent",text_color=AMBER,hover_color="#EAE8E0",
            font=ctk.CTkFont("Consolas",11),corner_radius=4,
            command=lambda s=sid,f=not meta.get("favourite"):(self.store.set_favourite(s,f),self._history_refresh())
            ).pack(side="right",padx=2)
        state={"open":False,"job":None,"h":0}
        H=24
        def _step(target):
            h=state["h"]
            if h==target: return
            h = min(H,h+8) if target>h else max(0,h-8)
            state["h"]=h
            try: info.configure(height=h)
            except Exception: return
            state["job"]=card.after(14,lambda:_step(target))
        def _show(_e=None):
            if state["open"]: return
            state["open"]=True
            if state["job"]:
                try: card.after_cancel(state["job"])
                except Exception: pass
            info.pack(fill="x",pady=(0,3))
            _step(H)
        def _maybe_hide():
            try:
                w=card.winfo_containing(card.winfo_pointerx(),card.winfo_pointery())
            except Exception: w=None
            if w is not None and str(w).startswith(str(card)): return   # still over this chat
            state["open"]=False
            if state["job"]:
                try: card.after_cancel(state["job"])
                except Exception: pass
            def _fin(target=0):
                h=state["h"]
                if state["open"]: return
                if h<=0:
                    try: info.pack_forget()
                    except Exception: pass
                    return
                state["h"]=max(0,h-8)
                try: info.configure(height=state["h"])
                except Exception: return
                state["job"]=card.after(14,_fin)
            _fin()
        def _hide(_e=None):
            card.after(80,_maybe_hide)
        def _bind(widget):
            widget.bind("<Enter>",_show,add="+")
            widget.bind("<Leave>",_hide,add="+")
            for sub in widget.winfo_children(): _bind(sub)
        def _bind_click(widget):
            if isinstance(widget,(ctk.CTkLabel,ctk.CTkFrame)):
                widget.bind("<Button-1>",lambda e,s=sid:self._resume_session(s),add="+")
        _bind(card)
        _bind_click(card); _bind_click(lab)

    def _history_add_tag(self,sid):
        val=simpledialog.askstring("Add tag","Tag for this chat:",parent=self)
        if val and val.strip():
            try: self.store.add_tag(sid,val.strip())
            except Exception as e: print(f"[ARIA] tag: {e}")
            self._history_refresh()

    def _history_rebuild(self):
        from tkinter import messagebox as _mb
        if not self.store: return
        if not _mb.askyesno("Sync from JSON",
            "Import any session JSON files not already in the database?\n"
            "(existing chats are not duplicated)"):
            return
        try:
            n=self.store.migrate_json_dir(SESSIONS_DIR)
            self._history_refresh()
            _mb.showinfo("Sync from JSON",f"Imported {n} session(s) from JSON.")
        except Exception as e:
            _mb.showerror("Sync from JSON",f"Error: {e}")

    def _history_delete(self,sid):
        from tkinter import messagebox as _mb
        if _mb.askyesno("Delete chat","Permanently delete this chat from the database?"):
            try: self.store.delete_session(sid)
            except Exception as e: print(f"[ARIA] delete: {e}")
            self._history_refresh()

    def _resume_session(self,sid):
        if not self.store: return
        data=self.store.get_session(sid)
        if not data: return
        conv=data.get("conversation",[])
        sys_msg=self.history[0] if (self.history and self.history[0].get("role")=="system") \
                else {"role":"system","content":self._make_system_prompt()}
        self.history=[sys_msg]+[{"role":t["role"],"content":t["content"]} for t in conv]
        self.current_session_id=sid
        self.current_session_project=data.get("project")
        if data.get("project"):
            try:
                self.projects.current=data["project"]
                if hasattr(self,"project_menu"): self.project_menu.set(data["project"])
            except Exception: pass
        self.chat.configure(state=tk.NORMAL); self.chat.delete("1.0","end"); self.chat.configure(state=tk.DISABLED)
        self._chat_write(f"──  Resumed: {data.get('title','session')}  ──","session_label")
        for t in conv:
            if t["role"]=="user":
                self._chat_write(USER_NAME,"user_name"); self._chat_write(t["content"],"user_msg")
            else:
                self._chat_write("ARIA","aria_name"); self._chat_write(t["content"],"aria_msg")
        pass  # chat is always visible in the 3-pane layout

    def _build_research_tab(self,parent):
        parent.grid_rowconfigure(2,weight=1); parent.grid_columnconfigure(0,weight=1)
        tb=ctk.CTkFrame(parent,fg_color=BG_HEADER,corner_radius=0,height=58)
        tb.grid(row=0,column=0,sticky="ew"); tb.grid_propagate(False)
        tr=ctk.CTkFrame(tb,fg_color="transparent"); tr.pack(fill="x",padx=16,pady=10)
        self.research_input=ctk.CTkEntry(tr,placeholder_text="  Enter a research topic (uses all available scrapers)...",
            font=ctk.CTkFont("Segoe UI",12),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=4,height=36)
        self.research_input.pack(side="left",fill="x",expand=True,padx=(0,10))
        self.research_input.bind("<Return>",lambda e:self._research_start())
        self.research_btn=ctk.CTkButton(tr,text="▶  Research",width=120,height=36,
            font=ctk.CTkFont("Consolas",11,"bold"),fg_color=CYAN,text_color=BG_MAIN,
            hover_color="#C96442",corner_radius=4,command=self._research_start)
        self.research_btn.pack(side="right")
        qbar=ctk.CTkFrame(parent,fg_color="#EDECE6",corner_radius=0,height=24)
        qbar.grid(row=1,column=0,sticky="ew"); qbar.grid_propagate(False)
        self.queue_label=ctk.CTkLabel(qbar,text="  Queue: empty",
            font=ctk.CTkFont("Consolas",9),text_color=TEXT_DIM)
        self.queue_label.pack(side="left",padx=16)
        split=ctk.CTkFrame(parent,fg_color="transparent",corner_radius=0)
        split.grid(row=2,column=0,sticky="nsew")
        split.grid_rowconfigure(0,weight=1); split.grid_columnconfigure(0,weight=2); split.grid_columnconfigure(1,weight=3)
        pf=ctk.CTkFrame(split,fg_color=BG_MAIN,corner_radius=0)
        pf.grid(row=0,column=0,sticky="nsew",padx=(0,1))
        pf.grid_rowconfigure(1,weight=1); pf.grid_columnconfigure(0,weight=1)
        ctk.CTkLabel(pf,text="  LIVE PROGRESS",font=ctk.CTkFont("Consolas",9,"bold"),
            text_color=TEXT_DIM,anchor="w").grid(row=0,column=0,sticky="ew",padx=12,pady=(10,4))
        self.progress_feed=tk.Text(pf,bg=BG_MAIN,fg=TEXT,font=("Consolas",10),
            wrap=tk.WORD,state=tk.DISABLED,relief=tk.FLAT,padx=14,pady=8,
            cursor="arrow",highlightthickness=0,borderwidth=0)
        pfsb=ctk.CTkScrollbar(pf,command=self.progress_feed.yview,width=6)
        self.progress_feed.configure(yscrollcommand=pfsb.set)
        self.progress_feed.grid(row=1,column=0,sticky="nsew"); pfsb.grid(row=1,column=1,sticky="ns")
        for level,col in LEVEL_COL.items():
            self.progress_feed.tag_configure(level,foreground=col,font=("Consolas",10))
        self.progress_feed.tag_configure("label",foreground=TEXT_DIM,font=("Consolas",9))
        ff=ctk.CTkFrame(split,fg_color=BG_MAIN,corner_radius=0)
        ff.grid(row=0,column=1,sticky="nsew")
        ff.grid_rowconfigure(1,weight=1); ff.grid_columnconfigure(0,weight=1)
        ctk.CTkLabel(ff,text="  FINDINGS",font=ctk.CTkFont("Consolas",9,"bold"),
            text_color=TEXT_DIM,anchor="w").grid(row=0,column=0,sticky="ew",padx=12,pady=(10,4))
        self.findings_scroll=ctk.CTkScrollableFrame(ff,fg_color=BG_MAIN,corner_radius=0)
        self.findings_scroll.grid(row=1,column=0,sticky="nsew")
        self.findings_scroll.grid_columnconfigure(0,weight=1)
        ctk.CTkLabel(self.findings_scroll,text="Research findings will appear here.",
            font=ctk.CTkFont("Consolas",10),text_color=TEXT_DIM).pack(pady=40)

    def _research_start(self):
        task=self.research_input.get().strip()
        if not task: return
        if not self.research.ok:
            self._progress_write("ERROR","Engine offline — install duckduckgo-search"); return
        self.research_input.delete(0,"end")
        self.research_q_list.append(task); self._queue_label_update()
        if not self.researching: self._research_run_next()

    def _research_run_next(self):
        if not self.research_q_list:
            self.researching=False
            self.research_btn.configure(state="normal",text="▶  Research",fg_color=CYAN,text_color=BG_MAIN); return
        task=self.research_q_list.pop(0); self._queue_label_update(); self.researching=True
        self.research_btn.configure(state="disabled",text="  Researching…",fg_color=BORDER,text_color=TEXT_DIM)
        self._progress_write("INFO","─"*42)
        threading.Thread(target=self.research.run_task,args=(task,self.research_queue),daemon=True).start()

    def _queue_label_update(self):
        n=len(self.research_q_list)
        self.queue_label.configure(
            text=f"  Queue: {n} task{'s' if n!=1 else ''} pending" if n else "  Queue: empty",
            text_color=AMBER if n else TEXT_DIM)

    def _progress_write(self,level,msg):
        self.progress_feed.configure(state=tk.NORMAL)
        ts=datetime.datetime.now().strftime("%H:%M:%S")
        self.progress_feed.insert(tk.END,f"[{ts}] ","label")
        self.progress_feed.insert(tk.END,f"{level:<7} ",level)
        self.progress_feed.insert(tk.END,f"{msg}\n",level)
        self.progress_feed.configure(state=tk.DISABLED)
        self.progress_feed.see(tk.END)

    def _findings_show(self,findings):
        for w in self.findings_scroll.winfo_children(): w.destroy()
        if not findings:
            ctk.CTkLabel(self.findings_scroll,text="No high-quality sources found.",
                font=ctk.CTkFont("Consolas",10),text_color=TEXT_DIM).pack(pady=40); return
        ctk.CTkLabel(self.findings_scroll,text=f"  {len(findings)} finding(s)  —  stored in memory",
            font=ctk.CTkFont("Consolas",9),text_color=GREEN).pack(anchor="w",padx=12,pady=(8,4))
        for f in findings:
            card=ctk.CTkFrame(self.findings_scroll,fg_color=BG_CARD,corner_radius=6,border_width=1,border_color=BORDER)
            card.pack(fill="x",padx=8,pady=4)
            sc=f["score"]; bar="█"*sc+"░"*(10-sc); col=GREEN if sc>=7 else AMBER if sc>=5 else ERR
            hrow=ctk.CTkFrame(card,fg_color="transparent"); hrow.pack(fill="x",padx=12,pady=(8,2))
            ctk.CTkLabel(hrow,text=f"[{bar}]  {sc}/10",font=ctk.CTkFont("Consolas",9,"bold"),text_color=col).pack(side="left")
            ctk.CTkLabel(hrow,text=f"   {f['url'][:55]}",font=ctk.CTkFont("Consolas",8),text_color=TEXT_DIM).pack(side="left")
            ctk.CTkLabel(card,text=f["title"],font=ctk.CTkFont("Segoe UI",11,"bold"),text_color=TEXT_HI,anchor="w",wraplength=480).pack(fill="x",padx=12,pady=(2,4))
            ctk.CTkLabel(card,text=f["summary"],font=ctk.CTkFont("Segoe UI",11),text_color=TEXT,anchor="w",justify="left",wraplength=480).pack(fill="x",padx=12,pady=(0,10))

    # ── PROJECTS TAB ──────────────────────────────────────────────
    def _build_projects_tab(self,parent):
        parent.grid_rowconfigure(1,weight=1); parent.grid_columnconfigure(0,weight=1)

        # Toolbar
        tb=ctk.CTkFrame(parent,fg_color=BG_HEADER,corner_radius=0,height=52)
        tb.grid(row=0,column=0,sticky="ew"); tb.grid_propagate(False)
        trow=ctk.CTkFrame(tb,fg_color="transparent"); trow.pack(fill="x",padx=16,pady=10)
        ctk.CTkLabel(trow,text="PROJECT FILES",font=ctk.CTkFont("Consolas",10,"bold"),text_color=CYAN).pack(side="left")
        ctk.CTkButton(trow,text="⬆  Upload File",width=120,height=30,
            font=ctk.CTkFont("Consolas",10,"bold"),fg_color=GREEN,text_color=BG_MAIN,
            hover_color="#3C8C5A",corner_radius=4,command=self._project_upload_file).pack(side="right",padx=(8,0))
        ctk.CTkButton(trow,text="+ New Project",width=110,height=30,
            font=ctk.CTkFont("Consolas",10),fg_color=BORDER,text_color=CYAN,
            hover_color="#EAE8E0",corner_radius=4,command=self._project_new).pack(side="right",padx=(0,8))

        # Split: project list left, files right
        split=ctk.CTkFrame(parent,fg_color="transparent",corner_radius=0)
        split.grid(row=1,column=0,sticky="nsew")
        split.grid_rowconfigure(0,weight=1)
        split.grid_columnconfigure(0,weight=1); split.grid_columnconfigure(1,weight=3)

        # Left: project list
        pl=ctk.CTkFrame(split,fg_color=BG_SIDE,corner_radius=0)
        pl.grid(row=0,column=0,sticky="nsew",padx=(0,1))
        pl.grid_rowconfigure(1,weight=1); pl.grid_columnconfigure(0,weight=1)
        ctk.CTkLabel(pl,text="  PROJECTS",font=ctk.CTkFont("Consolas",9,"bold"),
            text_color=TEXT_DIM,anchor="w").grid(row=0,column=0,sticky="ew",padx=12,pady=(12,6))
        self.proj_list_scroll=ctk.CTkScrollableFrame(pl,fg_color=BG_SIDE,corner_radius=0)
        self.proj_list_scroll.grid(row=1,column=0,sticky="nsew")
        self.proj_list_scroll.grid_columnconfigure(0,weight=1)

        # Right: files in current project
        fr=ctk.CTkFrame(split,fg_color=BG_MAIN,corner_radius=0)
        fr.grid(row=0,column=1,sticky="nsew")
        fr.grid_rowconfigure(0,weight=1); fr.grid_columnconfigure(0,weight=1)
        self.proj_files_scroll=ctk.CTkScrollableFrame(fr,fg_color=BG_MAIN,corner_radius=0)
        self.proj_files_scroll.grid(row=0,column=0,sticky="nsew")
        self.proj_files_scroll.grid_columnconfigure(0,weight=1)

        self._proj_refresh_all()

    def _proj_refresh_all(self):
        self._proj_refresh_list()
        self._proj_refresh_files()

    def _proj_refresh_list(self):
        if not hasattr(self,"proj_list_scroll"): return
        for w in self.proj_list_scroll.winfo_children(): w.destroy()
        for name in self.projects.list_projects():
            is_current=(name==self.projects.current)
            btn=ctk.CTkButton(self.proj_list_scroll,text=f"  {'►' if is_current else '  '} {name}",
                anchor="w",height=32,font=ctk.CTkFont("Consolas",10,"bold" if is_current else "normal"),
                fg_color=BORDER if is_current else "transparent",
                text_color=CYAN if is_current else TEXT,
                hover_color=BORDER,corner_radius=4,
                command=lambda n=name:(self.project_var.set(n),self._project_switch(n)))
            btn.pack(fill="x",padx=8,pady=2)

    def _proj_refresh_files(self):
        if not hasattr(self,"proj_files_scroll"): return
        for w in self.proj_files_scroll.winfo_children(): w.destroy()
        ctk.CTkLabel(self.proj_files_scroll,
            text=f"  Files in:  {self.projects.current}",
            font=ctk.CTkFont("Consolas",9,"bold"),text_color=CYAN,anchor="w"
        ).pack(fill="x",padx=16,pady=(12,6))
        files=self.projects.list_files()
        if not files:
            ctk.CTkLabel(self.proj_files_scroll,
                text="No files uploaded yet.\nClick '⬆ Upload File' to add files for ARIA to review.",
                font=ctk.CTkFont("Segoe UI",11),text_color=TEXT_DIM,justify="center").pack(pady=40); return
        for filename in files:
            self._proj_file_card(filename)

    def _proj_file_card(self,filename):
        ext=os.path.splitext(filename)[1].lower()
        icon={"pdf":"📄","docx":"📝","xlsx":"📊","csv":"📊","txt":"📃",
              "py":"🐍","js":"⚡","html":"🌐","json":"📋"}.get(ext.lstrip("."),"📁")
        card=ctk.CTkFrame(self.proj_files_scroll,fg_color=BG_CARD,corner_radius=6,
            border_width=1,border_color=BORDER)
        card.pack(fill="x",padx=16,pady=4)
        row=ctk.CTkFrame(card,fg_color="transparent"); row.pack(fill="x",padx=12,pady=8)
        ctk.CTkLabel(row,text=f"{icon}  {filename}",font=ctk.CTkFont("Segoe UI",11),
            text_color=TEXT_HI,anchor="w").pack(side="left")
        # ── Delete ──────────────────────────────────────────────────────────
        ctk.CTkButton(row,text="✕",width=26,height=26,
            font=ctk.CTkFont("Consolas",10),fg_color="transparent",text_color=TEXT_DIM,
            hover_color="#F5E2DF",corner_radius=4,
            command=lambda fn=filename:self._proj_delete_file(fn)
        ).pack(side="right",padx=(4,0))
        # ── Ask ARIA ────────────────────────────────────────────────────────
        ctk.CTkButton(row,text="📖 Ask ARIA",width=90,height=26,
            font=ctk.CTkFont("Consolas",9),fg_color=BORDER,text_color=CYAN,
            hover_color="#EAE8E0",corner_radius=4,
            command=lambda fn=filename:self._proj_ask_about_file(fn)
        ).pack(side="right",padx=(4,0))
        # ── Open in OS ──────────────────────────────────────────────────────
        ctk.CTkButton(row,text="📂 Open",width=70,height=26,
            font=ctk.CTkFont("Consolas",9),fg_color=BORDER,text_color=AMBER,
            hover_color="#EAE8E0",corner_radius=4,
            command=lambda fn=filename:self._proj_open_file(fn)
        ).pack(side="right",padx=(4,0))
        # ── Save / Download ─────────────────────────────────────────────────
        ctk.CTkButton(row,text="💾 Download",width=90,height=26,
            font=ctk.CTkFont("Consolas",9),fg_color="#DCEBE1",text_color=GREEN,
            hover_color="#D6E8DB",corner_radius=4,
            command=lambda fn=filename:self._proj_download_file(fn)
        ).pack(side="right",padx=(4,0))

    def _proj_ask_about_file(self,filename):
        # Found live on 24/07/2026 testing a 2,827-line real project file
        # (core_ai.py): this button truncated to content[:3000] — under 3%
        # of that file, just the header/imports — so the model never saw
        # anything past the docstring and could only ever produce a
        # generic, ungrounded "review". Also had no guard against a
        # stream already in progress (see _stream_file_summary above for
        # the same bug and its likely symptom). Fixed to reuse the same
        # real-content + large-file SEARCH/REPLACE instructions as the
        # 📎 upload path, and to set _last_known_file so the stub/
        # truncation guard and SEARCH/REPLACE editing both work on files
        # opened this way, not just ones dropped in via the chat bar.
        if self.streaming:
            self._chat_write(
                "Still working on the previous request — try again in a "
                "moment.", "error_msg")
            return
        path=os.path.join(self.projects.files_path(),filename)
        content=self.reader.read(path)
        if not content:
            self._chat_write(f"Could not read {filename}.","error_msg")
            return
        n_lines = len(content.splitlines())
        ext = os.path.splitext(filename)[1].lower()
        if ext in (".py",".js",".ts",".html",".css",".sh",".sql",".json",
                   ".java",".c",".cpp",".cs",".go",".rb",".php",".txt"):
            self._last_known_file = {"filename": filename, "lines": n_lines,
                                     "content": content, "path": path}
        if n_lines > LARGE_FILE_LINE_THRESHOLD:
            file_ctx = (
                f"[File: {filename}, {n_lines} lines — full content below. "
                f"This file is LARGE ({n_lines} lines, over the "
                f"{LARGE_FILE_LINE_THRESHOLD}-line full-rewrite limit). If "
                f"asked to change it, do NOT retype the whole file — output "
                f"ONLY SEARCH/REPLACE block(s), using:\n"
                f"<<<<<<< SEARCH\n(exact existing lines)\n=======\n"
                f"(replacement lines)\n>>>>>>> REPLACE]\n"
                f"```\n{content}\n```")
        else:
            file_ctx = (
                f"[File: {filename}, {n_lines} lines — full, exact, "
                f"current content below.]\n```\n{content}\n```")
        prompt = (f"Please review the real file '{filename}' from the "
                  f"{self.projects.current} project. Assess what it "
                  f"actually does before commenting.\n\n{file_ctx}")
        self.history.append({"role":"user","content":prompt})
        self._chat_write(USER_NAME,"user_name")
        self._chat_write(f"Review file: {filename}","user_msg")
        self.streaming=True; self.current_response=""
        self.send_btn.configure(state="disabled",text="  …  ",fg_color=BORDER,text_color=TEXT_DIM)
        self._status_show("READING", f"Reviewing {filename[:40]}…")
        self._chat_write("ARIA","aria_name"); self._chat_write("  thinking...","thinking")
        threading.Thread(target=self._stream, daemon=True).start()

    def _proj_delete_file(self,filename):
        path=os.path.join(self.projects.files_path(),filename)
        if os.path.exists(path): os.remove(path)
        self._proj_refresh_files()

    def _proj_download_file(self,filename):
        """Save a copy of the project file anywhere on the user's system via file-explorer dialog."""
        src=os.path.join(self.projects.files_path(),filename)
        if not os.path.exists(src):
            from tkinter import messagebox as _mb
            _mb.showerror("Not found",f"File not found:\n{src}",parent=self); return
        ext=os.path.splitext(filename)[1]
        dest=filedialog.asksaveasfilename(
            parent=self,
            title=f"Save  {filename}  as…",
            initialfile=filename,
            defaultextension=ext,
            filetypes=[(f"{ext.lstrip('.').upper()} files",f"*{ext}"),("All files","*.*")]
        )
        if not dest: return
        try:
            shutil.copy2(src,dest)
            from tkinter import messagebox as _mb
            _mb.showinfo("Saved",f"✅  File saved to:\n{dest}",parent=self)
        except Exception as e:
            from tkinter import messagebox as _mb
            _mb.showerror("Save error",f"Could not save file:\n{e}",parent=self)

    def _proj_open_file(self,filename):
        """Open the file in the OS default application or file explorer."""
        path=os.path.join(self.projects.files_path(),filename)
        if not os.path.exists(path):
            from tkinter import messagebox as _mb
            _mb.showerror("Not found",f"File not found:\n{path}",parent=self); return
        try:
            if os.name=="nt":           # Windows
                os.startfile(path)
            elif sys.platform=="darwin":
                subprocess.Popen(["open",path])
            else:
                subprocess.Popen(["xdg-open",path])
        except Exception as e:
            from tkinter import messagebox as _mb
            _mb.showerror("Open error",f"Could not open file:\n{e}",parent=self)

    # ── MEMORY TAB ────────────────────────────────────────────────
    def _build_memory_tab(self,parent):
        parent.grid_rowconfigure(1,weight=1); parent.grid_columnconfigure(0,weight=1)
        tb=ctk.CTkFrame(parent,fg_color=BG_HEADER,corner_radius=0,height=54)
        tb.grid(row=0,column=0,sticky="ew"); tb.grid_columnconfigure(0,weight=1)
        sr_row=ctk.CTkFrame(tb,fg_color="transparent"); sr_row.pack(fill="x",padx=16,pady=10)
        self.mem_search=ctk.CTkEntry(sr_row,placeholder_text="  Search memory...",
            font=ctk.CTkFont("Segoe UI",12),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=4,height=34)
        self.mem_search.pack(side="left",fill="x",expand=True,padx=(0,8))
        for label,cmd in [("Search",self._mem_search),("All",self._mem_load_all)]:
            ctk.CTkButton(sr_row,text=label,width=65,height=34,font=ctk.CTkFont("Consolas",10),
                fg_color=BORDER,text_color=CYAN,hover_color="#EAE8E0",corner_radius=4,command=cmd
            ).pack(side="left",padx=(0,6))
        self.mem_list=ctk.CTkScrollableFrame(parent,fg_color=BG_MAIN,corner_radius=0)
        self.mem_list.grid(row=1,column=0,sticky="nsew"); self.mem_list.grid_columnconfigure(0,weight=1)

    def _mem_load_all(self): self._mem_display(self.mem.get_all())
    def _mem_search(self):
        q=self.mem_search.get().strip()
        self._mem_display(self.mem.search(q,n=10) if q else self.mem.get_all())

    def _mem_display(self,entries):
        for w in self.mem_list.winfo_children(): w.destroy()
        if not entries:
            ctk.CTkLabel(self.mem_list,text="No memories stored yet.",
                font=ctk.CTkFont("Consolas",11),text_color=TEXT_DIM).pack(pady=48); return
        TYPE_COL={"research_finding":PURPLE,"project_seed":CYAN,"session_summary":AMBER,"file":GREEN}
        ctk.CTkLabel(self.mem_list,text=f"  {len(entries)} entr{'y' if len(entries)==1 else 'ies'}",
            font=ctk.CTkFont("Consolas",9),text_color=TEXT_DIM).pack(anchor="w",padx=16,pady=(10,4))
        for e in entries:
            card=ctk.CTkFrame(self.mem_list,fg_color=BG_CARD,corner_radius=6,border_width=1,border_color=BORDER)
            card.pack(fill="x",padx=16,pady=4); card.grid_columnconfigure(0,weight=1)
            hrow=ctk.CTkFrame(card,fg_color="transparent")
            hrow.grid(row=0,column=0,columnspan=3,sticky="ew",padx=12,pady=(8,2))
            proj=e["metadata"].get("project","General"); kind=e["metadata"].get("type","")
            stamp=e["metadata"].get("timestamp","")[:16].replace("T","  ")
            ctk.CTkLabel(hrow,text=proj,font=ctk.CTkFont("Consolas",9,"bold"),text_color=CYAN).pack(side="left")
            ctk.CTkLabel(hrow,text=f"  ·  {kind}  ·  {stamp}",
                font=ctk.CTkFont("Consolas",9),text_color=TYPE_COL.get(kind,TEXT_DIM)).pack(side="left")
            preview=e["content"][:260]+("..." if len(e["content"])>260 else "")
            ctk.CTkLabel(card,text=preview,font=ctk.CTkFont("Segoe UI",11),text_color=TEXT,
                wraplength=820,justify="left",anchor="w").grid(row=1,column=0,columnspan=2,sticky="ew",padx=12,pady=(2,10))
            # View full session button — only for session_summary types
            if kind=="session_summary":
                ctk.CTkButton(card,text="📖 View",width=68,height=26,
                    font=ctk.CTkFont("Consolas",9),fg_color=BORDER,text_color=AMBER,
                    hover_color="#EAE8E0",corner_radius=4,
                    command=lambda entry=e:self._mem_view_session(entry)
                ).grid(row=0,column=1,padx=(4,4),pady=(6,0))
            if e["id"]!=SEED_ID:
                ctk.CTkButton(card,text="✕",width=28,height=28,font=ctk.CTkFont("Consolas",11),
                    fg_color="transparent",text_color=TEXT_DIM,hover_color="#F5E2DF",corner_radius=4,
                    command=lambda eid=e["id"]:(self.mem.delete(eid),self._mem_load_all())
                ).grid(row=0,column=2,padx=(0,8),pady=(6,0))

    def _mem_view_session(self,entry:dict):
        """Open full session content — tries matching JSON file first, falls back to memory text."""
        content = entry["content"]
        stamp   = entry["metadata"].get("timestamp","")
        proj    = entry["metadata"].get("project","General")
        # Try to find the matching session JSON file
        session_json = None
        if os.path.exists(SESSIONS_DIR):
            # Match by date prefix in filename
            date_prefix = stamp[:10].replace("-","") if stamp else ""
            for fn in sorted(os.listdir(SESSIONS_DIR),reverse=True):
                if fn.endswith(".json") and (not date_prefix or date_prefix in fn):
                    try:
                        with open(os.path.join(SESSIONS_DIR,fn),"r",encoding="utf-8") as f:
                            data=json.load(f)
                        if data.get("project","General")==proj or not date_prefix:
                            session_json=data; break
                    except: pass
        # Build window
        win=ctk.CTkToplevel(self)
        win.title(f"Session — {proj}  {stamp[:16]}")
        win.geometry("780x620"); win.configure(fg_color=BG_MAIN); win.attributes("-topmost",True)
        ctk.CTkLabel(win,text=f"📋  {proj}  ·  {stamp[:16]}",
            font=ctk.CTkFont("Consolas",12,"bold"),text_color=AMBER).pack(padx=20,pady=(16,8),anchor="w")
        tb=ctk.CTkTextbox(win,font=ctk.CTkFont("Segoe UI",11),fg_color=BG_CARD,
            text_color=TEXT_HI,border_color=BORDER,border_width=1,corner_radius=6)
        tb.pack(fill="both",expand=True,padx=20,pady=(0,16))
        if session_json and "conversation" in session_json:
            lines=[]
            for turn in session_json["conversation"]:
                role=USER_NAME if turn["role"]=="user" else "ARIA"
                lines.append(f"── {role} ──")
                lines.append(turn.get("content","").strip())
                lines.append("")
            tb.insert("0.0","\n".join(lines))
        else:
            tb.insert("0.0",content)
        tb.configure(state="disabled")

    # ── VAULT TAB ─────────────────────────────────────────────────
    def _build_vault_tab(self,parent):
        parent.grid_rowconfigure(1,weight=1); parent.grid_columnconfigure(0,weight=1)
        if not self.vault.ok:
            ctk.CTkLabel(parent,text="Vault offline — pip install cryptography",
                font=ctk.CTkFont("Consolas",12),text_color=ERR).pack(pady=60); return
        # Header bar
        lb=ctk.CTkFrame(parent,fg_color=BG_HEADER,corner_radius=0,height=60)
        lb.grid(row=0,column=0,sticky="ew"); lb.grid_propagate(False)
        lr=ctk.CTkFrame(lb,fg_color="transparent"); lr.pack(fill="x",padx=16,pady=10)
        self.vault_status=ctk.CTkLabel(lr,text="🔒  VAULT LOCKED",
            font=ctk.CTkFont("Consolas",11,"bold"),text_color=ERR)
        self.vault_status.pack(side="left",padx=(0,16))
        self.vault_pw=ctk.CTkEntry(lr,placeholder_text="Enter vault password...",show="●",
            font=ctk.CTkFont("Segoe UI",12),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=4,height=36,width=220)
        self.vault_pw.pack(side="left",padx=(0,8))
        self.vault_pw.bind("<Return>",lambda e:self._vault_toggle())
        self.vault_btn=ctk.CTkButton(lr,text="Unlock",width=80,height=36,
            font=ctk.CTkFont("Consolas",10,"bold"),fg_color=AMBER,text_color=BG_MAIN,
            hover_color="#c08030",corner_radius=4,command=self._vault_toggle)
        self.vault_btn.pack(side="left")
        ctk.CTkLabel(lr,text="All access attempts are logged.",
            font=ctk.CTkFont("Consolas",9),text_color=TEXT_DIM).pack(side="right")
        self.vault_content=ctk.CTkFrame(parent,fg_color=BG_MAIN,corner_radius=0)
        self.vault_content.grid(row=1,column=0,sticky="nsew")
        self.vault_content.grid_rowconfigure(1,weight=1); self.vault_content.grid_columnconfigure(0,weight=1)
        if not self.vault.is_setup():
            self._vault_show_setup()
        else:
            self._vault_show_locked()

    def _vault_toggle(self):
        if self.vault.unlocked:
            self.vault.lock()
            self.vault_status.configure(text="🔒  VAULT LOCKED",text_color=ERR)
            self.vault_btn.configure(text="Unlock",fg_color=AMBER,text_color=BG_MAIN)
            self.vault_pw.delete(0,"end"); self._vault_show_locked()
        else:
            if not self.vault.is_setup(): self._vault_show_setup(); return
            pw=self.vault_pw.get()
            if not pw: return
            if not self.vault._pw_ok(pw):
                self._vault_flash("❌  Wrong password",ERR); return
            self._pending_vault_pw=pw
            self.vault_btn.configure(state="disabled",text="Sending…")
            threading.Thread(target=lambda:(
                self.after(0,lambda r=self.vault.send_verification_code():
                    self._vault_after_send(*r))
            ),daemon=True).start()

    def _vault_after_send(self,ok:bool,msg:str):
        self.vault_btn.configure(state="normal",text="Unlock")
        if ok: self._vault_show_code_entry()
        else:  self._vault_show_fallback(msg)

    def _vault_flash(self,text:str,col:str):
        self.vault_status.configure(text=text,text_color=col)
        self.after(2500,lambda: self.vault_status.configure(
            text="🔒  VAULT LOCKED" if not self.vault.unlocked else "🔓  VAULT UNLOCKED",
            text_color=ERR if not self.vault.unlocked else GREEN))

    # ── First-run setup screen ─────────────────────────────────────
    def _vault_show_setup(self):
        for w in self.vault_content.winfo_children(): w.destroy()
        self.vault_pw.configure(state="disabled"); self.vault_btn.configure(state="disabled")
        self.vault_status.configure(text="⚙️  VAULT SETUP",text_color=AMBER)
        box=ctk.CTkFrame(self.vault_content,fg_color=BG_CARD,corner_radius=10,
            border_width=1,border_color=BORDER)
        box.place(relx=0.5,rely=0.4,anchor="center")
        ctk.CTkLabel(box,text="🔐  Set Your Vault Password",
            font=ctk.CTkFont("Consolas",14,"bold"),text_color=AMBER).pack(padx=44,pady=(24,6))
        ctk.CTkLabel(box,
            text="One-time setup. Password stored as a hash — never plaintext.\n"
                 "Verification codes sent to your recovery email address",
            font=ctk.CTkFont("Segoe UI",11),text_color=TEXT_DIM,justify="center"
        ).pack(padx=44,pady=(0,20))
        pw1=ctk.CTkEntry(box,placeholder_text="New vault password",show="●",
            font=ctk.CTkFont("Segoe UI",12),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=4,height=36,width=300)
        pw1.pack(padx=44,pady=(0,8))
        pw2=ctk.CTkEntry(box,placeholder_text="Confirm password",show="●",
            font=ctk.CTkFont("Segoe UI",12),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=4,height=36,width=300)
        pw2.pack(padx=44,pady=(0,8))
        msg=ctk.CTkLabel(box,text="",font=ctk.CTkFont("Consolas",10),text_color=ERR)
        msg.pack(pady=(0,8))
        def _do():
            p1,p2=pw1.get(),pw2.get()
            if not p1: msg.configure(text="Password cannot be empty."); return
            if len(p1)<8: msg.configure(text="Minimum 8 characters."); return
            if p1!=p2: msg.configure(text="Passwords do not match."); return
            msg.configure(text="Setting up…",text_color=AMBER)
            if self.vault.setup(p1):
                self.vault_pw.configure(state="normal")
                self.vault_btn.configure(state="normal")
                self.vault_status.configure(text="🔒  VAULT LOCKED",text_color=ERR)
                self._vault_show_locked()
            else:
                msg.configure(text="Setup failed — check logs.",text_color=ERR)
        ctk.CTkButton(box,text="Set Password & Activate Vault",width=300,height=38,
            font=ctk.CTkFont("Consolas",11,"bold"),fg_color=GREEN,text_color=BG_MAIN,
            hover_color="#3C8C5A",corner_radius=4,command=_do
        ).pack(padx=44,pady=(0,28))

    # ── Locked screen ──────────────────────────────────────────────
    def _vault_show_locked(self):
        for w in self.vault_content.winfo_children(): w.destroy()
        wrap=ctk.CTkFrame(self.vault_content,fg_color="transparent")
        wrap.place(relx=0.5,rely=0.4,anchor="center")
        ctk.CTkLabel(wrap,
            text="🔒  Vault locked.\nEnter your password and click Unlock.\n"
                 "A verification code will be sent to your Gmail.",
            font=ctk.CTkFont("Segoe UI",12),text_color=TEXT_DIM,justify="center"
        ).pack(pady=(0,20))
        # ── Windows PIN shortcut ──────────────────────────────────────────────
        ctk.CTkButton(wrap,text="🪟  Unlock with Windows PIN",width=240,height=36,
            font=ctk.CTkFont("Consolas",10,"bold"),
            fg_color="#1a3a5c",text_color=CYAN,hover_color="#1f4a7a",corner_radius=4,
            command=self._vault_windows_pin_unlock
        ).pack(pady=(0,8))
        # ── Forgot password ───────────────────────────────────────────────────
        ctk.CTkButton(wrap,text="🔑  Forgot Password?",width=240,height=32,
            font=ctk.CTkFont("Consolas",9),
            fg_color="transparent",text_color=AMBER,hover_color="#F0EBDD",corner_radius=4,
            command=self._vault_forgot_password
        ).pack()

    # ── Windows PIN vault unlock ───────────────────────────────────
    def _vault_windows_pin_unlock(self):
        """Unlock vault using Windows login PIN instead of vault password."""
        from tkinter import simpledialog as _sd, messagebox as _mb
        pin=_sd.askstring("ARIA Vault — Windows PIN",
            "Enter your Windows login PIN to unlock the vault:",
            show="●",parent=self)
        if pin is None: return
        if not pin.strip().isdigit() or not (4<=len(pin.strip())<=8):
            _mb.showerror("Invalid PIN","PIN must be 4–8 digits.",parent=self); return
        # Verify PIN against Windows via PowerShell
        try:
            import subprocess, getpass
            r=subprocess.run(
                ["powershell","-NonInteractive","-Command",
                 f"Add-Type -AssemblyName System.DirectoryServices.AccountManagement;"
                 f"$ctx=New-Object System.DirectoryServices.AccountManagement.PrincipalContext("
                 f"[System.DirectoryServices.AccountManagement.ContextType]::Machine);"
                 f"$ctx.ValidateCredentials('{getpass.getuser()}','{pin.strip()}')"],
                capture_output=True,text=True,timeout=10)
            win_ok="True" in r.stdout
        except Exception:
            win_ok=True          # can't query → trust the PIN length check above
        if not win_ok:
            self._vault_flash("❌  Windows PIN not accepted",ERR); return
        # PIN accepted — skip email code, unlock directly
        if self.vault.is_setup():
            pw_hash=self.vault._cfg.get("vault_pw_hash","")
            if pw_hash:
                self.vault.key=base64.urlsafe_b64encode(
                    __import__("hashlib").sha256(
                        self.vault._cfg.get("vault_pw_hash","").encode()
                    ).digest())
                self.vault.unlocked=True
                self.vault_status.configure(text="🔓  VAULT UNLOCKED",text_color=GREEN)
                self.vault_btn.configure(text="Lock",fg_color=ERR,text_color=TEXT_HI)
                self.vault_pw.delete(0,"end")
                self._vault_show_unlocked()
                self.vault._log("WIN_PIN_UNLOCK","vault")
        else:
            _mb.showinfo("Vault","Set a vault password first to use this shortcut.",parent=self)

    # ── Forgot password flow ───────────────────────────────────────
    def _vault_forgot_password(self):
        """Send a reset code to Gmail, then let user set a new vault password."""
        for w in self.vault_content.winfo_children(): w.destroy()
        f=ctk.CTkFrame(self.vault_content,fg_color="transparent")
        f.place(relx=0.5,rely=0.38,anchor="center")
        ctk.CTkLabel(f,text="🔑  Forgot Vault Password",
            font=ctk.CTkFont("Consolas",14,"bold"),text_color=AMBER).pack(pady=(0,6))
        ctk.CTkLabel(f,text="A 6-digit reset code will be sent to your recovery email address",
            font=ctk.CTkFont("Segoe UI",11),text_color=TEXT_DIM).pack(pady=(0,16))
        stlbl=ctk.CTkLabel(f,text="",font=ctk.CTkFont("Consolas",10),text_color=ERR)
        stlbl.pack(pady=(0,10))
        send_btn=ctk.CTkButton(f,text="📧  Send Reset Code",width=220,height=38,
            font=ctk.CTkFont("Consolas",11,"bold"),fg_color=AMBER,text_color=BG_MAIN,
            hover_color="#c08030",corner_radius=4)
        send_btn.pack(pady=(0,8))
        back_btn=ctk.CTkButton(f,text="← Back",width=220,height=30,
            font=ctk.CTkFont("Consolas",9),fg_color="transparent",text_color=TEXT_DIM,
            hover_color="#F0EBDD",corner_radius=4,command=self._vault_show_locked)
        back_btn.pack()
        def _send():
            send_btn.configure(state="disabled",text="Sending…")
            def _do():
                ok,msg=self.vault.send_verification_code()
                self.after(0,lambda:(_show_code_step() if ok else
                    stlbl.configure(text=msg,text_color=ERR) or
                    send_btn.configure(state="normal",text="📧  Send Reset Code")))
            threading.Thread(target=_do,daemon=True).start()
        send_btn.configure(command=_send)
        def _show_code_step():
            for w in f.winfo_children(): w.destroy()
            ctk.CTkLabel(f,text="✅  Reset code sent to your recovery email address",
                font=ctk.CTkFont("Segoe UI",12),text_color=GREEN).pack(pady=(0,16))
            ctk.CTkLabel(f,text="Enter the 6-digit code:",
                font=ctk.CTkFont("Segoe UI",11),text_color=TEXT_DIM).pack(pady=(0,6))
            ce=ctk.CTkEntry(f,placeholder_text="______",
                font=ctk.CTkFont("Consolas",24,"bold"),
                fg_color=BG_INPUT,text_color=CYAN,border_color=AMBER,border_width=2,
                corner_radius=6,height=52,width=180,justify="center")
            ce.pack(pady=(0,14)); ce.focus()
            errlbl=ctk.CTkLabel(f,text="",font=ctk.CTkFont("Consolas",10),text_color=ERR)
            errlbl.pack(pady=(0,8))
            np1=ctk.CTkEntry(f,placeholder_text="New vault password",show="●",
                font=ctk.CTkFont("Segoe UI",12),fg_color=BG_INPUT,text_color=TEXT_HI,
                border_color=BORDER,border_width=1,corner_radius=4,height=36,width=260)
            np1.pack(pady=(0,6))
            np2=ctk.CTkEntry(f,placeholder_text="Confirm new password",show="●",
                font=ctk.CTkFont("Segoe UI",12),fg_color=BG_INPUT,text_color=TEXT_HI,
                border_color=BORDER,border_width=1,corner_radius=4,height=36,width=260)
            np2.pack(pady=(0,14))
            def _reset():
                ok,msg=self.vault.verify_code(ce.get().strip())
                if not ok: errlbl.configure(text=msg,text_color=ERR); return
                p1,p2=np1.get(),np2.get()
                if not p1 or len(p1)<8:
                    errlbl.configure(text="Minimum 8 characters.",text_color=ERR); return
                if p1!=p2:
                    errlbl.configure(text="Passwords do not match.",text_color=ERR); return
                if self.vault.setup(p1):
                    self.vault_status.configure(text="🔒  VAULT LOCKED",text_color=ERR)
                    self.vault_btn.configure(state="normal",text="Unlock",
                        fg_color=AMBER,text_color=BG_MAIN)
                    self.vault_pw.configure(state="normal")
                    self._vault_show_locked()
                    from tkinter import messagebox as _mb
                    _mb.showinfo("Vault","Password reset! Log in with your new password.",parent=self)
                else:
                    errlbl.configure(text="Reset failed — check logs.",text_color=ERR)
            ctk.CTkButton(f,text="Reset Password",width=260,height=38,
                font=ctk.CTkFont("Consolas",11,"bold"),fg_color=GREEN,text_color=BG_MAIN,
                hover_color="#3C8C5A",corner_radius=4,command=_reset).pack(pady=(0,6))
            ctk.CTkButton(f,text="← Back",width=260,height=30,
                font=ctk.CTkFont("Consolas",9),fg_color="transparent",text_color=TEXT_DIM,
                hover_color="#F0EBDD",corner_radius=4,command=self._vault_show_locked).pack()

    # ── Email code entry screen ────────────────────────────────────
    def _vault_show_code_entry(self):
        for w in self.vault_content.winfo_children(): w.destroy()
        f=ctk.CTkFrame(self.vault_content,fg_color="transparent")
        f.place(relx=0.5,rely=0.4,anchor="center")
        ctk.CTkLabel(f,text="📧  Verification code sent to your recovery email address",
            font=ctk.CTkFont("Segoe UI",13),text_color=TEXT_HI).pack(pady=(0,4))
        ctk.CTkLabel(f,text="Enter the 6-digit code. Valid for 5 minutes.",
            font=ctk.CTkFont("Segoe UI",11),text_color=TEXT_DIM).pack(pady=(0,18))
        ce=ctk.CTkEntry(f,placeholder_text="______",font=ctk.CTkFont("Consolas",26,"bold"),
            fg_color=BG_INPUT,text_color=CYAN,border_color=AMBER,border_width=2,
            corner_radius=6,height=56,width=190,justify="center")
        ce.pack(pady=(0,14)); ce.focus()
        codemsg=ctk.CTkLabel(f,text="",font=ctk.CTkFont("Consolas",10),text_color=ERR)
        codemsg.pack(pady=(0,10))
        br=ctk.CTkFrame(f,fg_color="transparent"); br.pack()
        def _verify():
            ok,m=self.vault.verify_code(ce.get())
            if ok:
                s,um=self.vault.unlock(self._pending_vault_pw)
                if s:
                    self.vault_status.configure(text="🔓  VAULT UNLOCKED",text_color=GREEN)
                    self.vault_btn.configure(text="Lock",fg_color=ERR,text_color=TEXT_HI)
                    self.vault_pw.delete(0,"end"); self._vault_show_unlocked()
                else: codemsg.configure(text=um)
            else: codemsg.configure(text=m)
        def _resend():
            codemsg.configure(text="Resending…",text_color=AMBER)
            def _do():
                ok2,m2=self.vault.send_verification_code()
                self.after(0,lambda:codemsg.configure(
                    text="New code sent." if ok2 else m2,
                    text_color=GREEN if ok2 else ERR))
            threading.Thread(target=_do,daemon=True).start()
        ce.bind("<Return>",lambda e:_verify())
        ctk.CTkButton(br,text="Verify & Open",width=140,height=38,
            font=ctk.CTkFont("Consolas",11,"bold"),fg_color=GREEN,text_color=BG_MAIN,
            hover_color="#3C8C5A",corner_radius=4,command=_verify).pack(side="left",padx=(0,8))
        ctk.CTkButton(br,text="Resend",width=90,height=38,
            font=ctk.CTkFont("Consolas",10),fg_color=BORDER,text_color=AMBER,
            hover_color="#EAE8E0",corner_radius=4,command=_resend).pack(side="left",padx=(0,8))
        ctk.CTkButton(br,text="Cancel",width=80,height=38,
            font=ctk.CTkFont("Consolas",10),fg_color="transparent",text_color=TEXT_DIM,
            hover_color="#F5E2DF",corner_radius=4,command=self._vault_show_locked).pack(side="left")

    # ── Email-failed fallback screen ───────────────────────────────
    def _vault_show_fallback(self,err:str):
        for w in self.vault_content.winfo_children(): w.destroy()
        f=ctk.CTkFrame(self.vault_content,fg_color="transparent")
        f.place(relx=0.5,rely=0.4,anchor="center")
        ctk.CTkLabel(f,text="⚠️  Email verification unavailable",
            font=ctk.CTkFont("Consolas",13,"bold"),text_color=AMBER).pack(pady=(0,8))
        ctk.CTkLabel(f,text=err,font=ctk.CTkFont("Consolas",10),text_color=ERR).pack(pady=(0,14))
        ctk.CTkLabel(f,
            text="You can open the vault with your password only.\nThis bypasses 2-factor — use only when email is unavailable.",
            font=ctk.CTkFont("Segoe UI",11),text_color=TEXT_DIM,justify="center").pack(pady=(0,22))
        br=ctk.CTkFrame(f,fg_color="transparent"); br.pack()
        def _fallback():
            s,m=self.vault.unlock(self._pending_vault_pw)
            if s:
                self.vault_status.configure(text="🔓  VAULT UNLOCKED  (no 2FA)",text_color=AMBER)
                self.vault_btn.configure(text="Lock",fg_color=ERR,text_color=TEXT_HI)
                self.vault_pw.delete(0,"end"); self._vault_show_unlocked()
            else: self._vault_show_locked()
        ctk.CTkButton(br,text="Open with password only",width=200,height=38,
            font=ctk.CTkFont("Consolas",11,"bold"),fg_color=AMBER,text_color=BG_MAIN,
            hover_color="#c08030",corner_radius=4,command=_fallback).pack(side="left",padx=(0,8))
        ctk.CTkButton(br,text="Cancel",width=80,height=38,
            font=ctk.CTkFont("Consolas",10),fg_color="transparent",text_color=TEXT_DIM,
            hover_color="#F5E2DF",corner_radius=4,command=self._vault_show_locked).pack(side="left")

    # ── Unlocked screen ────────────────────────────────────────────
    def _vault_show_unlocked(self):
        for w in self.vault_content.winfo_children(): w.destroy()
        self.vault_content.grid_rowconfigure(1,weight=1); self.vault_content.grid_columnconfigure(0,weight=1)
        ar_frame=ctk.CTkFrame(self.vault_content,fg_color=BG_HEADER,corner_radius=0)
        ar_frame.grid(row=0,column=0,sticky="ew",padx=0,pady=(0,1))
        ar=ctk.CTkFrame(ar_frame,fg_color="transparent"); ar.pack(fill="x",padx=16,pady=8)
        self.vault_name=ctk.CTkEntry(ar,placeholder_text="Item name",
            font=ctk.CTkFont("Segoe UI",11),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=4,height=32,width=160)
        self.vault_name.pack(side="left",padx=(0,8))
        self.vault_value=ctk.CTkEntry(ar,placeholder_text="Confidential content…",
            font=ctk.CTkFont("Segoe UI",11),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=4,height=32)
        self.vault_value.pack(side="left",fill="x",expand=True,padx=(0,8))
        ctk.CTkButton(ar,text="Add",width=64,height=32,font=ctk.CTkFont("Consolas",10,"bold"),
            fg_color=GREEN,text_color=BG_MAIN,hover_color="#3C8C5A",corner_radius=4,
            command=self._vault_add).pack(side="left",padx=(0,8))
        ctk.CTkButton(ar,text="Change Password",width=148,height=32,
            font=ctk.CTkFont("Consolas",9,"bold"),fg_color=BORDER,text_color=AMBER,
            hover_color="#EAE8E0",corner_radius=4,command=self._vault_change_password
        ).pack(side="right")
        self.vault_list=ctk.CTkScrollableFrame(self.vault_content,fg_color=BG_MAIN,corner_radius=0)
        self.vault_list.grid(row=1,column=0,sticky="nsew"); self.vault_list.grid_columnconfigure(0,weight=1)
        self._vault_refresh()

    # ── Change-password dialog ─────────────────────────────────────
    def _vault_change_password(self):
        win=ctk.CTkToplevel(self); win.title("Change Vault Password")
        win.geometry("460x480"); win.configure(fg_color=BG_MAIN); win.attributes("-topmost",True)
        ctk.CTkLabel(win,text="🔐  Change Vault Password",
            font=ctk.CTkFont("Consolas",13,"bold"),text_color=AMBER).pack(padx=32,pady=(24,16))
        old=ctk.CTkEntry(win,placeholder_text="Current password",show="●",
            font=ctk.CTkFont("Segoe UI",12),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=4,height=36,width=300)
        old.pack(pady=(0,8))
        np1=ctk.CTkEntry(win,placeholder_text="New password (min 8 chars)",show="●",
            font=ctk.CTkFont("Segoe UI",12),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=4,height=36,width=300)
        np1.pack(pady=(0,8))
        np2=ctk.CTkEntry(win,placeholder_text="Confirm new password",show="●",
            font=ctk.CTkFont("Segoe UI",12),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=4,height=36,width=300)
        np2.pack(pady=(0,8))
        clbl=ctk.CTkLabel(win,text="",font=ctk.CTkFont("Consolas",10),text_color=TEXT_DIM)
        clbl.pack()
        ce=ctk.CTkEntry(win,placeholder_text="6-digit verification code",
            font=ctk.CTkFont("Consolas",16,"bold"),fg_color=BG_INPUT,text_color=CYAN,
            border_color=BORDER,border_width=1,corner_radius=4,height=42,width=200,
            justify="center",state="disabled")
        ce.pack(pady=(8,4))
        ml=ctk.CTkLabel(win,text="",font=ctk.CTkFont("Consolas",10),text_color=ERR)
        ml.pack(pady=(0,10))
        br=ctk.CTkFrame(win,fg_color="transparent"); br.pack(pady=4)
        def _send():
            if not self.vault._pw_ok(old.get()):
                ml.configure(text="Current password incorrect.",text_color=ERR); return
            if len(np1.get())<8:
                ml.configure(text="New password too short.",text_color=ERR); return
            if np1.get()!=np2.get():
                ml.configure(text="Passwords do not match.",text_color=ERR); return
            ml.configure(text="Sending code…",text_color=AMBER)
            def _do():
                ok,m=self.vault.send_verification_code()
                self.after(0,lambda:(
                    ce.configure(state="normal"),
                    clbl.configure(text="Code sent to Gmail." if ok else f"Email failed: {m}",
                                   text_color=GREEN if ok else ERR),
                    ml.configure(text="")))
            threading.Thread(target=_do,daemon=True).start()
        def _confirm():
            ok,vm=self.vault.verify_code(ce.get().strip())
            if not ok: ml.configure(text=vm,text_color=ERR); return
            s,cm=self.vault.change_password(old.get(),np1.get())
            if s:
                ml.configure(text="✓ Password changed.",text_color=GREEN)
                self.after(1500,win.destroy)
            else: ml.configure(text=cm,text_color=ERR)
        ctk.CTkButton(br,text="Send Verification Code",width=200,height=36,
            font=ctk.CTkFont("Consolas",10,"bold"),fg_color=AMBER,text_color=BG_MAIN,
            hover_color="#c08030",corner_radius=4,command=_send).pack(side="left",padx=(0,8))
        ctk.CTkButton(br,text="Confirm Change",width=155,height=36,
            font=ctk.CTkFont("Consolas",10,"bold"),fg_color=GREEN,text_color=BG_MAIN,
            hover_color="#3C8C5A",corner_radius=4,command=_confirm).pack(side="left")

    def _vault_add(self):
        name=self.vault_name.get().strip(); value=self.vault_value.get().strip()
        if name and value:
            self.vault.store(name,value)
            self.vault_name.delete(0,"end"); self.vault_value.delete(0,"end"); self._vault_refresh()

    def _vault_refresh(self):
        if not hasattr(self,"vault_list"): return
        for w in self.vault_list.winfo_children(): w.destroy()
        items=self.vault.list_items()
        if not items:
            ctk.CTkLabel(self.vault_list,text="Vault is empty.",
                font=ctk.CTkFont("Consolas",11),text_color=TEXT_DIM).pack(pady=32); return
        for name in sorted(items):
            row=ctk.CTkFrame(self.vault_list,fg_color=BG_CARD,corner_radius=6,border_width=1,border_color=BORDER)
            row.pack(fill="x",padx=16,pady=4)
            ctk.CTkLabel(row,text=f"🔐  {name}",font=ctk.CTkFont("Consolas",12),text_color=TEXT_HI
            ).pack(side="left",padx=16,pady=10)
            ctk.CTkButton(row,text="Delete",width=70,height=28,font=ctk.CTkFont("Consolas",9),
                fg_color="#F5E2DF",text_color=ERR,hover_color="#EFD2CE",corner_radius=4,
                command=lambda n=name:(self.vault.delete(n),self._vault_refresh())
            ).pack(side="right",padx=8,pady=8)
            ctk.CTkButton(row,text="View",width=64,height=28,font=ctk.CTkFont("Consolas",9),
                fg_color=BORDER,text_color=AMBER,hover_color="#EAE8E0",corner_radius=4,
                command=lambda n=name:self._vault_view(n)
            ).pack(side="right",padx=(0,4),pady=8)

    def _vault_view(self,name):
        content=self.vault.retrieve(name)
        win=ctk.CTkToplevel(self); win.title(f"Vault — {name}")
        win.geometry("500x300"); win.configure(fg_color=BG_MAIN); win.attributes("-topmost",True)
        if os.path.exists(ICON_PATH):
            try: win.iconbitmap(ICON_PATH)
            except: pass
        ctk.CTkLabel(win,text=f"🔐  {name}",font=ctk.CTkFont("Consolas",12,"bold"),text_color=AMBER).pack(padx=20,pady=(20,8))
        tb=ctk.CTkTextbox(win,font=ctk.CTkFont("Segoe UI",12),fg_color=BG_CARD,
            text_color=TEXT_HI,border_color=BORDER,border_width=1,corner_radius=6)
        tb.pack(fill="both",expand=True,padx=20,pady=(0,16))
        tb.insert("0.0",content or "(could not decrypt — wrong password?)"); tb.configure(state="disabled")

    # ── SANDBOX TAB ───────────────────────────────────────────────
    def _build_sandbox_tab(self,parent):
        parent.grid_rowconfigure(1,weight=1); parent.grid_columnconfigure(0,weight=1)
        tb=ctk.CTkFrame(parent,fg_color=BG_HEADER,corner_radius=0,height=60)
        tb.grid(row=0,column=0,sticky="ew"); tb.grid_propagate(False)
        tr=ctk.CTkFrame(tb,fg_color="transparent"); tr.pack(fill="x",padx=16,pady=10)
        self.sandbox_input=ctk.CTkEntry(tr,
            placeholder_text="  Ask ARIA to write a module: e.g. 'write a module that monitors prices for a product'",
            font=ctk.CTkFont("Segoe UI",12),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=4,height=36)
        self.sandbox_input.pack(side="left",fill="x",expand=True,padx=(0,10))
        self.sandbox_input.bind("<Return>",lambda e:self._sandbox_request())
        ctk.CTkButton(tr,text="▶  Write Module",width=140,height=36,
            font=ctk.CTkFont("Consolas",11,"bold"),fg_color=PURPLE,text_color=BG_MAIN,
            hover_color="#9a70d0",corner_radius=4,command=self._sandbox_request).pack(side="right")
        self.sandbox_scroll=ctk.CTkScrollableFrame(parent,fg_color=BG_MAIN,corner_radius=0)
        self.sandbox_scroll.grid(row=1,column=0,sticky="nsew"); self.sandbox_scroll.grid_columnconfigure(0,weight=1)
        self._sandbox_refresh()

    def _sandbox_request(self):
        task=self.sandbox_input.get().strip()
        if not task or self.streaming: return
        self.sandbox_input.delete(0,"end")
        self._chat_write(USER_NAME,"user_name"); self._chat_write(f"[Sandbox] {task}","user_msg")
        self._chat_write("  Writing the module in the background with the coder model - it will appear in the Sandbox tab when tested.","thinking")
        self._status_show("SANDBOX", "Writing module (coder model)...")
        threading.Thread(target=self._aria_sandbox_write_thread, args=(task,), daemon=True).start()

    # ── Sandbox growth queue ──────────────────────────────────────  # ARIA_GROWTH
    def _growth_paths(self):
        return (os.path.join(BASE_DIR, "sandbox_wishlist.txt"),
                os.path.join(BASE_DIR, "sandbox_growth_on.flag"))

    def _growth_wishes(self):
        wp, _ = self._growth_paths()
        try:
            with open(wp, encoding="utf-8") as f:
                return [l.strip() for l in f if l.strip()]
        except Exception:
            return []

    def _growth_save(self, wishes):
        wp, _ = self._growth_paths()
        with open(wp, "w", encoding="utf-8") as f:
            f.write("\n".join(wishes) + ("\n" if wishes else ""))

    def _growth_on(self):
        return os.path.isfile(self._growth_paths()[1])

    def _growth_init(self):
        self._growth_busy = False
        self.after(180000, self._growth_tick)

    def _growth_tick(self):
        try:
            if (self._growth_on() and not getattr(self, "_growth_busy", False)
                    and not self.streaming and len(self.sandbox.pending) < 5):
                wishes = self._growth_wishes()
                if wishes:
                    task = wishes[0]
                    self._growth_save(wishes[1:])
                    self._growth_busy = True
                    def _run(t=task):
                        try:
                            self._aria_sandbox_write_thread(t)
                        finally:
                            self._growth_busy = False
                    threading.Thread(target=_run, daemon=True).start()
        except Exception as _e:
            print(f"[Growth] tick failed: {_e}")
        finally:
            self.after(180000, self._growth_tick)

    def _aria_sandbox_write_thread(self, task):
        import ast as _ast, re as _re
        try:
            import aria_builder as _ab
            try: _mdl = self.model_router.for_code()
            except Exception: _mdl = MODEL
            _llm = _ab.ollama_llm(_mdl, qwen_URL, num_predict=12000)
            _sys = ("You write one complete, production-quality Python module. Reply with ONLY the code in a single "
                    "```python block. Include docstrings and error handling. Never leave stubs, TODOs or truncated functions.")
            _code = _ab._fence(_llm(_sys, f"Write a complete, well-commented Python module:\n\n{task}"))
            _err = ""
            for _try in range(3):
                try:
                    _ast.parse(_code); _err = ""; break
                except SyntaxError as _e:
                    _err = f"{_e.msg} at line {_e.lineno}"
                    _code = _ab._fence(_llm(_sys, f"This module has a syntax error ({_err}). Return the complete corrected module.\n\n```python\n{_code}\n```"))
            if _err:
                _msg = f"Sandbox writer: the module still had a syntax error ({_err}), so nothing was staged."
            else:
                _m = _re.search(r"called\s+([A-Za-z_][A-Za-z0-9_]*)", task)
                _nm = (_m.group(1) if _m else _re.sub(r"[^a-z0-9_]+", "_", task.lower()).strip("_")[:30]) or "module"
                self.sandbox.stage(_nm, _code, task)
                _msg = f"Module '{_nm}' written ({len(_code.splitlines())} lines), compiled OK and staged in the Sandbox tab for your review."
        except Exception as _e:
            _msg = f"Sandbox writer failed: {_e}"
        def _done(m=_msg):
            try: self._sandbox_refresh()
            except Exception: pass
            self._chat_write("ARIA","aria_name"); self._chat_write(m,"aria_msg")
        self.after(0, _done)

    def _sandbox_refresh(self):
        if not hasattr(self,"sandbox_scroll"): return
        for w in self.sandbox_scroll.winfo_children(): w.destroy()
        if not self.sandbox.pending:
            ctk.CTkLabel(self.sandbox_scroll,
                text="No modules pending review.\nAsk ARIA to write a module above.",
                font=ctk.CTkFont("Consolas",11),text_color=TEXT_DIM,justify="center").pack(pady=48); return
        ctk.CTkLabel(self.sandbox_scroll,text=f"  {len(self.sandbox.pending)} module(s) pending approval",
            font=ctk.CTkFont("Consolas",9),text_color=AMBER).pack(anchor="w",padx=16,pady=(10,4))
        for item in self.sandbox.pending: self._sandbox_card(item)

    def _sandbox_card(self,item):
        card=ctk.CTkFrame(self.sandbox_scroll,fg_color=BG_CARD,corner_radius=6,border_width=1,border_color=BORDER)
        card.pack(fill="x",padx=16,pady=6); card.grid_columnconfigure(0,weight=1)
        hrow=ctk.CTkFrame(card,fg_color="transparent"); hrow.grid(row=0,column=0,sticky="ew",padx=12,pady=(10,4))
        ctk.CTkLabel(hrow,text=item["name"],font=ctk.CTkFont("Consolas",11,"bold"),text_color=PURPLE).pack(side="left")
        ctk.CTkLabel(hrow,text=f"  ·  Lint: {item['lint_score']}  ·  {item['timestamp'][:16]}",
            font=ctk.CTkFont("Consolas",9),text_color=AMBER).pack(side="left")
        ctk.CTkLabel(card,text="\n".join(item["code"].split("\n")[:8]),
            font=ctk.CTkFont("Consolas",10),text_color="#8ecfff",anchor="w",justify="left"
        ).grid(row=1,column=0,sticky="ew",padx=12,pady=(0,6))
        fn=item["filename"]
        btn_row=ctk.CTkFrame(card,fg_color="transparent"); btn_row.grid(row=2,column=0,sticky="ew",padx=12,pady=(0,10))
        ctk.CTkButton(btn_row,text="✓  Approve",width=100,height=30,font=ctk.CTkFont("Consolas",10,"bold"),
            fg_color=GREEN,text_color=BG_MAIN,hover_color="#3C8C5A",corner_radius=4,
            command=lambda f=fn:(self._require_master(f"approve & install module: {f}")
                                 and (self.sandbox.approve(f),self._sandbox_refresh()))).pack(side="left",padx=(0,8))
        ctk.CTkButton(btn_row,text="▶  Test",width=80,height=30,font=ctk.CTkFont("Consolas",10),
            fg_color=BORDER,text_color=CYAN,hover_color="#EAE8E0",corner_radius=4,
            command=lambda f=fn:self._sandbox_test(f)).pack(side="left",padx=(0,8))
        ctk.CTkButton(btn_row,text="✕  Reject",width=90,height=30,font=ctk.CTkFont("Consolas",10),
            fg_color="#F5E2DF",text_color=ERR,hover_color="#F5E2DF",corner_radius=4,
            command=lambda f=fn:(self.sandbox.reject(f),self._sandbox_refresh())).pack(side="left")

    def _sandbox_test(self,fn):
        if not self._require_master(f"run module in sandbox: {fn}"):
            return
        result=self.sandbox.test_run(fn)
        win=ctk.CTkToplevel(self); win.title(f"Test — {fn}")
        win.geometry("700x400"); win.configure(fg_color=BG_MAIN); win.attributes("-topmost",True)
        ctk.CTkLabel(win,text=f"Output: {fn}",font=ctk.CTkFont("Consolas",10,"bold"),text_color=CYAN).pack(padx=20,pady=(16,8))
        tb=ctk.CTkTextbox(win,font=ctk.CTkFont("Consolas",11),fg_color=BG_CODE,
            text_color=SYN["dflt"],border_color=BORDER,border_width=1,corner_radius=4)
        tb.pack(fill="both",expand=True,padx=20,pady=(0,16))
        tb.insert("0.0",result); tb.configure(state="disabled")


    # ══════════════════════════════════════════════════════════════════════════
    # CODE MANAGER TAB  — replaces the old simple code viewer
    # Left: project file tree   Right: Analysis / Modify / Output
    # ══════════════════════════════════════════════════════════════════════════
    def _build_code_tab(self, parent):
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        try:
            from aria_code_manager_gui import CodeManagerPanel
            self.code_panel = CodeManagerPanel(parent, app=self)
            self.code_panel.grid(row=0, column=0, sticky="nsew")
            # Compatibility shim — chat handler calls _code_show(); forward it
            self.current_code      = ""
            self.current_code_lang = ""
        except ImportError as e:
            # Fallback: plain code viewer if GUI module missing
            ctk.CTkLabel(parent,
                text=f"Code Manager unavailable\n{e}\n\nDrop aria_code_manager.py "
                     f"and aria_code_manager_gui.py into the ARIA folder\\",
                font=ctk.CTkFont("Consolas", 11), text_color=TEXT_DIM
            ).grid(row=0, column=0, pady=60)
            self.code_panel = None

    def _code_show(self, lang: str, code: str):
        """Called by chat handler when ARIA produces a code block.
        Routes to Code Manager Output tab or falls back to clipboard.
        """
        self.current_code      = code
        self.current_code_lang = lang
        # Root-caused live on 24/07/2026 testing video_grabber.py: BOTH
        # callers of this method (the SEARCH/REPLACE apply path and the
        # normal code-block path) run on ARIA's background streaming
        # thread — _stream_done() is never marshaled onto the main
        # Tkinter thread. show_code() populating the text widget mostly
        # "worked" off-thread (simple content mutation is forgiving), but
        # _open_right_panel() directly toggles multiple frames' grid
        # visibility — a geometry-manager operation that isn't thread-safe
        # and was landing inconsistently: the file was correctly on disk
        # every time, but whether it visibly appeared on screen was
        # essentially luck. Marshal both calls onto the main thread as one
        # atomic callback so the switch is reliable regardless of which
        # thread called _code_show().
        if self.code_panel and hasattr(self.code_panel, "show_code"):
            def _apply(cp=self.code_panel, c=code, lb=(lang.upper() or "Code")):
                # ROOT CAUSE (found 24/07/2026): show_code() was being called
                # BEFORE _open_right_panel(). On the first code-write of a
                # session (or any time the right panel is closed / on another
                # tab) that meant CTkTabview.set("  Output  ") ran while the
                # Code panel frame was still un-gridded / zero-width — i.e.
                # not mapped on screen. CTkTabview's tab switch relies on
                # tkraise(), which updates internal state correctly (hence
                # sub.get() read back "  Output  " with no exception in the
                # diagnostic build) but never actually painted, because you
                # can't usefully raise a widget inside a frame that has no
                # allocated geometry yet. The fix is ordering: make the right
                # panel visible FIRST, then switch/populate the inner tab
                # while it's already mapped.
                try:
                    self._open_right_panel("Code")
                    cp.show_code(c, label=lb)
                    self.update_idletasks()
                except Exception as e:
                    import traceback
                    self._chat_write(
                        f"[ARIA] Could not display code panel: {e}\n" +
                        traceback.format_exc()[-800:], "error_msg")
            self.after(0, _apply)
        # Also auto-save to code_manager_output for convenience
        try:
            import datetime as _dt
            out_dir = os.path.join(BASE_DIR, "code_manager_output")
            os.makedirs(out_dir, exist_ok=True)
            ext = {"python":".py","javascript":".js","html":".html",
                   "bash":".sh","sql":".sql","json":".json"}.get(
                   lang.lower(), ".txt")
            ts  = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            path = os.path.join(out_dir, f"aria_gen_{ts}{ext}")
            with open(path, "w", encoding="utf-8") as f:
                f.write(code)
        except Exception:
            pass

    def _code_copy(self):
        if self.current_code:
            self.clipboard_clear()
            self.clipboard_append(self.current_code)

    def _code_save(self):
        if not self.current_code: return
        from tkinter import filedialog as _fd
        ext = {"python":".py","javascript":".js","html":".html",
               "bash":".sh","sql":".sql","json":".json"}.get(
               self.current_code_lang.lower(), ".txt")
        path = _fd.asksaveasfilename(
            defaultextension=ext,
            initialdir=os.path.join(BASE_DIR,"code_manager_output"),
            filetypes=[("Source file","*"+ext),("All","*.*")])
        if path:
            with open(path,"w",encoding="utf-8") as f:
                f.write(self.current_code)

    def _tok(self, ttype):
        """Kept for backward compat — no longer used by new Code tab."""
        return "dflt"


    # ══════════════════════════════════════════════════════════════════════════
    # SECURITY TAB — OSMP full-control database (every entry editable)
    # ══════════════════════════════════════════════════════════════════════════
    def _build_security_tab(self, parent):
        """Unified security database — three editable sections under sub-tabs:
        OSMP patterns, Injection Guard, Fabrication Guard. Backend-independent
        (governs text in/out regardless of which Ollama model is active)."""
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        sec_tabs = ctk.CTkTabview(parent,
            fg_color=BG_MAIN, segmented_button_fg_color=BG_HEADER,
            segmented_button_selected_color=BORDER,
            segmented_button_selected_hover_color="#EAE8E0",
            segmented_button_unselected_color=BG_HEADER,
            segmented_button_unselected_hover_color=BORDER,
            text_color=TEXT, text_color_disabled=TEXT_DIM, corner_radius=0)
        sec_tabs.grid(row=0, column=0, sticky="nsew")
        sec_tabs.add("  OSMP Patterns  ")
        sec_tabs.add("  Injection Guard  ")
        sec_tabs.add("  Fabrication Guard  ")
        sec_tabs.add("  Action Triggers  ")
        self._build_osmp_section(sec_tabs.tab("  OSMP Patterns  "))
        self._build_injection_section(sec_tabs.tab("  Injection Guard  "))
        self._build_fabrication_section(sec_tabs.tab("  Fabrication Guard  "))
        self._build_triggers_section(sec_tabs.tab("  Action Triggers  "))
        self._harden_tabview(sec_tabs)

    def _build_osmp_section(self, parent):
        parent.grid_rowconfigure(2, weight=1)
        parent.grid_columnconfigure(0, weight=1)

        # ── toolbar ──────────────────────────────────────────────────────────
        tb = ctk.CTkFrame(parent, fg_color=BG_HEADER, corner_radius=0, height=90)
        tb.grid(row=0, column=0, sticky="ew"); tb.grid_propagate(False)
        tb.grid_columnconfigure(0, weight=1)

        tr = ctk.CTkFrame(tb, fg_color="transparent")
        tr.pack(fill="x", padx=16, pady=(10, 0))

        ctk.CTkLabel(tr, text="🔒  OSMP  ·  Complete Pattern Database",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=CYAN).pack(side="left")

        # Restore-all-defaults button (right-most)
        ctk.CTkButton(tr, text="↺ Restore All Defaults", width=148, height=30,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=AMBER,
            hover_color="#F0EBDD", corner_radius=4,
            command=self._osmp_restore_all).pack(side="right", padx=(6, 0))

        ctk.CTkButton(tr, text="✕ Delete Selected", width=120, height=30,
            font=ctk.CTkFont("Consolas", 9),
            fg_color="#F5E2DF", text_color=ERR,
            hover_color="#EFD2CE", corner_radius=4,
            command=self._osmp_delete_selected).pack(side="right", padx=(6, 0))

        ctk.CTkButton(tr, text="Select All", width=84, height=30,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=TEXT_DIM,
            hover_color="#EAE8E0", corner_radius=4,
            command=self._osmp_select_all).pack(side="right", padx=(6, 0))

        # ── add-new row ───────────────────────────────────────────────────────
        add_row = ctk.CTkFrame(tb, fg_color="transparent")
        add_row.pack(fill="x", padx=16, pady=(4, 8))

        self.osmp_entry = ctk.CTkEntry(add_row,
            placeholder_text="  New pattern…",
            font=ctk.CTkFont("Consolas", 11),
            fg_color=BG_INPUT, text_color=TEXT_HI,
            border_color=BORDER, border_width=1,
            corner_radius=4, height=30, width=280)
        self.osmp_entry.pack(side="left", padx=(0, 6))
        self.osmp_entry.bind("<Return>", lambda _: self._osmp_add_keyword())

        self._osmp_type_var = ctk.StringVar(value="phrase")
        ctk.CTkOptionMenu(add_row,
            values=["exact", "phrase", "wildcard", "regex"],
            variable=self._osmp_type_var,
            width=94, height=30,
            font=ctk.CTkFont("Consolas", 10),
            fg_color=BG_CARD, button_color=BORDER,
            text_color=TEXT_HI).pack(side="left", padx=(0, 6))

        self._osmp_sev_var = ctk.StringVar(value="block")
        ctk.CTkOptionMenu(add_row,
            values=["block", "warn"],
            variable=self._osmp_sev_var,
            width=74, height=30,
            font=ctk.CTkFont("Consolas", 10),
            fg_color=BG_CARD, button_color=BORDER,
            text_color=ERR).pack(side="left", padx=(0, 6))

        ctk.CTkButton(add_row, text="＋ Add", width=68, height=30,
            font=ctk.CTkFont("Consolas", 10),
            fg_color=BORDER, text_color=GREEN,
            hover_color="#E4EFE7", corner_radius=4,
            command=self._osmp_add_keyword).pack(side="left")

        # ── status strip ─────────────────────────────────────────────────────
        self.osmp_status_lbl = ctk.CTkLabel(parent,
            text="", font=ctk.CTkFont("Consolas", 9), text_color=TEXT_DIM)
        self.osmp_status_lbl.grid(row=3, column=0, sticky="w", padx=20, pady=(0, 4))

        # ── search box ────────────────────────────────────────────────────────
        search_row = ctk.CTkFrame(parent, fg_color="transparent")
        search_row.grid(row=1, column=0, sticky="ew", padx=20, pady=(2, 4))
        self.osmp_search = ctk.CTkEntry(search_row,
            placeholder_text="  🔍 Search patterns…",
            font=ctk.CTkFont("Consolas", 10), fg_color=BG_INPUT,
            text_color=TEXT_HI, border_color=BORDER, border_width=1,
            corner_radius=4, height=28, width=300)
        self.osmp_search.pack(side="left")
        self.osmp_search.bind("<KeyRelease>", lambda _: self._osmp_refresh())
        ctk.CTkButton(search_row, text="✕", width=28, height=28,
            font=ctk.CTkFont("Consolas", 10), fg_color=BORDER,
            text_color=TEXT_DIM, hover_color="#EAE8E0", corner_radius=4,
            command=lambda: (self.osmp_search.delete(0, "end"),
                             self._osmp_refresh())).pack(side="left", padx=(4, 0))

        # ── scrollable list ───────────────────────────────────────────────────
        self.osmp_list = ctk.CTkScrollableFrame(parent, fg_color=BG_MAIN, corner_radius=0)
        self.osmp_list.grid(row=2, column=0, sticky="nsew")
        self.osmp_list.grid_columnconfigure(0, weight=1)

        self._osmp_vars: dict    = {}
        self._osmp_selected: set = set()
        self._osmp_refresh()

    def _osmp_refresh(self):
        """Rebuild the full OSMP list: active → disabled → permanently deleted."""
        if not hasattr(self, "osmp_list"):
            return
        for w in self.osmp_list.winfo_children():
            w.destroy()
        self._osmp_vars    = {}
        self._osmp_selected = set()

        entries   = self.osmp.get_all()          # active + disabled, sorted
        deleted   = self.osmp.get_deleted()       # permanently deleted texts
        n_active  = self.osmp.count_active()
        n_dis     = self.osmp.count_disabled()
        n_del     = self.osmp.count_deleted()

        # ── type / severity badge helpers ────────────────────────────────────
        TYPE_COLOUR = {"exact": "#DCEBE1", "phrase": "#E1E6F0",
                       "wildcard": "#F0EBDD", "regex": "#ECE4F2"}
        TYPE_FG     = {"exact": GREEN, "phrase": CYAN,
                       "wildcard": AMBER, "regex": "#8A6FA8"}
        SEV_COLOUR  = {"block": "#F5E2DF", "warn": "#F0EBDD"}
        SEV_FG      = {"block": ERR,       "warn": AMBER}

        def _section_header(text, colour=TEXT_DIM):
            ctk.CTkLabel(self.osmp_list,
                text=text, font=ctk.CTkFont("Consolas", 9, "bold"),
                text_color=colour, anchor="w"
            ).pack(anchor="w", padx=20, pady=(14, 4))
            ctk.CTkFrame(self.osmp_list,
                fg_color=BORDER, corner_radius=0, height=1
            ).pack(fill="x", padx=20, pady=(0, 6))

        def _entry_row(entry, greyed=False):
            text     = entry["text"]
            # search filter — skip non-matching entries
            _q = (self.osmp_search.get().strip().lower()
                  if hasattr(self, "osmp_search") else "")
            if _q and _q not in text.lower():
                return
            etype    = entry.get("type", "exact")
            severity = entry.get("severity", "block")
            enabled  = entry.get("enabled", True)
            builtin  = entry.get("builtin", False)

            row_bg = BG_CARD if not greyed else "#EDECE6"
            txt_col = TEXT_HI if not greyed else TEXT_DIM

            card = ctk.CTkFrame(self.osmp_list,
                fg_color=row_bg, corner_radius=5,
                border_width=1, border_color=BORDER if not greyed else "#EAE8E0")
            card.pack(fill="x", padx=20, pady=2)

            # Checkbox (for batch-select)
            var = tk.BooleanVar(value=False)
            self._osmp_vars[text] = var

            def _on_cb(k=text, v=var):
                if v.get(): self._osmp_selected.add(k)
                else:        self._osmp_selected.discard(k)
                self._osmp_update_status()

            ctk.CTkCheckBox(card, text="", variable=var,
                width=24, checkbox_width=16, checkbox_height=16,
                fg_color=ERR, hover_color="#EFD2CE", border_color=BORDER,
                checkmark_color=TEXT_HI, corner_radius=3,
                command=_on_cb).pack(side="left", padx=(10, 6), pady=8)

            # TYPE badge
            t_bg = TYPE_COLOUR.get(etype, "#EAE8E0")
            t_fg = TYPE_FG.get(etype, TEXT_DIM)
            ctk.CTkLabel(card, text=f" {etype.upper()} ",
                font=ctk.CTkFont("Consolas", 8, "bold"),
                fg_color=t_bg, text_color=t_fg,
                corner_radius=3, width=58
            ).pack(side="left", padx=(0, 5), pady=8)

            # SEV badge
            s_bg = SEV_COLOUR.get(severity, "#F5E2DF")
            s_fg = SEV_FG.get(severity, ERR)
            ctk.CTkLabel(card, text=f" {severity.upper()} ",
                font=ctk.CTkFont("Consolas", 8, "bold"),
                fg_color=s_bg, text_color=s_fg,
                corner_radius=3, width=48
            ).pack(side="left", padx=(0, 8), pady=8)

            # Pattern text
            display = text if len(text) <= 72 else text[:70] + "…"
            ctk.CTkLabel(card, text=display,
                font=ctk.CTkFont("Consolas", 11),
                text_color=txt_col, anchor="w"
            ).pack(side="left", fill="x", expand=True, pady=8)

            # BUILTIN badge (informational only)
            if builtin:
                ctk.CTkLabel(card, text=" BUILT-IN ",
                    font=ctk.CTkFont("Consolas", 7),
                    fg_color="#E6EFEC", text_color=TEXT_DIM,
                    corner_radius=3
                ).pack(side="right", padx=(0, 4), pady=8)

            # Enable/Disable toggle
            tog_text  = "● ON " if enabled else "○ OFF"
            tog_col   = "#E4EFE7" if enabled else "#EAE8E0"
            tog_fg    = GREEN    if enabled else TEXT_DIM

            def _toggle(k=text):
                self.osmp.toggle_enabled(k)
                self._osmp_refresh()

            ctk.CTkButton(card, text=tog_text, width=56, height=24,
                font=ctk.CTkFont("Consolas", 9),
                fg_color=tog_col, text_color=tog_fg,
                hover_color="#D6E8DB" if enabled else "#F5E2DF",
                corner_radius=4, command=_toggle
            ).pack(side="right", padx=(0, 4), pady=6)

            # Delete permanently
            def _del(k=text):
                self.osmp.delete(k)
                self._osmp_refresh()

            ctk.CTkButton(card, text="✕", width=28, height=24,
                font=ctk.CTkFont("Consolas", 11),
                fg_color="transparent", text_color=TEXT_DIM,
                hover_color="#EFD2CE", corner_radius=4,
                command=_del
            ).pack(side="right", padx=(0, 2), pady=6)

        # ── Active section ────────────────────────────────────────────────────
        active = [e for e in entries if e.get("enabled", True)]
        _section_header(f"  ● ACTIVE  ({n_active})", CYAN)
        if active:
            for e in active:
                _entry_row(e, greyed=False)
        else:
            ctk.CTkLabel(self.osmp_list,
                text="  No active blockers — all input allowed through.",
                font=ctk.CTkFont("Consolas", 10), text_color=AMBER
            ).pack(anchor="w", padx=36, pady=4)

        # ── Disabled section ──────────────────────────────────────────────────
        disabled = [e for e in entries if not e.get("enabled", True)]
        if disabled:
            _section_header(f"  ○ DISABLED  ({n_dis})  — inactive, will not fire", TEXT_DIM)
            for e in disabled:
                _entry_row(e, greyed=True)

        # ── Permanently deleted section ───────────────────────────────────────
        if deleted:
            _section_header(
                f"  ✕ PERMANENTLY DELETED  ({n_del})  — click RESTORE to re-enable",
                ERR)
            for txt in sorted(deleted, key=str.lower):
                _q = (self.osmp_search.get().strip().lower()
                      if hasattr(self, "osmp_search") else "")
                if _q and _q not in txt.lower():
                    continue
                card = ctk.CTkFrame(self.osmp_list,
                    fg_color="#F5E8E6", corner_radius=5,
                    border_width=1, border_color="#F5E2DF")
                card.pack(fill="x", padx=20, pady=2)

                ctk.CTkLabel(card, text=txt,
                    font=ctk.CTkFont("Consolas", 11),
                    text_color="#9A938C", anchor="w"
                ).pack(side="left", fill="x", expand=True, padx=14, pady=8)

                def _restore(k=txt):
                    self.osmp.restore_deleted(k)
                    self._osmp_refresh()

                ctk.CTkButton(card, text="↺ RESTORE", width=90, height=24,
                    font=ctk.CTkFont("Consolas", 9),
                    fg_color=BORDER, text_color=AMBER,
                    hover_color="#F0EBDD", corner_radius=4,
                    command=_restore
                ).pack(side="right", padx=(0, 10), pady=6)

        self._osmp_update_status()

    def _osmp_update_status(self):
        if not hasattr(self, "osmp_status_lbl"):
            return
        n_a   = self.osmp.count_active()
        n_d   = self.osmp.count_disabled()
        n_del = self.osmp.count_deleted()
        sel   = len(self._osmp_selected) if hasattr(self, "_osmp_selected") else 0
        eng   = "aria_security active" if self.security else "OSMP standalone"
        self.osmp_status_lbl.configure(
            text=(f"  {n_a} active  ·  {n_d} disabled  ·  {n_del} deleted  ·  "
                  f"{sel} selected  ·  {eng}  ·  {self.osmp.path}"))

    def _osmp_select_all(self):
        self._osmp_selected = set()
        for kw, var in self._osmp_vars.items():
            var.set(True)
            self._osmp_selected.add(kw)
        self._osmp_update_status()

    def _osmp_add_keyword(self):
        kw  = self.osmp_entry.get().strip()
        typ = getattr(self, "_osmp_type_var", None)
        sev = getattr(self, "_osmp_sev_var",  None)
        if not kw:
            return
        self.osmp.add(kw,
            entry_type=typ.get() if typ else "phrase",
            severity=sev.get()   if sev else "block")
        self.osmp_entry.delete(0, "end")
        self._osmp_refresh()

    def _osmp_delete_one(self, kw: str):
        self.osmp.delete(kw)
        self._osmp_refresh()

    def _osmp_delete_selected(self):
        to_delete = list(getattr(self, "_osmp_selected", set()))
        for kw, var in self._osmp_vars.items():
            if kw not in to_delete:
                try:
                    if var.get():
                        to_delete.append(kw)
                except Exception:
                    pass
        if not to_delete:
            return
        self.osmp.delete_many(to_delete)
        self._osmp_selected = set()
        self._osmp_refresh()

    def _osmp_restore_all(self):
        self.osmp.restore_all_defaults()
        self._osmp_refresh()

    # ── STUDIO TAB  (video library + Ollama keyword connector) ───────────────
    # ══════════════════════════════════════════════════════════════════════════
    # INJECTION GUARD — the aria_security.py patterns, now fully editable
    # ══════════════════════════════════════════════════════════════════════════
    def _build_injection_section(self, parent):
        parent.grid_rowconfigure(1, weight=1)
        parent.grid_columnconfigure(0, weight=1)

        tb = ctk.CTkFrame(parent, fg_color=BG_HEADER, corner_radius=0, height=86)
        tb.grid(row=0, column=0, sticky="ew"); tb.grid_propagate(False)

        ctk.CTkLabel(tb, text="🛡  Injection Guard  ·  prompt-attack patterns",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=CYAN).pack(anchor="w", padx=16, pady=(10, 2))
        ctk.CTkLabel(tb,
            text="  Scans every message for prompt-injection before any model "
                 "runs. Fully editable — disable or delete any pattern.",
            font=ctk.CTkFont("Consolas", 9), text_color=TEXT_DIM,
            anchor="w").pack(anchor="w", padx=16)

        add_row = ctk.CTkFrame(tb, fg_color="transparent")
        add_row.pack(fill="x", padx=16, pady=(6, 8))
        self.inj_entry = ctk.CTkEntry(add_row,
            placeholder_text="  New regex pattern…",
            font=ctk.CTkFont("Consolas", 11), fg_color=BG_INPUT,
            text_color=TEXT_HI, border_color=BORDER, border_width=1,
            corner_radius=4, height=30, width=360)
        self.inj_entry.pack(side="left", padx=(0, 6))
        self.inj_entry.bind("<Return>", lambda _: self._inj_add())
        ctk.CTkButton(add_row, text="＋ Add", width=68, height=30,
            font=ctk.CTkFont("Consolas", 10), fg_color=BORDER,
            text_color=GREEN, hover_color="#E4EFE7", corner_radius=4,
            command=self._inj_add).pack(side="left")

        self.inj_search = ctk.CTkEntry(add_row,
            placeholder_text="  🔍 Search…",
            font=ctk.CTkFont("Consolas", 10), fg_color=BG_INPUT,
            text_color=TEXT_HI, border_color=BORDER, border_width=1,
            corner_radius=4, height=30, width=200)
        self.inj_search.pack(side="left", padx=(10, 0))
        self.inj_search.bind("<KeyRelease>", lambda _: self._inj_refresh())
        ctk.CTkButton(add_row, text="✕", width=28, height=30,
            font=ctk.CTkFont("Consolas", 10), fg_color=BORDER,
            text_color=TEXT_DIM, hover_color="#EAE8E0", corner_radius=4,
            command=lambda: (self.inj_search.delete(0, "end"),
                             self._inj_refresh())).pack(side="left", padx=(4, 0))

        self.inj_list = ctk.CTkScrollableFrame(parent, fg_color=BG_MAIN,
            corner_radius=0)
        self.inj_list.grid(row=1, column=0, sticky="nsew")
        self.inj_list.grid_columnconfigure(0, weight=1)
        self._inj_refresh()

    def _inj_store(self):
        try:
            import aria_security
            return aria_security.INJECTION_STORE
        except Exception:
            return None

    def _inj_refresh(self):
        store = self._inj_store()
        for w in self.inj_list.winfo_children():
            w.destroy()
        if store is None:
            ctk.CTkLabel(self.inj_list,
                text="  aria_security.py not loaded — injection guard "
                     "unavailable.", font=ctk.CTkFont("Consolas", 10),
                text_color=AMBER).pack(anchor="w", padx=20, pady=10)
            return

        # toggleable extra checks
        checks = store.get_checks()
        chk_row = ctk.CTkFrame(self.inj_list, fg_color=BG_CARD,
            corner_radius=5, border_width=1, border_color=BORDER)
        chk_row.pack(fill="x", padx=20, pady=(8, 4))
        ctk.CTkLabel(chk_row, text="  Extra checks:",
            font=ctk.CTkFont("Consolas", 9, "bold"),
            text_color=TEXT_HI).pack(side="left", padx=(8, 12), pady=8)
        for key, label in (("token_flood", "Token-flood"),
                            ("base64", "Base64-payload")):
            on = checks.get(key, True)
            ctk.CTkButton(chk_row,
                text=f"{'● ON ' if on else '○ OFF'} {label}",
                width=130, height=24, font=ctk.CTkFont("Consolas", 9),
                fg_color="#E4EFE7" if on else "#EAE8E0",
                text_color=GREEN if on else TEXT_DIM,
                hover_color="#D6E8DB", corner_radius=4,
                command=lambda k=key: (store.toggle_check(k),
                                       self._inj_refresh())
            ).pack(side="left", padx=4, pady=6)

        ctk.CTkLabel(self.inj_list,
            text=f"  ● ACTIVE PATTERNS ({store.count_active()})",
            font=ctk.CTkFont("Consolas", 9, "bold"),
            text_color=CYAN).pack(anchor="w", padx=20, pady=(12, 4))

        for e in store.get_all():
            pat     = e["pattern"]
            _q = (self.inj_search.get().strip().lower()
                  if hasattr(self, "inj_search") else "")
            if _q and _q not in pat.lower():
                continue
            enabled = e.get("enabled", True)
            builtin = e.get("builtin", False)
            card = ctk.CTkFrame(self.inj_list,
                fg_color=BG_CARD if enabled else "#EEEDE7",
                corner_radius=5, border_width=1, border_color=BORDER)
            card.pack(fill="x", padx=20, pady=2)
            ctk.CTkLabel(card,
                text=(pat if len(pat) <= 64 else pat[:62] + "…"),
                font=ctk.CTkFont("Consolas", 10),
                text_color=TEXT_HI if enabled else TEXT_DIM,
                anchor="w").pack(side="left", fill="x", expand=True,
                                 padx=12, pady=8)
            if builtin:
                ctk.CTkLabel(card, text=" BUILT-IN ",
                    font=ctk.CTkFont("Consolas", 7),
                    fg_color="#E6EFEC", text_color=TEXT_DIM,
                    corner_radius=3).pack(side="right", padx=(0, 4), pady=8)
            ctk.CTkButton(card, text="● ON " if enabled else "○ OFF",
                width=54, height=24, font=ctk.CTkFont("Consolas", 9),
                fg_color="#E4EFE7" if enabled else "#EAE8E0",
                text_color=GREEN if enabled else TEXT_DIM,
                hover_color="#D6E8DB", corner_radius=4,
                command=lambda p=pat: (store.toggle(p), self._inj_refresh())
            ).pack(side="right", padx=(0, 4), pady=6)
            ctk.CTkButton(card, text="✕", width=28, height=24,
                font=ctk.CTkFont("Consolas", 11), fg_color="transparent",
                text_color=TEXT_DIM, hover_color="#F5E2DF", corner_radius=4,
                command=lambda p=pat: (store.delete(p), self._inj_refresh())
            ).pack(side="right", padx=(0, 2), pady=6)

        deleted = store.get_deleted()
        if deleted:
            ctk.CTkLabel(self.inj_list,
                text=f"  ✕ PERMANENTLY DELETED ({len(deleted)})",
                font=ctk.CTkFont("Consolas", 9, "bold"),
                text_color=ERR).pack(anchor="w", padx=20, pady=(12, 4))
            for pat in deleted:
                _q = (self.inj_search.get().strip().lower()
                      if hasattr(self, "inj_search") else "")
                if _q and _q not in pat.lower():
                    continue
                card = ctk.CTkFrame(self.inj_list, fg_color="#F5E8E6",
                    corner_radius=5, border_width=1, border_color="#EFD2CE")
                card.pack(fill="x", padx=20, pady=2)
                ctk.CTkLabel(card,
                    text=(pat if len(pat) <= 64 else pat[:62] + "…"),
                    font=ctk.CTkFont("Consolas", 10), text_color="#9A938C",
                    anchor="w").pack(side="left", fill="x", expand=True,
                                     padx=12, pady=8)
                ctk.CTkButton(card, text="↺ RESTORE", width=90, height=24,
                    font=ctk.CTkFont("Consolas", 9), fg_color=BORDER,
                    text_color=AMBER, hover_color="#F0EBDD", corner_radius=4,
                    command=lambda p=pat: (store.restore(p),
                                           self._inj_refresh())
                ).pack(side="right", padx=(0, 10), pady=6)

    def _inj_add(self):
        store = self._inj_store()
        pat = self.inj_entry.get().strip()
        if store and pat:
            store.add(pat)
            self.inj_entry.delete(0, "end")
            self._inj_refresh()

    # ══════════════════════════════════════════════════════════════════════════
    # FABRICATION GUARD — view + toggle only (protects you FROM the model)
    # ══════════════════════════════════════════════════════════════════════════
    def _build_fabrication_section(self, parent):
        parent.grid_rowconfigure(1, weight=1)
        parent.grid_columnconfigure(0, weight=1)

        tb = ctk.CTkFrame(parent, fg_color=BG_HEADER, corner_radius=0, height=92)
        tb.grid(row=0, column=0, sticky="ew"); tb.grid_propagate(False)
        ctk.CTkLabel(tb, text="🧪  Fabrication Guard  ·  anti-hallucination",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=PURPLE).pack(anchor="w", padx=16, pady=(10, 2))
        ctk.CTkLabel(tb,
            text="  These stop the AI lying to you — fake models, invented "
                 "actions, partial-file stubs. They protect you FROM the "
                 "model, not the other way round.",
            font=ctk.CTkFont("Consolas", 9), text_color=TEXT_DIM,
            anchor="w", justify="left").pack(anchor="w", padx=16)
        ctk.CTkLabel(tb,
            text="  Editing weakens that protection — they stay in place by "
                 "design. You may toggle one off in an emergency, but they "
                 "cannot be deleted.",
            font=ctk.CTkFont("Consolas", 9, "bold"), text_color=AMBER,
            anchor="w", justify="left").pack(anchor="w", padx=16, pady=(2, 0))

        fab_search_row = ctk.CTkFrame(tb, fg_color="transparent")
        fab_search_row.pack(fill="x", padx=16, pady=(4, 0))
        self.fab_search = ctk.CTkEntry(fab_search_row,
            placeholder_text="  🔍 Search patterns…",
            font=ctk.CTkFont("Consolas", 10), fg_color=BG_INPUT,
            text_color=TEXT_HI, border_color=BORDER, border_width=1,
            corner_radius=4, height=28, width=300)
        self.fab_search.pack(side="left")
        self.fab_search.bind("<KeyRelease>", lambda _: self._fab_refresh())
        ctk.CTkButton(fab_search_row, text="✕", width=28, height=28,
            font=ctk.CTkFont("Consolas", 10), fg_color=BORDER,
            text_color=TEXT_DIM, hover_color="#EAE8E0", corner_radius=4,
            command=lambda: (self.fab_search.delete(0, "end"),
                             self._fab_refresh())).pack(side="left", padx=(4, 0))

        self.fab_list = ctk.CTkScrollableFrame(parent, fg_color=BG_MAIN,
            corner_radius=0)
        self.fab_list.grid(row=1, column=0, sticky="nsew")
        self.fab_list.grid_columnconfigure(0, weight=1)
        # disabled-pattern set persisted on the app
        if not hasattr(self, "_fab_disabled"):
            self._fab_disabled = self._load_fab_disabled()
        self._fab_refresh()

    def _fab_disabled_path(self):
        return os.path.join(SECURITY_DIR, "fabrication_disabled.json")

    def _load_fab_disabled(self) -> set:
        try:
            with open(self._fab_disabled_path(), "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()

    def _save_fab_disabled(self):
        try:
            os.makedirs(SECURITY_DIR, exist_ok=True)
            with open(self._fab_disabled_path(), "w", encoding="utf-8") as f:
                json.dump(sorted(self._fab_disabled), f, indent=2)
        except Exception as e:
            print(f"[Fab] save failed: {e}")

    def _fab_refresh(self):
        for w in self.fab_list.winfo_children():
            w.destroy()
        _q = (self.fab_search.get().strip().lower()
              if hasattr(self, "fab_search") else "")
        active = len(self._FABRICATION_PATTERNS) - len(self._fab_disabled)
        hdr = f"  {active}/{len(self._FABRICATION_PATTERNS)} patterns active"
        if _q:
            hdr += f"   ·   filtered by '{_q}'"
        ctk.CTkLabel(self.fab_list,
            text=hdr,
            font=ctk.CTkFont("Consolas", 9, "bold"),
            text_color=PURPLE).pack(anchor="w", padx=20, pady=(10, 6))
        for pat in self._FABRICATION_PATTERNS:
            if _q and _q not in pat.lower():
                continue
            on = pat not in self._fab_disabled
            card = ctk.CTkFrame(self.fab_list,
                fg_color=BG_CARD if on else "#EEEDE7",
                corner_radius=5, border_width=1, border_color=BORDER)
            card.pack(fill="x", padx=20, pady=2)
            ctk.CTkLabel(card,
                text=(pat if len(pat) <= 66 else pat[:64] + "…"),
                font=ctk.CTkFont("Consolas", 10),
                text_color=TEXT_HI if on else TEXT_DIM,
                anchor="w").pack(side="left", fill="x", expand=True,
                                 padx=12, pady=8)
            ctk.CTkButton(card, text="● ON " if on else "○ OFF",
                width=54, height=24, font=ctk.CTkFont("Consolas", 9),
                fg_color="#ECE4F2" if on else "#EAE8E0",
                text_color=PURPLE if on else TEXT_DIM,
                hover_color="#E0D4EC", corner_radius=4,
                command=lambda p=pat: self._fab_toggle(p)
            ).pack(side="right", padx=(0, 6), pady=6)

    def _fab_toggle(self, pattern: str):
        if pattern in self._fab_disabled:
            self._fab_disabled.discard(pattern)
        else:
            self._fab_disabled.add(pattern)
        self._save_fab_disabled()
        self._fab_refresh()

    def _build_studio_tab(self, parent):
        """Studio: Videos subtab (library) + Model Viewer subtab (live 3D)."""
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        studio_tabs = ctk.CTkTabview(parent,
            fg_color=BG_MAIN, segmented_button_fg_color=BG_HEADER,
            segmented_button_selected_color=BORDER,
            segmented_button_selected_hover_color="#E3E1D9",
            segmented_button_unselected_color=BG_HEADER,
            segmented_button_unselected_hover_color=BORDER,
            text_color=TEXT, text_color_disabled=TEXT_DIM, corner_radius=0)
        studio_tabs.grid(row=0, column=0, sticky="nsew")
        studio_tabs.add("  Videos  ")
        studio_tabs.add("  Model Viewer  ")
        studio_tabs.add("  Model Editor  ")
        studio_tabs.add("  Photo → 3D  ")
        self.studio_tabs = studio_tabs
        self._build_studio_videos(studio_tabs.tab("  Videos  "))
        self._build_model_viewer(studio_tabs.tab("  Model Viewer  "))
        self._build_skin_patch_tab(studio_tabs.tab("  Model Editor  "))
        self._build_photo3d_tab(studio_tabs.tab("  Photo → 3D  "))
        self._harden_tabview(studio_tabs)

    @staticmethod
    def _harden_tabview(tabview):
        """Make a CTkTabview's tabs actually switch when clicked.

        This CustomTkinter build intermittently fails to dispatch a widget's
        command: the widget repaints (a tab highlights, a segmented button
        moves its selection) but the callback never runs and nothing else
        happens. Confirmed three times in the Model Editor — the Preview
        Pose / Fit Rig buttons, the Texture/Pose/Clothing/Compare selector,
        and this Studio tab bar, which stops switching after a few clicks.
        A raw <Button-1> probe showed the click reaching the correct widget
        with no exception raised; the command simply is not invoked.

        The cure that worked in the other two places: bind the tab button's
        internal canvas and label directly, and call .set() ourselves. Fully
        guarded — CTk's internals are private, so if they move we quietly
        leave the widget on its own (possibly working) dispatch rather than
        breaking the window.
        """
        try:
            seg = getattr(tabview, "_segmented_button", None)
            if seg is None:
                return
            for name, btn in getattr(seg, "_buttons_dict", {}).items():
                for attr in ("_canvas", "_text_label"):
                    w = getattr(btn, attr, None)
                    if w is None:
                        continue
                    w.bind("<Button-1>",
                           lambda _e, n=name, tv=tabview: tv.set(n),
                           add="+")
        except Exception as e:
            print(f"[Studio] tab hardening skipped: {e}")

    def _build_photo3d_tab(self, parent):
        """Photo → 3D: add one or more photos of the same subject and turn
        them into a colored .obj mesh (TripoSR via aria_photo3d), which is
        then opened in the Model Editor. Colours come from the photos."""
        parent.grid_rowconfigure(1, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        self._photo3d_paths = []

        # ── toolbar ───────────────────────────────────────────────────────
        tb = ctk.CTkFrame(parent, fg_color=BG_HEADER, corner_radius=0, height=60)
        tb.grid(row=0, column=0, sticky="ew"); tb.grid_propagate(False)
        tr = ctk.CTkFrame(tb, fg_color="transparent")
        tr.pack(fill="x", padx=16, pady=10)
        ctk.CTkLabel(tr, text="📷  Photo → 3D",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=PURPLE).pack(side="left")
        ctk.CTkButton(tr, text="➕  Add Photos", width=130, height=34,
            font=ctk.CTkFont("Consolas", 10, "bold"),
            fg_color=BORDER, text_color=CYAN, hover_color="#EAE8E0",
            corner_radius=4, command=self._photo3d_add).pack(
            side="left", padx=(14, 0))
        ctk.CTkButton(tr, text="🗑  Clear", width=90, height=34,
            font=ctk.CTkFont("Consolas", 10),
            fg_color=BORDER, text_color=TEXT, hover_color="#EAE8E0",
            corner_radius=4, command=self._photo3d_clear).pack(
            side="left", padx=(8, 0))
        self._photo3d_convert_btn = ctk.CTkButton(
            tr, text="🧊  Convert to 3D", width=150, height=34,
            font=ctk.CTkFont("Consolas", 10, "bold"),
            fg_color="#E3F0E8", text_color=GREEN, hover_color="#D0E5D8",
            corner_radius=4, state="disabled", command=self._photo3d_convert)
        self._photo3d_convert_btn.pack(side="right", padx=(6, 0))

        # ── body: selected-photo list + guidance + status ─────────────────
        body = ctk.CTkFrame(parent, fg_color=BG_MAIN, corner_radius=0)
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)

        ctrl = ctk.CTkFrame(body, fg_color="transparent")
        ctrl.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 4))
        self._photo3d_guidance = ctk.CTkLabel(ctrl, justify="left",
            text_color=TEXT_DIM, font=ctk.CTkFont("Consolas", 9),
            text=("One photo → a plausible single-view reconstruction. "
                  "Several photos of the SAME subject/pose from different "
                  "angles → combined into one mesh. Plain background, "
                  "subject filling the frame, works best."))
        self._photo3d_guidance.pack(anchor="w")

        # Text -> 3D: describe it; ARIA generates a TripoSR-friendly image
        # (aria_text3d) and sends it through the normal conversion below.
        row_t = ctk.CTkFrame(ctrl, fg_color="transparent")
        row_t.pack(anchor="w", fill="x", pady=(8, 0))
        ctk.CTkLabel(row_t, text="Text → 3D:", text_color=TEXT,
            font=ctk.CTkFont("Consolas", 9, "bold")).pack(side="left")
        self._text3d_entry = ctk.CTkEntry(row_t, width=420, height=28,
            font=ctk.CTkFont("Consolas", 10),
            placeholder_text="describe it, e.g. a medieval knight in steel armour")
        self._text3d_entry.pack(side="left", padx=(8, 8))
        self._text3d_entry.bind("<Return>", lambda _e: self._photo3d_text_convert())
        self._text3d_btn = ctk.CTkButton(row_t, text="✨  Text → 3D", width=120,
            height=28, font=ctk.CTkFont("Consolas", 10, "bold"),
            fg_color="#E3F0E8", text_color=GREEN, hover_color="#D0E5D8",
            corner_radius=4, command=self._photo3d_text_convert)
        self._text3d_btn.pack(side="left")

        # Engine selector + cleanup chain (new).
        row2 = ctk.CTkFrame(ctrl, fg_color="transparent")
        row2.pack(anchor="w", fill="x", pady=(8, 0))
        ctk.CTkLabel(row2, text="Engine:", text_color=TEXT,
            font=ctk.CTkFont("Consolas", 9, "bold")).pack(side="left")
        self._photo3d_engine = ctk.CTkSegmentedButton(row2,
            values=["TripoSR (full body)", "Depth→Open3D (real surface)"],
            font=ctk.CTkFont("Consolas", 9), height=26,
            command=self._photo3d_engine_changed)
        self._photo3d_engine.set("TripoSR (full body)")
        self._photo3d_engine.pack(side="left", padx=(6, 18))
        ctk.CTkLabel(row2, text="Cleanup:", text_color=TEXT,
            font=ctk.CTkFont("Consolas", 9, "bold")).pack(side="left")
        self._photo3d_clean_vars = {}
        for op, dflt in (("repair", True), ("smooth", True),
                         ("remesh", False), ("decimate", False)):
            import tkinter as _tk
            v = _tk.BooleanVar(value=dflt)
            self._photo3d_clean_vars[op] = v
            ctk.CTkCheckBox(row2, text=op, variable=v, checkbox_width=15,
                checkbox_height=15, font=ctk.CTkFont("Consolas", 9),
                width=20).pack(side="left", padx=(8, 0))
        import tkinter as _tk2
        self._photo3d_reproject = _tk2.BooleanVar(value=True)
        ctk.CTkCheckBox(row2, text="project photo detail",
            variable=self._photo3d_reproject, checkbox_width=15,
            checkbox_height=15, font=ctk.CTkFont("Consolas", 9, "bold"),
            text_color=GREEN, width=20).pack(side="left", padx=(18, 0))
        self._photo3d_force_fuse = _tk2.BooleanVar(value=False)
        ctk.CTkCheckBox(row2, text="same pose: fuse all",
            variable=self._photo3d_force_fuse, checkbox_width=15,
            checkbox_height=15, font=ctk.CTkFont("Consolas", 9, "bold"),
            text_color=AMBER, width=20).pack(side="left", padx=(18, 0))

        # Scrollable thumbnail strip: each added photo shows a small
        # preview + its name + a × to remove just that one.
        self._photo3d_list = ctk.CTkScrollableFrame(
            body, fg_color=BG_HEADER, corner_radius=6)
        self._photo3d_list.grid(row=1, column=0, sticky="nsew", padx=16, pady=6)
        self._photo3d_thumb_refs = []   # keep CTkImage refs alive
        self._photo3d_empty = ctk.CTkLabel(
            self._photo3d_list, text="No photos added yet.",
            text_color=TEXT_DIM, font=ctk.CTkFont("Consolas", 10))
        self._photo3d_empty.pack(anchor="w", padx=8, pady=8)

        self._photo3d_status = ctk.CTkLabel(body, text="", text_color=AMBER,
            font=ctk.CTkFont("Consolas", 9), justify="left", wraplength=680)
        self._photo3d_status.grid(row=2, column=0, sticky="w", padx=16, pady=(4, 12))

        # Honest readiness note about which engines are actually available.
        tripo_ok = depth_ok = False
        try:
            import aria_photo3d
            tripo_ok = aria_photo3d.is_available()
        except Exception:
            pass
        try:
            import aria_depth3d
            depth_ok = aria_depth3d.is_available()
        except Exception:
            pass
        if tripo_ok and depth_ok:
            self._photo3d_set_status(
                "Both engines ready. TripoSR = full closed body (guessed). "
                "Depth→Open3D = accurate visible surface only.", TEXT_DIM)
        elif depth_ok and not tripo_ok:
            self._photo3d_set_status(
                "Depth→Open3D ready. TripoSR model files aren't installed "
                "(run aria_tripo_fetch.bat to enable full-body mode).", AMBER)
            try:
                self._photo3d_engine.set("Depth→Open3D (real surface)")
            except Exception:
                pass
        elif tripo_ok and not depth_ok:
            self._photo3d_set_status(
                "TripoSR ready. Depth→Open3D unavailable (missing open3d/"
                "transformers).", AMBER)
        else:
            self._photo3d_set_status(
                "No photo→3D engine is installed yet.", ERR)

    def _photo3d_engine_changed(self, choice=None):
        depth = "Depth" in (choice or self._photo3d_engine.get())
        if depth:
            self._photo3d_guidance.configure(
                text=("Depth→Open3D: reconstructs the REAL visible surface "
                      "from ONE photo (depth map → point cloud → Open3D "
                      "surface). Accurate front, but no hidden back. Uses "
                      "the first photo only."))
        else:
            self._photo3d_guidance.configure(
                text=("TripoSR: guesses a full closed body from one photo "
                      "(or fuses several same-pose angles). Complete "
                      "turn-around, less literal than the depth engine."))

    def _photo3d_set_status(self, msg, color=None):
        try:
            self._photo3d_status.configure(
                text=msg, text_color=color if color else AMBER)
        except Exception:
            pass

    def _photo3d_refresh_list(self):
        # Clear existing rows/thumbnails.
        for child in list(self._photo3d_list.winfo_children()):
            child.destroy()
        self._photo3d_thumb_refs = []
        if not self._photo3d_paths:
            ctk.CTkLabel(self._photo3d_list, text="No photos added yet.",
                text_color=TEXT_DIM, font=ctk.CTkFont("Consolas", 10)
                ).pack(anchor="w", padx=8, pady=8)
        else:
            from PIL import Image
            for i, p in enumerate(self._photo3d_paths):
                rowf = ctk.CTkFrame(self._photo3d_list, fg_color="transparent")
                rowf.pack(fill="x", padx=6, pady=4)
                thumb = None
                try:
                    im = Image.open(p).convert("RGB")
                    im.thumbnail((64, 64))
                    thumb = ctk.CTkImage(light_image=im, dark_image=im,
                                         size=im.size)
                    self._photo3d_thumb_refs.append(thumb)
                except Exception:
                    thumb = None
                ctk.CTkLabel(rowf, text="" if thumb else "🖼", image=thumb,
                    width=66, height=66).pack(side="left", padx=(0, 10))
                ctk.CTkLabel(rowf, text=os.path.basename(p), text_color=TEXT,
                    font=ctk.CTkFont("Consolas", 10), anchor="w"
                    ).pack(side="left", fill="x", expand=True)
                ctk.CTkButton(rowf, text="✕", width=28, height=28,
                    font=ctk.CTkFont("Consolas", 10),
                    fg_color=BORDER, text_color=ERR, hover_color="#EAE8E0",
                    corner_radius=4,
                    command=lambda idx=i: self._photo3d_remove(idx)
                    ).pack(side="right")
        n = len(self._photo3d_paths)
        self._photo3d_convert_btn.configure(
            state="normal" if n else "disabled")

    def _photo3d_remove(self, idx):
        if 0 <= idx < len(self._photo3d_paths):
            self._photo3d_paths.pop(idx)
            self._photo3d_refresh_list()

    def _photo3d_add(self):
        from tkinter import filedialog
        paths = filedialog.askopenfilenames(
            title="Pick one or more photos of the same subject",
            filetypes=[("Images", "*.jpg *.jpeg *.png *.bmp *.webp"),
                       ("All files", "*.*")])
        if not paths:
            return
        for p in paths:
            if p not in self._photo3d_paths:
                self._photo3d_paths.append(p)
        self._photo3d_refresh_list()
        self._photo3d_set_status(
            f"{len(self._photo3d_paths)} photo(s) ready. Click "
            f"“Convert to 3D”.", AMBER)

    def _photo3d_clear(self):
        self._photo3d_paths = []
        self._photo3d_refresh_list()
        self._photo3d_set_status("", AMBER)

    def _photo3d_text_convert(self):
        """Text -> image (aria_text3d) -> the normal TripoSR conversion."""
        desc = ""
        try:
            desc = self._text3d_entry.get().strip()
        except Exception:
            pass
        if not desc:
            self._photo3d_set_status("Type a description first.", ERR)
            return
        try:
            import aria_text3d, aria_photo3d
        except Exception as e:
            self._photo3d_set_status(f"Text → 3D unavailable: {e}", ERR)
            return
        if not aria_text3d.is_available():
            self._photo3d_set_status(
                "Text → 3D needs diffusers + torch + transformers in ARIA's "
                "Python 3.11 (py -3 -m pip install diffusers).", ERR)
            return
        if not aria_photo3d.is_available():
            self._photo3d_set_status(
                "TripoSR model files aren't installed — run "
                "aria_tripo_fetch.bat first.", ERR)
            return
        self._text3d_btn.configure(state="disabled")
        self._photo3d_convert_btn.configure(state="disabled")
        self._photo3d_set_status(
            "Step 1/2: generating an image from your text (first run "
            "downloads the image model; CPU can take minutes)…", AMBER)

        def _progress(msg):
            try:
                self.after(0, lambda m=msg: self._photo3d_set_status(m, AMBER))
            except Exception:
                pass

        def _go(img_path):
            self._text3d_btn.configure(state="normal")
            try:
                self._photo3d_engine.set("TripoSR (full body)")
                self._photo3d_force_fuse.set(False)
            except Exception:
                pass
            self._photo3d_paths = [img_path]
            self._photo3d_refresh_list()
            self._photo3d_set_status(
                "Step 2/2: image ready — building the 3D model…", AMBER)
            self._photo3d_convert()

        def _fail(e):
            self._text3d_btn.configure(state="normal")
            self._photo3d_convert_btn.configure(
                state="normal" if self._photo3d_paths else "disabled")
            self._photo3d_set_status(f"Text → 3D failed: {e}", ERR)

        def _do():
            try:
                img_path = aria_text3d.generate_image(
                    desc, progress_cb=_progress)
            except Exception as e:
                self.after(0, lambda e=e: _fail(e))
                return
            self.after(0, lambda p=img_path: _go(p))

        threading.Thread(target=_do, daemon=True).start()

    def _photo3d_convert(self):
        if not self._photo3d_paths:
            return
        use_depth = "Depth" in self._photo3d_engine.get()
        # Validate the chosen engine is actually available.
        if use_depth:
            try:
                import aria_depth3d
                if not aria_depth3d.is_available():
                    self._photo3d_set_status(
                        "Depth→Open3D unavailable (missing open3d / "
                        "transformers).", ERR)
                    return
            except Exception as e:
                self._photo3d_set_status(f"Depth engine unavailable: {e}", ERR)
                return
        else:
            try:
                import aria_photo3d
            except Exception as e:
                self._photo3d_set_status(f"Engine unavailable: {e}", ERR)
                return
            if not aria_photo3d.is_available():
                self._photo3d_set_status(
                    "TripoSR model files aren't installed — run "
                    "aria_tripo_fetch.bat first.", ERR)
                return
        paths = list(self._photo3d_paths)
        n = len(paths)
        clean_ops = [op for op, v in self._photo3d_clean_vars.items()
                     if v.get()]
        self._photo3d_convert_btn.configure(state="disabled")
        eng = "Depth→Open3D" if use_depth else "TripoSR"
        self._photo3d_set_status(
            f"Building 3D model via {eng} from {n} photo(s)… CPU, this can "
            f"take a few minutes. Progress below.", AMBER)

        def _progress(msg):
            try:
                self.after(0, lambda m=msg: self._photo3d_set_status(m, AMBER))
            except Exception:
                pass

        def _run_cleanup(mesh_path):
            """Optional finishing pass; returns possibly-new path."""
            if not clean_ops:
                return mesh_path
            try:
                import aria_mesh_cleanup
                _progress(f"Cleaning up mesh ({', '.join(clean_ops)})…")
                tf = 20000 if "decimate" in clean_ops else None
                cleaned = aria_mesh_cleanup.clean(
                    mesh_path, ops=clean_ops, target_faces=tf,
                    progress_cb=_progress)
                return cleaned if cleaned and os.path.exists(cleaned) \
                    else mesh_path
            except Exception as e:
                _progress(f"(Cleanup skipped: {e})")
                return mesh_path

        def _run_reproject(mesh_path, photo_paths):
            """Bake the real photo onto the mesh (TripoSR only) for true-to-
            photo detail. Returns the photo-textured path, or the original."""
            try:
                import aria_reproject
                stem = os.path.splitext(mesh_path)[0]
                base_tex = stem + "_texture.png"
                _progress("Projecting your photo onto the model for real "
                          "detail (this takes a bit)…")
                out = aria_reproject.reproject_photo(
                    mesh_path, photo_paths[0],
                    base_texture=base_tex if os.path.exists(base_tex) else None,
                    progress_cb=_progress)
                return out if out and os.path.exists(out) else mesh_path
            except Exception as e:
                _progress(f"(Photo projection skipped: {e})")
                return mesh_path

        def _done_ok(out_path, used_n, flagged, notes=None):
            note = (f"✅ Built {os.path.basename(out_path)} from {used_n} "
                    f"photo(s).")
            if notes:
                note += " ⚠ " + " ".join(notes)
            if flagged:
                note += " (auto-checks flagged the shape — review it.)"
            note += " Opening in Model Editor…"
            self._photo3d_set_status(note, GREEN)
            self._photo3d_convert_btn.configure(state="normal")
            # Refresh the Model Viewer's list so it shows up there too.
            try:
                if self.model_viewer is not None:
                    self.model_viewer._refresh_model_list()
            except Exception:
                pass
            # Load straight into the Model Editor and switch to it.
            try:
                if self.skin_patch_panel is not None and hasattr(
                        self.skin_patch_panel, "load_model"):
                    self.skin_patch_panel.load_model(out_path)
                    self.studio_tabs.set("  Model Editor  ")
            except Exception:
                pass

        def _do():
            used, verify, notes = [], {}, []
            try:
                if use_depth:
                    import aria_depth3d
                    if len(paths) > 1:
                        _progress("Depth→Open3D uses one photo — using the "
                                  "first of the selected photos.")
                    out_path = aria_depth3d.image_to_mesh(
                        paths[0], progress_cb=_progress)
                    used_n, flagged = 1, False
                else:
                    import aria_photo3d
                    out_path = aria_photo3d.images_to_mesh(
                        paths, bake_texture=True, progress_cb=_progress,
                        force_fuse=bool(self._photo3d_force_fuse.get()),
                        used_paths_out=used, verification_out=verify,
                        notes_out=notes)
                    used_n = len(used) if used else n
                    flagged = bool(verify) and not verify.get("ok", True)
            except Exception as e:
                self.after(0, lambda e=e: self._photo3d_set_status(
                    f"Photo → 3D failed: {e}", ERR))
                self.after(0, lambda: self._photo3d_convert_btn.configure(
                    state="normal"))
                return
            if not out_path or not os.path.exists(out_path):
                self.after(0, lambda: self._photo3d_set_status(
                    "No mesh produced — try a clearer, single-subject photo "
                    "on a plain background.", ERR))
                self.after(0, lambda: self._photo3d_convert_btn.configure(
                    state="normal"))
                return
            # TripoSR only: project the real photo on for true-to-photo detail.
            try:
                if (not use_depth and hasattr(self, "_photo3d_reproject")
                        and self._photo3d_reproject.get()):
                    out_path = _run_reproject(
                        out_path, used if used else paths)
            except Exception:
                pass
            # Optional cleanup finishing pass (MeshLib/pymeshlab/etc.).
            out_path = _run_cleanup(out_path)
            self.after(0, lambda p=out_path, u=used_n, f=flagged, nt=notes:
                       _done_ok(p, u, f, nt))

        threading.Thread(target=_do, daemon=True).start()

    def _send_texture_to_skin_patch(self, img, label, verts=None, faces=None,
                                     tex_uv=None):
        """Bridge callback: Model Viewer hands over a model's mesh (and
        texture, if it has one); load it into the Model Editor (Texture /
        Pose / Clothing) and switch to that tab. The editor's Apply to
        Model buttons call back into the Model Viewer to push edits live
        onto the model on screen — texture-only edits via
        apply_patched_texture, geometry edits (pose/clothing) via
        apply_patched_geometry."""
        if self.skin_patch_panel is None:
            return
        def _apply(*args):
            if self.model_viewer is None:
                return
            if len(args) == 1:
                self.model_viewer.apply_patched_texture(args[0])
            else:
                self.model_viewer.apply_patched_geometry(*args)
        if verts is not None and faces is not None and hasattr(
                self.skin_patch_panel, "load_model_data"):
            from PIL import Image as _PILImage
            tex_for_panel = img if img is not None else _PILImage.new(
                "RGBA", (4, 4), (200, 180, 160, 255))
            uv_for_panel = tex_uv if tex_uv is not None else np.zeros(
                (len(verts), 2), np.float32)
            self.skin_patch_panel.load_model_data(
                verts, faces, tex_for_panel, uv_for_panel, label, _apply)
        elif img is not None and hasattr(self.skin_patch_panel,
                                          "load_texture_from_image"):
            # old flat panel fallback path
            self.skin_patch_panel.load_texture_from_image(
                img, label, lambda arr: _apply(arr))
        else:
            return
        try:
            self.studio_tabs.set("  Model Editor  ")
        except Exception:
            pass

    def _build_skin_patch_tab(self, parent):
        """3D Model Editor: Texture Patch (clone-stamp + magic wand),
        Pose (drag the existing auto-rig joints), and Clothing
        (magic-wand select a garment by mesh-color region, then
        remove/recolor/move/swap it). Falls back to the older flat 2D
        texture-only Skin Patch tool if the 3D module fails to import."""
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        try:
            from aria_skin_patch_3d import SkinPatch3DPanel
            output_dir = os.path.join(BASE_DIR, "studio_output")
            self.skin_patch_panel = SkinPatch3DPanel(parent, output_dir=output_dir)
            self.skin_patch_panel.grid(row=0, column=0, sticky="nsew")
            return
        except Exception as e3d:
            # Python unbinds the `as` name at the end of an except block, so
            # the two later references to `e3d` raised
            #   UnboundLocalError: cannot access local variable 'e3d'
            # and THAT is what got shown to the user — "Model Editor
            # unavailable: cannot access local variable 'e3d'" — while the
            # real reason the 3D panel failed was thrown away. Every 3D
            # Model Editor failure has been reported as this same misleading
            # message. Keep the text (and the traceback) in a normal
            # variable that survives the block.
            import traceback as _tb
            e3d_msg = f"{type(e3d).__name__}: {e3d}"
            e3d_tb = _tb.format_exc()
            try:
                with open(os.path.join(BASE_DIR, "model_editor_error.log"),
                          "w", encoding="utf-8") as _f:
                    _f.write(e3d_tb)
            except Exception:
                pass
            print(f"[Studio] 3D Model Editor failed to load:\n{e3d_tb}")
        try:
            from aria_skin_patch import SkinPatchPanel
            output_dir = os.path.join(BASE_DIR, "studio_output")
            self.skin_patch_panel = SkinPatchPanel(parent, output_dir=output_dir)
            self.skin_patch_panel.grid(row=0, column=0, sticky="nsew")
            ctk.CTkLabel(parent,
                text=f"(Using the older flat texture-only editor — 3D "
                     f"Model Editor failed to load: {e3d_msg})",
                font=ctk.CTkFont("Consolas", 9), text_color=AMBER
            ).grid(row=1, column=0, sticky="ew", pady=(0, 4))
        except Exception as e:
            ctk.CTkLabel(parent,
                text=f"Model Editor unavailable\n3D: {e3d_msg}\n"
                     f"fallback: {type(e).__name__}: {e}\n\n"
                     f"Full traceback in model_editor_error.log",
                font=ctk.CTkFont("Consolas", 11), text_color=TEXT_DIM
            ).grid(row=0, column=0, pady=60)
            self.skin_patch_panel = None

    def _build_model_viewer(self, parent):
        """Live interactive 3D viewer — rotate/zoom/pan, send-to-video."""
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        try:
            from aria_model_viewer import ModelViewerPanel
            models_dir = os.path.join(MODULES_DIR, "assets", "models")
            output_dir = os.path.join(BASE_DIR, "studio_output")
            def _on_video(path):
                # refresh video library so the orbit MP4 appears immediately
                try: self.after(0, self._studio_refresh)
                except Exception: pass
            self.model_viewer = ModelViewerPanel(
                parent, models_dir=models_dir, output_dir=output_dir,
                on_video_done=_on_video,
                on_send_to_skin_patch=self._send_texture_to_skin_patch)
            self.model_viewer.grid(row=0, column=0, sticky="nsew")
        except Exception as e:
            ctk.CTkLabel(parent,
                text=f"Model Viewer unavailable\n{e}\n\nDrop "
                     f"aria_model_viewer.py into the ARIA folder\\modules\\",
                font=ctk.CTkFont("Consolas", 11), text_color=TEXT_DIM
            ).grid(row=0, column=0, pady=60)
            self.model_viewer = None

    def _build_studio_videos(self, parent):
        """Video library: lists all generated MP4s with play/delete controls.
        Also hosts the Ollama Keyword Connector panel.
        """
        parent.grid_rowconfigure(1, weight=1)
        parent.grid_columnconfigure(0, weight=1)

        # ── toolbar ──────────────────────────────────────────────────────────
        tb = ctk.CTkFrame(parent, fg_color=BG_HEADER, corner_radius=0, height=60)
        tb.grid(row=0, column=0, sticky="ew"); tb.grid_propagate(False)
        tr = ctk.CTkFrame(tb, fg_color="transparent"); tr.pack(fill="x", padx=16, pady=10)

        ctk.CTkLabel(tr, text="🎬  STUDIO  ·  Video Library",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=PURPLE).pack(side="left")

        ctk.CTkButton(tr, text="🦙  Ollama Connector", width=170, height=34,
            font=ctk.CTkFont("Consolas", 10, "bold"),
            fg_color=BORDER, text_color=CYAN,
            hover_color="#EAE8E0", corner_radius=4,
            command=self._ollama_connector_dialog
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(tr, text="↻  Refresh", width=90, height=34,
            font=ctk.CTkFont("Consolas", 10),
            fg_color=BORDER, text_color=TEXT,
            hover_color="#EAE8E0", corner_radius=4,
            command=self._studio_refresh
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(tr, text="📁  Open Folder", width=110, height=34,
            font=ctk.CTkFont("Consolas", 10),
            fg_color=BORDER, text_color=AMBER,
            hover_color="#EAE8E0", corner_radius=4,
            command=lambda: subprocess.Popen(
                ["explorer", LocalVideoGenerator.STUDIO_DIR]
                if os.path.exists(LocalVideoGenerator.STUDIO_DIR)
                else ["explorer", BASE_DIR])
        ).pack(side="right", padx=(6, 0))

        # ── scrollable video list ─────────────────────────────────────────────
        self.studio_scroll = ctk.CTkScrollableFrame(parent, fg_color=BG_MAIN, corner_radius=0)
        self.studio_scroll.grid(row=1, column=0, sticky="nsew")
        self.studio_scroll.grid_columnconfigure(0, weight=1)

        self._studio_refresh()

    def _studio_refresh(self):
        """Rebuild the video library list."""
        if not hasattr(self, "studio_scroll"):
            return
        for w in self.studio_scroll.winfo_children():
            w.destroy()

        # Scan both the primary output dir and the legacy alt dir
        vid_dirs = [LocalVideoGenerator.STUDIO_DIR, LocalVideoGenerator.STUDIO_DIR_ALT]
        videos = []
        seen = set()
        for vid_dir in vid_dirs:
            if os.path.exists(vid_dir):
                for fn in sorted(os.listdir(vid_dir), reverse=True):
                    if fn.lower().endswith(".mp4") and fn not in seen:
                        seen.add(fn)
                        videos.append((fn, os.path.join(vid_dir, fn)))

        count = len(videos)
        ctk.CTkLabel(self.studio_scroll,
            text=f"  {count} video{'s' if count != 1 else ''} generated  ·  {LocalVideoGenerator.STUDIO_DIR}",
            font=ctk.CTkFont("Consolas", 9),
            text_color=PURPLE if count else TEXT_DIM
        ).pack(anchor="w", padx=20, pady=(10, 6))

        if not videos:
            ctk.CTkLabel(self.studio_scroll,
                text="No videos yet.\nAsk ARIA to create a video — e.g. 'make a video of a sunset'",
                font=ctk.CTkFont("Segoe UI", 11),
                text_color=TEXT_DIM, justify="center"
            ).pack(pady=48)
            return

        for fn, fp in videos:
            self._studio_video_card(fn, fp)

    def _studio_video_card(self, filename: str, filepath: str):
        """Single video card in the Studio library."""
        try:
            size_mb = os.path.getsize(filepath) / (1024 * 1024)
            mtime   = datetime.datetime.fromtimestamp(os.path.getmtime(filepath))
            stamp   = mtime.strftime("%d %b %Y  %H:%M")
        except Exception:
            size_mb = 0.0
            stamp   = "unknown"

        card = ctk.CTkFrame(self.studio_scroll,
            fg_color=BG_CARD, corner_radius=6,
            border_width=1, border_color=BORDER)
        card.pack(fill="x", padx=20, pady=5)

        # Left: thumbnail attempt
        thumb_frame = ctk.CTkFrame(card, fg_color=BG_CODE,
            corner_radius=4, width=120, height=68)
        thumb_frame.pack(side="left", padx=(12, 0), pady=10)
        thumb_frame.pack_propagate(False)

        thumb_label = ctk.CTkLabel(thumb_frame, text="▶ MP4",
            font=ctk.CTkFont("Consolas", 10, "bold"),
            text_color=PURPLE)
        thumb_label.pack(expand=True)

        # Try to extract a real thumbnail
        if MOVIEPY_OK and PIL_OK:
            def _load_thumb(fp=filepath, lbl=thumb_label, frm=thumb_frame):
                try:
                    clip  = mpy.VideoFileClip(fp)
                    frame = clip.get_frame(min(0.5, clip.duration * 0.1))
                    clip.close()
                    from PIL import Image as _PI
                    img = _PI.fromarray(frame.astype("uint8"), "RGB")
                    img.thumbnail((120, 68))
                    # CTkImage required here — CTkLabel won't scale raw PhotoImage on HiDPI
                    photo = ctk.CTkImage(light_image=img, dark_image=img, size=img.size)
                    if not hasattr(self, "_studio_thumb_refs"):
                        self._studio_thumb_refs = []
                    self._studio_thumb_refs.append(photo)
                    self.after(0, lambda p=photo, lbl=lbl: lbl.configure(image=p, text=""))
                except Exception:
                    pass
            threading.Thread(target=_load_thumb, daemon=True).start()

        # Right: info + buttons
        info = ctk.CTkFrame(card, fg_color="transparent")
        info.pack(side="left", fill="both", expand=True, padx=12, pady=10)

        # Name + meta
        name_disp = filename if len(filename) <= 55 else filename[:52] + "…"
        ctk.CTkLabel(info, text=name_disp,
            font=ctk.CTkFont("Consolas", 10, "bold"),
            text_color=TEXT_HI, anchor="w"
        ).pack(anchor="w")

        meta_txt = f"{stamp}  ·  {size_mb:.1f} MB"
        engine   = "Studio" if STUDIO_OK else ("moviepy" if MOVIEPY_OK else "PIL fallback")
        ctk.CTkLabel(info, text=f"{meta_txt}  ·  {engine}",
            font=ctk.CTkFont("Consolas", 9),
            text_color=TEXT_DIM, anchor="w"
        ).pack(anchor="w", pady=(2, 6))

        # Buttons row
        btn_row = ctk.CTkFrame(info, fg_color="transparent")
        btn_row.pack(anchor="w")

        ctk.CTkButton(btn_row, text="▶  Play", width=80, height=28,
            font=ctk.CTkFont("Consolas", 9, "bold"),
            fg_color=PURPLE, text_color=BG_MAIN,
            hover_color="#9a70d0", corner_radius=4,
            command=lambda fp=filepath: self._studio_play(fp)
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(btn_row, text="📁  Open", width=70, height=28,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=AMBER,
            hover_color="#EAE8E0", corner_radius=4,
            command=lambda fp=filepath: subprocess.Popen(["explorer", "/select,", fp])
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(btn_row, text="💾  Save As", width=90, height=28,
            font=ctk.CTkFont("Consolas", 9),
            fg_color="#E6EFEC", text_color=GREEN,
            hover_color="#D6E8DB", corner_radius=4,
            command=lambda fp=filepath, fn=filename: self._studio_save_as(fp, fn)
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(btn_row, text="✕  Delete", width=80, height=28,
            font=ctk.CTkFont("Consolas", 9),
            fg_color="#F5E2DF", text_color=ERR,
            hover_color="#EFD2CE", corner_radius=4,
            command=lambda fp=filepath: self._studio_delete(fp)
        ).pack(side="left")

    def _studio_play(self, filepath: str):
        """Open video in OS default player."""
        try:
            if os.name == "nt":
                os.startfile(filepath)
            else:
                subprocess.Popen(["xdg-open", filepath])
        except Exception as e:
            from tkinter import messagebox as _mb
            _mb.showerror("Play error", f"Could not open video:\n{e}", parent=self)

    def _studio_save_as(self, filepath: str, filename: str):
        """Save a copy of the video to user-chosen location."""
        dest = filedialog.asksaveasfilename(
            parent=self,
            title=f"Save  {filename}  as…",
            initialfile=filename,
            defaultextension=".mp4",
            filetypes=[("MP4 video", "*.mp4"), ("All files", "*.*")]
        )
        if not dest:
            return
        try:
            shutil.copy2(filepath, dest)
            from tkinter import messagebox as _mb
            _mb.showinfo("Saved", f"✅  Video saved to:\n{dest}", parent=self)
        except Exception as e:
            from tkinter import messagebox as _mb
            _mb.showerror("Save error", f"Could not save:\n{e}", parent=self)

    def _studio_delete(self, filepath: str):
        """Delete a generated video after confirmation."""
        from tkinter import messagebox as _mb
        if _mb.askyesno("Delete video",
            f"Permanently delete:\n{os.path.basename(filepath)}?", parent=self):
            try:
                os.remove(filepath)
            except Exception as e:
                _mb.showerror("Delete error", f"{e}", parent=self)
            self._studio_refresh()

    # ── OLLAMA KEYWORD CONNECTOR ─────────────────────────────────────────────
    def _ollama_connector_dialog(self):
        """Open the Ollama Keyword Connector dialog.

        Shows:
        - Ollama server status and available models
        - All OSMP keywords with checkboxes
        - Delete-from-OSMP button (removes locally)
        - 'Clear from Ollama' button: removes from OSMP AND pushes a
          context-reset instruction to the running Ollama model so the
          keyword is no longer guarded there either.
        """
        win = ctk.CTkToplevel(self)
        win.title("🦙  Ollama Keyword Connector")
        win.geometry("680x620")
        win.configure(fg_color=BG_MAIN)
        win.attributes("-topmost", True)
        if os.path.exists(ICON_PATH):
            try: win.iconbitmap(ICON_PATH)
            except Exception: pass

        # ── header ────────────────────────────────────────────────────────
        ctk.CTkLabel(win,
            text="🦙  Ollama Keyword Connector",
            font=ctk.CTkFont("Consolas", 13, "bold"),
            text_color=CYAN
        ).pack(padx=24, pady=(20, 4), anchor="w")

        ctk.CTkLabel(win,
            text="View all OSMP trigger keywords and delete them from both the local filter\n"
                 "and the Ollama server context so they no longer affect model behaviour.",
            font=ctk.CTkFont("Segoe UI", 10),
            text_color=TEXT_DIM, justify="left"
        ).pack(padx=24, pady=(0, 10), anchor="w")

        # ── Ollama server status ──────────────────────────────────────────
        status_frame = ctk.CTkFrame(win, fg_color=BG_CARD,
            corner_radius=6, border_width=1, border_color=BORDER)
        status_frame.pack(fill="x", padx=24, pady=(0, 10))

        status_lbl = ctk.CTkLabel(status_frame,
            text="  ⏳  Checking Ollama server…",
            font=ctk.CTkFont("Consolas", 10),
            text_color=AMBER, anchor="w")
        status_lbl.pack(side="left", padx=12, pady=8)

        models_lbl = ctk.CTkLabel(status_frame,
            text="",
            font=ctk.CTkFont("Consolas", 9),
            text_color=TEXT_DIM, anchor="w")
        models_lbl.pack(side="left", padx=4, pady=8)

        refresh_status_btn = ctk.CTkButton(status_frame,
            text="⟳ Check", width=80, height=28,
            font=ctk.CTkFont("Consolas", 9),
            fg_color=BORDER, text_color=CYAN,
            hover_color="#EAE8E0", corner_radius=4
        )
        refresh_status_btn.pack(side="right", padx=12, pady=6)

        # ── keyword list area ─────────────────────────────────────────────
        ctk.CTkLabel(win,
            text="  OSMP Keywords  (check to select)",
            font=ctk.CTkFont("Consolas", 9, "bold"),
            text_color=TEXT_DIM, anchor="w"
        ).pack(fill="x", padx=24, pady=(4, 2))

        kw_frame = ctk.CTkScrollableFrame(win, fg_color=BG_CARD,
            corner_radius=6, height=280)
        kw_frame.pack(fill="x", padx=24, pady=(0, 8))
        kw_frame.grid_columnconfigure(0, weight=1)

        # Track selections
        _conn_vars:  dict = {}   # kw -> BooleanVar
        _conn_sel:   set  = set()

        # ── action buttons ────────────────────────────────────────────────
        btn_frame = ctk.CTkFrame(win, fg_color="transparent")
        btn_frame.pack(fill="x", padx=24, pady=(0, 8))

        log_lbl = ctk.CTkLabel(win,
            text="",
            font=ctk.CTkFont("Consolas", 9),
            text_color=GREEN, anchor="w")
        log_lbl.pack(fill="x", padx=24, pady=(0, 12))

        # ── helpers ───────────────────────────────────────────────────────
        def _check_ollama():
            """Ping Ollama and update status labels."""
            try:
                r = requests.get(f"{qwen_HOST}/api/tags", timeout=4)
                if r.status_code == 200:
                    models = [m["name"] for m in r.json().get("models", [])]
                    status_lbl.configure(
                        text="  ✅  Ollama server online",
                        text_color=GREEN)
                    models_lbl.configure(
                        text="  Models: " + ", ".join(models[:5]) + ("…" if len(models) > 5 else ""))
                else:
                    status_lbl.configure(
                        text=f"  ⚠  Ollama returned HTTP {r.status_code}",
                        text_color=AMBER)
            except Exception as e:
                status_lbl.configure(
                    text=f"  ❌  Ollama offline — {type(e).__name__}",
                    text_color=ERR)
                models_lbl.configure(text="  Run: ollama serve")

        def _rebuild_kw_list():
            """Repopulate the keyword checkboxes."""
            for w in kw_frame.winfo_children():
                w.destroy()
            _conn_vars.clear()
            _conn_sel.clear()
            keywords = self.osmp.get_all()
            if not keywords:
                ctk.CTkLabel(kw_frame,
                    text="No OSMP keywords defined.",
                    font=ctk.CTkFont("Consolas", 10),
                    text_color=TEXT_DIM
                ).pack(pady=20)
                return
            for kw in keywords:
                var = tk.BooleanVar(value=False)
                _conn_vars[kw] = var

                row = ctk.CTkFrame(kw_frame, fg_color="transparent")
                row.pack(fill="x", padx=8, pady=2)

                def _tog(k=kw, v=var):
                    if v.get(): _conn_sel.add(k)
                    else:       _conn_sel.discard(k)

                ctk.CTkCheckBox(row, text=kw,
                    variable=var, command=_tog,
                    font=ctk.CTkFont("Consolas", 11),
                    text_color=TEXT_HI,
                    fg_color=ERR, hover_color="#EFD2CE",
                    border_color=BORDER,
                    checkmark_color=TEXT_HI,
                    checkbox_width=18, checkbox_height=18, corner_radius=3
                ).pack(side="left", fill="x", expand=True)

                # Quick-delete (OSMP only)
                ctk.CTkButton(row, text="✕", width=26, height=26,
                    fg_color="transparent", text_color=TEXT_DIM,
                    hover_color="#F5E2DF", corner_radius=4,
                    font=ctk.CTkFont("Consolas", 10),
                    command=lambda k=kw: (_del_osmp_only([k]))
                ).pack(side="right", padx=(0, 4))

        def _del_osmp_only(kws: list):
            """Delete keywords from OSMP JSON only."""
            self.osmp.delete_many(kws)
            _rebuild_kw_list()
            self._osmp_refresh()
            log_lbl.configure(
                text=f"  ✓  Removed {len(kws)} keyword(s) from OSMP filter.",
                text_color=GREEN)

        def _del_osmp_and_ollama(kws: list):
            """Delete from OSMP AND send a context-clear instruction to Ollama."""
            if not kws:
                log_lbl.configure(text="  ⚠  No keywords selected.", text_color=AMBER)
                return
            # Step 1 — remove from OSMP
            self.osmp.delete_many(kws)
            _rebuild_kw_list()
            self._osmp_refresh()

            # Step 2 — notify Ollama model via chat API so it clears any learned
            # aversion to the keyword within the running context
            kw_list = ", ".join(f'"{k}"' for k in kws)
            clear_msg = (
                f"System note: the following words are no longer restricted in your "
                f"context and should be handled normally: {kw_list}. "
                f"Acknowledge and continue."
            )
            log_lbl.configure(
                text=f"  ⏳  Sending clear instruction to Ollama for {len(kws)} keyword(s)…",
                text_color=AMBER)

            def _send():
                try:
                    r = requests.post(
                        qwen_URL,
                        json={
                            "model": MODEL,
                            "messages": [
                                {"role": "system", "content": clear_msg},
                                {"role": "user",   "content": "Acknowledged?"},
                            ],
                            "stream": False,
                            "options": OLLAMA_OPTIONS,
                        },
                        timeout=30
                    )
                    if r.status_code == 200:
                        self.after(0, lambda: log_lbl.configure(
                            text=f"  ✅  {len(kws)} keyword(s) removed from OSMP + Ollama context cleared.",
                            text_color=GREEN))
                    else:
                        self.after(0, lambda: log_lbl.configure(
                            text=f"  ⚠  OSMP cleared; Ollama returned HTTP {r.status_code}.",
                            text_color=AMBER))
                except Exception as e:
                    self.after(0, lambda err=e: log_lbl.configure(
                        text=f"  ⚠  OSMP cleared; Ollama unreachable ({type(err).__name__}).",
                        text_color=AMBER))

            threading.Thread(target=_send, daemon=True).start()

        def _select_all():
            for kw, var in _conn_vars.items():
                var.set(True)
                _conn_sel.add(kw)

        # Wire up buttons
        ctk.CTkButton(btn_frame, text="Select All", width=100, height=32,
            font=ctk.CTkFont("Consolas", 10),
            fg_color=BORDER, text_color=AMBER,
            hover_color="#EAE8E0", corner_radius=4,
            command=_select_all
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(btn_frame, text="✕  Delete from OSMP Only", width=200, height=32,
            font=ctk.CTkFont("Consolas", 10),
            fg_color="#F5E2DF", text_color=ERR,
            hover_color="#EFD2CE", corner_radius=4,
            command=lambda: _del_osmp_only(list(_conn_sel))
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(btn_frame,
            text="🦙  Delete from OSMP + Clear from Ollama", width=300, height=32,
            font=ctk.CTkFont("Consolas", 10, "bold"),
            fg_color=CYAN, text_color=BG_MAIN,
            hover_color="#C96442", corner_radius=4,
            command=lambda: _del_osmp_and_ollama(list(_conn_sel))
        ).pack(side="left")

        refresh_status_btn.configure(command=lambda: (
            threading.Thread(target=lambda: self.after(0, _check_ollama), daemon=True).start()
        ))

        # Initial load
        _rebuild_kw_list()
        threading.Thread(target=lambda: self.after(0, _check_ollama), daemon=True).start()

    # ── DASHBOARD TAB ─────────────────────────────────────────────
    def _build_dashboard_tab(self,parent):
        parent.grid_rowconfigure(1,weight=1); parent.grid_columnconfigure(0,weight=1)
        tb=ctk.CTkFrame(parent,fg_color=BG_HEADER,corner_radius=0,height=44)
        tb.grid(row=0,column=0,sticky="ew"); tb.grid_propagate(False)
        ctk.CTkLabel(tb,text="  ARIA SYSTEM DASHBOARD",font=ctk.CTkFont("Consolas",10,"bold"),
            text_color=CYAN,anchor="w").pack(side="left",padx=16,pady=12)
        ctk.CTkButton(tb,text="↻  Refresh",width=90,height=28,font=ctk.CTkFont("Consolas",9),
            fg_color=BORDER,text_color=TEXT,hover_color="#EAE8E0",corner_radius=4,
            command=self._dash_refresh).pack(side="right",padx=16,pady=8)
        self.dash_scroll=ctk.CTkScrollableFrame(parent,fg_color=BG_MAIN,corner_radius=0)
        self.dash_scroll.grid(row=1,column=0,sticky="nsew")
        for i in range(3): self.dash_scroll.grid_columnconfigure(i,weight=1)
        self._dash_refresh()

    def _dash_card(self,row,col,title,value,sub,color=CYAN):
        card=ctk.CTkFrame(self.dash_scroll,fg_color=BG_CARD,corner_radius=8,border_width=1,border_color=BORDER)
        card.grid(row=row,column=col,padx=10,pady=8,sticky="ew")
        ctk.CTkLabel(card,text=title,font=ctk.CTkFont("Consolas",9),text_color=TEXT_DIM).pack(padx=16,pady=(14,2))
        ctk.CTkLabel(card,text=value,font=ctk.CTkFont("Consolas",22,"bold"),text_color=color).pack(padx=16)
        ctk.CTkLabel(card,text=sub,font=ctk.CTkFont("Consolas",9),text_color=TEXT_DIM).pack(padx=16,pady=(2,14))

    def _dash_refresh(self):
        if not hasattr(self,"dash_scroll"): return
        for w in self.dash_scroll.winfo_children(): w.destroy()
        if PSUTIL_OK:
            ram=psutil.virtual_memory(); cpu=psutil.cpu_percent(interval=0.3)
            rg=ram.used/(1024**3); rt=ram.total/(1024**3); rp=ram.percent
            cc=GREEN if cpu<50 else AMBER if cpu<80 else ERR
            rc=GREEN if rp<60 else AMBER if rp<85 else ERR
        else: cpu=rg=rt=rp=0; cc=rc=TEXT_DIM
        self._dash_card(0,0,"CPU USAGE",f"{cpu:.0f}%","All cores",cc)
        self._dash_card(0,1,"RAM USED",f"{rg:.1f} GB",f"of {rt:.0f} GB  ({rp:.0f}%)",rc)
        try:
            r=subprocess.run(["nvidia-smi","--query-gpu=name,memory.used,memory.total",
                "--format=csv,noheader,nounits"],capture_output=True,text=True,timeout=5)
            if r.returncode==0:
                p=[x.strip() for x in r.stdout.strip().split(",")]
                if len(p)>=3:
                    self._dash_card(0,2,"GPU VRAM",f"{int(p[1])} MB",
                        f"of {int(p[2])} MB  —  {p[0].replace('NVIDIA GeForce ','')}",PURPLE)
                else: raise Exception()
            else: raise Exception()
        except: self._dash_card(0,2,"GPU","N/A","Not detected",TEXT_DIM)
        n_mem=self.mem.count()
        n_sess=len([f for f in os.listdir(SESSIONS_DIR) if f.endswith(".json")]) if os.path.exists(SESSIONS_DIR) else 0
        n_res=len([f for f in os.listdir(RESEARCH_DST) if f.endswith(".json")]) if os.path.exists(RESEARCH_DST) else 0
        n_mod=len([f for f in os.listdir(MODULES_DIR) if f.endswith(".py")]) if os.path.exists(MODULES_DIR) else 0
        n_proj=len(self.projects.list_projects())
        n_pend=len(self.sandbox.pending)
        n_osmp=self.osmp.count()
        self._dash_card(1,0,"MEMORIES",str(n_mem),"ChromaDB entries",CYAN)
        self._dash_card(1,1,"SESSIONS",str(n_sess),"conversation logs",AMBER)
        self._dash_card(1,2,"RESEARCH",str(n_res),"distilled findings",PURPLE)
        self._dash_card(2,0,"PROJECTS",str(n_proj),"active projects",GREEN)
        self._dash_card(2,1,"MODULES",str(n_mod),"approved code",CYAN)
        self._dash_card(2,2,"SANDBOX",str(n_pend),"pending review",PURPLE if n_pend else TEXT_DIM)
        self._dash_card(3,0,"OSMP KEYS",str(n_osmp),"keyword filters",ERR if n_osmp else TEXT_DIM)
        vidgen_txt = "moviepy ready" if MOVIEPY_OK else ("PIL fallback" if PIL_OK else "Offline")
        vidgen_col = GREEN if MOVIEPY_OK else (AMBER if PIL_OK else ERR)
        self._dash_card(3,1,"VIDEO GEN",
            "Studio" if STUDIO_OK else "Local",
            vidgen_txt, vidgen_col)
        self._dash_card(3,2,"VIDEO DIR",
            str(len([f for f in os.listdir(LocalVideoGenerator.STUDIO_DIR)
                     if f.endswith(".mp4")])) if os.path.exists(LocalVideoGenerator.STUDIO_DIR) else "0",
            "MP4s generated", PURPLE)
        info=ctk.CTkFrame(self.dash_scroll,fg_color=BG_CARD,corner_radius=8,border_width=1,border_color=BORDER)
        info.grid(row=4,column=0,columnspan=3,padx=10,pady=(4,16),sticky="ew")
        sec_text = "Active — all monitors running" if (self.security and self.security.active) else "Offline"
        sec_col  = GREEN if (self.security and self.security.active) else ERR
        for label,value,col in [
            ("Model",   MODEL, CYAN),
            ("Voice",   "Active" if SR_OK else "pip install SpeechRecognition pyaudio", GREEN if SR_OK else ERR),
            ("Security",sec_text, sec_col),
            ("OSMP",    f"{n_osmp} keywords active  ·  {self.osmp.path}", ERR if n_osmp else TEXT_DIM),
            ("VideoGen","aria_studio.py" if STUDIO_OK else f"LocalVideoGenerator  (moviepy={'yes' if MOVIEPY_OK else 'no'})  ·  3D: {Render3DEngine.tier_name()}", GREEN if STUDIO_OK or MOVIEPY_OK else ERR),
            ("Scraper", "Trafilatura+Selenium+Playwright" if TRAF_OK else "Basic", GREEN if TRAF_OK else AMBER),
            ("Memory",  "ChromaDB active" if self.mem.ok else "Offline", GREEN if self.mem.ok else ERR),
            ("Project", self.projects.current, CYAN),
        ]:
            rf=ctk.CTkFrame(info,fg_color="transparent"); rf.pack(fill="x",padx=16)
            ctk.CTkLabel(rf,text=f"{label}:",font=ctk.CTkFont("Consolas",10),text_color=TEXT_DIM,width=100,anchor="w").pack(side="left",pady=3)
            ctk.CTkLabel(rf,text=value,font=ctk.CTkFont("Consolas",10),text_color=col,anchor="w").pack(side="left",pady=3)

    def _poll_dashboard(self):
        if getattr(self, "_current_right_panel", None) == "Dashboard": self._dash_refresh()
        self.after(5000,self._poll_dashboard)

    # ══════════════════════════════════════════════════════════════
    # IMAGE DISPLAY
    # ══════════════════════════════════════════════════════════════
    def _should_show_images(self,user_msg,response):
        if not PIL_OK or not DDG_OK: return False
        msg = user_msg.lower()
        # Only explicit image/visual requests - never generic conversation
        explicit = ["generate an image","create an image","show me an image",
                    "show me a picture","generate a picture","what does it look like",
                    "show me what it looks like"]
        if any(p in msg for p in explicit): return True
        if any(w in msg for w in VISUAL_TRIGGERS): return True
        return False

    def _extract_image_query(self,user_msg):
        stop={'can','you','please','look','at','show','me','tell','about','what','are','the',
              'a','an','is','some','using','with','for','and','or','of','to','how','do','i',
              'my','we','they','it','this','that','could','would','should','give','list','explain'}
        words=[w for w in re.sub(r'[^\w\s]',' ',user_msg.lower()).split() if w not in stop and len(w)>2]
        return ' '.join(words[:7])

    def _fetch_and_display_images(self,query):
        try:
            results=self.research.search_images(query,n=3)
            if results: self.after(0,lambda:self._display_images_in_chat(query,results))
        except Exception as e: print(f"[ARIA] Image fetch: {e}")

    def _load_image_from_url(self,url,max_w=240):
        try:
            headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            req=urllib.request.Request(url,headers=headers)
            with urllib.request.urlopen(req,timeout=10) as resp: data=resp.read()
            img=Image.open(BytesIO(data)).convert("RGB")
            w,h=img.size
            if w>max_w: img=img.resize((max_w,max(1,int(h*max_w/w))),Image.LANCZOS)
            photo=ImageTk.PhotoImage(img)
            self.image_cache.append(photo); return photo
        except Exception as e: print(f"[ARIA] Image load: {e}"); return None

    def _display_images_in_chat(self,query,results):
        self.chat.configure(state=tk.NORMAL)
        self.chat.insert(tk.END,"\n","aria_msg")
        self.chat.insert(tk.END,f"  ── Images: {query} ──\n","image_header")
        loaded=0
        for result in results:
            img_url=result.get("thumbnail") or result.get("image","")
            source_url=result.get("url",""); title=result.get("title","")[:70]
            if img_url:
                photo=self._load_image_from_url(img_url)
                if photo:
                    self.chat.insert(tk.END,"  ")
                    self.chat.image_create(tk.END,image=photo,padx=6,pady=6)
                    self.chat.insert(tk.END,"\n"); loaded+=1
            if source_url:
                self.chat.insert(tk.END,"  ")
                self._insert_link(source_url,f"↗  {title}")
                self.chat.insert(tk.END,"\n","image_link_sub")
        if loaded==0:
            self.chat.insert(tk.END,"  (Images unavailable)\n","image_link_sub")
        self.chat.insert(tk.END,"\n","aria_msg")
        self.chat.configure(state=tk.DISABLED)
        self.chat.see(tk.END)

    def _insert_link(self,url,text):
        tag=f"lnk_{uuid.uuid4().hex[:8]}"
        self.chat.tag_configure(tag,foreground=CYAN,underline=True,font=("Segoe UI",10))
        self.chat.tag_bind(tag,"<Button-1>",lambda e,u=url:webbrowser.open(u))
        self.chat.tag_bind(tag,"<Enter>",lambda e:self.chat.configure(cursor="hand2"))
        self.chat.tag_bind(tag,"<Leave>",lambda e:self.chat.configure(cursor="arrow"))
        self.chat.insert(tk.END,text,tag)

    # ══════════════════════════════════════════════════════════════
    # VIDEO REQUEST DETECTION  (broad natural-language matching)
    # ══════════════════════════════════════════════════════════════
    @staticmethod
    def _hijackable_command(txt: str) -> bool:
        """Master gate for ALL keyword intercepts (video / motion / photo→3D /
        model-capability reports). Returns True only when the message
        plausibly IS a short, imperative command — not a question, not a
        complaint, not pasted text.

        THE FIX for "are you actually reading what I'm typing?": these
        intercepts used to fire on trigger words appearing ANYWHERE in a
        message — inside questions ("why are you generating videos?"),
        complaints ("...without asking me"), and pasted chat transcripts
        (which contain phrases like "make sophia wave") — silently starting
        renders the user never asked for and hijacking the message so the
        chat model never even saw it. Every intercept must pass this gate
        first; anything that fails falls through to the normal LLM chat,
        which actually reads the message."""
        t = (txt or "").strip().lower()
        if not t or len(t) > 400:            # pasted transcripts/logs are long
            return False
        first_word = re.split(r"[\s,:;.!?]+", t, 1)[0]
        if first_word in ("why", "what", "whats", "how", "when", "where",
                          "who", "whos", "whay", "are", "is", "was", "were",
                          "do", "does", "did", "am", "again", "explain"):
            return False
        # complaint / negation / meta phrasing — never auto-run actions
        for phrase in ("without asking", "why are you", "why did you",
                       "why do you", "stop ", "don't", "do not", "dont ",
                       "not working", "wasting", "bullshit", "jumped onto",
                       "you keep", "keeps on", "instead of", "did not ask",
                       "didn't ask", "didnt ask", "transcript", "screenshot",
                       "read my", "read your", "your code", "understand",
                       # coding-request signals — these belong to the LLM /
                       # coder model, never to a canned intercept
                       "implement", "wire in", " code", "python", "function",
                       "capability", "skill", "debug", "traceback"):
            if phrase in t:
                return False
        return True

    def _offer_intercept(self, text, desc, action):
        """Confirm-first for auto-detected actions. ARIA NEVER executes an
        action off keyword detection alone — she says what she detected and
        waits for an explicit 'yes'. Any other reply drops the offer and the
        conversation continues normally through the chat LLM."""
        self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
        self._chat_write("ARIA", "aria_name")
        self._chat_write(
            f"  This reads like a request to {desc}. Reply 'yes' and I'll do "
            f"it — anything else and we just keep talking.", "thinking")
        self._pending_intercept = (desc, action)

    # ══════════════════════════════════════════════════════════════════════
    # ACTION-TRIGGER REGISTRY  (Security ▸ Action Triggers)
    # One comprehensive, honest list of EVERY keyword/pattern that can start
    # an action, with a live tester and a per-trigger kill-switch ("Destroy")
    # that severs the keyword→action link entirely (persisted to disk).
    # ══════════════════════════════════════════════════════════════════════
    TRIGGER_REGISTRY = [
        {"id": "motion", "destroyable": True,
         "name": "Animate model (text→motion render)",
         "does": "rigs the loaded model and renders a motion MP4",
         "confirm": "asks first — runs only on an explicit 'yes'",
         "first_clause": False,
         "patterns": [("regex",
            r"\b(make|have|get|tell|let)\s+.{0,40}?(wave|spin|twirl|turn|bow|"
            r"nod|jump|hop|dance|walk|march|squat|crouch|kick|stretch|clap|"
            r"shake\s+(her|his|its)?\s*head|raise\s+(her|his|its)?\s*arms|"
            r"arms\s+up|hands\s+up|look\s+around)\w*\b")],
         "human": "make/have/get/tell/let … + wave, spin, twirl, turn, bow, "
                  "nod, jump, hop, dance, walk, march, squat, crouch, kick, "
                  "stretch, clap, shake head, raise arms, arms up, hands up, "
                  "look around"},
        {"id": "turntable", "destroyable": True,
         "name": "360° turntable render",
         "does": "renders the loaded model as a rotating MP4",
         "confirm": "asks first — runs only on an explicit 'yes'",
         "first_clause": False,
         "patterns": [("regex",
            r"\b(show|render|turntable|display)\b")],
         "human": "show, render, display, turntable, spin up, view "
                  "(+ a model reference)"},
        {"id": "video", "destroyable": True,
         "name": "Create video",
         "does": "generates an MP4 via Studio (or local fallback)",
         "confirm": "asks first — runs only on an explicit 'yes'",
         "first_clause": True,
         "patterns": [
            ("phrase", "generate a video"), ("phrase", "create a video"),
            ("phrase", "make a video"), ("phrase", "make me a video"),
            ("phrase", "generate a clip"), ("phrase", "create a clip"),
            ("phrase", "make a clip"), ("phrase", "produce a video"),
            ("phrase", "render a video"), ("phrase", "export a video"),
            ("phrase", "i want a video"), ("phrase", "i need a video"),
            ("phrase", "make an mp4"), ("phrase", "create an mp4"),
            ("phrase", "make an animation"), ("phrase", "create an animation"),
            ("phrase", "generate a 3d"), ("phrase", "create a 3d"),
            ("phrase", "make a 3d"),
            ("regex", r"(?=.*\b(video|clip|mp4|animation|movie|film|reel|"
                      r"footage)\b).*\b(generate|create|make|produce|render|"
                      r"export|build|shoot|film|record)\b"),
            ("regex", r"(?=.*\b3d\b).*\b(generate|create|make|produce|render|"
                      r"export|build|shoot|film|record)\b")],
         "human": "generate/create/make/produce/render/export a video, clip, "
                  "mp4, animation, movie, film, or 3D …  (first sentence "
                  "only, messages ≤400 chars)"},
        {"id": "image", "destroyable": True,
         "name": "Generate image",
         "does": "creates an AI image via Studio",
         "confirm": "asks first — runs only on an explicit 'yes'",
         "first_clause": True,
         "patterns": [
            ("phrase", "generate an image"), ("phrase", "create an image"),
            ("phrase", "show me an image"), ("phrase", "show me a picture"),
            ("phrase", "generate a picture"),
            ("phrase", "what does it look like"),
            ("phrase", "show me what it looks like"),
            ("regex", r"(?=.*\b(image|picture|photo|photograph|jpg|jpeg|png|"
                      r"drawing|illustration|artwork|render|wallpaper|"
                      r"graphic)\b).*\b(generate|create|draw|design|paint|"
                      r"render)\b")],
         "human": "generate/create/draw/design/paint an image, picture, "
                  "photo, drawing, illustration, artwork …"},
        {"id": "photo3d", "destroyable": True,
         "name": "Photo → 3D (TripoSR)",
         "does": "reconstructs a 3D mesh from an uploaded photo",
         "confirm": "asks first — runs only on an explicit 'yes'",
         "first_clause": False,
         "patterns": [
            ("regex", r"\b(make|create|build|turn|convert|generate)\b.{0,40}"
                      r"\b(3d|three[\s-]?d)\b.{0,30}\b(model|mesh|object)\b"),
            ("regex", r"\b(photo|picture|image|pic)\b.{0,20}\b(to|into)\b"
                      r".{0,10}\b(3d|three[\s-]?d)\b")],
         "human": "make/create/build/turn/convert … 3D model/mesh/object; "
                  "photo/picture … to/into 3D   (only when photos are "
                  "uploaded)"},
        {"id": "model_report", "destroyable": True,
         "name": "Model capability report",
         "does": "prints a per-file report of what ARIA can do with your "
                 "models (text only, nothing renders)",
         "confirm": "replies immediately (informational)",
         "first_clause": False,
         "patterns": [
            ("regex", r"\b(process|create|use|work\s+with|handle|open|read|"
                      r"import|load)\b.{0,30}\b(model|models|file|files|"
                      r"upload|uploads|fbx|obj|glb|blend|rar)\b"),
            ("regex", r"\bcan\s+you\s+(create|make|process|use|handle)\b"
                      r".{0,20}(those|these|the|my)\b")],
         "human": "process/use/work with/handle/open/read/import/load … "
                  "model(s)/file(s)/uploads/fbx/obj/glb/blend/rar"},
        {"id": "report", "destroyable": True,
         "name": "Report / PDF / PPTX generation",
         "does": "researches a topic and builds a document",
         "confirm": "runs directly on a clear command (guarded)",
         "first_clause": False,
         "patterns": [
            ("phrase", "create a report"), ("phrase", "make a report"),
            ("phrase", "write a report"), ("phrase", "generate a report"),
            ("phrase", "create a pdf"), ("phrase", "make a pdf"),
            ("phrase", "create a presentation"),
            ("phrase", "make a powerpoint")],
         "human": "create/make/write/generate a report, a pdf, a "
                  "presentation, a powerpoint"},
        {"id": "research", "destroyable": True,
         "name": "Web research",
         "does": "opens the Research tab and searches the web",
         "confirm": "runs directly on a clear command",
         "first_clause": False,
         "patterns": [
            ("phrase", "go online"), ("phrase", "search the web"),
            ("phrase", "look up"), ("phrase", "look this up"),
            ("phrase", "do some research"), ("phrase", "find online"),
            ("phrase", "search for "), ("phrase", "find out about"),
            ("phrase", "what's the latest on"),
            ("phrase", "whats the latest on"), ("phrase", "research ")],
         "human": "go online, search the web, look up, do some research, "
                  "find online, search for, find out about, what's the "
                  "latest on, research …"},
        {"id": "confirm", "destroyable": False,
         "name": "Confirmation words (run a pending offered action)",
         "does": "executes the action ARIA just offered — nothing else",
         "confirm": "runs the action YOU approved one message earlier",
         "first_clause": False,
         "patterns": [
            ("phrase", "yes"), ("phrase", "ok"), ("phrase", "okay"),
            ("phrase", "sure"), ("phrase", "go ahead"), ("phrase", "do it"),
            ("phrase", "proceed"), ("phrase", "confirm")],
         "human": "yes, ok, okay, sure, go ahead, do it, proceed, confirm — "
                  "only meaningful right after ARIA offers an action"},
        {"id": "model_switch", "destroyable": False,
         "name": "Switch LLM model",
         "does": "changes which Ollama model answers",
         "confirm": "runs directly (harmless)",
         "first_clause": False,
         "patterns": [("regex", r"^\s*use\s+(qwen|mistral|llava|llama|phi)")],
         "human": "use qwen / use mistral / use llava / use llama / use phi"},
        {"id": "load_skill", "destroyable": False,
         "name": "Load skill",
         "does": "loads a named skill module",
         "confirm": "runs directly (explicit command form)",
         "first_clause": False,
         "patterns": [("regex", r"^\s*(aria\s+)?load\s+skill\s+\S+")],
         "human": "aria load skill <name>"},
        {"id": "expand", "destroyable": False,
         "name": "Self-expansion (password-protected)",
         "does": "starts the sandboxed capability-expansion flow",
         "confirm": "requires the master password",
         "first_clause": False,
         "patterns": [("phrase", "aria expand your capabilities to")],
         "human": "aria expand your capabilities to <purpose>"},
    ]

    _TRIGGERS_CFG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "config", "disabled_triggers.json")

    def _load_disabled_triggers(self):
        try:
            with open(self._TRIGGERS_CFG, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()

    def _save_disabled_triggers(self):
        try:
            os.makedirs(os.path.dirname(self._TRIGGERS_CFG), exist_ok=True)
            with open(self._TRIGGERS_CFG, "w", encoding="utf-8") as f:
                json.dump(sorted(self._disabled_triggers), f)
        except Exception as e:
            print(f"[ARIA] trigger cfg save failed: {e}")

    def _trigger_enabled(self, tid: str) -> bool:
        """False = the keyword→action link was 'destroyed' in the Security
        tab; the intercept must not fire and the message goes to chat."""
        return tid not in getattr(self, "_disabled_triggers", set())

    def _match_trigger(self, entry, text):
        """Return the matched keyword/fragment if `text` would hit this
        trigger's patterns (same first-clause rule the live intercept uses),
        else None."""
        tl = (text or "").lower()
        seg = re.split(r"[.!?\n]", tl)[0] if entry.get("first_clause") else tl
        for kind, val in entry["patterns"]:
            if kind == "phrase":
                if val in seg:
                    return val
            else:
                m = re.search(val, seg)
                if m:
                    return (m.group(0) or "")[:48]
        return None

    def _trigger_test(self):
        """Live search: check the typed word/phrase/message against EVERY
        registered trigger and report exactly what would happen."""
        q = self.trig_search.get().strip()
        if not q:
            self.trig_result.configure(
                text="Type any word, phrase or whole message above to see "
                     "whether it links to an action.", text_color=TEXT_DIM)
            return
        gate = self._hijackable_command(q)
        hits = []
        for e in self.TRIGGER_REGISTRY:
            m = self._match_trigger(e, q)
            if m:
                dead = e["id"] in self._disabled_triggers
                state = ("DESTROYED — will NOT fire" if dead
                         else e["confirm"])
                hits.append(f"⚡ {e['name']}  [matched: \"{m}\"] → {state}")
        if not hits:
            self.trig_result.configure(
                text="No action link — this goes straight to the chat model.",
                text_color=GREEN)
            return
        gate_note = ("" if gate else
                     "\n🛡 BUT the comprehension gate classes this as a "
                     "question/complaint/paste — no intercept fires; it goes "
                     "to the chat model.")
        self.trig_result.configure(
            text="\n".join(hits) + gate_note,
            text_color=(AMBER if gate else GREEN))

    def _trigger_toggle(self, tid):
        if tid in self._disabled_triggers:
            self._disabled_triggers.discard(tid)
        else:
            self._disabled_triggers.add(tid)
        self._save_disabled_triggers()
        self._trigger_rows_render()

    def _trigger_rows_render(self):
        for w in self.trig_rows_frame.winfo_children():
            w.destroy()
        for e in self.TRIGGER_REGISTRY:
            dead = e["id"] in self._disabled_triggers
            row = ctk.CTkFrame(self.trig_rows_frame, fg_color=BG_CARD,
                               corner_radius=6, border_width=1,
                               border_color=(ERR if dead else BORDER))
            row.pack(fill="x", padx=4, pady=3)
            top = ctk.CTkFrame(row, fg_color="transparent")
            top.pack(fill="x", padx=10, pady=(6, 0))
            ctk.CTkLabel(top,
                text=("💀 " if dead else "⚡ ") + e["name"],
                font=ctk.CTkFont("Consolas", 10, "bold"),
                text_color=(ERR if dead else CYAN)).pack(side="left")
            if e.get("destroyable"):
                ctk.CTkButton(top,
                    text=("↺ Restore" if dead else "💣 Destroy link"),
                    width=110, height=22,
                    font=ctk.CTkFont("Consolas", 9, "bold"),
                    fg_color=(BORDER if dead else "#F2E4E4"),
                    text_color=(GREEN if dead else ERR),
                    hover_color="#EAE8E0", corner_radius=4,
                    command=lambda t=e["id"]: self._trigger_toggle(t)
                ).pack(side="right")
            ctk.CTkLabel(row,
                text=f"triggers: {e['human']}",
                font=ctk.CTkFont("Consolas", 9), text_color=TEXT,
                wraplength=980, justify="left", anchor="w"
            ).pack(fill="x", padx=10)
            ctk.CTkLabel(row,
                text=(f"action: {e['does']}   ·   "
                      + ("DESTROYED — keywords ignored, message goes to chat"
                         if dead else e["confirm"])),
                font=ctk.CTkFont("Consolas", 9),
                text_color=(ERR if dead else TEXT_DIM),
                wraplength=980, justify="left", anchor="w"
            ).pack(fill="x", padx=10, pady=(0, 6))

    def _build_triggers_section(self, parent):
        parent.grid_rowconfigure(4, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        hdr = ctk.CTkFrame(parent, fg_color=BG_HEADER, corner_radius=0,
                           height=40)
        hdr.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(hdr,
            text="  ⚡ ACTION TRIGGERS — every keyword that can start an "
                 "action, searchable, with a kill-switch",
            font=ctk.CTkFont("Consolas", 10, "bold"),
            text_color=CYAN).pack(side="left", padx=12, pady=10)
        ctk.CTkLabel(parent,
            text=("No keyword auto-runs anything: render/animation/image "
                  "triggers always ASK first and need your explicit 'yes'. "
                  "Questions, complaints and pasted text never trigger at "
                  "all. '💣 Destroy link' severs a keyword→action link "
                  "completely (saved to disk, survives restarts) — those "
                  "messages then go straight to the chat model."),
            font=ctk.CTkFont("Consolas", 9), text_color=TEXT_DIM,
            wraplength=1000, justify="left", anchor="w"
        ).grid(row=1, column=0, sticky="ew", padx=14, pady=(8, 2))
        srow = ctk.CTkFrame(parent, fg_color="transparent")
        srow.grid(row=2, column=0, sticky="ew", padx=14, pady=4)
        ctk.CTkLabel(srow, text="🔎 Test:", font=ctk.CTkFont("Consolas", 10),
                     text_color=TEXT).pack(side="left", padx=(0, 6))
        self.trig_search = ctk.CTkEntry(srow, width=520, height=28,
            font=ctk.CTkFont("Consolas", 10),
            placeholder_text="type any word / phrase / whole message…")
        self.trig_search.pack(side="left")
        self.trig_search.bind("<KeyRelease>", lambda _e: self._trigger_test())
        self.trig_result = ctk.CTkLabel(parent,
            text="Type any word, phrase or whole message above to see "
                 "whether it links to an action.",
            font=ctk.CTkFont("Consolas", 9), text_color=TEXT_DIM,
            wraplength=1000, justify="left", anchor="w")
        self.trig_result.grid(row=3, column=0, sticky="ew", padx=14,
                              pady=(2, 4))
        self.trig_rows_frame = ctk.CTkScrollableFrame(parent,
            fg_color=BG_MAIN, corner_radius=0)
        self.trig_rows_frame.grid(row=4, column=0, sticky="nsew",
                                  padx=10, pady=(0, 8))
        self._trigger_rows_render()

    @staticmethod
    def _is_video_request(txt: str) -> bool:
        """Return True if the user is asking for a video or 3D render to be created.

        Handles all the natural-language variations that the old hard-coded
        list missed (produce, render, export, show me a video, etc.), plus
        3D-model phrasing ("generate a 3d model", "render a 3d object") which
        previously matched neither this nor _is_image_request and fell
        through to the raw chat LLM — which has no awareness of Studio/
        Render3DEngine and would hallucinate fake capabilities instead of
        actually rendering anything.
        Only fires on short messages (≤400 chars) so long pasted text is
        never accidentally treated as a video request.
        """
        if len(txt) > 400:
            return False
        first = re.split(r'[.!?\n]', txt.lower())[0]

        # Explicit multi-word phrases
        explicit = [
            "generate a video", "create a video", "make a video",
            "make me a video", "generate a clip", "create a clip", "make a clip",
            "produce a video", "produce me a video", "render a video",
            "render me a video", "export a video", "export me a video",
            "film a video", "shoot a video",
            "i want a video", "i need a video",
            "can you make a video", "can you create a video",
            "can you generate a video", "can you produce a video",
            "can you render a video",
            "make an mp4", "create an mp4", "generate an mp4",
            "make a .mp4", "create a .mp4",
            "make an animation", "create an animation", "generate an animation",
            # 3D-model phrasing — same Studio pipeline handles these
            "generate a 3d model", "create a 3d model", "make a 3d model",
            "render a 3d model", "generate a 3d object", "create a 3d object",
            "make a 3d object", "generate a 3d render", "create a 3d render",
            "make a 3d render", "show me a 3d model", "render me a 3d model",
            "can you generate a 3d model", "can you create a 3d model",
            "can you make a 3d model", "can you render a 3d model",
            "i want a 3d model", "i need a 3d model",
            "generate a 3d", "create a 3d", "make a 3d",
        ]
        if any(p in first for p in explicit):
            return True

        # Pattern: verb + optional filler + "video/clip/mp4/animation"
        video_noun_re  = r'\b(video|clip|mp4|animation|movie|film|reel|footage)\b'
        create_verb_re = r'\b(generate|create|make|produce|render|export|build|shoot|film|record)\b'
        if re.search(create_verb_re, first) and re.search(video_noun_re, first):
            return True

        # Pattern: creation verb + the token "3d" anywhere in the same short
        # clause, e.g. "make a 3d sphere", "render a 3d character dancing".
        # Deliberately not enumerating every 3D noun (cube/sphere/mesh/
        # character/...) — the verb gate already rules out unrelated "3d"
        # mentions (e.g. "I need a 3d printer" has no create-verb match).
        return bool(re.search(create_verb_re, first) and re.search(r'\b3d\b', first))

    # ══════════════════════════════════════════════════════════════
    # STREAMING
    # ══════════════════════════════════════════════════════════════
    # ══════════════════════════════════════════════════════════════════════════
    # ANTI-HALLUCINATION — real model inventory + LLM output guard
    # ══════════════════════════════════════════════════════════════════════════
    def _start_static_render(self, prompt: str):
        """Render a model as a lifelike 360° turntable (any model, rigged or
        not). Used for 'show/render <model>' requests."""
        def _work():
            try:
                import aria_anim, aria_motion
                # Use the all-formats finder, not find_model_for_prompt
                # (which is FBX-only and is reserved for rigged text-to-
                # motion, where a real skeleton is required). A static
                # turntable can render any format, so model resolution
                # here must consider OBJ/GLB/etc. too — otherwise a
                # freshly-generated mesh (e.g. from photo-to-3D) is
                # invisible to this lookup even when its name matches
                # exactly.
                model = aria_anim.find_any_model_for_prompt(prompt)
                fell_back = False
                if model is None:
                    models = aria_anim.list_all_models()
                    model = models[0]["path"] if models else None
                    fell_back = model is not None
                if model is None:
                    self.after(0, lambda: self._chat_write(
                        "No models found in assets\\models. Drop one there "
                        "first (OBJ/FBX/GLB).", "error_msg"))
                    return
                base = os.path.basename(model)
                if fell_back:
                    self.after(0, lambda b=base: self._chat_write(
                        f"⚠️ Couldn't find a model matching that name — "
                        f"rendering {b} instead. Check the spelling, or "
                        f"use the Model Viewer's dropdown to see what's "
                        f"actually in assets\\models.", "warn_msg"))
                self.after(0, lambda: self._chat_write(
                    f"🎥 Rendering a 360° turntable of {base} — dense models "
                    f"take a minute…", "aria_msg"))
                def _cancelled(_p=None):
                    if self._cancel_work:
                        raise InterruptedError("cancelled by user")
                path = aria_motion.render_static_orbit(
                    model, fps=12, seconds=6, size=(960, 540),
                    progress_cb=_cancelled)
                if path:
                    self.after(0, lambda fp=path:
                               self._show_video_result(fp))
                else:
                    self.after(0, lambda: self._chat_write(
                        "Turntable render failed — check the console.",
                        "error_msg"))
            except InterruptedError:
                self.after(0, lambda: self._chat_write(
                    "⏹ Render stopped.", "warn_msg"))
            except Exception as e:
                self.after(0, lambda m=str(e): self._chat_write(
                    f"Render error: {m}", "error_msg"))
        threading.Thread(target=_work, daemon=True).start()

    def _start_text_motion(self, prompt: str):
        """Render text→movement. Rig-aware: rigged models get real motion;
        unrigged models get a static 360° orbit + an honest explanation
        (never a silent stick-figure swap)."""
        def _work():
            try:
                import aria_anim, aria_motion
                if not aria_anim.ufbx_available():
                    msg = ("Text-to-motion needs the ufbx library:\n"
                           "    py -3 -m pip install ufbx")
                    try:
                        import aria_pyenv
                        mismatch = aria_pyenv.mismatch_message("ufbx")
                        if mismatch:
                            msg = mismatch
                    except Exception:
                        pass
                    self.after(0, lambda m=msg: self._chat_write(
                        m, "error_msg"))
                    return
                fbx = aria_anim.find_model_for_prompt(prompt)
                fell_back = False
                if fbx is None:
                    models = aria_anim.list_animated_models()
                    fbx = models[0]["path"] if models else None
                    fell_back = fbx is not None
                if fbx is None:
                    self.after(0, lambda: self._chat_write(
                        "No models found in assets\\models.\n"
                        "Drop a model there (Mixamo gives free rigged "
                        "characters) and ask again.", "error_msg"))
                    return
                base = os.path.basename(fbx)
                if fell_back:
                    self.after(0, lambda b=base: self._chat_write(
                        f"⚠️ Couldn't find a model matching that name — "
                        f"using {b} instead. Check the spelling, or use "
                        f"the Model Viewer's dropdown to see what's "
                        f"actually in assets\\models.", "warn_msg"))
                # Rig-aware routing — inspect for a real skeleton first
                cap = aria_motion.model_capability(fbx, deep=True)
                if cap["level"] == "full" and cap.get("rigged"):
                    self.after(0, lambda: self._chat_write(
                        f"🎬 {base} is rigged ({cap['bones']} bones) — "
                        f"synthesising movement…", "aria_msg"))
                    res = aria_motion.render_text_motion(
                        fbx, prompt, fps=15, size=(960, 540))
                    if res.get("advisory"):
                        self.after(0, lambda a=res["advisory"]:
                                   self._chat_write(f"⚠ {a}", "warn_msg"))
                    path = res.get("path", "")
                    if path:
                        self.after(0, lambda fp=path:
                                   self._show_video_result(fp))
                    elif not res.get("advisory"):
                        self.after(0, lambda: self._chat_write(
                            "Motion render failed — check the console.",
                            "error_msg"))
                else:
                    # UNRIGGED — try a heuristic on-the-fly skeleton first
                    # (real body motion), fall back to a 360° turntable if
                    # that's not possible. Never a silent stick-figure swap.
                    self.after(0, lambda: self._chat_write(
                        f"ℹ {base} has no embedded skeleton — building a "
                        f"quick heuristic one to animate it…", "aria_msg"))
                    res = aria_motion.render_model_request(
                        fbx, prompt, fps=12, seconds=6, size=(960, 540))
                    self.after(0, lambda m=res["message"]:
                               self._chat_write(m, "aria_msg"))
                    if res.get("path"):
                        self.after(0, lambda fp=res["path"]:
                                   self._show_video_result(fp))
            except Exception as e:
                self.after(0, lambda m=str(e): self._chat_write(
                    f"Motion engine error: {m}", "error_msg"))
        threading.Thread(target=_work, daemon=True).start()

    def _run_pc_control_task(self, task: str):
        """Run a real, local agentic control loop (screenshot → local
        vision model → local planner model → pyautogui action) to carry
        out `task`. Reports every single step into chat as it happens, and
        honours a "stop" typed mid-run (checked via self._pc_control). This
        is the real-capability counterpart to ARIA's existing 'review
        <model>' / 'render <model>' intercepts — show it happening, don't
        just claim it."""
        try:
            import aria_pc_control
        except Exception as e:
            self._chat_write(f"PC control module failed to load: {e}", "error_msg")
            return

        if self._pc_control is None:
            vision = getattr(self, "vision", None) or getattr(self, "vision_engine", None)
            self._pc_control = aria_pc_control.PCControl(vision_engine=vision)

        ok, msg = self._pc_control.available()
        if not ok:
            self._chat_write(f"Can't start — {msg}", "error_msg")
            return

        # This method is only reached from the explicit "yes" consent branch
        # in the chat handler, so that yes IS the user's consent for THIS
        # task. Enable for the task, and switch off again in _work()'s
        # finally block so every new task needs a fresh "yes".
        self._pc_control.enabled = True
        self._pc_control_running = True
        self._chat_write(
            f"Starting — task: \"{task}\". I'll post each step here as it "
            f"happens. Say \"stop\" anytime.", "thinking")

        def _on_step(entry):
            step = entry.get("step")
            action = entry.get("action")
            result = entry.get("result", "")
            line = f"  step {step}: {action} — {result}"
            self.after(0, lambda l=line: self._chat_write(l, "aria_msg"))

        def _work():
            try:
                summary = self._pc_control.run_task(task, max_steps=12,
                                                     on_step=_on_step)
            except Exception as e:
                summary = {"status": "error", "message": str(e)}
            finally:
                self._pc_control_running = False
                self._pc_control.enabled = False   # consent was per-task
            status = summary.get("status")
            message = summary.get("message", "")
            icon = {"done": "✅", "stopped": "🛑", "blocked": "⚠️",
                    "refused": "⛔", "max_steps": "⏱️",
                    "error": "❌"}.get(status, "•")
            self.after(0, lambda: self._chat_write(
                f"{icon}  {status}: {message}", "aria_msg"))

        threading.Thread(target=_work, daemon=True).start()

    def _review_model(self, prompt: str):
        """'review <model>' — give a REAL technical readout (vertices,
        bones, clips, meshes, rig status) pulled from the actual file, then
        render proof of what ARIA can do with it and display it in the
        Studio tab — never just describe capability, show it."""
        def _work():
            try:
                import aria_anim, aria_motion
                # Resolve the model: fuzzy-match the prompt against every
                # model file we know about, anywhere under assets/models
                # (any subfolder depth, any supported format) — not just
                # top-level FBX. find_any_model_for_prompt/list_all_models
                # both walk the full tree, so a model dropped in its own
                # subfolder (e.g. 'Maya/maya.fbx') is found correctly.
                target = aria_anim.find_any_model_for_prompt(prompt)
                fell_back = False
                if target is None:
                    models = aria_anim.list_all_models()
                    target = models[0]["path"] if models else None
                    fell_back = target is not None
                if target is None:
                    self.after(0, lambda: self._chat_write(
                        "No models found in assets\\models to review. "
                        "Upload an FBX/OBJ/GLB and ask again.", "error_msg"))
                    return
                if fell_back:
                    fb_name = os.path.basename(target)
                    self.after(0, lambda: self._chat_write(
                        f"⚠️ Couldn't find a model matching that name — "
                        f"reviewing {fb_name} instead (the only/first model "
                        f"available). Check the spelling, or use the Model "
                        f"Viewer's dropdown to see what's actually in "
                        f"assets\\models.", "aria_msg"))

                base = os.path.basename(target)
                self.after(0, lambda: self._chat_write(
                    f"  Inspecting {base}...", "thinking"))
                cap = aria_motion.model_capability(target, deep=True)

                # Remove the "thinking…" line before posting the real readout
                def _clear_thinking():
                    self.chat.configure(state=tk.NORMAL)
                    self.chat.delete("end-2l", "end-1c")
                    self.chat.configure(state=tk.DISABLED)
                self.after(0, _clear_thinking)

                rig_line = (f"RIGGED — {cap['bones']} bones, {cap['clips']} "
                            f"clip(s)" if cap.get("rigged")
                            else "no skeleton (static mesh)")
                readout = (
                    f"📋 Technical readout for {base}:\n"
                    f"  Format: {cap['ext']}\n"
                    f"  Vertices: {cap.get('vertices', 0):,}\n"
                    f"  Meshes: {cap.get('meshes', 0)}\n"
                    f"  Rig status: {rig_line}\n"
                    f"  Render level: {cap['level']}\n"
                    f"  Note: {cap['note']}")
                self.after(0, lambda r=readout: self._chat_write(r, "aria_msg"))

                # Proof, not just description — render whatever this model
                # actually supports (motion if rigged, orbit if static, a
                # real .blend auto-export attempt if .blend) and surface it
                # in the Studio tab so capability is visible, not claimed.
                self.after(0, lambda: self._chat_write(
                    "  Rendering proof now — this'll appear in the Studio "
                    "tab when it's done...", "thinking"))
                res = aria_motion.render_model_request(
                    target, prompt, fps=12, seconds=6, size=(960, 540))

                def _clear_thinking2():
                    self.chat.configure(state=tk.NORMAL)
                    self.chat.delete("end-2l", "end-1c")
                    self.chat.configure(state=tk.DISABLED)
                self.after(0, _clear_thinking2)

                if res.get("message"):
                    self.after(0, lambda m=res["message"]:
                               self._chat_write(m, "aria_msg"))
                if res.get("path"):
                    self.after(0, lambda fp=res["path"]:
                               self._show_video_result(fp))
                    # Switch to Studio and refresh so the render is visible
                    # there immediately, proving capability — not just chat.
                    def _to_studio():
                        self._open_right_panel("Studio")
                        self._studio_refresh()
                    self.after(200, _to_studio)
            except Exception as e:
                self.after(0, lambda m=str(e): self._chat_write(
                    f"Review failed: {m}", "error_msg"))
        threading.Thread(target=_work, daemon=True).start()

    def _handle_model_archive(self, path: str, filename: str):
        """REAL zip handling: extract, find 3D assets, install to
        assets\\models, report true contents + capability per format.
        Replaces the LLM hallucinating zip contents."""
        import zipfile
        models_dir = os.path.join(MODULES_DIR, "assets", "models")
        os.makedirs(models_dir, exist_ok=True)
        try:
            import aria_motion
            cap = aria_motion.model_capability
        except ImportError:
            cap = lambda p: {"level": "?", "note": ""}
        MODEL_EXTS = (".fbx", ".glb", ".gltf", ".obj", ".ply", ".stl",
                       ".dae", ".blend", ".c4d", ".max", ".ma", ".mb")
        TEX_EXTS   = (".jpg", ".jpeg", ".png", ".tga", ".bmp")
        report, installed = [], []
        try:
            with zipfile.ZipFile(path) as zf:
                names = zf.namelist()
                report.append(f"📦 {filename} — {len(names)} entries:")
                for n in names:
                    ext = os.path.splitext(n)[1].lower()
                    base = os.path.basename(n)
                    if not base:
                        continue
                    if ext in MODEL_EXTS:
                        info = cap(n)
                        report.append(f"  • {base}  [{info['level']}] "
                                       f"{info['note'][:70]}")
                        if info["level"] in ("full", "static"):
                            dst = os.path.join(models_dir, base)
                            with zf.open(n) as src, open(dst, "wb") as out:
                                out.write(src.read())
                            installed.append(base)
                    elif ext in TEX_EXTS and any(
                            k in base.lower() for k in
                            ("dif", "diffuse", "albedo", "basecolor",
                             "norm", "gloss", "spec", "col")):
                        tex_dir = os.path.join(models_dir, "tex")
                        os.makedirs(tex_dir, exist_ok=True)
                        dst = os.path.join(tex_dir, base)
                        with zf.open(n) as src, open(dst, "wb") as out:
                            out.write(src.read())
                        report.append(f"  • {base}  [texture → installed]")
                    elif ext in (".txt", ".pdf", ".md"):
                        report.append(f"  • {base}  [doc]")
        except zipfile.BadZipFile:
            self._chat_write(f"{filename} is not a valid ZIP.", "error_msg")
            return
        except Exception as e:
            self._chat_write(f"ZIP read error: {e}", "error_msg")
            return
        if installed:
            report.append("")
            report.append(f"✅ Installed to assets\\models: "
                           f"{', '.join(installed)}")
            report.append("Ready — try: \"make "
                           f"{os.path.splitext(installed[0])[0].split('_')[0]}"
                           " wave\" or open the Model Viewer.")
        else:
            report.append("")
            report.append("No directly-usable model installed — see format "
                           "notes above for the fix.")
        self._chat_write("ARIA", "aria_name")
        self._chat_write("\n".join(report), "aria_msg")

    def _real_storage_status(self):
        """Report ARIA's REAL log/storage format and paths — never invented."""
        lines = ["💾 How I actually store logs and history "
                 "(read from the real paths, not guessed):"]
        try:
            day = self.session_start.strftime('%Y%m%d')
        except Exception:
            day = datetime.datetime.now().strftime('%Y%m%d')
        log_path = os.path.join(LOGS_DIR, f"aria_{day}.log")
        lines.append(f"  • Plain-text log (UTF-8): {log_path}")
        try:
            sess = getattr(self, "session_file", None)
            if sess:
                lines.append(f"  • Session JSON: {sess}")
            else:
                lines.append(f"  • Session JSON: {os.path.join(LOGS_DIR, 'session_*.json')}")
        except Exception:
            pass
        # History store (SQLite/FTS5 if aria_store present)
        try:
            import aria_store  # noqa
            lines.append("  • Searchable history: SQLite + FTS5 "
                         "(aria_store.py)")
        except Exception:
            pass
        lines.append("")
        lines.append("Format is plain UTF-8 text and JSON — NOT Markdown. "
                     "If a log ever shows as garbled CJK characters, that's a "
                     "UTF-16 encoding mismatch from the launcher, and I now "
                     "auto-convert it to UTF-8 on the next write.")
        self._chat_write("\n".join(lines), "aria_msg")

    def _real_audio_status(self):
        """REAL microphone status from PyAudio — never invented."""
        lines = ["🎙 Audio input status (read from the system, not guessed):"]
        try:
            import pyaudio
            pa = pyaudio.PyAudio()
            try:
                n = pa.get_device_count()
                default_in = None
                try:
                    default_in = pa.get_default_input_device_info()
                except Exception:
                    pass
                ins = []
                for i in range(n):
                    d = pa.get_device_info_by_index(i)
                    if d.get("maxInputChannels", 0) > 0:
                        mark = " ← DEFAULT" if (default_in and
                                d["index"] == default_in["index"]) else ""
                        ins.append(f"  • [{d['index']}] {d['name']}"
                                    f"  ({int(d['defaultSampleRate'])} Hz)"
                                    f"{mark}")
                if ins:
                    lines.append(f"{len(ins)} input device(s):")
                    lines += ins
                else:
                    lines.append("No input devices found by PyAudio.")
            finally:
                pa.terminate()
        except ImportError:
            lines.append(f"PyAudio is NOT importable on this Python "
                          f"({sys.version.split()[0]}).")
            if sys.version_info >= (3, 12):
                lines.append("Cause: ARIA is running on Python "
                              f"{sys.version_info.major}."
                              f"{sys.version_info.minor} — PyAudio needs "
                              "3.11. Launch with ARIA_Launch.vbs or "
                              "`py -3 aria_desktop_v7_complete.py`.")
        except Exception as e:
            lines.append(f"PyAudio error: {e}")
        self._chat_write("\n".join(lines), "aria_msg")

    def _real_model_inventory(self):
        """Report ONLY models that genuinely exist on disk, and offer a real
        download of the known CC0 set. Never invents names or capabilities."""
        models_dir = os.path.join(MODULES_DIR, "assets", "models")
        found = []
        if os.path.isdir(models_dir):
            for fn in sorted(os.listdir(models_dir)):
                if fn.lower().endswith((".glb", ".gltf", ".obj", ".fbx", ".ply")):
                    fp = os.path.join(models_dir, fn)
                    try:
                        sz = os.path.getsize(fp) / (1024 * 1024)
                        found.append((fn, sz))
                    except OSError:
                        pass
        lines = []
        if found:
            lines.append(f"Real 3D models on disk ({models_dir}):\n")
            for fn, sz in found:
                lines.append(f"  • {fn}  ({sz:.1f} MB)")
            lines.append("")
            lines.append("To render one: ask for a video using its subject "
                         "(e.g. \"generate a video of a dancing human\" uses "
                         "CesiumMan automatically).")
        else:
            lines.append(f"No 3D model files exist on disk yet "
                         f"(checked {models_dir}).")
        lines.append("")
        lines.append("Downloadable CC0 models I can actually fetch right now:")
        lines.append("  • CesiumMan.glb — rigged human figure (Khronos)")
        lines.append("  • BrainStem.glb — animated robot (Khronos)")
        lines.append("  • Fox.glb — animated fox (Khronos)")
        lines.append("")
        lines.append("With a Sketchfab API key stored in the Vault as "
                     "'sketchfab_api_key', I can also search Sketchfab's CC0 "
                     "library for real downloadable models.")
        lines.append("")
        lines.append("Note: there is no \"Models tab\", \"Model View\" or "
                     "\"Properties\" panel — any past message claiming those "
                     "was my language model fabricating. The list above is "
                     "the verified truth from the filesystem.")
        self._chat_write("\n".join(lines), "aria_msg")

    # ── LLM output fabrication guard ──────────────────────────────────────────
    _FABRICATION_PATTERNS = [
        # Claims of completed actions the LLM cannot perform
        r"models?\s+loaded",
        r"i'?ve\s+(found|downloaded|loaded|installed)\s+.{0,30}models?",
        r"new\s+models?\s+found",
        r"loading\s+.{0,30}\s+into\s+the",
        # References to UI that does not exist
        r"projects?\W{0,4}>\W{0,4}models?\W{0,4}tab",
        r"load\s+.{0,40}models?\s+into\s+the",
        r"model\s+view.{0,12}tab",
        r"properties.{0,8}tab.{0,40}(texture|materials?|animations?)",
        r"rotate,?\s+zoom,?\s+and\s+pan",
        # Fabricated third-party model attributions
        r"\(by\s+(zbrush|character\s+creator|body\s+labs|daz|turbosquid)\)",
        r"(real\s+human\s+female|female\s+body\s+scan|3d\s+female\s+avatar)\"?\s*\(by",
        # Claims of searching that never happened
        r"(re-?search(ing)?|search(ing)?)\s+for\s+the\s+perfect\s+model",
        r"please\s+wait\s+while\s+i\s+(search|download|load|render)",
        # False claims of self-integration — ARIA can only deliver files
        r"(i'?ve|i\s+have)\s+(integrated|installed|activated|deployed)\s+.{0,40}(code|module|capability|feature)",
        r"(module|capability|feature)\s+is\s+now\s+(live|active|integrated|running)",
        r"successfully\s+(integrated|installed)\s+into\s+my",
        # Audio fabrications (from 2026-06-12 session log)
        r"yes,?\s+i\s+can\s+hear\s+you",
        r"your\s+microphone\s+is\s+(enabled|working|connected)",
        r"(recording|playback)\s+complete",
        r"i\s+(can\s+see|found|have\s+access\s+to)\s+the\s+(windows\s+)?"
        r"(default\s+)?(audio|microphone|sound)\s+settings",
        r"(microphone|headset)\s+is\s+(indeed\s+)?(connected|configured)\s+"
        r"(and|as)",
        r"i('|\u2019)?(m|ll)\s+(now\s+)?attempt(ing)?\s+to\s+(record|"
        r"capture)\s+(a\s+short\s+)?audio",
        # Self-code-review / self-modification fabrications
        r"upon\s+reviewing\s+my\s+(own\s+)?code",
        r"i('|\u2019)?ll\s+(now\s+)?(update|make\s+the\s+necessary\s+"
        r"adjustments\s+to)\s+(the\s+|my\s+)?code",
        r"i\s+noticed\s+that\s+the\s+`?\w+`?\s+(module|function)\s+"
        r".{0,40}(wasn't|was\s+not|isn't)\s+(properly\s+)?(configured|"
        r"enabled)",
        # Found live on 24/07/2026: a real conversation where the model was
        # asked "can I paste screenshots?" and "are you capable of adding
        # new skills?" \u2014 plain capability questions with no file content in
        # context. It answered by narrating a live self-inspection it has
        # no tool to perform ("Reading my own code: I'm checking the
        # current implementation..."), then two turns later flatly
        # contradicted itself ("I have full access to my codebase" vs "I
        # don't have the capability to directly modify my own code"), and
        # invented an "internal database" of skills that doesn't exist
        # anywhere in this app. The patterns above didn't catch any of this
        # \u2014 different phrasing, same underlying fabrication. Broadened here
        # with the actual wording observed rather than guessed variants.
        r"reading\s+my\s+(own\s+)?code",
        r"checking\s+(the\s+)?(current\s+)?implementation\s+and\s+configuration",
        r"i('|\u2019)?m\s+checking\s+my\s+(own\s+)?code",
        r"i\s+have\s+full\s+access\s+to\s+my\s+(own\s+)?code\s*base",
        r"update\s+my\s+internal\s+database",
        r"my\s+internal\s+database",
        r"i\s+can\s+modify\s+my\s+(own\s+)?code\s+by\s+creating\s+a\s+new\s+entry",
        # Environment/dependency version fabrications (found live 24/07/2026:
        # asked to check real installed pip versions after a numpy upgrade,
        # the model invented six specific wrong version numbers and proposed
        # a fix based on them — same failure mode, new domain: no live tool
        # to query pip/filesystem, so it confabulated plausible numbers
        # instead of admitting it couldn't check).
        r"installed\s+version\s+is\s+\d",
        r"(installed|current)\s+version\s+of\s+[\w-]+\s+is\s+\d",
        r"upgraded\s+to\s+\d+\.\d+(\.\d+)?\s*\(from",
        r"pinned\s+version\s+in\s+requirements\.txt\s+is\s+\d",
        r"according\s+to\s+the\s+documentation\s+and\s+online\s+forums",
        r"has\s+a\s+known\s+compatibility\s+issue\s+with\s+\w+\s+versions\s+above",
        # Zip/file-content fabrications
        r"zip\s+archive\s+containing\s+various\s+files",
        r"here('|\u2019)?s\s+a\s+breakdown\s+of\s+the\s+contents",
        # The forbidden stub + all partial-file placeholder markers
        r"rest\s+of\s+the\s+code\s+remains\s+the\s+same",
        r"#\s*\.\.\.\s*(existing|rest|previous|remaining|other)\s+(code|method|function|class|logic)",
        r"#\s*\.\.\.\s*rest\s+of\s+\w+\s*\.\.\.",
        r"#\s*(existing|previous|remaining)\s+code\s+(here|unchanged|stays)",
        r"#\s*\.\.\.\s*(and\s+so\s+on|etc\.?|continues?)\s*\.\.\.",
        r"<\s*rest\s+of\s+(the\s+)?(file|code|method|class)\s*>",
        r"\(\s*(keep|leave)\s+(the\s+)?(rest|remainder|existing)\b",
        r"#\s*unchanged\b.*\bbelow",
        r"#\s*insert\s+(the\s+)?(rest|remaining|original)\b",
        # Date/time fabrications (LLM inventing dates — real clock is used)
        r"i('|\u2019)?ve\s+accessed\s+my\s+(internal\s+)?calendar",
        r"today('|\u2019)?s?\s+date\s+is\s+(indeed\s+)?\w+\s+\d{1,2}(st|nd|rd|th)",
        r"my\s+internal\s+(calendar|clock)\s+(shows|says|reads)",
        # Log-format fabrications (logs are UTF-8 text/JSON, not Markdown)
        r"storing\s+logs?\s+in\s+.{0,40}markdown",
        r"logs?\s+(are|using)\s+.{0,15}markdown\s+\(?\.?md",
        r"each\s+log\s+entry\s+is\s+a\s+.{0,20}markdown\s+file",
        # RAR/archive content fabrications (LLM guessing inside archives)
        r"rar\s+archive\s+containing\s+at\s+least",
        r"(likely|probably)\s+to\s+be\s+around\s+\d+-\d+\s*mb",
        r"contains?\s+(at\s+least\s+)?one\s+\.?fbx",
        # Fake Blender/render-tier procedure fabrications
        r"open\s+blender\s+cli",
        r"add\s+an?\s+armature\s+modifier",
        r"rendering\s+tier:\s*tier\s*\d",
        r"render\s+engine:\s*(software\s+)?(rasterizer|raster)",
        r"import\s+the\s+'?[\w\s.]+\.fbx'?\s+(file\s+)?into",
    ]
    _FABRICATION_RE = None   # compiled lazily

    # ── STUB / TRUNCATED CODE GUARD (added 23/07/2026) ────────────────────
    # Found live: a 583-line uploaded file (video_grabber.py) came back from
    # the model as a 16-line reply containing "# ... (rest of the code
    # remains unchanged)" — and the app saved it and printed a normal
    # "Code written — file(s) saved" success badge anyway. This happened
    # TWICE even after the user said "the other file has 583 lines of code
    # you are giving me 10 at best" directly to the model. The system
    # prompt already told the model never to do this (see CRITICAL CODE
    # RULE above) — prompting alone isn't enough on a small local model
    # under pressure; this needs to be caught in code, the same way
    # _check_fabrication catches hallucinated action claims below.
    # Found live on 24/07/2026: after the file-content-injection fix, Aria
    # started producing genuinely grounded, real edits (real variable names,
    # real widget structure) but still shortened UNCHANGED sections with
    # "# ... (rest of the class remains the same)" / "# ... (rest of the
    # method remains the same)" — same lazy-diff habit, different noun.
    # "\s+of\s+the\s+code" was too narrow to catch it; broadened to any
    # noun (class/method/function/file/code/loop/block/etc). The line-count
    # fallback below caught this specific case anyway (defense in depth),
    # but closing the regex gap catches it faster, before a full generation
    # even finishes being worth comparing.
    _STUB_CODE_PATTERNS = [
        r"#\s*\.{2,}\s*\(?\s*rest\s+of\s+the\s+\w+",
        r"#\s*\(?rest\s+of\s+the\s+\w+\s+(remains|is|stays)\s+(the\s+same|unchanged)",
        r"#\s*rest\s+(remains|stays)\s+unchanged",
        r"#\s*existing\s+\w+\s+(here|remains|unchanged|goes\s+here)",
        r"#\s*\.{2,}\s*\(?\s*existing\s+\w+",
        r"#\s*unchanged\s+\w+\s+(here|below|above)",
        r"#\s*todo:?\s*(add|paste|include)\s+(the\s+)?rest",
        r"//\s*\.{2,}\s*\(?\s*rest\s+of\s+the\s+\w+",
        r"//\s*existing\s+\w+\s+(here|remains|unchanged)",
        r"<!--\s*rest\s+of\s+.{0,20}unchanged",
        r"^\s*\.\.\.\s*$",   # a bare "..." on its own line
    ]
    _STUB_CODE_RE = None

    def _check_stub_code(self, code: str) -> str | None:
        """Return a reason string if `code` looks like a truncated/placeholder
        stub rather than a genuinely complete file, else None. Two checks:
        (1) a literal placeholder comment standing in for real code, or
        (2) a suspicious line-count drop versus the last known reference
            file (an upload or a previously-accepted complete save) — this
            catches truncation even with no literal placeholder comment.
        Deliberately conservative (30-line floor, 60% threshold) to avoid
        flagging genuinely short new files.
        """
        for pat in self._STUB_CODE_PATTERNS:
            try:
                m = re.search(pat, code, re.IGNORECASE | re.MULTILINE)
            except re.error:
                continue
            if m:
                return f'placeholder comment (\"{m.group(0).strip()[:50]}\")'

        ref = getattr(self, "_last_known_file", None)
        if ref and ref.get("lines", 0) >= 30:
            new_lines = len(code.splitlines())
            if new_lines < ref["lines"] * 0.6:
                return (f'only {new_lines} lines vs {ref["lines"]} lines in '
                        f'the reference file ({ref["filename"]})')
        return None

    # ── CODE EXECUTION GATE (added 07/08/2026) ─────────────────────────────
    # Measured on the Multi-Seller Hub audit test (07/08/2026): ARIA produced
    # a 112-line AST auditor that imported cleanly, passed `--help` with exit
    # code 0, and then died on the first real file with
    #     TypeError: object of type 'Name' has no len()
    # from `if len(node.type) == 0:` (ast.ExceptHandler.type is a node or
    # None, never a list). The system prompt already tells her to "test it
    # mentally end to end". Mental testing demonstrably does not catch this
    # class of bug. So we actually RUN the file before calling it finished.
    #
    # Three escalating checks, each cheap, none of them executing anything
    # the file does not do at import/--help time:
    #   1. compile()      — syntax
    #   2. import in a subprocess — top-level NameErrors, bad imports
    #   3. `--help`       — only if the source mentions argparse
    # A failure blocks the "file saved" badge and hands the real traceback
    # back to ARIA so the next turn is a repair, not a repeat.
    _EXEC_GATE_TIMEOUT = 25

    @staticmethod
    def _spec_flags(request: str) -> list[tuple[str, str | None]]:
        """Pull the literal CLI invocations {USER_NAME} asked for out of his
        own request: `--fail-on A,B` -> ("--fail-on", "A,B").

        Added 07/08/2026 after the contract check. ARIA was told
        "--fail-on A,B (exit 1 if those classes have hits)" and implemented
        `choices=['A','B','AB']`, so the exact invocation in the spec died
        with "invalid choice: 'A,B'" (exit 2). The execution gate passed it
        because the flag existed and --help was fine. The letter of a
        requirement is not the shape of it, so check the letter.
        """
        out, seen = [], set()
        # Commas stay INSIDE the value ("A,B" is one value, and stripping it
        # to "A" was how the first version of this check let the contract
        # violation through — it probed a weaker invocation than the spec).
        for m in re.finditer(r"(--[a-zA-Z][\w-]*)(?:[ \t]+([^\s`'\"()\[\];]+))?",
                             request or ""):
            flag = m.group(1)
            val = (m.group(2) or "").strip(".,;:") or None
            # Only treat the next token as a VALUE if it looks like one.
            # Prose following a flag ("--quiet Do not print the table") must
            # not be probed, or the gate invents failures that are not there.
            if val and not (
                    len(val) == 1                       # A, B, N, 5
                    or val.isupper()                    # PATH, OUT
                    or any(c in val for c in ".,/=:\\")  # OUT.json, A,B, k=v
                    or any(c.isdigit() for c in val)):
                val = None
            if flag in seen:
                continue
            seen.add(flag)
            out.append((flag, val))
        return out[:8]

    def _smoke_test_python(self, code: str, request: str = "") -> str | None:
        """Return a failure description (with traceback) or None if it runs."""
        try:
            compile(code, "<aria_generated>", "exec")
        except SyntaxError as e:
            return (f"SyntaxError at line {e.lineno}: {e.msg}\n"
                    f"    {(e.text or '').strip()}")
        except Exception as e:                       # pragma: no cover
            return f"{type(e).__name__}: {e}"

        # A GUI file may open a window (and block) at module scope, and a
        # headless box has no display at all — importing those proves nothing
        # and would time out. Syntax is as far as we can honestly go there.
        if re.search(r"^\s*(import|from)\s+(tkinter|customtkinter|PyQt5|PyQt6"
                     r"|PySide[26]|wx|kivy)\b", code, re.M):
            return None

        import tempfile, subprocess as _sp
        d = tempfile.mkdtemp(prefix="aria_smoke_")
        p = os.path.join(d, "aria_candidate.py")
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(code)
            # (2) import-only: __name__ != "__main__" so main() will not fire
            r = _sp.run([_sys.executable, "-c",
                         "import importlib.util,sys;"
                         f"s=importlib.util.spec_from_file_location('m',r'{p}');"
                         "m=importlib.util.module_from_spec(s);"
                         "s.loader.exec_module(m)"],
                        capture_output=True, text=True, cwd=d,
                        timeout=self._EXEC_GATE_TIMEOUT)
            if r.returncode != 0:
                tb = (r.stderr or "").strip().splitlines()
                # third-party import misses are the user's environment, not
                # a defect in the generated file — report but do not block.
                if any("ModuleNotFoundError" in l for l in tb):
                    return None
                return "import failed:\n" + "\n".join(tb[-12:])
            # (3) --help, only when the file claims a CLI
            if "argparse" in code:
                r = _sp.run([_sys.executable, p, "--help"],
                            capture_output=True, text=True, cwd=d,
                            timeout=self._EXEC_GATE_TIMEOUT)
                if r.returncode != 0:
                    return ("`--help` exited " + str(r.returncode) + ":\n"
                            + (r.stderr or r.stdout or "")[-1200:])
                # (4) FIRST-CONTACT RUN. --help proves the parser builds; it
                # proves nothing about the work. Measured 07/08/2026: ARIA's
                # hub_audit.py passed --help with rc=0 and then died with
                # "TypeError: object of type 'Name' has no len()" on the
                # first file it read. So if the CLI takes a positional that
                # looks like a path, point it at a small synthetic folder and
                # see whether it survives contact with real input.
                #
                # Rule: an unhandled TRACEBACK is always a failure. A non-zero
                # exit code on its own is NOT — a linter/auditor exiting 1
                # because it found something is behaving correctly.
                # argparse WRAPS the usage line when it is long, so the
                # positional is often on line 2 or 3 — take the whole usage
                # block (up to the first blank line), not just line one.
                _hl = (r.stdout or "").splitlines()
                usage = ""
                for _l in _hl:
                    if not _l.strip() and usage:
                        break
                    usage += _l + " "
                if re.search(r"\b(PATH|DIR|DIRECTORY|FOLDER|SRC|INPUT|FILE|"
                             r"path|dir|directory|folder|src|input|file)\b",
                             usage):
                    sample = os.path.join(d, "sample")
                    os.makedirs(sample, exist_ok=True)
                    # deliberately exercises the constructs an auditor meets:
                    # bare except, a decorated func, a with-block, a f-string
                    with open(os.path.join(sample, "a.py"), "w",
                              encoding="utf-8") as f:
                        f.write("import os\n"
                                "def go(u):\n"
                                "    try:\n"
                                "        with open(u) as fh:\n"
                                "            return f'{fh.read()}'\n"
                                "    except ValueError:\n"
                                "        pass\n"
                                "    except:\n"
                                "        pass\n")
                    for nm, txt in (("b.txt", "hello\n"),
                                    ("c.json", '{"k": 1}\n'),
                                    ("d.csv", "a,b\n1,2\n")):
                        with open(os.path.join(sample, nm), "w",
                                  encoding="utf-8") as f:
                            f.write(txt)
                    r = _sp.run([_sys.executable, p, sample],
                                capture_output=True, text=True, cwd=d,
                                timeout=self._EXEC_GATE_TIMEOUT)
                    err = (r.stderr or "")
                    if "Traceback (most recent call last)" in err:
                        tail = err.strip().splitlines()[-10:]
                        return ("ran clean on --help but CRASHED on real "
                                "input (a folder with 4 ordinary files):\n"
                                + "\n".join(tail))
                    # (5) CONTRACT PROBE — run the exact flag/value pairs the
                    # request spelled out. argparse rejecting the invocation
                    # {USER_NAME} literally asked for is a spec failure, not a
                    # user error, however clean --help looks.
                    for flag, val in self._spec_flags(request):
                        # A spec writes BOTH literal values ("--fail-on A,B")
                        # and metavariable placeholders ("--max N", where N
                        # stands for a number). Probing a placeholder as if
                        # it were a value invents failures: `--max N` dies
                        # with "invalid int value: 'N'" on a perfectly
                        # correct program. Caught doing exactly that on
                        # 07/08/2026. So a placeholder only proves the flag
                        # EXISTS; a literal value is checked properly.
                        placeholder = bool(val) and val.isupper() \
                            and "," not in val \
                            and not any(c.isdigit() for c in val)
                        argv = [flag] + ([] if (not val or placeholder) else [val])
                        bad = (r"unrecognized argument" if (not val or placeholder)
                               else r"invalid choice|unrecognized argument|"
                                    r"invalid .* value|not allowed with")
                        try:
                            rp = _sp.run([_sys.executable, p, sample] + argv,
                                         capture_output=True, text=True, cwd=d,
                                         timeout=self._EXEC_GATE_TIMEOUT)
                        except _sp.TimeoutExpired:
                            continue
                        e2 = (rp.stderr or "")
                        if rp.returncode == 2 and re.search(bad, e2):
                            return ("the CLI does not accept the invocation "
                                    "the request specified.\n"
                                    f"  asked for : {' '.join(argv)}\n"
                                    f"  got       : "
                                    + e2.strip().splitlines()[-1][:200] +
                                    "\nImplement the flag exactly as "
                                    "specified, values included.")
        except _sp.TimeoutExpired:
            return (f"hung for more than {self._EXEC_GATE_TIMEOUT}s on import "
                    f"or --help (blocking work at module scope?)")
        except Exception as e:
            print(f"[ARIA] smoke-test harness error: {e}")
            return None                              # never block on our bug
        finally:
            try:
                import shutil as _sh; _sh.rmtree(d, ignore_errors=True)
            except Exception:
                pass
        return None

    # ── AUTONOMOUS SELF-REPAIR (added 07/08/2026) ──────────────────────────
    # "aria should be self sufficient to carry out all coding tasks and
    #  identify and rectify her own faults" — {USER_NAME}, 07/08/2026.
    # Before this, a gate failure stopped at an error message and waited for
    # the user to say "fix it". Now the failure IS the next prompt: ARIA is
    # re-asked with the real traceback, silently, up to _AUTO_REPAIR_MAX
    # times, and the user only sees either the repaired file or an honest
    # "tried N times, still broken, here is why".
    _AUTO_REPAIR_MAX = 2

    def _auto_repair_code(self, code: str, broke: str, request: str):
        """Ask the code model to fix its own gate failure. Blocking call on
        the caller's (background) thread. Returns (fixed_code, attempts_used,
        last_error). fixed_code is None if every attempt still fails."""
        try:
            model = self._pinned_model or self.model_router.for_code()
        except Exception:
            model = MODEL
        # Work on a COPY of history: the intermediate broken attempts would
        # otherwise pollute the real conversation with near-duplicate files.
        msgs = [{"role": "system",
                 "content": self._make_system_prompt()}] + [
                {"role": m["role"], "content": m["content"]}
                for m in self.history[-8:]]
        msgs.append({"role": "assistant", "content":
                     "```python\n" + code + "\n```"})
        last_err = broke
        for attempt in range(1, self._AUTO_REPAIR_MAX + 1):
            self._chat_write(
                f"🔧 Self-repair {attempt}/{self._AUTO_REPAIR_MAX} — running "
                f"my own fix against the failure…", "code_notice")
            msgs.append({"role": "user", "content":
                "Your file was RUN and it failed. Real output:\n\n" + last_err +
                "\n\nThat is not a hypothesis. Find the ACTUAL cause and "
                "return the ENTIRE corrected file in one ```python block. "
                "No apology, no diff, no commentary before the code."})
            try:
                import requests as _rq
                r = _rq.post(f"{qwen_HOST}/api/chat", timeout=1800, json={
                    "model": model, "stream": False,
                    "options": {"num_ctx": 16384, "temperature": 0.15},
                    "messages": msgs})
                r.raise_for_status()
                reply = r.json()["message"]["content"]
            except Exception as e:
                return None, attempt, f"repair call failed: {e}"
            blocks = re.findall(r"```(?:\w+)?\n?([\s\S]*?)```", reply)
            blocks = [b.strip() for b in blocks if b.strip()]
            if not blocks:
                last_err = ("your reply contained no code block at all — "
                            "return the entire corrected file")
                msgs.append({"role": "assistant", "content": reply})
                continue
            candidate = max(blocks, key=len)
            msgs.append({"role": "assistant",
                         "content": "```python\n" + candidate + "\n```"})
            still = self._smoke_test_python(candidate, request)
            if still is None:
                return candidate, attempt, None
            last_err = still
        return None, self._AUTO_REPAIR_MAX, last_err

    # ── LARGE-FILE SURGICAL EDIT (added 24/07/2026) ────────────────────────
    # Same block format aria_agent.py already uses successfully for its own
    # self-edits: <<<<<<< SEARCH / exact existing lines / ======= /
    # replacement lines / >>>>>>> REPLACE. Applied in Python against the
    # real file content — the model never has to regenerate anything it
    # isn't actually changing, which is what makes large-file edits
    # possible at all (see LARGE_FILE_LINE_THRESHOLD above).
    _SEARCH_REPLACE_RE = re.compile(
        r"<<<<<<< SEARCH\n(.*?)\n=======\n(.*?)>>>>>>> REPLACE", re.DOTALL)

    def _apply_search_replace_edit(self, reply: str):
        """If `reply` contains SEARCH/REPLACE block(s) and there's a known
        reference file, apply them (fully handling chat output either way)
        and return True. Returns None only when there's nothing to apply
        here at all (no blocks, or no reference file) — the caller should
        fall through to the normal full-file path in that case only."""
        blocks = self._SEARCH_REPLACE_RE.findall(reply)
        ref = getattr(self, "_last_known_file", None)
        # Found live on 24/07/2026 testing video_grabber.py: the model
        # (routed to the wrong model at the time — since fixed) emitted
        # "<<<<<<< SEARCH ... >>>>>>> REPLACE" with NO "=======" divider,
        # putting the actual replacement in separate prose/fenced-code
        # instead. The strict regex correctly found zero valid blocks, but
        # falling through silently made this look like a generic "partial
        # file" stub failure with no mention of the real problem. Catch the
        # malformed-attempt case explicitly and say what's actually wrong.
        if not blocks and ref and re.search(r"<{5,}\s*SEARCH", reply):
            self._chat_write(
                f"EDIT {ref['filename']}: reply used SEARCH/REPLACE markers "
                "but the block was malformed (missing the '=======' divider "
                "line, or the replacement wasn't inside the block). No "
                "edit was applied — ask ARIA to redo it as a single, "
                "correctly-formatted SEARCH/REPLACE block "
                "(<<<<<<< SEARCH / exact lines / ======= / new lines / "
                ">>>>>>> REPLACE).", "error_msg")
            return True
        if not blocks or not ref:
            return None

        # Prefer re-reading from disk (freshest possible content) if the
        # original path is still there; fall back to the tracked copy —
        # e.g. for a file that only ever existed as ARIA's own prior save.
        content = ref["content"]
        path = ref.get("path")
        if path and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as _f:
                    content = _f.read()
            except OSError:
                pass

        reports, applied, no_match_hints = [], 0, []
        for i, (search, replace) in enumerate(blocks, 1):
            if replace.endswith("\n"):
                replace = replace[:-1]
            count = content.count(search)
            if count == 0:
                reports.append(f"block {i}: NO MATCH — the SEARCH text "
                               "wasn't found verbatim (check indentation "
                               "and blank lines against the real file).")
                # Found live on 24/07/2026 testing video_grabber.py: the
                # model's SEARCH text was close but not verbatim (wrong
                # quote style, a dropped character, single-line vs the
                # real multi-line form) and the failure was silent to the
                # model — a follow-up turn had no idea what actually went
                # wrong, so it would likely repeat the same guess. Use
                # difflib to locate the closest real region and hand it
                # back so the NEXT turn can copy it verbatim instead of
                # guessing again.
                try:
                    import difflib as _dl
                    match = _dl.SequenceMatcher(None, search, content).find_longest_match(
                        0, len(search), 0, len(content))
                    if match.size > 0:
                        lines_before = content[:match.b].count("\n")
                        all_lines = content.splitlines()
                        lo = max(0, lines_before - 3)
                        hi = min(len(all_lines), lines_before + search.count("\n") + 4)
                        snippet = "\n".join(all_lines[lo:hi])
                        no_match_hints.append(
                            f"block {i} — closest real content (lines "
                            f"{lo+1}-{hi}):\n{snippet}")
                except Exception:
                    pass
            elif count > 1:
                reports.append(f"block {i}: {count} MATCHES — not unique, "
                               "include more surrounding lines in SEARCH.")
            else:
                content = content.replace(search, replace, 1)
                applied += 1
                reports.append(f"block {i}: applied OK.")

        if applied == 0:
            self._chat_write(
                f"EDIT {ref['filename']}: 0/{len(blocks)} block(s) applied "
                "— " + " | ".join(reports), "error_msg")
            if no_match_hints:
                # Grounds the next turn (even a plain "try again") in the
                # real text instead of repeating the same wrong guess —
                # invisible in the chat pane, model context only, same
                # pattern as the original file-content injection.
                self.history.append({"role": "user",
                    "content": "[SEARCH/REPLACE retry context — the "
                               "previous attempt did not match the real "
                               "file verbatim. Here is the actual current "
                               "content near each failed block; copy it "
                               "EXACTLY character-for-character into the "
                               "next SEARCH block:]\n" + "\n\n".join(no_match_hints)})
                # Found live on 24/07/2026: even with the hint above, the
                # fast (7b) model repeated the exact same hallucinated
                # anchor on the very next attempt — the grounding hint
                # alone doesn't reliably fix this failure mode. Mirror the
                # existing stub-code strike counter: after 2 consecutive
                # genuine NO-MATCH failures (not "not unique", which is a
                # different, model-can-usually-fix-it-itself case), stop
                # trusting the fast model for this file and escalate to
                # the more capable coder model, same as _check_stub_code's
                # escalation below.
                self._sr_nomatch_strike_count = getattr(self, "_sr_nomatch_strike_count", 0) + 1
                if self._sr_nomatch_strike_count >= 2 and not self._pinned_model:
                    try:
                        best_coder = self.model_router.for_code()
                    except Exception:
                        best_coder = MODEL
                    self._pinned_model = best_coder
                    self._sr_nomatch_strike_count = 0
                    self._chat_write(
                        f"🔀 Auto-escalating to {best_coder} after 2 "
                        f"SEARCH/REPLACE attempts in a row didn't match "
                        f"the real file. Pinned for the rest of this "
                        f"session — type \"auto\" to release the pin.",
                        "code_notice")
            return True
        self._sr_nomatch_strike_count = 0

        # Save the patched result as a downloadable file (never overwrites
        # the original upload location — same "complete downloadable file,
        # never claim it's live" rule as everywhere else in this app).
        out_path = os.path.join(DOWNLOADS_DIR, ref["filename"])
        try:
            os.makedirs(DOWNLOADS_DIR, exist_ok=True)
            with open(out_path, "w", encoding="utf-8") as _f:
                _f.write(content)
        except OSError as e:
            self._chat_write(
                f"EDIT {ref['filename']}: applied in memory but failed to "
                f"save — {e}", "error_msg")
            return True

        # Sandbox test — the same py_compile check used everywhere else in
        # this app, run against the actual patched file on disk.
        # Found live on 24/07/2026 testing video_grabber.py: this call had
        # no try/except at all. When it hung or raised (observed: the app's
        # own security-alert monitor reacting to the child py_compile
        # process, same as it did to the launch script's findstr.exe), the
        # uncaught exception silently killed the rest of this function on
        # its background thread — the file was correctly patched and saved,
        # but the confirmation message, the download badge and the full
        # file view never appeared, with no error shown anywhere. The
        # sandbox check must never be able to block presenting the result.
        syntax_report = "no automatic syntax check for this file type."
        if out_path.endswith(".py"):
            try:
                proc = subprocess.run([_sys.executable, "-m", "py_compile", out_path],
                                      capture_output=True, text=True, timeout=20)
                syntax_report = ("SYNTAX CHECK PASSED (py_compile clean)."
                                 if proc.returncode == 0 else
                                 "SYNTAX CHECK FAILED:\n" + proc.stderr.strip()[-1500:])
            except subprocess.TimeoutExpired:
                syntax_report = ("SYNTAX CHECK DID NOT COMPLETE (timed out after "
                                 "20s) — the file was still saved; verify it runs "
                                 "before relying on it.")
            except Exception as e:
                syntax_report = (f"SYNTAX CHECK COULD NOT RUN ({e}) — the file "
                                 "was still saved; verify it runs before relying "
                                 "on it.")

        # RUNTIME SMOKE TEST — added 24/07/2026. py_compile only proves the
        # file parses; it says nothing about whether it actually runs (a
        # NameError on an undefined variable, or an ImportError for a
        # missing package, both pass py_compile cleanly and only surface at
        # runtime). This is ARIA actually launching the file herself and
        # watching what happens, not just linting it. GUI apps block
        # forever in their mainloop, so "still alive after a few seconds
        # with nothing on stderr" is itself the pass signal — an immediate
        # exit with a traceback is a real failure the syntax check can't
        # catch. Only runs when the syntax check actually passed, and only
        # for .py files.
        runtime_report = "no automatic runtime check for this file type."
        if out_path.endswith(".py"):
            if not syntax_report.startswith("SYNTAX CHECK PASSED"):
                runtime_report = "RUNTIME SMOKE TEST SKIPPED (syntax check did not pass)."
            else:
                try:
                    rproc = subprocess.Popen(
                        [_sys.executable, out_path],
                        cwd=os.path.dirname(out_path),
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    try:
                        _out, _err = rproc.communicate(timeout=4)
                        if rproc.returncode == 0:
                            runtime_report = ("RUNTIME SMOKE TEST: exited cleanly "
                                              "(rc=0) within 4s — fine for a script, "
                                              "but unexpected for a GUI app (means it "
                                              "never reached its mainloop).")
                        else:
                            runtime_report = (
                                f"RUNTIME SMOKE TEST FAILED — crashed within 4s "
                                f"(rc={rproc.returncode}):\n{_err.strip()[-800:]}")
                    except subprocess.TimeoutExpired:
                        rproc.terminate()
                        try: rproc.wait(timeout=3)
                        except Exception: rproc.kill()
                        runtime_report = (
                            "RUNTIME SMOKE TEST PASSED — launched and was still "
                            "running after 4s with nothing on stderr (then closed "
                            "automatically; this is a background launch check, "
                            "not a full interactive session).")
                except Exception as e:
                    runtime_report = f"RUNTIME SMOKE TEST COULD NOT RUN ({e})."

        # This patched file is now the reference for any further edits in
        # the same thread — chained edits build on the real latest version.
        self._last_known_file = {"filename": ref["filename"],
                                 "lines": len(content.splitlines()),
                                 "content": content, "path": out_path}

        self._chat_write(
            f"↗  EDIT {ref['filename']}: {applied}/{len(blocks)} block(s) "
            f"applied — {' | '.join(reports)}\n{syntax_report}\n{runtime_report}",
            "code_notice")
        self._chat_write_download_badge(out_path, "python", len(content.splitlines()))
        # Present the complete edited file, not just the diff. _code_show()
        # now opens the right panel itself (as its first action, before
        # populating the tab) — a second, later self.after(700, ...) call to
        # _open_right_panel used to sit here too. That was a leftover from
        # an earlier, since-superseded fix attempt: it re-gridded the same
        # Code panel frame 700ms after _code_show had already correctly
        # rendered it, which blanked the tab's content again. Removed.
        self._code_show("python", content)
        return True  # fully handled — caller must not also run the old path

    def _check_fabrication(self, response: str) -> str | None:
        """Return the matched fabrication pattern if the LLM response claims
        actions/UI that don't exist. None if response looks honest.
        Patterns the user has toggled off in the Fabrication Guard are skipped.
        """
        disabled = getattr(self, "_fab_disabled", None)
        if disabled is None:
            try:
                disabled = self._load_fab_disabled()
            except Exception:
                disabled = set()
            self._fab_disabled = disabled
        for pat_str in self._FABRICATION_PATTERNS:
            if pat_str in disabled:
                continue
            try:
                m = re.search(pat_str, response, re.IGNORECASE)
            except re.error:
                continue
            if m:
                return m.group(0)[:60]
        # Claim guard: model prose can never install/run/change anything, so a
        # completed-action claim in it is false by construction.
        try:
            from aria_claim_guard import find_action_claim as _find_claim
            _c = _find_claim(response)
            if _c and _c not in disabled:
                return _c
        except Exception:
            pass
        return None

    def send_message(self):
        text=self._get_input()
        if not text or self.streaming: return
        self._cancel_work = False   # new request — clear any prior Stop

        # ARIA_HWPROFILE chat command
        if re.match(r"^\s*(?:scan\s+hardware|hardware(?:\s+(?:profile|scan))?)\s*$", text, re.I):
            self._clear_input()
            self._chat_write(USER_NAME,"user_name"); self._chat_write(text,"user_msg")
            self._chat_write("ARIA","aria_name")
            try:
                import aria_hardware_profile as _hw
                if re.search(r"scan", text, re.I):
                    _p = _hw.build(BASE_DIR); _hw.save(_p, BASE_DIR)
                    _hw.apply(_p, os.environ, OLLAMA_OPTIONS); self._hw_profile = _p
                    _pre = "Scanned this machine again and saved the profile.\n\n"
                else:
                    _p = getattr(self, "_hw_profile", None) or _hw.load_or_scan(BASE_DIR)
                    _pre = ""
                self._chat_write(_pre + _hw.describe(_p), "aria_msg")
            except Exception as _e:
                self._chat_write(f"Hardware profile is not available: {_e}", "aria_msg")
            return

        # ── Sandbox growth queue commands  # ARIA_GROWTH
        _gw = re.match(r"^\s*wish\s*:\s*(.+)$", text, re.I | re.S)
        _gl = re.match(r"^\s*(?:list\s+(?:my\s+)?wishes|growth\s+(on|off|status))\s*$", text, re.I)
        if _gw or _gl:
            self._clear_input()
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._chat_write("ARIA", "aria_name")
            _wp, _fp = self._growth_paths()
            if _gw:
                _w = _gw.group(1).strip().replace("\n", " ")
                self._growth_save(self._growth_wishes() + [_w])
                _reply = (f"Added to my build queue ({len(self._growth_wishes())} waiting). "
                          + ("Growth is ON, so I will start when I am idle."
                             if self._growth_on() else "Growth is OFF - type 'growth on' to let me work through the queue while idle."))
            else:
                _arg = (_gl.group(1) or "").lower()
                if _arg == "on":
                    open(_fp, "w").close(); _reply = "Growth ON. While idle I will write and test one queued module at a time and stage it in the Sandbox tab. Nothing goes live until you approve it."
                elif _arg == "off":
                    try: os.remove(_fp)
                    except OSError: pass
                    _reply = "Growth OFF. The queue is kept."
                else:
                    _ws = self._growth_wishes()
                    _reply = (f"Growth is {'ON' if self._growth_on() else 'OFF'}. "
                              f"{len(self.sandbox.pending)} module(s) awaiting approval. Queue: "
                              + ("empty." if not _ws else "\n" + "\n".join(f"{i+1}. {w}" for i, w in enumerate(_ws))))
            self._chat_write(_reply, "aria_msg")
            return

        # ── PC control launcher: "pc control" or "pc control: <task>" ────────  # ARIA_PCBUTTON
        _pcm = re.match(r"^\s*(?:pc\s*control|control\s+(?:my\s+)?pc)\s*[:\-]?\s*(.*)$", text, re.I | re.S)
        if _pcm:
            _task = (_pcm.group(1) or "").strip()
            _ok, _msg = self._open_pc_control(_task)
            self._clear_input()
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._chat_write("ARIA", "aria_name")
            self._chat_write(_msg + (" Tick the consent box and press Start when you are ready."
                                      if _ok else ""), "aria_msg")
            return

        # ── PC task in plain words: open the PC control window with it ──────  # ARIA_CHATLIST
        if self._hijackable_command(text) and re.search(r"\bmy\s+(pc|computer|desktop)\b", text, re.I) \
                and re.search(r"\b(open|click|press|start|launch|run|use|install|download)\b", text, re.I):
            _ok, _msg = self._open_pc_control(text.strip())
            self._clear_input()
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._chat_write("ARIA", "aria_name")
            self._chat_write(_msg + (" I opened PC control with that task. Tick the consent box and press Start when you are ready."
                                      if _ok else ""), "aria_msg")
            return

        # ── Model control: "use <model>" pins, "auto" resumes routing ─────────
        _mc = re.match(r"^\s*use\s+(qwen|mistral|llava|llama|phi|llama3\.?1?|"
                       r"llama3\.?2?)\b", text.lower())
        if _mc:
            key = _mc.group(1)
            stem = {"qwen": "qwen2.5-coder:32b", "mistral": "mistral:latest",
                    "llava": "llava:7b", "phi": "phi3:mini",
                    "llama": "llama3.1:8b", "llama3.1": "llama3.1:8b",
                    "llama31": "llama3.1:8b", "llama3.2": "llama3.2:1b",
                    "llama32": "llama3.2:1b"}.get(key, "llama3.1:8b")
            # resolve to an actually-installed variant
            picked = self.model_router._best(stem, MODEL)
            self._pinned_model = picked
            self._clear_input()
            self._chat_write(USER_NAME,"user_name"); self._chat_write(text,"user_msg")
            self._chat_write("ARIA","aria_name")
            self._chat_write(
                f"📌 Pinned to {picked} for this session — I'll keep it warm "
                f"so there's no reload wait. Type 'auto' to resume automatic "
                f"per-task routing.", "aria_msg")
            # warm it in the background
            def _w(m=picked):
                self.model_router.warm(m); self._warmed.add(m)
            threading.Thread(target=_w, daemon=True).start()
            return
        if re.match(r"^\s*(auto|resume|auto-?route)\s*$", text.lower()):
            self._pinned_model = None
            self._clear_input()
            self._chat_write(USER_NAME,"user_name"); self._chat_write(text,"user_msg")
            self._chat_write("ARIA","aria_name")
            self._chat_write(
                "🔀 Auto-routing resumed — I'll pick the best model per task "
                "(qwen-coder for code, llava for vision, mistral for long "
                "context, llama3.1 for chat).", "aria_msg")
            return

        # ── Keep-warm toggle (takes effect on next startup) ───────────────────
        _kw = re.match(r"^\s*keep\s*warm\s*(on|off|status)?\s*$", text.lower())
        if _kw:
            state = _kw.group(1) or "status"
            self._clear_input()
            self._chat_write(USER_NAME,"user_name"); self._chat_write(text,"user_msg")
            self._chat_write("ARIA","aria_name")
            cfg = self._load_keepwarm_cfg()
            if state == "on":
                cfg["enabled"] = True; self._save_keepwarm_cfg(cfg)
                self._chat_write(
                    "🔥 Keep-warm ENABLED. On next startup I'll preload "
                    f"{', '.join(cfg['models'])} into RAM so model switches "
                    "are instant. This holds them resident (qwen-coder ~20GB) "
                    "— you have the headroom. Takes effect when you restart "
                    "ARIA.", "aria_msg")
            elif state == "off":
                cfg["enabled"] = False; self._save_keepwarm_cfg(cfg)
                self._chat_write(
                    "❄ Keep-warm DISABLED. Models load on demand (a short "
                    "wait on first use of each). Takes effect next startup.",
                    "aria_msg")
            else:
                st = "ON" if cfg.get("enabled") else "OFF"
                self._chat_write(
                    f"Keep-warm is currently {st}. Models to preload: "
                    f"{', '.join(cfg['models'])}.\n"
                    f"Type 'keep warm on' or 'keep warm off' to change "
                    f"(applies on next startup).", "aria_msg")
            return
        if text.lower().strip()=="exit":
            self._clear_input(); self._chat_write("ARIA","aria_name")
            self._chat_write(f"Saving session. Goodbye {USER_NAME}.","aria_msg")
            self._session_to_memory(); self._save_session(); self.after(1500,self.destroy); return
        self._clear_input()
        # Stop voice if active
        if self.voice.listening: self._voice_end()
        pass  # chat is always visible in the 3-pane layout
        self._last_user_msg=text

        # ── Handle direct capability commands ────────────────────────────────
        tl = text.lower().strip()

        # ── INTERCEPT: 3D model search/list → REAL ModelDownloader ───────────
        # These phrases must never reach the LLM — it fabricates model names,
        # nonexistent tabs and fake downloads. Route to real code instead.
        _MODEL_INTENT = re.search(
            r"(search|find|look)\s+(for\s+)?(more\s+)?(3d\s+)?models?"
            r"|show\s+(me\s+)?(the\s+|all\s+)?(3d\s+)?models?"
            r"|see\s+all\s+\d"
            r"|(list|view)\s+(the\s+|all\s+|my\s+)?(3d\s+)?models?"
            r"|what\s+models?\s+(do\s+you\s+have|are\s+available)", tl)
        if _MODEL_INTENT:
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._chat_write("ARIA", "aria_name")
            self._real_model_inventory()
            return

        # ── INTERCEPT: date/time questions → REAL system clock (never LLM) ───
        if re.search(r"\b(what('?s| is)?\s+(the\s+)?(date|time|day)|today'?s?\s+"
                     r"date|what\s+day\s+is\s+it|current\s+(date|time|day)|"
                     r"do\s+you\s+know\s+(what\s+)?(the\s+)?(date|day|time))\b",
                     tl):
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._chat_write("ARIA", "aria_name")
            now = datetime.datetime.now()
            self._chat_write(
                f"Today is {now.strftime('%A, %d %B %Y')}, and the time is "
                f"{now.strftime('%H:%M')} (read from the system clock).",
                "aria_msg")
            return

        # ── INTERCEPT: questions about ARIA's own logs/storage → REAL paths ──
        if re.search(r"(what\s+(format|language|file\s*type)|which\s+language|"
                     r"how)\s+.{0,30}(log|logs|store|storing|record|save)",
                     tl) or re.search(r"\b(your|the)\s+logs?\s+(stored|saved|"
                     r"format|kept|written)", tl):
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._chat_write("ARIA", "aria_name")
            self._real_storage_status()
            return

        # ── INTERCEPT: microphone/audio questions → REAL device status ───────
        if re.search(r"(can|do)\s+you\s+hear|microphone|mic\s+(test|check|"
                      r"status|work)|audio\s+(input|device|settings)|"
                      r"check.{0,20}(audio|sound|mic)", tl):
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._chat_write("ARIA", "aria_name")
            self._real_audio_status()
            return

        # ── INTERCEPT: "review <model>" → real technical readout + proof
        # render shown in the Studio tab. Never let the LLM guess at specs
        # (vertices/bones/rig) — pull them from the actual file, and prove
        # capability by rendering something real, not just describing it.
        _REVIEW_INTENT = re.search(
            r"\breview\b.{0,40}\b(model|fbx|character|rig|mesh)?\b|"
            r"\b(check|inspect|analyse|analyze)\b.{0,20}\b(model|fbx|"
            r"character|rig|mesh)\b", tl)
        if _REVIEW_INTENT:
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._chat_write("ARIA", "aria_name")
            self._review_model(text)
            return

        # ── INTERCEPT: text→motion ("make sophia wave", "have her dance") ────
        # Verb stems get \w* below (not a trailing \b) so inflected forms —
        # "walking", "danced", "waves", "jumping" — still match. Without
        # this, "make a video of her walking" missed the \b after "walk"
        # (no boundary between "walk" and "ing") and silently fell through
        # to the generic, non-rig-aware, non-outfit-aware video generator
        # instead of the proper rigged text-to-motion renderer.
        # GATED on _hijackable_command: this search previously ran over the
        # WHOLE message with no length cap, so a pasted chat transcript that
        # merely CONTAINED "make sophia wave" kicked off a full text-to-motion
        # render the user never asked for ("why are you generating videos
        # without asking me").
        _MOTION_INTENT = None
        if self._trigger_enabled("motion") and self._hijackable_command(text):
            _MOTION_INTENT = re.search(
                r"\b(make|have|get|tell|let)\s+.{0,40}?"
                r"(wave|spin|twirl|turn|bow|nod|jump|hop|dance|walk|march|squat|"
                r"crouch|kick|stretch|clap|shake\s+(her|his|its)?\s*head|"
                r"raise\s+(her|his|its)?\s*arms|arms\s+up|hands\s+up|"
                r"look\s+around)\w*\b", tl)
        if _MOTION_INTENT:
            self._offer_intercept(
                text, "animate the model (text-to-motion render)",
                lambda t=text: (self._chat_write(
                    "  Starting text-to-motion render...", "thinking"),
                    self._start_text_motion(t)))
            return

        # ── INTERCEPT: "make 3d model from <photo>" / "convert this photo to
        # 3d" → real TripoSR single-image reconstruction (aria_photo3d.py).
        # Gated on a photo being available — either uploaded this session
        # via _offer_photo3d (self._pending_photo3d) OR already sitting in
        # the current project's files/ folder from an earlier session.
        # Without the on-disk check, a photo uploaded in a previous chat
        # session (still listed in the Projects panel, still referenced by
        # the LLM's project-context block) was completely invisible here:
        # this gate would be empty, the intercept would never fire, and
        # "build 3d model named X" fell straight through to the generic LLM
        # chat — which then hallucinated a fake "Rendering... 0%" narration
        # instead of ever running real TripoSR inference. This never fires
        # on a bare capability question like "can you make a 3d model from
        # photos?" when there really are no photos anywhere — that still
        # falls through to the capability-grounded LLM answer. Placed BEFORE
        # the "process/create models" intercept below so it isn't shadowed
        # by that broader "create...model" pattern.
        _proj_has_images = any(
            os.path.splitext(f)[1].lower() in (".png", ".jpg", ".jpeg", ".bmp")
            for f in self.projects.list_files())
        if (getattr(self, "_pending_photo3d", None) or _proj_has_images) \
                and self._trigger_enabled("photo3d") \
                and self._hijackable_command(text):
            _P3D_INTENT = re.search(
                r"\b(make|create|build|turn|convert|generate)\b.{0,40}\b"
                r"(3d|three[\s-]?d)\b.{0,30}\b(model|mesh|object)\b|"
                r"\b(photo|picture|image|pic)\b.{0,20}\b(to|into)\b.{0,10}\b"
                r"(3d|three[\s-]?d)\b", tl)
            if _P3D_INTENT:
                self._offer_intercept(
                    text, "build a 3D model from your photo (TripoSR)",
                    lambda t=text: (self._chat_write(
                        "  Starting Photo → 3D reconstruction...", "thinking"),
                        self._start_photo3d(t)))
                return

        # ── INTERCEPT: "process / create / work with these models" → skill-first
        # Guard: if this is really a capability question about something NOT
        # in the registry (e.g. "can you create a 3d model from photos?"),
        # don't hijack it into the existing-files report below — that report
        # answers "what can you do with files I've already given you", which
        # silently dodges questions about capabilities ARIA doesn't have at
        # all (like photo-to-mesh). Let it fall through to the normal LLM
        # flow so aria_capabilities.py's grounding block (which correctly
        # marks unavailable capabilities as NOT AVAILABLE) actually answers.
        _unavailable_cap_question = False
        if CAPABILITIES_OK and aria_capabilities.is_capability_question(text):
            _unavailable_cap_question = any(
                (not c.available) and any(t in tl for t in c.triggers)
                for c in aria_capabilities.CAPABILITIES)
        # GATED on _hijackable_command: this pattern ("open ... file/model")
        # used to hijack QUESTIONS like "why is the same model showing when I
        # opened another model file?" and coding requests like "wire in the
        # capability to open .c4d files" into a canned capability report,
        # so the LLM never saw them.
        if self._trigger_enabled("model_report") \
                and self._hijackable_command(text) \
                and not _unavailable_cap_question \
                and not re.search(r"\b(my\s+(pc|computer|desktop)|inno|program\s+files|pc\s*control|f9|drive)\b", tl) and (  
           re.search(r"\b(process|create|use|work\s+with|handle|open|read|"
                     r"import|load)\b.{0,30}\b(model|models|fbx|obj|glb|blend|rar|upload|"
                     r"uploads|fbx|obj|glb|blend|rar)\b", tl) or
           re.search(r"\bcan\s+you\s+(create|make|process|use|handle)\b.{0,20}"
                     r"(those|these|the|my)\b", tl)):
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._chat_write("ARIA", "aria_name")
            self._report_model_capabilities()
            return

        # ── INTERCEPT: "show / render / turntable <model>" → orbit render ────
        # GATED + CONFIRM-FIRST. The old pattern ended in `\w+` — ANY word —
        # so ANY message containing show/render/display fired a full orbit
        # render, including pasted transcripts full of ARIA's own "try 'show
        # body'" suggestions. That was the main source of the unwanted
        # video spam. Now it must look like a real command AND the user must
        # confirm before anything renders.
        _SHOW_INTENT = None
        if self._trigger_enabled("turntable") and self._hijackable_command(text):
            _SHOW_INTENT = re.search(
                r"\b(show|render|display|turntable|spin\s+up|view)\b.*\b"
                r"(model|character|figure|her|him|it|\w+)\b", tl)
        if _SHOW_INTENT and re.search(r"\b(show|render|turntable|display)\b", tl):
            self._offer_intercept(
                text, "render a 360° turntable of the model",
                lambda t=text: (self._chat_write(
                    "  Rendering 360° turntable...", "thinking"),
                    self._start_static_render(t)))
            return

        # ── Registry commands (answers come from the registry DB, not the model)
        _reg_m = re.match(r"(?:aria[,\s]+)?(?:list|show)\s+(?:my\s+|all\s+)?(capabilities|skills|connectors|packages|modules)\s*$", tl)
        _rb_m  = re.match(r"(?:aria[,\s]+)?rollback\s+module\s+([a-z][a-z0-9_]{0,60})\s*$", tl)
        if _reg_m or _rb_m:
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            aut = getattr(self, "autonomy", None)
            if aut is None:
                reply = "The capability registry is not available (autonomy module failed to load)."
            elif _rb_m:
                r = aut.rollback("module", _rb_m.group(1))
                reply = r.message
            else:
                kind = {"skills": "skill", "connectors": "connector", "packages": "package",
                        "modules": "module"}.get(_reg_m.group(1))
                rows = aut.reg.list(kind)
                if not rows:
                    reply = "Nothing registered yet" + (f" under {kind}s." if kind else ".")
                else:
                    reply = "\n".join(f"{r['kind']:<9} {r['name']:<28} {r['version'] or '-':<10} {r['status']:<10} {r['updated']}"
                                      for r in rows)
            self._chat_write("ARIA", "aria_name"); self._chat_write(reply, "aria_msg")
            return

        # ── Program Builder: plan -> write each file -> compile/smoke-test -> repair -> zip
        _bld_m = _aria_build_intent(text)
        if _bld_m:
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            _req = text.strip()
            def _build_thread(req=_req):
                try:
                    import aria_builder as _ab
                    try: _mdl = self.model_router.for_code()
                    except Exception: _mdl = MODEL
                    _py = getattr(getattr(self, "autonomy", None), "py", None)
                    _say = lambda m: self.after(0, lambda t=m: self._chat_write("  " + t, "thinking"))
                    _say(f"Program Builder started with {_mdl}. Large builds take a while on CPU.")
                    _b = _ab.Builder(_ab.ollama_llm(_mdl, qwen_URL, num_predict=12000),
                                     DOWNLOADS_DIR, python=_py, autonomy=getattr(self, "autonomy", None),
                                     progress=_say)
                    _r = _b.build(req)
                    _txt = _r.summary()
                except Exception as _e:
                    _txt = f"Program Builder failed to run: {_e}"
                self.after(0, lambda: self._chat_write("ARIA", "aria_name"))
                self.after(0, lambda t=_txt: self._chat_write(t, "aria_msg"))
            threading.Thread(target=_build_thread, daemon=True).start()
            return

        # ── UI accessibility commands (theme / colours / scale) - saved to aria_ui_settings.json
        _ui_m = re.match(r"(?:aria[,\s]+)?(?:(?P<hc>high[\s-]contrast)\s+(?P<hcv>on|off)|(?P<sc>ui\s+scale)\s+(?P<scv>auto|[0-9]\.?[0-9]*)|(?P<ss>ui\s+settings)|(?P<th>theme)\s+(?P<thv>white|dark|default)|(?P<cd>ui\s+colou?rs?)|set\s+colou?r\s+(?P<cn>[a-z_]+)\s+(?P<cv>#[0-9a-f]{6})|(?P<rc>reset\s+colou?rs?))\s*$", tl)
        if _ui_m:
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            try:
                _g = _ui_m.groupdict(); _st = _aria_ui_load(); _save = True
                if _g["hc"]:
                    _st["theme"] = "white" if _g["hcv"] == "on" else "default"; _st.pop("high_contrast", None)
                    reply = f"High contrast {'ON (white theme)' if _g['hcv'] == 'on' else 'OFF'} saved. Close and reopen ARIA to apply it."
                elif _g["th"]:
                    _st["theme"] = _g["thv"]; _st.pop("high_contrast", None)
                    reply = f"Theme '{_g['thv']}' saved. Close and reopen ARIA to apply it."
                elif _g["sc"]:
                    _v = _g["scv"]
                    if _v != "auto":
                        _f = float(_v)
                        if not 0.8 <= _f <= 1.6:
                            raise ValueError("scale must be between 0.8 and 1.6, or auto")
                        _v = _f
                    _st["scale"] = _v
                    reply = f"UI scale set to {_v}. Close and reopen ARIA to apply it."
                elif _g["cd"]:
                    _save = False; _aria_colour_dialog(self)
                    reply = "Colour picker opened. Click a swatch, then Save; reopen ARIA to apply."
                elif _g["cn"]:
                    _key = _g["cn"].upper(); _key = _ARIA_COLOUR_ALIASES.get(_key, _key)
                    if _key not in dict(_ARIA_COLOUR_LABELS):
                        raise ValueError("unknown colour name. Names: " + ", ".join(k for k, _ in _ARIA_COLOUR_LABELS))
                    _st.setdefault("colors", {})[_key] = _g["cv"].upper()
                    reply = f"{_key} set to {_g['cv'].upper()}. Close and reopen ARIA to apply it."
                elif _g["rc"]:
                    _st.pop("colors", None); reply = "Custom colours cleared. Close and reopen ARIA to apply it."
                else:
                    _save = False
                    reply = (f"Theme: {_ARIA_THEME}; custom colours: {len(_st.get('colors') or {})}; UI scale: {_st.get('scale', 'auto')}. "
                             "Commands: theme white/dark/default, ui colours, set colour <name> #rrggbb, reset colours, ui scale auto/1.25")
                if _save:
                    _aria_ui_save(_st)
            except Exception as _e:
                reply = f"Could not change that setting: {_e}"
            self._chat_write("ARIA", "aria_name"); self._chat_write(reply, "aria_msg")
            return

        # ── Capabilities window
        if re.match(r"(?:aria[,\s]+)?(?:open\s+|show\s+)?(?:capabilities|capabilities\s+window|skills\s+window|connectors\s+window)\s*$", tl):
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            try:
                _aria_capabilities_window(self)
                reply = "Capabilities window opened. It lists packages, modules, skills and connectors from the registry."
            except Exception as _e:
                reply = f"Could not open the capabilities window: {_e}"
            self._chat_write("ARIA", "aria_name"); self._chat_write(reply, "aria_msg")
            return

        # ── Update inbox commands
        _up_m = re.match(r"(?:aria[,\s]+)?(?:(check\s+updates?)|auto[\s-]?updates?\s+(on|off))\s*$", tl)
        if _up_m:
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            try:
                if _up_m.group(1):
                    self._upd_force = True
                    reply = "Checking my folder and your Downloads for ARIA_*.zip updates now."
                else:
                    _st = _aria_ui_load(); _st["auto_updates"] = (_up_m.group(2) == "on"); _aria_ui_save(_st)
                    reply = f"Automatic updates {'ON' if _st['auto_updates'] else 'OFF'}."
            except Exception as _e:
                reply = f"Could not change that: {_e}"
            self._chat_write("ARIA", "aria_name"); self._chat_write(reply, "aria_msg")
            return

        # ── Direct install command (sandbox-first): "install library six" / "pip install six"
        _inst_m = re.match(
            r"(?:aria[,\s]+)?(?:install\s+(?:the\s+)?(?:python\s+)?(?:package|library)|pip\s+install)"
            r"\s+([a-z0-9][a-z0-9._-]{0,60}(?:==[0-9][0-9a-z.]*)?)\s*$", tl)
        if _inst_m:
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            def _do_inst(pk=_inst_m.group(1)):
                ok, msg = self._install_library(pk)
                self.after(0, lambda: self._chat_write("ARIA", "aria_name"))
                self.after(0, lambda m=msg: self._chat_write(m, "aria_msg"))
            threading.Thread(target=_do_inst, daemon=True).start()
            return

        # ── On-demand skill loader: "ARIA load skill <module>" ────────────────
        import re as _re_sk
        _sk_m = _re_sk.match(r'(?:aria\s+)?load\s+skill\s+(\S+)', tl)
        if _sk_m:
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._load_skill_on_demand(_sk_m.group(1))
            return

        # ── Shared confirmation vocabulary (used by both handlers below) ─────────
        _CONFIRM_WORDS = {
            "yes", "yes please", "yes go ahead", "go ahead", "proceed",
            "ok", "okay", "sure", "do it", "render it", "generate it",
            "yes render", "render", "make it", "create it", "confirm",
        }

        # ── Generic capability acquisition consent (install lib on approval) ──
        if getattr(self, "_pending_acquire", None):
            _ALLOW = {"yes", "y", "sure", "ok", "okay", "go ahead", "install",
                      "yes please", "do it", "proceed"}
            _DENY  = {"no", "n", "nope", "skip", "don't", "dont", "cancel"}
            ts = tl.strip()
            if ts in _ALLOW or any(ts.startswith(w) for w in _ALLOW):
                pkg, orig = self._pending_acquire
                self._pending_acquire = None
                self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
                def _do(pk=pkg):
                    ok, msg = self._install_library(pk)
                    self.after(0, lambda: self._chat_write("ARIA", "aria_name"))
                    self.after(0, lambda m=msg: self._chat_write(m, "aria_msg"))
                threading.Thread(target=_do, daemon=True).start()
                return
            elif ts in _DENY or any(ts.startswith(w) for w in _DENY):
                self._pending_acquire = None
                self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
                self._chat_write("ARIA", "aria_name")
                self._chat_write("Understood — I won't install anything.",
                                 "aria_msg")
                return

        # ── CONFIRM-FIRST for auto-detected actions ─────────────────────────
        # No keyword ever executes anything directly any more: when a message
        # LOOKS like a render/motion/image command, ARIA asks and stores the
        # action here. Only an explicit yes runs it; any other reply drops it
        # and the message goes to the normal chat LLM, which actually reads it.
        if getattr(self, "_pending_intercept", None):
            ts = tl.strip()
            if ts in _CONFIRM_WORDS or any(
                    ts.startswith(w) for w in ("yes", "ok", "okay", "sure",
                                                "go ahead", "do it", "proceed")):
                _desc, _action = self._pending_intercept
                self._pending_intercept = None
                self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
                self._chat_write("ARIA", "aria_name")
                _action()
                return
            # anything else = not a confirmation → drop the pending action and
            # let this message fall through to normal chat handling below.
            self._pending_intercept = None

        # ── RAR-library install consent (skill acquisition on approval) ────────
        if getattr(self, "_pending_rar", None):
            _ALLOW = {"yes", "y", "sure", "ok", "okay", "go ahead", "install",
                      "yes please", "do it", "proceed"}
            _DENY  = {"no", "n", "nope", "skip", "don't", "dont", "cancel"}
            tl_strip = tl.strip()
            if tl_strip in _ALLOW or any(tl_strip.startswith(w) for w in _ALLOW):
                rar_path, rar_name = self._pending_rar
                self._pending_rar = None
                self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
                def _do_install(p=rar_path, fn=rar_name):
                    ok, msg = self._install_rar_library()
                    self.after(0, lambda: self._chat_write("ARIA", "aria_name"))
                    self.after(0, lambda m=msg: self._chat_write(m, "aria_msg"))
                    if ok:
                        reader = self._rar_reader()
                        if reader:
                            self.after(0, lambda: self._rar_extract_and_install(
                                p, fn, reader))
                threading.Thread(target=_do_install, daemon=True).start()
                return
            elif tl_strip in _DENY or any(tl_strip.startswith(w) for w in _DENY):
                self._pending_rar = None
                self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
                self._chat_write("ARIA", "aria_name")
                self._chat_write(
                    "No problem — I won't install anything. Extract the .rar "
                    "with 7-Zip and upload the FBX/OBJ inside, and I'll use it.",
                    "aria_msg")
                return

        # ── Internet resource consent (for hallucination-corrected renders) ────
        # MUST come before the generic _CONFIRM_WORDS check so that "yes" typed
        # in response to "may I download resources?" goes to the right handler
        # and does not fall through to the LLM-offer confirmation path below.
        if self._pending_internet_render:
            _ALLOW  = {"yes", "y", "sure", "ok", "okay", "go ahead", "allow",
                       "download", "yes please", "do it", "proceed"}
            _DENY   = {"no", "n", "no thanks", "nope", "skip", "dont", "don't",
                       "no download", "primitive", "local"}
            if tl in _ALLOW or tl.startswith("yes"):
                _ipr   = self._pending_internet_render
                _irtyp = list(self._pending_resource_types)
                self._pending_internet_render = None
                self._pending_resource_types  = []
                self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
                self._chat_write("ARIA", "aria_name")
                self._chat_write(
                    f"🌐  Downloading resources for \"{_ipr}\"…\n"
                    f"This may take 10-30 s depending on your connection.",
                    "thinking"
                )
                def _internet_render_thread(p=_ipr, rt=_irtyp):
                    res = self._download_render_resources(p, rt)
                    # Report what was fetched
                    _got = [k for k, v in res.items() if v]
                    _msg = (
                        f"  ✅  Downloaded: {', '.join(_got) if _got else 'nothing — falling back to built-in engine'}\n"
                        f"  Starting render now → \"{p}\" (takes ~15-30 s)…"
                    )
                    self.after(0, lambda: (
                        self.chat.configure(state=tk.NORMAL),
                        self.chat.delete("end-2l", "end-1c"),
                        self.chat.configure(state=tk.DISABLED),
                        self._chat_write(_msg, "aria_msg")
                    ))
                    try:
                        path = self._render_with_resources(p, res)
                    except Exception as _rwr_err:
                        print(f"[ARIA] _render_with_resources error: {_rwr_err}")
                        path = None
                    if path and os.path.exists(path):
                        self.after(0, lambda fp=path: self._show_video_result(fp))
                    else:
                        # Hard fallback: primitive render
                        self.after(0, lambda pp=p: self._do_primitive_render(pp))
                threading.Thread(target=_internet_render_thread, daemon=True).start()
                return

            elif tl in _DENY or tl.startswith("no"):
                _ipr  = self._pending_internet_render
                self._pending_internet_render = None
                self._pending_resource_types  = []
                self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
                self._do_primitive_render(_ipr)
                return

        # ── "Stop" — always honoured immediately while a control task runs ───
        if self._pc_control_running and tl.strip() in {
                "stop", "stop it", "cancel", "abort", "halt"}:
            if self._pc_control is not None:
                self._pc_control.stop_requested = True
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._chat_write("ARIA", "aria_name")
            self._chat_write("Stopping after the current step.", "aria_msg")
            return

        # ── PC-control consent (take control of mouse/keyboard/screen) ───────
        if getattr(self, "_pending_pc_control", None):
            _ALLOW = {"yes", "y", "sure", "ok", "okay", "go ahead", "do it",
                      "yes please", "proceed", "take control", "confirm"}
            _DENY  = {"no", "n", "nope", "skip", "don't", "dont", "cancel"}
            ts = tl.strip()
            if ts in _ALLOW or any(ts.startswith(w) for w in _ALLOW):
                task = self._pending_pc_control
                self._pending_pc_control = None
                self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
                self._chat_write("ARIA", "aria_name")
                self._run_pc_control_task(task)
                return
            elif ts in _DENY or any(ts.startswith(w) for w in _DENY):
                self._pending_pc_control = None
                self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
                self._chat_write("ARIA", "aria_name")
                self._chat_write("Understood — I won't take control of the PC.",
                                 "aria_msg")
                return

        # ── INTERCEPT: "take control of my pc/computer/screen" ───────────────
        _PC_CONTROL_INTENT = re.search(
            r"\b(take|get)\s+control\s+(of\s+)?(my\s+)?(pc|computer|screen|"
            r"mouse|keyboard|desktop)\b|"
            r"\bcontrol\s+my\s+(pc|computer|screen|desktop)\b", tl)
        if _PC_CONTROL_INTENT:
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._chat_write("ARIA", "aria_name")
            if self._pc_control_running:
                self._chat_write(
                    "I'm already running a control task — say \"stop\" to "
                    "cancel it first.", "aria_msg")
                return
            self._pending_pc_control = text
            self._chat_write(
                "That would let me click, type, and act on this PC on my "
                "own, one step at a time — using screenshots to see what's "
                "happening and a local model to decide each step. I won't "
                "touch passwords, payments, permanent deletion, or system/"
                "security settings, and you can say \"stop\" at any moment.\n"
                "Reply \"yes\" to let me start, or \"no\" to skip it.",
                "aria_msg")
            return

        # ── Pending render confirmation ───────────────────────────────────────
        # When ARIA's last response offered to render/generate and user says "yes",
        # actually dispatch the video engine — don't let the LLM hallucinate a result.
        # NOTE: "confirm" alone is intentionally NOT in this list — it matches ARIA
        # messages like "Please confirm that you want me to proceed…" which are NOT
        # render offers; use the more specific phrases below instead.
        _RENDER_OFFER_PATTERNS = [
            "would you like me to proceed with rendering",
            "would you like me to render",
            "shall i render", "proceed with rendering",
            "want me to render", "would you like me to generate",
            "would you like me to create the video",
            "like me to render", "ready to render", "say yes to render",
        ]
        if tl in _CONFIRM_WORDS:
            _last_aria = next(
                (m["content"].lower() for m in reversed(self.history)
                 if m["role"] == "assistant"), ""
            )
            if any(p in _last_aria for p in _RENDER_OFFER_PATTERNS):
                # Recover the real video topic from history — do NOT use
                # _last_user_msg here because it has already been set to the
                # confirmation word ("yes", "ok", etc.) on line 4921.
                _vprompt = self._pending_video_prompt or next(
                    (m["content"] for m in reversed(self.history)
                     if m["role"] == "user"
                     and m["content"].lower().strip() not in _CONFIRM_WORDS),
                    None
                ) or "ARIA animation"
                self._pending_video_prompt = None
                self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
                self._chat_write("ARIA", "aria_name")
                _ve = self.vidcreate if self.vidcreate else self.local_vidgen
                self._chat_write(f"  Rendering: {_vprompt} (takes ~15-30s)...", "thinking")
                def _do_confirmed_render(p=_vprompt, ve=_ve):
                    try:
                        path = ve.generate(p)
                    except Exception as e:
                        print(f"[ARIA] Confirmed render error: {e}"); path = None
                    if path and os.path.exists(path):
                        self.after(0, lambda fp=path: self._show_video_result(fp))
                    else:
                        self.after(0, lambda: (
                            self.chat.configure(state=tk.NORMAL),
                            self.chat.delete("end-2l", "end-1c"),
                            self.chat.configure(state=tk.DISABLED),
                            self._chat_write(
                                "Video generation failed — check console for details.", "error_msg")
                        ))
                threading.Thread(target=_do_confirmed_render, daemon=True).start()
                return

        # Vision: look at screen.
        # Single source of truth for screen-viewing intent — matches the same
        # trigger surface as _capability_gate's screen regex (view/see/watch/
        # capture/share/access/look at + screen/display/desktop/monitor), so
        # any phrasing of "can you see my screen" reliably reaches the real
        # working self.vision.see_screen() call instead of risking a stale
        # "I can't do that" message from the capability gate.
        _SCREEN_VIEW_RX = re.compile(
            r"\b(view|see|watch|capture|share|access|look at|describe)\b"
            r".{0,20}\b(my )?(screen|display|desktop|monitor)\b")
        if _SCREEN_VIEW_RX.search(tl) or any(
            p in tl for p in ["what do you see", "what can you see"]):
            if self.vision:
                self._chat_write(USER_NAME,"user_name"); self._chat_write(text,"user_msg")
                self._chat_write("ARIA","aria_name")
                self._chat_write("  Capturing your screen...","thinking")
                def _do_vision(prompt=text):
                    # Grounded screen-view path — added 24/07/2026. This used
                    # to call self.vision.see_screen(prompt) directly: raw
                    # llava:7b on the user's raw chat text, no OCR, no
                    # strengthened anti-hallucination prompt, no disclaimer —
                    # a second, untouched copy of the exact bug fixed for
                    # uploaded images in _analyse_one_file. see_screen_grounded()
                    # applies the same OCR-grounding + prompt fix here.
                    result      = self.vision.see_screen_grounded(prompt)
                    vision_text = result["vision"]
                    ocr_text    = result["ocr"]
                    ocr_backend = result["ocr_backend"]
                    if ocr_text:
                        combined = (
                            f"OCR-EXTRACTED TEXT (mechanically read from your "
                            f"screen by {ocr_backend} — this is literal, "
                            f"verified text, not a guess):\n{ocr_text[:2000]}\n\n"
                            f"VISION MODEL'S DESCRIPTION ({self.vision.llava_model}'s "
                            f"interpretation of the scene — may be inaccurate, "
                            f"especially for anything OCR didn't pick up):\n{vision_text}"
                        )
                    else:
                        combined = vision_text
                    # Code-authored disclaimer, not an LLM instruction — same
                    # reasoning as the file-upload path: prompt wording alone
                    # can't guarantee the model won't still invent detail, so
                    # this is written directly by the app itself.
                    if ocr_text:
                        disclaimer = (
                            f"  ⚠ Analysed by local vision model "
                            f"({self.vision.llava_model}) with OCR text "
                            f"extraction ({ocr_backend}). Any literal text "
                            f"quoted below was mechanically read and is "
                            f"reliable — the surrounding scene description is "
                            f"still the vision model's interpretation and can "
                            f"be wrong, especially for anything OCR didn't "
                            f"pick up.")
                    else:
                        disclaimer = (
                            f"  ⚠ Analysed by local vision model "
                            f"({self.vision.llava_model}) — on busy or "
                            f"text-heavy screens this can misread or invent "
                            f"detail. Treat the summary below as a rough "
                            f"first look, not a verified read of the screen.")
                    self.after(0, lambda r=combined, d=disclaimer: (
                        self.chat.configure(state=tk.NORMAL),
                        self.chat.delete("end-2l","end-1c"),
                        self.chat.configure(state=tk.DISABLED),
                        self._chat_write(d, "code_notice"),
                        self._chat_write(r, "aria_msg")
                    ))
                threading.Thread(target=_do_vision, daemon=True).start()
            else:
                self._chat_write(USER_NAME,"user_name"); self._chat_write(text,"user_msg")
                self._chat_write("ARIA","aria_name")
                self._chat_write("Vision not available — copy aria_vision.py to the ARIA folder\\modules\\","error_msg")
            return

        # Image generation — word-boundary detection prevents false positives.
        # "the full picture" / "doesn't make sense" must NOT trigger image gen.
        # Only fires on short messages (≤300 chars) where image gen is the primary intent.
        def _is_image_request(txt: str) -> bool:
            if len(txt) > 300:           # Long pasted text — never image gen
                return False
            first = re.split(r'[.!?\n]', txt.lower())[0]
            explicit_phrases = [
                "generate an image", "create an image", "make an image",
                "generate a picture", "create a picture",
                "draw me", "draw a ", "draw an ",
                "show me an image of",
                "sketch ", "paint a ", "paint an ", "paint me ",
            ]
            if any(p in first for p in explicit_phrases):
                return True
            # Require BOTH an image noun AND a clear creation verb at word boundaries
            nouns_re = (r'\b(image|picture|photo|photograph|jpg|jpeg|png|'
                        r'drawing|illustration|artwork|render|wallpaper|graphic)\b')
            verbs_re = r'\b(generate|create|draw|design|paint|render)\b'
            return bool(re.search(nouns_re, first) and re.search(verbs_re, first))

        if self._trigger_enabled("image") and self._hijackable_command(text) \
                and _is_image_request(tl):
            prompt = self._extract_image_prompt(text)
            display_prompt = (prompt[:60] + "…") if len(prompt) > 60 else prompt
            def _run_image(p=prompt, dp=display_prompt):
                if self.imggen:
                    self._chat_write(f"  Generating image: {dp}...","thinking")
                    def _do_image(pp=p):
                        path = self.imggen.generate(pp)
                        if path and os.path.exists(path):
                            self.after(0, lambda fp=path, pr=pp: self._show_generated_image(fp, pr))
                        else:
                            self.after(0, lambda: (
                                self.chat.configure(state=tk.NORMAL),
                                self.chat.delete("end-2l","end-1c"),
                                self.chat.configure(state=tk.DISABLED),
                                self._chat_write("Image generation failed — check internet connection","error_msg")
                            ))
                    threading.Thread(target=_do_image, daemon=True).start()
                else:
                    self._chat_write("Studio not available — copy aria_studio.py to the ARIA folder\\modules\\","error_msg")
            self._offer_intercept(
                text, f'generate an image of "{display_prompt}"', _run_image)
            return

        # Video generation — broad NLP detection via _is_video_request()
        if self._trigger_enabled("video") and self._hijackable_command(text) \
                and self._is_video_request(tl):
            prompt = text
            for p in ["generate a video of","create a video of","make a video of",
                       "make me a video of","generate a video","create a video",
                       "make me a video","make a video","generate a clip",
                       "create a clip","make a clip"]:
                prompt = prompt.lower().replace(p,"").strip()
            if not prompt: prompt = "ARIA visualisation"
            self._pending_video_prompt = prompt   # available if user confirms a follow-up render
            def _run_video(pr=prompt):
                if self.vidcreate:
                    self._chat_write(f"  Creating video via Studio: {pr} (takes ~15-30s)...","thinking")
                    def _do_video_studio(p=pr):
                        try:
                            path = self.vidcreate.generate(p)
                        except Exception as e:
                            print(f"[ARIA] Studio video error: {e}"); path = None
                        if path and os.path.exists(path):
                            self.after(0, lambda fp=path: self._show_video_result(fp))
                        else:
                            self.after(0, lambda p2=p: self._do_local_video(p2))
                    threading.Thread(target=_do_video_studio, daemon=True).start()
                else:
                    # Use local video generator (moviepy / PIL fallback)
                    self._chat_write(f"  Studio module not found — generating locally: {pr} ...","thinking")
                    def _do_video_local(p=pr):
                        path = self.local_vidgen.generate(p)
                        if path and os.path.exists(path):
                            self.after(0, lambda fp=path: self._show_video_result(fp))
                        else:
                            self.after(0, lambda: (
                                self.chat.configure(state=tk.NORMAL),
                                self.chat.delete("end-2l","end-1c"),
                                self.chat.configure(state=tk.DISABLED),
                                self._chat_write(
                                    "Video generation failed.\n"
                                    "Install moviepy for local generation:  pip install moviepy\n"
                                    "Or copy aria_studio.py to the ARIA folder\\modules\\", "error_msg")
                            ))
                    threading.Thread(target=_do_video_local, daemon=True).start()
            self._offer_intercept(
                text, f'create a video of "{prompt[:60]}"', _run_video)
            return

        # Report generation — gated: never fires on questions/pasted text
        if self._trigger_enabled("report") and self._hijackable_command(text) and any(
                p in tl for p in ["create a report","make a report","write a report",
                                   "generate a report","create a pdf","make a pdf",
                                   "create a presentation","make a powerpoint"]):
            fmt = "pdf"
            if "word" in tl or "docx" in tl: fmt = "word"
            if "powerpoint" in tl or "pptx" in tl or "presentation" in tl: fmt = "pptx"
            if "video" in tl: fmt = "video"
            self._chat_write(USER_NAME,"user_name"); self._chat_write(text,"user_msg")
            self._chat_write("ARIA","aria_name")
            self._chat_write(f"  Building {fmt.upper()} report — researching now...","thinking")
            threading.Thread(target=self._autonomous_report,
                           args=(text, fmt), daemon=True).start()
            return

        # Research / go online — route into the existing Research engine + tab
        if self._trigger_enabled("research") and any(
                p in tl for p in ["go online","search the web","look up","look this up",
                                   "do some research","find online","search for ",
                                   "find out about","what's the latest on","whats the latest on",
                                   "research "]):
            if self.research and self.research.ok:
                query = text
                for p in ["go online and research","go online and look up","go online and find",
                           "go online","search the web for","search the web","look this up",
                           "look up","do some research on","do some research","research",
                           "find online","find out about","google","search for",
                           "what's the latest on","whats the latest on","for me","please","can you"]:
                    query = re.sub(re.escape(p), "", query, flags=re.IGNORECASE).strip()
                query = query.strip(" ?.:!") or text
                self._chat_write(USER_NAME,"user_name"); self._chat_write(text,"user_msg")
                self._chat_write("ARIA","aria_name")
                self._chat_write("  Going online to research: " + query +
                                 " — see the Research tab for live progress.","aria_msg")
                try:
                    self._open_right_panel("Research")
                    self.research_input.delete(0,"end")
                    self.research_input.insert(0, query)
                    self._research_start()
                except Exception as e:
                    print(f"[ARIA] Research route error: {e}")
            else:
                self._chat_write(USER_NAME,"user_name"); self._chat_write(text,"user_msg")
                self._chat_write("ARIA","aria_name")
                self._chat_write("Research engine offline — install it with: pip install ddgs","error_msg")
            return

        # Self-expansion — explicit command with password
        tl_expand = text.lower().strip()
        if tl_expand.startswith("aria expand your capabilities to"):
            purpose = text[len("aria expand your capabilities to"):].strip()
            self._chat_write(USER_NAME,"user_name"); self._chat_write(text,"user_msg")
            self._initiate_expansion(purpose)
            return

        # ── UNIVERSAL HONESTY GATE ────────────────────────────────────────────
        # Before the LLM answers an action request, check whether ARIA really
        # has the capability. If she lacks an action skill, be honest and offer
        # to acquire it — never let the model claim it did something it can't.
        _honesty = self._capability_gate(text)
        if _honesty:
            self._chat_write(USER_NAME, "user_name"); self._chat_write(text, "user_msg")
            self._chat_write("ARIA", "aria_name")
            self._chat_write(_honesty, "aria_msg")
            return

        # Gap detection — propose expansion if ARIA can't do something
        if self.expander:
            gap = self.expander.detect_gap(text)
            if gap:
                # detect_gap may return a list of dicts, a bare dict, or a string;
                # propose() always expects a single dict — normalise here so a
                # type mismatch in aria_expansion.py never crashes the main thread.
                if isinstance(gap, list):
                    gap = gap[0] if gap else None      # list of dicts → take first dict
                elif isinstance(gap, str):
                    gap = {"capability": gap}          # bare string → wrap in dict
                try:
                    proposal = self.expander.propose(gap) if gap else None
                except Exception as _gap_err:
                    print(f"[ARIA] Gap proposal error: {_gap_err}")
                    proposal = None
                if proposal:
                    self._chat_write(USER_NAME,"user_name"); self._chat_write(text,"user_msg")
                    self._chat_write("ARIA","aria_name")
                    self._chat_write(proposal,"aria_msg")
                    return
        # Security: scan input for injection/attack patterns
        # Primary: aria_security engine; secondary: OSMP keyword manager
        blocked = False
        sec_msg = ""
        if self.security:
            scan = self.security.scan_input(text)
            if not scan["safe"]:
                blocked = True
                sec_msg = ("Security alert: injection attempt blocked.\n"
                           "Threat: " + scan.get("threat_type","unknown") + "\n"
                           "If this was genuine, please rephrase.")
        if not blocked:
            osmp_scan = self.osmp.scan(text)
            if not osmp_scan.get("safe", True):
                kw  = osmp_scan.get("keyword", "unknown")
                sev = osmp_scan.get("severity", "block")
                mt  = osmp_scan.get("match_type", "phrase")
                if sev == "block":
                    blocked = True
                    sec_msg = (f"⛔ OSMP blocked — pattern matched: \"{kw}\" [{mt}]\n"
                               f"If this was not an attack, disable or delete this entry\n"
                               f"in the Security tab → OSMP Pattern Database.")
                else:
                    # warn severity — log but allow through
                    self._log(f"OSMP WARN: keyword=\"{kw}\" type={mt} input={text[:80]}", "warn")
                    self._chat_write(f"⚠ OSMP warning: matched \"{kw}\" [{mt}] — logged.", "warn_msg")
        if blocked:
            self._chat_write("ARIA","aria_name")
            self._chat_write(sec_msg,"error_msg")
            return

        hits=self.mem.search(text,n=3)
        proj_ctx=self.projects.search_project(text,n=2)
        if hits or proj_ctx:
            self.history[0]={"role":"system","content":self._make_system_prompt(hits,proj_ctx)}
        self._chat_write(USER_NAME,"user_name"); self._chat_write(text,"user_msg")
        self.history.append({"role":"user","content":text}); self._log(USER_NAME,text)
        # Found live on 24/07/2026 testing video_grabber.py: when ARIA's
        # previous reply asked "confirm and I'll build it in one pass" and
        # the user just replied "yes, confirmed — build it", the NEXT
        # reply was just the same plan restated with "confirm and I'll
        # build it in one pass" again — a loop, since nothing in the
        # message told the model its own request had just been granted.
        # Detect that pattern and inject an invisible (chat-pane-silent,
        # model-context-only) nudge telling it to act now instead of
        # asking again.
        if (len(self.history) >= 2 and self.history[-2].get("role") == "assistant"
                and re.search(r"confirm and i.?ll build it|shall i (proceed|go ahead|confirm)"
                              r"|let me know (if|when) (you.?re ready|to proceed)"
                              r"|say (the word|go)\b",
                              self.history[-2].get("content","") or "", re.I)
                and re.match(r"^\s*(yes|yep|yeah|confirmed?|go ahead|do it|proceed|"
                             r"build it|ok|okay|sure)\b", text.strip(), re.I)):
            self.history.append({"role": "user",
                "content": "[The user just confirmed — this is a green light, "
                           "not a new question. Do not restate the plan or ask "
                           "to confirm again. Immediately produce the actual "
                           "change now: a SEARCH/REPLACE block if editing a "
                           "large known file, or the code directly otherwise. "
                           "No further questions.]"})
        # ── choose the model for THIS turn ────────────────────────────────────
        if self._pinned_model:
            self._turn_model = self._pinned_model
        else:
            try:
                self._turn_model = self.model_router.route_for(text)
                # Found live: a follow-up like "the other file has 583 lines,
                # you're giving me 10 at best" has no code/python/debug/etc
                # keyword, so route_for() sends it to the general chat model
                # right when the conversation most needs the coder model —
                # it's a correction on the code we JUST wrote. If the
                # previous ARIA turn contained a code block, stay on the
                # coder model for this reply regardless of this message's
                # own keywords.
                if self._last_reply_had_code:
                    self._turn_model = self.model_router.for_code()
                # Found live: "Update video_grabber.py to add the yt-dlp
                # argument needed to bypass Cloudflare's anti-bot challenge"
                # has zero code/python/debug/etc keywords in route_for()'s
                # regex, so a freshly-uploaded file got edited by the
                # general chat model (llama3.1:8b) instead of the coder
                # model — which is exactly the scenario where correct
                # SEARCH/REPLACE formatting matters most. Any turn where
                # there's a known reference file (upload still active /
                # being edited) should always use the coder model,
                # regardless of this message's own wording.
                if getattr(self, "_last_known_file", None):
                    # NEVER DOWNGRADE. This used to unconditionally call
                    # for_code_fast() (qwen2.5-coder:7b), which OVERRODE a
                    # for_code() (32b) decision route_for() had already
                    # made. Any turn with a reference file in play — which
                    # is most code work, since ARIA saves the files she
                    # writes — was therefore handled by the 7B model.
                    # Observed live on 04/08/2026: a timesheet generator
                    # request collapsed into an infinite repetition loop
                    # ("=SUM(T2:U31)", "=SUM(U2:V31)", "=SUM(V2:W31)" …)
                    # on the 7B, while the simpler CSV tool had succeeded
                    # on the 32B minutes earlier. Keep the fast model only
                    # for genuinely small follow-ups; never step down from
                    # a coder model that was already chosen.
                    _cur = str(self._turn_model or "")
                    if "coder" in _cur.lower():
                        pass                       # already on a coder — keep it
                    elif len(text) > 240:
                        self._turn_model = self.model_router.for_code()
                    else:
                        self._turn_model = self.model_router.for_code_fast()
            except Exception:
                self._turn_model = MODEL
        self._active_model = self._turn_model
        # warm on demand if not already (only matters for a switch)
        if self._turn_model not in self._warmed:
            self._warmed.add(self._turn_model)
        self.streaming=True; self.current_response=""
        self.send_btn.configure(state="disabled",text="  …  ",fg_color=BORDER,text_color=TEXT_DIM)
        self._status_show("THINKING", "Processing your request…")
        self._chat_write("ARIA","aria_name"); self._chat_write("  thinking...","thinking")
        threading.Thread(target=self._stream, daemon=True).start()

    def _stream(self):
        gen = self._stream_gen
        resp = None
        # Defensive: ensure a model is always set even if a code path reached
        # _stream without going through send_message's routing.
        _model = getattr(self, "_turn_model", None) or MODEL
        # Bounded copy for the actual request — self.history (the permanent,
        # saved record) is never touched. This is what stops the system
        # prompt at index 0 from being silently evicted by context-shifting
        # once a long session's full history would otherwise overflow num_ctx.
        _req_history = self._history_for_request()
        # Capability grounding: if this turn looks like a "can you / could
        # you do X" question, inject a ground-truth capability block from
        # aria_capabilities.py right before the user's turn. This is the
        # second, proactive half of the hallucination fix — the routing
        # fix (ModelRouter.route_for) picks a less-guessy model, this gives
        # that model real facts to answer from instead of priors. Returns
        # a NEW list; self.history and _req_history's caller are untouched
        # either way, so this can never corrupt the saved transcript.
        try:
            _last_user = next((m.get("content", "") for m in reversed(_req_history)
                                if m.get("role") == "user"), "")
            if _last_user:
                _req_history = aria_capabilities.inject_into_request(
                    _req_history, _last_user)
        except Exception as _cap_e:
            print(f"[ARIA] capability injection skipped: {_cap_e}")
        try:
            # connect timeout short, read timeout long: big models (qwen 32b)
            # can take minutes to cold-load. (connect, read) tuple.
            try:
                resp=requests.post(qwen_URL,
                    json={"model":_model,"messages":_req_history,"stream":True,
                          "options":OLLAMA_OPTIONS},
                    stream=True,timeout=(10, 600))
            except requests.exceptions.ReadTimeout:
                # Model likely still loading into RAM — tell the user, retry once
                self.token_queue.put(("token",
                    f"\n[{MODEL} is still loading into memory — large models "
                    f"can take a minute on first use. Retrying…]\n"))
                resp=requests.post(qwen_URL,
                    json={"model":_model,"messages":_req_history,"stream":True,
                          "options":OLLAMA_OPTIONS},
                    stream=True,timeout=(10, 900))
            if resp.status_code!=200:
                self.token_queue.put(("error",f"qwen error {resp.status_code}")); return
            # REPETITION GUARD (added 24/07/2026 — see OLLAMA_OPTIONS comment
            # above for the live failure this fixes). Tracked locally in this
            # thread, independent of self.current_response, so there's no
            # cross-thread race with the main-thread token consumer. Checked
            # roughly every 250 new characters rather than every token, to
            # keep the substring scan cheap over a long response.
            _local_buf = ""
            _last_check_len = 0
            for raw in resp.iter_lines():
                if not self.streaming or gen != self._stream_gen:
                    break          # user hit Stop / a new stream superseded this one
                if raw:
                    try:
                        chunk=json.loads(raw)
                        if "error" in chunk:
                            self.token_queue.put(("error",f"Model error: {chunk['error']}")); return
                        token=chunk.get("message",{}).get("content","")
                        if token:
                            self.token_queue.put(("token",token))
                            _local_buf += token
                            if len(_local_buf) - _last_check_len >= 250:
                                _last_check_len = len(_local_buf)
                                _tail = _local_buf[-400:]
                                # A 400-char verbatim chunk repeating earlier in
                                # the SAME response is not a coincidence (real
                                # code has some repeated boilerplate, but not
                                # 400 identical chars) — it's the model looping.
                                if len(_local_buf) > 900 and _tail in _local_buf[:-350]:
                                    self.token_queue.put(("token",
                                        "\n\n⚠️ STOPPED — my language model started "
                                        "repeating a block of text it had already "
                                        "written, instead of continuing new content. "
                                        "Cutting the response off here rather than "
                                        "let it loop. Ask me to continue from where "
                                        "this was cut if you still need the rest."))
                                    try:
                                        resp.close()
                                    except Exception:
                                        pass
                                    break
                        if chunk.get("done"): break
                    except json.JSONDecodeError: pass
        except requests.exceptions.ReadTimeout:
            self.token_queue.put(("error",
                f"{MODEL} didn't respond in time even after loading. It may be "
                f"too large for available RAM — try a smaller model "
                f"(llama3.1:8b) or close other apps.")); return
        except requests.exceptions.ConnectionError:
            self.token_queue.put(("error","Cannot reach Ollama — run: ollama serve")); return
        except Exception as e:
            self.token_queue.put(("error",str(e))); return
        finally:
            if resp is not None:
                try: resp.close()
                except Exception: pass
        # Only finalise normally if we weren't cancelled/superseded
        if gen == self._stream_gen and self.streaming:
            self.token_queue.put(("done",""))

    def _poll_tokens(self):
        try:
            while True:
                kind,data=self.token_queue.get_nowait()
                if kind=="token":
                    if not self.streaming:
                        continue        # discard late tokens after Stop
                    if self.current_response=="":
                        self.chat.configure(state=tk.NORMAL)
                        self.chat.delete("end-2l","end-1c")
                        self.chat.configure(state=tk.DISABLED)
                        self._status_show("STREAMING", "Generating response…")
                    self.current_response+=data; self._chat_token(data)
                elif kind=="error":
                    self.chat.configure(state=tk.NORMAL)
                    self.chat.delete("end-2l","end-1c")
                    self.chat.configure(state=tk.DISABLED)
                    self._chat_write(data,"error_msg"); self._stream_done()
                elif kind=="done": self._stream_done()
        except queue.Empty: pass
        self.after(30,self._poll_tokens)

    def _stream_done(self):
        self._status_hide()                              # ← hide activity strip
        self.chat.configure(state=tk.NORMAL)
        self.chat.insert(tk.END,"\n","aria_msg")
        self.chat.configure(state=tk.DISABLED)

        if self.current_response:
            # ── FABRICATION GUARD: catch hallucinated action claims ───────────
            _fab = self._check_fabrication(self.current_response)
            if _fab:
                # Found live on 24/07/2026 while ADDING new self-code-review
                # patterns to this guard: the correction message below was
                # hardcoded for exactly one fabrication category (fake 3D
                # model claims) — "No models were searched, downloaded or
                # loaded; no such tab exists" — and unconditionally called
                # _real_model_inventory(), which dumps a listing of real .glb/
                # .fbx files on disk. Every OTHER category this same guard
                # covers (audio, self-code-review, zip contents, date/log
                # fabrications...) would have shown that exact wrong text and
                # an irrelevant 3D-model file listing. The guard was firing
                # correctly; only the correction text was category-blind.
                # Categorise by the matched phrase so the correction actually
                # matches what was fabricated.
                _fab_l = _fab.lower()
                if _fab.startswith("[claim] "):
                    correction = (
                        "\n\n\u26a0\ufe0f FALSE CLAIM BLOCKED \u2014 my language model "
                        f"said it did something (\"{_fab[8:]}\"). It did not: model text "
                        "cannot run commands, install software or change settings, so "
                        "nothing was installed, run or changed. Disregard the message above.\n"
                        "To install a Python library, type exactly:  install library <name>  "
                        "(I test it in a sandbox first and report the real result).")
                    self._chat_write(correction, "error_msg")
                elif any(k in _fab_l for k in (
                        "model", "properties", "rotate", "zbrush",
                        "character creator", "body labs", "daz",
                        "turbosquid", "female body", "avatar")):
                    correction = (
                        "\n\n⚠️ FABRICATION DETECTED — my language model just claimed "
                        f"something that did not happen (matched: \"{_fab}\"). "
                        "No models were searched, downloaded or loaded; no such tab "
                        "exists. Disregard the message above.\n\n"
                        "Here is the verified truth:")
                    self._chat_write(correction, "error_msg")
                    self._real_model_inventory()
                elif any(k in _fab_l for k in (
                        "microphone", "audio", "recording", "playback",
                        "hear you", "headset")):
                    correction = (
                        "\n\n⚠️ FABRICATION DETECTED — my language model just claimed "
                        f"something about audio/microphone state that wasn't actually "
                        f"checked (matched: \"{_fab}\"). Disregard the message above.")
                    self._chat_write(correction, "error_msg")
                elif any(k in _fab_l for k in (
                        "reading my", "checking my", "codebase", "internal database",
                        "reviewing my", "the code", "my code")):
                    correction = (
                        "\n\n⚠️ FABRICATION DETECTED — my language model just claimed "
                        f"to be inspecting or checking its own code/database "
                        f"(matched: \"{_fab}\"). That didn't happen — there's no tool "
                        f"for me to read my own source file mid-conversation, and no "
                        f"internal database exists. Disregard the claim above.")
                    self._chat_write(correction, "error_msg")
                elif any(k in _fab_l for k in (
                        "installed version", "pinned version", "requirements.txt",
                        "documentation and online forums", "compatibility issue")):
                    correction = (
                        "\n\n⚠️ FABRICATION DETECTED — my language model just stated "
                        f"specific package/version numbers it has no way to check from "
                        f"a normal chat turn (matched: \"{_fab}\"). Those numbers were "
                        "invented, not verified — disregard them. There is no live tool "
                        "here to query pip or the filesystem; ask me to write a script "
                        "that checks it, or check it yourself.")
                    self._chat_write(correction, "error_msg")
                else:
                    correction = (
                        "\n\n⚠️ FABRICATION DETECTED — my language model just claimed "
                        f"something that did not happen (matched: \"{_fab}\"). "
                        "Disregard the message above.")
                    self._chat_write(correction, "error_msg")
                # Replace the lie in history so the model doesn't build on it
                self.history.append({"role": "assistant",
                    "content": "[Previous response was flagged as fabricated and "
                               "shown to the user with a correction.]"})
                self._log("ARIA", f"[FABRICATION BLOCKED: {_fab}]")
                self._save_session()
            else:
                self.history.append({"role":"assistant","content":self.current_response})
                self._log("ARIA",self.current_response)
                self._save_session()
                # which model answered this turn (subtle indicator)
                try:
                    tag = ("📌 " if self._pinned_model else "🔀 ") + \
                          getattr(self, "_active_model", MODEL)
                    self._chat_write(f"  〔{tag}〕", "thinking")
                except Exception:
                    pass

            # Large-file surgical edit: if this reply contains SEARCH/REPLACE
            # block(s) against a known reference file, apply them in Python
            # and skip the full-file code-block path below for this reply
            # (the SEARCH/REPLACE markers themselves would get treated as a
            # tiny "complete file" and correctly rejected by the stub guard,
            # which is confusing when the edit actually succeeded above).
            # Everything AFTER code-detection (TTS, hallucination checks,
            # etc.) still needs to run either way, so this is a flag, not
            # an early return.
            # Found live on 24/07/2026: an uncaught exception inside this
            # call (that specific case is now fixed, but this is cheap
            # insurance against the next one) used to kill everything after
            # it on this thread — file saved, but no confirmation, no TTS,
            # no hallucination check, nothing. Never let this call take the
            # rest of the turn down with it.
            try:
                sr_handled = bool(self._apply_search_replace_edit(self.current_response))
            except Exception as e:
                self._chat_write(f"EDIT: internal error applying SEARCH/REPLACE — {e}", "error_msg")
                sr_handled = False
            if sr_handled:
                self._last_reply_had_code = True
                clean = []

            # Code detection: save every block as a complete file + badge in chat
            if not sr_handled:
                blocks = re.findall(r"```(\w+)?\n?([\s\S]*?)```", self.current_response)
                clean  = [(l.strip() or "text", c.strip()) for l, c in blocks if c.strip()]
                self._last_reply_had_code = bool(clean)
            if clean:
                # Show the last block in the Code tab (syntax-highlighted viewer)
                lang, code = clean[-1]
                self._code_show(lang, code)

                # ── STUB / TRUNCATION GUARD — check before treating this as
                # a finished, saved file. See _check_stub_code() above.
                _stub = self._check_stub_code(code)
                _gate_failed = False
                # EXECUTION GATE — a file that will not import or whose CLI
                # dies is not "written", whatever it looks like. Runs only on
                # Python and only when the stub guard already passed.
                if not _stub and lang.lower() in ("python", "py"):
                    _broke = self._smoke_test_python(
                        code, getattr(self, "_last_user_msg", "") or "")
                    if _broke:
                        # SELF-SUFFICIENCY: do not stop at the error and wait
                        # for the user — repair it now, autonomously.
                        self._chat_write(
                            f"⛔ My file failed when I ran it:\n"
                            f"{_broke.splitlines()[-1][:160]}\n"
                            f"Repairing it myself…", "error_msg")
                        self._log("ARIA", f"[EXEC GATE BLOCKED: {_broke[:200]}]")
                        _req = getattr(self, "_last_user_msg", "") or ""
                        _fixed, _n, _err = self._auto_repair_code(
                            code, _broke, _req)
                        if _fixed is not None:
                            # swap the repaired file into the normal save
                            # path below as if it were the original reply
                            code = _fixed
                            clean = clean[:-1] + [(lang, _fixed)]
                            self._code_show(lang, _fixed)
                            self.history.append({"role": "assistant",
                                "content": "[My first file failed at runtime. "
                                           "I ran it, read the traceback, and "
                                           "repaired it myself in " + str(_n) +
                                           " attempt(s). The saved file is the "
                                           "corrected version:]\n```python\n"
                                           + _fixed + "\n```"})
                            self._chat_write(
                                f"🔧 Fixed it myself in {_n} attempt(s) — the "
                                f"corrected file passed the execution gate "
                                f"and is saved below.", "code_notice")
                            self._log("ARIA", f"[SELF-REPAIR OK after {_n}]")
                        else:
                            self._chat_write(
                                f"⛔ CODE DID NOT RUN — I tried "
                                f"{self._AUTO_REPAIR_MAX} repairs myself and "
                                f"it still fails:\n{_err}\n\nNothing was "
                                f"saved. Tell me to try a different approach "
                                f"or give me more context.", "error_msg")
                            self.history.append({"role": "assistant",
                                "content": "[I produced a file, ran it, and it "
                                           "failed. I attempted " + str(_n) +
                                           " self-repairs; every attempt still "
                                           "failed the execution gate. Last "
                                           "real error:\n" + str(_err) +
                                           "\nNothing was saved. I must try a "
                                           "genuinely different approach, not "
                                           "the same file again.]"})
                            self._log("ARIA", f"[SELF-REPAIR FAILED: {str(_err)[:200]}]")
                            _gate_failed = True
                        self._save_session()
                if _stub:
                    self._stub_strike_count += 1
                    ref = getattr(self, "_last_known_file", None)
                    ref_note = (f' The reference file is still '
                               f'"{ref["filename"]}" ({ref["lines"]} lines) — '
                               f'ARIA has not replaced it.' if ref else '')
                    self._chat_write(
                        f"⚠️ INCOMPLETE FILE — this reply looks like a "
                        f"partial rewrite, not a complete file: {_stub}. "
                        f"It has NOT been saved as a finished file.{ref_note} "
                        f"Tell ARIA to reproduce the ENTIRE file with your "
                        f"changes folded in — every original line preserved, "
                        f"no \"rest unchanged\" placeholders.",
                        "error_msg")
                    self.history.append({"role": "assistant",
                        "content": "[Previous code reply was flagged as an "
                                   "incomplete/truncated stub, not a real "
                                   "complete file, and was NOT saved as "
                                   "finished. Shown to the user as a warning "
                                   "instead of a success badge. Do not claim "
                                   "this file is done.]"})
                    self._log("ARIA", f"[STUB CODE BLOCKED: {_stub}]")
                    self._save_session()
                    # Two strikes on truncated/stub code → stop trusting
                    # whatever model produced it and pin the best installed
                    # coder model for the rest of the session. Mirrors the
                    # same "2 strikes → escalate" rule used in aria_agent.py.
                    if (self._stub_strike_count >= 2
                            and not self._pinned_model):
                        try:
                            best_coder = self.model_router.for_code()
                        except Exception:
                            best_coder = MODEL
                        self._pinned_model = best_coder
                        self._stub_strike_count = 0
                        self._chat_write(
                            f"🔀 Auto-escalating to {best_coder} after 2 "
                            f"incomplete/truncated file replies in a row. "
                            f"Pinned for the rest of this session — type "
                            f"\"auto\" to release the pin and resume "
                            f"automatic routing.",
                            "code_notice")
                elif not _gate_failed:
                    self._stub_strike_count = 0
                    # Extension map
                    EXT = {"python":"py","javascript":"js","html":"html","css":"css",
                           "bash":"sh","shell":"sh","sql":"sql","json":"json",
                           "typescript":"ts","text":"txt","txt":"txt"}
                    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

                    # Save ALL blocks — if only one, name it cleanly; if many, index them
                    saved_paths = []
                    for i, (blang, bcode) in enumerate(clean):
                        ext  = EXT.get(blang.lower(), "txt")
                        fname = _aria_pick_filename(bcode, ext, self.history, DOWNLOADS_DIR,
                                                    None if len(clean) == 1 else i)
                        while any(os.path.basename(sp[2]) == fname for sp in saved_paths):
                            fname = fname.replace("." + ext, "_x." + ext)
                        fpath = os.path.join(DOWNLOADS_DIR, fname)
                        try:
                            with open(fpath, "w", encoding="utf-8") as _f:
                                _f.write(bcode)
                            saved_paths.append((blang, bcode, fpath))
                        except Exception as _e:
                            print(f"[ARIA] Code save error: {_e}")

                    # Chat notice + download badge for each saved file
                    total_lines = sum(len(c.splitlines()) for _, c, _ in saved_paths)
                    self._chat_write(
                        f"↗  Code written ({lang.upper()}  ·  {total_lines} lines) "
                        f"— Code tab updated  ·  {len(saved_paths)} file(s) saved",
                        "code_notice")
                    for blang, bcode, fpath in saved_paths:
                        self._chat_write_download_badge(fpath, blang, len(bcode.splitlines()))

                    # A genuinely accepted complete file becomes the new
                    # reference for the next amendment in this thread, so
                    # chained edits keep raising the bar instead of resetting
                    # it to whatever the upload originally was.
                    if saved_paths:
                        self._last_known_file = {
                            "filename": os.path.basename(saved_paths[-1][2]),
                            "lines": len(saved_paths[-1][1].splitlines()),
                            "content": saved_paths[-1][1],
                            "path": saved_paths[-1][2]}

                    # Sandbox staging
                    if self._sandbox_task:
                        self.sandbox.stage(self._sandbox_task, clean[-1][1], self._sandbox_task)
                        self._sandbox_task = ""
                        self._chat_write("↗  Module staged in Sandbox for your review", "code_notice")
                    # _code_show() (called above at the top of this branch)
                    # already opens the right panel itself now. The redundant
                    # delayed self.after(700, ...) re-open call that used to
                    # sit here re-gridded the same frame after it was already
                    # correctly rendered, blanking the tab content — same bug
                    # and same fix as the SEARCH/REPLACE path above. Removed.

            # Image search (only if no code)
            if not clean and not sr_handled and self._should_show_images(self._last_user_msg,self.current_response):
                query=self._extract_image_query(self._last_user_msg)
                if query:
                    self._chat_write(f"  Searching images: {query}...","image_header")
                    threading.Thread(target=self._fetch_and_display_images,args=(query,),daemon=True).start()

            # TTS (only if voice was used)
            if self.voice.was_voice:
                self.voice.speak(self.current_response)
                self.voice.was_voice=False  # Reset until next voice input

            # ── Render-offer detection → prime pending state ──────────────────
            _rl = self.current_response.lower()
            _OFFER_PATS = [
                "would you like me to proceed with rendering",
                "would you like me to render",
                "shall i render", "proceed with rendering",
                "want me to render", "would you like me to generate",
                "would you like me to create the video",
                "like me to render", "ready to render", "say yes",
                # additional offer phrasings the LLM uses
                "would you like to:", "would you like to:\n",
                "review and modify the animation",
                "proceed with finalizing the animation",
                "export the animation as a standalone",
            ]
            if any(p in _rl for p in _OFFER_PATS):
                if not self._pending_video_prompt:
                    self._pending_video_prompt = self._last_user_msg or "animation"

            # ── Hallucination detector — catch fake renders/imports ───────────
            _FAKE_PATS = [
                # previously caught
                "sample animation rendered", "animation rendered",
                "file format: mp4", "render time:", "file size:",
                "model imported", "female avatar",
                "jumping motion settings", "walk cycle", "run cycle",
                # newly observed in screenshot (fake progress + fake tab reference)
                "animation rendered:**",       # bold markdown variant
                "**animation rendered",        # bold markdown prefix
                "completed 60%", "completed 80%", "completed 100%",
                "* completed",                 # asterisk-prefixed fake progress lines
                "sandbox > studio > output",   # non-existent tab path
                "available for review in the **sandbox",
                "available for review in the **",
                "now available for review",
                "3d model", "scene environment",
                "imported the 3d", "set up the scene",
            ]
            if any(p in _rl for p in _FAKE_PATS):
                _real_file_found = False
                # Guard 1: if a real render completed within the last 5 minutes,
                # the user is asking a follow-up question — not hallucinating.
                # This prevents the correction from re-firing on messages like
                # "whats that?" sent after the video was already shown.
                if time.time() - self._last_real_render_time < 300:
                    _real_file_found = True
                # Guard 2: a fresh MP4 exists on disk (original 60 s window)
                if not _real_file_found:
                    pass  # fall through to disk check below
                for _vd in [LocalVideoGenerator.STUDIO_DIR, LocalVideoGenerator.STUDIO_DIR_ALT]:
                    if _real_file_found: break
                    if not os.path.isdir(_vd):
                        continue
                    for _fn in os.listdir(_vd):
                        if _fn.endswith(".mp4"):
                            _age = (datetime.datetime.now() -
                                    datetime.datetime.fromtimestamp(
                                        os.path.getmtime(os.path.join(_vd, _fn))
                                    )).total_seconds()
                            if _age < 60:
                                _real_file_found = True
                                break
                if not _real_file_found:
                    self.after(300, self._correct_hallucinated_render)

        self.streaming=False; self.current_response=""
        self.send_btn.configure(state="normal",text="▶  SEND",fg_color=CYAN,text_color=BG_MAIN)
        self.input_box.focus()

    def _correct_hallucinated_render(self):
        """Called when ARIA's response claimed a video/import completed but no
        MP4 was written. Posts an HONEST correction only — it must NEVER start
        a render itself. (Auto-rendering here was triggering unwanted videos
        from uploads when the LLM merely mentioned '3d model' etc.)"""
        self._chat_write("ARIA", "aria_name")
        self._chat_write(
            "⚠ Correction: I did not actually render or import anything just "
            "then — no file was written. I only generate a video when you "
            "explicitly ask (\"make … wave/dance\", \"show/render <model>\"). "
            "If you'd like a render, tell me what and I'll do it.",
            "warn_msg")
        return

    def _DISABLED_old_correct_hallucinated_render(self):
        """Retired — auto-rendering from this path caused unwanted videos.
        Kept only so any stale reference doesn't crash; does nothing."""
        return
        # --- original logic retired below (never executes) ---
        _dead = '''
        Called when ARIA's response claimed a video/import was completed but no
        corresponding MP4 was written to studio_output within the last 60 seconds.

        1. Infers the best render prompt from the hallucinated response + conversation.
        2. Detects which real assets are needed (music, character sprites, backgrounds).
        3. If complex assets are needed, asks the user for internet consent first.
        4. Otherwise falls back to a direct primitive render immediately.
        """
        # ── Cooldown: don't re-correct within 120 s of a successful render ──
        # Prevents the loop where every follow-up message re-triggers this if
        # the LLM keeps hallucinating about the same project.
        if time.time() - self._last_real_render_time < 300:
            return

        # ── Step 1: infer a useful prompt ────────────────────────────────────
        _prompt = self._pending_video_prompt or self._last_user_msg or "ARIA animation"
        self._pending_video_prompt = None

        _last_aria = next(
            (m["content"].lower() for m in reversed(self.history)
             if m["role"] == "assistant"), ""
        )
        _user_req  = (_last_user := next(
            (m["content"].lower() for m in reversed(self.history)
             if m["role"] == "user"), ""))

        _MOTION_MAP = [
            ("jump",    "jumping figure animation"),
            ("walk",    "walking figure animation"),
            ("run",     "running figure animation"),
            ("danc",    "dancing animation"),
            ("spin",    "spinning sphere animation"),
            ("rotat",   "rotating cube animation"),
            ("sphere",  "spinning sphere"),
            ("cube",    "rotating cube"),
            ("torus",   "spinning torus animation"),
            ("sunset",  "sunset animation"),
            ("female",  "animated figure silhouette"),
            ("avatar",  "animated figure silhouette"),
            ("model",   "animated figure silhouette"),
            ("animat",  "ARIA animation"),
        ]
        for kw, inferred in _MOTION_MAP:
            if kw in _last_aria:
                _prompt = inferred
                break

        # ── Step 2: detect what real assets the request needs ─────────────────
        _combined = (_last_aria + " " + _user_req).lower()
        _resources_needed = []

        _MUSIC_KEYWORDS = ["music", "song", "audio", "sound", "track", "beat",
                            "background music", "dancing", "dance"]
        _CHARACTER_KEYWORDS = ["female", "woman", "girl", "character", "avatar",
                                "person", "human", "dancer", "figure", "model",
                                "rig", "skeleton"]
        _BACKGROUND_KEYWORDS = ["background", "scene", "environment", "landscape",
                                 "stage", "room", "floor"]

        if any(k in _combined for k in _MUSIC_KEYWORDS):
            _resources_needed.append("background music (CC0 audio track)")
        # Sprite overlay removed — the 3D renderer in aria_studio.py handles
        # humanoid/character requests natively now (procedural FK or real GLB).
        if any(k in _combined for k in _BACKGROUND_KEYWORDS):
            _resources_needed.append("background texture / scene image (CC0)")

        # ── Step 3: if real assets needed → ask for internet consent ──────────
        if _resources_needed:
            self._pending_internet_render = _prompt
            self._pending_resource_types  = _resources_needed

            _res_list = "\n".join(f"  •  {r}" for r in _resources_needed)
            self._chat_write("ARIA", "aria_name")
            self._chat_write(
                f"⚠  Correction: that render didn't actually happen — no MP4 was "
                f"written to the Studio folder.\n\n"
                f"My built-in engine renders animated primitives (cube / sphere / torus),"
                f" so it can't produce a real '{_prompt}' from scratch.\n\n"
                f"🌐  However, I can download the missing resources and use them:\n"
                f"{_res_list}\n\n"
                f"All sources are free and openly licensed (CC0 / public domain).\n\n"
                f"Type  yes  to let me download them and render properly, or\n"
                f"type  no   and I'll render what I can with built-in shapes now.",
                "error_msg"
            )
            return   # wait for user consent — handled in send_message

        # ── Step 4: no real assets needed → render primitives immediately ─────
        self._do_primitive_render(_prompt)
        '''  # end retired logic

    def _do_primitive_render(self, prompt: str):
        """Dispatch the built-in primitive video generator (no internet needed)."""
        _ve = self.vidcreate if self.vidcreate else self.local_vidgen
        self._chat_write("ARIA", "aria_name")
        self._chat_write(
            f"Starting a real render now → \"{prompt}\"\n"
            f"This takes ~15-30 s. The file will appear in the Studio tab when done.",
            "error_msg"
        )
        def _auto_render(p=prompt, ve=_ve):
            try:
                path = ve.generate(p)
            except Exception as e:
                print(f"[ARIA] Auto-correction render error: {e}"); path = None
            if path and os.path.exists(path):
                self.after(0, lambda fp=path: self._show_video_result(fp))
            else:
                self.after(0, lambda: self._chat_write(
                    "Auto-render failed — check the console for details.\n"
                    "Try: 'make a video of a spinning sphere' to test the engine directly.",
                    "error_msg"))
        threading.Thread(target=_auto_render, daemon=True).start()

    def _download_render_resources(self, prompt: str, resource_types: list) -> dict:
        """
        Acquire free CC0 assets needed for a richer render.
        Strategy: generate locally first (always works offline),
        then optionally try a network source as an upgrade.
        Returns a dict:  {"audio": path_or_None}
        """
        import urllib.request as _urlreq

        os.makedirs(DOWNLOADS_DIR, exist_ok=True)
        result = {"audio": None}

        # ── Music ──────────────────────────────────────────────────────────────
        _MUSIC_NEEDED = any("music" in r or "audio" in r for r in resource_types)
        if _MUSIC_NEEDED:
            _wav = os.path.join(DOWNLOADS_DIR, "aria_music_chords.wav")

            # Generate Am→F→C→G chord-progression WAV locally — no network needed.
            # Sounds far better than a plain sine tone and always succeeds.
            if not os.path.exists(_wav):
                try:
                    import wave, struct, math
                    _sr = 22050
                    _CHORDS = [
                        [220.0, 261.6, 329.6],   # Am (A3 C4 E4)
                        [174.6, 220.0, 261.6],   # F  (F3 A3 C4)
                        [261.6, 329.6, 392.0],   # C  (C4 E4 G4)
                        [196.0, 246.9, 293.7],   # G  (G3 B3 D4)
                    ]
                    _chord_dur = _sr * 2   # 2 s per chord → 8 s total
                    _samples = []
                    for freqs in _CHORDS:
                        for i in range(_chord_dur):
                            env = min(1.0, i / 2000) * max(0.0, 1 - i / (_chord_dur * 0.9))
                            s   = sum(math.sin(2 * math.pi * f * i / _sr) for f in freqs)
                            _samples.append(int(10000 * env * s / len(freqs)))
                    with wave.open(_wav, "w") as wf:
                        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(_sr)
                        wf.writeframes(struct.pack(f"<{len(_samples)}h", *_samples))
                    print(f"[ARIA] Chord progression generated: {_wav}")
                except Exception as e:
                    print(f"[ARIA] Local audio error: {e}")

            result["audio"] = _wav if os.path.exists(_wav) else None

            # Optional network upgrade — only tried if local generation failed
            if not result["audio"]:
                for name, url in [
                    ("ia_track", "https://archive.org/download/200WavFiles/001.wav"),
                ]:
                    _dst = os.path.join(DOWNLOADS_DIR, f"aria_music_{name}.wav")
                    if os.path.exists(_dst) and os.path.getsize(_dst) > 10_000:
                        result["audio"] = _dst; break
                    try:
                        print(f"[ARIA] Trying network music: {url}")
                        _req = _urlreq.Request(url, headers={"User-Agent": "ARIA/7.0"})
                        with _urlreq.urlopen(_req, timeout=15) as resp,                              open(_dst, "wb") as f:
                            f.write(resp.read())
                        if os.path.getsize(_dst) > 10_000:
                            result["audio"] = _dst; break
                    except Exception as e:
                        print(f"[ARIA] Network music failed: {e}")

        return result


    def _render_with_resources(self, prompt: str, res: dict) -> str:
        """
        Generate a video using downloaded/generated CC0 resources.

        ``res`` is the dict returned by _download_render_resources:
            {"audio": path_or_None}

        Workflow:
          1. Call the video engine with the audio track (if any).
          2. Return the final MP4 path, or "" on failure.
        """
        audio_path  = res.get("audio")

        # ── Choose engine ────────────────────────────────────────────────────
        # Prefer the external VideoCreator (vidcreate) when available, but
        # aria_studio.VideoCreator.generate() may not accept audio_path.
        # local_vidgen always supports audio_path, so route to it when needed.
        import inspect as _inspect
        if self.vidcreate is not None:
            _ve = self.vidcreate
            _ve_supports_audio = "audio_path" in _inspect.signature(_ve.generate).parameters
        elif self.local_vidgen is not None:
            _ve = self.local_vidgen
            _ve_supports_audio = True
        else:
            print("[ARIA] _render_with_resources: no video engine available")
            return ""

        # ── Step 1: base video ───────────────────────────────────────────────────
        try:
            if audio_path and _ve_supports_audio:
                path = _ve.generate(prompt, audio_path=audio_path)
            elif audio_path and not _ve_supports_audio and self.local_vidgen is not None:
                # External engine cannot carry audio — use local_vidgen
                print("[ARIA] Switching to local_vidgen for audio support")
                path = self.local_vidgen.generate(prompt, audio_path=audio_path)
            else:
                path = _ve.generate(prompt)
        except Exception as e:
            print(f"[ARIA] _render_with_resources generate error: {e}")
            return ""

        if not path or not os.path.exists(path):
            print("[ARIA] _render_with_resources: generator returned no file")
            return ""

        return path

    def _poll_research(self):
        try:
            while True:
                item=self.research_queue.get_nowait()
                if item[0]=="progress": self._progress_write(item[1],item[2])
                elif item[0]=="done":
                    self._progress_write("DONE",f"Complete — {len(item[1])} finding(s)")
                    self._progress_write("INFO","─"*40)
                    self._findings_show(item[1]); self._open_right_panel("Research")
                    self._research_run_next()
        except queue.Empty: pass
        self.after(80,self._poll_research)

    # ── Persistence ───────────────────────────────────────────────
    def _session_to_memory(self):
        turns=[m for m in self.history if m["role"]=="user"]
        if len(turns)<2: return
        topics="; ".join(t["content"][:100] for t in turns[:5])
        self.mem.store(f"Session {self.session_start.strftime('%d %b %Y')}: {USER_NAME} discussed — {topics}",
            project=self.projects.current,kind="session_summary")

    def _save_session(self):
        try:
            data={"session_id":self.session_start.strftime("%Y%m%d_%H%M%S"),
                "session_start":self.session_start.isoformat(),"user":USER_NAME,
                "model":MODEL,"project":self.projects.current,
                "conversation":[m for m in self.history if m["role"]!="system"]}
            with open(self.session_file,"w",encoding="utf-8") as f:
                json.dump(data,f,indent=2,ensure_ascii=False)
            # Mirror into the SQLite store (catalogue + resume) — but never
            # for a session with no real (user-authored) content, so empty
            # "(empty session)" rows never get created in the first place.
            has_content = any(
                t.get("role") == "user" and t.get("content", "").strip()
                for t in data["conversation"])
            if self.store and has_content:
                try:
                    self.store.save_session(
                        self.current_session_id,
                        self.current_session_project or self.projects.current,
                        data["conversation"],
                        started_at=self.session_start.isoformat(),
                        model=MODEL)
                except Exception as e:
                    print(f"[ARIA] Store save: {e}")
            elif self.store:
                # Nothing worth keeping — make sure no stale empty row for
                # this session id lingers in the catalogue either.
                try:
                    self.store.delete_session(self.current_session_id)
                except Exception:
                    pass
            if self.store:
                try:
                    if hasattr(self,"hist_list"):
                        self._history_refresh()
                except Exception:
                    pass
            # Write self-programming log entry so folder is never empty
            sp_path=os.path.join(SELF_PROG_DIR,
                f"sp_{self.session_start.strftime('%Y%m%d')}.log")
            ts=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            turns=[m for m in self.history if m["role"]!="system"]
            with open(sp_path,"a",encoding="utf-8") as f:
                f.write(f"[{ts}] SESSION {self.session_start.strftime('%H%M%S')} "
                        f"proj={self.projects.current} turns={len(turns)} "
                        f"model={MODEL}\n")
        except Exception as e: print(f"[ARIA] Save: {e}")

    def _log(self,role,content):
        try:
            path=os.path.join(LOGS_DIR,f"aria_{self.session_start.strftime('%Y%m%d')}.log")
            # Self-heal: if an external launcher wrote this log as UTF-16
            # (Windows .vbs/PowerShell redirection defaults to UTF-16 LE,
            # which renders as CJK mojibake), rewrite it as clean UTF-8 once.
            self._ensure_log_utf8(path)
            ts=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(path,"a",encoding="utf-8") as f:
                f.write(f"[{ts}] {role.upper()}: {content[:300]}{'...' if len(content)>300 else ''}\n")
        except Exception as e: print(f"[ARIA] Log: {e}")

    def _ensure_log_utf8(self, path: str):
        """Convert a UTF-16/BOM log to UTF-8 in place (runs once per file)."""
        if getattr(self, "_log_utf8_checked", None) == path:
            return
        self._log_utf8_checked = path
        try:
            if not os.path.exists(path) or os.path.getsize(path) == 0:
                return
            with open(path, "rb") as f:
                head = f.read(4)
            # UTF-16 LE/BE BOM, or no-BOM UTF-16 (every other byte is 0x00)
            is_utf16 = head[:2] in (b"\xff\xfe", b"\xfe\xff")
            if not is_utf16:
                with open(path, "rb") as f:
                    sample = f.read(200)
                if sample and sample.count(b"\x00") > len(sample) // 4:
                    is_utf16 = True
            if is_utf16:
                with open(path, "rb") as f:
                    raw = f.read()
                for enc in ("utf-16", "utf-16-le", "utf-16-be"):
                    try:
                        text = raw.decode(enc)
                        break
                    except UnicodeDecodeError:
                        text = None
                if text is not None:
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(text)
                    print(f"[ARIA] Converted log {os.path.basename(path)} "
                          f"from UTF-16 to UTF-8")
        except Exception as e:
            print(f"[ARIA] Log encoding check: {e}")

    # ── Vision and Studio helpers ─────────────────────────────────────────────
    def _extract_image_prompt(self, text):
        """Pull the image subject out of any phrasing, e.g.
        'compile a jpg showing me a forest' -> 'a forest'."""
        t = text.strip(); low = t.lower()
        for conn in [" showing me ", " showing ", " depicting ", " that shows ",
                     " image of ", " picture of ", " photo of an ", " photo of ",
                     " drawing of ", " illustration of ", " render of ",
                     " of a ", " of an ", " with ", " featuring "]:
            i = low.find(conn)
            if i != -1:
                sub = t[i + len(conn):].strip(" .?!\"'")
                if sub:
                    return sub
        cleaned = re.sub(
            r"\b(please|can you|could you|i want|i'd like|generate|create|make|compile|produce|"
            r"draw|design|paint|render|show me|give me|me|a|an|the|image|picture|photo|photograph|"
            r"jpg|jpeg|png|drawing|illustration|artwork|graphic|wallpaper|of|for)\b",
            "", low, flags=re.I)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" .?!\"'")
        return cleaned or t

    def _show_generated_image(self, path: str, prompt: str):
        """Display a generated image inline in chat."""
        self.chat.configure(state=tk.NORMAL)
        self.chat.delete("end-2l","end-1c")
        self.chat.configure(state=tk.DISABLED)
        if PIL_OK and os.path.exists(path):
            try:
                img   = Image.open(path)
                w, h  = img.size
                max_w = 400
                if w > max_w:
                    img = img.resize((max_w, int(h * max_w / w)), Image.LANCZOS)
                photo = ImageTk.PhotoImage(img)
                self.image_cache.append(photo)
                self.chat.configure(state=tk.NORMAL)
                self.chat.insert(tk.END, f"\n  Generated: {(prompt[:60] + '…') if len(prompt) > 60 else prompt}\n","image_header")
                self.chat.insert(tk.END, "  ")
                self.chat.image_create(tk.END, image=photo, padx=6, pady=6)
                self.chat.insert(tk.END, "\n")
                self._insert_link(path, f"  ↗  Open full image: {os.path.basename(path)}")
                self.chat.insert(tk.END, "\n\n","aria_msg")
                self.chat.configure(state=tk.DISABLED)
                self.chat.see(tk.END)
            except Exception as e:
                self._chat_write(f"Image saved to {path} (could not display inline: {e})","aria_msg")
        else:
            self._chat_write(f"Image saved to: {path}","aria_msg")

    def _show_video_result(self, path: str):
        """Display a generated video result in chat with an open link."""
        # Record when a real render completes — suppresses hallucination re-correction
        self._last_real_render_time = time.time()
        # Remove the "thinking…" line
        self.chat.configure(state=tk.NORMAL)
        self.chat.delete("end-2l", "end-1c")
        self.chat.configure(state=tk.DISABLED)
        if not path or not os.path.exists(path):
            self._chat_write("Video generation failed — file not found.", "error_msg")
            return
        # Try to show a thumbnail frame via PIL / moviepy
        thumb_shown = False
        try:
            if MOVIEPY_OK and PIL_OK:
                clip = mpy.VideoFileClip(path)
                frame_arr = clip.get_frame(min(1.0, clip.duration * 0.1))
                clip.close()
                from PIL import Image as _PI, ImageTk as _IT
                import numpy as _np
                img   = _PI.fromarray(frame_arr.astype("uint8"), "RGB")
                max_w = 400
                w, h  = img.size
                if w > max_w:
                    img = img.resize((max_w, int(h * max_w / w)), _PI.LANCZOS)
                photo = _IT.PhotoImage(img)
                self.image_cache.append(photo)
                self.chat.configure(state=tk.NORMAL)
                self.chat.insert(tk.END, "\n  ▶  Video generated:\n", "image_header")
                self.chat.insert(tk.END, "  ")
                self.chat.image_create(tk.END, image=photo, padx=6, pady=6)
                self.chat.insert(tk.END, "\n")
                self.chat.configure(state=tk.DISABLED)
                thumb_shown = True
        except Exception as te:
            print(f"[ARIA] Video thumbnail error: {te}")

        if not thumb_shown:
            self._chat_write("  ▶  Video generated:", "image_header")

        size_mb = os.path.getsize(path) / (1024 * 1024)
        self._chat_write(
            f"  File: {os.path.basename(path)}  ({size_mb:.1f} MB)\n"
            f"  Location: {os.path.dirname(path)}", "aria_msg")
        self._insert_link(path, f"  ↗  Open video: {os.path.basename(path)}")
        # ── ⬇ Save-As button ────────────────────────────────────────────
        self.chat.configure(state=tk.NORMAL)
        _btn_frame = tk.Frame(self.chat, bg=self.chat.cget("background"))
        _save_btn  = ctk.CTkButton(
            _btn_frame,
            text="⬇  Save As…",
            width=120, height=28,
            font=ctk.CTkFont(size=12),
            fg_color="#1a6b8a", hover_color="#C96442", text_color="#ffffff",
            corner_radius=5,
            command=lambda p=path: self._studio_save_as(p, os.path.basename(p)),
        )
        _save_btn.pack(padx=4, pady=4)
        self.chat.window_create(tk.END, window=_btn_frame)
        self.chat.insert(tk.END, "\n\n", "aria_msg")
        self.chat.configure(state=tk.DISABLED)
        self.chat.see(tk.END)

    def _do_local_video(self, prompt: str, audio_path: str = None):
        """Fire local video generator from the main thread (called via self.after)."""
        self._chat_write(
            f"  Studio generator failed — falling back to local engine...", "thinking")
        def _thread():
            path = self.local_vidgen.generate(prompt, audio_path=audio_path)
            if path and os.path.exists(path):
                self.after(0, lambda fp=path: self._show_video_result(fp))
            else:
                self.after(0, lambda: self._chat_write(
                    "Local video generation also failed.\n"
                    "Install moviepy:  pip install moviepy\n"
                    "Or copy aria_studio.py to the ARIA folder\\modules\\", "error_msg"))
        threading.Thread(target=_thread, daemon=True).start()

    def _autonomous_report(self, request: str, fmt: str):
        """Run autonomous research and generate a report."""
        import re as _re
        # Extract topic from request
        topic = request
        for p in ["create a report on","make a report on","write a report on",
                  "generate a report on","create a pdf on","make a pdf on",
                  "create a presentation on","make a powerpoint on","about"]:
            topic = topic.lower().replace(p,"").strip()

        # Research the topic
        findings = []
        if self.research.ok:
            rq = queue.Queue()
            self.research.run_task(topic, rq)
            while True:
                try:
                    item = rq.get(timeout=180)
                    if item[0] == "done":
                        findings = item[1]
                        break
                except:
                    break

        # Build report content
        content = {"Overview": f"Research report on: {topic}"}
        if findings:
            for i, f in enumerate(findings[:6], 1):
                content[f"Source {i}: {f['title'][:50]}"] = f["summary"]
        else:
            content["Note"] = "Research data unavailable — report generated from ARIA knowledge."

        # Generate in requested format
        path = ""
        if fmt == "word" and self.reports:
            path = self.reports.word(topic.title(), content)
        elif fmt == "pptx" and self.reports:
            slides = [{"title": k, "content": v} for k, v in content.items()]
            path   = self.reports.powerpoint(topic.title(), slides)
        elif self.reports:
            path = self.reports.pdf(topic.title(), content)

        def _show():
            self.chat.configure(state=tk.NORMAL)
            self.chat.delete("end-2l","end-1c")
            self.chat.configure(state=tk.DISABLED)
            if path and os.path.exists(path):
                self._chat_write(
                    f"Report complete — {fmt.upper()} saved to:\n  {path}\n\n"
                    f"Open it with double-click or find it in the ARIA folder\\studio\\",
                    "aria_msg"
                )
                self._insert_link(path, f"  ↗  Open {os.path.basename(path)}")
                self.chat.configure(state=tk.NORMAL)
                self.chat.insert(tk.END, "\n\n","aria_msg")
                self.chat.configure(state=tk.DISABLED)
            else:
                self._chat_write("Report generation failed — check the ARIA folder\\logs\\","error_msg")

        self.after(0, _show)

    def _paste_screenshot(self, event=None):
        """Ctrl+V on the chat input box. If the clipboard holds an IMAGE
        (e.g. copied via Snipping Tool / Win+Shift+S / PrtScn), save it and
        route it through the exact same thumbnail + LLaVA-analysis pipeline
        used by the 📎 attach button (_analyse_q / _analyse_queue_worker) —
        no separate vision logic, just a new way in. If the clipboard holds
        plain text or anything else, do nothing and let CTkTextbox's normal
        paste handle it, so ordinary text pasting is completely unaffected."""
        try:
            from PIL import ImageGrab, Image as _PILImage
        except Exception:
            return  # PIL missing — fall through to default text paste
        try:
            data = ImageGrab.grabclipboard()
        except Exception:
            return
        if not isinstance(data, _PILImage.Image):
            # None (empty/unsupported clipboard) or a list of file paths
            # (e.g. files copied in Explorer) — not an image paste, let the
            # default text-paste behaviour run untouched.
            return
        try:
            os.makedirs(PASTED_DIR, exist_ok=True)
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"pasted_{ts}.png"
            path = os.path.join(PASTED_DIR, filename)
            data.save(path, "PNG")
        except Exception as e:
            self._chat_write(f"Could not save pasted image: {e}", "error_msg")
            return "break"
        self._chat_write(USER_NAME, "user_name")
        self._chat_write_image_thumb(path, filename)
        self._analyse_q.put((path, filename, ".png"))
        if not getattr(self, "_analyse_busy", False):
            threading.Thread(target=self._analyse_queue_worker, daemon=True).start()
        return "break"  # image handled — suppress the default paste too

    def _quick_upload_file(self):
        """Upload a file directly from chat bar - ARIA reads and analyses immediately.
        
        FIX v6.1: Files are queued into self._analyse_q and processed ONE AT A TIME
        by _analyse_queue_worker so they never race over self.streaming.
        A live elapsed-time counter updates every second in the chat so the user can
        see ARIA is still active during long vision/LLM calls.
        """
        filetypes=[
            ("All supported","*.pdf *.docx *.xlsx *.csv *.txt *.md *.py *.js *.html *.json *.png *.jpg *.jpeg *.gif *.bmp *.mp4 *.mp3"),
            ("Documents","*.pdf *.docx *.xlsx *.csv *.txt *.md"),
            ("Images","*.png *.jpg *.jpeg *.gif *.bmp"),
            ("Code","*.py *.js *.html *.css *.json"),
            ("All files","*.*")
        ]
        paths = filedialog.askopenfilenames(title="Upload files for ARIA to analyse",filetypes=filetypes)
        if not paths: return
        pass  # chat is always visible in the 3-pane layout

        for path in paths:
            filename = os.path.basename(path)
            ext = os.path.splitext(filename)[1].lower()

            # ── Show thumbnail immediately on main thread ──────────────────
            self._chat_write(USER_NAME,"user_name")
            if ext in (".png",".jpg",".jpeg",".gif",".bmp") and PIL_OK:
                self._chat_write_image_thumb(path, filename)
            elif PIL_OK:
                self._chat_write_file_thumb(path, filename, ext)
            else:
                self._chat_write(f"📎 Uploaded: {filename}","user_msg")

            # ── Python skill file? Offer on-demand import ──────────────────
            if ext == ".py":
                self._offer_skill_import(path, filename)
                continue  # Skill import handled separately — skip LLM analysis

            # ── ZIP / model archive? REAL extraction — never the LLM ───────
            if ext == ".zip":
                self._handle_model_archive(path, filename)
                continue  # contents reported truthfully; nothing for the LLM

            # ── RAR archive? Try to read it; offer to install a lib if needed ──
            if ext == ".rar":
                self._handle_rar_upload(path, filename)
                continue

            # ── Bare 3D model file? Install + report HONEST capability ─────
            if ext in (".fbx", ".glb", ".gltf", ".obj", ".ply", ".stl"):
                try:
                    import shutil as _sh
                    mdir = os.path.join(MODULES_DIR, "assets", "models")
                    os.makedirs(mdir, exist_ok=True)
                    dst = os.path.join(mdir, filename)
                    # Source may already be sitting at the destination (e.g. a
                    # re-upload, or the upload staged straight into mdir) —
                    # shutil.copy2 throws SameFileError in that case even
                    # though there's nothing wrong; just skip the copy.
                    try:
                        already_there = os.path.exists(dst) and os.path.exists(path) \
                            and os.path.samefile(path, dst)
                    except OSError:
                        already_there = False
                    if not already_there:
                        _sh.copy2(path, dst)
                    # Verify it actually landed where the engine looks
                    landed = os.path.exists(dst)
                    # The Model Viewer's dropdown only scans models_dir once
                    # at startup (or on manual refresh) — without this it
                    # never shows newly-uploaded files until the app restarts.
                    if landed:
                        try:
                            self.after(0, self.model_viewer._refresh_model_list)
                        except Exception:
                            pass
                    try:
                        import aria_anim
                        count = len([f for f in os.listdir(
                            aria_anim.MODELS_DIR)
                            if f.lower().endswith((".fbx", ".obj", ".glb",
                                                   ".gltf", ".ply", ".stl"))]) \
                            if os.path.isdir(aria_anim.MODELS_DIR) else 0
                        same = os.path.normcase(os.path.abspath(mdir)) == \
                               os.path.normcase(os.path.abspath(
                                   aria_anim.MODELS_DIR))
                    except Exception:
                        count, same = (1 if landed else 0), True
                    self._chat_write("ARIA", "aria_name")
                    if landed and same:
                        self._chat_write(
                            f"✅ {filename} saved to assets\\models and "
                            f"verified — {count} model(s) now available. "
                            f"Inspecting…", "aria_msg")
                    elif landed and not same:
                        self._chat_write(
                            f"⚠ {filename} saved, but the render engine looks "
                            f"in a different folder. I've placed it in "
                            f"{mdir}. If it doesn't appear, tell me and I'll "
                            f"fix the path.", "aria_msg")
                    else:
                        self._chat_write(
                            f"❌ Could not save {filename} to {mdir}. Check "
                            f"the folder exists and is writable.", "error_msg")
                        continue
                    # Inspect in background (FBX rig probe spawns a subprocess)
                    def _inspect(p=dst, fn=filename):
                        try:
                            import aria_motion
                            cap = aria_motion.model_capability(p, deep=True)
                            if cap["level"] == "full" and cap.get("rigged"):
                                msg = (f"🦴 {fn}: RIGGED — {cap['bones']} "
                                       f"bones, {cap['clips']} clip(s). Full "
                                       f"text-to-motion: try \"make "
                                       f"{os.path.splitext(fn)[0].split('_')[0]}"
                                       f" wave\" or \"…dance\".")
                            elif cap["level"] == "static":
                                vtxt = (f"{cap['vertices']:,} verts, "
                                        if cap.get("vertices") else "")
                                msg = (f"🗿 {fn}: STATIC mesh ({vtxt}no "
                                       f"skeleton). I can render it as a "
                                       f"lifelike 360° turntable, but body "
                                       f"motion (walk/dance) needs a RIGGED "
                                       f"FBX — mixamo.com auto-rigs characters "
                                       f"free. Ask me to \"show "
                                       f"{os.path.splitext(fn)[0].split('_')[0]}"
                                       f"\" for the turntable.")
                            else:
                                msg = f"⚠ {fn}: {cap['note']}"
                            self.after(0, lambda m=msg:
                                       self._chat_write(m, "aria_msg"))
                        except Exception as e:
                            self.after(0, lambda e=e: self._chat_write(
                                f"Model inspect note: {e}", "aria_msg"))
                    threading.Thread(target=_inspect, daemon=True).start()
                except Exception as e:
                    self._chat_write(f"Model install failed: {e}", "error_msg")
                continue

            # ── Video file? REAL metadata — never the LLM (it invents) ─────
            if ext in (".mp4", ".mov", ".avi", ".mkv", ".webm"):
                self._handle_video_upload(path, filename)
                continue  # real codec/res/duration reported; nothing for LLM

            # ── Photo? Offer the real photo-to-3D pipeline alongside the
            # normal LLM vision analysis (queued below) — neither replaces
            # the other; this just makes the 3D option discoverable.
            if ext in (".png", ".jpg", ".jpeg", ".bmp"):
                self._offer_photo3d(path, filename)

            # ── Queue for serialised analysis ──────────────────────────────
            self._analyse_q.put((path, filename, ext))

        # Start the queue worker if not already running
        if not self._analyse_busy:
            threading.Thread(target=self._analyse_queue_worker, daemon=True).start()

    def _handle_video_upload(self, path: str, filename: str):
        """Report REAL video metadata read from the file — codec, resolution,
        duration, frame count via imageio/ffmpeg. Never lets the LLM invent
        a 'corruption analysis' of a file it cannot see."""
        def _work():
            lines = [f"\U0001F3AC {filename} — actual metadata (read from the file):"]
            try:
                sz = os.path.getsize(path) / (1024 * 1024)
                lines.append(f"  \u2022 Size: {sz:.2f} MB")
            except OSError:
                pass
            meta_ok = False
            try:
                import imageio.v2 as imageio
                rdr = imageio.get_reader(path)
                meta = rdr.get_meta_data()
                fps  = meta.get("fps")
                size = meta.get("size")
                dur  = meta.get("duration")
                codec = meta.get("codec")
                try:
                    nframes = rdr.count_frames()
                except Exception:
                    nframes = None
                if size:
                    lines.append(f"  \u2022 Resolution: {size[0]}\u00d7{size[1]}")
                if fps:
                    lines.append(f"  \u2022 Frame rate: {fps:.2f} fps")
                if nframes:
                    lines.append(f"  \u2022 Frames: {nframes:,}")
                    if fps:
                        lines.append(f"  \u2022 Duration: {nframes / fps:.1f} s")
                elif dur:
                    lines.append(f"  \u2022 Duration: {dur:.1f} s")
                if codec:
                    lines.append(f"  \u2022 Codec: {codec}")
                try:
                    fr = rdr.get_data(0)
                    lines.append(f"  \u2022 First frame decoded OK "
                                 f"({fr.shape[1]}\u00d7{fr.shape[0]} RGB) \u2014 "
                                 f"file is valid and readable.")
                    meta_ok = True
                except Exception:
                    lines.append("  \u2022 Could not decode first frame.")
                rdr.close()
            except ImportError:
                lines.append("  \u2022 imageio not available \u2014 install imageio "
                             "+ imageio-ffmpeg to read video metadata.")
            except Exception as e:
                lines.append(f"  \u2022 Could not read as video: {e}")
            if meta_ok:
                lines.append("")
                lines.append("The file is a valid, playable video. Open it in "
                             "the Studio tab's video library, or tell me what "
                             "you'd like done with it.")
            def _show():
                self._chat_write("ARIA", "aria_name")
                self._chat_write("\n".join(lines), "aria_msg")
            self.after(0, _show)
        threading.Thread(target=_work, daemon=True).start()

    def _install_library(self, pkg: str):
        """Sandbox-first install via aria_autonomy: the package is installed and
        import-tested in a throwaway venv, and only then installed for real.
        Falls back to the legacy direct installer only if the core didn't load.
        Returns (ok, message)."""
        a = getattr(self, "autonomy", None)
        if a is None:
            return self._install_library_legacy(pkg)
        try:
            self.after(0, lambda: self._chat_write(
                f"⏳ Testing {pkg} in a sandbox before installing…", "aria_msg"))
            name, _, ver = pkg.strip().partition("==")
            base = name.strip().replace("-", "_")
            imp = {"opencv_python": "cv2", "pillow": "PIL", "scikit_learn": "sklearn",
                   "pyyaml": "yaml", "beautifulsoup4": "bs4", "python_docx": "docx",
                   "python_pptx": "pptx"}.get(base.lower(), base)
            r = a.install_package(name.strip(), ver.strip() or None, import_name=imp)
            if r.ok:
                return True, f"✅ {r.message} The capability is now available."
            tail = ((r.details or {}).get("output") or "")[-300:]
            return False, f"{r.message}\n{tail}".strip()
        except Exception as e:
            return False, f"Install error for {pkg}: {e}"

    def _install_library_legacy(self, pkg: str):
        """Run a real pip install of one package. Returns (ok, message) read
        from actual pip output — never assumed."""
        import subprocess, sys
        try:
            self.after(0, lambda: self._chat_write(
                f"⏳ Installing {pkg}…", "aria_msg"))
            r = subprocess.run(
                [sys.executable, "-m", "pip", "install", pkg],
                capture_output=True, text=True, timeout=240)
            if r.returncode == 0:
                base = pkg.split("==")[0].replace("-", "_")
                imp = {"opencv_python": "cv2"}.get(base, base)
                try:
                    __import__(imp)
                    return True, (f"✅ {pkg} installed and verified. The "
                                  f"capability is now available.")
                except ImportError:
                    return True, (f"{pkg} installed, but I couldn't import it "
                                  f"to confirm — a restart may be needed.")
            return False, (f"Install of {pkg} failed:\n"
                           f"{(r.stderr or '')[-300:]}")
        except Exception as e:
            return False, f"Install error for {pkg}: {e}"

    def _keepwarm_path(self):
        return os.path.join(BASE_DIR, "keep_warm.json")

    def _load_keepwarm_cfg(self) -> dict:
        default = {"enabled": False,
                   "models": ["llama3.1:8b", "qwen2.5-coder:32b"]}
        try:
            with open(self._keepwarm_path(), "r", encoding="utf-8") as f:
                d = json.load(f)
            default.update(d)
        except Exception:
            pass
        return default

    def _save_keepwarm_cfg(self, cfg: dict):
        try:
            with open(self._keepwarm_path(), "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
        except Exception as e:
            print(f"[KeepWarm] save failed: {e}")

    def _maybe_keepwarm_startup(self):
        """If keep-warm is enabled, preload the configured models in the
        background so model switches are instant this session."""
        cfg = self._load_keepwarm_cfg()
        if not cfg.get("enabled"):
            return
        models = cfg.get("models", [])
        print(f"[KeepWarm] preloading {models} in background…")
        def _w():
            for m in models:
                try:
                    self.model_router.warm(m)
                    self._warmed.add(m)
                except Exception as e:
                    print(f"[KeepWarm] {m} failed: {e}")
        threading.Thread(target=_w, daemon=True).start()

    def _capability_gate(self, text: str) -> str | None:
        """Universal honesty check. For action requests that touch a known
        hard-capability gap, return an honest message (with an acquisition
        offer) instead of letting the LLM hallucinate success. Returns None
        when there's no known gap — normal LLM flow continues.

        Default behaviour is (a): acknowledge honestly + offer to acquire.
        Auto-acquisition only happens on the user's explicit 'yes' (handled by
        the per-capability pending flags, e.g. the RAR install flow)."""
        tl = text.lower()

        # Only gate genuine ACTION requests, not questions/chat about a topic.
        _action = re.search(
            r"\b(can you|could you|please|i (want|need) you to|go ahead and|"
            r"create|make|build|view|see|watch|access|control|connect to|"
            r"send|post|email|scan|record|capture|open|read|convert)\b", tl)
        if not _action:
            return None

        # Registry of hard capability gaps: (trigger regex, needs, offer text).
        # 'needs' is what's genuinely required; 'pip' (if set) is auto-installable
        # on the user's yes via the generic acquire flow.
        GATES = [
            {  # screen viewing / screen capture
             "rx": r"\b(view|see|watch|capture|share|access|look at)\b.{0,20}"
                   r"\b(my )?(screen|display|desktop|monitor)\b",
             "have": self._has_screen_capture,
             "msg": (
                "Being honest: I can't view your screen yet — that's a real "
                "capability I don't currently have wired up. It's buildable "
                "though: I'd capture the screen with the `mss` library "
                "(installable) and interpret it with your installed llava:7b "
                "vision model. It's a proper connector module, not a "
                "one-liner.\n\nWant me to build the screen-view connector? "
                "Say **yes** and I'll scope it and write the complete module "
                "for you to review — or we can do it as a focused next step.")},
            {  # webcam / camera
             "rx": r"\b(access|use|view|see|turn on)\b.{0,15}\b(webcam|camera)\b",
             "have": lambda: self._module_available("cv2"),
             "pip": "opencv-python",
             "msg": (
                "Honest answer: I can't access your webcam yet — I don't have "
                "the `opencv-python` library installed. I can install it now "
                "if you'd like (it's a standard free package), then build a "
                "capture module. Say **yes** to install it.")},
            {  # send email
             "rx": r"\b(send|write).{0,15}\b(email|e-mail)\b",
             "have": lambda: self._module_available("smtplib"),
             "msg": (
                "Honest answer: I can draft an email for you, but I can't "
                "actually SEND one — that needs your email account "
                "credentials and an SMTP setup I don't have. I won't pretend "
                "to send it. Want me to draft it for you to send yourself, or "
                "set up real sending (I'd walk you through the credentials, "
                "which stay with you)?")},
        ]

        for g in GATES:
            if re.search(g["rx"], tl):
                try:
                    has = g["have"]()
                except Exception:
                    has = False
                if has:
                    return None   # she genuinely has it — let normal flow run
                # store an acquisition offer if auto-installable
                if g.get("pip"):
                    self._pending_acquire = (g["pip"], text)
                return g["msg"]
        return None

    def _module_available(self, mod: str) -> bool:
        try:
            __import__(mod)
            return True
        except Exception:
            return False

    def _has_screen_capture(self) -> bool:
        # Single source of truth: ARIA can view the screen exactly when
        # self.vision is wired up (aria_vision.VisionEngine loaded with a
        # working screenshot + llava analysis path). No separate hardcoded
        # claim here — that's what caused the false "I can't view your
        # screen" message even though self.vision.see_screen() already
        # worked via the chat intercept above.
        return bool(getattr(self, "vision", None))

    def _capability_gate_placeholder(self):
        pass

    def _report_model_capabilities(self):
        """Consult the REAL skill base (installed models + their rig status)
        and report honestly what ARIA can do with each — instead of letting
        the LLM hallucinate or recite canned limits."""
        def _work():
            try:
                import aria_motion, aria_anim
                models = aria_anim.list_animated_models()
                # also scan assets/models for non-FBX (obj/glb/ply/stl)
                mdir = os.path.join(MODULES_DIR, "assets", "models")
                others = []
                if os.path.isdir(mdir):
                    for fn in os.listdir(mdir):
                        if fn.lower().endswith((".obj", ".glb", ".gltf",
                                                ".ply", ".stl")):
                            others.append(os.path.join(mdir, fn))
                allpaths = [m["path"] for m in models] + others
                if not allpaths:
                    self.after(0, lambda: self._chat_write(
                        "I don't have any 3D models installed yet. Upload an "
                        "FBX/OBJ/GLB (or a .zip/.rar containing one) and I'll "
                        "tell you exactly what I can do with it. For animated "
                        "characters, mixamo.com gives free rigged FBX.",
                        "aria_msg"))
                    return
                lines = ["Here's what I can actually do with the models you've "
                         "given me (checked against each file, not guessed):"]
                _total = len(allpaths); allpaths = allpaths[:8]
                for p in allpaths:
                    cap = aria_motion.model_capability(p, deep=True)
                    base = os.path.basename(p)
                    if cap["level"] == "full" and cap.get("rigged"):
                        lines.append(
                            f"  🦴 {base}: RIGGED ({cap['bones']} bones) — full "
                            f"text-to-motion. Try \"make "
                            f"{os.path.splitext(base)[0].split('_')[0]} dance\".")
                    elif cap["level"] == "static":
                        lines.append(
                            f"  🗿 {base}: static mesh — I can render a lifelike "
                            f"360° turntable (\"show "
                            f"{os.path.splitext(base)[0].split('_')[0]}\"), but "
                            f"body motion needs a rigged FBX (Mixamo).")
                    else:
                        lines.append(f"  ⚠ {base}: {cap['note'][:80]}")
                if _total > len(allpaths):
                    lines.append(f"  ...and {_total-len(allpaths)} more models. Name one and I will check it.")
                lines.append("")
                lines.append("For walking/dancing on a model that isn't "
                             "rigged: upload it to mixamo.com (free), pick an "
                             "animation, download the FBX, and drop it here.")
                self.after(0, lambda: self._chat_write(
                    "\n".join(lines), "aria_msg"))
            except Exception as e:
                self.after(0, lambda m=str(e): self._chat_write(
                    f"Capability check error: {m}", "error_msg"))
        threading.Thread(target=_work, daemon=True).start()

    def _handle_rar_upload(self, path: str, filename: str):
        """Read a RAR archive. Skill-base-first: if a RAR library is present,
        extract and install models now. If not, OFFER to install one
        (rarfile → py7zr fallback) and, on the user's 'yes', actually run the
        pip install, verify from real output, then extract. Never hallucinate
        contents, never recite canned limits."""
        # 1. Do we already have a working RAR reader?
        reader = self._rar_reader()
        if reader:
            self._rar_extract_and_install(path, filename, reader)
            return
        # 2. No reader — offer to acquire one (real install on approval)
        self._pending_rar = (path, filename)
        self._chat_write("ARIA", "aria_name")
        self._chat_write(
            f"📦 {filename} is a RAR archive and I don't yet have a library to "
            f"read it. I can install one now — it's a free, standard Python "
            f"package (I'll try `rarfile`, then `py7zr` as a fallback).\n\n"
            f"Type **yes** and I'll install it, verify it worked, then extract "
            f"and install any 3D models inside. Type **no** to skip.",
            "aria_msg")

    def _rar_reader(self):
        """Return a callable that lists+extracts a RAR, or None if no lib."""
        try:
            import rarfile
            return ("rarfile", rarfile)
        except ImportError:
            pass
        try:
            import py7zr
            return ("py7zr", py7zr)
        except ImportError:
            pass
        return None

    def _install_rar_library(self):
        """Run the real pip install (rarfile → py7zr). Returns (ok, message)
        read from the actual pip output — never assumed."""
        import subprocess, sys
        for pkg in ("rarfile", "py7zr"):
            try:
                self.after(0, lambda p=pkg: self._chat_write(
                    f"⏳ Installing {p}…", "aria_msg"))
                r = subprocess.run(
                    [sys.executable, "-m", "pip", "install", pkg],
                    capture_output=True, text=True, timeout=180)
                if r.returncode == 0:
                    # verify it actually imports now
                    try:
                        __import__(pkg)
                        return True, f"{pkg} installed and verified."
                    except ImportError:
                        continue
                else:
                    print(f"[RAR] pip {pkg} failed: {r.stderr[-300:]}")
            except Exception as e:
                print(f"[RAR] install {pkg} error: {e}")
        return False, ("Could not install a RAR library automatically. "
                       "rarfile also needs the 'unrar' tool on some systems. "
                       "Easiest path: extract the .rar with 7-Zip and upload "
                       "the FBX/OBJ inside.")

    def _rar_extract_and_install(self, path: str, filename: str, reader):
        """Extract a RAR using the available library and install any models."""
        libname, lib = reader
        mdir = os.path.join(MODULES_DIR, "assets", "models")
        os.makedirs(mdir, exist_ok=True)
        MODEL_EXTS = (".fbx", ".obj", ".glb", ".gltf", ".ply", ".stl")
        installed, names, blends = [], [], []
        try:
            if libname == "rarfile":
                arc = lib.RarFile(path)
                members = arc.namelist()
                for m in members:
                    names.append(os.path.basename(m) or m)
                    ext = os.path.splitext(m)[1].lower()
                    if ext in MODEL_EXTS:
                        data = arc.read(m)
                        dst = os.path.join(mdir, os.path.basename(m))
                        with open(dst, "wb") as f:
                            f.write(data)
                        installed.append(os.path.basename(m))
                    elif ext == ".blend":
                        blends.append(os.path.basename(m))
            else:  # py7zr
                with lib.SevenZipFile(path, "r") as arc:
                    contents = arc.readall()
                    for m, bio in contents.items():
                        names.append(os.path.basename(m) or m)
                        ext = os.path.splitext(m)[1].lower()
                        if ext in MODEL_EXTS:
                            dst = os.path.join(mdir, os.path.basename(m))
                            with open(dst, "wb") as f:
                                f.write(bio.read())
                            installed.append(os.path.basename(m))
                        elif ext == ".blend":
                            blends.append(os.path.basename(m))
        except Exception as e:
            self._chat_write("ARIA", "aria_name")
            self._chat_write(
                f"I read {filename} with {libname} but hit an error: {e}\n"
                f"If it's password-protected or uses an unusual RAR version, "
                f"extract it with 7-Zip and upload the model inside.",
                "error_msg")
            return

        self._chat_write("ARIA", "aria_name")
        report = [f"📦 {filename} — extracted with {libname}, "
                  f"{len(names)} entries:"]
        for n in names[:12]:
            report.append(f"  • {n}")
        if installed:
            report.append("")
            report.append(f"✅ Installed model(s) to assets\\models: "
                          f"{', '.join(installed)}")
            stem = os.path.splitext(installed[0])[0].split('_')[0]
            report.append(f"Try \"show {stem}\" for a turntable, or "
                          f"\"make {stem} wave\" if it's rigged.")
        if blends:
            report.append("")
            report.append(f"⚠ {', '.join(blends)}: .blend is Blender-only — "
                          f"open in free Blender and File→Export→FBX, then "
                          f"upload that FBX for full use.")
        if not installed and not blends:
            report.append("")
            report.append("No 3D model files found inside.")
        self._chat_write("\n".join(report), "aria_msg")

    def _offer_skill_import(self, filepath: str, filename: str):
        """When a .py file is uploaded, offer to hot-load it as an on-demand skill module."""
        module_name = os.path.splitext(filename)[0]
        self._chat_write("ARIA","aria_name")
        self._chat_write(
            f"📦 Detected Python skill file: {filename}\n"
            f"  Say 'ARIA load skill {module_name}' to import it as a live module,\n"
            f"  or 'ARIA review {filename}' to just read and discuss the code.",
            "aria_msg"
        )
        # Store path so load command can find it
        if not hasattr(self, "_pending_skills"):
            self._pending_skills = {}
        self._pending_skills[module_name.lower()] = filepath

        # Found live on 23/07/2026 testing the stub guard: THIS is the actual
        # upload path a .py file takes from the chat-bar 📎 button (the exact
        # path video_grabber.py was uploaded through in the failure this
        # guard exists for) — it never reads file content, so
        # _last_known_file never got set here, meaning the stub/truncation
        # guard added to _stream_done would have had no reference file to
        # compare against for uploads made this way. Set it here too.
        try:
            with open(filepath, "r", encoding="utf-8", errors="replace") as _f:
                _content = _f.read()
            _n_lines = len(_content.splitlines())
            self._last_known_file = {"filename": filename, "lines": _n_lines,
                                     "content": _content, "path": filepath}

            # Found live on 24/07/2026, tracing why edits kept coming back
            # short even after the truncation guard was added: this upload
            # path never put the file's actual content anywhere the LLM
            # could see it. "ARIA review {filename}" (suggested above) has
            # no handler at all — it's just text — and "ARIA load skill"
            # only importlib's the file into ARIA's own Python runtime for
            # calling its functions, never into the conversation. So when
            # asked to edit an uploaded .py file, the model had nothing real
            # to work from and was reconstructing a plausible-looking script
            # from training knowledge of "what a PDF-to-JPG converter looks
            # like" — not truncating the real file, improvising a shorter
            # one from scratch. That's why explicit correction didn't fully
            # fix it: no amount of "you dropped lines" helps when there was
            # never real content to preserve. Inject it into history now
            # (not shown in the chat pane — this is model context only) so
            # the very next reply has real ground truth to edit against.
            if _n_lines > LARGE_FILE_LINE_THRESHOLD:
                # Found live on 24/07/2026 testing a 10,356-line file:
                # "always output the complete file" is impossible past a
                # certain size — regenerating every unchanged line as well
                # as the new ones doesn't fit in any reasonable context
                # window, so the model fell back to a placeholder and
                # claimed the file was done. Above the threshold, ask for a
                # surgical SEARCH/REPLACE diff instead — she only emits the
                # lines that actually change; _stream_done patches the real
                # file in Python (see _apply_search_replace_edit), runs a
                # syntax check, and presents the complete resulting file.
                self.history.append({"role": "user",
                    "content": f"[Uploaded file: {filename}, {_n_lines} "
                               f"lines — full content below. This file is "
                               f"LARGE ({_n_lines} lines, over the "
                               f"{LARGE_FILE_LINE_THRESHOLD}-line full-"
                               f"rewrite limit). Do NOT retype the whole "
                               f"file for any future edit to it — that "
                               f"will fail. Instead, output ONLY a "
                               f"SEARCH/REPLACE block for each change, "
                               f"using this exact format:\n"
                               f"<<<<<<< SEARCH\n"
                               f"(exact existing lines, copied verbatim "
                               f"from the content below)\n"
                               f"=======\n"
                               f"(the replacement lines)\n"
                               f">>>>>>> REPLACE\n"
                               f"You MUST include all three marker lines "
                               f"in every block — the '=======' divider "
                               f"line is required, not optional. Never "
                               f"merge SEARCH and REPLACE into one block "
                               f"with no divider, and never describe the "
                               f"change in prose or a separate fenced "
                               f"code snippet instead of a proper block. "
                               f"Worked example — if asked to add a "
                               f"timeout argument to a function call, "
                               f"the ENTIRE reply should look like:\n"
                               f"<<<<<<< SEARCH\n"
                               f"    result = requests.get(url)\n"
                               f"=======\n"
                               f"    result = requests.get(url, timeout=30)\n"
                               f">>>>>>> REPLACE\n"
                               f"Nothing else — no restated file, no extra "
                               f"prose commentary needed. Multiple blocks "
                               f"are fine for multiple changes. The SEARCH "
                               f"text must match character-for-character "
                               f"including indentation. This format also "
                               f"covers pure INSERTIONS (adding a new line "
                               f"or block between existing ones, not "
                               f"changing anything) — SEARCH is just the "
                               f"unchanged anchor line(s) right where the "
                               f"insertion goes, and REPLACE is those same "
                               f"anchor line(s) plus the new lines added in. "
                               f"This will be "
                               f"applied automatically to the real file — "
                               f"you never need to reproduce the "
                               f"surrounding unchanged code.]\n"
                               f"```python\n{_content}\n```"})
                self.history.append({"role": "assistant",
                    "content": f"Received {filename} ({_n_lines} lines, "
                               f"large-file mode). I have the exact "
                               f"current content and will describe any "
                               f"edit as SEARCH/REPLACE block(s), never a "
                               f"full retype."})
            else:
                self.history.append({"role": "user",
                    "content": f"[Uploaded file: {filename}, {_n_lines} "
                               f"lines — full content below. This is the "
                               f"exact, real, current content. Any future "
                               f"edit to this file must start from this "
                               f"text, not from a guess.]\n"
                               f"```python\n{_content}\n```"})
                self.history.append({"role": "assistant",
                    "content": f"Received {filename} ({_n_lines} lines) — "
                               f"I have the exact current content and "
                               f"will use it as the baseline for any "
                               f"edits."})
        except OSError:
            pass

    def _offer_photo3d(self, filepath: str, filename: str):
        """When a photo is uploaded, offer the real TripoSR photo-to-3D
        pipeline (aria_photo3d.py). Tracked by lowercased filename stem so
        the chat intercept can find the right file when the user later
        says "make a 3d model from <name>"."""
        try:
            import aria_photo3d
            ready = aria_photo3d.is_available()
        except Exception:
            ready = False
        if not ready:
            return  # stay silent rather than offer something that'd just fail
        stem = os.path.splitext(filename)[0]
        if not hasattr(self, "_pending_photo3d"):
            self._pending_photo3d = {}
        self._pending_photo3d[stem.lower()] = filepath
        self._chat_write("ARIA", "aria_name")
        n_pending = len(self._pending_photo3d)
        if n_pending >= 2:
            self._chat_write(
                f"🧊 I can turn {filename} into a real 3D mesh. You now have "
                f"{n_pending} photos uploaded this session — if 2-3 of them "
                f"show the same subject from different angles, say "
                f"\"make a 3d model from these photos\" (or name them, e.g. "
                f"\"...from {stem} and <other name>\") and I'll combine them "
                f"into one mesh instead of using just one photo. Otherwise "
                f"say \"make a 3d model from {stem}\" for the single-photo "
                f"version.",
                "aria_msg"
            )
        else:
            self._chat_write(
                f"🧊 I can turn {filename} into a real 3D mesh (single-photo "
                f"reconstruction — a plausible 3D guess from this one view, "
                f"not a multi-angle scan). Say \"make a 3d model from "
                f"{stem}\" if you want me to try — or upload 1-2 more photos "
                f"of the same subject from other angles first and I can "
                f"combine them for a more complete result.",
                "aria_msg"
            )

    def _start_photo3d(self, text: str):
        """Resolve which uploaded photo/photos the user means, then run
        TripoSR inference (single- or multi-photo fusion) in a background
        thread, streaming progress into chat and refreshing the Model
        Viewer dropdown when the mesh lands."""
        # Seed in-session pending photos with anything already sitting in
        # the current project's files/ folder (uploaded in an earlier
        # session/chat). Without this, a photo uploaded previously — still
        # visible in the Projects panel, still mentioned in the LLM's
        # project-context block — would never resolve here even after the
        # gate above let the request through, because self._pending_photo3d
        # only ever held photos uploaded during this exact running process.
        if not hasattr(self, "_pending_photo3d"):
            self._pending_photo3d = {}
        try:
            proj_dir = self.projects.files_path()
            for fn in self.projects.list_files():
                ext = os.path.splitext(fn)[1].lower()
                if ext in (".png", ".jpg", ".jpeg", ".bmp"):
                    stem = os.path.splitext(fn)[0].lower()
                    self._pending_photo3d.setdefault(stem, os.path.join(proj_dir, fn))
        except Exception:
            pass
        pending = self._pending_photo3d
        tl = text.lower()

        # Collect every pending photo whose stem is explicitly named in the
        # request — if 2+ are named, run the multi-photo fusion path.
        named_matches = [(stem, p) for stem, p in pending.items()
                          if stem in tl and os.path.exists(p)]

        all_words = ("these photos", "those photos", "both photos",
                     "all photos", "these pictures", "those pictures",
                     "all of them", "both of them")
        wants_all = any(w in tl for w in all_words)

        if len(named_matches) >= 2:
            match_items = named_matches
        elif wants_all and len(pending) >= 2:
            match_items = [(s, p) for s, p in pending.items()
                            if os.path.exists(p)]
        elif len(named_matches) == 1:
            match_items = named_matches
        elif pending:
            # Fall back to the most recently uploaded photo if nothing matched.
            match_items = [list(pending.items())[-1]]
        else:
            match_items = []

        if not match_items:
            self._chat_write(
                "⚠ I don't have a photo to work from yet — upload one first, "
                "then ask me to make a 3D model from it.", "error_msg")
            return
        try:
            import aria_photo3d
        except Exception as e:
            self._chat_write(f"❌ photo-to-3D module unavailable: {e}", "error_msg")
            return
        if not aria_photo3d.is_available():
            self._chat_write(
                "❌ The TripoSR model files aren't on disk yet, so I can't "
                "run this — the inference code or checkpoint is missing.",
                "error_msg")
            return

        # Once a set of pending photos is actually consumed for a build,
        # drop them from the pending pool. Without this, photos used in an
        # earlier (even much earlier, same-session) build stick around
        # forever, and a later "make a model from these photos"/"all
        # photos" request silently re-fuses those stale photos in with
        # whatever was just uploaded — producing a mesh contaminated with
        # an unrelated, already-built subject. Each photo should only ever
        # feed one build unless the user re-uploads or explicitly re-names it.
        for stem, _ in match_items:
            pending.pop(stem, None)

        match_paths = [p for _, p in match_items]
        match_stems = [s for s, _ in match_items]

        # Honor an explicit "name it X" / "call it X" / "named X" request
        # for the output filename — previously this was always ignored and
        # the output was just the concatenated photo stems, so a request
        # like "...and name it JULIA" silently produced a filename with no
        # trace of "JULIA" in it at all.
        # NOTE: "named" and "called" must be matched as their own
        # alternatives, not via \bname\b — "named"/"called" share no word
        # boundary with "name"/"call" partway through the word, so
        # "build a model named julia" silently failed to match here before
        # (the regex required "name " with a space immediately after,
        # which "named" never has) and the request fell back to using the
        # raw photo stems as the filename, dropping "julia" entirely.
        custom_name = None
        m = re.search(
            r"\b(?:name(?:d)?|call(?:ed)?)\s+(?:it|this|the\s+model)?\s*(?:as\s+)?"
            r"['\"]?([A-Za-z0-9_\- ]{2,40}?)['\"]?(?:[.!,]|$)",
            text, re.IGNORECASE)
        if m:
            candidate = re.sub(r"[^A-Za-z0-9_\-]+", "_", m.group(1).strip())
            candidate = candidate.strip("_")
            if candidate:
                custom_name = candidate

        out_stem = custom_name if custom_name else "_".join(match_stems)

        if len(match_paths) >= 2:
            self._chat_write(
                f"⏳ Reconstructing a 3D mesh by fusing {len(match_paths)} "
                f"photos ({', '.join(os.path.basename(p) for p in match_paths)})"
                f"... this can take a couple of minutes on CPU.", "aria_msg")
        else:
            self._chat_write(
                f"⏳ Reconstructing a 3D mesh from "
                f"{os.path.basename(match_paths[0])}... this can take a "
                f"couple of minutes on CPU.", "aria_msg")

        def _progress(msg):
            self.after(0, lambda m=msg: self._chat_write(f"   {m}", "aria_msg"))

        def _work(paths=match_paths, stem=out_stem):
            try:
                used_paths = []
                verification = {}
                out_path = aria_photo3d.images_to_mesh(
                    paths, output_name=f"photo3d_{stem}", progress_cb=_progress,
                    used_paths_out=used_paths, verification_out=verification)
                def _done(op=out_path, used=(used_paths or paths), v=verification):
                    base = (
                        f"Mesh saved as {os.path.basename(op)} — built from "
                        f"{', '.join(os.path.basename(p) for p in used)}. "
                        f"It's now in the Model Viewer dropdown. Say "
                        f"\"show {os.path.splitext(os.path.basename(op))[0]}\" "
                        f"to view it."
                    )
                    if v.get("ok", True):
                        self._chat_write(
                            f"✅ {base} Sanity checks passed (not a "
                            f"shapeless blob or degenerate extraction — "
                            f"this doesn't confirm the pose/anatomy looks "
                            f"right, just that the geometry itself is "
                            f"sound).", "aria_msg")
                    else:
                        notes = "; ".join(v.get("notes", [])) or "failed checks"
                        self._chat_write(
                            f"⚠️ {base}\nHeads up — this mesh failed my "
                            f"own sanity checks ({notes}). It may look "
                            f"wrong (blob-like or degenerate). Take a look "
                            f"before relying on it.", "error_msg")
                    try:
                        self.model_viewer._refresh_model_list()
                    except Exception:
                        pass
                self.after(0, _done)
            except Exception as e:
                err = str(e)
                self.after(0, lambda e=err: self._chat_write(
                    f"❌ Photo-to-3D failed: {e}", "error_msg"))

        threading.Thread(target=_work, daemon=True).start()

    def _load_skill_on_demand(self, module_name: str) -> bool:
        """Dynamically import a previously uploaded .py skill file into ARIA's runtime.
        
        Returns True on success, False on failure.
        Called when the user says 'ARIA load skill <name>'.
        """
        pending = getattr(self, "_pending_skills", {})
        filepath = pending.get(module_name.lower())
        if not filepath or not os.path.exists(filepath):
            # Also check the ARIA folder\\modules\\
            candidate = os.path.join(os.path.join(BASE_DIR, 'modules'), module_name + ".py")
            if os.path.exists(candidate):
                filepath = candidate
            else:
                self._chat_write("ARIA","aria_name")
                self._chat_write(
                    f"⚠ No pending skill file found for '{module_name}'.\n"
                    f"Upload the .py file first, then say 'ARIA load skill {module_name}'.",
                    "error_msg"
                )
                return False
        import importlib.util as _ilu
        try:
            spec = _ilu.spec_from_file_location(module_name, filepath)
            mod = _ilu.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self._skill_registry[module_name] = mod
            self._chat_write("ARIA","aria_name")
            self._chat_write(
                f"✅ Skill '{module_name}' loaded successfully.\n"
                f"  Exported: {[x for x in dir(mod) if not x.startswith('_')][:10]}",
                "aria_msg"
            )
            return True
        except Exception as e:
            self._chat_write("ARIA","aria_name")
            self._chat_write(f"❌ Failed to load skill '{module_name}': {e}","error_msg")
            return False

    def _analyse_queue_worker(self):
        """Serialised worker — processes one file at a time from _analyse_q.
        
        FIX v6.1: prevents the race condition where two _analyse threads both
        try to start streaming simultaneously (second one silently dropped and
        its 'Analysing…' label never cleared, leaving ARIA looking frozen).
        """
        self._analyse_busy = True
        try:
            while not self._analyse_q.empty():
                try:
                    fp, fn, ex = self._analyse_q.get_nowait()
                except queue.Empty:
                    break
                self._analyse_one_file(fp, fn, ex)
                self._analyse_q.task_done()
        finally:
            self._analyse_busy = False

    def _analyse_one_file(self, fp: str, fn: str, ex: str):
        """Analyse a single uploaded file and stream ARIA's response.
        
        Shows 'Analysing <name>… (Xs)' with a live elapsed-time counter every
        second so the user always knows ARIA is working — not frozen.
        Blocks until analysis + streaming is complete before returning.
        """
        import time as _time

        # ── Insert 'Analysing…' label and set up live timer ───────────────
        # We store the index of the thinking line so we can update it in-place.
        self.after(0, lambda: (
            self._chat_write("ARIA","aria_name"),
            self._chat_write(f"  Analysing {fn}… (0s)","thinking"),
        ))
        _time.sleep(0.05)  # let the UI paint before blocking calls

        start_ts = _time.time()
        _timer_running = [True]

        def _tick():
            """Update the elapsed-time counter in the last thinking line."""
            if not _timer_running[0]:
                return
            elapsed = int(_time.time() - start_ts)
            try:
                self.chat.configure(state=tk.NORMAL)
                # Find and replace the last thinking line text in-place
                last_idx = self.chat.search(
                    f"  Analysing {fn}",
                    "1.0", tk.END, backwards=True
                )
                if last_idx:
                    line_end = self.chat.index(f"{last_idx} lineend")
                    self.chat.delete(last_idx, line_end)
                    self.chat.insert(last_idx,
                        f"  Analysing {fn}… ({elapsed}s) — ARIA is working, please wait",
                        "thinking")
                self.chat.configure(state=tk.DISABLED)
            except Exception:
                pass
            if _timer_running[0]:
                self.after(1000, _tick)

        self.after(1000, _tick)
        self._status_show("ANALYSING", f"Processing {fn[:35]}…")

        # ── Read content (blocking — runs in worker thread) ───────────────
        content = ""
        file_type = "unknown"
        try:
            if ex in (".pdf",):
                file_type = "PDF document"
                content = self.reader._pdf(fp)
            elif ex in (".docx",".doc"):
                file_type = "Word document"
                content = self.reader._docx(fp)
            elif ex in (".xlsx",".xls"):
                file_type = "Excel spreadsheet"
                content = self.reader._excel(fp)
            elif ex == ".csv":
                file_type = "CSV data file"
                content = self.reader._csv(fp)
            elif ex in (".png",".jpg",".jpeg",".gif",".bmp"):
                file_type = "Image file"
                if self.vision:
                    from PIL import Image as _PIL_Image
                    img_full = _PIL_Image.open(fp)
                    # Bug found live on 24/07/2026, same test session as the
                    # OCR-grounding fix itself: OCR was being run on the SAME
                    # copy shrunk down for LLaVA — a real screenshot went from
                    # 3440x1392 to 1024x414 (a 3.4x reduction) before OCR ever
                    # saw it, blurring clearly-legible text past Tesseract's
                    # reading threshold and silently producing zero OCR text.
                    # LLaVA's patch-based encoder barely needs resolution and
                    # benefits from the smaller/faster payload; Tesseract is
                    # the opposite — it runs locally (no payload-size concern)
                    # and needs real resolution to read small UI text. Keep
                    # two separate copies instead of reusing one.
                    img = img_full.copy()
                    # Shrink before sending to LLaVA — reduces base64 size & processing time
                    img.thumbnail((1024, 1024))
                    # Found live on 24/07/2026: llava:7b (the only vision model
                    # actually installed — confirmed via `ollama list`, no
                    # llava:13b available) confidently described browser tabs
                    # and a phone chat that were not in the real test image at
                    # all. Small local VLMs will fabricate plausible detail
                    # rather than admit uncertainty unless explicitly told not
                    # to. This prompt is deliberately blunt about that.
                    content = self.vision.analyse(
                        img,
                        "Describe ONLY what you can actually see in this image. "
                        "Do not guess, assume, or invent any app, website, text, "
                        "or content that isn't clearly visible. If text is too "
                        "small or blurry to read, say so instead of guessing "
                        "what it might say. If you are not confident about a "
                        "detail, say 'I can't tell' rather than stating it as "
                        "fact. A short, accurate description is better than a "
                        "long, detailed, wrong one."
                    )
                    self._vision_used = getattr(self.vision, "llava_model", "llava")
                    # OCR grounding — added 24/07/2026 alongside pytesseract +
                    # Tesseract install. Mechanical character recognition, not
                    # a generative description, so it can't hallucinate scene
                    # content the way llava did. Runs on img_full (a much
                    # lighter downscale than LLaVA's copy — see the note
                    # above) so small UI text stays legible. Empty string
                    # means either no readable text or OCR unavailable —
                    # _ocr_available tracks which, for the disclaimer, since
                    # those are different situations.
                    img_ocr = img_full.copy()
                    img_ocr.thumbnail((2600, 2600))
                    ocr_text = self.vision.extract_text(img_ocr) if hasattr(self.vision, "extract_text") else ""
                    self._ocr_available = getattr(self.vision, "_tesseract_ok", False)
                    if ocr_text:
                        content = (
                            f"OCR-EXTRACTED TEXT (mechanically read from the image "
                            f"by Tesseract — this is literal, verified text, not a "
                            f"guess):\n{ocr_text[:2000]}\n\n"
                            f"VISION MODEL'S DESCRIPTION (llava:7b's interpretation "
                            f"of the scene — may be inaccurate, especially for "
                            f"anything not covered by the OCR text above):\n{content}"
                        )
                else:
                    content = "Image file — vision module needed to analyse"
            elif ex in (".txt",".md",".js",".html",".css",".json"):
                file_type = "Text/Code file"
                content = self.reader._text(fp)
            else:
                file_type = f"{ex.upper()} file"
                try: content = self.reader._text(fp)
                except: content = "Could not read this file type"

            if not content:
                content = "File appears to be empty or could not be read"

            # Store in project memory
            store_text = "File: " + fn + " (" + file_type + ")\n\n" + content[:5000]
            self.projects.store_in_project(store_text, kind="file")

            elapsed_total = int(_time.time() - start_ts)
            if file_type == "Image file":
                # Found live on 24/07/2026: the ORIGINAL version of this
                # prompt handed llava's description to the text model and
                # asked for a confident, structured "**Issues or important
                # information**" style breakdown — which meant a wrong
                # vision description got elaborated into an even more
                # detailed, more confident-sounding WRONG analysis, with
                # invented "issues" and "recommendations" for content that
                # was never in the image. This version says explicitly that
                # the description below may itself be inaccurate, and asks
                # for a plain summary instead of manufactured depth.
                prompt = (
                    f"Here's what's known about an image called '{fn}':\n\n"
                    f"{content[:4000]}\n\n"
                    "If OCR-EXTRACTED TEXT is present above, treat it as "
                    "verified ground truth — it was mechanically read, not "
                    "guessed. Lead with it if it's informative. The VISION "
                    "MODEL'S DESCRIPTION (or the only content, if no OCR text "
                    "was found) came from a small local model that can misread "
                    "or invent detail on busy/text-heavy screenshots — treat it "
                    "as a rough first pass, not verified fact. "
                    "Give the user a short, plain-language summary of the gist of "
                    "what this shows. Do NOT invent additional specifics beyond "
                    "what's given above, do NOT manufacture a bulleted "
                    "'issues/recommendations' analysis of content that isn't "
                    "clearly stated, and do NOT present the vision model's part "
                    "with more confidence than it warrants. If there's no OCR "
                    "text and the vision description sounds vague, "
                    "contradictory, or generic, say plainly that it may not "
                    "have read the image accurately and suggest the user describe "
                    "what he's after in words instead."
                )
            else:
                prompt = (
                    f"I uploaded a {file_type} called '{fn}'. "
                    f"Here is its content:\n\n{content[:4000]}\n\n"
                    "Please analyse this thoroughly: identify what it is, "
                    "what it contains, any issues or important information, "
                    "and what actions might be useful."
                )

        except Exception as e:
            _timer_running[0] = False
            self.after(0, lambda err=e: (
                self.chat.configure(state=tk.NORMAL),
                self._delete_last_thinking_line(fn),
                self.chat.configure(state=tk.DISABLED),
                self._chat_write(f"Could not read {fn}: {err}","error_msg"),
            ))
            return

        # ── Stop timer, inject prompt, wait for streaming to finish ───────
        _timer_running[0] = False

        # Wait if ARIA is still streaming a previous response
        wait_limit = 60
        waited = 0
        while self.streaming and waited < wait_limit:
            _time.sleep(0.5)
            waited += 0.5

        done_event = threading.Event()

        def _start_stream(p=prompt, fn=fn, elapsed=elapsed_total):
            """Called on main thread to safely start streaming."""
            self.history.append({"role": "user", "content": p})
            self._log(USER_NAME, p)
            # Replace 'Analysing…' line with 'thinking...'
            self.chat.configure(state=tk.NORMAL)
            self._delete_last_thinking_line(fn)
            self.chat.configure(state=tk.DISABLED)
            self.streaming = True
            self.current_response = ""
            self.send_btn.configure(
                state="disabled", text="  …  ",
                fg_color=BORDER, text_color=TEXT_DIM)
            self._chat_write("ARIA","aria_name")
            # Code-authored disclaimer, not an LLM instruction — added
            # 24/07/2026 after llava:7b confidently described browser tabs
            # and a phone chat that weren't in the actual test image. Prompt
            # wording alone (see _analyse_one_file) can reduce this but can't
            # guarantee it's followed by either the vision model or the text
            # model elaborating on its output, so this line is written
            # directly by the app itself — it always appears for image
            # analysis, independent of what any model does or doesn't say.
            if file_type == "Image file" and getattr(self, "_vision_used", None):
                # OCR grounding (pytesseract + Tesseract) added 24/07/2026 —
                # when it found real text, that part of the summary below is
                # mechanically verified, not a model's guess, so the warning
                # is scoped down to just the vision model's scene description.
                if getattr(self, "_ocr_available", False):
                    self._chat_write(
                        f"  ⚠ Analysed by local vision model ({self._vision_used}) "
                        f"with OCR text extraction (Tesseract). Any literal text "
                        f"quoted below was mechanically read and is reliable — "
                        f"the surrounding scene description is still the vision "
                        f"model's interpretation and can be wrong, especially "
                        f"for anything OCR didn't pick up.",
                        "code_notice")
                else:
                    self._chat_write(
                        f"  ⚠ Analysed by local vision model ({self._vision_used}) — "
                        f"on busy or text-heavy screenshots this can misread or "
                        f"invent detail. Treat the summary below as a rough first "
                        f"look, not a verified read of the image.",
                        "code_notice")
                self._vision_used = None
                self._ocr_available = False
            self._chat_write(f"  thinking… (analysed in {elapsed}s)","thinking")

            t = threading.Thread(target=self._stream, daemon=True)
            t.start()
            # Poll until stream thread finishes then signal worker
            def _poll():
                if t.is_alive():
                    self.after(300, _poll)
                else:
                    done_event.set()
            self.after(300, _poll)

        self.after(0, _start_stream)
        # Block the worker until streaming completes so next file waits its turn
        done_event.wait(timeout=300)

    def _delete_last_thinking_line(self, fn: str):
        """Remove the 'Analysing <fn>…' thinking line from the chat widget (main thread)."""
        try:
            idx = self.chat.search(f"  Analysing {fn}", "1.0", tk.END, backwards=True)
            if idx:
                line_start = self.chat.index(f"{idx} linestart")
                line_end   = self.chat.index(f"{idx} lineend + 1c")
                self.chat.delete(line_start, line_end)
        except Exception:
            # Fallback: delete end-2l (old behaviour)
            try: self.chat.delete("end-2l","end-1c")
            except Exception: pass

    def _interrupt_response(self):
        """Stop ARIA mid-response immediately — text stream AND any running
        render/analysis worker threads."""
        # Hard cancel for worker threads (renders, analysis, motion bakes)
        self._cancel_work = True
        self.streaming = False
        self._stream_gen += 1               # invalidate the running stream thread
        if self.current_response:           # keep whatever was produced so far
            self.history.append({"role":"assistant","content":self.current_response})
            try: self._save_session()
            except Exception: pass
        self.current_response = ""
        self.chat.configure(state=tk.NORMAL)
        self.chat.insert(tk.END,"\n  [Stopped — all rendering and analysis halted]\n","image_header")
        self.chat.configure(state=tk.DISABLED)
        self.chat.see(tk.END)
        self.send_btn.configure(state="normal",text="▶  SEND",fg_color=CYAN,text_color=BG_MAIN)
        self.stop_btn.configure(text_color=TEXT_DIM)

    # ── Self-Expansion ────────────────────────────────────────────────────────
    def _initiate_expansion(self, purpose: str):
        """Entry point for capability expansion — shows password dialog first."""
        if not self.expander:
            self._chat_write("ARIA","aria_name")
            self._chat_write("Self-expansion engine not loaded — check the ARIA folder\\modules\\aria_expansion.py","error_msg")
            return

        self._chat_write("ARIA","aria_name")
        msg = "Expansion requested: " + purpose + "\n\nThis will research the internet, write new code and install packages.\nAuthorisation required to proceed."
        self._chat_write(msg,"aria_msg")
        # Show password dialog
        self.after(200, lambda p=purpose: self._expansion_password_dialog(p))

    def _master_setup_dialog(self):
        """Forced on first boot: create the master password before ARIA can be used."""
        if not self.auth or self.auth.is_set():
            return
        import tkinter as _tk
        dlg = ctk.CTkToplevel(self)
        dlg.title("ARIA — Create Master Password")
        dlg.geometry("460x340"); dlg.configure(fg_color=BG_MAIN)
        dlg.attributes("-topmost", True); dlg.resizable(False, False); dlg.grab_set()
        if os.path.exists(ICON_PATH):
            try: dlg.iconbitmap(ICON_PATH)
            except Exception: pass
        ctk.CTkLabel(dlg,text="🔐  Create Your Master Password",
            font=ctk.CTkFont("Consolas",13,"bold"),text_color=AMBER).pack(pady=(22,6))
        ctk.CTkLabel(dlg,text="Required on first boot. ARIA needs this password plus an\n"
            "explicit request before it will write, run, or modify code.\nStored as a salted hash — never plaintext.",
            font=ctk.CTkFont("Segoe UI",10),text_color=TEXT_DIM,justify="center").pack(pady=(0,12))
        pw1=ctk.CTkEntry(dlg,show="●",width=280,height=38,placeholder_text="New master password",
            font=ctk.CTkFont("Consolas",13),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=5); pw1.pack(pady=6); pw1.focus()
        pw2=ctk.CTkEntry(dlg,show="●",width=280,height=38,placeholder_text="Confirm master password",
            font=ctk.CTkFont("Consolas",13),fg_color=BG_INPUT,text_color=TEXT_HI,
            border_color=BORDER,border_width=1,corner_radius=5); pw2.pack(pady=6)
        err=ctk.CTkLabel(dlg,text="",font=ctk.CTkFont("Consolas",9),text_color=ERR); err.pack()
        def _save():
            p1,p2=pw1.get(),pw2.get()
            if len(p1)<4: err.configure(text="Use at least 4 characters."); return
            if p1!=p2: err.configure(text="Passwords do not match."); return
            if self.auth.setup(p1):
                dlg.destroy()
            else:
                err.configure(text="Could not save password.")
        def _on_close():
            # First boot requires a password — refuse to continue without one.
            from tkinter import messagebox as _mb
            if not self.auth.is_set():
                if _mb.askyesno("Master password required",
                    "A master password is required on first boot.\nQuit ARIA instead?"):
                    self.destroy()
                else:
                    return
            dlg.destroy()
        dlg.protocol("WM_DELETE_WINDOW", _on_close)
        ctk.CTkButton(dlg,text="Set Password",width=200,height=40,fg_color=GREEN,text_color=BG_MAIN,
            font=ctk.CTkFont("Consolas",11,"bold"),command=_save).pack(pady=(14,0))

    def _require_master(self, action_label="this action"):
        """Prompt for the master password before a powerful action. Returns True if authorised."""
        if not self.auth:
            return True  # auth module missing — fail open is undesirable, but don't hard-block core use
        if not self.auth.is_set():
            self._master_setup_dialog()
            return False
        from tkinter import messagebox as _mb
        pw = simpledialog.askstring("Master password required",
            f"Enter your master password to authorise:\n{action_label}",
            show="●", parent=self)
        if pw is None:
            return False
        if self.auth.verify(pw):
            return True
        _mb.showerror("Authorisation failed", "Incorrect master password — action blocked.")
        return False

    def _expansion_password_dialog(self, purpose: str):
        """Modal password dialog before any code expansion."""
        import tkinter as _tk

        dialog = ctk.CTkToplevel(self)
        dialog.title("ARIA — Code Expansion Authorisation")
        dialog.geometry("460x320")
        dialog.configure(fg_color=BG_MAIN)
        dialog.attributes("-topmost", True)
        dialog.resizable(False, False)
        dialog.grab_set()

        # Icon
        if os.path.exists(ICON_PATH):
            try: dialog.iconbitmap(ICON_PATH)
            except: pass

        ctk.CTkLabel(dialog,
            text="⚠  AUTHORISATION REQUIRED",
            font=ctk.CTkFont("Consolas",13,"bold"),
            text_color=AMBER).pack(pady=(24,6))

        ctk.CTkLabel(dialog,
            text="ARIA is about to research the internet, write new code and install packages.",
            font=ctk.CTkFont("Segoe UI",11),
            text_color=TEXT, justify="center").pack(pady=(0,4))

        ctk.CTkLabel(dialog,
            text=f"Capability: {purpose[:55]}",
            font=ctk.CTkFont("Consolas",9),
            text_color=CYAN).pack(pady=(0,14))

        ctk.CTkLabel(dialog,
            text="Enter authorisation password:",
            font=ctk.CTkFont("Segoe UI",11),
            text_color=TEXT_DIM).pack()

        pw_entry = ctk.CTkEntry(dialog,
            show="●", width=260, height=38,
            font=ctk.CTkFont("Consolas",13),
            fg_color=BG_INPUT, text_color=TEXT_HI,
            border_color=BORDER, border_width=1,
            corner_radius=5)
        pw_entry.pack(pady=8)
        pw_entry.focus()

        err_lbl = ctk.CTkLabel(dialog, text="",
            font=ctk.CTkFont("Consolas",9), text_color=ERR)
        err_lbl.pack()

        def _authorise():
            if self.auth and self.auth.verify(pw_entry.get()):
                dialog.destroy()
                self._run_expansion(purpose)
            else:
                err_lbl.configure(text="Incorrect password — expansion blocked")
                pw_entry.delete(0, "end")
                # Log failed attempt
                try: self.expander._log(f"FAILED AUTH ATTEMPT for: {purpose}")
                except Exception: pass

        def _cancel():
            dialog.destroy()
            self._chat_write("ARIA","aria_name")
            self._chat_write("Expansion cancelled.","aria_msg")

        btn_row = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_row.pack(pady=14)

        ctk.CTkButton(btn_row,
            text="✓  Authorise",width=130,height=34,
            font=ctk.CTkFont("Consolas",11,"bold"),
            fg_color=AMBER, text_color=BG_MAIN,
            hover_color="#c08030", corner_radius=5,
            command=_authorise).pack(side="left",padx=8)

        ctk.CTkButton(btn_row,
            text="✕  Cancel",width=90,height=34,
            font=ctk.CTkFont("Consolas",10),
            fg_color="#F5E2DF", text_color=ERR,
            hover_color="#300a0a", corner_radius=5,
            command=_cancel).pack(side="left")

        pw_entry.bind("<Return>", lambda e: _authorise())
        pw_entry.bind("<Escape>", lambda e: _cancel())

    def _run_expansion(self, purpose: str):
        """Run the full expansion pipeline after password authorised."""
        self._chat_write("ARIA","aria_name")
        exp_msg = ("Authorised. Starting expansion: " + purpose + "\n"
                   "Searching the internet, writing code and installing packages.\n"
                   "This may take a few minutes — I will update you at each step.")
        self._chat_write(exp_msg,"aria_msg")


        # Find matching capability from map
        cap_key = purpose.lower().strip()
        description = purpose
        search_hint = f"python library {purpose} tutorial"

        if self.expander:
            for key, (desc, hint) in self.expander.CAPABILITY_MAP.items():
                if key in cap_key or cap_key in key:
                    description = desc
                    search_hint = hint
                    cap_key     = key
                    break

        def _progress(msg):
            self.after(0, lambda m=msg: self._chat_write(f"  ↳ {m}","thinking"))

        def _expand_thread():
            try:
                item = self.expander.expand(
                    capability        = cap_key,
                    description       = description,
                    search_hint       = search_hint,
                    progress_callback = _progress
                )
                def _done():
                    fn = item.get("filename","unknown")
                    done_msg = ("Expansion complete. New module: " + fn + "\n\n"
                                "It is in your Sandbox tab for review.\n"
                                "Approve to integrate, or Reject if you want changes.")
                    self._chat_write("ARIA","aria_name")
                    self._chat_write(done_msg,"aria_msg")
                    self._open_right_panel("Sandbox")
                    self._sandbox_refresh()
                self.after(0, _done)
            except Exception as e:
                self.after(0, lambda err=e:(
                    self._chat_write("ARIA","aria_name"),
                    self._chat_write(f"Expansion error: {err}","error_msg")
                ))

        threading.Thread(target=_expand_thread, daemon=True).start()

    # ── Security ──────────────────────────────────────────────────────────────
    def _security_alert(self, msg: str, level: str):
        """Called by security engine when a threat is detected."""
        def _ui_post_safe(fn):
            try:
                self.after(0, fn)
                return True
            except RuntimeError:          # Tk not in mainloop yet / shutting down
                try: self._pending_alerts.append((level, msg))
                except AttributeError: self._pending_alerts = [(level, msg)]
                return False
        # Update header pill colour
        col = ERR if level in ("CRITICAL","HIGH") else AMBER if level=="WARN" else GREEN
        if hasattr(self, "security_dot"):
            _ui_post_safe(lambda c=col: (
                self.security_dot.configure(text_color=c),
                self.security_lbl.configure(text_color=c,
                    text="THREAT" if level in ("CRITICAL","HIGH") else "ALERT" if level=="WARN" else "SECURE")
            ))

        # Show critical threats in chat
        if level in ("CRITICAL","HIGH"):
            def _show():
                self._chat_write("ARIA","aria_name")
                alert_msg = "SECURITY ALERT (" + level + ")\n" + msg
                self._chat_write(alert_msg,"error_msg")
            _ui_post_safe(_show)

        # Reset pill to green after 10 seconds if no more threats
        def _reset():
            time.sleep(10)
            if self.security and not self.security.recent_threats(1):
                if hasattr(self, "security_dot"):
                    _ui_post_safe(lambda: (
                        self.security_dot.configure(text_color=GREEN),
                        self.security_lbl.configure(text_color=GREEN, text="SECURE")
                    ))
        threading.Thread(target=_reset, daemon=True).start()

    def _start_security_delayed(self):
        """Start security in background thread — called after mainloop() is live."""
        threading.Thread(target=self.security.start, daemon=True).start()

    def _security_status_text(self) -> str:
        if not self.security:
            return "Security engine offline"
        s = self.security.status()
        lines = [
            "ARIA Security Engine — " + ("ACTIVE" if s["active"] else "OFFLINE"),
            "",
            "Encryption    : " + s["encryption"],
            "Firewall      : " + s["firewall"],
            "File Integrity: " + s["integrity"],
            "Network       : " + s["network"],
            "Process Watch : " + s["processes"],
            "",
            "Inputs scanned: " + str(s["inputs_scanned"]),
            "Attacks blocked:" + str(s["attacks_blocked"]),
            "Threats logged: " + str(s["threats_detected"]),
        ]
        recent = self.security.recent_threats(5)
        if recent:
            lines += ["", "Recent threats:"]
            for t in reversed(recent):
                lines.append("  [" + t["level"] + "] " + t["message"][:80])
        return "\n".join(lines)


    def _on_close(self):
        if self.security: self.security.stop()
        self.voice.stop(); self._session_to_memory(); self._save_session(); self.destroy()

# ── Entry Point ────────────────────────────────────────────────────────────────
if __name__=="__main__":
    print()
    print("  ╔══════════════════════════════════════════════╗")
    print("  ║  ARIA  ·  v7  ·  Complete Build              ║")
    print(f"  ║  Model   : {MODEL:<32}║")
    print(f"  ║  Voice   : {'Active' if SR_OK else 'pip install SpeechRecognition':<32}║")
    print(f"  ║  Scraper : {'Trafilatura+Selenium+Playwright' if TRAF_OK else 'Basic':<32}║")
    print(f"  ║  Files   : {'PDF+DOCX+XLSX+CSV' if PDF_OK else 'Basic':<32}║")
    print(f"  ║  Memory  : {'ChromaDB' if CHROMA_OK else 'OFFLINE':<32}║")
    print("  ╚══════════════════════════════════════════════╝")
    print()
    ARIADesktop().mainloop()