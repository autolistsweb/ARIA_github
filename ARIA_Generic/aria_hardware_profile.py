"""ARIA hardware profile: scans the machine ARIA is running on and works out the settings that
suit it (CPU threads, context size, how many models to keep loaded, which models to use).

No fixed folder paths: the profile is stored next to this file, in aria_hardware_profile.json.
Used by setup.exe at install time, and by ARIA at every start (it rescans on its own if the
machine has changed, for example after the folder was copied to another PC).

Command line:  python aria_hardware_profile.py          scan and print
               python aria_hardware_profile.py --save   scan, print and write the profile
"""
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE_NAME = "aria_hardware_profile.json"
GB = 1024 ** 3


def _run(cmd, timeout=20):
    try:
        kw = {}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000  # no console flash
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)
        return (out.stdout or "").strip()
    except Exception:
        return ""


def _ram_gb():
    try:
        import psutil
        vm = psutil.virtual_memory()
        return vm.total / GB, vm.available / GB
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong),
                            ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                            ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong),
                            ("ae", ctypes.c_ulonglong)]
            m = MS()
            m.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.total / GB, m.avail / GB
        except Exception:
            return 0.0, 0.0
    try:
        with open("/proc/meminfo") as f:
            d = {ln.split(":")[0]: int(ln.split()[1]) for ln in f if ":" in ln}
        return d["MemTotal"] / 1048576, d.get("MemAvailable", d["MemTotal"]) / 1048576
    except Exception:
        return 0.0, 0.0


def _cpu():
    logical = os.cpu_count() or 1
    physical = logical
    try:
        import psutil
        physical = psutil.cpu_count(logical=False) or logical
    except Exception:
        pass
    name = platform.processor() or ""
    if os.name == "nt":
        out = _run(["powershell", "-NoProfile", "-Command",
                    "(Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty Name)"])
        name = out or name
    elif os.path.isfile("/proc/cpuinfo"):
        try:
            with open("/proc/cpuinfo") as f:
                for ln in f:
                    if ln.lower().startswith("model name"):
                        name = ln.split(":", 1)[1].strip()
                        break
        except Exception:
            pass
    return name.strip() or "unknown CPU", physical, logical


def _gpus():
    """Returns a list of {name, vram_gb, vendor}. NVIDIA memory comes from nvidia-smi
    because Windows reports at most 4 GB for any card."""
    gpus = []
    if os.name == "nt":
        out = _run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM "
                    "| ConvertTo-Json -Compress"])
        try:
            data = json.loads(out) if out else []
            if isinstance(data, dict):
                data = [data]
            for g in data:
                gpus.append({"name": str(g.get("Name") or "").strip(),
                             "vram_gb": round((g.get("AdapterRAM") or 0) / GB, 1)})
        except Exception:
            pass
    else:
        out = _run(["sh", "-c", "lspci 2>/dev/null | grep -iE 'vga|3d|display'"])
        for ln in out.splitlines():
            gpus.append({"name": ln.split(":", 2)[-1].strip(), "vram_gb": 0.0})
    smi = shutil.which("nvidia-smi")
    if smi:
        out = _run([smi, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
        for ln in out.splitlines():
            try:
                nm, mem = [x.strip() for x in ln.rsplit(",", 1)]
                hit = next((g for g in gpus if nm.lower() in g["name"].lower()
                            or g["name"].lower() in nm.lower()), None)
                if hit is None:
                    hit = {"name": nm, "vram_gb": 0.0}
                    gpus.append(hit)
                hit["vram_gb"] = round(float(mem) / 1024, 1)
            except Exception:
                pass
    for g in gpus:
        n = g["name"].lower()
        g["vendor"] = ("nvidia" if "nvidia" in n or "geforce" in n or "rtx" in n or "quadro" in n
                       else "amd" if "amd" in n or "radeon" in n
                       else "intel" if "intel" in n else "other")
    return [g for g in gpus if g["name"] and not re.search(r"basic|remote|virtual|meta", g["name"], re.I)]


def scan(folder=None):
    folder = folder or HERE
    cpu_name, phys, logical = _cpu()
    total, avail = _ram_gb()
    try:
        free = shutil.disk_usage(folder).free / GB
    except Exception:
        free = 0.0
    gpus = _gpus()
    info = {
        "os": f"{platform.system()} {platform.release()}",
        "cpu": cpu_name, "cpu_physical": phys, "cpu_logical": logical,
        "ram_total_gb": round(total, 1), "ram_available_gb": round(avail, 1),
        "gpus": gpus, "disk_free_gb": round(free, 1),
        "has_ollama": bool(shutil.which("ollama")),
    }
    info["fingerprint"] = fingerprint(info)
    return info


def fingerprint(info):
    """Identifies the machine's hardware (not its name or folder), so a copied install is noticed."""
    key = "|".join([info["cpu"], str(info["cpu_physical"]), str(round(info["ram_total_gb"])),
                    ",".join(sorted(g["name"] for g in info["gpus"]))])
    return hashlib.sha1(key.encode()).hexdigest()[:16]


def recommend(info):
    """Settings sized to the machine. Models are only suggestions: ARIA never switches a model by itself."""
    ram, cores = info["ram_total_gb"], max(1, info["cpu_physical"])
    nv = [g for g in info["gpus"] if g["vendor"] == "nvidia" and g["vram_gb"] >= 6]
    vram = max((g["vram_gb"] for g in nv), default=0.0)
    if vram >= 20:
        tier = "max"
    elif vram >= 12:
        tier = "high"
    elif vram >= 8:
        tier = "standard"
    else:
        tier = "max" if ram >= 48 else "high" if ram >= 24 else "standard" if ram >= 12 else "light"
    table = {
        "light":    ("llama3.2:3b", "qwen2.5-coder:3b", 4096, 1),
        "standard": ("llama3.1:8b", "qwen2.5-coder:7b", 8192, 1),
        "high":     ("llama3.1:8b", "qwen2.5-coder:14b", 16384, 1),
        "max":      ("llama3.1:8b", "qwen2.5-coder:32b", 32768, 2),
    }
    chat, code, ctx, loaded = table[tier]
    threads = max(2, min(cores, int(ram // 4) or 2))
    notes = []
    if vram:
        notes.append(f"NVIDIA GPU with {vram} GB: models are sized to fit the GPU memory.")
    else:
        notes.append("No usable NVIDIA GPU: models run on the CPU, so sizes are matched to RAM and "
                     "larger models will be slower.")
    if info["disk_free_gb"] and info["disk_free_gb"] < 25:
        notes.append(f"Only {info['disk_free_gb']} GB free on this drive; models need 5 to 25 GB each.")
    if ram and ram < 8:
        notes.append("Under 8 GB RAM: close other programs, and use the light settings only.")
    return {"tier": tier, "chat_model": chat, "code_model": code, "num_ctx": ctx,
            "num_thread": threads, "max_loaded_models": loaded, "notes": notes}


def build(folder=None):
    info = scan(folder)
    return {"machine": info, "settings": recommend(info)}


def profile_path(folder=None):
    return os.path.join(folder or HERE, PROFILE_NAME)


def save(profile, folder=None):
    with open(profile_path(folder), "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=2)
    return profile_path(folder)


def load_or_scan(folder=None):
    """Quick check at every start: reuse the stored profile unless the hardware changed."""
    folder = folder or HERE
    try:
        with open(profile_path(folder), "r", encoding="utf-8") as f:
            old = json.load(f)
    except Exception:
        old = None
    if old:
        cpu_name, phys, _ = _cpu()
        total, _a = _ram_gb()
        probe = {"cpu": cpu_name, "cpu_physical": phys, "ram_total_gb": total,
                 "gpus": old.get("machine", {}).get("gpus", [])}
        # The GPU scan is slow, so the quick check uses CPU and RAM; a full rescan is `scan hardware`.
        quick_old = hashlib.sha1("|".join([old["machine"].get("cpu", ""),
                                           str(old["machine"].get("cpu_physical")),
                                           str(round(old["machine"].get("ram_total_gb", 0)))]).encode()).hexdigest()
        quick_new = hashlib.sha1("|".join([probe["cpu"], str(probe["cpu_physical"]),
                                           str(round(probe["ram_total_gb"]))]).encode()).hexdigest()
        if quick_old == quick_new:
            return old
    prof = build(folder)
    try:
        save(prof, folder)
    except Exception:
        pass
    return prof


def apply(profile, environ, ollama_options):
    """Sets the Ollama settings for this machine. Changes only what the profile owns."""
    s = profile["settings"]
    environ["OLLAMA_NUM_THREAD"] = str(s["num_thread"])
    environ["OLLAMA_MAX_LOADED_MODELS"] = str(s["max_loaded_models"])
    environ.setdefault("OLLAMA_FLASH_ATTENTION", "1")
    if ollama_options is not None:
        ollama_options["num_ctx"] = s["num_ctx"]
        ollama_options["num_thread"] = s["num_thread"]
    return s


def describe(profile):
    m, s = profile["machine"], profile["settings"]
    gp = ", ".join(f"{g['name']} ({g['vram_gb']} GB)" for g in m["gpus"]) or "none found"
    lines = [f"CPU: {m['cpu']} ({m['cpu_physical']} cores, {m['cpu_logical']} threads)",
             f"RAM: {m['ram_total_gb']} GB   GPU: {gp}   Free disk: {m['disk_free_gb']} GB",
             f"Setting tier: {s['tier']}",
             f"Threads {s['num_thread']}, context {s['num_ctx']}, models kept loaded {s['max_loaded_models']}",
             f"Suggested chat model: {s['chat_model']}   Suggested code model: {s['code_model']}"]
    lines += ["Note: " + n for n in s["notes"]]
    return "\n".join(lines)


if __name__ == "__main__":
    prof = build()
    print(describe(prof))
    if "--save" in sys.argv:
        print("saved:", os.path.basename(save(prof)))
