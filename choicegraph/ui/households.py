"""What the Explain screen asks: one household of a saved run, its people's day, and every choice behind it.

What a household is, where its people are at each minute, how unusual each choice is and what it was made from is
core.explain's; household_day.py and explain_choice.py put it in plain words. This module keeps the last few runs open, so that the next
household is there in a tenth of a second. Two pages may ask at once: each run is read by one of them at a time.

    list_of     the households of a run, a page of them
    any_of      the number of one of them, at random
    household   one household: its people, trips, stays, cars and choices
    choice      one of these choices: all that it was chosen from, and why this and not another
    curve       how the probabilities of that choice would be if one thing about the chooser were another
    roads_of    the ways that the drivers between the zones of its car trips took, in a run that assigned them
    map_of      where the zones are, and their names
"""

from __future__ import annotations

import random
import re
import threading
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from ..core.packages.declarations import HOUSEHOLDS
from ..errors import ChoicegraphError, SpecError
from . import whole_model
from .compare_results import Dashboard, areas_said
from .explain_choice import ChoiceInWords
from .household_day import DayInWords, asks, id_of, took_in_words
from .plain_names import Words
from .project_view import shorter
from .whole_model import WholeModel, column_of

if TYPE_CHECKING:
    from ..core.explain.car_routes import RoadsOfRun
    from ..core.explain.choices import Choice
    from ..core.explain.day import Day
    from ..core.explain.find_households import Finder
    from ..core.explain.how_unusual import Rarity
    from ..core.explain.option_names import Options
    from ..core.explain.run_to_read import OpenRun
    from ..core.explain.why_group_differs import Everyone
    from ..core.explain.zone_names import Places
    from ..core.project import Project
    from ..core.settings.zone_map import ZoneMap

OPEN = 4  # runs that stay open for the next question
KEPT = 4  # households of each that stay read
PAGE = 20  # households on a page
WAYS = 4  # of a trip, at most; what took others is told as one


class Households:
    def __init__(self, dashboard: Dashboard) -> None:
        self.dashboard, self.workspace = dashboard, dashboard.workspace
        self._lock = threading.Lock()  # held while the list of open runs changes
        self._open: OrderedDict[str, OneRun] = OrderedDict()

    # ------------------------------------------------------------------ questions
    def list_of(self, run: str, sort: str, page: int, find: str = "") -> dict:
        """A page (from 0) of the run's households. run: "" for the newest of the runs that can be looked at. find: the number of
        a household, or a part of the name of the place it lives in. Of a run that can't be read `refused` says why, beside the
        other runs that there are."""
        from ..core.explain.find_households import RARE, SORTS

        runs = self.runs()
        if not runs:
            return {"run": None, "runs": [], "rows": [], "of": 0, "page": 0, "pages": 0, "sort": sort, "find": find}
        run, sort, page = run or runs[0]["name"], sort or RARE, min(max(page, 0), 10**9)
        if sort not in SORTS:
            raise SpecError(f"sort is one of {', '.join(SORTS)}, not {sort!r}")
        folder = self.dashboard.board.folder(run)
        try:
            opened = self._opened(run, folder)
        except ChoicegraphError as exc:
            none = {"rows": [], "of": 0, "page": 0, "pages": 0, "sort": sort, "find": find}
            return {"run": run, "runs": runs, "refused": str(exc), **none}
        with opened as r:
            among = r.found(find) if find.strip() else None
            rows, of = r.finder.page(sort, page, PAGE, among)
            homes = r.homes([row.id for row in rows])
            said = [{**self._row(r, row), "home": homes.get(row.id, "")} for row in rows]
        about = {"of": of, "page": page, "pages": -(-of // PAGE), "sort": sort, "find": find}
        return {"run": run, "runs": runs, "rows": said, **about}

    def any_of(self, run: str, but: int | None = None) -> dict:
        """The number of a household of the run, each as likely as any other. but: not this one, which is on the screen, unless there
        is no other. The run is not held, as its first list may hold it for seconds."""
        r = self.opened(run).run
        ids = r.columns.stored(HOUSEHOLDS, r.decl.entities[HOUSEHOLDS].key)
        if ids is None or ids.is_empty():
            raise SpecError(f"{run} has no households")
        found = but
        while found == but:
            found = int(ids[random.randrange(len(ids))])
            if len(ids) == 1:
                break
        return {"run": run, "id": found}

    def household(self, run: str, key: int) -> dict:
        with self.opened(run) as r:
            part, day, chosen = r.household(key)
            return {"run": run, "of": r.households, **DayInWords(r, part, day, self.words()).household(chosen)}

    def choice(self, run: str, key: int, choice: str) -> dict:
        """choice: one of the household's choices, by the id that `household` gives it."""
        with self.opened(run) as r:
            part, day, its = r.choice(key, choice)
            return {"run": run, "household": key, **ChoiceInWords(r, part, day, self.words()).choice(its)}

    def curve(self, run: str, key: int, choice: str, by: str) -> dict:
        """by: TABLE.COLUMN; "" for the one that says most."""
        with self.opened(run) as r:
            part, _, its = r.choice(key, choice)
            return WholeModel(self, r, run, its.model).curve_of_one(part, its, column_of(by))

    def roads_of(self, run: str, key: int) -> dict:
        """trips: how the drivers between the two zones of each trip that the run put on the roads were split. `ways`: the most used
        first, each with its points on the map that `map_of` answers and its share of the drivers; `rest`: the share of all the others."""
        from ..core.explain import car_routes, network_nodes

        if not car_routes.can(self.opened(run).run):
            raise SpecError(f"{run} put no trips on roads that can be drawn")
        where = network_nodes.onto(*self.ground(run))
        with self.opened(run) as r:
            found = {trip: r.roads.split(ride, where) for trip, ride in r.roads.rides(r.household(key)[0]).items()}
        trips = {
            str(trip): {
                "ways": [
                    {"points": [[round(x), round(y)] for x, y in line], "share": round(share, 4)}
                    for line, share in of[:WAYS]
                ],
                "rest": round(sum(share for _, share in of[WAYS:]), 4),
            }
            for trip, of in found.items()
            if of
        }
        return {"run": run, "id": key, "trips": trips}

    def map_of(self, run: str) -> dict:
        """The zones as the map draws them: each at its point, `x` to the east and `y` to the north of the middle, and with its
        shape when the project says under `map:` where the shapes are, as it is now or as the run had it. `globe` says where on
        the earth 0, 0 is and how many units a degree has, for the streets under the map; without it `unplaced` says why. `larger`:
        the shapes are of these larger zones (core.explain.zone_names.Larger). roads: whether `roads_of` has something to draw on it."""
        from ..core.explain import car_routes
        from ..core.explain.zone_names import Globe

        p, given = self.ground(run)
        points = None if p.x is None or p.y is None else {"x": _whole(p.x), "y": _whole(p.y)}
        return {
            "ids": p.ids,
            "names": p.names,
            "points": points,
            "unit": p.unit,
            "shapes": p.shapes,
            "larger": None
            if p.larger is None
            else {"said": areas_said(self.words(), p.larger.column), "ids": p.larger.ids, "of": p.larger.of},
            "credit": p.credit,
            "why": shorter(p.why, self.workspace.root),
            "globe": asdict(p.globe) if isinstance(p.globe, Globe) else None,
            "unplaced": "" if isinstance(p.globe, Globe) else p.globe,
            "roads": given is not None and given.nodes is not None and car_routes.can(self.opened(run).run),
        }

    def ground(self, run: str) -> tuple[Places, ZoneMap | None]:
        """The zones of the run on their map, and the block of project.yaml that says where the files of a map are, as it is now or
        as the run had it."""
        from ..core.explain import zone_shapes

        now = self.workspace.state().loaded
        # not held: all this stays as it was read, and the first list of a run holds it for seconds
        r = self.opened(run)
        given = (now.decl.zone_map if now is not None else None) or r.run.project.decl.zone_map
        zones = r.run.tables.zones
        if zones is None:
            return r.places, given
        within = r.run.columns.stored(zones, given.of) if given is not None and given.of else None
        larger = None if within is None or not within.dtype.is_integer() else within.to_list()
        places = zone_shapes.onto(r.places, given, r.run.decl.entities[zones].key, larger)
        return places, given

    # ------------------------------------------------------------------ the runs
    def runs(self) -> list[dict]:
        """The runs that can be looked at, the newest first: not the fractional ones, unless there are no others."""
        from ..core.saved import runs

        board = self.dashboard.board
        found = [
            {"name": run["name"], "scenario": run["scenario"], "about": run["about"], "ended": run["ended"]}
            for run in board.singles()
        ]
        states = [runs.read(board.folder(run["name"])).get("state") or {} for run in found]
        return [run for run, state in zip(found, states) if state.get("mode", "micro") == "micro"] or found

    @property
    def newest(self) -> str:
        """The run that a question is about when it names none."""
        return next((run["name"] for run in self.runs()), "")

    def opened(self, name: str) -> OneRun:
        return self._opened(name, self.dashboard.board.folder(name))

    def _opened(self, name: str, folder: Path) -> OneRun:
        with self._lock:
            run = self._open.pop(name, None)
            if run is None or run.run.changed or run.run.folder != folder:
                try:
                    run = OneRun(folder, self.workspace.root)
                except ChoicegraphError as exc:
                    raise type(exc)(shorter(str(exc), self.workspace.root)) from exc
            self._open[name] = run
            while len(self._open) > OPEN:
                self._open.popitem(last=False)
        return run

    def _row(self, r: OneRun, row: Any) -> dict:
        out = {"id": row.id, "people": row.people, "trips": row.trips, "cars": row.cars, "rare": None}
        if row.rare is not None:
            c, words = row.rare, self.words()
            step = r.options.step(c.model)
            took = took_in_words(words, r.places, r.options.of(c.model, c.option), step.label if step else c.model)
            below = r.rarity.below(c.model, c.chance)
            title = asks(words, step.label if step else c.model, c.model)
            out["rare"] = {"model": c.model, "title": title, "took": took, "chance": c.chance, "below": below}
        return out

    def words(self) -> Words:
        return self.dashboard._words()


class OneRun:
    """One open run, held by one question at a time."""

    def __init__(self, folder: Path, root: Path) -> None:
        from ..core.explain import zone_names
        from ..core.explain.find_households import Finder
        from ..core.explain.how_unusual import Rarity
        from ..core.explain.option_names import Options
        from ..core.explain.run_to_read import OpenRun
        from ..core.explain.why_group_differs import Everyone

        self.run: OpenRun = OpenRun(folder)
        self.root = root  # of the project, whose paths are told from there
        self.options: Options = Options(self.run)
        self.rarity: Rarity = Rarity(self.run.project.log, self.run.project.run_id)
        self.finder: Finder = Finder(self.run, self.rarity)
        self.places: Places = zone_names.of(self.run)
        self.everyone: Everyone = Everyone(self.run, self.options)
        self._days: OrderedDict[int, tuple[Project, Day, list[Choice]]] = OrderedDict()
        self._lock = threading.RLock()

    def __enter__(self) -> OneRun:
        self._lock.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self._lock.release()

    def household(self, key: int) -> tuple[Project, Day, list[Choice]]:
        """The rows of a household, its day, and its choices. The last few are kept, as the page asks for one choice after another
        of the same household."""
        from ..core.explain import choices, day

        found, skims = self._days.pop(key, None), self.run.skims
        if found is not None and found[1].notes and skims is not None and skims.refused and not skims.why_not():
            found = None  # the skims are back
        if found is None:
            part = self.run.household(key)
            its = day.read(self.run, part)
            found = part, its, choices.of_household(self.run, part, its, self.options, self.rarity)
        self._days[key] = found
        while len(self._days) > KEPT:
            self._days.popitem(last=False)
        return found

    def choice(self, key: int, choice: str) -> tuple[Project, Day, Choice]:
        """One of the choices of a household, by its id."""
        part, day, chosen = self.household(key)
        its = next((c for c in chosen if id_of(c) == choice), None)
        if its is None:
            raise SpecError(f"household {key} of {self.run.folder.name} made no choice {choice!r}")
        return part, day, its

    @cached_property
    def roads(self) -> RoadsOfRun:
        from ..core.explain.car_routes import RoadsOfRun

        return RoadsOfRun(self.run)

    @property
    def households(self) -> int:
        return self.run.columns.height("households")

    def homes(self, keys: Sequence[int]) -> dict[int, str]:
        """The name of the zone that each household lives in."""
        return {key: self.places.name(zone) for key, zone in self.run.homes(keys).iter_rows()}

    def found(self, text: str) -> list[int]:
        """The households that this finds: the one of this number, else those that live in a place of this name."""
        if re.fullmatch(r"[0-9]{1,18}", text.strip()):
            return [int(text)]
        return self.run.homes().filter(pl.col("zone").is_in(self.places.called(text)))["household"].to_list()


def _whole(values: Sequence[float | None]) -> list[int | None]:
    return [None if v is None else round(v) for v in values]


# --------------------------------------------------------------------------- the routes
def ask(households: Households, route: str, query: Mapping[str, str]) -> dict | None:
    """The answer to GET /api/households, /api/random, /api/household (and its roads), /api/choice and /api/map; None for no such route."""
    run = query.get("run", "")
    if route == "households":
        page = _number(query.get("page") or "0", "page")
        return households.list_of(run, query.get("sort", ""), page, query.get("find", ""))
    run = run or households.newest
    if route == "random":
        return households.any_of(run, _number(query["but"], "but") if query.get("but") else None)
    if route == "household":
        return households.household(run, _number(query.get("id", ""), "id"))
    if route == "household/roads":
        return households.roads_of(run, _number(query.get("id", ""), "id"))
    if route == "choice":
        return households.choice(run, _number(query.get("id", ""), "id"), query.get("choice", ""))
    if route == "choice/curve":
        return households.curve(run, _number(query.get("id", ""), "id"), query.get("choice", ""), query.get("by", ""))
    if route == "map":
        return households.map_of(run)
    return whole_model.ask(households, route, run, query)


def _number(text: str, name: str) -> int:
    if not re.fullmatch(r"-?[0-9]{1,18}", text.strip()):
        raise SpecError(f"{name} is a whole number, not {text[:40]!r}")
    return int(text)
