"""What the Results screen of `choicegraph ui` asks about runs that each stand beside the run of the scenario that they start from:
every question takes `bases`, and the answer says which households are others (ui.compare_results and ui.network)."""

import json
import shutil

import pytest

import network_runs
from choicegraph.chat.results import told
from choicegraph.ui.answers import Answers
from choicegraph.ui.compare_results import Dashboard, do
from choicegraph.ui.project_view import Workspace
from dashboard_city import edit_meta, make, years

POLICY, OWN = "2050_walks", {"2050_walks": "2050"}
WALKING = {"panel": "tour_mode", "key": '["walk"]'}


@pytest.fixture(scope="module")
def city(tmp_path_factory):
    return years(make(tmp_path_factory.mktemp("bases") / "city"))


@pytest.fixture(scope="module")
def answers(city):
    return Answers(Workspace(city))


def said(answers, route: str, bases: object = None, status: int = 200, **query: str) -> dict:
    """What the app answers of 2050 beside base and of its policy, which is beside base too unless `bases` says so."""
    own = {} if bases is None else {"bases": bases if isinstance(bases, str) else json.dumps(bases)}
    got, text = answers.to_question(route, {"base": "base", "runs": f"2050,{POLICY}", **own, **query})
    assert got == status, text
    return json.loads(text)


def test_every_question_is_about_the_run_that_each_stands_beside(answers):
    view = said(answers, "dashboard", OWN)
    assert [(c["name"], c["beside"]) for c in view["columns"]] == [("2050", "base"), (POLICY, "2050")]
    assert view["other_households"]["says"].startswith("2050 has other households than base, 120 instead of 80.")
    modes = next(panel for panel in view["panels"] if panel["name"] == "tour_mode")["alternatives"]
    walk = next(row for row in modes if row["key"] == ["walk"])
    [point] = said(answers, "dashboard/spread", OWN, **WALKING)["columns"][POLICY]["points"]
    assert point["change"] == walk["changes"][POLICY]["change"] != 0
    for bases, base in ((None, "base"), (OWN, "2050")):
        assert said(answers, "dashboard/map", bases, run=POLICY, **WALKING)["base"] == base
        assert said(answers, "dashboard/gains", bases, run=POLICY)["base"] == base


def test_a_chat_is_told_the_same(answers):
    of_2050, of_policy = (told(answers.dashboard, run).text for run in ("2050", POLICY))
    assert ", beside base (" in of_2050 and "\nNote: 2050 has other households than base, 120 instead of 80." in of_2050
    assert ", beside 2050 (" in of_policy and "Note:" not in of_policy


def test_a_run_is_read_against_the_one_that_it_was_told_to_start_from(city, tmp_path):
    root = shutil.copytree(city, tmp_path / "city")
    shutil.copytree(root / "runs" / "2050", root / "runs" / "last_week")
    edit_meta(root / "runs" / POLICY, base_run="runs/last_week")  # as choicegraph run --base last_week leaves it
    dashboard = Dashboard(Workspace(root))
    assert {run["name"]: run["base_run"] for run in dashboard.runs() if run["base_run"]} == {POLICY: "last_week"}
    assert ", beside last_week (" in told(dashboard, POLICY).text


@pytest.mark.parametrize("wrong", ['["2050"]', '{"2050": 1}', "2050,", "nonsense"])
def test_bases_that_are_no_names_are_refused(answers, wrong):
    error = said(answers, "dashboard", wrong, status=409)["error"]
    assert error == f"bases are the name of a run for each run, not {wrong!r}"


def test_the_tables_are_written_beside_what_each_stands_beside(city, tmp_path):
    root = shutil.copytree(city, tmp_path / "city")
    out = do(Dashboard(Workspace(root)), "save", {"base": "base", "runs": ["2050", POLICY], "bases": OWN})
    assert out == {"saved": ["runs/2050/compare", f"runs/{POLICY}/compare"]}
    bases = [json.loads((root / folder / "compare.json").read_text())["base"] for folder in out["saved"]]
    assert bases == ["base", "2050"]


def test_the_roads_say_whose_households_are_others(city, tmp_path):
    root = shutil.copytree(city, tmp_path / "city")
    for name, scale in {"base": 1, "2050": 2, POLICY: 3}.items():
        network_runs.assigned(root / "runs" / name, scale)
    network_runs.places(root)
    answers = Answers(Workspace(root))
    its = said(answers, "network", run="2050")
    assert its["households"].startswith("2050 has other households than base, 120 instead of 80.")
    its = said(answers, "network", base="2050", run=POLICY)
    assert (its["base"], its["run"], its["households"], its["refused"]) == ("2050", POLICY, "", "")
    assert said(answers, "network")["households"] == ""  # the base alone
