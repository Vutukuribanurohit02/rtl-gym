"""CI bug-triage bot: when a change breaks an RTL design, propose a fix that is *verified*.

    python3 -m rtlgym.triage --base origin/main                 # every design whose RTL changed
    python3 -m rtlgym.triage --design alu --base-dir /path/to/main/checkout
    python3 -m rtlgym.triage ... --comment results/triage/comment.md   # markdown for the PR

The base branch is the golden reference: the changed RTL must still pass the design's hidden
suite (expected values come from the base RTL) and be formally equivalent to it. This is a
functional-regression check for changes that should not alter behavior (refactors, timing or
area fixes, cleanup). A PR that changes behavior on purpose is flagged as such; label it and
skip the job, or update the base.

When the check fails, the bot:
  1. Reports the first mismatches from the simulation log.
  2. Ranks suspect lines: the lines the change touched come first (a regression lives in the diff).
  3. Searches for a repair and keeps only candidates that pass every test AND are proven
     equivalent to the base:
       - revert one changed hunk (keeps the rest of the change)
       - single-edit fixes on the changed lines, from RTL-Gym's 13 mutation operators
         (flip a comparison, +/-1 on a constant, swap an operator, ...)
       - optionally an LLM proposal (ANTHROPIC_API_KEY set; model via RTLGYM_TRIAGE_MODEL)
  4. Writes a markdown report with the verified fixes as diffs.
Exit code: 0 = no regression, 1 = regression found (with or without a verified fix), 2 = error.
"""
import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .harness import ROOT, build_tests, cdc_check, compile_rtl, equivalent, load_design, run_suite
from .mutate.engine import enumerate_mutants

OUT = ROOT / "results" / "triage"
MAX_CANDIDATES = 400


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def changed_designs(base):
    r = git("diff", "--name-only", f"{base}...HEAD")
    if r.returncode:
        r = git("diff", "--name-only", base)
    names = set()
    for f in r.stdout.split():
        m = re.match(r"designs/([^/]+)/", f)
        if m and (ROOT / "designs" / m.group(1) / "design.py").exists():
            names.add(m.group(1))
    return sorted(names)


def base_files(d, base=None, base_dir=None):
    out = {}
    for rel in d.RTL:
        if base_dir:
            p = Path(base_dir) / "designs" / d.NAME / rel
            if not p.exists():
                p = Path(base_dir) / rel
            out[rel] = p.read_text()
        else:
            r = git("show", f"{base}:designs/{d.NAME}/{rel}")
            if r.returncode:
                raise SystemExit(f"cannot read {rel} at {base}: {r.stderr.strip()}")
            out[rel] = r.stdout
    return out


class Checker:
    """Runs the design's suite (golden = base RTL) and the equivalence proof on candidate RTL."""

    def __init__(self, d, base_texts, work: Path):
        self.d, self.work = d, work
        self.ref = self._stage(base_texts, "ref")
        self.suite = build_tests(d, work, self.ref)
        self.n = 0

    def _stage(self, texts, tag):
        paths = []
        for rel in self.d.RTL:
            p = self.work / tag / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(texts[rel])
            paths.append(p)
        return paths

    def check(self, texts, prove=True):
        """dict(compiles, errors, log, equivalent, cdc_ok, ok)."""
        self.n += 1
        files = self._stage(texts, f"c{self.n}")
        r = {"compiles": False, "errors": None, "log": "", "equivalent": None, "cdc_ok": None, "ok": False}
        ok, log = compile_rtl(files, self.work / "tb.v", self.work / f"c{self.n}.vvp")
        if not ok:
            r["log"] = log
            return r
        r["compiles"] = True
        e1, l1 = run_suite(self.work / f"c{self.n}.vvp", self.suite["visible"])
        e2, l2 = run_suite(self.work / f"c{self.n}.vvp", self.suite["hidden"])
        r["errors"] = None if e1 is None or e2 is None else e1 + e2
        r["log"] = l1 or l2
        r["cdc_ok"], viol = cdc_check(self.d, files, self.work)
        if viol:
            r["log"] += "\nCDC: " + "; ".join(map(str, viol))[:600]
        if r["errors"] == 0 and r["cdc_ok"] is not False and prove:
            eq, elog = equivalent(self.d, self.ref, files, self.work, timeout=300)
            r["equivalent"] = eq
            if eq is False:
                r["log"] += "\nnot equivalent to the base design"
        r["ok"] = r["errors"] == 0 and r["cdc_ok"] is not False and (r["equivalent"] is True or not prove)
        return r


def hunks(base_text, new_text):
    """[(i1, i2, j1, j2)] line ranges (0-based, end-exclusive) where new differs from base."""
    sm = difflib.SequenceMatcher(a=base_text.splitlines(), b=new_text.splitlines(), autojunk=False)
    return [(i1, i2, j1, j2) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal"]


def revert_hunk(base_text, new_text, h):
    a, b = base_text.splitlines(), new_text.splitlines()
    i1, i2, j1, j2 = h
    return "\n".join(b[:j1] + a[i1:i2] + b[j2:]) + "\n"


def diff(rel, old, new):
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"a/{rel}", f"b/{rel}", n=2))


def llm_candidate(log, texts, model):
    try:
        import anthropic
        from .m4 import SYSTEM, parse, user_prompt
    except Exception:
        return None
    msg = anthropic.Anthropic().messages.create(model=model, max_tokens=512, system=SYSTEM,
                                                messages=[{"role": "user", "content": user_prompt(log, texts)}])
    p = parse("".join(b.text for b in msg.content if b.type == "text"))
    if not p or p["file"] not in texts:
        return None
    lines = texts[p["file"]].splitlines()
    if not 1 <= p["line"] <= len(lines):
        return None
    indent = re.match(r"\s*", lines[p["line"] - 1]).group(0)
    lines[p["line"] - 1] = indent + p["fix"].strip()
    return p["file"], "\n".join(lines) + "\n"


def triage(name, base=None, base_dir=None, use_llm=None, budget_s=900, new_dir=None):
    d = load_design(name)
    t0 = time.time()
    base_t = base_files(d, base, base_dir)
    new_root = Path(new_dir) / "designs" / name if new_dir else d.DIR
    new_t = {rel: (new_root / rel).read_text() for rel in d.RTL}
    changed = {rel: hunks(base_t[rel], new_t[rel]) for rel in d.RTL if base_t[rel] != new_t[rel]}
    rep = {"design": name, "changed_files": sorted(changed), "status": None, "fixes": [], "suspects": [],
           "log": "", "candidates_tried": 0}
    if not changed:
        rep["status"] = "unchanged"
        return rep
    with tempfile.TemporaryDirectory(prefix="rtlgym_triage_") as tmp:
        ck = Checker(d, base_t, Path(tmp))
        cur = ck.check(new_t)
        rep["log"] = cur["log"]
        if cur["ok"]:
            rep["status"] = "pass"
            return rep
        if cur["compiles"] and cur["errors"] == 0 and cur["cdc_ok"] is not False and cur["equivalent"] is None:
            rep["status"] = "pass_unproven"            # tests pass, proof inconclusive/timeout
            return rep
        rep["status"] = ("compile_error" if not cur["compiles"] else
                         "cdc_violation" if cur["errors"] == 0 and cur["cdc_ok"] is False else "regression")
        # suspects: changed lines (in the new file), in order
        for rel, hs in changed.items():
            for i1, i2, j1, j2 in hs:
                for j in range(j1, max(j2, j1 + 1)):
                    line = new_t[rel].splitlines()[j] if j < len(new_t[rel].splitlines()) else ""
                    rep["suspects"].append({"file": rel, "line": j + 1, "text": line.strip()})
        cands = []
        whole = sum(len(hs) for hs in changed.values()) == 1
        for rel, hs in changed.items():                              # 1) revert one hunk
            for h in hs:
                cands.append(("revert this change" if whole else "revert hunk", rel,
                              revert_hunk(base_t[rel], new_t[rel], h), h[2] + 1))
        for rel, hs in changed.items():                              # 2) single edits on changed lines
            lines = {j + 1 for _, _, j1, j2 in hs for j in range(j1, max(j2, j1 + 1))}
            for m in enumerate_mutants(new_t[rel]):
                if m.line in lines:
                    cands.append((f"edit ({m.site.operator}: {m.site.note})" if hasattr(m.site, "operator")
                                  else "single edit", rel, m.text, m.line))
        if use_llm and os.environ.get("ANTHROPIC_API_KEY"):           # 3) optional LLM proposal
            try:
                c = llm_candidate(cur["log"], new_t, use_llm)
                if c:
                    cands.insert(0, ("LLM proposal", c[0], c[1], None))
            except Exception as e:
                rep["llm_error"] = f"{type(e).__name__}: {e}"[:200]
        seen = set()
        for kind, rel, text, line in cands[:MAX_CANDIDATES]:
            if time.time() - t0 > budget_s:
                rep["budget_exhausted"] = True
                break
            if (rel, text) in seen or text == new_t[rel]:
                continue
            seen.add((rel, text))
            rep["candidates_tried"] += 1
            r = ck.check({**new_t, rel: text})
            if r["ok"]:
                rep["fixes"].append({"kind": kind, "file": rel, "line": line, "diff": diff(rel, new_t[rel], text),
                                     "changed_lines": sum(1 for l in difflib.ndiff(new_t[rel].splitlines(),
                                                                                     text.splitlines())
                                                          if l[:1] in "+-")})
                if len(rep["fixes"]) >= 3:
                    break
        rep["fixes"].sort(key=lambda f: (f["kind"].startswith("revert"), f["changed_lines"]))
        fixed_at = {(f["file"], f["line"]) for f in rep["fixes"]}          # lines a verified fix touches first
        rep["suspects"].sort(key=lambda x: (x["file"], x["line"]) not in fixed_at)
    rep["seconds"] = round(time.time() - t0, 1)
    return rep


ICON = {"pass": "✅", "pass_unproven": "🟡", "unchanged": "➖", "regression": "❌", "compile_error": "❌",
        "cdc_violation": "❌"}
WHAT = {"pass": "no functional change: hidden tests pass and the change is **proven equivalent** to the base",
        "pass_unproven": "hidden tests pass; the equivalence proof was inconclusive within the time limit",
        "unchanged": "RTL unchanged", "regression": "**functional regression**: the change alters behavior",
        "compile_error": "**does not compile** with the design's testbench",
        "cdc_violation": "**clock-domain-crossing violation**: simulation passes (it has no metastability), "
                         "but a crossing no longer goes through a 2-flop synchronizer"}


def markdown(reps, base):
    out = ["## RTL-Gym triage", "", f"Golden reference: `{base}`. Each changed design is re-run against its hidden "
           "suite and checked for formal equivalence with the base.", ""]
    for r in reps:
        out.append(f"### {ICON.get(r['status'], '')} `{r['design']}`: {WHAT.get(r['status'], r['status'])}")
        if r["status"] in ("regression", "compile_error", "cdc_violation"):
            keep = [l for l in r["log"].strip().splitlines()
                    if not l.startswith("RTLGYM_RESULT") and "$finish called" not in l]
            first = "\n".join(keep[:8])
            out += ["", "<details><summary>First failures</summary>", "", "```", first[:2000], "```", "</details>", ""]
            if r["fixes"]:
                out.append(f"**Verified fix** (passes every test and is proven equivalent to the base; "
                           f"{r['candidates_tried']} candidates tried):")
                for f in r["fixes"][:2]:
                    out += ["", f"*{f['kind']}*, `{f['file']}`" + (f" line {f['line']}" if f["line"] else ""),
                            "```diff", f["diff"].rstrip(), "```"]
            else:
                out.append(f"No single-edit or single-hunk fix restores equivalence ({r['candidates_tried']} "
                           "candidates tried). Suspect lines, from the diff:")
                out += [f"- `{s['file']}:{s['line']}` `{s['text'][:100]}`" for s in r["suspects"][:8]]
            out.append("")
            out.append("If this behavior change is intended, update the base design and its spec.")
        out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--design", nargs="*", help="design names (default: every design whose files changed)")
    ap.add_argument("--base", default="origin/main", help="git ref of the golden RTL")
    ap.add_argument("--base-dir", help="a checkout of the golden RTL instead of a git ref")
    ap.add_argument("--new-dir", help="a checkout holding the changed designs (default: this repo)")
    ap.add_argument("--comment", help="write the PR comment markdown here")
    ap.add_argument("--llm", default=os.environ.get("RTLGYM_TRIAGE_MODEL"),
                    help="model for an extra LLM fix proposal (needs ANTHROPIC_API_KEY)")
    ap.add_argument("--budget", type=int, default=900, help="seconds per design for the fix search")
    a = ap.parse_args(argv)
    names = a.design or ([] if a.base_dir else changed_designs(a.base))
    if not names:
        print("no changed designs")
        return 0
    reps = []
    for n in names:
        r = triage(n, a.base, a.base_dir, a.llm, a.budget, a.new_dir)
        reps.append(r)
        print(f"{n}: {r['status']}" + (f", {len(r['fixes'])} verified fix(es) from {r['candidates_tried']} candidates"
                                         if r["status"] in ("regression", "cdc_violation") else ""))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(reps, indent=1))
    md = markdown(reps, a.base_dir or a.base)
    (OUT / "comment.md").write_text(md)
    if a.comment:
        Path(a.comment).write_text(md)
    print(f"-> {(OUT / 'comment.md').relative_to(ROOT)}")
    return 1 if any(r["status"] in ("regression", "compile_error", "cdc_violation") for r in reps) else 0


if __name__ == "__main__":
    sys.exit(main())
