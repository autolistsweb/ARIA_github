"""
ARIA PC Control window
======================
A small stand-alone window that lets you give ARIA a task to carry out on this
PC with the mouse and keyboard, using the existing aria_pc_control.PCControl
loop (screenshot -> vision description -> planner picks one action -> act).

Why a separate window: ARIA's chat model is not wired to PCControl, so asking
for PC actions in chat only produces text. This window calls PCControl
directly.

Safety (all enforced in code):
  * Nothing runs until you tick the consent box. It un-ticks after every run.
  * Step cap per task (default 12, max 40).
  * Stop button, and slamming the mouse into a screen corner also stops it.
  * PCControl's own refusal list (passwords, payments, permanent deletion,
    security settings, sharing/permissions) still applies.
  * The window minimises itself while a task runs so it never blocks clicks.
"""

import base64
import io
import os
import queue
import sys
import threading
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
# Prefer modules\aria_pc_control.py (the copy ARIA loads), fall back to this folder.
for _p in (os.path.join(HERE, "modules"), HERE):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

OLLAMA_HOST = "http://localhost:11434"
VISION_PREFERENCE = ["llava-llama3", "llava:7b", "llama3.2-vision", "llava"]


class OllamaVision:
    """Minimal vision engine with the two methods PCControl needs:
    screenshot() -> PIL image, analyse(img, prompt) -> str."""

    def __init__(self):
        self.model = None

    def _pick_model(self):
        if self.model:
            return self.model
        try:
            names = [m["name"] for m in requests.get(
                f"{OLLAMA_HOST}/api/tags", timeout=10).json().get("models", [])]
        except Exception:
            names = []
        for want in VISION_PREFERENCE:
            for n in names:
                if n.lower().startswith(want):
                    self.model = n
                    return n
        self.model = VISION_PREFERENCE[0]
        return self.model

    def screenshot(self):
        try:
            import pyautogui
            return pyautogui.screenshot()
        except Exception:
            return None

    def analyse(self, img, prompt):
        try:
            w, h = img.size
            small = img.copy()
            small.thumbnail((1280, 1280))
            buf = io.BytesIO()
            small.convert("RGB").save(buf, format="JPEG", quality=80)
            b64 = base64.b64encode(buf.getvalue()).decode()
            full_prompt = (
                f"{prompt}\nThe real screen is {w}x{h} pixels; give any "
                f"positions in those real pixel coordinates, (0,0) top-left."
            )
            r = requests.post(
                f"{OLLAMA_HOST}/api/chat",
                json={"model": self._pick_model(), "stream": False,
                      "messages": [{"role": "user", "content": full_prompt,
                                    "images": [b64]}]},
                timeout=300,
            )
            return r.json().get("message", {}).get("content", "").strip() \
                or "[vision model returned nothing]"
        except Exception as e:
            return f"[vision error: {e}]"


def load_pc_control():
    """Import PCControl; returns (class_or_None, error_text)."""
    try:
        from aria_pc_control import PCControl
        return PCControl, ""
    except Exception as e:
        return None, f"Could not import aria_pc_control: {e}"


def run_task_blocking(pc, task, max_steps, emit):
    """Run one task; emit(text) is called for every step and the final result."""
    def on_step(entry):
        line = f"step {entry.get('step')}: {entry.get('action')} -> {entry.get('result')}"
        emit(line)
        if "FailSafeException" in str(entry.get("result", "")):
            pc.stop_requested = True
            emit("Mouse hit a screen corner - stopping.")
    result = pc.run_task(task, max_steps=max_steps, on_step=on_step)
    emit(f"FINISHED: {result.get('status')} - {result.get('message', '')}")
    return result


def main():
    import tkinter as tk
    from tkinter import ttk

    PCControl, err = load_pc_control()
    root = tk.Tk()
    root.title("ARIA PC Control")
    root.geometry("760x520")

    q = queue.Queue()
    state = {"pc": None, "running": False}

    top = ttk.Frame(root, padding=8)
    top.pack(fill="x")
    ttk.Label(top, text="Task for ARIA:").grid(row=0, column=0, sticky="w")
    task_var = tk.StringVar()
    ttk.Entry(top, textvariable=task_var, width=80).grid(
        row=1, column=0, columnspan=4, sticky="we", pady=4)
    ttk.Label(top, text="Max steps:").grid(row=2, column=0, sticky="w")
    steps_var = tk.IntVar(value=12)
    ttk.Spinbox(top, from_=1, to=40, textvariable=steps_var, width=5).grid(
        row=2, column=1, sticky="w")
    consent_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(
        top, variable=consent_var,
        text="I allow ARIA to control the mouse and keyboard for this task",
    ).grid(row=3, column=0, columnspan=4, sticky="w", pady=4)

    btns = ttk.Frame(top)
    btns.grid(row=4, column=0, columnspan=4, sticky="w")
    start_btn = ttk.Button(btns, text="Start")
    stop_btn = ttk.Button(btns, text="Stop", state="disabled")
    start_btn.pack(side="left", padx=(0, 6))
    stop_btn.pack(side="left")

    log = tk.Text(root, wrap="word", height=20)
    log.pack(fill="both", expand=True, padx=8, pady=8)

    def say(text):
        q.put(text)

    def pump():
        try:
            while True:
                text = q.get_nowait()
                log.insert("end", text + "\n")
                log.see("end")
        except queue.Empty:
            pass
        root.after(200, pump)

    def finish():
        state["running"] = False
        consent_var.set(False)
        start_btn.config(state="normal")
        stop_btn.config(state="disabled")
        root.deiconify()

    def worker(task, steps):
        try:
            pc = state["pc"]
            pc.enabled = True
            run_task_blocking(pc, task, steps, say)
        except Exception as e:
            say(f"ERROR: {e}")
        finally:
            state["pc"].enabled = False
            root.after(0, finish)

    def on_start():
        if state["running"]:
            return
        if PCControl is None:
            say(err)
            return
        task = task_var.get().strip()
        if not task:
            say("Type a task first.")
            return
        if not consent_var.get():
            say("Tick the consent box first - nothing runs without it.")
            return
        pc = PCControl(vision_engine=OllamaVision())
        ok, msg = pc.available()
        if not ok:
            say(msg)
            return
        state["pc"] = pc
        state["running"] = True
        start_btn.config(state="disabled")
        stop_btn.config(state="normal")
        say(f"START: {task}")
        root.iconify()
        threading.Thread(
            target=worker,
            args=(task, max(1, min(40, int(steps_var.get())))),
            daemon=True).start()

    def on_stop():
        if state["pc"] is not None:
            state["pc"].stop_requested = True
            say("Stop requested - will stop before the next action.")

    start_btn.config(command=on_start)
    stop_btn.config(command=on_stop)
    if PCControl is None:
        say(err)
    pump()
    root.mainloop()


if __name__ == "__main__":
    main()
