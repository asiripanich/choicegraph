"""The wheel holds what git tracks under choicegraph/ and nothing a user keeps next to it."""

import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.slow
def test_wheel_ships_the_tracked_package_and_no_local_data(tmp_path):
    uv = shutil.which("uv")
    if uv is None or not (ROOT / ".git").exists():
        pytest.skip("needs uv and a git checkout")
    tracked = (
        subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT,
            capture_output=True,
            check=True,
        )
        .stdout.decode()
        .split("\0")
    )
    src = tmp_path / "src"
    for name in filter(None, tracked):
        if (ROOT / name).is_file():
            (src / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, src / name)
    # what starters leave next to a project: downloaded inputs and converted skims (see .gitignore)
    mtc = src / "choicegraph/extensions/activitysim/projects/mtc"
    for local in ("prototype_mtc/households.csv", "skims/skims.zarr/zarr.json", "skims/cache.parquet", "all.omx"):
        (mtc / local).parent.mkdir(parents=True, exist_ok=True)
        (mtc / local).write_text("local data")
    out = tmp_path / "dist"
    subprocess.run([uv, "build", "--wheel", "-o", str(out), str(src)], check=True, capture_output=True)
    (wheel,) = out.glob("*.whl")
    shipped = {n for n in zipfile.ZipFile(wheel).namelist() if not n.split("/")[0].endswith(".dist-info")}
    expected = {n for n in tracked if n.startswith("choicegraph/") and (ROOT / n).is_file()}
    assert shipped - expected == set(), "the wheel ships files git does not track"
    assert expected - shipped == set(), "the wheel misses tracked files"
