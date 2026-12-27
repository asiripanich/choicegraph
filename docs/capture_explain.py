"""Capture the answers of docs/explain.md on choices that are part of a larger one, from a real run of the MTC starter.

    python docs/capture_explain.py RUN

RUN is a saved run of `choicegraph new --starter mtc` with 5,000 households and `method: eet`, on the data of the whole Bay
Area. The docs build has no such data, so the answers are kept in docs/explain_output/. The keys below are choices that the
page talks about: pick others when the run differs. docs/_explain_figures.py draws the picture beside the first one.
"""

import os
import subprocess
import sys
from pathlib import Path

from _coloured import coloured  # beside this file

ANSWERS = {
    "explain-day": ("cdap", "--where", "key=1188152", "--detail"),
    "explain-hour": ("trip_scheduling", "--where", "key=340988050002", "--detail"),
    "explain-party": ("joint_tour_participation", "--where", "key=34656627701"),
    "explain-vehicle": ("vehicle_allocation_1", "--where", "key=3957610317"),
}


def main(run: Path) -> None:
    for name, asked in ANSWERS.items():
        done = subprocess.run(
            [sys.executable, "-m", "choicegraph", "explain", str(run), *asked],
            env={**os.environ, "FORCE_COLOR": "1", "TERM": "xterm-256color"},
            stdout=subprocess.PIPE,
            encoding="utf-8",
            check=True,
        )
        shown = " ".join(["$ choicegraph explain runs/base", *asked])
        out = Path(__file__).parent / "explain_output" / f"{name}.html"
        out.write_text(coloured(f"{shown}\n{done.stdout.rstrip()}"), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
