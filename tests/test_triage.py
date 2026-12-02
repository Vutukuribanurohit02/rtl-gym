"""Triage bot: an unchanged design passes; a broken one is caught and gets a verified fix."""
import shutil
from pathlib import Path

from rtlgym import triage
from rtlgym.harness import ROOT


def _change(tmp_path, edit):
    """A copy of the ALU with `edit` applied, standing in for a PR's version of the design."""
    new = tmp_path / "pr"
    shutil.copytree(ROOT / "designs" / "alu", new / "designs" / "alu")
    p = new / "designs" / "alu" / "rtl" / "alu.sv"
    p.write_text(edit(p.read_text()))
    return new


def test_equivalent_refactor_passes(tmp_path):
    new = _change(tmp_path, lambda s: s.replace("shamt", "sh_amt"))          # rename only
    r = triage.triage("alu", base_dir=ROOT, new_dir=new)
    assert r["status"] == "pass"


def test_regression_gets_verified_fix(tmp_path):
    new = _change(tmp_path, lambda s: s.replace("shamt", "sh_amt")
                  .replace("($signed(a) < $signed(b))", "($signed(a) <= $signed(b))"))
    r = triage.triage("alu", base_dir=ROOT, new_dir=new, budget_s=300)
    assert r["status"] == "regression"
    assert r["fixes"] and "+            ALU_SLT:  result = {{(WIDTH-1){1'b0}}, ($signed(a) < $signed(b))};" in r["fixes"][0]["diff"]
    assert r["suspects"][0]["line"] == 39
