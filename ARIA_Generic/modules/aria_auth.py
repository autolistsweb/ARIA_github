"""
ARIA Master Auth
================
Single master password for ARIA, created on first boot and required (together
with an explicit request) before any powerful action — writing, running, or
modifying code. Stored as a salted PBKDF2-HMAC-SHA256 hash, never plaintext.

    auth = MasterAuth(path)
    auth.is_set()            -> bool
    auth.setup(password)     -> bool   (first-boot / reset)
    auth.verify(password)    -> bool
    auth.change(old, new)    -> bool

Forgot-password recovery (email-based — see note below):
    auth.generate_reset_code()          -> str   (6-digit code, valid 5 min)
    auth.verify_reset_code(code)        -> (bool, str)
    auth.reset_with_code(code, new_pw)  -> (bool, str)   one-shot verify+reset

This module deliberately has NO email-sending code of its own (it only
depends on stdlib: os/json/hashlib/secrets) so it stays testable in
isolation. The caller (the GUI) is responsible for actually delivering
`generate_reset_code()`'s return value to the user's registered recovery
email — ARIA_Desktop_v7_GUI3COL.py already has a working, credentialed SMTP
sender in VaultManager.send_verification_code(); the master-password
"Forgot Password?" flow reuses that exact channel rather than duplicating
SMTP/credential-handling code here. (iCloud Keychain was considered but
has no API a third-party Windows/Python app can call to send or verify a
reset code — it's a local OS/browser autofill store, not a reachable
service — so email is the real recovery channel.)
"""

import os
import json
import hashlib
import secrets
import datetime

ITERATIONS = 200_000


class MasterAuth:
    def __init__(self, path):
        self.path = path
        self._cfg = self._load()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _hash(self, password, salt, iters):
        return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                   bytes.fromhex(salt), iters).hex()

    def is_set(self):
        return bool(self._cfg.get("hash") and self._cfg.get("salt"))

    def setup(self, password):
        if not password:
            return False
        salt = secrets.token_hex(16)
        self._cfg = {"salt": salt, "iters": ITERATIONS,
                     "hash": self._hash(password, salt, ITERATIONS)}
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self._cfg, f)
            try:
                os.chmod(self.path, 0o600)
            except Exception:
                pass
            return True
        except Exception:
            return False

    def verify(self, password):
        if not self.is_set() or not password:
            return False
        calc = self._hash(password, self._cfg["salt"], self._cfg.get("iters", ITERATIONS))
        return secrets.compare_digest(calc, self._cfg["hash"])

    def change(self, old, new):
        if not self.verify(old):
            return False
        return self.setup(new)

    # ── Forgot-password recovery (email-verified, no old password needed) ──
    def generate_reset_code(self):
        """Create a fresh 6-digit reset code, valid for 5 minutes. The
        caller is responsible for emailing this value to the user — see
        module docstring. Returns the code as a string."""
        code = f"{secrets.randbelow(900000) + 100000}"
        self._reset_code = code
        self._reset_expiry = datetime.datetime.now() + datetime.timedelta(minutes=5)
        return code

    def verify_reset_code(self, entered):
        """Check a code against the last generated one. Returns (ok, message).
        Does NOT consume the code — call reset_with_code() to actually use it,
        or verify_reset_code() again is safe (idempotent) up to expiry."""
        code = getattr(self, "_reset_code", None)
        expiry = getattr(self, "_reset_expiry", None)
        if not code:
            return False, "No reset code has been requested."
        if not expiry or datetime.datetime.now() > expiry:
            self._reset_code = None
            return False, "Code expired — request a new one."
        if not entered or entered.strip() != code:
            return False, "Incorrect code."
        return True, "Verified."

    def reset_with_code(self, entered, new_password):
        """One-shot: verify the emailed code, then set new_password if it
        checks out. Consumes the code either way (single use). Returns
        (ok, message)."""
        ok, msg = self.verify_reset_code(entered)
        self._reset_code = None   # single-use regardless of outcome
        if not ok:
            return False, msg
        if not new_password or len(new_password) < 8:
            return False, "New password must be at least 8 characters."
        if not self.setup(new_password):
            return False, "Could not write the new password to disk."
        return True, "Master password reset."
