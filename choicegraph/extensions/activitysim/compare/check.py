"""Running the project's own steps from ActivitySim's tables, with ActivitySim's random numbers, and noting what differs.

For each ActivitySim step: the project's tables are set to ActivitySim's from just before it, the project's steps that do
its work run whole on a copy of them, as a run would do them, and what they chose and wrote is held against
ActivitySim's tables from just after it. What is special about one ActivitySim step is a line of `SPECIAL`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from choicegraph._yaml import read_yaml
from choicegraph.core.choices.choice import Tap, tapping
from choicegraph.core.packages.decl import PackageDecl, StepDecl
from choicegraph.core.packages.depends import ALL, Names, label, stored
from choicegraph.core.project import Project
from choicegraph.core.steps.step_context import StepContext
from choicegraph.core.steps.steps import ModelStep

from .choices import Theirs, columns_of
from .columns import Columns
from .draws import AHEAD, Draws
from .found import CHOICE_SCHEMA, ModelFound
from .known import CHOICES, Fault
from .run import AsimRun
from .tables import WINDOWS, Tables
from .watch import Choices, Watch
from .written import Written

ROUNDING = 1e-6  # a draw this near the edge of ActivitySim's choice fell on the other side of it by rounding
LOGSUM = 1e-4  # logsums are the same to this: ActivitySim keeps skims in single precision
WIRING = Path(__file__).parent.parent / "importer" / "wiring.yaml"

Steps = list[tuple[PackageDecl, StepDecl]]
Cells = set[tuple[str, str]]  # (table, column)


@dataclass(frozen=True)
class Special:
    """What the tables do not say about one ActivitySim step."""

    does: tuple[str, ...] = ()  # the extension's steps that do its work besides the model of its name
    stay: str = ""  # the setting that names the alternative of the choosers whom ActivitySim's table keeps: they are
    # drawn until they fit each other, so the step goes on with its own choices
    order: tuple[pl.Expr, ...] = ()  # its order of the alternatives: by these, of the columns of their table
    rows: tuple[str, Callable] | None = None  # the table whose rows draw, where it is not the choosers' own, and their
    # ids there, of the ids that the project's step draws with
    # ActivitySim's table keeps what was drawn for the choosers whose choice a later step of the project's replaces: a
    # child in a car is to get the driver's mode, and ActivitySim gives the driver the child's
    keeps_drawn: bool = False


def _in_turn(column: str, *values: Any) -> pl.Expr:
    """An order of a column's values: these, then the others."""
    return pl.col(column).replace_strict(list(values), list(range(len(values))), default=len(values))


SPECIAL = {
    "compute_disaggregate_accessibility": Special(does=("disaggregate_accessibility",)),
    "compute_accessibility": Special(does=("accessibility",)),
    "vehicle_type_choice": Special(
        does=("initialize_vehicles",),
        order=(  # combinatorial_alts of vehicle_type_choice.yaml in prototype_mtc_extended
            _in_turn("body_type", "Car", "Van", "SUV", "Pickup", "Motorcycle"),
            _in_turn("age", *range(1, 21)),
            _in_turn("fuel_type", "Gas", "Diesel", "Hybrid", "PEV", "BEV"),
        ),
    ),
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
    "trip_scheduling_choice": Special(  # the shortest main leg first, then the fewest hours out
        order=(-pl.sum_horizontal("outbound_duration", "inbound_duration"), pl.col("outbound_duration"))
    ),
    "trip_departure_choice": Special(rows=("tour_legs", lambda leg: leg // 2 + (1 + leg % 2) * 10**9)),
    "trip_mode_choice": Special(does=("school_escort_trip_modes",), keeps_drawn=True),
}


@dataclass(frozen=True)
class Alone:
    """A step of the project's that the ActivitySim run has no step for."""

    step: StepDecl
    writes: Names


class Matched:
    """The project's steps that do the work of each ActivitySim step, and what each step reads and writes.

    steps: ActivitySim's step -> the project's, in run order. alone: those that change a table and do none's work.
    files: ActivitySim's steps for which the project has one that writes files and changes no table."""

    def __init__(self, project: Project, run: AsimRun):
        self.project, self._run = project, run
        wiring = read_yaml(WIRING)
        self._called = {v: k for k, v in wiring["aliases"].items()}  # the extension's model -> ActivitySim's step
        self._empties = {self._called.get(m, m): about.get("empties", {}) for m, about in wiring["models"].items()}
        owner = {name: step for step, special in SPECIAL.items() for name in special.does}
        self.steps: dict[str, Steps] = {s: [] for s in run.steps}
        self.alone: list[Alone] = []
        self.files: set[str] = set()
        self._touched = {(t.package, int(t.step.rpartition(":")[2])): t for t in project.graph.touched}
        self._place: dict[int, tuple[str, int]] = {}  # of a step: where its package has it
        for package, i in project.plan.steps:
            pkg = project.declarations.packages[package]
            step = pkg.steps[i]
            self._place[id(step)] = (package, i)
            used = str(step.options.get("use") or step.label).rpartition(".")[2]
            names = [owner.get(used), self._called.get(used), used, step.label]
            at = next((n for n in names if n in self.steps), None)
            changes = {w for w in self.writes(step) if w[0] in project.declarations.entities or w[0] == "skims"}
            if at is not None and changes:
                self.steps[at].append((pkg, step))
            elif at is not None:
                self.files.add(at)
            elif changes or isinstance(step, ModelStep):
                self.alone.append(Alone(step, changes))

    def writes(self, step: StepDecl) -> Names:
        return self._touched[self._place[id(step)]].writes

    def emptied(self) -> dict[str, list[str]]:
        """The columns that each ActivitySim step empties, and that the project's steps for it leave as they are."""
        out = {}
        for name in self.steps.keys() & self._empties.keys():
            written = {column for _, step in self.steps[name] for _, column in self.writes(step)}
            out[name] = [c for c in self._empties[name] if c not in written and ALL not in written]
        return out

    def out_of_order(self) -> list[str]:
        """A line for each two steps that the project runs in the other order than ActivitySim did, where one reads or
        writes what the other writes."""
        order = [self._place[id(step)] for steps in self.steps.values() for _, step in steps]
        ran = {at: k for k, at in enumerate(self.project.plan.steps)}
        if [ran[at] for at in order] == sorted(ran[at] for at in order):
            return []
        out: dict[tuple[str, str], str] = {}
        flat = [(name, step) for name, steps in self.steps.items() for _, step in steps]
        for k, (name, step) in enumerate(flat):
            for later, other in flat[k + 1 :]:
                if later == name or ran[self._place[id(step)]] < ran[self._place[id(other)]] or (later, name) in out:
                    continue
                writes, others = self.writes(step), self.writes(other)
                for does, what in (
                    (f"reads what {name} writes", _both(writes, self._reads(other))),
                    (f"writes what {name} reads", _both(others, self._reads(step))),
                    (f"writes what {name} writes too", _both(others, writes)),
                ):
                    if what:
                        cells = ", ".join(what[:3]) + (f" and {len(what) - 3} more" if len(what) > 3 else "")
                        out[later, name] = (
                            f"{later} runs before {name} here and after it in ActivitySim, and {does}: {cells}"
                        )
                        break
        return list(out.values())

    def _reads(self, step: StepDecl) -> Names:
        """What a step reads, a derived column followed to what it is worked out from."""
        return stored(self.project.declarations, self._touched[self._place[id(step)]].reads)


def _both(writes: Names, others: Names) -> list[str]:
    """What is in both, as text; a step that adds rows to a table touches every column of it."""
    tables = {table for table, column in others}
    rows = {table for table, column in others if column == ALL}
    met = {(t, c) for t, c in writes if (t, c) in others or t in rows or (c == ALL and t in tables)}
    return sorted(label(*w) for w in met if w[0] not in ("log", "skims"))


class Checker:
    """The project's steps held against ActivitySim's, one ActivitySim step at a time."""

    def __init__(self, tables: Tables, columns: Columns, base_seed: int, explain: int = 0):
        """explain: of how many differing choosers of each step to work out the utilities."""
        self.tables, self.project, self.base_seed, self.explain = tables, tables.project, base_seed, explain
        self.theirs, self.written = Theirs(tables), Written(tables, columns)
        self.explained: list[tuple[int, pl.DataFrame]] = []  # of the last step: chooser, BoundModel.explain's rows
        self._waits: dict[str, int] = {}  # what draws waits -> how many a model with enough choices showed

    def check(self, name: str, steps: Steps) -> ModelFound:
        """The project's `steps` that do the work of the ActivitySim step `name`; the tables stand as it found them."""
        project, streams = self.project, self.project.streams
        found = ModelFound(name, [step.label for _, step in steps])
        self.explained = []
        with project._scratch():
            try:
                self.written.hold(found, steps, *self._run(found, steps))
            finally:
                project.streams = streams
                chains = project._held.chains
        project._held.chains = chains  # the next step's rounds go on from ActivitySim's last choices
        fault = CHOICES.get(name)
        if fault is not None and fault.moved_by and found.faults:
            found.differ = self._with_both_hours(fault, found, steps)
        return found

    def _with_both_hours(self, fault: Fault, found: ModelFound, steps: Steps) -> pl.DataFrame:
        """The differences, those marked that go when a tour that a step moved takes up its old hours too."""
        moved = self.tables.hours_of_both(fault.moved_by)
        if not moved.height:
            return found.differ
        project, streams, explain, again = self.project, self.project.streams, self.explain, ModelFound(found.step, [])
        self.explain = 0
        with project._scratch():
            try:
                self.tables.write("tours", moved)
                self._run(again, steps)
            finally:
                project.streams, self.explain = streams, explain
        gone = ~pl.col("rounding") & ~pl.col("id").is_in(again.differ["id"].implode())
        return found.differ.with_columns(pl.when(gone).then(pl.lit(fault.says)).alias("known_fault"))

    def _run(self, found: ModelFound, steps: Steps) -> tuple[Cells, Cells, Cells, bool]:
        """Run the steps and note what differs in `found`. Returns what `Written.hold` has to know of their choices."""
        project, after = self.project, self.tables.at + 1
        special, fault = SPECIAL.get(found.step, Special()), CHOICES.get(found.step)
        chooser = {"": ""}  # the table of the model that draws now
        if special.rows is None:
            draws = Draws(self.base_seed, found.step, lambda stream: _table_of(stream, chooser[""]))
        else:
            table, id_of = special.rows
            draws = Draws(self.base_seed, found.step, lambda stream: table, id_of)
        project.streams = draws
        chosen: Cells = set()  # the columns that hold ActivitySim's choices, taken by the steps
        own: Cells = set()  # those that hold the steps' own choices, which are compared already
        unseen: Cells = set()  # those of models that showed none
        follows = False  # whether the steps went on with a choice that is not ActivitySim's
        self._set_windows(steps)
        for n, (pkg, step) in enumerate(steps):
            if not isinstance(step, ModelStep):
                project._run_step(pkg, step, "micro")
                continue
            model, _ = project._compiled(step)
            chooser[""] = model.choosers
            found.reads |= {Path(file).stem for file in getattr(model, "logsums", {}).values()}
            theirs = None if special.stay else self.theirs.of(step, model, after)
            in_windows = getattr(model, "sequence", None) is not None and model.sequence.timetable
            by_key = getattr(model, "alternatives_entity", None) is not None and not in_windows
            waits_of = _mode_choice_of(found.step, model)
            watch = Watch(
                draws,
                model.name,
                theirs,
                by_key,
                counts=AHEAD if waits_of else 1,
                usual=self._waits.get(waits_of),
                explain=self.explain - len(self.explained),
            )
            if special.order and by_key:
                watch.orders.append(self._order(model.alternatives_entity, special.order))
            if fault is not None:
                watch.fault = lambda bound: fault.bound(bound, self.tables)
            with tapping(Tap(see=watch.see, logged=theirs)):
                result = project._run_step(pkg, step, "micro")
            self.explained += watch.explained
            if waits_of and (count := watch.shows) is not None and watch.choices() is not None:
                self._waits[waits_of] = count
            columns = {(model.choosers, c) for c in columns_of(step, model)}
            seen = watch.choices()
            if seen is None and result is not None:
                seen = self.theirs.of_result(step, model, result, special.stay, after)
            if watch.limit or watch.doubt:
                found.limit = watch.limit or (
                    f"{model.name} has too few choices to tell how many random numbers ActivitySim drew before them; "
                    f"compare more households"
                )
                follows |= bool(watch.limit)
            elif seen is not None:
                found.gain += watch.gain
                over = self._taken_over(step, model, steps[n + 1 :])
                part, compared = self._differences(found.step, model, seen, over, after)
                found.choices += compared
                found.differ = pl.concat([found.differ, part])
                follows |= part.height > 0 and not watch.took_theirs
                chosen |= columns if watch.took_theirs else set()
                own |= set() if watch.took_theirs else columns
            elif any(len(ids) for ids, _ in watch.logsums) or not self._told(columns, after):
                written = ", ".join(sorted(f"{table}.{column}" for table, column in columns)) or "a column"
                found.untold = f"ActivitySim's tables have no column of the name that its choice has here ({written})"
            else:
                unseen |= {w for w in self.written.by(step) if w[1] != "*"}
            self._hold_logsums(found, model, watch, after)
        return chosen, unseen, own, follows

    def _told(self, columns: set[tuple[str, str]], after: int) -> bool:
        """Whether ActivitySim's tables have one of the columns that a step's choice goes to, if it goes to any."""
        return not columns or any(column in self.tables.columns_of(table, after) for table, column in columns)

    def _order(self, entity: str, by: tuple[pl.Expr, ...]) -> np.ndarray:
        """The rows of an alternatives' table in ActivitySim's order; as they are where it holds other values."""
        return self.project.view(entity).with_row_index("_at").sort(*by, "_at")["_at"].to_numpy()

    def _taken_over(self, step: ModelStep, model: Any, later: Steps) -> pl.DataFrame:
        """(key, of): the choosers whose choice a later step of the same ActivitySim step replaces, and whose choice they
        get, if it is one's (a child in a car takes the driver's mode). Found by giving each row its own id for a choice
        and looking whose came out."""
        table, column = model.choosers, step.as_column[0] if step.as_column else ""
        over = [(pkg, s) for pkg, s in later if (table, column) in self.written.by(s)]
        if not over:
            return pl.DataFrame(schema={"key": pl.Int64, "of": pl.Int64})
        key = self.project.declarations.entities[table].key
        with self.project._scratch():
            ids = self.project.view(table, set())[key]
            self.tables.write(table, pl.DataFrame({key: ids, column: ids.cast(pl.String)}))
            for pkg, s in over:
                self.project._run_step(pkg, s, "micro")
            now = self.project.view(table, {column}).filter(pl.col(key).is_in(ids.implode()))
        of = pl.col(column).cast(pl.String)
        now = now.filter(of.ne_missing(pl.col(key).cast(pl.String)))
        return now.select(pl.col(key).cast(pl.Int64).alias("key"), of.cast(pl.Int64, strict=False).alias("of"))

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

    def _differences(
        self, name: str, model: Any, seen: Choices, over: pl.DataFrame, after: int
    ) -> tuple[pl.DataFrame, int]:
        """The rows of the choices that are not ActivitySim's, and how many were compared: all but those that a later step
        replaces, unless ActivitySim's table keeps what was drawn."""
        fault, special = CHOICES.get(name), SPECIAL.get(name, Special())
        replaced = np.zeros(len(seen.ids), dtype=bool) if special.keeps_drawn else np.isin(seen.ids, over["key"])
        at = np.flatnonzero((seen.ours != seen.theirs) & ~replaced)
        label, ids = self.theirs.labels(model), seen.ids[at]
        known = np.zeros(len(at), dtype=bool) if fault is None else (seen.known | fault.taken(seen, over))[at]
        differ = pl.DataFrame(
            {
                "table": [model.choosers] * len(at),
                "id": ids,
                "household": self.tables.household(model.choosers, ids, after),
                "activitysim": label(seen.theirs[at]),
                "choicegraph": label(seen.ours[at]),
                "p_activitysim": seen.p_theirs[at],
                "p_choicegraph": seen.p_ours[at],
                "draw": seen.draw[at],
                "distance": seen.distance[at],
                "rounding": (seen.distance[at] < ROUNDING) & (seen.p_theirs[at] > 0),
                "known_fault": [fault.says if fault is not None and k else None for k in known.tolist()],
            },
            schema=CHOICE_SCHEMA,
        )
        return differ, len(seen.ids) - int(replaced.sum())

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
            found.logsums_differ += int((gap > LOGSUM).sum())


def _mode_choice_of(name: str, model: Any) -> str:
    """The mode choice whose preprocessor, with the waits that it draws, ActivitySim's step works out before the choice:
    its own, or that of each logsum it reads. Nothing for a model that is none and reads none."""
    if "mode_choice" in name:
        return "trips' own" if name.startswith("trip") else "tours' own"
    return " and ".join(sorted(Path(file).stem for file in getattr(model, "logsums", {}).values()))


def _table_of(stream: str, chooser: str) -> str:
    """The ActivitySim table whose rows a stream is asked for: the model's choosers, but a daily pattern's are drawn by
    household, with a number of each person's to rank the members and one for a member beyond the fifth."""
    if chooser == "persons" and stream.startswith("cdap"):
        return "persons" if stream.endswith((".rank", ".apart")) else "households"
    return chooser


def _is_new(theirs: pl.DataFrame, before: pl.DataFrame | None, column: str) -> bool:
    """Whether the step wrote this column."""
    if before is None or column not in before.columns:
        return True
    return before.height != theirs.height or not before[column].equals(theirs[column])
