"""The test city: tests/data/city, one year of travel, land use and housing on synthetic data."""

import os
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path

import yaml

from choicegraph.core.choices.choice import ChoiceResult

CITY = Path(__file__).resolve().parent / "data" / "city"
PACKAGES = ("travel", "landuse", "housing")


def chunk_counts(monkeypatch) -> list[int]:
    """The number of chunks (or rounds) of each model that runs from now on in more than one, as they are joined."""
    seen: list[int] = []
    joined = ChoiceResult.joined

    def counting(parts):
        if len(parts) > 1:
            seen.append(len(parts))
        return joined(parts)

    monkeypatch.setattr(ChoiceResult, "joined", counting)
    return seen


def dies_after(name: str) -> Callable[..., None]:
    """An os.unlink for a process that is killed when it has deleted a file called `name`."""
    unlink = os.unlink

    def dies(path, **at) -> None:
        unlink(path, **at)
        if Path(path).name == name:
            raise KeyboardInterrupt

    return dies


def copy_city(dest: Path, *packages: str) -> Path:
    """A copy of the city in dest to edit, with only these packages (default: travel) and run order."""
    keep = packages or ("travel",)
    others = [p for p in PACKAGES if p not in keep]
    shutil.copytree(CITY, dest, ignore=shutil.ignore_patterns("__pycache__", "runs", "history", *others))
    project = dest / "project.yaml"
    text, run = project.read_text(encoding="utf-8"), f"run: [{', '.join(PACKAGES)}]"
    assert run in text
    project.write_text(text.replace(run, f"run: [{', '.join(keep)}]"), encoding="utf-8")
    return dest


def add_step(city: Path, step: str, code: str = "", models: Mapping[str, str] = {}) -> Path:
    """The copy `city` with one more step before tour_mode: `step` its lines in package.yaml (`  - model: ...`), `code`
    what it adds to steps.py and `models` the files it adds to models/, by name."""
    travel = city / "packages" / "travel"
    package, at = travel / "package.yaml", "  - model: models/tour_mode.yaml\n"
    text = package.read_text(encoding="utf-8")
    assert at in text
    package.write_text(text.replace(at, step + at), encoding="utf-8")
    if code:
        (travel / "steps.py").write_text((travel / "steps.py").read_text(encoding="utf-8") + code, encoding="utf-8")
    for name, content in models.items():
        (travel / "models" / name).write_text(content, encoding="utf-8")
    return city


DESTINATION = """
model: tour_destination
unit: tours
alternatives: [zone]
alternatives_from: zones
logsums: {tour_mode: tour_mode.yaml}
utilities:
  - p.b_ls * logsum.tour_mode
  - p.b_cbd * dest.is_cbd
coefficients: tour_destination.csv
"""


def copy_with_destination(dest: Path, spec: str = DESTINATION, b_cbd: float = 0.0) -> Path:
    """A copy of the city whose tours first choose a destination, a model (`spec`) that reads tour_mode's logsum."""
    coefficients = f"name,index,value,note\nb_ls,*,1.0,\nb_cbd,*,{b_cbd},\n"
    models = {"tour_destination.yaml": spec, "tour_destination.csv": coefficients}
    return add_step(copy_city(dest), "  - model: models/tour_destination.yaml\n", models=models)


LOOP_PACKAGE = """package: travel
description: Workers choose how to travel to work, and the cars they drive slow the roads, until the two agree.
steps:
  - stage: tours
    python: steps.make_tours
    description: one work tour per worker
    reads: [persons]
    writes: [tours]
  - stage: demand_supply
    model: models/tour_mode.yaml   # demand: each tour chooses its mode
    as: tour_mode
  - od_matrices:                   # sum the car tours into matrices
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
  - python: steps.assign           # supply: new car times from those matrices
    description: car time to a zone rises with the cars arriving there
    reads: [od_matrices.demand]
    writes: [skims.car_time]
"""

LOOP_RUN = """run:
  - travel.tours
  - loop:
      name: demand_supply
      max_iterations: 12
      until: {demand_change: 0.05}       # stop when under 5% of trips moved
      steps: [travel.demand_supply]
"""

LOOP_CLASSES = """# What od_matrices sums: one matrix per class and period, in vehicles.
classes:
  car: {modes: [drive_alone, shared_ride], occupancy: {shared_ride: 2}}
"""

LOOP_SUMMARIES = """  mode_share: {from: tours, share_of: tour_mode}
  mode_share_by_income: {from: tours, share_of: tour_mode, within: [income_group]}
"""


def copy_loop(dest: Path, passes: int = 12) -> Path:
    """A copy of the city's travel package alone, with its steps in a demand and supply loop to edit, of `passes` at most
    (it settles in its fifth)."""
    copy_city(dest)
    travel = dest / "packages" / "travel"
    (travel / "package.yaml").write_text(LOOP_PACKAGE, encoding="utf-8")
    project = dest / "project.yaml"
    assert "run: [travel]" in project.read_text(encoding="utf-8")
    loop = LOOP_RUN.replace("max_iterations: 12", f"max_iterations: {passes}")
    project.write_text(
        project.read_text(encoding="utf-8").replace("run: [travel]", loop.rstrip("\n")), encoding="utf-8"
    )
    # not in the city itself: tests/data's YAML are checked as specs
    (travel / "supply.yaml").write_text(LOOP_CLASSES, encoding="utf-8")
    # tour_mode is a column of tours only inside the loop
    with (travel / "models" / "summaries.yaml").open("a", encoding="utf-8") as f:
        f.write(LOOP_SUMMARIES)
    return dest


def child_of(parent: Path, folder: Path, **top) -> Path:
    """A project at `folder` that extends `parent` and sets only `top`."""
    folder.mkdir(parents=True)
    (folder / "project.yaml").write_text(
        yaml.safe_dump({"extends": str(parent), **top}, sort_keys=False), encoding="utf-8"
    )
    return folder


class Ended:
    """A child process that has ended (what core.several_runs.start gives back)."""

    def __init__(self, returncode: int):
        self.returncode = returncode

    def poll(self) -> int:
        return self.returncode

    wait = poll


# ------------------------------------------------------------------ what a run holds
def tables(project) -> dict:
    """Every table of a run, in the order of its key."""
    out = {}
    for entity in sorted({v["entity"] for v in project._held.chosen()}):
        df = project.view(entity)
        out[entity] = df.sort(df.columns[0])
    return out


def assert_same(a, b) -> None:
    """Two runs hold the same tables, choices and summaries."""
    ta, tb = tables(a), tables(b)
    assert ta.keys() == tb.keys()
    assert [k for k in ta if not ta[k].equals(tb[k])] == []
    key = ["model", "key"]
    la = a.log.choices().sort(key)
    assert la.height > 0 and la.equals(b.log.choices().sort(key))
    assert {n: df.to_dicts() for n, df in a.summaries().items()} == {
        n: df.to_dicts() for n, df in b.summaries().items()
    }
