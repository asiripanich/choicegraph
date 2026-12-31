"""The wheel holds what git tracks under choicegraph/ and nothing a user keeps next to it."""

import ast
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _of_an_example(name: str) -> bool:
    """Whether setup.py copies this file of the repository into the package: its SHIPPED, without data, runs and dot files."""
    tree = ast.parse((ROOT / "setup.py").read_text(encoding="utf-8"))
    (shipped,) = (n.value for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "SHIPPED")
    if not any(name == part or name.startswith(f"{part}/") for part in ast.literal_eval(shipped)):
        return False
    return not any(part in ("inputs", "runs", "__pycache__") or part.startswith(".") for part in name.split("/"))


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
    # and next to an example, whose other files go into the package
    for local in ("brisbane/project/inputs/households.parquet", "mtc/loop/runs/base/run.json", "mtc/loop/local.yaml"):
        (src / "examples" / local).parent.mkdir(parents=True, exist_ok=True)
        (src / "examples" / local).write_text("local data")
    out = tmp_path / "dist"
    subprocess.run([uv, "build", "--wheel", "-o", str(out), str(src)], check=True, capture_output=True)
    (wheel,) = out.glob("*.whl")
    shipped = {n for n in zipfile.ZipFile(wheel).namelist() if not n.split("/")[0].endswith(".dist-info")}
    expected = {n for n in tracked if n.startswith("choicegraph/") and (ROOT / n).is_file()}
    expected |= {f"choicegraph/_examples/{n}" for n in tracked if _of_an_example(n) and (ROOT / n).is_file()}
    assert shipped - expected == set(), "the wheel ships files git does not track"
    assert expected - shipped == set(), "the wheel misses tracked files"
