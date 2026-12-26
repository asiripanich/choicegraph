"""Named flows: run: as a mapping of flows, the first the default, and --flow to take another."""

import pytest

from choicegraph.core.lint.graph import describe
from choicegraph.core.packages.runplan import DEFAULT_FLOW, Ref, parse_flows
from choicegraph.core.saved import runs
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.errors import SpecError
from citydata import copy_city


def with_flows(city, text):
    (city / "project.yaml").write_text(
        (city / "project.yaml").read_text().replace("run: [travel, landuse, housing]", text)
    )
    return city


def test_a_list_is_one_default_flow_and_run_cannot_be_left_out():
    assert parse_flows(["travel", "landuse.assign"]) == {DEFAULT_FLOW: [Ref("travel"), Ref("landuse", "assign")]}
    with pytest.raises(SpecError, match="run: names the packages to run, in order"):
        parse_flows(None)


def test_a_mapping_names_flows_in_order_and_the_first_is_the_default():
    flows = parse_flows({"peak": ["travel"], "full": ["travel", "landuse"]})
    assert list(flows) == ["peak", "full"]
    assert flows["full"] == [Ref("travel"), Ref("landuse")]


@pytest.mark.parametrize(
    "raw, match",
    [
        ({"bad name": ["travel"]}, "flow name 'bad name'"),
        ({".hidden": ["travel"]}, "flow name '.hidden'"),
        ({}, "named flows"),
        ("travel", "a run is a list"),
        ({"peak": "travel"}, "a run is a list"),
    ],
)
def test_a_bad_flows_block_says_what_it_takes(raw, match):
    with pytest.raises(SpecError, match=match):
        parse_flows(raw)


def test_the_first_flow_is_loaded_unless_another_is_named(tmp_path):
    city = with_flows(
        copy_city(tmp_path / "city", "travel", "landuse", "housing"),
        "run:\n  peak: [travel]\n  full: [travel, landuse, housing]",
    )
    decl = ProjectDecl.load(city)
    assert decl.flow == "peak" and list(decl.flows) == ["peak", "full"]
    assert decl.run == [Ref("travel")]
    full = ProjectDecl.load(city, flow="full")
    assert full.flow == "full" and full.run == [Ref("travel"), Ref("landuse"), Ref("housing")]


def test_an_unknown_flow_names_the_closest_ones(tmp_path):
    city = with_flows(
        copy_city(tmp_path / "city", "travel", "landuse", "housing"), "run:\n  peak: [travel]\n  full: [travel]"
    )
    with pytest.raises(SpecError, match="no flow 'pek' under run:; closest: peak"):
        ProjectDecl.load(city, flow="pek")


def test_every_flow_must_name_packages_of_the_project(tmp_path):
    city = with_flows(
        copy_city(tmp_path / "city", "travel", "landuse", "housing"), "run:\n  peak: [travel]\n  odd: [nowhere]"
    )
    assert any("package 'nowhere'" in p for p in describe(city).problems)
    with pytest.raises(SpecError, match="package 'nowhere': no folder packages/nowhere"):
        ProjectDecl.load(city).declarations()


def test_the_graph_draws_the_flow_it_is_given(tmp_path):
    city = with_flows(
        copy_city(tmp_path / "city", "travel", "landuse", "housing"),
        "run:\n  peak: [travel]\n  full: [travel, landuse, housing]",
    )
    assert describe(city).flow == "peak"
    g = describe(city, flow="full")
    assert g.flow == "full" and g.run == ["travel", "landuse", "housing"]


def test_a_run_of_the_first_flow_is_named_base_and_another_after_its_flow(tmp_path):
    city = with_flows(
        copy_city(tmp_path / "city", "travel", "landuse", "housing"),
        "run:\n  peak: [travel]\n  full: [travel, landuse, housing]",
    )
    assert runs.default_name(ProjectDecl.load(city)) == "base"
    assert runs.default_name(ProjectDecl.load(city, flow="full")) == "full"
    assert runs.default_name(ProjectDecl.load(copy_city(tmp_path / "plain", "travel"))) == "base"


def test_lint_checks_every_flow_and_names_the_broken_one(tmp_path, capsys):
    from choicegraph.cli import main

    city = with_flows(
        copy_city(tmp_path / "city", "travel", "landuse", "housing"),
        "run:\n  peak: [travel, landuse, housing]\n  full: [travel, travel]",
    )
    assert main(["lint", str(city)]) == 1
    broken = [line for line in capsys.readouterr().out.splitlines() if "travel is named twice" in line]
    assert len(broken) == 1 and "flow full: " in broken[0] and "project.yaml:" in broken[0]
    assert main(["lint", str(city), "--flow", "peak"]) == 0
