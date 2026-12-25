"""What a study's file says: the ranges and their draws (core.settings.ranges), the entries of vary:
(core.settings.studies), and the scenario file that each run gets (core.settings.drawn)."""

import numpy as np
import polars as pl
import pytest
import yaml

from choicegraph.core.settings import studies
from choicegraph.core.settings.drawn import Changes
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.settings.ranges import parse, uniforms
from choicegraph.errors import SpecError
from citydata import copy_city

SKIMS = ["train_fare", "bus_fare", "car_time"]


# ------------------------------------------------------------------ a range
@pytest.mark.parametrize(
    ("raw", "said", "low", "high", "mean"),
    [
        ({"from": "-20%", "to": "+50%"}, "from -20% to +50%", 8, 15, 11.5),
        ({"from": 4, "to": 6}, "from 4 to 6", 4, 6, 5),
        ({"from": "-10%", "likely": 0, "to": "+40%"}, None, 0, 0, 0),
        ({"from": "-10%", "likely": "0%", "to": "+40%"}, "from -10% to +40%, most often 0%", 9, 14, 11),
        ({"sd": "10%"}, "sd 10%", 7, 13, 10),
        ({"mean": "-5%", "sd": "1%"}, "mean -5%, sd 1%", 9.2, 9.8, 9.5),
        ({"sd": 2}, "sd 2", 4, 16, 10),
        ({"mean": 3, "sd": 0.5}, "mean 3, sd 0.5", 1.5, 4.5, 3),
        ({"values": [1, 2, 6]}, "1 or 2 or 6", 1, 6, 3),
        ({"values": ["-10%", "0%", "+10%"]}, "-10% or 0% or +10%", 9, 11, 10),
    ],
)
def test_the_draws_of_a_range_where_the_project_has_10(raw, said, low, high, mean):
    if said is None:
        with pytest.raises(SpecError, match="all of them are percents"):
            parse(raw, "f")
        return
    r = parse(raw, "f")
    x = np.array([r.value(10.0, d) for d in r.drawn(uniforms(300, 1, 0)[:, 0])])
    assert r.said == said and x.mean() == pytest.approx(mean, rel=0.01)
    assert x.min() == pytest.approx(low, rel=0.03) and x.max() == pytest.approx(high, rel=0.03)


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        (5, "says how it varies"),
        ({"form": 1, "to": 2}, "no key 'form'.*from"),
        ({"from": 1}, "both from: and to:"),
        ({"from": 2, "to": 1}, "from: is below to:"),
        ({"from": 1, "likely": 3, "to": 2}, "likely: between"),
        ({"from": "80%", "to": "120%"}, r"\+80% \(1.8 times\) or -20% \(0.8 times\)"),
        ({"from": "-10", "to": 3}, "is a number or a percent"),
        ({"from": "-10 %%", "to": "+3%"}, "is a percent such as"),
        ({"sd": -1}, "above 0"),
        ({"sd": 1, "to": 3}, "a bell curve is sd:"),
        ({"values": [1]}, "a list of two or more"),
        ({"values": [1, "+3%"]}, "all percents or all plain"),
        ({"values": [1, 1]}, "names one twice"),
        ({"values": [1, 2], "sd": 1}, "stands alone"),
    ],
)
def test_a_range_that_is_not_one(raw, match):
    with pytest.raises(SpecError, match=f"f:7: .*{match}"):
        parse(raw, "f:7: x")


def test_more_runs_and_more_inputs_keep_the_draws_there_are():
    u = uniforms(100, 6, 3)
    assert (u[:40, :2] == uniforms(40, 2, 3)).all() and (u != uniforms(100, 6, 4)).all()
    assert 0 < u.min() and u.max() < 1
    for n in (16, 100):  # every input fills its range evenly: 16 runs leave no eighth of it empty
        assert (np.apply_along_axis(lambda x: np.histogram(x, 8, (0, 1))[0], 0, u[:n, :3]) > 0).all()
    assert np.abs(np.corrcoef(u.T) - np.eye(6)).max() < 0.2


# ------------------------------------------------------------------ the file
@pytest.fixture()
def city(tmp_path):
    """The test city with a constant, a table of them, a skim store by name and a scenario."""
    project = copy_city(tmp_path / "city")
    (project / "constants.yaml").write_text("walk_limit: 3\nfree: 0\nfares: {train: 1.0, bus: 0.8}\n")
    with (project / "project.yaml").open("a") as f:
        f.write("skims: skims\n")
    (project / "scenarios").mkdir()
    (project / "scenarios" / "cheap.yaml").write_text(
        yaml.safe_dump(
            {
                "constants": {"walk_limit": 2, "fares": {"bus": 0.4}},
                "coefficients": {"tour_mode": "cheap.csv"},
                "skims": {"times": {"bus_fare": 0.5}},
                "options": {"firms": 10},
            }
        )
    )
    (project / "scenarios" / "cheap.csv").write_text("name,index,value\nb_cost,,-0.7\nb_pass,,0.1\n")
    return project


def study(project, vary, **top):
    (project / "studies").mkdir(exist_ok=True)
    text = yaml.safe_dump({"runs": 4, "vary": vary, **top}, sort_keys=False)
    (project / "studies" / "s.yaml").write_text(text)
    return studies.read(ProjectDecl.load(project).chain, "s")


HALF = {"from": "-50%", "to": "+50%"}


def test_a_study_names_its_inputs(city):
    s = study(
        city,
        {
            "constants": {"walk_limit": HALF, "fares[bus]": {**HALF, "name": "bus fares"}},
            "skims": {"bus_fare": {"as": "bus fares"}},
            "coefficients": {"tour_mode": {"b_cost": {"sd": "10%"}}, "other": {"b_cost": {"as": "tour_mode.b_cost"}}},
            "options": {"firms": {"values": [5, 50]}},
        },
        scenarios=["cheap"],
        description="d",
    )
    assert list(s.inputs) == ["walk_limit", "bus fares", "b_cost", "firms"]
    assert [v.input for v in s.varied] == ["walk_limit", "bus fares", "bus fares", "b_cost", "b_cost", "firms"]
    assert (s.runs, s.scenarios, s.keep, s.label) == (4, ("cheap",), "results", "studies/s.yaml")
    assert studies.read(ProjectDecl.load(city).chain, "studies/s.yaml") == s
    two = study(city, {"coefficients": {"a": {"b": HALF}, "c": {"b": HALF}}})
    assert list(two.inputs) == ["a.b", "c.b"]


@pytest.mark.parametrize(
    ("body", "match"),
    [
        ({"runs": 3, "vary": {}}, "s.yaml: vary: says what varies"),
        ({"runs": 3, "vary": {"coefficients": {"tour_mode": {}}}}, "tour_mode: maps a coefficient to its range"),
        ({"vary": {"constants": {"a": HALF}}}, "needs runs:"),
        ({"runs": 0, "vary": {"constants": {"a": HALF}}}, "whole number of 1 or more"),
        ({"runs": 3, "vary": {"constant": {"a": HALF}}}, "no key 'constant'.*constants"),
        ({"runs": 3, "constants": {"a": HALF}, "vary": {}}, "goes under vary:"),
        ({"runs": 3, "vary": {"constants": {"a": 5}}}, "vary.constants.a: expected a mapping"),
        ({"runs": 3, "vary": {"constants": {"a": {"as": "b"}, "b2": HALF}}}, "a: as: no input 'b'.*b2"),
        (
            {"runs": 3, "vary": {"constants": {"a": {"as": "b"}, "b": {"sd": 1}}}},
            "only entries that change by a percent",
        ),
        ({"runs": 3, "vary": {"constants": {"a": {"as": "b", "to": 1}, "b": HALF}}}, "as: stands alone"),
        ({"runs": 3, "vary": {"skims": {"a": {"from": 1, "to": 2}}}}, "a skim changes by a percent"),
        ({"runs": 3, "vary": {"constants": {"a": {"values": ["x", "y"]}}}}, "only an option takes names"),
        ({"runs": 3, "vary": {"options": {"a": {"from": 1, "to": 2}}}}, "an option takes values:"),
        (
            {"runs": 3, "vary": {"constants": {"a": {**HALF, "name": "b"}, "b": HALF}}},
            "s.yaml:8: vary: constants: b: studies/s.yaml:4: a is called 'b' too",
        ),
        ({"runs": 3, "scenarios": ["base"], "vary": {"constants": {"a": HALF}}}, "base is the project itself"),
        ({"runs": 3, "scenarios": ["chaep"], "vary": {"constants": {"a": HALF}}}, "no scenarios/chaep.yaml.*cheap"),
        ({"runs": 3, "keep": "all", "vary": {"constants": {"a": HALF}}}, "keep: is results or runs"),
    ],
)
def test_a_study_file_that_is_wrong(city, body, match):
    (city / "studies").mkdir()
    (city / "studies" / "s.yaml").write_text(yaml.safe_dump(body, sort_keys=False, default_flow_style=False))
    with pytest.raises(SpecError, match=match):
        studies.read(ProjectDecl.load(city).chain, "s")


def test_a_study_that_is_not_there(city):
    study(city, {"constants": {"walk_limit": HALF}})
    with pytest.raises(SpecError, match="no studies/ss.yaml; closest: s"):
        studies.read(ProjectDecl.load(city).chain, "ss")


# ------------------------------------------------------------------ what the entries stand for, and the run's file
def test_the_file_of_a_run_holds_what_it_drew_over_what_the_scenario_changes(city):
    s = study(
        city,
        {
            "constants": {"walk_limit": HALF, "fares": {**HALF, "name": "fares"}},
            "skims": {"*_fare": {"as": "fares"}},
            "coefficients": {"tour_mode": {"b_cost": HALF, "asc[low/train]": {"as": "b_cost"}}},
            "options": {"households": {"values": [100, 200]}},
        },
    )
    draw = {"walk_limit": 0.5, "fares": -0.5, "b_cost": 0.1, "households": 200}
    got = {}
    for scenario in (None, "cheap"):
        of = Changes.of(s, ProjectDecl.load(city, scenario=scenario), SKIMS)
        files, digest = of.files(draw, "r_001", "one draw")
        same, again = of.files(draw, "r_001", "said otherwise")
        assert digest == again != of.files({**draw, "walk_limit": 0.4}, "r_001", "one draw")[1]
        for name, text in files.items():
            (city / name).write_text(text)
        decl = ProjectDecl.load(city, scenario=str(city / "r_001.yaml"))
        rows = decl.scenario.coefficient_changes("tour_mode")
        got[scenario] = (
            decl.constants.values,
            {(n, i): v for n, i, v in rows.iter_rows()},
            {n: decl.scaling.of(SKIMS).get(n) for n in SKIMS},
            {k: decl.options[k] for k in ("households", "firms")},
        )
    constants = {"walk_limit": 4.5, "free": 0, "fares": {"train": 0.5, "bus": 0.4}}
    rows = {("b_cost", ""): -0.385, ("asc", "low/train"): 0.11}
    assert got[None] == (
        constants,
        pytest.approx(rows),
        {"train_fare": 0.5, "bus_fare": 0.5, "car_time": None},
        {"households": 200, "firms": 2000},
    )
    assert got["cheap"] == (  # percents are of the scenario's own values, and what is not varied stays the scenario's
        {**constants, "walk_limit": 3, "fares": {"train": 0.5, "bus": 0.2}},
        pytest.approx({**rows, ("b_cost", ""): -0.77, ("b_pass", ""): 0.1}),
        {"train_fare": 0.5, "bus_fare": 0.25, "car_time": None},
        {"households": 200, "firms": 10},
    )


def test_what_an_input_is_in_the_project(city):
    s = study(
        city,
        {
            "constants": {"walk_limit": {"sd": 1}, "fares": HALF},
            "coefficients": {"tour_mode": {"asc[*/ferry|train]": {**HALF, "name": "ferries"}}},
            "skims": {"*_fare": {"sd": "80%"}},
        },
    )
    of = Changes.of(s, ProjectDecl.load(city), SKIMS)
    assert [of.said(i) for i in s.inputs] == ["3", "2 numbers of fares", "3 numbers of tour_mode", "2 skims"]
    assert [of.own(i) for i in s.inputs] == [3, None, None, None]
    assert [of.seen(i, 0.5) for i in s.inputs] == [3.5, 1.5, 1.5, 1.5]
    draws = [{"walk_limit": -4, "fares": 0, "ferries": -1.5, "*_fare": -2}, dict.fromkeys(s.inputs, 0)]
    assert of.notes(draws) == [
        "walk_limit: changes its sign in 1 of 2 draws",
        "ferries: changes its sign in 1 of 2 draws",
        "*_fare: 1 of 2 draws go below 0, where a skim stays at 0",
    ]
    assert yaml.safe_load(of.files(draws[0], "x", "")[0]["x.yaml"])["skims"] == {"times": {"*_fare": 0.0}}
    unmade = Changes.of(s, ProjectDecl.load(city), None)
    assert unmade.said("*_fare") == "skims"


@pytest.mark.parametrize(
    ("vary", "scenario", "match"),
    [
        ({"constants": {"walk_limt": HALF}}, None, "s.yaml:4: .*no constant walk_limt.*walk_limit"),
        ({"constants": {"free": HALF}}, None, "is 0, and a percent of 0 is 0"),
        ({"constants": {"fares[tram]": HALF}}, None, "fares has no key tram.*train"),
        ({"constants": {"walk_limit[a]": HALF}}, None, "is one number, without keys"),
        ({"constants": {"fares": {"from": 1, "to": 2}}}, None, "stands for 2 numbers that differ"),
        ({"constants": {"fares": HALF, "fares[bus]": HALF}}, None, r"fares\[bus\] varies already, by fares"),
        ({"constants": {"walk_limit": {"from": 1, "to": 2}}}, "cheap", "the scenario cheap sets walk_limit itself"),
        ({"coefficients": {"tour_mod": {"b_cost": HALF}}}, None, "no model tour_mod.*tour_mode"),
        ({"coefficients": {"tour_mode": {"b_cst": HALF}}}, None, "tour_mode has no coefficient b_cst.*b_cost"),
        ({"coefficients": {"tour_mode": {"asc[low/car]": HALF}}}, None, r"no row fits \[low/car\]; asc has"),
        ({"skims": {"tram_fare": HALF}}, None, "tram_fare.*no skim"),
        ({"skims": {"*_fare": HALF, "bus*": HALF}}, None, "fits bus_fare, and so does"),
        ({"options": {"cars": {"values": [1, 2]}}}, None, "option.*cars"),
        ({"options": {"firms": {"values": [1, 2]}}}, "cheap", "the scenario cheap sets firms itself"),
    ],
)
def test_an_entry_the_project_cannot_vary(city, vary, scenario, match):
    s = study(city, vary)
    with pytest.raises(SpecError, match=match):
        Changes.of(s, ProjectDecl.load(city, scenario=scenario), SKIMS)


def test_a_coefficient_of_a_logsum_varies_by_the_name_a_changed_row_has(city):
    """Every number that `coefficients:` of a scenario can change can vary, by the same name."""
    s = study(city, {"coefficients": {"tour_mode": {"mu": {"sd": "5%"}}}})
    files, _ = Changes.of(s, ProjectDecl.load(city), None).files({"mu": 0.1}, "r", "")
    assert pl.read_csv(files["r.tour_mode.csv"].encode()).rows() == [("mu", "auto", 0.77), ("mu", "pt", 0.66)]
