"""A call on a sequence without a timetable (vehicle type): each round's prepare: sees the rounds before it."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.steps.call import ModelCall
from choicegraph.errors import DataError
from choicegraph.testing import LOG_DIGITS
from sequence_project import make_vehicles

COEFS = "name,index,value,note\nb_van,*,0.5,\nb_second_van,*,1.0,\n"  # a real chance for both kinds


def project(tmp_path, table):
    root = make_vehicles(tmp_path, table=table)
    (root / "packages" / "cars" / "models" / "coef.csv").write_text(COEFS)
    cg = choicegraph.open(root)
    cg.simulate()
    return cg


@pytest.fixture(params=[False, True], ids=["grid", "table"])
def done(request, tmp_path):
    return project(tmp_path, request.param)


def logged(cg):
    return cg.log.choices("vehicle_kind").select("key", "option", "prob").sort("key")


def probabilities(m):
    return m.probabilities().rename({"alternative": "option"})


def test_the_probability_of_each_logged_choice_is_the_one_the_run_logged(done):
    got = logged(done).join(probabilities(done.model("vehicle_kind")), on=["key", "option"], suffix="_call")
    assert got.height == 6
    assert got["prob"].max() < 1 - 1e-6  # no choice was certain, so the check means something
    assert np.allclose(got["prob"], got["prob_call"], rtol=0, atol=LOG_DIGITS)


def test_a_call_leaves_no_trace(done):
    p = done
    frames = dict(p.world._rows)
    made = {name: p._held.stamp(name) for name in ("vehicles", "households")}
    vehicles = p.view("vehicles").sort("vehicle_id")
    households = p.view("households").sort("household_id")
    rows = p.log.frame.height
    m = done.model("vehicle_kind")
    first = m.probabilities()
    m.shares()
    assert m.probabilities().equals(first)
    assert p.view("vehicles").sort("vehicle_id").equals(vehicles)
    assert p.view("households").sort("household_id").equals(households)
    assert p.world._rows.keys() == frames.keys() and all(p.world._rows[n] is df for n, df in frames.items())
    assert all(is_ is was for name in made for is_, was in zip(p._held.stamp(name), made[name]))
    assert p.log.frame.height == rows


def test_the_runs_history_stands_when_the_coefficients_change(done):
    # each vehicle has its utilities computed with the household's vehicles chosen before it as the run logged them
    kinds = logged(done).with_columns(kind=(pl.col("option") == pl.col("option").max()).cast(pl.Int64))
    hh = {10: 1, 11: 1, 20: 2, 30: 3, 31: 3, 32: 3}
    van, expected = {}, {}
    for key, kind in zip(kinds["key"].to_list(), kinds["kind"].to_list()):
        expected[key] = 1 / (1 + np.exp(-(0.2 - 1.5 * van.get(hh[key], 0))))  # P(kind 1) under the new coefficients
        van[hh[key]] = van.get(hh[key], 0) or kind
    m = done.model("vehicle_kind").with_coefficients({"b_van": 0.2, "b_second_van": 1.5})
    got = probabilities(m)
    top = got["option"].max()
    p1 = dict(zip(*got.filter(pl.col("option") == top).select("key", "prob").to_dict(as_series=False).values()))
    assert p1 == pytest.approx(expected, abs=1e-12)
    # the run's own tables are as the run left them
    assert done.view("vehicles").sort("vehicle_id")["kind"].is_not_null().all()


def test_a_call_before_the_step_has_run_is_refused_with_what_to_do(tmp_path):
    cg = choicegraph.open(make_vehicles(tmp_path / "again"))
    cg.run_until("vehicle_kind")
    with pytest.raises(DataError, match="Run it past the step, or open a finished run"):
        cg.model("vehicle_kind").probabilities()
    cg.finish()
    assert cg.model("vehicle_kind").probabilities().height > 0


def test_tiny_chunks_give_the_same_results(tmp_path, done):
    from choicegraph.core.choices.chunks import chunked

    first = probabilities(done.model("vehicle_kind")).sort("key", "option")
    with chunked(0.000001):
        second = probabilities(done.model("vehicle_kind")).sort("key", "option")
    assert second.equals(first)


def test_shares_logsums_and_terms_work_on_vehicles(done):
    m = done.model("vehicle_kind")
    assert m.shares().height and m.logsums().height == 6 and m.terms([11]).height


def test_a_vehicle_added_after_the_run_has_no_probabilities(done):  # the call answers for the choices the run made
    late = pl.DataFrame({"vehicle_id": [40], "vehicle_num": [1], "kind": pl.Series([None], dtype=pl.Int64)})
    done.world.add_rows("vehicles", late, {"household": [2]})
    m = done.model("vehicle_kind")
    assert sorted(m.choosers["vehicle_id"].to_list()) == [10, 11, 20, 30, 31, 32]
    assert probabilities(m)["key"].unique().sort().to_list() == [10, 11, 20, 30, 31, 32]


@pytest.mark.parametrize("where_they_meet", [False, True])
def test_the_rounds_of_one_vehicle_have_only_its_households(tmp_path, monkeypatch, where_they_meet):
    """All of them when the model counts the vans of a zone, where households meet."""
    root = make_vehicles(tmp_path)
    package = root / "packages" / "cars"
    (package / "models" / "coef.csv").write_text(COEFS)
    if where_they_meet:
        entities = (package / "entities.yaml").read_text()
        entities = entities.replace(
            "    derived:\n      n_vans", "    links: {zone: {to: zones, back: households}}\n    derived:\n      n_vans"
        )
        entities = entities.replace("hh_vans: household.n_vans", "hh_vans: household.zone.vans")
        zones = "  zones: {key: zone_id, derived: {vans: 'sum(households, n_vans)'}}\n"
        (package / "entities.yaml").write_text(entities + zones)
        data = (root / "data.py").read_text()
        more = '    world.add("zones", pl.DataFrame({"zone_id": [1]}))\n    world.link("households.zone", [1, 2, 3], [1, 1, 1])\n'
        (root / "data.py").write_text(data + more)
    cg = choicegraph.open(root)
    cg.simulate()
    everyone = probabilities(cg.model("vehicle_kind"))
    seen, long = [], ModelCall._long
    monkeypatch.setattr(ModelCall, "_long", staticmethod(lambda b: seen.extend(b.ids.tolist()) or long(b)))
    for key, mates in ((11, [10, 11]), (31, [30, 31, 32])):
        seen.clear()
        asked = cg.model("vehicle_kind").probabilities(keys=[key]).rename({"alternative": "option"})
        assert asked.equals(everyone.filter(pl.col("key") == key))
        assert sorted(seen) == ([10, 11, 20, 30, 31, 32] if where_they_meet else mates)
