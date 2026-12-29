"""The one cache folder (choicegraph.kernels.cache) and the threads of the kernels."""

import ast
import importlib
import os
import stat
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from choicegraph.kernels import cache, runtime

posix = pytest.mark.skipif(not hasattr(os, "getuid"), reason="owners and modes are POSIX")


@posix
def test_the_folder_is_ours_alone_and_numba_uses_it():
    """The same folder for every version of choicegraph, set before any kernel is defined."""
    here = cache.folder()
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
    assert cache._private(folder) == folder
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


@posix
def test_a_folder_of_another_user_or_a_link_is_refused(tmp_path, monkeypatch):
    mine = tmp_path / "mine"
    mine.mkdir()
    link = tmp_path / "link"
    link.symlink_to(mine)
    with pytest.raises(OSError, match="not a folder"):
        cache._private(link)
    monkeypatch.setattr(os, "getuid", lambda: os.stat(mine).st_uid + 1)
    with pytest.raises(OSError, match="another user"):
        cache._private(mine)


def test_stale_generated_kernels_go_with_their_lock_and_their_machine_code(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "_FOLDER", tmp_path)
    (tmp_path / "kernels").mkdir()
    machine_code = tmp_path / "numba" / "somewhere"
    machine_code.mkdir(parents=True)
    now = 10**9
    for name, age in (("old", 40), ("new", 2)):
        stem = f"{cache.PREFIX}{name}"
        (tmp_path / "kernels" / f"{stem}.py").write_text("")
        with cache.lock(stem):
            pass
        os.utime(tmp_path / "kernels" / f"{stem}.py", (now - age * 86400,) * 2)
        for ext in ("logsums-9.py312.nbi", "logsums-9.py312.1.nbc"):
            (machine_code / f"{stem}.{ext}").write_text("")
    (machine_code / "gather.gather-5.py312.nbi").write_text("")  # a kernel of the package stays
    assert cache.prune_kernels(now) == [f"{cache.PREFIX}old"]
    left = sorted(p.name for p in tmp_path.rglob("*") if p.is_file())
    assert left == sorted(
        ["gather.gather-5.py312.nbi"]
        + [f"{cache.PREFIX}new{e}" for e in (".py", ".lock", ".logsums-9.py312.nbi", ".logsums-9.py312.1.nbc")]
    )


def test_a_load_keeps_a_kernel_and_leaves_its_source_as_it_was_written(tmp_path, monkeypatch):
    """Numba before 0.68 compiles again when the time its source was written has moved."""
    monkeypatch.setattr(cache, "_FOLDER", tmp_path)
    (tmp_path / "kernels").mkdir()
    text = "def add(a, b):\n    return a + b\n"
    path = runtime._kernel_path(text)
    runtime._write(path, text)
    os.utime(path, (10, 10))
    monkeypatch.setattr(runtime, "_LOADED", {})
    monkeypatch.setattr(cache, "_PRUNED", True)
    assert runtime._load(text, "add")(1, 2) == 3
    assert path.stat().st_mtime == 10
    assert cache.prune_kernels() == [] and path.exists()


def _cached_kernels(tree: ast.Module):
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Name) and decorator.id == "every_core":
                    yield node
                elif isinstance(decorator, ast.Call) and any(
                    k.arg == "cache" and getattr(k.value, "value", None) is True for k in decorator.keywords
                ):
                    yield node


def test_a_cached_kernel_calls_nothing_of_choicegraphs():
    """Numba keys a kernel on its own file, so one that called a function from another
    file of the package would run stale code after that file changed: the cache folder
    is the same for every version (choicegraph/kernels/cache.py)."""
    package = Path(cache.__file__).parent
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
            used = {n.id for line in kernel.body for n in ast.walk(line) if isinstance(n, ast.Name)}
            assert not used & ours, f"{path.name}:{kernel.name} uses {sorted(used & ours)} from the package"
    assert found >= 6  # pick, gather, eet and twozone, so the walk finds what it should


@posix
def test_a_kernel_source_is_written_whole_and_replaced(tmp_path):
    path = tmp_path / "k.py"
    runtime._write(path, "a = 1\n")
    assert path.read_text() == "a = 1\n" and stat.S_IMODE(path.stat().st_mode) == 0o600
    runtime._write(path, "a = 2\n")
    assert path.read_text() == "a = 2\n"
    assert [p.name for p in tmp_path.iterdir()] == ["k.py"]  # no scratch files left


def test_a_failed_write_leaves_no_scratch_file(tmp_path, monkeypatch):
    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        runtime._write(tmp_path / "k.py", "a = 1\n")
    assert list(tmp_path.iterdir()) == []


def test_pools_are_kept_by_thread_count_and_stopped_cleanly():
    runtime.shutdown()
    two, three = runtime._pool(2), runtime._pool(3)
    assert runtime._pool(2) is two and three is not two
    assert two.submit(sum, [1, 2]).result() == 3 and three.submit(sum, [3]).result() == 3  # both usable
    runtime.shutdown()
    with pytest.raises(RuntimeError):
        two.submit(sum, [1])
    again = runtime._pool(2)  # starts a new one
    assert again is not two and again.submit(sum, [4]).result() == 4
    runtime.shutdown()


KEPT = """
import numba

@numba.njit(cache=True)
def add_one(x, out):
    for i in range(len(x)):
        out[i] = x[i] + 1
"""


def test_saves_of_one_function_at_once_do_not_mix_up_its_types(tmp_path):
    """Two processes (here two threads, each with an index of its own) save a function for two types in the same instant. Numba
    by itself gives both the same file, so that one of them is found under the types of the other."""
    cache.guard_saves()
    from numba import float32, float64, int32
    from numba.core.caching import IndexDataCacheFile

    def late(do, seconds):
        def wait(*args):
            time.sleep(seconds)
            return do(*args)

        return wait

    def save(kind, index: float, data: float) -> None:
        kept = IndexDataCacheFile(str(tmp_path), "add_one", "the time of its source")
        kept._save_index, kept._save_data = late(kept._save_index, index), late(kept._save_data, data)
        kept.save(((kind,), "this machine"), (f"machine code for {kind}", float64(kind)))

    with ThreadPoolExecutor(2) as pool:
        # numba's order would be: both read the index, float32 writes it, int32 writes it and its code, float32 writes its code
        list(pool.map(save, (float32, int32), (0.05, 0.1), (0.15, 0.0)))
    kept = IndexDataCacheFile(str(tmp_path), "add_one", "the time of its source")
    for kind in (float32, int32):
        assert kept.load(((kind,), "this machine"))[0] == f"machine code for {kind}"


def test_machine_code_kept_for_other_types_is_not_used(tmp_path, monkeypatch):
    """A cache that was mixed up before: the function compiles again, and the cache is right from then on."""
    cache.guard_saves()
    import numba

    monkeypatch.setattr(numba.config, "CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.syspath_prepend(tmp_path)
    (tmp_path / "kept_mixed.py").write_text(KEPT)

    def add_one(kind: str) -> tuple[list[float], int]:
        monkeypatch.delitem(sys.modules, "kept_mixed", raising=False)
        made = importlib.import_module("kept_mixed").add_one
        out = np.zeros(3)
        made(np.arange(3).astype(kind), out)
        return out.tolist(), sum(made.stats.cache_misses.values())

    right = [1.0, 2.0, 3.0]
    assert add_one("float32") == add_one("int32") == (right, 1)
    one, two = sorted((tmp_path / "cache").rglob("*.nbc"))
    one.write_bytes(two.read_bytes())
    assert add_one("float32") == (right, 1)
    assert add_one("float32") == add_one("int32") == (right, 0)
