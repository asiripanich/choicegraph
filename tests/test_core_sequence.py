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
