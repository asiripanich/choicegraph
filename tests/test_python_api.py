"""choicegraph.run, open and load: what they take, what they refuse, and the names a user can rely on."""

import inspect
import json
import subprocess
import sys

import polars as pl
import pytest
from citydata import copy_city

import choicegraph
from choicegraph import ChoicegraphError, DataError, NotRun, SpecError
from choicegraph.errors import TeamError


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    """(project, a run of 60 households of it, opened)."""
    city = copy_city(tmp_path_factory.mktemp("api") / "city")
    return city, choicegraph.run(city, compile=False, options={"households": 60}).load()


def test_run_and_open_take_the_seed_the_sample_and_the_folders_by_name(tmp_path, monkeypatch):
    city = copy_city(tmp_path / "city")
    done = choicegraph.run(city, seed=7, packages="travel", compile=False, options={"households": 30})
    assert json.loads((done.folder / "run.json").read_text())["seed"] == 7
    assert done.load().packages == ["travel"]
    monkeypatch.chdir(tmp_path)  # a folder is found from where Python is, as the command finds it
    project = choicegraph.open(
        "city", seed=7, options={"households": 30}, inputs_dir="data", run_dir=tmp_path / "files"
    )
    assert project.options["inputs_dir"] == str(tmp_path / "data") and project.run_dir == tmp_path / "files"
    assert project.streams.seed == 7
    with pytest.raises(SpecError, match="sample is given twice"):
        choicegraph.open("city", sample=5, options={"sample": 6})
    for call in (choicegraph.open, choicegraph.run):
        with pytest.raises(TypeError, match="household"):
            call("city", household=5)  # an argument of neither, and no project option
    with pytest.raises(NotRun, match="'samples'"):
        choicegraph.run("city", options={"samples": 5})


def test_every_error_of_its_own_has_one_base_class(tmp_path, saved):
    assert all(issubclass(e, ChoicegraphError) for e in (SpecError, DataError, NotRun, TeamError))
    city, project = saved
    with pytest.raises(SpecError, match="no step called 'tour_mod'; did you mean 'tour_mode'"):
        project.model("tour_mod")
    with pytest.raises(SpecError, match="no table 'tour'; did you mean 'tours'"):
        project.view("tour")
    with pytest.raises(SpecError, match="package 'travl' is not loaded"):
        project.run_package("travl")
    with pytest.raises(SpecError, match="is a project, not a saved run: .*runs/base"):
        choicegraph.load(city)
    run = city / "runs" / "broken"
    run.mkdir()
    (run / "run.json").write_text(json.dumps({"status": "failed", "project": "../.."}))
    with pytest.raises(DataError, match="broken failed, so it cannot be read back .*run.log"):
        choicegraph.load(run)


def test_a_misspelt_model_or_alternative_is_an_error_and_not_a_count_of_zero(saved):
    _, project = saved
    with pytest.raises(SpecError, match="no model called 'tour_mod' .*did you mean 'tour_mode'"):
        project.log.where(model="tour_mod")
    with pytest.raises(SpecError, match="no model called 'tour_mod'"):
        project.explain("tour_mod")
    with pytest.raises(SpecError, match="no alternative is called 'WALKK'"):
        project.log.where(model="tour_mode", option="WALKK")
    named = project.log.models["tour_mode"].labels
    assert sum(project.log.where(model="tour_mode", option=n).count() for n in named) == pytest.approx(
        project.log.where(model="tour_mode").count()
    )


def test_star_import_leaves_pythons_open_alone_and_the_types_ship():
    names = {}
    exec("from choicegraph import *", names)
    assert "open" not in names and names["run"] is choicegraph.run
    said = subprocess.run(
        [sys.executable, "-c", "import choicegraph as c; print(c.open.__module__)"], capture_output=True
    )
    assert said.stdout.split() == [b"choicegraph.core.project"]
    from importlib.resources import files

    assert files("choicegraph").joinpath("py.typed").is_file()


def test_the_public_names_of_a_project_a_world_and_a_log(saved):
    """What a user can rely on. A name that only the package uses begins with an underscore."""
    _, project = saved

    def public(thing):
        return {n for n in dir(thing) if not n.startswith("_") and callable(inspect.getattr_static(thing, n))}

    assert public(type(project)) - {"load", "resume"} == {
        *("simulate", "run_package", "run_until", "finish", "checkpoint_to", "save"),
        *("model", "models", "explain", "view", "attach", "summaries", "sample_rate"),
    }
    assert public(type(project.world)) - {"load"} == {
        *("add", "add_rows", "update", "remove", "new_keys", "link", "unlink", "publish", "measure", "snapshot"),
        *("draw", "normal", "sample", "use_skims", "current_skims", "save", "memory"),
    }
    assert public(type(project.log)) - {"load"} == {
        *("record", "choices", "reasons_for", "count", "labelled", "view", "where", "skims_read"),
    }
    assert not hasattr(project.world, "skims")


def test_one_name_where_a_list_is_taken_is_a_list_of_one(tmp_path):
    import h5py
    import numpy as np

    omx = tmp_path / "skims.omx"
    with h5py.File(omx, "w") as f:
        f.attrs["SHAPE"] = np.array([2, 2])
        for name in ("SOV_TIME__AM", "WALK"):
            f.create_dataset(f"data/{name}", data=np.ones((2, 2)))
    choicegraph.convert_omx(omx, tmp_path / "store", exclude="SOV*")
    assert choicegraph.SkimStore(tmp_path / "store").names() == {"WALK"}
    choicegraph.convert_omx(omx, tmp_path / "one", include="SOV_TIME__AM")
    assert choicegraph.SkimStore(tmp_path / "one").names() == {"SOV_TIME"}
    with pytest.raises(DataError, match="leave no matrix of skims.omx"):
        choicegraph.convert_omx(omx, tmp_path / "none", exclude="*")


def test_a_step_reads_its_own_settings_as_step_options(tmp_path):
    city = copy_city(tmp_path / "city")
    package = city / "packages" / "travel"
    (package / "steps.py").write_text(
        (package / "steps.py").read_text() + "\n\ndef near(step):\n"
        "    t = step.table('tours')\n"
        "    step.attach('tours', t.select('tour_id', near=t['tour_id'] < step.options['below']))\n"
    )
    text = (package / "package.yaml").read_text()
    model = "  - model: models/tour_mode.yaml"
    assert model in text
    step = "  - python: steps.near\n    reads: [tours]\n    writes: [tours.near]\n    with: {below: 5}\n"
    (package / "package.yaml").write_text(text.replace(model, step + model))
    project = choicegraph.open(city, options={"households": 30})
    project.simulate()
    tours = project.view("tours")
    assert tours.filter(pl.col("near"))["tour_id"].to_list() == [t for t in tours["tour_id"].to_list() if t < 5]
