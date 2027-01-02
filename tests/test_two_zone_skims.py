"""Two zone levels: skims between large zones, and a few between near pairs of small
zones, read as if every one had been copied out to all pairs of small zones."""

import weakref
from types import SimpleNamespace

import numba
import numpy as np
import polars as pl
import pytest

import choicegraph
import choicegraph.kernels.skim_lookups
from choicegraph import SkimStore, engine
from choicegraph.core.check.graph import describe
from choicegraph.core.compile_kernels import Helper, _helper_call, helpers, store_types
from choicegraph.core.tables.matrices import sum_trips
from choicegraph.core.world.skim_catalog import build_catalog, parse_catalog, take_scaling
from choicegraph.data import PARALLEL_GATHER_MIN, DataContext, PeriodGroups
from choicegraph.engine import SAMPLE_KEY, compile_model
from choicegraph.errors import DataError
from choicegraph.expression_values import Evaluator
from choicegraph.kernels.engine_used import collecting
from choicegraph.kernels.logsum_plan import own_inputs, plan_logsums
from choicegraph.kernels.plan import example_legs
from choicegraph.kernels.utility_plan import plan_utilities, utility_data
from choicegraph.random_draws import RandomStreams
from choicegraph.skimstore import SkimStoreWriter, store_digest, sync_store
from choicegraph.spec import parse_spec
from choicegraph.two_zone_skims import SmallZones, SmallZonesWriter, TwoZoneSkims, write_two_zone_store
from projects import write_project

LARGE = np.array([70, 10, 40, 20])
SMALL = np.array([301, 105, 222, 110, 190, 404, 250, 333, 127, 180, 290, 111])
LARGE_OF = np.array([10, 20, 10, 40, 70, 20, 10, 40, 70, 70, 10, 20])
PERIODS = ("AM", "PM")


def write_large(folder, scale=1.0, zones=LARGE):
    rng = np.random.default_rng(3)
    with SkimStoreWriter(folder, zones) as w:
        w.add("DISTWALK", None, rng.uniform(0.5, 9, (4, 4)))
        w.add("DIST", None, rng.uniform(1, 30, (4, 4)))
        for p in PERIODS:
            w.add("TIME", p, scale * rng.uniform(2, 60, (4, 4)))
    return folder


def write_small(folder):
    """Two pair lists: DISTWALK also has a large-zone skim, BIKE has none."""
    rng = np.random.default_rng(4)
    o, d = np.nonzero(rng.random((12, 12)) < 0.3)
    mixed = rng.permutation(len(o))
    walk = rng.uniform(0, 3, len(o))
    walk[0] = np.nan  # a listed pair this skim lacks
    b = rng.permutation(144)[:40]
    with SmallZonesWriter(folder, SMALL, LARGE_OF) as w:
        w.add_pairs(SMALL[o[mixed]], SMALL[d[mixed]], {"DISTWALK": walk, "MINUTES": walk * 20})
        w.add_pairs(SMALL[b // 12], SMALL[b % 12], {"BIKE": rng.uniform(0.1, 20, 40)})
    return folder


@pytest.fixture(scope="module")
def folders(tmp_path_factory):
    root = tmp_path_factory.mktemp("twozone")
    return write_large(root / "large"), write_small(root / "small")


@pytest.fixture(scope="module")
def two(folders):
    return TwoZoneSkims(SkimStore(folders[0]), SmallZones.open(folders[1]))


@pytest.fixture(scope="module")
def copied(folders, two):
    """The same skims as an ordinary store between small zones, made by looping over pairs."""
    at = [LARGE.tolist().index(z) for z in LARGE_OF]
    large = SkimStore(folders[0])
    folder = folders[0].parent / "copied"
    with SkimStoreWriter(folder, SMALL) as w:
        for name in sorted(two.names()):
            for period in PERIODS if name == "TIME" else (None,):
                m = np.zeros((12, 12), np.float32)
                if name in large.names():
                    m = np.array(large.matrix(name, period or "ALL")[np.ix_(at, at)])
                pairs = two.small.pairs.get(name)
                for i in range(12) if pairs else ():
                    for k in range(pairs.start[i], pairs.start[i + 1]):
                        if not np.isnan(pairs.values[k]):
                            m[i, pairs.dest[k]] = pairs.values[k]
                w.add(name, period, m)
    return SkimStore(folder)


def test_a_pair_reads_its_own_value_then_the_large_zones_then_zero(tmp_path):
    large = SkimStore(write_large(tmp_path / "large"))
    with SmallZonesWriter(tmp_path / "small", [1, 2, 3], [10, 10, 40]) as w:
        w.add_pairs([2, 1, 1], [1, 3, 2], {"DISTWALK": [0.25, np.nan, 0.5], "BIKE": [4.0, 5.0, 6.0]})
    s = TwoZoneSkims(large, SmallZones.open(tmp_path / "small"))
    between = large.lookup("DISTWALK", np.array([10, 10]), np.array([40, 10]), "AM")
    got = s.lookup("DISTWALK", np.array([2, 1, 1, 3]), np.array([1, 2, 3, 3]), "AM")
    assert got[:3].tolist() == [0.25, 0.5, between[0]]  # listed, listed, listed as missing
    assert s.lookup("DISTWALK", [1], [1], "AM")[0] == between[1]  # not listed
    assert s.lookup("BIKE", np.array([1, 3]), np.array([3, 1]), "AM").tolist() == [5.0, 0.0]
    with pytest.raises(DataError, match="no such skim"):
        s.lookup("TRAM", [1], [1], "AM")
    with pytest.raises(DataError, match="no whole matrix"):
        s.matrix("DIST", "AM")


def test_lookups_equal_skims_copied_out_to_every_pair(two, copied):
    rng = np.random.default_rng(0)
    o, d = rng.choice(SMALL, (50, 7)), rng.choice(SMALL, (50, 7))
    p = rng.choice(PERIODS, 50)
    labels, codes = np.unique(p, return_inverse=True)
    grouped = PeriodGroups(labels, codes)
    for name in copied.names():
        for period in ("AM", np.broadcast_to(p[:, None], o.shape)):
            assert np.array_equal(two.lookup(name, o, d, period), copied.lookup(name, o, d, period))
        one = lambda s: s.lookup(name, o, d, grouped.broadcast(o.shape))  # noqa: B023
        assert np.array_equal(one(two), one(copied))
        every = np.arange(12)
        assert np.array_equal(two.block(name, "PM", slice(3, 8)), copied.block(name, "PM", slice(3, 8)))
        assert np.array_equal(two.block(name, "AM", every[::-1], every[2:5]), copied.matrix(name, "AM")[::-1, 2:5])
        assert np.array_equal(two.block_back(name, "AM", every[:4], every[::-2]), copied.matrix(name, "AM")[::-2, :4].T)
    assert two.names() == copied.names() and two.periods() == copied.periods()


def test_the_search_for_large_lookups_finds_the_same_pairs(two, copied, monkeypatch):
    # as plain Python; the slow test below compiles it
    monkeypatch.setattr(
        "choicegraph.kernels.skim_lookups.overlay", choicegraph.kernels.skim_lookups.overlay.__wrapped__
    )
    monkeypatch.setattr("choicegraph.two_zone_skims.PARALLEL_GATHER_MIN", 1)
    o, d = np.repeat(SMALL, 12), np.tile(SMALL, 12)
    for name in ("DISTWALK", "BIKE", "MINUTES"):
        assert np.array_equal(two.lookup(name, o, d, "AM"), copied.lookup(name, o, d, "AM"))


@pytest.mark.slow
def test_large_lookups_run_the_compiled_search(two, copied):
    rng = np.random.default_rng(1)
    o, d = rng.choice(SMALL, (2, PARALLEL_GATHER_MIN + 1))
    for name in ("DISTWALK", "BIKE"):
        assert np.array_equal(two.lookup(name, o, d, "AM"), copied.lookup(name, o, d, "AM"))


def test_compile_builds_the_search_for_the_types_a_lookup_gives_it(folders, two, monkeypatch):
    given = []
    monkeypatch.setattr("choicegraph.kernels.skim_lookups.overlay", lambda *args: given.append(args))
    monkeypatch.setattr("choicegraph.two_zone_skims.PARALLEL_GATHER_MIN", 1)
    two.lookup("DISTWALK", SMALL[:, None], SMALL, "AM")
    typed = lambda args: [numba.typeof(a) for a in args]
    assert typed(given[0]) == typed(_helper_call(Helper("overlay"))[1])

    large, small = map(str, folders)
    for skims, two_zones in ({"store": large, "small_zones": small}, True), ({"store": large}, False):
        catalog = build_catalog(parse_catalog(skims, "p"), folders[0].parent, {})
        types, missing = store_types(SimpleNamespace(world=SimpleNamespace(skim_catalog=catalog)))  # type: ignore[arg-type]
        assert not missing and types.pairs == ({"DISTWALK", "BIKE", "MINUTES"} if two_zones else None)
        assert (Helper("overlay") in helpers(types)) is two_zones


OD = {"orig": "chooser.home_zone", "period": "chooser.period"}


def models():
    mode = {
        "model": "mode",
        "unit": "tours",
        "od": {**OD, "dest": "chooser.dest_zone"},
        "alternatives": ["walk", "car", "bike"],
        "availability": {"walk": "od.DISTWALK < 4", "bike": "od.BIKE > 0"},
        "utilities": [
            "is_walk * p.b_walk * od.DISTWALK",
            "is_car * p.b_time * od.TIME",
            "is_bike * p.b_bike * od.BIKE",
        ],
        "attributes": {"walk": {"is_walk": 1}, "car": {"is_car": 1}, "bike": {"is_bike": 1}},
    }
    dest = {
        "model": "place",
        "unit": "tours",
        "od": OD,
        "alternatives_from": "zones",
        "alternatives": ["zone"],
        "utilities": ["log(dest.jobs)", "p.b_dist * od.DISTWALK * chooser.slow", "p.theta * logsum.mode"],
        "logsums": {"mode": "mode.yaml"},
    }
    mode = compile_model(parse_spec(mode), {"b_walk": -0.6, "b_time": -0.05, "b_bike": -0.2})
    return mode, compile_model(parse_spec(dest), {"b_dist": -0.1, "theta": 0.7}, {"mode": mode})


def context(skims, n=60):
    rng = np.random.default_rng(5)
    tours = pl.DataFrame(
        {
            "tour_id": np.arange(n),
            "home_zone": rng.choice(SMALL, n),
            "dest_zone": rng.choice(SMALL, n),
            "period": rng.choice(PERIODS, n),
            "slow": rng.choice([0.5, 1.0], n),
            "w": np.ones(n),
        }
    )
    zones = pl.DataFrame({"zone_id": SMALL[::-1], "jobs": rng.uniform(1, 90, 12)})
    return DataContext({"tours": tours, "zones": zones}, {"tours": "tour_id", "zones": "zone_id"}, skims=skims)


def test_a_model_gives_the_same_utilities_as_with_skims_copied_out(two, copied):
    mode, dest = models()
    for model in (mode, dest):
        a, b = model.bind(context(two)), model.bind(context(copied))
        assert np.array_equal(a.utilities(), b.utilities())
        assert np.array_equal(a.probabilities(), b.probabilities())


def test_the_return_leg_reads_the_other_direction(two, copied):
    raw = {
        "model": "back",
        "unit": "tours",
        "od": {**OD, "back_period": "PM"},
        "alternatives_from": "zones",
        "alternatives": ["zone"],
        "utilities": ["p.b * do.DISTWALK", "p.b * do.BIKE", "p.b * do.TIME"],
    }
    model = compile_model(parse_spec(raw), {"b": -0.1})
    assert np.array_equal(model.bind(context(two)).utilities(), model.bind(context(copied)).utilities())


JOBS = "dest.jobs * exp(-0.1 * (od.TIME + do.TIME))"


def zones_model(terms, available="1 > 0"):
    """A model of the zones themselves, each choosing among all of them, as an accessibility is."""
    raw = {
        "unit": "zones",
        "od": {"orig": "chooser.zone_id", "period": "AM", "back_period": "PM"},
        "alternatives_from": "zones",
        "alternatives": ["zone"],
        "availability": {"zone": available},
        "utilities": terms,
    }
    return compile_model(parse_spec({"model": "near", **raw}), {})


@pytest.mark.parametrize(
    "terms",
    [
        [JOBS, "exp(od.TIME)"],  # between large zones
        ["dest.jobs * ((od.DISTWALK + do.DISTWALK <= 3) * exp(-do.DISTWALK))"],  # listed one way or the other
        ["dest.jobs * exp(-od.BIKE)", "do.MINUTES > od.TIME"],  # pairs of two lists, that large zones do not have
        ["log(od.DISTWALK + chooser.jobs * orig.jobs)"],  # with values of the chooser
        ["exp(od.TIME)", "(dest.zone_id == chooser.zone_id) * od.BIKE"],
    ],
)
def test_what_is_worked_out_between_large_zones_is_what_every_small_zone_gives(two, copied, terms, monkeypatch):
    model = zones_model(terms, "od.DISTWALK + do.TIME < 60")
    got, there = model.bind(context(two)), model.bind(context(copied))
    assert got._large_zones is not None and there._large_zones is None
    assert np.array_equal(got.utilities(), there.utilities())
    monkeypatch.setattr("choicegraph.expression_values._LargeZones.has", lambda self, node: False)
    assert np.array_equal(model.bind(context(two)).utilities(), got.utilities())


def test_a_bound_model_is_gone_with_its_last_reference(two):
    """Not only when Python looks for circles, or the chunks of a step pile up."""
    bound = zones_model([JOBS]).bind(context(two))
    assert bound._large_zones is not None
    gone = weakref.ref(bound)
    del bound
    assert gone() is None


def test_zones_in_one_large_zone_are_like_unless_the_model_tells_them_apart(two, copied):
    data = context(two)
    zones = data.tables["zones"]
    first, like = zones_model([JOBS], "od.DIST < 50").like_origins(data, zones)
    assert len(first) == 4
    every = zones_model([JOBS], "od.DIST < 50").bind(data).utilities()
    assert np.array_equal(every[first][like], every)
    for term in ("exp(od.DISTWALK)", "od.TIME * chooser.jobs", "od.TIME * orig.jobs", "od.TIME * (dest.zone_id == 5)"):
        assert (zones_model([term]).like_origins(data, zones) is None) == ("dest" not in term), term
    assert zones_model([JOBS], "chooser.jobs > 3").like_origins(data, zones) is None
    assert zones_model([JOBS]).like_origins(context(copied), zones) is None


def sampled():
    """A choice of zone among a sample of 5. Its legs, to the zone and from it, read a skim between large zones only, one
    that some pairs of small zones have too, and one that only they have; `out` and `back` are logsums of a mode to and
    from the zone."""
    legs = [f"p.{b} * {leg}.{x}" for x in ("TIME", "DISTWALK", "BIKE") for b, leg in (("b", "od"), ("c", "dp"))]
    raw = {
        "unit": "tours",
        "od": {**OD, "primary": "chooser.dest_zone"},
        "alternatives_from": "zones",
        "alternatives": ["zone"],
        "utilities": [*legs, "log(dest.jobs)"],
    }
    near = {"zone": "not (chooser.slow < 1 and dp.BIKE > 9) and od.DISTWALK < 8"}
    mode, coefficients = models()[0], {"b": -0.1, "c": -0.02, "theta": 0.7}
    sampler = compile_model(parse_spec({**raw, "model": "place_sample", "availability": near}), coefficients)
    place = {
        **raw,
        "model": "place",
        "utilities": [*raw["utilities"], "p.theta * logsum.out", "p.theta * logsum.back"],
        "logsums": {"out": "mode.yaml", "back": "mode.yaml"},
        "logsum_inputs": {"back": {"home_zone": "alt.zone_id"}},
        "sample": {"size": 5, "spec": "place_sample.yaml"},
    }
    return compile_model(parse_spec(place), coefficients, {SAMPLE_KEY: sampler, "out": mode, "back": mode})


def same_from_kernels(two, monkeypatch):
    """Kernels give a two-zone model the sample, the logsums and the utilities that NumPy gives it."""
    model, ctx, draws = sampled(), context(two), RandomStreams(3).step("place.sample")
    bound = []
    for least in (1, 10**12):
        monkeypatch.setattr(engine, "KERNEL_MIN_PAIRS", least)
        monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", least)
        with collecting() as report, pytest.warns(UserWarning, match="is a skim between pairs"):
            bound.append(model.bind(ctx, draws=draws, terms=False))
            bound[-1].utilities()
        assert report.engine == ("kernel" if least == 1 else "numpy") and not (
            report.why or (report.numpy and least == 1)
        )
    kernel, numpy_ = bound
    assert kernel.picks.any(axis=1).all() and np.array_equal(kernel.drawn, numpy_.drawn)
    assert np.array_equal(kernel.picks, numpy_.picks)
    assert np.allclose(kernel.pick_prob, numpy_.pick_prob, rtol=1e-12, atol=0)
    there = kernel.picks > 0
    assert np.allclose(kernel.utilities()[there], numpy_.utilities()[there], rtol=1e-12, atol=1e-12)


def test_kernels_read_both_zone_levels(two, monkeypatch, plain_logsums, plain_utilities):
    same_from_kernels(two, monkeypatch)


@pytest.mark.slow
def test_compiled_kernels_read_both_zone_levels(two, monkeypatch):
    same_from_kernels(two, monkeypatch)


def test_a_kernel_names_the_large_zones_it_reads(two, monkeypatch):
    """For skims larger than the memory: the rows of a sample model's origins, the cells of a logsum's pairs."""
    monkeypatch.setattr("choicegraph.skimstore.fits", lambda size: False)
    parts, ctx = [], context(two)
    monkeypatch.setattr("choicegraph.skimstore.read_ahead", lambda asked: parts.append([p[-1].at for p in asked]))
    tours, at = ctx.table("tours"), lambda zones: two.large_at[two.positions(np.asarray(zones))]
    homes = at(tours["home_zone"])
    model = sampled().submodels[SAMPLE_KEY]
    utility_data(plan_utilities(model.spec), Evaluator(model, ctx, tours))
    rows, columns = zip(*parts.pop(), strict=True)
    assert not parts and all(c is None for c in columns)
    assert set(np.concatenate(rows).tolist()) == set(homes.tolist())
    spec = parse_spec({"model": "way", "unit": "tours", "alternatives": ["a", "b"], "utilities": ["od.DIST", "do.DIST"],
        "od": {"orig": "chooser.home_zone", "dest": "chooser.dest_zone", "period": "AM", "back_period": "AM"}})  # fmt: skip
    model = compile_model(spec, {})
    monkeypatch.setattr("choicegraph.skimstore.FEW", 0)  # the pages of the pairs, not the matrix
    list(own_inputs(plan_logsums(spec), Evaluator(model, ctx, tours)))
    (out, back), there = parts.pop(), at(tours["dest_zone"])
    pairs = lambda a, b: set(zip(a.tolist(), b.tolist(), strict=True))
    assert pairs(*out) == pairs(homes, there) and pairs(*back) == pairs(there, homes)


def test_compile_builds_kernels_for_the_types_of_both_zone_levels(folders, two):
    skims, ctx = {"store": str(folders[0]), "small_zones": str(folders[1])}, context(two)
    catalog = build_catalog(parse_catalog(skims, "p"), folders[0].parent, {})
    types, _ = store_types(SimpleNamespace(world=SimpleNamespace(skim_catalog=catalog)))  # type: ignore[arg-type]
    model = sampled().submodels[SAMPLE_KEY]
    plan = plan_utilities(model.spec)
    legs = utility_data(plan, Evaluator(model, ctx, ctx.table("tours"))).parts[0].skims
    assert len(legs) == 6 and [numba.typeof(leg) for leg in legs] == [
        numba.typeof(leg) for leg in example_legs(plan, types)
    ]


def turned(small, name):
    """The pairs of a skim by destination, back in the order of the origins."""
    pairs = small.transposed(name)
    to = np.repeat(np.arange(len(small.zone_ids)), np.diff(pairs.start))
    back = np.lexsort((to, pairs.dest))
    return pairs.dest[back], to[back], pairs.read[back]


@pytest.mark.parametrize("at_once", [7, 1 << 20])
def test_the_pairs_by_destination_are_a_file_that_later_runs_map(tmp_path, monkeypatch, at_once):
    monkeypatch.setattr("choicegraph.two_zone_skims.TURN_PAIRS", at_once)
    folder = write_small(tmp_path / "small")
    small = SmallZones.open(folder, {"MINUTES": 2.0})
    for name, pairs in small.pairs.items():
        o = np.repeat(np.arange(12), np.diff(pairs.start))
        for got, want in zip(turned(small, name), (o, pairs.dest, pairs.read), strict=True):
            assert np.array_equal(got, want, equal_nan=got.dtype.kind == "f")
        by_hand = SmallZones(small.zone_ids, small.large_ids, {name: pairs})  # of no folder: held in memory
        assert np.array_equal(turned(by_hand, name)[2], pairs.read, equal_nan=True)
    made = sorted(p.name for p in (folder / "transposed").rglob("*.npy"))
    assert made.count("dest.npy") == 2 and len(made) == 7  # two lists: start, dest and a file for each skim
    before = {p: p.stat().st_ino for p in folder.rglob("*.npy")}
    SmallZones.open(folder).transposed("BIKE")
    assert before == {p: p.stat().st_ino for p in folder.rglob("*.npy")}
    # a list put in the folder since is another one
    monkeypatch.setattr("choicegraph.two_zone_skims._newer", lambda path, than: False)
    SmallZones.open(folder).transposed("BIKE")
    assert before != {p: p.stat().st_ino for p in folder.rglob("*.npy")}
    # nowhere to write: in memory
    monkeypatch.setattr(
        "choicegraph.two_zone_skims._write_turned", lambda *args: (_ for _ in ()).throw(PermissionError())
    )
    assert np.array_equal(turned(SmallZones.open(folder), "BIKE")[2], small.pairs["BIKE"].read)


def test_a_list_of_no_pairs_can_be_turned(tmp_path):
    with SmallZonesWriter(tmp_path / "small", SMALL, LARGE_OF) as w:
        w.add_pairs([], [], {"BIKE": np.zeros(0)})
    assert SmallZones.open(tmp_path / "small").transposed("BIKE").start.tolist() == [0] * 13


def test_the_catalog_lays_versions_over_the_large_zones(folders, tmp_path):
    large, small = folders
    spec = parse_catalog({"store": "large", "small_zones": "small"}, "p")
    cat = build_catalog(spec, tmp_path, {"skims_dir": str(large.parent)})
    before = cat.current()
    assert isinstance(before, TwoZoneSkims) and before.whole.zone_ids.tolist() == LARGE.tolist()
    assert cat.record()["digest"] == f"{store_digest(large)}+{store_digest(small)}"
    with SkimStoreWriter(tmp_path / "v1", LARGE) as w:
        w.add("TIME", "AM", np.full((4, 4), 99.0))
    cat.add_version(tmp_path / "v1")
    after = cat.current()
    get = lambda s, name, p: s.lookup(name, SMALL, SMALL[::-1], p)
    assert (get(after, "TIME", "AM") == 99).all()
    for name, p in (("TIME", "PM"), ("DISTWALK", "AM"), ("BIKE", "AM")):
        assert np.array_equal(get(after, name, p), get(before, name, p))
    after.warm({"TIME", "BIKE"}, ["AM"])  # pair skims have nothing to prefetch
    # a second store of skims: lies over the large zones too
    spec = parse_catalog([{"store": "large", "small_zones": "small"}, str(tmp_path / "v1")], "p")
    listed = build_catalog(spec, tmp_path, {"skims_dir": str(large.parent)})
    assert listed.small_zones and np.array_equal(get(listed.current(), "TIME", "AM"), get(after, "TIME", "AM"))


def test_times_scales_a_skim_at_both_levels(folders, two, tmp_path):
    """DISTWALK is between large zones and between pairs of small ones, TIME only the first and BIKE only the second."""
    skims, scaling = take_scaling({"store": "large", "small_zones": "small", "times": {"DISTWALK|TIME|BIKE": 1.5}}, "p")
    cat = build_catalog(parse_catalog(skims, "p"), tmp_path, {"skims_dir": str(folders[0].parent)}, scaling)
    dear = cat.current()
    for name, number in (("DISTWALK", 1.5), ("TIME", 1.5), ("BIKE", 1.5), ("DIST", 1), ("MINUTES", 1)):
        pairs = (np.arange(12)[:, None], np.arange(12)[None, :], "AM")
        assert np.allclose(dear.gather(name, *pairs), number * two.gather(name, *pairs), rtol=1e-6), name
        assert np.allclose(dear.block(name, "AM", [2, 5]), number * two.block(name, "AM", [2, 5]), rtol=1e-6), name
    assert cat.record()["digest"].endswith("+%s times {1.5 for BIKE, DISTWALK, TIME}" % store_digest(folders[1]))


def test_trips_between_small_zones_are_summed_between_the_large_ones(two):
    trips = pl.DataFrame({"id": [1, 2, 3], "o": [301, 222, 110], "d": [105, 404, 190]})  # 10 to 20 twice, 40 to 70
    options = {"from": "trips", "classes": {"all": {"modes": None, "occupancy": None}}, "legs": [("o", "d", None)]}
    out = sum_trips("t", "demand", trips, "id", options, None, two.zone_ids, whole=(two.whole.zone_ids, two.large_at))
    m = out.dense(("all", "all"))
    want = np.zeros((4, 4))
    want[1, 3], want[2, 0] = 2, 1
    assert out.zone_ids.tolist() == LARGE.tolist() and np.array_equal(m, want)


def test_a_project_reads_writes_and_checks_two_zone_levels(folders, tmp_path):
    """small_zones: in project.yaml, through a model step and a step that writes skims."""
    large, small = folders
    data = (
        "import polars as pl\n\ndef build(world, **_):\n"
        f"    zones = {SMALL.tolist()}\n"
        "    world.add('zones', pl.DataFrame({'zone_id': zones}))\n"
        "    world.add('persons', pl.DataFrame({'person_id': range(300), 'home': [zones[i % 12] for i in range(300)]}))\n"
    )
    entities = (
        "entities:\n  zones: {key: zone_id, attrs: []}\n"
        "  persons: {key: person_id, attrs: [home], links: {work_zone: {to: zones}}}\n"
    )
    code = (
        "import numpy as np\n\ndef assign(step):\n    with step.write_skims() as w:\n"
        "        w.add('TIME', 'AM', np.full((4, 4), 7.0))\n"
    )
    place = (
        "model: place\nunit: persons\nod: {orig: chooser.home, period: AM}\nalternatives_from: zones\n"
        "alternatives: [zone]\nutilities: [p.b * od.TIME, p.b * od.BIKE]\ncoefficients: coef.csv\n"
    )
    steps = (
        "  - {python: steps.assign, reads: [], writes: [skims.TIME]}\n  - {model: models/place.yaml, link: work_zone}\n"
    )
    skims = f"skims: {{store: '{large}', small_zones: '{small}'}}\n"
    models = {"place.yaml": place, "coef.csv": "name,value\nb,-0.1\n"}
    write_project(tmp_path, data, entities, steps, models, code=code, project=skims)
    assert not describe(tmp_path).problems
    cg = choicegraph.open(tmp_path, run_dir=tmp_path / "run")
    cg.run_package("travel")
    now = cg.world.current_skims()
    assert isinstance(now, TwoZoneSkims) and now.whole.upper[0].shape == (4, 4)
    assert (now.lookup("TIME", SMALL, SMALL[::-1], "AM") == 7).all()
    assert set(cg.log.frame["option"].to_list()) <= set(SMALL.tolist())


def test_small_zones_are_checked(folders, tmp_path):
    large = SkimStore(folders[0])
    w = SmallZonesWriter(tmp_path / "s", [1, 2], [10, 20])
    with pytest.raises(DataError, match="listed more than once"):
        w.add_pairs([1, 1], [2, 2], {"BIKE": [1.0, 2.0]})
    with pytest.raises(DataError, match="not in skim zone system"):
        w.add_pairs([1], [9], {"BIKE": [1.0]})
    w.add_pairs([1], [2], {"TIME": [1.0]})
    with pytest.raises(DataError, match="added twice"):
        w.add_pairs([1], [2], {"TIME": [1.0]})
    copy = sync_store(w.close(), tmp_path / "copy")
    with pytest.raises(DataError, match=r"\['TIME'\] are between pairs of small zones and, by period"):
        TwoZoneSkims(large, SmallZones.open(copy))
    SmallZonesWriter(tmp_path / "t", [1], [99]).close()
    with pytest.raises(DataError, match="not in skim zone system"):
        TwoZoneSkims(large, SmallZones.open(tmp_path / "t"))


@pytest.fixture
def omx_files(tmp_path):
    h5py = pytest.importorskip("h5py")
    with h5py.File(tmp_path / "road.omx", "w") as f:
        f.create_group("lookup").create_dataset("ZONE", data=np.array([7, 3, 5]))
        base = np.arange(9, dtype=np.float32).reshape(3, 3)
        for name, m in {"TIME__AM": base, "BIKE": base + 100, "BIKE__AM": base}.items():
            f.create_dataset(f"data/{name}", data=m)
    far = "".join(f"{i},99,{i},{i}\n" for i in range(100))  # whole numbers in the first rows, and then fractions
    (tmp_path / "walk.csv").write_text(f"i,OMAZ,DMAZ,WALK\n{far}100,40,10,0.5\n101,10,40,0.25\n")
    (tmp_path / "bike.csv").write_text("OMAZ,DMAZ,BIKE\n20,30,-1.5\n")
    return tmp_path


MODEL_ZONES, MODEL_LARGE = [10, 40, 20, 30, 50], [3, 7, 3, 5, 5]


def test_each_skim_is_stored_at_its_own_level(omx_files):
    pairs = {omx_files / "walk.csv": ["WALK"], omx_files / "bike.csv": ["BIKE"]}
    write_two_zone_store(
        omx_files / "skims", MODEL_ZONES, MODEL_LARGE, [omx_files / "road.omx"], pairs, ignore=["BIKE__*"]
    )
    large = SkimStore(omx_files / "skims" / "large")
    assert large.zone_ids.tolist() == [3, 5, 7]
    skims = TwoZoneSkims(large, SmallZones.open(omx_files / "skims" / "small"))
    at = [1, 0, 1, 2, 2]  # each small zone's large zone in road.omx
    road = np.arange(9).reshape(3, 3)[np.ix_(at, at)]
    everywhere = np.arange(5)
    assert np.array_equal(skims.block("TIME", "AM", everywhere), road)
    bike = road + 100.0
    bike[2, 3] = -1.5
    assert np.array_equal(skims.block("BIKE", "AM", everywhere), bike)  # no AM matrix of its own: ignored
    walk = np.zeros((5, 5))
    walk[1, 0], walk[0, 1] = 0.5, 0.25  # the pair from zone 99, outside the model, is left out
    assert np.array_equal(skims.block("WALK", "AM", everywhere), walk)


def test_two_zone_skims_are_written_again_only_when_a_file_or_the_zones_changed(omx_files):
    store, walk = omx_files / "skims", omx_files / "walk.csv"

    def write(large=MODEL_LARGE):
        write_two_zone_store(store, MODEL_ZONES, large, [omx_files / "road.omx"], {walk: ["WALK"]}, ignore=["BIKE*"])
        skims = TwoZoneSkims(SkimStore(store / "large"), SmallZones.open(store / "small"))
        return skims.lookup("WALK", [40], [10], "AM")[0], (store / "large" / "manifest.json").stat().st_mtime_ns

    first = write()
    assert first[0] == 0.5 and write() == first  # nothing changed, nothing written
    walk.write_text("i,OMAZ,DMAZ,WALK\n0,40,10,0.75\n")
    second = write()
    assert second[0] == 0.75 and second[1] > first[1]
    assert write([3, 7, 3, 5, 3])[1] > second[1]
    walk.unlink()  # a file put away: what is there is used
    assert write([3, 7, 3, 5, 3])[0] == 0.75


def test_two_zone_skims_are_written_again_when_other_skims_are_asked_for(omx_files):
    store, bike = omx_files / "skims", omx_files / "bike.csv"

    def write(pairs, ignore):
        write_two_zone_store(store, MODEL_ZONES, MODEL_LARGE, [omx_files / "road.omx"], pairs, ignore=ignore)
        skims = TwoZoneSkims(SkimStore(store / "large"), SmallZones.open(store / "small"))
        return skims.lookup("BIKE", [20], [30], "AM")[0], skims.names()

    bike.write_text("OMAZ,DMAZ,BIKE,WALK\n20,30,-1.5,4\n")
    assert write({bike: ["BIKE", "WALK"]}, ["BIKE__*"]) == (-1.5, {"BIKE", "WALK", "TIME"})  # the pair's own
    assert write({bike: ["WALK"]}, ["BIKE__*"]) == (105.0, {"BIKE", "WALK", "TIME"})  # between the large zones
    assert write({bike: ["BIKE"]}, ["BIKE__*", "TIME*"]) == (-1.5, {"BIKE"})
    bike.unlink()  # a file put away: what is there is used
    assert write({bike: ["BIKE"]}, ["BIKE__*", "TIME*"]) == (-1.5, {"BIKE"})


def test_a_large_zone_the_skims_lack_is_an_error(omx_files):
    with pytest.raises(DataError, match=r"road.omx: no zone \[8\]"):
        write_two_zone_store(omx_files / "skims", MODEL_ZONES, [3, 7, 3, 5, 8], [omx_files / "road.omx"], {})


def test_a_matrix_float32_storage_changes_is_noted_as_it_is_for_one_zone_level(omx_files, tmp_path):
    h5py = pytest.importorskip("h5py")
    with h5py.File(omx_files / "road.omx", "a") as f:
        f.create_dataset("data/COST__AM", data=np.full((3, 3), 0.1, dtype=np.float64))
    write_two_zone_store(omx_files / "skims", MODEL_ZONES, MODEL_LARGE, [omx_files / "road.omx"], {}, ignore=["BIKE*"])
    manifest = SkimStore(omx_files / "skims" / "large").manifest
    note = next(e["note"] for e in manifest["matrices"] if e["source_name"] == "COST__AM")
    assert note["source_dtype"] == "float64" and 0 < note["max_relative_change"] < 1e-7
    assert manifest["source"]["zones_kept"] == 3 and manifest["source"]["of"] == 3
