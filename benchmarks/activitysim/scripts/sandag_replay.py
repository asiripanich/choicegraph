"""Check each SANDAG ABM3 model against ActivitySim, choice by choice, without running ActivitySim.

SANDAG's example repository holds the tables ActivitySim wrote after every step of a run on
100 households. ActivitySim draws each chooser's random numbers from a generator seeded with
the chooser's id and the step's name, so its draws can be made again here. For each model this
script:

1. sets the project's tables to what they were in ActivitySim before the step,
2. works out choicegraph's probabilities from them,
3. makes the choices with ActivitySim's own draws, and
4. compares them with the choices ActivitySim made.

Equal probabilities give equal choices, so one that differs points at a difference in the
model, not at chance. Models are checked one by one: a difference in one never reaches the next.

    python benchmarks/activitysim/scripts/sandag_replay.py PATH_TO_SANDAG_REPO [--store SKIMS] [--model NAME]
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl

import choicegraph
from choicegraph.core.project import StepContext
from choicegraph.extensions.activitysim.cdap import cdap_rank
from choicegraph.extensions.activitysim.generation import make_rows

PROJECT = Path(choicegraph.__file__).parent / "extensions/activitysim/projects/sandag"
REFERENCE = "test/regress/reference-pipeline-hh100.parquetpipeline"
YEAR = 2022


# ---------------------------------------------------------------- ActivitySim's random numbers
def _hash32(s: str) -> int:
    return int(hashlib.md5(s.encode()).hexdigest(), 16) & 0xFFFFFFFF


def uniform(channel: str, step: str, ids, skip: int = 0) -> np.ndarray:
    """One uniform draw per row of a table (channel), as ActivitySim makes it in a step,
    after the row's first `skip` draws."""
    prng, base = np.random.RandomState(), _hash32(channel) + _hash32(step)
    out = np.empty(len(ids))
    for k, i in enumerate(ids):
        prng.seed((base + int(i)) % (1 << 32))
        out[k] = prng.rand(skip + 1)[skip]
    return out


def normals(channel: str, step: str, ids, n: int, skip: int = 0) -> np.ndarray:
    """n standard normal draws per row, (rows, n): ActivitySim makes all the lognormal draws of a
    preprocessor at once (assign.py), one after the other from the same seeded generator."""
    prng, base = np.random.RandomState(), _hash32(channel) + _hash32(step)
    out = np.empty((len(ids), n))
    for k, i in enumerate(ids):
        prng.seed((base + int(i)) % (1 << 32))
        prng.rand(skip)
        out[k] = prng.normal(size=n)
    return out


def wait_draws(channel: str, step: str, ids, skip: int = 0) -> dict[str, np.ndarray]:
    """The ride-hail draws of ABM3's mode choice preprocessor: taxi, ride-hail, then shared
    ride-hail, each at the origin and the destination (choicegraph has no use for the last two).
    The six move the offset of later draws on by six."""
    names = ("orig_taxi_draw", "dest_taxi_draw", "orig_tnc_draw", "dest_tnc_draw")
    return dict(zip(names, normals(channel, step, ids, 6, skip).T, strict=False))


def choose(probabilities: np.ndarray, u: np.ndarray) -> np.ndarray:
    """The first alternative whose cumulative probability reaches the draw."""
    return (np.cumsum(probabilities, axis=1) < u[:, None]).sum(axis=1).clip(max=probabilities.shape[1] - 1)


# ---------------------------------------------------------------- the reference run
class Reference:
    def __init__(self, repo: Path):
        self.root = repo / REFERENCE
        self.steps = pl.read_parquet(self.root / "checkpoints.parquet")["checkpoint_name"].to_list()

    def table(self, name: str, step: str, before: bool = False) -> pl.DataFrame | None:
        """A table as it was after a step, or just before it."""
        last = self.steps.index(step) + (0 if before else 1)
        for s in reversed(self.steps[:last]):
            path = self.root / name / f"{s}.parquet"
            if path.exists():
                return pl.read_parquet(path)
        return None


LINKS = {  # table: {reference column: link}
    "households": {},
    "persons": {"workplace_zone_id": "work_zone", "school_zone_id": "school_zone"},
    "vehicles": {"household_id": "household"},
    "tours": {"person_id": "person", "destination": "destination"},
}


class Replay:
    def __init__(self, repo: Path, store: Path):
        self.paths = repo, store
        self.ref = Reference(repo)
        ids = self.ref.root / "households" / "initialize_households.parquet"
        self.cg = choicegraph.open(
            PROJECT, data_dir=str((repo / "data").resolve()), skim_store=str(store), households=str(ids.resolve())
        )
        self.packages = self.cg.declarations.packages
        for s in self.packages["activitysim"].steps:  # zone columns, checked on their own
            if s.kind == "python" and "zones" in str(s.options.get("writes")) or "accessibility_" in str(s.label):
                self.cg._run_step(self.packages["activitysim"], s, YEAR, "micro")
        self._draws()

    def _draws(self) -> None:
        """ActivitySim's random columns of the population: e-bikes and time factors."""
        world = self.cg.world
        hh = self.ref.table("households", "initialize_households")
        world.update(
            "households",
            hh.select("household_id", ebike_draw=pl.when("ebike_owner").then(0.0).otherwise(1.0)),
            YEAR,
        )
        per = self.ref.table("persons", "initialize_households")

        def draw(column, sd):  # the normal draw that gives this time factor
            v = np.log(1 + sd * sd)
            return (pl.col(column).log() + v / 2) / np.sqrt(v)

        world.update(
            "persons",
            per.select(
                "person_id",
                time_factor_work_draw=draw("time_factor_work", 0.7),
                time_factor_nonwork_draw=draw("time_factor_nonwork", 0.6),
            ),
            YEAR,
        )
        logsums = self.ref.table("disaggregate_accessibility", "initialize_households")
        logsums = logsums.join(per.select("person_id", "household_id"), on="person_id")
        world.update("households", logsums.drop("person_id").group_by("household_id").mean(), YEAR)

    def before(self, step: str) -> None:
        """Set the tables to what they were in ActivitySim just before a step: the columns
        choicegraph stores, the links and the rows made so far. Columns it derives are left to it."""
        world = self.cg.world
        for name in ("households", "persons", "vehicles", "tours"):
            df = self.ref.table(name, step, before=True)
            if df is None:
                continue
            e = self.cg.declarations.entities[name]
            stored = [c for c in df.columns if c in e.attrs or c == e.key]
            rows = df.select(stored)
            if name in ("vehicles", "tours"):
                rows = self._vehicles(df) if name == "vehicles" else self._tours(df, step)
                rows = rows.with_columns(pl.lit(None).alias(c) for c in e.attrs if c not in rows.columns)
                rows = rows.select([e.key, *e.attrs])
                have = pl.col(e.key).is_in(world.snapshot(YEAR).raw(name)[e.key].implode())
                for put, some in ((world.update, rows.filter(have)), (world.add, rows.filter(~have))):
                    if some.height:
                        put(name, some, YEAR)
            else:
                world.update(name, rows, YEAR)
            for column, link in LINKS[name].items():
                if column in df.columns:
                    to = df.filter(pl.col(column) > 0)
                    world.link(f"{name}.{link}", to[e.key].to_numpy(), to[column].to_numpy(), YEAR)

    @staticmethod
    def _vehicles(df: pl.DataFrame) -> pl.DataFrame:
        kind = pl.col("vehicle_type").cast(pl.String).str.split("_")
        return df.with_columns(
            body_type=kind.list.get(0), age=kind.list.get(1).cast(pl.Int64), fuel_type=kind.list.get(2)
        )

    def _tours(self, df: pl.DataFrame, step: str) -> pl.DataFrame:
        """What a mile costs in each tour's vehicles: the mean of its type, as in ABM3."""
        vehicles = self.ref.table("vehicles", step, before=True)
        df = df.with_columns(pl.col(pl.Categorical).cast(pl.String))
        if vehicles is None or "vehicle_occup_1" not in df.columns:
            return df
        kinds = vehicles.group_by(pl.col("vehicle_type").cast(pl.String)).agg(pl.col("auto_operating_cost").mean())
        cost = dict(kinds.iter_rows())
        return df.with_columns(
            pl.col(c)
            .replace_strict(cost, default=None, return_dtype=pl.Float64)
            .alias(c.replace(".", "_") + "_auto_operating_cost")
            for c in ("vehicle_occup_1", "vehicle_occup_2", "vehicle_occup_3.5")
        )

    def bind(self, label: str, draws=None):
        """A model bound to the tables as they are. draws: chooser columns in place of random ones,
        worked out from the choosers' ids."""
        pkg = self.packages["activitysim"]
        step = next(s for s in pkg.steps if s.label == label)
        model, compiled = self.cg.model(step)
        ctx, snap = StepContext(self.cg, pkg, step, YEAR, "micro"), self.cg.world.snapshot(YEAR)
        choosers = self.cg._prepare(model, ctx, snap)
        if draws is not None:
            ids = choosers[self.cg.declarations.entities[model.choosers].key].to_numpy()
            choosers = choosers.with_columns(pl.Series(name, v) for name, v in draws(ids).items())
        bound = compiled.bind(snap.context(model.choosers, choosers=choosers, table=ctx.table), choosers)
        return model, np.asarray(bound.ids), bound


def plain(step_name: str, column: str, label: str | None = None, table: str = "persons"):
    """A check of a model with one choice per row: ActivitySim's step, and the column it fills."""

    def check(run: Replay, model: str) -> tuple[int, int]:
        run.before(step_name)
        spec, ids, bound = run.bind(model)
        p = bound.probabilities()
        names = np.array([str(a.name) for a in spec.alternatives])
        ours = names[choose(p, uniform(table, step_name, ids))]
        key = run.cg.declarations.entities[table].key
        theirs = run.ref.table(table, step_name).select(key, column)
        got = theirs.join(pl.DataFrame({key: ids, "ours": ours}), on=key, how="left")
        if label is not None:
            got = got.with_columns(pl.col("ours").eq(label).fill_null(False))
        else:
            got = got.with_columns(pl.col(column).cast(pl.String).replace("", None))
        return len(ids), got.filter(pl.col("ours").ne_missing(pl.col(column))).height

    return check


def mode(step_name: str):
    """A check of a tour mode choice: the logsums and the choices."""

    def check(run: Replay, model: str) -> tuple[int, int]:
        run.before(step_name)
        spec, ids, bound = run.bind(model, draws=lambda ids: wait_draws("tours", step_name, ids))
        names = np.array([str(a.name) for a in spec.alternatives])
        ours = names[choose(bound.probabilities(), uniform("tours", step_name, ids, skip=6))]
        theirs = run.ref.table("tours", step_name).select(
            "tour_id", pl.col("tour_mode").cast(pl.String), "mode_choice_logsum"
        )
        got = pl.DataFrame({"tour_id": ids, "ours": ours, "logsum": bound.logsums()}).join(theirs, on="tour_id")
        off = (got["logsum"] - got["mode_choice_logsum"]).abs()
        print(f"  logsums differ by at most {off.max():.2g}, by over 0.001 for {(off > 1e-3).sum()}")
        return len(ids), got.filter((pl.col("ours") != pl.col("tour_mode")) | (off > 1e-3)).height

    return check


def cdap(run: Replay, model: str) -> tuple[int, int]:
    """A check of the daily patterns and the households' joint tours. ActivitySim ranks the members
    with a person's first draw, then draws a pattern per household and, with a person's second
    draw, a pattern for each member beyond the first five."""
    step_name = "cdap_simulate"
    run.before(step_name)
    pkg = run.packages["activitysim"]
    step = next(s for s in pkg.steps if s.label == model)
    spec, compiled = run.cg.model(step)
    ctx, snap = StepContext(run.cg, pkg, step, YEAR, "micro"), run.cg.world.snapshot(YEAR)
    members, kinds = ctx.table("persons"), step.options["with"]
    ids = members["person_id"].to_numpy()
    columns = (members[c].to_numpy() for c in ("household", "ptype", "age"))
    rank = cdap_rank(*columns, uniform("persons", step_name, ids), kinds["workers"], kinds["children"], 5)
    members = members.with_columns(cdap_rank=pl.Series(rank))
    bound = compiled.bind(snap.context("persons", choosers=members, table=ctx.table), members)
    ours, joint = [], []
    for s, c in bound.classes.items():
        names = np.array(bound.alternative_labels(s))
        # ActivitySim's order: the patterns with a joint tour last, the members' choices as H, M, N
        # (M, N, H in a household of one)
        letters = "MNH" if s == 1 else "HMN"
        order = np.array(
            sorted(range(len(names)), key=lambda j: ("J" in names[j], [letters.index(a) for a in names[j][:s]]))
        )
        pick = names[order][choose(bound.probabilities(s)[:, order], uniform("households", step_name, c["groups"]))]
        joint += zip(c["groups"].tolist(), ["J" in p for p in pick], strict=True)
        for i in range(s):
            who = bound.modelled["person_id"].to_numpy()[c["rows"][:, i]]
            ours += zip(who.tolist(), [p[i] for p in pick], strict=True)
    extra = bound._overflow_bound()
    pick = choose(extra.probabilities(), uniform("persons", step_name, extra.ids, skip=1))
    ours += zip(np.asarray(extra.ids).tolist(), [spec.spec.member_alternatives[j] for j in pick], strict=True)
    a = pl.DataFrame(ours, schema=["person_id", "ours"], orient="row")
    b = pl.DataFrame(joint, schema=["household_id", "ours"], orient="row")
    a = a.join(run.ref.table("persons", step_name), on="person_id")
    b = b.join(run.ref.table("households", step_name), on="household_id")
    differ = a.filter(pl.col("ours") != pl.col("cdap_activity").cast(pl.String)).height
    return a.height + b.height, differ + b.filter(pl.col("ours") != (pl.col("has_joint_tour") == 1)).height


def generated(step_name: str):
    """A check of a tour frequency model: the choices, and the tours they make."""

    def check(run: Replay, model: str) -> tuple[int, int]:
        n, differ = plain(step_name, step_name)(run, model)
        step = next(s for s in run.packages["activitysim"].steps if s.label == model)
        opts = step.options["with"]
        chosen = run.ref.table("persons", step_name).select("person_id", alt=pl.col(step_name).cast(pl.String))
        counts = run.cg.world.snapshot(YEAR).table(opts["counts"]).with_columns(pl.col("alt").cast(pl.String))
        chosen = chosen.join(counts, on="alt")
        rows = SimpleNamespace(keys=chosen["person_id"].to_numpy(), weight=np.ones(chosen.height))
        made = make_rows(rows, chosen.select(opts["types"]).to_numpy(), opts)
        columns = list(opts["columns"].values())
        theirs = run.ref.table("tours", step_name).with_columns(pl.col("tour_type").cast(pl.String))
        ours = {(p, *map(str, r)) for p, *r in made.select("_parent", *columns).iter_rows()}
        theirs = {(p, *map(str, r)) for p, *r in theirs.select("person_id", *columns).iter_rows()}
        print(f"  {len(theirs)} tours, {len(ours ^ theirs)} made or numbered differently")
        return n + len(theirs), differ + len(ours ^ theirs)

    return check


class ActivitySimStreams:
    """ActivitySim's draws in place of choicegraph's random streams, so that a whole step of
    choicegraph's, round after round, makes ActivitySim's choices."""

    def __init__(self, channel: str, step_name: str, skip: int):
        self.draw = lambda ids: uniform(channel, step_name, ids, skip)

    def step(self, name: str):
        return self

    def uniform(self, ids, k: int = 1) -> np.ndarray:
        return self.draw(np.asarray(ids))[:, None]


def schedule(step_name: str, skips: dict[str, int]):
    """A check of a tour scheduling step, whose specs run one after the other on the same time
    windows. skips: each spec's name, with how many draws a tour has used before its choice: six
    for the ride-hail waits of the mode choice logsum. ActivitySim works that logsum out for school
    tours too, though its coefficient there is 0 and choicegraph's spec leaves it out."""

    def check(run: Replay, model: str) -> tuple[int, int]:
        run.before(step_name)
        cg, pkg = run.cg, run.packages["activitysim"]
        cg._timetables.clear()
        cg._chains.clear()
        theirs, streams = run.ref.table("tours", step_name).select("tour_id", "start", "end"), cg.streams
        n, differ = 0, 0
        for name, skip in skips.items():
            step = next(s for s in pkg.steps if s.label == name)
            spec, compiled = cg.model(step)
            ctx, snap = StepContext(cg, pkg, step, YEAR, "micro"), cg.world.snapshot(YEAR)
            choosers = cg._prepare(spec, ctx, snap)
            if skip:
                draws = wait_draws("tours", step_name, choosers["tour_id"].to_numpy())
                choosers = choosers.with_columns(pl.Series(c, v) for c, v in draws.items())
            data = snap.context(spec.choosers, choosers=choosers, table=ctx.table)
            cg.streams = ActivitySimStreams("tours", step_name, skip)
            try:
                result = cg._run_rounds(spec, compiled, snap, data, ctx, choosers)
            finally:
                cg.streams = streams
            times = ctx.table("tdd_alts")[result.options].select(our_start="start", our_end="end")
            got = times.with_columns(tour_id=pl.Series(result.keys)).join(theirs, on="tour_id")
            off = got.filter((pl.col("our_start") != pl.col("start")) | (pl.col("our_end") != pl.col("end"))).height
            print(f"  {name}: {got.height} tours, {off} at other times")
            n, differ = n + got.height, differ + off
        return n, differ

    return check


def school_escorting(run: Replay, model: str) -> tuple[int, int]:
    """A check of school escorting: the three choices, each knowing ActivitySim's earlier ones,
    then the bundles and the tours its choices make. It adds tours, so it runs on tables of its own."""
    step_name = "school_escorting"
    run = Replay(*run.paths)
    run.before(step_name)
    cg, pkg = run.cg, run.packages["activitysim"]
    python = {s.target: s for s in pkg.steps if s.kind == "python"}
    cg._run_step(pkg, python["escorting.participants"], YEAR, "micro")
    theirs = run.ref.table("households", step_name)
    n, differ = 0, 0
    for k, stage in enumerate(("outbound", "inbound", "outbound_cond")):
        _, ids, bound = run.bind(f"school_escorting_{stage}")
        column = f"school_escorting_{stage}"
        ours = bound.alt_ids[choose(bound.probabilities(), uniform("households", step_name, ids, skip=k))]
        got = theirs.select("household_id", pl.col(column).cast(pl.Int64)).join(
            pl.DataFrame({"household_id": ids, "ours": ours}), on="household_id", how="left"
        )
        off = got.filter(pl.col("ours").fill_null(1) != pl.col(column)).height  # 1: nobody to escort
        escorted = got.filter(pl.col(column) > 1).height
        print(
            f"  {stage}: {len(ids)} households with children to escort, {escorted} escort them, {off} choose differently"
        )
        n, differ = n + len(ids), differ + off
        chosen = got.filter(pl.col("ours").is_not_null())
        link = f"households.escort_{stage}"
        cg.world.link(link, chosen["household_id"].to_numpy(), chosen[column].to_numpy(), YEAR)
    cg._run_step(pkg, python["escorting.tours"], YEAR, "micro")

    snap = cg.world.snapshot(YEAR)
    bundles = [
        "direction",
        "bundle_num",
        "escort_type",
        "escortees",
        "school_destinations",
        "school_starts",
        "school_ends",
    ]
    ours = snap.table("escort_bundles").select("household", "chauffeur", *bundles)
    theirs = run.ref.table("escort_bundles", step_name).rename({"school_escort_direction": "direction"})
    theirs = theirs.select("household_id", "chauf_id", *bundles)
    # tours by person, type and number, for choicegraph gives new tours ids of its own. The
    # duration is left out: ActivitySim keeps a moved tour's old one (escorting.py)
    tours = ["tour_type", "tour_num", "tour_count", "tour_type_num", "tour_type_count", "start", "end"]
    tours += ["destination", "school_esc_outbound", "school_esc_inbound", "num_escortees"]
    made = snap.table("tours").select("person", *tours)
    for name, a, b in (
        ("bundles", ours, theirs),
        ("tours", made, run.ref.table("tours", step_name).select("person_id", *tours)),
    ):
        a, b = ({tuple(_plain(v) for v in r) for r in t.iter_rows()} for t in (a, b))
        print(f"  {len(b)} {name}, {len(b - a)} not the same")
        n, differ = n + len(b), differ + len(b - a) + max(len(a) - len(b), 0)
    return n, differ


def _plain(value):
    """A value as both tables write it: whole numbers as integers."""
    return int(value) if isinstance(value, float) else value


CHECKS = {
    "av_ownership": plain("av_ownership", "av_ownership", "owns_av", "households"),
    "auto_ownership": plain("auto_ownership_simulate", "auto_ownership", None, "households"),
    "work_from_home": plain("work_from_home", "work_from_home", "work_at_home"),
    "external_worker_identification": plain("external_worker_identification", "is_external_worker", "work_external"),
    "transit_pass_subsidy": plain("transit_pass_subsidy", "transit_pass_subsidy", "subsidy"),
    "transit_pass_ownership": plain("transit_pass_ownership", "transit_pass_ownership", "pass"),
    "transponder_ownership": plain("transponder_ownership", "transponder_ownership", "Pass", "households"),
    "free_parking": plain("free_parking", "free_parking_at_work", "free"),
    "telecommute_frequency": plain("telecommute_frequency", "telecommute_frequency"),
    "telecommute_status": plain("telecommute_status", "is_telecommuting", "telecommuting"),
    "cdap": cdap,
    "mandatory_tour_frequency": generated("mandatory_tour_frequency"),
    "mandatory_tour_scheduling": schedule(
        "mandatory_tour_scheduling",
        {
            "mandatory_tour_scheduling_work": 6,
            "mandatory_tour_scheduling_school": 6,
            "mandatory_tour_scheduling_univ": 6,
        },
    ),
    "school_escorting": school_escorting,
    "tour_mode_choice": mode("tour_mode_choice_simulate"),
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("repo", type=Path, help="a clone of ActivitySim/sandag-abm3-example")
    ap.add_argument("--store", type=Path, default=Path("skims"), help="the skim store, made when it isn't there")
    ap.add_argument("--model", action="append", choices=list(CHECKS), help="only these models")
    args = ap.parse_args(argv)
    run, bad = Replay(args.repo.resolve(), args.store.resolve()), 0
    for name in args.model or CHECKS:
        n, differ = CHECKS[name](run, name)
        bad += differ > 0
        print(f"{name:34s} {n:5d} choices  {f'{differ} DIFFER' if differ else 'all equal'}")
    return int(bad > 0)


if __name__ == "__main__":
    sys.exit(main())
