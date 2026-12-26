"""The loop: block and od_matrices: demand and supply repeated until demand settles."""

import numpy as np
import polars as pl
import pytest
import yaml
from polars.testing import assert_frame_equal

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.core.packages.decl import Declarations, PackageDecl, StepDecl
from choicegraph.core.packages.runplan import make_run_plan, parse_run
from choicegraph.core.project import load
from choicegraph.core.steps.package_files import load_package
from choicegraph.core.tables.matrices import Cells, Msa, OdMatrices, settings, sum_trips
from choicegraph.errors import DataError, SpecError
from citydata import copy_city, copy_loop
from sequence_project import make

# ------------------------------------------------------------------ trips to matrices

OPTIONS = {
    "from": "tours",
    "legs": [("o", "d", "out"), ("d", "o", "back")],
    "classes": {
        "car": {"modes": ["drive", "share"], "occupancy": {"share": 2.0}},
        "transit": {"modes": ["bus"], "occupancy": {}},
    },
}
TOURS = pl.DataFrame(
    {"tour_id": [1, 2, 3], "o": [10, 20, 30], "d": [20, 30, 10], "out": ["AM"] * 3, "back": ["PM"] * 3}
)


def test_trips_sum_by_class_and_period_with_both_legs():
    modes = pl.DataFrame({"key": [1, 2, 3], "mode": ["drive", "share", "bus"], "weight": [1.0, 1.0, 3.0]})
    m = sum_trips("t", "demand", TOURS, "tour_id", OPTIONS, modes, np.array([30, 10, 20]))
    assert m.keys() == [("car", "AM"), ("car", "PM"), ("transit", "AM"), ("transit", "PM")]
    pos = {30: 0, 10: 1, 20: 2}
    car_am = m.dense(("car", "AM"))
    assert car_am[pos[10], pos[20]] == 1 and car_am[pos[20], pos[30]] == 0.5  # two people share a car
    assert m.dense(("car", "PM"))[pos[20], pos[10]] == 1  # the return leg runs destination to origin
    assert m.dense(("transit", "AM"))[pos[30], pos[10]] == 3 and m.total() == 2 * (1.5 + 3)
    frame = m.frame()
    assert frame.height == 6 and frame["trips"].sum() == pytest.approx(9)


def test_fractional_choices_count_weight_times_probability():
    modes = pl.DataFrame({"key": [1, 1], "mode": ["drive", "bus"], "weight": [0.25, 0.75]})
    m = sum_trips("t", "demand", TOURS.head(1), "tour_id", OPTIONS, modes, np.array([10, 20, 30]))
    assert m.dense(("car", "AM"))[0, 1] == 0.25 and m.dense(("transit", "AM"))[0, 1] == 0.75


def test_a_class_without_modes_counts_every_row_by_its_weight():
    opts = {"from": "trucks", "legs": [("o", "d", None)], "classes": {"truck": {"modes": [], "occupancy": {}}}}
    rows = TOURS.with_columns(weight=pl.Series([2.0, 1.0, 1.0]))
    m = sum_trips("t", "trucks", rows, "tour_id", opts, None, np.array([10, 20, 30]))
    assert m.keys() == [("truck", "all")] and m.dense(("truck", "all"))[0, 1] == 2


@pytest.mark.parametrize("modes", [[1, 2], ["1", "2"]])
def test_codes_in_columns_of_floats_are_found(modes):
    """An empty cell makes a column of codes one of floats."""
    opts = {"origin": "o", "destination": "d", "period": "out", "mode_column": "mode", "from": "tours"}
    opts["classes"] = {"car": {"modes": modes, "occupancy": {modes[1]: 2}}, "bus": {"modes": [3]}}
    name, options = settings({"od_matrices": opts}, "x", lambda _: None)
    rows = TOURS.with_columns(mode=pl.Series([1.0, 2.0, 3.0]), out=pl.Series([8.0, 8.0, 9.0]))
    m = sum_trips("t", name, rows, "tour_id", options, None, np.array([10, 20, 30]))
    assert m.keys() == [("bus", "9"), ("car", "8")] and m.dense(("car", "8")).sum() == 1.5


def test_zones_outside_the_skims_and_missing_zones_are_refused():
    modes = pl.DataFrame({"key": [1, 2, 3], "mode": ["drive"] * 3, "weight": [1.0] * 3})
    with pytest.raises(DataError, match=r"not in the skims: \[30\]"):
        sum_trips("t", "demand", TOURS, "tour_id", OPTIONS, modes, np.array([10, 20]))
    gap = TOURS.with_columns(d=pl.Series([20, None, 10]))
    with pytest.raises(DataError, match="1 rows of tours have no d"):
        sum_trips("t", "demand", gap, "tour_id", OPTIONS, modes, np.array([10, 20, 30]))


def test_a_class_of_a_files_trips_takes_the_runs_only_when_it_lists_them(tmp_path):
    """The assignment reads the same classes, which is why trips: and skims: are among their keys."""
    file = tmp_path / "supply.yaml"
    opts = {"origin": "o", "destination": "d", "period": "out", "mode": "mode", "from": "tours"}
    opts["classes"] = "supply.yaml#classes"
    file.write_text(
        "classes:\n  car: {modes: [drive], trips: CARS}\n  truck: {trips: TRUCKS}\n"
        "  van: {trips: VANS, skims: {time: van_time}, modes: []}\n"
    )
    assert list(settings({"od_matrices": opts}, "x", lambda _: file)[1]["classes"]) == ["car"]
    file.write_text(file.read_text().replace(", modes: []", ""))
    with pytest.raises(SpecError, match=r"van has trips: and skims:; list under modes: whose trips"):
        settings({"od_matrices": opts}, "x", lambda _: file)


def test_msa_averages_the_iterations_after_the_first_and_measures_the_move():
    def mats(v):
        return OdMatrices("demand", np.array([1, 2]), {("car", "AM"): Cells(np.arange(4), np.full(4, float(v)))})

    msa = Msa()
    assert msa.add(mats(4)) == (0.0, 0.0)
    assert msa.add(mats(2)) == (8.0, 16.0)  # |2 - 4| in 4 cells, over 4 x 4 trips
    assert msa.average is not None and msa.average.dense(("car", "AM"))[0, 0] == pytest.approx(2)  # the first left out
    assert msa.add(mats(8)) == (24.0, 8.0)  # |8 - 2| in 4 cells, over the average's 4 x 2 trips
    assert msa.average.dense(("car", "AM"))[0, 0] == pytest.approx(5)  # (2 + 8) / 2
    msa.add(mats(2))
    assert msa.average.dense(("car", "AM"))[0, 0] == pytest.approx(4)  # (2 + 8 + 2) / 3


def _sparse(cells: dict[tuple[str, str], dict[int, float]]) -> OdMatrices:
    """Matrices on 3 zones from {key: {cell number: trips}}."""
    return OdMatrices(
        "demand",
        np.array([5, 6, 7]),
        {k: Cells(np.array(sorted(c), dtype=np.int32), np.array([c[i] for i in sorted(c)])) for k, c in cells.items()},
    )


def test_msa_and_scaled_match_dense_arithmetic_with_cells_on_one_side_only():
    runs = [
        {("car", "AM"): {0: 4.0, 5: 1.0}, ("car", "PM"): {8: 2.0}},
        {("car", "AM"): {5: 3.0, 7: 2.0}, ("truck", "AM"): {1: 1.0}},
        {("car", "AM"): {0: 1.0, 7: 5.0}},
    ]
    msa, dense = Msa(), {}
    for count, run in enumerate(runs, 1):
        raw = _sparse(run)
        have = {k: raw.dense(k) for k in raw.keys()}
        if count == 1:
            want, dense = (0.0, 0.0), {k: v.copy() for k, v in have.items()}
        else:
            moved = base = 0.0
            for k in sorted(set(dense) | set(have)):
                a = dense.get(k, np.zeros((3, 3)))
                r = have.get(k, np.zeros((3, 3)))
                moved, base = moved + np.abs(r - a).sum(), base + a.sum()
                dense[k] = a + (r - a) / (count - 1)  # the first iteration leaves the average
            want = (moved, base)
        assert msa.add(raw) == pytest.approx(want, rel=1e-12)
        assert msa.average is not None and msa.average.keys() == sorted(dense)
        for k, m in dense.items():
            assert np.allclose(msa.average.dense(k), m, rtol=1e-12, atol=0)
    assert msa.average.total() == pytest.approx(sum(m.sum() for m in dense.values()))
    raw = _sparse(runs[0])
    half = raw.scaled(0.5)
    assert half.sparse[("car", "AM")].cell is raw.sparse[("car", "AM")].cell  # the cell numbers are shared
    assert np.array_equal(half.dense(("car", "AM")), raw.dense(("car", "AM")) * 0.5)
    assert raw.get(("bus", "AM")) is None and ("car", "AM") in raw
    with pytest.raises(KeyError, match="has no class and period"):
        raw.dense(("bus", "AM"))
    frame = raw.frame()
    assert frame["origin"].to_list() == [5, 6, 7] and frame["destination"].to_list() == [5, 7, 7]  # cells 0, 5, 8
    assert frame["trips"].to_list() == [4.0, 1.0, 2.0] and frame["class"].to_list() == ["car"] * 3


# ------------------------------------------------------------------ the travel loop

STEPS = """  - stage: demand_supply
    model: models/tour_mode.yaml
  - od_matrices:
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
  - python: steps.assign
    reads: [od_matrices.demand]
    skims: [car_time]
    writes: [skims.car_time]
"""

RUN = """run:
  - travel.travel
  - loop:
      name: demand_supply
      max_iterations: {n}
{until}{keep}      steps: [travel.demand_supply]
  - travel.summary
"""

UNTIL = "      until: {demand_change: 0.01}\n"


SUPPLY = """classes:
  car: {modes: [drive_alone, shared_ride], occupancy: {shared_ride: 2}, pce: 1}
  truck: {from: trucks, pce: 2.5}
  outside: {trips: OUTSIDE_CARS, pce: 1}
"""

ASSIGN = """

def assign(step):
    m = step.matrices("demand")
    with step.write_skims() as w:
        for period in ("AM", "IP"):
            cars = m.dense(("car", period)).sum() if ("car", period) in m else 0.0
            w.add("car_time", period, {time})
    step.report(gap=1e-5, vehicle_hours=float(m.total()))
"""


def project(tmp_path, n=6, time="np.full((25, 25), 5 + cars / 4)", keep="", step=None, until=True):
    """The city's travel package with its tour mode step, a matrices step and an assignment step in a loop of
    run: (`step`: those steps as YAML, outside a loop instead)."""
    proj = tmp_path / "proj"
    copy_city(proj)
    pkg = proj / "packages" / "travel"
    code = (pkg / "steps.py").read_text()
    (pkg / "steps.py").write_text(code + ASSIGN.replace("{time}", time))
    (pkg / "supply.yaml").write_text(SUPPLY)
    text = (pkg / "package.yaml").read_text()
    text = text.replace("  - model: models/tour_mode.yaml\n", step or STEPS)
    if step is None:
        text = text.replace(
            "  - python: steps.accessibility\n", "  - stage: summary\n    python: steps.accessibility\n"
        )
        y = (proj / "project.yaml").read_text()
        run = RUN.format(n=n, until=UNTIL if until else "", keep=keep).rstrip("\n")
        (proj / "project.yaml").write_text(y.replace("run: [travel]", run))
    (pkg / "package.yaml").write_text(text)
    return proj


def test_the_loop_repeats_until_demand_settles(tmp_path):
    proj = project(tmp_path)
    g = describe(proj)
    assert not g.problems
    assert any(e.label == "matrices" for e in g.edges)
    assert any("in loop demand_supply: repeats up to 6 times" in d for n in g.nodes.values() for d in n.detail)
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 300})
    cg.run_package("travel")
    loops = cg.log.loops
    n = loops.height
    assert n == 6 and loops["iteration"].to_list() == list(range(1, n + 1))  # stopped by max_iterations
    assert loops["demand_change"][0] is None and loops["skim_change"].drop_nulls().len() == n
    assert loops["gap"].to_list() == [1e-5] * n and "vehicle_hours" in loops.columns
    assert not loops["converged"].any() and loops["demand_change"][-1] > 0.01
    assert loops["skim_change"].to_list() == sorted(loops["skim_change"].to_list(), reverse=True)  # settling
    # the log keeps the last iteration's choices, once per tour
    tours = cg.view("tours").height
    assert cg.log.frame.filter(model="tour_mode").height == tours
    assert cg.log.skims.filter(model="tour_mode")["iteration"].to_list() == [n - 1]  # read the version before
    assert len(cg.world.skim_catalog.versions()) == 2  # the final version and the one before
    # the final averaged demand is kept next to the choices
    demand = cg.log.demand
    assert set(demand["name"]) == {"demand"} and set(demand["class"]) == {"car"}
    assert demand["trips"].sum() == pytest.approx(loops["trips"][-1])
    assert demand["trips"].sum() == pytest.approx(loops["vehicle_hours"][-1])
    # the accessibility step after the loop ran once, on the final choices
    assert cg.world.measure("travel.logsum") is not None
    saved = load(cg.save(tmp_path / "out"))
    assert saved.log.loops.equals(loops) and saved.log.demand.sort(pl.all()).equals(demand.sort(pl.all()))


def test_skims_that_do_not_move_stop_the_loop_on_the_second_iteration(tmp_path):
    # the same draws every iteration: with the same skims, every choice repeats
    time = 'step.skims.matrix("car_time", period)'  # the skims the iteration read, written back
    cg = choicegraph.open(project(tmp_path, time=time), run_dir=tmp_path / "run", options={"households": 200})
    cg.run_package("travel")
    loops = cg.log.loops
    assert loops["iteration"].to_list() == [1, 2]
    assert loops["demand_change"][1] == 0 and loops["converged"][1]
    assert loops["skim_change"][1] == 0  # the second version repeats the first


def test_without_until_the_loop_runs_every_iteration_and_keeps_all_versions(tmp_path):
    cg = choicegraph.open(
        project(tmp_path, n=3, keep="      keep_versions: all\n", until=False),
        run_dir=tmp_path / "run",
        options={"households": 100},
    )
    cg.run_package("travel")
    assert cg.log.loops["iteration"].to_list() == [1, 2, 3]
    assert len(cg.world.skim_catalog.versions()) == 3
    cg.run_package("travel")  # a re-run starts its loop rows afresh
    assert cg.log.loops["iteration"].to_list() == [1, 2, 3]


@pytest.mark.parametrize("step", ["tour_mode", "assign"])
@pytest.mark.parametrize(("keep", "writes"), [("1", 1), ("2", 2)])
def test_run_until_in_a_loop_that_keeps_few_versions_gives_the_skims_the_step_read(tmp_path, step, keep, writes):
    def stopped(keep):
        proj = project(tmp_path / keep, n=3, keep=f"      keep_versions: {keep}\n", until=False)
        steps = proj / "packages" / "travel" / "steps.py"
        again = f"\n\nonce = assign\n\n\ndef assign(step):\n    for _ in range({writes}):\n        once(step)\n"
        steps.write_text(steps.read_text() + again)
        cg = choicegraph.open(proj, run_dir=tmp_path / keep / "run", options={"households": 100})
        return cg.run_until(step)

    one, every = stopped(keep), stopped("all")
    assert one.world.skim_catalog.versions()[-1].iteration == 2 * writes  # the third pass read what the second wrote
    times = [np.asarray(cg.world.current_skims().matrix("car_time", "AM")) for cg in (one, every)]
    assert np.array_equal(*times)


KEEP = """

once = assign


def assign(step):
    last = step.kept()
    step.report(before=-1 if last is None else last, goes_on=step.goes_on)
    step.keep(1 if last is None else last + 1)
    once(step)
"""


@pytest.mark.parametrize("n, goes_on", [(3, [1, 0, 0]), (1, [0])])
def test_a_step_keeps_something_for_its_next_pass(tmp_path, n, goes_on):
    proj = project(tmp_path, n=n, until=False)
    steps = proj / "packages" / "travel" / "steps.py"
    steps.write_text(steps.read_text() + KEEP)
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 100})
    for _ in range(2):  # a run again starts with nothing kept
        cg.run_package("travel")
        assert cg.log.loops["before"].to_list() == [-1, 1, 2][:n] and cg.log.loops["goes_on"].to_list() == goes_on


def test_a_fractional_run_sums_probabilities(tmp_path):
    cg = choicegraph.open(
        project(tmp_path, n=1), run_dir=tmp_path / "run", options={"households": 100, "segment_size": 5}
    )
    cg.run_package("travel", mode="fractional")
    log = cg.log.labelled(cg.log.frame.filter(model="tour_mode"))
    want = log.filter(pl.col("label") == "drive_alone")["weight"].sum() + 0.5 * (
        log.filter(pl.col("label") == "shared_ride")["weight"].sum()
    )
    assert cg.log.demand["trips"].sum() == pytest.approx(want)


def test_report_and_matrices_outside_a_loop(tmp_path):
    step = """  - model: models/tour_mode.yaml
  - od_matrices: {from: tours, mode: tour_mode, origin: home_zone, destination: dest_zone, classes: supply.yaml#classes}
  - python: steps.assign
    reads: [od_matrices.demand]
    writes: [skims.car_time]
"""
    proj = project(tmp_path, step=step)
    assert not describe(proj).problems
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 100})
    with pytest.raises(SpecError, match="report\\(\\) is for a step inside a loop"):
        cg.run_package("travel")
    steps = proj / "packages" / "travel" / "steps.py"
    steps.write_text(steps.read_text() + KEEP.replace("    step.report", "    assert not step.goes_on  # step.report"))
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 100})
    with pytest.raises(SpecError, match="keep\\(\\) is for the passes of a loop:, and this has no other pass"):
        cg.run_package("travel")
    assert cg._matrices["demand"].keys() == [("car", "all")]  # one period without period:
    assert cg.log.loops.height == 0 and cg.log.demand.height == 0


def test_a_step_reading_matrices_it_does_not_name_is_refused(tmp_path):
    proj = project(tmp_path)
    pkg = proj / "packages" / "travel" / "package.yaml"
    pkg.write_text(pkg.read_text().replace("reads: [od_matrices.demand]", "reads: [tours]"))
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 50})
    with pytest.raises(SpecError, match="reads 'od_matrices.demand', which is not under reads"):
        cg.run_package("travel")


@pytest.mark.parametrize(
    "old, new, problem",
    [
        ("reads: [od_matrices.demand]", "reads: [od_matrices.flows]", "no od_matrices step is named 'flows'"),
        ("destination: dest_zone", "destination: work_zone", "reads tours.work_zone, which tours does not declare"),
        ("mode: tour_mode", "mode: mode_choice", "mode: 'mode_choice' is not a model that runs before it"),
        ("from: tours\n", "from: legs\n", "from: 'legs' is not a declared table"),
        (
            "classes: supply.yaml#classes",
            "classes: {car: {modes: [drive_alon]}}",
            "class car: modes: 'drive_alon' is not a mode of tours; did you mean 'drive_alone'?",
        ),
    ],
)
def test_lint_checks_the_od_matrices_step(tmp_path, old, new, problem):
    proj = project(tmp_path)
    pkg = proj / "packages" / "travel" / "package.yaml"
    pkg.write_text(pkg.read_text().replace(old, new))
    assert any(problem in p for p in describe(proj).problems), describe(proj).problems


# ------------------------------------------------------------------ the grammar


def package(tmp_path, steps: str):
    pkg = tmp_path / "pkg"
    pkg.mkdir(exist_ok=True)
    (pkg / "supply.yaml").write_text(SUPPLY)
    (pkg / "package.yaml").write_text("package: p\nsteps:\n" + steps)
    return pkg


STEPS_ONLY = """  - python: steps.a
    reads: []
    writes: []
  - stage: l
    python: steps.b
    reads: []
    writes: []
  - od_matrices: {from: tours, origin: o, destination: d, period: {outbound: s, return: e}, classes: {all: {}}}
"""

RUN_ONLY = """- p.p
- loop:
    name: l
    max_iterations: 3
    steps: [p.l]
"""


def plan_of(tmp_path, run: str = RUN_ONLY, steps: str = STEPS_ONLY):
    pkg = load_package(package(tmp_path, steps))
    decl = Declarations()
    decl.add(pkg)
    return pkg, make_run_plan(decl, parse_run(yaml.safe_load(run)))


def test_a_loop_of_run_is_a_span_of_the_plan(tmp_path):
    pkg, plan = plan_of(tmp_path)
    assert [s.label for s in pkg.steps] == ["a", "b", "od_matrices.demand"]
    assert plan.steps == [("p", 0), ("p", 1), ("p", 2)] and plan.stages == ["p", "l", "l"]
    (loop,) = plan.loops
    assert (loop.first, loop.last, loop.max_iterations, loop.demand_change, loop.keep_versions) == (1, 2, 3, None, 2)
    assert plan.loop_at(1) is loop and plan.loop_at(0) is None and plan.loop_of(2) is loop
    assert pkg.steps[2].options["legs"] == [("o", "d", "s"), ("d", "o", "e")]
    assert pkg.steps[1].stage == "l" and "loop" not in pkg.steps[0].options


def test_a_loop_in_a_package_says_to_move_it_to_run(tmp_path):
    text = "  - loop:\n      name: l\n      max_iterations: 2\n      steps:\n        - python: steps.b\n"
    with pytest.raises(SpecError, match="loop: is not part of a package; put it in project.yaml, under run:"):
        load_package(package(tmp_path, text))


def test_classes_come_from_a_file_and_skip_other_tables(tmp_path):
    steps = "  - od_matrices: {from: tours, mode: m, origin: o, destination: d, classes: supply.yaml#classes}\n"
    (step,) = load_package(package(tmp_path, steps)).steps
    assert step.options["classes"] == {
        "car": {"modes": ["drive_alone", "shared_ride"], "occupancy": {"shared_ride": 2.0}}
    }


def test_a_shared_classes_file_may_hold_an_assignments_keys_but_no_misspelt_one(tmp_path):
    steps = "  - od_matrices: {from: tours, mode: m, origin: o, destination: d, classes: supply.yaml#classes}\n"
    pkg = package(tmp_path, steps)
    supply = pkg / "supply.yaml"
    supply.write_text("classes: {car: {modes: [drive], cost: toll, skims: {time: CAR_TIME}}}\n")
    assert load_package(pkg).steps[0].options["classes"] == {"car": {"modes": ["drive"], "occupancy": {}}}
    supply.write_text("classes: {car: {mode: [drive], cost: toll}}\n")
    with pytest.raises(SpecError, match="class car has an unknown key 'mode'; did you mean 'modes'"):
        load_package(pkg)


def test_the_grammar_rejects_bad_settings(tmp_path):
    cases = {
        "average: {matrices: flows}": "average: takes",
        "until: {gap: 1}": "until: takes",
        "until: {demand_change: 0}": "demand_change: must be a number above 0",
        "keep_versions: last": "keep_versions: is a whole number",
        "every: 2": r"unknown keys \['every'\]",
    }
    for setting, error in cases.items():
        text = RUN_ONLY.replace("max_iterations: 3", f"max_iterations: 3\n    {setting}")
        with pytest.raises(SpecError, match=error):
            parse_run(yaml.safe_load(text))
    od = {
        "classes: {all: {modes: [car]}}": "class all lists modes; name the mode model with mode:",
        "classes: {all: {modes: [car], occupancy: {bus: 2}}}, mode: m": "occupancy: maps some of its modes",
        "classes: {t: {from: trucks}}": "no class is summed from tours",
        "classes: nofile.yaml#c": "should name file.yaml#key",
        "classes: supply.yaml#flows": "supply.yaml has no flows:",
        "classes: {all: x}": "class all: must be a mapping",
        "classes: {bike: {mode: [BIKE]}}, mode: m": "class bike has an unknown key 'mode'; did you mean 'modes'",
        "classes: {bike: {modes: 3}}, mode: m": "class bike: modes: is a mode, or a list of modes",
        "classes: {bike: {modes: [BIKE], colour: red}}, mode: m": "unknown key 'colour'; it takes",
        "classes: []": "maps each class to its modes",
    }
    for setting, error in od.items():
        text = STEPS_ONLY.replace("classes: {all: {}}", setting)
        with pytest.raises(SpecError, match=error):
            load_package(package(tmp_path, text))
    others = {
        ("period: {outbound: s, return: e}", "period: [s, e]"): "period: is a column, or",
        ("from: tours, ", ""): "od_matrices needs from:",
        ("from: tours", "from: tours, table: x"): r"unknown keys \['table'\]",
        ("from: tours", "from: [tours]"): "from: names one table",
        ("od_matrices: {", "od_matrices: {name: my-demand, "): "must be a plain name",
        ("  - od_matrices", "  - as: x\n    od_matrices"): "holds its settings inside",
    }
    for (old, new), error in others.items():
        assert old in STEPS_ONLY, old
        with pytest.raises(SpecError, match=error):
            load_package(package(tmp_path, STEPS_ONLY.replace(old, new)))
    in_run = {
        ("    name: l\n", ""): "a loop needs a name:",
        ("max_iterations: 3", "max_iterations: 0"): "max_iterations: must be a whole number",
        ("steps: [p.l]", "steps: [p.l, {loop: {name: inner}}]"): "cannot hold another loop",
        ("steps: [p.l]", "steps: []"): "steps: lists the packages and stages it repeats",
        ("- p.p\n", "- p.p\n- description: x\n  loop: {name: z}\n"): "an entry is a package, package.stage or loop:",
    }
    for (old, new), error in in_run.items():
        assert old in RUN_ONLY, old
        with pytest.raises(SpecError, match=error):
            parse_run(yaml.safe_load(RUN_ONLY.replace(old, new)))


def test_two_loops_need_two_names():
    second = RUN_ONLY.split("- loop:")[1]
    with pytest.raises(SpecError, match="two loops are named 'l'"):
        parse_run(yaml.safe_load(RUN_ONLY + "- loop:" + second))


def test_run_entries_are_checked_against_the_stages_of_the_packages(tmp_path):
    cases = {
        "- p.p\n- p.p\n": "p.p is named twice",
        "- p\n- p\n": "p is named twice",
        "- p.nosuch\n": "package p has no stage 'nosuch'",
    }
    for run, error in cases.items():
        with pytest.raises(SpecError, match=error):
            plan_of(tmp_path, run)


def test_the_rest_of_a_package_runs_where_the_bare_name_stands(tmp_path):
    pkg, plan = plan_of(tmp_path, "- p.l\n- p\n")  # p.l first, then the rest: the stage p
    assert plan.steps == [("p", 1), ("p", 2), ("p", 0)] and plan.stages == ["l", "l", "p"]
    _, whole = plan_of(tmp_path, "- p\n")
    assert whole.steps == [("p", 0), ("p", 1), ("p", 2)]
    with pytest.raises(SpecError, match="every stage of p is named elsewhere"):
        plan_of(tmp_path, "- p.p\n- p.l\n- p\n")


def test_of_two_packages_with_no_stage_left_the_first_that_run_names_is_told():
    decl = Declarations()
    for name in ("zinc", "iron"):
        decl.add(PackageDecl(name, [], {}, {}, [StepDecl(name, "steps.go", stage="only")]))
    for first, second in (("zinc", "iron"), ("iron", "zinc")):
        run = [f"{first}.only", first, f"{second}.only", second]
        with pytest.raises(SpecError, match=f"every stage of {first} is named elsewhere"):
            make_run_plan(decl, parse_run(run))


def test_a_streamed_loop_keeps_the_final_iteration_on_disk(tmp_path):
    proj = project(tmp_path, n=3)
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 200})
    cg.log._stream_to(tmp_path / "run" / "state" / "log", tmp_path / "run" / "outputs")
    cg.run_package("travel")
    choices = tmp_path / "run" / "state" / "log" / "choices"
    # tour_mode ran in every iteration; only the final one (it read version 2) is kept
    assert sorted(p.parent.name for p in choices.glob("iteration=*/model=tour_mode")) == ["iteration=2"]
    assert cg.log.choices("tour_mode").height == cg.view("tours").height
    assert pl.read_parquet(tmp_path / "run" / "outputs" / "loop.parquet").height == 3  # written as the loop goes
    saved = load(cg.save(tmp_path / "run"))
    assert saved.log.demand.height == cg.log.demand.height > 0


def test_where_mode_column_and_weight_pick_and_multiply_rows():
    opts = {
        "from": "trips",
        "mode_column": "trip_mode",
        "weight": "people",
        "legs": [("o", "d", "period")],
        "classes": {
            "car": {"modes": ["share"], "occupancy": {"share": 2.0}},
            "drive_out": {"modes": ["drive"], "occupancy": {}, "where": "outbound"},
        },
    }
    rows = pl.DataFrame(
        {
            "trip_id": [1, 2, 3],
            "o": [10, 10, 10],
            "d": [20, 20, 20],
            "period": ["AM"] * 3,
            "trip_mode": ["share", "drive", "drive"],
            "people": [3, 2, 5],
            "outbound": [True, True, False],
        }
    )
    m = sum_trips("t", "demand", rows, "trip_id", opts, None, np.array([10, 20]))
    assert m.dense(("car", "AM"))[0, 1] == 1.5 and m.dense(("drive_out", "AM"))[0, 1] == 2
    with pytest.raises(DataError, match="'outbound' is not a true or false column"):
        sum_trips("t", "demand", rows.drop("outbound"), "trip_id", opts, None, np.array([10, 20]))
    with pytest.raises(DataError, match="1 rows of trips have no people"):
        sum_trips(
            "t", "demand", rows.with_columns(people=pl.Series([1, None, 1])), "trip_id", opts, None, np.array([10, 20])
        )


def test_the_travel_loop_settles(tmp_path):
    proj = copy_loop(tmp_path / "loop")
    assert not describe(proj).problems
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 300})
    cg.simulate()
    loops = cg.log.loops
    assert loops["demand_change"][-1] < loops["demand_change"][1]  # demand settles
    assert cg.summaries()["mode_share"]["share"].sum() == pytest.approx(1)


# ------------------------------------------------------------------ steps that make rows, inside the loop

MAKES_TOURS = """package: travel
steps:
  - stage: demand_supply
    python: steps.make_tours
    reads: [persons]
    skims: [car_time]
    writes: [tours]
  - model: models/tour_mode.yaml
    as: tour_mode
  - od_matrices:
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
  - python: steps.assign
    reads: [od_matrices.demand]
    skims: [car_time]
    writes: [skims.car_time]
"""

LOOP_ALL = (
    "run:\n  - loop:\n      name: demand_supply\n      max_iterations: {n}\n      steps: [travel.demand_supply]\n"
)

# fewer people travel as the car times rise: the second and later iterations make fewer tours
FEWER = """

make_every_tour = make_tours


def make_tours(step):
    minutes = step.skims.matrix("car_time", "AM").max()
    people = step.table
    step.table = lambda name: people(name).filter(pl.col("person_id") % int(max(1, minutes // 100)) == 0)
    make_every_tour(step)
"""


def tours_in_loop(tmp_path, n, time, code=""):
    proj = project(tmp_path, time=time)
    pkg = proj / "packages" / "travel"
    (pkg / "package.yaml").write_text(MAKES_TOURS)
    y = (proj / "project.yaml").read_text()
    (proj / "project.yaml").write_text(y[: y.index("run:")] + LOOP_ALL.format(n=n))  # run: is the last key
    (pkg / "steps.py").write_text((pkg / "steps.py").read_text() + code)
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 200})
    cg.run_package("travel")
    return cg


def test_a_loop_that_makes_tours_makes_them_afresh_each_iteration(tmp_path):
    same = 'step.skims.matrix("car_time", period)'  # skims that do not move: every iteration is the first again
    once, thrice = (tours_in_loop(tmp_path / str(n), n, same) for n in (1, 3))
    assert thrice.log.loops["iteration"].to_list() == [1, 2, 3]
    assert thrice.log.loops["demand_change"].to_list() == [None, 0, 0]
    tours = once.view("tours")
    assert tours.height > 50 and thrice.view("tours").equals(tours)
    # the same choices; later iterations read the skims as float32, which moves a probability by 1e-7
    assert_frame_equal(thrice.log.frame, once.log.frame, abs_tol=1e-5)


def test_rows_an_earlier_iteration_made_are_gone(tmp_path):
    times = "np.full((25, 25), 100.0 * (1 + step.project._loop.iteration))"  # 200, 300, 400 minutes
    cg = tours_in_loop(tmp_path, 4, times, FEWER)
    made = cg.view("tours")
    assert made.height and (made["person"] % 4 == 0).all()  # the fourth iteration's: 400 minutes
    log = cg.log.frame.filter(model="tour_mode")
    assert sorted(log["key"]) == sorted(made["tour_id"])
    assert cg.world.snapshot().links("tours.person").height == made.height
    trips = cg.log.loops["trips"].to_list()
    assert trips == sorted(trips, reverse=True) and trips[0] > trips[-1]  # the average falls with the tours
    assert cg.log.skims["iteration"].to_list() == [3]  # it read the third iteration's skims


SCHEDULING = """package: travel
steps:
  - model: models/work_schedule.yaml
  - stage: again
    model: models/other_schedule.yaml
"""

AGAIN = (
    "run:\n  - travel.travel\n  - loop:\n      name: again\n      max_iterations: {n}\n      steps: [travel.again]\n"
)


def test_time_windows_start_each_iteration_as_they_stood_before_the_loop(tmp_path):
    runs = []
    for n in (1, 3):
        root = make(tmp_path / str(n))
        (root / "packages" / "travel" / "package.yaml").write_text(SCHEDULING)
        yaml_path = root / "project.yaml"
        yaml_path.write_text(yaml_path.read_text().replace("run: [travel]", AGAIN.format(n=n).rstrip("\n")))
        cg = choicegraph.open(root)
        cg.simulate()
        runs.append(cg)
    once, thrice = runs
    assert thrice.log.frame.equals(once.log.frame)  # the work tours' windows kept, the others' chosen again
    a, b = (cg._held.timetables[("persons", "tdd")].windows for cg in runs)
    assert a.any() and (a == b).all()


@pytest.mark.parametrize("stream", [False, True])
def test_choices_of_a_step_the_last_iteration_did_not_log_are_dropped(tmp_path, stream):
    proj = project(tmp_path, n=2, time='step.skims.matrix("car_time", period)')
    pkg = proj / "packages" / "travel"
    (pkg / "steps.py").write_text(
        (pkg / "steps.py").read_text()
        + """

def once(step):
    from choicegraph.extend import ChoiceResult

    if step.project._loop.iteration == 1:
        step.record(ChoiceResult("extra", "persons", keys=[1], options=[0], prob=[1.0], logsum=[0.0], weight=[1.0],
                                 kind="micro", labels=["a"]))
"""
    )
    text = (pkg / "package.yaml").read_text()
    at = "  - stage: demand_supply\n    model: models/tour_mode.yaml\n"
    assert at in text
    (pkg / "package.yaml").write_text(
        text.replace(
            at,
            "  - stage: demand_supply\n    python: steps.once\n    reads: []\n    writes: [log]\n  - model: models/tour_mode.yaml\n",
        )
    )
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 50})
    if stream:
        cg.log._stream_to(tmp_path / "log")
    cg.run_package("travel")
    assert cg.log.loops.height == 2
    assert cg.log.choices("tour_mode").height and not cg.log.choices("extra").height
    assert not list((tmp_path / "log").rglob("model=extra"))
