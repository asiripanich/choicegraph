"""Build the estimation example: ActivitySim's models of the Bay Area, and the survey of its estimation example.

    python examples/mtc_estimation/build.py WORK [--cache DIR]
    choicegraph estimate modes WORK/project

Downloads ActivitySim's source (57 MB) and the travel times of San Francisco's 190 zones (40 MB) once, into the cache
(WORK/cache unless you say another), and makes two projects in WORK:

- project/: `choicegraph import activitysim` on the example's configs, and the estimations of this folder
- survey/: the example's survey (2,000 households, 5,778 tours, 14,352 trips), with the settings of this folder's survey/
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tarfile
from pathlib import Path

from choicegraph.cli import main as choicegraph

HERE = Path(__file__).resolve().parent
BENCH = HERE.parents[1] / "benchmarks" / "aequilibrae"
COMMIT = "7a1b2a4751cf527971922d8ca315c9eb89c667d5"
SOURCE = "https://codeload.github.com/ActivitySim/activitysim/tar.gz"
SKIMS = "https://media.githubusercontent.com/media/activitysim/activitysim_resources/master/mtc_data_sf"
SHA256 = {
    COMMIT: "e0bad369d1a5d5904f5254afcb5e49f4ae5b510657c4a5a9ed74e595e7551a02",
    "skims.omx": "579d6007266db3b055d0f9e4814004f4d5ccfae27a36e40f4881e3662bc3d3f1",
}
EXAMPLES = f"activitysim-{COMMIT}/activitysim/examples"
CONFIGS = "example_estimation/configs", "prototype_mtc/configs"
DATA = "example_estimation/data_sf"
TABLES = "households", "persons", "tours", "trips", "joint_tour_participants"


def make_projects(work: Path, examples: Path, skims: Path) -> Path:
    """project/ and survey/ in `work`, from ActivitySim's examples folder and the skims file. Returns project/."""
    project, survey = work / "project", work / "survey"
    for old in (project, survey):
        shutil.rmtree(old, ignore_errors=True)
    first, *more = (str(examples / folder) for folder in CONFIGS)
    if choicegraph(
        ["import", "activitysim", first, *(a for folder in more for a in ("--configs-dir", folder)), str(project)]
    ):
        raise SystemExit("the import stopped")
    shutil.copytree(HERE / "estimations", project / "estimations")
    shutil.copytree(HERE / "survey", survey, ignore=shutil.ignore_patterns("__pycache__"))
    data = examples / DATA
    shutil.copytree(data / "survey_data", project / "inputs" / "survey_data", dirs_exist_ok=True)
    shutil.copyfile(data / "land_use.csv", project / "inputs" / "land_use.csv")
    shutil.copyfile(skims, project / "inputs" / "skims.omx")
    (survey / "inputs").mkdir()
    shutil.copyfile(data / "land_use.csv", survey / "inputs" / "land_use.csv")
    for table in TABLES:
        shutil.copyfile(data / "survey_data" / f"override_{table}.csv", survey / "inputs" / f"{table}.csv")
    return project


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("work", type=Path, help="the folder to build in: project/ and survey/")
    cli.add_argument("--cache", type=Path, help="where the downloads go and stay (default WORK/cache)")
    args = cli.parse_args()
    work = args.work.resolve()
    cache = (args.cache or work / "cache").resolve()
    sys.path.insert(0, str(BENCH))
    from network import fetch

    source = fetch(cache, SOURCE, {COMMIT: SHA256[COMMIT]})[COMMIT]
    skims = fetch(cache, SKIMS, {"skims.omx": SHA256["skims.omx"]})["skims.omx"]
    if not (cache / EXAMPLES).exists():
        with tarfile.open(source) as tar:
            wanted = tuple(f"{EXAMPLES}/{folder}/" for folder in (*CONFIGS, DATA))
            tar.extractall(cache, [m for m in tar if m.name.startswith(wanted)], filter="data")
    project = make_projects(work, cache / EXAMPLES, skims)
    print(f"fit it:  choicegraph estimate modes {project}")


if __name__ == "__main__":
    main()
