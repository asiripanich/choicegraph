"""Take every picture of the app that the docs show, with one command.

    uv run --group browser --extra mcp --extra aequilibrae --with pillow python docs/capture_app.py DATA WORK [GROUP ...]

DATA is the folder that `scripts/data_pack.sh use DATA skims region-5k region-50k region-full` makes, and WORK a folder for the projects that are
photographed. The inputs of examples/mtc/loop must be there (its README fetches them). Without a GROUP all of them are taken; `--list` says what each
one shows and which script of this folder takes it. `--out DIR` puts the pictures there and not in docs/, to look at them first, and
`--chromium PATH` is a browser to use instead of Playwright's own.

A project that is in WORK already is only photographed, so a second time is quicker: to run the models again, delete its folder in WORK. The groups
`brisbane` and `roads` build an example first, from data that they download, and take the longest. One group that fails does not stop the others: at
the end the pictures that were not made are named. One picture (ui-own-project) shows where WORK is, so give it a plain name, such as
/home/you/projects.
"""

import argparse
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SMALL = ROOT / "examples/mtc/loop/inputs"
BRISBANE = ROOT / "examples/brisbane"
SAMPLE = ("--sample", "100000", "--flow", "models")  # of the people of South East Queensland


@dataclass(frozen=True)
class Group:
    """Pictures that one project gives. `calls` are the scripts, each with its arguments: the words DATA, OUT and WORK in them are
    the folders, and a picture's name is its path in docs/ without .png."""

    calls: tuple[tuple[str, ...], ...]
    pictures: str
    prepare: Callable[[Path], None] | None = None


# What a script is run with: the bar of the app shows no version, as a picture stays when the commit of today is long past.
PLAIN = """import runpy, sys
from choicegraph import running_version
running_version.said = lambda: {"version": "", "commit": None}
del sys.argv[0]
sys.path.insert(0, sys.argv.pop(0))
runpy.run_path(sys.argv[0], run_name="__main__")"""


def step(*command: str | Path, cwd: Path = ROOT) -> None:
    subprocess.run([str(word) for word in command], cwd=cwd, check=True)


def choicegraph(project: Path, *words: str) -> None:
    step(sys.executable, "-m", "choicegraph", *words, cwd=project)


def riders(file: Path) -> None:
    """Put the riders on the transit lines after the loop, which goes on reading ActivitySim's transit times: `build.py --transit`
    works those out in every pass, for 2 to 5 minutes more a pass, and the pictures don't show them."""
    said = yaml.safe_load(file.read_text(encoding="utf-8"))
    said["run"].insert(-2, "aequilibrae.transit")
    del said["steps"]["aequilibrae.od_matrices.transit_trips"]
    scale = said["steps"]["aequilibrae.assign"]["with"]["scale"]
    said["steps"]["aequilibrae.transit_assign"] = {"with": {"scale": scale}}
    file.write_text(yaml.safe_dump(said, sort_keys=False), encoding="utf-8")


def bay_area(work: Path) -> None:
    """The whole Bay Area with its roads: 50,000 households, today and with dearer driving."""
    if not (work / "roads").exists():
        step(sys.executable, ROOT / "examples/mtc/loop-region/build.py", work / "roads", "--other-traffic")
        riders(work / "roads/project/project.yaml")
    for run, words in (("base", ()), ("dearer_driving", ("--scenario", "dearer_driving"))):
        if not (work / "roads/project/runs" / run / "run.json").exists():
            choicegraph(work / "roads/project", "run", *words)


def brisbane_data() -> None:
    """The data of examples/brisbane, built if they are not there."""
    if not (BRISBANE / "project/inputs/other_traffic.omx").exists():
        extra = [f"--with={name}" for name in ("access-parser==0.0.6", "rdata==1.1.0", "fastexcel==0.22.0")]
        step("uv", "run", "--extra", "aequilibrae", *extra, "python", BRISBANE / "build.py")


def brisbane(work: Path) -> None:
    """A copy of examples/brisbane with the scenario of docs/ui-map.md."""
    brisbane_data()
    for name in ("project", "calibrated"):
        if not (work / "brisbane" / name).exists():
            shutil.copytree(BRISBANE / name, work / "brisbane" / name, ignore=shutil.ignore_patterns("runs", "inputs"))
            (work / "brisbane" / name / "inputs").symlink_to(BRISBANE / name / "inputs")
    project = work / "brisbane/calibrated"
    (project / "scenarios/electric_bikes.yaml").write_text("constants: {bike_kmh: 25}\n", encoding="utf-8")
    for run, words in (("base", ()), ("electric_bikes", ("--scenario", "electric_bikes"))):
        if not (project / "runs" / run / "run.json").exists():
            choicegraph(project, "run", *words, "--name", run, *SAMPLE)


def specifications(work: Path) -> None:
    """The example with five more specifications of its mode choice, each fitted to the survey."""
    brisbane_data()
    if not (work / "specifications/project/estimations/modes").exists():
        step(sys.executable, HERE / "capture_specifications.py", "--make", work / "specifications/project")


GROUPS = {
    "app": Group(
        (("capture_ui.py", str(SMALL), "OUT"),),
        """_static/chat-gumbel _static/ui-formula-phone _static/ui-many-numbers-phone _static/ui-phone ui ui-add-step ui-new-defaults ui-against ui-against-model ui-arrange ui-connect-to-ai ui-dark ui-edit ui-formula ui-graph
        ui-graph-table ui-hours ui-loop ui-many-numbers ui-match ui-names ui-nests ui-nests-edit ui-open-folder ui-option-formula ui-project ui-project-data ui-project-disk ui-project-files ui-project-log
        ui-project-files-refused ui-project-keep ui-project-simulation ui-project-size ui-run ui-run-asked ui-run-done ui-run-failed ui-run-form
        ui-run-only-changed ui-run-rare ui-saved-tables ui-scenarios ui-scenarios-add ui-scenarios-numbers ui-scenarios-table ui-start ui-start-import ui-step-settings ui-steps
        ui-study-form ui-study-going ui-study-results ui-study-sheet ui-tables ui-term-lines ui-to-get ui-together""",
    ),
    "households": Group(
        (
            ("capture_households.py", str(SMALL), "OUT", "WORK/households"),
            ("capture_chat.py", "WORK/households/quickstart/myregion", "OUT", "DATA"),
        ),
        """ui-household ui-household-changed ui-household-choice ui-household-find ui-household-modes ui-household-mtc ui-household-person ui-household-starter
        ui-household-streets ui-household-why ui-other-region _static/chat-chart _static/chat-gains _static/chat-edit _static/chat-open-app _static/chat-parts _static/chat-points _static/chat-rows""",
    ),
    "calibration": Group(
        (("capture_calibrate.py", "DATA", "OUT", "WORK/calibration/myregion"),),
        """ui-calibrate ui-calibrate-accepted ui-calibrate-moves ui-calibrate-new ui-calibrate-plan ui-calibrate-stopped ui-calibration
        ui-calibration-changed ui-calibration-row""",
    ),
    "validate": Group(
        (("capture_validate_app.py", "OUT"),),
        "ui-validate ui-validate-setup ui-validate-map ui-validate-counts-map _static/chat-validation",
    ),
    "counts": Group(
        (("capture_counts.py", str(SMALL.parent), "OUT", "WORK/counts/roads"),),
        "ui-calibrate-counts",
    ),
    "city": Group(
        (("capture_city.py", "OUT"),),
        "ui-estimate ui-estimate-held ui-estimate-new ui-estimate-result ui-help ui-segment-change ui-summary ui-summary-new",
    ),
    "tab": Group(
        (("capture_tab.py", str(SMALL), "OUT"),),
        "_static/in-your-browser _static/in-your-browser-brisbane _static/in-your-browser-michigan _static/in-your-browser-phone _static/in-your-browser-versions _static/in-your-browser-washington _static/in-your-browser-gains _static/in-your-browser-gumbel _static/in-your-browser-roads",
    ),
    "compare": Group(
        (("capture_compare.py", "DATA", "OUT", "WORK/compare/my_region"),),
        """ui-compare ui-compare-filter ui-compare-panels ui-compare-runs ui-compare-study ui-compare-uncertain ui-chart-large ui-distance-bands ui-results ui-results-how""",
    ),
    "shadow": Group((("capture_shadow.py", "DATA", "OUT", "WORK/shadow/bay_area"),), "ui-shadow"),
    "gains": Group((("capture_gains.py", "DATA", "OUT", "WORK/gains/bay_area"),), "ui-gains ui-gains-map"),
    "parts": Group((("capture_parts.py", "DATA", "OUT", "WORK/parts/bay_area"),), "ui-parts ui-parts-names"),
    "groups": Group(
        (("capture_groups.py", "DATA", "OUT", "WORK/groups/bay_area"),),
        "ui-gains-group ui-parts-group ui-results-group ui-scenarios-group",
    ),
    "find": Group((("capture_find.py", "DATA", "OUT"),), "ui-find ui-find-ask"),
    "whole-model": Group(
        (("capture_whole_model.py", "DATA", "OUT"),), "ui-whole-model ui-whole-model-curve ui-household-curve"
    ),
    "future": Group(
        (("capture_future.py", "DATA", "OUT", "WORK/future/bay_area"),),
        "ui-future-folder ui-future-results ui-future-years ui-new-base ui-own-project",
    ),
    "roads": Group(
        (("capture_roads.py", "WORK/roads/project", "OUT"), ("capture_chat_map.py", "WORK/roads/project", "OUT")),
        "_static/chat-map ui-roads ui-roads-homes ui-roads-link ui-roads-who ui-roads-who-link ui-household-roads ui-household-ways",
        bay_area,
    ),
    "brisbane": Group(
        (
            ("capture_could.py", "WORK/brisbane/calibrated", "base", "OUT"),
            ("capture_map.py", "WORK/brisbane/calibrated", "electric_bikes", "OUT"),
        ),
        "ui-base-map ui-base-map-dark ui-chart-saved ui-could ui-could-likely ui-map",
        brisbane,
    ),
    "specifications": Group(
        (("capture_specifications.py", "WORK/specifications/project", "OUT"),),
        "ui-specification-terms ui-specification-write ui-specifications",
        specifications,
    ),
}


def smaller(path: Path) -> None:
    """256 colours: a third of the size, for a difference that no eye sees. A script that did so by itself is left alone."""
    from PIL import Image  # not in the environment of the test that reads the table

    image = Image.open(path)
    if image.mode != "P":
        image.convert("RGB").quantize(256, Image.Quantize.MAXCOVERAGE, kmeans=2, dither=Image.Dither.NONE).save(
            path, optimize=True
        )


def taken(name: str, group: Group, folders: dict[str, Path], chromium: str | None) -> None:
    """Make the projects of a group, and then its pictures."""
    if group.prepare is not None:
        group.prepare(folders["WORK"])
    for script, *words in group.calls:
        for word, folder in folders.items():
            words = [str(folder / w[len(word) :].strip("/")) if w.split("/")[0] == word else w for w in words]
        print(f"{name}: {script}", flush=True)
        step(sys.executable, "-c", PLAIN, HERE, HERE / script, *words, *([chromium] if chromium else []))


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("data", type=Path, nargs="?", help="the folder of scripts/data_pack.sh use")
    parser.add_argument("work", type=Path, nargs="?", help="where the projects are made")
    parser.add_argument("groups", nargs="*", metavar="GROUP", help=f"only these: {', '.join(GROUPS)}")
    parser.add_argument("--out", type=Path, default=HERE, help="where the pictures go (docs/)")
    parser.add_argument("--chromium", help="a browser to use instead of Playwright's own")
    parser.add_argument("--list", action="store_true", help="say which pictures there are, and take none")
    args = parser.parse_args()
    if args.list:
        for name, group in GROUPS.items():
            print(f"{name}: {', '.join(call[0] for call in group.calls)}\n    {' '.join(group.pictures.split())}")
        return 0
    if args.data is None or args.work is None:
        parser.error("name DATA and WORK")
    unknown = [name for name in args.groups if name not in GROUPS]
    if unknown:
        parser.error(f"no group {', '.join(unknown)}; there are {', '.join(GROUPS)}")
    folders = {"DATA": args.data.resolve(), "OUT": args.out.resolve(), "WORK": args.work.resolve()}
    for folder in ("_static", "compare_output", "find_output"):
        (folders["OUT"] / folder).mkdir(parents=True, exist_ok=True)
    missing = []
    for name in args.groups or GROUPS:
        began = time.time()
        try:
            taken(name, GROUPS[name], folders, args.chromium)
        except (subprocess.CalledProcessError, OSError) as error:
            print(f"{name}: {error}", flush=True)
        made = [folders["OUT"] / f"{picture}.png" for picture in GROUPS[name].pictures.split()]
        for picture in made:
            if picture.exists():
                smaller(picture)
        missing += [f"{p.stem} ({name})" for p in made if not p.exists() or p.stat().st_mtime < began - 1]
        print(f"{name}: {(time.time() - began) / 60:.1f} minutes", flush=True)
    print(f"not made: {', '.join(missing)}" if missing else "every picture was made")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
