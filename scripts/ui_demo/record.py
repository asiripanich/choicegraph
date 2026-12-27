"""Make the demo of the browser app: its own pages, with recorded answers in place of its server.

    python scripts/ui_demo/record.py                       into docs/_generated/demo, which the docs site serves at demo/
    python scripts/ui_demo/record.py OUT --inputs FOLDER   with the input files that this folder has, and the others fetched

It runs `choicegraph ui` on a small project (project/ beside this file, with ActivitySim's 5,000 example households and the
shapes of their 25 zones), asks it everything a visitor of the demo can ask, and writes each answer to a file. demo.js
answers the page from those files. The app's own pages are copied as they are served, so the demo follows the app without a
change here: a screen that asks a new question needs it in `PLAIN`, and says so on the page until it is there.

What a visitor can do beside reading, and what is recorded for it:

    change a number     every CSV of coefficients: what the app says once its numbers are changed (`record_edits`)
    start a run         the runs of RUNS, each filmed as the Run screen shows it (`record_run`)
    compare             every run as the base of all others, for everyone and for each segment of segments.yaml; and what the people
                        of each run could choose (`record_could`)
    follow a household  a few of them (HOMES), the same ones in every run, with every choice behind their day (`ask_homes`)

Nothing here is kept in the repository: the docs build records the demo again each time, in about six minutes. The numbers
that a model chose are the same each time; the seconds and the memory of the runs are those of the machine that built it.
tests/test_browser.py records a small project and holds the demo's answers to the app's own; tests/test_ui_demo.py checks what
needs no browser: that the change of TRY is in this one, the shapes of its zones, the order of the households.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Collection, Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from csv import DictReader
from multiprocessing import get_context
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, urljoin

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "docs" / "_generated" / "demo"  # conf.py serves docs/_generated
DATA = "https://raw.githubusercontent.com/ActivitySim/activitysim/v1.6.0/activitysim/examples/prototype_mtc/data/"
INPUTS = ("land_use.csv", "households.csv", "persons.csv", "skims.omx")
# the shapes of all the zones of the Bay Area, of which the example has the first 25: a shapefile, in degrees
MTC = "https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/1b4bea5ae8dc967b99629ce6a2e0857aac575069/"
SHAPES = MTC + "utilities/geographies/"
SHAPEFILE = ("bayarea_rtaz1454_rev1_WGS84.shp", "bayarea_rtaz1454_rev1_WGS84.dbf")
SAID_AS = "/home/you/myregion"  # in place of the folder this ran in
TOKEN = "demo"
EVERY = 0.4  # seconds between two frames of a run
PART = 1200  # numbers changed at once: the app takes long over the list of many

# the change that the demo suggests, and has a run of: cycling to work, by people with a car for every worker
# row and option are what the page calls it
TRY = {
    "step": "activitysim.tour_mode_choice",
    "row": "A car for every worker",
    "option": "Bike",
    "name": "ASC_auto_sufficient",
    "index": "work",
    "column": "BIKE",
    "value": "0.5",
}


class Run(NamedTuple):
    name: str
    scenario: str = ""
    saved: bool = False  # there when the demo opens; the visitor starts the others, under a name of their own
    changed: bool = False  # of the change that the demo suggests


RUNS = (
    Run("base", saved=True),
    Run("dearer_driving", "dearer_driving", saved=True),
    Run("free_transit", "free_transit"),
    Run("demo-again"),
    Run("demo-changed", changed=True),
)
PLAIN = ("project", "steps", "changes", "signature", "graph", "calibrations")  # asked for as they are
# the households that a visitor can look at: the first of these lists of the first run, and the same ones in the other runs
HOMES = {"rare": 8, "trips": 1}


@contextmanager
def served(project: Path) -> Iterator[Client]:
    """The app of a project, as `choicegraph ui` serves it."""
    from choicegraph.ui.server import App
    from choicegraph.ui.workspace import Workspace

    server = App(Workspace(project), token=TOKEN)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield Client(server.port)
    finally:
        server.shutdown()
        server.server_close()


class Client:
    """The app's server, asked as its page asks it."""

    def __init__(self, port: int, token: str = TOKEN) -> None:
        self.at, self.token = f"http://127.0.0.1:{port}/", token

    def get(self, question: str) -> dict:
        return json.loads(self.fetch(f"api/{question}"))

    def post(self, route: str, body: dict) -> dict:
        return json.loads(self.fetch(f"api/{route}", json.dumps(body).encode()))

    def fetch(self, path: str, body: bytes | None = None) -> bytes:
        head = {"X-Token": self.token, "Content-Type": "application/json"}
        try:
            with urllib.request.urlopen(urllib.request.Request(self.at + path, body, head)) as answer:
                return answer.read()
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"{path[:200]}: {exc.code} {exc.read().decode(errors='replace')[:500]}") from None


def ask(route: str, **query: str) -> str:
    """A question as the page asks it. demo.js puts what a page asks in the same form: the keys in order."""
    return route + ("?" + "&".join(f"{k}={quote(v, safe='')}" for k, v in sorted(query.items())) if query else "")


def without_folders(text: str, project: Path) -> str:
    """JSON with plain folders in place of this machine's; JSON writes each \\ of a Windows path twice."""
    for folder, said in ((project, SAID_AS), (ROOT, "/home/you/choicegraph")):
        text = text.replace(json.dumps(str(folder), ensure_ascii=False)[1:-1], said)
    return text


class Recording:
    def __init__(self, out: Path, app: Client, project: Path) -> None:
        self.out, self.app, self.project = out, app, project
        self.index: dict = {"questions": {}, "csv_of": {}, "runs": [], "segments": {}}
        self.files: dict[str, str] = {}  # an answer: the file it is in

    def put(self, name: str, value: object) -> str:
        """Write one answer, once if two questions have the same; the folders of this machine are not in it."""
        text = without_folders(json.dumps(value, separators=(",", ":"), ensure_ascii=False), self.project)
        if text in self.files:
            return self.files[text]
        file = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")[:60]
        file = f"answers/{file}-{hashlib.sha1(name.encode()).hexdigest()[:8]}.json"
        path = self.out / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.files[text] = file
        return file

    def keep(self, question: str, value: dict | None = None) -> dict:
        value = self.app.get(question) if value is None else value
        self.index["questions"][question] = self.put(question, value)
        return value

    # ------------------------------------------------------------------ the models
    def record_steps(self) -> dict[str, dict]:
        """Every step, and each other spec that its page opens."""
        found = {}
        for step in self.app.get("steps")["steps"]:
            first = ask("step", id=step["id"])
            found[first] = self.keep(first)
            for file in found[first].get("files") or []:
                question = ask("step", id=step["id"], file=file["file"])
                found[question] = self.keep(question)
        return found

    def record_edits(self, steps: dict[str, dict]) -> None:
        """Every number of each CSV of coefficients is changed at once and taken back, and what the app then says is kept
        beside what it said before: for each number the line in the list of changes, for each page that shows the CSV what
        is different on it but for the numbers, and which steps of a saved run are out of date."""
        by_csv: dict[str, list[str]] = {}
        for question, step in steps.items():
            model = step.get("model") or {}
            if model.get("rows") and model.get("coefficients_shown"):
                by_csv.setdefault(model["coefficients_shown"], []).append(question)
        for csv, questions in by_csv.items():
            step = steps[questions[0]]
            open_file = next(f["file"] for f in step["files"] if f["open"])
            cells = [
                {"line": row["line"], "expect": row["key"], "column": column, "was": text, "value": _other(text)}
                for row in step["model"]["rows"]
                for column, text in row["values"].items()
                if text.strip()
            ]
            if not cells:
                continue
            items, pages, stale = {}, {}, []
            for k in range(0, len(cells), PART):
                edit = {"step": step["id"], "file": open_file, "op": "set_cells", "cells": cells[k : k + PART]}
                [group] = self.app.post("edit", edit)["changes"]["groups"]
                found = group.pop("items")
                items |= {"|".join(item["cell"]): [item["id"], item["at"], item["was"]] for item in found}
                if k == 0:
                    stale = self.app.get(ask("run", name="base"))["stale"]
                    pages = {q: self._beside_numbers(steps[q], self.app.get(q)) for q in questions}
                self.app.post("undo", {"all": True})
            file = self.put(
                f"edits {csv}", {"group": group, "item": found[0], "items": items, "pages": pages, "stale": stale}
            )
            for question in questions:
                self.index["csv_of"][question] = file
        if self.app.get("changes")["changes"]["total"]:
            raise RuntimeError("the numbers were not put back")

    @staticmethod
    def _beside_numbers(was: dict, now: dict) -> list:
        """What is different on a step's page once numbers of its CSV are changed, but for the numbers."""
        if was["problems"] != now["problems"]:
            raise RuntimeError(f"with other numbers {now['id']} does not fit: {now['problems']}")
        return [d for d in differences(was, now) if d[0][:2] != ["model", "rows"]]

    # ------------------------------------------------------------------ the runs
    def record_run(self, run: Run, suggested: dict[str, str]) -> None:
        """Start a run from the app and film what its Run screen is told; then its page of results."""
        name, scenario, saved, changed = run
        edits = [self.change(suggested)] if changed else []
        self.app.post("run", {"name": name, "scenario": scenario})
        began, frames = time.monotonic(), []
        while True:
            now = self.app.get("runs")
            row = next((r for r in now["runs"] if r["name"] == name), None)
            frames.append({"at": round(time.monotonic() - began, 2), "active": now["active"], "row": row})
            if not now["active"]["running"]:
                break
            time.sleep(EVERY)
        if now["active"]["status"] != "finished":
            raise RuntimeError(f"the run {name} {now['active']['status']}:\n" + "\n".join(now["active"]["console"]))
        self.keep(ask("run", name=name))
        self.index["runs"].append(
            {"name": name, "scenario": scenario, "saved": saved, "edits": edits, "frames": self.put(f"film {name}", frames), "row": row}
        )  # fmt: skip
        if changed:
            self.app.post("undo", {"all": True})

    def change(self, one: dict[str, str]) -> dict:
        """Change one number, as TRY says it."""
        model = self.app.get(ask("step", id=one["step"]))["model"]
        row = next(r for r in model["rows"] if (r["name"], r["index"]) == (one["name"], one["index"]))
        cell = {"line": row["line"], "expect": row["key"], "column": one["column"], "value": one["value"]}
        self.app.post("edit", {"step": one["step"], "op": "set_cells", "cells": [cell]})
        return {**one, "was": row["values"][one["column"]]}

    def record_compare(self) -> None:
        names = [run["name"] for run in self.index["runs"]]
        everyone = self.app.get(ask("dashboard", base="base", runs=""))
        filters = {"everyone": {}, **{s["name"]: s["filters"] for s in everyone["segments"]}}
        self.index["segments"] = filters
        self.keep("dashboard/runs")
        for base in names:
            others = [name for name in names if name != base]
            for segment, under in filters.items():
                view = self.app.get(ask("dashboard", base=base, runs=",".join(others), filters=json.dumps(under)))
                if len(view["columns"]) != len(others):
                    raise RuntimeError(f"beside {base}: {view['refused']} {view['cannot']}")
                self.keep(ask("dashboard", base=base, segment=segment), view)
            for run in others:
                self.keep(ask("dashboard/beside", base=base, run=run))
            for table, column in _columns(filters):
                self.keep(ask("dashboard/values", run=base, table=table, column=column))
            self.record_could(base, filters)

    def record_could(self, run: str, segments: Mapping[str, dict[str, str]]) -> None:
        """What people could choose in one run: for each decision {same: what every answer about it has, of: {segment: [the rest of
        the answer, and of the one that counts likely options alone]}}, by the groups that the app starts with."""
        first = self.app.get(ask("dashboard/could", run=run))
        for panel, cannot in first["panels"].items():
            if cannot:
                continue
            answers = {
                name: [
                    self.app.get(ask("dashboard/could", run=run, panel=panel, filters=json.dumps(under), likely=likely))
                    for likely in ("", "1")
                ]
                for name, under in segments.items()
            }
            one = answers["everyone"][0]
            same = {k: v for k, v in one.items() if all(a.get(k) == v for both in answers.values() for a in both)}
            rest = {
                name: [{k: v for k, v in a.items() if k not in same} for a in both] for name, both in answers.items()
            }
            self.keep(ask("dashboard/could", run=run, panel=panel), {"same": same, "of": rest})
        self.keep(ask("dashboard/could", run=run), {"panel": first["panel"], "panels": first["panels"]})

    # ------------------------------------------------------------------ the households
    def first_homes(self, run: str, first: Mapping[str, int]) -> list[int]:
        """The households that are recorded. first: of each list of the Households screen, how many."""
        lists = {sort: self.app.get(ask("households", run=run, sort=sort))["rows"] for sort in first}
        return list(dict.fromkeys(row["id"] for sort, n in first.items() for row in lists[sort][:n]))

    def keep_homes(self, said: Mapping[str, dict]) -> None:
        """Write what `ask_homes` found of each run, with a file for each household. Two in three choices are explained alike in
        every run: those are in the file of the first run alone, which the others name (`as`)."""
        first, at = next(iter(said.values()))["homes"], {}
        for run, its in said.items():
            files = {}
            for key, home in its["homes"].items():
                if home is not first[key]:
                    was = first[key]["choices"]
                    new = {choice: about for choice, about in home["choices"].items() if was.get(choice) != about}
                    home = {**home, "choices": new, "as": at[key]}
                files[key] = self.put(f"household {key} in {run}", home)
            at = at or files
            self.keep(ask("homes", run=run), {**its, "homes": files})

    # ------------------------------------------------------------------ the pages
    def copy_pages(self) -> None:
        """The app's page and every file it asks for, from its server; their addresses are made relative."""
        page = self.app.fetch(f"?token={TOKEN}").decode()
        todo = re.findall(r'(?:href|src)="/(static/[^"]+)"', page)
        done: set[str] = set()
        while todo:
            name = todo.pop()
            if name in done:
                continue
            done.add(name)
            body = self.app.fetch(name)
            path = self.out / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            if name.endswith(".js"):
                for other in re.findall(r"""(?:from|import)\s*\(?["'](\.{0,2}/[^"']+)["']""", body.decode()):
                    todo.append(urljoin(f"/{name}", other).lstrip("/"))
        head = '<link rel="stylesheet" href="demo.css">\n<script type="module" src="demo.js"></script>\n'
        page = page.replace('"/static/', '"static/').replace("<title>choicegraph<", "<title>choicegraph demo<")
        first = page.index("<script")  # demo.js before the app, so that it hears the app's first question
        (self.out / "index.html").write_text(page[:first] + head + page[first:], encoding="utf-8")
        for name in ("demo.js", "demo.css"):
            shutil.copy(HERE / name, self.out / name)


def _other(text: str) -> str:
    """Another number that a run would take in place of this one: a nest's scale stays between 0 and its parent's."""
    return f"{float(text) * 0.999 or 0.0001:.8g}"


def differences(was: object, now: object, at: tuple = ()) -> list[tuple[list, object]]:
    """Where the second of two answers says something else, and what."""
    if isinstance(was, dict) and isinstance(now, dict) and was.keys() == now.keys():
        return [d for k in was for d in differences(was[k], now[k], (*at, k))]
    if isinstance(was, list) and isinstance(now, list) and len(was) == len(now):
        return [d for k in range(len(was)) for d in differences(was[k], now[k], (*at, k))]
    return [] if was == now else [(list(at), now)]


def _columns(segments: dict[str, dict[str, str]]) -> list[tuple[str, str]]:
    """The columns that the segments filter on, whose values the page asks for to say them in words."""
    found = {(table, re.split(r"\W", text.strip())[0]) for under in segments.values() for table, text in under.items()}
    return sorted(found)


def ask_homes(project: Path, run: str, keys: Sequence[int]) -> dict:
    """All that the Households screen can ask of these households in one run. A choice takes the app a tenth of a second, which
    adds up to a minute, so `record` has one process do this for each run."""
    with served(project) as app:
        homes = {key: {"household": about(app, "household", run, id=key)} for key in keys}
        for key, home in homes.items():
            choices = [choice["id"] for choice in home["household"]["choices"]]
            home["choices"] = {choice: about(app, "choice", run, id=key, choice=choice) for choice in choices}
        said = {**lists_of(app, run, keys), "homes": homes}
    return json.loads(without_folders(json.dumps(said, ensure_ascii=False), project))


def about(app: Client, route: str, run: str, **query: object) -> dict:
    """An answer about a run without its name, as a visitor's own run has another."""
    answer = app.get(ask(route, run=run, **{k: str(v) for k, v in query.items()}))
    return {k: v for k, v in answer.items() if k != "run"}


def lists_of(app: Client, run: str, keys: Sequence[int]) -> dict:
    """What the screen finds when these are all the households there are: {of: how many there are in truth, about: the run, lists:
    {the way to sort them: rows}, found: {number: the row of a search for it among the least likely}}."""
    every, least = about(app, "households", run, sort="id"), about(app, "households", run, sort="rare")
    rows = lambda sort, **query: about(app, "households", run, sort=sort, **query)["rows"]
    found, rare = {key: row for key in keys for row in rows("rare", find=key)}, {}
    for page in range(least["pages"]):
        rare |= {row["id"]: row for row in rows("rare", page=page) if row["id"] in keys}
        if len(rare) == len(found):
            break
    rest = [row for key, row in found.items() if key not in rare]  # the app's list is over before it comes to these
    by_number = [row for key in sorted(keys) for row in rows("id", find=key)]
    by_trips = sorted(by_number, key=lambda row: -row["trips"])
    lists = {"rare": [*rare.values(), *rest], "trips": by_trips, "id": by_number}
    [its] = [r for r in every["runs"] if r["name"] == run]
    return {"of": every["of"], "about": its, "lists": lists, "found": found}


def shown_in(was: dict[str, dict], now: dict[str, dict], one: dict[str, str]) -> str | None:
    """The first household in which somebody takes the option of the suggested change, and did not before. was, now: the
    households of `ask_homes` without the change and with it."""

    def takers(home: dict) -> set[str]:
        asked = one["step"].partition(".")[2], one["option"]
        return {c["id"] for c in home["household"]["choices"] if (c["model"], c["took"]) == asked}

    return next((key for key, home in now.items() if takers(home) - takers(was[key])), None)


def alone() -> None:
    """For a process that works beside others: one thread each, which is faster too with tables as small as a household's."""
    os.environ |= {"POLARS_MAX_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}  # read when these are imported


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
    with (into / INPUTS[0]).open(encoding="utf-8", newline="") as f:
        zones = {int(row["TAZ"]) for row in DictReader(f)}
    shapes = as_geojson(*((into / name).read_bytes() for name in SHAPEFILE), "TAZ1454", zones)
    (into / "zones.geojson").write_text(json.dumps(shapes), encoding="utf-8")


def fetch(address: str, file: Path) -> None:
    for wait in (1, 5, 20, None):
        try:
            urllib.request.urlretrieve(address, file)
            return
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


def as_geojson(shp: bytes, dbf: bytes, column: str, zones: Collection[int]) -> dict:
    """The outlines of these zones out of a shapefile: its .shp has an outline for each row of its .dbf, where `column` is the
    zone's number."""
    rows, head, wide = struct.unpack("<IHH", dbf[4:12])  # how many, and how long the head and each row are
    within, at = {}, 1  # column -> where in a row it stands; a mark comes first
    for k in range(32, head - 1, 32):
        name, size = dbf[k : k + 11].partition(b"\0")[0].decode(), dbf[k + 16]
        within[name], at = (at, at + size), at + size
    first, last = within[column]
    features, at = [], 100
    for row in range(head, head + rows * wide, wide):
        zone = int(dbf[row + first : row + last])
        [size] = struct.unpack(">I", shp[at + 4 : at + 8])  # in words of two bytes, without the 8 bytes that say it
        if zone in zones:
            parts, points = struct.unpack("<II", shp[at + 44 : at + 52])
            if parts != 1:
                raise ValueError(f"zone {zone} has {parts} outlines, and this reads one")
            xy = struct.unpack(f"<{2 * points}d", shp[at + 56 : at + 56 + 16 * points])
            ring = [[round(x, 6), round(y, 6)] for x, y in zip(xy[::2], xy[1::2])]
            shape = {"type": "Polygon", "coordinates": [ring]}
            features.append({"type": "Feature", "properties": {"zone_id": zone}, "geometry": shape})
        at += 8 + 2 * size
    return {"type": "FeatureCollection", "features": features}


def record(
    out: Path,
    project: Path,
    runs: Sequence[Run] = RUNS,
    suggested: dict[str, str] = TRY,
    homes: Mapping[str, int] = HOMES,
    say=print,
) -> None:
    """Record the demo of a project that has its inputs and no runs yet."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    began = time.monotonic()
    done = lambda what: say(f"{time.monotonic() - began:5.0f} s  {what}")
    # each run -> the first one that chose the same: under the same scenario, with the same numbers
    twin = {
        run.name: next(r.name for r in runs if (r.scenario, r.changed) == (run.scenario, run.changed)) for run in runs
    }
    pool = ProcessPoolExecutor(mp_context=get_context("spawn"), initializer=alone)
    with served(project) as app, tempfile.TemporaryDirectory(prefix="choicegraph-demo-") as folder, pool:
        this = Recording(out, app, project)
        app.post("run", {"name": "warm"})  # it compiles the kernels, which is not what a visitor should wait for
        while app.get("runs")["active"]["running"]:
            time.sleep(EVERY)
        shutil.rmtree(project / "runs" / "warm")
        done("kernels compiled")
        for run in runs:
            this.record_run(run, suggested)
        done(f"{len(runs)} runs filmed")
        # the households are asked about beside the rest, in a copy, as the rest changes the project's files
        still = shutil.copytree(project, Path(folder).resolve() / project.name)
        keys = this.first_homes(runs[0].name, homes)
        asked = {name: pool.submit(ask_homes, still, name, keys) for name in dict.fromkeys(twin.values())}
        this.index["try"] = next(edit for run in this.index["runs"] for edit in run["edits"])
        for question in PLAIN:
            this.keep(question)
        this.keep("runs", {**app.get("runs"), "runs": [], "active": {"started": False}})
        steps = this.record_steps()
        this.record_edits(steps)
        done(f"{len(steps)} pages of models, with their numbers changed")
        this.record_compare()
        done(f"{len(runs)} runs beside each other")
        said = {name: going.result() for name, going in asked.items()}
        this.keep_homes({run: said[name] for run, name in twin.items()})
        was, now = runs[0].name, next(run.name for run in runs if run.changed)
        this.index["home"] = shown_in(said[was]["homes"], said[now]["homes"], suggested)
        for run in runs:
            this.keep(ask("map", run=run.name))
        done(f"{len(keys)} households followed in each run")
        this.copy_pages()
        (out / "index.json").write_text(json.dumps(this.index, separators=(",", ":")), encoding="utf-8")
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    say(f"the demo is in {out}: {len(this.index['questions'])} answers, {size / 1e6:.0f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    ap.add_argument("out", type=Path, nargs="?", default=OUT, help="the folder to make (default: docs/_generated/demo)")
    ap.add_argument(
        "--inputs",
        type=Path,
        help="a folder with some of these: " + ", ".join((*INPUTS, *SHAPEFILE)) + "; the others are fetched",
    )
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="choicegraph-demo-") as folder:
        made = Path(folder).resolve() / "myregion"
        make_project(made, args.inputs)
        record(args.out.resolve(), made)
