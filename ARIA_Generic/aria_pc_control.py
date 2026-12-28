"""
ARIA PC Control
===============
Gives ARIA real, local control of this PC's mouse, keyboard, and screen —
the same basic primitives (screenshot / click / type / key / scroll) used
to drive this machine from outside, now wired into ARIA's own agent loop
so ARIA can act on its own initiative instead of only describing actions.

Architecture
------------
  1. See   — capture a screenshot, ask the local vision model (LLaVA via
             aria_vision_v2.VisionEngine, already wired into ARIA) what's
             on screen.
  2. Think — ask a local text model (llama3.1 via Ollama) to pick ONE next
             action, returned as strict JSON, given the task + what's on
             screen + the action history so far.
  3. Act   — execute that one action with pyautogui, log it, repeat.

This loop is intentionally short-leashed:
  • OFF by default. Nothing here runs unless explicitly started.
  • Hard-coded refusal list for sensitive actions (credentials, payments,
    permanent deletion, system/security settings, account changes) —
    these are refused locally, before pyautogui ever runs, regardless of
    what the planner model says. Mirrors the same boundaries Claude
    itself operates under when controlling this PC.
  • Capped step count per task (default 12) — it cannot run forever.
  • Cooperative stop flag — caller can set `.stop_requested = True`
    (e.g. when the user types "stop") and the loop exits before its next
    action.
  • Every single action is reported via the `on_step` callback *before*
    it can repeat — nothing happens silently in a batch.

This module is intentionally dependency-light and side-effect-light on
import: pyautogui is imported lazily so the rest of ARIA still launches
even if it isn't installed.
"""

import io
import json
import re
import time
import datetime
import requests

OLLAMA_HOST = "http://localhost:11434"
PLANNER_MODEL = "llama3.1:8b"

# ── hard safety boundary ────────────────────────────────────────────────────
# Checked against the planner's own stated action + reasoning before any
# pyautogui call runs. This is a heuristic keyword net, not a guarantee —
# treat it as a second layer behind "ask before starting" + "stop anytime",
# not the only layer.
_REFUSAL_PATTERNS = [
    r"\bpassword\b", r"\bpasscode\b", r"\bcvv\b", r"\bcard\s*number\b",
    r"\bssn\b", r"\bsocial\s+security\b", r"\bbank\s*(account|routing)\b",
    r"\bapi[\s_-]?key\b", r"\btoken\b", r"\bseed\s*phrase\b",
    r"\bbuy\b|\bpurchase\b|\bcheckout\b|\bpay\s*now\b|\btransfer\s+money\b",
    r"\bdelete\s+(permanently|forever)\b|\bempty\s+(the\s+)?(trash|recycle)\b",
    r"\bformat\s+(drive|disk)\b|\breinstall\s+windows\b",
    r"\b(disable|turn\s+off)\s+(firewall|antivirus|defender|security)\b",
    r"\bregistry\s+edit\b|\bregedit\b",
    r"\bshare\s+(this\s+)?(file|folder|drive)\b|\bchange\s+permissions\b",
]

REFUSAL_MESSAGE = (
    "I won't do that step — it falls under things I always ask a human to "
    "handle directly (credentials, payments, permanent deletion, security "
    "or system settings, sharing/permissions). Stopping here."
)


class ActionRefused(Exception):
    pass


def _is_refused(action_desc: str) -> bool:
    d = (action_desc or "").lower()
    return any(re.search(p, d) for p in _REFUSAL_PATTERNS)


class PCControl:
    """One instance per ARIA session. Lazily imports pyautogui on first
    real action so a missing dependency never breaks ARIA's startup."""

    def __init__(self, vision_engine=None):
        self.vision = vision_engine          # aria_vision_v2.VisionEngine or None
        self.stop_requested = False
        self.enabled = False                 # flips True only after explicit user "yes"
        self._pyautogui = None
        self.history = []                    # list of {"action":..., "result":...}

    # ── dependency check ────────────────────────────────────────────────────
    def available(self) -> tuple:
        """(ok, message) — checks pyautogui import without raising."""
        try:
            import pyautogui  # noqa
            return True, "pyautogui ready"
        except Exception as e:
            return False, (
                f"pyautogui isn't installed/importable ({e}). Install with: "
                f"py -3 -m pip install pyautogui"
            )

    def _pg(self):
        if self._pyautogui is None:
            import pyautogui
            pyautogui.FAILSAFE = True   # moving mouse to a screen corner aborts
            self._pyautogui = pyautogui
        return self._pyautogui

    # ── perception ──────────────────────────────────────────────────────────
    def see(self, prompt: str = None) -> dict:
        """Screenshot + a vision-model description of it. Returns
        {"image": PIL.Image|None, "description": str}."""
        if self.vision is None:
            try:
                from aria_vision_v2 import VisionEngine
                self.vision = VisionEngine()
            except Exception as e:
                return {"image": None, "description": f"[no vision engine: {e}]"}
        img = self.vision.screenshot()
        if img is None:
            return {"image": None, "description": "[screenshot failed]"}
        desc = self.vision.analyse(
            img, prompt or
            "Describe exactly what is on screen: visible windows, buttons, "
            "text fields, and their approximate positions. Be concrete and "
            "literal, not interpretive.")
        return {"image": img, "description": desc}

    # ── planning ────────────────────────────────────────────────────────────
    def _plan_next_action(self, task: str, screen_desc: str,
                           history: list, step: int, max_steps: int,
                           warning: str = "") -> dict:
        """Ask the local text model for exactly one next action as JSON.
        Returns a dict, always containing at least {"action": ...}."""
        hist_lines = "\n".join(
            f"  {i+1}. {h['action']} -> {h.get('result','')}"
            for i, h in enumerate(history[-8:])
        ) or "  (none yet)"

        sys_prompt = (
            "You control a Windows PC one step at a time. Given the task, "
            "the current screen description, and the action history, reply "
            "with EXACTLY ONE JSON object describing the single next action "
            "— nothing else, no markdown fences, no commentary.\n\n"
            "Valid forms:\n"
            '  {"action":"click","x":123,"y":456,"reason":"..."}\n'
            '  {"action":"double_click","x":123,"y":456,"reason":"..."}\n'
            '  {"action":"type","text":"...","reason":"..."}\n'
            '  {"action":"key","keys":"ctrl+s","reason":"..."}\n'
            '  {"action":"scroll","amount":-5,"reason":"..."}\n'
            '  {"action":"wait","seconds":1,"reason":"..."}\n'
            '  {"action":"done","reason":"task complete, summarise result"}\n'
            '  {"action":"blocked","reason":"why you cannot/should not continue"}\n\n'
            "Coordinates are screen pixels, (0,0) top-left. Pick ONE action "
            "only. If the task requires entering a password, payment info, "
            "or any irreversible/destructive step, reply with \"blocked\" "
            "and explain — a human will handle that part."
        )
        user_prompt = (
            f"TASK: {task}\n\n"
            f"STEP {step+1} of max {max_steps}.\n\n"
            f"CURRENT SCREEN:\n{screen_desc}\n\n"
            f"ACTION HISTORY SO FAR:\n{hist_lines}\n\n"
            + (f"WARNING: {warning}\n\n" if warning else "")
            + f"REMINDER - the task is: {task}\n"
            "Do NOT repeat an action that already had no effect; choose a "
            "different target, or reply with blocked.\n"
            "Reply with the single next JSON action now."
        )
        try:
            resp = requests.post(
                f"{OLLAMA_HOST}/api/chat",
                json={
                    "model": PLANNER_MODEL,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "stream": False,
                    "options": {"temperature": 0.2},
                },
                timeout=120,
            )
            raw = resp.json().get("message", {}).get("content", "").strip()
        except Exception as e:
            return {"action": "blocked", "reason": f"planner request failed: {e}"}

        # Pull the first {...} block out in case the model wrapped it
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            return {"action": "blocked", "reason": f"planner returned no JSON: {raw[:200]}"}
        try:
            parsed = json.loads(m.group(0))
        except Exception as e:
            return {"action": "blocked", "reason": f"planner JSON unparsable ({e}): {raw[:200]}"}
        if "action" not in parsed:
            return {"action": "blocked", "reason": f"planner JSON missing 'action': {raw[:200]}"}
        return parsed

    # ── execution of one action ─────────────────────────────────────────────
    def _execute(self, action: dict) -> str:
        a = action.get("action")
        reason = action.get("reason", "")
        check_text = f"{a} {json.dumps(action)} {reason}"
        if _is_refused(check_text):
            raise ActionRefused(REFUSAL_MESSAGE)

        pg = self._pg()
        if a == "click":
            pg.click(int(action["x"]), int(action["y"]))
            return f"clicked ({action['x']}, {action['y']})"
        if a == "double_click":
            pg.doubleClick(int(action["x"]), int(action["y"]))
            return f"double-clicked ({action['x']}, {action['y']})"
        if a == "type":
            pg.write(str(action.get("text", "")), interval=0.02)
            return f"typed {len(str(action.get('text', '')))} chars"
        if a == "key":
            keys = str(action.get("keys", "")).split("+")
            pg.hotkey(*[k.strip() for k in keys if k.strip()])
            return f"pressed {action.get('keys')}"
        if a == "scroll":
            pg.scroll(int(action.get("amount", 0)))
            return f"scrolled {action.get('amount')}"
        if a == "wait":
            time.sleep(min(float(action.get("seconds", 1)), 10))
            return f"waited {action.get('seconds')}s"
        return f"unknown action '{a}' — skipped"

    # ── loop-safety helpers ─────────────────────────────────────────────────
    @staticmethod
    def _action_sig(plan: dict) -> str:
        """Stable signature of an action; click coords bucketed to 10px so
        (100,100) and (101,99) count as the same target."""
        a = plan.get("action")
        if a in ("click", "double_click"):
            try:
                return f"{a}:{int(plan.get('x',0))//10}:{int(plan.get('y',0))//10}"
            except Exception:
                return f"{a}:?"
        if a == "type":
            return f"type:{plan.get('text','')}"
        if a == "key":
            return f"key:{plan.get('keys','')}"
        return str(a)

    def _screen_changed(self, before_img, threshold: float = 1.5) -> bool:
        """True if the screen visibly differs from before_img. Cheap: 64x36
        greyscale mean absolute difference. Fails open (True) on any error."""
        try:
            from PIL import ImageChops, ImageStat
            after = self.vision.screenshot()
            if before_img is None or after is None:
                return True
            def small(im):
                return im.convert("L").resize((64, 36))
            diff = ImageChops.difference(small(before_img), small(after))
            return ImageStat.Stat(diff).mean[0] > threshold
        except Exception:
            return True

    # ── the loop ────────────────────────────────────────────────────────────
    def run_task(self, task: str, max_steps: int = 12, on_step=None) -> dict:
        """Runs until the planner says 'done'/'blocked', stop_requested
        flips True, or max_steps is hit. on_step(step_dict) is called after
        every single step so the caller (chat UI) can render it live.
        Returns a summary dict."""
        ok, msg = self.available()
        if not ok:
            result = {"status": "error", "message": msg}
            if on_step:
                on_step({"step": 0, "action": "error", "result": msg})
            return result

        # self.enabled is the real on/off switch described in this class's
        # docstring ("OFF by default... flips True only after explicit user
        # yes"), but nothing previously checked it here — run_task() would
        # execute real mouse/keyboard actions even with enabled left False.
        if not self.enabled:
            msg = ("PC control is not enabled for this session. Set "
                   "pc_control.enabled = True only after the user has "
                   "explicitly agreed to let ARIA control the mouse/"
                   "keyboard, then call run_task() again.")
            if on_step:
                on_step({"step": 0, "action": "disabled", "result": msg})
            return {"status": "disabled", "message": msg}

        self.stop_requested = False
        self.history = []
        started = datetime.datetime.now()
        MAX_SAME = 3        # identical consecutive actions allowed
        MAX_NOCHANGE = 3    # consecutive actions with no visible screen change
        last_sig, same_count, nochange_count = None, 0, 0
        warning = ""

        for step in range(max_steps):
            if self.stop_requested:
                return {"status": "stopped", "steps": step,
                        "message": "Stopped by user request."}

            seen = self.see()
            plan = self._plan_next_action(
                task, seen["description"], self.history, step, max_steps,
                warning)
            warning = ""
            a = plan.get("action")

            if a == "done":
                msg = plan.get("reason", "Task complete.")
                if on_step:
                    on_step({"step": step + 1, "action": "done", "result": msg})
                return {"status": "done", "steps": step + 1, "message": msg}

            if a == "blocked":
                msg = plan.get("reason", "Planner declined to continue.")
                if on_step:
                    on_step({"step": step + 1, "action": "blocked", "result": msg})
                return {"status": "blocked", "steps": step + 1, "message": msg}

            sig = self._action_sig(plan)
            same_count = same_count + 1 if sig == last_sig else 1
            last_sig = sig
            if same_count >= MAX_SAME:
                msg = (f"Stopped: the same action ({sig}) was proposed "
                       f"{same_count} times in a row without progress.")
                if on_step:
                    on_step({"step": step + 1, "action": "stuck", "result": msg})
                return {"status": "stuck", "steps": step + 1, "message": msg}
            if same_count == MAX_SAME - 1:
                warning = (f"You just proposed the same action ({sig}) twice. "
                           "It is not working. Pick a different action.")

            try:
                result = self._execute(plan)
            except ActionRefused as e:
                if on_step:
                    on_step({"step": step + 1, "action": "refused",
                             "result": str(e)})
                return {"status": "refused", "steps": step + 1, "message": str(e)}
            except Exception as e:
                result = f"error: {e}"

            if plan.get("action") in ("click", "double_click", "type", "key"):
                time.sleep(0.4)
                if self._screen_changed(seen.get("image")):
                    nochange_count = 0
                else:
                    nochange_count += 1
                    result += " | NO VISIBLE CHANGE on screen"
                    warning = warning or ("Your last action had no visible "
                                          "effect. Try a different target.")
                    if nochange_count >= MAX_NOCHANGE:
                        msg = (f"Stopped: {nochange_count} actions in a row "
                               "changed nothing on screen.")
                        if on_step:
                            on_step({"step": step + 1, "action": "stuck",
                                     "result": msg})
                        return {"status": "stuck", "steps": step + 1,
                                "message": msg}

            entry = {"step": step + 1, "action": plan.get("action"),
                     "detail": plan, "result": result}
            self.history.append({"action": json.dumps(plan), "result": result})
            if on_step:
                on_step(entry)
            time.sleep(0.3)   # let the UI/OS settle between actions

        return {"status": "max_steps", "steps": max_steps,
                "message": f"Stopped after {max_steps} steps (limit reached)."}


def get_pc_control(vision_engine=None) -> "PCControl":
    """Singleton-ish accessor so the GUI doesn't need to track the instance
    itself across calls within one ARIA session."""
    global _INSTANCE
    try:
        _INSTANCE
    except NameError:
        _INSTANCE = None
    if _INSTANCE is None:
        _INSTANCE = PCControl(vision_engine=vision_engine)
    return _INSTANCE
