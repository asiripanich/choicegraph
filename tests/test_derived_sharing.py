"""Attributes that build on each other are shared, not copied, and evaluated once per bind.

ActivitySim preprocessors chain many derived columns; copying each name into every use made
spec loading grow with the size of the expanded tree (seconds per model in the port)."""

import time

import numpy as np
import pytest


from choicegraph.engine import compile_model
from choicegraph.spec import parse_spec
from toy_models import OD, legs_context


@pytest.fixture(scope="module")
def ctx():
    return legs_context()


DEPTH = 24  # 2**24 nodes if each local were inlined as a copy


def _chain_spec():
    derived = {"x0": "chooser.home_zone * 1.0"}
    for k in range(1, DEPTH + 1):
        derived[f"x{k}"] = f"x{k - 1} + x{k - 1}"
    return parse_spec(
        {
            "model": "chain",
            "unit": "tours",
            "od": OD,
            "alternatives": ["a", "b"],
            "attributes": {"a": {"is_a": 1}, **derived},
            "utilities": [f"is_a * p.b * x{DEPTH} / {2**DEPTH}"],
        }
    )


def test_deep_chain_of_locals_parses_quickly_and_evaluates_correctly(ctx, quick_limit):
    t = time.process_time()
    spec = _chain_spec()
    U = compile_model(spec, {"b": 1.0}).bind(ctx).utilities()
    assert time.process_time() - t < quick_limit
    assert np.allclose(U[:, 0], ctx.table("tours")["home_zone"].to_numpy())


def test_local_used_twice_matches_writing_it_out(ctx):
    shared = parse_spec(
        {
            "model": "s",
            "unit": "tours",
            "od": OD,
            "alternatives": ["a", "b"],
            "attributes": {
                "a": {"is_a": 1},
                "b": {"is_b": 1},
                "d": "od.asym * 2",
                "e": "d + chooser.home_zone",
            },
            "utilities": ["is_a * p.b * (d + e)", "is_b * p.b * e"],
        }
    )
    plain = parse_spec(
        {
            "model": "p",
            "unit": "tours",
            "od": OD,
            "alternatives": ["a", "b"],
            "utilities": [
                "is_a * p.b * (od.asym * 2 + od.asym * 2 + chooser.home_zone)",
                "is_b * p.b * (od.asym * 2 + chooser.home_zone)",
            ],
            "attributes": {"a": {"is_a": 1}, "b": {"is_b": 1}},
        }
    )
    a = compile_model(shared, {"b": 0.5}).bind(ctx).utilities()
    b = compile_model(plain, {"b": 0.5}).bind(ctx).utilities()
    assert np.array_equal(a, b)
