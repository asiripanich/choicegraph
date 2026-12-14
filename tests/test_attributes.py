"""attributes: data names each alternative has its own version of."""

import numpy as np
import polars as pl
import pytest

from per_alternative import per_alternative

from choicegraph import SpecError, compile_model, parse_spec
from choicegraph.cli import main
from test_return_leg import OD, ctx  # noqa: F401  (fixture)


def _spec(attributes, utilities, **extra):
    return parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "od": OD,
            "alternatives": ["car", "bus", "rail"],
            "sets": {"transit": ["bus", "rail"]},
            **(
                per_alternative(utilities, attributes)
                if isinstance(utilities, dict)
                else {"attributes": attributes, "utilities": utilities}
            ),
            **extra,
        }
    )


def _utilities(spec, ctx, **coefficients):
    return compile_model(spec, coefficients).bind(ctx).utilities()


ATTRIBUTES = {
    "wait": 0,
    "car": {"time": "od.asym"},
    "for alt in transit": {"time": "od.asym * 2 + boarding", "wait": 5, "boarding": 1},
    "rail": {"boarding": 3},
}


def test_one_term_reads_each_alternatives_own_values(ctx):
    spec = _spec(ATTRIBUTES, {"all": ["p.b_time * time", "p.b_wait * wait"]})
    U = _utilities(spec, ctx, b_time=1.0, b_wait=10.0)
    asym = U[:, 0]  # car: time only, its wait is the value given for every alternative
    assert np.any(asym != 0)
    assert np.allclose(U[:, 1], asym * 2 + 1 + 50)
    assert np.allclose(U[:, 2], asym * 2 + 3 + 50)  # rail's own boarding wins over the set's


def test_an_attribute_an_alternative_lacks_is_zero_and_needs_no_coefficient(ctx):
    spec = _spec(
        {"car": {"parking": "od.asym"}, "bus": {"fare": 2}},
        ["p.b[alt] * parking", "p.b_cost * (parking + fare)", "p.b_free[alt] * (fare == 0)"],
    )
    rows = {"name": ["b_cost", "b", "b_free"], "value": [-1.0, None, None]}
    rows |= {a: [None, 1.0, 1.0] for a in ("car", "bus", "rail")}
    model = compile_model(spec, pl.DataFrame(rows))
    by_alt = {a.name: [t.source for t in a.terms] for a in spec.alternatives}
    assert len(by_alt["rail"]) == 1 and "b_free[alt]" in by_alt["rail"][0]  # only the test that fare is 0
    assert by_alt["bus"] == ["b_cost * fare @ bus", "b_free[alt] * fare == 0 @ bus"]
    U = model.bind(ctx).utilities()
    assert np.allclose(U[:, 2], 1.0)
    assert np.allclose(U[:, 1], -2.0)


def test_explain_names_the_attribute_and_a_number_stays_data(ctx):
    spec = _spec({"car": {"time": "od.asym * 2"}, "bus": {"time": 3}}, ["p.b * time"])
    car, bus, rail = spec.alternatives
    assert [t.source for t in car.terms] == ["b * time @ car"]
    assert [t.source for t in bus.terms] == ["b * time @ bus"] and set(spec.effective) == {"b"}  # not b*3
    assert rail.terms == ()
    U = _utilities(spec, ctx, b=2.0)
    assert np.allclose(U[:, 1], 6.0) and np.allclose(U[:, 2], 0.0)


def test_attributes_serve_own_lists_and_availability(ctx):
    spec = _spec(
        {"car": {"time": "od.asym"}},
        {"car": ["p.b * time"], "bus": ["p.b * time"], "rail": [0]},
        availability={"bus": "time > 0", "car": "time >= 0"},
    )
    bus = spec.alternatives[1]
    assert bus.terms == () and str(bus.available.source) == "0.0 > 0"


@pytest.mark.parametrize(
    "attributes, message",
    [
        ({"a": "b", "b": "a"}, "read each other in a loop: a -> b -> a"),
        ({"car": {"x": "p.b"}}, "attributes are data only"),
        ({"plane": {"x": 1}}, "'plane' is not one of the alternatives"),
        ({"car": 1}, "is an alternative; give it a mapping"),
        ({"od": 1}, "not a valid attribute name"),
        ({"for alt in rail_set": {"x": 1}}, "unknown set 'rail_set'"),
        ({"for a in transit": {"x": 1}, "for b in transit": {"x": 2}}, "gets 'x' from"),
        ({"car": {"x": "y + 1"}}, "unknown name 'y'"),
    ],
)
def test_attribute_errors(attributes, message):
    with pytest.raises(SpecError, match=message):
        _spec(attributes, [0])


def test_an_attribute_is_not_a_prepare_column():
    with pytest.raises(SpecError, match="are prepare: columns too"):
        _spec({"x": 1}, {"all": ["p.b * x"]}, prepare={"derived": {"x": "1"}})


def test_filter_reads_only_names_every_alternative_shares():
    with pytest.raises(SpecError, match="differs by alternative"):
        _spec({"car": {"x": 1}}, [0], filter="x > 0")


def test_notes_name_overrides_unused_and_lone_attributes():
    spec = _spec(
        {**ATTRIBUTES, "car": {"time": "od.asym", "parking": 1}}, {"all": ["p.b_time * time", "p.b * parking"]}
    )
    notes = "\n".join(spec.notes)
    assert "rail's own value overrides the one from 'for alt in transit'" in notes
    assert "'parking' is defined for car only" in notes
    assert "'wait' is never used" in notes
    assert "'boarding' is never used" not in notes  # read through time


def test_spec_show_prints_the_attribute_grid(tmp_path, capsys):
    (tmp_path / "m.csv").write_text("name,value\nb,1\n")
    (tmp_path / "m.yaml").write_text(
        "model: m\nunit: tours\nalternatives: [car, bus]\ncoefficients: m.csv\n"
        "attributes:\n  car: {time: od.car_time}\n  bus: {time: od.bus_time, fare: 2}\n"
        "utilities:\n  - p.b * (time + fare)\n"
    )
    assert main(["spec", "show", str(tmp_path / "m.yaml")]) == 0
    out = capsys.readouterr().out
    assert "od.car_time" in out and "od.bus_time" in out and "fare" in out
