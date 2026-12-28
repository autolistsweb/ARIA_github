# Round 2 — did the fixes actually work?

**7 August 2026, evening.** Follow-up to `ARIA_Hub_Capability_Report.md`.
Everything below was produced by running code.

---

## 1. Controlled A/B — the failure is real and the fix removes it

Identical task, identical model (`qwen2.5-coder:32b`), identical temperature
(0.15). The only variable is whether CODE DELIVERY rules 6–8 are in the system
prompt.

| | old prompt | new prompt |
|---|---|---|
| generation time | 710 s | 711 s |
| lines | 76 | 83 |
| bare-except test written | `len(node.type) == 0` | `node.type is None` |
| execution gate | **BLOCKED** — `TypeError: object of type 'Name' has no len()` | **passed** |
| ran against the real Hub | — | rc 0 |
| accuracy vs ground truth | — | **A 2/2, B 79/79** |

The old prompt reproduced the *exact* bug from this morning, character for
character. The new prompt did not. That is as clean a result as this kind of test
gets.

**The honest caveat:** rule 6 names that specific bug. So this proves the targeted
patch works — it does not prove she now reasons more carefully about AST types in
general. The execution gate is the part that generalises; the prompt rule is a
splint on one bone.

**Repair loop:** never needed. She got it right on attempt 1, so the "hand her the
traceback and let her fix it" path is built and wired but is still untested against
a real failure. Worth remembering before I claim it works.

---

## 2. A correction to this morning's report

I said the Hub had **67** bare `except:` clauses. It has **79**.

`gui_launcher.py` uses a PEP 701 f-string —

```python
f"⚠️ Not connected to {getattr(self, "active_platform", "eBay").upper()}"
```

— nested double quotes inside an f-string, legal only from Python 3.12. My audit
sandbox runs 3.10, so that one file raised `SyntaxError`, was silently skipped, and
its 12 bare excepts vanished from the count.

Two things follow. First, the corrected number is 79, and ARIA's tool matched it
exactly. Second — and more useful to you — **the Hub now requires Python 3.12+ and
nothing says so.** On 3.10 or 3.11 `gui_launcher.py` will not even import.

---

## 3. CLI contract check — 7 of 8, and the miss is instructive

Her passing file, tested against every clause of the spec it was given:

| clause | result |
|---|---|
| `--help` exits 0 | pass |
| no `--fail-on` → exit 0 | pass |
| **`--fail-on A,B` (as written in the spec)** | **FAIL — exit 2, "invalid choice: 'A,B'"** |
| `--fail-on AB` → exit 1 | pass |
| bad path → exit 2 | pass |
| `--json` writes a file | pass |
| `--quiet` truly silent | pass |
| clean codebase → exit 0 | pass |

She implemented `choices=['A','B','AB']`. The spec said `--fail-on A,B`. The logic
is right; the **interface contract is wrong** — and the execution gate happily
passed it, because the flag existed and `--help` was clean.

Same failure mode as this morning, one level up: she satisfies the *shape* of a
requirement rather than its *letter*.

---

## 4. New: contract probe (gate check 5)

The gate now reads your own request, extracts the literal `--flag VALUE` pairs you
spelled out, and runs the tool with each of them. argparse rejecting the exact
invocation you asked for is a spec failure, not a user error.

Verified it would have caught her:

```
asked for : --fail-on A,B
got       : error: argument --fail-on: invalid choice: 'A,B' (choose from A, B, AB)
```

The hard part was not inventing failures. A flag followed by prose must not be
probed, or the gate blocks good code:

```
"--json OUT.json, --fail-on A,B, --quiet"        -> --json OUT.json | --fail-on A,B | --quiet
"--quiet Do not print the table, --verbose ..."  -> --quiet | --verbose        (prose ignored)
"--workers 8, --out results/report.html"         -> --workers 8 | --out results/report.html
```

A token counts as a value only if it is a single character, ALL CAPS, contains
`. , / = :` or a digit. Everything else is prose.

**Gate suite: 12/12.**

```
ARIA's real hub_audit.py                      BLOCKED   crashed on real input
good argparse tool                            passed
syntax error                                  BLOCKED
NameError at module scope                     BLOCKED
broken --help                                 BLOCKED
tkinter GUI (exempt)                          passed
missing 3rd-party dep (must not block)        passed
auditor that exits 1 on findings              passed
crashes only on real input                    BLOCKED
implements every specified flag               passed
rejects --fail-on A,B (contract violation)    BLOCKED
silently drops a specified flag               BLOCKED
                                              GATE BEHAVES CORRECTLY
```

---

## Where she stands now

**Fixed and verified:** the AST-semantics bug; complete-file delivery; model
routing; and — new — silent interface drift, which is now caught mechanically
rather than by me noticing.

**Still unproven:** the repair loop (she has not yet had to use it), and whether the
care she showed this time generalises beyond the one bug the prompt names.

**Still open, and the one I'd watch:** she picks weak metrics. This morning she
proposed "count functions with no try/except" as proof of a defect — a number that
would have been enormous and meaningless. Nothing I have added addresses that. It
is a judgement problem, not a correctness problem, and a gate cannot catch it.

ARIA is restarted; all of the above is live.
