"""Capture the output that docs/scenarios.md, docs/segments.md, docs/studies.md, docs/cli.md and docs/run-output.md show of one project run many
times: scenarios beside their base, seeds, and a study.

    python docs/capture_scenarios.py DATA OUT_DIR [--study]

DATA holds `region-5k/`, `region-50k/` and `skims/`, as `scripts/data_pack.sh use DATA` copies them. The project is the MTC starter
on 5,000 households of the whole region, without shadow prices: a sample of households leaves most zones over their target.
The docs build has no such data, so the output is kept in docs/compare_output/, docs/study_output/ and docs/mtc_loop_output/ with
its colours, and made again with this script when what the commands print changes. It takes about 5 minutes on 4 cores, and the
study, 203 runs, 20 more.
"""

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = """\
extends: activitysim/mtc
steps:
  activitysim.school_location: {shadow_pricing: null}
  activitysim.workplace_location: {shadow_pricing: null}
"""
SCENARIOS = {
    "dearer_driving": "constants: {costPerMile: 25}\n",
    "fast_transit": 'skims: {times: {"*_TOTIVT|*_KEYIVT": 0.8}}\n',
    "free_transit": 'skims: {times: {"*_FAR": 0}}\n',
}
SEGMENT = "low_income_east_bay:\n  households: income < 50000 and home_zone_id.county_id in [4, 5]\n"
STUDY = """\
description: how far could transit demand be from our forecast?
runs: 100
scenarios: [free_transit]
vary:
  constants:
    costPerMile: {from: -20%, to: +50%}
  skims:
    "*_FAR": {from: -20%, to: +20%, name: fares}
  coefficients:
    tour_mode_choice: {coef_ivt: {sd: 10%}}
"""


def main(data: Path, docs: Path, study: bool) -> None:
    compared, studied, printed = docs / "compare_output", docs / "study_output", docs / "mtc_loop_output"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "bay_area"
        for name, text in {
            "project.yaml": PROJECT,
            "local.yaml": f"inputs_dir: {data / 'region-5k'}\nskims_dir: {data}\n",
            "segments.yaml": SEGMENT,
            "studies/fares_and_fuel.yaml": STUDY,
            **{f"scenarios/{name}.yaml": text for name, text in SCENARIOS.items()},
        }.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text, encoding="utf-8")

        def command(*args: str) -> str:
            """What the command printed in its colours, under the line that was typed."""
            env = {**os.environ, "FORCE_COLOR": "1", "TERM": "xterm-256color"}
            real = [sys.executable, "-m", "choicegraph", *args]
            done = subprocess.run(
                real, cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8"
            )
            if done.returncode:
                raise RuntimeError(f"{' '.join(args)} failed:\n{done.stdout}")
            print(f"choicegraph {' '.join(args)}: done", flush=True)
            return f"$ choicegraph {' '.join(args)}\n{done.stdout.rstrip()}\n".replace(f"{root}/", "")

        names = ",".join(SCENARIOS)
        if study:
            text = command("study", "fares_and_fuel").split("\n", 1)[1]
            table = next(m.start() for m in re.finditer(r"^.*90 in 100 runs lie between", text, re.M))
            (studied / "results.txt").write_text(text[table:], encoding="utf-8")
            told = text[:table].rstrip().splitlines()
            first, last = (next(i for i in at if " runs done, " in told[i]) for at in (range(len(told)), range(len(told) - 1, 0, -1)))  # fmt: skip
            (studied / "run.txt").write_text(
                "\n".join([*told[: first + 1], "...", told[last]]) + "\n", encoding="utf-8"
            )
            return
        command("run")
        command("run", "--scenario", names)
        (compared / "one.txt").write_text(command("compare", "dearer_driving"), encoding="utf-8")
        (compared / "runs.txt").write_text(command("compare", names), encoding="utf-8")
        (compared / "segment.txt").write_text(
            command("compare", names, "--segment", "low_income_east_bay"), encoding="utf-8"
        )
        command("run", "--seeds", "4", "--name", "base_seeds")
        command("run", "--scenario", "dearer_driving", "--seeds", "4", "--name", "dearer_seeds")
        seeds = command("compare", "dearer_seeds", "--base", "base_seeds", "--segment", "low_income_east_bay")
        (compared / "seeds.txt").write_text(seeds, encoding="utf-8")
        command("run", "--sample", "200", "--seeds", "4", "--name", "base_200")
        command("run", "--scenario", "dearer_driving", "--sample", "200", "--seeds", "4", "--name", "dearer_200")
        few = command("compare", "dearer_200", "--base", "base_200").splitlines()
        totals, modes, more = (
            next(i for i, line in enumerate(few) if re.search(text, line))
            for text in ("^trips in the matrices", "trips_by_mode_count", "that changed less")
        )
        chance = next(i for i, line in enumerate(few) if "means over 4 seeds" in line)
        kept = [*few[:4], *few[totals : more + 1], "", *few[chance : chance + 2]]
        (compared / "few.txt").write_text("\n".join(kept) + "\n", encoding="utf-8")
        run = command("run", "--verbose", "--name", "fifty", "--inputs-dir", str(data / "region-50k")).splitlines()
        at = next(i for i, line in enumerate(run) if "initialize_vehicles" in line)
        end = next(i for i, line in enumerate(run) if "trip_mode_choice" in line)
        kept = [line for line in run[1 : at + 1] if "local.yaml sets" not in line]
        short = "\n".join(["$ choicegraph run --verbose", *kept, "    ...", *run[end:]]) + "\n"
        (printed / "run-table.txt").write_text(short.replace("runs/fifty", "runs/base"), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), "--study" in sys.argv[3:])
