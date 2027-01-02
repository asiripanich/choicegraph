"""What the Explain screen asks of a whole model of a saved run: how many chose each alternative, which groups of choosers chose
one more than others, and why. core.explain.whole_model counts, and core.explain.why_group_differs calls the model again; this module puts what comes
out in plain words.

    model          the models of the run, what the choosers of one chose, and the groups that differ most in one alternative
    model/why      from the share of everyone to that of a group: what each part of the utility adds
    model/curve    the share of each alternative if only one thing about everybody changed
                   (and for one chooser of a household: /api/choice/curve, of households.py)
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, TypeVar

import numpy as np

from ..errors import ChoicegraphError, SpecError
from .compare_results import UNITS, _group, _hour, _place, areas_said
from .explain_choice import because, part_in_words
from .household_day import asks, number, sentence, took_in_words

if TYPE_CHECKING:
    from ..core.explain.choices import Choice
    from ..core.explain.grouped_options import Line
    from ..core.explain.whole_model import Column, Split, Whole
    from ..core.explain.why_group_differs import Counts, Curve
    from ..core.project import Project
    from ..core.result_tables.index import Index
    from .households import Households, OneRun

T = TypeVar("T")
PARTS = 8  # the parts of the utility that are told one by one
LEAST = 0.0015  # a part that adds less to a share is not one of them
TRIED = 5  # columns that are tried for one chooser, until one makes a difference
TELLS = 0.02  # the difference that it makes to a probability
IN = 3  # alternatives that are named where a coefficient counts
TERMS = 12  # of a part: the coefficients that are listed
OTHERS = "others"  # in the address, the alternatives that have no line of their own


class WholeModel:
    """One model of an open run. filters: table -> expression, those of the Results screen."""

    def __init__(
        self, households: Households, r: OneRun, run: str, model: str, filters: Mapping[str, str] | None = None
    ) -> None:
        self.r, self.run, self.words = r, run, households.words()
        self.models = self._models()
        self.model = model or self._first()
        if self.model not in self.models:
            raise SpecError(f"{run} has no choices of a model {self.model!r}")
        step = r.options.step(self.model)
        self.step = self.model if step is None else step.label
        self.choosers = r.run.project.log.models[self.model].chooser
        self.board, self.filters = households.dashboard.board, dict(filters or {})

    def _models(self) -> list[str]:
        """Those whose choosers belong to households, in the order of the run."""
        project, tree = self.r.run.project, self.r.run.tables.tree
        places = {
            step.label: i
            for i, (package, at) in enumerate(project.plan.steps)
            for step in [project.declarations.packages[package].steps[at]]
        }

        def place(model: str) -> int:
            step = self.r.options.step(model)
            return len(places) if step is None else places.get(step.label, len(places))

        return sorted((name for name, info in project.log.models.items() if info.chooser in tree), key=place)

    def _first(self) -> str:
        from ..core.result_tables.choice_sets import telling

        steps = {name: self.r.options.step(name) for name in self.models}
        return telling({name: step.load() for name, step in steps.items() if step is not None}) or ""

    # ------------------------------------------------------------------ the answers
    def begin(self) -> dict:
        """What there is to ask about."""
        from ..core.result_tables.filter_reach import above

        return {
            "models": [{"name": name, "says": self._asks(name)} for name in self.models],
            "model": self.model,
            "step": self.step,
            "says": self._asks(self.model),
            "choosers": self.choosers,
            "tables": above(self.r.run.tables.tree, self.choosers),
        }

    def chosen(self, option: str) -> dict:
        """What the choosers chose, and the groups that differ most in one line of it. option: a line, by its key, or an alternative
        in it; "" for the one that groups differ in most."""

        def ask(index: Index) -> dict:
            whole = self._whole(index, self._number(option))
            out = {"of": round(whole.total), "lines": self._lines(whole), "line": 0, "groups": []}
            if not len(whole):
                return out
            line = self._line(whole, option)
            if line is None:
                line = whole.most_telling(index)
            movable = set(self._movable(index, whole))
            splits = [whole.split(index, by) for by in self._telling(index, whole, line)]
            groups = [{**self._split(index, whole, split, line), "moves": split.by in movable} for split in splits]
            return {**out, "line": line, "groups": groups}

        return self._read(ask)

    def why(self, option: str, by: Column, group: int) -> dict:
        """From the share of everyone to that of a group: the parts that add most to it, each with the coefficients under it."""
        from ..core.saved import explain_choices

        def ask(index: Index) -> tuple:
            whole = self._whole(index, self._number(option))
            line, split = self._line(whole, option) or 0, whole.split(index, self._column(index, whole, by))
            if not 0 <= group < len(split.groups):
                raise SpecError(f"{by[1]} has no group {group}")
            return whole, line, split, self.r.everyone.why(index, whole, line, split, group)

        whole, line, split, work_out = self._read(ask)
        out = {
            "model": self.model,
            "all": whole.took[line] / max(whole.total, 1e-9),
            "share": float(split.share(line)[group]),
            "why": "",
            "parts": [],
            "rest": 0.0,
        }
        try:
            found = work_out()
        except explain_choices.CANNOT as exc:
            return {**out, "why": because(self.model, exc, self.r.root)}
        adds: dict[str, float] = {}  # parts that are the same in words are one
        terms: dict[str, list[Counts]] = {}
        for label, by_how_much in found.parts.items():
            says = part_in_words(self.words, self.step, label)
            adds[says] = adds.get(says, 0.0) + by_how_much
            terms.setdefault(says, []).extend(found.terms.get(label, []))
        rows = [{"says": says, "adds": n, **self._terms(terms[says])} for says, n in adds.items()]
        rows.append({"says": self._available(whole), "adds": found.available, "terms": [], "more": 0})
        rows.sort(key=lambda row: -abs(row["adds"]))
        told = sorted((row for row in rows[:PARTS] if abs(row["adds"]) >= LEAST), key=lambda row: -row["adds"])
        rest = out["share"] - out["all"] - sum(row["adds"] for row in told)
        return {**out, "parts": told, "rest": rest}

    def curve(self, by: Column | None) -> dict:
        """The share of each line if only one column changed, the same for everybody, and what each group of it chose."""

        def ask(index: Index) -> tuple:
            whole = self._whole(index)
            movable = self._movable(index, whole)
            if not movable:
                raise SpecError(f"{self.model} goes by no number of its choosers, so there is no curve to draw")
            its = by if by in movable else movable[0]
            split = whole.split(index, its)
            groups = [
                {"says": says, "at": float(split.mean[g]), "shares": (split.took[g] / max(split.of[g], 1e-9)).tolist()}
                for g, says in enumerate(self._says_groups(index, split))
                if split.mean is not None and split.of[g] and np.isfinite(split.mean[g])
            ]
            said = {**self._curve_of(index, whole, movable, its), "groups": groups}
            return said, self.r.everyone.curve(index, whole, its)

        return self._drawn(*self._read(ask))

    def curve_of_one(self, part: Project, choice: Choice, by: Column | None) -> dict:
        """The same for one chooser. by: None for the first column that makes a difference to them, of those that the groups of
        the whole run differ in most."""

        def ask(index: Index) -> list[tuple[dict, Callable[[], Curve]]]:
            whole = self._whole(index)
            line = int(next(iter(whole.line[whole.keys == choice.key]), 0))
            movable = self._movable(index, whole)
            first = [column for column in whole.telling(index, max(line, 0), len(movable) + 20) if column in movable]
            movable = [*first, *(column for column in movable if column not in first)]
            one = self.r.everyone.curve_of_one
            asked = [by] if by in movable else movable[:TRIED]
            return [
                (
                    {**self._curve_of(index, whole, movable, its), "line": line, "lines": self._lines(whole)},
                    one(index, part, whole, its, choice.key),
                )
                for its in asked
            ]

        found: list[dict] = []
        for said, work_out in self._read(ask):
            found.append(self._drawn(said, work_out))
            shares = [each[said["line"]] for each in found[-1]["shares"]]
            if not shares or max(shares) - min(shares) >= TELLS:
                return found[-1]
        return found[0] if found else {"model": self.model, "why": "", "columns": [], "by": None}

    def _curve_of(self, index: Index, whole: Whole, movable: Sequence[Column], by: Column) -> dict:
        columns = [{"by": _named(column), "says": self._says_column(whole, column)} for column in movable]
        return {"columns": columns, "by": _named(by), **self._unit(index, by)}

    def _drawn(self, said: dict, work_out: Callable[[], Curve]) -> dict:
        from ..core.saved import explain_choices

        out = {"model": self.model, "why": "", "x": [], "shares": [], "now": None, "groups": [], **said}
        try:
            found = work_out()
        except explain_choices.CANNOT as exc:
            return {**out, "why": because(self.model, exc, self.r.root)}
        return {**out, "x": found.x, "shares": found.shares, "now": found.now}

    # ------------------------------------------------------------------ what is asked about
    def _read(self, question: Callable[[Index], T]) -> T:
        return self.board.of_table(self.run, self.choosers, question)

    def _whole(self, index: Index, asked: int | None = None) -> Whole:
        from ..core.settings import segments

        kept, under = None, ""
        if self.filters:
            under = json.dumps(self.filters, sort_keys=True)
            kept = index.masks(segments.parse("filter", self.filters).filters).get(self.choosers)
        return self.r.everyone.whole(index, self.model, kept, under, asked)

    def _number(self, option: str) -> int | None:
        """An alternative as the choice log has it: its number, or its name in the spec. None for the key of another line."""
        labels = self.r.run.project.log.models[self.model].labels
        if labels is not None and option in labels:
            return labels.index(option)
        return int(option) if option.isdigit() else None

    def _line(self, whole: Whole, option: str) -> int | None:
        keys = [_key(line) for line in whole.lines.lines]
        if option in keys:
            return keys.index(option)
        number = self._number(option)
        found = -1 if number is None else whole.lines.holding(number)
        return None if found < 0 else found

    def _movable(self, index: Index, whole: Whole) -> list[Column]:
        """The numbers that the model goes by: not those that stand for names, but 0 to 4 cars is one."""

        def names(column: str) -> bool:
            codes = self.words.codes.get(column.rpartition(".")[2], {})
            return any(str(value) not in str(said) for value, said in codes.items() if str(value) != "0")

        found = [by for by in self.r.everyone.movable(index, whole) if not names(by[1])]
        # a trip has a copy of what its person or household holds: the one that the copies are made of comes last
        last = {self._says_column(whole, by): by for by in found}
        return [by for by in found if by in last.values()]

    def _telling(self, index: Index, whole: Whole, line: int) -> list[Column]:
        """The columns whose groups are shown, one of those that have the same heading."""
        from ..core.explain.whole_model import SHOWN

        said: dict[str, Column] = {}
        for by in whole.telling(index, line, 2 * SHOWN):
            said.setdefault(self._says_column(whole, by), by)
        return list(said.values())[:SHOWN]

    def _column(self, index: Index, whole: Whole, by: Column) -> Column:
        if by not in whole.candidates(index):
            raise SpecError(f"{self.model} does not go by a column {by[1]!r} of {by[0]!r}")
        return by

    # ------------------------------------------------------------------ in words
    def _asks(self, model: str) -> str:
        step = self.r.options.step(model)
        return asks(self.words, model if step is None else step.label, model)

    def _lines(self, whole: Whole) -> list[dict]:
        every = whole.lines.lines
        total = max(whole.total, 1e-9)
        return [
            {"key": _key(line), "says": self._says(line, k == len(every) - 1), "chosen": round(n), "share": n / total}
            for k, (line, n) in enumerate(zip(every, whole.took.tolist(), strict=True))
        ]

    def _says(self, line: Line, last: bool) -> str:
        from ..core.compare_results.could_choose import group_said

        if line.others:
            return f"{line.others:,} others"
        if line.far is not None:
            unit, far = self._unit_of_distance(), _group(self.words, group_said(line.far, {}), "")
            return far.replace(" and over", f" {unit} or more") if line.far.high is None else f"{far} {unit}".strip()
        if line.hours is not None:
            (first, to), several = line.hours, line.hours[0] != line.hours[1]
            if last and several:
                return f"{_hour(first)} or later"
            a, b = _hour(first), _hour(to)
            return sentence(a if not several else f"{a.removesuffix(b[-3:])} to {b}")
        if line.nest:
            return sentence(self.words.name(line.nest, self.step))
        return self._says_option(line.options[0])

    def _says_option(self, option: int) -> str:
        return took_in_words(self.words, self.r.places, self.r.options.of(self.model, option), self.step)

    def _unit_of_distance(self) -> str:
        """Miles, where the project or its words say what its distances are in."""
        from ..core.explain.grouped_options import skim_of_distance

        found = skim_of_distance(self.r.run.decl, self.r.run.tables.zones or "")
        if found is None:
            return ""
        column, entities = found[0], self.r.run.decl.entities
        for table in (name for name, entity in entities.items() if column in entity.derived):
            about, words = entities[table].attrs.get(column), self.words
            if about is not None and about.unit:
                return about.unit
            for text in (words.columns.get(f"{table}.{column}"), words.pills.get(column), words.names.get(column)):
                if (first := (text or "").partition(" ")[0].lower()) in UNITS:
                    return first
        return ""

    def _split(self, index: Index, whole: Whole, split: Split, line: int) -> dict:
        says = self._says_groups(index, split)
        groups = [
            {"says": said, "of": round(n), "share": float(share)}
            for said, n, share in zip(says, split.of, split.share(line), strict=True)
        ]
        return {"by": _named(split.by), "says": self._says_column(whole, split.by), "groups": groups}

    def _says_groups(self, index: Index, split: Split) -> list[str]:
        from ..core.compare_results.could_choose import group_said

        says, sign = index.meaning(*split.by), self._unit(index, split.by)["sign"]
        return [_group(self.words, group_said(group, says), split.by[1], sign) or "None" for group in split.groups]

    def _says_column(self, whole: Whole, by: Column) -> str:
        from ..core.explain.whole_model import FAR

        table, name = by
        if name == FAR:
            return sentence(f"{self._unit_of_distance()} to go".strip()) if self._unit_of_distance() else "Distance"
        link, dot, last = name.rpartition(".")
        own = "" if dot else self.words.pills.get(f"{table}.{last}", "")
        said = sentence(own) or self.words.names.get(last) or self.words.key(last)
        if not dot:
            return said
        place = _place(self.words, table, link)
        said = areas_said(self.words, last) if last in self.words.names else said
        where = place[:1].lower() + place[1:]
        return f"{said} at {where if where == 'home' else f'the {where}'}"

    def _unit(self, index: Index, by: Column) -> dict:
        """What the numbers of a column are: `sign`, of money, goes before them, and `unit` after."""
        unit = next((column["unit"] for column in index.columns(by[0]) if column["name"] == by[1]), "")
        money = "dollars" in unit.split()
        return {"sign": "$" if money else "", "unit": "" if money else unit}

    def _available(self, whole: Whole) -> str:
        if whole.lines.far is not None:
            return "Number of zones nearby"
        return "Hours still free" if any(line.hours for line in whole.lines.lines) else "What was available"

    def _terms(self, terms: Sequence[Counts]) -> dict:
        """A part's coefficients. One that counts in several places, such as both ways of a trip, is told once."""
        by_name: dict[str, list[Counts]] = {}
        for t in terms:
            by_name.setdefault(t.name.partition("[")[0].partition(" @ ")[0], []).append(t)
        told = []
        for name, its in list(by_name.items())[:TERMS]:
            low, high = number(min(t.low for t in its)), number(max(t.high for t in its))
            options = list(dict.fromkeys(t.option for t in its if t.option is not None))
            told.append(
                {
                    "name": name,
                    "value": low if low == high else f"{low} to {high}",
                    "of": its[0].value,
                    "others": len({t.value for t in its}) - 1,
                    "in": [self._says_option(option) for option in options[:IN]],
                    "in_others": max(len(options) - IN, 0),
                }
            )
        return {"terms": told, "more": max(len(by_name) - TERMS, 0)}


def _key(line: Line) -> str:
    """What a line is called in the address: the number of its first alternative, or how far away its zones are."""
    if line.others:
        return OTHERS
    if line.far is not None:
        low, high = (("" if end is None else f"{end:g}") for end in (line.far.low, line.far.high))
        return f"{low or 0}-{high}"
    return str(line.options[0])


def _named(by: Column) -> str:
    return f"{by[0]}.{by[1]}"


def column_of(text: str) -> Column | None:
    table, dot, column = text.partition(".")
    return (table, column) if dot else None


# --------------------------------------------------------------------------- the routes
def ask(households: Households, route: str, run: str, query: Mapping[str, str]) -> dict | None:
    """The answer to GET /api/model, /api/model/why, /api/model/curve; None for no such route."""
    if route not in ("model", "model/why", "model/curve"):
        return None
    filters = {table: text for table, text in json.loads(query.get("filters") or "{}").items() if str(text).strip()}
    if route == "model":
        return _model(households, run, query, filters)
    by = column_of(query.get("by", ""))
    with households.opened(run) as r:
        its = WholeModel(households, r, run, query.get("model", ""), filters)
        if route == "model/curve":
            return its.curve(by)
        group = query.get("group", "")
        if by is None or not group.isdigit():
            raise SpecError("by= and group= say which group is asked about")
        return its.why(query.get("option", ""), by, int(group))


def _model(households: Households, run: str, query: Mapping[str, str], filters: Mapping[str, str]) -> dict:
    """What the page begins with. `refused`: why the run can't be read; `wrong`: what is wrong with a filter."""
    runs = households.runs()
    if run not in (names := [each["name"] for each in runs]):  # a run of several seeds: its first
        run = next((name for name in names if name.startswith(f"{run}/")), run)
    out: dict = {"run": run or None, "runs": runs, "refused": "", "wrong": ""}
    if not run:
        return out
    try:
        opened = households.opened(run)
    except ChoicegraphError as exc:
        return {**out, "refused": str(exc)}
    with opened as r:
        its = WholeModel(households, r, run, query.get("model", ""), filters)
        out |= its.begin()
        try:
            return {**out, **its.chosen(query.get("option", ""))}
        except ChoicegraphError as exc:
            if not filters:
                raise
            return {**out, "wrong": str(exc).removeprefix("filter: "), "of": 0, "lines": [], "line": 0, "groups": []}
