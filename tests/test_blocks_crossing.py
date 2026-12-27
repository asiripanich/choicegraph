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
def test_a_step_of_the_blocks_that_reads_of_a_friend_stops_the_run_before_its_first_step(tmp_path, reader):
    project = with_friends(tmp_path, reader)
    plan = plan_of(project)
    assert not plan.problems
    opened = Project(ProjectDecl.load(project), graph=plan.graph)
    for n in (1, 3):
        if n == 1 or reader in GO_ON:
            _refuse_crossing(opened, plan, n)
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
        ('step.world.snapshot().formula("tours", "person.friend.seg")', True),
        ('step.world.snapshot().path_values("tours", tours, ["person.friend_seg"])', True),
        ('p["friend"].is_not_null()', False),
        ('step.world.add_rows("tours", p.select(tour_id="person_id"), {"rider": p["friend"]})', False),
        ('np.where(p["seg"] > 1, "friend", "shop")', False),
        (
            'p.join(q, left_on="friend", right_on="person_id")',
            False,
        ),  # finds no friend of another block, as the note says
        ('step.world.snapshot().formula("persons", "count(fans)")', False),
        ('p.rename({"seg": "fans"})', None),  # a name of the step's own
        ('pl.read_csv(step.file("friend.csv"))', False),
        ('step.log.choices("commute_mode").join(p.select(key="friend"), on="key")', False),
    ],
)
def test_python_goes_by_a_link_when_it_has_a_path_through_it(tmp_path, code, goes):
    """The ids alone, which it may only carry or test, are noted. goes: None for neither."""
    reads = "tours" if "person." in code else "persons"  # the table that the path starts from, alone
    work = with_friends(tmp_path, "nobody") / "packages/work"
    head = "import numpy as np\nimport polars as pl\n\n\ndef make_tours(step):\n"
    (work / "steps.py").write_text(f"{head}    p = q = tours = step.table({reads!r})\n    {code}\n")
    steps = (work / "package.yaml").read_text()
    if "step.log" in code:
        steps = steps.replace("reads: [persons]", "reads: [persons, log]")
    (work / "package.yaml").write_text(steps.replace("reads: [persons]", f"reads: [{reads}]"))
    graph = describe(tmp_path, None, None)
    step = next(t for t in graph.touched if t.step == node_id("work", 1))
    assert not graph.problems and step.links is not None
    assert (LINK in step.links, LINK in step.named) == (goes is True, goes is False)


@pytest.mark.parametrize(
    "code, goes",
    [
        ('step.other_step("commute_mode")', False),
        ('step.other_step("workplace_location")', True),
        ('step.other_step("work.workplace_location")', True),
        ("step.other_step(which)", True),  # it does not say which
        ('step.other_step(step.options["mode"])', False),
        ('[step.other_step(name) for name in step.options["all"]]', True),
        ('step.other_step({"to work": "commute_mode"}["to work"])', False),
        ('step.sandbox().model("workplace_location")', False),  # of persons that it makes up
    ],
)
def test_a_step_that_runs_the_model_of_another_goes_by_the_links_of_that_one(tmp_path, code, goes):
    work = with_friends(tmp_path, "the shared phase") / "packages/work"
    with open(work / "steps.py", "a") as f:
        f.write(f"\n\ndef again(step, which=None):\n    {code}\n")
    given = "{mode: commute_mode}" if "mode" in code else "{all: [commute_mode, workplace_location]}"
    with open(work / "package.yaml", "a") as f:
        f.write(f"  - python: steps.again\n    reads: [persons, tours]\n    writes: []\n    with: {given}\n")
    graph = describe(tmp_path, None, None)
    assert not graph.problems
    assert (LINK in graph.touched[-1].links) == goes


@pytest.mark.parametrize(
    "settings, goes, named",
    [
        ("tables: {persons: {columns: [person_id, friend, seg], only: true}}", (), ()),  # the ids of the rows it writes
        ("tables: {persons: {columns: [person_id, {theirs: friend.household}], only: true}}", ("persons",), ()),
        # a path or a logsum does not make the step work out friend_seg, which it does not list
        ("tables: {tours: {columns: [tour_id, {household_id: person.household}], only: true}}", (), ()),
        ("tables: {persons: {columns: [person_id, {ls: logsum(commute_mode)}], only: true}}", (), ()),
        ("tables: {persons: {}}", ("persons",), ()),  # with friend_seg, as every column is written
        # the path is of the persons: the tours have a link of that name too
        (
            "tables: {persons: {columns: [{theirs: friend.household}], only: true}, tours: {columns: [friend], only: true}}",
            ("persons",),
            (),
        ),
    ],
)
def test_the_final_tables_may_list_the_id_of_a_link(tmp_path, settings, goes, named):
    work = with_friends(tmp_path, "nobody") / "packages/work"
    entities = (work / "entities.yaml").read_text()
    old = "person: {to: persons}"
    assert old in entities
    (work / "entities.yaml").write_text(entities.replace(old, f"{old}, friend: {{to: persons}}"))
    with open(work / "package.yaml", "a") as f:
        f.write(f"  - use: activitysim.write_tables\n    with: {{{settings}}}\n")
    graph = describe(tmp_path, None, None)
    assert not graph.problems
    links = {(table, "friend") for table in goes}
    assert graph.touched[-1].links - {("tours", "person")} == links and graph.touched[-1].named == set(named)


def test_a_word_in_the_settings_of_a_step_is_no_link_of_a_table_that_it_does_not_name(tmp_path):
    """Its Python is given whole tables, so it may read any; the persons link to friends, and the tours have a friend too."""
    work = with_friends(tmp_path, "nobody") / "packages/work"
    entities = (work / "entities.yaml").read_text()
    visits = "  visits: {key: visit_id, links: {host: {to: households}, friend: {to: persons}}}\n"
    (work / "entities.yaml").write_text(entities.rstrip() + "\n" + visits)
    steps, mode = (work / "steps.py").read_text(), (work / "models/commute_mode.yaml").read_text()
    (work / "steps.py").write_text(
        steps + "\n\ndef who(ctx, df):\n    return df.with_columns(f=ctx.table('persons')['friend'][0])\n"
    )
    (work / "models/commute_mode.yaml").write_text(
        mode.replace("utilities:", "prepare: {python: steps.who, adds: [f]}\nutilities:")
    )
    graph = describe(tmp_path, None, None)
    assert not graph.problems
    step = next(t for t in graph.touched if t.step == node_id("work", 2))
    assert step.any_table and step.named == {LINK} and not step.links & {LINK, ("visits", "friend")}


def with_a_step_that_makes_friends(path):
    """They meet in the shared phase, and the steps of the blocks look the friends up."""
    project = with_friends(path, "python, the id")
    data, work = (project / "data.py").read_text(), project / "packages/work"
    (project / "data.py").write_text(data.replace(FRIENDS, ""))
    with open(work / "steps.py", "a") as f:
        f.write(
            """

def meet(step):
    k = step.table("persons")["person_id"].to_numpy()
    step.world.link("persons.friend", k, (k + 36) % 1000 + 1)
"""
        )
    steps = (work / "package.yaml").read_text()
    meet = "steps:\n  - python: steps.meet\n    reads: [persons.seg]\n    writes: [persons.friend]\n"
    (work / "package.yaml").write_text(steps.replace("steps:\n", meet))
    return project


@pytest.mark.slow
@pytest.mark.parametrize("project", [with_a_step_that_makes_friends, lambda path: with_friends(path, "python, the id")])
@pytest.mark.parametrize("blocks_at_once", [(3, 1), (4, 2)])
def test_a_step_whose_python_names_a_link_is_noted_once_with_every_row(tmp_path, capfd, project, blocks_at_once):
    """Also when a step before the blocks made the link, and by one process or several."""
    root = project(tmp_path)
    blocks.run(RunRequest(root), plan_of(root), *blocks_at_once)
    notes = [line for line in capfd.readouterr().out.splitlines() if "note: work.make_tours names" in line]
    assert len(notes) == 1
    rows = {3: 671, 4: 753}[blocks_at_once[0]]
    assert (
        f"names persons.friend, which leads to a row that another block holds, in {rows} rows, e.g. person_id 1"
        in notes[0]
    )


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
