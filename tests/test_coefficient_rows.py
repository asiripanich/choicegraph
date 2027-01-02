"""coefficients: in project.yaml: a project changes single rows of a coefficients CSV, its own or its parent's."""

from pathlib import Path

import polars as pl
import pytest
import yaml

import choicegraph
from choicegraph.cli import main
from choicegraph.core.check.graph import describe
from choicegraph.core.choices import coefficient_changes
from choicegraph.core.saved import resume
from choicegraph.core.settings import coefficient_rows
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.status import status
from choicegraph.engine import load_coefficients
from choicegraph.errors import SpecError
from citydata import copy_city, copy_with_destination
from projects import write_project

RUN = ["-q", "--no-compile", "--option", "households=150"]
TOUR_MODE = Path("models/tour_mode.csv")


def child_of(parent: Path, folder: Path, rows: dict[str, str | dict | None], **top) -> Path:
    """A project that extends `parent` and changes the rows given: model -> the text of a CSV, or its values."""
    folder.mkdir(parents=True)
    files: dict[str, object] = {}
    for model, given in rows.items():
        files[model] = f"{model}.csv" if isinstance(given, str) else given
        if isinstance(given, str):
            (folder / f"{model}.csv").write_text(given)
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


def test_csvs_that_give_the_same_numbers_have_one_digest(tmp_path):
    def digest(rows: str) -> str:
        (tmp_path / "some.csv").write_text(f"name,index,value,bus,note\n{rows}")
        return coefficient_changes.digest(tmp_path / "some.csv")

    one = digest("cost,low|high,-0.5,,\nasc,*,,1,for anybody\nasc,low,,2,\n")
    other = "asc,low,,2,\nasc,high,,1,as * has it\ncost,high,-0.5,,\ncost,low,-0.5,,\nasc,*,,1,\n"
    assert digest(other) == one
    assert digest(other.replace("asc,low,,2", "asc,low,,1")) != one
    assert digest(other + "asc,mid,,3,\n") != one


def test_a_run_with_changed_rows_is_the_run_of_a_project_with_the_whole_csv(tmp_path, parent, capsys):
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

    def said(command: str, folder: Path) -> str:
        capsys.readouterr()
        main([command, str(folder)])
        return capsys.readouterr().out

    assert "1 row from tour_mode.csv" in said("config", child)
    assert "tour_mode.csv" not in said("status", child / "runs/base")
    (child / "tour_mode.csv").write_text("name,value\nb_cost,-0.8\n")
    assert "tour_mode.csv" in said("status", child / "runs/base")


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


def test_the_nearest_projects_row_wins_whichever_model_of_the_file_it_names_and_null_drops_them(tmp_path, parent):
    add_a_second_model(parent)
    mid = child_of(parent, tmp_path / "mid", {"mode_again": "name,index,value\nb_cost, ,-0.1\nb_pass,,0.5\n"})
    low = child_of(mid, tmp_path / "low", {"tour_mode": "name,value\nb_cost,-0.9\n"})
    assert values(low, "b_cost") == [-0.9] and values(low, "b_pass") == [0.5]
    bare = child_of(mid, tmp_path / "bare", {"mode_again": None})
    assert ProjectDecl.load(bare).load_package("travel").changed == {}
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
    assert not [n for n in describe(low).notes if "the run has no" in n]  # not said of what another project gives
    # the project's own numbers stay while its run has no such model, and check says that they do nothing in it
    (low / "mine.csv").write_text("name,value\nb_cost,-0.9\n")
    (low / "project.yaml").write_text((low / "project.yaml").read_text().replace("{}", "{tour_mode: mine.csv}"))
    found = describe(low)
    assert found.problems == [] and values(low, "b_cost") == [-0.9]
    (note,) = [n for n in found.notes if "the run has no tour_mode" in n]
    assert note.startswith(f"{low / 'project.yaml'}:")
    # a name that is nowhere is wrong anywhere
    (low / "project.yaml").write_text(f"extends: {mid}\n")
    (mid / "project.yaml").write_text((mid / "project.yaml").read_text().replace("tour_mode:", "tour_mod:"))
    (problem,) = describe(low).problems
    assert problem.startswith(f"{mid / 'project.yaml'}:3: ") and "no model tour_mod; closest: tour_mode" in problem


def test_a_project_keeps_the_numbers_of_a_model_whose_step_it_takes_out(tmp_path):
    """Taking a step out and putting it back loses nothing, whether project.yaml or package.yaml takes it out."""
    city = copy_city(tmp_path / "city")
    project, package = city / "project.yaml", city / "packages/travel/package.yaml"
    project.write_text(project.read_text() + "coefficients: {tour_mode: {b_cost: -0.7}}\n")
    whole, listed = project.read_text(), package.read_text()
    assert [n for n in describe(city).notes if "the run has no" in n] == [] and values(city, "b_cost") == [-0.7]
    project.write_text(whole + "steps: {tour_mode: null}\n")
    assert describe(city).problems == [] and [n for n in describe(city).notes if "the run has no tour_mode" in n]
    project.write_text(whole)
    package.write_text(listed.replace("  - model: models/tour_mode.yaml\n", ""))
    assert describe(city).problems == [] and [n for n in describe(city).notes if "the run has no tour_mode" in n]


def test_a_row_given_under_two_models_of_a_file_is_an_error(tmp_path, parent):
    add_a_second_model(parent)
    rows = {"tour_mode": "name,index,value\nasc,low|mid/bus,1\n", "mode_again": "name,index,value\nasc,mid/bus,2\n"}
    (problem,) = describe(child_of(parent, tmp_path / "child", rows)).problems
    assert "is given twice, by tour_mode: asc and by mode_again: asc" in problem


@pytest.mark.parametrize(
    ("rows", "says"),
    [
        ({"tour_mode": "name,value\nb_cots,-0.7\n"}, "no coefficient 'b_cots'; did you mean 'b_cost'?"),
        ({"tour_mode": "name,value\nsample.b_cost,1\n"}, "no model 'sample' that it reads"),
        (
            {"tour_mode": "name,index,value\nasc,low/bus,1\nb_cost,,\n"},
            "coefficients.tour_mode: tour_mode: b_cost has no value",
        ),
        ({"tour_mode": "name,index,value\nb_cost,,1\nasc,new/bus,\n"}, "asc[new/bus] has no value: a changed row"),
    ],
)
def test_check_names_the_line_of_project_yaml(tmp_path, parent, rows, says):
    child = child_of(parent, tmp_path / "child", rows)
    (problem,) = describe(child).problems
    assert says in problem
    line = next(i for i, t in enumerate((child / "project.yaml").read_text().splitlines(), 1) if "tour_mod" in t)
    assert problem.startswith(f"{child / 'project.yaml'}:{line}: ")


def test_check_checks_a_model_and_a_logsum_with_the_changed_rows(tmp_path):
    city = copy_with_destination(tmp_path / "city")
    child = child_of(city, tmp_path / "child", {"tour_mode": {"mu[pt]": 1.4}})
    (problem,) = describe(child).problems
    assert "tour_mode: nest pt's scale p.mu[pt] must be in (0, 1], got 1.4" in problem
    package = city / "packages/travel/package.yaml"  # and with tour_mode read for its logsum alone
    package.write_text(package.read_text().replace("  - model: models/tour_mode.yaml\n", ""))
    (problem,) = describe(child).problems
    assert "tour_destination: logsums: tour_mode: " in problem and "must be in (0, 1], got 1.4" in problem


def test_check_names_the_projects_csv_for_a_row_that_no_term_reads(tmp_path, parent):
    with (parent / "packages/travel" / TOUR_MODE).open("a") as f:
        f.write("b_old,,1,,,,,,,,\n")
    (parent / "project.yaml").open("a").write("coefficients: {tour_mode: {b_cost: -0.7}}\n")
    (note,) = [n for n in describe(parent).notes if "no term reads" in n]
    assert note == "packages/travel/models/tour_mode.csv: no term reads b_old"


def test_a_row_with_a_key_of_no_row_is_noted_by_check_and_by_the_run(tmp_path, parent, capsys):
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


def test_rows_are_taken_out_of_a_csv_and_its_notes_stay():
    row = coefficient_rows.row
    text = 'value,name,index\r\n# kept\r\n1.50,a,\r\n2.50,"a",x|y/bus\r\n3,b,\r\n'
    assert coefficient_rows.without(text, {row("a", "y|x/bus"), row("c", "")}) == text.replace(
        '2.50,"a",x|y/bus\r\n', ""
    )
    assert coefficient_rows.without(text, {row("a", ""), row("a", "x|y/bus"), row("b", "")}) is None


def test_a_file_that_is_not_there_is_an_error(tmp_path, parent):
    child = child_of(parent, tmp_path / "child", {"tour_mode": "name,value\nb_cost,-0.7\n"})
    (child / "tour_mode.csv").unlink()
    with pytest.raises(SpecError, match=r"project.yaml:3: coefficients.tour_mode: there is no file tour_mode.csv"):
        ProjectDecl.load(child)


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


# --------------------------------------------------------------------------- values written in project.yaml itself
def table_of(project: Path, scenario: str | None = None) -> list[tuple]:
    """Every number of tour_mode.csv as a run reads it."""
    changed = ProjectDecl.load(project, scenario=scenario).load_package("travel").changed
    return sorted(load_coefficients(changed[TOUR_MODE]).select("name", "index", "alt", "value").rows())


def test_a_value_is_the_row_of_a_csv_that_it_names(tmp_path, parent):
    given = {
        "b_cost": -1,
        "asc[ low / train ]": 0.5,
        "asc[low/bus|shared_ride]": 0.6,
        "asc[*/bike]": 0.7,  # the row for any income, and the one for high
        "mu[*]": 0.65,
        "wtp_ivt[ferry]": 0.1,
    }
    rows = (
        "b_cost,,-1\nasc,low/train,0.5\nasc,low/bus,0.6\nasc,low/shared_ride,0.6\nasc,*/bike,0.7\nasc,high/bike,0.7\n"
    )
    rows += "mu,auto,0.65\nmu,pt,0.65\nwtp_ivt,ferry,0.1\n"
    written = child_of(parent, tmp_path / "written", {"tour_mode": given})
    csv = child_of(parent, tmp_path / "csv", {"tour_mode": f"name,index,value\n{rows}"})
    assert table_of(written) == table_of(csv)


def test_a_number_with_an_exponent_is_a_number(tmp_path, parent):
    child = child_of(parent, tmp_path / "child", {})
    (child / "project.yaml").write_text(
        f"extends: {parent}\ncoefficients:\n  tour_mode:\n    b_cost: -7e-1\n    b_pass: 1.5E+0\n    mu[pt]: .5e0\n"
    )
    assert [values(child, name) for name in ("b_cost", "b_pass", "mu")] == [[-0.7], [1.5], [0.7, 0.5]]


def test_a_value_of_a_sample_and_of_a_logsum(tmp_path):
    """By the name that a CSV of changed rows gives it: the file is the model's own, so its own step reads the value too."""
    city = copy_with_destination(tmp_path / "city")
    child = child_of(city, tmp_path / "child", {"tour_destination": {"logsum.tour_mode.b_cost": -0.7, "b_ls": 0.5}})
    changed = ProjectDecl.load(child).load_package("travel").changed
    assert sorted(path.name for path in changed) == ["tour_destination.csv", "tour_mode.csv"]
    assert values(child, "b_cost") == [-0.7]
    (note,) = (n for n in describe(child).notes if "coefficients.tour_destination" in n)
    assert (
        "2 values over tour_mode.csv, tour_destination.csv: logsum.tour_mode.b_cost -0.35 -> -0.7, b_ls 1 -> 0.5"
        in note
    )


def test_a_value_for_several_numbers_leaves_what_is_switched_off(tmp_path, parent):
    csv = parent / "packages/travel" / TOUR_MODE
    csv.write_text(csv.read_text().replace("asc,high,,,,,,,,-3.0,", "asc,high,,,,,,,,-999,"))
    child = child_of(parent, tmp_path / "child", {"tour_mode": {"asc[*/bike]": 0.5}})
    bike = {index: value for name, index, alt, value in table_of(child) if (name, alt) == ("asc", "bike")}
    assert bike == {"*": 0.5, "high": -999}
    one = child_of(parent, tmp_path / "one", {"tour_mode": {"asc[high/bike]": 0.5}})  # named by itself, it is on again
    assert ("asc", "high", "bike", 0.5) in table_of(one)


def test_the_more_exact_of_two_values_counts_in_any_order(tmp_path, parent):
    def rows(name: str, given: dict, csv: str = "") -> set[tuple]:
        child = child_of(parent, tmp_path / name, {"tour_mode": given})
        (child / "more.csv").write_text(f"name,index,value\n{csv}")
        assert describe(child).problems == []
        return set(table_of(child))

    whole, one = {"asc[*/train]": 0.5}, {"asc[low/train]": 0.2}
    all_, low = rows("all", whole), ("asc", "low", "train", 0.5)
    want = all_ - {low} | {(*low[:3], 0.2)}
    assert low in all_ and rows("after", whole | one) == rows("before", one | whole) == want
    three = rows("three", one | {"asc[*/*]": 0.5, "asc[low/*]": 0.3})
    assert {("low", "train", 0.2), ("low", "bus", 0.3), ("*", "bus", 0.5)} < {row[1:] for row in three}
    # the name alone is of the numbers that are left, when these are one
    assert rows("name", {"mu[pt]": 0.9, "mu": 0.5}) >= {("mu", "auto", "", 0.5), ("mu", "pt", "", 0.9)}
    # a row of the CSV beside them is as exact as can be
    assert rows("csv", {"file": "more.csv", **whole}, "asc,low/train,0.2\n") == want


@pytest.mark.parametrize(
    ("body", "line", "says"),
    [
        ("tour_mode: {b_cots: 1}", 3, "tour_mode.b_cots: tour_mode has no coefficient b_cots; closest: b_cost"),
        (
            "tour_mode:\n    asc[low/car]: 1",
            4,
            "no row fits [low/car]; asc has asc[low/shared_ride], asc[low/train], asc[low/bus], asc[*/shared_ride] ...; to add",
        ),
        ("tour_mode:\n    b_pass: 1\n    asc: 1", 5, "name one, or asc[*/*] for all of them"),
        ("tour_mode:\n    b_*: 1", 4, "b_one_car[drive_alone] -0.4 ...): name one\n"),
        ("tour_mode:\n    b_cost[: 1", 4, "is a name, or name[key]"),
        (
            "tour_mode:\n    asc[low/*]: 0.5\n    asc[*/bus]: 0.6",
            5,
            "given twice, by tour_mode: asc[low/*] and by tour_mode: asc[*/bus]",
        ),
        ("tour_mode: {asc[low/train]: 1}", 3, "; between { and } a name with [ ] needs quotes, or give it a line"),
        ("tour_mode: {b_cost: 1, mu[*]: 1}", 3, "; between { and } a name with [ ] needs quotes, or give it a line"),
        ("tour_mode: {b_cost: null}", 3, "expected a number, got empty"),
        ("tour_mode: [b_cost]", 3, "expected a string or a mapping or empty, got a list"),
        ("tour_mode: {file: none.csv, b_cost: 1}", 3, "there is no file none.csv in the project folder"),
    ],
)
def test_a_value_that_names_nothing_real_is_an_error_at_its_line(tmp_path, parent, capsys, body, line, says):
    child = child_of(parent, tmp_path / "child", {})
    (child / "project.yaml").write_text(f"extends: {parent}\ncoefficients:\n  {body}\n")
    assert main(["check", str(child)]) in (1, 2)
    out = "".join(capsys.readouterr())
    assert f"{child / 'project.yaml'}:{line}: " in out and says in out


def test_values_beside_a_csv_over_a_parents_and_under_a_scenarios(tmp_path, parent):
    mid = child_of(parent, tmp_path / "mid", {"tour_mode": {"b_cost": -0.7, "b_pass": 0.5, "asc[low/train]": 0.2}})
    low = child_of(mid, tmp_path / "low", {"tour_mode": {"file": "more.csv", "b_cost": -0.9, "asc[mid/train]": 0.4}})
    (low / "more.csv").write_text("name,index,value\nasc,mid/train,0.3\nwtp_xfer,,4\n")
    # a value may be for a row that the CSV beside it adds, but not give it again
    with pytest.raises(SpecError, match=r"project.yaml:6: .*given twice, by tour_mode: asc and by tour_mode: asc\[mid"):
        ProjectDecl.load(low).load_package("travel")
    text = (low / "project.yaml").read_text()
    (low / "project.yaml").write_text(text.replace("    asc[mid/train]: 0.4\n", ""))
    (low / "scenarios").mkdir()
    (low / "scenarios/dear.yaml").write_text(
        "coefficients:\n  tour_mode:\n    wtp_xfer: 5\n    asc[mid/train]: 0.6\n    b_cost: -1.1\n"
    )

    def now(scenario: str | None = None) -> dict:
        names = ("b_cost", "b_pass", "wtp_xfer")
        found = {n if n in names else f"{n}[{i}/{a}]": v for n, i, a, v in table_of(low, scenario)}
        return {k: found[k] for k in ("b_cost", "b_pass", "wtp_xfer", "asc[low/train]", "asc[mid/train]")}

    base = {"b_cost": -0.9, "b_pass": 0.5, "wtp_xfer": 4, "asc[low/train]": 0.2, "asc[mid/train]": 0.3}
    assert now() == base
    assert now("dear") == {**base, "b_cost": -1.1, "wtp_xfer": 5, "asc[mid/train]": 0.6}
    # null drops what the parent changes of the model, values and all
    bare = child_of(mid, tmp_path / "bare", {"tour_mode": None})
    assert ProjectDecl.load(bare).load_package("travel").changed == {}


def test_config_and_check_say_where_the_final_value_comes_from(tmp_path, parent, capsys):
    given = {"file": "more.csv", "b_cost": -0.7, "b_pass": 0.8}
    mid = child_of(parent, tmp_path / "mid", {"tour_mode": given}, name="mid")
    (mid / "more.csv").write_text("name,index,value\nwtp_xfer,,4\n")
    low = child_of(mid, tmp_path / "low", {"tour_mode": {"b_cost": -0.9}})
    (low / "scenarios").mkdir()
    (low / "scenarios/dear.yaml").write_text("coefficients: {tour_mode: {b_pass: 1.2}}\n")
    assert main(["config", str(low), "--scenario", "dear"]) == 0
    rows = [line.split() for line in capsys.readouterr().out.splitlines() if "coefficients." in line]
    assert rows == [
        ["coefficients.tour_mode", "1", "row", "from", "more.csv", str(mid)],
        ["coefficients.tour_mode.b_cost", "-0.9", "project.yaml"],
        ["coefficients.tour_mode.b_pass", "1.2", "scenarios/dear.yaml"],
    ]
    # check: a note for each file that writes values, with what each goes over
    notes = [n for n in describe(low, scenario="dear").notes if "coefficients.tour_mode" in n]
    assert notes == [
        f"{mid / 'project.yaml'}:5: coefficients.tour_mode: 2 values over tour_mode.csv: b_cost -0.35 -> -0.7, "
        "b_pass 0.8, as it is without",
        f"{low / 'project.yaml'}:4: coefficients.tour_mode: 1 value over tour_mode.csv: b_cost -0.7 -> -0.9",
        "scenarios/dear.yaml:1: coefficients.tour_mode: 1 value over tour_mode.csv: b_pass 0.8 -> 1.2",
    ]


def test_check_says_that_rows_go_over_a_csv_of_the_same_project(tmp_path, parent):
    """Both CSVs are in the project, and the one beside the model is not the last word. Where the model is the parent's,
    the changed rows are the only numbers that the project shows."""
    given = "name,index,value\nb_cost,,-0.7\nasc,low/bus,0.2\n"
    child = child_of(parent, tmp_path / "child", {"tour_mode": given})
    assert not [n for n in describe(child).notes if "changed rows" in n]
    (parent / "mine.csv").write_text(given)
    project = parent / "project.yaml"
    project.write_text(project.read_text() + "coefficients:\n  tour_mode:\n    file: mine.csv\n    b_pass: 1\n")
    at = len(project.read_text().splitlines())
    assert [n for n in describe(parent).notes if "coefficients" in n and str(project) in n] == [
        f"{project}:{at}: coefficients.tour_mode: 1 value over tour_mode.csv: b_pass 0.8 -> 1",
        f"{project}:{at - 1}: coefficients: changed rows go over the CSV beside the model: tour_mode (2 rows of mine.csv)",
    ]


def test_check_says_that_many_values_are_better_in_a_csv(tmp_path, parent):
    names = ["b_cost", "wtp_auto_time", "wtp_wait", "wtp_xfer", "b_pass", "lambda_walk", "mu[auto]", "mu[pt]"]
    names += ["b_walk_dist", "b_bike_dist", "b_one_car"]
    for n in (coefficient_rows.MANY, coefficient_rows.MANY + 1):
        child = child_of(parent, tmp_path / str(n), {"tour_mode": dict.fromkeys(names[:n], 0.5)})
        (note,) = (x for x in describe(child).notes if "coefficients.tour_mode" in x)
        assert f"{n} values over tour_mode.csv: " in note and f", {n - 5} more" in note
        assert ("so many are easier to find in tour_mode.csv itself" in note) == (n > coefficient_rows.MANY)


def test_a_run_with_values_says_so_and_its_saved_run_stands_by_itself(tmp_path, parent):
    child = child_of(parent, tmp_path / "child", {"tour_mode": {"b_cost": -0.7, "mu[pt]": 0.5}})
    assert main(["run", str(child), *RUN]) in (0, None)
    said = (child / "runs/base/run.log").read_text()
    assert "coefficients: changes 2 values of tour_mode (project.yaml)" in said
    config = child / "runs/base/config"
    assert "coefficients" not in yaml.safe_load((config / "project.yaml").read_text())
    saved = load_coefficients(config / "packages/travel" / TOUR_MODE)
    assert saved.filter(pl.col("name") == "b_cost")["value"].to_list() == [-0.7]
    assert status(child / "runs/base").stale == []
    text = (child / "project.yaml").read_text()
    (child / "project.yaml").write_text(text.replace("-0.7", "-0.8"))
    assert [step for step in status(child / "runs/base").stale if "tour_mode" in str(step)]


def test_the_coefficients_command_prints_the_values_that_the_project_uses(tmp_path, capsys):
    city = copy_city(tmp_path / "city")
    spec = str(city / "packages/travel/models/tour_mode.yaml")
    assert main(["coefficients", spec, "b_cost"]) == 0
    out, err = capsys.readouterr()
    assert "-0.35" in out and not err
    with (city / "project.yaml").open("a") as f:
        f.write("coefficients: {tour_mode: {b_cost: -0.7}}\n")
    assert main(["coefficients", spec, "b_cost"]) == 0
    out, err = capsys.readouterr()
    assert "-0.7" in out and "-0.35" not in out and "that coefficients: in project.yaml changes" in err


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


def test_a_scenario_may_change_a_hundred_rows_to_whole_numbers_before_one_with_a_fraction(tmp_path):
    (tmp_path / "quiet.csv").write_text(
        "name,index,value\n" + "".join(f"b,{i},-999\n" for i in range(100)) + "b,x,-0.25\n"
    )
    changed = coefficient_rows.read(tmp_path / "quiet.csv", "scenarios/quiet.yaml")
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
    twice = [coefficient_rows.Named("go", project / name, "project.yaml", 1) for name in ("one.csv", "float.csv")]
    assert coefficient_rows.of_csvs(twice) == ("1 row", "one.csv, float.csv")


# --------------------------------------------------------------------------- a CSV that is read from other folders
def costs(project: Path, model: str = "tour_destination") -> list[float]:
    """b_cost as the models read it whose logsums `model` reads."""
    opened = choicegraph.open(project)
    _, compiled = opened._compiled(opened._step(model)[1])
    return [sub.coefficients.filter(pl.col("name") == "b_cost")["value"][0] for sub in compiled.submodels.values()]


@pytest.mark.parametrize("given", ["tour_mode: {b_cost: -0.7}", "tour_destination: {logsum.tour_mode.b_cost: -0.7}"])
def test_a_spec_in_a_folder_of_its_own_reads_the_changed_rows(tmp_path, capsys, given):
    """The logsum has a spec of its own, in a folder below, and the CSV of tour_mode."""
    city = copy_with_destination(tmp_path / "city")
    models = city / "packages/travel/models"
    (models / "logsums").mkdir()
    spec = (models / "tour_mode.yaml").read_text()
    assert "coefficients: tour_mode.csv" in spec
    (models / "logsums/modes.yaml").write_text(spec.replace("tour_mode.csv", "../tour_mode.csv"))
    destination = models / "tour_destination.yaml"
    destination.write_text(destination.read_text().replace(": tour_mode.yaml", ": logsums/modes.yaml"))
    assert costs(city) == [-0.35]
    child = child_of(city, tmp_path / "child", {})
    (child / "project.yaml").write_text(f"extends: {city}\ncoefficients: {{{given}}}\n")
    assert describe(child).problems == [] and values(child, "b_cost") == [-0.7]
    assert costs(child) == [-0.7]
    with (city / "project.yaml").open("a") as f:
        f.write(f"coefficients: {{{given}}}\n")
    capsys.readouterr()
    assert main(["coefficients", str(models / "logsums/modes.yaml"), "b_cost"]) == 0
    assert "-0.7" in capsys.readouterr().out


def test_the_rows_of_a_csv_in_a_folder_of_its_own_change(tmp_path, parent):
    models = parent / "packages/travel/models"
    (models / "numbers").mkdir()
    (models / "tour_mode.csv").rename(models / "numbers/tour_mode.csv")
    spec = (models / "tour_mode.yaml").read_text()
    (models / "tour_mode.yaml").write_text(spec.replace("tour_mode.csv", "numbers/tour_mode.csv"))
    child = child_of(parent, tmp_path / "child", {"tour_mode": {"b_cost": -0.7}})
    assert describe(child).problems == []
    changed = ProjectDecl.load(child).load_package("travel").changed
    assert list(changed) == [Path("models/numbers/tour_mode.csv")]
    opened = choicegraph.open(child)
    _, compiled = opened._compiled(opened._step("tour_mode")[1])
    assert compiled.coefficients.filter(pl.col("name") == "b_cost")["value"].to_list() == [-0.7]


def test_the_logsum_of_another_package_reads_the_changed_rows(tmp_path):
    """The destination is in a package of its own, and its logsum is of travel's tour_mode."""
    city = copy_with_destination(tmp_path / "city")
    travel, places = city / "packages/travel", city / "packages/places"
    (places / "models").mkdir(parents=True)
    for name in ("tour_destination.yaml", "tour_destination.csv"):
        (travel / "models" / name).rename(places / "models" / name)
    destination = places / "models/tour_destination.yaml"
    destination.write_text(destination.read_text().replace(": tour_mode.yaml", ": ../../travel/models/tour_mode.yaml"))
    package = travel / "package.yaml"
    package.write_text(package.read_text().replace("  - model: models/tour_destination.yaml\n", ""))
    (places / "package.yaml").write_text("package: places\nsteps:\n  - model: models/tour_destination.yaml\n")
    project = city / "project.yaml"
    project.write_text(project.read_text().replace("run: [travel]", "run: [travel, places]"))
    assert costs(city) == [-0.35]
    assert costs(child_of(city, tmp_path / "child", {"tour_mode": {"b_cost": -0.7}})) == [-0.7]
    both = {"tour_mode": {"b_cost": -0.7}, "tour_destination": {"b_ls": 0.5}}
    assert costs(child_of(city, tmp_path / "both", both)) == [-0.7]


def test_a_value_that_the_csv_beside_it_gives_too_is_refused(tmp_path, parent):
    child = child_of(parent, tmp_path / "child", {"tour_mode": {"file": "more.csv", "b_cost": -0.9}})
    (child / "more.csv").write_text("name,index,value\nb_cost,,-0.7\n")
    (problem,) = describe(child).problems
    assert f"{child / 'project.yaml'}:5: " in problem and "given twice, by tour_mode: b_cost (more.csv)" in problem


@pytest.mark.parametrize(
    ("model", "says"),
    [("tour_mod", "; did you mean 'tour_mode'?"), ("tour_destination", "; they change tour_mode")],
)
def test_a_null_that_drops_nothing_is_refused(tmp_path, parent, model, says):
    """The parent's changes would stay without a word."""
    mid = child_of(parent, tmp_path / "mid", {"tour_mode": {"b_cost": -0.7}})
    low = child_of(mid, tmp_path / "low", {model: None})
    with pytest.raises(SpecError) as told:
        ProjectDecl.load(low)
    assert str(told.value).startswith(f"{low / 'project.yaml'}:3: coefficients.{model}: is empty (null)")
    assert f"none of them changes {model}{says}" in str(told.value)
    alone = child_of(parent, tmp_path / "alone", {"tour_mode": None})
    with pytest.raises(SpecError, match="none of them changes tour_mode$"):
        ProjectDecl.load(alone)
