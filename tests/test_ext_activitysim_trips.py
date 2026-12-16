"""trips.trip_purpose_and_destination: another try for the stops that found no zone
(ActivitySim's trip_purpose_and_destination), and dropping what still fails."""

import polars as pl
import pytest

import choicegraph
from choicegraph.spec import SpecError

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [open]}
  trips:
    key: trip_id
    attrs: [tour, direction, trip_num, trip_count, purpose, failed]
    links: {origin: {to: zones}, destination: {to: zones}}
"""

# half the stops are for work, half for shopping
PURPOSE = """
model: trip_purpose
type: mnl
unit: trips
filter: chooser.trip_num < chooser.trip_count
alternatives: [work, shopping]
utilities:
  - 0 * chooser.trip_num
"""

# a work stop goes to any open zone but the one it starts from; a shopping stop finds none
DEST = """
model: trip_destination
type: mnl
unit: trips
alternatives_from: zones
filter: chooser.trip_num < chooser.trip_count
alternatives: [zone]
utilities:
  - 0 * alt.zone_id
availability:
  zone: chooser.purpose == 'work' and alt.zone_id != chooser.origin and dest.open
"""

DATA = """
import polars as pl

def build(world, year, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3, 4], "open": [True, True, True, True]}), year)
    # 40 tours from zone 1 to zone 4 and back, with two stops out and one back
    ids, tour, direction, num, count = [], [], [], [], []
    for t in range(1, 41):
        for d, n, c in (("out", 1, 3), ("out", 2, 3), ("out", 3, 3), ("in", 1, 2), ("in", 2, 2)):
            ids.append(t * 10 + len([i for i in ids if i // 10 == t]))
            tour.append(t); direction.append(d); num.append(n); count.append(c)
    world.add("trips", pl.DataFrame({"trip_id": ids, "tour": tour, "direction": direction, "trip_num": num,
        "trip_count": count, "purpose": [None] * len(ids), "failed": [False] * len(ids)}), year)
    origin = [1 if (d == "out" and n == 1) else 4 if (d == "in" and n == 1) else 1 for d, n in zip(direction, num)]
    dest = [4 if (d == "out" and n == c) else 1 if (d == "in" and n == c) else 1 for d, n, c in zip(direction, num, count)]
    world.link("trips.origin", ids, origin, year)
    world.link("trips.destination", ids, dest, year)
"""

STEPS = """
  - model: models/purpose.yaml
    as: purpose
  - model: models/dest.yaml
    kind: activitysim.stops
    link: destination
    with: {{round: trip_num, leg: [tour, direction], next: origin}}
  - python: trips.trip_purpose_and_destination
    reads: [trips, log]
    writes: [trips, log]
    with: {{purpose: purpose, destination: dest, max_iterations: {tries}}}
"""


def make(tmp_path, tries=8, steps=STEPS, seed=1):
    pkg = tmp_path / "packages" / "activitysim"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(
        f"packages: [activitysim]\nbase_year: 2025\nseed: {seed}\ndata: data.py:build\nrun: {{base: [activitysim]}}\n"
    )
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "models" / "purpose.yaml").write_text(PURPOSE)
    (pkg / "models" / "dest.yaml").write_text(DEST)
    (pkg / "package.yaml").write_text("package: activitysim\nsteps:" + steps.format(tries=tries))
    return tmp_path


def run(proj):
    cg = choicegraph.open(proj)
    cg.simulate()
    trips = cg.view("trips", 2025).sort("tour", pl.col("direction") != "out", "trip_num")
    return cg, trips


def test_legs_with_a_failed_stop_try_again_until_their_stops_find_zones(tmp_path):
    cg, trips = run(make(tmp_path, tries=30))  # a leg out fails 3 in 4 tries
    assert trips.height == 200 and not trips["failed"].any()  # 40 tours, 5 trips each
    stops = trips.filter(pl.col("trip_num") < pl.col("trip_count"))
    assert (stops["purpose"] == "work").all()  # only work stops find a zone
    # the first try's choices are the steps' own; the tries after it are logged apart
    assert "trip_destination.retry1" in cg.log.models and "trip_purpose.retry1" in cg.log.models


def test_what_still_fails_is_dropped_and_its_leg_numbered_again(tmp_path):
    _, trips = run(make(tmp_path, tries=1))
    assert not trips["failed"].any()
    per_leg = trips.group_by("tour", "direction").agg(n=pl.len(), count=pl.col("trip_count").first())
    assert (per_leg["n"] == per_leg["count"]).all()
    assert trips.height < 200  # a try and a retry leave some stops with no zone
    for (_, direction), leg in trips.group_by("tour", "direction"):
        assert leg.sort("trip_num")["trip_num"].to_list() == list(range(1, leg.height + 1))
    # each trip but the first out starts where the trip before it in the tour ended
    t = trips.with_columns(prev=pl.col("destination").shift(1).over("tour"))
    rest = t.filter(~((pl.col("direction") == "out") & (pl.col("trip_num") == 1)))
    assert (rest["origin"] == rest["prev"]).all()
    assert (trips.filter((pl.col("direction") == "out") & (pl.col("trip_num") == 1))["origin"] == 1).all()


def test_with_names_the_two_steps(tmp_path):
    proj = make(tmp_path, steps=STEPS.replace("purpose: purpose", "purpose: nope"))
    with pytest.raises(SpecError, match="'nope' is not a model step"):
        run(proj)
    proj = make(tmp_path / "b", steps=STEPS.replace(", max_iterations: {tries}", ", retries: 2"))
    with pytest.raises(SpecError, match="with: takes purpose and destination"):
        run(proj)


def test_the_world_is_written_once_however_many_tries_there_are(tmp_path, monkeypatch):
    from choicegraph.core.store import World

    def writes(tries):
        count = {"n": 0}
        for name in ("link", "update", "remove"):
            real = getattr(World, name)

            def counted(self, *a, _real=real, **k):
                count["n"] += 1
                return _real(self, *a, **k)

            monkeypatch.setattr(World, name, counted)
        run(make(tmp_path / str(tries), tries=tries))
        monkeypatch.undo()
        return count["n"]

    assert writes(2) == writes(5)  # each try used to write its purposes, zones, origins and failed flags
