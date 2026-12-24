"""The one cache folder (choicegraph._cache) and the threads of the kernels."""

import ast
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from choicegraph import _cache, kernel_runtime

posix = pytest.mark.skipif(not hasattr(os, "getuid"), reason="owners and modes are POSIX")


@posix
def test_the_folder_is_ours_alone_and_numba_uses_it():
    """The same folder for every version of choicegraph, set before any kernel is defined."""
    here = _cache.folder()
    for folder in (here, here / "numba", here / "kernels"):
        assert folder.is_dir() and not folder.is_symlink()
        assert folder.stat().st_uid == os.getuid()
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    import numba

    assert Path(numba.config.CACHE_DIR) == here / "numba" == Path(os.environ["NUMBA_CACHE_DIR"])


@posix
def test_a_loose_folder_of_ours_is_closed(tmp_path):
    folder = tmp_path / "cache"
    folder.mkdir(mode=0o755)
    folder.chmod(0o755)
    assert _cache._private(folder) == folder
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


@posix
def test_a_folder_of_another_user_or_a_link_is_refused(tmp_path, monkeypatch):
    mine = tmp_path / "mine"
    mine.mkdir()
    link = tmp_path / "link"
    link.symlink_to(mine)
    with pytest.raises(OSError, match="not a folder"):
        _cache._private(link)
    monkeypatch.setattr(os, "getuid", lambda: os.stat(mine).st_uid + 1)
    with pytest.raises(OSError, match="another user"):
        _cache._private(mine)


def test_stale_generated_kernels_go_with_their_machine_code(tmp_path, monkeypatch):
    monkeypatch.setattr(_cache, "_FOLDER", tmp_path)
    (tmp_path / "kernels").mkdir()
    machine_code = tmp_path / "numba" / "somewhere"
    machine_code.mkdir(parents=True)
    now = 10**9
    for name, age in (("old", 40), ("new", 2)):
        stem = f"{_cache.PREFIX}{name}"
        (tmp_path / "kernels" / f"{stem}.py").write_text("")
        os.utime(tmp_path / "kernels" / f"{stem}.py", (now - age * 86400,) * 2)
        for ext in ("logsums-9.py312.nbi", "logsums-9.py312.1.nbc"):
            (machine_code / f"{stem}.{ext}").write_text("")
    (machine_code / "_gather.gather-5.py312.nbi").write_text("")  # a kernel of the package stays
    assert _cache.prune_kernels(now) == [f"{_cache.PREFIX}old"]
    left = sorted(p.name for p in tmp_path.rglob("*") if p.is_file())
    assert left == sorted(
        ["_gather.gather-5.py312.nbi"]
        + [f"{_cache.PREFIX}new{e}" for e in (".py", ".logsums-9.py312.nbi", ".logsums-9.py312.1.nbc")]
    )


def _cached_kernels(tree: ast.Module):
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call) and any(
                    k.arg == "cache" and getattr(k.value, "value", None) is True for k in decorator.keywords
                ):
                    yield node


def test_a_cached_kernel_calls_nothing_of_choicegraphs():
    """Numba keys a kernel on its own file, so one that called a function from another
    file of the package would run stale code after that file changed: the cache folder
    is the same for every version (choicegraph/_cache.py)."""
    package = Path(_cache.__file__).parent
    found = 0
    for path in package.rglob("*.py"):
        tree = ast.parse(path.read_text())
        ours = set()  # names the file takes from the package
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.level or (node.module or "").startswith("choicegraph")):
                ours |= {(a.asname or a.name).split(".")[0] for a in node.names}
            elif isinstance(node, ast.Import):
                ours |= {(a.asname or a.name).split(".")[0] for a in node.names if a.name.startswith("choicegraph")}
        for kernel in _cached_kernels(tree):
            found += 1
            used = {n.id for n in ast.walk(kernel) if isinstance(n, ast.Name)}
            assert not used & ours, f"{path.name}:{kernel.name} uses {sorted(used & ours)} from the package"
    assert found >= 6  # _pick, _gather, _eet and twozone, so the walk finds what it should


@posix
def test_a_kernel_source_is_written_whole_and_replaced(tmp_path):
    path = tmp_path / "k.py"
    kernel_runtime._write(path, "a = 1\n")
    assert path.read_text() == "a = 1\n" and stat.S_IMODE(path.stat().st_mode) == 0o600
    kernel_runtime._write(path, "a = 2\n")
    assert path.read_text() == "a = 2\n"
    assert [p.name for p in tmp_path.iterdir()] == ["k.py"]  # no scratch files left


def test_a_failed_write_leaves_no_scratch_file(tmp_path, monkeypatch):
    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        kernel_runtime._write(tmp_path / "k.py", "a = 1\n")
    assert list(tmp_path.iterdir()) == []


def test_pools_are_kept_by_thread_count_and_stopped_cleanly():
    kernel_runtime.shutdown()
    two, three = kernel_runtime._pool(2), kernel_runtime._pool(3)
    assert kernel_runtime._pool(2) is two and three is not two
    assert two.submit(sum, [1, 2]).result() == 3 and three.submit(sum, [3]).result() == 3  # both usable
    kernel_runtime.shutdown()
    with pytest.raises(RuntimeError):
        two.submit(sum, [1])
    again = kernel_runtime._pool(2)  # starts a new one
    assert again is not two and again.submit(sum, [4]).result() == 4
    kernel_runtime.shutdown()


@posix
@pytest.mark.slow
def test_every_cached_kernel_lands_in_the_one_folder(tmp_path):
    """A fresh process with its own root: the gather kernel (cache=True, in a module of
    its own) writes Numba's index under <root>/numba."""
    code = (
        "import numpy as np\n"
        "from choicegraph import _cache\n"
        "from choicegraph._gather import gather\n"
        "out = np.zeros(2)\n"
        "gather(np.arange(9.).reshape(3, 3), np.array([0, 1]), np.array([2, 1]), np.array([0, 1]), out)\n"
        "print(out.tolist(), _cache.folder())\n"
    )
    env = {**os.environ, "CHOICEGRAPH_CACHE": str(tmp_path / "root")}
    env.pop("NUMBA_CACHE_DIR", None)
    done = subprocess.run([sys.executable, "-I", "-c", code], env=env, capture_output=True, text=True, check=True)
    assert done.stdout.startswith("[2.0, 4.0]")
    here = Path(done.stdout.split("] ", 1)[1].strip())
    assert here == tmp_path / "root"
    assert list((here / "numba").rglob("*.nbi")) and list((here / "numba").rglob("*.nbc"))
