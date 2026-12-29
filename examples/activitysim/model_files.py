"""Write the model of each region into its folder here, to read: examples/activitysim/NAME/model/.

    python examples/activitysim/model_files.py

Each folder is the project that build.py makes, without its data: the specs, the coefficients, the settings and the import's
report. tests/test_example_activitysim.py fails when a folder is not what `choicegraph import activitysim` makes now, so run
this after a change to the importer and commit what it writes. ActivitySim's source package is downloaded once, into
$CHOICEGRAPH_ACTIVITYSIM_SOURCE or a folder of the machine's temporary files. SANDAG has no folder: its model is the starter
that ships with choicegraph. The files are under ActivitySim's licence, LICENSE-ActivitySim.txt.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import build

# What a project has that is not here: its data (inputs/), the docs' scenarios, the cells that ActivitySim gives one
# coefficient (*.parameters.yaml, which only estimate and calibrate read, and as many lines as the rest together), and a table
# of the vehicles on sale, which is data more than model.
LEFT_OUT = ("inputs", "scenarios", "*.parameters.yaml", "vehicle_type_data.csv")
NAMES = tuple(name for name, model in build.MODELS.items() if model.configs)


def source_cache() -> Path:
    """Where ActivitySim's source package is kept from one time to the next."""
    default = Path(tempfile.gettempdir()) / "choicegraph-activitysim-source"
    return Path(os.environ.get("CHOICEGRAPH_ACTIVITYSIM_SOURCE") or default)


def write(examples: Path, out: Path) -> None:
    """The model files of every model in out/NAME/model, from ActivitySim's `examples` folder."""
    with tempfile.TemporaryDirectory() as work:
        for name in NAMES:
            project = Path(work) / name
            build.make_project(name, project, examples)
            _say_where_from(project / "project.yaml", build.MODELS[name].configs)
            to = out / name / "model"
            shutil.rmtree(to, ignore_errors=True)
            shutil.copytree(project, to, ignore=shutil.ignore_patterns(*LEFT_OUT))


def _say_where_from(settings: Path, configs: tuple[str, ...]) -> None:
    """project.yaml's first line names the folders that were imported: ActivitySim's names for them, not this machine's."""
    rest = settings.read_text(encoding="utf-8").split("\n", 1)[1]
    first = (
        f"# Made by examples/activitysim/model_files.py from ActivitySim 1.6.0's {' and '.join(configs)}: don't edit it "
        "here. import_report.md says what the import converted."
    )
    settings.write_text(f"{first}\n{rest}", encoding="utf-8", newline="\n")


def main() -> None:
    with tempfile.TemporaryDirectory() as work:
        write(build.activitysim_examples(source_cache(), Path(work), NAMES), build.HERE)


if __name__ == "__main__":
    main()
