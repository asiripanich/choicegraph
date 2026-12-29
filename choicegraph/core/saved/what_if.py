"""What would have changed a choice, for `choicegraph explain --what-if` and Project.explain(what_if=...).

The choices of a saved run are made again with the random draws they had and one part of the utility (`labels:` of the
spec) that counts for more or less (core.choices.switch), so whatever differs comes from that part and not from chance.
The questions are those of why:

    one choice, or a few    how far a part must move before it takes another option, and which
    many, of one option     how many would have taken it
    many, of every option   how many would have taken another option

or, for a change that is asked for ({"parking": 2}), what they would have taken. The model alone is made again: what it
would have changed in the steps after it is a question for another run.
"""

from __future__ import annotations

import textwrap
from collections.abc import Sequence
from math import ceil
from typing import TYPE_CHECKING

import polars as pl

from ..._near import near
from ...errors import DataError, SpecError
from ..choices.switch import MOST_TIMES, TIMES, Switches
from ..reporting.colour import mark
from ..reporting.words import count, rows_of, signed, table
from ..world.log import EACH, Explanation
from .asked import MOST, Asked, even, explanation, labels, sampled, weight
from .why_words import LISTED, Case, titles

if TYPE_CHECKING:
    from ..project import Project

AFTER = mark("quiet", "Only this model is made again, not the steps after it.")
HEADS = titles("for nothing", "half", "double")  # the columns of TIMES
WIDE = 100  # characters of a line that lists labels


def what_if(asked: Asked, change: dict[str, float] | None, option: str) -> Explanation:
    """change: label -> how many times as much it counts, all at once; None: each label by itself. option: what the
    options asked about are called."""
    for label, times in (change or {}).items():
        if isinstance(times, bool) or not isinstance(times, int | float) or not 0 <= times < float("inf"):
            raise SpecError(f"--what-if {label}={times}: give how many times as much it counts, 0 or more")
    if asked.inside is not None and asked.choices.height > 1:
        return _group(asked, change, option)
    return _overall(asked, change) if asked.choices.height > EACH else _each(asked, change)


def draws_again(project: Project) -> bool:
    """Whether the random draws of a run can be made again: only explicit error terms belong to a chooser and an option."""
    return project.decl.method == "eet"


def moves(asked: Asked, stops: Sequence[float]) -> tuple[list[str], pl.DataFrame, list[str]]:
    """The labels that have an amount; label, times, before, option and count: how many take another option when a label by itself
    counts so many times as much, at each of `stops`; and what to say of these numbers."""
    found, choices, notes = _made_again(asked, None, stops=stops)
    moved = found.moved.join(choices.select("key", "weight", before="option"), on="key")
    return found.labels, moved.group_by("label", "times", "before", "option").agg(count=pl.col("weight").sum()), notes


def _made_again(
    asked: Asked, change: dict[str, float] | None, turns: bool = False, stops: Sequence[float] = TIMES
) -> tuple[Switches, pl.DataFrame, list[str]]:
    """The choices made again, those choices (key, option, and a weight that stands for all of them), and what to say
    where they are not all of them."""
    if not draws_again(asked.project):
        raise SpecError(f"{asked.model}: --what-if makes the draws of a run again, which needs one with method: eet")
    sides = [asked.choices]
    if asked.inside is not None:
        took = pl.col("option").is_in(asked.inside)
        sides = [asked.choices.filter(took), asked.choices.filter(~took)]
    some = [even(side, MOST) for side in sides]
    parts = [
        part.with_columns(pl.col("weight") * (weight(side) / (weight(part) or 1.0))) for side, part in zip(sides, some)
    ]
    choices = pl.concat(parts)
    found, hangs = asked.switches(choices, change, turns, stops)
    for label in change or {}:
        if label not in found.labels:
            has = f"its amounts: {', '.join(found.labels)}" if found.labels else "it has none"
            raise SpecError(
                f"{asked.model}: the utilities have no amount {label!r}{near(label, found.labels, f'; {has}')}"
            )
    if not found.labels:
        raise SpecError(f"{asked.model}: no part of its utilities is an amount that could count for more or less")
    n, drawn = choices.height, found.choosers["drawn"].sum()
    if not drawn:
        which = "this choice" if n == 1 else "these choices"
        raise DataError(f"{asked.model}: {which} cannot be made again from what the run saved")
    notes = [sampled(choices, asked.choices)] if n < asked.choices.height else []
    if drawn < n:
        left = f"{n - drawn:,} of these {n:,} choices cannot be made again from what the run saved"
        notes.append(f"{left}, so they are taken as they were")
    return found, choices, [*notes, *hangs]


def _quiet(said: str) -> str:
    """A long sentence that lists labels, on lines of its own."""
    lines = textwrap.wrap(said, WIDE, break_long_words=False, break_on_hyphens=False)
    return "\n".join(mark("quiet", line) for line in lines)


def _beside(n: float, was: float) -> str:
    """A count: green where it is more than it was, red where it is less."""
    shown, by = count(round(n)), round(n) - round(was)
    return signed(shown, by) if was or not by else shown


def _counts(change: dict[str, float]) -> str:
    """parking counted double."""
    how = {0.0: "for nothing", 0.5: "half as much", 1.0: "as much as it does", 2.0: "double"}
    return " and ".join(
        f"{mark('strong', label)} counted {how.get(f, f'{f:g} times as much')}" for label, f in change.items()
    )


def _by(times: float) -> str:
    """How far a part moved, rounded away from where it was: at that much the choice has changed."""
    far = ceil(100 * abs(times - 1) - 1e-9)
    said = "for nothing" if times < 1 and far >= 100 else f"{max(far, 1)}% {'less' if times < 1 else 'more'}"
    return mark("less" if times < 1 else "more", said)


# ---------------------------------------------------------------- one choice, or a few
def _each(asked: Asked, change: dict[str, float] | None) -> Explanation:
    found, choices, notes = _made_again(asked, change, turns=change is None)
    choices = choices.sort("key")
    others = found.turns if change is None else found.moved
    others = others.with_columns(
        pl.col("option").replace_strict(labels(asked.names, others["option"]), return_dtype=pl.String),
        far=(pl.col("times") - 1).abs(),
    ).sort("far", maintain_order=True)
    if choices.height == 1:
        row = choices.row(0, named=True)
        case = Case.of(asked.names, asked.weigh(choices)[0], row, asked.became(row["key"]))
        said = [case.head(), "", _turns(others, found.labels) if change is None else _instead(others, change)]
    else:
        many = asked.names.many(weight(choices))
        said = [f"{many}, made again with the same random draws{'' if change is None else f' if {_counts(change)}'}"]
        for key, option in choices.select("key", "option").iter_rows():
            mine = others.filter(pl.col("key") == key)
            said.append(
                f"  {asked.names.chooser(key)} took {mark('taken', asked.names.option(option))}; {_line(mine, change)}"
            )
    terms = others.drop("far") if change is None else others.select("key", "option")
    return explanation([*said, "", AFTER], "\n", notes, terms, choices)


def _turns(turns: pl.DataFrame, parts: list[str]) -> str:
    """Every part that changes one choice by itself, the nearest first, and those that do not."""
    rows = [
        (mark("other", option), f"if {mark('strong', label)} counted {_by(times)}")
        for option, label, times in turns.select("option", "label", "times").iter_rows()
    ]
    still = [label for label in parts if label not in turns["label"]]
    out = []
    if rows:
        out.append(f"With the same random draw, it would have taken\n{rows_of(rows)}")
    if still:
        head = "No other part changes" if rows else "With the same random draw, no part changes"
        said = f"{head} it alone, from nothing to {MOST_TIMES:g} times as much: {', '.join(still)}."
        out.append(_quiet(said))
    return "\n\n".join(out)


def _instead(others: pl.DataFrame, change: dict[str, float]) -> str:
    takes = (
        f"it would have taken {mark('other', others['option'][0])}" if others.height else "it would still have taken it"
    )
    return f"If {_counts(change)}, {takes}, with the same random draw."


def _line(others: pl.DataFrame, change: dict[str, float] | None) -> str:
    """What one of a few choosers would have taken."""
    if not others.height:
        return mark("quiet", "no part changes it alone" if change is None else "still the same")
    label, times, option = others.select("label", "times", "option").row(0)
    option = mark("other", option)
    return f"{option} if {mark('strong', label)} counted {_by(times)}" if change is None else f"now {option}"


# ---------------------------------------------------------------- many
def _tally(label: str, times: float | None, n: float) -> dict:
    return {"label": label, "times": times, "count": n}


def _table(tally: pl.DataFrame, was: float) -> str:
    """How many at each of TIMES, a row for each label, the largest changes first; those that change nothing below."""
    rows, none = [], []
    for (label,), sub in tally.group_by("label", maintain_order=True):
        counts = dict(sub.select("times", "count").iter_rows())
        far = max(abs(n - was) for n in counts.values())
        if round(far):
            rows.append((far, [f"  {label}", *(_beside(counts[f], was) for f in TIMES)]))
        else:
            none.append(label)
    rows.sort(key=lambda row: -row[0])
    out = [table([HEADS], [row for _, row in rows[:LISTED]])] if rows else []
    if (more := len(rows) - LISTED) > 0:
        out.append(f"{more:,} more {'part changes' if more == 1 else 'parts change'} fewer choices.")
    if none:
        out.append(_quiet(f"No difference: {', '.join(none)}."))
    return "\n\n".join(out)


def _group(asked: Asked, change: dict[str, float] | None, option: str) -> Explanation:
    """How many would have taken an option."""
    found, choices, notes = _made_again(asked, change)
    assert asked.inside is not None
    took = pl.col("option").is_in(asked.inside)
    was = weight(asked.choices.filter(took))
    moved = found.moved.join(choices.select("key", "weight", before="option"), on="key")
    left = moved.filter(pl.col("before").is_in(asked.inside) & ~took)
    came = moved.filter(~pl.col("before").is_in(asked.inside) & took)
    head = f"{asked.names.many(was)} took {mark('taken', option)}."
    if change is not None:
        n = was + weight(came) - weight(left)
        rows = [
            (said, f"{count(round(weight(of)))}, mostly {way} {mark('other', asked.names.option(_most(of, by)))}")
            for said, of, way, by in (
                (mark("less", "Leave it"), left, "for", "option"),
                (mark("more", "Come to it"), came, "from", "before"),
            )
            if of.height
        ]
        said = [
            f"{head}\nIf {_counts(change)}, {mark('strong', count(round(n)))} would have, with the same random draws."
        ]
        said += ["", rows_of(rows)] if rows else []
        terms = pl.DataFrame({"took": [was], "would": [n]})
    else:
        change_of = pl.concat([came, left.with_columns(-pl.col("weight"))]).group_by("label", "times")
        by = {(label, f): n for label, f, n in change_of.agg(pl.col("weight").sum()).iter_rows()}
        terms = pl.DataFrame([_tally(label, f, was + by.get((label, f), 0.0)) for label in found.labels for f in TIMES])
        said = [f"{head}\nThis many would have, with the same random draws, if one part of the utility counted"]
        said += ["", _table(terms, was)]
    return explanation([*said, "", AFTER], "\n", notes, terms, asked.choices.filter(took))


def _most(of: pl.DataFrame, column: str) -> int:
    """The option that most of them have in this column."""
    by = of.group_by(column).agg(pl.col("weight").sum()).sort("weight", column, descending=[True, False])
    return by[column][0]


def _overall(asked: Asked, change: dict[str, float] | None) -> Explanation:
    """How many would have taken another option, and for a change asked for which."""
    found, choices, notes = _made_again(asked, change)
    names, every = asked.names, weight(asked.choices)
    moved = found.moved.join(choices.select("key", "weight", before="option"), on="key")
    if change is None:
        by = {(label, f): n for label, f, n in moved.group_by("label", "times").agg(pl.col("weight").sum()).iter_rows()}
        terms = pl.DataFrame([_tally(label, f, by.get((label, f), 0.0)) for label in found.labels for f in TIMES])
        said = [f"{names.many(every)} chose. With the same random draws, this many would have taken another option"]
        said = [f"{said[0]}\nif one part of the utility counted", "", _table(terms, 0.0)]
    else:
        n = weight(moved)
        said = [
            f"If {_counts(change)}, {mark('strong', count(round(n)))} of the {names.many(every)} would have taken another option,"
        ]
        said = [f"{said[0]}\nwith the same random draws."]
        ways = pl.concat(
            [
                moved.select("option", "weight"),
                moved.select(option="before", weight=-pl.col("weight")),
            ]
        )
        took = asked.choices.group_by("option").agg(took=pl.col("weight").sum())
        terms = took.join(
            ways.group_by("option").agg(more=pl.col("weight").sum()), on="option", how="full", coalesce=True
        )
        terms = terms.with_columns(pl.col("took", "more").fill_null(0.0)).with_columns(
            would=pl.col("took") + pl.col("more")
        )
        terms = terms.sort(pl.col("more").abs(), "took", "option", descending=[True, True, False])
        shown = terms.filter(pl.col("more").abs() >= 0.5).head(LISTED)
        rows = [
            [f"  {names.option(o)}", count(took), count(round(would)), signed(f"{round(more):+,}", more)]
            for o, took, would, more in shown.select("option", "took", "would", "more").iter_rows()
        ]
        said += ["", table([titles("took it", "would have", "difference")], rows)] if rows else []
        terms = terms.with_columns(
            pl.col("option").replace_strict(labels(names, terms["option"]), return_dtype=pl.String)
        ).select("option", "took", "would")
    return explanation([*said, "", AFTER], "\n", notes, terms, asked.choices)
