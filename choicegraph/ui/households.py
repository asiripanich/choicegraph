"""What the Households screen asks: one household of a saved run, its people's day, and every choice behind it.

What a household is, where its people are at each minute and how unusual each choice is, is core.diary's. This module
puts it in plain words (words.py) and keeps the last few runs open, so that the next household is there in a tenth of a
second. Two pages may ask at once: each run is read by one of them at a time.

    list_of     the households of a run, a page of them
    household   one household: its people, trips, stays, cars and choices
    map_of      where the zones are, and their names
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from ..errors import SpecError
from .dashboard import Dashboard, plain_value
from .words import Words, plain_name

if TYPE_CHECKING:
    from ..core.diary.choices import Behind, Choice
    from ..core.diary.day import Day, Trip
    from ..core.diary.finding import Finder
    from ..core.diary.opened import OpenRun
    from ..core.diary.options import Option, Options
    from ..core.diary.places import Places
    from ..core.diary.rarity import Rarity
    from ..core.project import Project

OPEN = 4  # runs that stay open for the next question
PAGE = 20  # households on a page
# how a mode is drawn, by the first of these that its plain words match
LOOKS = (
    (
        "transit",
        r"\b(transit|bus|trains?|rail|trams?|ferry|metro|subway|commuter|express|premium|station|park and ride)\b",
    ),
    ("taxi", r"\b(taxi|ride-?hail|cab)\b"),
    ("bike", r"\b(bikes?|bicycle|cycle|cycling|e-?bike|e-?scooters?)\b"),
    ("walk", r"\b(walk|walking|walks|foot)\b"),
    ("car", r"\b(car|cars|drives?|driving|share|shared|auto|sov|hov\d?)\b"),
)
ADULT = 18


class Households:
    def __init__(self, dashboard: Dashboard) -> None:
        self.dashboard, self.workspace = dashboard, dashboard.workspace
        self._lock = threading.Lock()  # held while the list of open runs changes
        self._open: OrderedDict[str, _Run] = OrderedDict()

    # ------------------------------------------------------------------ questions
    def list_of(self, run: str, sort: str, page: int, find: str = "") -> dict:
        """A page (from 0) of the run's households. run: "" for the newest of the runs that can be looked at. find: the number of
        a household, or a part of the name of the place it lives in."""
        from ..core.diary.finding import RARE, SORTS

        runs = self._runs()
        if not runs:
            return {"run": None, "runs": [], "rows": [], "of": 0, "page": 0, "pages": 0, "sort": sort, "find": find}
        run, sort = run or runs[0]["name"], sort or RARE
        if sort not in SORTS:
            raise SpecError(f"sort is one of {', '.join(SORTS)}, not {sort!r}")
        with self._run(run) as r:
            among = r.found(find) if find.strip() else None
            rows, of = r.finder.page(sort, max(page, 0), PAGE, among)
            homes = r.homes([row.id for row in rows])
            said = [{**self._row(r, row), "home": homes.get(row.id, "")} for row in rows]
        about = {"of": of, "page": page, "pages": -(-of // PAGE), "sort": sort, "find": find}
        return {"run": run, "runs": runs, "rows": said, **about}

    def household(self, run: str, key: int) -> dict:
        with self._run(run) as r:
            from ..core.diary import choices, day

            part = r.run.household(key)
            its = day.read(r.run, part)
            chosen = choices.of_household(r.run, part, its, r.options, r.rarity)
            return {"run": run, "of": r.households, **_Said(r, part, its, self._words()).household(chosen)}

    def map_of(self, run: str) -> dict:
        """The zones as the map draws them: each at its point, `x` to the east and `y` to the north of the middle."""
        with self._run(run) as r:
            p = r.places
            points = None if p.x is None or p.y is None else {"x": _whole(p.x), "y": _whole(p.y)}
            return {
                "ids": p.ids,
                "names": p.names,
                "points": points,
                "unit": p.unit,
                "shapes": None,
                "credit": "",
                "why": p.why,
            }

    # ------------------------------------------------------------------ the runs
    def _runs(self) -> list[dict]:
        """The runs that can be looked at, the newest first."""
        return [
            {"name": run["name"], "scenario": run["scenario"], "about": run["about"], "ended": run["ended"]}
            for run in self.dashboard.board.singles()
        ]

    def _run(self, name: str) -> _Run:
        folder = self.dashboard.board.folder(name)
        with self._lock:
            run = self._open.pop(name, None)
            if run is None or run.run.changed or run.run.folder != folder:
                run = _Run(folder)
            self._open[name] = run
            while len(self._open) > OPEN:
                self._open.popitem(last=False)
        return run

    def _row(self, r: _Run, row: Any) -> dict:
        out = {"id": row.id, "people": row.people, "trips": row.trips, "cars": row.cars, "rare": None}
        if row.rare is not None:
            c, words = row.rare, self._words()
            step = r.options.step(c.model)
            took = _took(words, r.places, r.options.of(c.model, c.option), step.label if step else c.model)
            below = r.rarity.below(c.model, c.chance)
            title = _asks(words, step.label if step else c.model)
            out["rare"] = {"model": c.model, "title": title, "took": took, "chance": c.chance, "below": below}
        return out

    def _words(self) -> Words:
        return self.dashboard._words()


class _Run:
    """One open run, held by one question at a time."""

    def __init__(self, folder: Path) -> None:
        from ..core.diary import places
        from ..core.diary.finding import Finder
        from ..core.diary.opened import OpenRun
        from ..core.diary.options import Options
        from ..core.diary.rarity import Rarity

        self.run: OpenRun = OpenRun(folder)
        self.options: Options = Options(self.run)
        self.rarity: Rarity = Rarity(self.run.project.log, self.run.project.run_id)
        self.finder: Finder = Finder(self.run)
        self.places: Places = places.of(self.run)
        self._lock = threading.RLock()

    def __enter__(self) -> _Run:
        self._lock.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self._lock.release()

    @property
    def households(self) -> int:
        return self.run.columns.height("households")

    def homes(self, keys: Sequence[int]) -> dict[int, str]:
        """The name of the zone that each household lives in."""
        return {key: self.places.name(zone) for key, zone in self.run.homes(keys).iter_rows()}

    def found(self, text: str) -> list[int]:
        """The households that this finds: the one of this number, else those that live in a place of this name."""
        homes = self.run.homes()
        if re.fullmatch(r"[0-9]{1,18}", text.strip()):
            return [int(text)]
        return homes.filter(pl.col("zone").is_in(self.places.called(text)))["household"].to_list()


class _Said:
    """A household in plain words, as the page wants it. People go by their number in the household, 1 to n; the choices of the
    household as one have no number."""

    def __init__(self, r: _Run, part: Project, day: Day, words: Words) -> None:
        self.r, self.part, self.day, self.words = r, part, day, words
        self.number = {person: n for n, person in enumerate(day.people, 1)}
        self.zones: set[int] = set()

    def household(self, chosen: Sequence[Choice]) -> dict:
        from ..core.diary.choices import behind

        day, people = self.day, self._people()
        why = behind(day, chosen)
        self._zone(day.zone)
        out = {
            "id": day.key,
            "title": self._title(people),
            "home": day.zone,
            "facts": self._facts("households", day.key),
            "people": people,
            "tours": [self._tour(tour) for tour in day.tours],
            "trips": [{**self._trip(trip), "why": _ids(why[trip.id])} for trip in day.trips.values()],
            "cars": None if day.out is None else {"owned": day.owned, "out": day.out},
            "choices": [self._choice(choice) for choice in chosen],
            "notes": list(dict.fromkeys(day.notes)),
            "timed": bool(day.stays),
        }
        return {**out, "places": {str(zone): self.r.places.name(zone) for zone in sorted(self.zones)}}

    # ------------------------------------------------------------------ the people
    def _people(self) -> list[dict]:
        table = self.r.run.tables.people
        if table is None:
            return []
        rows, key = self.r.run.rows(self.part, table, ()), self.r.run.decl.entities[table].key
        each = {row[key]: row for row in rows.iter_rows(named=True)}
        out = []
        for person in self.day.people:
            row, n = each[person], self.number[person]
            stays = [self._stay(stay) for stay in self.day.stays.get(person, ())]
            out.append(
                {
                    "id": person,
                    "n": n,
                    "name": self._name(table, row, n),
                    "about": self._about(table, row),
                    "adult": _adult(row),
                    "facts": self._facts(table, person),
                    "trips": self.day.order.get(person, []),
                    "stays": stays,
                }
            )
        return out

    def _name(self, table: str, row: Mapping[str, Any], n: int) -> str:
        """Man, 47; Girl, 9; Person 2 where the run does not say."""
        sex = str(self._text(table, "sex", row.get("sex")) or "").strip().lower()
        adult, age = _adult(row), row.get("age")
        kinds = {"male": ("Boy", "Man"), "man": ("Boy", "Man"), "female": ("Girl", "Woman"), "woman": ("Girl", "Woman")}
        who = kinds[sex][adult is not False] if sex in kinds else f"Person {n}"
        return who if age is None else f"{who}, {age:g}"

    def _about(self, table: str, row: Mapping[str, Any]) -> str:
        """What the project says a person is: the first of these columns whose codes it has words for."""
        for name in ("ptype", "person_type", "pemploy", "employment"):
            if (value := row.get(name)) is not None and (said := self._text(table, name, value)):
                return _sentence(said)
        return ""

    def _title(self, people: Sequence[Mapping]) -> str:
        """2 adults and 1 child in New Farm."""
        adults = sum(p["adult"] is not False for p in people)
        children = len(people) - adults
        if any(p["adult"] is None for p in people):
            who = _count(len(people), "person", "people")
        else:
            parts = [_count(adults, "adult", "adults")] if adults else []
            who = " and ".join([*parts, *([_count(children, "child", "children")] if children else [])])
        home = self.r.places.name(self.day.zone)
        return f"{who} in {home}" if home else who

    def _facts(self, table: str, key: int) -> list[dict]:
        """What the run knows of a row: each column that entities.yaml declares and that has a value."""
        entity = self.r.run.decl.entities[table]
        rows = self.r.run.rows(self.part, table, ())
        row = next(r for r in rows.iter_rows(named=True) if r[entity.key] == key)
        out = []
        for name, about in entity.attrs.items():
            if (value := row.get(name)) is None or value == "":
                continue
            said = self._text(table, name, value) or plain_value(self.words, value, str(value), name)
            out.append(
                {
                    "name": name,
                    "says": plain_name(name),
                    "value": said if not isinstance(value, float) else f"{value:,.4g}",
                    "unit": about.unit,
                    "description": about.description,
                }
            )
        return out

    def _text(self, table: str, column: str, value: object) -> str:
        """What the project says a value means."""
        about = self.r.run.decl.entities[table].attrs.get(column)
        return "" if about is None or value is None else str(about.codes.get(value) or "")

    # ------------------------------------------------------------------ the day
    def _tour(self, tour: Any) -> dict:
        t = self.r.run.tables.tours or ""
        return {
            "id": tour.id,
            "who": self._who(tour.who),
            "kind": tour.kind,
            "says": self._purpose(t, "tour_type", tour.kind),
            "category": tour.category,
            "zone": self._zone(tour.zone),
            "parent": tour.parent,
            "mode": self._mode(tour.mode, "tour_mode"),
        }

    def _trip(self, trip: Trip) -> dict:
        at = trip.at
        return {
            "id": trip.id,
            "tour": trip.tour,
            "who": self._who(trip.who),
            "from": self._zone(trip.origin),
            "to": self._zone(trip.destination),
            "leave": None if at is None else at.leave,
            "arrive": None if at is None else at.arrive,
            "late": at is not None and at.late,
            "minutes": None if trip.minutes is None else round(trip.minutes, 1),
            "mode": self._mode(trip.mode, "trip_mode"),
            "for": self._purpose(self.r.run.tables.trips or "", "purpose", trip.purpose),
            "out": trip.outbound,
        }

    def _stay(self, stay: Any) -> dict:
        says = self._purpose(self.r.run.tables.trips or "", "purpose", stay.purpose)
        about = {"zone": self._zone(stay.zone), "for": stay.purpose, "says": says, "by": stay.by}
        return {"from": stay.start, "to": stay.end, **about}

    def _purpose(self, table: str, column: str, value: str | None) -> str:
        if value is None:
            return ""
        return _sentence(self._text(table, column, value)) or plain_value(self.words, value, value, column)

    def _mode(self, value: str | None, column: str) -> dict | None:
        if value is None:
            return None
        says = plain_value(self.words, value, value, column)
        return {"is": value, "says": says, "look": look_of(says)}

    def _zone(self, zone: int | None) -> int | None:
        if zone is not None:
            self.zones.add(zone)
        return zone

    def _who(self, people: Sequence[int]) -> list[int]:
        return sorted(self.number[person] for person in people if person in self.number)

    # ------------------------------------------------------------------ the choices
    def _choice(self, c: Choice) -> dict:
        step, took = self.r.options.step(c.model), c.took
        label = c.model if step is None else step.label
        self._zone(took.zone)
        said = _took(self.words, self.r.places, took, label)
        return {
            "id": _id(c),
            "kind": c.kind,
            "model": c.model,
            "key": c.key,
            "stage": "" if step is None else plain_name(step.stage),
            "who": self._who(c.who),
            "tour": c.tour,
            "trip": c.trip,
            "title": _asks(self.words, label),
            "sentence": self.words.steps.get(label, ""),
            "took": said,
            "zone": took.zone,
            "hours": took.hours,
            "look": look_of(said) if took.column in ("trip_mode", "tour_mode") else None,
            "chance": c.chance,
            "below": round(c.below, 5),
        }


# --------------------------------------------------------------------------- words
def look_of(says: str) -> str:
    """How a mode is drawn: "" for one whose words say none of these."""
    said = says.lower()
    return next((look for look, words in LOOKS if re.search(words, said)), "")


def _id(c: Choice) -> str:
    return f"{c.model}:{c.key}"


def _ids(why: Behind) -> dict:
    """The choices behind a trip, by their ids."""
    return {
        name: None if c is None else _id(c) for name, c in (("where", why.where), ("when", why.when), ("how", why.how))
    }


def _asks(words: Words, step: str) -> str:
    return words.asks.get(step) or plain_name(step)


def _took(words: Words, places: Places, option: Option, step: str) -> str:
    """An option in words: the name of a zone, two hours, or what the project or words.yaml says of a value."""
    if option.zone is not None:
        return places.name(option.zone)
    if option.hours is not None:
        return " to ".join(clock(hour) for hour in option.hours)
    return _sentence(option.text and plain_value(words, option.value, option.text, option.column, step)) or plain_value(
        words, option.value, option.value, option.column, step
    )


def clock(hour: float) -> str:
    """7:30 for 7.5, as the timeline has it."""
    minutes = round(hour * 60)
    return f"{minutes // 60}:{minutes % 60:02d}"


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def _count(n: int, one: str, more: str) -> str:
    return f"{n} {one if n == 1 else more}"


def _adult(row: Mapping[str, Any]) -> bool | None:
    age = row.get("age")
    return None if not isinstance(age, int | float) else age >= ADULT


def _whole(values: Sequence[float]) -> list[int | None]:
    return [None if v is None else round(v) for v in values]


# --------------------------------------------------------------------------- the routes
def ask(households: Households, route: str, query: Mapping[str, str]) -> dict | None:
    """The answer to GET /api/households, /api/household and /api/map; None for no such route."""
    run = query.get("run", "")
    if route == "households":
        page = _number(query.get("page") or "0", "page")
        return households.list_of(run, query.get("sort", ""), page, query.get("find", ""))
    if route == "household":
        return households.household(run, _number(query.get("id", ""), "id"))
    if route == "map":
        return households.map_of(run)
    return None


def _number(text: str, name: str) -> int:
    if not re.fullmatch(r"-?[0-9]{1,18}", text.strip()):
        raise SpecError(f"{name} is a whole number, not {text[:40]!r}")
    return int(text)
