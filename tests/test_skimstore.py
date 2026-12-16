"""Skim store: conversion from OMX, lazy float32 access, engine wiring."""

import numpy as np
import polars as pl
import pytest

from toy_data import SPECS, build_context

from choicegraph import (
    DataContext,
    DataError,
    SkimStore,
    SkimStoreWriter,
    Skims,
    compile_model,
    convert_omx,
    export_omx,
    load_spec,
)
from choicegraph.skimstore import store_digest, sync_store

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
    assert isinstance(m, np.memmap) and not m.flags.writeable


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


def test_half_written_store_is_not_a_store(tmp_path):
    w = SkimStoreWriter(tmp_path / "s", [1, 2])
    w.add("X", "AM", np.ones((2, 2)))
    with pytest.raises(DataError, match="not a skim store"):
        SkimStore(tmp_path / "s")
    w.close()
    assert SkimStore(tmp_path / "s").names() == {"X"}
    with pytest.raises(FileExistsError):
        SkimStoreWriter(tmp_path / "s", [1, 2])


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
    first = (tmp_path / "local" / "CAR_TIME__AM.npy").stat().st_mtime_ns
    sync_store(src, tmp_path / "local")  # identical: nothing copied
    assert (tmp_path / "local" / "CAR_TIME__AM.npy").stat().st_mtime_ns == first


def test_memory_plan_and_prefetch(omx, tmp_path):
    path, *_ = omx
    s = SkimStore(convert_omx(path, tmp_path / "store", codes="off"))
    plan = s.memory_plan(names={"CAR_TIME", "DIST"}, periods={"AM"})
    assert plan["matrices"] == 2 and plan["bytes"] == 2 * 36 * 4
    assert s.prefetch(names={"CAR_TIME"}) >= 0
    with pytest.raises(DataError, match="not in store"):
        s.memory_plan(names={"NOPE"})


def test_store_and_in_memory_skims_give_the_same_engine_results(tmp_path):
    ctx = build_context(n_tours=300)
    zones = ctx.skims.zone_ids
    with SkimStoreWriter(tmp_path / "store", zones, dtype="float64") as w:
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
    with SkimStoreWriter(tmp_path / "store", ctx.skims.zone_ids) as w:  # float32 default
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
    (kept,) = [f for f in folder.glob("*__T.npy") if f.name.startswith("CAR_TIME__AM")]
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
    (kept,) = [f for f in folder.glob("*__T.npy") if f.name.startswith("CAR_TIME__AM")]
    source = folder / kept.name.replace("__T", "")
    os.utime(kept, ns=(1, 1))
    got = SkimStore(folder).transposed("CAR_TIME", "AM")
    assert np.array_equal(got, np.load(source).T) and kept.stat().st_mtime_ns > source.stat().st_mtime_ns - 10**9


def test_a_store_that_cannot_be_written_gives_a_copy_of_its_own(omx, tmp_path, monkeypatch):
    from choicegraph import skimstore

    def refuse(*_):
        raise PermissionError("read-only")

    monkeypatch.setattr(skimstore, "_write_transposed", refuse)
    s = SkimStore(convert_omx(omx[0], tmp_path / "store", codes="off"))
    t = s.transposed("CAR_TIME", "AM")
    assert np.array_equal(t, s.matrix("CAR_TIME", "AM").T) and not t.flags.writeable
    assert not list((tmp_path / "store").glob("*__T.npy"))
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


def test_converting_in_several_processes_makes_the_same_store_as_one(omx, tmp_path):
    """`workers=2` in a script with no `__main__` guard (`multiprocessing`'s spawn would run it again):
    the same files and manifest as `workers=1`, with matrices of two OMX files in the manifest's order."""
    import subprocess
    import sys

    path, mats, zones = omx
    rng = np.random.default_rng(1)
    other = _write_omx(
        tmp_path / "more.omx",
        {"CAR_TIME__EV": rng.uniform(1, 60, (6, 6)), "FARE__AM": np.round(rng.uniform(0, 8, (6, 6)), 2)},
        zones,
    )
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
