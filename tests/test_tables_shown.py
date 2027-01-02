"""The tables of the dashboard: one for every model that chooses for a household, its person, a tour or a trip, or the reason why not."""

from functools import cache
from pathlib import Path

import polars as pl
import pytest

from choicegraph.core.check.graph import describe
from choicegraph.core.packages.declarations import Declarations
from choicegraph.core.result_tables.filter_choices import writers_of
from choicegraph.core.result_tables.tables_shown import MILES, Panels, _nests, panels
from choicegraph.core.result_tables.value_names import Meanings, _says
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.steps.steps import ModelStep
from choicegraph.core.tables import table_formulas as cexpr
from choicegraph.core.tables.summaries import Summary, parse_summaries
from choicegraph.extensions.activitysim import projects as starters
from choicegraph.spec import ChoiceModel, parse_spec
from citydata import CITY, copy_with_destination
from projects import write_project

STARTERS = Path(starters.__path__[0])
EVERY = [STARTERS / name for name in ("mtc", "sandag")] + [CITY]
each_project = pytest.mark.parametrize("root", EVERY, ids=[p.name for p in EVERY])


@cache
def of(root: Path) -> tuple[Declarations, Panels]:
    decl = ProjectDecl.load(root).declarations()
    return decl, panels(decl, list(decl.packages))


def written(s: Summary) -> dict:
    """The summary as models/summaries.yaml writes it."""
    said = {"from": s.table, "where": s.where, "share_of": s.share_of, "value": s.value}
    return {k: v for k, v in {**said, "bins": list(s.bins)}.items() if v}


@each_project
def test_every_model_has_a_panel_or_a_reason(root):
    decl, found = of(root)
    models = [s.label for p in decl.packages.values() for s in p.steps if isinstance(s, ModelStep)]
    assert sorted([str(p.step) for p in found.shown.values() if p.step] + list(found.left_out)) == sorted(models)
    summaries = [s for p in decl.packages.values() for s in p.summaries]
    assert [p.name for p in found.shown.values() if p.step is None] == summaries
    if root != CITY:
        why = "its choosers (zones) belong to no household"
        assert found.left_out == {"accessibility_peak": why, "accessibility_offpeak": why}


@pytest.mark.slow
@each_project
def test_a_panel_is_a_summary_that_a_project_could_write(root):
    decl, found = of(root)
    writers = writers_of(decl, describe(root).touched)
    made: dict[str, set[str]] = {}
    for table, column in writers:
        made.setdefault(table, set()).add(column)
    for name, panel in found.shown.items():
        s = panel.summary
        if panel.step is None:
            continue
        assert parse_summaries({"summaries": {name: written(s)}}, "here") == {name: s}
        for column in s.columns():
            assert decl.resolve_path(s.table, column, made), f"{name}: {s.table} has no column {column}"
        for text in filter(None, (s.where, s.value)):
            assert not cexpr.aggregates(cexpr.parse(text))


@pytest.fixture(scope="module")
def mtc() -> dict[str, Summary]:
    return {name: panel.summary for name, panel in of(STARTERS / "mtc")[1].shown.items()}


def test_the_rows_and_the_column_of_a_model(mtc):
    for name, table, where, column in (
        ("auto_ownership", "households", None, "auto_ownership"),
        ("mandatory_tour_scheduling_school", "tours", "tour_type == 'school'", "start"),
        # two models of one column: each its own tours
        ("tour_mode_choice", "tours", "tour_category != 'atwork'", "tour_mode"),
        ("atwork_subtour_mode_choice", "tours", "tour_category == 'atwork'", "tour_mode"),
        # a filter on the row that a link leads to
        ("school_escorting_outbound", "households", "child1 > 0", "school_escorting_outbound"),
        # the columns of a kind and of a sequence: only the rows it chose for, as a subtour is made later
        ("vehicle_type_choice", "vehicles", "body_type == body_type", "body_type"),
        ("vehicle_allocation", "tours", "vehicle_occup_1 == vehicle_occup_1", "vehicle_occup_1"),
    ):
        assert mtc[name] == Summary(name, "share_of", table=table, where=where, share_of=column)
    # who goes on a joint tour: of those who go, and not of the tours that nobody was asked to join
    s = mtc["joint_tour_participation"]
    assert (s.table, s.share_of) == ("joint_tour_participants", "tour.number_of_participants")


def test_a_model_of_a_place_is_shown_by_how_far_it_is(mtc):
    assert mtc["workplace_location"] == Summary(
        "workplace_location",
        "bins",
        table="persons",
        where="is_worker and workplace_zone_id >= 0",
        value="skim('DIST', 'MD', home_zone_id, workplace_zone_id)",
        bins=MILES,
    )
    # a subtour starts at work, and a stop where the trip does
    assert mtc["atwork_subtour_destination"].value == "skim('DIST', 'MD', person.workplace_zone_id, destination)"
    assert mtc["trip_destination"].value == "skim('DIST', 'MD', origin, destination)"
    # a condition that the spec and the step share is said once
    assert mtc["joint_tour_destination"].where == "tour_category == 'joint' and destination >= 0"


def test_the_reasons_of_the_city():
    left_out = of(CITY)[1].left_out
    assert left_out == {
        "tour_mode": "its choices stay in the choice log: an as: in its step would make them a column",
        "firm_relocation": "its choosers (firms) belong to no household",
        "firm_location": "its choosers (firms) belong to no household",
        "residential_location": "each choice is one of the rows of zones, and a table with a line for each of them says little",
    }


def test_a_place_without_a_distance_has_no_table(tmp_path):
    found = of(copy_with_destination(tmp_path / "city"))[1]
    assert "tour_destination" in found.left_out and "tour_destination" not in found.shown


# --------------------------------------------------------------------------- what a value stands for
def test_a_number_that_names_a_row_of_a_file_has_the_text_of_the_row():
    shown = of(STARTERS / "mtc")[1].shown
    escorting = shown["school_escorting_outbound"].text
    assert len(escorting) == 157 and escorting[1] == "no one is escorted"
    others = shown["non_mandatory_tour_frequency"].text
    assert (others[0], others[1], others[16]) == ("none", "othdiscr 1", "shopping 1")
    assert shown["cdap"].text == {"M": "mandatory", "N": "non-mandatory", "H": "home"}  # codes: of entities.yaml
    assert shown["tour_mode_choice"].text == {}  # the name of an alternative says it
    composed = of(STARTERS / "sandag")[1].shown["joint_tour_frequency_composition"].text
    assert composed[1] == "purpose1 5, party1 1"


@pytest.mark.parametrize("column, text", [("depart", {}), ("wait", {0: "none", 1: "hours 1", 2: "hours 2"})])
def test_a_period_has_no_text_of_the_lengths_that_its_model_chooses_among(tmp_path, column, text):
    """ARC's trip_departure_choice chooses how long a stop lasts, and its trips hold when they leave."""
    entities = f"entities:\n  trips:\n    key: trip_id\n    attrs: {{{column}: {{}}}}\n"
    stop = f"as: {column}\nunit: trips\nalternatives_from: {{grid: {{hours: 0..2}}}}\nalternatives: [stop]\n"
    stop += "coefficients: stop.csv\nutilities: [p.long * alt.hours]\n"
    models = {"stop.yaml": stop, "stop.csv": "name,index,value,note\nlong,*,-1,\n"}
    root = write_project(tmp_path, "", entities, "  - stop\n", models)
    decl = ProjectDecl.load(root).declarations()
    assert Meanings(decl, list(decl.packages)).of("trips", column) == text


def test_a_column_has_its_text_at_the_end_of_a_link_path_too():
    decl = ProjectDecl.load(STARTERS / "mtc").declarations()
    meanings = Meanings(decl, list(decl.packages))
    assert meanings.of("tours", "person.ptype") == meanings.of("persons", "ptype") != {}
    assert meanings.of("trips", "tour.person.household.school_escorting_inbound")[1] == "no one is escorted"
    assert meanings.of("tours", "vehicle_occup_1") == meanings.of("persons", "home_zone_id") == {}


@pytest.mark.parametrize(
    "columns, says",
    [
        ({"about": ["stays", "goes"], "n": [0, 1]}, {7: "stays", 8: "goes"}),
        ({"shop": [0, 2], "eat": [0, 1]}, {7: "none", 8: "shop 2, eat 1"}),
        ({"shop": [1, 2], "eat": [0, 1], "all": [1, 3]}, {7: "shop 1", 8: "shop 2, eat 1"}),  # not the total
        ({"cost": [1.5, 2.0]}, {}),
        (
            {"body": ["SUV", "SUV"], "models": [3, 3], "year": [2016, 2015]},
            {7: "SUV, 2016", 8: "SUV, 2015"},
        ),  # told apart
        ({"body": ["SUV", "SUV"], "models": [3, 3]}, {7: "SUV", 8: "SUV"}),
        ({"body": ["Van", "Car"], "fuel": ["PEV", "Gas"]}, {7: "Van, plug-in hybrid", 8: "Car, Gas"}),
        ({}, {}),
    ],
)
def test_what_the_row_of_a_file_says(columns, says):
    codes = {"fuel": {"PEV": "plug-in hybrid"}}  # a word has the text of its code
    assert _says(pl.DataFrame({"alt": [7, 8], **columns}), "alt", codes) == says


# --------------------------------------------------------------------------- nests
def nested(nests: dict[str, list[str]]) -> ChoiceModel:
    spec = {"model": "how", "unit": "trips", "alternatives": ["car", "bus", "rail", "walk"], "coefficients": "how.csv"}
    return parse_spec({**spec, "utilities": ["p.asc[alt]"], "nests": nests})


@pytest.mark.parametrize(
    "nests, groups",
    [
        ({"motor": ["car", "transit"], "transit": ["bus", "rail"]}, {"car": "motor", "bus": "motor", "rail": "motor"}),
        ({"any": ["car", "transit", "walk"], "transit": ["bus", "rail"]}, {"bus": "transit", "rail": "transit"}),
    ],
)
def test_the_nests_of_a_model_are_its_groups(nests, groups):
    assert _nests(nested(nests)) == groups
