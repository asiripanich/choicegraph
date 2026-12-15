"""The choice log: records, views, queries, explain and storage."""

import numpy as np
import polars as pl
import pytest

from choicegraph.core.decl import Declarations, load_package
from choicegraph.core.log import ChoiceLog
from choicegraph.core.store import World


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "package.yaml").write_text("""package: p
entities:
  zones: {key: zone_id, attrs: [cbd]}
  buildings: {key: bldg_id, attrs: [rent], links: {zone: {to: zones, dated: true}}}
  firms: {key: firm_id}
  tours: {key: tour_id}
""")
    decl = Declarations()
    decl.add(load_package(root))
    w = World(decl)
    w.add("zones", pl.DataFrame({"zone_id": [1, 2], "cbd": [True, False]}), 2025)
    w.add("buildings", pl.DataFrame({"bldg_id": [10, 11, 12], "rent": [5.0, 4.0, 3.0]}), 2025)
    w.link("buildings.zone", [10, 11, 12], [1, 1, 2], 2025)
    return w


def _modes(log, year=2026, run="run", options=(0, 2, 2, 1), kind="micro", margin=None):
    n = len(options)
    reasons = pl.DataFrame(
        {
            "key": np.repeat(np.arange(1, n + 1), 2),
            "option": np.repeat(options, 2),
            "term": ["time", "cost"] * n,
            "value": [-1.0, 0.5] * n,
        }
    )
    log.record(
        run=run,
        year=year,
        model="tour_mode",
        chooser="tours",
        keys=np.arange(1, n + 1),
        options=options,
        prob=[0.5, 0.4, 0.6, 0.3],
        logsum=[0.1] * n,
        weight=[1.0] * n,
        labels=["car", "bus", "walk"],
        kind=kind,
        reasons=reasons,
        margin=margin,
    )


def test_view_decodes_labels(world):
    log = ChoiceLog(world)
    _modes(log)
    v = log.view("tour_mode", year=2026)
    assert v.columns == ["key", "tour_mode", "prob"]
    assert v["tour_mode"].to_list() == ["car", "walk", "walk", "bus"]
    s = log.where(model="tour_mode").shares().sort("label")
    assert s["label"].to_list() == ["bus", "car", "walk"] and s["share"].to_list() == [0.25, 0.25, 0.5]


def test_view_of_whole_number_alternatives_is_a_number_column(world):
    log = ChoiceLog(world)
    log.record(
        run="run",
        year=2026,
        model="cars",
        chooser="tours",
        keys=np.arange(1, 4),
        options=[2, 0, 1],
        prob=[0.5] * 3,
        logsum=[0.1] * 3,
        weight=[1.0] * 3,
        labels=["0", "1", "2"],
    )
    v = log.view("cars", year=2026)
    assert v["cars"].dtype == pl.Int64 and v["cars"].to_list() == [2, 0, 1]


def test_rerun_replaces_the_same_run_year_and_model(world):
    log = ChoiceLog(world)
    _modes(log)
    _modes(log, options=(1, 1, 1, 1))
    _modes(log, year=2027)
    assert log.frame.height == 8
    assert log.view("tour_mode", year=2026)["tour_mode"].to_list() == ["bus"] * 4
    with pytest.raises(ValueError, match="several years"):
        log.view("tour_mode")


def test_where_and_explain(world):
    log = ChoiceLog(world)
    _modes(log)
    q = log.where(model="tour_mode", year=2026, option="walk")
    assert q.frame["key"].to_list() == [2, 3]
    e = q.explain()
    assert e.count == 2
    assert e.text == (
        "2 tours chose walk; top reasons: time -1.0, cost +0.5\n  tour_id 2 chose walk (p 0.4)\n  tour_id 3 chose walk (p 0.6)"
    )
    one = log.where(model="tour_mode", year=2026, key=4).explain()
    assert one.text == "tour_id 4 chose bus (p 0.3); top reasons: time -1.0, cost +0.5"
    assert str(log.where(model="tour_mode").explain()).startswith("4 tours made the tour_mode choice")


def test_explain_says_how_far_ahead_an_error_term_choice_came(world):
    log = ChoiceLog(world)
    _modes(log, margin=[0.25, np.inf, np.nan, 1.5])  # one option only, then no margin
    assert log.frame["margin"].to_list() == [0.25, np.inf, None, 1.5]
    _modes(log, year=2027, margin=[0.139, 1005.4, 12.34, 1e-4])
    lines = log.where(model="tour_mode", year=2027, option="walk").explain().text.splitlines()[1:]
    assert lines == ["  tour_id 2 chose walk (p 0.4, ahead by 1,005)", "  tour_id 3 chose walk (p 0.6, ahead by 12.3)"]
    assert (
        log.where(model="tour_mode", year=2026, key=4)
        .explain()
        .text.startswith("tour_id 4 chose bus (p 0.3, ahead by 1.5);")
    )
    lines = log.where(model="tour_mode", year=2026, option="walk").explain().text.splitlines()[1:]
    assert lines == ["  tour_id 2 chose walk (p 0.4)", "  tour_id 3 chose walk (p 0.6)"]


def _tours(log, model, year=2026, reasons=None):
    log.record(
        run="run",
        year=year,
        model=model,
        chooser="tours",
        keys=[1],
        options=[0],
        prob=[0.5],
        logsum=[0.1],
        weight=[1.0],
        labels=["a", "b"],
        reasons=reasons,
    )


def test_explain_tells_a_model_without_reasons_from_reasons_not_kept(world, tmp_path):
    none_kept = pl.DataFrame(schema={"key": pl.Int64, "option": pl.Int64, "term": pl.String, "value": pl.Float64})
    log = ChoiceLog(world)
    log.stream_to(tmp_path / "log")
    _tours(log, "cdap")
    _tours(log, "mode", year=2025)  # a year whose step gave no reasons does not make it a model without them
    _tours(log, "mode", reasons=none_kept)
    for held in (log, ChoiceLog.load(tmp_path / "log")):
        text = held.where(model="cdap").explain().text
        name = "tour_id" if held is log else "key"  # a log read alone has no world to name the key
        assert text == f"{name} 1 chose a (p 0.5) (cdap does not record reasons)"
        assert (
            "no reasons were kept for these choices; rerun with --option log.reasons=all"
            in held.where(model="mode").explain().text
        )


def test_explain_shows_small_values_and_shortens_long_expressions(world):
    log = ChoiceLog(world)
    size = "log(1 + " + " + ".join(f"p.size_{i} * dest.jobs_{i}" for i in range(9)) + ")"
    name = "coef_alternative_specific_constant_for_one_out_stop[chooser.primary_purpose]"  # names stay whole
    terms = {name: 12.34, size: 0.5, "small": 0.0263, "tiny": -0.00012}
    why = pl.DataFrame({"key": 1, "option": 0, "term": list(terms), "value": list(terms.values())})
    _tours(log, "place", reasons=why)
    e = log.where(model="place").explain(top=4)
    short = "log(1 + p.size_0 * dest.jobs_0 + p.size_1 * dest.jobs_1 +..."
    assert e.text.endswith(f"top reasons: {name} +12.3, {short} +0.5, small +0.026, tiny -0.00012")
    assert size in e.terms["term"].to_list()


def test_chosen_attribute_reads_the_world_as_of_the_year(world):
    log = ChoiceLog(world)
    log.record(
        run="run",
        year=2026,
        model="firm_location",
        chooser="firms",
        keys=[1, 2, 3],
        options=[10, 11, 12],
        prob=[0.2, 0.3, 0.4],
        logsum=[0.0] * 3,
        weight=[1.0] * 3,
        alternatives="buildings",
    )
    assert log.where(model="firm_location", year=2026, chosen_zone=1).frame["key"].to_list() == [1, 2]
    world.link("buildings.zone", [11], [2], 2026)  # building 11 is in zone 2 from 2026
    assert log.where(model="firm_location", year=2026, chosen_zone=1).frame["key"].to_list() == [1]
    assert log.view("firm_location", year=2026)["firm_location"].to_list() == [10, 11, 12]


def test_fractional_rows_carry_weight_times_probability(world):
    log = ChoiceLog(world)
    log.record(
        run="run",
        year=2026,
        model="tour_mode",
        chooser="tours",
        keys=[1, 1, 1],
        options=[0, 1, 2],
        prob=[0.2, 0.3, 0.5],
        logsum=[0.4] * 3,
        weight=[20.0, 30.0, 50.0],
        labels=["car", "bus", "walk"],
        kind="fractional",
    )
    v = log.view("tour_mode", year=2026)
    assert v.columns == ["key", "tour_mode", "prob", "weight"]
    assert log.where(model="tour_mode", option="walk").explain().count == 50.0


def test_save_and_load(world, tmp_path):
    log = ChoiceLog(world)
    _modes(log)
    log.save(tmp_path / "log")
    again = ChoiceLog.load(tmp_path / "log")
    assert again.frame.equals(log.frame)
    assert again.reasons.equals(log.reasons)
    assert again.models == log.models


@pytest.fixture
def family(tmp_path):
    root = tmp_path / "f"
    root.mkdir()
    (root / "package.yaml").write_text("""package: f
entities:
  households: {key: hh_id}
  persons:
    key: person_id
    links: {household: {to: households, dated: true}}
    # no skims are loaded, as in a saved run: following links must not work this out
    derived: {km: "skim('dist', 'AM', person_id, person_id)"}
  tours: {key: tour_id, links: {person: {to: persons}}}
  firms: {key: firm_id}
""")
    decl = Declarations()
    decl.add(load_package(root))
    w = World(decl)
    w.add("households", pl.DataFrame({"hh_id": [1, 2]}), 2025)
    w.add("persons", pl.DataFrame({"person_id": [10, 11, 12]}), 2025)
    w.link("persons.household", [10, 11, 12], [1, 1, 2], 2025)
    w.link("persons.household", [11], [2], 2027)  # person 11 moves to household 2
    w.add("tours", pl.DataFrame({"tour_id": [100, 101, 102]}), 2025)
    w.link("tours.person", [100, 101, 102], [10, 11, 12], 2025)
    log = ChoiceLog(w)
    for year in (2026, 2027):
        for model, chooser, keys in (
            ("move", "households", [1, 2]),
            ("survival", "persons", [10, 11, 12]),
            ("tour_mode", "tours", [100, 101, 102]),
            ("firm_location", "firms", [7]),
        ):
            n = len(keys)
            log.record(
                run="run",
                year=year,
                model=model,
                chooser=chooser,
                keys=keys,
                options=[0] * n,
                prob=[0.25] * n,
                logsum=[0.0] * n,
                weight=[1.0] * n,
                labels=["a", "b"],
            )
    return log


def test_household_filter_follows_links_to_persons_and_tours(family):
    keys = {
        m: family.where(model=m, year=2026, household=1).frame["key"].to_list()
        for m in ("move", "survival", "tour_mode")
    }
    assert keys == {"move": [1], "survival": [10, 11], "tour_mode": [100, 101]}
    assert family.where(model="tour_mode", year=2027, household=1).frame["key"].to_list() == [100]  # 11 moved
    assert family.where(model="tour_mode", year=2026, households=[1, 2]).frame.height == 3  # entity name, a list
    text = family.where(model="tour_mode", household=1).explain().text
    assert text.splitlines()[1:] == [
        "  2026: tour_id 100 chose a (p 0.25)",
        "  2026: tour_id 101 chose a (p 0.25)",
        "  2027: tour_id 100 chose a (p 0.25)",
    ]


def test_household_filter_needs_choosers_that_link_to_households(family):
    with pytest.raises(ValueError, match="firm_location: its choosers \\(firms\\) do not link to households"):
        family.where(model="firm_location", household=1)
    with pytest.raises(KeyError, match="such as household"):
        family.where(model="move", parcel=1)


def test_explain_lists_each_choice_only_for_a_few(family):
    from choicegraph.core import log as log_module

    q = family.where(model="survival", year=2026)
    assert len(q.explain().text.splitlines()) == 4
    old, log_module.EACH = log_module.EACH, 2
    try:
        assert len(q.explain().text.splitlines()) == 1
    finally:
        log_module.EACH = old
