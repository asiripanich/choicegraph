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


# ---------------------------------------------------------------- handed to the processes a run starts
def _fail(*_, **__):
    raise AssertionError("parsed or compiled again")


def test_what_one_process_parsed_and_compiled_another_takes_over(spec, tmp_path, monkeypatch):
    from choicegraph import engine
    from choicegraph import spec as specs

    monkeypatch.setattr(specs, "_KEPT", {})
    saved = tmp_path / "specs.pkl"
    assert not specs.save_kept(saved) and not saved.exists()  # nothing kept: no file
    compile_model(load_spec(spec))
    assert specs.save_kept(saved)
    monkeypatch.setattr(specs, "_KEPT", {})  # a process that has just started
    assert specs.take_kept(saved) == 2 and specs.take_kept(saved) == 0  # the spec and its compiled model, once
    with monkeypatch.context() as m:
        m.setattr(specs, "_load_spec", _fail)
        m.setattr(engine, "_compile_model", _fail)
        model = compile_model(load_spec(spec))
        assert model.parameter("b", ()) == 1.0 and [a.name for a in model.spec.alternatives] == ["walk", "car"]
    (spec.parent / "c.csv").write_text("name,value\nb,2.50\n")  # an entry taken over still follows its files
    assert compile_model(load_spec(spec)).parameter("b", ()) == 2.5


def test_a_file_of_specs_that_cannot_be_written_or_read_only_costs_the_parsing(spec, tmp_path, monkeypatch):
    from choicegraph import spec as specs

    monkeypatch.setattr(specs, "_KEPT", {("mine",): ((), lambda: 1)})  # an extension's spec that cannot be pickled
    assert not specs.save_kept(tmp_path / "specs.pkl") and not (tmp_path / "specs.pkl").exists()
    monkeypatch.setattr(specs, "_KEPT", {})
    (tmp_path / "torn.pkl").write_bytes(b"not a pickle")
    assert specs.take_kept(tmp_path / "torn.pkl") == 0 and specs.take_kept(tmp_path / "none.pkl") == 0
    assert compile_model(load_spec(spec)).parameter("b", ()) == 1.0


def _kept_at_start(rank, size, job, team):
    """In a process a job started: how many entries it holds before it reads anything, and what a spec gives."""
    from choicegraph import engine
    from choicegraph import spec as specs

    held = len(specs._KEPT)
    specs._load_spec = engine._compile_model = _fail
    return held, compile_model(load_spec(job.options["spec"])).parameter("b", ())


def test_a_process_started_for_a_job_starts_with_its_starters_specs(spec, tmp_path, monkeypatch):
    from choicegraph import spec as specs
    from choicegraph.core.team import SPECS, Job, hand_over_specs, run_alone

    monkeypatch.setattr(specs, "_KEPT", {})
    job = Job("p", None, "run", "micro", {"spec": str(spec)}, str(tmp_path), "")
    assert hand_over_specs(job) is None and SPECS not in job.extra  # nothing kept, nothing handed over
    compile_model(load_spec(spec))
    path = hand_over_specs(job)
    assert path is not None and path.exists() and job.extra[SPECS] == str(path)
    try:
        assert run_alone(job, _kept_at_start) == (2, 1.0)
    finally:
        path.unlink()
    with pytest.raises(AssertionError, match="parsed or compiled again"):  # without the file, it parses
        run_alone(Job("p", None, "run", "micro", {"spec": str(spec)}, str(tmp_path), ""), _kept_at_start)
