"""Bring-your-own-design: rtlgym.init onboards a combinational design and a clocked
multi-file design (active-high reset); the reference passes its own suite and is
self-equivalent; a mutant is caught."""
import shutil
from pathlib import Path

import pytest

from rtlgym import init
from rtlgym.harness import ROOT, build_tests, compile_rtl, load_design, run_suite

EX = ROOT / "examples" / "byod"


@pytest.mark.parametrize("name,src,extra", [
    ("zz_test_prio_enc", "prio_enc", []),
    ("zz_test_pwm_gen", "pwm_gen", ["--cycles", "4000", "--reset-every", "4000"]),
])
def test_init_and_catch_bug(name, src, extra, tmp_path):
    dest = ROOT / "designs" / name
    try:
        init.main(["--name", name, "--rtl", str(EX / src), "--spec", str(EX / src / "SPEC.md"), "--force"] + extra)
        d = load_design(name)
        assert d.KIND == "trace" and d.EQUIV == "bmc"
        if src == "pwm_gen":
            assert (d.CLK, d.RST, d.RST_ACTIVE) == ("clk", "rst", "high")
        else:
            assert d.CLK is None and d.RST is None
        ref = [d.DIR / r for r in d.RTL]
        suite = build_tests(d, tmp_path, ref)
        # inject a bug: flip the first comparison or reset value and expect the hidden suite to catch it
        bug = tmp_path / "bug"
        bug.mkdir()
        files = []
        for p in ref:
            t = p.read_text()
            if p.name == f"{src}.sv":
                t = t.replace("idx   = i[2:0];", "idx   = 3'd0;") if src == "prio_enc" else t.replace("cnt < duty_q", "cnt <= duty_q")
            (bug / p.name).write_text(t)
            files.append(bug / p.name)
        ok, log = compile_rtl(files, tmp_path / "tb.v", tmp_path / "b.vvp")
        assert ok, log
        err, _ = run_suite(tmp_path / "b.vvp", suite["hidden"])
        assert err and err > 0
    finally:
        shutil.rmtree(dest, ignore_errors=True)
