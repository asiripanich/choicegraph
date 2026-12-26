"""Make the demo of the browser app: its own pages, with recorded answers in place of its server.

    python scripts/ui_demo/record.py                       into docs/_generated/demo, which the docs site serves at demo/
    python scripts/ui_demo/record.py OUT --inputs FOLDER   the four input files are here already

It runs `choicegraph ui` on a small project (project/ beside this file, with ActivitySim's 5,000 example households), asks it
everything a visitor of the demo can ask, and writes each answer to a file. demo.js answers the page from those
files. The app's own pages are copied as they are served, so the demo follows the app without a change here: a screen that
asks a new question needs it in `PLAIN`, and says so on the page until it is there.

What a visitor can do beside reading, and what is recorded for it:

    change a number     every CSV of coefficients: what the app says once its numbers are changed (`record_edits`)
    start a run         the runs of RUNS, each filmed as the Run screen shows it (`record_run`)
    compare             every run as the base of all others, for everyone and for each segment of segments.yaml

Nothing here is kept in the repository: the docs build records the demo again each time, in about three minutes. The numbers
that a model chose are the same each time; the seconds and the memory of the runs are those of the machine that built it.
tests/test_browser.py records a small project and holds the demo's answers to the app's own; tests/test_ui_demo.py checks that
the change of TRY is in this one.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, urljoin

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "docs" / "_generated" / "demo"  # conf.py serves docs/_generated
DATA = "https://raw.githubusercontent.com/ActivitySim/activitysim/v1.6.0/activitysim/examples/prototype_mtc/data/"
INPUTS = ("land_use.csv", "households.csv", "persons.csv", "skims.omx")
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
PLAIN = ("project", "steps", "changes", "signature", "graph")  # asked for as they are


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


def make_project(folder: Path, inputs: Path | None) -> None:
    shutil.copytree(HERE / "project", folder)
    (folder / "inputs").mkdir()
    for name in INPUTS:
        if inputs is not None:
            shutil.copy(inputs / name, folder / "inputs" / name)
            continue
        for wait in (1, 5, 20, None):
            try:
                urllib.request.urlretrieve(DATA + name, folder / "inputs" / name)
                break
            except OSError:
                if wait is None:
                    raise
                time.sleep(wait)


def record(out: Path, project: Path, runs: Sequence[Run] = RUNS, suggested: dict[str, str] = TRY, say=print) -> None:
    """Record the demo of a project that has its inputs and no runs yet."""
    from choicegraph.ui.server import App
    from choicegraph.ui.workspace import Workspace

    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    server = App(Workspace(project), token=TOKEN)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    began = time.monotonic()
    done = lambda what: say(f"{time.monotonic() - began:5.0f} s  {what}")
    try:
        app = Client(server.port)
        this = Recording(out, app, project)
        app.post("run", {"name": "warm"})  # it compiles the kernels, which is not what a visitor should wait for
        while app.get("runs")["active"]["running"]:
            time.sleep(EVERY)
        shutil.rmtree(project / "runs" / "warm")
        done("kernels compiled")
        for run in runs:
            this.record_run(run, suggested)
        done(f"{len(runs)} runs filmed")
        this.index["try"] = next(edit for run in this.index["runs"] for edit in run["edits"])
        for question in PLAIN:
            try:
                this.keep(question)
            except RuntimeError:  # a screen that this version of the app does not have
                if question != "graph":
                    raise
        this.keep("runs", {**app.get("runs"), "runs": [], "active": {"started": False}})
        steps = this.record_steps()
        this.record_edits(steps)
        done(f"{len(steps)} pages of models, with their numbers changed")
        this.record_compare()
        done(f"{len(runs)} runs beside each other")
        this.copy_pages()
        (out / "index.json").write_text(json.dumps(this.index, separators=(",", ":")), encoding="utf-8")
    finally:
        server.shutdown()
        server.server_close()
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    say(f"the demo is in {out}: {len(this.index['questions'])} answers, {size / 1e6:.0f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    ap.add_argument("out", type=Path, nargs="?", default=OUT, help="the folder to make (default: docs/_generated/demo)")
    ap.add_argument("--inputs", type=Path, help="a folder with " + ", ".join(INPUTS))
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="choicegraph-demo-") as folder:
        made = Path(folder).resolve() / "myregion"
        make_project(made, args.inputs)
        record(args.out.resolve(), made)
