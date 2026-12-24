"""The test city: tests/data/city, one year of travel, land use and housing on synthetic data."""

import shutil
from pathlib import Path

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


def copy_city(dest: Path, *packages: str) -> Path:
    """A copy of the city in dest to edit, with only these packages (default: travel) and run order."""
    keep = packages or ("travel",)
    others = [p for p in PACKAGES if p not in keep]
    shutil.copytree(CITY, dest, ignore=shutil.ignore_patterns("__pycache__", "runs", *others))
    project = dest / "project.yaml"
    text = project.read_text()
    for line in (f"run: [{', '.join(PACKAGES)}]", f"run: [{', '.join(PACKAGES)}]"):
        assert line in text
    text = text.replace(f"run: [{', '.join(PACKAGES)}]", f"run: [{', '.join(keep)}]")
    project.write_text(text.replace(f"run: [{', '.join(PACKAGES)}]", f"run: [{', '.join(keep)}]"))
    return dest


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


def copy_loop(dest: Path) -> Path:
    """A copy of the city's travel package alone, with its steps in a demand and supply loop to edit."""
    copy_city(dest)
    travel = dest / "packages" / "travel"
    (travel / "package.yaml").write_text(LOOP_PACKAGE)
    project = dest / "project.yaml"
    assert "run: [travel]" in project.read_text()
    project.write_text(project.read_text().replace("run: [travel]", LOOP_RUN.rstrip("\n")))
    (travel / "supply.yaml").write_text(LOOP_CLASSES)  # not in the city itself: tests/data's YAML are checked as specs
    with (travel / "models" / "summaries.yaml").open("a") as f:  # tour_mode is a column of tours only inside the loop
        f.write(LOOP_SUMMARIES)
    return dest


class Ended:
    """A child process that has ended (what core.side_by_side.start gives back)."""

    def __init__(self, returncode: int):
        self.returncode = returncode

    def poll(self) -> int:
        return self.returncode
