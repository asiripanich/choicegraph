"""The MTC example with a demand and supply loop: choicegraph's ActivitySim models make
the trips, AequilibraE assigns them to MTC's 2015 roads, and the congested times go back
to the models until the trips settle.

    python benchmarks/aequilibrae/network.py CACHE_DIR WORK/links.parquet
    python benchmarks/aequilibrae/run_loop.py MTC_DATA WORK [--households 500] [--traffic 20]

MTC_DATA is the data folder of ActivitySim's prototype_mtc example. The project is a copy
of the MTC starter project in WORK, with the aequilibrae package of examples/mtc_small added and its
steps from the daily pattern to the trip modes put inside a loop. Accessibility, work and school
places, cars and parking are chosen once before it. Results go to WORK/results.json.

A run on some of the example's households is scaled up to all of them, and the example's
households (themselves a sample) to all of the 25 zones'. Their roads also
carry the rest of the region's traffic, which the example doesn't have, so they stay
almost empty: --traffic multiplies the trips once more, to see the loop at work on full
roads. Those runs test the loop and say nothing about San Francisco.
"""

import argparse
import json
import logging
import resource
import shutil
import time
from pathlib import Path

import numpy as np
import polars as pl
import yaml

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.core.inputs import input_file, read_input

HERE = Path(__file__).resolve().parent


def read_table(folder: Path, name: str) -> pl.DataFrame:
    return read_input(input_file(folder / name))


STARTER = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
LOOP = HERE.parent.parent / "examples" / "mtc_small"


def make_project(work: Path, links: Path, scale: float, iterations: int, *, sample: bool) -> Path:
    """A project in `work`: the MTC starter, the loop example's aequilibrae package with the traffic scaled, and a
    run: that chooses the long-term choices once, then loops the day's models with the assignment."""
    proj = work / "project"
    shutil.rmtree(proj, ignore_errors=True)
    shutil.copytree(STARTER, proj, ignore=shutil.ignore_patterns("__pycache__", "skims", "prototype_mtc"))
    shutil.copy(LOOP / "adapters.py", proj)  # the network, cut to the region's zones
    top = yaml.safe_load((proj / "project.yaml").read_text())
    top["packages"] = ["mtc", "aequilibrae", "activitysim"]
    top["run"] = [
        "aequilibrae.free_flow",
        "activitysim.accessibility",
        "activitysim.long_term",
        "activitysim.vehicles",
        {
            "loop": {
                "name": "demand_supply",
                "max_iterations": iterations,
                "until": {"demand_change": 0.01},
                "steps": ["activitysim", "aequilibrae.assign"],  # the day's stages, then the roads
            }
        },
        "activitysim.outputs",
    ]
    top["inputs"]["links"] = {"file": str(links), "python": "adapters.py:region_links"}
    top["chunk_mb"] = 256  # a model step takes its choosers in parts this large: 1,454 zones need it
    (proj / "project.yaml").write_text(yaml.safe_dump(top, sort_keys=False))

    entities = proj / "packages" / "mtc" / "entities.yaml"
    doc = yaml.safe_load(entities.read_text())
    key, *columns = pl.read_parquet_schema(links)
    doc["entities"]["links"] = {"key": key, "attrs": columns}
    entities.write_text(yaml.safe_dump(doc, sort_keys=False))

    package = proj / "packages" / "aequilibrae"
    shutil.copytree(LOOP / "packages" / "aequilibrae", package)
    doc = yaml.safe_load((package / "package.yaml").read_text())
    assign = next(s for s in doc["steps"] if s.get("use") == "aequilibrae.assign")
    assign["with"]["scale"] = scale
    (package / "package.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
    if sample:
        # The simulation method closes a zone for good once its share of the workers or students
        # passes its share of the target. A sample has a handful of choosers per zone, so most zones
        # close and the last open ones fill: on 30,000 households two zones near Gilroy drew 10 to 15
        # times their share of jobs, and their one-lane roads kept the peak assignments from settling.
        path = proj / "packages" / "activitysim" / "package.yaml"
        doc = yaml.safe_load(path.read_text())
        for s in doc["steps"]:
            if s.get("use") in ("activitysim.school_location", "activitysim.workplace_location"):
                s.pop("with", None)
        path.write_text(yaml.safe_dump(doc, sort_keys=False))
    return proj


def compare(base, final, demand: pl.DataFrame) -> list[dict]:
    """The driving-alone times of the final iteration against the example's own skims, by
    period: over pairs of different zones, each counted once, and by the trips driven."""
    zones = base.zone_ids
    inside = zones <= 1454  # the rest are gateways, which no resident's trip uses
    pairs = ~np.eye(len(zones), dtype=bool) & np.outer(inside, inside)
    out = []
    for period in ("EA", "AM", "MD", "PM", "EV"):
        ours, theirs = (np.asarray(s.matrix("SOV_TIME", period)).astype(float) for s in (final, base))
        d = demand.filter(pl.col("period") == period)
        o, t = (np.searchsorted(zones, d[c].to_numpy()) for c in ("origin", "destination"))
        w = d["trips"].to_numpy()
        seen = pairs & (theirs > 0)
        out.append(
            {
                "period": period,
                "example": theirs[seen].mean(),
                "ours": ours[seen].mean(),
                "correlation": np.corrcoef(ours[seen], theirs[seen])[0, 1],
                "example_by_trip": (theirs[o, t] * w).sum() / w.sum(),
                "ours_by_trip": (ours[o, t] * w).sum() / w.sum(),
            }
        )
    return [{k: v if isinstance(v, str) else round(float(v), 3) for k, v in row.items()} for row in out]


def main() -> None:
    cli = argparse.ArgumentParser(description="The MTC example with a demand and supply loop.")
    cli.add_argument("data", type=Path)
    cli.add_argument("work", type=Path)
    cli.add_argument("--households", type=int)
    cli.add_argument("--iterations", type=int, default=10)
    cli.add_argument("--traffic", type=float, default=1.0)
    args = cli.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")  # a row per step, on stderr
    data, work, households = args.data.resolve(), args.work.resolve(), args.households
    example = read_table(data, "households").height
    all_households = read_table(data, "land_use")["TOTHH"].sum()
    scale = all_households / example  # od_matrices has scaled --households up to the example's
    sample = scale > 1 or (households or example) < example
    proj = make_project(work, work / "links.parquet", scale * args.traffic, args.iterations, sample=sample)
    problems = describe(proj).problems
    if problems:
        raise SystemExit("\n".join(problems))
    shutil.rmtree(work / "run", ignore_errors=True)
    cg = choicegraph.open(
        proj, data_dir=str(data), skim_store=str(work / "skims"), households=households, run_dir=work / "run"
    )
    catalog = cg.world.skim_catalog
    start = time.perf_counter()
    cg.simulate()
    seconds = time.perf_counter() - start
    links = pl.read_parquet(work / "run" / "assignment" / "links.parquet")
    demand = cg.log.demand.group_by("class").agg(pl.col("trips").sum()).sort("trips", descending=True)
    loops = cg.log.loops.drop("run", "loop")
    result = {
        "households": min(households or example, example),
        "scale": round(scale, 3),
        "traffic": args.traffic,
        "links": cg.view("links").height,
        "seconds": round(seconds, 1),
        "peak_memory_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),  # KB on Linux
        "minutes": compare(catalog.base(), cg.world.current_skims(), cg.log.demand),
        "most_loaded_link_by_period": dict(
            links.group_by("period").agg(pl.col("volume_to_capacity").max()).sort("period").iter_rows()
        ),
        "vehicles_by_class": dict(demand.iter_rows()),
        "iterations": loops.to_dicts(),
    }
    (work / "results.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "iterations"}, indent=2))
    with pl.Config(tbl_cols=-1, tbl_rows=-1, tbl_width_chars=200):
        print(loops)


if __name__ == "__main__":
    main()
