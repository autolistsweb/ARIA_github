"""
ARIA Password Reset UI Integration
====================================
Adds password reset dialog to ARIA Desktop with email verification.

This module provides:
- Password reset dialog
- Email verification code input
- Password change interface
- Integration with aria_password_recovery.py

Usage in ARIA_Desktop class:
    from aria_password_recovery_ui import PasswordResetUI
    
    # In ARIADesktop.__init__:
    self.password_reset_ui = PasswordResetUI(
        parent=self,
        vault_dir=VAULT_DIR,
        auth_path=AUTH_PATH,
        user_email="your-email@gmail.com"
    )
    
    # To show reset dialog:
    self.password_reset_ui.show_forgot_password_dialog()
"""

import customtkinter as ctk
import tkinter as tk
from tkinter import messagebox, simpledialog
import threading
import os


class PasswordResetUI:
    """Password reset dialog with email verification."""
    
    def __init__(self, parent, vault_dir: str, auth_path: str, user_email: str = None):
        """
        Initialize password reset UI.
        
        Args:
            parent: Parent ARIA window
            vault_dir: Vault directory path
            auth_path: Path to auth.json
            user_email: User's email (can be updated)
        """
        self.parent = parent
        self.vault_dir = vault_dir
        self.auth_path = auth_path
        self.user_email = user_email or "unknown@example.com"
        
        # Import recovery system
        try:
            from aria_password_recovery import SecurePasswordManager
            self.password_mgr = SecurePasswordManager(
                auth_path, vault_dir, self.user_email
            )
        except ImportError:
            messagebox.showerror(
                "Error",
                "aria_password_recovery module not found.\n"
                "Copy aria_password_recovery.py to modules folder.",
                parent=parent
            )
            self.password_mgr = None
    
    def show_forgot_password_dialog(self):
        """Show forgot password dialog."""
        if not self.password_mgr:
            messagebox.showerror("Error", "Password recovery not available")
            return
        
        # Create custom dialog
        dialog = ctk.CTkToplevel(self.parent)
        dialog.title("🔐 Password Reset")
        dialog.geometry("450x300")
        dialog.resizable(False, False)
        
        # Center on parent
        dialog.transient(self.parent)
        dialog.grab_set()
        
        # Main frame
        main_frame = ctk.CTkFrame(dialog)
        main_frame.pack(fill="both", expand=True, padx=20, pady=20)
        
        # Title
        title_label = ctk.CTkLabel(
            main_frame,
            text="🔐 Reset ARIA Password",
            font=ctk.CTkFont(size=14, weight="bold")
        )
        title_label.pack(pady=(0, 10))
        
        # Instructions
        info_label = ctk.CTkLabel(
            main_frame,
            text=(
                "A verification code will be sent to your email.\n"
                "Check your email (spam folder if needed).\n"
                "Enter the 6-digit code to reset your password."
            ),
            font=ctk.CTkFont(size=11),
            justify="left"
        )
        info_label.pack(pady=10, fill="x")
        
        # Email display
        email_frame = ctk.CTkFrame(main_frame)
        email_frame.pack(fill="x", pady=10)
        
        ctk.CTkLabel(
            email_frame,
            text="Email:",
            font=ctk.CTkFont(size=10)
        ).pack(side="left")
        
        ctk.CTkLabel(
            email_frame,
            text=self.user_email,
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color="#00d5ff"
        ).pack(side="left", padx=5)
        
        # Status label
        status_label = ctk.CTkLabel(
            main_frame,
            text="",
            text_color="#00ff88",
            font=ctk.CTkFont(size=10)
        )
        status_label.pack(pady=5)
        
        # Send button
        def send_code():
            status_label.configure(text="Sending code...", text_color="#e8a44a")
            dialog.update()
            
            def _send():
                try:
                    success, msg = self.password_mgr.initiate_password_reset()
                    if success:
                        status_label.configure(text=msg, text_color="#00ff88")
                        dialog.after(500, lambda: show_code_entry())
                    else:
                        status_label.configure(text=msg, text_color="#ff6b6b")
                        messagebox.showerror("Error", msg, parent=dialog)
                except Exception as e:
                    status_label.configure(
                        text=f"Error: {str(e)[:40]}",
                        text_color="#ff6b6b"
                    )
                    messagebox.showerror("Error", str(e), parent=dialog)
            
            thread = threading.Thread(target=_send, daemon=True)
            thread.start()
        
        send_btn = ctk.CTkButton(
            main_frame,
            text="📧 Send Verification Code",
            command=send_code,
            fg_color="#00d5ff",
            text_color="#000000",
            hover_color="#00b8cc"
        )
        send_btn.pack(pady=10, fill="x")
        
        # Code entry section (hidden initially)
        code_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
        code_frame.pack(fill="x", pady=10)
        
        def show_code_entry():
            send_btn.configure(state="disabled")
            code_label = ctk.CTkLabel(
                code_frame,
                text="Enter 6-digit code:",
                font=ctk.CTkFont(size=11)
            )
            code_label.pack(anchor="w")
            
            code_entry = ctk.CTkEntry(
                code_frame,
                placeholder_text="000000",
                width=150
            )
            code_entry.pack(pady=5)
            code_entry.focus()
            
            def verify_and_reset():
                code = code_entry.get().strip()
                if len(code) != 6 or not code.isdigit():
                    messagebox.showwarning(
                        "Invalid Code",
                        "Please enter a 6-digit code",
                        parent=dialog
                    )
                    return
                
                status_label.configure(text="Verifying code...", text_color="#e8a44a")
                dialog.update()
                
                def _verify():
                    try:
                        verified, msg = self.password_mgr.verify_reset_code(code)
                        if verified:
                            status_label.configure(text=msg, text_color="#00ff88")
                            dialog.after(500, lambda: show_password_entry())
                        else:
                            status_label.configure(text=msg, text_color="#ff6b6b")
                    except Exception as e:
                        status_label.configure(
                            text=f"Error: {str(e)[:40]}",
                            text_color="#ff6b6b"
                        )
                
                thread = threading.Thread(target=_verify, daemon=True)
                thread.start()
            
            verify_btn = ctk.CTkButton(
                code_frame,
                text="✅ Verify Code",
                command=verify_and_reset,
                fg_color="#00ff88",
                text_color="#000000"
            )
            verify_btn.pack(pady=5, fill="x")
        
        def show_password_entry():
            # Clear code frame
            for widget in code_frame.winfo_children():
                widget.destroy()
            
            pwd_label = ctk.CTkLabel(
                code_frame,
                text="New Password:",
                font=ctk.CTkFont(size=11)
            )
            pwd_label.pack(anchor="w")
            
            pwd_entry = ctk.CTkEntry(
                code_frame,
                placeholder_text="Enter new password",
                show="•",
                width=250
            )
            pwd_entry.pack(pady=5)
            pwd_entry.focus()
            
            pwd_confirm_label = ctk.CTkLabel(
                code_frame,
                text="Confirm Password:",
                font=ctk.CTkFont(size=11)
            )
            pwd_confirm_label.pack(anchor="w", pady=(10, 0))
            
            pwd_confirm_entry = ctk.CTkEntry(
                code_frame,
                placeholder_text="Confirm new password",
                show="•",
                width=250
            )
            pwd_confirm_entry.pack(pady=5)
            
            def complete_reset():
                pwd = pwd_entry.get()
                confirm = pwd_confirm_entry.get()
                
                if len(pwd) < 8:
                    messagebox.showwarning(
                        "Weak Password",
                        "Password must be at least 8 characters",
                        parent=dialog
                    )
                    return
                
                if pwd != confirm:
                    messagebox.showwarning(
                        "Password Mismatch",
                        "Passwords do not match",
                        parent=dialog
                    )
                    return
                
                status_label.configure(text="Resetting password...", text_color="#e8a44a")
                dialog.update()
                
                def _reset():
                    try:
                        success, msg = self.password_mgr.complete_password_reset(pwd)
                        if success:
                            messagebox.showinfo(
                                "✅ Success",
                                msg + "\n\nPlease close and restart ARIA.",
                                parent=dialog
                            )
                            dialog.destroy()
                        else:
                            status_label.configure(text=msg, text_color="#ff6b6b")
                            messagebox.showerror("Error", msg, parent=dialog)
                    except Exception as e:
                        status_label.configure(
                            text=f"Error: {str(e)[:40]}",
                            text_color="#ff6b6b"
                        )
                        messagebox.showerror("Error", str(e), parent=dialog)
                
                thread = threading.Thread(target=_reset, daemon=True)
                thread.start()
            
            reset_btn = ctk.CTkButton(
                code_frame,
                text="🔄 Reset Password",
                command=complete_reset,
                fg_color="#00d5ff",
                text_color="#000000"
            )
            reset_btn.pack(pady=10, fill="x")
        
        # Close button
        close_btn = ctk.CTkButton(
            main_frame,
            text="Cancel",
            command=dialog.destroy,
            fg_color="#3a4a5a",
            hover_color="#4a5a6a"
        )
        close_btn.pack(pady=5, fill="x")
    
    def add_reset_button_to_login(self, login_frame):
        """
        Add "Forgot Password?" button to login dialog.
        
        Args:
            login_frame: The frame containing login fields
        """
        forgot_btn = ctk.CTkButton(
            login_frame,
            text="🔐 Forgot Password?",
            command=self.show_forgot_password_dialog,
            fg_color="transparent",
            text_color="#00d5ff",
            hover_color=("#1a3a4a", "#2a5a6a"),
            height=25
        )
        return forgot_btn
    
    def update_user_email(self, new_email: str):
        """Update the user's email address."""
        self.user_email = new_email
        if self.password_mgr:
            self.password_mgr.recovery.user_email = new_email
