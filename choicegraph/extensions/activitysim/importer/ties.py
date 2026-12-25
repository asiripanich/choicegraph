"""Which coefficients of an imported model are one number, and which ActivitySim holds fixed.

ActivitySim names a coefficient once and reads it in many cells of a spec (the same `coef_ivt` for several modes,
the same name for several segments of a template). Its `constrain` column marks a coefficient it does not estimate.
The import writes each cell of a coefficients CSV by itself, so this module records where each cell came from:

    name, index, alt   the cell, as the coefficients CSV writes it (alt is "" for a cell under `value`)
    source             ActivitySim's coefficient name ("" for a number written in the spec, or a row made here)
    held               ActivitySim does not estimate it: constrain T, a number, a segment the term leaves out

and writes `<model>.parameters.yaml`: a `parameters:` entry for each free coefficient that ties its cells (one
number), and a `fixed:` list of the cells that stay at their value. The block is `core.parameters`' format, ready for an
estimation to read, and the importer checks that every pattern picks exactly its cells before it writes the file.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import polars as pl

from ....core.parameters import groups as pick_groups
from ....core.parameters import parse as parse_parameters
from ....engine import _normalise_coefs

SCHEMA = {"name": pl.String, "index": pl.String, "alt": pl.String, "source": pl.String, "held": pl.Boolean}
HELD = {"t", "true", "1", "yes", "y"}  # a `constrain` cell that holds the coefficient
NEST = "nest "  # a nest's scale is named for the coefficients down its path: "nest coef_nest_a x coef_nest_b"
UNAVAILABLE = 999.0
SPECIAL = set("*?[]| {}")  # a character a row pattern reads for itself


class Coefficients(dict):
    """ActivitySim's coefficient name -> value, and the names its `constrain` column holds."""

    held: frozenset[str] = frozenset()


def read(path, frame: pl.DataFrame) -> Coefficients:
    """A coefficients file as a Coefficients: `frame` is the file read with every column as text."""
    out = Coefficients()
    names = [(n or "").strip() for n in frame["coefficient_name"].to_list()]
    values = frame["value"].to_list()
    out.update({n: float(v) for n, v in zip(names, values) if n})
    if "constrain" in frame.columns:
        flags = [str(c or "").strip().lower() for c in frame["constrain"].to_list()]
        out.held = frozenset(n for n, flag in zip(names, flags) if n and flag in HELD)
    return out


def empty() -> pl.DataFrame:
    return pl.DataFrame(schema=SCHEMA)


def records(rows: Iterable[tuple[str, str, str, str, bool]]) -> pl.DataFrame:
    return pl.DataFrame(list(rows), schema=SCHEMA, orient="row")


def held_cells(frame: pl.DataFrame) -> pl.DataFrame:
    """Every cell of a coefficients frame as a held cell with no source (rows the import adds that ActivitySim does
    not estimate: numbers a spec carries)."""
    out = []
    for r in frame.iter_rows(named=True):
        for column, value in r.items():
            if column not in ("name", "index") and value is not None:
                out.append((r["name"], r.get("index") or "", "" if column == "value" else column, "", True))
    return records(out)


def size_cells(frame: pl.DataFrame) -> pl.DataFrame:
    """The weights of a size term, a row for each segment and column of ActivitySim's destination_choice_size_terms.csv.
    That file holds none back, so each is a coefficient of its own, but for a 0: it says the column does not count."""
    rows = []
    for name, index, value in frame.select("name", pl.col("index").fill_null(""), "value").iter_rows():
        rows.append((name, index, "", _written(name, index, "") if index else name, value <= 0))
    return records([(n, i, a, "" if held else source, held) for n, i, a, source, held in rows])


def to_long(sources: pl.DataFrame, index_of: dict[str, str]) -> pl.DataFrame:
    """`sources` after location.to_long: a cell under the alternative column `c` is the cell indexed by index_of[c],
    and an index a name lacks gets a held 0."""
    out = []
    for r in sources.iter_rows(named=True):
        if r["alt"] in index_of:
            out.append((r["name"], index_of[r["alt"]], "", r["source"], r["held"]))
        elif r["alt"] == "":
            out.append((r["name"], r["index"], "", r["source"], r["held"]))
    have: dict[str, set] = {}
    for name, index, *_ in out:
        have.setdefault(name, set()).add(index)
    for name, seen in have.items():
        if seen != {""}:
            out += [(name, i, "", "", True) for i in dict.fromkeys(index_of.values()) if i not in seen]
    return records(out)


def rename_alts(sources: pl.DataFrame, rename: dict) -> pl.DataFrame:
    """`sources` after the alternatives' columns were renamed."""
    names = {str(a): str(b) for a, b in rename.items()}
    return sources.with_columns(pl.col("alt").replace(names))


def _written(name: str, index: str, alt: str) -> str:
    """A cell as a row pattern writes it: name[key/alternative]; name[] when the cell has no key."""
    keys = [k for k in (index, alt) if k]
    return f"{name}[{'/'.join(keys)}]"


@dataclass
class Block:
    entries: list[dict]  # the parameters: entries
    fixed: list[str]  # patterns of the cells held
    free: int  # cells that are free
    held: int
    names: int  # ActivitySim coefficients (and cells of no source) the entries tie
    cells: dict[str, list[tuple[str, str, str]]]  # each entry's cells, to check the patterns against
    kept: list[tuple[str, str, str]]  # the cells fixed: holds


def block(model: str, frame: pl.DataFrame, sources: pl.DataFrame) -> Block:
    """The parameters: entries and fixed: patterns of one model, whose coefficients are `frame` (a CSV as written)."""
    loaded = _normalise_coefs(frame)
    known = {(r["name"], r["index"], r["alt"]): (r["source"], r["held"]) for r in sources.iter_rows(named=True)}
    by_name: dict[str, int] = {}
    for name in loaded["name"].to_list():
        by_name[name] = by_name.get(name, 0) + 1
    tied: dict[str, list[tuple[str, str, str]]] = {}
    singles: list[tuple[str, str, str]] = []
    held: list[tuple[str, str, str]] = []
    for r in loaded.iter_rows(named=True):
        cell = (r["name"], r["index"], r["alt"])
        if abs(r["value"]) >= UNAVAILABLE:
            continue  # switches an alternative off: no parameter reads it
        source, is_held = known.get(cell, ("", True))  # a cell nothing recorded is not estimated
        if is_held:
            held.append(cell)
        elif source:
            tied.setdefault(source, []).append(cell)
        else:
            singles.append(cell)

    def written(cell: tuple[str, str, str]) -> str:
        """A cell as a pattern: its name alone when it is the name's only cell."""
        return cell[0] if by_name[cell[0]] == 1 else _written(*cell)

    def patterns(cells: list[tuple[str, str, str]]) -> list[str]:
        """The cells as patterns: a name alone when the cells are all those of the name."""
        out: list[str] = []
        names: dict[str, list] = {}
        for c in cells:
            names.setdefault(c[0], []).append(c)
        for name, those in names.items():
            if len(those) == by_name[name] and len(those) > 1:
                out.append(name)
            else:
                out += [written(c) for c in those]
        return out

    entries = [{"name": source, "rows": {model: patterns(cells)}, "group": "one"} for source, cells in tied.items()]
    cells = dict(tied)
    for c in singles:  # a cell of no source is an entry of its own, named for the cell
        name = _written(*c)
        while name in cells:  # a source named like a cell
            name += "_"
        cells[name] = [c]
        entries.append({"name": name, "rows": {model: [written(c)]}, "group": "one"})
    return Block(
        entries, patterns(held), len(singles) + sum(map(len, tied.values())), len(held), len(entries), cells, held
    )


def check(model: str, frame: pl.DataFrame, found: Block) -> list[str]:
    """What is wrong with a block, read back with core.parameters against the model's coefficients: a pattern that
    picks a cell it should not, or misses one. An empty list when every pattern picks exactly its cells. A model
    whose cells are all plain text (no `*`, `|` or brackets in a name, key or alternative) is not read back: each
    pattern is then its cell written out, and picks no other."""
    loaded = _normalise_coefs(frame)
    cells = list(zip(loaded["name"], loaded["index"], loaded["alt"]))
    if not any(set(part) & SPECIAL or (n == 2 and "/" in part) for cell in cells for n, part in enumerate(cell)):
        return []
    entries = [
        *found.entries,
        *([{"name": "fixed", "rows": {model: found.fixed}, "group": "one"}] if found.fixed else []),
    ]
    try:
        picked, _ = pick_groups(parse_parameters(entries, f"{model}.parameters"), {model: loaded})
    except Exception as exc:  # the block is ours: say what failed rather than write a wrong one
        return [str(exc).splitlines()[0]]
    problems = []
    want_cells = {**found.cells, "fixed": found.kept}
    for g in picked:
        got = {(c.name, c.index, c.alt) for c in g.cells}
        want = set(want_cells[g.name])
        if got != want:
            problems.append(f"{g.name}: its patterns pick {len(got)} cells, not {len(want)}")
    return problems


def text(model: str, source: str, found: Block) -> str:
    """`<model>.parameters.yaml`: the block, with a comment on what it is."""
    import yaml

    about = [
        "# parameters: one entry for each ActivitySim coefficient; its rows are the cells that coefficient fills, so they",
        "#   are one number (group: one). A coefficient that fills one cell is an entry of one cell.",
    ]
    if not found.entries:
        about = [
            "# parameters: is empty: ActivitySim's spec has the numbers themselves, or ActivitySim holds them all. To fit",
            "#   some, name them under parameters: in estimation.yaml, which takes the place of this file.",
        ]
    lines = [
        f"# Which coefficients of {model} are one number, read from ActivitySim's {source}.",
        *about,
        "# fixed: cells ActivitySim holds (constrain T), numbers its spec writes, terms a segment leaves out, and the 0s",
        "#   of a size term.",
        f"# {found.names} free coefficients fill {found.free} cells; {found.held} more cells are fixed.",
    ]
    body: dict = {"parameters": found.entries}
    if found.fixed:
        body["fixed"] = {model: found.fixed}
    return "\n".join(lines) + "\n" + yaml.dump(body, sort_keys=False, width=110, default_flow_style=None)


def write(
    folder, model: str, source: str, frame: pl.DataFrame, sources: pl.DataFrame
) -> tuple[Block | None, list[str]]:
    """Write `<model>.parameters.yaml` beside the spec. Returns the block, or None with the reasons when a pattern
    would pick another cell than its coefficient's (a wrong tie is worse than none)."""
    from pathlib import Path

    found = block(model, frame, sources)
    if not found.entries and not found.fixed:
        return None, []
    problems = check(model, frame, found)
    if problems:
        return None, [f"{model}: no parameters file, {problems[0]} ({len(problems)} problems)"]
    (Path(folder) / f"{model}.parameters.yaml").write_text(text(model, source, found))
    return found, []
