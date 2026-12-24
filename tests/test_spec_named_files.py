"""The files a spec names (coefficients, sample, logsums, a probabilities table) come from the folders of its package,
nearest first, so a project that extends another holds only the file it changes."""

from pathlib import Path

import pytest
import yaml

import choicegraph
from choicegraph.cli import main
from choicegraph.core.lint.graph import describe
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.spec_files import load_spec
from citydata import copy_city

DEST = """\
model: tour_destination
unit: tours
alternatives: [zone]
alternatives_from: zones
od: {orig: chooser.home_zone, period: chooser.period}
coefficients: tour_destination.csv
logsums: {tour_mode: tour_mode.yaml}
sample: {size: 4, spec: tour_destination_sample.yaml}
utilities:
  - p.b_ls * logsum.tour_mode
  - p.b_dist * od.dist
"""
SAMPLE = """\
model: tour_destination_sample
unit: tours
alternatives: [zone]
alternatives_from: zones
od: {orig: chooser.home_zone, period: chooser.period}
coefficients: tour_destination.csv
utilities:
  - p.b_dist * od.dist
"""
MODELS = Path("packages/travel/models")


@pytest.fixture()
def parent(tmp_path):
    folder = copy_city(tmp_path / "parent")
    for name, text in (
        ("tour_destination.yaml", DEST),
        ("tour_destination_sample.yaml", SAMPLE),
        ("tour_destination.csv", "name,index,value\nb_ls,,1.0\nb_dist,,-0.1\n"),
    ):
        (folder / MODELS / name).write_text(text)
    package = folder / "packages" / "travel" / "package.yaml"
    mode = "  - model: models/tour_mode.yaml"
    package.write_text(package.read_text().replace(mode, f"  - model: models/tour_destination.yaml\n{mode}"))
    return folder


@pytest.fixture()
def child(tmp_path, parent):
    folder = tmp_path / "child"
    (folder / MODELS).mkdir(parents=True)
    top = {"extends": str(parent), "options": {"households": 40}}
    (folder / "project.yaml").write_text(yaml.safe_dump(top))
    return folder


def _destination(folder):
    (step,) = [s for s in ProjectDecl.load(folder).load_package("travel").models if s.label == "tour_destination"]
    return step.load()


def test_a_copy_of_one_spec_finds_the_files_it_names_in_the_parent(child, parent):
    (child / MODELS / "tour_destination.yaml").write_text(DEST + "  - p.b_dist * (hh.cars == 0) * od.dist\n")
    assert describe(child).problems == []
    model = _destination(child)
    theirs = (parent / MODELS).resolve()
    assert Path(model.sample.spec) == theirs / "tour_destination_sample.yaml"
    assert Path(model.logsums["tour_mode"]) == theirs / "tour_mode.yaml"
    assert Path(model.coefficients) == theirs / "tour_destination.csv"
    cg = choicegraph.open(child)
    cg.run_package("travel")
    assert (cg.log.frame["model"] == "tour_destination").any()


def test_a_copy_of_a_file_the_parents_spec_names_is_read_too(child, parent):
    (child / MODELS / "tour_destination_sample.yaml").write_text(SAMPLE + "  - p.b_cbd * dest.is_cbd\n")
    (child / MODELS / "tour_mode.csv").write_text((parent / MODELS / "tour_mode.csv").read_text())
    ours = (child / MODELS).resolve()
    assert Path(_destination(child).sample.spec) == ours / "tour_destination_sample.yaml"
    (child / MODELS / "tour_destination.csv").write_text("name,index,value\nb_ls,,1.0\nb_dist,,-0.1\nb_cbd,,0.5\n")
    assert describe(child).problems == []
    cg = choicegraph.open(child)
    (step,) = [s for _, s, m in cg.models() if m.name == "tour_destination"]
    subs = cg._compiled(step)[1].submodels
    assert Path(subs["tour_mode"].spec.coefficients) == ours / "tour_mode.csv"  # the parent's spec, our values


def test_a_file_made_later_in_a_nearer_folder_is_found_by_a_spec_already_read(tmp_path):
    near, far = tmp_path / "near", tmp_path / "far"
    near.mkdir()
    far.mkdir()
    spec = far / "purpose.yaml"
    spec.write_text("model: purpose\nunit: trips\nprobabilities: {table: probs.csv, match: [leg]}\n")
    (far / "probs.csv").write_text("leg,work,shop\n1,1,1\n")
    folders = (near, far)

    def work():
        return load_spec(spec, folders=folders).prepare.lookup.rows["probability_work"].to_list()

    assert work() == [0.5]
    (near / "probs.csv").write_text("leg,work,shop\n1,3,1\n")
    assert work() == [0.75]
    (near / "probs.csv").unlink()
    assert work() == [0.5]


def test_a_path_that_leaves_the_package_is_beside_the_spec(tmp_path):
    for name in ("a", "b"):
        (tmp_path / name / "models").mkdir(parents=True)
    text = "model: m\nunit: tours\nalternatives: [x, y]\ncoefficients: ../../shared.csv\nutilities:\n  - p.k[alt]\n"
    (tmp_path / "a" / "models" / "m.yaml").write_text(text)
    model = load_spec(tmp_path / "a" / "models" / "m.yaml", folders=(tmp_path / "b", tmp_path / "a"))
    assert Path(model.coefficients) == (tmp_path / "shared.csv").resolve()


def test_spec_show_reads_a_copied_spec_as_a_run_does(child, capsys):
    path = child / MODELS / "tour_destination.yaml"
    path.write_text(DEST)
    assert main(["spec", "show", str(path)]) == 0
    assert "p.b_dist * od.dist" in capsys.readouterr().out
