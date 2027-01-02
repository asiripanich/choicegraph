"""The change log of a project (core/editing/change_log.py): what is logged, and that the settings of any entry come back exactly."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import choicegraph
from choicegraph.core.editing import change_log
from choicegraph.core.saved import runs
from choicegraph.core.settings import calibration
from choicegraph.core.settings.fitted_values import ESTIMATE_MARK
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

PROJECT = "name: region\nrun: [p]\n"
CSV = "name,index,value\na,,1\nb,work,2\nc,,3\nd,,4\ne,,5\nf,,6\n"
COSTS = "packages/p/models/mode.csv"
CSV_OF_CITY = "packages/travel/models/tour_mode.csv"


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(change_log, "who", lambda root: os.environ.get("WHO", "Ana"))
    folder = tmp_path / "ana"
    (folder / "packages/p/models").mkdir(parents=True)
    for rel, text in {"project.yaml": PROJECT, COSTS: CSV, "local.yaml": "cores: 2\n"}.items():
        (folder / rel).write_bytes(text.encode())
    return folder


def put(root: Path, rel: str, was: str, now: str) -> None:
    """Change a file as an editor does."""
    text = (root / rel).read_bytes().decode()
    assert was in text
    (root / rel).write_bytes(text.replace(was, now).encode())


def held(root: Path) -> dict[str, str]:
    """The settings files, as the log has to give them back."""
    files = (p for p in root.rglob("*") if p.suffix in (".yaml", ".csv", ".py") and "history" not in p.parts)
    return {p.relative_to(root).as_posix(): p.read_bytes().decode() for p in files if p.name != "local.yaml"}


def given(root: Path, one: str) -> dict[str, str] | None:
    """The same of an entry, read anew as another program would."""
    state = change_log.ChangeLog(root).state(one)
    return None if state is None else {rel: "\n".join(lines) for rel, lines in state.items()}


def hows(root: Path) -> list[str]:
    return [e.how for e in change_log.ChangeLog(root).entries()]


def test_the_settings_of_every_entry_come_back_to_the_last_character(root):
    log = change_log.of(root)
    then = {log.look(): held(root)}
    assert log.look() in then and hows(root) == [change_log.BEGAN]  # nothing changed, and local.yaml is not in it
    steps = [
        lambda: put(root, COSTS, "b,work,2", "b,work,2.50"),
        lambda: (root / "constants.yaml").write_bytes("# ค่าโดยสาร\nfare: 21".encode()),  # no line end
        lambda: put(root, "constants.yaml", "fare: 21", "fare: 21\n"),
        lambda: [put(root, COSTS, "a,,1\n", ""), put(root, COSTS, "e,,5\n", "e,,5\nx,,9\ny,,9\n"), put(root, "project.yaml", "region", "r  # why")],
        lambda: (root / "constants.yaml").unlink(),
        lambda: (root / "empty.csv").write_bytes(b""),
        lambda: put(root, "project.yaml", "run: [p]\n", "run: [p]\nmethod: eet\ncoefficients:\n  mode:\n    a: 7\n"),
    ]  # fmt: skip
    for step in steps:
        step()
        then[log.look()] = held(root)
    assert len(then) == len(steps) + 1 and all(given(root, one) == texts for one, texts in then.items())
    named = [[(c["of"], c["name"], c.get("at"), c["was"], c["now"]) for c in e.changes] for e in log.entries()]
    assert named[1] == [("mode", "b", "work", "2", "2.50")]
    assert named[2] == [("constants", "fare", None, None, "21")] and named[3] == []
    assert ("mode", "x", None, None, "9") in named[4] and ("project", "name", None, "region", "r") in named[4]
    assert named[-1] == [("project", "method", None, None, "eet"), ("mode", "a", None, None, "7")]


def test_line_ends_are_no_change_and_neither_is_what_is_no_setting_of_this_project(root):
    log = change_log.of(root)
    one = log.look()
    (root / COSTS).write_bytes(b"\xef\xbb\xbf" + CSV.replace("\n", "\r\n").encode())
    (root / "local.yaml").write_text("cores: 4\nruns_dir: mine\n", encoding="utf-8")
    for other in (
        "calibrated/project.yaml",
        "calibrated/packages/p/x.csv",
        "runs/base/config/project.yaml",
        "mine/a/x.yaml",
    ):
        (root / other).parent.mkdir(parents=True, exist_ok=True)
        (root / other).write_text("name: other\n", encoding="utf-8")
    assert log.look() == one


def test_a_file_that_is_not_finished_waits_and_a_line_cut_off_is_passed_over(root):
    log = change_log.of(root)
    one = log.look()
    put(root, "project.yaml", "name: region", "name: {region")
    change_log.notice(root)
    assert log.last() == [one]
    put(root, "project.yaml", "{region", "\n<<<<<<< HEAD\n")
    change_log.notice(root)
    assert log.last() == [one]
    (root / "project.yaml").write_bytes(b"name: two\n")
    (file,) = (root / "history").glob("*.jsonl")
    with file.open("ab") as f:
        f.write(b'{"id": "cut off')
    change_log.notice(root)
    (last,) = log.last()
    assert last != one and given(root, last) == held(root)


def test_a_large_file_is_kept_as_a_fingerprint_and_a_long_paste_is_quick(root, monkeypatch):
    log = change_log.of(root)
    log.look()
    (root / "big.csv").write_text("name,value\n" + "".join(f"n{k},{k}\n" for k in range(20_000)), encoding="utf-8")
    one = log.look()
    (root / "big.csv").write_text("name,value\n" + "".join(f"n{k},{k + 1}\n" for k in range(20_000)), encoding="utf-8")
    two = log.look()
    assert log.entries()[-1].more == 20_000 - change_log.NAMED
    monkeypatch.setattr(change_log, "LARGEST", 1000)
    put(root, "big.csv", "n1,2\n", "n1,3\n")
    three = log.look()
    put(root, "big.csv", "n1,3\n", "n1,4\n")
    assert len({one, two, three, log.look()}) == 4
    assert change_log.ChangeLog(root).state(three)["big.csv"].startswith("sha256:")
    assert len(json.dumps(log.entries()[-1].said)) < 400


def test_who_changes_what_in_code_and_what_was_changed_by_hand_before_it(root):
    change_log.of(root).look()
    put(root, COSTS, "a,,1", "a,,10")
    with change_log.written(root, change_log.APP):
        put(root, COSTS, "b,work,2", "b,work,20")
        with change_log.written(root, change_log.CALIBRATED, note="January"):
            put(root, COSTS, "c,,3", "c,,30")
        change_log.notice(root)
    entries = change_log.ChangeLog(root).entries()
    assert [(e.how, e.note, [c["name"] for c in e.changes]) for e in entries[1:]] == [
        ("by hand", "", ["a"]), ("app", "", ["b"]), ("calibration accepted", "January", ["c"]),
    ]  # fmt: skip


def test_a_log_that_can_not_be_written_stops_nothing(root):
    (root / "history").write_text("a file of that name", encoding="utf-8")
    with change_log.written(root, change_log.APP):
        put(root, COSTS, "a,,1", "a,,10")
    assert change_log.of(root).look() is None


# --------------------------------------------------------------------- two people, and Git
def git(folder: Path, *words: str, ok: bool = True) -> str:
    done = subprocess.run(
        ["git", "-C", str(folder), "-c", "user.name=x", "-c", "user.email=x@example.com", "-c", "commit.gpgsign=false", *words],
        capture_output=True, encoding="utf-8",
    )  # fmt: skip
    assert not ok or done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def commit(folder: Path) -> None:
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "x")


@pytest.fixture
def two(root, tmp_path, monkeypatch):
    """Ana's folder and Ben's copy of it, each with changes of their own that are in Git."""
    if shutil.which("git") is None:
        pytest.skip("no git here")
    git(root, "init", "-q", "-b", "main")
    (root / ".gitignore").write_text("local.yaml\n", encoding="utf-8")
    change_log.of(root).look()
    commit(root)
    ben = tmp_path / "ben"
    git(tmp_path, "clone", "-q", str(root), str(ben))

    def change(folder: Path, person: str, *puts: tuple[str, str]) -> None:
        monkeypatch.setenv("WHO", person)
        for was, now in puts:
            put(folder, COSTS, was, now)
            change_log.of(folder).look()
        commit(folder)

    return root, ben, change


def pull(folder: Path, other: Path, ok: bool = True) -> None:
    git(folder, "pull", "-q", "--no-rebase", "--no-edit", str(other), "main", ok=ok)


def test_two_logs_join_and_both_computers_write_the_same_entry(two, monkeypatch):
    ana, ben, change = two
    change(ana, "Ana", ("a,,1", "a,,10"), ("a,,10", "a,,11"))
    change(ben, "Ben", ("f,,6", "f,,60"))
    before = {one: given(folder, one) for folder in (ana, ben) for one in change_log.ChangeLog(folder).last()}
    pull(ben, ana)
    assert len(change_log.ChangeLog(ben).last()) == 2
    git(ana, "pull", "-q", str(ben), "main")
    joined = {}
    for folder, person in ((ana, "Ana"), (ben, "Ben")):
        monkeypatch.setenv("WHO", person)
        joined[person] = change_log.of(folder).look()
        assert given(folder, joined[person]) == held(folder)
    assert joined["Ana"] == joined["Ben"]
    commit(ana)
    commit(ben)
    pull(ben, ana)
    log = change_log.ChangeLog(ben)
    assert log.last() == [joined["Ana"]] and change_log.of(ben).look() == joined["Ana"]
    assert hows(ben) == ["log begins", "by hand", "by hand", "by hand", "joined"]
    assert log.entries()[-1].changes == []  # each side's change has its own entry
    assert all(given(ben, one) == texts for one, texts in before.items())


def test_a_conflict_that_someone_settled_is_named_in_the_entry_that_joins(two):
    ana, ben, change = two
    change(ana, "Ana", ("c,,3", "c,,30"))
    change(ben, "Ben", ("c,,3", "c,,31"))
    pull(ben, ana, ok=False)
    change_log.notice(ben)  # Git's marks are still in the file
    assert len(change_log.ChangeLog(ben).last()) == 2
    (ben / COSTS).write_bytes(CSV.replace("c,,3", "c,,35").encode())
    change_log.notice(ben)
    (last,) = change_log.ChangeLog(ben).last()
    assert given(ben, last) == held(ben)
    assert [(c["name"], c["now"]) for c in change_log.ChangeLog(ben).entries()[-1].changes] == [("c", "35")]


def test_one_person_on_two_branches_keeps_the_lines_of_both(two):
    ana, _, change = two
    git(ana, "switch", "-qc", "other")
    change(ana, "Ana", ("a,,1", "a,,10"))
    git(ana, "switch", "-q", "main")
    change(ana, "Ana", ("f,,6", "f,,60"))
    git(ana, "merge", "-q", "--no-edit", "other")
    (last,) = [change_log.of(ana).look()]
    assert hows(ana) == ["log begins", "by hand", "by hand", "joined"] and given(ana, last) == held(ana)


def test_two_who_began_a_log_each_and_one_whose_log_is_not_in_git(two, tmp_path):
    ana, ben, change = two
    shutil.rmtree(ana / "history")
    commit(ana)
    pull(ben, ana)
    shutil.rmtree(ben / "history", ignore_errors=True)
    change(ana, "Ana", ("a,,1", "a,,10"))
    change(ben, "Ben", ("f,,6", "f,,60"))
    pull(ben, ana)
    last = change_log.of(ben).look()
    assert hows(ben) == ["log begins", "log begins", "joined"] and given(ben, last) == held(ben)
    # the entry that the last one follows is lost: it is listed, and the log goes on from what it has
    for file in (ben / "history").glob("*.jsonl"):
        kept = [line for line in file.read_text(encoding="utf-8").splitlines() if "log begins" not in line]
        file.write_text("".join(f"{line}\n" for line in kept), encoding="utf-8")
    again = change_log.of(ben).look()
    assert again != last and given(ben, last) is None and given(ben, again) == held(ben)


def test_what_a_copy_of_a_starters_file_changes_is_named_and_not_the_copy(tmp_path, root):
    child = tmp_path / "child"
    child.mkdir()
    (root / "packages/p/package.yaml").write_text("steps: []\n", encoding="utf-8")
    (child / "project.yaml").write_text("extends: ../ana\n", encoding="utf-8")
    log = change_log.of(child)
    log.look()
    (child / COSTS).parent.mkdir(parents=True)
    (child / COSTS).write_text(CSV.replace("a,,1", "a,,10"), encoding="utf-8")
    log.look()
    assert [(c["name"], c["was"], c["now"]) for c in log.entries()[-1].changes] == [("a", "1", "10")]


# --------------------------------------------------------------------- the app, the commands and the runs
def post(answers: Answers, route: str, body: dict) -> dict:
    status, text = answers.to_order(route, body)
    assert status == 200, text
    return json.loads(text)


def test_the_app_logs_each_edit_and_what_was_changed_outside_it_and_a_run_names_the_last(tmp_path):
    city = copy_city(tmp_path / "city")
    answers = Answers(Workspace(city))
    answers.to_question("signature", {})
    assert hows(city) == ["log begins"]
    post(answers, "edit", {"file": "project.yaml", "op": "set_key", "path": ["seed"], "value": "7", "was": 42})
    put(city, CSV_OF_CITY, "b_cost,", "b_cost ,")
    (city / CSV_OF_CITY).write_text((city / CSV_OF_CITY).read_text(encoding="utf-8").replace("b_cost ,", "b_cost,") + "b_new,,1\n", encoding="utf-8")  # fmt: skip
    post(answers, "undo", {"all": True})
    answers.to_question("signature", {})
    log = change_log.ChangeLog(city)
    entries = log.entries()
    assert [e.how for e in entries] == ["log begins", "app", "by hand", "app"]
    assert [(c["name"], c["now"]) for c in entries[1].changes] == [("seed", "7")]
    assert [c["name"] for c in entries[2].changes] == ["b_new"]
    assert choicegraph.run(city, sample=20, quiet=True) is not None
    put(city, "project.yaml", "name:", "description: later\nname:")
    meta = runs.read(city / "runs" / "base")
    assert meta["status"] == "finished" and meta[runs.CHANGE_LOG] == entries[-1].id
    assert log.last() == [entries[-1].id] and change_log.of(city).look() != entries[-1].id


def test_what_a_calibration_found_is_not_logged_until_it_is_accepted(root):
    log = change_log.of(root)
    one = log.look()
    (root / "scenarios").mkdir()
    for name, mark in (("tours", calibration.MARK), ("trips_estimated", ESTIMATE_MARK)):
        (root / f"scenarios/{name}.yaml").write_text(
            f"{mark} {name}\ncoefficients: {{m: {name}_m.csv}}\n", encoding="utf-8"
        )
        (root / f"scenarios/{name}_m.csv").write_text("name,index,value\na,,1\n", encoding="utf-8")
    assert log.look() == one
    (root / "scenarios/dearer.yaml").write_text("description: dearer\n", encoding="utf-8")
    log.look()
    assert [c["of"] for c in log.entries()[-1].changes] == ["scenarios/dearer"]
