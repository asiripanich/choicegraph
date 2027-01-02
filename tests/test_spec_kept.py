"""A spec file is parsed and compiled once, until it or its coefficients change."""

import multiprocessing
import os
import threading
from pathlib import Path

import pytest

from blockdata import empty_job
from choicegraph import engine, spec_files
from choicegraph.core.parallel.processes import _block_main, hand_over_specs
from choicegraph.engine import compile_model
from choicegraph.errors import SpecError
from choicegraph.spec_files import load_spec, reuse_loaded_specs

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


def test_a_check_reads_a_coefficients_file_once(spec, monkeypatch):
    read = []
    monkeypatch.setattr(
        engine, "_read_coefficients", lambda path, load=engine._read_coefficients: read.append(path) or load(path)
    )
    with reuse_loaded_specs():
        tables = [engine.load_coefficients(spec.parent / "c.csv") for _ in range(2)]
        assert compile_model(load_spec(spec)).parameter("b", ()) == 1.0
    assert len(read) == 1 and tables[0] is tables[1]
    engine.load_coefficients(spec.parent / "c.csv")
    assert len(read) == 2


def test_a_copy_of_a_spec_is_not_parsed_again_and_reads_the_files_beside_it(spec, monkeypatch):
    """Every saved run has a copy of the project's specs, so whoever compares runs reads each of them once for each run."""
    there = compile_model(load_spec(spec))
    parse, parsed = spec_files.parse_spec, []
    monkeypatch.setattr(spec_files, "parse_spec", lambda *a: parsed.append(1) or parse(*a))
    copy = spec.parent / "run" / spec.name
    copy.parent.mkdir()
    copy.write_text(SPEC)
    (copy.parent / "c.csv").write_text("name,value\nb,3.0\n")
    here = compile_model(load_spec(copy))
    assert (there.parameter("b", ()), here.parameter("b", ())) == (1.0, 3.0) and not parsed
    assert load_spec(copy, name="other").name == "other" and load_spec(copy).name == "mode"
    copy.write_text(SPEC.replace("[walk, car]", "[walk, car, bus]"))
    assert [len(load_spec(f).alternatives) for f in (spec, copy)] == [2, 3]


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


def test_a_filter_or_name_reads_the_utilities_once(spec):
    """A mode choice spec serves several steps under their own names and filters: its utilities are parsed once,
    and what differs (the name, the filter, the notes that name the model) is the step's own."""
    plain = load_spec(spec)
    named = load_spec(spec, filter="chooser.age > 10", name="adults")
    assert (plain.name, named.name) == ("mode", "adults") and plain.filter is None is not named.filter
    assert named.alternatives is plain.alternatives
    assert named.effective == plain.effective and named.effective is not plain.effective
    assert [n.replace("adults", "mode") for n in named.notes] == list(plain.notes)
    assert named.requires() == plain.requires()


def test_what_is_wrong_names_the_model_that_reads_the_spec(tmp_path):
    (tmp_path / "c.csv").write_text("name,value\nb,1.0\n")
    (tmp_path / "bad.yaml").write_text(SPEC.replace("chooser.age]", "nobody]"))
    (tmp_path / "unused.yaml").write_text(SPEC.replace("{walks: 1}", "{walks: 1, runs: 2}"))
    for name in ("first", "second"):
        with pytest.raises(SpecError, match=f"{name}.utilities"):
            load_spec(tmp_path / "bad.yaml", name=name)
        with pytest.raises(SpecError, match=f"{name}.filter"):
            load_spec(tmp_path / "unused.yaml", name=name, filter="nobody > 1")
        assert f"{name}: attribute 'runs' is never used" in load_spec(tmp_path / "unused.yaml", name=name).notes


def test_what_the_filter_of_one_step_reads_is_not_noted_of_another(tmp_path):
    """Both filters read `far` as it is given for every alternative, which no utility does: each step's notes are those
    of the spec on its own, whichever is read first."""
    (tmp_path / "m.yaml").write_text("""
model: mode
unit: persons
alternatives: [bus, car]
skim_sets: {bus: {od: BUS, do: SUB}}
attributes: {base: chooser.y, far: "od['bus'].TIME > base", bus: {far: chooser.x > 1}, car: {far: chooser.x > 2}}
utilities: ["p.a[alt] * far"]
""")

    def notes(name, filter):
        return load_spec(tmp_path / "m.yaml", name=name, filter=filter).notes

    unread = ("{}: attribute 'base' is never used", "{}: skim_sets: bus is never read")
    assert notes("first", "far") == notes("second", "far") == ()
    assert notes("third", None) == tuple(n.format("third") for n in unread)


# ---------------------------------------------------------------- handed to the processes a run starts
def _fail(*_, **__):
    raise AssertionError("parsed or compiled again")


def test_what_one_process_parsed_and_compiled_another_takes_over(spec, tmp_path, monkeypatch):
    monkeypatch.setattr(spec_files, "_KEPT", {})
    saved = tmp_path / "specs.pkl"
    assert not spec_files.save_kept(saved) and not saved.exists()  # nothing kept: no file
    compile_model(load_spec(spec))
    assert spec_files.save_kept(saved)
    monkeypatch.setattr(spec_files, "_KEPT", {})  # a process that has just started
    assert (
        spec_files.take_kept(saved) == 2 and spec_files.take_kept(saved) == 0
    )  # the spec and its compiled model, once
    with monkeypatch.context() as m:
        m.setattr(spec_files, "_load_spec", _fail)
        m.setattr(engine, "_compile_model", _fail)
        model = compile_model(load_spec(spec))
        assert model.parameter("b", ()) == 1.0 and [a.name for a in model.spec.alternatives] == ["walk", "car"]
    (spec.parent / "c.csv").write_text("name,value\nb,2.50\n")  # an entry taken over still follows its files
    assert compile_model(load_spec(spec)).parameter("b", ()) == 2.5


def test_specs_read_by_a_relative_path_are_those_of_the_absolute_one(spec, monkeypatch):
    """The command checks the project at the path that was typed, and starts its blocks with the absolute one."""
    monkeypatch.setattr(spec_files, "_KEPT", {})
    monkeypatch.chdir(spec.parent)
    compile_model(load_spec(spec.name, folders=(Path("."),)))
    monkeypatch.setattr(spec_files, "_load_spec", _fail)
    monkeypatch.setattr(spec_files, "_BY_CONTENT", {})  # another process, which takes over what is in _KEPT alone
    monkeypatch.setattr(engine, "_compile_model", _fail)
    assert compile_model(load_spec(spec, folders=(spec.parent,))).parameter("b", ()) == 1.0


def test_a_file_of_specs_that_cannot_be_written_or_read_only_costs_the_parsing(spec, tmp_path, monkeypatch):
    monkeypatch.setattr(spec_files, "_KEPT", {("mine",): ((), lambda: 1)})  # an extension's spec that cannot be pickled
    assert not spec_files.save_kept(tmp_path / "specs.pkl") and not (tmp_path / "specs.pkl").exists()
    monkeypatch.setattr(spec_files, "_KEPT", {})
    (tmp_path / "torn.pkl").write_bytes(b"not a pickle")
    assert spec_files.take_kept(tmp_path / "torn.pkl") == 0 and spec_files.take_kept(tmp_path / "none.pkl") == 0
    assert compile_model(load_spec(spec)).parameter("b", ()) == 1.0


def test_a_block_starts_with_the_specs_the_hub_parsed_and_compiled(spec, tmp_path, monkeypatch):
    monkeypatch.setattr(spec_files, "_KEPT", {})
    assert hand_over_specs() is None  # nothing kept, nothing handed over
    compile_model(load_spec(spec))
    path = hand_over_specs()
    assert path is not None and path.exists()
    job = empty_job(tmp_path, specs=path)
    held = []
    try:
        for there in (True, False):  # without the file a block starts with nothing, and parses
            monkeypatch.setattr(spec_files, "_KEPT", {})  # a process that has just started
            if not there:
                path.unlink()
            mine, theirs = multiprocessing.Pipe()
            _block_main(theirs, 0, None, job, lambda *_: held.append(len(spec_files._KEPT)))
            assert mine.recv()[0] == "done"
            mine.close()
    finally:
        path.unlink(missing_ok=True)
    assert held == [2, 0]


@pytest.mark.skipif(os.name == "nt", reason="Windows replaces no file that somebody reads")
def test_coefficients_that_are_replaced_while_they_are_read_are_the_old_ones_or_the_new_ones(tmp_path):
    """The app reads a model for a page while an edit writes the file anew."""
    path, done = tmp_path / "c.csv", threading.Event()
    texts = ["name,index,value,walk\nb,,,1\n", "name,index,value,walk,e_bike\nb,,,1,2\n"]
    path.write_text(texts[0])

    def edits():
        while not done.is_set():
            for text in texts:
                (tmp_path / "new").write_text(text)
                os.replace(tmp_path / "new", path)

    thread = threading.Thread(target=edits)
    thread.start()
    try:
        for _ in range(200):
            assert engine._read_coefficients(path).height in (1, 2)
    finally:
        done.set()
        thread.join()
