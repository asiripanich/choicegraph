"""A run in blocks where persons link to persons of other households (persons.friend): it is the run of one piece while
nothing that a share of the households works out reads through the link, and is refused before the first step otherwise."""

import polars as pl
import pytest

from blockdata import plan_of, shadow_with_tours, whole_run
from choicegraph.core.launch import RunRequest
from choicegraph.core.lint.graph import describe
from choicegraph.core.packages.depends import node_id
from choicegraph.core.parallel import blocks
from choicegraph.core.parallel.phase_work import _refuse_crossing
from choicegraph.core.project import Project, load
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.world.layout import Layout
from choicegraph.errors import DataError

FRIENDS = """    k = persons["person_id"]
    world.link("persons.friend", k, (k + 36) % 1000 + 1)
"""
LINK = ("persons", "friend")
SUMMARY = "  of_friends: {from: persons, by: [seg], value: friend_seg, stat: mean}\n"
# who reads what a friend is -> the file, what is in it, and what is there instead
READERS = {
    "a spec": ("models/commute_mode.yaml", "chooser.seg", "friend.seg"),
    "a derived column": ("models/commute_mode.yaml", "chooser.seg", "chooser.friend_seg"),
    "a formula": (
        "models/commute_mode.yaml",
        "utilities:",
        "prepare:\n  derived: {f: person.friend.seg * 2}\nutilities:",
    ),
    "python": ("steps.py", 'p["person_id"]) < 0.6', 'p["friend_seg"]) < 0.6'),
    "a filter": ("models/commute_mode.yaml", "utilities:", "filter: friend.seg\nutilities:"),
    "a count": ("models/commute_mode.yaml", "chooser.seg", "person.n_fans"),
    "the shared phase": (
        "models/workplace_location.yaml",
        "p.pull * dest.pull",
        "p.pull * dest.pull * chooser.friend_seg",
    ),
    "nobody": ("steps.py", "(step):\n", '(step):\n    """No friend is read here."""\n'),
    # the id alone, which the person's own row holds
    "a spec, the id": ("models/commute_mode.yaml", "chooser.seg", "chooser.seg * (person.friend > 500)"),
    "a filter, the id": ("models/commute_mode.yaml", "utilities:", "filter: person.has_friend\nutilities:"),
    "python, the id": ("steps.py", 'step.draw("period", p["person_id"])', 'step.draw("period", p["friend"])'),
}
GO_ON = ("nobody", "the shared phase", "a spec, the id", "a filter, the id", "python, the id")
PERSONS = """    derived: {friend_seg: friend.seg, has_friend: 1 - isnull(friend), n_fans: count(fans)}
"""


def with_friends(path, reader: str):
    """Persons who each have a friend in another household, and choose a workplace and a mode; who reads of the friend."""
    project = shadow_with_tours(path, "ctramp")
    work = project / "packages/work"
    for file, old, new in [
        READERS[reader],
        (
            "entities.yaml",
            "      household: {to: households}\n",
            "      household: {to: households}\n      friend: {to: persons, back: fans}\n",
        ),
        ("entities.yaml", "    attrs: [seg]\n", "    attrs: [seg]\n" + PERSONS),
        ("entities.yaml", "derived: {seg: person.seg}", "derived: {seg: person.seg, friend_seg: person.friend.seg}"),
    ]:
        text = (work / file).read_text()
        assert old in text
        (work / file).write_text(text.replace(old, new, 1))
    with open(work / "models/summaries.yaml", "a") as f:
        f.write(SUMMARY)
    data = (project / "data.py").read_text()  # which makes everyone, whatever share of them the process holds
    (project / "data.py").write_text(data.replace('hh = world.sample("households", hh, households)', "") + FRIENDS)
    return project


@pytest.mark.parametrize("reader", READERS)
def test_a_step_of_the_blocks_that_reads_of_a_friend_stops_the_run_before_its_first_step(tmp_path, capsys, reader):
    """One whose Python names the link alone is noted."""
    project = with_friends(tmp_path, reader)
    plan = plan_of(project)
    assert not plan.problems
    opened = Project(ProjectDecl.load(project), graph=plan.graph)
    for n in (1, 3):
        if n == 1 or reader in GO_ON:
            _refuse_crossing(opened, plan, n)
            says = (
                "note: the code of work.make_tours names persons.friend, which leads to a row that another block holds"
            )
            assert (says in capsys.readouterr().out) == (n == 3 and reader == "python, the id")
            continue
        step = "make_tours" if reader == "python" else "commute_mode"
        says = rf"^work.{step} reads through persons.friend, which leads to a row that another block holds, in \d+ rows, e\.g\. "
        with pytest.raises(
            DataError, match=says + r"person_id \d+, .* --blocks 1, which holds every household in memory"
        ):
            _refuse_crossing(opened, plan, n)


@pytest.mark.parametrize(
    "code, goes",
    [
        ('step.world.snapshot().formula("persons", "friend.seg > 1")', True),
        ('p.select("friend_seg")', True),
        ('p["friend"].is_not_null()', False),
        (
            'step.world.add_rows("tours", p.select(tour_id="person_id"), {"person": p["person_id"], "rider": friend})',
            False,
        ),
        ('np.where(p["seg"] > 1, "friend", "shop")', False),
        (
            'p.join(q, left_on="friend", right_on="person_id")',
            False,
        ),  # finds no friend of another block: the note says so
    ],
)
def test_python_goes_by_a_link_when_it_has_a_path_through_it(tmp_path, code, goes):
    """The ids alone, which it may only carry or test, are noted."""
    work = with_friends(tmp_path, "nobody") / "packages/work"
    head = "import numpy as np\nimport polars as pl\n\n\ndef make_tours(step):\n"
    lines = ['p = q = step.table("persons")', 'friend = p["friend"].to_numpy()', code]
    (work / "steps.py").write_text(head + "".join(f"    {line}\n" for line in lines))
    graph = describe(tmp_path, None, None)
    step = next(t for t in graph.touched if t.step == node_id("work", 1))
    assert not graph.problems and step.links is not None
    assert (LINK in step.links, LINK in step.named) == (goes, not goes)


@pytest.mark.slow
@pytest.mark.parametrize(
    "reader, blocks_at_once",
    [
        ("nobody", (3, 1)),
        ("the shared phase", (3, 1)),
        ("a spec, the id", (4, 2)),
        ("a filter, the id", (3, 1)),
        ("python, the id", (3, 1)),
    ],
)
def test_a_link_to_another_household_that_no_block_reads_changes_nothing(tmp_path, reader, blocks_at_once):
    """A summary that reads it is left to the combine phase, and the tables keep the link."""
    project = with_friends(tmp_path / "project", reader)
    one = whole_run(project, tmp_path / "one")
    blocks.run(RunRequest(project, quiet=True), plan_of(project), *blocks_at_once, out=tmp_path / "many")
    many = load(tmp_path / "many")
    a, b = (run.log.choices().sort("model", "key").drop("run") for run in (one, many))
    assert a.height and a.equals(b)
    a, b = (run.view("persons").sort("person_id") for run in (one, many))
    assert a["friend"].null_count() == 0 and a["friend"].equals(b["friend"])
    a, b = (pl.read_csv(Layout(tmp_path / run).outputs / "work/summaries/of_friends.csv") for run in ("one", "many"))
    assert a["count"].sum() == 1000 and a.equals(b)


@pytest.mark.slow
def test_a_step_of_the_shared_phase_that_reads_of_a_friend_stops_it_on_two_processes(tmp_path):
    project = with_friends(tmp_path / "project", "the shared phase")
    says = "work.workplace_location reads through persons.friend, which leads to a row that another process holds"
    with pytest.raises(Exception, match=says):
        blocks.run(RunRequest(project, quiet=True), plan_of(project), 4, 2, out=tmp_path / "many")
