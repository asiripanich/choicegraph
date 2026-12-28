"""Skim store: conversion from OMX, lazy float32 access, engine wiring."""

import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import polars as pl
import pytest

from choicegraph import DataError, SkimStore, convert_omx, export_omx, omx as omx_files
from choicegraph.data import DataContext, Skims
from choicegraph.engine import compile_model
from choicegraph.omx import make_store, omx_changed, write_omx
from choicegraph.skimstore import SkimStoreWriter, store_digest, sync_store
from choicegraph.spec_files import load_spec
from toy_data import SPECS, build_context

h5py = pytest.importorskip("h5py")


def _write_omx(path, mats, zones, mapping="zone_number", dtype=np.float64):
    """An OMX file laid out the way openmatrix writes one (chunked, gzip, float64)."""
    with h5py.File(path, "w") as f:
        f.attrs["OMX_VERSION"] = np.bytes_("0.2")
        f.attrs["SHAPE"] = np.array([len(zones)] * 2, np.int32)
        if mapping:
            f.create_group("lookup").create_dataset(mapping, data=zones)
        g = f.create_group("data")
        for k, m in mats.items():
            ds = g.create_dataset(k, data=np.asarray(m, dtype), chunks=True, compression="gzip", shuffle=True)
            ds.attrs["units"] = "minutes"
    return path


@pytest.fixture
def omx(tmp_path):
    rng = np.random.default_rng(0)
    zones = np.array([11, 12, 15, 20, 33, 40])
    mats = {f"CAR_TIME__{p}": rng.uniform(1, 60, (6, 6)) for p in ("AM", "PM")}
    mats["DIST"] = rng.uniform(0.5, 30, (6, 6))
    mats["PT_FARE__AM"] = np.round(rng.uniform(0, 8, (6, 6)), 2)
    return _write_omx(tmp_path / "skims.omx", mats, zones), mats, zones


def test_convert_keeps_names_periods_and_zone_mapping(omx, tmp_path):
    path, mats, zones = omx
    s = SkimStore(convert_omx(path, tmp_path / "store"))
    assert s.names() == {"CAR_TIME", "DIST", "PT_FARE"}
    assert s.periods() == ["AM", "PM"]
    assert np.array_equal(s.zone_ids, zones)
    assert s.manifest["zones"]["mapping"] == "zone_number"
    assert s.dtype == np.float32 and s.matrix("CAR_TIME", "PM").dtype == np.float32
    assert np.allclose(s.matrix("CAR_TIME", "PM"), mats["CAR_TIME__PM"], rtol=1e-6)
    names = {e["source_name"] for e in s.manifest["matrices"]}
    assert names == set(mats)
    note = next(e["note"] for e in s.manifest["matrices"] if e["source_name"] == "CAR_TIME__AM")
    assert note["source_dtype"] == "float64" and 0 < note["max_relative_change"] < 1e-7
    assert note["attrs"]["units"] == "minutes"


def test_convert_keeps_an_attribute_with_no_value_as_null(omx, tmp_path):
    path, mats, zones = omx  # ActivitySim's prototype_mwcog skims have such attributes
    with h5py.File(path, "a") as f:
        f["data"]["DIST"].attrs["description"] = h5py.Empty("S1")
    s = SkimStore(convert_omx(path, tmp_path / "store"))
    note = next(e["note"] for e in s.manifest["matrices"] if e["source_name"] == "DIST")
    assert note["attrs"]["description"] is None


def test_period_less_matrix_serves_every_period(omx, tmp_path):
    path, mats, zones = omx
    s = SkimStore(convert_omx(path, tmp_path / "store"))
    assert np.array_equal(s.matrix("DIST", "AM"), s.matrix("DIST", "PM"))
    got = s.lookup("DIST", [11, 40], [40, 11], ["AM", "PM"])
    assert np.allclose(got, [mats["DIST"][0, 5], mats["DIST"][5, 0]], rtol=1e-6)


def test_lookup_matches_in_memory_skims_by_zone_id(omx, tmp_path):
    path, mats, zones = omx
    s = SkimStore(convert_omx(path, tmp_path / "store"))
    mem = Skims(zones, {(k.split("__")[0], k.split("__")[1]): v for k, v in mats.items() if "__" in k})
    rng = np.random.default_rng(1)
    o, d = rng.choice(zones, 200), rng.choice(zones, 200)
    per = rng.choice(["AM", "PM"], 200).astype(object)
    assert np.allclose(s.lookup("CAR_TIME", o, d, per), mem.lookup("CAR_TIME", o, d, per), rtol=1e-6)


def test_nothing_is_read_until_asked(omx, tmp_path):
    path, *_ = omx
    s = SkimStore(convert_omx(path, tmp_path / "store", codes="off"))
    assert s._open == {}
    s.lookup("CAR_TIME", [11], [12], "AM")
    assert list(s._open) == [("CAR_TIME", "AM")]
    m = s.matrix("CAR_TIME", "AM")
    assert isinstance(m, np.ndarray) and not m.flags.writeable and m.base is not None  # a view of the map


def test_unknown_zone_error_names_the_zone_and_position(omx, tmp_path):
    path, *_ = omx
    s = SkimStore(convert_omx(path, tmp_path / "store"))
    with pytest.raises(DataError, match=r"\[99\].*positions \[2\]"):
        s.lookup("CAR_TIME", [11, 12, 99], [11, 12, 15], "AM")


def test_missing_period_error_lists_what_exists(omx, tmp_path):
    path, *_ = omx
    s = SkimStore(convert_omx(path, tmp_path / "store"))
    with pytest.raises(DataError, match=r"no period 'PM' \(has \['AM'\]\)"):
        s.matrix("PT_FARE", "PM")


def test_several_mappings_must_be_named(tmp_path):
    zones = np.arange(4)
    p = _write_omx(tmp_path / "a.omx", {"X__AM": np.ones((4, 4))}, zones)
    with h5py.File(p, "a") as f:
        f["lookup"].create_dataset("district", data=zones // 2)
    with pytest.raises(DataError, match="mapping="):
        convert_omx(p, tmp_path / "s")
    s = SkimStore(convert_omx(p, tmp_path / "s2", mapping="zone_number"))
    assert np.array_equal(s.zone_ids, zones)


def test_no_mapping_numbers_zones_from_one(tmp_path):
    p = _write_omx(tmp_path / "a.omx", {"X__AM": np.ones((3, 3))}, np.arange(3), mapping=None)
    s = SkimStore(convert_omx(p, tmp_path / "s"))
    assert s.zone_ids.tolist() == [1, 2, 3] and "numbered" in s.manifest["source"]["zones_from"]


def test_several_omx_files_merge_and_duplicates_are_refused(omx, tmp_path):
    path, mats, zones = omx
    other = _write_omx(tmp_path / "pt.omx", {"PT_IVT__AM": np.ones((6, 6))}, zones)
    s = SkimStore(convert_omx([path, other], tmp_path / "s"))
    assert "PT_IVT" in s.names() and "CAR_TIME" in s.names()
    with pytest.raises(DataError, match="in both"):
        convert_omx([path, path], tmp_path / "s3")


def test_export_back_to_omx_round_trips(omx, tmp_path):
    path, mats, zones = omx
    s = SkimStore(convert_omx(path, tmp_path / "store"))
    out = export_omx(s, tmp_path / "back.omx")
    with h5py.File(out, "r") as f:
        assert set(f["data"]) == set(mats)
        assert np.array_equal(f["lookup/zone_number"][:], zones)
        assert f["data/CAR_TIME__AM"].compression == "gzip" and f["data/CAR_TIME__AM"].chunks
        assert np.allclose(f["data/CAR_TIME__AM"][:], mats["CAR_TIME__AM"], rtol=1e-6)


def test_write_omx_gives_back_every_cell(tmp_path):
    """The chunks are compressed outside HDF5, so what it reads must be the matrices, bit for bit."""
    rng = np.random.default_rng(0)
    Z = 150  # two chunks of 64 rows and a part of one
    trips = np.zeros((Z, Z))
    trips[3, 5] = trips[140, 149] = 2.0  # nothing in the second chunk
    mats = {
        "trips": trips,
        "odd": np.where(rng.random((Z, Z)) < 0.5, -0.0, np.nan),
        "counts": rng.integers(-300, 300, (Z, Z)).astype(np.int16),
        "columns": np.asfortranarray(rng.random((Z, Z), dtype=np.float32)),
    }
    out = write_omx(tmp_path / "trips.omx", np.arange(1, Z + 1), mats.items(), mapping="TAZ")
    with h5py.File(out, "r") as f:
        assert list(f["lookup/TAZ"]) == list(range(1, Z + 1)) and list(f.attrs["SHAPE"]) == [Z, Z]
        for name, m in mats.items():
            ds = f["data"][name]
            assert ds[()].dtype == m.dtype and ds[()].tobytes() == m.tobytes(), name
            assert (ds.chunks, ds.compression, ds.compression_opts, ds.shuffle) == ((64, Z), "gzip", 1, True)
    with pytest.raises(DataError, match=r"half has shape \(75, 150\), expected \(150, 150\)"):
        write_omx(tmp_path / "half.omx", np.arange(1, Z + 1), [("half", trips[::2])])


def test_half_written_store_is_not_a_store(tmp_path):
    w = SkimStoreWriter(tmp_path / "s", [1, 2])
    w.add("X", "AM", np.ones((2, 2)))
    with pytest.raises(DataError, match="not a skim store"):
        SkimStore(tmp_path / "s")
    w.close()
    assert SkimStore(tmp_path / "s").names() == {"X"}
    with pytest.raises(FileExistsError):
        SkimStoreWriter(tmp_path / "s", [1, 2])


@pytest.mark.parametrize("zones", [2, 129])  # matrices that stay in memory, and big ones, which have files
def test_a_writer_that_is_closed_takes_no_more_and_leaves_the_store_as_it_is(tmp_path, zones):
    def writer(folder):
        return SkimStoreWriter(tmp_path / folder, np.arange(zones), overwrite=True)

    m = np.ones((zones, zones))
    with writer("whole") as w:
        w.add("X", "AM", m)
    with pytest.raises(DataError, match="is closed"):
        w.add("LATE", "AM", m)  # a line that is not in the block, say
    with pytest.raises(DataError, match="is closed"):
        w.close()
    assert SkimStore(tmp_path / "whole").names() == {"X"}

    with pytest.raises(ZeroDivisionError), writer("failed") as w:
        w.add("X", "AM", m)
        raise ZeroDivisionError
    with pytest.raises(DataError, match="is closed"):
        w.close()  # which would make a store that lacks what was to come
    with pytest.raises(DataError, match="not a skim store"):
        SkimStore(tmp_path / "failed")

    older = writer("two")
    older.add("OLD", "AM", m)
    with writer("two") as w:
        w.add("NEW", "AM", m)
    with pytest.raises(DataError, match="one writer at a time"):
        older.close()
    assert SkimStore(tmp_path / "two").names() == {"NEW"}


@pytest.mark.parametrize("zones", [2, 129])  # matrices that stay in memory, and big ones, which have files
def test_names_that_differ_only_in_case_need_a_disk_that_tells_them_apart(tmp_path, zones):
    (tmp_path / "probe").touch()
    w = SkimStoreWriter(tmp_path / "s", np.arange(zones))
    for number, name in enumerate(("TIME", "time")):
        w.add(name, "AM", np.full((zones, zones), number))
    if (tmp_path / "PROBE").exists():  # as on Windows and most Macs
        with pytest.raises(DataError, match="TIME/AM and time/AM have names that differ only in case"):
            w.close()
        with pytest.raises(DataError, match="not a skim store"):
            SkimStore(tmp_path / "s")
    else:
        store = SkimStore(w.close())
        assert [store.matrix(name, "AM")[0, 1] for name in ("TIME", "time")] == [0, 1]


def test_writer_refuses_bad_shapes_names_and_duplicate_zones(tmp_path):
    w = SkimStoreWriter(tmp_path / "s", [1, 2])
    with pytest.raises(DataError, match="shape"):
        w.add("X", "AM", np.ones((3, 3)))
    with pytest.raises(DataError, match="can't be used"):
        w.add("A/B", "AM", np.ones((2, 2)))
    with pytest.raises(DataError, match="not unique"):
        SkimStoreWriter(tmp_path / "t", [1, 1])


def test_sync_to_local_copy_and_reuse(omx, tmp_path):
    path, *_ = omx
    src = convert_omx(path, tmp_path / "network_drive" / "store")
    s = SkimStore.open(src, local_copy=tmp_path / "local")
    assert s.folder == tmp_path / "local" and store_digest(src) == store_digest(s.folder)
    first = (tmp_path / "local" / "skims.bin").stat().st_mtime_ns
    sync_store(src, tmp_path / "local")  # identical: nothing copied
    assert (tmp_path / "local" / "skims.bin").stat().st_mtime_ns == first


def test_a_store_made_again_with_other_values_is_copied_again(omx, tmp_path):
    path, mats, zones = omx
    share, local = tmp_path / "share", tmp_path / "local"
    convert_omx(path, share, codes="off")
    before = SkimStore.open(share, local_copy=local)
    was = np.array(before.matrix("DIST", "AM"))
    size = (local / "skims.bin").stat().st_size
    _write_omx(path, {k: m * 2 for k, m in mats.items()}, zones)
    convert_omx(path, share, codes="off", overwrite=True)
    assert (share / "skims.bin").stat().st_size == size  # so the size says nothing
    after = SkimStore.open(share, local_copy=local)
    assert np.allclose(after.matrix("DIST", "AM"), 2 * was)


def _touch(path, seconds):
    os.utime(path, (path.stat().st_atime, path.stat().st_mtime + seconds))


def test_a_store_is_made_again_only_when_its_files_changed(omx, tmp_path):
    path, mats, zones = omx
    store = tmp_path / "store"
    make_store(store, [path])
    first = store_digest(store)
    make_store(store, [path], again=True)
    assert store_digest(store) == first  # the same file
    _write_omx(path, {k: m * 2 for k, m in mats.items()}, zones)
    _touch(path, 5)
    make_store(store, [path])
    assert store_digest(store) == first and omx_changed(store, [path])  # noticed, and left unless asked
    make_store(store, [path], again=True)
    assert np.allclose(SkimStore(store).matrix("DIST", "AM"), 2 * mats["DIST"])
    assert not omx_changed(store, [path])
    path.unlink()  # put away to save disk: the store is used as it is
    assert not omx_changed(store, [path])
    with SkimStoreWriter(tmp_path / "own", zones) as w:
        w.add("DIST", None, mats["DIST"])
    assert not omx_changed(tmp_path / "own", [_write_omx(path, mats, zones)])  # not made from OMX files


def test_one_of_several_that_want_a_store_makes_it_and_the_others_wait(omx, tmp_path, monkeypatch):
    path, mats, _ = omx
    made, convert = [], omx_files.convert_omx

    def slowly(*args, **kwargs):
        made.append(1)
        time.sleep(0.1)  # the others ask meanwhile
        return convert(*args, **kwargs)

    monkeypatch.setattr(omx_files, "convert_omx", slowly)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: make_store(tmp_path / "store", [path]), range(4)))
    assert len(made) == 1
    assert np.allclose(SkimStore(tmp_path / "store").matrix("DIST", "AM"), mats["DIST"])


def test_prefetch_reads_the_skims_asked_for(omx, tmp_path):
    path, *_ = omx
    s = SkimStore(convert_omx(path, tmp_path / "store", codes="off"))
    assert s.keys_for({"CAR_TIME", "DIST"}, {"AM"}) == [("CAR_TIME", "AM"), ("DIST", "ALL")]
    assert s.prefetch(names={"CAR_TIME"}) >= 0
    with pytest.raises(DataError, match="not in store"):
        s.prefetch(names={"NOPE"})


def test_store_and_in_memory_skims_give_the_same_engine_results(tmp_path):
    ctx = build_context(n_tours=300)
    ctx.skims = Skims(ctx.skims.zone_ids, {k: m.astype(np.float32) for k, m in ctx.skims._m.items()})
    with SkimStoreWriter(tmp_path / "store", ctx.skims.zone_ids) as w:
        for (n, p), m in ctx.skims._m.items():
            w.add(n, p, m)
    store = SkimStore.open(tmp_path / "store")
    ctx2 = DataContext(ctx.tables, ctx.ids, ctx.relations, store, ctx.zones)
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    a, b = mode.bind(ctx).probabilities(), mode.bind(ctx2).probabilities()
    assert np.abs(a - b).max() < 1e-12
    dest = compile_model(load_spec(SPECS / "work_destination.yaml"), submodels={"tour_mode": mode})
    assert np.abs(dest.bind(ctx).probabilities() - dest.bind(ctx2).probabilities()).max() < 1e-12


def test_float32_store_changes_probabilities_negligibly(tmp_path):
    ctx = build_context(n_tours=300)
    with SkimStoreWriter(tmp_path / "store", ctx.skims.zone_ids) as w:
        for (n, p), m in ctx.skims._m.items():
            w.add(n, p, m)
    ctx2 = DataContext(ctx.tables, ctx.ids, ctx.relations, SkimStore(tmp_path / "store"), ctx.zones)
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    assert np.abs(mode.bind(ctx).probabilities() - mode.bind(ctx2).probabilities()).max() < 1e-6


@pytest.mark.slow
def test_parallel_gather_matches_numpy():
    from choicegraph.data import PARALLEL_GATHER_MIN, gather_od

    rng = np.random.default_rng(3)
    m = rng.random((50, 50)).astype(np.float32)
    n = PARALLEL_GATHER_MIN + 7
    o, d = rng.integers(0, 50, n), rng.integers(0, 50, n)
    rows = np.flatnonzero(rng.random(n) < 0.6)
    out = np.full(n, -1.0)
    gather_od(m, o, d, rows, out)
    expect = np.full(n, -1.0)
    expect[rows] = m[o[rows], d[rows]]
    assert np.array_equal(out, expect)


def _store_ctx(tmp_path, **kw):
    ctx = build_context(n_tours=200)
    with SkimStoreWriter(tmp_path / "store", ctx.skims.zone_ids) as w:
        for (n, p), m in ctx.skims._m.items():
            w.add(n, p, m)
    store = SkimStore(tmp_path / "store", **kw)
    return ctx, store, DataContext(ctx.tables, ctx.ids, ctx.relations, store, ctx.zones)


def test_binding_reads_only_the_declared_skims_up_front(tmp_path):
    ctx, store, ctx2 = _store_ctx(tmp_path)
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    declared = {r.name for r in mode.spec.requires() if r.ns in ("od", "do", "od_back", "do_out", "dp")}
    am = ctx2.table("tours").filter(pl.col("period") == "AM")
    mode.bind(ctx2, am)
    assert store._warm == {(n, "AM") for n in declared}  # only declared names, only periods used
    assert declared < store.names()
    assert store.warm(declared, {"AM"}) == 0.0  # already read: nothing to do
    b = mode.bind(ctx2).probabilities()  # IP now read too; results unchanged
    assert {p for _, p in store._warm} == {"AM", "IP"}
    assert np.abs(mode.bind(ctx).probabilities() - b).max() < 1e-6


def test_prefetch_can_be_switched_off(tmp_path):
    _, store, ctx2 = _store_ctx(tmp_path, prefetch="off")
    compile_model(load_spec(SPECS / "tour_mode.yaml")).bind(ctx2)
    assert not store._warm
    with pytest.raises(DataError, match="prefetch must be"):
        SkimStore(tmp_path / "store", prefetch="always")


# ---------------------------------------------------------------- transposed matrices
def test_a_store_keeps_one_transposed_file_for_every_process_to_share(omx, tmp_path):
    path, mats, _ = omx
    folder = convert_omx(path, tmp_path / "store", codes="off")
    s = SkimStore(folder)
    t = s.transposed("CAR_TIME", "AM")
    assert np.array_equal(t, s.matrix("CAR_TIME", "AM").T)
    assert t.flags.c_contiguous and not t.flags.writeable and isinstance(t, np.memmap)  # mapped from its file
    kept = folder / "transposed" / store_digest(folder) / "CAR_TIME__AM.npy"
    stamp = kept.stat().st_mtime_ns
    again = SkimStore(folder).transposed("CAR_TIME", "AM")  # another process: the file, not a new one
    assert np.array_equal(again, t) and kept.stat().st_mtime_ns == stamp
    assert s.transposed("CAR_TIME", "AM") is t  # and one object holds it once
    assert np.array_equal(s.transposed("DIST", "AM"), s.matrix("DIST", "AM").T)  # a matrix with no period


def test_a_transposed_file_older_than_its_matrix_is_made_again(omx, tmp_path):
    import os

    path, _, _ = omx
    folder = convert_omx(path, tmp_path / "store", codes="off")
    SkimStore(folder).transposed("CAR_TIME", "AM")
    kept = folder / "transposed" / store_digest(folder) / "CAR_TIME__AM.npy"
    os.utime(kept, ns=(1, 1))
    s = SkimStore(folder)
    got = s.transposed("CAR_TIME", "AM")
    assert np.array_equal(got, s.matrix("CAR_TIME", "AM").T) and kept.stat().st_mtime_ns > 1


def test_a_store_copied_over_another_with_its_file_times_has_its_own_transposed_matrices(tmp_path):
    """rsync -a, cp -a and unzip keep the times: the new store's data can be older than the old one's transposed file."""
    for name, value in (("mine", 1.0), ("rebuilt", 2.0)):
        with SkimStoreWriter(tmp_path / name, np.arange(1, 7)) as w:
            w.add("CAR_TIME", "AM", np.full((6, 6), value))
    assert SkimStore(tmp_path / "mine").transposed("CAR_TIME", "AM")[0, 0] == 1.0
    for file in (tmp_path / "rebuilt").iterdir():
        shutil.copy2(file, tmp_path / "mine")
    assert SkimStore(tmp_path / "mine").transposed("CAR_TIME", "AM")[0, 0] == 2.0
    assert len(list((tmp_path / "mine" / "transposed").iterdir())) == 1  # the old store's are gone


def test_a_store_that_cannot_be_written_gives_a_copy_of_its_own(omx, tmp_path, monkeypatch):
    from choicegraph import skimstore

    def refuse(*_):
        raise PermissionError("read-only")

    monkeypatch.setattr(skimstore, "_write_transposed", refuse)
    s = SkimStore(convert_omx(omx[0], tmp_path / "store", codes="off"))
    t = s.transposed("CAR_TIME", "AM")
    assert np.array_equal(t, s.matrix("CAR_TIME", "AM").T) and not t.flags.writeable
    assert not list((tmp_path / "store").glob("transposed/*/*"))
    with pytest.raises(DataError, match="no period"):
        s.transposed("CAR_TIME", "XX")


def test_in_memory_skims_transpose_once():
    skims = Skims(np.array([1, 2, 3]), {("A", "AM"): np.arange(9.0).reshape(3, 3)})
    t = skims.transposed("A", "AM")
    assert (
        np.array_equal(t, np.arange(9.0).reshape(3, 3).T) and t.flags.c_contiguous and skims.transposed("A", "AM") is t
    )


def _store_files(folder):
    """Every file of a store by name, with its bytes, and its manifest without the time it was made."""
    import json

    files = {p.name: p.read_bytes() for p in folder.iterdir() if p.name != "manifest.json"}
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest.pop("created")
    return files, manifest


@pytest.mark.slow
@pytest.mark.parametrize("zones", [6, 150])  # small matrices stay in memory, and each big one gets a file
def test_converting_in_several_processes_makes_the_same_store_as_one(tmp_path, zones):
    """`workers=2` in a script with no `__main__` guard (`multiprocessing`'s spawn would run it again):
    the same files and manifest as `workers=1`, with matrices of two OMX files in the manifest's order."""
    import subprocess
    import sys

    rng = np.random.default_rng(1)
    times = {f"CAR_TIME__{p}": rng.uniform(1, 60, (zones, zones)) for p in ("AM", "PM", "EV")}
    fares = {f"{name}__AM": np.round(rng.uniform(0, 8, (zones, zones)), 2) for name in ("PT_FARE", "FARE")}
    mats, ids = {**times, **fares, "DIST": rng.uniform(0.5, 30, (zones, zones))}, np.arange(zones) * 3 + 11
    first = ("CAR_TIME__AM", "CAR_TIME__PM", "DIST", "PT_FARE__AM")
    path = _write_omx(tmp_path / "skims.omx", {k: mats[k] for k in first}, ids)
    other = _write_omx(tmp_path / "more.omx", {k: mats[k] for k in mats if k not in first}, ids)
    convert_omx([path, other], tmp_path / "one", workers=1)
    script = tmp_path / "convert.py"
    script.write_text(
        "from choicegraph import convert_omx\n"
        f"convert_omx([{str(path)!r}, {str(other)!r}], {str(tmp_path / 'two')!r}, workers=2)\n"
    )
    done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert _store_files(tmp_path / "two") == _store_files(tmp_path / "one")
    names = [e["source_name"] for e in SkimStore(tmp_path / "two").manifest["matrices"]]
    assert names == ["CAR_TIME__AM", "CAR_TIME__PM", "DIST", "PT_FARE__AM", "CAR_TIME__EV", "FARE__AM"]


# ---------------------------------------------------------------- the packed file
def _packed(tmp_path, n=30, zones=5, name="store"):
    """A store of n small matrices: every third coded (few values), the rest float32."""
    rng = np.random.default_rng(7)
    mats = {}
    with SkimStoreWriter(tmp_path / name, np.arange(1, zones + 1)) as w:
        for k in range(n):
            m = rng.integers(0, 3, (zones, zones)).astype(np.float32) if k % 3 == 0 else rng.random((zones, zones))
            mats[f"S{k}", "AM"] = m.astype(np.float32)
            w.add(f"S{k}", "AM", m)
            if k % 3 == 0:
                w.encode(f"S{k}")
    return SkimStore(tmp_path / name), mats


def test_a_store_of_many_matrices_is_one_data_file_and_holds_one_handle(tmp_path):
    import os
    import sys

    if not sys.platform.startswith("linux"):
        pytest.skip("counts /proc/self/fd")
    folder = _packed(tmp_path)[0].folder
    assert sorted(f.name for f in folder.iterdir()) == ["manifest.json", "skims.bin", "zones.npy"]
    before = len(os.listdir("/proc/self/fd"))
    store = SkimStore(folder)
    for n in store.names():
        np.asarray(store.matrix(n, "AM")).sum()
        store.matrix(n, "AM")
    assert len(os.listdir("/proc/self/fd")) - before <= 2  # not one per matrix (and two for a coded one)


def test_every_matrix_starts_on_a_boundary_and_regions_do_not_overlap(tmp_path):
    store, mats = _packed(tmp_path)
    data = store.manifest["data"]
    assert data["align"] == 16384 and data["bytes"] == (store.folder / "skims.bin").stat().st_size
    spans = []
    for e in store.manifest["matrices"]:
        assert e["offset"] % 16384 == 0
        spans.append((e["offset"], e["offset"] + 25 * np.dtype(e["dtype"]).itemsize))
        if "codes" in e:
            assert e["values_offset"] % 64 == 0 and e["dtype"] == e["codes"]
            spans.append((e["values_offset"], e["values_offset"] + 4 * e["distinct"]))
    spans.sort()
    assert all(a_end <= b_start for (_, a_end), (b_start, _) in zip(spans, spans[1:])) and spans[-1][1] <= data["bytes"]
    for (n, p), want in mats.items():  # every cell, bit for bit, coded or not
        assert np.array_equal(np.asarray(store.matrix(n, p)).view(np.uint32), want.view(np.uint32))
    assert len(store.manifest["matrices"]) == len(mats)


def test_a_view_of_the_pack_has_the_type_a_memory_mapped_file_had(tmp_path):
    import numba

    store, _ = _packed(tmp_path, n=2)
    for kind, file in ((np.float32, "f"), (np.uint8, "u"), (np.float32, "v")):
        np.save(tmp_path / f"{file}.npy", np.zeros((5, 5) if file != "v" else (3,), kind))
    mapped = {k: np.load(tmp_path / f"{k}.npy", mmap_mode="r") for k in "fuv"}
    coded = store.matrix("S0", "AM")
    # so that the kernels compiled for the loose files still fit
    assert numba.typeof(store.matrix("S1", "AM")) == numba.typeof(mapped["f"])
    assert numba.typeof(coded.codes) == numba.typeof(mapped["u"])
    assert numba.typeof(coded.values) == numba.typeof(mapped["v"])


def test_a_half_written_store_and_an_older_format_are_refused(tmp_path):
    import json

    w = SkimStoreWriter(tmp_path / "half", [1, 2])
    w.add("A", "AM", np.ones((2, 2)))  # never closed: no manifest
    with pytest.raises(DataError, match="not a skim store"):
        SkimStore(tmp_path / "half")
    store, _ = _packed(tmp_path, n=2)
    mf = store.folder / "manifest.json"
    whole = json.loads(mf.read_text())
    mf.write_text(json.dumps({k: v for k, v in whole.items() if k != "data"}))  # the layout before skims.bin
    with pytest.raises(DataError, match="convert_omx"):
        SkimStore(store.folder)
    mf.write_text(json.dumps(whole))
    store.release()  # Windows writes no file that is mapped
    (store.folder / "skims.bin").write_bytes(b"short")
    with pytest.raises(DataError, match="bytes"):
        SkimStore(store.folder)


def test_a_version_over_a_packed_store_reads_its_own_matrices_and_the_stores_others(tmp_path):
    from choicegraph.skimstore import SkimStack

    base, mats = _packed(tmp_path, n=4)
    with SkimStoreWriter(tmp_path / "version", base.zone_ids) as w:
        w.add("S1", "AM", np.full((5, 5), 9.0))
    stack = SkimStack(base, SkimStore(tmp_path / "version"))
    assert (stack.matrix("S1", "AM") == 9).all()  # the version's
    assert np.array_equal(np.asarray(stack.matrix("S0", "AM")), mats["S0", "AM"])  # the store's, coded
    assert stack.warm({"S0", "S1"}, ["AM"]) >= 0


@pytest.mark.parametrize("in_use", [False, True])
def test_release_unmaps_so_that_a_deleted_version_frees_its_space(tmp_path, in_use):
    store, mats = _packed(tmp_path, n=2)
    held = store.matrix("S1", "AM") if in_use else store.matrix("S1", "AM").copy()
    store.release()
    assert store._map is None and store._open == {}
    assert np.array_equal(held, mats["S1", "AM"])  # an array in use stays good
    assert np.array_equal(store.matrix("S1", "AM"), held)  # mapped again, as the file is still there
    del held
    store.release()
    shutil.rmtree(store.folder)
    for read in (store.matrix, store.transposed, lambda name, period: store.warm({name}, [period])):
        with pytest.raises(DataError, match="this skim version was deleted .*keep_versions"):
            read("S1", "AM")  # for a snapshot from before the version that replaced it
