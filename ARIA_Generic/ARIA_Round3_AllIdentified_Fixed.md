# Round 3 — every identified weakness, closed

**7 August 2026, late.** Third pass. Everything below was produced by running code.

---

## The one I said couldn't be fixed with a gate

> *"She picks weak metrics. 'Count functions with no try/except' — a huge,
> meaningless number. That's judgement, not correctness."*

It turned out to be mechanisable after all. A count only becomes evidence when
the thing counted is **abnormal**. So the test isn't "how many hits" — it's
**how many hits compared with ordinary code**.

New tool: `D:\ARIA\tools\metric_check.py`. It runs any metric over the codebase
under test *and* over a control corpus (this Python's stdlib by default),
normalises both to hits per 1,000 lines, and returns a verdict.

Run against the Multi-Seller Hub, all seven built-in metrics:

| metric | Hub /kloc | stdlib /kloc | ratio | verdict |
|---|---:|---:|---:|---|
| except-pass | 6.35 | 1.96 | **3.23x** | **EVIDENCE** |
| bare-except | 1.19 | 0.51 | 2.34x | WEAK |
| broad-except | 13.35 | 1.06 | 12.60x | SYSTEMIC |
| no-timeout | 0.41 | 0.00 | n/a | NO BASELINE |
| func-no-try | 18.75 | 43.75 | **0.43x** | **NOT EVIDENCE** |
| global-statement | 0.08 | 0.43 | 0.17x | NOT EVIDENCE |
| mutable-default | 0.00 | 0.15 | 0.00x | NOT EVIDENCE |

**ARIA's metric scores 0.43x.** The Hub has *fewer* untried functions than the
Python standard library. Her proposed proof didn't merely fail to discriminate —
it pointed the wrong way. That is now settled with a number rather than my opinion.

### It also corrected me, twice

**My "dominant defect" was overstated.** I called 79 bare `except:` the headline
finding. At 2.34x the stdlib rate that is *WEAK* — twice normal, not scandalous.
The real signal is **`except: pass` at 3.23x** — 423 handlers whose entire body
is `pass`. That is the number worth acting on.

**And the tool taught me a distinction I hadn't drawn.** `broad-except` is 12.6x
the normal rate — hugely abnormal — but it flags 83% of every handler in the
codebase. My first verdict logic dismissed it as "not evidence" purely on the
coverage. Wrong: it *is* real, it just isn't a bug list anyone can work through.
It's a house-wide habit. That earned its own verdict, **SYSTEMIC**, so the two
never get confused again.

Five verdicts: EVIDENCE / WEAK / SYSTEMIC / NOT EVIDENCE / NO BASELINE.
Exit codes verified: 0 evidence, 1 not, 2 usage error.

---

## Two new prompt rules

**9 — a count is only evidence if the thing counted is abnormal.** Cites her
18.8-vs-43.8 failure by name, requires her to state the rate under test, the base
rate, the ratio, and the fraction of eligible sites flagged. Points her at
`metric_check.py`.

**10 — say when a file would not parse.** Report it by name; never let it drop out
of a count silently. (This is how a 79 became a 67 in my own audit this morning.)

---

## Generalisation — does the care transfer, or did she memorise one bug?

New task she'd never seen, with five library-semantics traps the prompt never
mentions: `ast.arguments` has five separate parameter forms; decorators are
expressions not names; a `def` inside a string literal must not match.

**Gate passed on attempt 1. All seven checks correct.**

```
a = 7 params (posonly1 + args2 + vararg1 + kwonly2 + kwarg1)   PASS
c = 9 params                                                    PASS
m = 8 params (method)                                           PASS
b (1 param) correctly omitted                                   PASS
d (0 params) correctly omitted                                  PASS
"def fake(a,b,...)" inside a STRING not matched                 PASS
@functools.lru_cache(maxsize=None) rendered as source           PASS
```

Unprompted, she also:

- opened with a proper base-rate comparison — **rule 9 applied to a task that
  didn't ask for it**;
- reported unparseable files by name — **rule 10**, added an hour earlier and
  never mentioned in the task.

So it transfers. That is the answer to the open question from Round 2.

---

## A third correction, and it is mine again

My test asserted `def a(p1, /, x, y=1, *rest, k1, k2=2, **kw)` has **8**
parameters. It has **7**. ARIA said 7. I graded her wrong and had to check the
AST to find out I was the one who miscounted.

That is three times today my measurement was the broken thing: the timeout grep
(161 vs 2), the bare-except count (67 vs 79), and now this. Worth stating plainly,
because the whole point of the exercise is that claims get verified — and mine
have the same failure rate as hers.

---

## Contract probe — a false positive, found and fixed

The probe added in Round 2 blocked a **correct** program: the task said
`--max N`, where `N` is a placeholder, and the probe ran `--max N` literally,
getting `invalid int value: 'N'`. She was handed that "failure" twice and both
times returned the identical file — correctly, since nothing was wrong, though
she never said so either.

Fixed by distinguishing placeholders from literals:

- **placeholder** (`N`, `PATH`, all-caps, no comma, no digit) → only prove the
  flag *exists*
- **literal** (`A,B`, `8`, `results/report.html`) → check the value is accepted

Gate suite now **13/13**, including a case that must *not* be blocked.

---

## Where she stands

| | before today | now |
|---|---|---|
| Complete files, no stubs | fixed | holds |
| Model routing | fixed | holds |
| AST/library semantics | **confidently wrong** | 7/7 on unseen traps |
| Verifying her own output | **absent** | gate runs it, 5 checks |
| Interface contract drift | **undetected** | probed mechanically |
| Metric quality | **no discipline** | rule 9 + tool; applied unprompted |
| Unparseable files | **silently dropped** | rule 10; applied unprompted |

**Genuinely still open — one item.** The repair loop has never had to fix a real
failure. Both times the gate blocked her it was my false positive, and once the
probe was fixed she passed first try. So the "hand back the traceback, she
corrects it" path is built, wired and exercised, but not yet *proven* on a bug
that was actually hers. I'm not going to claim it works until it has.

ARIA is restarted; rules 9 and 10, the corrected probe and `metric_check.py` are
all live.
