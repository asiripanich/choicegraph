"""`python -m choicegraph.example_data WHICH ...`: the commands that the fetch: of an example names. Each runs a script of the
repository that downloads the data from their publisher, as the script ships with choicegraph."""

from __future__ import annotations

import runpy
import sys

from .core.examples import shipped

SCRIPTS = {
    "roads": "benchmarks/aequilibrae/network.py",  # CACHE links.parquet
    "transit": "benchmarks/aequilibrae/transit.py",  # CACHE FOLDER
    "activitysim": "examples/activitysim/data.py",  # MODEL PROJECT
    "brisbane": "examples/brisbane/survey_data.py",  # PROJECT
    "brisbane-tasha": "examples/brisbane/survey_data.py",  # PROJECT
}


def main(argv: list[str]) -> None:
    if not argv or argv[0] not in SCRIPTS:
        raise SystemExit(f"name one of {', '.join(SCRIPTS)}")
    script = shipped(SCRIPTS[argv[0]])
    sys.path.insert(0, str(script.parent))  # the scripts import those beside them
    sys.argv = [str(script), *argv[1:], *(["tasha"] if argv[0] == "brisbane-tasha" else [])]
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main(sys.argv[1:])
