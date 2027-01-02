"""`choicegraph compile` and what it stands on: the compile lock (choicegraph/kernels/cache.py),
the first call of a kernel under it (kernels.runtime) and the kernels a project's models need
(choicegraph/core/compile_kernels.py)."""

import os
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

import numba
import numpy as np
import pytest

from choicegraph import SkimStore
from choicegraph.cli import main as cli
from choicegraph.core.compile_kernels import find
from choicegraph.engine import compile_model
from choicegraph.kernels import cache, logsum_numba, logsum_plan, runtime
from choicegraph.kernels.logsum_plan import inputs, plan_logsums
from choicegraph.kernels.plan import SkimTypes
from choicegraph.skimstore import SkimStoreWriter
from choicegraph.spec import parse_spec
from choicegraph.spec_files import load_spec
from citydata import CITY
from toy_data import SPECS, build_context

TESTS = Path(__file__).parent
MTC = Path(__file__).resolve().parents[1] / "choicegraph" / "extensions" / "activitysim" / "projects" / "mtc"
OD = {"orig": "chooser.home_zone", "dest": "chooser.dest_zone", "period": "chooser.period"}


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "_FOLDER", tmp_path)
    (tmp_path / "kernels").mkdir()
    return tmp_path


def test_the_lock_lets_one_process_in_at_a_time(folder):
    order, inside = [], threading.Event()

    def first():
        with cache.lock("k"):
            inside.set()
            order.append("first in")
            waiting.wait(5)  # the second is queued behind the lock
            order.append("first out")

    waiting = threading.Event()
    held = threading.Thread(target=first)
    held.start()
    assert inside.wait(5)

    def second():
        with cache.lock("k", waited):
            order.append("second in")

    waited = lambda: (order.append("second waits"), waiting.set())
    queued = threading.Thread(target=second)
    queued.start()
    held.join(5)
    queued.join(5)
    assert order == ["first in", "second waits", "first out", "second in"]
    with cache.lock("k"), cache.lock("other"):  # a lock for each kernel, and a free one is taken at once
        pass


def test_a_kernel_is_not_written_over_the_one_another_process_wrote(folder, monkeypatch):
    """Windows opens no file while it is being replaced, so a process that waited to write must not."""
    path = folder / "kernels" / f"{cache.PREFIX}abc.py"

    @contextmanager
    def after_the_other(name, waiting=None):  # the other process writes while this one waits for the lock
        path.write_text("source", encoding="utf-8")
        yield

    monkeypatch.setattr(cache, "lock", after_the_other)
    monkeypatch.setattr(os, "replace", lambda *a: pytest.fail("replaced a source that was there"))
    runtime._write(path, "source")
    assert path.read_text(encoding="utf-8") == "source"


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
        a.via,
        a.via_pos,
        a.via_values,
        a.skims,
        np.empty(len(pair)),
        *logsum_numba._NO_ROWS,
    )
    example = logsum_numba._example_arrays(plan)
    kinds = lambda arrays: [numba.typeof(x) for x in arrays]
    assert kinds(example[:11]) == kinds(run[:11]) and kinds(example[12:]) == kinds(run[12:])
    assert len(example[11]) == len(run[11]) == len(plan.legs) > 1
    # the same function writes utilities: arrays of columns by choosers, and of choosers by columns (at least two of each)
    utilities = (*run[:12], logsum_numba._NO_PAIRS, np.zeros((4, 20)), np.zeros((4, 20)), np.zeros((20, 4), dtype=bool))
    assert kinds(example[12:]) == kinds(utilities[12:])
    with SkimStoreWriter(tmp_path / "store", [1, 2, 3]) as w:
        w.add("A", "AM", np.arange(9, dtype=np.float32).reshape(3, 3))
    stored = SkimStore(tmp_path / "store").matrix("A", "AM")  # how the skim store opens a matrix: a view of its map
    assert numba.typeof(example[11][0]) == numba.typeof(stored)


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
    """Two processes ask for one kernel the cache does not have: one compiles it, the other waits for it and loads it."""
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(TESTS)!r})\n"
        "from choicegraph.kernels import logsum_numba, runtime\nfrom choicegraph.spec_files import load_spec\n"
        "from choicegraph.kernels.logsum_plan import plan_logsums\n"
        "from toy_data import SPECS\n"
        "plan = plan_logsums(load_spec(SPECS / 'tour_mode.yaml'))\n"
        "say = lambda *r: print(*r, flush=True)\n"
    )
    env = {**os.environ, "CHOICEGRAPH_CACHE": str(tmp_path / "root")}
    env.pop("NUMBA_CACHE_DIR", None)
    warm = [sys.executable, "-I", "-c", code + "say('compiled' if logsum_numba.warm(plan)[1] else 'loaded')\n"]
    runs = [subprocess.Popen(warm, env=env, stdout=subprocess.PIPE, text=True) for _ in range(2)]
    said = sorted(run.communicate(timeout=300)[0].strip() for run in runs)
    assert [run.returncode for run in runs] == [0, 0]
    assert said == ["compiled", "loaded"]
    # `warm(check=True)` says whether a kernel would compile from Numba's index alone, and compiles nothing
    check = (
        "other = plan_logsums(load_spec(SPECS / 'tour_mode.yaml'), 'orig')\n"
        "say('another kernel', *(logsum_numba.warm(other, check=True) for _ in range(2)))\n"
        "say('this one', logsum_numba.warm(plan, check=True)[1])\n"
        "say('its other types', runtime._in_cache(runtime._load(logsum_numba.source(plan), 'compute'), ()))\n"
    )
    later = subprocess.run(
        [sys.executable, "-I", "-c", code + check], env=env, capture_output=True, text=True, check=True
    )
    assert later.stdout.splitlines() == [
        "another kernel (0.0, True) (0.0, True)",
        "this one False",
        "its other types False",
    ]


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

    from choicegraph.core import compile_kernels

    skims = SkimTypes({"A": "uint8", "B": "uint16"})
    helpers = 5  # gather, gather_coded for each of two code types, the draws of choices and of zone samples

    def pretend(kernels, processes=None, types=None):
        assert processes == 2 and len(kernels) == KERNELS + helpers and types == skims
        for k in kernels:
            yield compile_kernels.Result(k, 1.5, True)

    monkeypatch.setattr(compile_kernels, "compile_all", pretend)
    monkeypatch.setattr(compile_kernels, "built_types", lambda project: (skims, []))
    assert cli(["compile", str(MTC), "--processes", "2"]) == 0
    out = capsys.readouterr().out
    assert f"{KERNELS} kernels and {helpers} helpers to build" in out and "tour_mode_choice: compiled in 1.5 s" in out
    assert "vehicle_type_choice: compiled in 1.5 s" in out and "trip_destination@sample: compiled" in out
    assert "gather_coded (uint8 codes): compiled in 1.5 s" in out and "sample_rows: compiled in 1.5 s" in out
    assert f"{KERNELS + helpers} of {KERNELS + helpers} kernels compiled" in out


def test_compile_stops_when_the_skim_store_cannot_be_built(monkeypatch, capsys):
    """Kernels are built for the types of the skims a run reads, and a store keeps them as codes: with no store
    to read the types from, compile says so and builds nothing, rather than building for float32 skims."""
    from choicegraph.core import compile_kernels

    def never(*args, **kwargs):
        raise AssertionError("nothing may compile for skims of unknown types")

    monkeypatch.setattr(compile_kernels, "built_types", lambda project: (SkimTypes(), ["/data/store"]))
    monkeypatch.setattr(compile_kernels, "compile_all", never)
    assert cli(["compile", str(CITY)]) == 2
    said = capsys.readouterr()
    assert "the skim store /data/store is not built" in said.err and "kernels to build" not in said.out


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


class _Ahead:
    """What `compile_kernels.start` gives the run: kernels compiling in the background."""

    def wait(self):
        return "2 of 2 kernels compiled, 0 s from the start"


def test_a_run_compiles_the_missing_kernels_before_its_steps(monkeypatch, capsys):
    from choicegraph.core import compile_kernels

    asked = []
    monkeypatch.setattr(compile_kernels, "start", lambda project, processes=None: asked.append(project) or _Ahead())
    options = ["--option", "households=20", "--option", "firms=10", "-q", "--no-save"]  # other tests copy the city
    assert cli(["run", str(CITY), *options]) == 0
    out = capsys.readouterr().out
    assert len(asked) == 1  # one project, made to plan from
    assert out.index("kernels: 2 of 2") < out.index("running ")
    assert cli(["run", str(CITY), "--no-compile", *options]) == 0  # kernels compile when a step needs them
    assert "kernels:" not in capsys.readouterr().out and len(asked) == 1


def test_a_run_goes_on_when_it_cannot_tell_which_kernels_are_missing(monkeypatch, capsys):
    from choicegraph.core import compile_kernels

    def broken(project, processes=None):
        raise OSError("no cache folder")

    monkeypatch.setattr(compile_kernels, "start", broken)
    assert cli(["run", str(CITY), "--option", "households=20", "--option", "firms=10", "-q", "--no-save"]) == 0
    out = capsys.readouterr().out
    assert "not compiled ahead of the run (OSError: no cache folder)" in out and "running " in out


def _omx_with_coded_skims(path):
    """An omx file of three skims: few distinct values (uint8 codes), more (uint16 codes) and many (float32)."""
    h5py = pytest.importorskip("h5py")
    rng = np.random.default_rng(3)
    with h5py.File(path, "w") as f:
        f.attrs["OMX_VERSION"] = np.bytes_("0.2")
        f.attrs["SHAPE"] = np.array([300, 300], np.int32)
        f.create_group("lookup").create_dataset("zone_number", data=np.arange(1, 301))
        data = f.create_group("data")
        for name, distinct in (("FEW", 40), ("SOME", 3000), ("MANY", 90_000)):  # MANY: every cell its own value
            values = rng.uniform(1, 90, distinct)
            data.create_dataset(
                f"{name}__AM", data=rng.choice(values, (300, 300)) if distinct < 90_000 else values.reshape(300, 300)
            )
    return path


def test_compile_builds_the_skim_store_and_the_helpers_take_the_types_a_run_reads(tmp_path):
    """`built_types` converts the omx files first, as a run does, so that the kernels are built for the coded
    skims; and each helper is warmed with arrays of the types the run's own lookups hand it (data.gather_od)."""
    from types import SimpleNamespace

    from choicegraph.core.compile_kernels import _helper_call, built_types, helpers
    from choicegraph.core.world.skim_catalog import SkimCatalog, SkimSource

    catalog = SkimCatalog()
    catalog.add(SkimSource(store=tmp_path / "store", omx=[_omx_with_coded_skims(tmp_path / "skims.omx")]))
    project = SimpleNamespace(world=SimpleNamespace(skim_catalog=catalog))
    assert not (tmp_path / "store" / "manifest.json").exists()
    types, unbuilt = built_types(project)  # type: ignore[arg-type]
    assert (tmp_path / "store" / "manifest.json").exists() and unbuilt == []
    assert types == SkimTypes({"FEW": "uint8", "SOME": "uint16"})
    assert [h.label for h in helpers(types)] == [
        "gather",
        "gather_coded (uint16 codes)",
        "gather_coded (uint8 codes)",
        "inverse_cdf",
        "sample_rows",
    ]
    store = SkimStore(tmp_path / "store")
    for matrix in (store.matrix("MANY", "AM"), store.transposed("MANY", "AM")):  # float32 skims, as stored
        _, args = _helper_call(helpers(types)[0])
        assert numba.typeof(args[0]) == numba.typeof(np.asarray(matrix))
    for name, kind in types.codes.items():
        for matrix in (store.matrix(name, "AM"), store.transposed(name, "AM")):
            _, args = _helper_call(next(h for h in helpers(types) if h.codes == kind))
            assert numba.typeof(args[0]) == numba.typeof(np.asarray(matrix.codes))
            assert numba.typeof(args[1]) == numba.typeof(np.asarray(matrix.values))
    # no store folder and nothing to build it from: reported, not built for float32
    nothing = SkimCatalog()
    nothing.add(SkimSource(store=tmp_path / "other"))
    assert built_types(SimpleNamespace(world=SimpleNamespace(skim_catalog=nothing))) == (
        SkimTypes(),
        [str(tmp_path / "other")],
    )  # type: ignore[arg-type]


@pytest.mark.slow
def test_a_run_compiles_no_helper_after_compile_has_warmed_them(tmp_path):
    """The helper kernels (skim lookups, draws of choices and of zone samples) are built by compile for a store's
    types: a second process makes the run's own calls and Numba loads every one from its cache."""
    root = tmp_path / "root"
    env = {**os.environ, "CHOICEGRAPH_CACHE": str(root)}
    env.pop("NUMBA_CACHE_DIR", None)
    warm = (
        "from choicegraph.core import compile_kernels as ck\nfrom choicegraph.kernels import runtime\n"
        "hs = ck.helpers(ck.SkimTypes({'a': 'uint8', 'b': 'uint16'}))\n"
        "print('missing before', len(ck.missing(hs)), 'of', len(hs), flush=True)\n"
        "print('compiled', sum(ck._warm(h).compiled for h in hs), flush=True)\n"
        "runtime._READY.clear()\n"
        "print('missing after', len(ck.missing(hs)), flush=True)\n"
    )
    first = subprocess.run([sys.executable, "-I", "-c", warm], env=env, capture_output=True, text=True, check=True)
    assert first.stdout.splitlines() == ["missing before 5 of 5", "compiled 5", "missing after 0"]
    assert {p.name.split(".")[0] for p in (root / "numba").rglob("*.nbi")} == {
        "skim_lookups",
        "draw_choices",
    }  # all in the one folder
    run = (
        "import numpy as np\n"
        "from choicegraph import data, random_draws\nfrom choicegraph.kernels import draw_choices, skim_lookups\n"
        "n, side = data.PARALLEL_GATHER_MIN + 1, 50\n"
        "r = np.random.default_rng(1)\n"
        "o, d, rows = (r.integers(0, side, n), r.integers(0, side, n), np.arange(n))\n"
        "def stored(a):\n"
        "    return np.frombuffer(a.tobytes(), dtype=a.dtype).reshape(a.shape)  # read-only, as a store's map\n"
        "plain = stored(r.random((side, side)).astype(np.float32))\n"
        "for kind in ('uint8', 'uint16'):\n"
        "    codes = stored(r.integers(0, 40, (side, side)).astype(kind))\n"
        "    m = data.CodedMatrix(codes, stored(r.random(40).astype(np.float32)))\n"
        "    data.gather_od(m, o, d, rows, np.empty(n))\n"
        "data.gather_od(plain, o, d, rows, np.empty(n))\n"
        "P = r.random((2000, 600))\n"
        "random_draws.pick(P, r.random(2000))\n"
        "random_draws.sample_rows(P[:50], np.arange(2000) % 50, r.random((2000, 8)), np.full(2000, 8))\n"
        "kernels = (skim_lookups.gather, skim_lookups.gather_coded, draw_choices.inverse_cdf, draw_choices.sample_rows)\n"
        "print([sum(k.dispatcher.stats.cache_misses.values()) for k in kernels], [sum(k.dispatcher.stats.cache_hits.values()) for k in kernels])\n"
    )
    second = subprocess.run([sys.executable, "-I", "-c", run], env=env, capture_output=True, text=True, check=True)
    assert second.stdout.strip() == "[0, 0, 0, 0] [1, 2, 1, 1]"


def test_every_loop_over_the_cores_takes_its_turn():
    """Numba ends the process when two threads each start a parallel loop, with the threads it has on most Macs."""
    kernels = Path(runtime.__file__).parent
    direct = [p.name for p in kernels.parent.rglob("*.py") if "parallel=True" in p.read_text(encoding="utf-8")]
    assert direct == ["every_core.py"]


@pytest.mark.skipif(not hasattr(os, "fork"), reason="Windows has no fork")
def test_a_process_forked_during_a_loop_can_start_its_own():
    run = (
        "import os\nfrom choicegraph.kernels import every_core\n"
        "with every_core._turn:\n"
        "    child = os.fork()\n"
        "    if child == 0:\n"
        "        os._exit(every_core._turn.locked())\n"
        "print(os.waitpid(child, 0)[1], every_core._turn.locked())\n"
    )
    done = subprocess.run([sys.executable, "-c", run], capture_output=True, text=True)
    assert done.stdout.split() == ["0", "False"], done.stderr


@pytest.mark.slow
def test_threads_look_skims_up_side_by_side_with_the_threads_numba_has_on_a_mac():
    run = (
        "import numpy as np, numba\nfrom concurrent.futures import ThreadPoolExecutor\n"
        "from choicegraph import data\n"
        "n, side = data.PARALLEL_GATHER_MIN + 1, 50\n"
        "r = np.random.default_rng(1)\n"
        "m, o, d = r.random((side, side)), r.integers(0, side, n), r.integers(0, side, n)\n"
        "def look(_):\n"
        "    out = np.empty(n)\n"
        "    data.gather_od(m, o, d, np.arange(n), out)\n"
        "    return bool((out == m[o, d]).all())\n"
        "with ThreadPoolExecutor(8) as pool:\n"
        "    print(all(pool.map(look, range(200))), numba.threading_layer())\n"
    )
    env = {**os.environ, "NUMBA_THREADING_LAYER": "workqueue", "NUMBA_NUM_THREADS": "2"}
    done = subprocess.run([sys.executable, "-c", run], env=env, capture_output=True, text=True)
    assert (done.returncode, done.stdout.split()) == (0, ["True", "workqueue"]), done.stderr
