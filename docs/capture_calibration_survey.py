"""Capture what docs/calibration.md shows of a target worked out from a survey, and of a calibration that is stopped and
carried on.

    python examples/mtc_estimation/build.py WORK
    python docs/capture_calibration_survey.py WORK OUT_DIR

The project is ActivitySim's models of the Bay Area on the households of its estimation example, 2,000 of San
Francisco, and the survey is what the example says these people did. Six constants of the tour mode choice are
calibrated to the survey's work tours: two minutes. Then the same calibration is stopped as its third pass runs, carried
on with --resume, and checked to end in the same numbers.

The docs build has none of this data, so the results are kept in docs/calibration_output/.
"""

from __future__ import annotations

import signal
import subprocess
import sys
from pathlib import Path

import polars as pl

SHIFTS = {
    "walk": "walk_ASC_*",
    "bike": "bike_ASC_*",
    "shared ride, 2": "sr2_ASC_*",
    "shared ride, 3": "sr3p_ASC_*",
    "walk to transit": "walk_transit_ASC_*",
    "ride hail": "tnc_single_ASC_*",
}
CALIBRATION = """\
description: work tour modes to the survey
survey: ../../../survey
targets:
  work_modes:
    summary: {from: tours, where: tour_type == 'work', share_of: tour_mode}
    tolerance: 0.01
parameters:
"""


def main(work: Path, out: Path) -> None:
    project = work / "project"
    persons = project / "inputs" / "survey_data" / "override_persons.csv"
    table = pl.read_csv(persons, infer_schema_length=None)
    # what the people were seen to choose is for the survey: the run chooses their workplaces and schools itself
    table.drop("school_zone_id", "workplace_zone_id", strict=False).write_csv(persons)
    settings = project / "project.yaml"
    settings.write_text(settings.read_text(encoding="utf-8").replace("      TAZ: zone_id\n", ""), encoding="utf-8")
    folder = project / "calibrations" / "work_modes"
    folder.mkdir(parents=True, exist_ok=True)
    rows = [f'  - {{rows: {{tour_mode_choice: "{c}[work/*]"}}, name: "{name}"}}\n' for name, c in SHIFTS.items()]
    (folder / "calibration.yaml").write_text(CALIBRATION + "".join(rows), encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-m", "choicegraph", "calibrate", "work_modes", str(project)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if run.returncode:
        raise SystemExit(run.stdout + run.stderr)
    out.mkdir(parents=True, exist_ok=True)
    (out / "from_survey.txt").write_text(run.stdout.replace(str(work), "WORK"), encoding="utf-8")
    kept = pl.read_csv(project / "runs" / "work_modes" / "calibration" / "targets.csv")
    kept.select("row", "target", "tolerance", "count", "n", "error", "before", "after").write_csv(
        out / "from_survey.csv"
    )
    (out / "resumed.txt").write_text(stopped_and_resumed(project).replace(str(work), "WORK"), encoding="utf-8")


def stopped_and_resumed(project: Path) -> str:
    """The calibration again under another name, stopped with Ctrl-C once it has solved after its second pass, then
    carried on: what both commands printed."""
    command = [sys.executable, "-u", "-m", "choicegraph", "calibrate", "work_modes", str(project), "--name", "stopped"]
    printed = ["$ choicegraph calibrate work_modes\n"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True, encoding="utf-8") as going:
        assert going.stdout is not None
        solves = 0
        for line in going.stdout:
            printed.append(line)
            solves += line.startswith("  solved in")
            if solves == 2:
                solves += 1
                going.send_signal(signal.SIGINT)
    again = subprocess.run([*command, "--resume"], capture_output=True, text=True, encoding="utf-8")
    if again.returncode:
        raise SystemExit(again.stdout + again.stderr)
    cells = [(project / "runs" / name / "calibration" / "cells.csv").read_bytes() for name in ("work_modes", "stopped")]
    if cells[0] != cells[1]:
        raise SystemExit("the calibration that was carried on ended in other numbers")
    return "".join([*printed, "$ choicegraph calibrate work_modes --resume\n", again.stdout])


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
