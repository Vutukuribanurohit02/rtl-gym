"""Pruned prompts keep original line numbers, so a predicted line maps onto the real file."""
from rtlgym.prune import parse, render


def test_parse_render_keeps_line_numbers():
    src = "\n".join(f"  stmt_{i};" for i in range(1, 21))
    user = "FAILING LOG:\nMISMATCH x\n\nSOURCE:\n=== rtl/a.sv ===\n" + \
        "\n".join(f"{i:4d}| {l}" for i, l in enumerate(src.splitlines(), 1))
    log, files = parse({"messages": [{}, {"content": user}]})
    assert log == "MISMATCH x" and files["rtl/a.sv"].splitlines()[6] == "  stmt_7;"
    out = render(files, {"rtl/a.sv": {7, 8, 15}})
    assert "   7|   stmt_7;" in out and "  15|   stmt_15;" in out and "   9|" not in out
    assert out.count("...") == 3          # before 7, between 8 and 15, after 15
