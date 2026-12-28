"""
ARIA Password Recovery System
==============================
Secure password reset with email verification code.
Bypasses internet access control for security-critical operations.

Usage:
    recovery = PasswordRecovery(vault_dir, email_address)
    code_sent = recovery.send_reset_code()  # Sends to user email
    is_valid = recovery.verify_code(code_entered_by_user)
    success = recovery.reset_password(new_password)
"""

import os
_ARIA_ROOT = (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))).lower() == "modules" else os.path.dirname(os.path.abspath(__file__)))  # the ARIA folder, found from this file
import json
import secrets
import smtplib
import hashlib
import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Tuple, Optional


class PasswordRecovery:
    """Password reset with email verification."""
    
    def __init__(self, vault_dir: str, user_email: str, smtp_config: dict = None):
        """
        Initialize password recovery system.
        
        Args:
            vault_dir: Path to vault directory (e.g., the ARIA folder\vault)
            user_email: User's email for receiving reset code
            smtp_config: Optional SMTP config {host, port, email, password}
        """
        self.vault_dir = vault_dir
        self.user_email = user_email
        self.recovery_file = os.path.join(vault_dir, "recovery_tokens.json")
        self.config_file = os.path.join(vault_dir, "smtp_config.json")
        
        # Default SMTP config (Gmail - user should update)
        self.smtp_config = smtp_config or {
            "host": "smtp.gmail.com",
            "port": 587,
            "email": "your-email@gmail.com",  # User updates this
            "password": "your-app-password"   # User's Gmail app password
        }
        
        os.makedirs(vault_dir, exist_ok=True)
        
        # Load or save SMTP config
        self._load_or_create_smtp_config()
    
    def _load_or_create_smtp_config(self):
        """Load SMTP config from file or create default."""
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, "r", encoding="utf-8") as f:
                    self.smtp_config = json.load(f)
            except Exception:
                pass
        else:
            self._save_smtp_config()
    
    def _save_smtp_config(self):
        """Save SMTP config to file."""
        try:
            os.chmod(self.config_file, 0o600) if os.path.exists(self.config_file) else None
            with open(self.config_file, "w", encoding="utf-8") as f:
                json.dump(self.smtp_config, f, indent=2)
            try:
                os.chmod(self.config_file, 0o600)
            except Exception:
                pass
        except Exception as e:
            print(f"[ARIA] Warning: Could not save SMTP config: {e}")
    
    def is_configured(self) -> bool:
        """Check if SMTP is properly configured."""
        return (
            self.smtp_config.get("email") != "your-email@gmail.com" and
            self.smtp_config.get("password") != "your-app-password"
        )
    
    def configure_smtp(self, email: str, password: str, host: str = "smtp.gmail.com", port: int = 587) -> bool:
        """
        Configure SMTP for email sending.
        
        Args:
            email: Your email address (e.g., your@gmail.com)
            password: App password (NOT your Gmail password - use app password)
            host: SMTP host (default: smtp.gmail.com for Gmail)
            port: SMTP port (default: 587)
        
        Returns:
            True if configuration successful, False otherwise
        """
        self.smtp_config = {
            "host": host,
            "port": port,
            "email": email,
            "password": password
        }
        self._save_smtp_config()
        
        # Test connection
        return self._test_smtp_connection()
    
    def _test_smtp_connection(self) -> bool:
        """Test SMTP connection without sending email."""
        try:
            server = smtplib.SMTP(
                self.smtp_config["host"],
                self.smtp_config["port"],
                timeout=5
            )
            server.starttls()
            server.login(
                self.smtp_config["email"],
                self.smtp_config["password"]
            )
            server.quit()
            return True
        except Exception as e:
            print(f"[ARIA] SMTP connection failed: {e}")
            return False
    
    def send_reset_code(self) -> Tuple[bool, str]:
        """
        Generate and send password reset code via email.
        
        Returns:
            (success: bool, message: str)
        """
        if not self.is_configured():
            return False, (
                "SMTP not configured. Please set up email:\n"
                "recovery.configure_smtp(your_email, app_password)"
            )
        
        # Generate 6-digit code
        code = str(secrets.randbelow(999999)).zfill(6)
        code_hash = hashlib.sha256(code.encode()).hexdigest()
        
        # Save token with expiry (15 minutes)
        token_data = {
            "code_hash": code_hash,
            "created_at": datetime.datetime.now().isoformat(),
            "expires_at": (datetime.datetime.now() + datetime.timedelta(minutes=15)).isoformat(),
            "email": self.user_email,
            "attempts": 0
        }
        
        try:
            tokens = self._load_tokens()
            tokens["current"] = token_data
            self._save_tokens(tokens)
        except Exception as e:
            return False, f"Could not save recovery token: {e}"
        
        # Send email
        try:
            self._send_email(code)
            return True, f"✅ Verification code sent to {self.user_email}"
        except Exception as e:
            return False, f"❌ Could not send email: {e}"
    
    def _send_email(self, code: str):
        """Send verification code email (bypass internet control)."""
        msg = MIMEMultipart()
        msg["From"] = self.smtp_config["email"]
        msg["To"] = self.user_email
        msg["Subject"] = "🔐 ARIA Password Reset Code"
        
        body = f"""
ARIA Password Reset

Your verification code is:

    {code}

This code expires in 15 minutes.

If you didn't request a password reset, ignore this email.

Do not share this code with anyone.

---
ARIA Security System
        """.strip()
        
        msg.attach(MIMEText(body, "plain"))
        
        # DIRECT EMAIL SEND - BYPASS INTERNET CONTROL
        server = smtplib.SMTP(
            self.smtp_config["host"],
            self.smtp_config["port"]
        )
        server.starttls()
        server.login(
            self.smtp_config["email"],
            self.smtp_config["password"]
        )
        server.send_message(msg)
        server.quit()
    
    def verify_code(self, entered_code: str) -> Tuple[bool, str]:
        """
        Verify the code entered by user.
        
        Args:
            entered_code: 6-digit code from email
        
        Returns:
            (valid: bool, message: str)
        """
        try:
            tokens = self._load_tokens()
            current = tokens.get("current", {})
            
            if not current:
                return False, "No recovery request in progress"
            
            # Check expiry
            expires_at = datetime.datetime.fromisoformat(current["expires_at"])
            if datetime.datetime.now() > expires_at:
                return False, "⏰ Code expired. Request a new one."
            
            # Check attempts (max 5)
            if current.get("attempts", 0) >= 5:
                return False, "❌ Too many attempts. Request a new code."
            
            # Verify code
            entered_hash = hashlib.sha256(entered_code.encode()).hexdigest()
            if entered_hash != current["code_hash"]:
                current["attempts"] = current.get("attempts", 0) + 1
                tokens["current"] = current
                self._save_tokens(tokens)
                return False, f"❌ Invalid code. ({5 - current['attempts']} attempts left)"
            
            # Mark as verified
            current["verified_at"] = datetime.datetime.now().isoformat()
            tokens["current"] = current
            self._save_tokens(tokens)
            
            return True, "✅ Code verified successfully!"
        
        except Exception as e:
            return False, f"Error verifying code: {e}"
    
    def reset_password(self, new_password: str) -> Tuple[bool, str]:
        """
        Reset password after code verification.
        
        Args:
            new_password: New password to set
        
        Returns:
            (success: bool, message: str)
        """
        try:
            tokens = self._load_tokens()
            current = tokens.get("current", {})
            
            if not current.get("verified_at"):
                return False, "Code not verified. Please verify the code first."
            
            # Clear recovery data
            tokens["current"] = None
            tokens["previous"] = current
            self._save_tokens(tokens)
            
            return True, "✅ Password reset verified. Use new password to log in."
        
        except Exception as e:
            return False, f"Error resetting password: {e}"
    
    def _load_tokens(self) -> dict:
        """Load recovery tokens from file."""
        if os.path.exists(self.recovery_file):
            try:
                with open(self.recovery_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"current": None, "previous": None}
    
    def _save_tokens(self, tokens: dict):
        """Save recovery tokens to file (secure)."""
        try:
            with open(self.recovery_file, "w", encoding="utf-8") as f:
                json.dump(tokens, f, indent=2)
            try:
                os.chmod(self.recovery_file, 0o600)
            except Exception:
                pass
        except Exception as e:
            raise Exception(f"Could not save recovery tokens: {e}")
    
    def get_status(self) -> dict:
        """Get current recovery status."""
        try:
            tokens = self._load_tokens()
            current = tokens.get("current", {})
            
            if not current:
                return {"status": "idle", "message": "No recovery in progress"}
            
            expires_at = datetime.datetime.fromisoformat(current["expires_at"])
            time_left = expires_at - datetime.datetime.now()
            
            verified = "verified_at" in current
            attempts = current.get("attempts", 0)
            
            return {
                "status": "pending",
                "verified": verified,
                "email": current.get("email"),
                "attempts": attempts,
                "time_left_seconds": max(0, int(time_left.total_seconds())),
                "message": f"Code sent to {current['email']}"
            }
        except Exception as e:
            return {"status": "error", "message": str(e)}


# ============================================================================
# INTEGRATION WITH ARIA AUTH SYSTEM
# ============================================================================

class SecurePasswordManager:
    """
    Combines MasterAuth with password recovery.
    Use this for complete password management.
    """
    
    def __init__(self, auth_path: str, vault_dir: str, user_email: str):
        """
        Initialize secure password manager.
        
        Args:
            auth_path: Path to auth.json (e.g., the ARIA folder\vault\auth.json)
            vault_dir: Path to vault directory
            user_email: User's email for recovery
        """
        from aria_auth import MasterAuth
        
        self.auth = MasterAuth(auth_path)
        self.recovery = PasswordRecovery(vault_dir, user_email)
    
    def setup_initial_password(self, password: str) -> bool:
        """Set up initial password on first boot."""
        return self.auth.setup(password)
    
    def verify_password(self, password: str) -> bool:
        """Verify current password."""
        return self.auth.verify(password)
    
    def change_password(self, old_password: str, new_password: str) -> bool:
        """Change password (requires old password)."""
        return self.auth.change(old_password, new_password)
    
    def initiate_password_reset(self) -> Tuple[bool, str]:
        """Start password reset process (sends email)."""
        return self.recovery.send_reset_code()
    
    def verify_reset_code(self, code: str) -> Tuple[bool, str]:
        """Verify password reset code."""
        return self.recovery.verify_code(code)
    
    def complete_password_reset(self, new_password: str) -> Tuple[bool, str]:
        """Complete password reset and update auth."""
        success, msg = self.recovery.reset_password(new_password)
        
        if success:
            # Update actual password
            auth_success = self.auth.setup(new_password)
            if auth_success:
                return True, "✅ Password reset successful!"
            else:
                return False, "Failed to update password"
        
        return success, msg


# ============================================================================
# CLI/TESTING
# ============================================================================

if __name__ == "__main__":
    print("ARIA Password Recovery System")
    print("=" * 70)
    
    # Example usage
    vault_dir = os.path.join(_ARIA_ROOT, 'vault')
    user_email = "your-email@gmail.com"
    
    recovery = PasswordRecovery(vault_dir, user_email)
    
    print("\n1. Configure SMTP (Gmail example)")
    print("   - Go to: https://myaccount.google.com/apppasswords")
    print("   - Create app password for 'Mail' on 'Windows'")
    print("   - Use that password below (NOT your Gmail password)")
    
    # Configure with your email
    # recovery.configure_smtp("your-email@gmail.com", "your-app-password")
    
    print(f"\n2. Current status: {recovery.get_status()}")
    
    print("\n3. To reset password:")
    print("   success, msg = recovery.send_reset_code()")
    print("   print(msg)  # Check your email")
    print("   verified, msg2 = recovery.verify_code('123456')  # Enter code")
    print("   if verified: reset_success, msg3 = recovery.reset_password('new_password')")
    
    print("\n✅ Password recovery system ready for integration")
