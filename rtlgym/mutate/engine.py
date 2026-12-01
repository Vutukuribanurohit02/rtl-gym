"""Enumerate single-fault mutants of a source file."""
import difflib
import hashlib
from dataclasses import dataclass

from .operators import OPERATORS, Site, mask_comments


@dataclass
class Mutant:
    mid: str
    site: Site
    text: str
    line: int              # 1-based line of the first changed character
    orig_lines: list
    mut_lines: list

    def fix_diff(self, path: str) -> str:
        """Unified diff that turns the mutant back into the reference."""
        return "".join(difflib.unified_diff(
            self.text.splitlines(True), self.ref_text.splitlines(True),
            f"a/{path}", f"b/{path}", n=1))


def enumerate_mutants(src: str, operators=OPERATORS):
    masked = mask_comments(src)
    seen = {hashlib.sha1(src.encode()).hexdigest()}
    mutants = []
    for op in operators:
        for site in op(masked):
            text = src[:site.start] + site.replacement + src[site.end:]
            h = hashlib.sha1(text.encode()).hexdigest()
            if h in seen:
                continue
            seen.add(h)
            line = src.count("\n", 0, site.start) + 1
            o, m = src.splitlines(), text.splitlines()
            changed = [i for i, (x, y) in enumerate(zip(o, m)) if x != y]
            mut = Mutant(h[:10], site, text, line,
                         [o[i] for i in changed], [m[i] for i in changed])
            mut.ref_text = src
            mutants.append(mut)
    return mutants
