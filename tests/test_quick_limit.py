"""The quick-suite CPU limit (tests/conftest.py) charges a test for its own work only."""

import gc
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import choicegraph
import conftest
from choicegraph import spec_files
from choicegraph.core.tables import expr
from citydata import copy_city


def _raw_cpu() -> float:
    t = os.times()
    return t.user + t.system + t.children_user + t.children_system


def test_a_full_garbage_collection_is_not_charged_to_the_test_that_set_it_off():
    heap = [[i] for i in range(1_000_000)]  # a big heap: a full collection takes a while to walk it
    raw, charged, collections = _raw_cpu(), conftest._cpu_seconds(), conftest._FULL_COLLECTIONS["cpu"]
    gc.collect()
    spent = conftest._FULL_COLLECTIONS["cpu"] - collections
    assert spent > 0.02
    assert (conftest._cpu_seconds() - charged) < (_raw_cpu() - raw) - spent / 2  # os.times counts in ticks of 0.01 s
    del heap


def test_a_collection_that_starts_while_the_clock_is_read_is_not_charged_either(monkeypatch):
    """The tuple that os.times() makes can be the object that sets one off. The clock was read just before, so the collection
    is not in it: taken off all the same, it was charged to the test that began there."""
    now = [10.0]

    def times():
        read = now[0]
        if read == 10:  # a full collection of 3 s
            now[0] += 3
            conftest._FULL_COLLECTIONS["cpu"] += 3
        return SimpleNamespace(user=read, system=0.0, children_user=0.0, children_system=0.0)

    with monkeypatch.context() as patched:
        patched.setitem(conftest._FULL_COLLECTIONS, "cpu", 4.0)
        patched.setattr(os, "times", times)
        assert conftest._cpu_seconds() == pytest.approx(13 - 7, abs=1)  # not 10 - 7


def test_a_test_module_forgets_the_specs_it_parsed(tmp_path):
    city = copy_city(tmp_path / "city", "travel")
    spec_files.load_spec(city / "packages" / "travel" / "models" / "tour_mode.yaml")
    expr.reads("age >= 18")
    assert spec_files._KEPT and expr.reads.cache_info().currsize
    spec_files.forget()  # what conftest calls after each module
    assert not spec_files._KEPT and not expr.reads.cache_info().currsize
    # a cache with no bound that `forget` does not know of would grow with every module again
    package = Path(choicegraph.__file__).parent
    unbounded = [f.name for f in package.rglob("*.py") if "lru_cache(maxsize=None)" in f.read_text(encoding="utf-8")]
    assert unbounded == ["spec_files.py"]
