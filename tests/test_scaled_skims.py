"""Skims read times a number: `skims: {times: {"*_fare": 1.2}}` of a scenario (core.world.skim_catalog.Scaling), over the
project's own store, whose files and codes stay shared."""

import json

import numpy as np
import pytest
import yaml
from polars.testing import assert_frame_equal

import choicegraph
from choicegraph import SkimStore
from choicegraph.cli import main
from choicegraph.core.check.graph import describe
from choicegraph.core.compare_many import region
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.project import Project
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.status import status
from choicegraph.core.world.skim_catalog import Scaling, may_meet
from choicegraph.data import CodedMatrix
from choicegraph.errors import SpecError
from choicegraph.machine.files import insist
from choicegraph.omx import write_omx
from choicegraph.skimstore import SkimStack, SkimStoreWriter, store_digest
from citydata import copy_city, copy_loop

OPT = ["--option", "households=30", "-q", "--no-compile"]
CODED = ("train_fare", "bus_fare", "ferry_fare", "train_wait")


@pytest.fixture(scope="module")
def cells(tmp_path_factory):
    """The test city's skims, as float32: {(name, period): matrix}, and its zones."""
    skims = choicegraph.open(copy_city(tmp_path_factory.mktemp("cells") / "city"), options={"households": 1})
    held = skims.world.current_skims()
    return {k: np.asarray(m, np.float32) for k, m in held._m.items()}, held.zone_ids


def stored(project, cells):
    """The project with these skims in inputs/skims, some of them coded, and named by its project.yaml."""
    matrices, zones = cells
    with SkimStoreWriter(project / "inputs" / "skims", zones) as w:
        for (name, period), m in matrices.items():
            w.add(name, period, m)
        for name in CODED:
            assert w.encode(name)
    with (project / "project.yaml").open("a") as f:
        f.write("skims: skims\n")
    return project


@pytest.fixture
def city(tmp_path, cells):
    """The test city with a tour column that reads a skim."""
    project = stored(copy_city(tmp_path / "city"), cells)
    entities, column = project / "packages" / "travel" / "entities.yaml", "      dest_zone: person.work_zone\n"
    fare = "      fare: skim('bus_fare', 'AM', home_zone, dest_zone)\n"
    entities.write_text(entities.read_text().replace(column, column + fare))
    return project


@pytest.fixture
def loop(tmp_path, cells):
    """The city in a demand and supply loop, whose step assign writes car_time."""
    return stored(copy_loop(tmp_path / "loop", passes=2), cells)


def scenario(project, name, skims, **more):
    (project / "scenarios").mkdir(exist_ok=True)
    (project / "scenarios" / f"{name}.yaml").write_text(yaml.safe_dump({"skims": skims, **more}))
    return name


def choices(project, name=None, **given):
    cg = choicegraph.open(project, scenario=name, options={"households": 200, **given})
    cg.run_package("travel")
    return cg


def bits(m) -> np.ndarray:
    return np.ascontiguousarray(m[:]).view(np.uint32)


# ------------------------------------------------------------------ the store
def test_a_scaled_store_shares_its_codes_and_copies_only_the_float_matrices_it_reads(tmp_path):
    odd = np.array([[1.5, np.nan, -0.0], [0.0, np.inf, 3.1], [7.0, 0.1, 1e-3]], np.float32)
    with SkimStoreWriter(tmp_path / "s", [1, 2, 3]) as w:
        for name in ("CODED", "PLAIN", "LEFT"):
            for period in ("AM", "PM") if name != "LEFT" else (None,):
                w.add(name, period, odd)
        assert w.encode("CODED")
    plain, times = SkimStore(tmp_path / "s"), {"CODED": 1.1, "PLAIN": 1.1}
    store, same = SkimStore(tmp_path / "s", times=times), SkimStore(tmp_path / "s", times=dict.fromkeys(times, 1.0))
    want = (odd.astype(np.float64) * 1.1).astype(np.float32)
    mapped = lambda a: np.shares_memory(a, np.frombuffer(store._data(), np.uint8))

    turned = store.transposed("PLAIN", "AM")
    assert not store._open, "the transpose needs no copy of the matrix itself"
    assert np.array_equal(turned, want.T, equal_nan=True)
    assert np.array_equal(bits(plain.transposed("PLAIN", "AM")), bits(odd.T)), (
        "the shared file holds the store's values"
    )
    for period in ("AM", "PM"):
        coded, copied = store.matrix("CODED", period), store.matrix("PLAIN", period)
        assert isinstance(coded, CodedMatrix) and mapped(coded.codes) and not mapped(coded.values)
        assert np.array_equal(coded[:], want, equal_nan=True) and np.array_equal(copied, want, equal_nan=True)
        assert store.transposed("CODED", period).values is coded.values
        for m in (coded.values, copied, turned):  # the types the kernels were compiled for
            assert m.dtype == np.float32 and m.flags.c_contiguous and not m.flags.writeable
        assert all(np.array_equal(bits(same.matrix(n, period)), bits(plain.matrix(n, period))) for n in times)
    assert mapped(store.matrix("LEFT", "AM")) and store.coding == plain.coding

    with SkimStoreWriter(tmp_path / "v", [1, 2, 3]) as w:  # a loop's version over it
        w.add("NEW", "AM", odd)
    stack = SkimStack(store, SkimStore(tmp_path / "v"))
    assert stack.warm({"CODED", "NEW"}, ["AM"]) > 0 and store._warm == {("CODED", "AM")}
    assert stack.matrix("CODED", "AM") is store.matrix("CODED", "AM")


# ------------------------------------------------------------------ a scenario
def test_no_way_at_all_stays_so_also_times_0(tmp_path):
    with SkimStoreWriter(tmp_path / "s", [1, 2]) as w:
        w.add("TIME", None, np.array([[1.5, np.inf], [np.nan, 3]], np.float32))
    with np.errstate(all="raise"):
        none = SkimStore(tmp_path / "s", times={"TIME": 0}).matrix("TIME", None)
    assert np.array_equal(none, [[0, np.inf], [np.nan, 0]], equal_nan=True)


def test_times_one_makes_the_same_choices_and_a_scaled_run_those_of_a_store_multiplied_before(city, cells):
    matrices, zones = cells
    decoded = CodedMatrix.decoded
    base = choices(city)
    one = choices(city, scenario(city, "one", {"times": {"*": 1}}))
    assert set(one.log.frame["run"]) == {"one"}  # the name of its scenario, as the command calls a run
    assert_frame_equal(one.log.frame.drop("run"), base.log.frame.drop("run"))
    dear = choices(city, scenario(city, "dear", {"times": {"*_fare": 1.7, "dist|car_cost": 0.6}}))
    assert CodedMatrix.decoded == decoded and not dear.log.frame.drop("run").equals(base.log.frame.drop("run"))

    # the same skims multiplied in the OMX file: a cell is a float32 here, so both round the same product once.
    # Had the file more digits, it would be rounded after the product there and before it here: a last bit apart
    factor = lambda name: 1.7 if name.endswith("_fare") else 0.6 if name in ("dist", "car_cost") else 1.0
    omx = ((f"{n}__{p}", m.astype(np.float64) * factor(n)) for (n, p), m in matrices.items())
    write_omx(city / "inputs" / "dear.omx", zones, omx)
    made = choices(city, scenario(city, "made", "dear.omx"))
    assert_frame_equal(dear.log.frame.drop("run"), made.log.frame.drop("run"))
    fares = [cg.view("tours")["fare"] for cg in (dear, made, base)]  # a derived column reads them too
    assert fares[0].equals(fares[1]) and np.allclose(fares[0], 1.7 * fares[2])


def test_a_saved_run_says_what_it_read_and_reads_it_again(city, capsys):
    scenario(city, "dear", {"times": {"*_fare": 1.7}})
    run = ["run", str(city), *OPT]
    assert main(run) == main([*run, "--scenario", "dear"]) == 0
    runs, digest = city / "runs", store_digest(city / "inputs" / "skims")
    said = digest + " times {1.7 for bus_fare, ferry_fare, train_fare}"
    base, dear = (json.loads((runs / name / "run.json").read_text())["state"] for name in ("base", "dear"))
    assert base["skims"] == digest and dear["skims"] == said
    ran, loaded = choices(city, "dear", households=30), choicegraph.load(runs / "dear")
    assert set(loaded.log.skims["digest"]) == {said}
    fare = loaded.world.current_skims().matrix("bus_fare", "AM")[0, 1]
    assert fare == pytest.approx(1.7 * SkimStore(city / "inputs" / "skims").matrix("bus_fare", "AM")[0, 1])
    live, read = (cg.model("tour_mode").probabilities() for cg in (ran, loaded))
    assert_frame_equal(live, read)

    assert region(Board(city), "base", "dear").told == []  # what the scenario says is no edit
    for same in ({"*_fare": 1.7}, {"dist": 1, "train_fare|bus_fare|ferry_fare": 1.7}):  # and it may say it otherwise
        scenario(city, "dear", {"times": same})
        assert status(runs / "dear").stale == []
    scenario(city, "dear", {"times": {"*_fare": 1.8}})
    assert "skims: times:" in status(runs / "dear").stale[0].reason
    capsys.readouterr()
    assert main(["config", str(city), "--scenario", "dear"]) == 0
    line = next(line for line in capsys.readouterr().out.splitlines() if "skims.times.*_fare" in line)
    assert line.split()[1:] == ["1.8", "scenarios/dear.yaml"]


def test_times_goes_with_the_store_it_stands_beside(city):
    scenario(city, "alone", {"times": {"dist": 2}})
    scenario(city, "own", "other")
    scenario(city, "both", {"store": "other", "times": {"dist": 3}})
    text = (city / "project.yaml").read_text()
    (city / "project.yaml").write_text(text.replace("skims: skims", "skims: {store: skims, times: {dist: 4}}"))
    read = lambda name: ProjectDecl.load(city, scenario=name)
    found = {
        n: (read(n).skims[0][0], read(n).scaling and read(n).scaling.factors) for n in (None, "alone", "own", "both")
    }
    assert found == {
        None: ("skims", {"dist": 4.0}),
        "alone": ("skims", {"dist": 2.0}),
        "own": ("other", None),
        "both": ("other", {"dist": 3.0}),
    }


def test_the_nearest_file_that_has_a_pattern_for_a_skim_says_its_number(city):
    """The project, the scenario that one starts from and this one itself: each scales what the nearer ones leave alone."""
    text = (city / "project.yaml").read_text()
    said = "skims: {store: skims, times: {'*_fare': 2, dist: 4}}"
    (city / "project.yaml").write_text(text.replace("skims: skims", said))
    scenario(city, "2050", {"times": {"bus_fare": 3}})
    scenario(city, "toll", {"times": {"dist": 1, "car_*": 5}}, extends=2050)
    scenario(city, "roads", {"store": "other", "times": {"car_time": 6}}, extends=2050)
    scenario(city, "slow", {"times": {"dist": 7}}, extends="roads")
    names = {"bus_fare", "train_fare", "dist", "car_time", "car_cost"}
    read = lambda name: ProjectDecl.load(city, scenario=name).scaling.within(names)
    assert read("2050") == {"bus_fare": 3, "train_fare": 2, "dist": 4}
    assert read("toll") == {"bus_fare": 3, "train_fare": 2, "car_time": 5, "car_cost": 5}  # dist: read as it is again
    assert read("roads") == {"car_time": 6}  # another store, which those numbers were not for
    assert read("slow") == {"car_time": 6, "dist": 7}


def test_times_in_a_list_is_for_the_skims_of_every_store(city, cells):
    matrices, zones = cells
    with SkimStoreWriter(city / "inputs" / "few", zones) as w:
        w.add("bus_fare", "AM", matrices["bus_fare", "AM"] * 2)
        w.add("trucks", "AM", matrices["dist", "AM"])
    scenario(city, "listed", ["skims", "few", {"times": {"bus_fare|trucks": 3, "train_fare": 0.5}}])
    skims = choices(city, "listed").world.current_skims()
    for name, factor in {"bus_fare": 6, "trucks": 3, "train_fare": 0.5}.items():
        plain = matrices["dist" if name == "trucks" else name, "AM"]
        assert np.allclose(np.asarray(skims.matrix(name, "AM")), factor * plain)
    scenario(city, "typo", ["skims", "few", {"times": {"bus_fear": 3}}])
    with pytest.raises(SpecError, match="'bus_fear' fits no skim"):
        choices(city, "typo").world.current_skims()


# ------------------------------------------------------------------ what is refused
@pytest.mark.parametrize(
    "skims, problem",
    [
        ({"times": {"dist": -1}}, r"scenarios/bad.yaml:2: skims: times: dist: a number of 0 or more, not -1"),
        ({"times": {"dist": "2"}}, "a number of 0 or more, not '2'"),
        ({"times": {"dist": True}}, "a number of 0 or more, not True"),
        ({"times": {"dist": float("inf")}}, "a number of 0 or more, not inf"),
        ({"times": 2}, "times: maps skim names to a number"),
        (["skims", {"store": "few", "times": {"dist": 2}}], "in a list, times: is one entry of its own"),
        ({"times": {"dist": 2}, "tims": {}}, r"unknown keys \['tims'\]; allowed: store, omx, small_zones, times"),
    ],
)
def test_a_times_that_cannot_be_read_is_refused(city, skims, problem):
    scenario(city, "bad", skims)
    with pytest.raises(SpecError, match=problem):
        ProjectDecl.load(city, scenario="bad")


def test_times_needs_a_store_to_scale(tmp_path):
    city = copy_city(tmp_path / "city")  # its skims are made in memory
    scenario(city, "dear", {"times": {"dist": 2}})
    with pytest.raises(SpecError, match="scenarios/dear.yaml:2: skims: times: goes with a store"):
        ProjectDecl.load(city, scenario="dear")


def test_patterns_fit_each_skim_once():
    names = {"WLK_LOC_WLK_FAR", "WLK_LOC_WLK_TOTIVT", "SOV_TIME", "SOVTOLL_TIME", "HOV2_TIME"}
    told = lambda **times: Scaling({k.replace("X", "*"): v for k, v in times.items()}, "f").problems(names)
    assert Scaling({"SOV*|HOV2_TIME": 2.0, "WLK*FAR": 3.0}, "f").of(names) == {
        "SOV_TIME": 2.0, "SOVTOLL_TIME": 2.0, "HOV2_TIME": 2.0, "WLK_LOC_WLK_FAR": 3.0,
    }  # fmt: skip
    assert told(SOV_TME=2)[0].startswith("f: skims: times: 'SOV_TME' fits no skim; closest: SOV_TIME")
    assert "the store has HOV2_TIME, SOVTOLL_TIME, SOV_TIME, ..." in told(QQQ=2)[0]
    assert told(SOV_X=2, X_TIME=2) == [
        "f: skims: times: '*_TIME' fits SOV_TIME, and so does 'SOV_*': a skim takes one number"
    ]
    with pytest.raises(SpecError, match="'HOV3' fits no skim"):  # each side of | fits something
        Scaling({"HOV2_TIME|HOV3": 2.0}, "f").of(names)


@pytest.mark.parametrize(
    ("one", "other", "meet"),
    [
        ("*_FAR", "BUS_*", True),  # BUS_FAR
        ("*_FAR", "BUS_FAR", True),
        ("*_FAR", "*_WAIT", False),
        ("*_FAR", "*_WAIT|WLK_*", True),
        ("A*B*C", "AB*D", False),
        ("A*B", "AB", True),
        ("A*A", "A", False),
        ("SOV", "SOV_TIME", False),
    ],
)
def test_two_patterns_meet_where_a_skim_could_be_called_so_that_both_fit_it(one, other, meet):
    assert may_meet(one, other) is may_meet(other, one) is meet


def test_the_times_of_scenarios_on_each_other_are_those_of_one_file():
    """With the skims known, and with none that is: what is said twice is said once, as each skim reads it."""
    names = {"SOV_TIME", "SOV_DIST", "HOV_TIME", "BUS_WAIT"}
    far = Scaling({"SOV_*": 2.0, "*_WAIT": 3.0}, "far")
    both = Scaling({"*_TIME": 1.5}, "near", far)
    one = both.in_one(names)
    assert one == {"SOV_DIST": 2.0, "*_WAIT": 3.0, "*_TIME": 1.5}
    assert (
        Scaling(one, "one").of(names)
        == both.of(names)
        == {"SOV_TIME": 1.5, "SOV_DIST": 2.0, "HOV_TIME": 1.5, "BUS_WAIT": 3.0}
    )
    assert both.in_one(None) == {"SOV_*": 2.0, "*_WAIT": 3.0, "*_TIME": 1.5}
    over = Scaling({"*": 1.1}, "near", far)
    assert over.in_one(None) == over.in_one(names) == {"*": 1.1}


def test_check_finds_a_pattern_that_fits_no_skim_or_one_that_a_step_writes(loop, tmp_path):
    scenario(loop, "typo", {"times": {"bus_faer": 2}})
    said = "scenarios/typo.yaml:2: skims: times: 'bus_faer' fits no skim; closest: bus_fare"
    assert any(p.startswith(said) for p in describe(loop, scenario="typo").problems)
    with pytest.raises(SpecError, match="'bus_faer' fits no skim"):  # without check, once a model reads the skims
        choicegraph.open(loop, scenario="typo", options={"households": 20}).simulate()

    scenario(loop, "roads", {"times": {"car_*": 2}})
    written = "'car_*' fits car_time, which the step assign writes"
    skims = loop / "inputs" / "skims"
    insist(lambda: skims.rename(tmp_path / "away"), skims)  # a store not built yet: found all the same
    [problem] = describe(loop, scenario="roads").problems
    assert problem.startswith("scenarios/roads.yaml:2: ") and written in problem
    (tmp_path / "away").rename(skims)
    with pytest.raises(SpecError, match="fits car_time, which the step assign writes"):
        choicegraph.open(loop, scenario="roads", options={"households": 20}, run_dir=tmp_path / "run").simulate()


# ------------------------------------------------------------------ loops and blocks
def test_a_loop_starts_from_the_base_road_times_with_scaled_skims(loop, capsys):
    scenario(loop, "dear", {"times": {"*_fare": 1.7}})
    assert main(["run", str(loop), *OPT]) == main(["run", str(loop), "--scenario", "dear", *OPT]) == 0
    assert "starts from the final road times of runs/base" in capsys.readouterr().out
    assert json.loads((loop / "runs" / "dear" / "run.json").read_text())["warm_start"]["base"] == "runs/base"
    skims = choicegraph.load(loop / "runs" / "dear").world.current_skims()
    assert isinstance(skims, SkimStack) and skims.layers[-1]._times.keys() == {"bus_fare", "train_fare", "ferry_fare"}


@pytest.mark.slow
def test_blocks_read_scaled_skims_as_one_piece_does(loop):
    scenario(loop, "dear", {"times": {"*_fare": 1.7, "car_cost": 2}})
    run = ["run", str(loop), "--scenario", "dear", *OPT]
    assert main(run) == main([*run, "--blocks", "2", "--name", "many"]) == 0
    one, many = (choicegraph.load(loop / "runs" / n).log for n in ("dear", "many"))
    rows = lambda log: log.frame.drop("run").sort("model", "key", "option")
    assert_frame_equal(rows(one), rows(many))
    assert set(many.skims["digest"]) == set(one.skims["digest"])


def test_compile_reads_the_same_types(city):
    from choicegraph.core.compile_kernels import store_types

    scenario(city, "dear", {"times": {"*": 2}})
    plain, dear = (Project(ProjectDecl.load(city, scenario=n), build=False) for n in (None, "dear"))
    assert store_types(plain) == store_types(dear) and dear.world.skim_catalog.current().coding.keys() == {*CODED}
