"""The choice log: records, views, queries, explain and storage."""

import numpy as np
import polars as pl
import pytest

from choicegraph.core.choices.choice import ChoiceResult, Tap, _logged_positions
from choicegraph.core.packages.decl import Declarations
from choicegraph.core.steps.package_files import load_package
from choicegraph.core.world.log import ChoiceLog
from choicegraph.core.world.store import World
from choicegraph.errors import SpecError


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "package.yaml").write_text("""package: p
entities:
  zones: {key: zone_id, attrs: [cbd]}
  buildings: {key: bldg_id, attrs: [rent], links: {zone: {to: zones}}}
  firms: {key: firm_id}
  tours: {key: tour_id}
""")
    decl = Declarations()
    decl.add(load_package(root))
    w = World(decl)
    w.add("zones", pl.DataFrame({"zone_id": [1, 2], "cbd": [True, False]}))
    w.add("buildings", pl.DataFrame({"bldg_id": [10, 11, 12], "rent": [5.0, 4.0, 3.0]}))
    w.link("buildings.zone", [10, 11, 12], [1, 1, 2])
    return w


def _modes(log, run="run", options=(0, 2, 2, 1), kind="micro", margin=None):
    n = len(options)
    reasons = pl.DataFrame(
        {
            "key": np.repeat(np.arange(1, n + 1), 2),
            "option": np.repeat(options, 2),
            "term": ["time", "cost"] * n,
            "value": [-1.0, 0.5] * n,
        }
    )
    log._record(
        ChoiceResult(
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
        ),
        run=run,
    )


def test_view_decodes_labels(world):
    log = ChoiceLog(world)
    _modes(log)
    v = log.view("tour_mode")
    assert v.columns == ["key", "tour_mode", "prob"]
    assert v["tour_mode"].to_list() == ["car", "walk", "walk", "bus"]
    s = log.where(model="tour_mode").shares().sort("label")
    assert s["label"].to_list() == ["bus", "car", "walk"] and s["share"].to_list() == [0.25, 0.25, 0.5]


def test_view_of_whole_number_alternatives_is_a_number_column(world):
    log = ChoiceLog(world)
    log._record(
        ChoiceResult(
            model="cars",
            chooser="tours",
            keys=np.arange(1, 4),
            options=[2, 0, 1],
            prob=[0.5] * 3,
            logsum=[0.1] * 3,
            weight=[1.0] * 3,
            labels=["0", "1", "2"],
            kind="micro",
        ),
        run="run",
    )
    v = log.view("cars")
    assert v["cars"].dtype == pl.Int64 and v["cars"].to_list() == [2, 0, 1]


def test_rerun_replaces_the_same_run_and_model(world):
    log = ChoiceLog(world)
    _modes(log)
    _modes(log, options=(1, 1, 1, 1))
    assert log.frame.height == 4
    assert log.view("tour_mode")["tour_mode"].to_list() == ["bus"] * 4
    _modes(log, run="other")
    assert log.frame.height == 8
    with pytest.raises(ValueError, match="several runs"):
        log.view("tour_mode")


def test_where_and_explain(world):
    log = ChoiceLog(world)
    _modes(log)
    q = log.where(model="tour_mode", option="walk")
    assert q.frame["key"].to_list() == [2, 3]
    e = q.explain()
    assert e.count == 2
    why = "\n\nCompared with the average option:\n  For it       cost\n  Against it   time"
    assert e.text == "2 tours took walk.\n  tour 2 took walk (40%)\n  tour 3 took walk (60%)" + why
    assert log.where(model="tour_mode", key=4).explain().text == "Tour 4 took bus (30%)." + why
    assert str(log.where(model="tour_mode").explain()).startswith("4 tours chose.\n")


def test_the_log_keeps_the_margin_an_error_term_choice_won_by(world):
    log = ChoiceLog(world)
    _modes(log, margin=[0.25, np.inf, np.nan, 1.5])  # one option only, then no margin
    assert log.frame["margin"].to_list() == [0.25, np.inf, None, 1.5]


def _tours(log, model, reasons=None):
    log._record(
        ChoiceResult(
            model=model,
            chooser="tours",
            keys=[1],
            options=[0],
            prob=[0.5],
            logsum=[0.1],
            weight=[1.0],
            labels=["a", "b"],
            reasons=reasons,
            kind="micro",
        ),
        run="run",
    )


def test_explain_tells_a_model_without_reasons_from_reasons_not_kept(world, tmp_path):
    none_kept = pl.DataFrame(schema={"key": pl.Int64, "option": pl.Int64, "term": pl.String, "value": pl.Float64})
    log = ChoiceLog(world)
    log._stream_to(tmp_path / "log")
    _tours(log, "cdap")
    _tours(log, "mode")  # a step that gave no reasons does not make it a model without them
    _tours(log, "mode", reasons=none_kept)
    for held in (log, ChoiceLog.load(tmp_path / "log")):
        text = held.where(model="cdap").explain().text
        name = "Tour" if held is log else "Key"  # a log read alone has no world to name the key
        assert text == f"{name} 1 took a (50%).\n\nNote: this kind of model keeps no reasons."
        assert "or run with --option save.reasons=all" in held.where(model="mode").explain().text


def test_explain_shortens_long_expressions(world):
    log = ChoiceLog(world)
    size = "log(1 + " + " + ".join(f"p.size_{i} * dest.jobs_{i}" for i in range(9)) + ")"
    name = "coef_alternative_specific_constant_for_one_out_stop[chooser.primary_purpose]"  # names stay whole
    terms = {name: 12.34, size: 0.5, "small": 0.0263, "tiny": -0.00012}
    why = pl.DataFrame({"key": 1, "option": 0, "term": list(terms), "value": list(terms.values())})
    _tours(log, "place", reasons=why)
    e = log.where(model="place").explain(top=4)
    short = "log(1 + p.size_0 * dest.jobs_0 + p.size_1 * dest.jobs_1 +..."
    assert e.text.endswith(f"  For it       {name}, {short}, small\n  Against it   tiny")
    assert size in e.terms["term"].to_list()


def test_chosen_attribute_reads_the_world_as_it_stands(world):
    log = ChoiceLog(world)
    log._record(
        ChoiceResult(
            model="firm_location",
            chooser="firms",
            keys=[1, 2, 3],
            options=[10, 11, 12],
            prob=[0.2, 0.3, 0.4],
            logsum=[0.0] * 3,
            weight=[1.0] * 3,
            alternatives="buildings",
            kind="micro",
        ),
        run="run",
    )
    assert log.where(model="firm_location", chosen_zone=1).frame["key"].to_list() == [1, 2]
    world.link("buildings.zone", [11], [2])  # building 11 is in zone 2
    assert log.where(model="firm_location", chosen_zone=1).frame["key"].to_list() == [1]
    assert log.view("firm_location")["firm_location"].to_list() == [10, 11, 12]


def test_fractional_rows_carry_weight_times_probability(world):
    log = ChoiceLog(world)
    log._record(
        ChoiceResult(
            model="tour_mode",
            chooser="tours",
            keys=[1, 1, 1],
            options=[0, 1, 2],
            prob=[0.2, 0.3, 0.5],
            logsum=[0.4] * 3,
            weight=[20.0, 30.0, 50.0],
            labels=["car", "bus", "walk"],
            kind="fractional",
        ),
        run="run",
    )
    v = log.view("tour_mode")
    assert v.columns == ["key", "tour_mode", "prob", "weight"]
    assert log.where(model="tour_mode", option="walk").explain().count == 50.0


def test_save_and_load(world, tmp_path):
    log = ChoiceLog(world)
    _modes(log)
    log._save(tmp_path / "log")
    again = ChoiceLog.load(tmp_path / "log")
    assert again.frame.equals(log.frame)
    assert again.reasons.equals(log.reasons)
    assert again.models == log.models


def test_the_logs_of_blocks_become_one(world, tmp_path):
    parts = [tmp_path / "shared", tmp_path / "a", tmp_path / "b"]
    for part, options in zip(parts, [(), (0, 2, 2, 1), (1, 1, 1, 1)]):
        log = ChoiceLog(world)
        log._stream_to(part)
        if options:
            _modes(log, options=options)
    ChoiceLog._merge(parts, tmp_path / "whole", tmp_path / "outputs", frozenset({"tours"}))
    whole = ChoiceLog.load(tmp_path / "whole", tmp_path / "outputs")
    assert whole.view("tour_mode")["tour_mode"].to_list() == ["car", "walk", "walk", *["bus"] * 5]
    assert whole.reasons.height == 16
    of_model = tmp_path / "whole" / "choices" / "iteration=0" / "model=tour_mode"
    assert [p.name for p in of_model.iterdir()] == ["part.parquet"]  # as in a run of one process
    assert not list(tmp_path.glob("[ab]/choices/**/*.parquet"))  # not on the disk twice
    assert not (tmp_path / "outputs").exists()  # no loop


@pytest.fixture
def family(tmp_path):
    root = tmp_path / "f"
    root.mkdir()
    (root / "package.yaml").write_text("""package: f
entities:
  households: {key: hh_id}
  persons:
    key: person_id
    links: {household: {to: households}}
    # no skims are loaded, as in a saved run: following links must not work this out
    derived: {km: "skim('dist', 'AM', person_id, person_id)"}
  tours: {key: tour_id, links: {person: {to: persons}}}
  firms: {key: firm_id}
""")
    decl = Declarations()
    decl.add(load_package(root))
    w = World(decl)
    w.add("households", pl.DataFrame({"hh_id": [1, 2]}))
    w.add("persons", pl.DataFrame({"person_id": [10, 11, 12]}))
    w.link("persons.household", [10, 11, 12], [1, 1, 2])
    w.add("tours", pl.DataFrame({"tour_id": [100, 101, 102]}))
    w.link("tours.person", [100, 101, 102], [10, 11, 12])
    log = ChoiceLog(w)
    for model, chooser, keys in (
        ("move", "households", [1, 2]),
        ("survival", "persons", [10, 11, 12]),
        ("tour_mode", "tours", [100, 101, 102]),
        ("firm_location", "firms", [7]),
    ):
        n = len(keys)
        log._record(
            ChoiceResult(
                model=model,
                chooser=chooser,
                keys=keys,
                options=[0] * n,
                prob=[0.25] * n,
                logsum=[0.0] * n,
                weight=[1.0] * n,
                labels=["a", "b"],
                kind="micro",
            ),
            run="run",
        )
    return log


def test_household_filter_follows_links_to_persons_and_tours(family):
    keys = {m: family.where(model=m, household=1).frame["key"].to_list() for m in ("move", "survival", "tour_mode")}
    assert keys == {"move": [1], "survival": [10, 11], "tour_mode": [100, 101]}
    assert family.where(model="tour_mode", households=[1, 2]).frame.height == 3  # entity name, a list
    text = family.where(model="tour_mode", household=1).explain().text
    assert text.splitlines()[1:3] == ["  tour 100 took a (25%)", "  tour 101 took a (25%)"]


def test_household_filter_needs_choosers_that_link_to_households(family):
    with pytest.raises(ValueError, match="firm_location: its choosers \\(firms\\) do not link to households"):
        family.where(model="firm_location", household=1)
    with pytest.raises(SpecError, match="such as household"):
        family.where(model="move", parcel=1)


def test_explain_lists_each_choice_only_for_a_few(family):
    from choicegraph.core.world import log as log_module

    q = family.where(model="survival")
    assert "\n  person 10 took a (25%)\n" in q.explain().text
    old, log_module.EACH = log_module.EACH, 2
    try:
        assert "person 10" not in q.explain().text
    finally:
        log_module.EACH = old


def test_a_logged_choice_is_found_among_a_choosers_own_alternatives():
    """Two choosers sampled other zones: 7 is the second alternative of one and the first of the other. The third has no
    choice in the log, and the fourth did not sample the zone it chose."""
    tap = Tap(logged=pl.DataFrame({"key": [1, 2, 4], "option": [7, 7, 9]}))
    ids, sampled = np.array([1, 2, 3, 4]), np.array([[5, 7], [7, 8], [7, 9], [5, 7]])
    assert _logged_positions(tap, ids, sampled).tolist() == [1, 0, -1, -1]
    assert _logged_positions(tap, ids, np.array([5, 7, 9])).tolist() == [1, 1, -1, 2]


def test_a_model_that_has_no_choices_is_refused_with_the_nearest(world):
    log = ChoiceLog(world)
    with pytest.raises(SpecError, match="no model called 'tour_mode' has choices in the log; it has none"):
        log.choices("tour_mode")
    _modes(log)
    assert log.choices("tour_mode").height == 4
    for read in (log.choices, lambda name: log.where(model=name)):
        with pytest.raises(
            SpecError, match="no model called 'tour_mod' has choices in the log; did you mean 'tour_mode'"
        ):
            read("tour_mod")
