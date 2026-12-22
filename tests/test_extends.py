"""extends: in project.yaml: a project that names one parent and holds only what it changes."""

import json
import shutil
from pathlib import Path

import pytest
import yaml

import choicegraph
from choicegraph.cli import main
from choicegraph.core import extends
from choicegraph.core.graph import describe
from choicegraph.core.project_decl import ProjectDecl
from choicegraph.core.reasons import NONE
from choicegraph.spec import SpecError
from citydata import copy_city

OPT = ["-q", "--no-compile"]


def child_of(parent: Path, folder: Path, **top) -> Path:
    """A project at `folder` that extends `parent` and sets only `top`."""
    folder.mkdir(parents=True)
    (folder / "project.yaml").write_text(yaml.safe_dump({"extends": str(parent), **top}, sort_keys=False))
    return folder


@pytest.fixture()
def parent(tmp_path):
    return copy_city(tmp_path / "parent")


@pytest.fixture()
def child(tmp_path, parent):
    return child_of(parent, tmp_path / "child", name="child", options={"households": 20})


def test_a_child_holds_only_project_yaml_and_gets_the_parents_packages_and_adapter(child, parent):
    decl = ProjectDecl.load(child)
    assert [layer.folder for layer in decl.chain] == [child, parent]
    assert decl.packages == ["travel"] and decl.data == "data.py:build" and decl.seed == 42  # the parent's
    assert decl.options == {"households": 20, "firms": 2000}  # options merge by key, the child's entry wins
    assert decl.origins["options.households"] == "project.yaml" and decl.origins["options.firms"] == str(parent)
    assert decl.option_sources["firms"] == str(parent)
    assert not extends.report(decl.chain, decl.packages)[1:]  # nothing replaced
    assert main(["lint", str(child)]) == 0


def test_a_key_the_child_sets_replaces_the_parents_whole_except_options_and_inputs(tmp_path, parent):
    child = child_of(parent, tmp_path / "c", log={"reasons": "none"}, packages=["travel"])
    decl = ProjectDecl.load(child)
    assert decl.reasons == NONE and decl.origins["log"] == "project.yaml"
    assert decl.options["households"] == 3000 and decl.origins["options.households"] == str(parent)


def test_inputs_merge_by_key_in_the_parents_order_with_new_entries_after(tmp_path):
    top = tmp_path / "top"
    top.mkdir()
    (top / "project.yaml").write_text("packages: [travel]\ninputs:\n  zones: {file: a}\n  persons: {file: b}\n")
    mid = child_of(top, tmp_path / "mid", inputs={"persons": {"file": "c"}, "links": {"file": "d"}})
    got = extends.resolve(mid).raw["inputs"]
    assert list(got) == ["zones", "persons", "links"] and got["persons"] == {"file": "c"}


def test_a_replaced_file_is_listed_and_one_identical_to_the_parents_is_a_note(tmp_path, parent):
    child = child_of(parent, tmp_path / "c")
    models = child / "packages" / "travel" / "models"
    models.mkdir(parents=True)
    (models / "tour_mode.csv").write_text("name,value\nasc,1\n")
    shutil.copy(parent / "packages" / "travel" / "models" / "tour_mode.yaml", models / "tour_mode.yaml")
    (child / "packages" / "travel" / "extra.yaml").write_text("x: 1\n")
    decl = ProjectDecl.load(child)
    lines = extends.report(decl.chain, decl.packages)
    assert lines[0] == f"extends {parent}"
    assert (
        "replaces 2 files of" in lines[1]
        and "models/tour_mode.csv" in lines[1]
        and "adds 1 file: extra.yaml" in lines[1]
    )
    assert lines[2].startswith("note: packages/travel/models/tour_mode.yaml is the same as") and "delete it" in lines[2]


def test_a_project_that_replaces_an_extensions_file_is_told_so(tmp_path):
    project = tmp_path / "p"
    (project / "packages" / "activitysim").mkdir(parents=True)
    (project / "project.yaml").write_text("packages: [activitysim]\n")
    (project / "packages" / "activitysim" / "package.yaml").write_text("steps: []\n")
    decl = ProjectDecl.load(project)
    (line,) = extends.report(decl.chain, decl.packages)
    assert line.startswith("packages/activitysim: replaces 1 file of activitysim extension: package.yaml")


def test_the_starter_of_an_installed_extension_is_named_extension_slash_starter(tmp_path):
    child = tmp_path / "c"
    child.mkdir()
    (child / "project.yaml").write_text("extends: activitysim/mtc\nname: mine\n")
    decl = ProjectDecl.load(child)
    assert decl.name == "mine" and decl.packages == ["activitysim"] and decl.chain[1].label == "activitysim/mtc"
    assert decl.chain[1].folder.name == "mtc"


def test_a_parent_that_is_nothing_is_an_error_that_lists_the_starters(tmp_path):
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "project.yaml").write_text("extends: nowhere\n")
    with pytest.raises(SpecError, match=r"extends: 'nowhere' is no project folder.*activitysim/mtc"):
        ProjectDecl.load(tmp_path / "c")


def test_projects_that_extend_each_other_in_a_circle_are_an_error(tmp_path):
    for a, b in (("a", "b"), ("b", "a")):
        (tmp_path / a).mkdir()
        (tmp_path / a / "project.yaml").write_text(f"extends: ../{b}\n")
    with pytest.raises(SpecError, match="in a circle: a -> b -> a"):
        ProjectDecl.load(tmp_path / "a")


def test_a_key_that_is_not_project_yamls_is_still_an_error_in_the_child(child):
    (child / "project.yaml").write_text(f"extends: {child.parent / 'parent'}\nseeed: 1\n")
    g = describe(child)
    assert any("seeed" in p for p in g.problems)


def test_a_local_option_the_merged_project_lacks_names_the_closest(child):
    (child / "local.yaml").write_text("options:\n  firmz: 5\n")
    with pytest.raises(SpecError, match="did you mean 'firms'"):
        ProjectDecl.load(child)


def test_config_prints_each_value_with_the_file_it_came_from(child, parent, capsys):
    (child / "local.yaml").write_text("options:\n  firms: 9\n")
    assert main(["config", str(child), "--option", "segment_size=2"]) == 0
    rows = {line.split()[0]: line.split()[-1] for line in capsys.readouterr().out.splitlines() if line.startswith("  ")}
    assert rows["options.households"] == "project.yaml" and rows["options.firms"] == "local.yaml"
    assert rows["options.segment_size"] == "--option" and rows["seed"] == str(parent) and rows["method"] == "(default)"


def test_a_run_keeps_the_resolved_config_and_opens_without_the_parent(child, parent, tmp_path):
    (child / "packages" / "travel" / "models").mkdir(parents=True)
    (child / "packages" / "travel" / "models" / "summaries.yaml").write_text(
        (parent / "packages" / "travel" / "models" / "summaries.yaml").read_text() + "\n"
    )
    assert main(["run", str(child), *OPT]) == 0
    run = child / "runs" / "base"
    config = run / "config"
    kept = yaml.safe_load((config / "project.yaml").read_text())
    assert "extends" not in kept and kept["seed"] == 42 and kept["options"] == {"households": 20, "firms": 2000}
    assert (config / "data.py").exists() and (config / "packages" / "travel" / "models" / "tour_mode.csv").exists()
    kept_summaries = config / "packages" / "travel" / "models" / "summaries.yaml"
    # the child's file and the parent's, merged by name into one (core.runs), so the run reads back without either
    assert kept_summaries.read_text().startswith(
        "# the summaries.yaml files of the project and the projects it extends"
    )
    assert set(yaml.safe_load(kept_summaries.read_text())["summaries"]) == set(
        yaml.safe_load((parent / "packages" / "travel" / "models" / "summaries.yaml").read_text())["summaries"]
    )
    assert json.loads((run / "run.json").read_text())["extends"] == [str(parent)]
    shutil.rmtree(parent)
    assert choicegraph.load(run).log.count() > 0
    assert [layer.folder for layer in ProjectDecl.load(child, run / "config").chain] == [run / "config"]
