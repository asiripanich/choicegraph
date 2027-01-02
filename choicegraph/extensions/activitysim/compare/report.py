"""What `choicegraph compare activitysim` prints, and the files it writes.

compare-activitysim/
  differences.csv   a row for each choice that differs: the model, the table and id of the chooser, its household,
                    both choices, the probability our model gives each, the draw, how far the draw lies from the
                    edge of ActivitySim's choice, whether that is rounding, and the known fault of ActivitySim's it
                    comes from; and a row for each tour, trip or other row that one side alone made
  columns.csv       a row for each value that differs in a column that both sides have, with the known fault of
                    ActivitySim's it comes from
  report.json       what is printed, for the app and other programs: `as_dict`
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import polars as pl

from ....core.reporting.colour import bare, mark
from ....core.reporting.text_format import left, right
from .comparison_results import CHOICE_SCHEMA, ColumnFound, Comparison, ModelFound

FOLDER, REPORT = "compare-activitysim", "report.json"
COLUMNS, VALUES = 10, 3  # columns that the screen shows, and differing rows of each
FEW = 100  # choices that are the same and still say little of a model
TERM = 60  # characters of a term that the utilities of --model show
FIRST = 10  # choices of a model, and rows of a column, that differ in report.json


def lines(found: Comparison, folder: Path) -> list[str]:
    """The report, the answer first, with marks (core.reporting.colour). folder: where `write` puts the files."""
    out = _answer(found)
    if found.other_numbers:
        out += [
            "",
            f"Nearly every choice differs, so ActivitySim probably drew other random numbers than those of base seed "
            f"{found.base_seed}: look for rng_base_seed in the settings.yaml of its run and give it with --base-seed.",
        ]
    if table := _table(found.models):
        out += ["", *table]
    if few := [f"{m.step} ({m.choices})" for m in _few(found)]:
        out += ["", f"Few choices to go by, compare more households to be sure of: {', '.join(few)}"]
    if found.lost:
        out += [
            "",
            mark("strong", "To look into, as the project keeps them from being compared:"),
            *_reasons(found.lost),
        ]
    if found.order:
        out += [
            "",
            mark("strong", "Run in another order than ActivitySim's:"),
            *(f"  {line}" for line in found.order[:COLUMNS]),
        ]
        out += [f"  and {len(found.order) - COLUMNS} more"] if len(found.order) > COLUMNS else []
    if differ := _differ([m for m in found.models if m.differs]):
        out += ["", *differ]
    for name, why in found.failed.items():
        out += ["", f"{mark('bad', name)} could not run from ActivitySim's tables: {why}"]
    if found.columns:
        out += ["", mark("strong", "Columns that differ:"), *_columns(found.columns)]
    for step, who, terms in found.explained:
        out += ["", *_utilities(next(m for m in found.models if m.step == step), who, terms)]
    if found.left_out:
        out += ["", mark("strong", "Not compared:"), *_reasons(found.left_out)]
    files = {
        "differences.csv": any(m.differ.height or m.rows_alone for m in found.models),
        "columns.csv": found.columns,
    }
    if any(files.values()):
        out += [
            "",
            "All differences: " + ", ".join(mark("next", str(folder / name)) for name, has in files.items() if has),
        ]
    return out


def _reasons(why: dict[str, list[str]]) -> list[str]:
    return [f"  {', '.join(names)}: {reason}" for reason, names in why.items()]


def _few(found: Comparison) -> list[ModelFound]:
    return [m for m in found.models if 0 < m.choices < FEW and not m.differs]


def write(found: Comparison, folder: Path, about: Mapping[str, Any] | None = None) -> None:
    """The files. They have no rows where nothing differs, so that none of an earlier comparison stays behind. about: what
    report.json says of the comparison itself."""
    folder.mkdir(parents=True, exist_ok=True)
    choices = [pl.DataFrame(schema={"model": pl.String, **CHOICE_SCHEMA})]
    for m in found.models:
        for part in (m.differ, *(_alone(name, rows) for name, rows in m.rows_alone.items())):
            choices.append(part.select(pl.lit(m.step).alias("model"), pl.all()))
    pl.concat(choices, how="diagonal").write_csv(folder / "differences.csv")
    names = ("after", "table", "column", "id", "activitysim", "choicegraph", "known_fault")
    values = [pl.DataFrame(schema=dict.fromkeys(names, pl.String))]
    for c in found.columns:
        where = [pl.lit(v).alias(n) for n, v in zip(names, (c.step, c.table, c.column))]
        values.append(c.differ.select(*where, pl.first().alias("id"), *names[4:]).cast(pl.String))
    pl.concat(values).write_csv(folder / "columns.csv")
    said = json.dumps({**(about or {}), **as_dict(found)}, indent=1)
    (folder / REPORT).write_text(said + "\n", encoding="utf-8")


def as_dict(found: Comparison) -> dict:
    """The report as JSON: the counts, each model with its notes and its first choices that differ, what else differs, and
    what was not compared. verdict: `same`, `known` where all that differs is a fault of ActivitySim's own, else `look`."""
    choosing, same = _choosing(found)
    return {
        "households": found.households,
        "base_seed": found.base_seed,
        "verdict": "look" if found.unexplained else "known" if found.differs else "same",
        "other_numbers": found.other_numbers,
        "same": same,
        "of": len(choosing) + len(found.failed),
        "asked": len(found.asked),
        "not_compared": len(found.not_compared),
        "columns": found.columns_compared,
        "columns_differ": _columns_differ(found),
        "models": [_model(m) for m in found.models],
        "failed": [{"model": name, "why": why} for name, why in found.failed.items()],
        "lost": [{"why": why, "names": names} for why, names in found.lost.items()],
        "order": found.order,
        "few": [m.step for m in _few(found)],
        "differing_columns": [
            {
                "column": f"{c.table}.{c.column}",
                "after": c.step,
                "rows": c.rows,
                "differ": c.differ.height,
                "first": [[i, _value(a), _value(b)] for i, a, b, _ in c.differ.head(VALUES).rows()],
                "known": [[r["count"], r["known_fault"]] for r in _known(c.differ).iter_rows(named=True)],
            }
            for c in found.columns
        ],
        "explained": [
            _explained(next(m for m in found.models if m.step == step), who, terms)
            for step, who, terms in found.explained
        ],
        "left_out": [{"why": why, "names": names} for why, names in found.left_out.items()],
    }


def _model(m: ModelFound) -> dict:
    differ = m.differ.filter(~pl.col("rounding"))
    chose = bool(m.choices or m.rows_alone or m.uneven or not m.compared)
    return {
        "model": m.step,
        "steps": m.models,  # the project's
        "choices": m.choices if m.compared and chose else None,
        "differ": m.faults if chose else None,
        "logsums_off": m.logsum,
        "says": "look" if m.unexplained else "known" if m.differs else "same" if m.compared else "partly",
        "notes": _notes(m),
        "first": [
            {
                "who": _who(r),
                "household": r["household"],
                "activitysim": _choice(r["activitysim"]),
                "choicegraph": _choice(r["choicegraph"]),
                "chance": _number(r["p_activitysim"]),
                "known": r["known_fault"],
            }
            for r in differ.head(FIRST).iter_rows(named=True)
        ],
    }


def _explained(m: ModelFound, who: int, why: pl.DataFrame) -> dict:
    """The terms of our utilities of both sides' choices, for one chooser."""
    r = m.differ.filter(pl.col("id") == who).row(0, named=True)
    numbers = {name: _number(r[name]) for name in ("p_activitysim", "p_choicegraph", "draw", "distance")}
    options = [
        {
            "option": name,
            "terms": [
                {"term": t, "coefficient": b, "value": _number(x), "utility": _number(u)} for t, b, x, u in terms
            ],
        }
        for name, terms in _terms(why)
    ]
    sides = {side: _choice(r[side]) for side in ("activitysim", "choicegraph")}
    return {"model": m.step, "who": _who(r), "household": r["household"], **sides, **numbers, "options": options}


def _number(value: float | None) -> float | None:
    """JSON has no word for a number that is none, or that has no end."""
    return None if value is None or not math.isfinite(value) else value


def _choosing(found: Comparison) -> tuple[list[ModelFound], int]:
    """The models whose choices were compared, and how many of them make all of ActivitySim's."""
    choosing = [m for m in found.models if m.compared and (m.choices or m.rows_alone or m.uneven)]
    return choosing, sum(not m.differs for m in choosing)


def _columns_differ(found: Comparison) -> int:
    return len({(c.table, c.column) for c in found.columns})


def _answer(found: Comparison) -> list[str]:
    choosing, same = _choosing(found)
    names = [*(m.step for m in choosing), *found.failed]
    out = []
    if names:
        who = f"All {len(names)} models choose" if same == len(names) else f"{same} of {len(names)} models choose"
        if len(names) == 1:
            who = f"{names[0]} {'chooses' if same else 'does not choose'}"
        how = "good" if same == len(names) else "strong"
        out.append(f"{mark(how, f'{who} what ActivitySim chose')}, for {found.households:,} households.")
    if left := found.not_compared:
        were = "was" if len(left) == 1 else "were"
        out.append(
            f"{len(left)} of ActivitySim's {len(found.asked)} models {were} not compared, for the reasons below."
        )
    wrong, every = _columns_differ(found), found.columns_compared
    which = f"{every - wrong} of the {every}" if wrong else f"All {every}"
    out.append(f"{which} columns that both sides have hold the same values.")
    if found.unexplained:
        out.append(mark("care", "There is something to look into, named below."))
    elif found.differs:
        out.append(
            "What differs comes from faults of ActivitySim's own, named below: nothing to correct in what was compared."
        )
    return out


def _table(models: list[ModelFound]) -> list[str]:
    """A line per model, and below one that differs what is known of it. No table for no models."""
    if not models:
        return []
    rows = [("model", "choices", "differ", "logsums off by", "")]
    for m in models:
        off = "" if m.logsum is None else f"{m.logsum:.0e}" if m.logsum else "0"
        notes = _notes(m) or [""]
        chose = m.choices or m.rows_alone or m.uneven or not m.compared
        made = f"{m.choices:,}" if m.compared and chose else ""
        differ = mark("bad" if m.faults else "quiet", f"{m.faults:,}") if chose else ""
        rows.append((m.step, made, differ, off, notes[0]))
        rows += [("", "", "", "", note) for note in notes[1:]]
    wide = [max(len(bare(r[c])) for r in rows) for c in range(4)]
    head, *shown = [
        "  ".join([left(r[0], wide[0]), *(right(r[c], wide[c]) for c in (1, 2, 3)), r[4]]).rstrip() for r in rows
    ]
    return [mark("quiet", head), *shown]


def _notes(m: ModelFound) -> list[str]:
    out = []
    if not m.compared:
        out.append("only who chooses is compared, not what they choose")
    elif not m.choices and m.columns:
        out.append(f"{m.columns} columns")
    for u in m.uneven:
        who = u.table if len(m.models) == 1 else f"{u.table} of {u.model}"
        out.append(
            f"{u.there:,} {who} had this choice to make in ActivitySim, as its log says, and {u.here:,} here: look at "
            f"the model's filter:"
        )
    if m.faults:
        r = m.differ.filter(~pl.col("rounding")).row(0, named=True)
        p = r["p_activitysim"]
        given = "" if p is None or p != p else f" (we give it {p:.2g})"
        out.append(
            f"first: {_who(r)}, {_choice(r['activitysim'])} in ActivitySim{given}, {_choice(r['choicegraph'])} here"
        )
    known = _known(m.differ.filter(~pl.col("rounding")))
    out += [f"{r['count']:,} of these: {r['known_fault']}" for r in known.iter_rows(named=True)]
    for none, had in (("choicegraph", "in ActivitySim and none here"), ("activitysim", "here and none in ActivitySim")):
        if n := m.differ[none].null_count():
            out.append(f"{n:,} of these had a choice {had}")
    if m.rounding:
        out.append(f"{m.rounding:,} more by rounding: the draw is within a millionth of the edge")
    if m.logsums_differ:
        out.append(f"{m.logsums_differ:,} logsums differ, by up to {m.logsum:.2g}")
    if m.logsums_alone:
        out.append(f"{m.logsums_alone:,} logsums on one side alone")
    for table, rows in m.rows_alone.items():
        theirs = rows["activitysim"].count()
        out.append(f"{theirs:,} {table} in ActivitySim alone, {rows.height - theirs:,} here alone")
    if m.replaced:
        out.append(f"{m.replaced:,} more not compared, as a later part of the step replaces them")
    if m.apart:
        out.append("what else it wrote is not compared, as it follows from these choices")
    return out


def _choice(option: str | None) -> str:
    return "no choice" if option is None else option


def _known(differ: pl.DataFrame) -> pl.DataFrame:
    return differ["known_fault"].drop_nulls().value_counts(sort=True)


def _differ(models: list[ModelFound]) -> list[str]:
    """The models that differ, those apart that read the logsums of one that does: its fault is in them too."""
    logsums_of: dict[str, list[ModelFound]] = {"": []}
    for m in models:
        source = next((o.step for o in models if o is not m and m.reads & set(o.models)), "")
        logsums_of.setdefault(source, []).append(m)
    return [
        mark("strong", f"Differ{f' and read the logsums of {source}' if source else ''}:")
        + " "
        + ", ".join(f"{m.step} ({_how_many(m)})" for m in those)
        for source, those in logsums_of.items()
        if those
    ]


def _how_many(m: ModelFound) -> str:
    said = [f"{m.faults:,} of {m.choices:,}" if m.compared else f"{m.faults:,} of its choosers"] if m.faults else []
    said += ["the number of its choosers"] if m.uneven else []
    said += ["its logsums"] if m.logsums_differ or m.logsums_alone else []
    return ", ".join([*said, *(f"rows of {table}" for table in m.rows_alone)])


def _who(row: dict) -> str:
    return f"{row['table'].removesuffix('s')} {row['id']}"


def _columns(found: list[ColumnFound]) -> list[str]:
    """The first of them with their first rows; those of one known cause together."""
    causes: dict[tuple[str, str], list[ColumnFound]] = {}
    for c in found:
        causes.setdefault((c.step, c.known_fault or f"{c.table}.{c.column}"), []).append(c)
    out = []
    for c, *others in list(causes.values())[:COLUMNS]:
        rows, who = c.differ.head(VALUES).rows(), c.table.removesuffix("s")
        shown = "; ".join(f"{who} {i} has {_value(a)} in ActivitySim, {_value(b)} here" for i, a, b, _ in rows)
        out.append(f"  {c.table}.{c.column} ({c.differ.height:,} of {c.rows:,}, after {c.step}): {shown}")
        out += [f"    {r['count']:,} of these: {r['known_fault']}" for r in _known(c.differ).iter_rows(named=True)]
        if others:
            out.append(f"    and so do {', '.join(f'{o.table}.{o.column}' for o in others)}")
    left = sum(len(columns) for columns in list(causes.values())[COLUMNS:])
    return out + ([f"  and {left} more, in columns.csv"] if left else [])


def _value(value: object) -> str:
    return "nothing" if value is None else f"{value:.6g}" if isinstance(value, float) else str(value)


def _utilities(m: ModelFound, who: int, why: pl.DataFrame) -> list[str]:
    """The terms of our utilities of both sides' choices, for one chooser."""
    r = m.differ.filter(pl.col("id") == who).row(0, named=True)
    home = "" if r["table"] == "households" else f" of household {r['household']}"
    out = [
        f"{mark('strong', f'{m.step}, {_who(r)}{home}:')} {r['activitysim']} in ActivitySim, {r['choicegraph']} here. The project gives them "
        f"the probabilities {r['p_activitysim']:.4g} and {r['p_choicegraph']:.4g}; the draw, {r['draw']:.6f}, is "
        f"{r['distance']:.2g} from the edge of ActivitySim's choice."
    ]
    for name, terms in _terms(why):
        rows = [(name, "coefficient", "value", "utility")]
        for term, beta, x, utility in terms:
            term = term if len(term) <= TERM else term[: TERM - 3] + "..."
            rows.append(
                (term, "" if beta is None else f"{beta:.6g}", "" if x is None else f"{x:.6g}", f"{utility:.4f}")
            )
        wide = [max(len(row[c]) for row in rows) for c in range(4)]
        out += [
            "",
            *("  " + "  ".join([f"{row[0]:<{wide[0]}}", *(f"{row[c]:>{wide[c]}}" for c in (1, 2, 3))]) for row in rows),
        ]
    return out


def _terms(why: pl.DataFrame) -> Iterator[tuple[str, list[tuple[str, float | None, float | None, float]]]]:
    """Of each option: its terms that add something and its totals, as (term, coefficient, value, utility)."""
    for (name,), terms in why.group_by("alternative", maintain_order=True):
        said = [(t["term"].removesuffix(f" @ {name}"), t) for t in terms.iter_rows(named=True)]
        yield (
            str(name),
            [(s, t["beta"], t["x"], t["contribution"]) for s, t in said if t["contribution"] or s.startswith("=")],
        )


def _alone(table: str, rows: pl.DataFrame) -> pl.DataFrame:
    """The rows of a table that one side alone made, as rows of differences.csv: what names each stands on its side."""
    names = [c for c in rows.columns if c not in ("activitysim", "choicegraph")]
    text = pl.concat_str(
        [pl.format(f"{n.replace('{', '')} {{}}", pl.col(n).cast(pl.String)) for n in names],
        separator=", ",
        ignore_nulls=True,
    )
    return rows.select(
        pl.col("activitysim").alias("id"),
        pl.lit(table).alias("table"),
        pl.when(pl.col("activitysim").is_not_null()).then(text).alias("activitysim"),
        pl.when(pl.col("choicegraph").is_not_null()).then(text).alias("choicegraph"),
    )
