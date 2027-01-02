"""Records of a survey in an AI chat: none unless the person shares it, or it is the open survey of Brisbane."""

import hashlib
from pathlib import Path

import pytest
import yaml

import choicegraph as cg
import specifications_city
from choicegraph.chat import shared_surveys
from choicegraph.chat.answers import Chat
from choicegraph.chat.connect import setup
from choicegraph.cli import main
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import SpecError

BRISBANE = Path(__file__).resolve().parent.parent / "examples" / "brisbane"


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """The city with its survey and an estimation, and a run of it as it is."""
    at = specifications_city.make(tmp_path_factory.mktemp("records") / "all")
    assert main(["run", str(at / "city")]) == 0
    return at


@pytest.fixture
def city(made, tmp_path):
    return specifications_city.copy(made, tmp_path / "all")


def share(project: Path) -> None:
    with (project / "project.yaml").open("a", encoding="utf-8") as its:
        its.write("ai_chat: {share_surveys: [survey]}\n")


def rows(text: str) -> list[list[str]]:
    """The records of an answer, with the names of their columns first."""
    table = text.split("\n\n")[0].split("\n")[1:]
    return [line.split(",") for line in table]


@pytest.mark.slow
@pytest.mark.xdist_group("records")
def test_no_record_is_sent_unless_the_person_shares_the_survey(city):
    off = Chat(city)
    with pytest.raises(SpecError, match=r"share_surveys: \[survey\]"):
        off.explore.records("tours")
    assert "see its records" not in off.about_project()
    share(city)
    assert "see its records" in off.about_project(), "it counts at once"


@pytest.mark.slow
@pytest.mark.xdist_group("records")
def test_records_of_a_shared_survey_have_no_id_and_no_zone(city):
    share(city)
    chat = Chat(city)
    said, count, survey = chat.explore.records("tours")
    head, *records = rows(said)
    assert (count, survey, len(records)) == (50, "survey", 50)
    assert "said" in head and "person.household.income_k" not in head
    assert not [c for c in head if "zone" in c or c.endswith("_id") or c in ("origin", "destination")]
    assert "share_surveys: [survey]" in said and "company behind your AI assistant" in said

    older, count, _ = chat.explore.records("tours", columns=["said", "person.age"], where="person.age > 60")
    assert count <= shared_surveys.MOST and all(int(age) > 60 for _, age in rows(older)[1:])
    for column in ("tour_id", "destination", "person.household_id", "person.household.home_zone_id"):
        with pytest.raises(SpecError, match="no id and no zone"):
            chat.explore.records("tours", columns=[column])
        with pytest.raises(SpecError, match="no id and no zone|names one place, one person"):
            chat.explore.records("tours", where=f"{column} == 1")
    with pytest.raises(SpecError, match="no table 'zones'"):
        chat.explore.records("zones")


def test_a_formula_hands_on_an_id_or_a_zone_and_not_what_it_only_tests():
    decl = cg.Project(ProjectDecl.load(BRISBANE / "survey"), build=False).declarations
    places = shared_surveys.located(decl)
    assert places >= {"tour_origin", "station", "point_person", "first_work_zone", "work_zone_today", "dropped_at"}
    assert not places & {"age", "hhsize", "tour_mode", "auto_ownership", "distance_to_work", "start", "km", "minutes"}


def test_a_survey_is_open_only_with_the_very_tables_that_were_let_out(tmp_path):
    project, survey = tmp_path / "project", tmp_path / "survey"
    for folder in (project, survey):
        folder.mkdir()
    (project / "project.yaml").write_text("name: project\nrun: []\n")
    (survey / "project.yaml").write_text("name: survey\nextends: ../project\ninputs:\n  tours: tours.csv\n")
    (survey / "inputs").mkdir()
    table = survey / "inputs" / "tours.csv"
    table.write_text("tour_id,mode\n1,bus\n")
    shares = shared_surveys.Shares(project)
    assert shares.why(survey) == ""

    said = {"credit": "the survey of X, CC BY 4.0", "asks": "Name nobody."}
    said["tables"] = {"tours.csv": hashlib.sha256(table.read_bytes()).hexdigest()}
    (table.parent / shared_surveys.MARK).write_text(yaml.safe_dump(said))
    assert shares.why(survey) == "They are open data: the survey of X, CC BY 4.0. Name nobody."

    table.write_text("tour_id,mode\n1,car\n")  # another table in its place
    assert shares.why(survey) == ""
    with (survey / "project.yaml").open("a", encoding="utf-8") as its:
        its.write("ai_chat: {share_surveys: [survey]}\n")
    assert shares.why(survey) == "", "the project says what is shared, not the survey"
    share(project)
    assert "share_surveys: [survey]" in shares.why(survey)


def test_the_person_is_told_what_they_share_when_they_connect(tmp_path):
    said = setup(tmp_path, shared={"survey": "The person shares them."}, unknown=["surve"])
    assert "records of the survey survey" in said and "records of surve, and no survey has that name" in said
    assert "company behind your AI assistant" in said
