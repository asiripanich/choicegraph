"""What a study's file says: the ranges and their draws (core.settings.uncertain_numbers), the entries of vary:
(core.settings.studies), and the scenario file that each run gets (core.settings.study_draws)."""

import numpy as np
import polars as pl
import pytest
import yaml

from choicegraph.core.check.graph import describe
from choicegraph.core.settings import coefficient_rows, studies
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.settings.study_draws import Changes
from choicegraph.core.settings.uncertain_numbers import parse, uniforms
from choicegraph.errors import SpecError
from citydata import copy_city, copy_loop, copy_with_destination

SKIMS = ["train_fare", "bus_fare", "car_time"]


# ------------------------------------------------------------------ a range
def test_the_draws_of_a_range_where_the_project_has_10():
    for raw, said, low, high, mean in [
        ({"from": "-20%", "to": "+50%"}, "from -20% to +50%", 8, 15, 11.5),
        ({"from": "-10%", "likely": "0%", "to": "+40%"}, "from -10% to +40%, most often 0%", 9, 14, 11),
        ({"sd": "10%"}, "sd 10%", 7, 13, 10),
        ({"sd": 2}, "sd 2", 4, 16, 10),
        ({"mean": 3, "sd": 0.5}, "mean 3, sd 0.5", 1.5, 4.5, 3),
        ({"values": [1, 2, 6]}, "1 or 2 or 6", 1, 6, 3),
        ({"values": ["-10%", "0%", "+10%"]}, "-10% or 0% or +10%", 9, 11, 10),
    ]:
        r = parse(raw, "f")
        x = np.array([r.value(10.0, d) for d in r.drawn(uniforms(300, 1, 0)[:, 0])])
        assert r.said == said and x.mean() == pytest.approx(mean, rel=0.01), said
        assert x.min() == pytest.approx(low, rel=0.03) and x.max() == pytest.approx(high, rel=0.03), said


def test_a_range_that_is_not_one():
    for raw, match in [
        (5, "says how it varies"),
        ({"form": 1, "to": 2}, "no key 'form'.*from"),
        ({"from": 1}, "both from: and to:"),
        ({"from": 2, "to": 1}, "from: is below to:"),
        ({"from": 1, "likely": 3, "to": 2}, "likely: between"),
        ({"from": "-10%", "likely": 0, "to": "+40%"}, "all of them are percents"),
        ({"from": "80%", "to": "120%"}, r"\+80% \(1.8 times\) or -20% \(0.8 times\)"),
        ({"from": "-10", "to": 3}, "is a number or a percent"),
        ({"from": "-10 %%", "to": "+3%"}, "is a percent such as"),
        ({"sd": -1}, "above 0"),
        ({"sd": 1, "to": 3}, "a bell curve is sd:"),
        ({"values": [1]}, "a list of two or more"),
        ({"values": [1, "+3%"]}, "all percents or all plain"),
        ({"values": [1, 1]}, "names one twice"),
        ({"values": [1, 2], "sd": 1}, "stands alone"),
        ({"values": [1, float("inf")]}, "a list of two or more"),
        (None, r"says how it varies, as \{from: -20%, to: \+50%\}, \{sd: 10%\} or \{values: \[a, b\]\}$"),
    ]:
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
    (city / "scenarios" / "2050.yaml").write_text("options: {firms: 20}\n")
    assert study(city, {"options": {"firms": {"values": [5, 50]}}}, scenarios=[2050]).scenarios == ("2050",)


def test_a_study_file_that_is_wrong(city):
    (city / "studies").mkdir()
    for body, match in [
        ({"runs": 3, "vary": {}}, "s.yaml:2: vary: says what varies"),
        ({"runs": 3, "vary": {"constants": {"walk_limit": None}}}, "s.yaml:4: .*walk_limit: says how it varies"),
        ({"runs": 3, "vary": {"coefficients": {"tour_mode": {}}}}, "tour_mode: maps a coefficient to its range"),
        ({"vary": {"constants": {"a": HALF}}}, "needs runs:"),
        ({"runs": 0, "vary": {"constants": {"a": HALF}}}, "s.yaml:1: runs: is a whole number of 1 or more"),
        ({"runs": 3, "vary": {"constant": {"a": HALF}}}, "s.yaml:3: vary: no key 'constant'.*constants"),
        ({"runs": 3, "constants": {"a": HALF}, "vary": {}}, "goes under vary:"),
        ({"runs": 3, "vary": {"constants": {"a": 5}}}, "vary.constants.a: expected a mapping"),
        ({"runs": 3, "vary": {"constants": {"a": {"as": "b"}, "b2": HALF}}}, "a: as: no input 'b'.*b2"),
        (
            {"runs": 3, "vary": {"constants": {"a": {"as": "b"}, "b": {"sd": 1}}}},
            "only entries that change by a percent",
        ),
        ({"runs": 3, "vary": {"constants": {"a": {"as": "b", "to": 1}, "b": HALF}}}, "as: stands alone"),
        (
            {
                "runs": 3,
                "vary": {
                    "constants": {"a": {**HALF, "name": "x"}, "b": {"as": "a"}},
                    "skims": {"a": {**HALF, "name": "y"}},
                },
            },
            "b: as: 'a' is an entry of two headings: name its input, x or y",
        ),
        ({"runs": 3, "vary": {"skims": {"a": {"from": 1, "to": 2}}}}, "a skim changes by a percent"),
        ({"runs": 3, "vary": {"constants": {"a": {"values": ["x", "y"]}}}}, "only an option takes names"),
        ({"runs": 3, "vary": {"options": {"a": {"from": 1, "to": 2}}}}, "an option takes values:"),
        (
            {"runs": 3, "vary": {"constants": {"a": {**HALF, "name": "b"}, "b": HALF}}},
            "s.yaml:8: vary: constants: b: studies/s.yaml:4: a is called 'b' too",
        ),
        ({"runs": 3, "scenarios": ["base"], "vary": {"constants": {"a": HALF}}}, "base is the project itself"),
        (
            {"runs": 3, "scenarios": ["cheap", "chaep"], "vary": {"constants": {"a": HALF}}},
            "s.yaml:4: scenarios: the project has no scenarios/chaep.yaml.*cheap",
        ),
        ({"runs": 3, "keep": "all", "vary": {"constants": {"a": HALF}}}, "keep: is results or runs"),
    ]:
        (city / "studies" / "s.yaml").write_text(yaml.safe_dump(body, sort_keys=False, default_flow_style=False))
        with pytest.raises(SpecError, match=match):
            studies.read(ProjectDecl.load(city).chain, "s")


def test_a_study_that_is_not_there(city):
    study(city, {"constants": {"walk_limit": HALF}})
    with pytest.raises(SpecError, match="no studies/ss.yaml; closest: s"):
        studies.read(ProjectDecl.load(city).chain, "ss")


# ------------------------------------------------------------------ what the entries stand for, and the run's file
@pytest.mark.parametrize("written", ["tour_mode: cheap.csv", "tour_mode: {b_cost: -0.7, b_pass: 0.1}"])
def test_the_file_of_a_run_holds_what_it_drew_over_what_the_scenario_changes(city, written):
    cheap = city / "scenarios" / "cheap.yaml"
    cheap.write_text(cheap.read_text().replace("tour_mode: cheap.csv", written))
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
        ((_, csv, *_),) = decl.scenario.rows
        rows = coefficient_rows.read(csv, "")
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


def test_the_file_of_a_run_has_the_groups_of_the_scenario(city):
    said = {"old": {"constants": {"walk_limit": 1}, "skims": {"times": {"*_fare": 0}}}}
    (city / "scenarios/older.yaml").write_text(yaml.safe_dump({"groups": said}))
    s = study(city, {"constants": {"walk_limit": HALF}})
    files, _ = Changes.of(s, ProjectDecl.load(city, scenario="older"), SKIMS).files({"walk_limit": 0.5}, "r_001", "")
    assert yaml.safe_load(files["r_001.yaml"])["groups"] == said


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
    assert [of.seen(i, 0.5) for i in s.inputs] == [3.5, 1.5, 1.5, 1.5] and of.seen("*_fare", -2) == 0
    draws = [{"walk_limit": -4, "fares": 0, "ferries": -1.5, "*_fare": -2}, dict.fromkeys(s.inputs, 0)]
    assert of.notes(draws) == [
        "walk_limit: changes its sign in 1 of 2 draws",
        "ferries: changes its sign in 1 of 2 draws",
        "*_fare: 1 of 2 draws go below 0, where a skim stays at 0",
    ]
    assert yaml.safe_load(of.files(draws[0], "x", "")[0]["x.yaml"])["skims"] == {"times": {"*_fare": 0.0}}
    unmade = Changes.of(s, ProjectDecl.load(city), None)
    assert unmade.said("*_fare") == "skims"


def test_an_entry_the_project_cannot_vary(city):
    for vary, scenario, match in [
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
        ({"options": {"sample": {"values": [1, 2]}}}, None, "sample: says how a run is made"),
        (
            {"coefficients": {"tour_mode": {"b_cost": {"from": -1, "to": 0}}}},
            "cheap",
            r"cheap sets b_cost itself \(scenarios/cheap.yaml:2\)",
        ),
    ]:
        s = study(city, vary)
        with pytest.raises(SpecError, match=match):
            Changes.of(s, ProjectDecl.load(city, scenario=scenario), SKIMS)


def test_a_project_without_skims_varies_none(tmp_path):
    project = copy_city(tmp_path / "city")
    s = study(project, {"skims": {"bus_fare": HALF}})
    for named in (None, []):  # whether its store is looked for or not: the entry is at fault, not the name of a skim
        with pytest.raises(SpecError, match="vary: skims: bus_fare: project.yaml names no skims:"):
            Changes.of(s, ProjectDecl.load(project), named)


def test_a_coefficient_of_a_logsum_varies_by_the_name_a_changed_row_has(city):
    """Every number that `coefficients:` of a scenario can change can vary, by the same name."""
    s = study(city, {"coefficients": {"tour_mode": {"mu": {"sd": "5%"}}}})
    files, _ = Changes.of(s, ProjectDecl.load(city), None).files({"mu": 0.1}, "r", "")
    assert pl.read_csv(files["r.tour_mode.csv"].encode()).rows() == [("mu", "auto", 0.77), ("mu", "pt", 0.66)]


def drawn(project, vary, draws, scenario=None, folder="travel"):
    """What a run of the study reads: its project, and {(name, index): {column: value}} of each coefficients file that
    it changes."""
    of = Changes.of(study(project, vary), ProjectDecl.load(project, scenario=scenario), SKIMS)
    for name, text in of.files(draws, "r_001", "")[0].items():
        (project / name).write_text(text)
    decl = ProjectDecl.load(project, scenario=str(project / "r_001.yaml"))
    rows = {}
    for file, changed in decl.load_package(folder).changed.items():
        for row in pl.read_csv(changed, comment_prefix="#").rows(named=True):
            key = row.pop("name"), row.pop("index") or ""
            rows.setdefault(file.name, {})[key] = {k: v for k, v in row.items() if v is not None}
    return of, decl, rows


def test_the_file_of_a_run_holds_what_the_scenarios_say_that_its_own_starts_from(city):
    """One file, which starts from none: what the study varies is over the nearest value, and the rest stays."""
    (city / "scenarios" / "2050.yaml").write_text(
        "constants: {walk_limit: 4, free: 1}\ncoefficients: {tour_mode: {b_cost: -0.5, b_pass: 0.3}}\n"
        "skims: {times: {bus_fare: 2, car_time: 1.5}}\n"
    )
    toll = "extends: 2050\ncoefficients: {tour_mode: {b_cost: -1}}\nskims: {times: {train_fare: 3}}\n"
    (city / "scenarios" / "toll.yaml").write_text(toll)
    vary = {
        "constants": {"walk_limit": HALF},
        "coefficients": {"tour_mode": {"b_cost": HALF}},
        "skims": {"*_fare": {**HALF, "name": "fares"}},
    }
    _, decl, rows = drawn(city, vary, {"walk_limit": 0.5, "b_cost": 0.5, "fares": 0.5}, "toll")
    assert decl.scenario.extends is None and decl.constants.values["free"] == 1
    assert decl.constants.values["walk_limit"] == 6
    assert rows["tour_mode.csv"]["b_cost", ""] == {"value": -1.5}
    assert rows["tour_mode.csv"]["b_pass", ""] == {"value": 0.3}
    assert decl.scaling.of(SKIMS) == {"bus_fare": 3, "train_fare": 4.5, "car_time": 1.5}


def test_what_a_scenario_sets_to_0_or_switches_off_does_not_vary_in_it(city):
    (city / "scenarios" / "free.yaml").write_text(
        "constants: {walk_limit: 0, fares: {bus: 0}}\ncoefficients: {tour_mode: free.csv}\n"
    )
    (city / "scenarios" / "free.csv").write_text("name,index,value\nb_cost,,0\nmu,pt,-999\n")
    vary = {
        "constants": {"walk_limit": HALF, "fares": HALF},
        "coefficients": {"tour_mode": {"b_cost": HALF, "mu[pt]": {**HALF, "name": "pt"}}},
    }
    draws = {"walk_limit": 0.5, "fares": 0.5, "b_cost": 0.5, "pt": 0.5}
    of, decl, rows = drawn(city, vary, draws, "free")
    assert decl.constants.values == {"walk_limit": 0, "free": 0, "fares": {"train": 1.5, "bus": 0}}
    assert [rows["tour_mode.csv"][r] for r in (("b_cost", ""), ("mu", "pt"))] == [{"value": 0}, {"value": -999}]
    assert of.notes([draws]) == [
        f"{what}: free has it at 0 or switched off, so it does not vary there"
        for what in ("walk_limit", "b_cost", "mu[pt]")
    ]


def test_a_range_in_the_numbers_own_unit_beside_what_a_scenario_sets_to_0(city):
    (city / "scenarios" / "free.yaml").write_text("constants: {walk_limit: 0}\ncoefficients: {tour_mode: free.csv}\n")
    (city / "scenarios" / "free.csv").write_text("name,index,value\nb_cost,,0\n")
    sd = {"sd": 0.5}
    vary = {"constants": {"walk_limit": sd, "free": sd}, "coefficients": {"tour_mode": {"b_cost": sd}}}
    draws = {"walk_limit": 0.5, "free": 0.5, "b_cost": 0.5}
    _, decl, rows = drawn(city, vary, draws, "free")
    assert decl.constants.values["walk_limit"] == 0 and rows["tour_mode.csv"]["b_cost", ""] == {"value": 0}
    assert decl.constants.values["free"] == 0.5  # the project's own 0 varies


def test_an_option_that_is_a_number_in_the_project_and_a_word_in_a_draw(city):
    of = Changes.of(study(city, {"options": {"firms": {"values": ["all", 500]}}}), ProjectDecl.load(city), None)
    assert of.notes([{"firms": "all"}, {"firms": 500}]) == []


def test_a_scenario_that_changes_the_same_number_in_other_words(city):
    """1 and '1' are one key of a constant's table, and low / train is low/train."""
    (city / "constants.yaml").write_text("by_size: {1: 2.0, 2: 3.0}\n")
    (city / "scenarios" / "odd.yaml").write_text("constants: {by_size: {1: 5}}\ncoefficients: {tour_mode: odd.csv}\n")
    (city / "scenarios" / "odd.csv").write_text("name,index,value\nasc,low / train,0.4\nb_pass,,0.1\n")
    vary = {"constants": {"by_size": HALF}, "coefficients": {"tour_mode": {"asc[low/*]": {**HALF, "name": "low"}}}}
    _, decl, rows = drawn(city, vary, {"by_size": 0.5, "low": -0.5}, "odd")
    assert decl.constants.values == {"by_size": {"1": 7.5, "2": 4.5}}
    assert rows["tour_mode.csv"]["asc", "low"] == {"shared_ride": -0.75, "train": 0.2, "bus": 0.15}
    assert rows["tour_mode.csv"]["b_pass", ""] == {"value": 0.1}


def test_a_scenario_whose_row_lists_several_keys_of_what_varies(city):
    """low|high/bus is two numbers, and a run draws each of them, or one and leaves the other to the scenario."""
    (city / "scenarios" / "bus.yaml").write_text("coefficients: {tour_mode: bus.csv}\n")
    (city / "scenarios" / "bus.csv").write_text("name,index,value\nasc,low|high/bus,0.9\nb_pass,,0.1\n")
    for vary, low, high in (("asc", 1.35, 1.35), ("asc[low/bus]", 1.35, 0.9)):
        _, _, rows = drawn(city, {"coefficients": {"tour_mode": {vary: {**HALF, "name": "x"}}}}, {"x": 0.5}, "bus")
        assert [rows["tour_mode.csv"]["asc", key]["bus"] for key in ("low", "high")] == pytest.approx([low, high])
        assert rows["tour_mode.csv"]["b_pass", ""] == {"value": 0.1}


def test_a_scenario_that_changes_the_same_number_by_a_logsum(tmp_path):
    project = copy_with_destination(tmp_path / "city")
    (project / "scenarios").mkdir()
    (project / "scenarios" / "a.yaml").write_text("coefficients: {tour_destination: a.csv}\n")
    (project / "scenarios" / "a.csv").write_text("name,index,value\nlogsum.tour_mode.b_cost,,-0.7\n")
    _, _, rows = drawn(project, {"coefficients": {"tour_mode": {"b_cost": HALF}}}, {"b_cost": 0.5}, "a")
    assert rows["tour_mode.csv"]["b_cost", ""] == {"value": -1.05}


def test_two_packages_with_a_file_of_one_name(tmp_path):
    project = copy_city(tmp_path / "city", "travel", "landuse", "housing")
    for package, model in (("landuse", "firm_relocation"), ("housing", "household_move")):
        models = project / "packages" / package / "models"
        (models / f"{model}.csv").rename(models / "move.csv")
        for file in (models / f"{model}.yaml", models / "move.csv"):
            file.write_text(file.read_text().replace(f"{model}.csv", "move.csv").replace("asc_move_home", "asc_move"))
    vary = {"coefficients": {"firm_relocation": {"asc_move": HALF}, "household_move": {"asc_move": HALF}}}
    draws = {"firm_relocation.asc_move": 0.5, "household_move.asc_move": -0.5}
    _, _, rows = drawn(project, vary, draws, folder="housing")
    assert rows == {"move.csv": {("asc_move", ""): {"move": -1.45}}}


def test_one_of_the_values_a_row_lists_and_a_model_of_several_files(tmp_path):
    """Of coef_ivt,work|univ only work changes; and income_under_30k is in two files of cdap: the one that is read."""
    project = tmp_path / "sandag"
    project.mkdir()
    (project / "project.yaml").write_text("extends: activitysim/sandag\n")
    vary = {"cdap": {"income_under_30k": HALF}, "trip_mode_choice": {"coef_ivt[work]": HALF}}
    draws = {"income_under_30k": 0.5, "coef_ivt[work]": 0.5}
    s = study(project, {"coefficients": vary})
    decl = ProjectDecl.load(project)
    of = Changes.of(s, decl, None)
    assert [n.cell.file.name for n in of.numbers] == ["cdap_joint_tour.csv", "trip_mode_choice.csv"]
    _, _, rows = drawn(project, {"coefficients": vary}, draws, folder="activitysim")
    ivt = rows["trip_mode_choice.csv"]
    assert (ivt["coef_ivt", "work"], ivt["coef_ivt", "univ"]) == ({"value": -0.048}, {"value": -0.032})


def test_a_row_for_any_key_varies_beside_the_rows_that_are_nearer(city):
    models = city / "packages" / "travel" / "models"
    spec = models / "tour_mode.yaml"
    reads = "\n  - (p.q[income_group] + p.q[income_group, income_group]) * cost\n"
    spec.write_text(spec.read_text().replace("\nutilities:\n", f"\nutilities:{reads}"))
    with (models / "tour_mode.csv").open("a") as f:
        f.write("q,*/*,2\nq,*,1\n")
    s = study(city, {"coefficients": {"tour_mode": {"q": HALF}}})
    files, _ = Changes.of(s, ProjectDecl.load(city), SKIMS).files({"q": 0.5}, "r", "")
    assert pl.read_csv(files["r.tour_mode.csv"].encode()).rows() == [("q", "*/*", 3.0), ("q", "*", 1.5)]


def test_a_skim_that_a_step_writes_and_an_entry_that_nothing_reads(tmp_path):
    project = copy_loop(tmp_path / "city")
    (project / "constants.yaml").write_text("dead: 3\n")
    with (project / "project.yaml").open("a") as f:
        f.write("skims: skims\n")
    graph = describe(project)
    vary = {"skims": {"car_time": HALF}}
    with pytest.raises(SpecError, match="s.yaml:4: vary: skims: car_time: fits car_time, which the step assign writes"):
        Changes.of(study(project, vary), ProjectDecl.load(project), None).against(graph)
    vary = {"skims": {"*_fare": HALF, "spare": HALF}, "constants": {"dead": HALF}}
    of = Changes.of(study(project, vary), ProjectDecl.load(project), [*SKIMS, "spare"])
    assert of.against(graph) == [
        f"{n}: no step of the run reads it, so no result moves with it" for n in ("spare", "dead")
    ]
