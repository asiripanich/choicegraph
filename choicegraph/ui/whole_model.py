"""What the Explain screen asks of a whole model of a saved run: who took an option and who did not, and what they would have
taken if a part of the utility counted for more. core.diary.everyone calls the model again on every chooser; this module puts
what comes out in plain words.

    model            the models of the run, and what the choosers of one took
    model/apart      those that took an option beside those that could have and did not
    model/what-if    how many take another option, for each part of the utility and each of STOPS
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import TYPE_CHECKING

import polars as pl

from ..errors import ChoicegraphError, SpecError
from .choice import because, part_in_words
from .day import asks, took_in_words

if TYPE_CHECKING:
    from ..core.diary.everyone import Kept
    from .households import Households, OneRun

STOPS = (0.0, 0.25, 0.5, 0.75, 1.25, 1.5, 2.0, 3.0)  # how many times as much a part counts, on the slider
LISTED = 100  # the options that the menu has: a model of zones has thousands
CHANGED = 12  # the options whose change is told: those that change most
APART = 6  # the parts of the utility that are told
ENOUGH = 0.1  # a difference in utility below this is not worth a word


class WholeModel:
    """One model of an open run. filters: table -> expression, those of the Results screen."""

    def __init__(self, households: Households, r: OneRun, run: str, model: str) -> None:
        self.r, self.run, self.words = r, run, households.words()
        self.models = self._models()
        self.model = model or self._first()
        if self.model not in self.models:
            raise SpecError(f"{run} has no choices of a model {self.model!r}")
        step = r.options.step(self.model)
        self.step = self.model if step is None else step.label
        self.choosers = r.run.project.log.models[self.model].chooser
        self.board = households.dashboard.board
        self.kept: Kept | None = None

    def under(self, filters: Mapping[str, str]) -> None:
        """Ask about the choosers that these keep only."""
        from ..core.diary.everyone import Kept

        self.kept = Kept(*self.board.kept(self.run, self.choosers, filters)) if filters else None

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
        from ..core.panels.choice_sets import telling

        steps = {name: self.r.options.step(name) for name in self.models}
        return telling({name: step.load() for name, step in steps.items() if step is not None}) or ""

    # ------------------------------------------------------------------ the answers
    def took(self, option: int | None) -> dict:
        """What the choosers took, the most taken first. option: one that is in the list however few took it."""
        from ..core.panels.levels import above
        from ..core.saved import what_if

        by = self.r.everyone.choices(self.model, self.kept).group_by("option").agg(taken=pl.col("weight").sum())
        by = by.sort("taken", "option", descending=[True, False])
        listed = by.head(LISTED)
        if option is not None and option not in listed["option"]:
            its = by.filter(pl.col("option") == option)
            none = pl.DataFrame({"option": [option], "taken": [0.0]}, schema=by.schema)
            listed = pl.concat([listed, its if its.height else none])
        return {
            "models": [{"name": name, "says": self._asks(name)} for name in self.models],
            "model": self.model,
            "step": self.step,
            "says": self._asks(self.model),
            "choosers": self.choosers,
            "tables": above(self.r.run.tables.tree, self.choosers),
            "of": round(by["taken"].sum()),
            "options": [{"option": o, "says": self._says(o), "taken": round(n)} for o, n in listed.iter_rows()],
            "more": max(by.height - listed.height, 0),
            "draws": what_if.draws_again(self.r.run.project),
        }

    def apart(self, option: int) -> dict:
        """What sets those that took the option apart from those that could have: `parts`, each with what it adds to the option over
        each chooser's best other one, on average for either side."""
        from ..core.saved import why
        from ..core.saved.why_words import side

        try:
            asked, read = self.r.everyone.asked(self.model, self.kept, option)
            found, notes = why.apart(asked, self._says(option))
        except why.CANNOT as exc:
            return {
                "model": self.model,
                "option": option,
                "says": self._says(option),
                "why": because(self.model, exc, self.r.root),
            }
        apart = found.terms.filter(pl.col("difference") >= ENOUGH).head(APART)
        labels = self._parts(found.terms["label"].to_list())
        return {
            "model": self.model,
            "option": option,
            "says": self._says(option),
            "why": "",
            "took": round(found.took),
            "expected": round(found.expected),
            "others": round(found.others),
            "parts": [
                {"says": labels[label], "by": round(gap, 3), "side": side(took, others)}
                for label, took, others, gap in apart.iter_rows()
            ],
            "chance": round(found.chance),
            "favourite": None if found.favourite is None else self._says(found.favourite),
            **self._about(notes, read, found.exact),
        }

    def what_if(self) -> dict:
        """For each part of the utility that is an amount, the most telling first: how many take another option at each of STOPS
        (`moved`), and how many more or fewer take an option then (`change`). `still`: the parts that move nobody."""
        from ..core.saved import what_if, why

        out = {"model": self.model, "stops": STOPS, "parts": []}
        try:
            asked, read = self.r.everyone.asked(self.model, self.kept)
            labels, moved, notes = what_if.moves(asked, STOPS)
        except why.CANNOT as exc:
            return {**out, "why": because(self.model, exc, self.r.root)}
        says = self._parts(labels)
        parts = [
            {"label": label, "says": says[label], **self._moved(moved.filter(pl.col("label") == label))}
            for label in labels
        ]
        parts.sort(key=lambda part: -max(part["moved"]))
        still = [part["says"] for part in parts if not any(part["moved"])]
        parts = [part for part in parts if any(part["moved"])]
        exact = len(asked.choices) <= what_if.MOST
        every = round(self.r.everyone.choices(self.model, self.kept)["weight"].sum())
        return {**out, "why": "", "of": every, "parts": parts, "still": still, **self._about(notes, read, exact)}

    # ------------------------------------------------------------------ in words
    def _moved(self, moved: pl.DataFrame) -> dict:
        """Of one part: how many move at each stop, and what that does to the options that change most."""
        ways = pl.concat(
            [moved.select("times", "option", "count"), moved.select("times", option="before", count=-pl.col("count"))]
        )
        by = {(t, o): n for t, o, n in ways.group_by("times", "option").agg(pl.col("count").sum()).iter_rows()}
        far = {o: max(abs(by.get((t, o), 0.0)) for t in STOPS) for o in {o for _, o in by}}
        shown = sorted((o for o in far if far[o] >= 0.5), key=lambda o: (-far[o], o))[:CHANGED]
        n = dict(moved.group_by("times").agg(pl.col("count").sum()).iter_rows())
        return {
            "moved": [round(n.get(t, 0.0)) for t in STOPS],
            "change": [
                {"option": o, "says": self._says(o), "by": [round(by.get((t, o), 0.0)) for t in STOPS]} for o in shown
            ],
        }

    def _about(self, notes: list[str], read: tuple[int, int], exact: bool) -> dict:
        """What to say of the numbers, and whether they are of a sample, so about right."""
        homes, every = read
        if homes < every:
            notes = [f"worked out from {homes:,} of the {every:,} households, evenly picked", *notes]
        return {"notes": notes, "about": homes < every or not exact}

    def _asks(self, model: str) -> str:
        step = self.r.options.step(model)
        return asks(self.words, model if step is None else step.label, model)

    def _says(self, option: int) -> str:
        return took_in_words(self.words, self.r.places, self.r.options.of(self.model, option), self.step)

    def _parts(self, labels: list[str]) -> dict[str, str]:
        """label -> its words; with the label where two have the same."""
        said = {label: part_in_words(self.words, self.step, label) for label in labels}
        alike = list(said.values())
        return {label: words if alike.count(words) == 1 else f"{words} ({label})" for label, words in said.items()}


# --------------------------------------------------------------------------- the routes
def ask(households: Households, route: str, run: str, query: Mapping[str, str]) -> dict | None:
    """The answer to GET /api/model, /api/model/apart and /api/model/what-if; None for no such route."""
    if route not in ("model", "model/apart", "model/what-if"):
        return None
    filters = {table: text for table, text in json.loads(query.get("filters") or "{}").items() if str(text).strip()}
    if route == "model":
        return _model(households, run, query, filters)
    with households.opened(run) as r:
        its = WholeModel(households, r, run, query.get("model", ""))
        its.under(filters)
        if route == "model/what-if":
            return its.what_if()
        option = _option(its, query.get("option", ""))
        if option is None:
            raise SpecError("option= says which alternative is asked about")
        return its.apart(option)


def _model(households: Households, run: str, query: Mapping[str, str], filters: Mapping[str, str]) -> dict:
    """What the page begins with. `refused`: why the run can't be read; `wrong`: what is wrong with a filter, with the numbers of
    everyone beside it."""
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
        its = WholeModel(households, r, run, query.get("model", ""))
        try:
            its.under(filters)
        except ChoicegraphError as exc:
            out["wrong"] = str(exc).removeprefix("filter: ")
        return {**out, **its.took(_option(its, query.get("option", "")))}


def _option(its: WholeModel, text: str) -> int | None:
    """An option as the choice log has it: its number, or its name in the spec."""
    if not text:
        return None
    labels = its.r.run.project.log.models[its.model].labels
    if labels is not None and text in labels:
        return labels.index(text)
    if not text.isdigit() or labels is not None and int(text) >= len(labels):
        raise SpecError(f"{its.model} has no alternative {text!r}")
    return int(text)
