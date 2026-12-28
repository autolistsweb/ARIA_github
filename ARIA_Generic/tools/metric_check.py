#!/usr/bin/env python3
"""metric_check.py — is a proposed code metric actually evidence of a defect?

WHY THIS EXISTS
---------------
On 07/08/2026 ARIA was asked to prove a defect existed across a 66,000-line
codebase "in a way that produces a number rather than an opinion". She
proposed: count the functions that have no try/except. That number would have
been enormous — and meaningless, because most functions in ANY codebase have
no try/except. It measures "code exists", not "code is broken".

A count only becomes evidence when the thing counted is ABNORMAL. So the test
is not "how many hits" but "how many hits COMPARED WITH ordinary code". This
tool runs a metric over the codebase under test AND over a control corpus of
well-reviewed code (the Python standard library by default), normalises both
to hits per 1,000 lines, and reports the ratio.

  ratio >= 3.0   the target is genuinely unusual -> the metric is evidence
  ratio 1.5-3.0  weak signal, worth reporting with the base rate attached
  ratio  < 1.5   the metric does not discriminate -> it is not evidence
  coverage > 40% of all candidate nodes -> the metric describes normality

BUILT-IN METRICS
----------------
  bare-except        `except:` with no exception type
  no-timeout         requests.*(...) with no timeout= argument
  func-no-try        functions containing no try/except  (ARIA's bad metric)
  broad-except       `except Exception:` / `except BaseException:`
  except-pass        an except handler whose entire body is `pass`
  mutable-default    def f(x=[]) / def f(x={}) / def f(x=set())
  global-statement   use of the `global` keyword

You can add your own without touching this file: --plugin my_metrics.py,
where that file defines  METRICS = {"name": (fn, candidate_fn_or_None)}  and
fn(tree, src) -> list[int] of line numbers.

USAGE
  metric_check.py TARGET_DIR --metric bare-except
  metric_check.py TARGET_DIR --metric func-no-try --control C:\\Python314\\Lib
  metric_check.py TARGET_DIR --all
  metric_check.py TARGET_DIR --metric no-timeout --json out.json --quiet

EXIT CODES
  0  the metric discriminates (ratio >= --min-ratio)
  1  the metric does not discriminate
  2  usage / input error
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import random
import sys
import sysconfig

__version__ = "1.0"

# ── metric implementations ──────────────────────────────────────────────
# Each returns the line numbers it flags. The optional second function
# returns the CANDIDATE population, so we can also report what fraction of
# the eligible nodes were flagged (coverage).


def _bare_except(tree, src):
    return [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.ExceptHandler) and n.type is None]


def _all_handlers(tree, src):
    return [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.ExceptHandler)]


def _broad_except(tree, src):
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.ExceptHandler) and isinstance(n.type, ast.Name) \
                and n.type.id in ("Exception", "BaseException"):
            out.append(n.lineno)
    return out


def _except_pass(tree, src):
    return [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.ExceptHandler)
            and len(n.body) == 1 and isinstance(n.body[0], ast.Pass)]


_NET_ATTRS = ("get", "post", "put", "delete", "request", "patch", "head")


def _no_timeout(tree, src):
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                and n.func.attr in _NET_ATTRS \
                and isinstance(n.func.value, ast.Name) \
                and n.func.value.id in ("requests", "session", "http", "s"):
            if not any(k.arg == "timeout" for k in n.keywords):
                out.append(n.lineno)
    return out


def _net_calls(tree, src):
    return [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr in _NET_ATTRS
            and isinstance(n.func.value, ast.Name)
            and n.func.value.id in ("requests", "session", "http", "s")]


_FUNC = (ast.FunctionDef, ast.AsyncFunctionDef)


def _func_no_try(tree, src):
    out = []
    for n in ast.walk(tree):
        if isinstance(n, _FUNC):
            if not any(isinstance(c, ast.Try) for c in ast.walk(n)):
                out.append(n.lineno)
    return out


def _all_funcs(tree, src):
    return [n.lineno for n in ast.walk(tree) if isinstance(n, _FUNC)]


def _mutable_default(tree, src):
    out = []
    for n in ast.walk(tree):
        if isinstance(n, _FUNC):
            for d in list(n.args.defaults) + [d for d in n.args.kw_defaults if d]:
                if isinstance(d, (ast.List, ast.Dict, ast.Set)):
                    out.append(d.lineno)
                elif isinstance(d, ast.Call) and isinstance(d.func, ast.Name) \
                        and d.func.id in ("list", "dict", "set"):
                    out.append(d.lineno)
    return out


def _global_stmt(tree, src):
    return [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Global)]


METRICS: dict[str, tuple] = {
    "bare-except":      (_bare_except,     _all_handlers),
    "broad-except":     (_broad_except,    _all_handlers),
    "except-pass":      (_except_pass,     _all_handlers),
    "no-timeout":       (_no_timeout,      _net_calls),
    "func-no-try":      (_func_no_try,     _all_funcs),
    "mutable-default":  (_mutable_default, _all_funcs),
    "global-statement": (_global_stmt,     None),
}


# ── corpus walking ──────────────────────────────────────────────────────
def _py_files(root, exclude, limit=None, seed=1):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in ("__pycache__", ".git", "node_modules",
                                    "site-packages", "test", "tests", "idlelib")]
        for f in filenames:
            if f.endswith(".py"):
                p = os.path.join(dirpath, f)
                if any(x.lower() in p.lower() for x in exclude):
                    continue
                out.append(p)
    out.sort()
    if limit and len(out) > limit:
        random.Random(seed).shuffle(out)
        out = sorted(out[:limit])
    return out


def measure(root, metric, exclude=(), limit=None, verbose=False):
    """-> dict with files, lines, hits, candidates, unparsed"""
    fn, cand_fn = METRICS[metric]
    files = _py_files(root, exclude, limit)
    lines = hits = cands = 0
    unparsed = []
    per_file = {}
    for p in files:
        try:
            src = open(p, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            # NOT silently skipped. A file the current interpreter cannot
            # parse would otherwise vanish from the count and quietly change
            # the answer -- exactly how a 79 became a 67 on 07/08/2026.
            unparsed.append(f"{os.path.relpath(p, root)}:{e.lineno} {e.msg}")
            continue
        n = src.count("\n") + 1
        lines += n
        got = fn(tree, src)
        if got:
            per_file[os.path.relpath(p, root)] = got
        hits += len(got)
        if cand_fn:
            cands += len(cand_fn(tree, src))
    return {"root": root, "files": len(files), "lines": lines, "hits": hits,
            "candidates": cands if cand_fn else None,
            "unparsed": unparsed, "per_file": per_file}


def per_kloc(m):
    return (m["hits"] * 1000.0 / m["lines"]) if m["lines"] else 0.0


def coverage(m):
    if not m["candidates"]:
        return None
    return m["hits"] / m["candidates"]


# ── reporting ───────────────────────────────────────────────────────────
def verdict(ratio, cov, min_ratio):
    """Two independent questions, and both matter:

      RATIO    is this codebase unusual compared with well-reviewed code?
      COVERAGE does the metric point at a few places, or at everything?

    High coverage with a LOW ratio means you are measuring normality — the
    metric is not evidence of anything. High coverage with a HIGH ratio is
    different: the codebase really is unusual, but the finding is a house
    style spanning hundreds of sites, not a bug list somebody can work
    through. Those two deserve different words, so they get them.
    """
    wide = cov is not None and cov > 0.40
    if ratio is None:
        return ("NO BASELINE",
                "the control corpus produced no hits at all, so there is no "
                "rate to compare against — pick a control that actually uses "
                "this construct before quoting the number")
    if ratio < 1.5:
        if wide:
            return ("NOT EVIDENCE",
                    f"flags {cov:.0%} of every eligible node at {ratio:.1f}x "
                    f"the normal rate — that is what ordinary code looks like")
        return ("NOT EVIDENCE",
                f"{ratio:.1f}x — indistinguishable from ordinary code")
    if wide:
        return ("SYSTEMIC",
                f"{ratio:.1f}x the normal rate, but it flags {cov:.0%} of "
                f"every eligible node — real, and a house-wide habit rather "
                f"than a list of sites anyone can go and fix")
    if ratio >= min_ratio:
        return ("EVIDENCE",
                f"{ratio:.1f}x the rate in well-reviewed code, and localised "
                f"to {cov:.0%} of eligible nodes" if cov is not None
                else f"{ratio:.1f}x the rate in well-reviewed code")
    return ("WEAK",
            f"only {ratio:.1f}x the normal rate — quote the base rate "
            f"beside it or the number will mislead")


def run_one(metric, target, control, args):
    t = measure(target, metric, args.exclude, None)
    c = measure(control, metric, args.exclude, args.control_files)
    tr, cr = per_kloc(t), per_kloc(c)
    ratio = (tr / cr) if cr > 0 else None
    cov = coverage(t)
    v, why = verdict(ratio, cov, args.min_ratio)
    return {"metric": metric, "target": t, "control": c,
            "target_per_kloc": tr, "control_per_kloc": cr,
            "ratio": ratio, "coverage": cov, "verdict": v, "why": why}


def print_report(r, quiet=False, show_hits=0):
    if quiet:
        return
    t, c = r["target"], r["control"]
    print(f"\n=== {r['metric']} ===")
    print(f"  target   {t['hits']:>7} hits  in {t['lines']:>8,} lines "
          f"({t['files']} files)   {r['target_per_kloc']:.2f} per 1k lines")
    print(f"  control  {c['hits']:>7} hits  in {c['lines']:>8,} lines "
          f"({c['files']} files)   {r['control_per_kloc']:.2f} per 1k lines")
    if r["ratio"] is not None:
        print(f"  ratio    {r['ratio']:.2f}x")
    if r["coverage"] is not None:
        print(f"  coverage {r['coverage']:.1%} of eligible nodes flagged")
    print(f"  VERDICT  {r['verdict']} — {r['why']}")
    if t["unparsed"]:
        print(f"  !! {len(t['unparsed'])} target file(s) would not parse under "
              f"Python {sys.version_info.major}.{sys.version_info.minor} and are "
              f"NOT in the count:")
        for u in t["unparsed"][:5]:
            print(f"       {u}")
    if show_hits:
        shown = 0
        for f, ls in sorted(t["per_file"].items(),
                            key=lambda kv: -len(kv[1])):
            for ln in ls:
                print(f"       {f}:{ln}")
                shown += 1
                if shown >= show_hits:
                    return


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="metric_check.py",
        description="Test whether a code metric is evidence of a defect or "
                    "just a description of ordinary Python.",
        epilog="A count is only evidence if the thing counted is abnormal.")
    ap.add_argument("TARGET", help="directory of the codebase under test")
    ap.add_argument("--metric", choices=sorted(METRICS),
                    help="which metric to test")
    ap.add_argument("--all", action="store_true",
                    help="test every built-in metric")
    ap.add_argument("--control", default=None,
                    help="control corpus (default: this Python's stdlib)")
    ap.add_argument("--control-files", type=int, default=400,
                    help="sample at most N control files (default 400)")
    ap.add_argument("--min-ratio", type=float, default=3.0,
                    help="ratio needed to call it evidence (default 3.0)")
    ap.add_argument("--exclude", action="append", default=[],
                    help="substring to exclude from paths (repeatable)")
    ap.add_argument("--show-hits", type=int, default=0,
                    help="print up to N target file:line hits")
    ap.add_argument("--json", dest="json_out", help="write results as JSON")
    ap.add_argument("--quiet", action="store_true", help="no stdout report")
    ap.add_argument("--plugin", help="python file defining extra METRICS")
    ap.add_argument("--version", action="version",
                    version=f"metric_check {__version__}")
    args = ap.parse_args(argv)

    if args.plugin:
        try:
            import importlib.util
            sp = importlib.util.spec_from_file_location("mc_plugin", args.plugin)
            mod = importlib.util.module_from_spec(sp)
            sp.loader.exec_module(mod)
            METRICS.update(getattr(mod, "METRICS", {}))
        except Exception as e:
            print(f"error: could not load plugin {args.plugin}: {e}",
                  file=sys.stderr)
            return 2

    if not os.path.isdir(args.TARGET):
        print(f"error: {args.TARGET} is not a directory", file=sys.stderr)
        return 2
    if not args.metric and not args.all:
        print("error: give --metric NAME or --all", file=sys.stderr)
        return 2

    control = args.control or sysconfig.get_paths()["stdlib"]
    if not os.path.isdir(control):
        print(f"error: control corpus {control} is not a directory",
              file=sys.stderr)
        return 2
    if os.path.abspath(control) == os.path.abspath(args.TARGET):
        print("error: control corpus and target are the same directory",
              file=sys.stderr)
        return 2

    names = sorted(METRICS) if args.all else [args.metric]
    results = []
    for name in names:
        r = run_one(name, args.TARGET, control, args)
        results.append(r)
        print_report(r, args.quiet, args.show_hits)

    if not args.quiet:
        print(f"\ncontrol corpus: {control}")
        print(f"{'metric':<18}{'target/kloc':>13}{'control/kloc':>14}"
              f"{'ratio':>9}   verdict")
        for r in results:
            rr = f"{r['ratio']:.2f}x" if r["ratio"] is not None else "n/a"
            print(f"{r['metric']:<18}{r['target_per_kloc']:>13.2f}"
                  f"{r['control_per_kloc']:>14.2f}{rr:>9}   {r['verdict']}")

    if args.json_out:
        slim = [{k: v for k, v in r.items() if k not in ("target", "control")}
                | {"target_hits": r["target"]["hits"],
                   "target_lines": r["target"]["lines"],
                   "target_unparsed": r["target"]["unparsed"],
                   "control_hits": r["control"]["hits"],
                   "control_lines": r["control"]["lines"]}
                for r in results]
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(slim, f, indent=2)

    return 0 if all(r["verdict"] == "EVIDENCE" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
