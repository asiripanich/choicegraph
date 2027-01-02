"""Running the project's own steps from ActivitySim's tables, with ActivitySim's random numbers, and noting what differs.

For each ActivitySim step: the project's tables are set to ActivitySim's from just before it, the project's steps that do
its work run whole on a copy of them, as a run would do them, and what they chose and wrote is held against
ActivitySim's tables from just after it. What is special about one ActivitySim step is a line of `SPECIAL`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from choicegraph._yaml import read_yaml
from choicegraph.core.choices.choice import Tap, tapping
from choicegraph.core.packages.declarations import PackageDecl, StepDecl
from choicegraph.core.packages.step_dependencies import ALL, Names, label, stored
from choicegraph.core.project import Project
from choicegraph.core.steps.step_context import StepContext
from choicegraph.core.steps.steps import ModelStep, ShippedStep
from choicegraph.spec_expressions import Ref
from choicegraph.time_windows import I_EMPTY, I_END, I_MIDDLE, I_START, I_START_END, Timetable

from ....core.packages.step_dependencies import node_place
from .activitysim_draws import AHEAD, Draws, lot_draws
from .activitysim_run import AsimRun
from .check_choices import Choices, Watch
from .check_written_tables import Chosen, Written
from .choices import Theirs, columns_of, empty
from .columns import Columns, differing
from .comparison_results import CHOICE_SCHEMA, ModelFound, Uneven
from .known_faults import CHOICES, Fault
from .lot_draws import LotDraws
from .set_tables import WINDOWS, Tables, column_of

LOTS = "lots"  # in place of a mode choice, for a model that chooses the park and ride lots of one
ROUNDING = 1e-6  # a draw this near the edge of ActivitySim's choice fell on the other side of it by rounding
LOGSUM = 1e-4  # logsums are the same to this: ActivitySim keeps skims in single precision
WIRING = Path(__file__).parent.parent / "importer" / "wiring.yaml"

Steps = list[tuple[PackageDecl, StepDecl]]


@dataclass(frozen=True)
class Special:
    """What the tables do not say about one ActivitySim step."""

    does: tuple[str, ...] = ()  # the extension's steps that do its work besides the model of its name
    stay: str = ""  # the setting that names the alternative of the choosers whom ActivitySim's table keeps: they are
    # drawn until they fit each other, so the step goes on with its own choices
    order: tuple[pl.Expr, ...] = ()  # its order of the alternatives: by these, of the columns of their table
    rows: tuple[str, Callable] | None = None  # the table whose rows draw, where it is not the choosers' own, and their
    # ids there, of the ids that the project's step draws with
    # column -> what ActivitySim writes for a row that had no such choice to make, where that is not empty, -1 or False
    fills: Mapping[str, Any] = field(default_factory=dict)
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
        ),
        fills=dict.fromkeys(  # the alternative in which nobody is escorted
            ("school_escorting_outbound", "school_escorting_inbound", "school_escorting_outbound_cond"), 1
        ),
    ),
    "atwork_subtour_mode_choice": Special(does=("atwork_park_and_ride_lot_choice",)),
    "joint_tour_frequency": Special(fills={"joint_tour_frequency": "0_tours", "number_of_participants": 1}),
    "joint_tour_participation": Special(stay="participate"),
    "non_mandatory_tour_frequency": Special(does=("renumber_tours",), fills={"non_mandatory_tour_frequency": 0}),
    "tour_mode_choice_simulate": Special(does=("school_escort_tour_modes",)),
    "stop_frequency": Special(does=("school_escort_trips",)),
    "trip_scheduling_choice": Special(  # the shortest main leg first, then the fewest hours out
        order=(-pl.sum_horizontal("outbound_duration", "inbound_duration"), pl.col("outbound_duration")),
        fills={"leg_schedule": 0},
    ),
    "trip_departure_choice": Special(rows=("tour_legs", lambda leg: leg // 2 + (1 + leg % 2) * 10**9)),
    "trip_mode_choice": Special(does=("school_escort_trip_modes",), keeps_drawn=True),
}


@dataclass(frozen=True)
class Alone:
    """A step of the project's that the ActivitySim run has no step for."""

    step: StepDecl
    writes: Names


@dataclass
class Asked:
    """Who made one choice in the project's steps, several of which may make it for some choosers each."""

    step: ModelStep
    model: Any
    ids: list[np.ndarray] = field(default_factory=list)
    hidden: list[np.ndarray] = field(default_factory=list)  # those of them whose choice could not be compared
    differ: list[pl.DataFrame] = field(default_factory=list)  # of the others, the rows that are not ActivitySim's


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
        self._touched = {node_place(t.step): t for t in project.graph.touched}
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
                    (f"reads what {name} writes", both(writes, self._reads(other))),
                    (f"writes what {name} reads", both(others, self._reads(step))),
                    (f"writes what {name} writes too", both(others, writes)),
                ):
                    if what:
                        out[later, name] = (
                            f"{later} runs before {name} here and after it in ActivitySim, and {does}: {few(what)}"
                        )
                        break
        return list(out.values())

    def _reads(self, step: StepDecl) -> Names:
        """What a step reads, a derived column followed to what it is worked out from."""
        return stored(self.project.declarations, self._touched[self._place[id(step)]].reads)

    def readers(self, writes: Names) -> list[str]:
        """ActivitySim's steps whose work here reads any of this. A step that the extension ships and that takes a whole
        table knows only the columns that the project declares."""
        decl = self.project.declarations
        known = {
            (table, column)
            for table, column in writes
            if column == ALL or column in decl.entities[table].attrs or decl.link(table, column) is not None
        }

        def meets(step: StepDecl) -> bool:
            reads = self._reads(step)
            whole = known if isinstance(step, ShippedStep) else writes
            return bool(both(writes, {r for r in reads if r[1] != ALL}) or both(whole, reads))

        return [name for name, steps in self.steps.items() if any(meets(step) for _, step in steps)]


def few(names: list[str]) -> str:
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def both(writes: Names, others: Names) -> list[str]:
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
                chosen = self._run(found, steps, self._lots(name, steps))
                self.written.hold(found, steps, chosen)
            finally:
                project.streams = streams
                chains = project._held.chains
        project._held.chains = chains  # the next step's rounds go on from ActivitySim's last choices
        fault = CHOICES.get(name)
        if fault is not None and fault.again is not None and found.faults:
            found.differ = self._once_more(fault, found, steps)
        return found

    def _lots(self, name: str, steps: Steps) -> LotDraws | None:
        """ActivitySim's numbers for the park and ride lots that the logsums of the steps draw, if they do: from a first
        run of the steps, which nothing is noted of."""
        project, periods = self.project, set()
        for _, step in steps:
            model = project._compiled(step)[1] if isinstance(step, ModelStep) else None
            for sub in getattr(model, "submodels", {}).values():
                if getattr(sub, "draws_via", False):
                    periods |= {sub.spec.od[end].name for end in ("period", "back_period") if end in sub.spec.od}
        if not periods:
            return None
        lots, explain, waits = (
            lot_draws(self.base_seed, name, sorted(periods, reverse=True)),
            self.explain,
            dict(self._waits),
        )
        self.explain = 0
        with project._scratch():
            try:
                self._run(ModelFound(name, []), steps, lots)
            finally:
                self.explain, self._waits = explain, waits
        lots.settle()
        return lots

    def _once_more(self, fault: Fault, found: ModelFound, steps: Steps) -> pl.DataFrame:
        """The differences, those marked that go when the steps run again with ActivitySim's fault in them. When they all
        do, what else the steps wrote is compared too, which followed from those choices."""
        assert fault.again is not None
        project, streams, explain, again = self.project, self.project.streams, self.explain, ModelFound(found.step, [])
        self.explain = 0
        with project._scratch():
            try:
                with fault.again(self.tables):
                    chosen = self._run(again, steps, self._lots(found.step, steps))
                if found.apart and not chosen.follows:
                    found.apart, found.rows_alone = False, {}
                    self.written.hold(found, steps, chosen)
            finally:
                project.streams, self.explain = streams, explain
        gone = ~pl.col("rounding") & ~pl.col("id").is_in(again.differ["id"].implode())
        return found.differ.with_columns(pl.when(gone).then(pl.lit(fault.says)).alias("known_fault"))

    def _run(self, found: ModelFound, steps: Steps, lots: LotDraws | None = None) -> Chosen:
        """Run the steps and note what differs in `found`. Returns what `Written.hold` has to know of their choices."""
        project, after = self.project, self.tables.at + 1
        special, fault = SPECIAL.get(found.step, Special()), CHOICES.get(found.step)
        chooser = {"": ""}  # the table of the model that draws now
        if special.rows is None:
            draws = Draws(self.base_seed, found.step, lambda stream: _table_of(stream, chooser[""]))
        else:
            table, id_of = special.rows
            draws = Draws(self.base_seed, found.step, lambda stream: table, id_of)
        project.streams, draws.lots = draws, lots
        chosen = Chosen(special.fills)
        asked: dict[tuple, Asked] = {}  # the columns of a choice -> who made it here
        windows = self._set_windows(steps)
        for n, (pkg, step) in enumerate(steps):
            if not isinstance(step, ModelStep):
                project._run_step(pkg, step, "micro")
                continue
            model, _ = project._compiled(step)
            chooser[""] = model.choosers
            if lots is not None:
                lots.by, lots.open_to = _segments_of(model), _hours_left(model, windows, project)
            found.reads |= {Path(file).stem for file in getattr(model, "logsums", {}).values()}
            again = bool((step.options.get("with") or {}).get("pnr"))  # the tours at full lots choose in rounds
            theirs = None if special.stay else self.theirs.of(step, model, after)
            in_windows = getattr(model, "sequence", None) is not None and model.sequence.timetable
            by_key = getattr(model, "alternatives_entity", None) is not None and not in_windows
            waits_of = _mode_choice_of(found.step, model)
            if again:
                if waits_of not in self._waits:
                    self._waits[waits_of] = self._waits_in(found.step, pkg, step, theirs)
                theirs = None  # it has the last round's choices only
            watch = Watch(
                draws,
                model.name,
                theirs,
                by_key,
                counts=AHEAD if waits_of else 1,
                usual=self._waits.get(waits_of),
                in_rounds=again,
                explain=self.explain - len(self.explained),
            )
            if special.order and by_key:
                watch.orders.append(self._order(model.alternatives_entity, special.order))
            if fault is not None:
                watch.fault = lambda bound: fault.bound(bound, self.tables)
            with tapping(Tap(see=watch.see, logged=theirs, without=watch.without)):
                result = project._run_step(pkg, step, "micro")
            self.explained += watch.explained
            if waits_of and (count := watch.shows) is not None and watch.choices() is not None:
                self._waits[waits_of] = count
            columns = {(model.choosers, c) for c in columns_of(step, model)}
            who = asked.setdefault((model.choosers, *sorted(columns)), Asked(step, model))
            ids = [
                *watch.unable,
                *(ids for ids, _ in watch.logsums),
                np.empty(0, np.int64) if result is None else result.keys,
            ]
            who.ids += ids
            seen = watch.choices()
            if seen is None and result is not None:
                seen = self.theirs.of_result(step, model, result, special.stay, after)
            if watch.limit or watch.doubt:
                found.limit = watch.limit or (
                    f"{model.name} has too few choices to tell how many random numbers ActivitySim drew before them; "
                    f"compare more households"
                )
                chosen.follows |= bool(watch.limit)
                who.hidden += ids
            elif seen is not None:
                who.ids.append(seen.ids)
                found.gain += watch.gain
                over = self._taken_over(step, model, steps[n + 1 :])
                by_value = result is not None and result.labels is None and watch.choices() is None
                part, compared = self._differences(found.step, step, model, seen, over, after, by_value)
                found.choices += compared
                found.replaced += len(seen.ids) - compared
                who.differ.append(part)
                chosen.follows |= part.height > 0 and not watch.took_theirs
                # those that hold ActivitySim's choice agree by themselves
                told = part["id"] if watch.took_theirs else pl.Series(seen.ids)
                chosen.told |= {c: pl.concat([told, chosen.told.get(c, told.clear())]) for c in columns}
            elif any(len(ids) for ids, _ in watch.logsums) or not self._told(columns, after):
                written = ", ".join(sorted(f"{table}.{column}" for table, column in columns)) or "a column"
                found.untold = f"ActivitySim's tables have no column of the name that its choice has here ({written})"
            else:
                chosen.unseen |= {w for w in self.written.by(step) if w[1] != ALL}
            if not watch.limit and waits_of != LOTS:
                self._hold_logsums(found, model, watch, after)
        for who in asked.values():
            alone = self._choosers_alone(found, who, special, after)
            for column in columns_of(who.step, who.model):
                at = (who.model.choosers, column)
                chosen.told[at] = pl.concat([alone["id"], chosen.told.get(at, alone["id"].clear())])
        if windows and not chosen.follows:
            self._hold_windows(found, windows, after)
        return chosen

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

    def _waits_in(self, name: str, pkg: PackageDecl, step: ModelStep, theirs: pl.DataFrame | None) -> int:
        """The count of waits before each mode choice of a step that chooses in rounds, from the first round: nearly all of
        its choices are the last ones too."""
        project, streams = self.project, self.project.streams
        model, _ = project._compiled(step)
        draws = Draws(self.base_seed, name, lambda stream: model.choosers)
        watch = Watch(draws, model.name, theirs, in_rounds=True)
        with project._scratch():
            try:
                project.streams = draws
                with tapping(Tap(see=watch.see, logged=theirs)):
                    project._run_step(pkg, step, "micro")
            finally:
                project.streams = streams
        return watch.waits()

    def _set_windows(self, steps: Iterable[tuple[PackageDecl, StepDecl]]) -> dict[str, Timetable]:
        """The persons' time windows, as ActivitySim's tables hold them, for the models that schedule in them: by the
        table of their start and end hours."""
        theirs = self.tables.run.table(WINDOWS, self.tables.at)
        done: dict[str, Timetable] = {}
        for pkg, step in steps:
            model = self.project._compiled(step)[0] if isinstance(step, ModelStep) else None
            sequence = getattr(model, "sequence", None)
            if theirs is None or model is None or sequence is None or not sequence.timetable or sequence.inside:
                continue
            link = self.project.declarations.link(model.choosers, sequence.timetable)
            if link is not None and link.target == "persons" and model.alternatives_from not in done:
                ctx = StepContext(self.project, pkg, step, "micro")
                done[model.alternatives_from] = windows = ctx.timetable("persons", model.alternatives_from)
                windows.set_windows(theirs[:, 0].to_numpy(), _hours(theirs))
        return done

    def _hold_windows(self, found: ModelFound, windows: Mapping[str, Timetable], after: int) -> None:
        """The hours that the steps left each person, against those that ActivitySim's step left: the later models
        schedule in them."""
        theirs = self.tables.run.table(WINDOWS, after)
        if theirs is None:
            return
        ids, there = theirs[:, 0], _hours(theirs)
        for table in windows.values():
            here = table.windows[table.rows(ids.to_numpy())]
            wrong = (here != there).any(axis=1)
            text = {
                side: [_in_words(hours, int(table.periods[0])) if w else "" for hours, w in zip(taken, wrong)]
                for side, taken in (("activitysim", there), ("choicegraph", here))
            }
            self.written.columns.add(found.step, "persons", "hours taken", pl.DataFrame({"person_id": ids, **text}))

    def _differences(
        self,
        name: str,
        step: ModelStep,
        model: Any,
        seen: Choices,
        over: pl.DataFrame,
        after: int,
        by_value: bool,
    ) -> tuple[pl.DataFrame, int]:
        """The rows of the choices that are not ActivitySim's, and how many were compared: all but those that a later step
        replaces, unless ActivitySim's table keeps what was drawn. by_value: an option is the value of the column, such as
        an hour, not the place of an alternative."""
        fault, special = CHOICES.get(name), SPECIAL.get(name, Special())
        replaced = np.zeros(len(seen.ids), dtype=bool) if special.keeps_drawn else np.isin(seen.ids, over["key"])
        at = np.flatnonzero((seen.ours != seen.theirs) & ~replaced)
        ids, words = seen.ids[at], self.theirs.labels(model, by_value)
        known = np.zeros(len(at), dtype=bool)
        if fault is not None and len(at):
            known = (seen.known | fault.taken(seen, over, self.tables))[at]
        differ = pl.DataFrame(
            {
                "table": [model.choosers] * len(at),
                "id": ids,
                "household": self.tables.household(model.choosers, ids, after),
                "activitysim": pl.Series(words(seen.theirs[at]), dtype=pl.String),
                "choicegraph": words(seen.ours[at]),
                "p_activitysim": seen.p_theirs[at],
                "p_choicegraph": seen.p_ours[at],
                "draw": seen.draw[at],
                "distance": seen.distance[at],
                "rounding": (seen.distance[at] < ROUNDING) & (seen.p_theirs[at] > 0),
                "known_fault": [fault.says if fault is not None and k else None for k in known.tolist()],
            },
            schema=CHOICE_SCHEMA,
        )
        said = self.theirs.said(step, model, special.fills, after)
        if differ["activitysim"].null_count() and said is not None:  # a choice that the project's model does not have
            told = differ.select(pl.col("id").alias("key")).join(said, on="key", how="left", maintain_order="left")
            differ = differ.with_columns(pl.coalesce("activitysim", told["said"]).alias("activitysim"))
        return differ, len(seen.ids) - int(replaced.sum())

    def _choosers_alone(self, found: ModelFound, who: Asked, special: Special, after: int) -> pl.DataFrame:
        """Note in `found` the differences of one choice, with those who had it to make on one side alone: by the tables,
        and by the number in ActivitySim's log, as one who chose what its table holds for none (to pay, no tours) looks
        there like one who had no choice. Returns the rows of those who had it in ActivitySim alone."""
        step, model = who.step, who.model
        ids = np.unique(np.concatenate(who.ids))
        missed = self._missed(step, model, ids, special, after)
        made = self.theirs.said(step, model, special.fills, after, made=True)
        differ = [*who.differ, missed]
        if not who.hidden:
            found.choices += missed.height
        elif made is not None:
            here = np.unique(np.concatenate(who.hidden))
            here = here[~np.isin(here, made["key"].to_numpy())]
            only = pl.DataFrame({"id": here, "household": self.tables.household(model.choosers, here, after)})
            alone = {"table": pl.lit(model.choosers), "choicegraph": pl.lit("a choice"), "rounding": pl.lit(False)}
            differ.append(only.with_columns(**alone))
        rows = pl.concat(differ, how="diagonal_relaxed").cast(CHOICE_SCHEMA)  # type: ignore[arg-type]
        # a model that writes in columns of its own (vehicle_allocation) shows its choosers only by them
        columns = columns_of(step, model)
        lots = _mode_choice_of(found.step, model) == LOTS  # of which the log does not say how many chose
        there = self.tables.run.choosers(found.step, min(columns)) if columns and not lots else None
        if there is not None and there != len(ids):
            found.uneven.append(Uneven(model.name, model.choosers, there, len(ids)))
            if there < len(ids) and made is not None:
                unsure = ~pl.col("id").is_in(made["key"].implode())
                words = pl.when(unsure).then(pl.format("{} or no choice", "activitysim")).otherwise("activitysim")
                rows = rows.with_columns(words.alias("activitysim"))
        found.differ = pl.concat([found.differ, rows.select(*CHOICE_SCHEMA)])
        return missed

    def _missed(self, step: ModelStep, model: Any, asked: np.ndarray, special: Special, after: int) -> pl.DataFrame:
        """The choosers for whom ActivitySim's step made this choice and none of the project's steps did: rows of its
        differences, with nothing on the project's side. Not those that the project gives a value in another way (the
        purpose of the trip home): `Written.hold` compares it."""
        none, theirs = pl.DataFrame(schema=CHOICE_SCHEMA), self.tables.theirs(model.choosers, after)
        said = self.theirs.said(step, model, special.fills, after, made=True)
        if special.stay and theirs is not None:  # its table holds those who chose this alternative
            stays = str(step.own_options(self.project.declarations)[special.stay])
            said = theirs.select(pl.first().alias("key"), pl.lit(stays).alias("said"))
        if said is None:
            return none
        if not special.stay:
            asked = np.concatenate([asked, self._holding(model.choosers, columns_of(step, model), after - 1)])
        missed = said.filter(pl.col("said").is_not_null() & ~pl.col("key").is_in(pl.Series(asked).implode()))
        rows = missed.select(
            pl.lit(model.choosers).alias("table"),
            pl.col("key").alias("id"),
            self.tables.household(model.choosers, missed["key"].to_numpy(), after).alias("household"),
            pl.col("said").alias("activitysim"),
            pl.lit(False).alias("rounding"),
        )
        return pl.concat([none, rows], how="diagonal_relaxed").cast(CHOICE_SCHEMA)  # type: ignore[arg-type]

    def _holding(self, table: str, columns: set[str], at: int) -> np.ndarray:
        """The rows of a table that hold a value in these columns that is not ActivitySim's from this place."""
        here, theirs = self.project.view(table, columns), self.tables.theirs(table, at)
        has = pl.Series([False] * here.height)
        for column in columns:
            new, link = ~empty(here[column]), self.project.declarations.link(table, column)
            name = column if link is None or theirs is None else column_of(link, theirs.columns)
            if theirs is not None and name in theirs.columns:
                was = theirs.select(pl.first().alias("key"), pl.col(name).alias("was"))
                was = here.select(pl.first().alias("key")).join(was, on="key", how="left", maintain_order="left")
                new &= pl.Series(differing(here[column], was["was"]))
            has |= new
        return here.filter(has)[:, 0].to_numpy()

    def _hold_logsums(self, found: ModelFound, model: Any, watch: Watch, after: int) -> None:
        """The logsums a model worked out against those ActivitySim wrote for its choosers in the same step."""
        theirs, before = (self.tables.theirs(model.choosers, at) for at in (after, after - 1))
        if theirs is None or not watch.logsums:
            return
        column = next((c for c in theirs.columns if "logsum" in c and _is_new(theirs, before, c)), None)
        if column is None:
            return
        ids, ours = (np.concatenate(x) for x in zip(*watch.logsums))
        last = pl.DataFrame({"key": ids, "ours": ours}).unique("key", keep="last")  # of those who chose in rounds
        both = last.join(
            theirs.select(pl.col(theirs.columns[0]).alias("key"), pl.col(column).cast(pl.Float64).alias("theirs")),
            on="key",
        )
        both = both.with_columns(pl.col("ours", "theirs").fill_nan(None))
        if both["theirs"].null_count() == both.height:  # it wrote those of other rows
            return
        gap = both.select((pl.col("ours") - pl.col("theirs")).abs().alias("gap"))["gap"].drop_nulls()
        if len(gap):
            found.logsum = max(found.logsum or 0.0, float(gap.max()))  # type: ignore[arg-type]
        found.logsums_differ += int((gap > LOGSUM).sum())
        found.logsums_alone += both.filter(pl.col("ours").is_null() != pl.col("theirs").is_null()).height


def _hours(windows: pl.DataFrame) -> np.ndarray:
    """ActivitySim's table of time windows as numbers, (persons, hours of the day)."""
    hours = [c for c in windows.columns if c.isdigit()]
    hours.sort(key=int)
    return windows.select(hours).to_numpy()


def _in_words(hours: np.ndarray, first: int) -> str:
    """A person's time window, the first hour of which has this number: where each of its tours starts and ends."""
    says = {I_EMPTY: "free", I_START: "from", I_END: "to", I_START_END: "at", I_MIDDLE: "in"}
    taken, inside = [], False
    for hour, code in enumerate(hours.tolist(), first):
        if code != (I_MIDDLE if inside else I_EMPTY):
            taken.append(f"{says[code]} {hour}")
        inside = code in (I_START, I_MIDDLE)
    return " ".join(taken) or "none"


def _mode_choice_of(name: str, model: Any) -> str:
    """The mode choice whose preprocessor, with the waits that it draws, ActivitySim's step works out before the choice:
    its own, or that of each logsum it reads. Nothing for a model that is none and reads none."""
    if "mode_choice" in name and getattr(model, "alternatives_from", None) is not None:
        return LOTS  # the lots of the at-work subtours, chosen before their modes
    if "mode_choice" in name:
        return "trips' own" if name.startswith("trip") else "tours' own"
    return " and ".join(sorted(Path(file).stem for file in getattr(model, "logsums", {}).values()))


def _table_of(stream: str, chooser: str) -> str:
    """The ActivitySim table whose rows a stream is asked for: the model's choosers, but a daily pattern's are drawn by
    household, with a number of each person's to rank the members and one for a member beyond the fifth."""
    if chooser == "persons" and stream.startswith("cdap"):
        return "persons" if stream.endswith((".rank", ".apart")) else "households"
    return chooser


def _segments_of(model: Any) -> list[str]:
    """The columns of a model's choosers by which ActivitySim works out its logsums, a group at a time: the segment of a
    destination choice, and the purpose and the number of a tour that gets its hours."""
    keys = [key.ref for key in getattr(model, "keys", {}).values()]
    rounds = getattr(getattr(model, "sequence", None), "rounds", None)
    return [*(ref.name for ref in keys if ref.ns == "chooser"), "tour_purpose", *([rounds] if rounds else [])]


def _hours_left(model: Any, windows: Mapping[str, Timetable], project: Project) -> Callable | None:
    """For the logsums of a tour at each departure time: a function of their rows that says which of them have hours that
    the person has free. ActivitySim leaves the others out."""
    times, sequence = windows.get(getattr(model, "alternatives_from", None) or ""), getattr(model, "sequence", None)
    given = {
        to: ref.name
        for each in getattr(model, "logsum_inputs", {}).values()
        for to, ref in each.items()
        if isinstance(ref, Ref)
    }
    if times is None or sequence is None or not given:
        return None
    alts = project.view(model.alternatives_from)

    def open_to(rows: pl.DataFrame) -> np.ndarray:
        at = [c for c in given if c in rows.columns]
        free = times.feature("fits", rows[sequence.timetable].to_numpy()).astype(bool)
        same = np.ones_like(free)
        for column in at:
            same &= rows[column].to_numpy()[:, None] == alts[given[column]].to_numpy()[None, :]
        return (free & same).any(axis=1)

    return open_to


def _is_new(theirs: pl.DataFrame, before: pl.DataFrame | None, column: str) -> bool:
    """Whether the step wrote this column."""
    if before is None or column not in before.columns:
        return True
    return before.height != theirs.height or not before[column].equals(theirs[column])
