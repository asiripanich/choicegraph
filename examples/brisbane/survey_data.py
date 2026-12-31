"""The survey and the calibration targets of a project that `choicegraph new --from brisbane` made, which its fetch: runs.

    python examples/brisbane/survey_data.py PROJECT

The archive that survey/project.yaml names holds them as the repository lies, which a project of one folder does not: this puts
the targets beside the project's calibrations and the survey into its survey/.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from choicegraph._yaml import load_yaml
from choicegraph.core.settings import archive
from choicegraph.core.settings.fetch import Fetch

HERE = Path(__file__).resolve().parent


def main() -> None:
    project = Path(sys.argv[1]).resolve()
    (entry,) = load_yaml((HERE / "survey" / "project.yaml").read_text(encoding="utf-8"))["fetch"].values()
    with tempfile.TemporaryDirectory(prefix=".survey-", dir=project) as tmp:  # on the project's disk: a move is quick
        root = Path(tmp).resolve()
        what = Fetch("the travel survey", tuple(entry["files"]), "", root, entry["from"], entry["sha256"], "{here}")
        archive.bring(what, root, say=print)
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
