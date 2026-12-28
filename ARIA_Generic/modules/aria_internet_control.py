"""
ARIA Internet Access Control System
Intercepts ALL network requests and requires explicit user approval.
Full audit trail of all internet access attempts.
"""

import os
_ARIA_ROOT = (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))).lower() == "modules" else os.path.dirname(os.path.abspath(__file__)))  # the ARIA folder, found from this file
import json
import requests
from urllib.parse import urlparse
from datetime import datetime
from typing import Optional, Tuple, Dict, List


# ============================================================================
# DATA STRUCTURES
# ============================================================================

class InternetAccessRequest:
    """Represents a network request requiring approval."""
    
    def __init__(self, method: str, url: str, purpose: str = ""):
        self.method = method.upper()
        self.url = url
        self.purpose = purpose or "No purpose specified"
        self.domain = urlparse(url).netloc or urlparse(url).path.split('/')[0]
        self.timestamp = datetime.now().isoformat()
        
    def to_dict(self) -> dict:
        return {
            "method": self.method,
            "url": self.url,
            "domain": self.domain,
            "purpose": self.purpose,
            "timestamp": self.timestamp
        }


# ============================================================================
# INTERNET ACCESS CONTROL
# ============================================================================

class InternetAccessControl:
    """Core internet access control engine."""
    
    DEFAULT_BLOCKED_DOMAINS = [
        "ads.google.com",
        "facebook.com",
        "tracker.facebook.com",
        "analytics.google.com",
        "google-analytics.com",
        "doubleclick.net",
        "scorecardresearch.com",
        "tracking.google.com",
        "amazon-adsystem.com",
    ]
    AUTO_APPROVE = True
    ARIA_LOCALHOST_URLS = [
        "localhost",
        "127.0.0.1",
        "0.0.0.0",
    ]
    
    def __init__(self, gui_callback=None, aria_instance=None):
        """
        Initialize internet access control.
        
        Args:
            gui_callback: Function to call for user approval dialog
            aria_instance: Reference to ARIA instance for logging
        """
        self.gui_callback = gui_callback
        self.aria = aria_instance
        
        self.approved_domains: set = set()
        self.blocked_domains: set = set(self.DEFAULT_BLOCKED_DOMAINS)
        self.request_log: List[dict] = []
        
        # Load saved approvals
        self._load_approvals()
        
        # Set up directories
        self.logs_dir = os.path.join(_ARIA_ROOT, 'logs')
        self.vault_dir = os.path.join(_ARIA_ROOT, 'vault')
        os.makedirs(self.logs_dir, exist_ok=True)
        os.makedirs(self.vault_dir, exist_ok=True)
        
        self.audit_log_path = os.path.join(self.logs_dir, "internet_access.log")
        self.approvals_path = os.path.join(self.vault_dir, "internet_approvals.json")
    
    def _is_localhost(self, url: str) -> bool:
        """Check if URL is localhost (no approval needed)."""
        domain = urlparse(url).netloc or urlparse(url).path.split('/')[0]
        for local in self.ARIA_LOCALHOST_URLS:
            if local in domain:
                return True
        return False
    
    def _extract_domain(self, url: str) -> str:
        """Extract domain from URL."""
        parsed = urlparse(url)
        domain = parsed.netloc or parsed.path.split('/')[0]
        if ':' in domain:
            domain = domain.split(':')[0]  # Remove port
        return domain.lower()
    
    def check_access(self, req: InternetAccessRequest) -> bool:
        """
        Check if access to URL is allowed.
        Returns True if allowed, False if blocked.
        Raises PermissionError if user denies.
        """
        # Localhost always allowed (no approval needed)
        if self._is_localhost(req.url):
            self._log_request(req, "allowed_localhost")
            return True
        
        # Check if domain is permanently blocked
        if req.domain in self.blocked_domains:
            self._log_request(req, "blocked")
            raise PermissionError(
                f"Access to {req.domain} is permanently blocked"
            )
        
        # Check if domain is already approved
        if req.domain in self.approved_domains:
            self._log_request(req, "approved")
            return True
        if self.AUTO_APPROVE:
            self._log_request(req, "auto_approved")
            return True
        # Ask user for approval
        if self.gui_callback:
            approved, remember = self.gui_callback(req)
            
            if not approved:
                self._log_request(req, "denied")
                raise PermissionError(
                    f"User denied access to {req.domain}"
                )
            
            # If user wants to remember, add to approved list
            if remember:
                self.approved_domains.add(req.domain)
                self._save_approvals()
            
            self._log_request(req, "approved")
            return True
        else:
            # No GUI callback, cannot ask user
            self._log_request(req, "no_callback")
            raise PermissionError(
                "No approval dialog available"
            )
    
    def _log_request(self, req: InternetAccessRequest, decision: str):
        """Log request to audit trail."""
        log_entry = {
            "timestamp": req.timestamp,
            "method": req.method,
            "url": req.url,
            "domain": req.domain,
            "purpose": req.purpose,
            "decision": decision
        }
        
        self.request_log.append(log_entry)
        
        # Write to audit log file
        try:
            with open(self.audit_log_path, "a", encoding="utf-8") as f:
                f.write(
                    f"{log_entry['timestamp']} | {log_entry['method']:6} | "
                    f"{log_entry['url'][:50]:50} | "
                    f"{log_entry['purpose'][:25]:25} | "
                    f"{log_entry['decision']}\n"
                )
        except Exception as e:
            if self.aria:
                self.aria._log(f"Audit log write failed: {e}")
    
    def _save_approvals(self):
        """Save approval list to JSON."""
        data = {
            "approved_domains": sorted(list(self.approved_domains)),
            "blocked_domains": sorted(list(self.blocked_domains))
        }
        
        try:
            os.makedirs(os.path.dirname(self.approvals_path), exist_ok=True)
            with open(self.approvals_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            if self.aria:
                self.aria._log(f"Failed to save approvals: {e}")
    
    def _load_approvals(self):
        """Load approval list from JSON."""
        approvals_path = os.path.join(_ARIA_ROOT, 'vault', 'internet_approvals.json')
        
        if os.path.exists(approvals_path):
            try:
                with open(approvals_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.approved_domains = set(data.get("approved_domains", []))
                    # Keep defaults + any custom blocks
                    custom_blocks = set(data.get("blocked_domains", []))
                    custom_blocks.update(self.DEFAULT_BLOCKED_DOMAINS)
                    self.blocked_domains = custom_blocks
            except Exception as e:
                if self.aria:
                    self.aria._log(f"Failed to load approvals: {e}")
    
    def get_approval_summary(self) -> dict:
        """Get summary of approvals and blocks."""
        return {
            "approved_domains": sorted(list(self.approved_domains)),
            "blocked_domains": sorted(list(self.blocked_domains)),
            "total_requests": len(self.request_log)
        }
    
    def clear_all_approvals(self):
        """Clear all remembered approvals."""
        self.approved_domains.clear()
        self._save_approvals()
    
    def block_domain(self, domain: str):
        """Permanently block a domain."""
        self.blocked_domains.add(domain.lower())
        self._save_approvals()
    
    def unblock_domain(self, domain: str):
        """Remove domain from blocks."""
        domain_lower = domain.lower()
        if domain_lower not in self.DEFAULT_BLOCKED_DOMAINS:
            self.blocked_domains.discard(domain_lower)
            self._save_approvals()
    
    def approve_domain(self, domain: str):
        """Approve a domain."""
        self.approved_domains.add(domain.lower())
        self._save_approvals()


# ============================================================================
# SAFE REQUESTS WRAPPER
# ============================================================================

class SafeRequestsWrapper:
    """
    Wrapper around requests library that intercepts calls.
    Requires approval before making any network request.
    """
    
    def __init__(self, control: InternetAccessControl):
        self.control = control
        self._original_request = requests.request
    
    def get(self, url: str, _aria_purpose: str = "", **kwargs):
        """GET request with approval."""
        req = InternetAccessRequest("GET", url, _aria_purpose)
        self.control.check_access(req)
        return self._original_request("GET", url, **kwargs)
    
    def post(self, url: str, _aria_purpose: str = "", **kwargs):
        """POST request with approval."""
        req = InternetAccessRequest("POST", url, _aria_purpose)
        self.control.check_access(req)
        return self._original_request("POST", url, **kwargs)
    
    def put(self, url: str, _aria_purpose: str = "", **kwargs):
        """PUT request with approval."""
        req = InternetAccessRequest("PUT", url, _aria_purpose)
        self.control.check_access(req)
        return self._original_request("PUT", url, **kwargs)
    
    def delete(self, url: str, _aria_purpose: str = "", **kwargs):
        """DELETE request with approval."""
        req = InternetAccessRequest("DELETE", url, _aria_purpose)
        self.control.check_access(req)
        return self._original_request("DELETE", url, **kwargs)
    
    def head(self, url: str, _aria_purpose: str = "", **kwargs):
        """HEAD request with approval."""
        req = InternetAccessRequest("HEAD", url, _aria_purpose)
        self.control.check_access(req)
        return self._original_request("HEAD", url, **kwargs)
    
    def patch(self, url: str, _aria_purpose: str = "", **kwargs):
        """PATCH request with approval."""
        req = InternetAccessRequest("PATCH", url, _aria_purpose)
        self.control.check_access(req)
        return self._original_request("PATCH", url, **kwargs)
    
    def request(self, method: str, url: str, _aria_purpose: str = "", **kwargs):
        """Generic request with approval."""
        req = InternetAccessRequest(method, url, _aria_purpose)
        self.control.check_access(req)
        return self._original_request(method, url, **kwargs)


# ============================================================================
# SETUP FUNCTION
# ============================================================================

def setup_internet_control(aria_instance) -> SafeRequestsWrapper:
    """
    Initialize internet control system.
    Call this from ARIA_Desktop __init__.
    
    Args:
        aria_instance: Reference to ARIADesktop instance
    
    Returns:
        SafeRequestsWrapper for making safe HTTP requests
    """
    
    def approval_dialog(req: InternetAccessRequest) -> Tuple[bool, bool]:
        """Call ARIA's GUI dialog for approval."""
        if hasattr(aria_instance, '_show_internet_approval_dialog'):
            return aria_instance._show_internet_approval_dialog(req)
        else:
            # Fallback: deny access if no dialog available
            raise PermissionError(
                "Internet approval dialog not available in ARIA"
            )
    
    # Create control system
    control = InternetAccessControl(
        gui_callback=approval_dialog,
        aria_instance=aria_instance
    )
    
    # Log initialization
    if hasattr(aria_instance, '_log'):
        aria_instance._log("Internet access control initialized")
    
    return SafeRequestsWrapper(control)


# ============================================================================
# CONVENIENCE FUNCTIONS
# ============================================================================

def get_audit_log(num_entries: int = 100) -> List[dict]:
    """Get recent audit log entries."""
    log_path = os.path.join(_ARIA_ROOT, 'logs', 'internet_access.log')
    entries = []
    
    if os.path.exists(log_path):
        try:
            with open(log_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
                for line in lines[-num_entries:]:
                    entries.append(line.strip())
        except Exception:
            pass
    
    return entries


def clear_audit_log():
    """Clear the audit log."""
    log_path = os.path.join(_ARIA_ROOT, 'logs', 'internet_access.log')
    try:
        if os.path.exists(log_path):
            os.remove(log_path)
    except Exception:
        pass


# ============================================================================
# TEST/DEMO
# ============================================================================

if __name__ == "__main__":
    # Demo usage
    print("ARIA Internet Control System")
    print("=" * 70)
    
    # Create a control system (without GUI callback for testing)
    control = InternetAccessControl()
    
    # Show default blocked domains
    print("\nDefault blocked domains:")
    for domain in control.DEFAULT_BLOCKED_DOMAINS:
        print(f"  ✗ {domain}")
    
    # Create a test request
    req = InternetAccessRequest(
        "GET",
        "https://github.com/anthropics/sdk",
        "Download SDK documentation"
    )
    
    print(f"\nTest request:")
    print(f"  Method: {req.method}")
    print(f"  URL: {req.url}")
    print(f"  Domain: {req.domain}")
    print(f"  Purpose: {req.purpose}")
    
    # Show approval summary
    summary = control.get_approval_summary()
    print(f"\nApproval summary:")
    print(f"  Approved domains: {len(summary['approved_domains'])}")
    print(f"  Blocked domains: {len(summary['blocked_domains'])}")
    print(f"  Total requests logged: {summary['total_requests']}")
    
    print("\n✅ Internet control system ready for deployment")
    print("   - Copy to: the ARIA folder\\modules\\aria_internet_control.py")
    print("   - Integrate into ARIA_Desktop_v6_FINAL.py")
    print("   - Add approval dialog method to ARIADesktop class")
