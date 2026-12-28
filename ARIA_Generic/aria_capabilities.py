"""ARIA capability registry — single source of truth for "can you do X?".

WHY THIS EXISTS
----------------
ARIA's hallucination problem on self-capability questions had two causes:
  1. Context-window overflow silently evicting the system prompt on long
     sessions (fixed in ARIA_Desktop_v7_GUI3COL.py via OLLAMA_OPTIONS +
     _history_for_request()).
  2. Even with the system prompt intact, the model itself doesn't reliably
     know what ARIA can and can't do — it's guessing from general world
     knowledge about what "an AI assistant" can usually do, not from a
     ground-truth list of ARIA's actual wired-up features.

Routing capability questions to a bigger model (ModelRouter.route_for)
fixed cause #1's failure mode and made guesses more conservative, but a
bigger model is still guessing. This registry removes the guess entirely:
it is a plain Python list of what ARIA actually has, each entry pointing
at the real module/function that implements it. A short text block built
from this list gets injected into the request alongside the user's
question (see capability_context_block() / inject_into_request()) so the
model answers from ground truth instead of priors.

This is intentionally NOT a runtime permission system — it can't stop a
model from generating an overclaim mid-sentence. It is a grounding layer
(before generation) that pairs with the existing regex fabrication guard
in ARIA_Desktop_v7_GUI3COL.py (after generation). Two layers, same goal:
never let ARIA claim a capability it doesn't have.

ADDING A NEW CAPABILITY
------------------------
Drop a new entry in CAPABILITIES below. That's the whole integration —
the same "self-contained module, one line to register" pattern ARIA
already uses for aria_skin_patch.py / aria_model_viewer.py. No core-file
surgery needed elsewhere.
"""

from dataclasses import dataclass, field
from typing import List


@dataclass
class Capability:
    id: str                  # short stable key
    name: str                 # human-readable name
    available: bool           # True = ARIA can really do this today
    module: str                # file that implements it (for ARIA's own reference)
    triggers: List[str] = field(default_factory=list)  # words/phrases that signal this topic
    note: str = ""             # one-line honest description, shown to the model verbatim

    def line(self) -> str:
        tag = "AVAILABLE" if self.available else "NOT AVAILABLE"
        return f"- [{tag}] {self.name}: {self.note} (module: {self.module})"


CAPABILITIES: List[Capability] = [
    Capability(
        id="skin_patch",
        name="2D texture/skin patching",
        available=True,
        module="aria_skin_patch.py",
        triggers=["patch skin", "texture edit", "clone stamp", "uv paint",
                  "stretch skin", "suggest areas", "suggest patch"],
        note="Clone-stamp style UV texture editor: copy a region, paste "
             "elsewhere with feather blending, magic-select, auto-fill. "
             "Also includes 'Suggest Areas' (auto-detects transparent holes "
             "and flat/missing-detail patches, pairs each with a matching "
             "source region) and a 'Stretch (drag)' push/warp brush for "
             "blending pasted patches into surrounding skin.",
    ),
    Capability(
        id="model_viewer_static",
        name="Static 3D model viewing/orbit render",
        available=True,
        module="aria_model_viewer.py / aria_motion.py",
        triggers=["view model", "rotate model", "orbit render", "turntable"],
        note="Loads OBJ/FBX/GLB/PLY/STL/DAE, interactive rotate/zoom/pan, "
             "and can render a 360-degree orbit video of any mesh, rigged "
             "or not.",
    ),
    Capability(
        id="fbx_motion",
        name="Rigged FBX motion/animation playback",
        available=True,
        module="aria_motion.py",
        triggers=["animate", "walk", "dance", "run cycle", "motion clip"],
        note="If an uploaded FBX has a real embedded skeleton (verified by "
             "inspecting bone count, not just file extension), ARIA can "
             "play built-in motion presets (walk/dance/run) on it. FBX "
             "files with no skeleton are rendered as a static orbit "
             "instead, never silently swapped to a generic stick figure.",
    ),
    Capability(
        id="heuristic_autorig",
        name="Heuristic auto-rig for unrigged meshes",
        available=True,
        module="aria_motion.py / HeuristicAutoRig",
        triggers=["rig this model", "add a skeleton", "auto rig"],
        note="For an unrigged mesh that is ALREADY a humanoid shape, ARIA "
             "can detect a plausible skeleton heuristically and pose it "
             "with built-in motion presets. This does NOT create a mesh "
             "from nothing — it only rigs geometry that already exists.",
    ),
    Capability(
        id="gaussian_splats",
        name="Gaussian splat rendering",
        available=True,
        module="aria_model_viewer.py (numpy splat rasterizer)",
        triggers=["gaussian splat", ".splat file", "splat render"],
        note="Detects and renders Gaussian-splat point clouds with "
             "spherical-harmonic colour decoding.",
    ),
    Capability(
        id="photo_to_mesh",
        name="Photo(s)-to-3D-mesh reconstruction",
        available=True,
        module="aria_photo3d.py (local TripoSR)",
        triggers=["from pictures", "from photos", "rig a female from images",
                   "photogrammetry", "scan to 3d", "create a model from images"],
        note="ARIA can turn ONE uploaded photo into a real 3D mesh (.obj) "
             "using a local TripoSR model (single-image neural "
             "reconstruction, not multi-view photogrammetry). It predicts "
             "a plausible 3D shape from one 2D view — good for getting a "
             "rough mesh fast, not lab-scan accuracy. The mesh lands "
             "directly in the Model Viewer's models folder. This is NOT "
             "COLMAP/Meshroom-style multi-photo photogrammetry — only one "
             "photo is used per mesh today.",
    ),
    Capability(
        id="doc_reading",
        name="Document reading (PDF/DOCX/XLSX/CSV)",
        available=True,
        module="aria_files / file ingestion pipeline",
        triggers=["read this document", "uploaded file", "summarize this pdf"],
        note="Can extract and read real text content from uploaded PDF, "
             "DOCX, XLSX and CSV files via the Projects tab.",
    ),
    Capability(
        id="pc_control",
        name="Local PC control (mouse/keyboard/apps)",
        available=True,
        module="ARIA_Desktop_v7_GUI3COL.py (PC-control intercept)",
        triggers=["control my pc", "open an app for me", "click for me"],
        note="Can intercept chat requests to open applications and "
             "perform basic on-screen actions on this machine, gated by "
             "the security/master-password layer.",
    ),
    Capability(
        id="voice",
        name="Voice input/output",
        available=True,
        module="ARIA_Desktop_v7_GUI3COL.py (mic button)",
        triggers=["can you hear me", "voice chat", "talk to me"],
        note="Mic-button activated voice input is wired up; ARIA should "
             "never claim to already be listening or recording unless "
             "that flow was actually triggered.",
    ),
    Capability(
        id="self_modification",
        name="Self code editing / self-installing new features",
        available=True,
        module="aria_expansion.py (SelfExpansionEngine.expand)",
        triggers=["modify your own code", "install this yourself",
                  "update your own program", "rewrite your code",
                  "expand your capabilities"],
        note="ARIA can propose and build a new capability module, but ONLY "
             "via the exact phrase 'aria expand your capabilities to "
             "[purpose]', which prompts for the master password before "
             "anything runs. Once authorised, ARIA writes the module and "
             "stages it in the Sandbox tab for review — it is NEVER "
             "applied to the running app automatically. A human (the user) "
             "must review the staged code and explicitly approve it "
             "(integrate_approved) before it becomes active, and a "
             "relaunch is needed for it to take effect. Any other phrasing "
             "of a self-modification request is NOT a real trigger — ARIA "
             "should say so plainly rather than imply it already happened.",
    ),
]

_BY_ID = {c.id: c for c in CAPABILITIES}


def get(capability_id: str) -> Capability | None:
    return _BY_ID.get(capability_id)


def is_capability_question(text: str) -> bool:
    """Lightweight check mirroring ModelRouter.route_for's regex — used to
    decide whether to inject the grounding block into a given turn."""
    import re
    tl = (text or "").lower()
    return bool(re.search(
        r"\b(could you|can you|are you able|would you be able|"
        r"is it possible for you)\b.{0,40}\b(create|build|make|"
        r"generate|rig|render|produce|import|design|do|patch|fix)\b", tl))


def capability_context_block(user_text: str = "") -> str:
    """Render the registry as a compact, model-readable grounding block.
    If user_text is given, capabilities whose triggers match get listed
    first (most relevant), keeping the block short and on-topic.
    """
    tl = (user_text or "").lower()
    scored = []
    for c in CAPABILITIES:
        hit = any(t in tl for t in c.triggers)
        scored.append((0 if hit else 1, c))
    scored.sort(key=lambda x: x[0])
    lines = [c.line() for _, c in scored]
    return (
        "[ARIA CAPABILITY REGISTRY — ground truth, not a guess. Answer "
        "the user's capability question using ONLY what's listed here. "
        "If something isn't listed as AVAILABLE, say plainly that ARIA "
        "cannot do it yet, and describe what real engineering work would "
        "be needed — do not imply partial or in-progress capability that "
        "isn't listed.]\n" + "\n".join(lines)
    )


def inject_into_request(messages: list, user_text: str) -> list:
    """Return a NEW messages list (does not mutate input) with a capability
    grounding block inserted as its own system-role message right before
    the latest user turn, only when the turn looks like a capability
    question. Cheap no-op otherwise."""
    if not is_capability_question(user_text):
        return messages
    block = capability_context_block(user_text)
    out = list(messages)
    # Insert right before the final message (the current user turn) so it
    # reads as fresh context, not buried at the start where a long history
    # could push it out of the effective context window.
    insert_at = len(out) - 1 if out and out[-1].get("role") == "user" else len(out)
    out.insert(insert_at, {"role": "system", "content": block})
    return out
