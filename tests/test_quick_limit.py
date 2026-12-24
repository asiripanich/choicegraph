"""The quick-suite CPU limit (tests/conftest.py) charges a test for its own work only."""

import gc
import os

import conftest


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


def test_a_test_module_forgets_the_specs_it_parsed(tmp_path):
    from choicegraph import spec_files
    from citydata import copy_city

    city = copy_city(tmp_path / "city", "travel")
    spec_files.load_spec(city / "packages" / "travel" / "models" / "tour_mode.yaml")
    assert spec_files._KEPT
    conftest._forget_parsed()
    assert not spec_files._KEPT
