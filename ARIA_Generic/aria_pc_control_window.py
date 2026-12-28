"""
ARIA PC Control window
======================
A small stand-alone window that lets you give ARIA a task to carry out on this
PC. It uses aria_pc_control_uia.UIAControl: Windows' accessibility tree gives
real element names and positions, the planner picks an element number, and
programs are started by name (no guessed pixel coordinates).

Why a separate window: ARIA's chat model is not wired to PC control, so asking
for PC actions in chat only produces text. This window calls the engine
directly.

Safety (all enforced in code):
  * Nothing runs until you tick the consent box. It un-ticks after every run.
  * Step cap per task (default 12, max 40).
  * Stop button, and slamming the mouse into a screen corner also stops it.
  * The engine's own refusal list (passwords, payments, permanent deletion,
    security settings, sharing/permissions) still applies.
  * The window minimises itself while a task runs so it never blocks clicks.
"""

import os
import queue
import sys
import threading
import time


HERE = os.path.dirname(os.path.abspath(__file__))
# Prefer modules\aria_pc_control.py (the copy ARIA loads), fall back to this folder.
for _p in (os.path.join(HERE, "modules"), HERE):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)


def load_pc_control():
    """Import the UI Automation engine; returns (class_or_None, error_text)."""
    try:
        from aria_pc_control_uia import UIAControl
        return UIAControl, ""
    except Exception as e:
        return None, f"Could not import aria_pc_control_uia: {e}"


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
    task_var = tk.StringVar(value=(sys.argv[1] if len(sys.argv) > 1 else ""))
    ttk.Entry(top, textvariable=task_var, width=80).grid(
        row=1, column=0, columnspan=4, sticky="we", pady=4)
    ttk.Label(top, text="Max steps:").grid(row=2, column=0, sticky="w")
    steps_var = tk.IntVar(value=12)
    ttk.Spinbox(top, from_=1, to=40, textvariable=steps_var, width=5).grid(
        row=2, column=1, sticky="w")
    consent_var = tk.BooleanVar(value=False)
    autoclose_var = tk.BooleanVar(value=True)  # ARIA_PCCLOSE
    ttk.Checkbutton(
        top, variable=consent_var,
        text="I allow ARIA to control the mouse and keyboard for this task",
    ).grid(row=3, column=0, columnspan=4, sticky="w", pady=4)

    ttk.Checkbutton(top, variable=autoclose_var,
                    text="Close this window when the job is done").grid(
        row=4, column=0, columnspan=4, sticky="w")
    btns = ttk.Frame(top)
    btns.grid(row=5, column=0, columnspan=4, sticky="w")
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

    def finish(status="error"):
        state["running"] = False
        consent_var.set(False)
        start_btn.config(state="normal")
        stop_btn.config(state="disabled")
        root.deiconify()
        def _save_last():
            try:
                with open(os.path.join(HERE, "aria_pc_control_last.txt"), "w", encoding="utf-8") as _f:
                    _f.write(log.get("1.0", "end"))
            except Exception:
                pass
        root.after(600, _save_last)
        if status == "done" and autoclose_var.get():
            keep = {"on": False}
            def _keep(_e=None):
                keep["on"] = True
            root.bind("<Button-1>", _keep, add="+"); root.bind("<Key>", _keep, add="+")
            say("Job done - this window closes in 8 seconds. Click or type here to keep it open.")
            def _close():
                if not keep["on"] and not state["running"]:
                    root.destroy()
            root.after(8000, _close)

    def worker(task, steps):
        status = "error"
        try:
            pc = state["pc"]
            pc.enabled = True
            status = (run_task_blocking(pc, task, steps, say) or {}).get("status", "error")
        except Exception as e:
            say(f"ERROR: {e}")
        finally:
            state["pc"].enabled = False
            root.after(0, lambda s=status: finish(s))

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
        pc = PCControl()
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
    try:
        root.lift(); root.attributes("-topmost", True); root.after(600, lambda: root.attributes("-topmost", False))
    except Exception:
        pass
    root.mainloop()


if __name__ == "__main__":
    main()
