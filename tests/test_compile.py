"""`choicegraph compile` and what it stands on: the compile lock (choicegraph/_cache.py),
the first call of a kernel under it (logsum_numba) and the kernels a project's models need
(choicegraph/compile_kernels.py)."""

import os
import subprocess
import sys
import threading
from pathlib import Path

import numba
import numpy as np
import pytest

from choicegraph import (
    SkimStore,
    SkimStoreWriter,
    _cache,
    compile_model,
    load_spec,
    logsum_numba,
    logsum_plan,
    parse_spec,
)
from choicegraph.cli import main as cli
from choicegraph.compile_kernels import find
from choicegraph.logsum_plan import plan_logsums
from choicegraph.logsum_plan import inputs
from citydata import CITY
from toy_data import SPECS, build_context

TESTS = Path(__file__).parent
MTC = Path(__file__).resolve().parents[1] / "choicegraph" / "extensions" / "activitysim" / "projects" / "mtc"
OD = {"orig": "chooser.home_zone", "dest": "chooser.dest_zone", "period": "chooser.period"}


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(_cache, "_FOLDER", tmp_path)
    (tmp_path / "kernels").mkdir()
    return tmp_path


def test_the_lock_lets_one_process_in_at_a_time(folder):
    order, inside = [], threading.Event()

    def first():
        with _cache.lock("k"):
            inside.set()
            order.append("first in")
            waiting.wait(5)  # the second is queued behind the lock
            order.append("first out")

    waiting = threading.Event()
    held = threading.Thread(target=first)
    held.start()
    assert inside.wait(5)

    def second():
        with _cache.lock("k", waited):
            order.append("second in")

    waited = lambda: (order.append("second waits"), waiting.set())
    queued = threading.Thread(target=second)
    queued.start()
    held.join(5)
    queued.join(5)
    assert order == ["first in", "second waits", "first out", "second in"]
    with _cache.lock("k"), _cache.lock("other"):  # a lock for each kernel, and a free one is taken at once
        pass


def test_a_stale_kernel_takes_its_lock_file_with_it(folder):
    old = f"{_cache.PREFIX}old"
    (folder / "kernels" / f"{old}.py").write_text("")
    with _cache.lock(old):
        pass
    assert (folder / "kernels" / f"{old}.lock").exists()
    os.utime(folder / "kernels" / f"{old}.py", (10, 10))
    assert _cache.prune_kernels(10**9) == [old]
    assert list((folder / "kernels").iterdir()) == []


def test_the_arrays_of_a_warm_up_have_the_types_of_a_run(tmp_path):
    """Numba compiles for types: a kernel warmed for other types than a run's would
    compile again in the run."""
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    plan = plan_logsums(mode.spec)
    ctx = build_context(n_tours=20)
    zone_ids = ctx.table("zones")["zone_id"].to_numpy()
    pair = np.arange(20 * len(zone_ids))
    (_, a), *_ = inputs(plan, mode, ctx, ctx.table("tours"), pair // len(zone_ids), zone_ids, pair % len(zone_ids))
    run = (
        a.row,
        a.zone,
        a.orig,
        a.dest,
        a.group,
        a.row_values,
        a.zone_values,
        a.coefs,
        a.skims,
        np.empty(len(pair)),
        *logsum_numba._NO_ROWS,
    )
    example = logsum_numba._example_arrays(plan)
    kinds = lambda arrays: [numba.typeof(x) for x in arrays]
    assert kinds(example[:8]) == kinds(run[:8]) and kinds(example[9:]) == kinds(run[9:])
    assert len(example[8]) == len(run[8]) == len(plan.legs) > 1
    # the same function writes utilities: arrays of columns by choosers, and of choosers by columns (at least two of each)
    utilities = (*run[:9], logsum_numba._NO_PAIRS, np.zeros((4, 20)), np.zeros((4, 20)), np.zeros((20, 4), dtype=bool))
    assert kinds(example[9:]) == kinds(utilities[9:])
    with SkimStoreWriter(tmp_path / "store", [1, 2, 3]) as w:
        w.add("A", "AM", np.arange(9, dtype=np.float32).reshape(3, 3))
    stored = SkimStore(tmp_path / "store").matrix("A", "AM")  # how the skim store opens a matrix: a view of its map
    assert numba.typeof(example[8][0]) == numba.typeof(stored)


def _logsum(name, utilities="p.b * od.dist", **extra):
    spec = parse_spec(
        {"model": name, "unit": "tours", "od": OD, "alternatives": ["a", "z"], "utilities": [utilities], **extra}
    )
    return compile_model(spec, {"b": 0.1})


def test_models_that_share_a_spec_share_a_kernel_and_the_rest_are_listed():
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    named = compile_model(load_spec(SPECS / "tour_mode.yaml", name="other_name"))
    odd = _logsum("odd", "p.b * dp.dist", od={**OD, "primary": "chooser.x"})
    dest = compile_model(
        load_spec(SPECS / "work_destination.yaml"),
        submodels={"tour_mode": mode, "again": named, "odd": odd, "@sample": _logsum("sample")},
    )
    kernels, refused = find([dest, object()])  # a model with no sub-models, such as a joint model's, is skipped
    assert [k.models for k in kernels] == [["work_destination"], ["tour_mode", "again"]]
    assert list(refused) == ["odd"] and "dp.dist" in refused["odd"]  # the destination's own logsum.X is a given


def test_a_mode_choice_that_is_also_a_logsum_is_one_kernel(monkeypatch):
    """The logsum and the utilities of one spec are one generated function: built once."""
    monkeypatch.setattr(logsum_plan, "ROW_KERNEL_MIN_WORK", 0)  # the toy model is smaller than one worth a kernel
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    dest = compile_model(load_spec(SPECS / "work_destination.yaml"), submodels={"tour_mode": mode})
    kernels, _ = find([mode, dest])
    assert [k.models for k in kernels if hasattr(k.plan, "varies")] == [["tour_mode"]]
    monkeypatch.setattr(logsum_plan, "ROW_KERNEL_MIN_WORK", 10**6)
    assert [k.models for k in find([mode])[0]] == []  # a model too plain to be worth a kernel is not a refusal
    assert find([mode])[1] == {}


def test_a_model_over_a_table_has_a_utility_kernel_and_so_has_its_sample_model():
    table = parse_spec(
        {"model": "pick", "unit": "tours", "od": OD, "alternatives_from": "zones", "alternatives": ["zone"],
         "utilities": ["p.b * dest.jobs"]}
    )  # fmt: skip
    nested = compile_model(
        load_spec(SPECS / "work_destination.yaml"), submodels={"@sample": compile_model(table, {"b": 0.1})}
    )
    own = compile_model(table, {"b": 0.1})
    kernels, refused = find([own, nested])
    # the sample model's utilities, as its own model's, then its sample kernel (the utilities, the softmax and the draws)
    assert [k.models for k in kernels] == [
        ["pick", "work_destination@sample"],
        ["work_destination"],
        ["work_destination@sample"],
    ]
    assert [k.what for k in kernels] == ["utilities over a table", "utilities over a table", "sample over a table"]
    assert refused == {}  # its own logsum.X is a given, not a refusal


@pytest.mark.slow
def test_scenarios_that_start_together_compile_a_new_kernel_once(tmp_path):
    """Three processes ask for one kernel the cache does not have: one compiles it, the
    others wait for it and load it."""
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(TESTS)!r})\n"
        "from choicegraph import load_spec, logsum_numba\n"
        "from choicegraph.logsum_plan import plan_logsums\n"
        "from toy_data import SPECS\n"
        "seconds, compiled = logsum_numba.warm(plan_logsums(load_spec(SPECS / 'tour_mode.yaml')))\n"
        "print('compiled' if compiled else 'loaded')\n"
    )
    env = {**os.environ, "CHOICEGRAPH_CACHE": str(tmp_path / "root")}
    env.pop("NUMBA_CACHE_DIR", None)
    runs = [
        subprocess.Popen([sys.executable, "-I", "-c", code], env=env, stdout=subprocess.PIPE, text=True)
        for _ in range(3)
    ]
    said = sorted(run.communicate(timeout=300)[0].strip() for run in runs)
    assert [run.returncode for run in runs] == [0, 0, 0]
    assert said == ["compiled", "loaded", "loaded"]
    again = subprocess.run([sys.executable, "-I", "-c", code], env=env, capture_output=True, text=True, check=True)
    assert again.stdout.strip() == "loaded"  # and a later process finds it in the cache


KERNELS = 29  # on the MTC project: logsums, utilities over a table, and the models chosen from that are worth one


@pytest.mark.slow
def test_compile_on_the_mtc_project(monkeypatch, capsys):
    """The command lists what it builds, builds it in separate processes and says what
    came of each; the models with no plan are named with the reason."""
    assert cli(["compile", str(MTC), "--list"]) == 0
    out = capsys.readouterr().out
    assert "tour_mode_choice, atwork_subtour_mode_choice: 21 alternatives" in out  # one kernel: a model and its logsum
    assert "trip_mode_out, trip_mode_back, trip_mode_choice: 21 alternatives" in out and "stop_frequency: 16 alt" in out
    assert "auto_ownership" not in out  # too plain to be worth a kernel: not listed, and not a refusal
    assert "trip_mode_back: 21 alternatives, zone as origin" in out  # the return leg of trip_destination
    assert "vehicle_type_choice: utilities over a table" in out and "non_mandatory_tour_frequency: utilities" in out
    assert "trip_destination@sample: sample over a table" in out  # the kernel that draws the zone sample

    from choicegraph import compile_kernels

    def pretend(kernels, processes=None, coding=None):
        assert processes == 2 and len(kernels) == KERNELS
        for k in kernels:
            yield compile_kernels.Result(k, 1.5, True)

    monkeypatch.setattr(compile_kernels, "compile_all", pretend)
    assert cli(["compile", str(MTC), "--processes", "2"]) == 0
    out = capsys.readouterr().out
    assert f"{KERNELS} kernels to build" in out and "tour_mode_choice: compiled in 1.5 s" in out
    assert "vehicle_type_choice: compiled in 1.5 s" in out and "trip_destination@sample: compiled" in out
    assert f"{KERNELS} of {KERNELS} kernels compiled" in out


def test_a_logsum_from_each_zone_is_a_second_kernel_of_the_sub_model():
    """trip_destination's return leg: logsum_inputs sets the sub-model's origin to each
    zone, which its kernel with the origin varying computes; `choicegraph compile` lists both."""
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    back = compile_model(load_spec(SPECS / "tour_mode.yaml", name="back"))
    parent = compile_model(
        parse_spec(
            {
                "model": "sampled",
                "unit": "tours",
                "alternatives_from": "zones",
                "od": {"orig": "chooser.home_zone", "period": "chooser.period"},
                "alternatives": ["zone"],
                "utilities": ["p.b * logsum.tour_mode", "p.b * logsum.back"],
                "logsum_inputs": {"back": {"home_zone": "alt.zone_id"}},
            }
        ),
        {"b": 0.5},
        submodels={"tour_mode": mode, "back": back},
    )
    kernels, _ = find([parent])
    assert {tuple(k.models): k.plan.varies for k in kernels if hasattr(k.plan, "varies")} == {
        ("tour_mode", "back"): "dest",
        ("back",): "orig",
    }


@pytest.mark.slow
def test_a_check_looks_at_the_cache_and_compiles_nothing(tmp_path):
    """`warm(check=True)` says whether the kernel would compile, from Numba's index alone: it
    does not load or compile it, so a warm cache is a fraction of a second; a kernel built
    for other types than the run's still counts as missing."""
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(TESTS)!r})\n"
        "from choicegraph import load_spec, logsum_numba\n"
        "from choicegraph.logsum_plan import plan_logsums\n"
        "from toy_data import SPECS\n"
        "plan = plan_logsums(load_spec(SPECS / 'tour_mode.yaml'))\n"
        "say = lambda *r: print(*r, flush=True)\n"
        "say('before', logsum_numba.warm(plan, check=True))\n"
        "say('warm', logsum_numba.warm(plan)[1])\n"
        "say('after', logsum_numba.warm(plan, check=True)[1])\n"
        "say('once more', logsum_numba._in_cache(logsum_numba._load(logsum_numba.source(plan)), ()))\n"
    )
    env = {**os.environ, "CHOICEGRAPH_CACHE": str(tmp_path / "root")}
    env.pop("NUMBA_CACHE_DIR", None)
    out = subprocess.run([sys.executable, "-I", "-c", code], env=env, capture_output=True, text=True, check=True)
    assert out.stdout.splitlines() == [
        "before (0.0, True)",  # not there: it would compile, and nothing did
        "warm True",
        "after False",  # in the cache now
        "once more False",  # other types than a run's: not there
    ]


class _Ahead:
    """What `compile_kernels.start` gives the run: kernels compiling in the background."""

    def wait(self):
        return "2 of 2 kernels compiled, 0 s from the start"


def test_a_run_compiles_the_missing_kernels_before_its_steps(monkeypatch, capsys):
    from choicegraph import compile_kernels

    asked = []
    monkeypatch.setattr(compile_kernels, "start", lambda project, processes=None: asked.append(project) or _Ahead())
    options = ["--option", "households=20", "--option", "firms=10", "-q"]
    assert cli(["run", str(CITY), *options]) == 0
    out = capsys.readouterr().out
    assert len(asked) == 1  # one project, made to plan from
    assert out.index("kernels: 2 of 2") < out.index("running ")
    assert cli(["run", str(CITY), "--no-compile", *options]) == 0  # kernels compile when a step needs them
    assert "kernels:" not in capsys.readouterr().out and len(asked) == 1


def test_a_run_goes_on_when_it_cannot_tell_which_kernels_are_missing(monkeypatch, capsys):
    from choicegraph import compile_kernels

    def broken(project, processes=None):
        raise OSError("no cache folder")

    monkeypatch.setattr(compile_kernels, "start", broken)
    assert cli(["run", str(CITY), "--option", "households=20", "--option", "firms=10", "-q"]) == 0
    out = capsys.readouterr().out
    assert "not compiled ahead of the run (OSError: no cache folder)" in out and "running " in out
