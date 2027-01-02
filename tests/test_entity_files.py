"""A package's entities.yaml in several folders: a project's file goes over the one below it."""

import pytest
import yaml

from choicegraph.core.saved.runs import write_config
from choicegraph.core.settings import extends
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import SpecError
from citydata import child_of, copy_city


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


CHANGES = """
entities:
  zones:
    key: zone_id
    attrs: {parking_cost: {max: 40, unit: null}, is_cbd: {codes: null, type: int, max: 1}}
    checks:
      - {that: parking_cost < 90, level: warn}
      - {that: "parking_cost  >= 0", level: none}
  households:
    key: hh_id
    derived: {income_k: income / 1000, income_group: null}
    links: {home_zone: {to: zones, missing: ok}}
"""


def test_a_projects_entities_go_over_the_ones_below_it_key_by_key(tmp_path):
    parent = copy_city(tmp_path / "parent")
    file = parent / "packages" / "travel" / "entities.yaml"
    said = yaml.safe_load(file.read_text())
    zones, links = said["entities"]["zones"], said["entities"]["households"]["links"]
    zones["attrs"] = {
        "parking_cost": {"type": "float", "min": 0, "max": 60, "unit": "dollars"},
        "is_cbd": {"codes": [0, 1]},
    }
    zones["checks"] = [{"that": "parking_cost < 90", "says": "cheap"}, {"that": "parking_cost >= 0"}]
    file.write_text(yaml.safe_dump(said, sort_keys=False))
    child = child_of(parent, tmp_path / "child")
    add_entities(child, CHANGES)
    loaded = ProjectDecl.load(child)
    decl = loaded.declarations()
    cost, cbd = (decl.entities["zones"].attrs[c] for c in ("parking_cost", "is_cbd"))
    assert (cost.type, cost.min, cost.max, cost.unit) == ("float", 0, 40, "")
    assert (cbd.type, cbd.max, cbd.codes) == ("int", 1, {})
    assert [(c.that, c.level, c.says) for c in decl.entities["zones"].checks] == [
        ("parking_cost < 90", "warn", "cheap")
    ]
    households = decl.entities["households"]
    assert households.derived["income_k"] == "income / 1000" and "income_group" not in households.derived
    home = decl.links["households.home_zone"]
    assert home.missing and home.target == links["home_zone"]["to"]
    assert "changes columns of " in "".join(extends.report(loaded.chain, loaded.packages))
    # a saved run has what the files take out too: it stands over the installed extension's file, which is not in it
    config = write_config(ProjectDecl.load(child_of(child, tmp_path / "grandchild")), tmp_path / "run")
    assert "income_group: null" in (config / "packages" / "travel" / "entities.yaml").read_text()


def test_the_keys_must_agree(tmp_path):
    parent = copy_city(tmp_path / "parent")
    child = child_of(parent, tmp_path / "child")
    add_entities(child, "entities:\n  zones: {key: taz, attrs: []}\n")
    with pytest.raises(
        SpecError, match=r"entities.zones: key 'zone_id' in one entities.yaml but 'taz' in another; the keys must agree"
    ):
        ProjectDecl.load(child).declarations()


def test_check_lists_the_columns_a_project_adds_and_does_not_call_it_a_replacement(tmp_path):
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


def test_the_old_region_package_names_point_to_the_new_place(tmp_path):
    for old in ("mtc", "sandag"):
        (tmp_path / "project.yaml").write_text(f"run: [{old}, activitysim]\n")
        with pytest.raises(SpecError, match=r"packages/activitysim/entities.yaml"):
            ProjectDecl.load(tmp_path).declarations()
