"""Which engine computed what (kernels.report): the counts and reasons a run keeps for each
step, `kernels=require`, and `lint` naming the sub-models that have no kernel plan. The
kernels run as plain Python here (the `plain_logsums` fixture), which gives the same numbers."""

import logging
import pickle
import re

import pytest


import choicegraph
from choicegraph import engine
from choicegraph.kernels import plan, report as kernel_report, logsum_plan, utility_plan
from choicegraph.core.lint.graph import describe
from choicegraph.core.settings.project_decl import parse_kernels
from choicegraph.errors import SpecError
from kerneldata import A_Z, every_pair, named_context, named_model
from toy_models import OD
from citydata import copy_with_destination


@pytest.fixture(scope="module")
def ctx():
    return named_context()


def _refused_model():
    """A model with no plan: a leg through a third zone (dp.)."""
    return named_model(["is_a * p.b * dp.dist"], od={**OD, "primary": "chooser.home_zone"}, **A_Z)


def _compute_utilities(m, ctx):
    tours = ctx.table("tours")
    zone_ids, row, zone = every_pair(ctx, tours.height)
    return m.kernel_logsums(ctx, tours, row, zone_ids, zone), len(row)


def test_outside_a_step_nothing_is_counted_or_required(ctx, plain_logsums):
    m = _refused_model()
    assert _compute_utilities(m, ctx)[0] is None
    kernel_report.computed("m", 10, kernel=True)


def test_a_model_with_a_plan_counts_its_rows_as_kernel(ctx, plain_logsums):
    m = named_model(["is_a * p.b * od.dist"], **A_Z)
    with kernel_report.collecting() as report:
        got, n = _compute_utilities(m, ctx)
    assert got is not None
    assert report.row() == {"engine": "kernel", "kernel_pairs": n, "numpy_pairs": 0, "kernel_note": None}


def test_a_refused_model_keeps_the_reason(ctx, plain_logsums):
    m = _refused_model()
    with kernel_report.collecting() as report:
        assert _compute_utilities(m, ctx)[0] is None
        kernel_report.computed("m", 7, kernel=False)  # what the caller does next
    row = report.row()
    assert row["engine"] == "numpy" and row["numpy_pairs"] == 7 and row["kernel_pairs"] == 0
    assert row["kernel_note"].startswith("m: ") and "kernel" in row["kernel_note"]


def test_require_turns_a_refusal_into_an_error(ctx, plain_logsums):
    m = _refused_model()
    with kernel_report.collecting(require=True):
        with pytest.raises(kernel_report.KernelRefused, match=r"m: no kernel \(.*kernel.*\); .*kernels=require"):
            _compute_utilities(m, ctx)


def test_engine_is_mixed_only_when_a_bind_was_refused():
    """Rows NumPy computed because there were too few to pay are counted but do not change the label."""
    with kernel_report.collecting() as report:
        assert report.row()["engine"] is None  # nothing computed
        kernel_report.computed("a", 5, kernel=True)
        kernel_report.computed("b", 3, kernel=False)  # a small bind, or a probe: no refusal
        kernel_report.computed("b", 0, kernel=False)
        assert report.row()["engine"] == "kernel" and report.row()["numpy_pairs"] == 3
        kernel_report.refused("c", "no plan")
        kernel_report.computed("c", 4, kernel=False)
    assert report.row()["engine"] == "mixed" and report.row()["kernel_note"] == "c: no plan"


def test_engine_is_numpy_when_no_kernel_ran():
    with kernel_report.collecting() as report:
        kernel_report.computed("b", 3, kernel=False)
    assert report.row()["engine"] == "numpy" and report.row()["kernel_note"] is None


def test_the_kernels_option():
    assert parse_kernels(None) is False and parse_kernels("auto") is False
    assert parse_kernels("require") is True
    with pytest.raises(SpecError, match="require or auto"):
        parse_kernels("always")


def test_a_run_shows_the_engine_of_each_step(tmp_path, plain_logsums, caplog, monkeypatch):
    monkeypatch.setattr(engine, "UTILITY_KERNEL_MIN_CELLS", 1)  # a refusal is only noted where a kernel is asked for
    cg = choicegraph.open(
        copy_with_destination(tmp_path / "proj"), options={**{"save.reasons": "none"}, "households": 150}
    )
    with caplog.at_level(logging.INFO, logger="choicegraph.run"):
        cg.run_package("travel")
    steps = cg.progress.frame()
    dest = steps.filter(name="tour_destination").row(0, named=True)
    # the mode logsums run in the kernel, and so do the destination model's own utilities, which read
    # logsum.X as a value NumPy hands the kernel (a given): not a refusal, so the label is kernel
    assert dest["engine"] == "kernel" and dest["kernel_pairs"] > 0
    assert dest["kernel_note"] == "tour_destination: given logsum.tour_mode"
    # tour_mode is chosen from (150 households: too few rows to be worth a kernel): plain numpy, with no note
    mode = steps.filter(name="tour_mode").row(0, named=True)
    assert mode["engine"] == "numpy" and mode["numpy_pairs"] > 0 and mode["kernel_pairs"] == 0
    assert mode["kernel_note"] is None
    assert steps.filter(name="make_tours")["engine"].to_list() == [None]
    table = [r.getMessage() for r in caplog.records if r.getMessage().startswith("    ")]
    assert table[0].rstrip().endswith("engine  chunks")
    assert any(re.search(r"tour_destination .* kernel\s*$", line) for line in table)
    assert len({len(line) for line in table}) == 1
    out = cg.save(tmp_path / "out")
    import polars as pl

    assert pl.read_csv(out / "steps.csv").filter(name="tour_destination")["engine"].to_list() == ["kernel"]


def _refuse(monkeypatch, why="a term nobody can read"):
    def refuse(spec, varies="dest"):
        raise plan.NotPlanned(why)

    monkeypatch.setattr(logsum_plan, "plan_logsums", refuse)


def test_a_refused_sub_model_runs_in_numpy_and_says_why(tmp_path, monkeypatch, plain_logsums):
    _refuse(monkeypatch)
    cg = choicegraph.open(copy_with_destination(tmp_path / "proj"), options={"households": 150})
    cg.run_package("travel")
    dest = cg.progress.frame().filter(name="tour_destination").row(0, named=True)
    assert dest["engine"] == "numpy" and dest["kernel_pairs"] == 0 and dest["numpy_pairs"] > 0
    assert dest["kernel_note"] == "tour_mode: a term nobody can read"


def test_kernels_require_stops_a_run_at_the_refused_model(tmp_path, monkeypatch, plain_logsums):
    _refuse(monkeypatch)
    cg = choicegraph.open(copy_with_destination(tmp_path / "proj"), options={"households": 150, "kernels": "require"})
    with pytest.raises(kernel_report.KernelRefused, match="tour_mode: no kernel .*a term nobody can read"):
        cg.run_package("travel")


def test_kernels_require_leaves_a_small_step_alone(tmp_path, monkeypatch, plain_logsums):
    """Below the threshold NumPy is the plan, not a refusal."""
    from choicegraph import engine

    monkeypatch.setattr(engine, "KERNEL_MIN_PAIRS", 10**9)
    _refuse(monkeypatch)
    cg = choicegraph.open(copy_with_destination(tmp_path / "proj"), options={"households": 150, "kernels": "require"})
    cg.run_package("travel")
    dest = cg.progress.frame().filter(name="tour_destination").row(0, named=True)
    assert dest["engine"] == "numpy" and dest["kernel_note"] is None


def test_lint_names_the_expressions_a_kernel_is_given(tmp_path, monkeypatch):
    with monkeypatch.context() as m:  # it plans no kernel before someone asks
        m.setattr(utility_plan, "plan_utilities", None)
        g = describe(copy_with_destination(tmp_path / "ok"))
    (note,) = [n for n in g.details if "given from NumPy" in n]
    assert "tour_destination: its kernel is given from NumPy: logsum.tour_mode" in note


def test_lint_names_the_sub_models_with_no_plan(tmp_path):
    g = describe(copy_with_destination(tmp_path / "ok"))
    assert not g.problems and not [n for n in g.details if "kernel plan" in n]
    # a mode model whose destination is not a chooser column has no logsum kernel
    proj = copy_with_destination(tmp_path / "bad")
    mode = proj / "packages" / "travel" / "models" / "tour_mode.yaml"
    mode.write_text(mode.read_text().replace("dest: chooser.dest_zone", "dest: hh.home_zone"))
    g = describe(proj)
    (note,) = [n for n in g.details if "kernel plan" in n]
    assert "tour_destination: logsum.tour_mode has no kernel plan" in note
    assert "od.dest is not a chooser column" in note


def test_a_described_project_can_be_handed_to_a_process(tmp_path):
    """A run in blocks gives each of its processes the graph, without the lines on kernels that lint prints."""
    g = describe(copy_with_destination(tmp_path / "ok"))
    handed = pickle.loads(pickle.dumps(g))
    assert handed.nodes == g.nodes and handed.depends == g.depends and handed.touched == g.touched
    assert g.details and not handed.details
