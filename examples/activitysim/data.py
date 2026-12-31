"""The data of a project that `choicegraph new --from arc` (or another of ActivitySim's examples) made, which its fetch: runs.

    python examples/activitysim/data.py NAME PROJECT

Downloads ActivitySim's source package (55 MB) from PyPI, puts into PROJECT what build.py's project has that PROJECT lacks
(the tables and skims in inputs/, and the tables that are data more than model) and the shapes of the zones.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

import build  # beside this file
import zone_maps

OWN = ("project.yaml", "README.md", ".gitignore")  # what the project has of its own, which stays as it is


def main() -> None:
    name, project = sys.argv[1], Path(sys.argv[2]).resolve()
    cache = project / "inputs" / ".cache"
    print("downloading ActivitySim 1.6.0's examples (55 MB)", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        examples = build.activitysim_examples(cache, Path(tmp) / "source", [name])
        made = Path(tmp) / name
        build.make_project(name, made, examples)
        for file in sorted(p for p in made.rglob("*") if p.is_file()):
            to = project / file.relative_to(made)
            if to.name not in OWN and not to.exists():
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(file, to)
    print("adding the shapes of the zones", flush=True)
    zone_maps.add(name, project, cache)
    shutil.rmtree(cache, ignore_errors=True)


if __name__ == "__main__":
    main()
