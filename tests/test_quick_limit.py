"""The quick-suite CPU limit (tests/conftest.py) charges a test for its own work only."""

import gc
import os
import time
from pathlib import Path

import choicegraph
import conftest
from choicegraph import spec_files
from choicegraph.core.tables import table_formulas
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
    # generation 1 is a part of a full collection in Python 3.14.0 to 3.14.4
    for generation, left_out in ((0, False), (1, True), (2, True)):
        collections = conftest._FULL_COLLECTIONS["cpu"]
        conftest._time_full_collections("start", {"generation": generation})
        end = time.thread_time() + 0.01
        while time.thread_time() < end:
            pass
        conftest._time_full_collections("stop", {"generation": generation})
        assert (conftest._FULL_COLLECTIONS["cpu"] - collections >= 0.01) == left_out, generation


def test_a_test_module_forgets_the_specs_it_parsed(tmp_path):
    city = copy_city(tmp_path / "city", "travel")
    spec_files.load_spec(city / "packages" / "travel" / "models" / "tour_mode.yaml")
    table_formulas.reads("age >= 18")
    assert spec_files._KEPT and table_formulas.reads.cache_info().currsize
    spec_files.forget()  # what conftest calls after each module
    assert not spec_files._KEPT and not table_formulas.reads.cache_info().currsize
    # a cache with no bound that `forget` does not know of would grow with every module again
    package = Path(choicegraph.__file__).parent
    unbounded = [f.name for f in package.rglob("*.py") if "lru_cache(maxsize=None)" in f.read_text(encoding="utf-8")]
    assert unbounded == ["spec_files.py"]
