"""Models that choose in rounds prepare their choosers a round and a chunk at a time (prepare: formulas, a
value read through a link, a python function), and the choices are the same for any chunk size."""

import pytest

import choicegraph
from choicegraph.core import choice

ENTITIES = """
entities:
  households: {key: hh_id, attrs: [hhsize]}
  persons:    {key: person_id, attrs: [age], links: {household: {to: households}}}
  tours:
    key: tour_id
    attrs: [kind, tour_num]
    links:
      person: {to: persons}
      tour_household: {to: households}
      participants: {to: persons, many: true}
  vehicles:
    key: vehicle_id
    attrs: [vehicle_num, kind]
    links: {household: {to: households, back: vehicles}}
"""

SCHEDULE = """
model: {name}
unit: tours
filter: chooser.kind == '{kind}'
alternatives: [tdd]
alternatives_from:
  grid: {{start: 8..14, end: start..14}}
  columns: {{duration: end - start}}
prepare:
  derived:
    older: person_age >= 40       # reads a link path through a formula
    person_age: {age}
    lucky_late: lucky * older     # reads python's adds:
{extra}  python: steps.luck
  adds: [lucky]
utilities:
  - p.b_dur * alt.duration
  - p.b_late * (alt.start < chooser.end_previous)
  - p.b_free * tt.adjacent_before
  - p.b_lucky * chooser.lucky_late * alt.start
availability:
  tdd: tt.fits
sequence: {seq}
coefficients: coef.csv
"""

VEHICLES = """
model: vehicle_kind
unit: vehicles
alternatives: [vk]
alternatives_from:
  grid: {kind: 0..1}
prepare:
  derived:
    size: household.hhsize
    big: size >= 3
utilities:
  - p.b_van * alt.kind * chooser.big
  - p.b_small * (1 - alt.kind)
sequence: {rounds: vehicle_num, keep: [kind]}
coefficients: coef.csv
"""

STEPS = """
import polars as pl

def luck(step, tours):
    return tours.select("tour_id", lucky=(pl.col("tour_id") % 2).cast(pl.Int64))
"""

DATA = """
import polars as pl

def build(world, **_):
    n_hh, n = 20, 60
    world.add("households", pl.DataFrame({"hh_id": list(range(1, n_hh + 1)), "hhsize": [1 + i % 4 for i in range(n_hh)]}))
    world.add("persons", pl.DataFrame({"person_id": list(range(1, n + 1)), "age": [20 + (7 * i) % 50 for i in range(n)]}))
    world.link("persons.household", list(range(1, n + 1)), [1 + i % n_hh for i in range(n)])
    ids = list(range(1, 2 * n + 1))                     # two tours of every person, a joint tour for each household
    kinds = ["work"] * len(ids)
    world.add("tours", pl.DataFrame({"tour_id": [10 * i for i in ids], "kind": kinds, "tour_num": [1 + (i // 2) % 2 for i in ids]}))
    world.link("tours.person", [10 * i for i in ids], [1 + (i - 1) // 2 for i in ids])
    joint = [10000 + h for h in range(1, n_hh + 1)]
    world.add("tours", pl.DataFrame({"tour_id": joint, "kind": ["joint"] * n_hh, "tour_num": [1] * n_hh}))
    world.link("tours.tour_household", joint, list(range(1, n_hh + 1)))
    world.link("tours.participants", [j for j in joint for _ in (0, 1)], [h + 20 * k for h in range(1, n_hh + 1) for k in (0, 1)])
    v = list(range(1, 3 * n_hh + 1))
    world.add("vehicles", pl.DataFrame({"vehicle_id": v, "vehicle_num": [1 + i % 3 for i in range(len(v))],
                                        "kind": pl.Series([None] * len(v), dtype=pl.Int64)}))
    world.link("vehicles.household", v, [1 + i // 3 for i in range(len(v))])
"""

SEQS = {
    "work": "{rounds: tour_num, timetable: person, carry: [start, end], keep: [start, end]}",
    "joint": "{rounds: tour_num, timetable: participants, previous_by: hh_of_tour, carry: [start, end], keep: [start, end]}",
}
EXTRA = {"joint": "    hh_of_tour: tour_household.hh_id     # the chain a round continues is a prepare: column\n"}
AGE = {"work": "person.age", "joint": "tour_household.hhsize * 10"}


def make(tmp_path, chunk=None):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("seed: 4\ndata: data.py:build\nrun: [travel]\n")
    (tmp_path / "local.yaml").write_text("" if chunk is None else f"chunk_mb: {chunk}\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "steps.py").write_text(STEPS)
    steps = [*SEQS, "vehicles"]
    (pkg / "package.yaml").write_text(
        "package: travel\nsteps:\n" + "".join(f"  - model: models/{k}.yaml\n" for k in steps)
    )
    for k, seq in SEQS.items():
        (pkg / "models" / f"{k}.yaml").write_text(
            SCHEDULE.format(name=k, kind=k, seq=seq, age=AGE[k], extra=EXTRA.get(k, ""))
        )
    (pkg / "models" / "vehicles.yaml").write_text(VEHICLES)
    (pkg / "models" / "coef.csv").write_text(
        "name,index,value,note\nb_dur,*,0.4,\nb_late,*,-3.0,\nb_free,*,0.1,\nb_lucky,*,0.3,\n"
        "b_van,*,1.5,\nb_small,*,0.5,\n"
    )
    return tmp_path


def _run(root):
    cg = choicegraph.open(root)
    cg.run_package("travel")
    return cg


def test_rounds_choose_the_same_in_any_chunk_size(tmp_path, monkeypatch):
    whole = _run(make(tmp_path / "whole"))
    seen: list[int] = []
    concat = choice._concat_results
    monkeypatch.setattr(choice, "_concat_results", lambda parts: (seen.append(len(parts)), concat(parts))[1])
    small = _run(make(tmp_path / "small", chunk=0.001))
    assert seen and max(seen) > 5  # the rounds ran in many chunks
    for table, by in (("tours", "tour_id"), ("vehicles", "vehicle_id")):
        a, b = whole.view(table).sort(by), small.view(table).sort(by)
        assert a.equals(b)
    tours = whole.view("tours")
    assert tours["start"].null_count() == 0 and tours["start"].n_unique() > 1  # rounds filled times
    assert whole.view("vehicles")["kind"].n_unique() == 2
    for model in ("work", "joint", "vehicle_kind"):
        got = whole.log.choices(model).select("key", "option").sort("key")
        assert got.height > 0 and got.equals(small.log.choices(model).select("key", "option").sort("key"))


@pytest.mark.parametrize("model", ["joint"])
def test_probabilities_of_a_call_do_not_depend_on_chunk_size(tmp_path, model):
    a = _run(make(tmp_path / "a")).model(model).probabilities().sort("key", "alternative")
    b = _run(make(tmp_path / "b", chunk=0.01)).model(model).probabilities().sort("key", "alternative")  # 7 chunks
    assert a.height > 0 and a.equals(b)
