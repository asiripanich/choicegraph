"""Named flows: run: as a mapping of flows, the first the default, and --flow to take another."""

import pytest

from choicegraph.cli import main
from choicegraph.core.check.graph import describe
from choicegraph.core.packages.run_order import DEFAULT_FLOW, Ref, parse_flows
from choicegraph.core.saved import runs
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import SpecError
from citydata import copy_city


def with_flows(tmp_path, flows):
    """The test city with these flows under run:."""
    city = copy_city(tmp_path / "city", "travel", "landuse", "housing")
    text = (city / "project.yaml").read_text()
    (city / "project.yaml").write_text(text.replace("run: [travel, landuse, housing]", f"run:\n{flows}"))
    return city


def test_run_is_a_list_or_a_mapping_of_flows_and_cannot_be_left_out():
    assert parse_flows(["travel", "landuse.assign"]) == {DEFAULT_FLOW: [Ref("travel"), Ref("landuse", "assign")]}
    flows = parse_flows({"peak": ["travel"], "full": ["travel", "landuse"]})
    assert list(flows.items()) == [("peak", [Ref("travel")]), ("full", [Ref("travel"), Ref("landuse")])]
    with pytest.raises(SpecError, match="run: names the packages to run, in order"):
        parse_flows(None)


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


def test_the_first_flow_is_taken_unless_another_is_named(tmp_path):
    city = with_flows(tmp_path, "  peak: [travel]\n  full: [travel, landuse, housing]")
    decl, full = ProjectDecl.load(city), ProjectDecl.load(city, flow="full")
    assert decl.flow == "peak" and list(decl.flows) == ["peak", "full"] and decl.run == [Ref("travel")]
    assert full.flow == "full" and full.run == [Ref("travel"), Ref("landuse"), Ref("housing")]
    assert describe(city).flow == "peak"
    g = describe(city, flow="full")
    assert g.flow == "full" and g.run == ["travel", "landuse", "housing"]
    # a run is named after its flow, but for the first
    assert runs.default_name(decl) == "base" and runs.default_name(full) == "full"
    assert runs.default_name(ProjectDecl.load(copy_city(tmp_path / "plain", "travel"))) == "base"
    with pytest.raises(SpecError, match="no flow 'ful' under run:; closest: full"):
        ProjectDecl.load(city, flow="ful")


def test_every_flow_must_name_packages_of_the_project(tmp_path):
    city = with_flows(tmp_path, "  peak: [travel]\n  odd: [nowhere]")
    assert any("package 'nowhere'" in p for p in describe(city).problems)
    with pytest.raises(SpecError, match="package 'nowhere': no folder packages/nowhere"):
        ProjectDecl.load(city).declarations()


def test_check_checks_every_flow_and_names_the_broken_one(tmp_path, capsys):
    city = with_flows(tmp_path, "  peak: [travel, landuse, housing]\n  full: [travel, travel]")
    assert main(["check", str(city)]) == 1
    broken = [line for line in capsys.readouterr().out.splitlines() if "travel is named twice" in line]
    assert len(broken) == 1 and "flow full: " in broken[0] and "project.yaml:" in broken[0]
    assert main(["check", str(city), "--flow", "peak"]) == 0
