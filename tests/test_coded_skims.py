"""Compact skims: a matrix with few distinct values is stored as integer codes and a table
of its exact float32 values, and every read gives the same bits as the plain store."""

import json

import numpy as np
import polars as pl
import pytest

from choicegraph import DataError, SkimStore, convert_omx, export_omx, skimstore
from choicegraph.data import CodedMatrix, DataContext
from choicegraph.engine import compile_model
from choicegraph.skimstore import MAX_CODES, SkimStoreWriter, store_digest, sync_store
from choicegraph.spec_files import load_spec
from kerneldata import bind_both, named_context
from toy_data import SPECS


@pytest.fixture(scope="module")
def ctx():
    return named_context()


h5py = pytest.importorskip("h5py")


def _bits(a) -> np.ndarray:
    return np.ascontiguousarray(np.asarray(a, dtype=np.float32)).view(np.uint32)


def _with_distinct(n: int, size: int = 300) -> np.ndarray:
    """A (size, size) matrix with n distinct values, each used."""
    cells = np.resize(np.arange(n, dtype=np.float32) * 0.5 + 1, size * size)
    return np.random.default_rng(n).permutation(cells).reshape(size, size)


def _special() -> np.ndarray:
    m = np.resize(np.array([1.0, np.nan, -0.0, 0.0, np.inf, -np.inf], dtype=np.float32), 36).reshape(6, 6)
    m[0, 0] = np.float32(np.nan)
    m[1, 1] = np.uint32(0x7FC00001).view(np.float32)  # a NaN with another payload: its own value
    return m


CASES = {
    "one": (np.full((6, 6), 7.25, dtype=np.float32), "uint8", 1),
    "special": (_special(), "uint8", None),
    "256": (_with_distinct(256), "uint8", 256),
    "257": (_with_distinct(257), "uint16", 257),
    "65536": (_with_distinct(MAX_CODES, 300), "uint16", MAX_CODES),
    "65537": (_with_distinct(MAX_CODES + 1, 300), None, None),
}


@pytest.mark.parametrize("case", CASES)
def test_encoding_keeps_every_cell_bit_for_bit_and_picks_the_narrowest_codes(tmp_path, case):
    m, width, distinct = CASES[case]
    w = SkimStoreWriter(tmp_path / "store", np.arange(1, m.shape[0] + 1))
    w.add("X", "AM", m)
    assert w.encode("X") == (width is not None)
    if width is not None:
        with pytest.raises(DataError, match="X__AM.npy is not a float32 matrix"):  # it is codes by now
            w.encode("X")
    w.close()
    store = SkimStore(tmp_path / "store")
    got = store.matrix("X", "AM")
    if width is None:
        assert isinstance(got, np.ndarray) and got.dtype == np.float32  # more than 65,536 values: stays float32
    else:
        assert isinstance(got, CodedMatrix) and got.codes.dtype == np.dtype(width) and got.dtype == np.float32
        entry = store.manifest["matrices"][0]
        assert entry["codes"] == width and entry["distinct"] == len(got.values) == (distinct or len(got.values))
        assert np.array_equal(_bits(got[:]), _bits(m))  # NaN payloads, -0.0 and infinities included
        assert np.array_equal(_bits(got[2:4, 1]), _bits(m[2:4, 1]))
        assert got.shape == m.shape and got.T.shape == m.shape[::-1]
    before = CodedMatrix.decoded
    assert np.array_equal(_bits(np.asarray(got)), _bits(m))
    assert CodedMatrix.decoded == before + (width is not None)


def test_the_periods_of_a_skim_share_one_width_of_codes_or_none_is_coded(tmp_path):
    """A kernel is compiled for the types of its arrays, so a pair of periods must not change them."""
    w = SkimStoreWriter(tmp_path / "store", np.arange(1, 301))
    for name, period, n in [
        ("A", "AM", 40),
        ("A", "PM", 300),
        ("B", "AM", 5),
        ("B", "PM", 6),
        ("C", "AM", 5),
        ("C", "PM", 70_000),
    ]:
        w.add(name, period, _with_distinct(n))
    assert [w.encode(name) for name in "ABC"] == [True, True, False]
    w.close()
    store = SkimStore(tmp_path / "store")
    assert store.coding == {"A": "uint16", "B": "uint8"}
    assert store.matrix("A", "AM").codes.dtype == np.uint16 and len(store.matrix("A", "AM").values) == 40
    assert isinstance(store.matrix("C", "AM"), np.ndarray) and store.matrix("C", "AM").dtype == np.float32


def _omx(tmp_path, mats):
    path = tmp_path / "skims.omx"
    with h5py.File(path, "w") as f:
        f.attrs["OMX_VERSION"] = np.bytes_("0.2")
        f.attrs["SHAPE"] = np.array([300, 300], np.int32)
        f.create_group("lookup").create_dataset("zone_number", data=np.arange(1, 301))
        g = f.create_group("data")
        for k, m in mats.items():
            g.create_dataset(k, data=m.astype(np.float64), compression="gzip")
    return path


def test_a_converted_store_reads_like_the_float_store_and_is_smaller(tmp_path):
    mats = {"A__AM": _with_distinct(40), "B__AM": _with_distinct(3000), "C__AM": _with_distinct(70_000)}
    omx = _omx(tmp_path, mats)
    plain_store = SkimStore(convert_omx(omx, tmp_path / "float", codes="off"))
    coded = SkimStore(convert_omx(omx, tmp_path / "coded"))
    kinds = {e["name"]: e.get("codes") for e in coded.manifest["matrices"]}
    assert kinds == {"A": "uint8", "B": "uint16", "C": None}
    assert store_digest(tmp_path / "float") != store_digest(tmp_path / "coded")
    rng = np.random.default_rng(1)
    o, d = rng.integers(1, 301, (2, 5000))
    for name in "ABC":
        want = plain_store.lookup(name, o, d, "AM")
        assert np.array_equal(_bits(coded.lookup(name, o, d, "AM")), _bits(want))
        assert np.array_equal(_bits(coded.matrix(name, "AM")[:]), _bits(plain_store.matrix(name, "AM")[:]))
        assert np.array_equal(
            coded.block(name, "AM", [1, 5], [2, 7, 9]), plain_store.block(name, "AM", [1, 5], [2, 7, 9])
        )
    assert coded.manifest["data"]["bytes"] < 0.7 * plain_store.manifest["data"]["bytes"]
    assert coded.prefetch() >= 0  # reads every file
    copy = sync_store(tmp_path / "coded", tmp_path / "copy")  # a copy keeps the tables of values
    assert np.array_equal(_bits(SkimStore(copy).matrix("A", "AM")[:]), _bits(mats["A__AM"]))
    with h5py.File(export_omx(coded, tmp_path / "back.omx")) as f:  # and exporting decodes
        assert np.array_equal(_bits(f["data"]["B__AM"][:]), _bits(mats["B__AM"]))


@pytest.mark.parametrize("codes", ["exact", "off"])
def test_a_small_matrix_gets_no_file_of_its_own_and_the_store_is_the_same(tmp_path, monkeypatch, codes):
    """The writer keeps small matrices, as those of most tests, in memory, and gives a region's a mapped file each."""
    mats = {"A__AM": _with_distinct(40), "B__AM": _with_distinct(3000), "C__AM": _with_distinct(70_000)}
    omx, files = _omx(tmp_path, mats), []
    memmap = np.lib.format.open_memmap
    monkeypatch.setattr(np.lib.format, "open_memmap", lambda name, **k: files.append(name) or memmap(name, **k))
    stores = [convert_omx(omx, tmp_path / "big", codes=codes)]
    assert len(files) >= len(mats)
    files.clear()
    monkeypatch.setattr(skimstore, "SMALL", 300 * 300 * 4)
    stores.append(convert_omx(omx, tmp_path / "small", codes=codes))
    assert not files
    big, small = ((folder / "skims.bin").read_bytes() for folder in stores)
    assert big == small
    big, small = (json.loads((folder / "manifest.json").read_text()) | {"created": ""} for folder in stores)
    assert big == small


@pytest.mark.parametrize("zones", [100, 300])  # a small matrix and a big one
def test_a_matrix_is_the_same_however_it_is_written(tmp_path, zones):
    m = np.asfortranarray(_with_distinct(300, zones).astype(np.float64))
    with SkimStoreWriter(tmp_path / "store", np.arange(1, zones + 1)) as w:
        w.add("ADDED", "AM", m)
        with w.filling("FILLED", "AM") as cells:
            cells[:] = m
        del cells
    store = SkimStore(tmp_path / "store")
    for name in ("ADDED", "FILLED"):
        assert np.array_equal(_bits(store.matrix(name, "AM")), _bits(m)), name


def test_a_coded_matrix_is_transposed_by_its_codes_and_shares_its_values(tmp_path):
    omx = _omx(tmp_path, {"A__AM": _with_distinct(40)})
    store = SkimStore(convert_omx(omx, tmp_path / "coded"))
    m, t = store.matrix("A", "AM"), store.transposed("A", "AM")
    assert isinstance(t, CodedMatrix) and t.codes.dtype == np.uint8 and t.values is m.values
    assert next((tmp_path / "coded" / "transposed").glob("*/A__AM.npy")).stat().st_size < 300 * 300 * 2
    assert np.array_equal(_bits(t[:]), _bits(m[:].T))


def test_a_skim_version_written_by_a_run_stays_float32(tmp_path):
    with SkimStoreWriter(tmp_path / "v", np.arange(1, 7)) as w:
        w.add("CAR_TIME", "AM", np.full((6, 6), 3.0))
    assert "codes" not in SkimStore(tmp_path / "v").manifest["matrices"][0]


def test_the_kernels_read_coded_skims_and_give_the_same_numbers(ctx, plain_logsums, tmp_path):
    """A mode choice's utilities and logsums, computed by the kernel, are the same bits whether the
    skims are float32 or (the ones with few values) uint8 or uint16 codes, and none is decoded whole."""
    zones = ctx.skims.zone_ids
    mats = {k: np.asarray(m, dtype=np.float32) for k, m in ctx.skims._m.items()}
    mats = {k: np.round(m) if k[0] == "dist" else m for k, m in mats.items()}  # dist has few values: codes
    folders = {}
    for label in ("float", "coded"):
        w = SkimStoreWriter(tmp_path / label, zones)
        for (name, period), m in mats.items():
            w.add(name, period, m)
        for name in {name for name, _ in mats} if label == "coded" else ():
            w.encode(name)
        folders[label] = w.close()
    assert "dist" in SkimStore(folders["coded"]).coding
    mode = compile_model(load_spec(SPECS / "tour_mode.yaml"))
    results = []
    for folder in folders.values():
        context = DataContext(ctx.tables, ctx.ids, ctx.relations, SkimStore(folder), ctx.zones)
        before = CodedMatrix.decoded
        _, kernel = bind_both(mode, context)
        results.append((*kernel._accumulate(), kernel.logsums()))
        assert CodedMatrix.decoded == before
    for a, b in zip(*results):
        assert np.array_equal(a, b, equal_nan=True)


def test_codes_come_from_a_lookup_that_agrees_with_a_binary_search():
    from choicegraph.skimstore import _codes_of

    bits = _bits(_with_distinct(300, 40))
    found = np.unique(bits)
    for kind in (np.uint8, np.uint16):
        if kind is np.uint8 and len(found) > 256:
            continue
        got = _codes_of(bits, found, kind)
        assert got.dtype == kind and got.shape == bits.shape
        assert np.array_equal(got, np.searchsorted(found, bits))
    with pytest.raises(pl.exceptions.PolarsError):  # a cell that is not among the values is an error, not a wrong code
        _codes_of(bits, found[:-1], np.uint16)
