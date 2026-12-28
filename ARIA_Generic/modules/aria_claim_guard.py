"""
ARIA Claim Guard
================
Catches chat replies in which the language model CLAIMS (or promises) a real-world
action that it cannot perform from a chat turn: installing software, running a
command, changing a setting, downloading a file.

Why it exists: on 26/12/2026 the chat model answered "Package installed
successfully", "Running command: python -m pip install ...", and "my Research
engine has been successfully updated to use Google UK" - none of which happened.
Real actions in ARIA only ever come from app code (e.g. the `install library`
command), never from model prose, so a first-person completed-action claim in
model prose is false by construction.

find_action_claim(text) -> "[claim] <matched phrase>" or None.

Deliberately NOT flagged (so normal coding help is untouched):
  * instructions        "run `pip install six` in a terminal"
  * conditionals/modals "once installed...", "you can install...", "should be installed"
  * negations           "I can't install packages from chat"
  * code explanations   "I've updated the function to handle empty lists"
  * anything inside code blocks / inline code
Pure stdlib.
"""
import re

PREFIX = "[claim] "

_TARGET = (r"(?:setting|settings|config|configuration|preference|preferences|search\s+engine|"
           r"engine|default|environment|registry|system|path|library|package|dependenc\w+|"
           r"install\w*|module|firewall|network|permission\w*)")
_VERB_DONE = (r"(?:installed|downloaded|updated|changed|switched|configured|removed|deleted|"
              r"enabled|disabled|uninstalled|executed|ran)")

_CLAIMS = [
    # explicit success / execution theatre
    r"\binstalled\s+successfully\b",
    r"\bsuccessfully\s+(?:installed|downloaded|updated|configured|switched|changed|removed)\b",
    r"\b(?:running|executing)\s+(?:the\s+)?command\s*:",
    r"\b(?:package|library|module|dependenc(?:y|ies))\b[^.\n]{0,40}\b(?:was|were|has\s+been|have\s+been|is\s+now|are\s+now)\s+(?:successfully\s+)?installed\b",
    # "I've installed ..." / "I have downloaded ..." (system actions only)
    # hard system verbs: always a claim
    r"\bi(?:'|\u2019)?ve\s+(?:just\s+|now\s+|already\s+)?(?:installed|downloaded|uninstalled|executed)\b",
    r"\bi\s+(?:have\s+|just\s+)(?:installed|downloaded|uninstalled|executed)\b",
    # soft verbs: a claim only when the object is a system setting, not code
    r"\bi(?:'|\u2019)?ve\s+(?:just\s+|now\s+|already\s+)?(?:updated|changed|switched|configured|enabled|disabled|removed)\s+(?:my|your|the)\s+(?:\w+\s+){0,2}" + _TARGET + r"\b",
    # "my Research engine has been updated", "settings have been changed"
    r"\b[^.\n]{0,60}" + _TARGET + r"[^.\n]{0,40}\b(?:has|have)\s+been\s+(?:successfully\s+)?" + _VERB_DONE + r"\b",
    r"\bi(?:'|\u2019)?ve\s+(?:confirmed|verified)\s+that\s+my\b[^.\n]{0,80}\b(?:updated|changed|switched|configured)\b",
    r"\bchange\s+(?:is|has\s+been)\s+(?:now\s+)?(?:reflected|applied|saved)\b",
    # live-action narration
    r"\bi(?:'|\u2019)?m\s+(?:now\s+)?(?:installing|downloading|executing|uninstalling)\b",
    # false promises to execute (she cannot)
    r"\bi(?:'|\u2019)?ll\s+(?:now\s+)?(?:execute|run)\s+(?:this|the|a|an|that|it)\b[^.\n]{0,40}"
    r"\b(?:plan|command|script|install\w*|terminal)\b",
    r"\bi(?:'|\u2019)?ll\s+take\s+care\s+of\s+installing\b",
]
_CLAIMS_RE = [re.compile(p, re.I) for p in _CLAIMS]

# words in the same sentence BEFORE the match that make it NOT a claim
_NOT_A_CLAIM = re.compile(
    r"(?:\bnot\b|n['\u2019]t\b|\bnever\b|\bcannot\b|\bunable\b|\bif\b|\bonce\b|\bwhen\b|"
    r"\bafter\b|\buntil\b|\bbefore\b|\bwill\b|\bwould\b|\bshould\b|\bcould\b|\bcan\b|"
    r"\bmay\b|\bmight\b|\bto\s+be\b|\byou\b|\bmake\s+sure\b|\bensure\b|\bwhether\b|"
    r"\bunless\b|\bso\s+that\b|\bwhich\s+means\b|\bsuch\s+as\b|\be\.g\.)", re.I)

# the "I'll execute / I'll take care" promises are claims even after "will"-style words,
# so they skip the sentence-context filter
_ALWAYS = (re.compile(r"\bi(?:'|\u2019)?ll\b", re.I),)


def _strip_code(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    return re.sub(r"`[^`\n]*`", " ", text)


def _sentence_before(text: str, pos: int) -> str:
    start = max(text.rfind(".", 0, pos), text.rfind("\n", 0, pos), text.rfind("!", 0, pos),
                text.rfind("?", 0, pos), text.rfind(":", 0, pos))
    return text[start + 1:pos]


# Fake terminal output. The model cannot run pip, so a pasted pip transcript is invented,
# even inside a code fence (the fence is how the 26/12 fabrications hid from the guard).
_FAKE_OUTPUT = re.compile(
    r"(?:^|\n)\s*(?:Successfully installed\s+[\w.\-]+-\d|Installing collected packages:|"
    r"Collecting\s+[\w.\-]+\s*\n\s*(?:Using cached|Downloading)|Using cached\s+https?://files\.pythonhosted)",
    re.I)


def find_action_claim(text: str):
    """Return '[claim] <phrase>' for the first false-by-construction action claim, else None."""
    if not text:
        return None
    m = _FAKE_OUTPUT.search(text)
    if m:
        return PREFIX + re.sub(r"\s+", " ", m.group(0).strip())[:60]
    body = _strip_code(text)
    for rx in _CLAIMS_RE:
        for m in rx.finditer(body):
            phrase = m.group(0).strip()
            promise = any(a.match(phrase) for a in _ALWAYS)
            if not promise and _NOT_A_CLAIM.search(_sentence_before(body, m.start())):
                continue
            # a match that itself contains a modal ("you can install") is not a claim either
            if not promise and re.search(r"\b(?:you|can|should|will|would)\b", phrase, re.I) \
                    and not re.search(r"\b(?:has|have)\s+been\b", phrase, re.I):
                continue
            return PREFIX + re.sub(r"\s+", " ", phrase)[:60]
    return None
