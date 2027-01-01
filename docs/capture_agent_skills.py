"""Work the six examples of docs/agent-skills.md again and print their numbers, which the page and its figure
(docs/_static/agent-skills.svg) have in their words.

    uv run python docs/capture_agent_skills.py DATA

DATA is the folder with the inputs of examples/mtc/loop (its README fetches them): 5,000 households in 25 zones. An agent wrote the answers; what it
changed is written here again, file by file, and run, so the numbers of a new version are found without an agent. It takes about 6 minutes on 4 cores.
"""

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[1]
SLICE = ROOT / "tests/data/mtc"  # 200 households, with what ActivitySim chose for them
CONFIGS = ROOT / "tests/data/asim_configs/prototype_mtc"
TERM = "- p.coef_age65p_multiplier[alt] * (chooser.age >= 65)\n"
STEP = {
    "steps.py": (ROOT / "examples/own_code/packages/mysteps/steps.py").read_text(encoding="utf-8"),
    "models/cars_per_worker.yaml": (ROOT / "examples/own_code/packages/mysteps/models/cars_per_worker.yaml").read_text(
        encoding="utf-8"
    ),
    "package.yaml": "steps: [cars_per_worker]\n",
}


def command(folder: Path, *words: str) -> str:
    done = subprocess.run(
        [sys.executable, "-m", "choicegraph", *words], cwd=folder, capture_output=True, encoding="utf-8"
    )
    if done.returncode:
        raise RuntimeError(f"choicegraph {' '.join(words)} failed:\n{done.stdout}{done.stderr}")
    return done.stdout


def project(folder: Path, data: Path, files: dict[str, str]) -> Path:
    for name, text in {
        "project.yaml": "extends: activitysim/mtc\n",
        "local.yaml": f"inputs_dir: {data}\n",
        **files,
    }.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def bike_tours(run: Path) -> tuple[int, int]:
    """The tours by bike of people of 65 and over, and of everyone else."""
    tables = run / "outputs/activitysim"
    tours = pl.read_parquet(tables / "final_tours.parquet")
    people = pl.read_parquet(tables / "final_persons.parquet").select("person_id", "age")
    age = tours.filter(pl.col("tour_mode") == "BIKE").join(people, on="person_id")["age"]
    return int((age >= 65).sum()), int((age < 65).sum())


def main(data: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        base = {
            "scenarios/dearer_driving.yaml": "description: driving costs 25 cents a mile\nconstants: {costPerMile: 25}\n"
        }
        first = project(work / "myregion", data, base)
        command(first, "run", ".", "--seeds", "5")
        command(first, "run", ".", "--scenario", "dearer_driving", "--seeds", "5")
        said = command(first, "compare", "dearer_driving").splitlines()
        print(
            "choicegraph-scenarios:",
            *(line for line in said if re.search(r"^tours|vmt|BIKE", line)),
            sep="\n",
            flush=True,
        )

        bad = work / "bad"
        shutil.copytree(data, bad)
        for file, column, value in (("persons.csv", "age", -3), ("households.csv", "TAZ", 99)):
            row = pl.int_range(pl.len()) == (40 if column == "age" else 17)
            table = pl.read_csv(bad / file)
            table.with_columns(pl.when(row).then(value).otherwise(column).alias(column)).write_csv(bad / file)
        checked = subprocess.run(
            [sys.executable, "-m", "choicegraph", "check", ".", "--data"],
            cwd=project(work / "checked", bad, {}),
            capture_output=True,
            encoding="utf-8",
        )
        print("choicegraph-projects:", *re.findall(r"  - (.* row .*)", checked.stdout), sep="\n", flush=True)

        text = (ROOT / "choicegraph/skills/choicegraph-calibrate/SKILL.md").read_text(encoding="utf-8")
        yaml, table = (re.search(rf"```{kind}\n(.*?)```", text, re.S)[1] for kind in ("yaml", "csv"))
        fit = project(
            work / "fit", data, {"calibrations/cars/calibration.yaml": yaml, "calibrations/cars/cars.csv": table}
        )
        command(fit, "run", ".")
        command(fit, "calibrate", "cars", ".")
        rows = pl.read_csv(fit / "runs/cars/calibration/targets.csv").select(
            "row", "target", "before", "after", "count"
        )
        print("choicegraph-calibrate:", *rows.iter_rows(named=True), sep="\n", flush=True)

        second = project(work / "specs", data, {})
        command(second, "run", ".")
        command(second, "copy", "tour_mode_choice")
        spec = next(second.glob("packages/activitysim/models/tour_mode_choice.yaml"))
        text = spec.read_text(encoding="utf-8")
        spec.write_text(text.replace("\nutilities:\n", f"\nutilities:\n{TERM}"), encoding="utf-8")
        table = pl.read_csv(spec.with_suffix(".csv"), infer_schema=False)
        row = pl.DataFrame({"name": ["coef_age65p_multiplier"], "BIKE": ["-2"]})
        pl.concat([table, row], how="diagonal").write_csv(spec.with_suffix(".csv"))
        command(second, "run", ".", "--name", "after")
        for run in ("base", "after"):
            old, young = bike_tours(second / "runs" / run)
            print(
                f"choicegraph-specs, {run}: {old} bike tours of people of 65 and over, {young} of everyone else",
                flush=True,
            )

        steps = {f"packages/mysteps/{name}": text for name, text in STEP.items()}
        order = "extends: activitysim/mtc\nrun: [activitysim, mysteps, activitysim.outputs]\n"
        third = project(work / "steps", data, {"project.yaml": order, **steps})
        command(third, "run", ".")
        saved = pl.read_parquet(third / "runs/base/outputs/activitysim/final_households.parquet")["cars_per_worker"]
        print(f"choicegraph-own-step: {saved.mean():.2f} cars per worker in {saved.count():,} households", flush=True)

        command(work, "import", "activitysim", str(CONFIGS), "myproject")
        (work / "myproject/inputs").mkdir(exist_ok=True)
        for file in ("land_use.csv", "households.csv", "persons.csv", "skims.omx"):
            shutil.copy(SLICE / file, work / "myproject/inputs" / file)
        said = command(work, "compare", "activitysim", str(SLICE / "activitysim_run"), "myproject")
        print(
            "choicegraph-import-activitysim:",
            *(line for line in said.splitlines() if re.search(r"\bmodels?\b|stop_freq", line)),
            sep="\n",
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
