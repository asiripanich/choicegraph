"""Is each policy's result what a planner would expect? For the scenarios of policies.py, once they have run.

    uv run python examples/mtc/loop-region/check_policies.py WORK [--base base] [--prefix ""] [downtown_charge ...]

Reads what the runs saved (the trips, the roads' and the transit lines' volumes) and works the figures out by itself, so it also
checks `choicegraph compare`. EXPECTED says for each scenario which figures should move, and how far, as a range in percent. The
ranges are a planner's rules of thumb, written before any scenario had run and not taken from a study: "LOOK" is not a
fault of the model yet, but a result to explain before anyone uses it.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import polars as pl

TRANSIT, NOT_DRIVING = ("WALK_", "DRIVE_"), ("WALK", "BIKE")
BRIDGE_WEST, BRIDGE_EAST = (2783, 6972), (6973, 2784)  # the Bay Bridge's east span
PLAZAS = [
    (2130, 2142),
    (10602, 10007),
    (2180, 2206),
    (9344, 9345),
    (2242, 2358),
    (10601, 10607),
    (7315, 7339),
    (9969, 10035),
]
PLAZAS += [
    (2786, 2803),
    (9867, 9869),
    (3663, 3650),
    (10183, 3650),
    (3865, 3880),
    (38710, 9895),
    (1679, 1622),
    (10604, 10605),
]
GEARY = r"^(21_38|GEARY_)"  # every 38 bus, and the rail line that takes the place of one

# scenario: {figure: (at least, at most)}, each in percent of the base run
EXPECTED: dict[str, dict[str, tuple[float, float]]] = {
    "same_again": {"trips": (-0.1, 0.1), "vehicle miles": (-0.5, 0.5), "transit boardings": (-0.5, 0.5)},
    "dearer_fuel": {"residents' car miles": (-15, -3), "transit trips": (1, 25), "trips": (-3, 1)},
    "double_tolls": {"toll bridge crossings": (-25, -3), "vehicle miles": (-3, 0.2)},
    "downtown_charge": {"car trips into downtown": (-35, -8), "transit trips": (0.5, 15), "work downtown": (-10, 1)},
    "free_transit": {"transit trips": (15, 70), "transit boardings": (15, 70), "residents' car miles": (-10, -0.2)},
    "bart_twice": {"BART boardings": (10, 60), "transit boardings": (1, 25), "residents' car miles": (-3, 0.2)},
    "geary_rail": {"Geary boardings": (20, 200), "transit boardings": (0, 10), "vehicle miles": (-1, 0.3)},
    "bay_bridge_closed": {"Bay Bridge cars": (-100, -100), "BART boardings": (3, 80), "vehicle hours": (0.5, 30)},
    "wider_101": {"miles on US 101": (1, 20), "vehicle hours": (-4, 0.3), "vehicle miles": (-0.5, 1.5)},
    # a quarter more of downtown's 8% of the jobs is 2% more in all, which the same workers fill: 1.25 / 1.02
    "downtown_jobs_up": {"work downtown": (18, 27), "workers": (0, 0), "transit trips": (0.5, 10)},
    "downtown_jobs_down": {"work downtown": (-28, -19), "workers": (0, 0), "transit trips": (-10, -0.5)},
    "jobs_up_everywhere": {"work downtown": (-2, 2), "workers": (0, 0), "miles to work": (-1, 1)},
    "recession": {"workers": (-11, -8), "work tours": (-13, -7), "vehicle miles": (-6, -0.5)},
    "homes_near_transit": {"people": (8, 12), "transit trips": (11, 40), "residents' car miles": (2, 9)},
    "telework": {"work tours": (-30, -10), "residents' car miles": (-12, -1), "people": (0, 0)},
    "whole_package": {"car trips into downtown": (-50, -10), "transit trips": (15, 90), "vehicle miles": (-10, -0.2)},
    "fuel_times_25": {"residents' car miles": (-97, -45), "transit trips": (30, 500), "people": (0, 0)},
}


def figures(run: Path) -> dict[str, float]:
    """What a run says: people, tours and trips as its own households count, vehicles and riders as the network carries them."""
    demand, supply = run / "outputs" / "activitysim", run / "outputs" / "aequilibrae"
    zones = pl.read_parquet(demand / "final_land_use.parquet", columns=["zone_id", "county_id", "area_type"])
    downtown = zones.filter(pl.col("county_id") == 1, pl.col("area_type") == 0)["zone_id"].implode()
    persons = pl.scan_parquet(demand / "final_persons.parquet")
    tours, trips = (pl.scan_parquet(demand / f"final_{name}.parquet") for name in ("tours", "trips"))
    mode, people, weight = pl.col("trip_mode").cast(pl.String), pl.col("number_of_participants"), pl.col("weight")
    transit = pl.any_horizontal(mode.str.starts_with(t) for t in TRANSIT)
    into = pl.col("destination_id").is_in(downtown) & ~pl.col("origin_id").is_in(downtown)
    car = ~transit & ~mode.is_in(NOT_DRIVING)
    works = pl.col("workplace_zone_id") >= 0
    lazy = [
        persons.select(
            people=weight.sum(),
            workers=weight.filter(works).sum(),
            downtown=weight.filter(works & pl.col("workplace_zone_id").is_in(downtown)).sum(),
            miles=(pl.col("distance_to_work") * weight).filter(works).sum() / weight.filter(works).sum(),
        ),
        tours.select(work=weight.filter(pl.col("tour_type").cast(pl.String) == "work").sum()),
        trips.select(
            trips=(people * weight).sum(),
            transit=(people * weight).filter(transit).sum(),
            driven=(pl.col("auto_distance") * weight).sum(),
            into=(people * weight).filter(into & car).sum(),
        ),
    ]
    p, t, r = (f.row(0, named=True) for f in pl.collect_all(lazy))
    out = {
        "people": p["people"],
        "workers": p["workers"],
        "work downtown": p["downtown"],
        "miles to work": p["miles"],
        "work tours": t["work"],
        "trips": r["trips"],
        "transit trips": r["transit"],
        "residents' car miles": r["driven"],
        "car trips into downtown": r["into"],
    }
    if (supply / "links.parquet").exists():
        links = pl.read_parquet(supply / "links.parquet")
        ends = pl.struct("from_node", "to_node")

        def cars(pairs: list[tuple[int, int]]) -> float:
            return links.filter(ends.is_in([{"from_node": a, "to_node": b} for a, b in pairs]))["volume"].sum()

        out["vehicle miles"] = (links["volume"] * links["distance"]).sum()
        out["vehicle hours"] = (links["volume"] * links["time"]).sum() / 60
        out["toll bridge crossings"] = cars(PLAZAS)
        out["Bay Bridge cars"] = cars([BRIDGE_WEST, BRIDGE_EAST])
    if (supply / "transit.parquet").exists():
        lines = pl.read_parquet(supply / "transit.parquet", columns=["line", "type", "boardings"])
        out["transit boardings"] = lines["boardings"].sum()
        out["BART boardings"] = lines.filter(pl.col("type") == "heavy_rail")["boardings"].sum()
        out["Geary boardings"] = lines.filter(pl.col("line").cast(pl.String).str.contains(GEARY))["boardings"].sum()
    return out


def on_101(run: Path, widened: pl.Series) -> float:
    links = pl.read_parquet(
        run / "outputs" / "aequilibrae" / "links.parquet", columns=["link_id", "volume", "distance"]
    )
    return (
        links.filter(pl.col("link_id").is_in(widened.implode()))
        .select((pl.col("volume") * pl.col("distance")).sum())
        .item()
    )


def finished(run: Path) -> bool:
    return (run / "run.json").exists() and json.loads((run / "run.json").read_text(encoding="utf-8")).get(
        "status"
    ) == "finished"


def how_it_went(run: Path) -> str:
    said = []
    skipped = run / "outputs" / "skipped_households.parquet"
    if skipped.exists() and (n := pl.scan_parquet(skipped).select(pl.len()).collect().item()):
        said.append(f"{n:,} households skipped")
    if (run / "outputs" / "loop.parquet").exists():
        said.append(f"{pl.read_parquet(run / 'outputs' / 'loop.parquet').height} passes")
    return ", ".join(said)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("work", type=Path, help="the folder that build.py built in")
    cli.add_argument("names", nargs="*", help="the scenarios to look at (default: every one that has run)")
    cli.add_argument("--base", default="base", help="the run without a scenario")
    cli.add_argument("--prefix", default="", help="what the runs' names have before the scenario's")
    args = cli.parse_args()
    runs = args.work.resolve() / "project" / "runs"
    if unknown := [n for n in args.names if n not in EXPECTED]:
        cli.error(f"no scenario {', '.join(unknown)}; there are {', '.join(EXPECTED)}")
    names = [n for n in args.names or EXPECTED if finished(runs / f"{args.prefix}{n}")]
    if missing := [n for n in args.names if n not in names]:
        print(f"not finished yet: {', '.join(missing)}")
    if not finished(runs / args.base):
        cli.error(f"{runs / args.base} has not finished: every scenario is set beside it")
    base, look = figures(runs / args.base), 0
    print(f"{args.base}: {how_it_went(runs / args.base)}")
    for name in names:
        run = runs / f"{args.prefix}{name}"
        now, before = figures(run), dict(base)
        if name == "wider_101" and "vehicle miles" in now:
            old, new = (
                pl.read_parquet(args.work / f, columns=["link_id", "capacity"])
                for f in ("links.parquet", f"policies/{name}_links.parquet")
            )
            widened = new.filter(new["capacity"] > old["capacity"])["link_id"]
            now["miles on US 101"], before["miles on US 101"] = on_101(run, widened), on_101(runs / args.base, widened)
        print(f"\n{name}   ({how_it_went(run)})")
        for figure, (low, high) in EXPECTED[name].items():
            if figure not in now or figure not in before:
                print(f"  -     {figure:<26} needs a run with the loop")
                continue
            change = 100 * (now[figure] / before[figure] - 1)
            good = low - 0.05 <= change <= high + 0.05
            look += not good
            told = f"{before[figure]:>14,.1f} {now[figure]:>14,.1f} {change:>+8.1f}%"
            print(f"  {'ok  ' if good else 'LOOK'}  {figure:<26}{told}   expected {low:+g} to {high:+g}%")
    if not names:
        print("\nno scenario has finished yet")
    else:
        checked = f"{len(names)} of {len(args.names or EXPECTED)} scenarios checked"
        print(f"\n{checked}: " + (f"{look} figures to look at" if look else "everything as expected"))


if __name__ == "__main__":
    main()
