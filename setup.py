"""All that pyproject.toml can't say: the files of the examples go into the package, as choicegraph/_examples, for
`choicegraph new --from NAME` and the app's first page. choicegraph/core/examples.yaml says what is made of them."""

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

ROOT = Path(__file__).resolve().parent
SHIPPED = (  # files and folders, at the same places under choicegraph/_examples; MANIFEST.in puts them in the sdist
    "examples/activitysim",
    "examples/brisbane/calibrated",
    "examples/brisbane/project",
    "examples/brisbane/survey",
    "examples/brisbane/tasha",
    "examples/brisbane/survey_data.py",
    "examples/mtc/loop",
    "benchmarks/aequilibrae/network.py",
    "benchmarks/aequilibrae/transit.py",
)
# data that was brought, what runs left and what is this machine's
LEFT_OUT = shutil.ignore_patterns("inputs", "runs", "__pycache__", "local.yaml", ".*")


class WithExamples(build_py):
    def run(self) -> None:
        super().run()
        if self.editable_mode:  # a clone reads its own examples/
            return
        to = Path(self.build_lib) / "choicegraph" / "_examples"
        shutil.rmtree(to, ignore_errors=True)
        for part in SHIPPED:
            (to / part).parent.mkdir(parents=True, exist_ok=True)
            if (ROOT / part).is_dir():
                shutil.copytree(ROOT / part, to / part, ignore=LEFT_OUT)
            else:
                shutil.copyfile(ROOT / part, to / part)


setup(cmdclass={"build_py": WithExamples})
