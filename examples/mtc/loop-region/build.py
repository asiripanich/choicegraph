"""Build the full-region MTC example: its data, its road network and its project folder.

    python examples/mtc/loop-region/build.py WORK [--households 50000] [--transit] [--shadow-pricing [METHOD]]
                                             [--other-traffic] [--calibrated] [--cache DIR]
    choicegraph run WORK/project --out WORK/run

The data are ActivitySim's prototype_mtc_full example (1,454 zones, 2.8 million households,
1.0 GB, downloaded once into the cache, which defaults to WORK/cache) and MTC's 2015 road
and transit networks (14 MB), and the shapes of its zones (3 MB) for the maps of `choicegraph ui`. The households are a
random sample of that example, or all of them with --households all. The project extends examples/mtc/loop (`extends:` in its project.yaml) with four changes
(README.md): the data and network folders, the scale that stands the sample for every household,
one sampled household to explain, and a limit on the loop's passes. Its run: is the loop's with the limit set
(a project's run: replaces its parent's whole), and its one package file is the loop's aequilibrae package with the scale set,
so that the models and the loop stay the ones mtc/loop has. Transit is opt-in (--transit): without it the
road assignments skim no transit lines (the models read the input transit skims) and no riders are put on the lines.
Shadow pricing is opt-in too (--shadow-pricing, or --shadow-pricing METHOD): without it school and work place location
send people to zones whatever their school places and jobs, as mtc/loop does. --other-traffic adds the traffic that the
households' own cars leave out: trucks, cars from outside the region, and ride hail and taxis. --calibrated takes the
coefficients that were calibrated to MTC's 2015 targets (calibrated/), and sets the project up to be calibrated again (targets.py).
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import polars as pl
import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LOOP = ROOT / "examples" / "mtc" / "loop"
BENCH = ROOT / "benchmarks" / "aequilibrae"
MODELS = ROOT / "choicegraph/extensions/activitysim/projects/mtc/packages/activitysim/models"  # the starter's
CALIBRATED = HERE / "calibrated"
DEFAULT_HOUSEHOLDS = 50_000
LOCATIONS = ("activitysim.school_location", "activitysim.workplace_location")
# How school and work place location find their shadow prices, by method: what each says of the MTC starter's
# settings, which stay where it says nothing (null takes one out: expected has no fail_threshold, and rounds of its
# own). ctramp is left out: it needs size terms of log(1 + supply), which the MTC models do not have
SHADOW_PRICING: dict[str, dict] = {
    "expected": {"method": "expected", "max_iterations": None, "fail_threshold": None},
    "simulation": {"method": "simulation"},
    "daysim": {"method": "daysim"},
}
# A term of work place location for each part of the region that a job is in, by the part its worker lives in
# (persons.home_area of calibrated/entities.yaml), so that the commutes between them can be calibrated
WORK_AREAS = {
    "san_francisco": "dest.county_id == 1",
    "san_mateo": "dest.county_id == 2",
    "santa_clara": "dest.county_id == 3",
    "east_bay": "(dest.county_id == 4 or dest.county_id == 5)",
    "north_bay": "dest.county_id >= 6",
}
# How many pupils a school may take, as a share of its places. Filling every school exactly and the survey's short ways
# to school do not go together: the prices of schools far from where pupils live would grow without end
SCHOOL_ROOM = 1.2
# The shapes of the zones that the MTC starter's map: names, from the commit that its fetch: has
ZONES = "bayarea_rtaz1454_rev1_WGS84"
SHAPES = (
    "https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/1b4bea5ae8dc967b99629ce6a2e0857aac575069/"
    "utilities/geographies"
)
SHAPES_SHA256 = {
    f"{ZONES}.shp": "855c0110f03da0065784c26d4de2d28137d572eb8e4696f2c276a6138c643593",
    f"{ZONES}.dbf": "7c36a2bcda3e803f56ec6c74b33c726a5248613f3d3c9e5daeba90f7b60dfc60",
    f"{ZONES}.prj": "a02a27b1d1982c8516d83398e85a3c8b1aef1713c13ef4d84d7bde17430c07c4",
}
DEFAULT_PASSES = 10  # the loop example's own limit: it stops sooner when the car trips settle


def make_project(
    out: Path,
    data: Path,
    links: Path,
    skims: Path,
    scale: float,
    *,
    passes: int = DEFAULT_PASSES,
    loop: Path = LOOP,
    explain: int | None = None,
    transit: bool = False,
    shadow_pricing: str | None = None,
    other_traffic: bool = False,
    calibrated: bool = False,
) -> Path:
    """A project in `out` that extends the loop example: local.yaml names the folders of the data and the
    skims, and project.yaml names the network's files, scales the trips the roads take by `scale` (steps:), and has the loop's run:, stopping at
    `passes`. The transit network's two tables are beside `links`.

    The loop stops at `passes` if under 1% of the car trips haven't moved by then. `explain` is a household
    whose reasons the run keeps for `choicegraph explain` (none by default). Transit is left out unless
    `transit`: the skims of the lines each pass add 2 to 5 minutes a pass on 4 cores, so by default the
    models read the input transit skims and no riders are put on the lines. `shadow_pricing` is the method (one of
    SHADOW_PRICING) that school and work place location find their prices with; None runs them without.
    `other_traffic` puts the matrices of other_traffic.omx, in `data`, on the roads, and the ride hail and taxi trips.
    `calibrated` takes the coefficients in calibrated/, and adds what calibrating them again needs: the columns that the targets are
    written by, the commute terms, and a second flow, `demand`, of the models alone."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    top = {
        "name": "mtc_region",
        "extends": str(loop.resolve()),  # the models, the loop and the road assignment stay the loop's
        "inputs": {
            "links": {"file": str(links), "python": "adapters.py:region_links"},
            "transit_segments": {"file": str(links.parent / "transit_segments.parquet")},
            "walk_links": {"file": str(links.parent / "walk_links.parquet")},
        },
        "map": {"zones": str(data / f"{ZONES}.shp"), "nodes": str(links.with_name("nodes.parquet"))},
        # what brings the 25-zone example's files, which this project does not read: this script makes its own
        "fetch": dict.fromkeys(yaml.safe_load((loop / "project.yaml").read_text(encoding="utf-8"))["fetch"])
        | {"the example's data": None, "the shapes of the zones": None},
        # household 72220 is the 25-zone example's; the sample may not hold it
        "save": {"reasons": {"households": [explain]} if explain is not None else "none"},
    }
    if shadow_pricing is not None:
        if shadow_pricing not in SHADOW_PRICING:
            raise SystemExit(f"shadow pricing method {shadow_pricing!r}: choose one of {', '.join(SHADOW_PRICING)}")
    run = yaml.safe_load((loop / "project.yaml").read_text(encoding="utf-8"))["run"]
    loops = [e["loop"] for e in run if isinstance(e, dict) and "loop" in e]
    if len(loops) != 1:
        raise SystemExit(f"{loop}: expected one loop in run:, found {len(loops)}")
    loops[0]["max_iterations"] = passes
    if not transit:
        run = [e for e in run if e != "aequilibrae.transit"]
    top["run"] = run  # a project's run: replaces its parent's whole, so it says the loop again
    times = round(scale, 4)
    if transit:  # the transit riders have no invented extra
        top["steps"] = {
            f"aequilibrae.{s}": {"with": {"scale": times}} for s in ("assign", "road_users", "transit_assign")
        }
    else:  # the road assignments skim no lines, and the transit stage's steps are taken out
        top["steps"] = {
            "aequilibrae.free_flow": {"with": {"transit": None}},
            "aequilibrae.assign": {"with": {"scale": times, "transit": None}},
            "aequilibrae.road_users": {"with": {"scale": times, "transit": None}},
            "aequilibrae.od_matrices.transit_trips": None,
            "aequilibrae.transit_assign": None,
        }
    if shadow_pricing is not None:  # the loop example's own steps: turns the starter's off for these two
        top["steps"].update({step: {"shadow_pricing": dict(SHADOW_PRICING[shadow_pricing])} for step in LOCATIONS})
    if other_traffic:
        top["skims"] = ["skims.omx", "other_traffic.omx"]  # each matrix from the last file that has it
        shipped, models = (at / "packages" / "aequilibrae" / "models" for at in (loop, out))
        models.mkdir(parents=True)
        shutil.copyfile(HERE / "all_traffic.yaml", models / "all_traffic.yaml")
        for step in ("road_trips.yaml", "drivers.yaml"):  # that sum the trips, with the classes of that file too
            said = (shipped / step).read_text(encoding="utf-8")
            said = said.replace("classes.yaml#classes", "all_traffic.yaml#classes")
            (models / step).write_text(said, encoding="utf-8")
        for step in ("assign", "road_users"):
            top["steps"][f"aequilibrae.{step}"]["with"]["classes"] = "all_traffic.yaml#classes"
    if calibrated:
        add_commute_terms(out / "packages" / "activitysim" / "models")
        if shadow_pricing == "expected":  # ActivitySim's methods can only fill each school to its share
            cap_schools(out / "packages" / "activitysim" / "models", scale)
        shutil.copyfile(CALIBRATED / "entities.yaml", out / "packages" / "activitysim" / "entities.yaml")
        shutil.copyfile(CALIBRATED / "summaries.yaml", out / "packages" / "activitysim" / "models" / "summaries.yaml")
        shutil.copytree(CALIBRATED / "calibrations", out / "calibrations")
        shutil.copytree(CALIBRATED / "coefficients", out / "coefficients")
        top["coefficients"] = {f.stem: f"coefficients/{f.name}" for f in sorted((out / "coefficients").glob("*.csv"))}
        top["run"] = {"full": run, "demand": ["activitysim"]}  # a calibration's models are not in a loop
    (out / "project.yaml").write_text(yaml.safe_dump(top, sort_keys=False), encoding="utf-8")
    here = {"inputs_dir": str(data), "skims_dir": str(skims.parent)}  # skims.omx's store is the folder skims/ there
    (out / "local.yaml").write_text(yaml.safe_dump(here, sort_keys=False), encoding="utf-8")
    return out


def add_commute_terms(models: Path) -> None:
    """Work place location with the terms of WORK_AREAS, which its sample of zones is then drawn with too: the starter's
    own file with a few lines more, and a row of 0 for each new coefficient."""
    models.mkdir(parents=True)
    key = f"  home_area: {{from: chooser.home_area, values: [{', '.join(WORK_AREAS)}]}}\n"
    terms = "".join(f"  - p.commute_to_{to}[home_area] * ({where})\n" for to, where in WORK_AREAS.items())
    label = f"  home and work area: [{', '.join(f'commute_to_{to}' for to in WORK_AREAS)}]\n"
    spec = (MODELS / "workplace_location.yaml").read_text(encoding="utf-8")
    for heading, lines in (("keys:\n", key), ("utilities:\n", terms), ("labels:\n", label)):
        spec = spec.replace(f"\n{heading}", f"\n{heading}{lines}")
    (models / "workplace_location.yaml").write_text(spec, encoding="utf-8")
    rows = "".join(f"commute_to_{to},{home},0\n" for to in WORK_AREAS for home in WORK_AREAS)
    shipped = (MODELS / "workplace_location.csv").read_text(encoding="utf-8")
    (models / "workplace_location.csv").write_text(f"{shipped.rstrip()}\n{rows}", encoding="utf-8")


def cap_schools(models: Path, scale: float) -> None:
    """School location with a cap on each zone's pupils in place of a share to fill: SCHOOL_ROOM times its places, for
    a sample of one household in `scale`."""
    spec = (MODELS / "school_location.yaml").read_text(encoding="utf-8")
    places = "  supply: >\n"
    if spec.count(places) != 1:
        raise SystemExit(f"{MODELS / 'school_location.yaml'}: expected one `supply: >` to cap")
    capped = f"  balance: ceiling\n{places}    {SCHOOL_ROOM / scale:.6g} *\n"
    (models / "school_location.yaml").write_text(spec.replace(places, capped), encoding="utf-8")


def example_household(data: Path) -> int | None:
    """The first sampled household of 3 or more people with a worker: one with several choices to explain."""
    households = pl.read_parquet(data / "households.parquet")
    found = households.filter((pl.col("PERSONS") >= 3) & (pl.col("workers") >= 1)).sort("HHID")
    return int(found["HHID"][0]) if found.height else None


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("work", type=Path, help="the folder to build in: data/, links.parquet and project/")
    cli.add_argument(
        "--households", default=str(DEFAULT_HOUSEHOLDS), help="a number for a random sample, or `all` for 2.8 million"
    )
    cli.add_argument("--seed", type=int, default=0, help="the sample's seed")
    cli.add_argument(
        "--passes", type=int, default=DEFAULT_PASSES, help="the loop's most passes (it stops sooner when trips settle)"
    )
    cli.add_argument(
        "--explain",
        type=int,
        help="the household whose reasons the run keeps for `choicegraph explain` "
        "(default: the first sampled household of 3 or more people with a worker)",
    )
    cli.add_argument(
        "--transit",
        action="store_true",
        help="skim the transit lines each pass and assign the riders after the loop "
        "(2 to 5 minutes more a pass on 4 cores; without it the models read the input transit skims)",
    )
    cli.add_argument(
        "--shadow-pricing",
        nargs="?",
        const="expected",
        choices=list(SHADOW_PRICING),
        metavar="METHOD",
        help="hold each zone's pupils and workers to its school places and jobs, with this method: "
        f"{', '.join(SHADOW_PRICING)} (default expected; README.md compares them)",
    )
    cli.add_argument(
        "--other-traffic",
        action="store_true",
        help="put trucks, cars from outside the region, ride hail and taxis on the roads too, for a run to set beside "
        "traffic counts",
    )
    cli.add_argument(
        "--calibrated",
        action="store_true",
        help="use the coefficients that were calibrated to MTC's 2015 targets (README.md), and be ready to calibrate them again",
    )
    cli.add_argument("--cache", type=Path, help="where the downloads go and stay (default WORK/cache)")
    args = cli.parse_args()
    work = args.work.resolve()
    cache = (args.cache or work / "cache").resolve()
    sys.path.insert(0, str(BENCH))
    import network
    import region
    import transit

    files = region.fetch(cache, region.SOURCE, region.SHA256)
    links = work / "links.parquet"
    if not links.exists() or not links.with_name("nodes.parquet").exists():  # an earlier version made no nodes
        network.write(network.fetch(cache, network.SOURCE, network.SHA256), links)
    if not (work / "transit_segments.parquet").exists() or not (work / "walk_links.parquet").exists():
        transit.build(cache, work)
    everyone = region.count_households(files)
    wanted = everyone if args.households == "all" else int(args.households)
    data = work / "data"
    n_households, n_persons = region.sample(files, data, wanted, args.seed)
    network.fetch(data, SHAPES, SHAPES_SHA256)
    if args.other_traffic:
        import other_traffic

        other_traffic.build(cache, data / "land_use.parquet", data / "skims.omx", data / "other_traffic.omx")
    scale = everyone / n_households  # each household's trips stand for this many households'
    explain = args.explain if args.explain is not None else example_household(data)
    project = make_project(
        work / "project",
        data,
        links,
        work / "skims",
        scale,
        passes=args.passes,
        explain=explain,
        transit=args.transit,
        shadow_pricing=args.shadow_pricing,
        other_traffic=args.other_traffic,
        calibrated=args.calibrated,
    )
    print(f"{n_households:,} households with {n_persons:,} people; their trips are scaled by {scale:.4g}")
    print(f"the run keeps the reasons of household {explain} (`choicegraph explain`)")
    print(f"run it:  choicegraph run {project} --out {work / 'run'}")


if __name__ == "__main__":
    main()
