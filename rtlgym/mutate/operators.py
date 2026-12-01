"""Mutation operators for (System)Verilog.

Each operator scans comment-masked source text and returns Sites: a single
contiguous span to replace. One Site -> one single-fault mutant, so the
reverse diff is the minimal ground-truth fix.

These are lexical operators (regex + paren matching), which is enough for
code written in a consistent style. Swap to a pyslang AST later if needed.
"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Site:
    operator: str
    bug_class: str
    start: int
    end: int
    replacement: str
    note: str


VERIF_DEFINES = ("FORMAL", "RISCV_FORMAL", "SIMULATION")


def mask_comments(src: str) -> str:
    """Blank out comments and verification-only `ifdef blocks (FORMAL, RISCV_FORMAL,
    SIMULATION), preserving offsets and newlines, so operators never mutate them."""
    def blank(m):
        return re.sub(r"[^\n]", " ", m.group(0))
    s = re.sub(r"//[^\n]*|/\*.*?\*/", blank, src, flags=re.S)
    out, depth, i = [], 0, 0
    tok = re.compile(r"`(ifdef|ifndef)\s+(\w+)|`endif\b")
    for m in tok.finditer(s):
        if depth == 0:
            out.append(s[i:m.start()])
            i = m.start()
            if m.group(1) and m.group(2) in VERIF_DEFINES:
                depth = 1
            continue
        if m.group(1):
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                out.append(blank(re.match(r".*", s[i:m.end()], re.S)))
                i = m.end()
    out.append(s[i:] if depth == 0 else blank(re.match(r".*", s[i:], re.S)))
    return "".join(out)


def match_paren(s: str, i: int) -> int:
    """s[i] == '(' -> index of matching ')'."""
    depth = 0
    for j in range(i, len(s)):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                return j
    raise ValueError("unbalanced parentheses")


def _line_prefix(s, i):
    return s[s.rfind("\n", 0, i) + 1:i]


def _is_decl_line(s, i):
    return bool(re.match(r"\s*(input|output|inout|logic|wire|reg|localparam|parameter)\b",
                         _line_prefix(s, i)))


# ---------------------------------------------------------------- operators

def arith_swap(s):
    out = []
    for m in re.finditer(r"(?<=\s)([+\-])(?=\s)", s):
        if _is_decl_line(s, m.start()):
            continue
        r = "-" if m.group(1) == "+" else "+"
        out.append(Site("arith_swap", "operator", m.start(), m.end(), r, f"{m.group(1)} -> {r}"))
    return out


def logic_swap(s):
    table = {"&": ["|"], "|": ["&", "^"], "^": ["|"]}
    out = []
    for m in re.finditer(r"(?<=\s)([&|^])(?=\s)", s):
        for r in table[m.group(1)]:
            out.append(Site("logic_swap", "operator", m.start(), m.end(), r, f"{m.group(1)} -> {r}"))
    return out


def shift_swap(s):
    table = {"<<": [(">>", "shift")], ">>": [("<<", "shift"), (">>>", "signedness")],
             ">>>": [(">>", "signedness")], "<<<": [(">>>", "shift")]}
    out = []
    for m in re.finditer(r"(?<=\s)(<<<|>>>|<<|>>)(?=\s)", s):
        for r, cls in table[m.group(1)]:
            out.append(Site("shift_swap", cls, m.start(), m.end(), r, f"{m.group(1)} -> {r}"))
    return out


def rel_swap(s):
    table = {"<": ["<=", ">"], "<=": ["<"], ">": [">=", "<"], ">=": [">"],
             "==": ["!="], "!=": ["=="]}
    out = []
    for m in re.finditer(r"(?<=\s)(==|!=|<=|>=|<|>)(?=\s)", s):
        op = m.group(1)
        # '<=' at the start of a statement is a non-blocking assignment, not a compare
        # (outside any parentheses and no '=' earlier in the statement).
        if op == "<=":
            stmt = s[max(s.rfind(";", 0, m.start()), 0):m.start()]
            if stmt.count("(") == stmt.count(")") and not re.search(r"[^<>!=]=[^=]", stmt):
                continue
        for r in table[op]:
            out.append(Site("rel_swap", "compare", m.start(), m.end(), r, f"{op} -> {r}"))
    return out


def drop_signed(s):
    out = []
    for m in re.finditer(r"\$(signed|unsigned)\s*\(", s):
        close = match_paren(s, m.end() - 1)
        inner = s[m.end():close]
        out.append(Site("drop_signed", "signedness", m.start(), close + 1, inner,
                        f"${m.group(1)}({inner.strip()}) -> {inner.strip()}"))
    return out


def slice_off_by_one(s):
    out = []
    for m in re.finditer(r"(?<=[\w\]])\[(\d+):(\d+)\]", s):
        if _is_decl_line(s, m.start()):
            continue
        msb, lsb = int(m.group(1)), int(m.group(2))
        for nm in (msb - 1, msb + 1):
            if nm >= lsb:
                r = f"[{nm}:{lsb}]"
                out.append(Site("slice_off_by_one", "off_by_one", m.start(), m.end(), r,
                                f"{m.group(0)} -> {r}"))
    return out


_BASES = {"d": 10, "h": 16, "b": 2}


def _reset_spans(s):
    spans = []
    for m in re.finditer(r"\bif\s*\(\s*!?\s*(rst\w*|reset\w*|\w*rst_n\w*)\s*\)", s):
        stop = re.search(r"\belse\b", s[m.end():])
        spans.append((m.end(), m.end() + (stop.start() if stop else 400)))
    return spans


def const_off_by_one(s):
    out = []
    resets = _reset_spans(s)
    for m in re.finditer(r"(\d+)'([dDhHbB])([0-9a-fA-F_]+)", s):
        if any(a <= m.start() < b for a, b in resets):
            continue
        width, base, digits = int(m.group(1)), m.group(2).lower(), m.group(3).replace("_", "")
        val = int(digits, _BASES[base])
        in_param = "localparam" in _line_prefix(s, m.start()) or "parameter" in _line_prefix(s, m.start())
        cls = "decode" if in_param else "off_by_one"
        for nv in (val + 1, val - 1):
            if 0 <= nv < (1 << width):
                body = {10: str(nv), 16: format(nv, "x"), 2: format(nv, f"0{len(digits)}b")}[_BASES[base]]
                r = f"{width}'{m.group(2)}{body}"
                out.append(Site("const_off_by_one", cls, m.start(), m.end(), r, f"{m.group(0)} -> {r}"))
    return out


def invert_cond(s):
    out = []
    for m in re.finditer(r"\bif\s*\(", s):
        o = m.end() - 1
        c = match_paren(s, o)
        cond = s[o + 1:c]
        r = f"(!({cond}))"
        out.append(Site("invert_cond", "inverted_condition", o, c + 1, r, f"if ({cond.strip()}) -> if (!(...))"))
    return out


_CASE_ITEM = re.compile(r"^([ \t]*)((?!default\b)[\w'.]+(?:\s*,\s*[\w'.]+)*)\s*:\s*([^\n;]+;)[ \t]*$", re.M)


def case_swap(s):
    """Swap the bodies of two adjacent case items (wrong decode / wrong FSM transition)."""
    items = list(_CASE_ITEM.finditer(s))
    out = []
    for x, y in zip(items, items[1:]):
        between = s[x.end():y.start()]
        if between.strip():            # not adjacent lines of the same case
            continue
        bx, by = x.group(3), y.group(3)
        if bx.strip() == by.strip():
            continue
        start, end = x.start(3), y.end(3)
        r = by + s[x.end(3):y.start(3)] + bx
        out.append(Site("case_swap", "decode", start, end, r,
                        f"swap bodies of '{x.group(2)}' and '{y.group(2)}'"))
    return out


def wrong_reset(s):
    """Change a constant assigned inside a reset branch (sequential designs)."""
    out = []
    for start, region_end in _reset_spans(s):
        for c in re.finditer(r"<=\s*('0|'1|\d+'[dDhHbB][0-9a-fA-F_]+)", s[start:region_end]):
            a, b = start + c.start(1), start + c.end(1)
            tok = c.group(1)
            if tok in ("'0", "'1"):
                r = "'1" if tok == "'0" else "'0"
            else:
                w, base, d = re.match(r"(\d+)'([dDhHbB])(.+)", tok).groups()
                v = int(d.replace("_", ""), _BASES[base.lower()]) ^ 1
                body = {10: str(v), 16: format(v, "x"), 2: format(v, f"0{len(d)}b")}[_BASES[base.lower()]]
                r = f"{w}'{base}{body}"
            out.append(Site("wrong_reset", "reset", a, b, r, f"reset value {tok} -> {r}"))
    return out


def drop_negation(s):
    """Remove a bitwise/logical negation in an expression: ~x -> x, !x -> x."""
    out = []
    for m in re.finditer(r"(?<![!=<>~])([~!])(?!=)\s*(?=[\w({])", s):
        if re.search(r"\bif\s*\(\s*$", s[max(0, m.start() - 12):m.start()]):
            continue                     # if (!x) is covered by invert_cond
        out.append(Site("drop_negation", "inverted_condition", m.start(), m.end(), "",
                        f"drop '{m.group(1)}' at col {m.start() - s.rfind(chr(10), 0, m.start())}"))
    return out


_NBA = re.compile(r"(\w+)\s*<=\s*(\w+)\s*;")


def drop_sync_stage(s):
    """CDC: in a flop chain `a <= x; b <= a;`, bypass the first stage (`b <= x`)."""
    out = []
    for blk in re.finditer(r"always_ff\b.*?\bend\b(?=\s*(?:end|\n\s*\n|\s*assign|\s*always|\s*endmodule))", s, re.S):
        body = blk.group(0)
        nbas = {m.group(1): m for m in _NBA.finditer(body)}
        for lhs, m in nbas.items():
            src = m.group(2)
            if src in nbas and nbas[src].group(2) != lhs:
                rhs_start = blk.start() + m.start(2)
                out.append(Site("drop_sync_stage", "cdc", rhs_start, rhs_start + len(src),
                                nbas[src].group(2), f"{lhs} <= {src} -> {lhs} <= {nbas[src].group(2)}"))
    return out


CLOCKS = ("wclk", "rclk")


def clock_swap(s):
    """CDC: connect an instance clock port to the other clock domain."""
    out = []
    for m in re.finditer(r"\.(\w+)\s*\(\s*(" + "|".join(CLOCKS) + r")\s*\)", s):
        other = [c for c in CLOCKS if c != m.group(2)][0]
        a = m.start(2)
        out.append(Site("clock_swap", "cdc", a, a + len(m.group(2)), other,
                        f".{m.group(1)}({m.group(2)}) -> .{m.group(1)}({other})"))
    return out


OPERATORS = [arith_swap, logic_swap, shift_swap, rel_swap, drop_signed,
             slice_off_by_one, const_off_by_one, invert_cond, case_swap, wrong_reset,
             drop_negation, drop_sync_stage, clock_swap]
