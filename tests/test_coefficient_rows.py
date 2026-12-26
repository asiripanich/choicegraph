"""coefficients: in project.yaml: a project changes single rows of a coefficients CSV, its own or its parent's."""

from pathlib import Path

import polars as pl
import pytest
import yaml

import choicegraph
from choicegraph.cli import main
from choicegraph.core.lint.graph import describe
from choicegraph.core.saved import resume
from choicegraph.core.settings import coefficient_rows
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.settings.scenarios import read_coefficients
from choicegraph.core.status import status
from choicegraph.engine import load_coefficients
from choicegraph.errors import SpecError
from citydata import copy_city
from projects import write_project

RUN = ["-q", "--no-compile", "--option", "households=150"]
TOUR_MODE = Path("models/tour_mode.csv")


def child_of(parent: Path, folder: Path, rows: dict[str, str | None], **top) -> Path:
    """A project that extends `parent` and changes the rows given, model -> CSV text."""
    folder.mkdir(parents=True)
    files = {}
    for model, text in rows.items():
        files[model] = None if text is None else f"{model}.csv"
        if text is not None:
            (folder / f"{model}.csv").write_text(text)
    body = {"extends": str(parent), "coefficients": files, **top}
    (folder / "project.yaml").write_text(yaml.safe_dump(body, sort_keys=False))
    return folder


def values(project: Path, name: str) -> list[float]:
    changed = ProjectDecl.load(project).load_package("travel").changed
    table = load_coefficients(changed[TOUR_MODE])
    return table.filter(pl.col("name") == name)["value"].to_list()


def modes(project: Path, name: str = "base") -> list[str]:
    return choicegraph.load(project / "runs" / name).log.choices("tour_mode").sort("key")["option"].to_list()


def add_a_second_model(parent: Path) -> None:
    """mode_again, on the same tour_mode.csv."""
    models = parent / "packages/travel/models"
    (models / "mode_again.yaml").write_text(
        (models / "tour_mode.yaml").read_text().replace("model: tour_mode", "model: mode_again")
    )
    package = parent / "packages/travel/package.yaml"
    step = "  - model: models/tour_mode.yaml\n"
    package.write_text(package.read_text().replace(step, step + "  - model: models/mode_again.yaml\n"))


def test_a_run_with_changed_rows_is_the_run_of_a_project_with_the_whole_csv(tmp_path, parent):
    child = child_of(parent, tmp_path / "child", {"tour_mode": "name,value\nb_cost,-0.7\n"})
    whole = copy_city(tmp_path / "whole")
    csv = whole / "packages/travel" / TOUR_MODE
    old = load_coefficients(csv).filter(pl.col("name") == "b_cost")["value"][0]
    csv.write_text("\n".join("b_cost,,-0.7" if r.startswith("b_cost,") else r for r in csv.read_text().splitlines()))
    assert old != -0.7
    for project in (parent, child, whole):
        assert main(["run", str(project), *RUN]) in (0, None)
    assert modes(child) == modes(whole) != modes(parent)

    # the saved run stands by itself: its config/ holds the changed CSV as a package file, and no coefficients:
    config = child / "runs/base/config"
    assert "coefficients" not in yaml.safe_load((config / "project.yaml").read_text())
    saved = load_coefficients(config / "packages/travel" / TOUR_MODE)
    assert saved.filter(pl.col("name") == "b_cost")["value"].to_list() == [-0.7]


def test_the_childs_rows_go_over_its_parents_and_null_drops_them(tmp_path, parent):
    mid = child_of(parent, tmp_path / "mid", {"tour_mode": "name,value\nb_cost,-0.7\nb_pass,0.5\n"})
    low = child_of(mid, tmp_path / "low", {"tour_mode": "name,value\nb_cost,-0.9\n"})
    assert values(low, "b_cost") == [-0.9] and values(low, "b_pass") == [0.5]
    bare = child_of(mid, tmp_path / "bare", {"tour_mode": None})
    assert ProjectDecl.load(bare).load_package("travel").changed == {}


def test_a_scenarios_row_goes_over_the_projects_for_every_step_that_reads_the_file(tmp_path, parent):
    add_a_second_model(parent)
    both = child_of(parent, tmp_path / "both", {"tour_mode": "name,value\nb_cost,-0.7\nb_pass,0.5\n"})
    (both / "scenarios").mkdir()
    (both / "scenarios/dear.yaml").write_text("coefficients: {tour_mode: dear.csv}\n")
    (both / "scenarios/dear.csv").write_text("name,value\nb_cost,-0.9\n")
    plain = child_of(parent, tmp_path / "plain", {"tour_mode": "name,value\nb_cost,-0.9\nb_pass,0.5\n"})
    assert main(["run", str(both), *RUN, "--scenario", "dear"]) in (0, None)
    assert main(["run", str(plain), *RUN]) in (0, None)
    for model in ("tour_mode", "mode_again"):
        chosen = [
            choicegraph.load(run).log.choices(model).sort("key")["option"].to_list()
            for run in (both / "runs/dear", plain / "runs/base")
        ]
        assert chosen[0] == chosen[1] and chosen[0], model
    # the saved run's packages have the project's rows, and its scenarios/ the scenario's
    saved = load_coefficients(both / "runs/dear/config/packages/travel" / TOUR_MODE)
    assert saved.filter(pl.col("name") == "b_cost")["value"].to_list() == [-0.7]
    assert (both / "runs/dear/config/scenarios/dear.csv").exists()
    assert status(both / "runs/dear").stale == []


def test_the_nearest_projects_row_wins_whichever_model_of_the_file_it_names(tmp_path, parent):
    add_a_second_model(parent)
    mid = child_of(parent, tmp_path / "mid", {"mode_again": "name,value\nb_cost,-0.1\nb_pass,0.5\n"})
    low = child_of(mid, tmp_path / "low", {"tour_mode": "name,value\nb_cost,-0.9\n"})
    assert values(low, "b_cost") == [-0.9] and values(low, "b_pass") == [0.5]
    (low / "scenarios").mkdir()
    (low / "scenarios/dear.yaml").write_text("coefficients: {tour_mode: dear.csv}\n")
    (low / "scenarios/dear.csv").write_text("name,value\nb_pass,0.6\n")
    changed = ProjectDecl.load(low, scenario="dear").load_package("travel").changed
    table = load_coefficients(changed[TOUR_MODE]).filter(pl.col("name").is_in(["b_cost", "b_pass"]))
    assert dict(table.select("name", "value").rows()) == {"b_cost": -0.9, "b_pass": 0.6}


def test_a_parents_rows_change_a_file_also_where_the_child_does_not_list_the_model(tmp_path, parent):
    """Another model may read the file: a destination, the logsum of its modes."""
    mid = child_of(parent, tmp_path / "mid", {"tour_mode": "name,value\nb_cost,-0.7\n"})
    low = child_of(mid, tmp_path / "low", {})
    (low / "packages/travel").mkdir(parents=True)
    listed = (parent / "packages/travel/package.yaml").read_text().replace("  - model: models/tour_mode.yaml\n", "")
    (low / "packages/travel/package.yaml").write_text(listed)
    assert describe(low).problems == [] and values(low, "b_cost") == [-0.7]
    # the project's own rows are for the models it lists, and a name that is nowhere is wrong anywhere
    (low / "mine.csv").write_text("name,value\nb_cost,-0.9\n")
    (low / "project.yaml").write_text((low / "project.yaml").read_text().replace("{}", "{tour_mode: mine.csv}"))
    assert [p for p in describe(low).problems if "the project has no model tour_mode" in p]
    (low / "project.yaml").write_text(f"extends: {mid}\n")
    (mid / "project.yaml").write_text((mid / "project.yaml").read_text().replace("tour_mode:", "tour_mod:"))
    (problem,) = describe(low).problems
    assert problem.startswith(f"{mid / 'project.yaml'}:3: ") and "no model tour_mod; closest: tour_mode" in problem


def test_a_row_given_under_two_models_of_a_file_is_an_error(tmp_path, parent):
    add_a_second_model(parent)
    rows = {"tour_mode": "name,index,value\nasc,low|mid/bus,1\n", "mode_again": "name,index,value\nasc,mid/bus,2\n"}
    (problem,) = describe(child_of(parent, tmp_path / "child", rows)).problems
    assert "is given twice, by tour_mode: asc and by mode_again: asc" in problem


@pytest.mark.parametrize(
    ("rows", "says"),
    [
        ({"tour_mode": "name,value\nb_cots,-0.7\n"}, "no coefficient 'b_cots'; did you mean 'b_cost'?"),
        ({"tour_mod": "name,value\nb_cost,-0.7\n"}, "the project has no model tour_mod; closest: tour_mode"),
        ({"tour_mode": "name,value\nsample.b_cost,1\n"}, "no model 'sample' that it reads"),
        (
            {"tour_mode": "name,index,value\nasc,low/bus,1\nb_cost,,\n"},
            "coefficients.tour_mode: tour_mode: b_cost has no value",
        ),
        ({"tour_mode": "name,index,value\nb_cost,,1\nasc,new/bus,\n"}, "asc[new/bus] has no value: a changed row"),
    ],
)
def test_lint_names_the_line_of_project_yaml(tmp_path, parent, rows, says):
    child = child_of(parent, tmp_path / "child", rows)
    (problem,) = describe(child).problems
    assert says in problem
    line = next(i for i, t in enumerate((child / "project.yaml").read_text().splitlines(), 1) if "tour_mod" in t)
    assert problem.startswith(f"{child / 'project.yaml'}:{line}: ")


def test_a_row_with_a_key_of_no_row_is_noted_by_lint_and_by_the_run(tmp_path, parent, capsys):
    rows = "name,index,value\nasc,lwo/bus,0.4\nasc,low|high/walk,0.3\nb_cost,,-0.7\n"  # high/walk is new, and read
    child = child_of(parent, tmp_path / "child", {"tour_mode": rows})
    g = describe(child)
    (note,) = [n for n in g.notes if "new row" in n]
    assert g.problems == [] and note.startswith(f"{child / 'project.yaml'}:3: coefficients.tour_mode: tour_mode.csv: ")
    assert "asc[lwo] is added as a new row: no row of asc has the key 'lwo'; did you mean 'low'?" in note
    assert main(["run", str(child), *RUN]) in (0, None)
    assert "no row of asc has the key 'lwo'" in " ".join(capsys.readouterr().out.split())


def test_a_csv_is_edited_line_by_line():
    row = coefficient_rows.row
    text = "value,name\r\n# kept\r\n1.50,a\r\n2.50,logsum.m.a\r\n"
    new = coefficient_rows.edited(text, {(row("logsum.m.a", ""), "value"): 1e-12}, [])
    assert new == "value,name\r\n# kept\r\n1.50,a\r\n1e-12,logsum.m.a\r\n"
    new = coefficient_rows.edited("name,value\n\n# kept\na,1.50", {}, [("b", "x|y/bus", 0.5)])
    assert new == "name,value,index\n\n# kept\na,1.50,\nb,0.5,x|y/bus\n"  # an index: column where a row needs one
    noted = 'name,value,note\na,1.5,"two\nlines"\nb,2.5,\n'  # Alt+Enter in a cell of Excel: one row
    new = coefficient_rows.edited(noted, {(row("a", ""), "value"): 3.0}, [("c", "x", 4.0)])
    assert new == 'name,value,note,index\na,3,"two\nlines",\nb,2.5,,\nc,4,,x\n'


def test_a_file_that_is_not_there_is_an_error(tmp_path, parent):
    child = child_of(parent, tmp_path / "child", {"tour_mode": "name,value\nb_cost,-0.7\n"})
    (child / "tour_mode.csv").unlink()
    with pytest.raises(SpecError, match=r"project.yaml:3: coefficients.tour_mode: there is no file tour_mode.csv"):
        ProjectDecl.load(child)


def test_status_and_config_say_what_changed(tmp_path, parent, capsys):
    child = child_of(parent, tmp_path / "child", {"tour_mode": "name,value\nb_cost,-0.7\n"})
    assert main(["config", str(child)]) in (0, None)
    assert "1 row from tour_mode.csv" in capsys.readouterr().out
    main(["run", str(child), *RUN])
    capsys.readouterr()
    main(["status", str(child / "runs/base")])
    assert "tour_mode.csv" not in capsys.readouterr().out
    (child / "tour_mode.csv").write_text("name,value\nb_cost,-0.8\n")
    main(["status", str(child / "runs/base")])
    assert "tour_mode.csv" in capsys.readouterr().out


def test_a_checkpoint_refuses_other_rows_for_a_step_that_ran(tmp_path, parent):
    child = child_of(parent, tmp_path / "child", {"tour_mode": "name,value\nb_cost,-0.7\n"})
    project = choicegraph.open(child, options={"households": 100})
    project.run_package("travel")
    kept = resume.record(project)
    (name,) = {f for files in kept["reads"].values() for f in files if f.endswith("tour_mode.csv")}
    assert name == f"packages/travel/{Path(TOUR_MODE).as_posix()}"
    resume.check(project, kept, tmp_path)
    (child / "tour_mode.csv").write_text("name,value\nb_cost,-0.8\n")
    with pytest.raises(SpecError, match="models/tour_mode.csv changed, read by travel.tour_mode"):
        resume.check(choicegraph.open(child, options={"households": 100}), kept, tmp_path)


MODES = (
    "model: {}\nunit: persons\nalternatives: [car, bus]\ncoefficients: go.csv\nutilities:\n  - p.t[chooser.k, alt]\n"
)


def two_models(root: Path, coefficients: str) -> Path:
    """A project with the models go and again on one CSV, whose rows are of the codes 1 and 2."""
    csv = "name,index,value,car,bus\nt,1,,2,0\nt,2,,-2,0\n"
    models = {"go.yaml": MODES.format("go"), "again.yaml": MODES.format("again"), "go.csv": csv}
    entities = "entities:\n  persons: {key: person_id, attrs: [k]}\n"
    steps = "  - model: models/go.yaml\n  - model: models/again.yaml\n"
    write_project(root, "def build(world, **_): ...\n", entities, steps, models, project=f"{coefficients}\n")
    (root / "one.csv").write_text("name,index,value\nt,1/car,-1\n")
    (root / "float.csv").write_text("name,index,value\nt,1.0/car,-2\n")
    return root


def test_a_changed_row_replaces_the_row_of_its_code_however_it_is_written(tmp_path):
    project = two_models(tmp_path, "coefficients: {go: float.csv}")
    assert describe(project).problems == []
    (changed,) = ProjectDecl.load(project).load_package("travel").changed.values()
    table = load_coefficients(changed).filter(pl.col("alt") == "car")
    assert table.select("index", "value").rows() == [("1", -2.0), ("2", -2.0)]


def test_a_space_for_no_index_is_no_index(tmp_path, parent):
    assert values(
        child_of(parent, tmp_path / "child", {"tour_mode": "name,index,value\nb_cost, ,-0.7\n"}), "b_cost"
    ) == [-0.7]


def test_a_scenario_may_change_a_hundred_rows_to_whole_numbers_before_one_with_a_fraction(tmp_path):
    (tmp_path / "quiet.csv").write_text(
        "name,index,value\n" + "".join(f"b,{i},-999\n" for i in range(100)) + "b,x,-0.25\n"
    )
    changed = read_coefficients(tmp_path / "quiet.csv", "scenarios/quiet.yaml")
    assert changed["value"].to_list() == [-999.0] * 100 + [-0.25]


def test_a_file_may_not_change_the_same_row_in_two_forms(tmp_path):
    project = two_models(tmp_path, "coefficients: {go: both.csv}")
    (project / "both.csv").write_text("name,index,value\nt,1/car,-1\nt,1.0/car,-2\n")
    with pytest.raises(SpecError, match=r"changed twice: t\[1/car\] \(1 and 1\.0 are one code\)"):
        ProjectDecl.load(project).load_package("travel")


def test_two_models_may_not_change_the_same_row_in_two_forms(tmp_path):
    project = two_models(tmp_path, "coefficients: {go: one.csv, again: float.csv}")
    with pytest.raises(SpecError, match=r"a row of go\.csv is given twice, by go: t and by again: t"):
        ProjectDecl.load(project).load_package("travel")


def test_a_row_that_two_files_write_in_two_forms_is_counted_once(tmp_path):
    project = two_models(tmp_path, "coefficients: {go: one.csv}")
    assert coefficient_rows.count([project / "one.csv", project / "float.csv"]) == 1
