"""Four simulated pull requests, triaged by the bot; the PR comments land in examples/triage/.

    python3 examples/triage/run_demo.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rtlgym import triage  # noqa: E402

PRS = {
    "1_refactor_ok": ("alu", "rename shamt -> sh_amt (no behavior change)",
                      [("rtl/alu.sv", "shamt", "sh_amt")]),
    "2_alu_rewrite_bug": ("alu", "rewrite SLT without a signed compare; the sign test is inverted",
                          [("rtl/alu.sv", "shamt", "sh_amt"),
                           ("rtl/alu.sv", "($signed(a) < $signed(b))",
                            "((a[WIDTH-1] == b[WIDTH-1]) ? a[WIDTH-1] : (a < b))")]),
    "3_fifo_sync_stage": ("async_fifo", "save a cycle of latency by dropping the synchronizer's meta stage",
                          [("rtl/sync_2ff.sv", "q    <= meta;", "q    <= d;")]),
    "4_cpu_decoder": ("rv32i_cpu", "typo in the JALR opcode constant",
                      [("rtl/decoder.sv", "OP_JALR   = 7'b1100111", "OP_JALR   = 7'b1100110")]),
}

out = Path(__file__).parent
for tag, (design, title, edits) in PRS.items():
    with tempfile.TemporaryDirectory() as t:
        pr = Path(t)
        shutil.copytree(ROOT / "designs" / design, pr / "designs" / design)
        for rel, old, new in edits:
            p = pr / "designs" / design / rel
            text = p.read_text()
            assert old in text, (tag, old)
            p.write_text(text.replace(old, new))
        r = triage.triage(design, base_dir=ROOT, new_dir=pr, budget_s=900)
    md = triage.markdown([r], "main").replace("## RTL-Gym triage", f"## RTL-Gym triage: PR \"{title}\"")
    (out / f"{tag}.md").write_text(md)
    print(f"{tag:22s} {design:11s} {r['status']:14s} fixes={len(r['fixes'])} tried={r['candidates_tried']} "
          f"{r.get('seconds', 0)}s")
