"""What the rows of a panel are: core.compare_results.row_kinds, over the projects that choicegraph ships."""

from pathlib import Path

import pytest

from choicegraph.core.compare_results.row_kinds import About
from choicegraph.core.packages.declarations import Declarations
from choicegraph.core.result_tables.tables_shown import Panel, panels
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.tables.summaries import Summary
from choicegraph.extensions.activitysim import projects as starters

STARTERS = Path(starters.__path__[0])


@pytest.mark.parametrize("name, clock", [("mtc", True), ("sandag", False)])
def test_what_the_shipped_projects_say_of_their_rows(name, clock):
    decl = ProjectDecl.load(STARTERS / name).declarations()
    about = About.of(decl)
    assert about.clock is clock  # an hour each, or half an hour
    # what the rows hold, and at what hour each begins: SANDAG's `clock` on trips says it of a half hour
    seven = 7.0 if clock else 6.0
    assert about.clocks(["mode", "tour.start"], [("WALK", 7), ("WALK", None)]) == {1: {7: seven}}
    assert about.clocks(["mode"], [("WALK",)]) == {}
    assert about.place("persons", "workplace_zone_id") == "workplace" and about.place("tours", "tour_type") is None
    if name == "mtc":
        assert about.place("persons", "home_zone_id") == "home"
        found = panels(decl, list(decl.packages)).shown
        assert about.by_zone(found["persons_by_home_zone"], ["home_zone_id"], [(1,)])
        assert not about.by_zone(found["trip_mode_choice"], ["trip_mode"], [("WALK",)])


def test_bins_are_of_a_skim_by_its_name_or_of_a_column_with_its_unit(tmp_path):
    import dashboard_project

    decl: Declarations = ProjectDecl.load(dashboard_project.make(tmp_path)).declarations()
    about = About.of(decl)

    def measured(table: str, value: str) -> dict | None:
        return about.measured(Panel("x", "p", Summary("x", "bins", table=table, value=value, bins=(0.0, 1.0))))

    assert measured("trips", "miles") == {"of": "trips.miles", "unit": "miles"}
    assert measured("trips", "person.age") == {"of": "persons.age", "unit": "years"}
    assert measured("tours", "start") == {"of": "tours.start", "unit": ""}
    assert measured("trips", "skim('DIST', 'AM', tour.destination, tour.destination)") == {"of": "od.DIST", "unit": ""}
    assert about.measured(Panel("x", "p", Summary("x", "share_of", table="trips", share_of="how"))) is None
