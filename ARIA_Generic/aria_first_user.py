"""Asks who is using this copy of ARIA and stores it in aria_user.json next to this file.
Nothing secret is stored here: no passwords. ARIA asks for the master password the first time it opens,
and for a vault password the first time the vault is used. Runs only if aria_user.json does not exist.
Add --yes to skip the questions."""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "aria_user.json")

def main():
    if os.path.isfile(PATH):
        print("aria_user.json already exists - leaving it alone.")
        return 0
    cfg = {}
    if "--yes" not in sys.argv and sys.stdin is not None and sys.stdin.isatty():
        print("\nWhat should ARIA call you? (press Enter to skip)")
        name = input("Your first name: ").strip()
        if name:
            cfg["user_name"] = name
        print("\nOptional: an email address for password-reset codes (press Enter to skip).")
        mail = input("Recovery email: ").strip()
        if mail:
            cfg["vault_recipient"] = mail
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    print("Saved. ARIA will ask you to create your own passwords when you first open it.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
