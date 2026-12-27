"""An availability: that a missing value decides stops the run. NumPy takes a missing number as true on its own and as
false in a comparison, so before, the alternative was open or closed by the way the rule was written."""

from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph import spec_tree
from choicegraph.data import DataContext
from choicegraph.engine import SAMPLE_KEY, compile_model
from choicegraph.evaluator import Evaluator
from choicegraph.no_alternative import BlankAvailability, BlankUtilities, blank_availability
from choicegraph.rng import RandomStreams
from choicegraph.spec import parse_spec
from choicegraph.spec_files import load_spec
from toy_data import build_context
from toy_models import PLACE_OD, place_spec

PROJECTS = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects"
DIST, COEFS = "p.b_dist * od.dist", {"b_dist": -0.3}


def bind(rule, links=(), **more):
    """Two tours, the second with every column blank, and alternative b under the rule."""
    tours = pl.DataFrame(
        {
            "tour_id": [1, 2],
            "x": [1.0, None],
            "n": pl.Series([1, None], dtype=pl.Int64),
            "flag": pl.Series([True, None], dtype=pl.Boolean),
            "text": ["yes", None],
            "work_zone": pl.Series([7, None], dtype=pl.Int64),
            "has_x": [True, False],
        }
    )
    raw = {"model": "m", "unit": "tours", "alternatives": ["a", "b"], "utilities": ["p.k * 1"]}
    ctx = DataContext({"tours": tours}, {"tours": "tour_id"}, {}, links=frozenset(links))
    return compile_model(parse_spec({**raw, "availability": {"b": rule}}), {"k": 1.0}).bind(ctx, **more)


@pytest.mark.parametrize(
    "rule",
    [
        "chooser.x",
        "chooser.x > 0",
        "not (chooser.x > 0)",
        "chooser.n == 1",
        "chooser.flag",
        "not chooser.flag",
        "chooser.text == 'yes'",
        "chooser.n in [1, 2]",
        "where(chooser.x > 0, True, False)",
        "chooser.x + 1 > 0",
        "min(chooser.x, 3) > 0",
        "chooser.has_x or chooser.x > 0",
        "chooser.work_zone > 0",
    ],
)
def test_a_missing_value_that_decides_stops_and_is_named(rule):
    with pytest.raises(BlankAvailability, match=r"m: 1 choosers have an availability .* ids \[2\]") as e:
        bind(rule)
    column = next(c for c in ("work_zone", "has_x or chooser.x", "x", "n", "flag", "text") if f"chooser.{c}" in rule)
    assert f"(b) reads tours.{column.split('.')[-1]}, empty for 1" in str(e.value)
    assert isinstance(e.value, BlankUtilities)  # so allow_zero_probs does not leave the chooser out


@pytest.mark.parametrize(
    "rule, open_",
    [
        ("chooser.has_x and chooser.x > 0", False),
        ("not chooser.has_x or chooser.x > 0", True),
        ("isnull(chooser.x) or chooser.x > 0", True),
        ("not isnull(chooser.x) and chooser.x > 0", False),
        ("isnull(chooser.text) or chooser.text == 'yes'", True),  # a column of text too
        ("not isnull(chooser.text) and chooser.text == 'yes'", False),
        ("where(chooser.has_x, chooser.x, 2) > 1", True),
    ],
)
def test_a_missing_value_that_does_not_decide_is_fine(rule, open_):
    assert bind(rule).avail[1, 1] == open_


def test_an_empty_link_means_there_is_none():
    links = ["work_zone"]
    assert bind("chooser.work_zone > 0", links).avail[:, 1].tolist() == [True, False]
    assert bind("not (chooser.work_zone > 0)", links).avail[:, 1].tolist() == [False, True]
    with pytest.raises(BlankAvailability):  # on its own it would count as true
        bind("chooser.work_zone", links)


def test_a_rule_is_looked_through_once_and_what_is_a_link_at_each_bind(monkeypatch):
    """A run binds a mode choice of hundreds of rules for every chunk: the walk through them was 3% of it."""
    walked, look = [], spec_tree.values_read_in
    monkeypatch.setattr(spec_tree, "values_read_in", lambda tree: walked.append(tree) or look(tree))
    tours = pl.DataFrame({"tour_id": [1], "zone": pl.Series([None], dtype=pl.Int64)})
    raw = {"model": "m", "unit": "tours", "alternatives": ["a", "b"], "utilities": ["p.k * 1"]}
    m = compile_model(parse_spec({**raw, "availability": {"b": "chooser.zone > 0"}}), {"k": 1.0})
    links = DataContext({"tours": tours}, {"tours": "tour_id"}, {}, links=frozenset({"zone"}))
    assert not m.bind(links).avail[0, 1]
    with pytest.raises(BlankAvailability):
        m.bind(DataContext({"tours": tours}, {"tours": "tour_id"}, {}))
    assert not m.bind(links).avail[0, 1]
    assert walked == [m.spec.alternatives[1].available.tree]


def test_a_rule_that_no_missing_value_decides_is_not_worked_out_twice(monkeypatch):
    """Nearly none decides in a run. The utilities work each rule out, and the check has no need to do it as well."""
    rules = {
        "b": "chooser.has_x and chooser.x > 0",  # x is missing where has_x says so
        "c": "isnull(chooser.x) or chooser.y == 1",
        "d": "where(chooser.y == 2, isnull(chooser.x), True)",
    }
    tours = pl.DataFrame({"tour_id": [1, 2], "x": [1.0, None], "y": [1, 2], "has_x": [True, False]})
    raw = {"model": "m", "unit": "tours", "alternatives": ["a", *rules], "utilities": ["p.k * 1"]}
    ctx = DataContext({"tours": tours}, {"tours": "tour_id"}, {})
    bound = compile_model(parse_spec({**raw, "availability": rules}), {"k": 1.0}).bind(ctx)
    worked_out, real = [], Evaluator.eval
    monkeypatch.setattr(
        Evaluator, "eval", lambda self, n, *a: worked_out.append(spec_tree.unparse(n)) or real(self, n, *a)
    )
    assert blank_availability(bound) is None
    assert worked_out.count("chooser.x > 0") == 1 and "chooser.y" not in worked_out


def test_a_bind_that_goes_on_past_it_keeps_the_stop():
    assert isinstance(bind("chooser.x > 0", skip_stranded=True).stranded_error, BlankAvailability)


@pytest.fixture(scope="module")
def city():
    ctx = build_context(n_tours=400)
    seats = pl.Series([None if i == 2 else 5.0 for i in range(ctx.table("zones").height)])
    ctx = ctx.with_table("zones", ctx.table("zones").with_columns(seats=seats))
    limit = pl.Series([None if i % 40 == 3 else 99.0 for i in range(400)])
    return ctx.with_table("tours", ctx.table("tours").with_columns(limit=limit))


def zone_model(name, rule):
    raw = {"model": name, "unit": "tours", "od": PLACE_OD, "alternatives_from": "zones", "alternatives": ["zone"]}
    return {**raw, "utilities": [DIST], "availability": {"zone": rule}}


@pytest.mark.parametrize("cells", [0, 10**9])  # the compiled kernels, then NumPy
@pytest.mark.parametrize("method", [None, "replacement", "poisson"])
@pytest.mark.parametrize("rule, reads", [("dest.seats > 0", "dest.seats"), ("od.dist < chooser.limit", "limit")])
def test_a_zone_model_and_its_sample_model_stop_too(city, monkeypatch, method, cells, rule, reads):
    monkeypatch.setattr("choicegraph.engine.UTILITY_KERNEL_MIN_CELLS", cells)
    if method is None:
        model = compile_model(parse_spec(zone_model("place", rule)), COEFS)
    else:
        raw = zone_model("place_sample", rule)
        model = compile_model(
            place_spec([DIST], sample=4, method=method), COEFS, {SAMPLE_KEY: compile_model(parse_spec(raw), COEFS)}
        )
    with pytest.raises(BlankAvailability, match=reads):
        model.bind(city, draws=RandomStreams(1).step("s"), terms=False)


@pytest.mark.parametrize("rule, reads", [("dest.seats > 0", "dest.seats"), ("od.dist < chooser.limit", "limit")])
def test_a_logsum_kernel_stops_too(city, rule, reads):
    od = {**PLACE_OD, "dest": "chooser.dest_zone"}
    raw = {"model": "mode", "unit": "tours", "od": od, "alternatives": ["a", "b"], "utilities": [DIST]}
    model = compile_model(parse_spec({**raw, "availability": {"b": rule}}), COEFS)
    tours, zones = city.table("tours"), city.table("zones")[city.id_column("zones")].to_numpy()
    row, zone = np.repeat(np.arange(tours.height), len(zones)), np.tile(np.arange(len(zones)), tours.height)
    with pytest.raises(BlankAvailability, match=reads):
        model.kernel_logsums(city, tours, row, zones, zone)


def test_a_worker_with_no_telecommute_frequency_may_telecommute_in_the_sandag_starter():
    """Who works at home is asked no frequency: commuting is closed to them, so telecommuting must be open."""
    persons = pl.DataFrame(
        {
            "person_id": [1, 2, 3],
            "is_worker": True,
            "work_from_home": [True, False, False],
            "telecommute_frequency": [None, "No_Telecommute", "4_days_week"],
        }
    )
    model = compile_model(load_spec(PROJECTS / "sandag" / "packages/activitysim/models/telecommute_status.yaml"))
    bound = model.bind(DataContext({"persons": persons}, {"persons": "person_id"}, {}))
    assert bound.avail.tolist() == [[True, False], [False, True], [True, True]]
