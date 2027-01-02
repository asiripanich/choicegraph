"""The words of `choicegraph explain`: plain sentences, with the answer first, or a table of every term (--detail)."""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import polars as pl

from ..choices.rival_options import Weighed
from ..reporting.colour import mark
from ..reporting.text_format import count, percent, rows_of, signed, table
from ..world.choice_log import Names
from .explain_question import SAME

SMALL = 0.1  # a difference in utility below this is not worth a word
CLOSE = 0.5  # an option with less than this share of the favourite's chance was taken against the odds
CLEAR = 0.1  # a favourite with a smaller chance than this is one of many
FRACTIONS = {2: "half", 3: "a third", 4: "a quarter", 5: "a fifth", 6: "a sixth", 7: "a seventh", 8: "an eighth"}
NOTHING = mark("quiet", "-")
FAR = 3  # a z beyond this is seldom chance
LISTED = 10  # options listed when the question is about every option


def _number(v: float | None, style: str = "") -> str:
    """A utility to two decimals, a dash for nothing: green where it adds, red where it takes away and dim where it is
    small, or in `style`."""
    if v is None or not np.isfinite(v) or abs(v) < 0.005:
        return NOTHING
    return mark(style, f"{v:+,.2f}") if style else signed(f"{v:+,.2f}", v if abs(v) >= SMALL else 0)


def _rough(n: float) -> float:
    """Three digits of a number worked out from a sample."""
    return round(n, 2 - int(np.floor(np.log10(n)))) if n >= 1 else round(n)


def _terms(rows: list[list[str]]) -> list[list[str]]:
    """The rows that have a number: a label that rounds to nothing everywhere is left out."""
    return [row for row in rows if any(cell != NOTHING for cell in row[1:])]


def titles(*names: str) -> list[str]:
    """The head of a table: its columns after the first."""
    return ["", *(mark("quiet", name) for name in names)]


def _for_and_against(gaps: dict[str, float], top: int) -> list[tuple[str, str]]:
    """What speaks for an option and against it, a line each, without one that has nothing."""
    sides = [("more", "For it", gaps), ("less", "Against it", {k: -v for k, v in gaps.items()})]
    return [(mark(style, head), mark(style, said)) for style, head, of in sides if (said := _ranked(of, top))]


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
    became: tuple[str, str] | None = None  # what the run ended with where a later step changed it, and that step

    def as_run(self, logged: float) -> Case:
        """With only the chance that the run used, where the saved tables give another: a later step changed what the model
        read, so neither the rivals' chances nor the options nor the reasons are the run's."""
        return self if abs(self.prob - logged) <= SAME else replace(self, prob=logged, rivals=[], options=0)

    @classmethod
    def of(cls, names: Names, found: Weighed, row: dict, became: tuple[str, str] | None = None) -> Case:
        mine = pl.col("key") == row["key"]
        who = found.choosers.filter(mine)
        at = found.places.filter(mine).sort("place")
        took, logged = names.option(row["option"]), row["prob"]
        total = None if names.labels is None else len(names.labels)
        if not who.height or who["taken"][0] is None:  # it cannot make this choice on the saved tables
            return cls(names.chooser(row["key"]), took, logged, [], 0, total, None, {}, [], None, became)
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
            became,
        )

    @property
    def expected(self) -> bool:
        """Whether the model's favourite was taken."""
        return not self.rivals or self.prob >= self.rivals[0][1]

    def head(self) -> str:
        """What was taken, and how likely that was; before it what it became, where a later step changed it."""
        who = f"{self.chooser[0].upper()}{self.chooser[1:]}"
        said = f"{who} took {mark('taken', self.took)}"
        if self.became is not None:
            now, by = self.became
            step = f"a later step, {by}," if by else "a later step"
            said = f"{who} ended with {mark('strong', now)}: {step} changed the choice.\nIt first took {mark('taken', self.took)}"
        if self.options == 1:
            return f"{said}, the only option it had."
        if not self.rivals:
            return f"{said}. The model gave it {mark('taken', percent(self.prob))}."
        (name, p), gave = self.rivals[0], f"The model gave it {mark('taken', percent(self.prob))}."
        rival = f"{mark('other', name)}, at {mark('other', percent(p))}"
        if self.expected:
            return f"{said}, as the model expected.\n{gave} Next was {rival}."
        how = "" if p < CLEAR else ", against the odds" if self.prob < CLOSE * p else ", a close call"
        return f"{said}{how}.\n{gave} Its favourite was {rival}."


def line(case: Case, top: int, detail: bool) -> str:
    """One of a few choices, on a line."""
    took = f"  {case.chooser} took {mark('taken', case.took)} ({percent(case.prob)})"
    if case.became is not None:
        took += f" and ended with {mark('strong', case.became[0])}"
    if not case.rivals:
        return took
    name, p = case.rivals[0]
    other = "next" if case.expected else "its favourite was"
    return f"{took}; {other} {mark('other', name)} ({percent(p)})"


def one(case: Case, top: int, detail: bool) -> str:
    """Why a chooser took its option and not the likeliest of the others."""
    if not case.rivals:
        return case.head()
    if detail:
        return f"{case.head()}\n\n{_one_table(case)}"
    gaps = {label: v[0] - v[1] for label, v in case.parts.items()}
    rows = _for_and_against(gaps, top)
    if case.without is not None and case.without != case.took:
        rows.append(
            (mark("chance", "Chance"), f"decided it: without the random draw, {mark('other', case.without)} wins")
        )
    if not rows:
        return f"{case.head()}\n\nThe two came out nearly the same."
    return f"{case.head()}\n\nCompared with {mark('other', case.rivals[0][0])}:\n{rows_of(rows)}"


def _one_table(case: Case) -> str:
    """Every label for the option taken and its rivals, those that set the two apart first."""
    k = len(case.utility)
    places = ["taken", "next", "third"] if case.expected else ["taken", "favourite", "next"]
    names = [mark("taken", case.took), *(mark("other", name) for name, _ in case.rivals)]
    heads = [titles(*places[:k]), ["", *names]]
    ranked = sorted(case.parts, key=lambda label: -abs(case.parts[label][0] - case.parts[label][1]))
    rows = _terms([[label, *map(_number, case.parts[label])] for label in ranked])
    end = len(rows)
    rows.append(["utility", *(_number(u, "strong") for u in case.utility)])
    if case.draws is not None:
        totals = [u + e for u, e in zip(case.utility, case.draws)]
        rows.append([mark("chance", "random draw"), *(_number(e, "chance") for e in case.draws)])
        rows.append(
            ["total, the highest wins", *(_number(t, "strong" if i else "taken") for i, t in enumerate(totals))]
        )
    odds = [
        mark("other" if i else "taken", percent(p)) for i, p in enumerate((case.prob, *(p for _, p in case.rivals)))
    ]
    rows.append(["probability", *odds])
    out = table(heads, rows, rules=(end,))
    less, none = case.options - k, 0 if case.total is None else case.total - case.options
    more = [f"{less:,} more {_options(less)} less likely"] if less > 0 else []
    more += [f"{none:,} {'was' if none == 1 else 'were'} not available"] if none > 0 else []
    return f"{out}\n\n{mark('quiet', _sentence(more))}" if more else out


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
    favourite: int | None  # of those, mostly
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
            by["option_rival"][0] if by.height else None,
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
        return f"{self.names.many(self.took)} took {mark('taken', self.option)}. The model expected {expected}.\n{more}"


def group(g: Group, top: int) -> str:
    """What sets those that took the option apart from those that did not."""
    rows, title = [], ""
    apart = g.terms.filter(pl.col("difference") >= SMALL).head(top)
    for i, (label, took, others, gap) in enumerate(apart.iter_rows()):
        if i == 0:
            stop = "" if label.endswith(".") else "."
            rows.append((mark("strong", "The difference"), f"{mark('more', label + stop)} {side(took, others)}"))
        else:
            rows.append(("Next" if i == 1 else "Then", f"{mark('more', label)}, {_size(gap / apart['difference'][0])}"))
    if not rows and g.took and g.others:
        rows.append((mark("strong", "The difference"), "nothing in the utility stands out"))
    elif not rows:  # everyone took it, or no one did
        gaps = {label: took if others is None else others for label, took, others, _ in g.terms.iter_rows()}
        gaps = {label: v for label, v in gaps.items() if v is not None}
        rows += _for_and_against(gaps, top)
        title = "Compared with each one's best other option:\n" if rows else ""
    if g.chance:
        share = percent(g.chance / g.took)
        whole = f"{count(round(g.chance))} of the {count(g.took)}" if g.exact else f"about {share} of them"
        whole = "all of them" if share == "100%" else whole
        favourite = mark("other", "" if g.favourite is None else g.names.option(g.favourite))
        said = f"decided {whole}: the model's favourite for them was another, mostly {favourite}"
        said = f"decided it: the model's favourite was {favourite}" if g.took == 1 else said
        rows.append((mark("chance", "Chance"), said))
    return f"{g.head()}\n\n{title}{rows_of(rows)}" if rows else g.head()


def side(took: float, others: float) -> str:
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
    rows.append(["utility", *(_number(v, "strong") for v in (took, others, gap))])
    rows.append(["its probability", *("-" if p is None else percent(p) for p in g.prob), ""])
    title = f"{mark('taken', g.option)} less each one's best other option, averaged:"
    return f"{g.head()}\n\n{title}\n\n{table([titles('took it', 'did not', 'difference')], rows, rules=(end,))}"


# ---------------------------------------------------------------- every option
def overall(names: Names, choosers: float, options: pl.DataFrame, expected: float) -> str:
    """options: option, taken, expected, the most taken first; expected: the share that took the model's favourite."""
    shown = options.head(LISTED)
    rows = [
        [
            f"  {names.option(o)}",
            mark("taken", count(taken)),
            percent(taken / choosers),
            mark("quiet", count(round(model))),
        ]
        for o, taken, model in shown.select("option", "taken", "expected").iter_rows()
    ]
    text = f"{names.many(choosers)} chose. {mark('strong', percent(expected))} of them took the model's favourite.\n\n"
    text += table([titles("took it", "share", "expected")], rows)
    if options.height > shown.height:
        text += f"\n\n{mark('quiet', f'{options.height - shown.height:,} more options were taken less often.')}"
    ask = f"To see why, ask about one option (option={names.raw(shown['option'][0])}) or one chooser (key=...)."
    return f"{text}\n\n{mark('quiet', ask)}"


def shares(names: Names, taken: pl.DataFrame) -> str:
    """Every option taken with its share, for --shares. taken: label, weight, share, the most taken first."""
    rows = [
        [f"  {label}", mark("taken", count(weight)), percent(share)]
        for label, weight, share in taken.select("label", "weight", "share").iter_rows()
    ]
    return f"{names.many(float(taken['weight'].sum()))} chose.\n\n{table([titles('took it', 'share')], rows)}"


def against_the_model(checked: pl.DataFrame) -> str:
    """The shares the run drew beside those the model's probabilities give, for --shares --analytic. checked: as
    ModelCall.check gives it, group columns first."""
    by = checked.columns[: checked.columns.index("alternative") + 1]
    wide = [max(len(str(v)) for v in [name, *checked[name]]) for name in by]
    first = lambda row: "  ".join(str(v).ljust(w) for v, w in zip(row, wide)).rstrip()
    rows, far = [], 0
    for *group, analytic, simulated, z in checked.select(*by, "analytic", "simulated", "z").iter_rows():
        off = z is not None and abs(z) > FAR
        far += off
        shown = mark("quiet", "-") if z is None else mark("less" if off else "quiet", f"{z:+.1f}")
        rows.append([f"  {first(group)}", percent(analytic), mark("taken", percent(simulated)), shown])
    heads = [f"  {mark('quiet', first(['option' if name == 'alternative' else name for name in by]))}"]
    said = (
        f"z is how far the run's draws are from the model's chances. Beyond {FAR} either way: {far:,} of {len(rows):,}."
    )
    return f"{table([[*heads, *titles('expected', 'took it', 'z')[1:]]], rows)}\n\n{mark('strong' if far else 'quiet', said)}"
