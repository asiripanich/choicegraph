"""Make the page that runs the no-install version, in a tab with no server: Python, choicegraph and nine example projects.

    python scripts/ui_tab/build.py                       into docs/_generated/in-your-browser, served at in-your-browser/ of the docs
    python scripts/ui_tab/build.py OUT --inputs FOLDER   with the input files that this folder has, and the others fetched
    python scripts/ui_tab/build.py OUT --brisbane FILE   with Brisbane's data from this file, not fetched
    python scripts/ui_tab/build.py OUT --brisbane-web FILE  and those with every zone from this one, which then goes with the page
    python scripts/ui_tab/build.py OUT --cache FOLDER    with what is downloaded and compiled kept in this folder
    python scripts/ui_tab/build.py OUT --pyodide ADDRESS with Pyodide from there, such as a copy beside the page

The page opens with myregion, which is project/ beside this file: the MTC starter with ActivitySim's 25 zones and 5,000 households.
In its bar a visitor picks another one. brisbane is the models of examples/brisbane/calibrated as they are now, with the files of
brisbane/ beside this one and the small data that examples/brisbane/small_brisbane.py cuts. Those data are fetched, as main holds none.
brisbane-all-zones is the same models with every zone and 20,000 homes, on data that examples/brisbane/browser_version.py cuts. Those have an
address of their own, which the page fetches them from: a browser then keeps them when this page is made again.
bay-area-roads is the first one with its car trips on the roads, made by roads.py; aequilibrae_wasm/ compiles AequilibraE for it.
The other five are examples of ActivitySim's own, made by agencies.py from its source package.
Each comes with one saved run, `base`, made here, so that there are results to look at before a visitor runs anything.

    index.html, static/   the app's own page, as its server gives it
    page.js, page.css     the page's side: they take its questions to a worker
    gumbel-in-tab.js, .css   Gumbel, the mascot, who greets and shows demo/, a recorded talk with an AI assistant
    worker.js             a Python in a worker, which is the app or a run
    code.zip              choicegraph, and app_in_tab.py and browser_replacements.py, which run it there
    NAME.tar.gz           a project, its skims made ready, and the saved run. The page fetches that of the example it shows alone
    aequilibrae.zip       AequilibraE, which only the example with roads fetches
    tab.json              where these are, and Pyodide

Python, NumPy and Polars come from Pyodide's own address, not from here. tests/test_browser_tab.py runs the page.
"""

from __future__ import annotations

import argparse
import hashlib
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
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from functools import partial
from importlib.metadata import distribution
from multiprocessing import get_context
from pathlib import Path
from urllib.parse import urljoin

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import agencies  # these and lacks are found on the path set above
import packed_skims
import polars as pl
import roads
from aequilibrae_wasm import compile as wasm
from browser_replacements import as_here

import choicegraph
from choicegraph import running_version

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
CITY = ROOT / "examples" / "brisbane"
# What examples/brisbane/small_brisbane.py made, in a release of the repository of the examples' data
SMALL_BRISBANE = "https://github.com/asiripanich/choicegraph-data/releases/download/brisbane-1/brisbane-small.tar.gz"
SMALL_BRISBANE_SHA256 = "32e595e07f24f0e81e8a102d384487416903f00817b5a251e5334fd972d6a17b"
# What examples/brisbane/browser_version.py made, with every zone: the page fetches it itself, from the pages of the same repository, as a browser
# can't read the files of a release
WEB_BRISBANE = "https://asiripanich.github.io/choicegraph-data/brisbane-1-web/brisbane-web.tar.gz"
WEB_BRISBANE_RELEASE = (
    "https://github.com/asiripanich/choicegraph-data/releases/download/brisbane-1-web/brisbane-web.tar.gz"
)
WEB_BRISBANE_SHA256 = "eaf5430033f5a5d0797ae8cc5aa43aee5e56f8550bddc493f9fe1c84c8e98e10"
WHOLE = "brisbane-all-zones"
ESTIMATIONS = {  # those that end in a tab in some 15 seconds, and what the app says of them
    "long_term": "Cars owned, working from home, and days a week worked at home",
    "rides": "Who drives each child to school, and home",
}
# The examples by their folder: the name in the list, and what the bar says of one before anything else
EXAMPLES = {
    "myregion": ("San Francisco Bay Area", ""),
    "brisbane": (
        "Brisbane",
        "A small Brisbane: 327 suburbs, 5,000 homes, no road traffic and too few walks.",
    ),
    WHOLE: ("Brisbane, all zones", "Brisbane with all its 2,121 zones and 20,000 of its homes. No road traffic."),
    roads.NAME: roads.LISTED,
    **agencies.EXAMPLES,
}
AEQUILIBRAE = "aequilibrae.zip"
TOKEN = "tab"


@contextmanager
def served(project: Path) -> Iterator[str]:
    """The address of the app of a project, as `choicegraph ui` serves it."""
    from choicegraph.ui.project_view import Workspace
    from choicegraph.ui.server import App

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
        elif name.endswith(".css"):
            for other in re.findall(r"""url\(["']?([\w./-]+\.\w+)""", body.decode()):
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
    """The project with its inputs. inputs: a folder that has some of the files already. project/ says only what it changes in
    the starter, and the project made here has every file of both (roads.whole)."""
    roads.whole(HERE / "project", folder)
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


def small_brisbane(file: Path) -> None:
    otherwise = "Make the file with examples/brisbane/small_brisbane.py and give it with --brisbane FILE."
    data_of_brisbane(file, SMALL_BRISBANE, SMALL_BRISBANE_SHA256, otherwise)


def data_of_brisbane(file: Path, address: str, sha256: str, otherwise: str) -> None:
    """Fetch Brisbane's data, and stop with what is wrong when they are not there or are others."""
    try:
        fetch(address, file)
    except OSError as exc:
        raise SystemExit(f"Brisbane's data can't be fetched from {address}: {exc}. {otherwise}") from exc
    if (found := checksum(file)) != sha256:
        said = f"has the SHA-256 checksum {found}, and {sha256} was expected"
        raise SystemExit(f"Brisbane's data are not those that this page was made for: {address} {said}. {otherwise}")


def checksum(file: Path) -> str:
    return hashlib.sha256(file.read_bytes()).hexdigest()


def make_whole_brisbane(folder: Path, data: Path) -> None:
    """The same with every zone: the data are files of the project already, but for its store of travel times, which is packed."""
    make_brisbane(folder, None)
    shutil.copytree(HERE / WHOLE, folder, dirs_exist_ok=True)
    with tarfile.open(data) as tar:
        tar.extractall(folder, filter="data")
    store = folder / "inputs" / "skims"
    with (store / "skims.bin").open("wb") as f:
        packed_skims.unpack(store, f)


def make_brisbane(folder: Path, data: Path | None) -> None:
    """The calibrated models of examples/brisbane as a project of one folder, with these data, if any, and two estimations on the survey."""
    new = ["new", str(folder), "--from", str(CITY / "calibrated")]
    subprocess.run([sys.executable, "-m", "choicegraph", *new], check=True, stdout=subprocess.DEVNULL)
    # the roads, and what a tab has no time for
    for gone in ("packages/aequilibrae", "calibrations", "estimations", "studies"):
        shutil.rmtree(folder / gone)
    shutil.copytree(CITY / "survey" / "packages", folder / "survey" / "packages")
    shutil.copytree(HERE / "brisbane", folder, dirs_exist_ok=True)
    for name, says in ESTIMATIONS.items():
        text = (CITY / "project" / "estimations" / name / "estimation.yaml").read_text(encoding="utf-8")
        into = folder / "estimations" / name
        into.mkdir(parents=True)
        text = text.replace("survey: ../../../survey\n", f"description: {says}\nsurvey: ../../survey\n")
        (into / "estimation.yaml").write_text(text, encoding="utf-8")
    if data is None:
        return
    with tarfile.open(data) as tar:
        for part in tar.getmembers():
            top, _, rest = part.name.partition("/")
            part.name = {"inputs": f"inputs/{rest}", "survey": f"survey/inputs/{rest}"}.get(top, f"inputs/{part.name}")
            tar.extract(part, folder, filter="data")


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
        if commit := running_version.commit():  # not a release: as an install from git says it, which the app shows
            vcs = {"vcs": "git", "commit_id": commit}
            said["direct_url.json"] = json.dumps({"url": "https://github.com/asiripanich/choicegraph", "vcs_info": vcs})
        for name, text in said.items():
            z.writestr(f"choicegraph-{about.version}.dist-info/{name}", text or "")
        for name in ("app_in_tab.py", "browser_replacements.py", "packed_skims.py"):
            z.write(HERE / name, name)


def run(project: Path) -> None:
    """The saved run, made without Numba as in the tab: with 25 zones that takes less time than to compile. Without checkpoints, which
    a page would download for nothing: the tab's Python is another one, so its scenarios take no step from this run."""
    plain = "import sys; sys.modules['numba'] = None; from choicegraph.cli import main; sys.exit(main(sys.argv[1:]))"
    subprocess.run(
        [sys.executable, "-c", plain, "run", str(project), "--name", RUN, "--checkpoint", "none"], check=True
    )


def make_agency(name: str, within: Path, examples: Path, cache: Path) -> Path:
    """One of ActivitySim's examples with its saved run."""
    project = within / name
    agencies.make(name, project, examples, cache)
    run(project)
    return project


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


def build(
    out: Path, *projects: Path, pyodide: str = PYODIDE, aequilibrae: Path | None = None, web: Path | None = None
) -> None:
    """The page for projects that have their inputs and their saved run: the first is the one that it opens with. aequilibrae: as
    aequilibrae_wasm made it, for the one with roads. web: the data of the one with every zone, which its page fetches from their own
    address, or from here when they are other ones."""
    out.mkdir(parents=True, exist_ok=True)
    with served(projects[0]) as app:
        copy_pages(
            app, out, "choicegraph in this tab", (HERE / "page.css", HERE / "gumbel-in-tab.css", HERE / "page.js")
        )
    for name in ("worker.js", "gumbel-in-tab.js"):
        shutil.copy(HERE / name, out / name)
    shutil.copytree(HERE / "demo", out / "demo", dirs_exist_ok=True)
    pack_code(out / "code.zip")
    if aequilibrae is not None:
        shutil.copy(aequilibrae, out / AEQUILIBRAE)
    examples = []
    for project in projects:
        as_in_a_tab(project)
        stored = f"{project.name}.tar.gz"
        apart = set()
        if project.name == WHOLE and web is not None:
            with tarfile.open(web) as tar:
                apart = {f"./{name}" for name in tar.getnames()} | {"./inputs/skims/skims.bin"}
        with tarfile.open(out / stored, "w:gz") as tar:  # it keeps when a file was written, to a part of a second
            tar.add(project, ".", filter=lambda part, apart=apart: None if part.name in apart else part)
        name, says = EXAMPLES.get(project.name, (project.name, ""))
        group = agencies.GROUP if project.name in agencies.EXAMPLES else ""
        said = {"id": project.name, "name": name, "group": group, "says": says}
        if project.name == roads.NAME and aequilibrae is not None:
            said["assigns"] = {"zip": AEQUILIBRAE, "packages": wasm.PACKAGES}
        if project.name == WHOLE and web is not None:
            url = WEB_BRISBANE
            if (sha256 := checksum(web)) != WEB_BRISBANE_SHA256:
                url = shutil.copy(web, out / "brisbane-web.tar.gz").name
            said |= {"data": {"url": url, "sha256": sha256, "mb": round(web.stat().st_size / 1e6)}, "phone": "brisbane"}
        examples.append({**said, "stored": stored, "project": said_as(project)})
    about = {"pyodide": pyodide, "code": "code.zip", "examples": examples}
    (out / "tab.json").write_text(json.dumps(about), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    ap.add_argument(
        "out", type=Path, nargs="?", default=OUT, help="the folder to make (default: docs/_generated/in-your-browser)"
    )
    ap.add_argument("--inputs", type=Path, help="a folder that has some of the Bay Area's input files already")
    ap.add_argument("--brisbane", type=Path, metavar="FILE", help="what examples/brisbane/small_brisbane.py made")
    ap.add_argument("--brisbane-web", type=Path, metavar="FILE", help="what examples/brisbane/browser_version.py made")
    ap.add_argument("--cache", type=Path, help="where what is downloaded and compiled is, or goes (500 MB)")
    ap.add_argument(
        "--pyodide", default=PYODIDE, help="the folder of Pyodide's files, on the web or relative to the page"
    )
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="choicegraph-tab-") as folder:
        within = Path(folder).resolve()
        bay_area, brisbane = within / "myregion", within / "brisbane"
        make_project(bay_area, args.inputs)
        run(bay_area)
        if (data := args.brisbane) is None:
            small_brisbane(data := within / "brisbane-small.tar.gz")
        make_brisbane(brisbane, data)
        run(brisbane)
        (
            brisbane / "inputs" / "skims.omx"
        ).unlink()  # the store that the run made has the same numbers, and is the smaller
        if (web := args.brisbane_web) is None:
            otherwise = "Make the file with examples/brisbane/browser_version.py and give it with --brisbane-web FILE."
            data_of_brisbane(
                web := within / "brisbane-web.tar.gz", WEB_BRISBANE_RELEASE, WEB_BRISBANE_SHA256, otherwise
            )
        make_whole_brisbane(whole := within / WHOLE, web)
        run(whole)
        cache = (args.cache or within / "cache").resolve()
        with_roads = within / roads.NAME
        roads.make(with_roads, bay_area, cache)
        run(with_roads)
        aequilibrae = wasm.compiled(cache)
        source = agencies.source(cache, within / "source")
        # started afresh: a copy of this process would wait for ever for the threads of Polars, which it has not
        with ProcessPoolExecutor(mp_context=get_context("spawn")) as pool:
            others = list(pool.map(partial(make_agency, within=within, examples=source, cache=cache), agencies.HOMES))
        projects = (bay_area, with_roads, brisbane, whole, *others)
        build(args.out.resolve(), *projects, pyodide=args.pyodide, aequilibrae=aequilibrae, web=web)
    size = sum(p.stat().st_size for p in args.out.rglob("*") if p.is_file())
    print(f"the page is in {args.out}: {size / 1e6:.0f} MB")
