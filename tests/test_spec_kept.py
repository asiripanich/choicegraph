"""A spec file is parsed and compiled once, until it or its coefficients change."""

import os

import pytest

from choicegraph.engine import compile_model
from choicegraph.spec import SpecError, load_spec

SPEC = """
model: mode
unit: persons
alternatives: [walk, car]
attributes: {walk: {walks: 1}}
utilities: [walks * p.b * chooser.age]
coefficients: c.csv
"""


@pytest.fixture
def spec(tmp_path):
    (tmp_path / "c.csv").write_text("name,value\nb,1.0\n")
    (tmp_path / "mode.yaml").write_text(SPEC)
    return tmp_path / "mode.yaml"


def test_an_unchanged_spec_is_compiled_once_and_callers_get_their_own_copy(spec):
    a, b = compile_model(load_spec(spec)), compile_model(load_spec(spec))
    assert a is not b and a.spec is b.spec
    a.warnings.append("mine")
    a.submodels["other"] = b
    assert "mine" not in b.warnings and b.submodels == {}
    assert compile_model(load_spec(spec)).submodels == {}


def test_an_edited_spec_or_coefficient_is_read_again(spec):
    assert compile_model(load_spec(spec)).parameter("b", ()) == 1.0
    (spec.parent / "c.csv").write_text("name,value\nb,2.50\n")
    assert compile_model(load_spec(spec)).parameter("b", ()) == 2.5
    spec.write_text(SPEC.replace("[walk, car]", "[walk, car, bus]"))
    assert load_spec(spec).alternatives[-1].name == "bus"


def _rewrite_keeping_time(path, text):
    """Replace the file's text with text of the same length and give it back its old modified time."""
    before = path.stat()
    assert len(text) == len(path.read_text())
    path.write_text(text)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert (path.stat().st_mtime_ns, path.stat().st_size) == (before.st_mtime_ns, before.st_size)


def test_a_file_rewritten_with_the_same_size_and_time_is_read_again(spec):
    assert compile_model(load_spec(spec)).parameter("b", ()) == 1.0
    _rewrite_keeping_time(spec.parent / "c.csv", "name,value\nb,7.0\n")
    assert compile_model(load_spec(spec)).parameter("b", ()) == 7.0
    _rewrite_keeping_time(spec, SPEC.replace("[walk, car]", "[walk, bus]"))
    assert load_spec(spec).alternatives[-1].name == "bus"


def test_a_filter_or_name_makes_its_own_model(spec):
    plain, filtered = load_spec(spec), load_spec(spec, filter="chooser.age > 10", name="adults")
    assert plain.name == "mode" and plain.filter is None
    assert filtered.name == "adults" and filtered.filter is not None


def test_a_filter_or_name_reads_the_utilities_once(spec):
    """A mode choice spec serves several steps under their own names and filters: its utilities are parsed once,
    and what differs (the name, the filter, the notes that name the model) is the step's own."""
    plain = load_spec(spec)
    named = load_spec(spec, filter="chooser.age > 10", name="adults")
    assert named.alternatives is plain.alternatives
    assert named.effective == plain.effective and named.effective is not plain.effective
    assert [n.replace("adults", "mode") for n in named.notes] == list(plain.notes)
    assert named.requires() == plain.requires()


def test_an_error_in_the_utilities_names_the_model_that_reads_them(tmp_path):
    (tmp_path / "c.csv").write_text("name,value\nb,1.0\n")
    (tmp_path / "bad.yaml").write_text(SPEC.replace("chooser.age]", "nobody]"))
    for name in ("first", "second"):
        with pytest.raises(SpecError, match=f"{name}.utilities"):
            load_spec(tmp_path / "bad.yaml", name=name)
