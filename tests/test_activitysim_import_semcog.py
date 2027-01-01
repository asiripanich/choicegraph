"""The import of ActivitySim's production_semcog: a region of two zone levels, with models of its own that choicegraph
leaves out."""

import pytest
import yaml

from choicegraph.core.check.graph import describe
from choicegraph.extensions.activitysim.importer.project import import_project
from mtcdata import asim_configs

pytestmark = pytest.mark.slow

UNIVERSITY = {  # ActivitySim's models of the university, of which choicegraph has none
    "university_location_zone_override",
    "trip_destination_univ_zone_override",
    "parking_location_choice_at_university",
    "stop_frequency_university_parking",
}


@pytest.fixture(scope="module")
def imported(tmp_path_factory):
    """(the project, the report)"""
    out = tmp_path_factory.mktemp("imported_semcog")
    return out, import_project([asim_configs("production_semcog")], out)


def _model(imported, name: str) -> dict:
    return yaml.safe_load((imported[0] / f"packages/activitysim/models/{name}.yaml").read_text())


def test_every_row_is_imported_and_the_report_names_the_four_models_left_out(imported):
    out, report = imported
    assert sum(m.unconverted for m in report.models) == 0
    left = {m.model: m.note for m in report.models if m.note.startswith(("not imported", "no choicegraph step"))}
    assert set(left) == UNIVERSITY
    assert all(note.startswith("not imported, on purpose: it ") for note in left.values())
    assert not [note for note in report.notes if "the import does not read" in note]
    assert describe(out).problems == []


def test_a_column_of_a_model_left_out_is_blank_and_the_report_says_so(imported):
    """is_major_univ_student compares the school with the one that university_location_zone_override moved it from."""
    assert [n for n in imported[1].notes if "the column original_school_zone_id that it writes reads as blank" in n]
    assert "original_school_zone_id" not in (imported[0] / "packages/activitysim/entities.yaml").read_text()


def test_a_tours_destination_reads_the_persons_columns_that_a_mode_choice_asks_for(imported):
    """The mode choice reads df.get('umich_worker', default=False). ActivitySim works out a tour's destination for the
    person, who has the column by then; a person who chooses a workplace has none yet."""
    tour = _model(imported, "non_mandatory_tour_destination")
    assert tour["prepare"]["derived"]["umich_worker"] == "person.umich_worker"
    assert "umich_worker" not in tour["logsum_inputs"]["tour_mode_choice"]
    assert _model(imported, "workplace_location")["logsum_inputs"]["tour_mode_choice"]["umich_worker"] is False


def test_a_stops_two_logsums_read_the_zones_of_the_trip_before_the_stop_is_chosen(imported):
    """`df.destination` of a trip whose stops are not chosen yet is the end of the half tour in ActivitySim."""
    derived = _model(imported, "trip_destination")["prepare"]["derived"]
    assert derived["origin_AE_LOCAL"] == "origin.AE_LOCAL"
    end = "where(outbound, tour.destination.AE_LOCAL, where(tour.tour_category == 'atwork', "
    assert derived["destination_AE_LOCAL"].startswith(end)
    assert _model(imported, "trip_mode_choice")["attributes"]["dest_local_dist"] == "chooser.destination_AE_LOCAL"
    assert [n for n in imported[1].notes if n.startswith("atwork_subtour_destination: ") and "the person's home" in n]


def test_a_code_is_compared_as_the_type_it_has(imported):
    """industry_naics is a number in work_from_home, which reads its first digits, and a text is never equal to it."""
    notes = [n for n in imported[1].notes if "`industry_naics` is a number, and it is compared with a text" in n]
    assert {n.partition(".csv")[0] for n in notes} == {"transit_pass_subsidy", "transit_pass_ownership"}
