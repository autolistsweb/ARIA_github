# ARIA Autonomy Core - phase 1

Files: `modules/aria_autonomy.py` (new), `test_autonomy.py` (run it first).

## Install (2 minutes, by you)
1. Copy `aria_autonomy.py` into `D:\ARIA\modules\`.
2. Copy `test_autonomy.py` anywhere and run: `python test_autonomy.py` (use Python 3.11).
   It builds a scratch ARIA folder + scratch "live" venv, so it touches nothing real.
   Expect `ALL TESTS PASSED` (needs internet for the PyPI step).
3. Wire in (3 lines, in `ARIA_Desktop_v7_GUI3COL.py`, near where SelfExpansionEngine is created):

    from aria_autonomy import Autonomy
    self.autonomy = Autonomy(os.path.dirname(os.path.abspath(__file__)))   # root = D:\ARIA

   Then replace the existing `_install_library(pkg)` body with:
    r = self.autonomy.install_package(pkg)  ->  show r.message (and r.details["output"] on failure)
   and have `SelfExpansionEngine.expand()` call `self.autonomy.write_capability(name, code, tests)`.
   If `r.status == "needs_approval"`, show `r.details["review"]` to the user and re-call with `approve=True` on yes.

## What it guarantees
- Packages: PyPI only; tested in a throwaway venv (install + import + optional smoke code);
  the identical pinned version then goes live; any failure rolls back.
- Self-written modules: AST checks -> sandbox import -> sandbox tests -> atomic swap -> post-check;
  previous version backed up and restored on failure.
- Hard-blocked: eval, exec, os.system, os.popen, shell=True, __import__.
  Needs your approval: file deletion, ctypes, winreg, socket, pickle.
- Skills/connectors: validated, stored in `logs\aria_registry.db`; connectors hold an env-var NAME, never a secret.
- Everything is audited (`Autonomy.reg.audit()`) and undoable (`Autonomy.rollback(kind, name)`).
- Downloaded .exe/.msi are never auto-run (that is the "VPN" failure mode).

## Known limits (honest)
- Tested on Linux here, not yet on your Windows box - run test_autonomy.py there first.
- The sandbox is a separate venv + clean environment + timeout. It is not a VM: a malicious
  package could still reach the network or your files during its own test. Hence PyPI-only and
  the hard-block list. Windows Sandbox/Hyper-V isolation is a later phase.
- Not built yet: setup.exe packaging, auto-growing sandbox, GUI/browser dual mode, high contrast,
  auto-scaling, plugin loader for the registry.
