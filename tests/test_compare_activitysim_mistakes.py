"""choicegraph compare activitysim: what a user can do wrong in a project, and that no such mistake passes for a fault of
ActivitySim's, for nothing, or for a model that could not be compared. Each test makes one in a small project."""

import numpy as np
import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.errors import DataError
from choicegraph.extensions.activitysim.compare.comparison import compare
from choicegraph.extensions.activitysim.compare.draws import uniforms
from compared_project import N, drawn, make, write_run

TRAVEL = "packages/travel/"
PEOPLE = np.arange(1, 2 * N + 1)
MEMBERS = "[(i + 1) // 2 for i in people]"  # in data.py: the household of each person


def _change(folder, *changes):
    """The project with each (file, old, new) done in it."""
    for file, old, new in changes:
        text = (folder / file).read_text()
        assert text.count(old) == 1, (file, old)
        (folder / file).write_text(text.replace(old, new))
    return folder


def _model(folder, name, text):
    """One more model at the end of the project's steps."""
    (folder / TRAVEL / f"models/{name}.yaml").write_text(text)
    package = folder / TRAVEL / "package.yaml"
    package.write_text(package.read_text() + f"  - {{model: models/{name}.yaml, as: {name}}}\n")
    return folder


def _differing(found) -> dict[str, int]:
    return {m.step: m.faults for m in found.models if m.differs}


# ---------------------------------------------------------------- the inputs
def test_a_wrong_home_and_a_wrong_household_show_in_their_links(tmp_path):
    """The tables take the links from ActivitySim before the first model, so that no choice would show them."""
    project = _change(
        make(tmp_path / "p"),
        ("data.py", "[zones[i % 4] for i in ids]", "[zones[(i + 1) % 4] for i in ids]"),
        ("data.py", MEMBERS, f"[{N} + 1 - (i + 1) // 2 for i in people]"),
    )
    found = compare(write_run(tmp_path / "run"), project)
    assert {(c.table, c.column): c.differ.height for c in found.columns} == {
        ("households", "home_zone_id"): N,
        ("persons", "household"): 2 * N,
    }
    assert found.unexplained and not _differing(found)


@pytest.mark.parametrize(
    "changes, said",
    [
        (
            [
                ("list(range(1, 2 * 120 + 1))", "list(range(1, 2 * 120 + 2))"),
                (MEMBERS, f"[min((i + 1) // 2, {N}) for i in people]"),
            ],
            "1 persons of its households in .* such as 241",
        ),
        (
            [("zones = [11, 12, 13, 14]", "zones = [11, 12, 13, 14, 15]"), ("[1, 2, 3, 4]", "[1, 2, 3, 4, 5]")],
            "1 zones in the project's inputs .* such as 15",
        ),
    ],
)
def test_persons_and_zones_that_the_run_does_not_have_are_refused(tmp_path, changes, said):
    """They would be gone without a word when the tables are set to ActivitySim's."""
    project = _change(make(tmp_path / "p"), *(("data.py", *change) for change in changes))
    with pytest.raises(DataError, match=said):
        compare(write_run(tmp_path / "run"), project)


# ---------------------------------------------------------------- the numbers ActivitySim drew before a choice
MODES = """
model: NAME
unit: persons
alternatives: [walk, car]
utilities: ["p.b_town[alt] * chooser.works_in_town"]
coefficients: modes.csv
"""


def _mode_choices(tmp_path, *few: tuple[str, int], b=-1.0):
    """The run and the project with a tour mode choice of all persons, and others of the first few; ActivitySim draws six
    waits before each choice."""
    run, project = write_run(tmp_path / "run"), make(tmp_path / "p")
    persons = pl.read_parquet(run / "pipeline.parquetpipeline/persons/free_parking.parquet")
    town, steps = persons["works_in_town"].to_numpy(), {}
    (project / TRAVEL / "models/modes.csv").write_text(f"name,walk,car\nb_town,0,{b}\n")
    for asim, count in few:
        u = uniforms(0, "persons", asim, PEOPLE, 7)[:, 6]
        mode = np.array(["walk", "car"])[drawn(np.stack([0 * town, -1.0 * town], axis=1), u)]
        name = asim.removesuffix("_simulate")
        persons = persons.with_columns(pl.when(pl.col("person_id") <= count).then(pl.Series(name, mode)).alias(name))
        steps[asim] = {"persons": persons}
        _model(project, name, MODES.replace("NAME", name) + f"filter: chooser.person_id <= {count}\n")
    return write_run(tmp_path / "run", steps=steps), project


def test_the_waits_before_a_mode_choice_are_read_off_a_model_with_enough_choices(tmp_path):
    """And serve a later one that has too few to show them, whose mistakes then show."""
    many, few = ("tour_mode_choice_simulate", 2 * N), ("atwork_subtour_mode_choice", 4)
    found = compare(*_mode_choices(tmp_path, many, few))
    assert not found.differs and not found.left_out
    assert [m.choices for m in found.models] == [N, 2 * N, 2 * N, 4]


def test_too_few_mode_choices_to_tell_the_waits_are_said_and_not_guessed(tmp_path, capsys):
    run, project = _mode_choices(tmp_path, ("tour_mode_choice_simulate", 4))
    assert main(["compare", "activitysim", str(run), str(project), "-o", str(tmp_path / "out")]) == 0
    said = capsys.readouterr().out
    assert "tour_mode_choice_simulate: tour_mode_choice has too few choices to tell how many random numbers" in said
    assert "All 2 models choose" in said


def test_a_wrong_sign_in_a_model_that_draws_no_waits_shows_with_few_choices(tmp_path):
    """Any other number of ActivitySim's would make a few wrong choices look right."""
    run, project = _mode_choices(tmp_path)
    persons = pl.read_parquet(run / "pipeline.parquetpipeline/persons/free_parking.parquet")
    u = uniforms(0, "persons", "joint_tour_composition", PEOPLE, 1)[:, 0]
    kinds = np.array(["walk", "car"])[drawn(np.stack([0 * PEOPLE, -1.5 * persons["works_in_town"]], axis=1), u)]
    kinds = pl.when(pl.col("person_id") <= 8).then(pl.Series(kinds)).alias("joint_tour_composition")
    run = write_run(tmp_path / "run", steps={"joint_tour_composition": {"persons": persons.with_columns(kinds)}})
    text = MODES.replace("NAME", "joint_tour_composition") + "filter: chooser.person_id <= 8\n"
    (project / TRAVEL / "models/modes.csv").write_text("name,walk,car\nb_town,0,1.5\n")
    assert _differing(compare(run, _model(project, "joint_tour_composition", text)))["joint_tour_composition"] > 1
