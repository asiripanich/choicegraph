"""New defaults: what the list of changes counts from, by the change log (core/editing/new_defaults.py, ui/new_defaults.py)."""

# ruff: noqa: F401, F811
import json
import shutil
from pathlib import Path

import pytest

from choicegraph.core.editing import change_log, new_defaults
from choicegraph.ui import change_history
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from citydata import child_of, copy_city
from logdata import COSTS, CSV_OF_CITY, held, post, put, root

CHANGED = """method: eet
seed: 7
coefficients:
  tour_mode: {"mu[pt]": 0.65, "mu[auto]": 0.75}
"""


def listed(ws: Workspace) -> dict[str, tuple]:
    return {i["id"]: (i["name"], i["at"], i["was"], i["now"]) for g in ws.changes()["groups"] for i in g["items"]}


def without_ids(ws: Workspace) -> list[tuple]:
    return sorted(listed(ws).values(), key=str)


@pytest.fixture(params=["a starter", "its own files"])
def project(request, tmp_path):
    """A project with changes of every kind since its log began."""
    folder = tmp_path / "mine"
    if request.param == "a starter":
        child_of(copy_city(tmp_path / "city"), folder)
        change_log.of(folder).look()
        with (folder / "project.yaml").open("a") as f:
            f.write(CHANGED)
        (folder / "constants.yaml").write_text("fare: 21\n")
    else:
        copy_city(folder)
        change_log.of(folder).look()
        text = (folder / "project.yaml").read_text()
        (folder / "project.yaml").write_text(text.replace("seed: 42", "seed: 7") + "method: eet\n")
        put(folder, CSV_OF_CITY, "mu,pt,0.6", "mu,pt,0.65")
    return folder


def defaults(app: Answers, **body) -> dict:
    return post(app, "defaults", body)


def test_all_changes_become_defaults_and_the_list_starts_again_also_after_a_restart(project):
    app = Answers(Workspace(project))
    had, files = without_ids(app.workspace), held(project)
    assert len(had) > 2
    out = defaults(app, name="Fuel of 2026")
    base = out["changes"]["base"]
    assert not out["changes"]["total"] and base["mark"] == out["made"] and base["name"] == "Fuel of 2026"
    assert held(project) == files
    post(app, "edit", {"file": "project.yaml", "op": "set_key", "path": ["seed"], "value": "11", "was": 7})
    for ws in (app.workspace, Workspace(project)):
        assert [v[2:] for v in without_ids(ws)] == [("7", "11")]
    app = Answers(Workspace(project))
    post(app, "undo", {"all": True})
    assert held(project) == files and not app.workspace.changes()["total"]
    (entry,) = [e for e in change_log.of(project).entries() if "mark" in e.said]
    assert len(entry.changes) >= len(had) and "files" not in entry.said["mark"]
    out = defaults(app, undo=entry.id)
    assert (
        without_ids(app.workspace) == had == without_ids(Workspace(project)) and out["changes"]["base"]["mark"] is None
    )


def test_some_changes_become_defaults_and_the_others_stay_with_their_old_value(project):
    app = Answers(Workspace(project))
    files = held(project)
    while left := listed(app.workspace):
        some = list(left)[len(left) // 2 :]  # constants.yaml, which is new, stays to the last
        also = defaults(app, items=some, dry=True)["also"]
        out = defaults(app, items=some, also=also)
        stay = sorted((v for k, v in left.items() if k not in (*some, *also)), key=str)
        assert without_ids(app.workspace) == stay == without_ids(Workspace(project)) and held(project) == files
        assert out["changes"]["base"]["mark"] == out["made"]
    post(
        app, "edit", {"file": "project.yaml", "op": "set_key", "path": ["method"], "value": "monte_carlo", "was": "eet"}
    )
    post(app, "undo", {"all": True})
    assert held(project) == files


def test_a_step_goes_with_the_settings_that_need_it(tmp_path):
    """One without the other would not load, so the question names what else it takes."""
    root = copy_city(tmp_path / "city")
    app = Answers(Workspace(root))
    change_log.of(root).look()
    spec = (root / "packages/travel/models/tour_mode.yaml").read_text()
    new = spec.replace("  - p.b_pass * transit_pass\n", "  - p.b_new * transit_pass\n")
    assert new != spec
    (root / "packages/travel/models/tour_mode.yaml").write_text(new)
    put(root, CSV_OF_CITY, "mu,pt,0.6", "b_new,,1,,,,,,,,\nmu,pt,0.65")
    ids = {v[0]: k for k, v in listed(app.workspace).items()}
    term = next(k for n, k in ids.items() if n.startswith("term"))
    also = defaults(app, items=[term], dry=True)["also"]
    assert ids["b_new"] in also
    status, why = app.to_order("defaults", {"items": [term]})
    assert status == 409 and "need others" in why
    files = held(root)
    assert (
        defaults(app, items=[term], also=also)["changes"]["total"] == len(ids) - 1 - len(also) and held(root) == files
    )
    status, why = app.to_order("defaults", {"items": ["gone"]})
    assert status == 409 and "read again" in why


def test_the_defaults_of_two_people_count_both_after_git_brings_them_together(tmp_path):
    ana = child_of(copy_city(tmp_path / "city"), tmp_path / "ana")
    log = change_log.of(ana)
    (ana / "project.yaml").write_text("extends: ../city\n\nseed: 7\n\n\n\nmethod: monte_carlo\n")
    log.look()
    shutil.copytree(ana, tmp_path / "ben")
    for who, was, now in (("ana", "seed: 7", "seed: 8"), ("ben", "method: monte_carlo", "method: eet")):
        put(tmp_path / who, "project.yaml", was, now)
        defaults(Answers(Workspace(tmp_path / who)), name=who)
    put(ana, "project.yaml", "method: monte_carlo", "method: eet")  # as Git merges them
    ours, theirs = (sorted((tmp_path / who / "history").glob("*.jsonl")) for who in ("ana", "ben"))
    lines = [line for f in (*ours, *theirs) for line in f.read_text().splitlines()]
    ours[0].write_text("\n".join(dict.fromkeys(lines)) + "\n")
    change_log.of(ana).look()
    ws = Workspace(ana)
    assert not without_ids(ws) and ws.base and ws.base.mark and ws.base.mark.note in ("ana", "ben")


def test_a_copy_that_the_defaults_have_stays_and_comes_back(tmp_path):
    """One that equals the starter's file is else taken away, and one that went by going back in the log is a change."""
    root = child_of(copy_city(tmp_path / "city"), tmp_path / "mine")
    log = change_log.of(root)
    log.look()
    (root / CSV_OF_CITY).parent.mkdir(parents=True)
    text = (tmp_path / "city" / CSV_OF_CITY).read_text()
    (root / CSV_OF_CITY).write_text(text.replace("mu,pt,0.6", "mu,pt,0.65"))
    app = Answers(Workspace(root))
    defaults(app)
    (root / CSV_OF_CITY).write_text(text)
    assert [v[2:] for v in without_ids(app.workspace)] == [("0.65", "0.6")]
    assert not change_history.needless(app.workspace, [root / CSV_OF_CITY])
    (root / CSV_OF_CITY).unlink()
    for ws in (app.workspace, Workspace(root)):
        assert [v[2:] for v in without_ids(ws)] == [("0.65", "0.6")]
    post(app, "undo", {"all": True})
    assert "mu,pt,0.65" in (root / CSV_OF_CITY).read_text() and not without_ids(app.workspace)


def test_the_history_of_one_page_and_what_differs_from_the_start(project):
    app = Answers(Workspace(project))
    defaults(app, name="mine")

    def ask(route: str, **query) -> dict:
        status, text = app.to_question(route, query)
        assert status == 200, text
        return json.loads(text)

    rows = ask("log")["rows"]
    assert (rows[0]["title"], rows[0]["note"], rows[0]["point"]) == ("New defaults", "mine", True)
    of = {c["of"] for r in ask("log", on="page:simulation")["rows"] for c in r["changes"]}
    assert of == {"Choice simulation"}
    of = {c["name"].split("[")[0] for r in ask("log", on="travel.tour_mode")["rows"] for c in r["changes"]}
    assert of == {"mu"}
    assert {c["name"] for c in ask("defaults/start", on="page:simulation")["changes"]} == {
        "Random seed",
        "How a choice is made",
    }
    assert [c["now"] for c in ask("defaults/start", q="seed")["changes"]] == ["7"]


def test_a_file_of_constants_that_went_is_as_many_changes_as_it_had(project):
    """Also after the whole project went back to before it was there."""
    (project / "constants.yaml").write_text("fare: 21  # of 2026\ntoll: 3\n")
    app = Answers(Workspace(project))
    defaults(app)
    files = held(project)
    (project / "constants.yaml").unlink()
    gone = {v[0]: k for k, v in listed(app.workspace).items()}
    assert set(gone) == {"fare", "toll"}
    post(app, "undo", {"items": [gone["fare"]]})
    assert "fare: 21" in held(project)["constants.yaml"] and [v[0] for v in listed(app.workspace).values()] == ["toll"]
    post(app, "undo", {"all": True})
    assert held(project) == files


def test_the_log_says_which_defaults_count_and_finds_words_in_names_and_values(project):
    app = Answers(Workspace(project))

    def rows(**query) -> list[dict]:
        return json.loads(app.to_question("log", query)[1])["rows"]

    first = defaults(app, items=list(listed(app.workspace))[:1], name="Agreed")["made"]
    last = defaults(app)["made"]
    assert [(r["id"], r["counts"]) for r in rows() if r["title"] == "New defaults"] == [(last, True), (first, False)]
    defaults(app, undo=last)
    assert [(r["id"], r["counts"], r["undone"]) for r in rows() if r["title"] == "New defaults"] == [
        (last, False, True),
        (first, True, False),
    ]
    assert rows(q="tour mode 0.65") and rows(q="agreed") and not rows(q="tour mode 0.66")


@pytest.mark.parametrize("log", ["began before", "begins in the middle"])
def test_a_file_that_somebody_is_in_the_middle_of_is_counted_once_it_reads(tmp_path, log):
    root = copy_city(tmp_path / "mine")
    file = root / "project.yaml"
    whole = file.read_text()
    if log == "began before":
        change_log.of(root).look()
    file.write_text(whole + "save: {margin\n")
    change_log.of(root).look()  # as a run or an edit in the app does
    ws = Workspace(root)
    assert not ws.changes()["total"]
    for text, total in ((whole, 0), (whole.replace("seed: 42", "seed: 7"), 1)):
        file.write_text(text)
        assert change_log.notice(root)  # as the app does, which looks at the files now and then
        assert ws.changes()["total"] == Workspace(root).changes()["total"] == total


def test_a_change_that_another_thread_logs_in_the_middle_does_no_harm(tmp_path, monkeypatch):
    """The app reads the project for several requests at once, and each may log what was changed by hand."""
    copy_city(folder := tmp_path / "mine")
    log = change_log.of(folder)
    log.look()

    def then_changed(read):
        def reads():
            out = read()
            monkeypatch.undo()
            with (folder / "project.yaml").open("a") as f:
                f.write("method: eet\n")
            log.look()
            return out

        return reads

    for name in ("entries", "last"):
        monkeypatch.setattr(log, name, then_changed(getattr(log, name)))
    base = new_defaults.counted(log)
    assert base is not None and base.mark is None
