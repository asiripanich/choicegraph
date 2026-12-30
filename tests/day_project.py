"""A small project whose households have a day to look at (core.diary, ui.households): people, their tours and the trips of these,
in six zones. The first households are written out one by one, each with something of its own to get right; the others are made up
at random. Five models choose: cars, a workplace among a sample of the zones, the hours of a tour in rounds, and how each tour
and each trip goes."""

import json
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path

import numpy as np
import polars as pl

import choicegraph
from choicegraph.core.diary import space
from choicegraph.core.diary.choices import Choice, of_household
from choicegraph.core.diary.day import Day, read
from choicegraph.core.diary.opened import OpenRun
from choicegraph.core.diary.options import Options
from choicegraph.core.diary.rarity import Rarity
from choicegraph.core.project import Project
from choicegraph.skimstore import SkimStoreWriter
from choicegraph.ui.dashboard import Dashboard
from choicegraph.ui.households import Households, ask
from choicegraph.ui.workspace import Workspace
from projects import write_project

# the households that are written out
FAMILY, ONE_HOUR, AT_HOME, TWO_TOURS, NO_HOUR, NO_ZONE = 7, 3, 5, 9, 4, 6
MADE_UP = 100  # the first of the others

ENTITIES = """
entities:
  zones:
    key: zone_id
    attrs:
      suburb: {description: the part of town}
      x: {unit: metres}
      y: {unit: metres}
      jobs: {unit: jobs}
      access: {description: how much there is in reach}
  households:
    key: household_id
    attrs: {income: {unit: dollars a year}, has: {}}
    links: {home_zone: {to: zones, missing: ok}}
  persons:
    key: person_id
    as: person
    attrs:
      age: {unit: years}
      sex: {codes: {1: male, 2: female}, missing: ok}
      ptype: {codes: {1: full-time worker, 2: "", 3: child at school}}
      works_in: {}
    links: {household: {to: households, back: members}, workplace: {to: zones}}
  tours:
    key: tour_id
    as: tour
    attrs: {tour_type: {}, tour_category: {}, tour_num: {}, begins: {}, ends: {}}
    links:
      person: {to: persons}
      participants: {to: persons, many: true}
      destination: {to: zones}
      parent_tour: {to: tours, missing: ok}
  trips:
    key: trip_id
    attrs:
      depart: {}
      outbound: {}
      trip_num: {}
      purpose: {codes: {work: work, shop: buying something, school: "", social: "", atwork: "", home: home}}
      by: {}
      trip_mode: {}
    links: {tour: {to: tours}, origin: {to: zones}, destination: {to: zones}}
    derived:
      minutes: skim('MINUTES', 'ALL', origin, destination)
      uses_car: trip_mode == 'CAR'
"""

DATA = """
import numpy as np
import polars as pl

HOME = {7: 11, 3: 12, 5: 13, 9: 11, 4: 11}          # household 6 lives in no zone, and nothing says what cars it has
CARS = {7: 2, 3: 1, 5: 0, 9: 1, 4: 1, 6: -2}         # -1: it may have any number
PEOPLE = [                                          # person, household, age, sex, ptype, where they work
    (71, 7, 40, 1, 1, 12), (72, 7, 38, 2, 2, 0), (73, 7, 9, 2, 3, 0),
    (31, 3, 25, None, 1, 13), (51, 5, 81, 1, 2, 0), (91, 9, 30, 2, 1, 14), (41, 4, 33, 1, 1, 12), (61, 6, None, 2, 2, 0),
]
TOURS = [                                           # tour, person, type, category, num, begins, ends, to, parent
    (710, 71, "work", "mandatory", 1, 8, 17, 12, None), (720, 72, "shop", "non_mandatory", 1, 10, 11, 13, None),
    (730, 73, "school", "mandatory", 1, 8, 15, 14, None), (700, 71, "social", "joint", 2, 19, 21, 15, None),
    (711, 71, "eat", "atwork", 1, 12, 13, 14, 710), (310, 31, "work", "mandatory", 1, 9, 9, 13, None),
    (911, 91, "work", "mandatory", 1, 14, 16, 14, None), (910, 91, "shop", "non_mandatory", 2, 16, 17, 12, None),
    (410, 41, "work", "mandatory", 1, 7, 18, 12, None),
]
TRIPS = [                                           # trip, tour, out, num, from, to, hour, purpose, by
    (7101, 710, True, 1, 11, 12, 8, "work", "car"), (7102, 710, False, 1, 12, 13, 17, "shop", "car"),
    (7103, 710, False, 2, 13, 11, 17, "home", "car"),
    (7201, 720, True, 1, 11, 13, 10, "shop", "car"), (7202, 720, False, 1, 13, 11, 11, "home", "car"),
    (7301, 730, True, 1, 11, 14, 8, "school", "foot"), (7302, 730, False, 1, 14, 11, 15, "home", "foot"),
    (7001, 700, True, 1, 11, 15, 19, "social", "car"), (7002, 700, False, 1, 15, 11, 21, "home", "car"),
    (7111, 711, True, 1, 12, 14, 12, "atwork", "foot"), (7112, 711, False, 1, 14, 12, 13, "work", "foot"),
    (3101, 310, True, 1, 12, 11, 9, "shop", "car"), (3102, 310, True, 2, 11, 14, 9, "shop", "car"),
    (3103, 310, True, 3, 14, 13, 9, "work", "car"), (3104, 310, False, 1, 13, 14, 9, "shop", "car"),
    (3105, 310, False, 2, 14, 11, 9, "shop", "car"), (3106, 310, False, 3, 11, 12, 9, "home", "car"),
    (9111, 911, True, 1, 11, 14, 14, "work", "foot"), (9112, 911, False, 1, 14, 11, 16, "home", "foot"),
    (9101, 910, True, 1, 11, 12, 16, "shop", "foot"), (9102, 910, False, 1, 12, 11, 17, "home", "foot"),
    (4101, 410, True, 1, 11, 12, None, "work", "car"), (4102, 410, False, 1, 12, 11, 18, "home", "car"),
]
TOGETHER = [(700, 71), (700, 72), (700, 73)]


def build(world, others=40, **_):
    r, zones = np.random.default_rng(1), np.arange(11, 17)
    home, cars, people, tours, trips = dict(HOME), dict(CARS), list(PEOPLE), list(TOURS), list(TRIPS)
    for h in range(100, 100 + int(others)):
        home[h], cars[h] = int(r.choice(zones)), -1
        for n in range(1, 1 + int(r.integers(1, 4))):
            p, works = 10 * h + n, bool(r.random() < 0.7)
            people.append((p, h, int(r.integers(20, 70)), int(r.integers(1, 3)), 1 if works else 2, -1 if works else 0))
            to, kind = int(r.choice(zones)), "work" if works else "shop"
            tours.append((10 * p, p, kind, "mandatory" if works else "non_mandatory", 1, -1, -1, to, None))
            if r.random() < 0.5:
                tours.append((10 * p + 1, p, "social", "non_mandatory", 2, -1, -1, to, None))
            for out, hour in ((True, 8), (False, 17)):
                ends = (home[h], to) if out else (to, home[h])
                trips.append((100 * p + 1 + (not out), 10 * p, out, 1, *ends, hour, kind if out else "home", "any"))
    world.add("zones", pl.DataFrame({
        "zone_id": zones, "suburb": ["North", "Centre", "South", "Centre", "West", None],
        "x": [0.0, 2000.0, 2000.0, 4000.0, -3000.0, 9000.0], "y": [3000.0, 0.0, -4000.0, 500.0, 0.0, 9000.0],
        "jobs": [100.0, 2000.0, 300.0, 800.0, 50.0, 10.0], "access": [1.0, 3.0, 1.5, 2.0, 0.5, 0.0],
    }))
    ids = list(cars)
    world.add("households", pl.DataFrame({
        "household_id": ids, "income": [50_000 + 100 * h for h in ids], "has": [cars[h] for h in ids],
    }))
    world.link("households.home_zone", list(home), list(home.values()))
    person, of, age, sex, ptype, works_in = zip(*people)
    world.add("persons", pl.DataFrame({
        "person_id": person, "age": age, "sex": sex, "ptype": ptype, "works_in": works_in,
    }))
    world.link("persons.household", person, of)
    tour, by, kind, category, num, begins, ends, to, parent = zip(*tours)
    world.add("tours", pl.DataFrame({
        "tour_id": tour, "tour_type": kind, "tour_category": category, "tour_num": num, "begins": begins, "ends": ends,
    }))
    world.link("tours.person", tour, by)
    world.link("tours.destination", tour, to)
    world.link("tours.parent_tour", [t for t, p in zip(tour, parent) if p], [p for p in parent if p])
    world.link("tours.participants", *zip(*TOGETHER))
    trip, on, out, n, a, b, hour, purpose, mode = zip(*trips)
    world.add("trips", pl.DataFrame({
        "trip_id": trip, "depart": hour, "outbound": out, "trip_num": n, "purpose": purpose, "by": mode,
        "trip_mode": pl.Series([None] * len(trip), dtype=pl.String),
    }))
    for name, ends in (("tour", on), ("origin", a), ("destination", b)):
        world.link(f"trips.{name}", trip, ends)
"""

CARS = """
unit: households
filter: chooser.has > -2
od: {orig: chooser.home_zone}
alternatives: [0, 1, 2]
attributes: {1: {n: 1}, 2: {n: 2}}
availability:
  0: chooser.has <= 0
  1: chooser.has < 0 or chooser.has == 1
  2: chooser.has < 0 or chooser.has == 2
utilities:
  - n * p.income * chooser.income / 100000
  - n * p.access * orig.access
labels: {income: [income], what is in reach: [access]}
"""

WORKPLACE = """
unit: persons
filter: chooser.works_in != 0
od: {orig: household.home_zone, dest: alt.zone_id}
alternatives: [zone]
alternatives_from: zones
sample: {size: 3}
availability: {zone: chooser.works_in < 0 or alt.zone_id == chooser.works_in}
utilities:
  - p.far * od.MINUTES
  - log(dest.jobs)
labels: {the way there: [far]}
"""

HOURS = """
unit: tours
filter: chooser.tour_category != 'atwork' and chooser.tour_category != 'joint'
alternatives: [tdd]
alternatives_from: {grid: {start: 5..23, end: start..23}, columns: {long: end - start}}
utilities:
  - p.long * alt.long
  - p.early * (alt.start < 8)
availability:
  tdd: tt.fits and (chooser.begins < 0 or (alt.start == chooser.begins and alt.end == chooser.ends))
sequence: {rounds: tour_num, timetable: person, keep: [start, end]}
"""

TOUR_MODE = """
unit: tours
alternatives: [WALK, CAR, BUS]
attributes: {CAR: {is_car: 1}, BUS: {is_bus: 1}}
nests: {MOTOR: [CAR, BUS]}
utilities: [is_car * p.car, is_bus * p.bus]
coefficients: tour_mode_choice.csv
"""

TRIP_MODE = """
unit: trips
od: {orig: chooser.origin, dest: chooser.destination}
alternatives: [WALK, CAR, BUS]
attributes: {WALK: {is_walk: 1}, CAR: {is_car: 1}, BUS: {is_bus: 1}}
availability:
  WALK: chooser.by != 'car'
  CAR: chooser.by != 'foot'
  BUS: chooser.by == 'any'
utilities:
  - is_walk * p.walk * od.MINUTES
  - is_car * p.car
  - is_bus * (p.bus + p.wait * od.MINUTES)
labels: {the way: [walk, wait]}
"""

WORDS = """
steps: {trip_mode_choice: Each trip chooses how it goes.}
asks: {trip_mode_choice: Trip mode choice, workplace_location: Workplace location}
names: {WALK: On foot, CAR: By car, BUS: By bus}
terms: {trip_mode_choice.car: a car of one's own}
data: {orig.access: jobs in reach}
"""

STEPS = """  - auto_ownership
  - workplace_location
  - tour_scheduling
  - tour_mode_choice
  - trip_mode_choice
"""


# Steps that change what the models chose: the trips of tour 710 go by ferry, person 71 works in zone 15, and tour 710 begins at 7,
# which either of two steps may have done
AFTER = STEPS + "  - by_ferry\n  - moves_job\n  - looks\n  - earlier\n"
CHANGES = """
import polars as pl


def by_ferry(step):
    step.world.update("trips", pl.DataFrame({"trip_id": [7101, 7103], "trip_mode": ["BUS", "BUS"]}))


def moves_job(step):
    step.world.link("persons.workplace", pl.Series([71]), pl.Series([15]))


def looks(step):
    pass


def earlier(step):
    step.world.update("tours", pl.DataFrame({"tour_id": [710], "start": [7]}))
"""
CHANGED = {
    "by_ferry.yaml": "python: steps.by_ferry\nreads: []\nwrites: [trips.trip_mode]\n",
    "moves_job.yaml": "python: steps.moves_job\nreads: []\nwrites: [persons.workplace]\n",
    "looks.yaml": "python: steps.looks\nreads: []\nwrites: [tours.start]\n",
    "earlier.yaml": "python: steps.earlier\nreads: []\nwrites: [tours.start]\n",
}


def spec(text: str, **settings: str) -> str:
    """A spec with its step's settings above it."""
    return "".join(f"{key}: {value}\n" for key, value in settings.items()) + text


def csv(**values: float) -> str:
    return "name,index,value,note\n" + "".join(f"{name},*,{value},\n" for name, value in values.items())


MODELS = {
    "auto_ownership.yaml": spec(CARS, **{"as": "auto_ownership"}),
    "auto_ownership.csv": csv(income=1.2, access=-0.4),
    "workplace_location.yaml": spec(WORKPLACE, link="workplace"),
    "workplace_location.csv": csv(far=-0.05),
    "tour_scheduling.yaml": HOURS,
    "tour_scheduling.csv": csv(long=0.15, early=-1.0),
    "tour_mode_choice.yaml": spec(TOUR_MODE, **{"as": "tour_mode"}),
    "tour_mode_choice.csv": csv(car=1.0, bus=0.2) + "mu,MOTOR,0.6,\n",
    "trip_mode_choice.yaml": spec(TRIP_MODE, **{"as": "trip_mode"}),
    "trip_mode_choice.csv": csv(walk=-0.06, car=-0.5, bus=-0.4, wait=-0.02),
}


def skims(root: Path, faster: float = 1.0, also: str = "") -> None:
    """The project's skims: the minutes from each zone to each other, four in a zone and at least fourteen between two. also: another name
    for them."""
    x, y = np.array([0, 2, 2, 4, -3, 9.0]), np.array([3, 0, -4, 0.5, 0, 9.0])
    far = np.hypot(x[:, None] - x, y[:, None] - y)
    with SkimStoreWriter(root / "inputs" / "skims", np.arange(11, 17), overwrite=True) as w:
        for name in filter(None, ("MINUTES", also)):
            w.add(name, "ALL", np.where(far > 0, 10 + 2 * far, 4.0) / faster)


def make(root: Path, steps: str = STEPS, models: Mapping[str, str] = MODELS, project: str = "", code: str = "") -> Path:
    """The project's folder. project: more lines of its project.yaml. code: of its own steps."""
    write_project(root, DATA, ENTITIES, steps, models, code=code, project=f"seed: 4\nskims: skims\n{project}")
    (root / "packages" / "travel" / "words.yaml").write_text(WORDS, encoding="utf-8")
    skims(root)
    return root


def make_changed(root: Path) -> Path:
    """The project with the steps of CHANGES after its models."""
    make(root, AFTER, {**MODELS, **CHANGED}, code=CHANGES)
    start = '"ends": ends, "start": pl.Series([None] * len(tour), dtype=pl.Int64),'
    edits = {
        root / "packages" / "travel" / "entities.yaml": ("ends: {}}", "ends: {}, start: {missing: ok, type: int}}"),
        root / "data.py": ('"ends": ends,', start),
    }
    for path, (was, now) in edits.items():
        path.write_text(path.read_text(encoding="utf-8").replace(was, now), encoding="utf-8")
    return root


def run(root: Path, name: str = "base", mode: str = "micro", **options: object) -> Path:
    """The folder of a run of it."""
    project = choicegraph.open(root, run_dir=root / "runs" / name, options=options)
    project.simulate(mode)
    return project.save()


def another(run: Path, name: str, **files: tuple[str, ...]) -> Path:
    """A copy of a run beside it, with the settings that it keeps of its own changed: a file of its package (entities, or
    models/trip_mode_choice) -> what stands there and what does then, one after the other."""
    to = run.parent / name
    shutil.copytree(run, to)
    for file, edits in files.items():
        path = to / "config" / "packages" / "travel" / f"{file}.yaml"
        text = path.read_text(encoding="utf-8")
        for was, now in zip(edits[::2], edits[1::2], strict=True):
            assert was in text
            text = text.replace(was, now)
        path.write_text(text, encoding="utf-8")
    meta = json.loads((to / "run.json").read_text(encoding="utf-8"))
    (to / "run.json").write_text(json.dumps({**meta, "name": name, "key": name}), encoding="utf-8")
    return to


def chosen_by(run: OpenRun, household: int) -> tuple[Day, list[Choice]]:
    """A household's day, and the choices behind it."""
    part = run.household(household)
    day = read(run, part)
    return day, of_household(run, part, day, Options(run), Rarity(run.project.log, run.project.run_id))


def rows_of(whole: Project, household: int) -> dict[str, pl.DataFrame]:
    """The rows of a household in the tables of a run that is loaded whole: its people, their tours, the trips of these."""
    out = {"households": whole.view("households").filter(pl.col("household_id") == household)}
    down = (("households", "household", "persons"), ("persons", "person", "tours"), ("tours", "tour", "trips"))
    for above, link, table in down:
        keys = out[above][whole.declarations.entities[above].key]
        out[table] = whole.view(table).filter(pl.col(link).is_in(keys.implode()))
    return out


def unlike(part: Project, choice: Choice) -> list[str]:
    """How a choice that is worked out again from the rows of its household (`space.read`) differs from the one that the run
    made; [] for the same."""
    its = space.read(part, choice.model, choice.key)
    out = [f"note: {note}" for note in its.notes]
    if its.options[its.took] != choice.option or len(set(its.options)) != len(its.options):
        out.append(f"took {its.options[its.took]} of {its.options}, not {choice.option}")
    if abs(its.chance[its.took] - choice.chance) > 0.0005:
        out.append(f"has a chance of {its.chance[its.took]}, not {choice.chance}")
    if abs(sum(its.chance) - 1) > 1e-6 or its.chance != sorted(its.chance, reverse=True):
        out.append(f"the chances {its.chance} are not in order, or do not add up to 1")
    rest = np.asarray(its.utility) - sum(np.asarray(adds) for adds in its.parts.values())
    if np.ptp(rest) > 1e-4 * max(1.0, np.abs(its.utility).max()):
        out.append(f"the parts add up to the utility and {rest}, which is not the same for each option")
    if its.draw is not None and np.argmax(np.add(its.utility, its.draw)) != its.took:
        out.append("another option has the highest utility and draw together")
    return [f"{choice.model}:{choice.key} {why}" for why in out]


def untrue(part: Project, choice: Choice, says: Callable[[str], str] = str) -> list[str]:
    """What is not so of all that `space.turns` says would have changed a choice, by the numbers of `space.read`; [] when it tells
    the truth: at each turn another option gets ahead, and nothing nearer changes the choice. says: the words of a part."""
    its = space.read(part, choice.model, choice.key)
    moved, still = space.turns(part, choice.model, choice.key, says=says)
    assert its.draw is not None
    total = np.add(its.utility, its.draw)

    def takes(words: str, times: float) -> int:
        """The option that is ahead when a part counts so many times as much; one that adds nothing is not among the parts."""
        adds = sum((np.asarray(its.parts[label]) for label in its.parts if says(label) == words), np.zeros(len(total)))
        return its.options[int(np.argmax(total + (times - 1) * adds))]

    out = []
    for turn in moved:  # at the point itself the two options are equal: a little past it, and a little before it
        past, before = (takes(turn.part, 1 + (turn.times - 1) * by) for by in (1.0001, 0.9999))
        if (past, before) != (turn.option, choice.option) or turn.option == choice.option:
            out.append(f"{turn.part} x {turn.times} gives {before}, then {past}, and not {turn.option}")
    for label in {*(turn.part for turn in moved), *still}:
        at = [turn.times for turn in moved if turn.part == label]
        low, high = max([t for t in at if t < 1], default=-0.01), min([t for t in at if t > 1], default=3.01)
        if {takes(label, t) for t in np.linspace(0, 3, 61) if low < t < high} != {choice.option}:
            out.append(f"{label} changes the choice before {low} or {high}")
    far = [abs(turn.times - 1) for turn in moved]
    if far != sorted(far) or len(set(still)) != len(still) or {turn.part for turn in moved} & set(still):
        out.append(f"{moved} and {still} are not in order, or have a part twice")
    return [f"{choice.model}:{choice.key} {why}" for why in out]


def wrong_with(day: Day, slot: int | Mapping[float, int] = 60) -> list[str]:
    """What nobody's day can have; [] for a day that holds together. slot: the minutes of a period of the run, or of each by the
    hour at which it begins."""
    out = []
    for person in day.people:
        trips, stays = [day.trips[k] for k in day.order[person]], day.stays[person]
        if sorted(day.order[person]) != sorted(k for k, trip in day.trips.items() if person in trip.who):
            out.append(f"{person} does not make each of their trips once")
        if len(stays) != len(trips) + 1 or [stay.by for stay in stays] != [None, *(trip.id for trip in trips)]:
            out.append(f"{person} has no stay before, between and after each trip")
        here, since = day.zone, 0
        for stay, trip in zip(stays, trips):
            assert trip.at is not None and trip.clock is not None
            begins, lasts = round(trip.clock * 60), slot if isinstance(slot, int) else slot[trip.clock]
            if trip.at.late != (trip.at.leave >= begins + lasts) or trip.at.leave < begins:
                out.append(f"{trip.id} leaves at {trip.at}, in the period from {begins}")
            if trip.at.leave < since or trip.at.arrive <= trip.at.leave:
                out.append(f"{trip.id} leaves before {person} is back, or arrives before it leaves")
            if {stay.zone, trip.origin} != {here}:
                out.append(f"{person} is in {here} and leaves from {trip.origin}, after a stay in {stay.zone}")
            if stay.end != trip.at.leave or stay.start > stay.end:
                out.append(f"{person} stays from {stay.start} to {stay.end} and leaves at {trip.at.leave}")
            here, since = trip.destination, trip.at.arrive
        if stays and (stays[-1].zone != here or stays[-1].end < max(since, 24 * 60)):
            out.append(f"the day of {person} does not end where they went last")
    return out


# --------------------------------------------------------------------------- trips that are under no tour
TRIPS_ENTITIES = """
entities:
  zones: {key: zone_id, attrs: {name: {}}}
  households: {key: household_id, attrs: {auto_ownership: {}}, links: {zone: {to: zones}}}
  members: {key: member_id, attrs: {age: {}}, links: {household: {to: households}}}
  trips:
    key: trip_id
    attrs: {depart: {}, trip_num: {}, trip_mode: {}, minutes: {}}
    links: {member: {to: members}, origin: {to: zones}, destination: {to: zones}}
    derived: {clock: depart * 1.0, uses_car: trip_mode == 'DRIVE'}
"""

TRIPS_DATA = """
import polars as pl

TRIPS = [  # trip, who, from, to, hour, number in the day, mode, minutes: 23 leaves before 22 in the same hour
    (21, 1, 1, 2, 8, 1, "DRIVE", 20.0), (23, 1, 2, 3, 12, 2, "DRIVE", 10.0), (22, 1, 3, 1, 12, 3, "DRIVE", 12.0),
    (24, 2, 1, 3, 12, 1, "WALK", 15.0), (25, 2, 3, 1, 13, 2, "WALK", 15.0),
]


def build(world, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3], "name": ["Hill", "Port", "Mill"]}))
    world.add("households", pl.DataFrame({"household_id": [1], "auto_ownership": [2]}))
    world.link("households.zone", [1], [1])
    world.add("members", pl.DataFrame({"member_id": [1, 2], "age": [50, 17]}))
    world.link("members.household", [1, 2], [1, 1])
    trip, who, a, b, hour, number, mode, minutes = zip(*TRIPS)
    world.add("trips", pl.DataFrame({
        "trip_id": trip, "depart": hour, "trip_num": number, "trip_mode": mode, "minutes": minutes,
    }))
    for name, to in (("member", who), ("origin", a), ("destination", b)):
        world.link(f"trips.{name}", trip, to)
"""


def trips_alone(root: Path, *edits: tuple[str, str]) -> Path:
    """The folder of a run of a project without tours: the five trips of a household of two, and nothing to choose. edits: what
    stands in its data and its entities.yaml, and what does then."""
    data, entities = TRIPS_DATA, TRIPS_ENTITIES
    for was, now in edits:
        assert was in data + entities
        data, entities = data.replace(was, now), entities.replace(was, now)
    return run(write_project(root, data, entities, project="seed: 1\n"))


# --------------------------------------------------------------------------- the Explain screen
def screen(root: Path) -> Households:
    """The screen of a project's app, without a server."""
    return Households(Dashboard(Workspace(root)))


def answer(screen: Households, route: str, **query: object) -> dict:
    """What a route of it answers, as the page reads it: JSON has no NaN and no infinity."""
    said = ask(screen, route, {name: str(value) for name, value in query.items()})
    assert said is not None
    return json.loads(json.dumps(said, allow_nan=False))
