"""Choosers without a key the model needs (choicegraph.blank_keys): just those whose bind would stop."""

import numpy as np
import polars as pl
import pytest

from choicegraph.blank_keys import blank_keys
from choicegraph.data import DataContext, Skims
from choicegraph.engine import SAMPLE_KEY, compile_model
from choicegraph.errors import ChoicegraphError
from choicegraph.spec import parse_spec
from toy_data import build_context
from toy_models import mode_model, place_sampler, place_spec

OD = {"orig": "hh.home", "dest": "chooser.dest_zone", "period": "chooser.period"}


def context(skims: str = "AM") -> DataContext:
    """Four tours: the first lacks nothing, the others one thing each, and tour 4's person has no household."""
    tours = {"tour_id": [1, 2, 3, 4, 5], "person": [1, None, 2, 3, 1], "dest_zone": [1, 1, None, 2, 2]}
    tours |= {"period": ["AM", "AM", "AM", "AM", None], "kind": ["a", "a", None, "b", "b"]}
    tables = {
        "tours": pl.DataFrame(tours),
        "persons": pl.DataFrame({"person_id": [1, 2, 3], "household": [1, 2, None]}),
        "households": pl.DataFrame({"hh_id": [1, 2], "home": [1, None], "cars": [1, 0]}),
        "zones": pl.DataFrame({"zone_id": [1, 2], "jobs": [5.0, 6.0]}),
    }
    ids = {"tours": "tour_id", "persons": "person_id", "households": "hh_id", "zones": "zone_id"}
    relations = {"person": ("persons", "person"), "hh": ("households", "person.household")}
    return DataContext(tables, ids, relations, Skims([1, 2], {("dist", skims): np.ones((2, 2))}))


def find(ctx: DataContext, terms: list[str], coefs: dict | pl.DataFrame, **more) -> dict[str, list[int]]:
    raw = {"model": "m", "unit": "tours", "alternatives": ["x", "y"], "utilities": terms, **more}
    model, tours = compile_model(parse_spec(raw), coefs), ctx.table("tours")
    found = blank_keys(model, ctx, tours, "tours")
    lost = np.any([np.zeros(5, bool), *found.values()], axis=0)
    for i in range(5):  # a bind of one tour stops when they are among them, and not when they are not
        try:
            model.bind(ctx, tours[i : i + 1], skip_stranded=True).utilities()
            assert not lost[i], i
        except (ChoicegraphError, TypeError):
            assert lost[i], i
    return {column: (np.flatnonzero(rows) + 1).tolist() for column, rows in found.items()}


def test_links_zones_and_periods():
    ctx = context()
    assert find(ctx, ["p.b * hh.cars"], {"b": 1.0}) == {"tours.person": [2], "persons.household": [4]}
    assert find(ctx, ["p.b * od.dist"], {"b": 1.0}, od=OD) == {
        "tours.person": [2],
        "persons.household": [4],
        "households.home": [3],
        "tours.dest_zone": [3],
        "tours.period": [5],
    }
    assert find(ctx, ["p.b * dest.jobs"], {"b": 1.0}, od={"dest": OD["dest"]}) == {"tours.dest_zone": [3]}
    near = {"orig": "chooser.dest_zone", "dest": "chooser.dest_zone", "period": "chooser.period"}
    assert find(ctx, ["p.b * od.dist__AM"], {"b": 1.0}, od=near) == {"tours.dest_zone": [3]}  # one period for all


@pytest.mark.parametrize("cover, lost", [("c", {"tours.kind": [3]}), ("*", {})])
def test_a_key_of_a_coefficient_that_a_row_covers_is_not_missed(cover, lost):
    coefs = pl.DataFrame({"name": "b", "index": ["a", "b", cover], "value": [1.0, 2.0, 3.0]})
    assert find(context(), ["p.b[k] * 1"], coefs, keys={"k": "chooser.kind"}) == lost


def test_a_key_that_the_csv_writes_another_way_is_not_missed():
    """`true` and `True` are one code: a chooser who has it, and an empty key that a `*` row covers, lacks nothing."""
    ctx = context()
    ctx = ctx.with_table("tours", ctx.table("tours").with_columns(f=pl.lit("true")))
    coefs = pl.DataFrame({"name": "b", "index": ["true/*", "false/*"], "value": [1.0, 2.0]})
    assert find(ctx, ["p.b[chooser.f, chooser.kind] * 1"], coefs) == {}


def test_the_models_a_model_reads_are_asked_too():
    """The logsum's destination is each zone; the sample model is one for the same choosers."""
    ctx = build_context(n_tours=6)
    gone = pl.DataFrame({"period": [None, *["AM"] * 5], "dest_zone": [None] * 6}, schema_overrides={"dest_zone": int})
    tours = ctx.table("tours").with_columns(gone).with_columns(late=pl.Series([*["AM"] * 5, None]))
    spec = place_spec(["log(dest.jobs)", "logsum.mode"], sample=2, logsums={"mode": "mode.yaml"})
    model = compile_model(spec, {}, {"mode": mode_model(), SAMPLE_KEY: place_sampler()})
    found = blank_keys(model, ctx, tours, "tours")
    assert {column: rows.tolist() for column, rows in found.items()} == {"tours.period": [True] + [False] * 5}
