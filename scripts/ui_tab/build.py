"""Make the page that runs the browser app in a tab, with no server: Python, choicegraph and an example project.

    python scripts/ui_tab/build.py                       into docs/_generated/in-your-browser, served at in-your-browser/ of the docs
    python scripts/ui_tab/build.py OUT --inputs FOLDER   with the input files that this folder has, and the others fetched
    python scripts/ui_tab/build.py OUT --pyodide ADDRESS with Pyodide from there, such as a copy beside the page

The project is the demo's (scripts/ui_demo/project): the MTC starter with ActivitySim's 25 zones and 5,000 households. It comes with
one saved run, `base`, made here, so that there are results to look at before a visitor runs anything.

    index.html, static/   the app's own page, as its server gives it
    page.js, page.css     the page's side: they take its questions to a worker
    worker.js             a Python in a worker, which is the app or a run
    code.zip              choicegraph, and tab.py and lacks.py, which run it there
    project.tar.gz        the project, its skims made ready, and the saved run
    tab.json              where these are, and Pyodide

Python, NumPy and Polars come from Pyodide's own address, not from here. tests/test_browser_tab.py runs the page.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from importlib.metadata import distribution
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "ui_demo"))
sys.path.insert(0, str(HERE))

import polars as pl
from lacks import as_here  # found on the paths set above
from record import SAID_AS, copy_pages, make_project, served, without_folders

import choicegraph

OUT = ROOT / "docs" / "_generated" / "in-your-browser"  # conf.py serves docs/_generated
PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"
RUN = "base"


def pack_code(file: Path) -> None:
    """choicegraph as it is here, with what an installed one says of itself, and the tab's own two modules."""
    package = Path(choicegraph.__file__).parent
    about = distribution("choicegraph")
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(package.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                z.write(path, path.relative_to(package.parent))
        for name in ("METADATA", "entry_points.txt"):
            z.writestr(f"choicegraph-{about.version}.dist-info/{name}", about.read_text(name) or "")
        for name in ("tab.py", "lacks.py"):
            z.write(HERE / name, name)


def run(project: Path) -> None:
    """The saved run, made without Numba as in the tab: with 25 zones that takes less time than to compile."""
    plain = "import sys; sys.modules['numba'] = None; from choicegraph.cli import main; sys.exit(main(sys.argv[1:]))"
    subprocess.run([sys.executable, "-c", plain, "run", str(project), "--name", RUN], check=True)


def as_in_a_tab(project: Path) -> None:
    """Change a project's files to those that the tab's Python reads: tables as Arrow, and the folder it is in there."""
    for path in project.rglob("*"):
        if path.suffix == ".parquet":
            body = path.read_bytes()
            said = {k: v for k, v in pl.read_parquet_metadata(body).items() if k != "ARROW:schema"}
            path.write_bytes(as_here(pl.read_parquet(body), said))
        elif path.suffix in (".json", ".jsonl", ".log", ".yaml") and "skims" not in path.parts:
            text = path.read_text(encoding="utf-8")
            if (now := without_folders(text, project).replace(str(project), SAID_AS)) != text:
                path.write_text(now, encoding="utf-8")


def build(out: Path, project: Path, pyodide: str = PYODIDE) -> None:
    """The page for a project that has its inputs and its saved run."""
    out.mkdir(parents=True, exist_ok=True)
    with served(project) as app:
        copy_pages(app, out, "choicegraph in this tab", (HERE / "page.css", HERE / "page.js"))
    (out / "worker.js").write_bytes((HERE / "worker.js").read_bytes())
    pack_code(out / "code.zip")
    as_in_a_tab(project)
    with tarfile.open(out / "project.tar.gz", "w:gz") as tar:  # it keeps when a file was written, to a part of a second
        tar.add(project, ".")
    about = {"pyodide": pyodide, "code": "code.zip", "stored": "project.tar.gz", "project": SAID_AS}
    (out / "tab.json").write_text(json.dumps(about), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    ap.add_argument(
        "out", type=Path, nargs="?", default=OUT, help="the folder to make (default: docs/_generated/in-your-browser)"
    )
    ap.add_argument("--inputs", type=Path, help="a folder that has some of the project's input files already")
    ap.add_argument(
        "--pyodide", default=PYODIDE, help="the folder of Pyodide's files, on the web or relative to the page"
    )
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="choicegraph-tab-") as folder:
        made = Path(folder).resolve() / "myregion"
        make_project(made, args.inputs)
        run(made)
        build(args.out.resolve(), made, args.pyodide)
    size = sum(p.stat().st_size for p in args.out.rglob("*") if p.is_file())
    print(f"the page is in {args.out}: {size / 1e6:.0f} MB")
