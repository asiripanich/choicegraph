"""For tests that say what each alternative's utility is: the same model as one list
of terms, each term that only some alternatives have multiplied by a 0/1 attribute."""

import ast
import re


def per_alternative(utilities: dict, attributes: dict | None = None) -> dict:
    """{"utilities": [...], "attributes": {...}} from {alternative: [terms]}."""
    alts = [str(a) for a in utilities]
    have: dict[str, list[str]] = {}
    for alt, terms in utilities.items():
        for term in terms:
            if str(term).strip() not in ("0", "0.0"):
                have.setdefault(" ".join(str(term).split()), []).append(str(alt))
    out, attrs = [], dict(attributes or {})
    for term, those in have.items():
        if len(those) == len(alts):
            out.append(term)
            continue
        name = "is_" + "_".join(re.sub(r"\W", "", a) for a in those)
        for a in those:
            attrs[a] = {**attrs.get(a, {}), name: 1}
        node = ast.parse(term, mode="eval").body
        minus = isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
        body = ast.unparse(node.operand) if minus else term
        if isinstance(node.operand if minus else node, ast.BoolOp | ast.Compare):
            body = f"({body})"
        out.append(f"{'-' if minus else ''}{name} * {body}")
    return {"utilities": out or [0], **({"attributes": attrs} if attrs else {})}
