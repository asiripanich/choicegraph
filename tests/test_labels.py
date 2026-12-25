"""labels: in a spec, and a utility taken apart by them (choicegraph.labels)."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph import SpecError
from choicegraph.labels import LONG, labelled, parts_of
from choicegraph.spec import parse_spec
from citydata import CITY


def _spec(labels=None, utilities=("p.b_time * time", "p.asc[alt]"), **more):
    time = "od.CAR_TIME + 2 * od.WLK_FAR / hh.income - wait"
    raw = {
        "model": "m",
        "unit": "tours",
        "od": {"orig": "chooser.home_zone", "dest": "chooser.dest_zone"},
        "alternatives": ["a", "b"],
        "attributes": {"wait": "od.WAIT", "time": time},
        "utilities": list(utilities),
        "coefficients": {"b_time": -0.1, "asc[a]": 1.0, "asc[b]": 0.0},
        **more,
    }
    return parse_spec(raw if labels is None else {**raw, "labels": labels})


def _parts(spec):
    return [(part.label, part.sign) for term in spec.alternatives[0].terms for part in parts_of(spec, term)]


def test_a_term_without_labels_goes_by_its_coefficient():
    assert _parts(_spec()) == [("b_time", 1), ("asc", 1)]
    size = "log(1 + chooser.a_long_column + chooser.another_long_column)"
    assert _parts(_spec(utilities=[size])) == [(f"{size[: LONG - 3]}...", 1)]


def test_a_label_takes_the_part_of_a_sum_that_reads_its_name():
    # an attribute (wait), the end of a skim's name (FAR), and a coefficient for what is left
    spec = _spec({"waiting": ["wait"], "fare": "FAR", "travel time": ["b_time"]})
    assert _parts(spec) == [("travel time", 1), ("fare", 1), ("waiting", -1), ("asc", 1)]


def test_a_sum_that_is_multiplied_or_divided_is_taken_apart_too():
    utilities = ["p.b_time * ((od.CAR_TIME - (od.WLK_FAR + 1)) / hh.income)"]
    assert _parts(_spec({"fare": ["FAR"]}, utilities)) == [("b_time", 1), ("fare", -1), ("b_time", -1)]
    whole = ["p.b_time * log(od.CAR_TIME + od.WLK_FAR)"]  # not a sum: one label takes all of it
    assert _parts(_spec({"fare": ["FAR"]}, whole)) == [("fare", 1)]


@pytest.mark.parametrize(
    ("labels", "message"),
    [
        ({"fare": ["b_tme"]}, "m.labels.fare: the utilities read no 'b_tme'; did you mean 'b_time'"),
        ({"fare": []}, "m.labels.fare: list the coefficients"),
        ({"fare": [1]}, "m.labels.fare: list the coefficients"),
        (["b_time"], "m.labels: write a mapping of labels"),
    ],
)
def test_labels_are_checked(labels, message):
    with pytest.raises(SpecError, match=message):
        _spec(labels)


def test_the_parts_add_up_to_the_utilities():
    cg = choicegraph.open(CITY, options={"households": 60, "firms": 40})
    cg.simulate()
    call = cg.model("tour_mode")
    call.only = pl.Series(cg.log.frame.filter(model="tour_mode")["key"][:20])
    (b,) = call._each(lambda b: b)
    U = b.utilities()
    has = np.isfinite(U)
    total = sum(labelled(b, np.broadcast_to(np.arange(b.J), U.shape)).values())
    np.testing.assert_allclose(total[has], U[has], atol=1e-9)
    assert has.sum() > 20
