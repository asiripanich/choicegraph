"""Estimating the models that no row chooses alone: a household's day patterns, the party of a joint tour, and tours
scheduled in rounds. Each on a survey of what a run of a tiny project chose."""

import contextlib
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import cdap_project
import participation_project
import sequence_project
import stops_project
from choicegraph.cli import main
from choicegraph.core.choices.chunks import opened
from choicegraph.core.estimation import estimate, estimation
from choicegraph.core.estimation.bundle import Bundle
from choicegraph.core.estimation.turns import Turns, fill_links
from choicegraph.core.project import Project
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.steps.step_context import StepContext
from choicegraph.errors import DataError
from choicegraph.extensions.activitysim.cdap import _ranked
from surveydata import ask

LINKS = {
    "persons": {"household": "household"},
    "trips": {"origin": "origin", "destination": "destination"},
    "tours": {"person": "person", "tour_household": "tour_household", "parent_tour": "parent_tour"},
    "joint_tour_participants": {"tour": "tour", "person": "person"},
}
CDAP = "survey: ../../survey\nmodels:\n  cdap:\n"
PARTY = "survey: ../../survey\nmodels:\n  jtp:\n"


def survey_of(root: Path, tables: dict[str, pl.DataFrame]) -> Path:
    """A survey project in the project's folder, whose files hold these tables."""
    at = root / "survey"
    (at / "inputs").mkdir(parents=True)
    lines = ["name: survey", "extends: ..", "data: null", "inputs:"]
    for name, df in tables.items():
        df.write_parquet(at / "inputs" / f"{name}.parquet")
        links = ", ".join(f"{k}: {v}" for k, v in LINKS.get(name, {}).items() if v in df.columns)
        lines.append(f"  {name}: {{file: {name}.parquet" + (f", links: {{{links}}}}}" if links else "}"))
    (at / "project.yaml").write_text("\n".join(lines) + "\n")
    package = at / "packages" / "travel"
    package.mkdir(parents=True)
    (package / "package.yaml").write_text("package: travel\ndescription: what people did\n")
    return at


def ran(root: Path) -> Project:
    project = Project(ProjectDecl.load(root))
    project.run_package("travel")
    return project


def tables_of(project: Project, *names: str) -> dict[str, pl.DataFrame]:
    return {n: project.view(n, derived=set()) for n in names}


def bundle_of(root: Path, name: str, model: str) -> tuple[Bundle, estimation.bundle.Written]:
    found = estimation.survey(root, name)
    assert not found.problems
    out, done = estimation.write_bundles(found, root, say=str)
    return Bundle(out / model), next(w for w in done if w.model == model)


def fit_of(root: Path, name: str = "modes") -> estimate.Lot:
    found = estimation.survey(root, name)
    assert not found.problems
    return estimation.run(found, root, say=str).lots[0]


def within(root: Path, model: str, truth: dict[str, float], most: float = 3.5) -> None:
    """Each fitted value is within `most` standard errors of the one the people chose with."""
    fitted = pl.read_csv(root / "runs/modes/estimation/estimates.csv")
    at = next(c for c in fitted.columns if fitted[c].dtype == pl.String and set(truth) <= set(fitted[c]))
    for name, value in truth.items():
        row = fitted.filter(pl.col(at) == name).row(0, named=True)
        assert row["standard_error"] and abs(row["value"] - value) < most * row["standard_error"], (model, name, row)


# ---------------------------------------------------------------- a household's day
MANY_PERSONS = """
import numpy as np, polars as pl

def build(world, **_):
    rng = np.random.default_rng(1)
    size = rng.integers(1, 5, 900)
    home = np.repeat(np.arange(1, 901), size)
    n = len(home)
    world.add("households", pl.DataFrame({"household_id": np.arange(1, 901)}))
    world.add("persons", pl.DataFrame({"person_id": np.arange(1, n + 1), "ptype": rng.choice([1, 4, 7], n),
                                       "age": rng.integers(5, 80, n), "x": rng.normal(size=n).round(3),
                                       "cdap_activity": pl.Series([None] * n, dtype=pl.String)}))
    world.link("persons.household", np.arange(1, n + 1), home)
"""
PATTERNS = cdap_project.CDAP.replace("max_members: 2", "max_members: 3") + (
    "  - {alt: H, types: [7, 1], coef: coef_H_17}\n  - {alt: M, all_members: 3, coef: coef_M_xxx}\n"
)
VALUES = {"b_m": 0.9, "asc_n": -0.4, "coef_H_11": 1.2, "coef_H_17": 0.7, "coef_M_xxx": 0.8}


def coefficients(values: dict[str, float]) -> str:
    return "name,index,value\n" + "".join(f"{k},,{v}\n" for k, v in values.items())


@pytest.fixture(scope="module")
def patterns(tmp_path_factory):
    """(the project, its run): 900 households, whose first three members choose their day together."""
    root = cdap_project.make(tmp_path_factory.mktemp("cdap"), PATTERNS, coefficients(VALUES), MANY_PERSONS)
    project = ran(root)
    survey_of(root, tables_of(project, "households", "persons"))
    return root, project


def ranked(project: Project, model: str = "cdap"):
    """(the members, ranked as the step ranks them, the model bound to them): what a run computes."""
    package = project.declarations.packages["travel"]
    step = next(s for s in package.steps if s.label == model)
    spec, compiled = project._compiled(step)
    members, data = _ranked(StepContext(project, package, step, "micro"), spec)
    with opened():
        return members, compiled.bind(data, members)


def same_utilities(b: Bundle, bound) -> None:
    theirs = {
        (g, label): u
        for s, c in bound.classes.items()
        for g, row in zip(c["groups"].tolist(), bound.utilities(s))
        for label, u in zip(bound.alternative_labels(s), row)
        if np.isfinite(u)
    }
    mine = {(g, a): u for g, a, _, u in b.utilities().iter_rows()}
    assert mine.keys() == theirs.keys()
    assert max(abs(mine[k] - theirs[k]) for k in mine) < 1e-12


def test_the_bundle_of_a_household_choice_has_the_engines_utilities(patterns):
    root, project = patterns
    ask(root, CDAP, "whole")
    b, says = bundle_of(root, "whole", "cdap")
    assert says.written == says.choosers == 900
    members, bound = ranked(project)
    same_utilities(b, bound)
    # what each household was seen to choose is what its members did, in the order they are ranked in
    did = project.view("persons").select("person_id", took="cdap_activity")
    took = members.sort("household", "cdap_rank").filter(pl.col("cdap_rank") <= 3)
    took = took.join(did, on="person_id", maintain_order="left")
    took = dict(took.group_by("household", maintain_order=True).agg(pl.col("took").str.join("")).iter_rows())
    assert dict(b.choosers.select("household_id", "observed").iter_rows()) == took


def test_the_joint_tour_of_a_household_is_part_of_its_choice(tmp_path):
    option = "group_option:\n  label: J\n  requires: \"n('H') < 2\"\n  terms:\n    - {when: \"n('H') < 2\", coef: coef_joint}\n"
    root = cdap_project.make(tmp_path, PATTERNS + option, coefficients({**VALUES, "coef_joint": 0.5}), MANY_PERSONS)
    file = root / "packages/travel/entities.yaml"
    file.write_text(file.read_text().replace("attrs: []", "attrs: [has_joint_tour]"))
    data = root / "data.py"
    data.write_text(data.read_text().replace("np.arange(1, 901)}", "np.arange(1, 901), 'has_joint_tour': [0] * 900}"))
    project = ran(root)
    homes = project.view("households")
    survey_of(root, tables_of(project, "households", "persons"))
    ask(root, CDAP)
    b, says = bundle_of(root, "modes", "cdap")
    assert says.written == 900
    same_utilities(b, ranked(project)[1])
    went = b.choosers.join(homes, on="household_id")
    assert 0 < went["has_joint_tour"].sum() < 900
    assert (went["observed"].str.ends_with("J") == (went["has_joint_tour"] == 1)).all()


def test_a_household_model_finds_the_values_people_chose_with(patterns):
    root, _ = patterns
    csv = root / "packages/travel/models/cdap.csv"
    before = csv.read_text()
    csv.write_text(coefficients(dict.fromkeys(VALUES, 0.1)))
    try:
        entries = "".join(f"  - rows: {{cdap: {name}}}\n" for name in VALUES)
        ask(root, f"{CDAP}parameters:\n{entries}")
        lot = fit_of(root)
    finally:
        csv.write_text(before)
    assert lot.converged
    within(root, "cdap", VALUES)
    shares = lot.shares["cdap"]
    assert shares["alternative"].to_list() == ["M", "N", "H"]
    np.testing.assert_allclose(shares["observed"].sum(), 1)


def test_a_household_with_a_gap_is_left_out_whole(patterns, tmp_path):
    root, project = patterns
    persons = project.view("persons", derived=set())
    homes = persons.group_by("household").len().filter(pl.col("len") == 3)["household"].sort().to_list()
    said, age, strange = homes[:3]
    first = pl.col("person_id") == pl.col("person_id").min().over("household")
    persons = persons.with_columns(
        cdap_activity=pl.when(first & (pl.col("household") == said))
        .then(None)
        .when(first & (pl.col("household") == strange))
        .then(pl.lit("Q"))
        .otherwise("cdap_activity"),
        age=pl.when(first & (pl.col("household") != age)).then("age").when(~first).then("age"),
    )
    persons = persons.filter(pl.col("household").is_in([*homes[:5]]))
    persons = persons.with_columns(
        age=pl.when(pl.col("household").is_in([said, strange, *homes[3:]]))
        .then(pl.col("age").fill_null(30))
        .otherwise("age")
    )
    own = cdap_project.make(tmp_path, PATTERNS, coefficients(VALUES), MANY_PERSONS)
    survey_of(own, {"households": project.view("households", derived=set()), "persons": persons})
    ask(own, CDAP)
    b, says = bundle_of(own, "modes", "cdap")
    assert b.choosers["household_id"].sort().to_list() == homes[3:5]
    assert dict(pl.read_parquet(b.folder / "left_out.parquet").select("household_id", "reason").iter_rows()) == {
        said: "no observed choice",
        age: "of a member, persons.age is empty",
        strange: "the observed choice is not an alternative of the model",
    }


# ---------------------------------------------------------------- the party of a joint tour
MANY_TOURS = """
import numpy as np, polars as pl

def build(world, **_):
    rng = np.random.default_rng(2)
    n = 700
    size = rng.integers(3, 6, n)
    home = np.repeat(np.arange(1, n + 1), size)
    pnum = np.concatenate([np.arange(1, s + 1) for s in size])
    persons = np.arange(1, len(home) + 1)
    world.add("households", pl.DataFrame({"household_id": np.arange(1, n + 1)}))
    world.add("persons", pl.DataFrame({"person_id": persons, "adult": pnum <= 2, "PNUM": pnum,
                                       "x": rng.normal(0.3, 1, len(home)).round(3)}))
    world.link("persons.household", persons, home)
    world.add("tours", pl.DataFrame({"tour_id": np.arange(1, n + 1), "tour_category": ["joint"] * n,
                                     "composition": rng.choice(["adults", "mixed", "mixed"], n),
                                     "number_of_participants": pl.Series([None] * n, dtype=pl.Int64)}))
    world.link("tours.person", np.arange(1, n + 1), persons[pnum == 1])
"""


@pytest.fixture
def parties(tmp_path, monkeypatch):
    """(the project, its run): 700 joint tours, whose parties are drawn until they fit."""
    monkeypatch.setattr(participation_project, "DATA", MANY_TOURS)
    root = participation_project.make(tmp_path)
    project = ran(root)
    survey_of(root, tables_of(project, "households", "persons", "tours", "joint_tour_participants"))
    return root, project


def test_the_party_of_a_tour_chooses_among_those_that_fit(parties):
    root, project = parties
    ask(root, PARTY)
    b, says = bundle_of(root, "modes", "jtp")
    assert says.written == says.choosers == 700
    x = project.view("persons").sort("household", "PNUM")
    tours = project.view("tours").select("tour_id", "composition")
    rows = b.utilities()
    for tour, kind in tours.filter(pl.col("tour_id") <= 12).iter_rows():
        home = x.filter((pl.col("household") == tour) & (pl.col("adult") | (kind == "mixed")))
        open_ = dict(rows.filter(pl.col("tour_id") == tour).select("alternative", "utility").iter_rows())
        for party, u in open_.items():
            goes = home[[int(i) - 1 for i in party.split()]]
            adults = goes["adult"].sum()
            assert 0 < adults < goes.height if kind == "mixed" else goes.height > 1
            np.testing.assert_allclose(u, goes["x"].sum(), atol=1e-12)
        n, kids = home.height, home.height - home["adult"].sum()
        assert len(open_) == ((2 ** (n - kids) - 1) * (2**kids - 1) if kind == "mixed" else 1)


def test_a_participation_model_finds_the_value_people_went_with(parties):
    root, _ = parties
    (root / "packages/travel/models/coef.csv").write_text("name,index,value,note\nb,*,0.1,\n")
    ask(root, f"{PARTY}parameters:\n  - rows: {{jtp: b}}\n")
    assert fit_of(root).converged
    within(root, "jtp", {"b[*]": 1.0})  # drawn apart, it would come out lower


def test_a_party_the_household_cannot_make_is_left_out(parties):
    root, _ = parties
    file = root / "survey/inputs/joint_tour_participants.parquet"
    went = pl.read_parquet(file.read_bytes())
    child = went.filter(pl.col("tour") == 1).head(1).with_columns(participant_id=pl.lit(9), person=pl.lit(2000))
    pl.concat([went.filter(pl.col("tour") != 2), child.cast(dict(went.schema))]).write_parquet(file)
    ask(root, PARTY)
    b, _ = bundle_of(root, "modes", "jtp")
    assert dict(pl.read_parquet(b.folder / "left_out.parquet").select("tour_id", "reason").iter_rows()) == {
        1: "someone went whom the composition or the household of the tour rules out",
        2: "no observed choice",
    }


def test_lint_asks_for_the_table_of_who_went(parties, capsys):
    root, _ = parties
    project = root / "survey/project.yaml"
    project.write_text("\n".join(x for x in project.read_text().splitlines() if "participants" not in x) + "\n")
    ask(root, PARTY)
    assert main(["lint", str(root), "--estimation", "modes"]) == 1
    assert "joint_tour_participants" in capsys.readouterr().out
    ask(root, PARTY.replace("jtp:", "jtp: {observed: joint_tour_participants.tour}"))
    assert main(["lint", str(root), "--estimation", "modes"]) == 1
    assert "the survey's rows of it say who" in capsys.readouterr().out.replace("\n", " ")


# ---------------------------------------------------------------- tours in rounds
def hours(root: Path) -> Path:
    """The tours of the project keep their start and end, which its data leaves empty."""
    entities, data = root / "packages/travel/entities.yaml", root / "data.py"
    entities.write_text(entities.read_text().replace("attrs: [kind, tour_num]", "attrs: [kind, tour_num, start, end]"))
    head, build = data.read_text().split("def build", 1)
    build = build.replace('    world.add("tours", pl.DataFrame({', '    world.add("tours", hours({')
    blank = "pl.lit(None, dtype=pl.Int64)"
    data.write_text(
        f"{head}def hours(rows):\n    return pl.DataFrame(rows).with_columns(start={blank}, end={blank})\n\ndef build{build}"
    )
    for spec in (root / "packages/travel/models").glob("*.yaml"):
        spec.write_text(spec.read_text().replace("carry: [start, end]}", "carry: [start, end], keep: [start, end]}"))
    return root


@pytest.mark.parametrize(
    "make, kinds", [(sequence_project.make, ("work", "other")), (sequence_project.make_group, ("work", "atwork"))]
)
def test_a_scheduling_model_sees_the_hours_taken_before_its_turn(tmp_path, make, kinds):
    """Each tour's utilities in the bundle are those the run chose it with: the earlier rounds and models hold the
    hours they were given, and the later ones hold none."""
    root = hours(make(tmp_path, kinds))
    project = ran(root)
    survey_of(
        root, tables_of(project, *(t for t in ("households", "persons", "tours") if t in project.declarations.entities))
    )
    names = [s.label for s in project.declarations.packages["travel"].steps]
    ask(root, "survey: ../../survey\nmodels:\n" + "".join(f"  {m}:\n" for m in names))
    for name in names:
        b, says = bundle_of(root, "modes", name)
        assert says.written == says.choosers > 0
        theirs = project.model(name).utilities().filter(pl.col("utility").is_finite())
        both = b.utilities().join(
            theirs, left_on=["tour_id", "alternative"], right_on=["key", "alternative"], suffix="_run"
        )
        assert both.height == theirs.height == b.utilities().height
        np.testing.assert_allclose(both["utility"], both["utility_run"], rtol=0, atol=1e-12)
        chose = b.utilities().filter("chosen").sort("tour_id")["alternative"].to_list()
        at = [(s, e) for s in range(8, 15) for e in range(s, 15)]
        kept = project.view("tours").filter(pl.col("tour_id").is_in(b.choosers["tour_id"].implode())).sort("tour_id")
        assert [at[i] for i in chose] == list(kept.select("start", "end").iter_rows())


def test_whose_hours_a_tour_takes_must_be_known(tmp_path):
    """The survey says nowhere who went on the joint tour: every hour would look free."""
    root = hours(sequence_project.make_group(tmp_path))
    survey_of(root, tables_of(ran(root), "households", "persons", "tours"))
    ask(root, "survey: ../../survey\nmodels:\n  joint:\n")
    with pytest.raises(DataError, match="tours.participants"):
        bundle_of(root, "modes", "joint")


def test_the_participants_of_a_tour_come_from_the_rows_of_who_went(parties):
    root, project = parties
    survey = Project(ProjectDecl.load(root / "survey"))
    assert not survey.world.snapshot().links("tours.participants").height
    fill_links(Project(ProjectDecl.load(root), build=False), survey)
    theirs, mine = (p.world.snapshot().links("tours.participants") for p in (project, survey))
    assert theirs.height and mine.sort(mine.columns).equals(theirs.select(mine.columns).sort(mine.columns))


def turn_of(root: Path, model: str) -> tuple[Project, contextlib.AbstractContextManager]:
    """(the survey project of the estimation, its tables as the turn of the model finds them)."""
    ask(root, f"survey: ../../survey\nmodels:\n  {model}:\n")
    found = estimation.survey(root, "modes")
    survey = Project(found.decl, graph=found.graph)
    package, step = survey._step(model)
    turns = Turns(Project(found.project, build=False), survey)
    return survey, turns.at(package.name, step, survey._compiled(step)[0])


def test_what_later_models_choose_is_hidden_and_put_back(tmp_path):
    root = hours(sequence_project.make(tmp_path))
    survey_of(root, tables_of(ran(root), "persons", "tours"))
    survey, turn = turn_of(root, "other_schedule")
    whole = survey.view("tours")
    assert whole["start"].null_count() == 0
    with turn:
        now = survey.view("tours")
        assert (now["start"].is_null() == (now["kind"] == "other")).all()
    assert survey.view("tours").equals(whole)


def test_a_trip_goes_to_the_end_of_its_leg_until_its_stop_is_chosen(tmp_path):
    root = stops_project.make(tmp_path)
    project = ran(root)
    assert project.view("trips").sort("trip_id")["destination"].to_list() == [2, 3, 6, 5, 6]
    survey_of(root, tables_of(project, "zones", "trips"))
    survey, turn = turn_of(root, "td")
    with turn:
        trips = survey.view("trips").sort("trip_id")
        assert trips["destination"].to_list() == [6] * 5 and trips["origin"].to_list() == [1, 2, 3, 4, 5]
    ask(root, "survey: ../../survey\nmodels:\n  td:\n")
    b, says = bundle_of(root, "modes", "td")
    assert says.written == says.choosers == 3 and says.rows == 5
    assert b.utilities().filter("chosen")["alternative"].to_list() == [2, 3, 5]
