"""scripts/data_pack.sh use: copies a pack to local disk, and refuses a pack whose skim store format is not the code's."""

import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "data_pack.sh"
FORMAT = re.search(r'^FORMAT = "(.*)"$', (ROOT / "choicegraph" / "skimstore.py").read_text(), re.M).group(1)  # type: ignore[union-attr]


def make_pack(path: Path, store_format: str) -> None:
    for part in ("skims", "region-5k", "network", "env"):
        (path / part).mkdir(parents=True)
        (path / part / "file.txt").write_text(part)
    (path / "PACK.json").write_text(json.dumps({"id": "abc-2026", "commit": "abc", "store_format": store_format}))


def use(pack: Path, dest: Path, *parts: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "CHOICEGRAPH_DATA_PACK": str(pack)}
    return subprocess.run([str(SCRIPT), "use", str(dest), *parts], capture_output=True, text=True, env=env)


def test_use_copies_the_parts_once(tmp_path):
    make_pack(tmp_path / "pack", FORMAT)
    done = use(tmp_path / "pack", tmp_path / "data", "skims", "env")
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "data" / "skims" / "file.txt").read_text() == "skims"
    assert not (tmp_path / "data" / "region-5k").exists()
    assert "already in" in use(tmp_path / "pack", tmp_path / "data", "skims").stdout


def test_use_stops_on_another_store_format(tmp_path):
    make_pack(tmp_path / "pack", "choicegraph-skims/0")
    done = use(tmp_path / "pack", tmp_path / "data")
    assert done.returncode == 1
    assert "build" in done.stderr and "abc" in done.stderr and "choicegraph-skims/0" in done.stderr
    assert not (tmp_path / "data" / "skims").exists()


def test_use_needs_a_pack(tmp_path):
    done = use(tmp_path / "none", tmp_path / "data")
    assert done.returncode == 1 and "no pack" in done.stderr


def test_read_table_takes_parquet_before_csv(tmp_path):
    import polars as pl

    from choicegraph.extensions.activitysim.inputs import read_table

    pl.DataFrame({"a": [1, 2]}).write_csv(tmp_path / "t.csv")
    assert read_table(tmp_path, "t")["a"].to_list() == [1, 2]
    pl.DataFrame({"a": [3]}).write_parquet(tmp_path / "t.parquet")
    assert read_table(tmp_path, "t")["a"].to_list() == [3]
