"""Rewrite choicegraph specs so terms that alternatives repeat become `utilities: all:` terms.

    python benchmarks/activitysim/scripts/share_terms.py SPEC.yaml [SPEC.yaml ...]

Each spec and its coefficients CSV are rewritten in place; the rest of the spec file
(comments, prepare:, availability ...) is kept as written. A spec that already has
`all:` or `base:`, or writes its utilities with `for alt in`, is left alone. See
`share_terms` in examples/activitysim_mtc/asim_mtc/importer.py for which terms move.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import polars as pl
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "examples" / "activitysim_mtc"))
from asim_mtc import importer as imp  # noqa: E402


class _Literal(str):
    pass


yaml.add_representer(_Literal, lambda d, v: d.represent_scalar("tag:yaml.org,2002:str", v, style="|"))


def utilities_block(shared: imp.Shared) -> str:
    def lit(v: str, long: int = 100):
        return _Literal(v) if "\n" in v or len(v) > long else v

    body: dict = {}
    if shared.all:
        body["all"] = [lit(t, 10_000) for t in shared.all]  # one term per line, however long
    body.update({a: lit(u) for a, u in shared.utilities.items()})
    return yaml.dump({"utilities": body}, sort_keys=False, width=1000, allow_unicode=True)


def rewrite(path: Path) -> str:
    text = path.read_text()
    spec = yaml.safe_load(text)
    utils = spec.get("utilities")
    if (
        not isinstance(utils, dict)
        or len(utils) < 2
        or "alternatives_from" in spec
        or "base" in spec
        or "all" in utils
        or any(str(k).startswith("for ") for k in utils)
    ):
        return "left as is"
    csv = path.parent / spec["coefficients"]
    coefs = pl.read_csv(csv, schema_overrides={"index": pl.Utf8}).with_columns(pl.col("index").fill_null(""))
    keys = {str(a): a for a in utils}  # alternatives may be numbers in the YAML
    # every spec that reads this coefficients file counts when a coefficient is used elsewhere
    others = [
        q.read_text()
        for q in sorted(path.parent.glob("*.yaml"))
        if q != path and re.search(rf"(?m)^coefficients: {re.escape(spec['coefficients'])}\s*$", q.read_text())
    ]
    shared = imp.share_terms({str(a): str(u) for a, u in utils.items()}, coefs, "\n".join([text, *others]))
    shared.utilities = {keys[a]: u for a, u in shared.utilities.items()}
    if not shared.all:
        return "nothing to share"
    m = re.search(r"(?m)^utilities:\n(?:^(?:[ #].*)?\n)*", text)
    assert m, path
    text = text[: m.start()] + utilities_block(shared) + text[m.end() :]
    if shared.base:
        text = re.sub(r"(?m)^(coefficients: .*\n)", rf"\1base: {shared.base}\n", text, count=1)
    path.write_text(text)
    shared.coefficients.with_columns(pl.col("index").replace("", None)).write_csv(csv)
    return f"{len(shared.all)} shared terms, {coefs.height} -> {shared.coefficients.height} coefficient rows"


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(f"{arg}: {rewrite(Path(arg))}")
