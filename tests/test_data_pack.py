"""scripts/data_pack.sh use: copies a pack to local disk, and refuses a pack whose skim store has the older one-file-per-matrix layout."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="data_pack.sh is a script for bash on Linux or macOS")

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "data_pack.sh"


def make_pack(path: Path, packed: bool = True) -> None:
    for part in ("skims", "region-5k", "network", "env"):
        (path / part).mkdir(parents=True)
        (path / part / "file.txt").write_text(part)
    (path / "skims" / "manifest.json").write_text("{}")
    if packed:
        (path / "skims" / "skims.bin.part000").write_bytes(b"x" * 60_000)  # kept in pieces
        (path / "skims" / "skims.bin.part001").write_bytes(b"y" * 40_000)
    (path / "PACK.json").write_text(json.dumps({"id": "abc-2026", "commit": "abc"}))


def use(pack: Path, dest: Path, *parts: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "CHOICEGRAPH_DATA_PACK": str(pack)}
    return subprocess.run([str(SCRIPT), "use", str(dest), *parts], capture_output=True, text=True, env=env)


def test_use_copies_the_parts_once(tmp_path):
    make_pack(tmp_path / "pack")
    done = use(tmp_path / "pack", tmp_path / "data", "skims", "env")
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "data" / "skims" / "file.txt").read_text() == "skims"
    assert (
        tmp_path / "data" / "skims" / "skims.bin"
    ).read_bytes() == b"x" * 60_000 + b"y" * 40_000  # put together again, whole
    assert not (tmp_path / "data" / "region-5k").exists()
    assert "already in" in use(tmp_path / "pack", tmp_path / "data", "skims").stdout


def test_use_stops_on_a_store_with_one_file_per_matrix(tmp_path):
    make_pack(tmp_path / "pack", packed=False)
    done = use(tmp_path / "pack", tmp_path / "data")
    assert done.returncode == 1
    assert "build" in done.stderr and "abc" in done.stderr and "skims.bin" in done.stderr
    assert not (tmp_path / "data" / "skims").exists()


def test_use_needs_a_pack(tmp_path):
    done = use(tmp_path / "none", tmp_path / "data")
    assert done.returncode == 1 and "no pack" in done.stderr


def test_an_input_without_an_extension_takes_parquet_before_csv(tmp_path):
    import polars as pl

    from choicegraph.core.world.inputs import input_file, read_input

    def read_table(folder, name):
        return read_input(input_file(folder / name))

    pl.DataFrame({"a": [1, 2]}).write_csv(tmp_path / "t.csv")
    assert read_table(tmp_path, "t")["a"].to_list() == [1, 2]
    pl.DataFrame({"a": [3]}).write_parquet(tmp_path / "t.parquet")
    assert read_table(tmp_path, "t")["a"].to_list() == [3]
