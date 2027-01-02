"""What the Results screen asks: runs beside a base, for everyone or for one part of the population.

The numbers are core.compare_results's, as `choicegraph compare A,B --segment NAME` prints them: one `Board` for the server,
which keeps the runs it has read, asked by one request at a time. What the screen adds is plain words for the names
(plain_names.py) and the lines a segment adds to segments.yaml, shown before they are written.

A click while an answer is being worked out asks again before the first answer is there. Of the questions of one page that
wait for their turn only the newest is worked out; the others are answered with {"superseded": true}.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import math
import re
import threading
from collections.abc import Collection, Mapping, Sequence
from functools import cached_property
from typing import TYPE_CHECKING

import yaml

from .._yaml import load_yaml
from ..core.editing import files
from ..core.editing.spec_edits import EditError
from ..core.packages.declarations import HOUSEHOLDS, PERSONS
from ..errors import DataError, SpecError
from ..machine.files import insist
from .plain_names import Words, plain_name

if TYPE_CHECKING:
    from ..core.compare_results.results_screen import Board
    from ..core.packages.declarations import Declarations
    from .change_by_part import DidWhat
    from .project_view import Workspace

SUPERSEDED = {"superseded": True}
UNITS = ("miles", "km", "kilometres", "kilometers", "minutes", "dollars")  # what a text of words.yaml may start with
ACRONYM = 4  # a longer name in capitals is a word: DISTRICT, but SA4
SHORT = 48  # the letters of what is said of a column where a menu lists it
_NAME = re.compile(r"[A-Za-z0-9]*[a-z0-9_][A-Za-z0-9_]*|[A-Z0-9_]+")  # a name as a file has it, not a text for people


class Dashboard:
    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace
        self._made = threading.Lock()  # held while the board is made
        self._asked = threading.Lock()  # held while a question about the panels is worked out
        self._board: Board | None = None
        self._newest: dict[str, int] = {}  # page -> the number of its latest question
        self._apart: tuple[str, dict[str, bool]] = (
            "",
            {},
        )  # scenario -> whether it changes several things, by the files' signature

    @property
    def board(self) -> Board:
        """The one board of this server, made at the first question."""
        with self._made:
            if self._board is None:
                from ..core.compare_results.results_screen import Board

                self._board = Board(self.workspace.root)
            return self._board

    def larger(self) -> str | None:
        """The column of the zones that says in which larger zone each is, where the project's shapes are of those (`of:` under map:)."""
        now = self.workspace.state().loaded
        given = now.decl.zone_map if now is not None else None
        return given.of if given is not None else None

    # ------------------------------------------------------------------ questions
    def view(
        self,
        base: str,
        runs: Sequence[str],
        filters: Mapping[str, str],
        anyway: Collection[str] = (),
        page: str = "",
        asked: int = 0,
        bases: Mapping[str, str] | None = None,
        bands: Mapping[str, object] | None = None,
    ) -> dict:
        """These runs beside the base, or beside the run that `bases` has for them, as Board.view says it, with plain words for what
        it names. page, asked: the page that asks, and the number of its question. bands: a model that chooses a zone -> the first distance, the
        last one and the step that a person picked for it.

        Where a filter has a mistake: `wrong`, table -> what is wrong with its filter, and the base alone under the others,
        so that the page can show the filters and have this one mended."""
        self._newest[page] = max(asked, self._newest.get(page, 0))
        from ..core.result_tables.distance_bands import parsed

        cut = parsed(bands or {})
        with self._asked:
            if asked < self._newest[page]:
                return SUPERSEDED
            try:
                return {**self.said(self.board.view(base, runs, filters, anyway, bases, cut)), "wrong": {}}
            except (SpecError, DataError):
                each = {table: self.rows(base, table, {table: text}) for table, text in filters.items()}
                wrong = {table: answer["error"] for table, answer in each.items() if "error" in answer}
                if not wrong:
                    raise
            others = {table: text for table, text in filters.items() if table not in wrong}
            return {**self.said(self.board.view(base, [], others, bands=cut)), "wrong": wrong}

    def spread(
        self,
        base: str,
        runs: Sequence[str],
        filters: Mapping[str, str],
        anyway: Collection[str],
        panel: str,
        key: Sequence[object],
        nest: bool,
        bases: Mapping[str, str] | None = None,
        bands: Mapping[str, object] | None = None,
    ) -> dict:
        """One row of a panel in every run behind it (Board.spread)."""
        from ..core.result_tables.distance_bands import parsed

        return self.board.spread(base, runs, filters, anyway, panel, key, nest, bases, parsed(bands or {}))

    def could(
        self,
        run: str,
        panel: str,
        filters: Mapping[str, str],
        by: tuple[str, str] | None,
        likely: int,
        page: str = "",
        asked: int = 0,
    ) -> dict:
        """What the people of a run could choose, as Board.could says it, with plain words for what it names. page, asked:
        as for `view`."""
        page = f"{page} could"
        self._newest[page] = max(asked, self._newest.get(page, 0))
        with self._asked:
            if asked < self._newest[page]:
                return SUPERSEDED
            out, words = self.board.could(run, panel, filters, by, likely), self._words()
        step = out["panel"].rpartition(".")[2]
        out["said"] = words.steps.get(step, "")
        for option in out.get("options", ()):
            hour = out["clock"].get(option["value"])
            option["said"] = plain_value(words, option["value"], option["label"], step) if hour is None else _hour(hour)
        for nest in out.get("nests", ()):
            nest["said"] = plain_value(words, nest["value"], nest["label"], step)
        for column in out.get("can_by", ()):
            says = column["says"] or words.columns.get(f"{column['table']}.{column['column']}", "")
            column["says"] = says if len(says) <= SHORT else ""  # a menu has room for a few words
        if of := out.get("by"):
            of["said"] = words.columns.get(f"{of['table']}.{of['column']}") or plain_name(of["column"])
            for group in out["groups"][1:]:
                group["said"] = _group(words, group, of["column"])
        return out

    def where(
        self,
        base: str,
        runs: Sequence[str],
        filters: Mapping[str, str],
        anyway: Collection[str],
        asks: Mapping[str, str],
        page: str = "",
        asked: int = 0,
        bases: Mapping[str, str] | None = None,
    ) -> dict:
        """Where one of the runs differs from what it stands beside, as Board.where says it, with plain words for the places and the
        areas. asks: run, panel, key, nest, at, by and zones, those that the page has; zones=1: by the zones as they are; page, asked: as for `view`."""
        page = f"{page} map"
        self._newest[page] = max(asked, self._newest.get(page, 0))
        with self._asked:
            if asked < self._newest[page]:
                return SUPERSEDED
            names = {name: asks.get(name, "") for name in ("run", "panel", "key", "at")}
            nest, by = asks.get("nest") == "1", "" if asks.get("zones") == "1" else asks.get("by")
            self.board.larger = self.larger()
            out = self.board.where(base, runs, filters, anyway, **names, nest=nest, by=by, bases=bases)
            words = self._words()
        for place in out.get("places", ()):
            place["said"] = _place(words, place["table"], place["column"])
        for area in out.get("areas", ()):
            area["said"] = areas_said(words, area["column"])
        if out.get("names"):
            out["names"] = [area_said(words, *area, out["by"]) for area in zip(out["ids"], out["names"], strict=True)]
        return out

    def shadow(self, runs: Sequence[str], panel: str) -> dict:
        """The shadow pricing of a model in these runs, as Board.shadow says it, with plain words for its segments."""
        out, words = self.board.shadow(runs, panel), self._words()
        column = (out["column"] or "").rpartition(".")[2]
        for group in out["segments"]:
            for segment in group:
                segment["said"] = plain_value(words, segment["value"], segment["label"], column)
        out["by"] = (words.columns.get(out["column"]) or plain_name(column)) if out["column"] else "Segment"
        return out

    def runs(self) -> list[dict]:
        """The runs that have numbers, each with `apart`: whether its scenario changes several things, which `parts` tells apart.
        In a browser tab none can be: the runs that it takes need more than one process."""
        from .change_by_part import several

        now = self.workspace.signature()
        if self._apart[0] != now:  # the page asks every few seconds
            self._apart = (now, {})
        known = self._apart[1]
        rows = self.board.runs()
        for name in {r["scenario"] for r in rows if r["scenario"]} - known.keys():
            known[name] = self.workspace.runner.several and several(self.workspace.root, name)
        return [{**r, "apart": known.get(r["scenario"], False)} for r in rows]

    def parts(self, base: str, run: str, filters: Mapping[str, str]) -> dict:
        """How much of what a scenario changes each part of it did (change_by_part.py)."""
        with self._asked:
            return self._did_what.ask(base, run, filters)

    @cached_property
    def _did_what(self) -> DidWhat:
        from .change_by_part import DidWhat

        return DidWhat(self)

    def gains(
        self,
        base: str,
        runs: Sequence[str],
        filters: Mapping[str, str],
        anyway: Collection[str],
        asks: Mapping[str, str],
        page: str = "",
        asked: int = 0,
        bases: Mapping[str, str] | None = None,
    ) -> dict:
        """What one of the runs is worth to the people of what it stands beside, as Board.gains says it, with plain words for its groups
        and areas. asks: run, by, map (1: by where they live), area and zones (1: the zones as they are), those that the page has; page, asked:
        as for `view`."""
        from ..core.compare_results.who_gains import THEIRS

        page = f"{page} gains"
        self._newest[page] = max(asked, self._newest.get(page, 0))

        def given_up() -> bool:
            return asked < self._newest[page]

        of, _, column = asks.get("by", "").partition(".")
        # not one at a time as the others: the first answer for a run may take a minute, in a process of its own
        self.board.larger = self.larger()
        out = self.board.gains(
            base,
            runs,
            filters,
            anyway,
            asks.get("run", ""),
            by=(of, column) if column or of == THEIRS else None,
            on_map=asks.get("map") == "1",
            area="" if asks.get("zones") == "1" else asks.get("area") or None,
            given_up=given_up,
            bases=bases,
        )
        if out is None or given_up():
            return SUPERSEDED
        if out["why"]:
            return out
        words = self._words()
        for column in out["can_by"]:
            says = column["says"] or words.columns.get(f"{column['table']}.{column['column']}", "")
            column["says"] = says if len(says) <= SHORT else ""
        if (by := out["by"]) and by["table"] == THEIRS:
            by["said"] = "changed for"
            for group in out["groups"]:
                group["said"] = group.get("name") or "Everybody else"
        elif by:
            by["said"] = words.columns.get(f"{by['table']}.{by['column']}") or plain_name(by["column"])
            sign = out["currency"] if "dollars" in by["unit"].split() else ""  # year-2000 dollars
            for group in out["groups"]:
                group["said"] = _group(words, group, by["column"], sign)
        if where := out["map"]:
            for area in where["areas"]:
                area["said"] = areas_said(words, area["column"])
            if where["names"]:
                named = zip(where["ids"], where["names"], strict=True)
                where["names"] = [area_said(words, *area, where["by"]) for area in named]
        return out

    def reading(self) -> dict:
        """The run that is being read, as runs/ has it, for a page that waits (None when none is), and the how-manieth it is
        of the runs that are asked for."""
        run, at, of = self.board.reading()
        if run is None:
            return {"reading": None}
        from ..core.saved.seeds import is_seeds

        return {"reading": f"{run.parent.name}/{run.name}" if is_seeds(run.parent) else run.name, "at": at, "of": of}

    def columns(self, run: str, table: str) -> dict:
        """What a filter on this table can be on."""
        columns, words = self.board.columns(run, table), self._words()
        for c in columns:
            c["says"] = c["says"] or words.columns.get(f"{table}.{c['name']}", "")
        return {"table": table, "columns": columns}

    def values(self, run: str, table: str, column: str, filters: Mapping[str, str]) -> dict:
        """What a column holds in the rows of the run that these filters keep, and its unit."""
        out, words = self.board.values(run, table, column, filters), self._words()
        for v in out.get("values", ()):
            v["said"] = plain_value(words, v["value"], v["label"], column)
        about = (c for c in self.board.columns(run, table) if c["name"] == column)
        return {**out, "unit": next(about, {"unit": ""})["unit"]}

    def rows(self, run: str, table: str, filters: Mapping[str, str]) -> dict:
        """How many rows of a table these filters keep in the run, and how many it has; `error` where a filter can't be
        read, which is an answer to a person who is still typing it."""
        from ..core.settings import segments

        try:
            asked = segments.parse("filter", dict(filters)).filters if filters else {}
            kept, rows = self.board.rows(run, table, asked)
            notes = self.board.notes(run, {table: asked[table]}) if table in asked else []
        except (SpecError, DataError) as exc:
            return {"error": str(exc).removeprefix("filter: ")}
        return {"kept": kept, "rows": rows, "notes": notes}

    def beside(self, base: str, run: str, anyway: bool = False) -> dict:
        """What no filter reaches, of one run beside the base: roads, transit, trips in the matrices, time and memory, and
        what else the two were told differently. edited: what was edited between the two, apart from the rest: a change that
        is most often the one to see."""
        from ..core.compare_many import region
        from ..core.saved.compare_two_runs import EDITED, OtherPeople
        from .one_run_results import frame

        try:
            found = region(self.board, base, run, anyway)
        except OtherPeople as exc:
            return {"base": base, "run": run, "refused": exc.why}
        tables = {"roads": found.roads, "transit": found.transit, "trips": found.trips, "runs": found.costs}
        said = {name: frame(df) for name, df in tables.items() if df is not None and df.height}
        if (
            "trips" in said
        ):  # a row for each matrix, of each mode and period: the page shows their sum, and them on asking
            assert found.trips is not None
            was, now = (float(found.trips[c].sum()) for c in ("base", "scenario"))  # a matrix may be in one run only
            said["trips"]["total"] = {"base": round(was), "scenario": round(now), "change": round(now - was)}
        return {
            "base": base,
            "run": run,
            "told": [line for line in found.told if not line.startswith(EDITED)],
            "edited": next((line.removeprefix(EDITED) for line in found.told if line.startswith(EDITED)), None),
            "left_out": found.left_out,
            "tables": said,
        }

    # ------------------------------------------------------------------ segments.yaml
    def segment(
        self,
        name: str,
        filters: Mapping[str, str],
        description: str = "",
        replace: bool = False,
        dry: bool = False,
        seen: str | None = None,
        was: str = "",
    ) -> dict:
        """The lines that a segment adds to segments.yaml (and takes out, when it takes the place of one of its name); without `dry`,
        written there too. seen: what an answer said of the file, so that lines go only into the file they were shown for.
        was: the name it had, when it gets another; with no name now, it is taken out."""
        from ..core.editing.step_edits import set_value
        from ..core.settings import segments

        gone = bool(was) and not name
        segment = None if gone else segments.parse(name, {**filters, segments.DESCRIPTION: description})
        decl, made = self._project()
        wrong = segments.problems(segment, decl, made) if segment else []
        if wrong:
            raise EditError(wrong[0])
        path = self.workspace.root / segments.FILE
        with self.workspace.writing():
            held = files.read(path) if path.is_file() else ""
            before, now = files.plain(held), hashlib.sha1(held.encode()).hexdigest()
            taken = segment is not None and segments.has(before, name)
            if was and not segments.has(before, was):
                raise EditError(f"{segments.FILE} of this project has no segment {was!r}")
            if segment is None:
                after = set_value(before, (was,), None)
            elif was and was != name:
                if taken:
                    raise EditError(f"{segments.FILE} has a segment {name!r} already; give this one another name")
                after = segments.put(segments.renamed(before, was, name), segment, replace=True)
            else:
                after = segments.put(before, segment, replace=taken)
            out = {"name": name, "file": segments.FILE, "lines": _changed(before, after), "taken": taken, "seen": now}
            if dry:
                return out
            if seen != now:
                raise EditError(f"{segments.FILE} changed since these lines were shown; look at them again")
            if taken and not replace:
                raise EditError(
                    f"{segments.FILE} has a segment {name!r} already; give this one another name, or replace it"
                )
            if after.strip():
                files.write(path, files.as_was(held, after))
            else:
                insist(path.unlink, path.parent)
        return out

    def save(
        self,
        base: str,
        runs: Sequence[str],
        segment: str | None,
        anyway: Collection[str] = (),
        bases: Mapping[str, str] | None = None,
    ) -> dict:
        """Write the tables of these runs, beside what each stands beside, where `choicegraph compare` writes them."""
        from ..core.compare_many import save

        folders = save(self.board, base, runs, segment, anyway, bases).values()
        root = self.workspace.root.resolve()
        found = [folder.resolve() for folder in folders]  # runs_dir: of local.yaml may be anywhere
        return {"saved": [(f.relative_to(root) if f.is_relative_to(root) else f).as_posix() for f in found]}

    # ------------------------------------------------------------------ words
    def _words(self) -> Words:
        loaded = self.workspace.state().loaded
        return Words() if loaded is None else loaded.words

    def _own_segments(self) -> Collection[str]:
        from ..core.settings import segments

        path = self.workspace.root / segments.FILE
        try:
            return (load_yaml(files.plain(files.read(path))) or {}).keys() if path.is_file() else ()
        except (yaml.YAMLError, AttributeError, FileNotFoundError):  # taken out since
            return ()

    def _project(self) -> tuple[Declarations, dict[str, set[str]]]:
        """What the project declares, and the columns that its steps make, by table."""
        state = self.workspace.state()
        if state.loaded is None:
            raise EditError(state.error or "the project does not read")
        made: dict[str, set[str]] = {}
        for step in state.loaded.graph.touched:
            for table, column in step.writes:
                made.setdefault(table, set()).add(column)
        return state.loaded.declarations, made

    def said(self, view: dict) -> dict:
        """The view with plain words: `said` of a panel (what its model chooses) and of each of its rows, and the unit of what
        its bins are of."""
        words = self._words()
        own = self._own_segments() if view.get("segments") else ()
        for segment in view.get("segments", ()):
            segment["own"] = segment["name"] in own  # of this project's file, and not of one that it extends
        for panel in [*view["heads"], *view["panels"]]:
            panel["said"] = words.steps.get(panel["step"] or "") or words.tables.get(panel["name"], "")
            if panel["says"]:
                panel["said"] = panel["says"][:1].upper() + panel["says"][1:].removesuffix(".") + "."
            _name_rows(words, panel)
            if panel["bins"]:
                panel["bins"] = _bins(words, **panel["bins"])
        for head in view["heads"]:
            head["said"] = words.tables.get(head["name"]) or plain_name(head["name"])  # a few words: it is a title
        return view


def _changed(before: str, after: str) -> list[str]:
    """The lines an edit takes out of a file (`- `) and puts into it (`+ `)."""
    lines = difflib.ndiff(before.splitlines(), after.splitlines())
    return [line for line in lines if line[:2] in ("- ", "+ ") and line[2:].strip()]


def _name_rows(words: Words, panel: dict) -> None:
    """Give each row its plain name: what each of its columns holds, in words. They are joined by a comma, or by a slash in a
    panel where one of them has a comma in it."""
    rows = [*panel["alternatives"], *panel["groups"]]
    named = [_named(words, panel, row["key"], row.pop("parts")) for row in rows]
    slash = any(len(parts) > 1 and any("," in x for x in parts) for parts in named)
    for row, parts in zip(rows, named, strict=True):
        row["said"] = (" / " if slash else ", ").join(parts)


def _named(words: Words, panel: Mapping, key: Sequence[object], parts: Sequence[str]) -> list[str]:
    step = panel["step"] or ""
    out = []
    for k, text in enumerate(parts):
        under = panel["by"][k] if k < len(panel["by"]) else ""
        if panel["kind"] == "bins" and k == len(parts) - 1:
            out.append(text)
        elif (hour := panel["clock"].get(k, {}).get(key[k])) is not None:
            out.append(_hour(hour))
        else:
            out.append(plain_value(words, key[k], text, under, step))
    return out


def _group(words: Words, group: Mapping, column: str, sign: str = "") -> str:
    """The people of a group in words: those with one value of the column, or with one from a number up to another. sign: of the
    money that the numbers are."""
    if group.get("empty"):
        return "None"
    if n := group.get("others"):
        return f"{n} others"
    if "low" not in group:
        said = plain_value(words, group["value"], group["label"], column)
        return said[:1].upper() + said[1:]
    low, high = group["low"], group["high"]
    if low is None:
        return f"Under {sign}{_number(high)}"
    if high is None:
        return f"{sign}{_number(low)} and over"
    last = high - 1 if group["whole"] and not sign else high  # nobody says $20,000 to $39,999
    return f"{sign}{_number(low)} to {sign}{_number(last)}" if last > low else f"{sign}{_number(low)}"


def _place(words: Words, table: str, column: str) -> str:
    """What says where a row is, in words: Home, Workplace, Tour destination, Trip origin."""
    from ..core.compare_results.row_kinds import place_name

    link = column.rpartition(".")[2]
    said = words.names.get(link) or plain_name(place_name(link))
    if table in (HOUSEHOLDS, PERSONS):
        return said
    return f"{plain_name(table).removesuffix('s')} {said[:1].lower()}{said[1:]}"


def areas_said(words: Words, column: str) -> str:
    """What a column that puts zones together is called: County."""
    said = words.names.get(column) or plain_name(column.removesuffix("_id"))
    return said.capitalize() if said.isupper() and len(said) > ACRONYM else said


def area_said(words: Words, value: object, label: str, column: str) -> str:
    """The name of an area: what the project says of its code, else what words.yaml says of it, else as the zones have it."""
    if label != str(value):
        return label
    return str(words.codes.get(column, {}).get(label) or label)


def _number(x: float) -> str:
    return f"{x:,.0f}" if x == round(x) else f"{x:,.4g}"


def _hour(hour: float) -> str:
    """7 am, 7:30 am, noon."""
    at, minutes = divmod(round(hour * 60) % (24 * 60), 60)
    if not minutes and at in (0, 12):
        return "noon" if at else "midnight"
    return f"{at % 12 or 12}{f':{minutes:02d}' if minutes else ''} {'am' if at < 12 else 'pm'}"


def _bins(words: Words, of: str, unit: str) -> dict:
    """What bins are of, by its short name, and its unit: the one that the project declares, or the one that words.yaml's text
    for it starts with ("Miles to the zone"). "" where neither says one, which is not guessed."""
    said = words.data.get(of) or words.columns.get(of) or ""
    first = said.partition(" ")[0].lower()
    return {"of": of.rpartition(".")[2], "unit": unit or (first if first in UNITS else "")}


def plain_value(words: Words, value: object, label: str, *under: str) -> str:
    """A value in words: what the project says of its code, else what words.yaml says, under the column or the step it is of,
    else its name tidied."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    text = str(value)
    if value is None or label != text:
        return _counted(words, label or "none")
    known = (words.codes.get(name.rpartition(".")[2], {}).get(text) for name in under)
    said = next((k for k in known if k), None) or words.names.get(text)
    if said:
        return str(said)
    return plain_name(text) if isinstance(value, str) and _NAME.fullmatch(text) and not _is_number(text) else text


def _counted(words: Words, label: str) -> str:
    """A label; one that counts things by their names, as "shopping 1, othdiscr 2" does, in words: "1 shopping, 2 leisure"."""
    counts = [part.rpartition(" ") for part in label.split(", ")]
    if all(name in words.names and n.isdigit() for name, _, n in counts):
        return ", ".join(f"{n} {words.names[name].lower()}" for name, _, n in counts)
    return label


def _is_number(text: str) -> bool:
    try:
        return math.isfinite(float(text))
    except ValueError:
        return False


# --------------------------------------------------------------------------- the routes
def ask(dashboard: Dashboard, route: str, query: Mapping[str, str]) -> dict | None:
    """The answer to GET /api/dashboard[/route]; None for no such route."""
    if route == "":
        return dashboard.view(
            query.get("base", ""),
            _names(query.get("runs", "")),
            _filters(query.get("filters", "")),
            _names(query.get("anyway", "")),
            query.get("page", ""),
            _count(query.get("asked") or "0"),
            _bases(query.get("bases", "")),
            _bands(query.get("bands", "")),
        )
    if route == "spread":
        return dashboard.spread(
            query.get("base", ""),
            _names(query.get("runs", "")),
            _filters(query.get("filters", "")),
            _names(query.get("anyway", "")),
            query.get("panel", ""),
            _key(query.get("key", "")),
            query.get("nest") == "1",
            _bases(query.get("bases", "")),
            _bands(query.get("bands", "")),
        )
    run, table = query.get("run", ""), query.get("table", "")
    if route == "could":
        from ..core.result_tables.choice_sets import LEASTS  # it loads polars, which the app starts without

        of, _, column = query.get("by", "").partition(".")
        return dashboard.could(
            run,
            query.get("panel", ""),
            _filters(query.get("filters", "")),
            (of, column) if column else None,
            next((n for n in LEASTS if str(n) == query.get("likely")), 0),
            query.get("page", ""),
            _count(query.get("asked") or "0"),
        )
    if route == "map":
        return dashboard.where(
            query.get("base", ""),
            _names(query.get("runs", "")),
            _filters(query.get("filters", "")),
            _names(query.get("anyway", "")),
            query,
            query.get("page", ""),
            _count(query.get("asked") or "0"),
            _bases(query.get("bases", "")),
        )
    if route == "shadow":
        return dashboard.shadow(_names(query.get("runs", "")), query.get("panel", ""))
    if route == "parts":
        return dashboard.parts(query.get("base", ""), run, _filters(query.get("filters", "")))
    if route == "gains":
        return dashboard.gains(
            query.get("base", ""),
            _names(query.get("runs", "")),
            _filters(query.get("filters", "")),
            _names(query.get("anyway", "")),
            query,
            query.get("page", ""),
            _count(query.get("asked") or "0"),
            _bases(query.get("bases", "")),
        )
    if route == "runs":
        return {"runs": dashboard.runs()}
    if route == "reading":
        return dashboard.reading()
    if route == "columns":
        return dashboard.columns(run, table)
    if route == "values":
        return dashboard.values(run, table, query.get("column", ""), _filters(query.get("filters", "")))
    if route == "rows":
        return dashboard.rows(run, table, _filters(query.get("filters", "")))
    if route == "beside":
        return dashboard.beside(query.get("base", ""), run, query.get("anyway") == "1")
    return None


def do(dashboard: Dashboard, route: str, body: Mapping[str, object]) -> dict | None:
    """What POST /api/dashboard/<route> does; None for no such route."""
    if route == "segment":
        seen = body.get("seen")
        return dashboard.segment(
            str(body.get("name") or ""),
            _filters(body.get("filters") or {}),
            str(body.get("description") or ""),
            replace=bool(body.get("replace")),
            dry=bool(body.get("dry")),
            seen=None if seen is None else str(seen),
            was=str(body.get("was") or ""),
        )
    if route == "save":
        runs, anyway = body.get("runs") or [], body.get("anyway") or []
        if not isinstance(runs, list) or not isinstance(anyway, list):
            raise SpecError("runs and anyway are lists of names")
        base, segment = str(body.get("base") or ""), str(body["segment"]) if body.get("segment") else None
        return dashboard.save(
            base, [str(r) for r in runs], segment, [str(a) for a in anyway], _bases(body.get("bases"))
        )
    return None


def _names(text: str) -> list[str]:
    return [name for name in text.split(",") if name]


def _key(text: str) -> list[object]:
    """What names a row of a panel, from JSON."""
    try:
        read = json.loads(text)
    except ValueError:
        read = None
    if not isinstance(read, list) or any(isinstance(v, list | dict) for v in read):
        raise SpecError(f"key is a list of what names a row, not {text[:80]!r}")
    return read


def _count(text: str) -> int:
    if not re.fullmatch(r"[0-9]{1,15}", text):
        raise SpecError(f"asked is the number of a page's question, a whole number, and not {text[:40]!r}")
    return int(text)


def _filters(given: object) -> dict[str, str]:
    """table -> expression, from JSON; a table whose expression is empty has no filter."""
    return {
        table: text for table, text in _texts(given, "filters are an expression for each table").items() if text.strip()
    }


def _bases(given: object) -> dict[str, str]:
    """run -> the run that it stands beside, from JSON, for those that stand beside another than the base."""
    return _texts(given, "bases are the name of a run for each run")


def _bands(given: str) -> dict[str, object]:
    """A model -> the first distance, the last one and the step of its bands, from JSON."""
    try:
        read = json.loads(given) if given else {}
    except ValueError:
        read = None
    if not isinstance(read, dict):
        raise SpecError(f"bands are three numbers for each model, not {given[:80]!r}")
    return read


def _texts(given: object, what: str) -> dict[str, str]:
    try:
        read = json.loads(given) if isinstance(given, str) and given else given or {}
    except ValueError:
        read = None
    if not isinstance(read, dict) or not all(isinstance(v, str) for v in read.values()):
        raise SpecError(f"{what}, not {given!r}")
    return {str(name): text for name, text in read.items()}
