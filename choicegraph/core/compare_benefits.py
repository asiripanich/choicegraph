"""`choicegraph compare SCENARIO --benefits`: who gains from a scenario, in money and in minutes a day.

    runs/SCENARIO/compare/benefits.csv             a line for everyone, and one for each group
    runs/SCENARIO/compare/SEGMENT/benefits.csv     the same of the people of a segment

The numbers are those of the Results screen (core.compare_results.who_gains).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

import polars as pl

from ..errors import SpecError
from .compare import FOLDER
from .compare_results.results_screen import Board
from .compare_results.who_gains import THEIRS
from .reporting.colour import bare, mark
from .reporting.text_format import left, note, right
from .settings import extends, segments

FILE = "benefits.csv"
LEFT_OUT = (
    "Not in these numbers: what the scenario costs to build and run, what tolls, fares and fuel tax bring in, crashes and "
    "emissions. More on this: https://cg.amarin.dev/stable/who-gains.html"
)
MEASURES = ("money", "minutes")


def compare_benefits(
    board: Board,
    base: str,
    names: Sequence[str],
    segment: str | None = None,
    by: str | None = None,
    anyway: bool = False,
    bases: Mapping[str, str] | None = None,
) -> tuple[list[str], list[str]]:
    """What each of the runs is worth to the base's people, in lines with marks, and written to each run's folder; and the runs
    of which that can't be told. by: TABLE.COLUMN, what the groups are of. bases: run -> the run that it stands beside instead."""
    asked = segments.one(extends.chain_of(board.root)[0], segment) if segment is not None else None
    out: list[str] = []
    cannot: dict[str, str] = {}
    for name in names:
        of, filters = _column(by) if by else None, asked.filters if asked else {}
        said = board.gains(base, names, filters, names if anyway else (), name, of, bases=bases)
        assert said is not None  # nobody gives it up here
        if said["why"]:
            cannot[name] = said["why"]
            continue
        folder = board.folder(name) / FOLDER / (segment or "")
        folder.mkdir(parents=True, exist_ok=True)
        _table(said).write_csv(folder / FILE)
        out += [*([""] if out else []), *lines(said, segment), f"wrote {mark('next', str(_short(folder / FILE)))}"]
    if not out:
        raise SpecError("\n".join(f"{name}: {why}" for name, why in cannot.items()))
    return [*out, *([""] if cannot else []), *(note(f"not shown: {n}: {why}") for n, why in cannot.items())], [*cannot]


def _column(by: str) -> tuple[str, str]:
    table, _, column = by.partition(".")
    if by == THEIRS:
        return THEIRS, ""
    if not table or not column:
        raise SpecError(f"--by is a table and its column, such as households.income, or {THEIRS}, not {by!r}")
    return table, column


def _short(path: Path) -> Path:
    return path.relative_to(Path.cwd()) if path.is_relative_to(Path.cwd()) else path


# --------------------------------------------------------------------------- in words
DOES = {1: "gain", -1: "lose", 0: "neither gain nor lose"}


def lines(said: Mapping, segment: str | None = None, few: int = 0) -> list[str]:
    """few: a count of those who gain or lose that is above 0 and under it is not said (an AI chat hears of no handful)."""
    total, money = said["total"], said["in_money"]
    unit = "people" if said["unit"] == "persons" else said["unit"]
    measure = "money" if money else "minutes"
    one, all_ = total[measure], total["rows"]
    prices = f", {said['prices']}" if money and said["prices"] else ""
    out = [f"{mark('strong', said['run'])} beside {said['base']}: what a day is worth to people{prices}", ""]
    if segment:
        out[0] += f", of the segment {segment}"
    out.append(f"{mark('strong', f'{unit.capitalize()} {_worth(said)}')}.")
    if money and _way(said, "money") * _way(said, "minutes") < 0:
        out.append(
            "The two can differ: money is worth less to those who have more of it, and a minute counts the same for all."
        )
    if said["uncounted"]:
        out.append(note(said["uncounted"]))
    if one["low"] is not None:
        between = " and ".join(_amount(said, measure, v) for v in (one["low"], one["high"]))
        out.append(f"The average of many runs lies between {between}, 95 times in 100.")
    lose, gain = (f"fewer than {few}" if 0 < total[k] * all_ < few else _share(total[k]) for k in ("lose", "gain"))
    out.append(
        f"{lose.capitalize()} of the {all_:,.0f} {unit} lose, and {gain} gain. Everyone together: "
        f"{_amount(said, measure, total['sum'], whole=True)} a day."
    )
    if said["groups"]:
        out += ["", *_groups(said)]
    before, now = (_amount(said, measure, total[k]["value"]) for k in ("as_before", "as_now"))
    out += [
        "",
        f"If everybody had gone on travelling as before it would be {before}, and on the trips they make in {said['run']} "
        f"alone it is {now}.",
    ]
    if said["value_of_time"] is not None:
        vot = said["value_of_time"]
        out.append(f"An hour is {said['currency']}{vot['value']:g} for everyone: {vot['source']}.")
    read, there = said["homes"]
    if read < there:
        out.append(f"Worked out for {read:,} of the {there:,} households, evenly spread.")
    return [*out, *(note(text) for text in said["notes"]), mark("quiet", LEFT_OUT)]


def _groups(said: Mapping) -> list[str]:
    measures = [m for m in MEASURES if (m != "money" or said["in_money"]) and said["total"][m]["value"] is not None]
    share = any(g["of_income"] is not None for g in said["groups"])
    by = said["by"]
    heads = [
        "changed for" if by["table"] == THEIRS else f"{by['table']}.{by['column']}",
        said["unit"],
        *("a day" if m == "money" else "minutes" for m in measures),
    ]
    rows = []
    for line in [*said["groups"], {**said["total"], "all": True}]:
        cells = [_label(line, by), f"{line['rows']:,.0f}"]
        for m in measures:
            text = _amount(said, m, line[m]["value"])
            cells.append(mark("more" if line[m]["value"] > 0 else "less", text) if line[m]["clear"] else f"{text}?")
        rows.append([*cells, *([_percent(line["of_income"], signed=True)] if share else [])])
    table = [[*heads, *(["of a day's income"] if share else [])], *rows]
    wide = [max(len(bare(row[k])) for row in table) for k in range(len(table[0]))]
    out = [
        "  " + "   ".join([left(r[0], wide[0]), *(right(c, w) for c, w in zip(r[1:], wide[1:]))]).rstrip()
        for r in table
    ]
    unclear = any("?" in bare(line) for line in out[1:])
    return [mark("quiet", out[0]), *out[1:], *([mark("quiet", "  ? may be chance")] if unclear else [])]


def _worth(said: Mapping) -> str:
    """What all of them have of it, as in "lose $4.08 a day on average, worth 46 minutes". Where some gain and others lose, money and
    minutes can go different ways, so each says its own."""
    total, first = said["total"], "money" if said["in_money"] else "minutes"

    def of(measure: str) -> str:
        amount = _amount(said, measure, abs(total[measure]["value"]))
        return amount if measure == "money" else f"{amount} minutes"

    way, time = _way(said, first), _way(said, "minutes")
    head = f"{DOES[way]}{f' {of(first)}' if way else ''} a day on average"
    if first == "minutes" or not time:
        return head
    return f"{head}, worth {of('minutes')}" if time == way else f"{head}, but {DOES[time]} {of('minutes')}"


def _way(said: Mapping, measure: str) -> int:
    """1 where all of them together gain, -1 where they lose, and 0 where the number that is shown is 0."""
    value = said["total"][measure]["value"]
    if value is None or not any(c in "123456789" for c in _amount(said, measure, value)):
        return 0
    return 1 if value > 0 else -1


def _amount(said: Mapping, measure: str, value: float | None, whole: bool = False) -> str:
    if value is None:
        return "-"
    sign = "-" if value < 0 else ""
    if measure == "money":
        return f"{sign}{said['currency']}{abs(value):,.{0 if whole else 2}f}"
    return f"{sign}{abs(value):,.{0 if whole or abs(value) >= 10 else 1}f}{'' if not whole else ' minutes'}"


def _share(of: float) -> str:
    return "none" if of < 0.0005 else "almost none" if of < 0.005 else f"{100 * of:.0f}%"


def _percent(share: float | None, signed: bool = False) -> str:
    if share is None:
        return "-"
    return f"{100 * share:.1f}%" if signed else f"{100 * share:.0f}%"


def _label(line: Mapping, by: Mapping) -> str:
    if line.get("all"):
        return "everyone"
    if line.get("empty"):
        return "not known"
    if "name" in line:
        return str(line["name"])
    if line.get("rest"):
        return "everybody else"
    if line.get("others"):
        return f"{line['others']} others"
    if "low" in line:
        low, high = (
            None if v is None else f"{v:,.6g}" if abs(v) < 1000 else f"{v:,.0f}" for v in (line["low"], line["high"])
        )
        return f"below {high}" if low is None else f"{low} and more" if high is None else f"{low} to {high}"
    return str(line["label"])


# --------------------------------------------------------------------------- as a table
def _table(said: Mapping) -> pl.DataFrame:
    by, out = said["by"], []
    for line in [{**said["total"], "all": True}, *said["groups"]]:
        row = {"group": _label(line, by or {}), said["unit"]: line["rows"]}
        for m in (*MEASURES, "as_before", "as_now"):
            row |= {m: line[m]["value"], f"{m}_low": line[m]["low"], f"{m}_high": line[m]["high"]}
        out.append({**row, "of_a_days_income": line["of_income"]})
    return pl.DataFrame(out, infer_schema_length=None)
