"""choicegraph status RUN: which steps an edit made stale, from the hashes a saved run kept."""

import json
import shutil
from pathlib import Path

import pytest

import choicegraph
from choicegraph import cli
from choicegraph.core.choices.models import Models
from choicegraph.core.lint.graph import describe
from choicegraph.core.lint.trace import trace
from choicegraph.core.packages.depends import ALL
from choicegraph.core.saved import resume
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.status import status
from choicegraph.errors import SpecError
from choicegraph.ui.results import run_view
from citydata import CITY, add_step, copy_city

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture()
def run(tmp_path):
    proj = copy_city(tmp_path / "city")
    p = choicegraph.open(proj, options={"households": 30})
    p.simulate()
    p.save(tmp_path / "run")
    return proj, tmp_path / "run"


def stale(proj, run):
    return {s.step: s.reason for s in status(run, proj).stale}


def test_an_untouched_project_is_up_to_date(run, capsys):
    proj, folder = run
    assert stale(proj, folder) == {}
    assert cli.main(["status", str(folder)]) == 0
    assert "up to date" in capsys.readouterr().out


def test_an_edited_spec_makes_its_step_and_what_follows_stale(run, capsys):
    proj, folder = run
    spec = proj / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text() + "\n# edited\n")
    got = stale(proj, folder)
    assert got["tour_mode"] == "spec changed: tour_mode.yaml"
    assert "make_tours" not in got
    assert got["accessibility"] == "after tour_mode"
    assert cli.main(["status", str(folder), "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert [s["step"] for s in out["stale"]] == ["travel.tour_mode", "travel.accessibility"]


def test_an_edited_coefficient_file_and_entities_are_seen(run):
    proj, folder = run
    csv = proj / "packages" / "travel" / "models" / "tour_mode.csv"
    csv.write_text(csv.read_text().replace("-1.5", "-1.6", 1))
    assert stale(proj, folder)["tour_mode"] == "coefficients changed: tour_mode.csv"
    csv.write_text(csv.read_text().replace("-1.6", "-1.5", 1))
    ent = proj / "packages" / "travel" / "entities.yaml"
    was = ent.read_text()
    ent.write_text(was.replace("attrs: [income, cars]", "attrs: {income: {unit: a year}, cars: }") + "\n# edited\n")
    assert stale(proj, folder) == {}  # no step reads what a unit or a comment says
    ent.write_text(was.replace("income_k < 60", "income_k < 100"))
    got = stale(proj, folder)
    assert "make_tours" not in got  # it reads persons, not the income group of a household
    assert got["tour_mode"] == "declarations changed: households"


@pytest.mark.parametrize("file", ["packages/population/entities.yaml", "packages/population/package.yaml"])
def test_a_column_that_another_package_declares_is_seen(tmp_path, file):
    """The population package has no step, only the income group that travel's tour_mode reads."""
    proj = copy_city(tmp_path / "city")
    travel, there = proj / "packages" / "travel" / "entities.yaml", proj / file
    lines = travel.read_text().splitlines(keepends=True)
    (group,) = [line for line in lines if "income_group: where(" in line]
    travel.write_text("".join(line for line in lines if line != group))
    there.parent.mkdir()
    (there.parent / "package.yaml").write_text("package: population\n")
    with there.open("a") as f:
        f.write(f"entities:\n  households:\n    key: hh_id\n    attrs: [income]\n    derived:\n{group}")
    config = proj / "project.yaml"
    config.write_text(config.read_text().replace("run: [travel", "run: [population, travel"))
    cg = choicegraph.open(proj, options={"households": 30})
    cg.simulate()
    cg.save(tmp_path / "run")
    assert stale(proj, tmp_path / "run") == {}
    there.write_text(there.read_text().replace("income_k < 60", "income_k < 100"))
    assert stale(proj, tmp_path / "run")["tour_mode"] == "declarations changed: households"


@pytest.mark.parametrize(
    "file, old, new, why",
    [
        ("project.yaml", "seed: 42", "seed: 7", "seed 42, now 7"),
        ("project.yaml", "seed: 42", "seed: 42\nmethod: monte_carlo", "method eet, now monte_carlo"),
        ("project.yaml", "firms: 2000", "firms: 100", "firms 2000, now 100"),
        ("project.yaml", "seed: 42", "seed: 42\nskip_failed_households: 3", "skip_failed_households none, now 3"),
        ("data.py", "import", "# edited\nimport", "data.py"),
    ],
)
def test_a_setting_of_the_whole_run_makes_every_step_stale(run, capsys, file, old, new, why):
    proj, folder = run
    edited = proj / file
    edited.write_text(edited.read_text().replace(old, new, 1))
    got = stale(proj, folder)
    assert len(got) == 3 and set(got.values()) == {f"changed for the whole run: {why}"}
    assert cli.main(["status", str(folder)]) == 1
    assert capsys.readouterr().out.splitlines()[1:] == [f"  every step  changed for the whole run: {why}"]


def test_what_the_command_gave_is_not_compared_with_the_projects_files(tmp_path):
    proj = copy_city(tmp_path / "city")
    opt = ["--option", "households=30", "--seed", "5", "-q"]
    assert cli.main(["run", str(proj), "--out", str(tmp_path / "run"), *opt]) == 0
    project = proj / "project.yaml"
    project.write_text(project.read_text().replace("seed: 42", "seed: 7").replace("households: 3000", "households: 9"))
    assert stale(proj, tmp_path / "run") == {}


def test_a_changed_setting_of_one_step_makes_it_stale(run):
    proj, folder = run
    project = proj / "project.yaml"
    project.write_text(project.read_text() + "steps: {tour_mode: {as: mode_2}}\n")
    assert stale(proj, folder)["tour_mode"] == "settings changed"


@pytest.mark.parametrize(
    "file, step, why",
    [
        ("packages/travel/models/tour_mode.yaml", "tour_mode", "spec changed: tour_mode.yaml"),
        ("packages/travel/models/tour_mode.csv", "tour_mode", "coefficients changed: tour_mode.csv"),
        # the module that the project read for its first step, and kept for the ones after it
        ("packages/travel/steps.py", "make_tours", "code changed: steps.py"),
        ("packages/travel/steps.py", "accessibility", "code changed: steps.py"),
        ("packages/travel/entities.yaml", "tour_mode", "declarations changed: households"),
    ],
)
def test_an_edit_made_while_the_run_goes_makes_the_step_that_ran_before_it_stale(tmp_path, file, step, why):
    proj = copy_city(tmp_path / "city")
    cg = choicegraph.open(proj, options={"households": 30})
    cg.run_until("accessibility")
    edited = proj / file
    text = edited.read_text()
    if file.endswith((".csv", "entities.yaml")):
        edited.write_text(text.replace("-1.5", "-1.6", 1).replace("income_k < 60", "income_k < 100"))
    else:
        edited.write_text(text + "\n# edited\n")
    cg.finish().save(tmp_path / "run")
    assert stale(proj, tmp_path / "run")[step] == why


def test_a_run_carried_on_after_an_edit_keeps_what_its_first_steps_ran_with(tmp_path):
    """An edit to entities.yaml is no reason to refuse the checkpoint; the run says which steps ran before it."""
    proj = copy_city(tmp_path / "city")
    choicegraph.open(proj, options={"households": 30}).run_until("accessibility", save=tmp_path / "ck")
    ent = proj / "packages" / "travel" / "entities.yaml"
    ent.write_text(ent.read_text().replace("income_k < 60", "income_k < 100"))
    choicegraph.resume(tmp_path / "ck").finish().save(tmp_path / "run")
    got = {"tour_mode": "declarations changed: households", "accessibility": "after tour_mode"}
    assert stale(proj, tmp_path / "run") == got


CARS = """model: car_ownership
unit: households
alternatives: [0, 1]
utilities:
  - p.asc[alt]
coefficients: cars.csv
"""


def test_a_step_that_read_a_column_no_longer_written_is_stale(tmp_path):
    """tour_mode reads the cars that a new model chooses, until the choice gets another name."""
    files = {"cars.yaml": CARS, "cars.csv": "name,index,value,0,1\nasc,,,0,1\n"}
    proj = add_step(copy_city(tmp_path / "city"), "  - model: models/cars.yaml\n    as: cars\n", models=files)
    cg = choicegraph.open(proj, options={"households": 30})
    cg.simulate()
    cg.save(tmp_path / "run")
    assert stale(proj, tmp_path / "run") == {}
    package = proj / "packages" / "travel" / "package.yaml"
    package.write_text(package.read_text().replace("    as: cars\n", "    as: cars_chosen\n"))
    got = {"cars": "settings changed", "tour_mode": "after cars", "accessibility": "after tour_mode"}
    assert stale(proj, tmp_path / "run") == got


# ------------------------------------------------------------------ code that nobody can say what it reads of
NEAR_DEAR = '''

def near_dear(step, tours):
    """Whether the tour goes to a dear zone."""
    dear = step.table("zones").select(pl.col("zone_id").alias("dest_zone"), pl.col("dear").cast(pl.Float64))
    return tours.join(dear, on="dest_zone", how="left").select("tour_id", pl.col("dear").fill_null(0.0).alias("near"))
'''


@pytest.fixture()
def dear(tmp_path):
    """The city, and its checkpoint before accessibility. tour_mode's prepare: python: reads zones.dear, which no spec
    names."""
    proj = copy_city(tmp_path / "city")
    travel = proj / "packages" / "travel"
    (proj / "constants.yaml").write_text("dear: 5\n")
    zones, formula = "attrs: [parking_cost, is_cbd]", "derived: {dear: parking_cost > c.dear}"
    ent, spec = travel / "entities.yaml", travel / "models" / "tour_mode.yaml"
    ent.write_text(ent.read_text().replace(zones, f"{zones}, {formula}"))
    text = spec.read_text().replace("\nkeys:\n", "\nprepare: {python: steps.near_dear, adds: [near]}\nkeys:\n")
    spec.write_text(text.replace("\nutilities:\n", "\nutilities:\n  - p.b_walk_dist[alt] * chooser.near\n"))
    with (travel / "steps.py").open("a") as f:
        f.write(NEAR_DEAR)
    choicegraph.open(proj, options={"households": 30}).run_until("accessibility", save=tmp_path / "ck")
    return proj, tmp_path / "ck"


@pytest.mark.parametrize(
    "file, old, new, why",
    [
        (
            "packages/travel/entities.yaml",
            "parking_cost > c.dear",
            "parking_cost < c.dear",
            "declarations changed: zones",
        ),
        ("constants.yaml", "dear: 5", "dear: 9", "constant changed: c.dear"),
    ],
)
def test_a_step_with_a_prepare_function_counts_as_reading_every_table(tmp_path, dear, file, old, new, why):
    proj, ck = dear
    choicegraph.resume(ck).finish().save(tmp_path / "run")
    assert stale(proj, tmp_path / "run") == {}
    (proj / file).write_text((proj / file).read_text().replace(old, new))
    got = stale(proj, tmp_path / "run")
    assert got["tour_mode"] == why
    assert "make_tours" not in got  # a python step is given only what it names


@pytest.mark.parametrize("keeps", ["    as: rooms\n", ""])  # a column that no spec names, or the choices alone
def test_a_step_with_a_prepare_function_is_stale_after_any_step_before_it(tmp_path, dear, keeps):
    proj, _ = dear
    files = {"cars.yaml": CARS, "cars.csv": "name,index,value,0,1\nasc,,,0,-1.5\n"}
    add_step(proj, "  - model: models/cars.yaml\n" + keeps, models=files)
    choicegraph.open(proj, options={"households": 30}).run_until("accessibility", save=tmp_path / "with_cars")
    csv = proj / "packages" / "travel" / "models" / "cars.csv"
    csv.write_text(csv.read_text().replace("-1.5", "-1.6"))
    got = stale(proj, tmp_path / "with_cars")
    assert got["cars"] == "coefficients changed: cars.csv" and got.get("tour_mode") == "after cars", got
    assert "make_tours" not in got


def test_a_resume_refuses_a_constant_that_a_prepare_function_may_have_read(dear):
    proj, ck = dear
    (proj / "constants.yaml").write_text("dear: 9\n")
    with pytest.raises(SpecError, match="constants.yaml c.dear changed, read by travel.tour_mode"):
        choicegraph.resume(ck)


@pytest.mark.parametrize(
    "code",
    [
        "\n\ndef what_if(step):\n    assert not step.sandbox().view('tours').height\n",
        # in a function that it calls
        "\n\ndef what_if(step):\n    assert not made(step).height\n\n\ndef made(s):\n    return s.sandbox().view('tours')\n",
    ],
)
def test_a_step_that_calls_models_in_a_sandbox_counts_as_reading_every_table(tmp_path, code):
    step = "  - python: steps.what_if\n    reads: [zones]\n    writes: []\n"
    proj = add_step(copy_city(tmp_path / "city"), step, code)
    cg = choicegraph.open(proj, options={"households": 30})
    cg.simulate()
    cg.save(tmp_path / "run")
    ent = proj / "packages" / "travel" / "entities.yaml"
    ent.write_text(ent.read_text().replace("income_k < 60", "income_k < 100"))
    assert stale(proj, tmp_path / "run")["what_if"] == "declarations changed: households"


@pytest.mark.parametrize(
    "code, edited, read",
    [
        ("step.other_step('tour_mode')", "tour_mode.csv", True),
        ("step.sandbox().model(MODEL)", "tour_mode.csv", True),
        ("step.sandbox().model(MODEL)", "cars.csv", False),
        ("step.sandbox().model(MODEL).logsums().rename({'logsum': 'cars'})", "cars.csv", False),  # a column's name
        ("[step.other_step(name=of) for of in RUNS]", "tour_mode.csv", True),
        ("[step.other_step(name=of) for of in RUNS]", "cars.csv", False),
        ("run(step, step.options['of'])", "tour_mode.csv", True),
        ("run(step, step.options['of'])", "cars.csv", False),
        ("step.sandbox().model(max(step.options))", "cars.csv", True),  # it does not say which: every model
        ("[step.sandbox().model(f'{of}_mode') for of in ('tour', 'cars')]", "tour_mode.csv", True),
        ("(RUNS.append(max(step.options)), [step.other_step(of) for of in RUNS])", "cars.csv", True),
        ("step.log.view(MODEL)", "tour_mode.csv", False),  # what the model chose, and not the model
    ],
)
def test_a_step_that_runs_a_model_of_another_step_reads_its_files(tmp_path, code, edited, read):
    files = {"cars.yaml": CARS, "cars.csv": "name,index,value,0,1\nasc,,,0,-1.5\n"}
    proj = add_step(copy_city(tmp_path / "city"), "  - model: models/cars.yaml\n", models=files)
    with_ = "{of: tour_mode}" if "['of']" in code else "{of: every}"
    package = proj / "packages" / "travel" / "package.yaml"
    step = f"steps:\n  - python: steps.what_if\n    reads: [zones, log]\n    writes: [zones.x]\n    with: {with_}\n"
    package.write_text(package.read_text().replace("steps:\n", step, 1))
    with (proj / "packages" / "travel" / "steps.py").open("a") as f:
        f.write("\n\nMODEL = 'tour_mode'\nRUNS = [MODEL]\n\n\ndef run(step, name):\n    step.other_step(name)\n")
        f.write(f"\n\ndef what_if(step):\n    if step is None:\n        {code}\n")
    choicegraph.open(proj, options={"households": 30}).run_until("cars", save=tmp_path / "ck")
    csv = proj / "packages" / "travel" / "models" / edited
    csv.write_text(csv.read_text().replace("-1.5", "-1.6", 1))
    got = stale(proj, tmp_path / "ck")
    assert got.get("what_if") == (f"coefficients changed: {edited}" if read else None), got


# a step before the mode choice that runs its model
WORTH = {
    "travel.worth": """

def worth(step):
    other, model, compiled = step.other_step("tour_mode")
    mean = float(other.run(model, compiled, other.table("tours")).logsum.mean())
    step.attach("zones", step.table("zones").select("zone_id", worth=pl.lit(mean)))
"""
}


def as_0_2_0_saved(folder):
    """The run.json of a run and of its checkpoints as choicegraph 0.2.0 kept them: of the declarations a hash of each
    entities.yaml and the constants in their formulas, and of a step its own files and the constants of its specs."""
    for file in (folder / "run.json", *folder.glob("state/checkpoints/*/run.json")):
        meta = json.loads(file.read_text())
        state = meta["state"]
        for later in ("tables", "writes", "packages"):
            del state[later]
        proj = folder.parent.parent
        entities = sorted(proj.glob("packages/*/entities.yaml"))
        state["declared"] = {f.relative_to(proj).as_posix(): resume.sha256_of(f) for f in entities}
        state["constants"]["steps"] = dict.fromkeys(state["reads"], {})
        state["settings"] = {step: digest.partition("\n")[0] for step, digest in state["settings"].items()}
        for step in WORTH.keys() & state["reads"].keys():
            state["reads"][step] = {f: digest for f, digest in state["reads"][step].items() if f.endswith("steps.py")}
        file.write_text(json.dumps(meta))


@pytest.fixture()
def by_0_2_0(tmp_path):
    """The city with a constant in a formula, and its packages travel and landuse, and a run of it by choicegraph 0.2.0."""
    proj = copy_city(tmp_path / "city")
    _add_packages(proj, "landuse")
    (proj / "constants.yaml").write_text("low_below: 60\n")
    ent = proj / "packages" / "travel" / "entities.yaml"
    ent.write_text(ent.read_text().replace("income_k < 60", "income_k < c.low_below"))
    assert cli.main(["run", str(proj), "--option", "firms=50", *QUICK]) == 0
    as_0_2_0_saved(proj / "runs" / "base")
    return proj, proj / "runs" / "base"


@pytest.mark.parametrize(
    "file, old, new, first, why",
    [
        ("constants.yaml", "60", "90", "tour_mode", "constant changed: c.low_below"),
        ("packages/travel/entities.yaml", "< c.low", "<= c.low", "make_tours", "declarations changed: travel/entities.yaml"),
        # another package, which declares the zones that travel's steps read too
        ("packages/landuse/entities.yaml", "zone: ", "area: ", "tour_mode", "declarations changed: landuse/entities.yaml"),
    ],
)  # fmt: skip
def test_an_edit_to_the_declarations_is_seen_in_a_run_that_0_2_0_saved(by_0_2_0, capsys, file, old, new, first, why):
    proj, folder = by_0_2_0
    capsys.readouterr()
    assert cli.main(["status", str(folder)]) == 0
    assert "up to date" in capsys.readouterr().out
    (proj / file).write_text((proj / file).read_text().replace(old, new, 1))
    got = stale(proj, folder)
    assert next(iter(got.items())) == (first, why)
    assert cli.main(["status", str(folder)]) == 1
    if first != "make_tours":  # there is no checkpoint before it
        assert cli.main(["run", "--from", str(folder), "--name", "again", "-q"]) == 0
        assert f"before {first}" in capsys.readouterr().out


def test_a_run_that_0_2_0_saved_with_a_step_that_runs_another_steps_model(tmp_path, capsys):
    """It kept the step's own files, and those of the model for the model's step alone, with none of who chooses."""
    proj = copy_city(tmp_path / "city")
    travel = proj / "packages" / "travel"
    step = "  - python: steps.worth\n    reads: [zones, tours]\n    writes: [zones.worth]\n"
    package, spec = travel / "package.yaml", travel / "models" / "tour_mode.yaml"
    package.write_text(package.read_text().replace("  - model:", step + "  - model:", 1))
    (travel / "steps.py").write_text((travel / "steps.py").read_text() + WORTH["travel.worth"])
    folder = proj / "runs" / "base"
    assert cli.main(["run", str(proj), *QUICK]) == 0
    as_0_2_0_saved(folder)
    first, worth, last = (next(folder.glob(f"state/checkpoints/*{s}")) for s in ("make_tours", "worth", "tour_mode"))
    assert stale(proj, folder) == {} and status(folder, proj).unseen == ""
    assert stale(proj, worth) == {"tour_mode": "did not run", "accessibility": "did not run"}
    assert status(worth, proj).unseen.startswith("the models that step worth runs, of which")
    assert cli.main(["run", "--from", str(last), "--name", "carried", "-q"]) == 0
    assert cli.main(["run", str(proj), "--name", "whole", *QUICK]) == 0
    capsys.readouterr()
    assert cli.main(["compare", str(folder), "--base", str(proj / "runs" / "whole")]) == 0
    assert "edited" not in capsys.readouterr().out
    ent = proj / "packages" / "travel" / "entities.yaml"
    ent.write_text((was := ent.read_text()).replace("income_k < 60", "income_k < 100"))
    for ck in (last, worth):  # one after the mode choice, and one before it
        assert cli.main(["run", "--from", str(ck), "--name", "later", "-q"]) == 0
        capsys.readouterr()
        assert cli.main(["compare", str(proj / "runs" / "later"), "--base", str(proj / "runs" / "whole")]) == 0
        told = " ".join(capsys.readouterr().out.split())
        assert "later was carried on from a run that was saved before runs kept a record" in told
        assert "edited between the two runs: the declaration of households" in told
        assert ("or to tour_mode.csv and tour_mode.yaml, between" in told) == (ck == worth)
    ent.write_text(was)
    spec.write_text(spec.read_text() + "\n# edited\n")
    assert stale(proj, folder)["worth"] == "spec changed: tour_mode.yaml"
    assert cli.main(["run", "--from", str(folder), "--name", "again", "-q"]) == 0
    assert f"carrying on from {first.name}" in capsys.readouterr().out


def test_a_run_carried_on_from_a_checkpoint_of_0_2_0_says_what_its_first_steps_did_not_keep(by_0_2_0):
    proj, folder = by_0_2_0
    ck = next(folder.glob("state/checkpoints/*tour_mode"))
    on = ["run", "-q", "--from"]
    assert cli.main([*on, str(ck), "--name", "same"]) == 0  # nothing was edited: what they read is known now
    assert status(proj / "runs" / "same", proj).unseen == "" and stale(proj, proj / "runs" / "same") == {}
    ent = proj / "packages" / "travel" / "entities.yaml"
    was = ent.read_text()
    ent.write_text(was.replace("< c.low", "<= c.low"))
    assert cli.main([*on, str(ck), "--name", "edited", "--checkpoint", "all"]) == 0
    later = next((proj / "runs" / "edited").glob("state/checkpoints/*accessibility"))
    assert cli.main([*on, str(later), "--name", "again"]) == 0
    for name in ("edited", "again"):
        got = status(proj / "runs" / name, proj)
        unseen = "what the tables declare (entities.yaml, and the constants in its formulas) for steps make_tours and tour_mode"
        assert not got.stale and got.unseen.startswith(unseen), got
    ent.write_text(was)  # a step that ran after the checkpoint has its record
    got = stale(proj, proj / "runs" / "edited")
    assert got == {"accessibility": "declarations changed: households", "firm_location": "after accessibility"}
    _add_packages(proj, "busy")  # 0.2.0 kept no record of whether the command named the packages (--packages)
    (proj / "project.yaml").write_text((proj / "project.yaml").read_text().replace("landuse]", "landuse, busy]"))
    for name in ("same", "again"):
        assert "whether the project got package busy since" in status(proj / "runs" / name, proj).unseen


def test_what_a_run_kept_no_record_of_is_said(by_0_2_0, capsys):
    proj, folder = by_0_2_0
    code, spec = proj / "packages" / "travel" / "steps.py", proj / "packages" / "travel" / "models" / "tour_mode.yaml"
    (proj / "constants.yaml").write_text("low_below: 60\ndear: 5\n")
    code.write_text(code.read_text() + "\n\ndef cost(step):\n    return step.declarations.constants['dear']\n")
    assert cli.main(["run", str(proj), "--option", "firms=50", *QUICK]) == 0
    as_0_2_0_saved(folder)  # which kept no constant that a step's Python reads
    capsys.readouterr()
    unseen = "not checked: the constants that the Python of steps make_tours and accessibility reads"
    assert cli.main(["status", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "no edit found" in out and unseen in out and "up to date" not in out
    assert cli.main(["run", "--from", str(folder), "--name", "again", "-q"]) == 0
    out = capsys.readouterr().out
    assert unseen in out and "nothing found to rerun" in out
    assert unseen in run_view(proj, "base")["error"]  # of the app
    spec.write_text(spec.read_text() + "\n# edited\n")
    assert cli.main(["status", str(folder)]) == 1
    assert "spec changed: tour_mode.yaml" in (out := capsys.readouterr().out) and unseen in out
    _add_packages(proj, "busy")
    (proj / "project.yaml").write_text((proj / "project.yaml").read_text().replace("landuse]", "landuse, busy]"))
    assert status(folder, proj).unseen.startswith(
        "whether the project got package busy since or the command left it out"
    )


def test_a_run_of_another_version_says_so_and_is_not_stale_for_it(run, capsys):
    proj, folder = run
    meta = json.loads((folder / "run.json").read_text())
    (folder / "run.json").write_text(json.dumps({**meta, "choicegraph": "0.0.9"}))
    assert cli.main(["status", str(folder)]) == 0
    assert "made with choicegraph 0.0.9; this is" in capsys.readouterr().out


def test_every_file_a_spec_names_is_one_of_its_steps_files():
    """Its table of probabilities, its alternatives, the specs it names and their own files."""
    decl = ProjectDecl.load(EXAMPLES / "mtc_small")
    models = Models(decl, decl.declarations(["activitysim"]))
    steps = {s.label: s for s in models.declarations.packages["activitysim"].steps}

    def files(label):
        return {f.name for f in steps[label].files(models)}

    assert "trip_scheduling_probs.csv" in files("trip_scheduling")
    assert "stop_frequency_alternatives.csv" in files("stop_frequency")
    more = {"non_mandatory_tour_frequency_extension_probs.csv", "non_mandatory_tour_frequency_alternatives.csv"}
    assert more <= files("non_mandatory_tour_frequency")
    destination = {"trip_destination_sample.yaml", "trip_mode_choice.yaml", "trip_mode_choice.csv"}
    assert destination <= files("trip_destination")


def test_a_copy_of_a_parents_file_is_stale_only_once_edited(tmp_path, capsys):
    """`choicegraph copy` moves where a step's files are read from; the step is as it was until the copy is edited."""
    copy_city(tmp_path / "city")
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text("extends: ../city\n")
    p = choicegraph.open(child, options={"households": 30})
    p.simulate()
    folder = tmp_path / "run"
    p.save(folder)
    assert cli.main(["copy", "tour_mode", "--project", str(child)]) == 0
    models = child / "packages" / "travel" / "models"
    assert (models / "tour_mode.yaml").is_file() and (models / "tour_mode.csv").is_file()
    assert stale(child, folder) == {}
    csv = models / "tour_mode.csv"
    csv.write_text(csv.read_text().replace("-1.5", "-1.6", 1))
    assert stale(child, folder)["tour_mode"] == "coefficients changed: tour_mode.csv"
    (models / "tour_mode.yaml").write_text((models / "tour_mode.yaml").read_text() + "\n# edited\n")
    assert stale(child, folder)["tour_mode"] == "spec changed: tour_mode.yaml"


def test_a_changed_run_order_makes_every_step_from_there_stale(tmp_path):
    proj = copy_city(tmp_path / "city", "travel", "landuse", "housing")
    p = choicegraph.open(proj, options={"households": 30})
    p.simulate()
    p.save(tmp_path / "run")
    folder = tmp_path / "run"
    text = (proj / "project.yaml").read_text()
    (proj / "project.yaml").write_text(
        text.replace("run: [travel, landuse, housing]", "run: [travel, housing, landuse]")
    )
    got = stale(proj, folder)
    assert "make_tours" not in got and "tour_mode" not in got
    first = status(folder, proj).stale[0]
    assert first.own and first.reason == "run order changed here"
    assert all(r.startswith("after ") for s, r in got.items() if s != first.step)


def test_run_from_a_run_starts_at_the_latest_checkpoint_before_the_first_stale_step(tmp_path, capsys):
    proj = copy_city(tmp_path / "city")
    run = tmp_path / "run"
    opt = ["--option", "households=30", "-q"]
    assert cli.main(["run", str(proj), "--out", str(run), "--checkpoint", "all", *opt]) == 0
    capsys.readouterr()

    assert cli.main(["run", "--from", str(run), "--out", str(tmp_path / "same"), "-q"]) == 0
    assert "nothing to rerun" in capsys.readouterr().out
    assert not (tmp_path / "same").exists()

    spec = proj / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text() + "\n# edited\n")
    assert cli.main(["run", "--from", str(run), "--out", str(tmp_path / "again"), "-q"]) == 0
    out = capsys.readouterr().out
    assert "latest checkpoint before tour_mode" in out and "make_tours" in out
    assert (tmp_path / "again" / "run.json").exists()

    steps = proj / "packages" / "travel" / "steps.py"
    steps.write_text(steps.read_text() + "\n# edited\n")
    assert cli.main(["run", "--from", str(run), "--out", str(tmp_path / "early"), "-q"]) == 2
    out = capsys.readouterr().err
    assert "no checkpoint" in out and "--checkpoint all" in out


BUSY = """import polars as pl


def busy(step):
    step.project.attach("zones", step.table("zones").select("zone_id", busy=pl.lit(step.table("tours").height)))
"""
QUICK = ["--checkpoint", "all", "--option", "households=30", "-q", "--no-compile"]


@pytest.fixture()
def travel_alone(tmp_path):
    """The city, whose run: names the package travel alone, and a run of it."""
    proj = copy_city(tmp_path / "city")
    assert cli.main(["run", str(proj), *QUICK]) == 0
    return proj, proj / "runs" / "base"


def _add_packages(proj, *names):
    """More packages after travel in the city: landuse, which has tables of its own, or `busy`, which reads the tours."""
    file = proj / "project.yaml"
    file.write_text(file.read_text().replace("run: [travel]", f"run: [travel, {', '.join(names)}]"))
    for name in names:
        folder = proj / "packages" / name
        if name != "busy":
            shutil.copytree(CITY / "packages" / name, folder)
            continue
        folder.mkdir()
        step = "{python: steps.busy, reads: [tours, zones], writes: [zones.busy]}"
        (folder / "package.yaml").write_text(f"package: busy\nsteps:\n  - {step}\n")
        (folder / "steps.py").write_text(BUSY)


def test_the_steps_of_a_package_added_to_the_run_are_new(travel_alone, tmp_path, capsys):
    proj, run = travel_alone
    before = (proj / "project.yaml").read_text()
    _add_packages(proj, "busy")
    assert stale(proj, run) == {"busy": "new step"}
    assert run_view(proj, "base")["stale"] == [{"step": "busy.busy", "reason": "new step", "own": True}]
    capsys.readouterr()
    assert cli.main(["run", "--from", str(run), "--out", str(tmp_path / "again"), "-q"]) == 0
    assert "latest checkpoint before busy" in capsys.readouterr().out
    assert choicegraph.load(tmp_path / "again").view("zones")["busy"][0] > 0
    assert stale(proj, tmp_path / "again") == {}
    (proj / "project.yaml").write_text(before)  # and taken out again
    shutil.rmtree(proj / "packages" / "busy")
    got = status(tmp_path / "again", proj)
    assert got.stale == [] and got.gone == ["busy.busy"]


def test_a_run_is_not_carried_on_with_a_package_whose_inputs_it_did_not_read(travel_alone):
    proj, run = travel_alone
    _add_packages(proj, "landuse")
    assert stale(proj, run)["firm_relocation"] == "new step"
    last = max((run / "state" / "checkpoints").iterdir())
    with pytest.raises(SpecError, match="has no parcels, buildings, firms, zones.jobs, .* which landuse, new in the"):
        choicegraph.resume(last)


def test_a_checkpoint_is_looked_at_with_the_packages_it_was_saved_with(travel_alone):
    proj, run = travel_alone
    last = max((run / "state" / "checkpoints").iterdir())
    before = choicegraph.load(last).view("zones")
    _add_packages(proj, "landuse")
    ent = proj / "packages" / "landuse" / "entities.yaml"
    ent.write_text(ent.read_text().replace("zone: zone_id}", "zone: zone_id, crowded: jobs / dwellings}"))
    now = choicegraph.load(last)
    assert now.packages == ["travel"] and now.view("zones").equals(before)


def test_a_run_of_named_packages_is_compared_with_those_alone(tmp_path):
    proj, run = copy_city(tmp_path / "city"), tmp_path / "run"
    _add_packages(proj, "landuse", "busy")
    assert cli.main(["run", str(proj), "--packages", "travel", "--out", str(run), *QUICK]) == 0
    assert stale(proj, run) == {}
    assert choicegraph.resume(max((run / "state" / "checkpoints").iterdir())).packages == ["travel"]


def test_the_steps_that_another_flow_alone_runs_are_not_new(travel_alone, capsys):
    proj, run = travel_alone
    _add_packages(proj, "landuse", "busy")
    file = proj / "project.yaml"
    flows = "run: {default: [travel], whole: [travel, landuse, busy]}"
    file.write_text(file.read_text().replace("run: [travel, landuse, busy]", flows))
    assert stale(proj, run) == {"accessibility": "declarations changed: zones"}  # landuse gives the zones more columns
    assert cli.main(["run", str(proj), *QUICK]) == 0  # and of a run that knows of the other flow
    capsys.readouterr()
    assert cli.main(["status", str(run)]) == 0
    assert "(3 steps;" in capsys.readouterr().out


def test_a_finished_run_folder_holds_its_step_graph_page(run):
    _, folder = run
    assert "<html" in (folder / "graph.html").read_text(encoding="utf-8")[:2000].lower()


def test_trace_says_which_steps_write_and_read_a_column(tmp_path, capsys, monkeypatch):
    proj = copy_city(tmp_path / "city")
    assert cli.main(["trace", "tours.tour_mode", str(proj)]) == 0
    out = capsys.readouterr().out
    assert "written by:\n  travel.make_tours (the whole table)\n  travel.tour_mode\n" in out
    assert "travel.accessibility" in out.split("read by:")[1]
    for wrong in ("tour.tour_mode", "tours.tour_mod"):  # a step that takes the whole table does not make it a column
        assert cli.main(["trace", wrong, str(proj)]) == 2
        assert "did you mean tours.tour_mode" in capsys.readouterr().err
    assert cli.main(["trace", str(proj), "tours.tour_mode"]) == 2
    assert f"choicegraph trace tours.tour_mode {proj}" in capsys.readouterr().err
    monkeypatch.chdir(proj)
    assert cli.main(["trace", "tours.tour_mode", "--json"]) == 0
    assert [use["step"] for use in json.loads(capsys.readouterr().out)["written"]] == [
        "travel.make_tours",
        "travel.tour_mode",
    ]


def test_trace_tells_a_column_that_a_step_names_from_one_it_meets_in_the_whole_table():
    """firm_location's spec names columns of buildings, and its then: function reads the whole table."""
    g, decl = describe(CITY), ProjectDecl.load(CITY).declarations()
    for t in g.touched:  # the whole table first: the order of a set is another in each process
        t.reads = sorted(t.reads, key=lambda pair: pair[1] != ALL)

    def whole(column: str) -> bool:
        return next(u.whole for u in trace(g, f"buildings.{column}", decl).read if u.step == "landuse.firm_location")

    columns = ("price", "use", "vacant_floorspace", "zone", "floorspace")
    assert [c for c in columns if whole(c)] == ["floorspace"]


def test_trace_names_the_steps_that_read_a_column_through_a_derived_one(capsys):
    """tour_mode reads income_group of its household, which is worked out from income_k, and that from income;
    accessibility reads every column of tours, which has its household's income_group."""
    assert cli.main(["trace", "households.income", str(CITY)]) == 0
    read = capsys.readouterr().out.split("read by:")[1]
    assert "  travel.tour_mode (through households.income_group, households.income_k)\n" in read
    assert "  travel.accessibility (through tours.income_group)\n" in read
    assert cli.main(["trace", "households.income_k", str(CITY), "--json"]) == 0
    uses = {use["step"]: use for use in json.loads(capsys.readouterr().out)["read"]}
    assert uses["travel.tour_mode"]["through"] == []  # it names income_k itself
    assert uses["travel.accessibility"]["through"] == ["tours.income_group"]


def _fails(proj):
    steps = proj / "packages" / "travel" / "steps.py"
    good = steps.read_text()
    steps.write_text(
        good.replace("def accessibility(step):", "def accessibility(step):\n    raise RuntimeError('oops')")
    )
    return steps, good


def test_a_run_that_failed_is_compared_by_its_latest_checkpoint(tmp_path, capsys):
    proj = copy_city(tmp_path / "city")
    steps, good = _fails(proj)
    opt = ["--option", "households=30", "-q", "--no-compile"]
    assert cli.main(["run", str(proj), "--name", "a", "--checkpoint", "all", *opt]) == 1
    capsys.readouterr()
    failed = proj / "runs" / "a"
    assert stale(proj, failed) == {"accessibility": "did not run"}
    assert cli.main(["status", str(failed)]) == 1
    assert "the run did not finish; this is its latest checkpoint, " in capsys.readouterr().out
    steps.write_text(good)  # mended: the steps that ran are of a file that changed
    assert set(stale(proj, failed)) == {"make_tours", "accessibility", "tour_mode"}


def test_a_run_that_failed_without_a_checkpoint_says_what_to_do(tmp_path, capsys):
    proj = copy_city(tmp_path / "city")
    _fails(proj)
    assert cli.main(["run", str(proj), "--name", "a", "--option", "households=30", "-q", "--no-compile"]) == 1
    capsys.readouterr()
    assert cli.main(["status", str(proj / "runs" / "a")]) == 2
    assert "this run failed and has no checkpoint" in capsys.readouterr().err
