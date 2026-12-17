"""A copy of the MTC starter project set up for the whole region (1,454 zones).

    python benchmarks/kernels/region_project.py OUT [shadow]

The copy runs its model steps in chunks of 256 MB, which 1,454 zones need, and leaves
shadow pricing off school and workplace location: on a sample of households the
simulation method closes most zones (benchmarks/aequilibrae/README.md says why). With
`shadow` it keeps the starter's shadow pricing (the full region, where the targets are met
and part 1 of a run in blocks is the location choice). Point it at a data folder made by
benchmarks/aequilibrae/region.py or the data pack.
"""

import shutil
import sys
from pathlib import Path

import yaml

STARTER = Path(__file__).resolve().parents[2] / "choicegraph" / "extensions" / "activitysim" / "projects" / "mtc"

if __name__ == "__main__":
    out = Path(sys.argv[1])
    keep = sys.argv[2:3] == ["shadow"]
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(STARTER, out, ignore=shutil.ignore_patterns("__pycache__", "skims", "prototype_mtc"))
    top = yaml.safe_load((out / "project.yaml").read_text())
    top["chunk_mb"] = 256
    (out / "project.yaml").write_text(yaml.safe_dump(top, sort_keys=False))
    package = out / "packages" / "activitysim" / "package.yaml"
    doc = yaml.safe_load(package.read_text())
    for step in doc["steps"]:
        if step.get("use") in ("activitysim.school_location", "activitysim.workplace_location") and not keep:
            step.pop("with", None)
    package.write_text(yaml.safe_dump(doc, sort_keys=False))
    print(out)
