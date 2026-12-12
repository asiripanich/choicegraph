"""sequence: on the core - scheduling round by round on a person's time windows."""
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.spec import SpecError, parse_spec

ENTITIES = """
entities:
  persons: {key: person_id, attrs: [worker]}
  tours:   {key: tour_id, attrs: [kind, tour_num]}
links:
  person: {from: tours, to: persons}
"""

SCHEDULE = """
model: {name}
unit: tours
filter: chooser.kind == '{kind}'
alternatives: [tdd]
alternatives_from:
  grid: {{start: 8..14, end: start..14}}
  columns: {{duration: end - start}}
utilities:
  tdd: p.b_dur * alt.duration + p.b_late * (alt.start < chooser.end_previous) + p.b_free * tt.adjacent_before
availability:
  tdd: tt.fits
sequence: {{rounds: tour_num, timetable: person, carry: [start, end]}}
coefficients: coef.csv
"""

DATA = '''
import polars as pl

def build(world, year, **_):
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3], "worker": [1, 1, 0]}), year)
    world.add("tours", pl.DataFrame({"tour_id": [10, 11, 12, 20, 30, 31, 32],
                                     "kind": ["work", "work", "other", "work", "other", "other", "work"],
                                     "tour_num": [1, 2, 3, 1, 1, 2, 1]}), year)
    world.link("person", [10, 11, 12, 20, 30, 31, 32], [1, 1, 1, 2, 3, 3, 3], year)
'''


def make(tmp_path, kinds=("work", "other")):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [travel]\nbase_year: 2025\nseed: 3\ndata: data.py:build\n"
                                           "run: {base: [travel]}\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    steps = "".join(f"  - model: models/{k}_schedule.yaml\n" for k in kinds)
    (pkg / "package.yaml").write_text(f"package: travel\nsteps:\n{steps}")
    for k in kinds:
        (pkg / "models" / f"{k}_schedule.yaml").write_text(SCHEDULE.format(name=f"{k}_schedule", kind=k))
    (pkg / "models" / "coef.csv").write_text("name,index,value,note\nb_dur,*,0.4,\nb_late,*,-3.0,\nb_free,*,0.1,\n")
    return tmp_path


def chosen(cg, model):
    f = cg.log.frame.filter(pl.col("model") == model)
    alts = cg.model(next(s for _, s, m in cg.models() if m.name == model))[0].alternatives_table
    return f.select(pl.col("key").alias("tour_id"), pl.col("option").cast(pl.Int64).alias("tdd")).join(
        alts, on="tdd")


def test_rounds_fill_windows_across_steps(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    work, other = chosen(cg, "work_schedule"), chosen(cg, "other_schedule")
    assert sorted(work["tour_id"]) == [10, 11, 20, 32] and sorted(other["tour_id"]) == [12, 30, 31]
    person = {10: 1, 11: 1, 12: 1, 20: 2, 30: 3, 31: 3, 32: 3}
    both = pl.concat([work, other]).with_columns(person=pl.col("tour_id").replace_strict(person))
    for _, g in both.group_by("person"):                     # no hour is the middle of two tours
        busy = np.zeros(16, dtype=int)
        for s, e in zip(g["start"], g["end"]):
            busy[s + 1:e] += 1
        assert busy.max() <= 1
        spans = sorted(zip(g["start"], g["end"]))
        for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
            assert s2 >= e1                                   # later tours start where earlier ones end
    windows = cg._timetables[(2025, "persons", "tdd")]
    assert (windows.windows[windows.rows([2])] > 0).sum() > 0


def test_sequence_lints_clean(tmp_path):
    g = describe(make(tmp_path))
    assert not g.problems, g.problems
    assert any("in rounds by tour_num" in d for n in g.nodes.values() for d in n.detail)


def test_sequence_is_micro_only(tmp_path):
    cg = choicegraph.open(make(tmp_path, kinds=("work",)))
    with pytest.raises(SpecError, match="micro mode"):
        cg.run("travel", 2025, mode="fractional")


@pytest.mark.parametrize("seq, msg", [
    ({"rounds": "tour_num"}, "timetable"),
    ({"rounds": "tour_num", "timetable": "person", "carry": ["begin"]}, "not columns"),
    ({"rounds": "tour_num", "timetable": "person", "order": 1}, "unknown keys"),
])
def test_sequence_errors(seq, msg):
    raw = {"model": "s", "unit": "tours", "alternatives": ["tdd"], "utilities": {"tdd": "p.b * alt.start"},
           "alternatives_from": {"grid": {"start": "8..9", "end": "start..9"}}, "sequence": seq}
    with pytest.raises(SpecError, match=msg):
        parse_spec(raw)


def test_sequence_needs_alternatives_table():
    with pytest.raises(SpecError, match="alternatives table"):
        parse_spec({"model": "s", "unit": "tours", "alternatives": ["a", "b"],
                    "utilities": {"a": "p.b * chooser.x", "b": "0"},
                    "sequence": {"rounds": "tour_num", "timetable": "person"}})


# ---- joint tours, at-work subtours and kept times ---------------------------------
GROUP_ENTITIES = """
entities:
  households: {key: household_id, attrs: []}
  persons: {key: person_id, attrs: []}
  tours:   {key: tour_id, attrs: [kind, tour_num]}
links:
  household: {from: persons, to: households}
  person: {from: tours, to: persons}
  tour_household: {from: tours, to: households}
  participants: {from: tours, to: persons, many: true}
  parent_tour: {from: tours, to: tours}
"""

GROUP_SPEC = """
model: {name}
unit: tours
filter: chooser.kind == '{kind}'
alternatives: [tdd]
alternatives_from:
  grid: {{start: 8..14, end: start..14}}
  columns: {{duration: end - start}}
utilities:
  tdd: p.b_dur * alt.duration + p.b_free * tt.adjacent_before
availability:
  tdd: tt.fits
sequence: {seq}
coefficients: coef.csv
"""

GROUP_DATA = '''
import polars as pl

def build(world, year, **_):
    world.add("households", pl.DataFrame({"household_id": [1]}), year)
    world.add("persons", pl.DataFrame({"person_id": [1, 2]}), year)
    world.link("household", [1, 2], [1, 1], year)
    world.add("tours", pl.DataFrame({"tour_id": [10, 50, 60], "kind": ["work", "joint", "atwork"],
                                     "tour_num": [1, 1, 1]}), year)
    world.link("person", [10, 60], [1, 1], year)
    world.link("tour_household", [50], [1], year)
    world.link("participants", [50, 50], [1, 2], year)
    world.link("parent_tour", [60], [10], year)
'''

GROUP_STEPS = {
    "work": "{rounds: tour_num, timetable: person, keep: [start, end]}",
    "joint": "{rounds: tour_num, timetable: participants, previous_by: tour_household, keep: [start, end]}",
    "atwork": "{rounds: tour_num, timetable: parent_tour, inside: [start, end], keep: [start, end]}",
}


def make_group(tmp_path, kinds=("work", "joint", "atwork")):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [travel]\nbase_year: 2025\nseed: 5\ndata: data.py:build\n"
                                           "run: {base: [travel]}\n")
    (tmp_path / "data.py").write_text(GROUP_DATA)
    (pkg / "entities.yaml").write_text(GROUP_ENTITIES)
    (pkg / "package.yaml").write_text("package: travel\nsteps:\n" +
                                      "".join(f"  - model: models/{k}.yaml\n" for k in kinds))
    for k in kinds:
        (pkg / "models" / f"{k}.yaml").write_text(GROUP_SPEC.format(name=k, kind=k, seq=GROUP_STEPS[k]))
    (pkg / "models" / "coef.csv").write_text("name,index,value,note\nb_dur,*,0.6,\nb_free,*,0.1,\n")
    return tmp_path


def test_joint_tours_read_and_fill_every_participant(tmp_path):
    cg = choicegraph.open(make_group(tmp_path, kinds=("work", "joint")))
    cg.simulate()
    tours = cg.view("tours", 2025).sort("tour_id")
    (ws, we), (js, je) = [(r["start"], r["end"]) for r in tours.filter(pl.col("tour_id") < 60).iter_rows(named=True)]
    assert js >= we or je <= ws                         # the joint tour fits around person 1's work tour
    tt = cg._timetables[(2025, "persons", "tdd")]
    w1, w2 = (tt.windows[tt.rows([p])][0] for p in (1, 2))
    assert (w2 > 0).sum() > 0                           # person 2's windows were filled by the joint tour
    assert (w1 > 0).sum() > (w2 > 0).sum()              # person 1 has both tours


def test_atwork_subtours_stay_inside_the_parent(tmp_path):
    cg = choicegraph.open(make_group(tmp_path))
    cg.simulate()
    t = {r["tour_id"]: (r["start"], r["end"]) for r in cg.view("tours", 2025).iter_rows(named=True)}
    (ws, we), (ss, se) = t[10], t[60]
    assert ws <= ss and se <= we                        # only the work tour's span was free
    assert t[50][0] is not None                         # earlier kept times survive later keeps


def test_joint_tours_need_previous_by(tmp_path):
    GROUP_STEPS_BAD = dict(GROUP_STEPS, joint="{rounds: tour_num, timetable: participants}")
    root = make_group(tmp_path, kinds=("joint",))
    (root / "packages/travel/models/joint.yaml").write_text(
        GROUP_SPEC.format(name="joint", kind="joint", seq=GROUP_STEPS_BAD["joint"]))
    with pytest.raises(SpecError, match="previous_by"):
        choicegraph.open(root).simulate()


def test_inside_needs_two_columns():
    with pytest.raises(SpecError, match="start and end"):
        parse_spec({"model": "s", "unit": "tours", "alternatives": ["tdd"], "utilities": {"tdd": "p.b * alt.start"},
                    "alternatives_from": {"grid": {"start": "8..9", "end": "start..9"}},
                    "sequence": {"rounds": "r", "timetable": "parent_tour", "inside": ["start"]}})


def test_group_sequences_lint_clean(tmp_path):
    g = describe(make_group(tmp_path))
    assert not g.problems, g.problems
    details = [d for n in g.nodes.values() for d in n.detail]
    assert "keeps start, end" in details and "inside the parent_tour's start..end" in details
