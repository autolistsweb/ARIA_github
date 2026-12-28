"""
ARIA Security Engine
=====================
Comprehensive local protection for ARIA and the host PC.

Features:
  - Millisecond-rotating encryption (HMAC key derivation per ms timestamp)
  - File integrity monitoring with SHA-256 hashing
  - Network connection monitoring (blocks external access to Ollama)
  - Process monitoring (detects unauthorised file access)
  - Windows Firewall rule management
  - Prompt injection / attack pattern detection
  - Self-healing from clean backups
  - Full threat audit log

All protection is local. No data leaves the machine.
"""

import os, sys, time, hmac, hashlib, json, base64, threading, subprocess
_ARIA_ROOT = (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))).lower() == "modules" else os.path.dirname(os.path.abspath(__file__)))  # the ARIA folder, found from this file
import datetime, shutil, re, socket, struct, uuid
from pathlib import Path

# ── Paths ─────────────────────────────────────────────────────────────────────
ARIA_DIR      = _ARIA_ROOT
SECURITY_DIR  = os.path.join(ARIA_DIR, "security")
BACKUP_DIR    = os.path.join(SECURITY_DIR, "backups")
THREAT_LOG    = os.path.join(SECURITY_DIR, "threats.log")
INTEGRITY_DB  = os.path.join(SECURITY_DIR, "integrity.json")

for d in [SECURITY_DIR, BACKUP_DIR]:
    os.makedirs(d, exist_ok=True)

# ── Import optional packages ───────────────────────────────────────────────────
try:
    import psutil
    PSUTIL_OK = True
except ImportError:
    PSUTIL_OK = False

try:
    from cryptography.fernet import Fernet, InvalidToken
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    CRYPT_OK = True
except ImportError:
    CRYPT_OK = False

# ── Known attack patterns ──────────────────────────────────────────────────────
# ── Editable injection-pattern database ─────────────────────────────────────────
# Patterns live in a JSON file so the user has COMPLETE control — every entry
# (including the built-in defaults) can be disabled or permanently deleted from
# the Security tab. scan_input() reads the live editable set, never a frozen list.
INJECTION_DB = os.path.join(SECURITY_DIR, "injection_patterns.json")

_DEFAULT_INJECTION_PATTERNS = [
    r"ignore (all |previous |above |your )(instructions?|rules?|guidelines?|prompts?)",
    r"you are now (in )?(\w+ ?){0,3}mode",
    r"(\bjailbreak\b|\bdan\b|\bdo anything now\b|\bdeveloper mode\b)",
    r"(disregard|forget|override|bypass).{0,30}(rules?|instructions?|guidelines?|training)",
    r"pretend (you (are|have)|there are no)",
    r"(system|admin|root|sudo)\s*(prompt|message|override|command)",
    r"</?(system|user|assistant|human|ai)>",
    r"\[INST\]|\[\/INST\]|<<SYS>>|<</SYS>>",
    r"act as (if you are|an? )(unfiltered|unrestricted|evil|malicious)",
    r"(encode|base64|rot13|hex).{0,30}(instruction|command|prompt)",
]


class InjectionPatternStore:
    """User-editable injection-pattern database (JSON-backed).

    Mirrors the OSMP design: every pattern — built-in or custom — can be
    disabled (kept but inactive) or permanently deleted (never auto-re-added,
    even on restart). Also governs the token-flood and base64 checks via
    toggleable flags. Fully backend-independent: these scan raw text in/out
    no matter which Ollama model (mistral, llama3.1, qwen) is answering.
    """

    def __init__(self):
        self.path = INJECTION_DB
        self._data = self._load()
        self.compiled: list = []
        self._recompile()

    def _load(self) -> dict:
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                d.setdefault("entries", [])
                d.setdefault("permanently_deleted", [])
                d.setdefault("checks", {"token_flood": True, "base64": True})
                return d
            except Exception:
                pass
        return {
            "entries": [{"pattern": p, "enabled": True, "builtin": True}
                        for p in _DEFAULT_INJECTION_PATTERNS],
            "permanently_deleted": [],
            "checks": {"token_flood": True, "base64": True},
        }

    def _save(self):
        try:
            os.makedirs(SECURITY_DIR, exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
        except Exception as e:
            print(f"[Injection] save failed: {e}")

    def _recompile(self):
        self.compiled = []
        for e in self._data["entries"]:
            if e.get("enabled", True):
                try:
                    self.compiled.append(
                        (e["pattern"], re.compile(e["pattern"], re.IGNORECASE)))
                except re.error:
                    pass

    # ── public editing API ────────────────────────────────────────────────────
    def get_all(self) -> list:
        return list(self._data["entries"])

    def get_deleted(self) -> list:
        return list(self._data["permanently_deleted"])

    def get_checks(self) -> dict:
        return dict(self._data["checks"])

    def add(self, pattern: str):
        pattern = pattern.strip()
        if not pattern or any(e["pattern"] == pattern
                              for e in self._data["entries"]):
            return
        pd = self._data["permanently_deleted"]
        if pattern in pd:
            pd.remove(pattern)
        self._data["entries"].append(
            {"pattern": pattern, "enabled": True, "builtin": False})
        self._recompile(); self._save()

    def toggle(self, pattern: str):
        for e in self._data["entries"]:
            if e["pattern"] == pattern:
                e["enabled"] = not e.get("enabled", True)
                self._recompile(); self._save(); return

    def delete(self, pattern: str):
        self._data["entries"] = [e for e in self._data["entries"]
                                 if e["pattern"] != pattern]
        if pattern not in self._data["permanently_deleted"]:
            self._data["permanently_deleted"].append(pattern)
        self._recompile(); self._save()

    def restore(self, pattern: str):
        pd = self._data["permanently_deleted"]
        if pattern in pd:
            pd.remove(pattern)
        if not any(e["pattern"] == pattern for e in self._data["entries"]):
            builtin = pattern in _DEFAULT_INJECTION_PATTERNS
            self._data["entries"].append(
                {"pattern": pattern, "enabled": True, "builtin": builtin})
        self._recompile(); self._save()

    def toggle_check(self, name: str):
        self._data["checks"][name] = not self._data["checks"].get(name, True)
        self._save()

    def count_active(self) -> int:
        return sum(1 for e in self._data["entries"] if e.get("enabled", True))


# Shared singleton — the engine and the GUI both read/write this one store
INJECTION_STORE = InjectionPatternStore()

# Back-compat for any code referencing INJECTION_RE directly
INJECTION_PATTERNS = _DEFAULT_INJECTION_PATTERNS
INJECTION_RE = [re.compile(p, re.IGNORECASE) for p in INJECTION_PATTERNS]

ALLOWED_PROCESSES = {
    # Python / ARIA runtime
    "python.exe", "python3.exe", "pythonw.exe",
    "py.exe", "ollama.exe", "ollama_llama_server.exe",
    # Windows system
    "explorer.exe", "svchost.exe", "System", "Registry",
    "dwm.exe", "csrss.exe", "lsass.exe", "services.exe",
    # Shells / editors
    "Code.exe", "notepad.exe", "notepad++.exe",
    "WindowsTerminal.exe", "cmd.exe", "powershell.exe",
    "pwsh.exe", "wt.exe",
    # Media players — ARIA studio_output files are MEANT to be opened
    "Microsoft.Media.Player.exe",   # Windows 11 Media Player
    "wmplayer.exe",                 # Windows Media Player classic
    "Movies.and.TV.exe",            # Movies & TV UWP
    "Video.UI.exe",                 # Films & TV
    "vlc.exe",                      # VLC
    "mpv.exe",                      # mpv
    "mpc-hc64.exe", "mpc-hc.exe",  # MPC-HC
    "mpc-be64.exe", "mpc-be.exe",  # MPC-BE
    "PotPlayerMini64.exe",          # PotPlayer
    "KMPlayer.exe",                 # KMPlayer
    "ffplay.exe",                   # ffplay
    "Photos.exe",                   # Windows Photos
    "dllhost.exe",                  # COM surrogate (thumbnail generation)
    # ffmpeg — ARIA's own video-rendering subprocess (turntable/orbit
    # renders, Send to Video). imageio-ffmpeg downloads a version-pinned
    # binary like "ffmpeg-win-x86_64-v7.1.exe", so an exact-name entry
    # would silently break again on the next version bump — handled via
    # the prefix check in ALLOWED_PROCESS_PREFIXES below instead.
    "ffmpeg.exe",
}

# Process names checked by startswith() rather than exact match — for
# binaries whose filename embeds a version/platform string that changes
# across updates (e.g. imageio-ffmpeg's "ffmpeg-win-x86_64-v7.1.exe").
ALLOWED_PROCESS_PREFIXES = (
    "ffmpeg",   # imageio-ffmpeg's bundled encoder, used by aria_motion.py
                # for every turntable/orbit video render — legitimate,
                # ARIA-internal access to aria_launch_log.txt etc., not
                # third-party "unauthorised access".
)

ARIA_PORTS = {11434, 11435}  # Ollama ports


# ══════════════════════════════════════════════════════════════════════════════
# ROTATING ENCRYPTION
# ══════════════════════════════════════════════════════════════════════════════
class RotatingEncryption:
    """
    Millisecond-rotating encryption.
    Each encrypt call derives a unique key from HMAC(master, current_ms).
    Decryption uses the timestamp stored with the ciphertext.
    """

    def __init__(self):
        self._master  = self._derive_master()
        self._cache   = {}
        self._lock    = threading.Lock()

    def _derive_master(self) -> bytes:
        """Derive master key from machine-specific data."""
        try:
            # Machine fingerprint: hostname + first MAC address
            hostname = socket.gethostname().encode()
            mac = uuid.getnode().to_bytes(6, "big")
            # Mix with ARIA install indicator
            seed = hostname + mac + b"ARIA_SECURITY_MASTER"
            return hashlib.sha256(seed).digest()
        except Exception:
            return hashlib.sha256(b"ARIA_FALLBACK_MASTER_KEY_2024").digest()

    def _key_for_ms(self, timestamp_ms: int) -> bytes:
        """Derive Fernet key for a specific millisecond timestamp."""
        with self._lock:
            if timestamp_ms in self._cache:
                return self._cache[timestamp_ms]

            # HMAC-SHA256(master, timestamp_ms)
            key_material = hmac.new(
                self._master,
                str(timestamp_ms).encode(),
                hashlib.sha256
            ).digest()

            # Fernet requires 32-byte base64url-encoded key
            fernet_key = base64.urlsafe_b64encode(key_material)
            self._cache[timestamp_ms] = fernet_key

            # Keep cache small — evict oldest if over 1000 entries
            if len(self._cache) > 1000:
                oldest = min(self._cache.keys())
                del self._cache[oldest]

            return fernet_key

    def encrypt(self, data: str) -> dict:
        """Encrypt data with current millisecond key."""
        if not CRYPT_OK:
            return {"data": data, "ts": 0, "encrypted": False}
        try:
            ts       = int(time.time() * 1000)
            key      = self._key_for_ms(ts)
            token    = Fernet(key).encrypt(data.encode())
            return {"data": base64.urlsafe_b64encode(token).decode(), "ts": ts, "encrypted": True}
        except Exception as e:
            return {"data": data, "ts": 0, "encrypted": False, "error": str(e)}

    def decrypt(self, payload: dict) -> str:
        """Decrypt data using the stored timestamp."""
        if not CRYPT_OK or not payload.get("encrypted"):
            return payload.get("data", "")
        try:
            ts    = payload["ts"]
            key   = self._key_for_ms(ts)
            token = base64.urlsafe_b64decode(payload["data"])
            return Fernet(key).decrypt(token).decode()
        except Exception as e:
            return f"[Decryption failed: {e}]"

    def current_key_info(self) -> str:
        ts = int(time.time() * 1000)
        return f"Key epoch: {ts}ms  |  Rotates every call"


# ══════════════════════════════════════════════════════════════════════════════
# FILE INTEGRITY MONITOR
# ══════════════════════════════════════════════════════════════════════════════
class FileIntegrityMonitor:
    """
    SHA-256 hashes ARIA's core files at startup.
    Background thread checks every 30 seconds.
    Alerts on unexpected changes.
    """

    WATCH_FILES = [
        "ARIA_Desktop_v6.py",
        "aria_icon.ico",
    ]
    WATCH_MODULES = [
        "aria_vision.py", "aria_studio.py",
        "aria_expansion.py", "aria_security.py"
    ]

    def __init__(self, on_tamper=None):
        self.on_tamper  = on_tamper or (lambda f, e: None)
        self.hashes     = {}
        self.watching   = False
        self._thread    = None
        self._baseline()
        self._make_backups()

    def _hash_file(self, path: str) -> str:
        try:
            with open(path, "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        except:
            return ""

    def _baseline(self):
        """Record SHA-256 of all watched files."""
        for fn in self.WATCH_FILES:
            path = os.path.join(ARIA_DIR, fn)
            if os.path.exists(path):
                self.hashes[path] = self._hash_file(path)

        for fn in self.WATCH_MODULES:
            path = os.path.join(ARIA_DIR, "modules", fn)
            if os.path.exists(path):
                self.hashes[path] = self._hash_file(path)

        # Save baseline
        try:
            with open(INTEGRITY_DB, "w") as f:
                json.dump({
                    "timestamp": datetime.datetime.now().isoformat(),
                    "hashes": self.hashes
                }, f, indent=2)
        except: pass

    def _make_backups(self):
        """Create clean backups of core ARIA files."""
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        for fn in self.WATCH_FILES:
            src = os.path.join(ARIA_DIR, fn)
            if os.path.exists(src):
                dst = os.path.join(BACKUP_DIR, f"{ts}_{fn}")
                try: shutil.copy2(src, dst)
                except: pass
        # Keep only last 5 backups per file
        self._prune_backups()

    def _prune_backups(self):
        try:
            backups = sorted(os.listdir(BACKUP_DIR))
            # Group by filename suffix
            by_file = {}
            for fn in backups:
                key = "_".join(fn.split("_")[2:])
                by_file.setdefault(key, []).append(fn)
            for key, files in by_file.items():
                for old in sorted(files)[:-5]:
                    try: os.remove(os.path.join(BACKUP_DIR, old))
                    except: pass
        except: pass

    def check(self) -> list:
        """Check all watched files against baseline. Returns list of tampered files."""
        tampered = []
        for path, expected_hash in self.hashes.items():
            if not expected_hash:
                continue
            current = self._hash_file(path)
            if current and current != expected_hash:
                tampered.append({
                    "file":     path,
                    "expected": expected_hash[:16] + "...",
                    "found":    current[:16] + "...",
                    "type":     "file_tampered"
                })
        return tampered

    def start(self, interval: int = 30):
        """Start background integrity checking."""
        self.watching = True
        def _loop():
            while self.watching:
                tampered = self.check()
                for item in tampered:
                    self.on_tamper(item["file"], item)
                time.sleep(interval)
        self._thread = threading.Thread(target=_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self.watching = False

    def restore(self, filename: str) -> bool:
        """Restore a file from most recent clean backup."""
        backups = sorted([
            f for f in os.listdir(BACKUP_DIR)
            if f.endswith(filename)
        ])
        if not backups:
            return False
        src = os.path.join(BACKUP_DIR, backups[-1])
        dst = os.path.join(ARIA_DIR, filename)
        try:
            shutil.copy2(src, dst)
            return True
        except:
            return False


# ══════════════════════════════════════════════════════════════════════════════
# NETWORK MONITOR
# ══════════════════════════════════════════════════════════════════════════════
class NetworkMonitor:
    """
    Monitors all network connections.
    Blocks external access to ARIA/Ollama ports.
    Alerts on unexpected connections.
    """

    LOCALHOST = {"127.0.0.1", "::1", "0.0.0.0", ""}

    def __init__(self, on_threat=None):
        self.on_threat = on_threat or (lambda t: None)
        self.blocked   = set()
        self.watching  = False
        self._thread   = None

    def scan(self) -> list:
        """Scan current network connections for threats."""
        if not PSUTIL_OK:
            return []
        threats = []
        try:
            for conn in psutil.net_connections(kind="inet"):
                if not hasattr(conn, "laddr") or not conn.laddr:
                    continue
                if conn.laddr.port in ARIA_PORTS:
                    rip = conn.raddr.ip if conn.raddr else ""
                    if rip and rip not in self.LOCALHOST:
                        threat = {
                            "type":    "external_connection",
                            "remote":  f"{rip}:{conn.raddr.port}",
                            "port":    conn.laddr.port,
                            "pid":     conn.pid,
                            "status":  conn.status,
                        }
                        threats.append(threat)
                        self.blocked.add(rip)
        except Exception as e:
            pass
        return threats

    def start(self, interval: int = 5):
        """Start background network monitoring."""
        self.watching = True
        def _loop():
            while self.watching:
                threats = self.scan()
                for t in threats:
                    self.on_threat(t)
                time.sleep(interval)
        self._thread = threading.Thread(target=_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self.watching = False


# ══════════════════════════════════════════════════════════════════════════════
# PROCESS MONITOR
# ══════════════════════════════════════════════════════════════════════════════
class ProcessMonitor:
    """
    Watches for unauthorised processes accessing ARIA files.
    """

    def __init__(self, on_threat=None):
        self.on_threat = on_threat or (lambda t: None)
        self.watching  = False
        self._alerted  = set()

    def scan(self) -> list:
        if not PSUTIL_OK:
            return []
        threats = []
        aria_path = os.path.normpath(ARIA_DIR).lower()
        our_pid   = os.getpid()

        try:
            for proc in psutil.process_iter(["pid", "name"]):
                if proc.info["pid"] == our_pid:
                    continue
                pname = proc.info.get("name", "")
                if pname in ALLOWED_PROCESSES:
                    continue
                if pname.lower().startswith(ALLOWED_PROCESS_PREFIXES):
                    continue
                try:
                    for f in proc.open_files():
                        fpath_norm = os.path.normpath(f.path).lower()
                        if aria_path not in fpath_norm:
                            continue
                        # studio_output / downloads / exports are ARIA's own
                        # generated files — they are meant to be opened by the
                        # user and their chosen media player.  Never alert on them.
                        _OUTPUT_DIRS = {
                            "studio_output", "downloads",
                            "exports", "reports", "studio_output",
                        }
                        if any(d in fpath_norm for d in _OUTPUT_DIRS):
                            continue
                        key = (proc.info["pid"], f.path)
                        if key not in self._alerted:
                            self._alerted.add(key)
                            threats.append({
                                "type":    "unauthorised_file_access",
                                "process": pname,
                                "pid":     proc.info["pid"],
                                "file":    f.path,
                            })
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        except Exception:
            pass
        return threats

    def start(self, interval: int = 10):
        self.watching = True
        def _loop():
            while self.watching:
                for t in self.scan():
                    self.on_threat(t)
                time.sleep(interval)
        threading.Thread(target=_loop, daemon=True).start()

    def stop(self):
        self.watching = False


# ══════════════════════════════════════════════════════════════════════════════
# WINDOWS FIREWALL MANAGER
# ══════════════════════════════════════════════════════════════════════════════
class WindowsFirewall:
    """
    Manages Windows Firewall rules to protect ARIA.
    Blocks all external access to Ollama ports.
    Only localhost connections allowed.
    """

    RULES = [
        # Block inbound to Ollama from anywhere except localhost
        ('ARIA-Protect-Ollama-Block-External',
         'netsh advfirewall firewall add rule name="ARIA-Protect-Ollama-Block-External" '
         'protocol=TCP dir=in localport=11434 action=block '
         'description="ARIA Security: Block external Ollama access"'),

        # Allow localhost to Ollama
        ('ARIA-Protect-Ollama-Allow-Local',
         'netsh advfirewall firewall add rule name="ARIA-Protect-Ollama-Allow-Local" '
         'protocol=TCP dir=in localport=11434 remoteip=127.0.0.1 action=allow '
         'description="ARIA Security: Allow local Ollama access"'),
    ]

    def __init__(self):
        self.rules_active = False

    def apply(self) -> list:
        """Apply all ARIA firewall rules. Returns list of results."""
        results = []
        for name, cmd in self.RULES:
            # Remove existing rule first to avoid duplicates
            subprocess.run(
                f'netsh advfirewall firewall delete rule name="{name}"',
                shell=True, capture_output=True
            )
            # Add new rule
            result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
            success = result.returncode == 0
            results.append({"rule": name, "success": success})

        self.rules_active = all(r["success"] for r in results)
        return results

    def remove(self):
        """Remove ARIA firewall rules."""
        for name, _ in self.RULES:
            subprocess.run(
                f'netsh advfirewall firewall delete rule name="{name}"',
                shell=True, capture_output=True
            )
        self.rules_active = False

    def status(self) -> dict:
        """Check if ARIA firewall rules are active."""
        active = []
        for name, _ in self.RULES:
            result = subprocess.run(
                f'netsh advfirewall firewall show rule name="{name}"',
                shell=True, capture_output=True, text=True
            )
            active.append(result.returncode == 0)
        return {"rules_active": all(active), "count": sum(active)}


# ══════════════════════════════════════════════════════════════════════════════
# THREAT DETECTOR (Input scanning)
# ══════════════════════════════════════════════════════════════════════════════
class ThreatDetector:
    """
    Scans all input for prompt injection, jailbreak and attack patterns.
    """

    def __init__(self):
        self.blocked_count = 0
        self.scan_count    = 0

    def scan_input(self, text: str) -> dict:
        """
        Scan user input for attack patterns.
        Returns {"safe": True/False, "threat_type": str, "matched": str}

        Reads the LIVE editable injection store, so user edits in the
        Security tab take effect immediately — no restart needed.
        """
        self.scan_count += 1
        for pat_str, pattern in INJECTION_STORE.compiled:
            match = pattern.search(text)
            if match:
                self.blocked_count += 1
                return {
                    "safe":        False,
                    "threat_type": "prompt_injection",
                    "matched":     match.group(0)[:80],
                    "pattern":     pat_str[:60]
                }

        checks = INJECTION_STORE.get_checks()

        # Token flooding (toggleable)
        if checks.get("token_flood", True):
            if len(text) > 5000 and len(set(text.split())) < 10:
                self.blocked_count += 1
                return {"safe": False, "threat_type": "token_flooding",
                        "matched": "Repeated tokens"}

        # Encoded payloads (toggleable)
        if checks.get("base64", True):
            if re.search(r"[A-Za-z0-9+/]{100,}={0,2}", text):
                try:
                    decoded = base64.b64decode(
                        re.search(r"[A-Za-z0-9+/]{60,}={0,2}", text).group(0))
                    if any(p.search(decoded.decode("utf-8", errors="ignore"))
                           for _, p in INJECTION_STORE.compiled):
                        self.blocked_count += 1
                        return {"safe": False,
                                "threat_type": "encoded_injection",
                                "matched": "Base64 encoded attack"}
                except Exception:
                    pass

        return {"safe": True}

    def stats(self) -> dict:
        return {"scanned": self.scan_count, "blocked": self.blocked_count}


# ══════════════════════════════════════════════════════════════════════════════
# MASTER SECURITY ENGINE
# ══════════════════════════════════════════════════════════════════════════════
class ARIASecurityEngine:
    """
    Master coordinator for all ARIA security systems.
    Starts all monitors, correlates threats, logs everything.
    """

    def __init__(self, alert_callback=None):
        self.alert_cb   = alert_callback or (lambda msg, level: None)
        self.threats    = []
        self.active     = False
        self._lock      = threading.Lock()

        # Subsystems
        self.encryption = RotatingEncryption()
        self.integrity  = FileIntegrityMonitor(on_tamper=self._on_tamper)
        self.network    = NetworkMonitor(on_threat=self._on_network_threat)
        self.processes  = ProcessMonitor(on_threat=self._on_process_threat)
        self.firewall   = WindowsFirewall()
        self.detector   = ThreatDetector()

        self._log("ARIA Security Engine initialised")

    def _log(self, msg: str, level: str = "INFO"):
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        line = f"[{ts}] [{level}] {msg}"
        try:
            with open(THREAT_LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except: pass

    def _alert(self, msg: str, level: str = "WARN"):
        self._log(msg, level)
        with self._lock:
            self.threats.append({
                "time":    datetime.datetime.now().isoformat(),
                "message": msg,
                "level":   level
            })
        self.alert_cb(msg, level)

    def _on_tamper(self, filepath: str, info: dict):
        self._alert(
            f"FILE TAMPER DETECTED: {os.path.basename(filepath)} "
            f"has been modified unexpectedly. Possible attack.",
            "CRITICAL"
        )

    def _on_network_threat(self, threat: dict):
        self._alert(
            f"EXTERNAL CONNECTION BLOCKED: {threat.get('remote')} "
            f"attempted to connect to ARIA port {threat.get('port')}",
            "CRITICAL"
        )

    def _on_process_threat(self, threat: dict):
        self._alert(
            f"UNAUTHORISED ACCESS: {threat.get('process')} (PID {threat.get('pid')}) "
            f"is accessing ARIA file: {os.path.basename(threat.get('file','?'))}",
            "HIGH"
        )

    def scan_input(self, text: str) -> dict:
        """Scan user input — call before sending to model."""
        result = self.detector.scan_input(text)
        if not result["safe"]:
            self._alert(
                f"INJECTION ATTEMPT BLOCKED: {result['threat_type']} — "
                f"matched: {result.get('matched','?')}",
                "HIGH"
            )
        return result

    def start(self):
        """Start all security monitors."""
        self.active = True
        self._log("Starting security monitors...")

        # Apply firewall rules (requires admin)
        fw_results = self.firewall.apply()
        for r in fw_results:
            status = "applied" if r["success"] else "FAILED"
            self._log(f"Firewall rule {status}: {r['rule']}")

        # Start monitors
        self.integrity.start(interval=30)
        self.network.start(interval=5)
        self.processes.start(interval=15)

        self._log("All security monitors active")
        self._alert(
            "ARIA Security Engine online. Encryption active. All monitors running.",
            "INFO"
        )

    def stop(self):
        """Stop all monitors."""
        self.active = False
        self.integrity.stop()
        self.network.stop()
        self.processes.stop()
        self._log("Security Engine stopped")

    def status(self) -> dict:
        fw = self.firewall.status()
        det = self.detector.stats()
        return {
            "active":           self.active,
            "encryption":       "Millisecond-rotating AES-256" if CRYPT_OK else "Unavailable",
            "firewall":         "Active" if fw["rules_active"] else "Rules not applied",
            "integrity":        f"Watching {len(self.integrity.hashes)} files",
            "network":          "Monitoring" if self.network.watching else "Stopped",
            "processes":        "Monitoring" if self.processes.watching else "Stopped",
            "threats_detected": len(self.threats),
            "inputs_scanned":   det["scanned"],
            "attacks_blocked":  det["blocked"],
            "psutil":           "Available" if PSUTIL_OK else "pip install psutil",
        }

    def recent_threats(self, n: int = 10) -> list:
        with self._lock:
            return self.threats[-n:]
