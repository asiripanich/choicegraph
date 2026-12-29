"""The test city with a toll on every kilometre that is driven, with every fare doubled, or with work only up to 40, and what its model says of the worth of a
dollar and a minute (`benefits:`), for who gains from a scenario."""

import runpy
from pathlib import Path

import numpy as np

from choicegraph.cli import main
from choicegraph.omx import convert_omx, write_omx
from citydata import CITY, copy_city

TOLL = 0.1  # dollars a kilometre
MODES = ("drive_alone", "shared_ride", "train", "bus", "ferry", "walk", "bike")
TRANSIT = ("train", "bus", "ferry")
MODEL = "packages/travel/models/tour_mode.yaml"
BLOCK = """
benefits:
  money: -p.b_cost / income_scale
  minutes: -p.b_cost * p.wtp_auto_time / income_scale
  check: {money: {train_fare: 1, bus_fare: 1}, minutes: {car_time: 1}}
  income: households.income
  prices: dollars of a made-up year
"""


def edit(path: Path, *swaps) -> None:
    text = path.read_text(encoding="utf-8")
    for old, new in swaps:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")


def skims_of_the_city() -> tuple[np.ndarray, dict]:
    data = runpy.run_path(str(CITY / "data.py"))
    return data["ZONES"], data["_skims"](data["_zones"](np.random.default_rng(7))[2])._m


def make(root: Path) -> Path:
    copy_city(root)
    toll = "drive_alone: {cost: od.car_cost + c.toll * od.dist + dest.parking_cost,"
    edit(root / MODEL, ("drive_alone: {cost: od.car_cost + dest.parking_cost,", toll), ("\nnests:", f"{BLOCK}\nnests:"))
    edit(root / "project.yaml", ("seed: 42", "seed: 42\nmethod: eet\nskims: skims"))
    zones, skims = skims_of_the_city()  # in a store, so that a scenario can change them
    write_omx(root / "skims.omx", zones, [(f"{name}__{period}", m) for (name, period), m in skims.items()])
    convert_omx([root / "skims.omx"], root / "inputs/skims")
    district = '"zone_id": ZONES, "district": (ZONES - 401) // 5 + 1,'
    edit(root / "data.py", ('    world.use_skims(_skims(dist), "zones")\n', ""), ('"zone_id": ZONES,', district))
    edit(root / "packages/travel/entities.yaml", ("[parking_cost, is_cbd]", "[parking_cost, is_cbd, district]"))
    licensed = "      licensed_adult:"
    edit(root / "packages/travel/entities.yaml", (licensed, f"      of_working_age: age < c.retire_at\n{licensed}"))
    edit(root / "packages/travel/steps.py", ('(pl.col("age") < 67)', 'pl.col("of_working_age")'))
    (root / "constants.yaml").write_text("toll: 0\nretire_at: 67\n", encoding="utf-8")
    (root / "scenarios").mkdir()
    for name, change in {
        "toll": f"constants: {{toll: {TOLL}}}",
        "fares": "skims: {times: {'*_fare': 2}}",
        "retired": "constants: {retire_at: 40}",
        "both": f"constants: {{toll: {TOLL}, retire_at: 40}}",
        "tastes": "coefficients: {tour_mode: tastes.csv}",
    }.items():
        (root / "scenarios" / f"{name}.yaml").write_text(f"{change}\n", encoding="utf-8")
    (root / "scenarios/tastes.csv").write_text("name,value\nb_cost,-0.5\n", encoding="utf-8")
    return root


def run(root: Path, name: str, scenario: str = "", homes: int = 600) -> None:
    change = ("--scenario", scenario) if scenario else ()
    how = ("--option", f"households={homes}", "-q", "--no-compile")
    assert main(["run", str(root), "--name", name, *change, *how]) == 0
