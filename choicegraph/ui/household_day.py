"""A household's day in plain words, as the Explain screen shows it: its people, trips, stays, cars and choices.

What the day was is core.explain's; the words are the project's own (`codes:` of entities.yaml) or an extension's (plain_names.py).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from ..data import key_text
from .compare_results import plain_value
from .plain_names import Words, plain_name
from .project_view import shorter

if TYPE_CHECKING:
    from ..core.explain.choices import Behind, Choice
    from ..core.explain.day import Day, Trip
    from ..core.explain.option_names import Option, Options
    from ..core.explain.zone_names import Places
    from ..core.project import Project
    from .households import OneRun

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
KINDS = ("ptype", "person_type", "pemploy", "employment")  # the columns that may say what kind of person one is


class DayInWords:
    """A household in plain words, as the page wants it. People go by their number in the household, 1 to n; the choices of the
    household as one have no number."""

    def __init__(self, r: OneRun, part: Project, day: Day, words: Words) -> None:
        self.r, self.part, self.day, self.words = r, part, day, words
        self.number = {person: n for n, person in enumerate(day.people, 1)}
        self.zones: set[int] = set()
        self.chosen: set[str] = set()  # the columns that hold what was chosen

    def household(self, chosen: Sequence[Choice]) -> dict:
        from ..core.explain.choices import behind

        self.chosen = {choice.took.column for choice in chosen}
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
            "trips": [{**self._trip(trip), "why": ids_of(why[trip.id])} for trip in day.trips.values()],
            "cars": None if day.out is None else {"owned": day.owned, "out": day.out},
            "choices": [self._choice(choice) for choice in chosen],
            "notes": [shorter(note, self.r.root) for note in dict.fromkeys(day.notes)],
            "timed": bool(day.stays),
        }
        return {**out, "places": {str(zone): self.r.places.name(zone) for zone in sorted(self.zones)}}

    # ------------------------------------------------------------------ the people
    def _people(self) -> list[dict]:
        table = self.r.run.tables.people
        if table is None:
            return []
        rows, key = self.r.run.rows(self.part, table, ("age", *KINDS)), self.r.run.decl.entities[table].key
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
        column = next((name for name in row if name.lower() == "sex"), "sex")
        sex = self._means(table, column, row.get(column)).strip().lower()
        adult, age = _adult(row), row.get("age")
        kinds = {"male": ("Boy", "Man"), "man": ("Boy", "Man"), "female": ("Girl", "Woman"), "woman": ("Girl", "Woman")}
        who = kinds[sex][adult is not False] if sex in kinds else f"Person {n}"
        return who if age is None else f"{who}, {age:g}" if isinstance(age, int | float) else f"{who}, {age}"

    def _about(self, table: str, row: Mapping[str, Any]) -> str:
        """What a person is: the first of these columns whose codes the project or words.yaml has words for."""
        for name in KINDS:
            if (value := row.get(name)) is not None and (said := self._means(table, name, value)):
                return sentence(said)
        return ""

    def _title(self, people: Sequence[Mapping]) -> str:
        """2 adults and 1 child in New Farm."""
        adults = sum(p["adult"] is not False for p in people)
        children = len(people) - adults
        if any(p["adult"] is None for p in people):
            who = _count(len(people), "person", "people")
        else:
            parts = [_count(adults, "adult", "adults")] if adults else []
            who = " and ".join([*parts, *([_count(children, "child", "children")] if children else [])]) or "Nobody"
        home = self.r.places.name(self.day.zone)
        return f"{who} in {home}" if home else who

    def _facts(self, table: str, key: int) -> list[dict]:
        """What the run knows of a row: each column that entities.yaml declares and that has a value. What was chosen stands among
        the choices."""
        entity = self.r.run.decl.entities[table]
        rows = self.r.run.rows(self.part, table, ())
        row = next(r for r in rows.iter_rows(named=True) if r[entity.key] == key)
        out = []
        for name, about in entity.attrs.items():
            if (value := row.get(name)) is None or value == "" or name in self.chosen:
                continue
            said = self._text(table, name, value) or plain_value(self.words, value, str(value), name)
            out.append(
                {
                    "name": name,
                    "says": self.words.name(name),
                    "value": said if not isinstance(value, float) else number(value),
                    "unit": about.unit,
                    "description": about.description,
                }
            )
        return out

    def _text(self, table: str, column: str, value: object) -> str:
        """What the project says a value means."""
        entity = self.r.run.decl.entities.get(table)  # "" for the trips of a project that has none
        about = None if entity is None else entity.attrs.get(column)
        if about is None or value is None:
            return ""
        return str({key_text(code): said for code, said in about.codes.items()}.get(key_text(value)) or "")

    def _means(self, table: str, column: str, value: object) -> str:
        """What the project says a value means, else what words.yaml says."""
        said = self._text(table, column, value)
        return said or str(self.words.codes.get(column, {}).get(key_text(value)) or "")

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
            "mode": self._mode(t, tour.mode, "tour_mode"),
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
            "mode": self._mode(self.r.run.tables.trips or "", trip.mode, "trip_mode"),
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
        return sentence(self._text(table, column, value)) or plain_value(self.words, value, value, column)

    def _mode(self, table: str, value: str | None, column: str) -> dict | None:
        if value is None:
            return None
        says = self._purpose(table, column, value)
        return {"is": value, "says": says, "look": look(self.words, self.r.options, value, says)}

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
        said = took_in_words(self.words, self.r.places, took, label)
        return {
            "id": id_of(c),
            "kind": c.kind,
            "model": c.model,
            "key": c.key,
            "option": c.option,
            "stage": "" if step is None else self.words.name(step.stage),
            "who": self._who(c.who),
            "tour": c.tour,
            "trip": c.trip,
            "title": asks(self.words, label, c.model),
            "sentence": self.words.steps.get(label, ""),
            "took": said,
            "now": self._now(c, label, said),
            "zone": took.zone,
            "hours": took.hours,
            "look": look(self.words, self.r.options, took.value, said)
            if took.column in ("trip_mode", "tour_mode")
            else None,
            "chance": c.chance,
            "below": round(c.below, 5),
        }

    def _now(self, c: Choice, label: str, took: str) -> dict | None:
        """What the run ended with where a later step changed the choice, why, and what leads to the option that was chosen.
        took: that one, in words, as two options may have the same."""
        if c.now is None or (says := took_in_words(self.words, self.r.places, c.now, label)) == took:
            return None
        self._zone(c.now.zone)
        by = c.by[0] if len(c.by) == 1 else ""
        some = f": {' or '.join(c.by)}" if 1 < len(c.by) < 4 else ""
        why = f"A later step of the run, {by}, changed it." if by else f"A later step of the run changed it{some}."
        own = self.words.changes.get(by, {})
        return {
            "says": says,
            "zone": c.now.zone,
            "why": own.get("why") or " ".join(filter(None, (why, self.words.steps.get(by)))),
            "first": own.get("first") or "Before that, the model chose",
        }


# --------------------------------------------------------------------------- words
def look(words: Words, options: Options, mode: str, says: str) -> str:
    """How a mode is drawn: as words.yaml says under `looks:`, else by its words. The name of a mode without words may mislead
    (WALK_PRMTRN is a train), so there the nest it is in goes first."""
    if (own := words.looks.get(mode)) in dict(LOOKS):
        return str(own)
    named = " " not in says or says != sentence(plain_name(mode))
    nests = (look_of(words.name(nest)) for nest in options.nests.get(mode, ()))
    nest = next(
        (found for found in nests if found in ("transit", "taxi", "car")), ""
    )  # one named for walking may hold bikes
    return (look_of(says) or nest) if named else (nest or look_of(says))


def look_of(says: str) -> str:
    """How a mode is drawn: "" for one whose words say none of these."""
    said = says.lower()
    return next((look for look, words in LOOKS if re.search(words, said)), "")


def id_of(c: Choice) -> str:
    return f"{c.model}:{c.key}"


def ids_of(why: Behind) -> dict:
    """The choices behind a trip, by their ids."""
    return {
        name: None if c is None else id_of(c)
        for name, c in (("where", why.where), ("when", why.when), ("how", why.how))
    }


def asks(words: Words, step: str, model: str = "") -> str:
    """The question that a step answers. model: its name in the choice log, for a step that asks several."""
    return words.asks.get(model) or words.asks.get(step) or plain_name(step)


def took_in_words(words: Words, places: Places, option: Option, step: str) -> str:
    """An option in words: the name of a zone, two hours, or what the project or words.yaml says of a value."""
    if option.zone is not None:
        return places.name(option.zone)
    if option.hours is not None:
        return " to ".join(clock(hour) for hour in option.hours)
    return sentence(option.text and plain_value(words, option.value, option.text, option.column, step)) or plain_value(
        words, option.value, option.value, option.column, step
    )


def clock(hour: float) -> str:
    """7:30 for 7.5, as the timeline has it."""
    minutes = round(hour * 60)
    if minutes > 24 * 60:  # after midnight
        minutes -= 24 * 60
    return f"{minutes // 60}:{minutes % 60:02d}"


def number(value: float) -> str:
    """Four digits of a small number, and every whole one of a large one: 0.1668, 27,318."""
    return f"{value:,.4g}" if abs(value) < 1000 else f"{value:,.0f}"


def sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def _count(n: int, one: str, more: str) -> str:
    return f"{n} {one if n == 1 else more}"


def _adult(row: Mapping[str, Any]) -> bool | None:
    age = row.get("age")
    return None if not isinstance(age, int | float) else age >= ADULT
