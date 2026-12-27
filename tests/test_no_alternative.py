"""A chooser with no available alternative: the error names each clause of the availability."""

import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from choicegraph import DataError
from choicegraph.data import DataContext
from choicegraph.engine import SAMPLE_KEY, compile_model
from choicegraph.no_alternative import BlankUtilities, NoAlternative, clauses
from choicegraph.rng import RandomStreams
from choicegraph.spec import parse_spec
from choicegraph.spec_tree import unparse
from projects import write_project
from toy_data import build_context
from toy_models import PLACE, PLACE_OD


def named():
    return parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": ["a", "b"],
            "utilities": ["p.k * 1"],
            "availability": {"a": "hh.cars > 99 and hh.cars >= 0", "b": "hh.cars >= 0 and hh.cars < 0"},
        }
    )


def test_each_clause_alone_and_the_others_together():
    ctx = build_context(n_tours=40)
    with pytest.raises(NoAlternative, match=r"m: 40 choosers have no available alternative, e\.g\. ids \[") as e:
        compile_model(named(), {"k": 1.0}).bind(ctx)
    rows = e.value.rows
    assert isinstance(e.value, DataError)
    got = {
        (r["alternative"], r["clause"]): (r["leaves"], r["others_leave"])
        for r in rows.unique(["alternative", "clause"]).iter_rows(named=True)
    }
    # a clause on one alternative leaves the other one, and the rest of that alternative's clauses decide the same
    assert got[("a", "hh.cars > 99")] == (1, 1)  # without it, a would be available
    assert got[("a", "hh.cars >= 0")] == (2, 0)
    assert got[("b", "hh.cars < 0")] == (1, 1)
    assert rows["id"].n_unique() == 40
    assert "hh.cars > 99 (a) leaves 1 of 2" in str(e.value)


def test_a_clause_whose_removal_would_leave_alternatives():
    ctx = build_context(n_tours=40)
    spec = parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": ["a", "b"],
            "utilities": ["p.k * 1"],
            "availability": {"a": "hh.cars > 99", "b": "hh.cars >= 0"},
        }
    )
    compile_model(spec, {"k": 1.0}).bind(ctx)  # b is available to everyone
    spec = parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": ["a"],
            "utilities": ["p.k * 1"],
            "availability": {"a": "hh.cars >= 0 and hh.cars > 99"},
        }
    )
    with pytest.raises(NoAlternative) as e:
        compile_model(spec, {"k": 1.0}).bind(ctx)
    rows = e.value.rows.filter(pl.col("id") == e.value.ids[0])
    assert dict(zip(rows["clause"], rows["others_leave"], strict=True)) == {"hh.cars >= 0": 0, "hh.cars > 99": 1}


def test_template_alternatives_count_over_the_alternatives_table():
    alts = pl.DataFrame({"alt": [1, 2, 3, 4], "size": [1, 2, 3, 4]})
    people = pl.DataFrame({"pid": [1, 2], "age": [5, 50]})
    ctx = DataContext({"people": people, "alts": alts}, {"people": "pid", "alts": "alt"})
    spec = parse_spec(
        {
            "model": "m",
            "unit": "people",
            "alternatives_from": "alts",
            "alternatives": ["alt"],
            "utilities": ["alt.size"],
            "availability": {"alt": "alt.size > chooser.age and chooser.age > 0"},
        }
    )
    empty = pl.DataFrame({"name": [], "value": []}, schema={"name": pl.String, "value": pl.Float64})
    with pytest.raises(NoAlternative) as e:
        compile_model(spec, empty).bind(ctx)
    assert e.value.ids.tolist() == [1, 2]
    one = e.value.rows.filter(pl.col("id") == 2)
    assert dict(zip(one["clause"], one["leaves"], strict=True)) == {"alt.size > chooser.age": 0, "chooser.age > 0": 4}
    assert dict(zip(one["clause"], one["others_leave"], strict=True)) == {
        "alt.size > chooser.age": 4,
        "chooser.age > 0": 0,
    }
    assert "alt.size > chooser.age leaves 0 of 4; the other clauses together leave 4" in str(e.value)


def test_clauses_flatten_nested_and():
    import ast

    tree = ast.parse("a and (b and c) and not (d or e)", mode="eval").body
    assert [ast.unparse(c) for c in clauses(tree)] == ["a", "b", "c", "not (d or e)"]


def test_a_run_that_stops_names_the_households_and_writes_every_row(tmp_path):
    import choicegraph
    from no_alt_project import make

    proj = make(tmp_path / "p")
    cg = choicegraph.open(proj)
    with pytest.raises(NoAlternative) as e:
        cg.simulate()
    text = str(e.value)
    assert "choose: 2 choosers have no available alternative, e.g. ids [3, 7] (households 3, 7)" in text
    assert "chooser.bad == 0 (a) leaves 1 of 2; the other clauses together leave 1" in text
    path = Path(text.split("every row and clause: ")[1].strip())
    assert path.name == "choose.parquet" and path.parent.name == "no_alternative"
    rows = pl.read_parquet(path)
    assert sorted(rows["tours"].unique().to_list()) == [3, 7] and sorted(rows["household"].unique().to_list()) == [3, 7]
    assert {"clause", "alternative", "leaves", "others_leave", "of"} <= set(rows.columns)


def run_skipping(tmp_path, limit):
    import choicegraph
    from no_alt_project import make

    cg = choicegraph.open(make(tmp_path / "p", f"skip_failed_households: {limit}\n"))
    cg.simulate()
    return cg


def test_skipped_households_leave_every_table_and_are_written_out(tmp_path):
    cg = run_skipping(tmp_path, 2)
    assert sorted(cg.view("tours")["tour_id"].to_list()) == [1, 2, 4, 5, 6, 8, 9, 10]
    assert sorted(cg.view("households")["hh_id"].to_list()) == [1, 2, 4, 5, 6, 8, 9, 10]
    assert sorted(cg.view("persons")["person_id"].to_list()) == [1, 2, 4, 5, 6, 8, 9, 10]
    # the second step ran without them, and nobody's choice was made for them
    assert cg.log.choices("choose").height == 8 and cg.log.choices("after").height == 8
    out = pl.read_parquet(cg.run_dir / "outputs" / "skipped_households.parquet").sort("household")
    assert out["household"].to_list() == [3, 7] and set(out["model"]) == {"choose"}
    assert out["chooser"].to_list() == [3, 7]
    assert "chooser.bad == 0" in out["diagnosis"][0]
    assert '--sample "[3]"' in out["rerun"][0] and "save.reasons" in out["rerun"][0]
    assert cg._skip.summary() == {"households": 2, "share": 0.2, "total": 10.0}


PEOPLE = """entities:
  households: {key: household_id}
  persons: {key: person_id, links: {household: {to: households}}}
  tours: {key: tour_id, links: {person: {to: persons}}}
  trips: {key: trip_id, attrs: [bad], links: {person: {to: persons, missing: ok}, tour: {to: tours}}}
"""

TRIPS = """import polars as pl


def build(world, households=None, **_):
    keys = [1, 2, 3, 4]
    world.add("households", pl.DataFrame({"household_id": keys}))
    world.add_rows("persons", pl.DataFrame({"person_id": keys}), {"household": keys})
    world.add_rows("tours", pl.DataFrame({"tour_id": keys}), {"person": keys})
    trips = pl.DataFrame({"trip_id": keys, "bad": [0, 0, 1, 0]})
    world.add_rows("trips", trips, {"person": [1, None, None, None], "tour": keys})
"""

TRIP_MODE = """model: mode
unit: trips
coefficients: mode.csv
alternatives: [a, b]
availability: {a: chooser.bad == 0, b: chooser.bad == 0}
utilities:
  - p.asc[alt]
"""


def test_a_trip_that_names_its_tour_alone_goes_with_the_tours_household(tmp_path):
    """When the household is skipped, and when its reasons are kept."""
    import choicegraph

    models = {"mode.yaml": TRIP_MODE, "mode.csv": "name,index,value,a,b\nasc,,,0,1\n"}
    more = "skip_failed_households: 1\nsave: {reasons: {households: [2]}}\n"
    step = "  - model: models/mode.yaml\n"
    cg = choicegraph.open(write_project(tmp_path / "p", TRIPS, PEOPLE, step, models, project=more))
    cg.simulate()
    assert set(cg._skip.households) == {3} and cg.view("trips")["trip_id"].to_list() == [1, 2, 4]
    assert set(cg.log.reasons["key"]) == {2}


def test_a_share_is_of_the_households(tmp_path):
    assert run_skipping(tmp_path / "a", "20%")._skip.skipped == 2
    with pytest.raises(NoAlternative, match=r"over skip_failed_households: 10% \(1\)"):
        run_skipping(tmp_path / "b", "10%")


@pytest.mark.parametrize("weights, share", [([20.0] * 10, 0.2), ([1, 1, 9, 1, 1, 1, 1, 1, 1, 3], 0.5)])
def test_a_share_is_of_the_weight_of_the_households(tmp_path, weights, share):
    """The household weights of an expanded survey: tours 3 and 7 leave out as much as those two weigh."""
    import choicegraph
    from no_alt_project import DATA, ENTITIES, make

    def run(name, limit):
        project = make(tmp_path / name, f"skip_failed_households: {limit}\n")
        data = DATA.replace('"size": [1] * n}', f'"size": [1] * n, "weight": {weights}}}')
        (project / "data.py").write_text(data)
        entities = ENTITIES.replace("attrs: [size]}", "attrs: [size], weight: true}")
        (project / "packages" / "t" / "entities.yaml").write_text(entities)
        cg = choicegraph.open(project)
        cg.run_until("after", save=tmp_path / name / "ck")
        return cg._skip.summary(), choicegraph.resume(tmp_path / name / "ck")._skip.summary()

    said = {"households": 2, "share": share, "total": sum(weights)}
    assert run("enough", f"{share:.0%}") == (said, said) == run("count", 2)
    over = rf"take the skipped households to {sum(weights) * share:g} by weight, over skip_failed_households: {share - 0.01:.0%} \("
    with pytest.raises(NoAlternative, match=over):
        run("over", f"{share - 0.01:.0%}")


def test_more_than_the_count_stops_with_the_diagnosis(tmp_path):
    with pytest.raises(NoAlternative) as e:
        run_skipping(tmp_path, 1)
    text = str(e.value)
    assert "choose: 2 choosers have no available alternative" in text and "households 3, 7" in text
    assert "over skip_failed_households: 1 (1)" in text and str(Path("no_alternative/choose.parquet")) in text


@pytest.mark.parametrize(
    "skip, zero, said", [(5, "", "skip_failed_households does"), (0, "true", "allow_zero_probs does")]
)
def test_a_model_behind_a_logsum_stops_a_run_that_skips_households_and_the_error_says_so(tmp_path, skip, zero, said):
    import choicegraph
    from no_alt_project import make

    root = make(tmp_path, f"skip_failed_households: {skip or 'none'}\n")
    package = root / "packages" / "t"
    (package / "package.yaml").write_text("package: t\nsteps:\n  - model: models/after.yaml\n")
    (package / "models" / "after.yaml").write_text(
        "model: after\nunit: tours\nalternatives: [a, b]\nlogsums: {first: choose.yaml}\n"
        f"utilities: [logsum.first]\nallow_zero_probs: {zero or 'false'}\n"
    )
    with pytest.raises(NoAlternative, match="first: 2 choosers have no available alternative") as e:
        choicegraph.open(root).simulate()
    assert f"{said} not reach into the model behind logsum.first, which after reads, so the run stops" in str(e.value)


def test_the_default_is_to_stop(tmp_path):
    import choicegraph
    from no_alt_project import make

    with pytest.raises(NoAlternative):
        choicegraph.open(make(tmp_path / "p")).simulate()
    with pytest.raises(NoAlternative):
        choicegraph.open(make(tmp_path / "q", "skip_failed_households: none\n")).simulate()


def test_the_limit_is_read_as_a_count_a_share_or_none():
    from choicegraph.core.choices.skip import NONE, SkipLimit, parse_skip_limit

    assert parse_skip_limit(None, "w") == NONE and parse_skip_limit("none", "w") == NONE
    assert parse_skip_limit(10, "w") == SkipLimit(count=10) and parse_skip_limit("10", "w") == SkipLimit(count=10)
    assert parse_skip_limit("0.01%", "w") == SkipLimit(share=0.0001)
    for bad in (0, -1, "0%", "101%", "many", True, 1.5):
        with pytest.raises(Exception, match="skip_failed_households"):
            parse_skip_limit(bad, "w")


def test_chunks_and_loops_keep_the_households_out(tmp_path):
    import choicegraph
    from no_alt_project import make

    # one chooser to a chunk: the second bad household is found in a later chunk
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "local.yaml").write_text("chunk_mb: 0.0001\n")
    cg = choicegraph.open(make(tmp_path / "a", "skip_failed_households: 2\n"))
    cg.simulate()
    assert cg._skip.skipped == 2 and cg.view("tours").height == 8
    with pytest.raises(NoAlternative, match="over skip_failed_households: 1"):
        choicegraph.open(make(tmp_path / "b", "skip_failed_households: 1\n")).simulate()
    # a loop starts its second iteration from the tables before the loop: the households stay out
    cg = choicegraph.open(make(tmp_path / "c", "skip_failed_households: 2\n", loop=True))
    cg.simulate()
    assert cg._skip.skipped == 2 and cg.view("tours").height == 8
    assert cg.log.choices("after").height == 8


def test_reasons_of_the_first_of_many_are_not_said_to_be_of_all():
    rows = pl.DataFrame({"id": [1, 2], "term": "p.b * chooser.x", "alternative": "", "reads": "tours.x"})
    said = BlankUtilities("m", "tours", np.array([1, 1, 2, 3, 4]), rows).describe(path="here.parquet")
    assert "m: 4 choosers have blank utilities (NaN), e.g. ids [1, 2, 3, 4]; of 2 of them:\n" in said
    assert "empty for 2\n  their rows: here.parquet" in said


@pytest.mark.parametrize("limit, enough", [(3, True), ("30%", True), (2, False), ("20%", False)])
def test_a_run_that_carries_on_from_a_checkpoint_counts_the_households_skipped_before_it(tmp_path, limit, enough):
    import choicegraph
    from no_alt_project import make

    project = make(tmp_path / "p", f"skip_failed_households: {limit}\n")
    after = project / "packages" / "t" / "models" / "after.yaml"  # the second step leaves tour 5 nothing
    after.write_text(after.read_text().replace("chooser.bad == 0", "chooser.tour_id != 5"))
    whole = choicegraph.open(project)
    choicegraph.open(project).run_until("after", save=tmp_path / "ck")
    rest = choicegraph.resume(tmp_path / "ck")
    if not enough:
        for go in (whole.simulate, rest.finish):
            with pytest.raises(NoAlternative, match="take the skipped households to 3, over skip_failed_households"):
                go()
        return
    whole.simulate()
    whole.save(tmp_path / "whole")
    rest.finish().save(tmp_path / "rest")
    said = [json.loads((tmp_path / run / "run.json").read_text())["skipped"] for run in ("whole", "rest")]
    assert said[0] == said[1] == {"households": 3, "share": 0.3, "total": 10.0}
    lists = [pl.read_parquet(tmp_path / run / "outputs" / "skipped_households.parquet") for run in ("whole", "rest")]
    assert lists[0].equals(lists[1]) and lists[0]["model"].to_list() == ["choose", "choose", "after"]


def test_a_rule_is_counted_over_the_places_that_a_chooser_drew():
    """The sample draws from half of the zones and the rule closes those: that it leaves the others open is no help."""
    ctx = build_context(n_tours=40)
    raw = {"model": "place", "unit": "tours", "od": PLACE_OD, "alternatives_from": "zones", "alternatives": ["zone"]}
    raw |= {"utilities": PLACE, "sample": {"size": 4, "spec": "place_sample.yaml"}}
    raw |= {"availability": {"zone": "alt.zone_id <= 104"}}
    near = {**raw, "model": "place_sample", "availability": {"zone": "alt.zone_id > 104"}}
    del near["sample"]
    model = compile_model(
        parse_spec(raw), {"b_dist": -0.3}, {SAMPLE_KEY: compile_model(parse_spec(near), {"b_dist": -0.3})}
    )
    with pytest.raises(NoAlternative) as e:
        model.bind(ctx, draws=RandomStreams(1).step("s"))
    assert set(e.value.rows["leaves"]) == {0} and max(e.value.rows["of"]) <= 4 > min(e.value.rows["of"])


def test_a_term_or_a_rule_that_takes_text_for_a_number_is_named():
    ctx = build_context(n_tours=40)
    raw = {"model": "m", "unit": "tours", "alternatives": ["a", "b"], "utilities": ["p.k * chooser.purpose"]}
    with pytest.raises(DataError, match=r"m: the term .*chooser\.purpose.* takes text for a number: .* holds text"):
        compile_model(parse_spec(raw), {"k": 1.0}).bind(ctx)
    raw |= {"utilities": ["p.k * 1"], "availability": {"b": "chooser.purpose > 0"}}
    with pytest.raises(DataError, match="m: the availability of b takes text for a number"):
        compile_model(parse_spec(raw), {"k": 1.0}).bind(ctx)


def test_an_expression_is_shown_as_the_spec_writes_it():
    """A constant as c.name, and a quoted text as it is, whatever it looks like."""
    text = "(chooser.x == 'p.c.x') * (chooser.y > c.old)"
    raw = {"model": "m", "unit": "tours", "alternatives": ["a"], "utilities": [f"p.k * {text}"]}
    shown = " ".join(unparse(term.expr.tree) for term in parse_spec(raw).alternatives[0].terms)
    assert "'p.c.x'" in shown and "c.old" in shown and "p.c.old" not in shown
