"""Which saved run another one is compared with when nobody says which.

    runs/dearer_driving          runs/base, the project as it is
    runs/2050_dearer_driving     runs/2050, which its scenario starts from (extends: 2050); runs/base when 2050 was not run
    runs/B, made with --base A   runs/A

So what lies between the two is what the scenario's own file says, and not what the future year that it is a policy of says.
"""

from __future__ import annotations

from pathlib import Path

from ..settings.project_settings import ProjectDecl
from . import runs, seeds, study_runs
from .warm_start import bases


def read_against(run: Path) -> list[Path]:
    """The folders of the runs that this one may be compared with, the nearest first, whether they are there or not: the one that
    run --base gave; else those of the scenarios that it starts from, and last its flow's own."""
    home = seeds.set_of(run) or run  # runs/NAME, of runs/NAME/seed_K too
    one = seeds.folder_of(home, seeds.read(home)["seeds"][0]) if seeds.is_seeds(home) else run
    meta = study_runs.read(one) if study_runs.is_study(one) else runs.read(one)
    decl = ProjectDecl.load(runs.project_of(one, meta), flow=meta.get("flow"))
    if meta.get("base_run"):
        return [(decl.root / meta["base_run"]).resolve()]
    return [(home.parent / name).resolve() for name in bases(decl, meta.get("scenario_extends", ()))]


def nearest(run: Path) -> Path | None:
    """The nearest of them that is there; None when none is."""
    there = (base for base in read_against(run) if any((base / marker).exists() for marker in runs.MARKERS))
    return next(there, None)
