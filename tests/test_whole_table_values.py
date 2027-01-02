"""A project's own Python that works out one number from all the rows of a table gets its block's number in a run in blocks:
check and the run name the line (core.steps.whole_table_values, Plan.own_numbers)."""

import pytest

from blockdata import city_project, plan_of, shadow_with_tours
from choicegraph.cli import main
from choicegraph.core import start_run
from choicegraph.core.steps.whole_table_values import one_number

HEAD = """import numpy as np
import polars as pl


def relative(column):
    return pl.col(column) / pl.col(column).mean()


def of_frame(df):
    return df.select("hh_id", r=pl.col("income") / pl.col("income").mean())


def step(households, persons, zones):
"""
INCOME = 'x = households["income"].to_numpy()\n'
RATIO = "return households.with_columns(r=pl.Series(x / {}))"

FOUND = {
    "in the expression": 'return households.with_columns(r=pl.col("income") / pl.col("income").mean())',
    "of a series": 'm = households["income"].mean()\nreturn households.with_columns(r=pl.col("income") / m)',
    "of an array": INCOME + RATIO.format("x.mean()"),
    "by numpy": INCOME + RATIO.format("np.mean(np.log(x))"),
    "a rank": 'return households.with_columns(r=pl.col("income").rank())',
    "classes": 'return households.with_columns(r=pl.col("income").qcut(4))',
    "short forms": 'return households.with_columns(r=pl.sum("income") / pl.len())',
    "expression with a name": 'top = pl.col("income").max()\nshare = pl.col("income") / top\nreturn households.with_columns(r=share)',
    "function of an expression": 'return households.with_columns(r=relative("income"))',
    "function of a table": "return of_frame(households)",
    "of the groups": 'p = persons.group_by("household").agg(n=pl.len())\nreturn p.with_columns(r=pl.col("n") / pl.col("n").max())',
    "in a filter": 'return households.filter(pl.col("income") > pl.col("income").quantile(0.9))',
    "tested and used": 't = households["income"].sum()\nif t == 0:\n    return None\nreturn households.with_columns(r=pl.col("income") / t)',
}
SILENT = {
    "over": 'return persons.with_columns(r=pl.col("age") / pl.col("age").mean().over("household"))',
    "all of it over": 'return persons.with_columns(r=(pl.col("age") / pl.col("age").mean()).over("household"))',
    "agg": 'return persons.group_by("household").agg(r=pl.col("age").max())',
    "agg with a name": 'oldest = pl.col("age").max()\nreturn persons.group_by("household").agg(oldest)',
    "agg of a list": 'all = []\nfor c in ("age",):\n    all.append(pl.col(c).max())\nreturn persons.group_by("household").agg(all)',
    "of a group_by": 'return persons.group_by("household").max()',
    "each group in a loop": 'out = []\nfor _, g in persons.group_by("household"):\n    out.append(g.with_columns(r=pl.col("age").rank()))\nreturn pl.concat(out)',
    "a table that every block holds": 'z = zones.with_columns(s=pl.col("jobs") / pl.col("jobs").sum())\nreturn households.join(z, on="zone_id")',
    "a series of such a table": 'return households.with_columns(r=pl.lit(zones["jobs"].sum()))',
    "along the row": 'return households.with_columns(r=pl.max_horizontal("income", 1))',
    "in a list": 'return households.with_columns(r=pl.col("ages").list.sum())',
    "by axis": 'x = households.to_numpy()\nreturn households.with_columns(r=pl.Series(x.sum(axis=1)))',
    "only tested": 'if households["income"].sum() == 0:\n    return None\nreturn households',
    "only said": 'print(f"{households["income"].mean()}")\nreturn households'.replace('["income"]', "['income']"),
    "a size": 'x = households["zone_id"].to_numpy()\nseen = np.zeros(x.max() + 1)\nseen[x] = 1\nreturn households',
}  # fmt: skip


def lines_of(tmp_path, body):
    file = tmp_path / "steps.py"
    file.write_text(HEAD + "".join(f"    {line}\n" for line in body.splitlines()), encoding="utf-8")
    return one_number(file, "step", {"households", "persons"})


@pytest.mark.parametrize("body", FOUND.values(), ids=FOUND)
def test_a_number_from_all_the_rows_is_found(tmp_path, body):
    assert lines_of(tmp_path, body)


@pytest.mark.parametrize("body", SILENT.values(), ids=SILENT)
def test_what_a_block_works_out_as_well_is_not(tmp_path, body):
    assert not lines_of(tmp_path, body)


# ------------------------------------------------------------------ in a project
CODE = """

def rel_income(households):
    return households.select("hh_id", rel_income=pl.col("income") / pl.col("income").mean())


def sure(step, result):
    step.world.update("tours", pl.DataFrame({"tour_id": result.keys, "sure": result.prob / result.prob.max()}))


def ages(step, choosers):
    return choosers.select("tour_id", r=pl.col("weight").rank())
"""


def with_own_mean(tmp_path):
    """The city with a mean of all incomes in a step, a then: hook and a prepare: function; its summaries have one too."""
    project = city_project(tmp_path)
    travel = project / "packages" / "travel"
    steps = travel / "package.yaml"
    own = "steps:\n  - python: steps.rel_income\n    reads: [households.income]\n    writes: [households.rel_income]\n"
    hook = "    as: tour_mode\n    then: steps.sure\n    reads: [tours]\n    writes: [tours.sure]\n"
    steps.write_text(steps.read_text().replace("steps:\n", own, 1).replace("    as: tour_mode\n", hook, 1))
    spec = travel / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text() + "prepare:\n  python: steps.ages\n  adds: [r]\n")
    with (travel / "steps.py").open("a") as f:
        f.write(CODE)
    return project


def test_a_step_a_hook_and_a_prepare_function_are_read(tmp_path):
    plan = plan_of(with_own_mean(tmp_path))
    said = [text.split("steps.py:")[1].split(" ", 1)[1] for text, _ in plan.own_numbers]
    assert said == [
        "(travel.rel_income) mean() over households",
        "(travel.tour_mode) rank() over tours",
        "(travel.tour_mode) max() over tours",
    ]
    assert not any(shared for _, shared in plan.own_numbers)
    assert plan.whole_because.endswith("mean() over households")  # so a run that nobody divides stays in one piece


def test_check_says_it_in_a_note_and_finds_no_problem(tmp_path, capsys, monkeypatch):
    project = with_own_mean(tmp_path)
    monkeypatch.chdir(project)
    line = (project / "packages/travel/steps.py").read_text().splitlines().index("def rel_income(households):") + 2
    assert main(["check", "."]) == 0
    said = capsys.readouterr().out
    assert (
        f"gets the number of its block's rows, not of all rows: packages/travel/steps.py:{line} (travel.rel_income)"
        in said
    )
    assert "no problems" in said and "--workers" not in said


def test_the_test_city_and_its_steps_that_run_once_give_no_note(tmp_path):
    assert not plan_of(city_project(tmp_path)).own_numbers


@pytest.mark.parametrize("flags, says", [(["--blocks", "2"], True), (["--memory", "0.6"], True), (["--blocks", "1"], False), ([], False)])  # fmt: skip
def test_a_run_says_it_when_it_is_in_several_blocks(tmp_path, capsys, monkeypatch, flags, says):
    """Also when choicegraph picks the blocks, as the memory is short."""
    splits = []

    def not_run(request, body, protect=()):
        splits.append(getattr(body, "keywords", {}).get("split"))
        return start_run.RunResult("finished")

    monkeypatch.setattr(start_run, "_carry_out", not_run)
    if "--memory" in flags:
        monkeypatch.setattr(start_run.budget, "count_households", lambda *_: 100_000)
    assert main(["run", str(with_own_mean(tmp_path)), *flags]) == 0
    assert ((splits[0] is not None and splits[0].blocks > 1), "(travel.rel_income)" in capsys.readouterr().out) == (
        says,
        says,
    )


def test_what_only_the_processes_of_the_shared_phase_divide_is_said_with_workers(tmp_path):
    """The shared phase holds every household unless --workers gives it several processes; the data: function is in it."""
    project = shadow_with_tours(tmp_path / "p", "expected")
    data = project / "data.py"
    data.write_text(
        data.read_text() + '    seg = world.snapshot().raw("persons")["seg"]\n    print(seg / seg.mean())\n'
    )
    plan = plan_of(project)
    assert [shared for _, shared in plan.own_numbers] == [True]
    assert not plan.own_note(shared=False)
    assert "data.py" in plan.own_note(
        shared=True, mark=" (with `--workers`)"
    ) and "(with `--workers`)" in plan.own_note(True, " (with `--workers`)")
