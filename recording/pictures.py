"""Runs docs/capture_gumbel_demo.py on the project that it names, and of docs/capture_tab.py the picture of Gumbel's demo alone."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
sys.path.insert(0, str(DOCS))
data, work = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()


def choicegraph(folder: Path, *words: str) -> None:
    subprocess.run([sys.executable, "-m", "choicegraph", *words], cwd=folder, check=True)


project = work / "story/myregion"
project.parent.mkdir(parents=True)
choicegraph(project.parent, "new", project.name, "--extends", "mtc")
with (project / "project.yaml").open("a", encoding="utf-8") as f:
    f.write("method: eet\n")
(project / "inputs").mkdir(exist_ok=True)
for file in data.iterdir():
    (project / "inputs" / file.name).write_bytes(file.read_bytes())
choicegraph(project, "run")
subprocess.run([sys.executable, str(DOCS / "capture_gumbel_demo.py"), str(project)], check=True)

import capture_tab  # noqa: E402

for other in ("versions", "brisbane", "washington", "every_zone", "michigan", "with_roads", "more_bikes", "on_a_phone"):
    setattr(capture_tab, other, lambda *_: None)
capture_tab.main(data, DOCS)
