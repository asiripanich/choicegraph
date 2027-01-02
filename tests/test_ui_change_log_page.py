"""Going back by the change log: what comes back, what is refused, and the page that shows it (ui/change_log_page.py)."""

# ruff: noqa: F401, F811
import json
from pathlib import Path

import pytest

from choicegraph.core.editing import change_log, go_back
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from citydata import copy_city
from logdata import COSTS, CSV_OF_CITY, held, post, put, root

WIDE = "name,index,work,school\nivt,,1,2\nfare,,3,4\n"


def last(root: Path) -> str:
    one = change_log.of(root).look()
    assert one
    return one


def alone(root: Path, one: str) -> go_back.Back:
    log = change_log.of(root)
    return go_back.one(log, next(e for e in log.entries() if e.id == one), log.now())


def write(root: Path, found: go_back.Back) -> None:
    log = change_log.of(root)
    assert found.state is not None, found.why
    for c in go_back.changes(root, log.now(), found.state):
        if c.after is None:
            c.path.unlink()
        else:
            c.path.write_bytes(c.after.encode())


def test_the_whole_project_goes_back_to_before_any_entry_and_to_a_point(root):
    last(root)
    then, ids = [held(root)], []
    for act in (
        lambda: put(root, COSTS, "a,,1", "a,,7"),
        lambda: (root / "constants.yaml").write_text("fare: 1\n"),
        lambda: [put(root, COSTS, "b,work,2\n", ""), (root / "constants.yaml").unlink()],
    ):
        act()
        ids.append(last(root))
        then.append(held(root))
    log = change_log.of(root)
    for k, one in enumerate(ids):
        entry = next(e for e in log.entries() if e.id == one)
        write(root, go_back.whole(log, entry, log.now()))
        assert held(root) == then[k]
    write(root, go_back.whole(log, log.entries()[0], log.now()))
    assert held(root) == then[0] and go_back.is_point(log.entries()[0])


def test_one_change_goes_back_and_what_was_changed_since_stays(root):
    last(root)
    put(root, COSTS, "a,,1", "a,,7")
    first = last(root)
    put(root, COSTS, "b,work,2", "b,work,9")  # the line below
    put(root, COSTS, "a,,7", "a,,8")  # and the same value again
    last(root)
    write(root, alone(root, first))
    assert "a,,1\nb,work,9\n" in held(root)[COSTS]


def test_one_change_is_refused_where_another_stands_in_its_line(root):
    (root / COSTS).write_text(WIDE)
    last(root)
    put(root, COSTS, "ivt,,1,2", "ivt,,5,2")
    first = last(root)
    put(root, COSTS, "ivt,,5,2", "ivt,,5,6")
    last(root)
    found = alone(root, first)
    assert found.state is None and "ivt was changed since" in found.why and COSTS in found.why


def test_one_change_of_a_yaml_file_goes_back_beside_another(root):
    (root / "constants.yaml").write_text("fare: 1\ntoll: 2\n")
    last(root)
    put(root, "constants.yaml", "fare: 1", "fare: 5  # of 2026")
    first = last(root)
    put(root, "constants.yaml", "toll: 2", "toll: 3")
    last(root)
    write(root, alone(root, first))
    assert held(root)["constants.yaml"] == "fare: 1\ntoll: 3\n"


def test_a_file_that_is_gone_since_or_too_large_does_not_go_back(root):
    last(root)
    put(root, COSTS, "a,,1", "a,,7")
    first = last(root)
    (root / COSTS).unlink()
    gone = last(root)
    assert "was deleted since" in alone(root, first).why
    write(root, alone(root, gone))
    assert "a,,7" in held(root)[COSTS]
    big = "x = 1\n" * 200_000
    (root / "packages/p/big.py").write_text(big)
    large = last(root)
    (root / "packages/p/big.py").write_text(big + "y = 2\n")
    larger = last(root)
    assert "over a megabyte" in alone(root, larger).why
    log = change_log.of(root)
    entry = next(e for e in log.entries() if e.id == larger)
    found = go_back.whole(log, entry, log.now())
    assert found.stays == ["packages/p/big.py"] and found.state == log.now()
    assert "over a megabyte" in alone(root, large).why  # which would delete what the log can't bring back
    found = go_back.whole(log, log.entries()[0], log.now())
    assert found.stays == ["packages/p/big.py"] and "packages/p/big.py" in found.state


@pytest.fixture
def city(tmp_path):
    return copy_city(tmp_path / "city")


def ask(answers: Answers, **query) -> dict:
    status, text = answers.to_question("log", query)
    assert status == 200, text
    return json.loads(text)


def seed(answers: Answers, was: int, now: str) -> None:
    post(answers, "edit", {"file": "project.yaml", "op": "set_key", "path": ["seed"], "value": now, "was": was})


def test_the_page_lists_the_entries_and_goes_back_with_one_more(city):
    answers = Answers(Workspace(city))
    ask(answers)
    before = held(city)
    seed(answers, 42, "7")
    put(city, CSV_OF_CITY, "b_cost,", "b_price,")
    put(city, CSV_OF_CITY, "b_price,", "b_cost,")
    seed(answers, 7, "8")
    page = ask(answers)
    assert [r["how"] for r in page["rows"]] == ["in the app", "in the app", "log begins"]
    change = page["rows"][0]["changes"][0]
    assert (change["of"], change["name"], change["was"], change["now"]) == (
        "Choice simulation",
        "Random seed",
        "7",
        "8",
    )
    assert [r["back"] for r in page["rows"]] == [True, True, True]
    assert len(ask(answers, q="random SEED")["rows"]) == 2 and not ask(answers, q="nothing")["rows"]
    assert ask(answers, n="1")["older"] and not ask(answers, who="nobody")["rows"]

    first = page["rows"][1]["id"]
    would = json.loads(answers.to_order("log/back", {"id": first, "dry": True})[1])
    assert [(c["was"], c["now"]) for c in would["whole"]["changes"]] == [("8", "42")] and "one" not in would
    status, text = answers.to_order("log/back", {"id": first, "one": True, "head": "another"})
    assert status == 409 and "changed since" in text
    done = post(answers, "log/back", {"id": first, "head": would["head"]})
    assert held(city) == before
    rows = ask(answers)["rows"]
    assert (
        rows[0]["id"] == done["entry"]
        and rows[0]["how"] == "went back"
        and rows[0]["to"]["at"] == page["rows"][1]["at"]
    )
    again = post(answers, "log/back", {"id": done["entry"], "head": done["entry"]})  # Undo
    assert "seed: 8" in held(city)["project.yaml"] and again["entry"] != done["entry"]


def test_a_result_that_would_not_load_is_refused_and_nothing_is_logged(city):
    answers = Answers(Workspace(city))
    ask(answers)
    text = (city / "project.yaml").read_text()
    (city / "project.yaml").write_text("run: [nowhere]\n")
    ask(answers)
    (city / "project.yaml").write_text(text)
    newest = ask(answers)["rows"][0]["id"]
    would = json.loads(answers.to_order("log/back", {"id": newest, "dry": True})[1])
    status, why = answers.to_order("log/back", {"id": newest, "head": would["head"]})
    assert status == 409 and "would not load" in why
    assert (city / "project.yaml").read_text() == text and ask(answers)["rows"][0]["id"] == newest


@pytest.mark.slow  # it reads the whole MTC starter
def test_what_the_project_said_nothing_of_shows_the_starters_value(tmp_path):
    project = tmp_path / "mine"
    project.mkdir()
    (project / "project.yaml").write_text("extends: activitysim/mtc\n")
    last(project)
    said = """extends: activitysim/mtc
seed: 7
steps:
  workplace_location: {shadow_pricing: null}
  write_trip_matrices: null
coefficients:
  tour_mode_choice: {"coef_ivt[work]": -0.02}
"""
    (project / "project.yaml").write_text(said)
    (project / "constants.yaml").write_text("costPerMile: 21\n")
    change = {c["name"]: (c["of"], c["was"], c["now"]) for c in ask(Answers(Workspace(project)))["rows"][0]["changes"]}
    assert change["Random seed"] == ("Choice simulation", "0", "7")
    assert change["costPerMile"] == ("Constants and options", "18.29", "21")
    assert change["shadow_pricing"] == ("workplace_location", None, "off")
    assert change["coef_ivt[work]"] == ("tour_mode_choice", "-0.0134", "-0.02")
    assert change["the step"] == ("write_trip_matrices", None, "taken out")
