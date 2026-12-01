from pathlib import Path

from rtlgym.harness import compile_sim, load_design, make_tb, run_sim, write_vectors
from rtlgym.mutate.engine import enumerate_mutants
from rtlgym.mutate.operators import OPERATORS, mask_comments, wrong_reset

ALU = Path(__file__).resolve().parents[1] / "designs/alu/rtl/alu.sv"


def test_mutants_are_single_site_and_unique():
    src = ALU.read_text()
    ms = enumerate_mutants(src)
    assert len(ms) >= 40
    assert len({m.text for m in ms}) == len(ms)
    for m in ms:
        assert 1 <= len(m.mut_lines) <= 2          # case_swap touches two lines
        assert m.text != src


def test_comments_are_never_mutated():
    src = "module m(input a, b, output y);\n// y = a + b;\nassign y = a & b;\nendmodule\n"
    ms = enumerate_mutants(src)
    assert ms and all("// y = a + b;" in m.text for m in ms)
    assert len(mask_comments(src)) == len(src)


def test_nonblocking_assign_is_not_a_compare():
    src = "always_ff @(posedge clk) begin q <= d; end\n"
    assert not [m for m in enumerate_mutants(src) if m.site.operator == "rel_swap"]


def test_wrong_reset_finds_reset_values():
    src = ("always_ff @(posedge clk) begin\n  if (!rst_n) begin q <= '0; cnt <= 4'd3; end\n"
           "  else q <= d;\nend\n")
    sites = wrong_reset(mask_comments(src))
    assert {s.replacement for s in sites} == {"'1", "4'd2"}


def test_nonce_blocks_spoofed_pass_even_without_lint(tmp_path):
    """Defense in depth: RTL that prints a fake pass line still fails."""
    d = load_design("alu")
    (tmp_path / "tb.v").write_text(make_tb(d))
    n = write_vectors(d, d.visible_vectors(), tmp_path / "v.hex")
    bad = ALU.read_text().replace("a + b", "a - b").replace(
        "endmodule", 'endmodule\nmodule s; initial $display("RTLGYM_RESULT none errors=0 total=30"); endmodule', 1)
    (tmp_path / "bad.sv").write_text(bad)
    ok, _ = compile_sim(tmp_path / "bad.sv", tmp_path / "tb.v", tmp_path / "s.vvp")
    assert ok
    errors, _ = run_sim(tmp_path / "s.vvp", tmp_path / "v.hex", n)
    assert errors != 0


FIFO = Path(__file__).resolve().parents[1] / "designs/async_fifo/rtl"


def test_cdc_operators_find_synchronizer_and_clock_sites():
    sync = enumerate_mutants((FIFO / "sync_2ff.sv").read_text())
    assert any(m.site.operator == "drop_sync_stage" and "q    <= d;" in m.text for m in sync)
    top = enumerate_mutants((FIFO / "async_fifo.sv").read_text())
    assert sum(m.site.operator == "clock_swap" for m in top) == 6


def test_cdc_lint_accepts_reference_and_rejects_dropped_stage(tmp_path):
    from rtlgym.cdc import check
    order = ["sync_2ff.sv", "wptr_full.sv", "rptr_empty.sv", "fifo_mem.sv", "async_fifo.sv"]
    ok, v = check([FIFO / f for f in order], "async_fifo", tmp_path)
    assert ok is True and v == []
    bad = tmp_path / "bad"
    bad.mkdir()
    for f in order:
        (bad / f).write_text((FIFO / f).read_text())
    (bad / "sync_2ff.sv").write_text((FIFO / "sync_2ff.sv").read_text().replace("q    <= meta;", "q    <= d;"))
    ok, v = check([bad / f for f in order], "async_fifo", tmp_path)
    assert ok is False and any("only one synchronizer flop" in x for x in v)
