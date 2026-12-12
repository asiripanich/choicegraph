"""The Python spec front-end must produce the same IR and results as YAML."""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from stmchoice import SpecError, compile_model, load_spec  # noqa: E402
from stmchoice.dsl import (  # noqa: E402
    alternative, coef, hh, lint_python_spec, load_python_spec, model, person, skim,
)
from toy_data import build_context  # noqa: E402

EX = ROOT / "examples"


@pytest.fixture(scope="module")
def ctx():
    return build_context(n_tours=600)


def _signature(m):
    return (
        m.name, m.choosers, m.kind, m.alternatives_from,
        [(a.name, [(t.coef, t.expr.source) for t in a.terms], a.available and a.available.source)
         for a in m.alternatives],
        [(n.name, n.scale, n.members) for n in m.nests],
        {k: str(v) for k, v in m.od.items()},
        str(m.segment_by), m.filter and m.filter.source, m.coefficients,
    )


@pytest.mark.parametrize("name", ["tour_mode", "work_destination"])
def test_python_and_yaml_give_the_same_spec(name):
    y = load_spec(EX / "specs" / f"{name}.yaml")
    p = load_python_spec(EX / "specs_py" / f"{name}.py")
    assert _signature(y) == _signature(p)
    assert y.requires() == p.requires()


def test_python_and_yaml_give_the_same_probabilities(ctx):
    mode_y = compile_model(load_spec(EX / "specs/tour_mode.yaml"))
    mode_p = compile_model(load_python_spec(EX / "specs_py/tour_mode.py"))
    assert np.array_equal(mode_y.bind(ctx).probabilities(), mode_p.bind(ctx).probabilities())
    dest_y = compile_model(load_spec(EX / "specs/work_destination.yaml"), submodels={"tour_mode": mode_y})
    dest_p = compile_model(load_python_spec(EX / "specs_py/work_destination.py"), submodels={"tour_mode": mode_p})
    assert np.array_equal(dest_y.bind(ctx).probabilities(), dest_p.bind(ctx).probabilities())


def test_generated_alternatives():
    m = load_python_spec(EX / "specs_py/pt_submodes.py")
    assert m.alternative_names == ("bus", "train", "ferry", "light_rail")
    assert {"skim.ferry_ivt", "skim.light_rail_fare"} <= {str(r) for r in m.requires()}
    assert {"asc_bus", "asc_ferry", "mu_rail"} <= m.coefficient_names()


# ---------------------------------------------------------------- the `and` trap
def test_python_keywords_fail_loudly_instead_of_silently():
    with pytest.raises(TypeError, match="use & | ~"):
        person.licensed_adult and hh.cars > 0
    with pytest.raises(TypeError, match="chained comparisons"):
        0 < skim.dist < 3


def test_missing_brackets_fail_loudly():
    with pytest.raises(TypeError, match="wrap each comparison in brackets"):
        person.licensed_adult & hh.cars > 0


def test_ampersand_form_builds_the_condition():
    cond = person.licensed_adult & (hh.cars > 0)
    assert cond.source == "person.licensed_adult and hh.cars > 0"


# ---------------------------------------------------------------- shared validation
def test_same_linearity_check_as_yaml():
    with pytest.raises(SpecError, match="exactly one coefficient"):
        model("m", choosers="tours", alternatives=dict(
            a=alternative(coef.b_ivt * coef.b_cost * skim.car_time), b=alternative(0)))


def test_lint_keeps_spec_modules_declarative(tmp_path):
    bad = tmp_path / "bad_spec.py"
    bad.write_text(
        "import pandas as pd\n"
        "from stmchoice.dsl import coef, model, alternative\n"
        "zones = pd.read_csv(open('zones.csv'))\n"
        "spec = model('m', choosers='tours', alternatives=dict(a=alternative(coef.k)))\n"
    )
    with pytest.raises(SpecError) as err:
        load_python_spec(bad)
    msg = str(err.value)
    assert "import pandas" in msg and "'open'" in msg


def test_lint_allows_helpers_loops_and_comprehensions():
    src = (EX / "specs_py/pt_submodes.py").read_text()
    assert lint_python_spec(src) == []
