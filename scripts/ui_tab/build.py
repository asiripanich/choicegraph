"""Make the page that runs the browser app in a tab, with no server: Python, choicegraph and an example project.

    python scripts/ui_tab/build.py                       into docs/_generated/in-your-browser, served at in-your-browser/ of the docs
    python scripts/ui_tab/build.py OUT --inputs FOLDER   with the input files that this folder has, and the others fetched
    python scripts/ui_tab/build.py OUT --pyodide ADDRESS with Pyodide from there, such as a copy beside the page

The project is project/ beside this file: the MTC starter with ActivitySim's 25 zones and 5,000 households. It comes with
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
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import zipfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from importlib.metadata import distribution
from pathlib import Path
from urllib.parse import urljoin

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import polars as pl
from lacks import as_here  # found on the path set above

import choicegraph

OUT = ROOT / "docs" / "_generated" / "in-your-browser"  # conf.py serves docs/_generated
PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"
RUN = "base"
DATA = "https://raw.githubusercontent.com/ActivitySim/activitysim/v1.6.0/activitysim/examples/prototype_mtc/data/"
INPUTS = ("land_use.csv", "households.csv", "persons.csv", "skims.omx")
# the shapes of all the zones of the Bay Area, of which the example has the first 25: the shapefile that the starter's map: names
SHAPES = (
    "https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/1b4bea5ae8dc967b99629ce6a2e0857aac575069/"
    "utilities/geographies/"
)
SHAPEFILE = tuple(f"bayarea_rtaz1454_rev1_WGS84.{part}" for part in ("shp", "dbf", "prj"))
NAMES = {"myregion": "San Francisco Bay Area", "brisbane": "Brisbane"}  # of the examples, by their folder
TOKEN = "tab"


@contextmanager
def served(project: Path) -> Iterator[str]:
    """The address of the app of a project, as `choicegraph ui` serves it."""
    from choicegraph.ui.server import App
    from choicegraph.ui.workspace import Workspace

    server = App(Workspace(project), token=TOKEN)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.port}/"
    finally:
        server.shutdown()
        server.server_close()


def said_as(project: Path) -> str:
    """The folder that a project is in there, in place of the one this ran in."""
    return f"/home/you/{project.name}"


def without_folders(text: str, project: Path) -> str:
    """JSON with plain folders in place of this machine's; JSON writes each \\ of a Windows path twice."""
    for folder, said in ((project, said_as(project)), (ROOT, "/home/you/choicegraph")):
        text = text.replace(json.dumps(str(folder), ensure_ascii=False)[1:-1], said)
    return text


def ask(address: str) -> bytes:
    with urllib.request.urlopen(address) as answer:
        return answer.read()


def copy_pages(app: str, out: Path, title: str, ours: Sequence[Path]) -> None:
    """The app's page and every file it asks for, from its server, with addresses made relative. ours: a script and a style of
    our own, which the page has before the app's, so that the script hears the app's first question."""
    page = ask(f"{app}?token={TOKEN}").decode()
    todo = re.findall(r'(?:href|src)="/(static/[^"]+)"', page)
    done: set[str] = set()
    while todo:
        name = todo.pop()
        if name in done:
            continue
        done.add(name)
        body = ask(app + name)
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        if name.endswith(".js"):
            for other in re.findall(r"""(?:from|import)\s*\(?["'](\.{0,2}/[^"']+)["']""", body.decode()):
                todo.append(urljoin(f"/{name}", other).lstrip("/"))
    page = page.replace('"/static/', '"static/').replace("<title>choicegraph<", f"<title>{title}<")
    first = page.index("<script")
    for file in ours:
        shutil.copy(file, out / file.name)
        if file.suffix == ".js":
            page = f'{page[:first]}<script type="module" src="{file.name}"></script>\n{page[first:]}'
        else:
            page = f'{page[:first]}<link rel="stylesheet" href="{file.name}">\n{page[first:]}'
    (out / "index.html").write_text(page, encoding="utf-8")


def make_project(folder: Path, inputs: Path | None) -> None:
    """The project with its inputs. inputs: a folder that has some of the files already."""
    shutil.copytree(HERE / "project", folder)
    into = folder / "inputs"
    into.mkdir()
    for at, names in ((DATA, INPUTS), (SHAPES, SHAPEFILE)):
        for name in names:
            if inputs is not None and (inputs / name).is_file():
                shutil.copy(inputs / name, into / name)
            else:
                fetch(at + name, into / name)


def fetch(address: str, file: Path) -> None:
    for wait in (1, 5, 20, None):
        try:
            urllib.request.urlretrieve(address, file)
            return
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


def pack_code(file: Path) -> None:
    """choicegraph as it is here, with what an installed one says of itself, and the tab's own two modules."""
    package = Path(choicegraph.__file__).parent
    about = distribution("choicegraph")
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(package.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                z.write(path, path.relative_to(package.parent))
        said = {  # setuptools calls the first one PKG-INFO, in the folder of the code
            "METADATA": about.read_text("METADATA") or about.read_text("PKG-INFO"),
            "entry_points.txt": about.read_text("entry_points.txt"),
        }
        for name, text in said.items():
            z.writestr(f"choicegraph-{about.version}.dist-info/{name}", text or "")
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
            if (now := without_folders(text, project).replace(str(project), said_as(project))) != text:
                path.write_text(now, encoding="utf-8")


def build(out: Path, *projects: Path, pyodide: str = PYODIDE) -> None:
    """The page for projects that have their inputs and their saved run: the first is the one that it opens with."""
    out.mkdir(parents=True, exist_ok=True)
    with served(projects[0]) as app:
        copy_pages(app, out, "choicegraph in this tab", (HERE / "page.css", HERE / "page.js"))
    (out / "worker.js").write_bytes((HERE / "worker.js").read_bytes())
    pack_code(out / "code.zip")
    examples = []
    for project in projects:
        as_in_a_tab(project)
        stored = f"{project.name}.tar.gz"
        with tarfile.open(out / stored, "w:gz") as tar:  # it keeps when a file was written, to a part of a second
            tar.add(project, ".")
        name = NAMES.get(project.name, project.name)
        examples.append({"id": project.name, "name": name, "stored": stored, "project": said_as(project)})
    about = {"pyodide": pyodide, "code": "code.zip", "examples": examples}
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
