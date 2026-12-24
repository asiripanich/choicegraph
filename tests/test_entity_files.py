"""A package's entities.yaml in several folders: a project's file adds to the one below it."""

import pytest
import yaml

from choicegraph.core.settings import extends
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.saved.runs import write_config
from choicegraph.errors import SpecError
from citydata import copy_city
from test_extends import child_of


def add_entities(child, text: str) -> None:
    folder = child / "packages" / "travel"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "entities.yaml").write_text(text)


ADDS = """
entities:
  zones: {key: zone_id, attrs: {noise: {type: float, unit: dB}}}
  households:
    key: hh_id
    attrs: [pets]
    derived: {has_pets: pets > 0}
"""


def test_a_projects_entities_add_columns_to_the_ones_below_it(tmp_path):
    parent = copy_city(tmp_path / "parent")
    child = child_of(parent, tmp_path / "child")
    add_entities(child, ADDS)
    decl = ProjectDecl.load(child).declarations()
    zones, households = decl.entities["zones"], decl.entities["households"]
    assert list(zones.attrs) == ["noise", "parking_cost", "is_cbd"] and zones.attrs["noise"].unit == "dB"
    assert list(households.attrs) == ["pets", "income", "cars"]
    assert "income_k" in households.derived and "has_pets" in households.derived  # the parent's stay
    assert households.alias == "hh"  # what the project leaves unsaid, the parent says


def test_the_keys_must_agree_and_a_column_must_say_the_same_in_both(tmp_path):
    parent = copy_city(tmp_path / "parent")
    child = child_of(parent, tmp_path / "child")
    add_entities(child, "entities:\n  zones: {key: taz, attrs: []}\n")
    with pytest.raises(
        SpecError, match=r"entities.zones: key 'zone_id' in one entities.yaml but 'taz' in another; the keys must agree"
    ):
        ProjectDecl.load(child).declarations()
    add_entities(child, "entities:\n  zones: {key: zone_id, attrs: {is_cbd: {type: float}}}\n")
    parent_zones = parent / "packages" / "travel" / "entities.yaml"
    parent_zones.write_text(
        parent_zones.read_text().replace(
            "attrs: [parking_cost, is_cbd]", "attrs: {parking_cost: , is_cbd: {type: int}}"
        )
    )
    with pytest.raises(SpecError, match=r"entities.zones.attrs.is_cbd: two entities.yaml files say different"):
        ProjectDecl.load(child).declarations()


def test_lint_lists_the_columns_a_project_adds_and_does_not_call_it_a_replacement(tmp_path):
    parent = copy_city(tmp_path / "parent")
    child = child_of(parent, tmp_path / "child")
    add_entities(child, ADDS)
    decl = ProjectDecl.load(child)
    lines = extends.report(decl.chain, decl.packages)
    (line,) = [x for x in lines if x.startswith("packages/travel")]
    assert "adds columns to" in line and "zones +1 (noise)" in line and "households +2 (pets, has_pets)" in line
    assert "replaces" not in line


def test_a_saved_runs_config_holds_the_chains_entities_as_one_file(tmp_path):
    parent = copy_city(tmp_path / "parent")
    child = child_of(parent, tmp_path / "child")
    add_entities(child, ADDS)
    grandchild = child_of(child, tmp_path / "grandchild")
    add_entities(grandchild, "entities:\n  zones: {key: zone_id, attrs: [traffic]}\n")
    config = write_config(ProjectDecl.load(grandchild), tmp_path / "run")
    kept = yaml.safe_load((config / "packages" / "travel" / "entities.yaml").read_text())["entities"]
    assert list(kept["zones"]["attrs"]) == ["traffic", "noise", "parking_cost", "is_cbd"]
    assert kept["households"]["derived"].keys() >= {"has_pets", "income_k"}
    assert ProjectDecl.load(grandchild, config).declarations().entities["zones"].attrs.keys() >= {"noise", "traffic"}


@pytest.mark.parametrize("old", ["mtc", "sandag", "mwcog"])
def test_the_old_region_package_names_point_to_the_new_place(tmp_path, old):
    (tmp_path / "project.yaml").write_text(f"run: [{old}, activitysim]\n")
    with pytest.raises(SpecError, match=r"packages/activitysim/entities.yaml"):
        ProjectDecl.load(tmp_path).declarations()
