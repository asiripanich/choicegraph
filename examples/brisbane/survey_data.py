"""What a fetch: takes out of the archive that survey/project.yaml names, which holds its files as the repository lies.

    python examples/brisbane/survey_data.py PROJECT            # of `choicegraph new --from brisbane`: survey and targets
    python examples/brisbane/survey_data.py PROJECT tasha      # of tasha/ and of `--from brisbane-tasha`: its inputs/

A project that `choicegraph new` made is one folder: the targets go beside its calibrations and the survey into its survey/. The
tables that the TASHA way draws a day from go into the project's inputs/.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from choicegraph._yaml import load_yaml
from choicegraph.core.settings import download
from choicegraph.core.settings.fetch import Fetch

HERE = Path(__file__).resolve().parent


def main() -> None:
    project = Path(sys.argv[1]).resolve()
    tasha = sys.argv[2:] == ["tasha"]
    (entry,) = load_yaml((HERE / "survey" / "project.yaml").read_text(encoding="utf-8"))["fetch"].values()
    with tempfile.TemporaryDirectory(prefix=".survey-", dir=project) as tmp:  # on the project's disk: a move is quick
        root = Path(tmp).resolve()
        what = Fetch("the travel survey", tuple(entry["files"]), "", root, entry["from"], entry["sha256"], "{here}")
        download.bring(what, root, say=print)
        if tasha:
            moves = [(root / "tasha" / "inputs", project / "inputs")]
        else:
            moves = [
                (root / "calibrated" / "calibrations", project / "calibrations"),
                (root / "survey", project / "survey"),
            ]
        for source, to in moves:
            for file in sorted(p for p in source.rglob("*") if p.is_file() and not p.name.startswith(".")):
                (to / file.relative_to(source)).parent.mkdir(parents=True, exist_ok=True)
                shutil.move(file, to / file.relative_to(source))


if __name__ == "__main__":
    main()
