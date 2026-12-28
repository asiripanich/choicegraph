"""Keep what a run of examples/activitysim printed and chose, for the docs' page of that model and for the figure of all of them.

    python examples/activitysim/build.py arc WORK
    python docs/capture_activitysim_model.py arc WORK

It runs WORK/arc on 2,000 households twice, since the first run also compiles, and writes from the second one, in
docs/activitysim_models_output/: arc.txt, what the run printed, and arc.json, its facts and its trips by mode, which
docs/_activitysim_models.py draws from. Each scenario of examples/activitysim/arc/scenarios/ is run too, and
arc/SCENARIO.txt is what `choicegraph compare SCENARIO` printed. --compare gives that command options: --compare=--models.

    python examples/activitysim/build.py arc WORK --larger
    python docs/capture_activitysim_model.py arc WORK --larger

--larger runs WORK/arc-larger on 100,000 households instead, and writes arc-larger.json: how long the second of two runs took, the most
memory that it held, and the machine. Nothing else should run on the machine then.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import polars as pl

DOCS = Path(__file__).resolve().parent
ROOT = DOCS.parent
sys.path.insert(0, str(ROOT / "examples" / "activitysim"))
from build import LARGER, MODELS

OUT = DOCS / "activitysim_models_output"
SAMPLE = 2000
LARGER_SAMPLE = 100_000


def kind(mode: str) -> str:
    """What a trip mode of any of the models is, by its name: SHARED2FREE is a car, WALK_LRF transit."""
    if mode in ("WALK", "BIKE"):
        return "foot"
    if mode.startswith(("DRIVEALONE", "SHARED")):
        return "car"
    if mode.startswith(("TNC_SINGLE", "TNC_SHARED", "TAXI", "SCHOOL", "SCH_BUS")):
        return "other"
    if re.match(r"(WALK|DRIVE|PNR|KNR|BNR|TNC)_", mode):
        return "transit"
    raise SystemExit(f"{mode} is a mode that this script does not know: add it to `kind`")


def _choicegraph(work: Path, *argv: str | Path) -> str:
    """What a command printed, with the command above it and without the paths of this machine."""
    done = subprocess.run(
        [sys.executable, "-m", "choicegraph", *map(str, argv)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
    )
    if done.returncode:
        raise SystemExit(done.stdout)
    printed = f"$ choicegraph {' '.join(map(str, argv))}\n{done.stdout.rstrip()}\n"
    return printed.replace(f"{ROOT}/", "").replace(str(work), "WORK")


def _machine() -> dict[str, str | int | float]:
    """What the run ran on, from Linux's own files."""
    cpu = dict(re.findall(r"^(.+?)\s*: (.*)$", Path("/proc/cpuinfo").read_text(encoding="utf-8"), re.MULTILINE))
    memory = re.search(r"MemTotal:\s+(\d+) kB", Path("/proc/meminfo").read_text(encoding="utf-8"))
    assert memory
    return {
        "processor": re.sub(r"\((R|TM)\)", "", cpu["model name"]),
        "cores": len(os.sched_getaffinity(0)),
        "memory_gb": round(int(memory[1]) * 1024 / 1e9, 1),
        "system": f"{platform.freedesktop_os_release()['PRETTY_NAME']}, {platform.machine()}",
        "python": platform.python_version(),
    }


def _facts(project: Path) -> dict[str, Any]:
    """The size of a project's data and what its last run took."""
    run = project / "runs" / "base"
    said = json.loads((run / "run.json").read_text(encoding="utf-8"))
    tables = run / "outputs" / "activitysim"
    large = project / "inputs/skims/large/manifest.json"  # the skims of a model with two levels of zones
    return {
        "zones": pl.scan_parquet(tables / "final_land_use.parquet").select(pl.len()).collect().item(),
        "large_zones": json.loads(large.read_text(encoding="utf-8"))["zones"]["count"] if large.exists() else None,
        "households": round(said["options"]["sample"] / said["sample_rates"]["households"]),
        "steps": pl.read_csv(run / "steps.csv").select("package", "name").n_unique(),
        "seconds": said["seconds"],
        "peak_gb": round(said["peak_gb"], 2),
        "trips": pl.scan_parquet(tables / "final_trips.parquet").select(pl.len()).collect().item(),
    }


def _larger(name: str, work: Path) -> None:
    project, took = work / f"{name}-larger", []
    for _ in range(2):
        printed = _choicegraph(work, "run", project, "--sample", str(LARGER_SAMPLE))
        facts = _facts(project)
        took.append(facts["seconds"])
    memory = next(line for line in printed.splitlines() if line.startswith("memory: "))
    facts = {"called": LARGER[name]["called"], "sample": LARGER_SAMPLE, **facts}
    run = json.loads((project / "runs" / "base" / "run.json").read_text(encoding="utf-8"))
    facts["skipped"] = run["skipped"]["households"]  # those that someone in could choose nothing
    facts |= {"settings": memory.removeprefix("memory: "), "machine": _machine()}
    (OUT / f"{name}-larger.json").write_text(json.dumps(facts, indent=1) + "\n", encoding="utf-8")
    print(f"{name}: {facts['trips']:,} trips, {took[1]} s after a first run of {took[0]} s, {facts['peak_gb']} GB")


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("name", choices=MODELS)
    cli.add_argument("work", type=Path)
    cli.add_argument("--compare", action="append", default=[], help="an option for `choicegraph compare`")
    cli.add_argument("--larger", action="store_true", help="WORK/NAME-larger, on 100,000 households")
    args = cli.parse_args()
    name, work = args.name, args.work.resolve()
    if args.larger:
        _larger(name, work)
        return
    project = work / name
    for _ in range(2):
        printed = _choicegraph(work, "run", project, "--sample", str(SAMPLE))
    OUT.mkdir(exist_ok=True)
    (OUT / f"{name}.txt").write_text(printed, encoding="utf-8")
    for scenario in sorted((ROOT / "examples" / "activitysim" / name / "scenarios").glob("*.yaml")):
        _choicegraph(work, "run", project, "--sample", str(SAMPLE), "--scenario", scenario.stem)
        printed = _choicegraph(work, "compare", scenario.stem, project, *args.compare)
        (OUT / name).mkdir(exist_ok=True)
        (OUT / name / f"{scenario.stem}.txt").write_text(printed, encoding="utf-8")

    tables = project / "runs" / "base" / "outputs" / "activitysim"
    trips = pl.read_parquet(tables / "final_trips.parquet", columns=["trip_mode"])
    modes = trips.group_by("trip_mode").len().sort("len", "trip_mode", descending=[True, False])
    facts = _facts(project)
    facts["modes"] = [{"mode": m, "kind": kind(m), "trips": n} for m, n in modes.iter_rows()]
    (OUT / f"{name}.json").write_text(json.dumps(facts, indent=1) + "\n", encoding="utf-8")
    print(f"{name}: {facts['trips']:,} trips, {facts['steps']} steps, {facts['seconds']} s")


if __name__ == "__main__":
    main()
