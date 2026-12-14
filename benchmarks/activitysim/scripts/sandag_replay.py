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

import numpy as np
import polars as pl

import choicegraph
from choicegraph.core.project import StepContext
from choicegraph.engine import SAMPLE_KEY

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
    for k, (i, done) in enumerate(zip(ids, np.broadcast_to(skip, len(ids)), strict=True)):
        prng.seed((base + int(i)) % (1 << 32))
        prng.rand(done)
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
                have = world.snapshot(YEAR).raw(name).height
                (world.update if have else world.add)(name, rows, YEAR)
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

    def bind(self, label: str, draws=None, picks=None, only=None):
        """A model bound to the tables as they are. draws: chooser columns in place of random ones,
        worked out from the choosers' ids. picks: from the bound sample model, the sample and the
        random columns that go with it. only: these choosers."""
        pkg = self.packages["activitysim"]
        step = next(s for s in pkg.steps if s.label == label)
        model, compiled = self.cg.model(step)
        ctx, snap = StepContext(self.cg, pkg, step, YEAR, "micro"), self.cg.world.snapshot(YEAR)
        choosers = self.cg._prepare(model, ctx, snap)
        if draws is not None:
            ids = choosers[self.cg.declarations.entities[model.choosers].key].to_numpy()
            choosers = choosers.with_columns(pl.Series(name, v) for name, v in draws(ids).items())
        data = snap.context(model.choosers, choosers=choosers, table=ctx.table)
        if model.alternatives_from and model.alternatives_from not in data.tables:
            e = self.cg.declarations.entities[model.alternatives_from]
            data = data.with_table(e.name, ctx.table(e.name), e.key)
        if picks is not None or only is not None:
            choosers = choosers.filter(pl.Series(compiled.keeps(data, choosers)))
        if only is not None:
            choosers = choosers.filter(pl.col(self.cg.declarations.entities[model.choosers].key).is_in(only))
        if picks is not None:
            counts, prob, columns = picks(compiled.submodels[SAMPLE_KEY].bind(data, choosers, apply_filter=False))
            choosers, picks = choosers.with_columns(pl.Series(n, v) for n, v in columns.items()), (counts, prob)
        bound = compiled.bind(data, choosers, picks=picks)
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


def two_zone_picks(zones: pl.DataFrame, sample, size: np.ndarray, closed: np.ndarray, rand, draws: int = 30):
    """ActivitySim's sample for a destination model with two zone levels, from the sample model
    bound by choicegraph: draw large zones by their summed size, then in each a small zone by its
    size. size and closed (by shadow pricing) are (choosers, small zones); rand(i, n) gives n
    uniform draws of chooser i. Returns the times each small zone was drawn, the probability
    ActivitySim corrects for, and how many draws each chooser used."""
    taz, at = np.unique(zones["TAZ"].to_numpy(), return_inverse=True)
    order = np.lexsort((zones["zone_id"].to_numpy(), at))  # small zones by large zone, then number
    U = sample.utilities() - np.log1p(size)  # what distance adds is the same across a large zone
    counts, prob, used = np.zeros(size.shape, dtype=np.int64), np.ones(size.shape), np.zeros(len(size), dtype=int)
    for i in range(len(size)):
        total = np.bincount(at, weights=size[i], minlength=len(taz))
        open_size = np.where(closed[i], 0, size[i])
        left = np.bincount(at, weights=open_size, minlength=len(taz))
        kept = np.flatnonzero(total > 0)
        dist = np.full(len(taz), -np.inf)
        dist[at[size[i] > 0]] = U[i, size[i] > 0]
        u = np.where(left[kept] > 0, dist[kept] + np.log1p(total[kept]), -np.inf)
        p = np.exp(u - u.max())
        p /= p.sum()
        n = min(draws, len(kept))
        used[i] = 2 * n
        r = rand(i, 2 * n)
        drawn = np.sort(np.searchsorted(np.cumsum(p), r[:n], side="right").clip(max=len(kept) - 1))
        for k, u2 in zip(drawn, r[n:], strict=True):
            small = order[(at[order] == kept[k]) & (size[i][order] > 0)]
            q = open_size[small] / left[kept[k]]
            j = int(np.argmax(np.cumsum(q) - u2 > 0))
            counts[i, small[j]] += 1
            prob[i, small[j]] = p[k] * q[j]
    return counts, prob, used


def mode(step_name: str):
    """A check of a tour mode choice: the logsums and the choices."""

    def check(run: Replay, model: str) -> tuple[int, int]:
        run.before(step_name)
        spec, ids, bound = run.bind(model, draws=lambda ids: wait_draws("tours", step_name, ids))
        names = np.array([str(a.name) for a in spec.alternatives])
        ours = names[choose(bound.probabilities(), uniform("tours", step_name, ids, skip=6))]
        theirs = run.ref.table("tours", step_name).with_columns(pl.col(pl.Categorical).cast(pl.String))
        got = pl.DataFrame({"tour_id": ids, "ours": ours, "logsum": bound.logsums()}).join(theirs, on="tour_id")
        off = (got["logsum"] - got["mode_choice_logsum"]).abs()
        print(f"  logsums differ by at most {off.max():.2g}, by over 0.001 for {(off > 1e-3).sum()}")
        # after its tour mode choice ABM3 gives escorted children's school tours their chauffeur's mode
        esc = [c for c in ("school_esc_outbound", "school_esc_inbound") if c in got.columns]
        forced = pl.any_horizontal(pl.col(c).cast(pl.String).is_not_null() for c in esc) if esc else pl.lit(False)
        differ = got.filter((pl.col("ours") != pl.col("tour_mode")) | (off > 1e-3))
        escorted = differ.filter((pl.col("tour_type") == "school") & forced).height
        if escorted:
            print(f"  {escorted} escorted children's school tours take their chauffeur's mode instead, not counted")
        return len(ids), differ.height - escorted

    return check


def location(step_name: str, column: str, logsum: str, segment: str):
    """A check of a work or school location model with ActivitySim's two-zone sampling and its
    "simulation" shadow pricing: after each pass, zones with more than their share close and some
    of the people in them choose again, all with ActivitySim's draws."""
    passes, tolerance, target_threshold, fail = 10, 0.05, 20, 0.01  # shadow_pricing.yaml

    def check(run: Replay, model: str) -> tuple[int, int]:
        run.before(step_name)
        zones = run.cg.world.snapshot(YEAR).table("zones")
        prng, base = np.random.RandomState(), _hash32("persons") + _hash32(step_name)

        def rand(person: int, n: int) -> np.ndarray:  # the person's next draws in this step
            prng.seed((base + person) % (1 << 32))
            out = prng.rand(done[person] + n)[done[person] :]
            done[person] += n
            return out

        done, zone, mode_logsum, of, targets, closed = {}, {}, {}, {}, {}, {}

        def one_pass(only):
            def picks(sample):
                people = [int(i) for i in sample.ids]
                table = sample.compiled.coefficients.filter(pl.col("name").str.starts_with("size_"))
                w = {(n[5:], str(i)): float(v) for n, i, v in table.select("name", "index", "value").iter_rows()}
                names = sorted({n for n, _ in w})
                attr = zones.select(names).to_numpy().astype(float)
                groups = sample.choosers[segment].cast(pl.String).to_list()
                of.update(zip(people, groups, strict=True))
                for i in people:
                    done.setdefault(i, 0)
                size = np.array([attr @ np.array([w[(n, g)] for n in names]) for g in groups])
                shut = np.array([closed.get(g, np.zeros(zones.height, dtype=bool)) for g in groups])
                counts, prob, _ = two_zone_picks(zones, sample, size, shut, lambda k, n: rand(people[k], n))
                skip = np.array([done[i] for i in people])
                for i in people:
                    done[i] += 6
                return counts, prob, wait_draws("persons", step_name, people, skip)

            _, ids, bound = run.bind(model, picks=picks, only=only)
            if not targets:
                labels = sorted(set(bound.shadow_segments().astype(str).tolist()))
                rows = dict(zip(labels, bound.shadow_target_rows(tuple(labels)), strict=True))
                targets.update({g: rows.get(g, next(iter(rows.values()))) for g in set(of.values())})
            u = np.array([rand(int(i), 1)[0] for i in ids])
            got = choose(bound.probabilities(), u)
            tour = bound._submodel_logsum("tour_mode_choice", True)
            for k, i in enumerate(ids.tolist()):
                zone[i], mode_logsum[i] = int(got[k]), float(tour[k, got[k]])

        one_pass(None)
        for _ in range(passes - 1):
            again, off = [], np.zeros(zones.height)
            share = {}
            for g, target in targets.items():
                same = [h for h in targets if np.array_equal(targets[h], target)]
                n = np.bincount([zone[i] for i in zone if of[i] in same], minlength=zones.height)
                with np.errstate(divide="ignore", invalid="ignore"):
                    share[g] = np.nan_to_num((target / target.sum()) / (n / n.sum()), nan=0, posinf=np.inf)
                    ok = (target <= target_threshold) | (np.abs(1 - share[g]) < tolerance)
                off = np.maximum(off, np.where(ok, 0, share[g]))
            if (off > 0).sum() <= np.ceil(fail * zones.height * len(targets)):
                break
            for g, target in targets.items():
                ratio = np.where(np.isinf(share[g]), 0, share[g])
                closed[g] = closed.get(g, np.zeros(zones.height, dtype=bool)) | (ratio <= 1 + tolerance)
                if closed[g].all():
                    continue
                for i in sorted(zone):
                    j = zone[i]
                    if of[i] == g and closed[g][j] and 1 - ratio[j] > tolerance and target[j] > target_threshold:
                        if rand(i, 1)[0] >= ratio[j]:
                            again.append(i)
            if not again:
                break
            one_pass(again)

        ids = sorted(zone)
        numbers = zones["zone_id"].to_numpy()
        ours = pl.DataFrame(
            {"person_id": ids, "ours": numbers[[zone[i] for i in ids]], "logsum": [mode_logsum[i] for i in ids]}
        )
        got = ours.join(run.ref.table("persons", step_name).select("person_id", column, logsum), on="person_id")
        moved = got.filter(pl.col("ours") != pl.col(column)).height
        off = (got["logsum"] - got[logsum]).abs()
        print(f"  mode choice logsums differ by at most {off.max():.2g}")
        return len(ids), moved

    return check


def vehicle_type(run: Replay, model: str) -> tuple[int, int]:
    """Vehicle types are chosen one vehicle number at a time, each seeing the household's earlier
    ones, so the tables hold only the types ActivitySim gave to earlier vehicles."""
    step_name = "vehicle_type_choice"
    run.before(step_name)
    theirs = run.ref.table("vehicles", step_name)
    world, e = run.cg.world, run.cg.declarations.entities["vehicles"]
    rows = run._vehicles(theirs)
    stored = [c for c in e.attrs if c in rows.columns and c != "vehicle_num"]
    total = wrong = 0
    for num in range(1, rows["vehicle_num"].max() + 1):
        now = rows.with_columns(pl.when(pl.col("vehicle_num") < num).then(pl.col(c)).alias(c) for c in stored)
        now = now.select([e.key, *(c for c in e.attrs if c in rows.columns)])
        if world.snapshot(YEAR).raw("vehicles").height:
            world.update("vehicles", now, YEAR)
        else:
            world.add("vehicles", now, YEAR)
            world.link("vehicles.household", rows[e.key].to_numpy(), rows["household_id"].to_numpy(), YEAR)
        ids = rows.filter(pl.col("vehicle_num") == num)[e.key].to_list()
        _, ids, bound = run.bind(model, only=ids)
        types = bound.ctx.table("vehicle_types")
        names = (types["body_type"] + "_" + types["age"].cast(pl.String) + "_" + types["fuel_type"]).to_numpy()
        ours = names[choose(bound.probabilities(), uniform("vehicles", step_name, ids))]
        got = pl.DataFrame({e.key: ids, "ours": ours}).join(theirs, on=e.key)
        total += got.height
        wrong += got.filter(pl.col("ours") != pl.col("vehicle_type").cast(pl.String)).height
    return total, wrong


def operating_cost(run: Replay, name: str) -> tuple[int, int]:
    """The step that scales vehicles' operating costs: no draws, so it runs as it is."""
    step_name = "adjust_auto_operating_cost"
    run.before(step_name)
    pkg = run.packages["activitysim"]
    step = next(s for s in pkg.steps if s.kind == "python" and name in str(s.label))
    run.cg._run_step(pkg, step, YEAR, "micro")
    ours = run.cg.world.snapshot(YEAR).raw("vehicles").select("vehicle_id", ours="auto_operating_cost")
    got = ours.join(run.ref.table("vehicles", step_name), on="vehicle_id")
    return got.height, got.filter((pl.col("ours") - pl.col("auto_operating_cost")).abs() > 1e-6).height


CHECKS = {
    "vehicle_type_choice": vehicle_type,
    "scale_operating_cost": operating_cost,
    "av_ownership": plain("av_ownership", "av_ownership", "owns_av", "households"),
    "auto_ownership": plain("auto_ownership_simulate", "auto_ownership", None, "households"),
    "work_from_home": plain("work_from_home", "work_from_home", "work_at_home"),
    "external_worker_identification": plain("external_worker_identification", "is_external_worker", "work_external"),
    "transit_pass_subsidy": plain("transit_pass_subsidy", "transit_pass_subsidy", "subsidy"),
    "transit_pass_ownership": plain("transit_pass_ownership", "transit_pass_ownership", "pass"),
    "transponder_ownership": plain("transponder_ownership", "transponder_ownership", "Pass", "households"),
    "free_parking": plain("free_parking", "free_parking_at_work", "free"),
    "telecommute_frequency": plain("telecommute_frequency", "telecommute_frequency"),
    "school_location": location("school_location", "school_zone_id", "school_modechoice_logsum", "school_segment"),
    "workplace_location": location(
        "workplace_location", "workplace_zone_id", "workplace_modechoice_logsum", "occupation"
    ),
    "telecommute_status": plain("telecommute_status", "is_telecommuting", "telecommuting"),
    "tour_mode_choice": mode("tour_mode_choice_simulate"),
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("repo", type=Path, help="a clone of ActivitySim/sandag-abm3-example")
    ap.add_argument(
        "--store", type=Path, default=Path("skims"), help="the folder of the skims, made when it isn't there"
    )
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
