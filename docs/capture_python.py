"""Run the two programs that docs/api/compare.md shows, docs/python_output/*.py, and keep the tables they print beside them.

    python docs/capture_python.py INPUTS

INPUTS holds the input files of the MTC starter, as `choicegraph new` says how to download them. The docs build has no such data, so
what was printed is kept, and the page's picture is drawn from it (docs/_python_figures.py). Make it again when the tables change. It
takes about 5 minutes on 4 cores.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

KEPT = Path(__file__).resolve().parent / "python_output"
FILES = {
    "scenarios/dearer_driving.yaml": "constants: {costPerMile: 36}\n",
    "scenarios/free_transit.yaml": 'skims: {times: {"*_FAR": 0}}\n',
    "studies/fuel_and_time.yaml": """\
runs: 20
scenarios: [free_transit]
vary:
  constants:
    costPerMile: {from: -20%, to: +50%}
  coefficients:
    tour_mode_choice: {coef_ivt: {sd: 10%}}
""",
}


def main(inputs: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, "-m", "choicegraph", "new", "my_city"], cwd=tmp, check=True)
        for name, text in {**FILES, "local.yaml": f"inputs_dir: {inputs}\n"}.items():
            path = Path(tmp) / "my_city" / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8")
        env = {**os.environ, "POLARS_FMT_TABLE_HIDE_DATAFRAME_SHAPE_INFORMATION": "1", "POLARS_FMT_MAX_ROWS": "20"}
        env |= {"POLARS_FMT_TABLE_HIDE_COLUMN_DATA_TYPES": "1", "POLARS_TABLE_WIDTH": "110"}
        for name in ("compare", "study"):
            argv = [sys.executable, str(KEPT / f"{name}.py")]
            done = subprocess.run(argv, cwd=tmp, env=env, check=True, stdout=subprocess.PIPE, encoding="utf-8")
            (KEPT / f"{name}.txt").write_text(done.stdout[done.stdout.index("┌") :], encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
