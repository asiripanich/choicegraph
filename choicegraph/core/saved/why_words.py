"""The words of `choicegraph explain`: plain sentences, with the answer first, or a table of every term (--detail)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from ..choices.weigh import Weighed
from ..reporting.words import count, percent, rows_of, table
from ..world.log import Names

SMALL = 0.1  # a difference in utility below this is not worth a word
CLOSE = 0.5  # an option with less than this share of the favourite's chance was taken against the odds
CLEAR = 0.1  # a favourite with a smaller chance than this is one of many
FRACTIONS = {2: "half", 3: "a third", 4: "a quarter", 5: "a fifth", 6: "a sixth", 7: "a seventh", 8: "an eighth"}
LISTED = 10  # options listed when the question is about every option


def _number(v: float | None) -> str:
    """A utility to two decimals, a dash for nothing."""
    return "-" if v is None or not np.isfinite(v) or abs(v) < 0.005 else f"{v:+,.2f}"


def _rough(n: float) -> float:
    """Three digits of a number worked out from a sample."""
    return round(n, 2 - int(np.floor(np.log10(n)))) if n >= 1 else round(n)


def _terms(rows: list[list[str]]) -> list[list[str]]:
    """The rows that have a number: a label that rounds to nothing everywhere is left out."""
    return [row for row in rows if any(cell != "-" for cell in row[1:])]


def _ranked(gaps: dict[str, float], top: int) -> str:
    """The labels of the largest gaps, the largest first."""
    return ", ".join(sorted((k for k, v in gaps.items() if v >= SMALL), key=lambda k: -gaps[k])[:top])


# ---------------------------------------------------------------- one choice
@dataclass(frozen=True)
class Case:
    """One choice, beside its likeliest rivals."""

    chooser: str
    took: str
    prob: float  # on the saved tables, as those of its rivals; the note beside it gives another the run logged
    rivals: list[tuple[str, float]]  # the likeliest first, with their probabilities
    options: int  # how many it had
    total: int | None  # of how many
    without: str | None  # what it takes without a random draw
    parts: dict[str, list[float]]  # label -> its value for the option taken and each rival
    utility: list[float]
    draws: list[float] | None

    @classmethod
    def of(cls, names: Names, found: Weighed, row: dict) -> Case:
        mine = pl.col("key") == row["key"]
        who = found.choosers.filter(mine)
        at = found.places.filter(mine).sort("place")
        took, logged = names.option(row["option"]), row["prob"]
        total = None if names.labels is None else len(names.labels)
        if not who.height or who["taken"][0] is None:  # it cannot make this choice on the saved tables
            return cls(names.chooser(row["key"]), took, logged, [], 0, total, None, {}, [], None)
        k = at.height
        parts: dict[str, list[float]] = {}
        for place, label, value in found.parts.filter(mine).select("place", "label", "value").iter_rows():
            parts.setdefault(label, [0.0] * k)[place] = value
        parts = {label: v for label, v in parts.items() if any(v)}
        return cls(
            names.chooser(row["key"]),
            took,
            who["taken"][0],
            [(names.option(o), p) for o, p in at.select("option", "prob").iter_rows()][1:],
            who["options"][0],
            total,
            names.option(who["without"][0]),
            parts,
            at["utility"].to_list(),
            at["draw"].to_list() if who["drawn"][0] else None,
        )

    @property
    def expected(self) -> bool:
        """Whether the model's favourite was taken."""
        return not self.rivals or self.prob >= self.rivals[0][1]

    def head(self) -> str:
        """What was taken, and how likely that was."""
        said = f"{self.chooser[0].upper()}{self.chooser[1:]} took {self.took}"
        if self.options == 1:
            return f"{said}, the only option it had."
        if not self.rivals:
            return f"{said}. The model gave it {percent(self.prob)}."
        name, p = self.rivals[0]
        if self.expected:
            return f"{said}, as the model expected.\nThe model gave it {percent(self.prob)}. Next was {name}, at {percent(p)}."
        how = "" if p < CLEAR else ", against the odds" if self.prob < CLOSE * p else ", a close call"
        return f"{said}{how}.\nThe model gave it {percent(self.prob)}. Its favourite was {name}, at {percent(p)}."


def line(case: Case, top: int, detail: bool) -> str:
    """One of a few choices, on a line."""
    if not case.rivals:
        return f"  {case.chooser} took {case.took} ({percent(case.prob)})"
    name, p = case.rivals[0]
    other = "next" if case.expected else "its favourite was"
    return f"  {case.chooser} took {case.took} ({percent(case.prob)}); {other} {name} ({percent(p)})"


def one(case: Case, top: int, detail: bool) -> str:
    """Why a chooser took its option and not the likeliest of the others."""
    if not case.rivals:
        return case.head()
    if detail:
        return f"{case.head()}\n\n{_one_table(case)}"
    gaps = {label: v[0] - v[1] for label, v in case.parts.items()}
    rows = [("For it", _ranked(gaps, top)), ("Against it", _ranked({k: -v for k, v in gaps.items()}, top))]
    if case.without != case.took:
        rows.append(("Chance", f"decided it: without the random draw, {case.without} wins"))
    rows = [(head, said) for head, said in rows if said]
    if not rows:
        return f"{case.head()}\n\nThe two came out nearly the same."
    return f"{case.head()}\n\nCompared with {case.rivals[0][0]}:\n{rows_of(rows)}"


def _one_table(case: Case) -> str:
    """Every label for the option taken and its rivals, those that set the two apart first."""
    k = len(case.utility)
    titles = ["taken", "next", "third"] if case.expected else ["taken", "favourite", "next"]
    heads = [["", *titles[:k]], ["", case.took, *(name for name, _ in case.rivals)]]
    ranked = sorted(case.parts, key=lambda label: -abs(case.parts[label][0] - case.parts[label][1]))
    rows = _terms([[label, *map(_number, case.parts[label])] for label in ranked])
    end = len(rows)
    rows.append(["utility", *map(_number, case.utility)])
    if case.draws is not None:
        rows.append(["random draw", *map(_number, case.draws)])
        rows.append(["total, the highest wins", *(_number(u + e) for u, e in zip(case.utility, case.draws))])
    rows.append(["probability", *(percent(p) for p in (case.prob, *(p for _, p in case.rivals)))])
    out = table(heads, rows, rules=(end,))
    less, none = case.options - k, 0 if case.total is None else case.total - case.options
    more = [f"{less:,} more {_options(less)} less likely"] if less > 0 else []
    more += [f"{none:,} {'was' if none == 1 else 'were'} not available"] if none > 0 else []
    return f"{out}\n\n{_sentence(more)}" if more else out


def _options(n: int) -> str:
    return "option was" if n == 1 else "options were"


def _sentence(parts: list[str]) -> str:
    return f"{' and '.join(parts)}."


# ---------------------------------------------------------------- one option, many choosers
@dataclass(frozen=True)
class Group:
    """The choosers that took an option, beside those that could have and did not."""

    names: Names
    option: str
    took: float
    expected: float
    others: float  # could have taken it and did not
    terms: pl.DataFrame  # label, took, others, difference: the option less each chooser's best other one, averaged
    utility: tuple[float | None, float | None]  # the same, of the utility
    prob: tuple[float | None, float | None]
    chance: float  # of those that took it, how many had another favourite
    favourite: str | None  # of those, mostly
    exact: bool

    @classmethod
    def of(cls, names: Names, option: str, found: Weighed, weights: pl.DataFrame) -> Group:
        """weights: key, weight and side (0 took it, 1 did not) of the choosers in found."""
        who = found.choosers.join(weights, on="key")
        places = found.places.join(weights, on="key")
        mine, rival = (places.filter(pl.col("place") == i) for i in (0, 1))
        both = mine.join(rival.select("key", "option", "prob", "utility"), on="key", suffix="_rival")
        whole = [both.filter(pl.col("side") == side)["weight"].sum() for side in (0, 1)]

        def mean(frame: pl.DataFrame, value: pl.Expr) -> tuple[float | None, float | None]:
            sums = [
                frame.filter(pl.col("side") == side).select((value * pl.col("weight")).sum()).item() for side in (0, 1)
            ]
            a, b = (s / w if w else None for s, w in zip(sums, whole))
            return a, b

        gap = found.parts.join(both.select("key", "side", "weight"), on="key")
        gap = gap.with_columns(pl.col("value") * pl.when(pl.col("place") == 0).then(1).otherwise(-1))
        rows = [(label, *mean(sub, pl.col("value"))) for (label,), sub in gap.group_by("label", maintain_order=True)]
        terms = pl.DataFrame(
            rows, schema={"label": pl.String, "took": pl.Float64, "others": pl.Float64}, orient="row"
        ).with_columns(difference=pl.col("took") - pl.col("others"))
        terms = terms.sort(pl.coalesce("difference", "took", "others").abs(), "label", descending=[True, False])
        lucky = both.filter((pl.col("side") == 0) & (pl.col("prob") < pl.col("prob_rival")))
        by = (
            lucky.group_by("option_rival")
            .agg(pl.col("weight").sum())
            .sort("weight", "option_rival", descending=[True, False])
        )
        return cls(
            names,
            option,
            float(who.filter(pl.col("side") == 0)["weight"].sum()),
            float((who["inside"] * who["weight"]).sum()),
            float(mine.filter(pl.col("side") == 1)["weight"].sum()),
            terms,
            mean(both, pl.col("utility") - pl.col("utility_rival")),
            mean(both, pl.col("prob")),
            float(lucky["weight"].sum()),
            names.option(by["option_rival"][0]) if by.height else None,
            bool((weights["scale"] == 1).all()),
        )

    def head(self) -> str:
        expected, others = count(round(self.expected)), round(self.others)
        more = f"Another {self.names.many(others)} could have taken it and did not."
        if not others:
            more = f"All the {self.names.choosers} that could have taken it did."
        elif not self.exact:
            expected = f"about {count(_rough(self.expected))}"
            more = f"About {self.names.many(_rough(others))} could have taken it and did not."
        return f"{self.names.many(self.took)} took {self.option}. The model expected {expected}.\n{more}"


def group(g: Group, top: int) -> str:
    """What sets those that took the option apart from those that did not."""
    rows, title = [], ""
    apart = g.terms.filter(pl.col("difference") >= SMALL).head(top)
    for i, (label, took, others, gap) in enumerate(apart.iter_rows()):
        if i == 0:
            stop = "" if label.endswith(".") else "."
            rows.append(("The difference", f"{label}{stop} {_side(g.option, took, others)}"))
        else:
            rows.append(("Next" if i == 1 else "Then", f"{label}, {_size(gap / apart['difference'][0])}"))
    if not rows and g.took and g.others:
        rows.append(("The difference", "nothing in the utility stands out"))
    elif not rows:  # everyone took it, or no one did
        gaps = {label: took if others is None else others for label, took, others, _ in g.terms.iter_rows()}
        gaps = {label: v for label, v in gaps.items() if v is not None}
        rows += [("For it", _ranked(gaps, top)), ("Against it", _ranked({k: -v for k, v in gaps.items()}, top))]
        rows = [(head, said) for head, said in rows if said]
        title = "Compared with each one's best other option:\n" if rows else ""
    if g.chance:
        share = percent(g.chance / g.took)
        whole = f"{count(round(g.chance))} of the {count(g.took)}" if g.exact else f"about {share} of them"
        whole = "all of them" if share == "100%" else whole
        said = f"decided {whole}: the model's favourite for them was another, mostly {g.favourite}"
        rows.append(("Chance", f"decided it: the model's favourite was {g.favourite}" if g.took == 1 else said))
    return f"{g.head()}\n\n{title}{rows_of(rows)}" if rows else g.head()


def _side(option: str, took: float, others: float) -> str:
    """How a label's pull on those that took the option differs from its pull on the others."""
    if took >= 0 >= others or took * others <= 0:
        return "It speaks for it among those that took it, and against it among the others."
    small, large = sorted((abs(took), abs(others)))
    if small * 20 < large:
        few, many = "those that took it", "the others"
        if took < 0:
            return f"It counts against it for {many}, and hardly for {few}."
        return f"It speaks for it among {few}, and hardly among {many}."
    times = f"{large / small:.1f} times" if large < 1.95 * small else f"{large / small:.0f} times"
    times = "twice" if times == "2 times" else times
    if took < 0:
        return f"It counts {times} as much against it for the others."
    return f"It speaks {times} as much for it among those that took it."


def _size(share: float) -> str:
    """How large a difference is beside the largest."""
    if share > 0.75:
        return "almost as much"
    return f"{FRACTIONS[round(1 / share)]} as much" if round(1 / share) in FRACTIONS else "much less"


def group_table(g: Group) -> str:
    rows = _terms([[label, *map(_number, values)] for label, *values in g.terms.iter_rows()])
    took, others = g.utility
    gap = None if took is None or others is None else took - others
    end = len(rows)
    rows.append(["utility", _number(g.utility[0]), _number(g.utility[1]), _number(gap)])
    rows.append(["its probability", *("-" if p is None else percent(p) for p in g.prob), ""])
    title = f"{g.option} less each one's best other option, averaged:"
    return f"{g.head()}\n\n{title}\n\n{table([['', 'took it', 'did not', 'difference']], rows, rules=(end,))}"


# ---------------------------------------------------------------- every option
def overall(names: Names, choosers: float, options: pl.DataFrame, expected: float) -> str:
    """options: option, taken, expected, the most taken first; expected: the share that took the model's favourite."""
    shown = options.head(LISTED)
    rows = [
        [f"  {names.option(o)}", count(taken), percent(taken / choosers), count(round(model))]
        for o, taken, model in shown.select("option", "taken", "expected").iter_rows()
    ]
    text = f"{names.many(choosers)} chose. {percent(expected)} of them took the model's favourite.\n\n"
    text += table([["", "took it", "share", "expected"]], rows)
    if options.height > shown.height:
        text += f"\n\n{options.height - shown.height:,} more options were taken less often."
    return (
        f"{text}\n\nTo see why, ask about one option (option={names.raw(shown['option'][0])}) or one chooser (key=...)."
    )
