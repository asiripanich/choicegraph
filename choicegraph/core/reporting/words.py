"""Numbers, lines and tables as the answers of choicegraph print them."""

from __future__ import annotations


def count(n: float) -> str:
    return f"{n:,.0f}" if abs(n - round(n)) < 1e-6 or n >= 100 else f"{n:,.1f}"


def percent(p: float) -> str:
    """16%, 1.6% below 10, two digits below 1."""
    shown = 100 * p
    if shown >= 99.95:
        return "100%"
    if shown >= 99:
        return f"{shown:.1f}%"
    return (
        f"{shown:.0f}%"
        if shown >= 9.95
        else f"{shown:.1f}%"
        if shown >= 1
        else f"{shown:.2g}%"
        if shown >= 0.001
        else "almost 0%"
    )


def rows_of(pairs: list[tuple[str, str]]) -> str:
    """Lines under each other: a heading, then what it says."""
    wide = max((len(head) for head, _ in pairs), default=0)
    return "\n".join(f"  {head:{wide}}   {said}" for head, said in pairs)


def table(heads: list[list[str]], rows: list[list[str]], rules: tuple[int, ...] = ()) -> str:
    """Columns under their headings, the first to the left and the others to the right; a blank line before each of
    `rules`."""
    wide = [max(len(row[i]) for row in [*heads, *rows]) for i in range(len(rows[0]))]
    lines = ["  ".join([row[0].ljust(wide[0]), *(c.rjust(w + 1) for c, w in zip(row[1:], wide[1:]))]) for row in heads]
    lines.append("")
    for i, row in enumerate(rows):
        lines += [""] if i in rules else []
        lines.append("  ".join([row[0].ljust(wide[0]), *(c.rjust(w + 1) for c, w in zip(row[1:], wide[1:]))]))
    return "\n".join(line.rstrip() for line in lines)
