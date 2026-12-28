# ARIA vs the Multi-Seller Hub — capability assessment

**7 August 2026** · every claim below was produced by running code, not by reading it.
Raw transcript: `_aria_hub_test.txt` · generated files: `_hub_test_out\`

---

## What she was given

The real Hub project: **100 Python files, 66,510 lines** — eBay / Vinted / TikTok Shop
listing and inventory manager. Full file inventory plus 270 lines of representative
source (`platform_manager.py`, `core_db.py`, `core_inventory_sync.py`).

Three rounds, each through ARIA's **real** router and **real** system prompt.
All three routed correctly to `qwen2.5-coder:32b`.

---

## Round 1 — read the codebase, name the worst defect · **PASS, with a caveat**

*907 seconds.*

**Architecture: right.** She produced a clean four-layer picture — Core, Platform
Integration, GUI, Utility — and placed files in each correctly, working almost
entirely from naming conventions. That is real comprehension, not paraphrase.

**Defect: half right.** She named *silent failure in inventory sync* — a sale
happens, the sync thread dies quietly, the item stays listed on the other
platforms, and the seller double-sells. Commercially, that is exactly the right
thing to be worried about.

She got the **mechanism backwards**. She said the cause was *missing* try/except.
The actual cause in this codebase is the opposite: **67 bare `except:` clauses,
38 of which do nothing but `pass`**. Four of them are in `core_inventory_sync.py`
itself. The symptom she named is real and it is caused by the code she pointed at
— she just diagnosed absence where the problem is excess.

**Her proposed metric: bad.** "Count functions with no try/except." Most functions
*should* have no try/except; that number would be enormous and prove nothing. This
is the clearest gap in the round — she can write the measuring instrument, but she
picked one that doesn't discriminate.

> For the record, my own first pass was worse. A grep said "161 network calls with
> no timeout". An AST pass says **185 calls, 2 missing a timeout**. The grep was
> counting multi-line calls whose `timeout=` sat on the next line. The Hub is
> actually well-disciplined here.

---

## Round 2 — build the auditor · **FAIL, and it's the informative one**

*618 seconds. 112 lines.*

| check | result |
|---|---|
| complete file, no placeholders | pass |
| `argparse`, `__main__`, exit codes | pass |
| stdlib only, as specified | pass |
| used `ast` not regex, as specified | pass |
| `python hub_audit.py --help` | **exit 0 — pass** |
| `python hub_audit.py <the Hub>` | **crash** |

```
TypeError: object of type 'Name' has no len()
  in visit_ExceptHandler:  if len(node.type) == 0:
```

`ast.ExceptHandler.type` is an AST node or `None`. It is never a list. The correct
test is `node.type is None`. Two more of the same kind sit beside it: `attr.value.id`
assumes every receiver is a bare name, and one "regex" is `re.compile(r'\bf-string\b')`,
which matches the literal words "f-string" in the source text.

**This is the headline finding.** She writes code that is well-structured, correctly
shaped, obeys every stated constraint, passes a smoke test — and is wrong about what
the data actually is. Her system prompt told her to "test it mentally end to end".
Mental testing does not catch this class of bug, and now we have the receipt.

---

## Round 3 — propose and implement one improvement · **FAIL**

*197 seconds. 35 lines.*

Asked to fix something she had found, she produced a generic `ThreadPoolExecutor`
wrapper to "make requests concurrent" — a module she could have written before
reading a single line of the Hub. Worse:

- it calls `requests.get(url)` **with no timeout**, in a module about network calls;
- its `--selftest` passes by hitting `jsonplaceholder.typicode.com`, so it tests the
  internet rather than its own logic;
- `exit(0)` on success, with no failure path at all.

**One caveat in her favour:** my harness sent each round as an isolated single-turn
call with no conversation history, so Round 3 genuinely could not remember the audit.
In the app she keeps history, so this is softer than it looks. The no-timeout call
and the network-dependent self-test are not excused by that.

---

## The honest summary

| | verdict |
|---|---|
| Reading an unfamiliar 66k-line codebase | **Good.** Real architectural comprehension. |
| Following an explicit build spec | **Good.** Every stated constraint met. |
| Writing complete files, no stubs | **Good.** The old failure mode is fixed. |
| Model routing | **Good.** 32B coder every time. |
| Choosing a discriminating metric | **Weak.** Picked one that proves nothing. |
| Getting library semantics right | **Weak.** Confident and wrong about AST types. |
| Verifying her own output | **Absent.** This was the root cause of Round 2 and 3. |

She is a competent junior who never runs what she writes. So I made her run it.

---

## What I changed in ARIA

**1. Execution gate — `ARIA_Desktop_v7_GUI3COL.py`**

Every Python file she emits in chat is now actually executed before it is saved.
Four escalating checks:

1. `compile()` — syntax
2. import in a subprocess — module-scope `NameError`, bad imports
3. `--help` — if it has a CLI
4. **first-contact run** — if the CLI takes a path argument, point it at a small
   folder of four ordinary files and see if it survives

Failure blocks the "file saved" badge, shows the user the real traceback, and pushes
that traceback into ARIA's history so her next turn is a repair rather than a repeat.

Deliberate exemptions, so the gate never lies: **a non-zero exit code is not a
failure** (a linter exiting 1 because it found something is behaving correctly) —
only an unhandled traceback is. GUI files are syntax-checked only. Missing
third-party packages are the user's environment, not her defect.

*The Hub already had a smoke test — but only on the surgical-edit path, not on the
ordinary "ARIA writes code in chat" path. That was the gap.*

**Verified 9/9** against a purpose-built suite including her actual failing file:

```
ARIA's real hub_audit.py                    BLOCKED   TypeError: object of type 'Name' has no len()
good argparse tool                          passed
syntax error                                BLOCKED
NameError at module scope                   BLOCKED
broken --help                               BLOCKED
tkinter GUI (should be exempt)              passed
missing 3rd-party dep (must not block)      passed
auditor that exits 1 on findings            passed
crashes only on real input                  BLOCKED
                                            GATE BEHAVES CORRECTLY
```

**2. Three new CODE DELIVERY rules in her system prompt**

6. Your code is actually run before it is saved — walk the *actual* data types, not
   the shape you assume. Cites the `len(node.type)` failure by name.
7. Never write the defect you are fixing. A self-test that needs the internet is not
   a self-test.
8. Stay on the thread — an "improvement" must name the finding it traces back to.

---

## What she suggested for the Hub, and what I'd suggest instead

Hers: parallel network fetches. Generic, and not what the evidence pointed at.

Grounded in the actual numbers: **the 38 `except: pass` clauses**. Each one is a
place where the Hub can fail and tell nobody. In `core_inventory_sync.py` that is
the difference between "your item sold on eBay and was pulled from Vinted" and
"you sold it twice and now owe a refund and a defect". The fix is small and
mechanical — give every one of them a logger call — and it converts a class of
invisible failure into a class of visible one. That is worth more to a daily seller
than any speedup.
