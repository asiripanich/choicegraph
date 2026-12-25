"""Running the project's own steps from ActivitySim's tables, with ActivitySim's random numbers, and noting what differs.

For each ActivitySim step: the project's tables are set to ActivitySim's from just before it, the project's steps that do
its work run whole on a copy of them, as a run would do them, and what they chose and wrote is held against
ActivitySim's tables from just after it. What is special about one ActivitySim step is a line of `SPECIAL`.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeGuard

import numpy as np
import polars as pl

from choicegraph._yaml import read_yaml
from choicegraph.core.choices.choice import ChoiceResult, Tap, tapping
from choicegraph.core.packages.decl import PackageDecl, StepDecl
from choicegraph.core.project import Project
from choicegraph.core.steps.step_context import StepContext
from choicegraph.core.steps.steps import ModelStep
from choicegraph.data import positions

from .columns import Columns
from .draws import Draws
from .known import FAULTS
from .run import AsimRun
from .tables import WINDOWS, Tables, column_of, ids_in, whole
from .watch import Choices, Watch

ROUNDING = 1e-6  # a draw this near the edge of ActivitySim's choice fell on the other side of it by rounding
WIRING = Path(__file__).parent.parent / "importer" / "wiring.yaml"


@dataclass(frozen=True)
class Special:
    """What the tables do not say about one ActivitySim step."""

    does: tuple[str, ...] = ()  # the extension's steps that do its work besides the model of its name
    stay: str = ""  # the setting that names the alternative of the choosers whom ActivitySim's table keeps: they are
    # drawn until they fit each other, so the step goes on with its own choices


SPECIAL = {
    "compute_accessibility": Special(does=("accessibility",)),
    "vehicle_type_choice": Special(does=("initialize_vehicles",)),
    "school_escorting": Special(
        does=(
            "school_escort_participants",
            "school_escorting_outbound",
            "school_escorting_inbound",
            "school_escorting_outbound_cond",
            "school_escort_tours",
        )
    ),
    "joint_tour_participation": Special(stay="participate"),
    "non_mandatory_tour_frequency": Special(does=("renumber_tours",)),
    "tour_mode_choice_simulate": Special(does=("school_escort_tour_modes",)),
    "stop_frequency": Special(does=("school_escort_trips",)),
    "trip_mode_choice": Special(does=("school_escort_trip_modes",)),
}
# the rows a step makes have other ids on the two sides: what names one row on both
SAME_ROW = {
    "tours": ("person", "parent_tour", "tour_category", "tour_type", "tour_type_num"),
    "trips": ("tour", "outbound", "trip_num"),
    "vehicles": ("household", "vehicle_num"),
    "escort_bundles": ("household", "direction", "bundle_num"),
}


CHOICE_SCHEMA = {
    "id": pl.Int64,
    "table": pl.String,
    "household": pl.Int64,
    "activitysim": pl.String,
    "choicegraph": pl.String,
    "p_activitysim": pl.Float64,
    "p_choicegraph": pl.Float64,
    "draw": pl.Float64,
    "distance": pl.Float64,
    "rounding": pl.Boolean,
    "known_fault": pl.String,
}


@dataclass
class ModelFound:
    """One ActivitySim step compared."""

    step: str
    models: list[str]  # the project's steps that do its work
    reads: set[str] = field(default_factory=set)  # the project's models whose logsums they read
    choices: int = 0
    differ: pl.DataFrame = field(default_factory=lambda: pl.DataFrame(schema=CHOICE_SCHEMA))
    logsum: float | None = None  # the largest difference from the logsums ActivitySim wrote
    logsums_differ: int = 0
    rows_alone: dict[str, pl.DataFrame] = field(default_factory=dict)  # table -> the rows that one side alone made
    columns: int = 0  # compared after it
    untold: bool = False  # it had choosers, and ActivitySim's tables do not say what they chose
    gain: float = 0.0  # how well ActivitySim's random numbers explain its choices
    seconds: float = 0.0

    @property
    def rounding(self) -> int:
        return int(self.differ["rounding"].sum())

    @property
    def faults(self) -> int:
        return self.differ.height - self.rounding

    @property
    def differs(self) -> bool:
        return bool(self.faults or self.logsums_differ or self.rows_alone)


def steps_of(project: Project, run: AsimRun) -> tuple[dict[str, list[tuple[PackageDecl, StepDecl]]], list[ModelStep]]:
    """(the project's steps that do each ActivitySim step's work, in run order; the model steps that do none's)."""
    aliases = {v: k for k, v in read_yaml(WIRING)["aliases"].items()}
    owner = {name: step for step, special in SPECIAL.items() for name in special.does}
    mine: dict[str, list[tuple[PackageDecl, StepDecl]]] = {s: [] for s in run.steps}
    others: list[ModelStep] = []
    writes = {(t.package, int(t.step.rpartition(":")[2])): t.writes for t in project.graph.touched}
    for package, i in project.plan.steps:
        pkg = project.declarations.packages[package]
        step = pkg.steps[i]
        used = str(step.options.get("use") or step.label).rpartition(".")[2]
        names = [owner.get(used), aliases.get(used), used, step.label]
        at = next((n for n in names if n in mine), None)
        if at is not None and any(table in project.declarations.entities for table, _ in writes[package, i]):
            mine[at].append((pkg, step))
        elif at is not None:
            continue  # it writes files and changes no table
        elif isinstance(step, ModelStep):
            others.append(step)
    return mine, others


class Checker:
    """The project's steps held against ActivitySim's, one ActivitySim step at a time."""

    def __init__(self, tables: Tables, columns: Columns, base_seed: int, explain: int = 0):
        """explain: of how many differing choosers of each step to work out the utilities."""
        self.tables, self.columns, self.base_seed, self.explain = tables, columns, base_seed, explain
        self.explained: list[tuple[int, pl.DataFrame]] = []  # of the last step: chooser, BoundModel.explain's rows
        self.project = tables.project
        packages = self.project.declarations.packages
        self._touches = {
            id(packages[t.package].steps[int(t.step.rpartition(":")[2])]): t for t in self.project.graph.touched
        }
        self._later: set[tuple[str, str]] = set()  # what the steps after the one checked write

    def check(self, name: str, steps: list[tuple[PackageDecl, StepDecl]]) -> ModelFound:
        """The project's `steps` that do the work of the ActivitySim step `name`; the tables stand as it found them."""
        project, after = self.project, self.tables.at + 1
        self._later = self._written_after(steps)
        special = SPECIAL.get(name, Special())
        found = ModelFound(name, [step.label for _, step in steps])
        chooser = {"": ""}  # the table of the model that draws now
        draws = Draws(self.base_seed, name, lambda stream: _table_of(stream, chooser[""]))
        parts: list[pl.DataFrame] = []
        self.explained = []
        fault = FAULTS.get(name)
        streams, own = project.streams, set()  # own: the columns that hold choices the steps made for themselves
        with project._scratch():
            project.streams = draws
            try:
                self._set_windows(steps)
                for pkg, step in steps:
                    if not isinstance(step, ModelStep):
                        project._run_step(pkg, step, "micro")
                        continue
                    model, _ = project._compiled(step)
                    chooser[""] = model.choosers
                    found.reads |= {Path(file).stem for file in getattr(model, "logsums", {}).values()}
                    theirs = None if special.stay else self._their_choices(pkg, step, model, after)
                    forced = theirs is not None
                    in_windows = getattr(model, "sequence", None) is not None and model.sequence.timetable
                    by_key = getattr(model, "alternatives_entity", None) is not None and not in_windows
                    watch = Watch(draws, model.name, _NONE if theirs is None else theirs, forced, by_key)
                    watch.explain = self.explain - len(self.explained)
                    if fault is not None:
                        watch.fault = lambda bound: fault.bound(bound, self.tables)
                    tap = Tap(see=watch.see, logged=theirs if forced else None)
                    with tapping(tap):
                        result = project._run_step(pkg, step, "micro")
                    self.explained += watch.explained
                    seen = watch.choices()
                    if seen is None and result is not None:
                        seen = self._of_result(step, model, result, special, after)
                    if seen is None and any(len(ids) for ids, _ in watch.logsums):
                        found.untold = True
                    if seen is not None and not watch.took_theirs:
                        own |= _choice_columns(step, model)
                    if seen is not None:
                        parts.append(self._differences(name, pkg, step, model, seen, after))
                        found.choices += len(seen.ids)
                        found.gain += watch.waits()[1]
                    self._hold_logsums(found, model, watch, after)
                if parts:
                    found.differ = pl.concat(parts)
                self._hold_written(name, steps, after, found, own)
            finally:
                project.streams = streams
                chains = project._held.chains
        project._held.chains = chains  # the next step's rounds go on from ActivitySim's last choices
        return found

    def _written_after(self, steps: list[tuple[PackageDecl, StepDecl]]) -> set[tuple[str, str]]:
        """The columns that the project's steps after these write."""
        order = [self._touches[id(p.steps[i])] for p, i in self._plan()]
        last = max(order.index(self._touches[id(s)]) for _, s in steps)
        return {w for t in order[last + 1 :] for w in t.writes}

    def _plan(self) -> list[tuple[PackageDecl, int]]:
        return [(self.project.declarations.packages[name], i) for name, i in self.project.plan.steps]

    # ---------------------------------------------------------------- ActivitySim's side
    def _their_choices(self, pkg: PackageDecl, step: ModelStep, model: Any, after: int) -> pl.DataFrame | None:
        """(key, option): what ActivitySim chose for each chooser, as the choice log holds a choice; None where its
        tables do not say."""
        name = model.choosers
        theirs = self.tables.theirs(name, after)
        if theirs is None:
            return None
        key = pl.col(theirs.columns[0]).cast(pl.Int64).alias("key")
        sequence = getattr(model, "sequence", None)
        if sequence is not None and set(sequence.keep) & set(theirs.columns):
            alts, alt_id = self._alternatives(pkg, step, model)
            shared = [c for c in sequence.keep if c in theirs.columns]
            option = pl.int_range(pl.len(), dtype=pl.Int64) if sequence.timetable else pl.col(alt_id).cast(pl.Int64)
            places = alts.select(*(pl.col(c).cast(pl.Float64) for c in shared), option.alias("option"))
            values = theirs.select(key, *(pl.col(c).cast(pl.Float64) for c in shared))
            return values.join(places, on=shared, how="inner").select("key", "option")
        if "link" in step.options:
            link = self.project.declarations.link(name, step.options["link"])
            column = None if link is None else column_of(link, theirs.columns)
            if column is None:
                return None
            return theirs.select(key, ids_in(column).alias("option")).drop_nulls()
        if step.as_column is None or step.as_column[0] not in theirs.columns:
            return None
        column, label = step.as_column
        if getattr(model, "alternatives_from", None) is not None:
            return theirs.select(key, pl.col(column).cast(pl.Int64).alias("option")).drop_nulls()
        names = _names(model)
        if label is None:
            text = whole(theirs[column]).cast(pl.String)
        else:  # a flag: which of the two alternatives it stands for
            other = [n for n in names if n != label]
            if len(other) != 1:
                return None
            text = theirs[column].cast(pl.Int64).replace_strict([0, 1], [other[0], label], default=None)
        chosen = text.replace_strict(names, list(range(len(names))), default=None, return_dtype=pl.Int64)
        return pl.DataFrame({"key": theirs.select(key)["key"], "option": chosen}).drop_nulls()

    def _alternatives(self, pkg: PackageDecl, step: ModelStep, model: Any) -> tuple[pl.DataFrame, str]:
        """The alternatives of a model that chooses in rounds, and their key."""
        if model.alternatives_entity is None:
            return model.alternatives_table, model.alternatives_from
        entity = model.alternatives_entity
        return self.project.view(entity), self.project.declarations.entities[entity].key

    def _set_windows(self, steps: Iterable[tuple[PackageDecl, StepDecl]]) -> None:
        """The persons' time windows, as ActivitySim's tables hold them, for the models that schedule in them."""
        theirs = self.tables.run.table(WINDOWS, self.tables.at)
        if theirs is None:
            return
        ids = theirs[theirs.columns[0]].to_numpy()
        hours = sorted((c for c in theirs.columns if c.isdigit()), key=int)
        done = set()
        for pkg, step in steps:
            model = self.project._compiled(step)[0] if isinstance(step, ModelStep) else None
            sequence = getattr(model, "sequence", None)
            if model is None or sequence is None or not sequence.timetable or sequence.inside:
                continue
            link = self.project.declarations.link(model.choosers, sequence.timetable)
            if link is not None and link.target == "persons" and model.alternatives_from not in done:
                done.add(model.alternatives_from)
                ctx = StepContext(self.project, pkg, step, "micro")
                ctx.timetable("persons", model.alternatives_from).set_windows(ids, theirs.select(hours).to_numpy())

    # ---------------------------------------------------------------- what differs
    def _differences(
        self, name: str, pkg: PackageDecl, step: ModelStep, model: Any, seen: Choices, after: int
    ) -> pl.DataFrame:
        """The rows of the choices that are not ActivitySim's."""
        at = np.flatnonzero(seen.ours != seen.theirs)
        label = self._labels(pkg, step, model)
        ids = seen.ids[at]
        close = (seen.distance[at] < ROUNDING) & (seen.p_theirs[at] > 0)
        return pl.DataFrame(
            {
                "id": ids,
                "table": [model.choosers] * len(at),
                "household": self.household(model.choosers, ids, after),
                "activitysim": label(seen.theirs[at]),
                "choicegraph": label(seen.ours[at]),
                "p_activitysim": seen.p_theirs[at],
                "p_choicegraph": seen.p_ours[at],
                "draw": seen.draw[at],
                "distance": seen.distance[at],
                "rounding": close,
                "known_fault": [FAULTS[name].says if k else None for k in seen.known[at].tolist()],
            },
            schema=CHOICE_SCHEMA,
        )

    def _labels(self, pkg: PackageDecl, step: ModelStep, model: Any):
        """Options in the words of the tables: a name, a zone's number, a tour's hours."""
        sequence = getattr(model, "sequence", None)
        if getattr(model, "alternatives_from", None) is not None:
            keys, names = None, None
            if sequence is not None and sequence.keep:
                alts, alt_id = self._alternatives(pkg, step, model)
                keep = [c for c in sequence.keep if c in alts.columns and c != "duration"] or [alt_id]
                names = alts.select(pl.concat_str(pl.col(keep).cast(pl.String), separator=" to "))[keep[0]]
                keys = np.arange(alts.height) if sequence.timetable else alts[alt_id].to_numpy()
            if keys is None or names is None:
                return lambda options: [None if o < 0 else str(o) for o in options.tolist()]
            table = dict(zip(keys.tolist(), names.to_list()))
        else:
            table = dict(enumerate(_names(model)))
        return lambda options: [table.get(o, None if o < 0 else str(o)) for o in options.tolist()]

    def household(self, name: str, ids: np.ndarray, at: int) -> pl.Series:
        """The household of each of these rows of a table."""
        if name == "households":
            return pl.Series(ids, dtype=pl.Int64)
        theirs = self.tables.theirs(name, at)
        if theirs is None or "household_id" not in theirs.columns:
            return pl.Series([None] * len(ids), dtype=pl.Int64)
        row = positions(theirs[theirs.columns[0]].to_numpy(), ids)
        return whole(theirs["household_id"])[row]

    def _of_result(
        self, step: ModelStep, model: Any, result: ChoiceResult, special: Special, after: int
    ) -> Choices | None:
        """The choices of a step that went on with its own, from what it logged; None where ActivitySim's tables do not
        say what it chose."""
        theirs = self.tables.theirs(model.choosers, after)
        if special.stay:
            stay = _names(model).index(str(step.own_options(self.project.declarations)[special.stay]))
            kept = [] if theirs is None else theirs[theirs.columns[0]].to_list()
            their = np.where(np.isin(result.keys, kept), stay, 1 - stay)
        elif step.as_column is not None and result.labels is None and theirs is not None:  # the option is the value
            row = positions(theirs[theirs.columns[0]].to_numpy(), result.keys)
            their = whole(theirs[step.as_column[0]])[row].fill_null(-1).cast(pl.Int64).to_numpy()
        else:
            return None
        unknown = np.full(len(result.keys), np.nan)
        return Choices(result.keys, result.options, their, result.prob, unknown, unknown, unknown, unknown > 0)

    def _hold_logsums(self, found: ModelFound, model: Any, watch: Watch, after: int) -> None:
        """The logsums a model worked out against those ActivitySim wrote for its choosers in the same step."""
        theirs, before = (self.tables.theirs(model.choosers, at) for at in (after, after - 1))
        if theirs is None or not watch.logsums:
            return
        column = next((c for c in theirs.columns if "logsum" in c and _is_new(theirs, before, c)), None)
        if column is None:
            return
        ids, ours = (np.concatenate(x) for x in zip(*watch.logsums))
        both = pl.DataFrame({"key": ids, "ours": ours}).join(
            theirs.select(pl.col(theirs.columns[0]).alias("key"), pl.col(column).cast(pl.Float64).alias("theirs")),
            on="key",
        )
        gap = both.select((pl.col("ours") - pl.col("theirs")).abs())["ours"].fill_nan(None).drop_nulls()
        if len(gap):
            found.logsum = max(found.logsum or 0.0, float(gap.max()))  # type: ignore[arg-type]
            found.logsums_differ += int((gap > 1e-4).sum())

    def _hold_written(
        self, name: str, steps: list[tuple[PackageDecl, StepDecl]], after: int, found: ModelFound, own: set[str]
    ) -> None:
        """What the steps wrote besides their choices, against ActivitySim's tables after its step. own: the columns of
        choices the steps made for themselves, which are compared already."""
        if found.differ.height and (own or (found.differ["p_activitysim"] == 0).any()):
            return  # the steps went on with choices that differ, so what they wrote follows from those
        entities = self.project.declarations.entities
        chosen = set().union(*(_choice_columns(s, self.project._compiled(s)[0]) for _, s in steps if _is_model(s)))
        written: dict[str, set[str]] = {}
        for _, step in steps:
            for table, column in self._touches[id(step)].writes:
                if table in entities:
                    written.setdefault(table, set()).add(column)
        for table, columns in written.items():
            theirs = self.tables.theirs(table, after)
            if theirs is not None:
                before = self.tables.theirs(table, after - 1)
                self._hold_table(name, table, columns - own, chosen, theirs, before, found)

    def _hold_table(
        self,
        name: str,
        table: str,
        columns: set[str],
        chosen: set[str],
        theirs: pl.DataFrame,
        before: pl.DataFrame | None,
        found: ModelFound,
    ) -> None:
        """One table that the steps wrote to: its rows, then the columns they name (all of them, where rows are new).
        chosen: the columns that hold choices, which ActivitySim fills for those who had none to make."""
        decl, key = self.project.declarations, self.project.declarations.entities[table].key
        ours = self.project.view(table, set())
        had = pl.Series(key, [], pl.Int64) if before is None else before[before.columns[0]].cast(pl.Int64)
        same = pl.DataFrame({"_ours": had, "_theirs": had})
        if table in SAME_ROW:
            new_ours, new_theirs = self._new_rows(table, ours, theirs, had)
            on = [c for c in SAME_ROW[table] if c in new_ours.columns and c in new_theirs.columns]
            pairs = new_ours.join(new_theirs, on=on, how="full", nulls_equal=True, coalesce=True)
            alone = pairs.filter(pl.col("_ours").is_null() | pl.col("_theirs").is_null())
            if alone.height:  # a row that one side alone made
                found.rows_alone[table] = alone.select(
                    pl.col("_theirs").alias("activitysim"), pl.col("_ours").alias("choicegraph"), *on
                )
            same = pl.concat([same, pairs.select("_ours", "_theirs").drop_nulls()])
            if alone.height:
                columns = set()  # what these rows hold follows from which there are
            elif pairs.height:
                columns = {c for c in ours.columns if c != key}
        columns = columns & set(ours.columns) - {"weight"}
        self._keep_own(table, columns, ours, theirs, same)
        differ = found.differ.filter(pl.col("table") == table)["id"]
        for column in sorted(columns):
            link = decl.link(table, column)
            their_column = column_of(link, theirs.columns) if link is not None else column
            if their_column not in theirs.columns or (table, column) in self.columns.at_fault:
                continue
            a = same.join(ours.select(pl.col(key).alias("_ours"), pl.col(column).alias("ours")), on="_ours", how="left")
            b = theirs.select(pl.col(theirs.columns[0]).alias("_theirs"), pl.col(their_column).alias("theirs"))
            both = a.join(b, on="_theirs", how="left")
            if column in chosen:  # the value most of those without a choice here have is ActivitySim's for none
                both = both.filter(~pl.col("_theirs").is_in(differ.implode()))  # told as choices
                none = both.filter(pl.col("ours").is_null())["theirs"].drop_nulls().mode()
                both = both.filter(pl.col("ours").is_not_null() | ~pl.col("theirs").is_in(none[:1].implode()))
            elif (table, column) in self._later:
                both = both.filter(pl.col("ours").is_not_null())  # a later step fills it
            shown = both.select(pl.col("_theirs").alias(key), activitysim="theirs", choicegraph="ours")
            self.columns.add(name, table, column, shown)

    def _keep_own(
        self, table: str, columns: set[str], ours: pl.DataFrame, theirs: pl.DataFrame, same: pl.DataFrame
    ) -> None:
        """Hand on the columns that ActivitySim's table has no namesake of; links to rows made here have no ids there."""
        decl, key = self.project.declarations, self.project.declarations.entities[table].key
        links = {link.name for link in decl.one_links(table)}
        mine = [c for c in sorted(columns) if c not in theirs.columns and c not in links]
        if mine:
            rows = same.join(ours.select(pl.col(key).alias("_ours"), *mine), on="_ours", how="inner")
            self.tables.keep_own(table, rows.select(pl.col("_theirs").alias(key), *mine))

    def _new_rows(
        self, table: str, ours: pl.DataFrame, theirs: pl.DataFrame, had: pl.Series
    ) -> tuple[pl.DataFrame, pl.DataFrame]:
        """The rows each side made, with what names a row on both."""
        decl, key = self.project.declarations, self.project.declarations.entities[table].key
        names = []
        for c in SAME_ROW[table]:
            link = decl.link(table, c)
            column = c if link is None else column_of(link, theirs.columns)
            if c in ours.columns and column in theirs.columns:
                names.append((c, pl.col(column) if link is None else ids_in(column)))
        new_ours = ours.filter(~pl.col(key).is_in(had.implode()))
        new_theirs = theirs.filter(~pl.col(theirs.columns[0]).is_in(had.implode()))
        return (
            new_ours.select(pl.col(key).alias("_ours"), *(c for c, _ in names)),
            new_theirs.select(pl.col(theirs.columns[0]).alias("_theirs"), *(e.alias(c) for c, e in names)),
        )


_NONE = pl.DataFrame(schema={"key": pl.Int64, "option": pl.Int64})


def _table_of(stream: str, chooser: str) -> str:
    """The ActivitySim table whose rows a stream is asked for: the model's choosers, but a daily pattern's are drawn by
    household, with a number of each person's to rank the members and one for a member beyond the fifth."""
    if chooser == "persons" and stream.startswith("cdap"):
        return "persons" if stream.endswith((".rank", ".apart")) else "households"
    return chooser


def _is_model(step: StepDecl) -> TypeGuard[ModelStep]:
    return isinstance(step, ModelStep)


def _choice_columns(step: ModelStep, model: Any) -> set[str]:
    """The columns of its choosers that a model step's choice goes to."""
    sequence = getattr(model, "sequence", None)
    named = [step.as_column[0] if step.as_column else None, step.options.get("link")]
    return {c for c in (*named, *(sequence.keep if sequence is not None else ())) if c}


def _names(model: Any) -> list[str]:
    names = getattr(model, "alternative_names", None)
    return [str(a) for a in (names if names is not None else model.spec.member_alternatives)]


def _is_new(theirs: pl.DataFrame, before: pl.DataFrame | None, column: str) -> bool:
    """Whether the step wrote this column."""
    if before is None or column not in before.columns:
        return True
    return before.height != theirs.height or not before[column].equals(theirs[column])
