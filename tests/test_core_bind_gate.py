"""Every model step keeps to its chunk_mb: a kind binds models through core's chunker
(step.chunks, step.row_chunks, or step.all_at_once with a reason), and a bind outside it,
inside a model step, stops the run."""

import ast
import sys
from pathlib import Path

import polars as pl
import pytest

import choicegraph
from choicegraph.core.packages import extensions
from choicegraph.errors import SpecError
from choicegraph.testing import assert_chunking
from citydata import CITY, copy_city

ROOT = Path(__file__).resolve().parent.parent
EXTENSIONS = ROOT / "choicegraph" / "extensions"

# Where an extension binds a model or builds a bound one itself, and why that keeps to chunk_mb.
# A new place fails test_extensions_bind_only_where_listed: bind through step.chunks instead,
# or add it here with the chunker it runs inside.
ALLOWED = {
    ("activitysim/joint_choice.py", "run_joint"): "each chunk of whole households from row_chunks",
    ("activitysim/joint_choice.py", "CompiledJoint.bind"): "the joint model's own bind, checked by the gate",
    ("activitysim/joint_choice.py", "BoundJoint.__init__"): "member and option models, inside the joint model's bind",
    ("activitysim/joint_choice.py", "BoundJoint._overflow_bound"): "overflow members, inside the joint model's bind",
    ("activitysim/cdap.py", "marginals"): "each chunk of whole households from row_chunks",
    ("activitysim/cdap.py", "again"): "each chunk of whole households from row_chunks, for a call on a finished run",
    ("activitysim/cdap.py", "together"): "each chunk of whole households from row_chunks, for estimation",
    (
        "activitysim/joint_tour_participation.py",
        "together",
    ): "each chunk of whole tours from row_chunks, for estimation",
    ("activitysim/tour_origin_destination.py", "_choose"): "each chunk of tours from row_chunks",
    (
        "activitysim/compare/known_faults.py",
        "_household_of_the_persons_number",
    ): "the choosers of one bound chunk again, while the step computes that chunk",
    (
        "activitysim/compare/known_faults.py",
        "_counts_in_8_bits",
    ): "some of the choosers of one bound chunk again, as above",
    (
        "activitysim/school_and_work_location.py",
        "_logsum_at",
    ): "no utilities of its own, its sub-model computed per chunk from row_chunks",
    (
        "activitysim/school_and_work_location.py",
        "_ShadowPricing.__init__",
    ): "shadow segments and targets, no utilities, per chunk from row_chunks",
}


def _binds(path: Path) -> list[tuple[str, int]]:
    """The functions of a module that call .bind( or build an Evaluator, a BoundModel or a BoundJoint, with the line."""
    found, stack = [], []

    class Visit(ast.NodeVisitor):
        def visit_FunctionDef(self, node):
            stack.append(node.name)
            self.generic_visit(node)
            stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef
        visit_ClassDef = visit_FunctionDef

        def visit_Call(self, node):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
            if name in ("bind", "Evaluator", "BoundModel", "BoundJoint"):
                found.append((".".join(stack), node.lineno))
            self.generic_visit(node)

    Visit().visit(ast.parse(path.read_text()))
    return found


def test_extensions_bind_only_where_listed():
    unlisted, seen = [], set()
    for path in sorted(EXTENSIONS.rglob("*.py")):
        rel = path.relative_to(EXTENSIONS).as_posix()
        for where, line in _binds(path):
            seen.add((rel, where))
            if (rel, where) not in ALLOWED:
                unlisted.append(f"{rel}:{line} in {where}")
    assert not unlisted, (
        "these bind a model outside core's chunker; use step.chunks(...) or step.row_chunks(...), or "
        f"step.all_at_once(reason), or list them in ALLOWED with the chunker they run inside: {unlisted}"
    )
    assert not set(ALLOWED) - seen, f"ALLOWED lists places that no longer bind: {sorted(set(ALLOWED) - seen)}"


KIND = """
from choicegraph.core.packages.extensions import Kind, never


def alone(step, model, compiled):  # binds the model to every chooser itself
    choosers = step.table(model.choosers)
    data = step.snapshot.context(model.choosers, choosers=choosers, table=step.table)
    compiled.bind(data, choosers).utilities()
    return step.run(model, compiled)


def chunked(step, model, compiled):
    choosers = step.table(model.choosers)
    data = step.snapshot.context(model.choosers, choosers=choosers, table=step.table)
    for bound in step.chunks(compiled, data, choosers):
        bound.utilities()
    return step.run(model, compiled)


def together(step, model, compiled):
    choosers = step.table(model.choosers)
    data = step.snapshot.context(model.choosers, choosers=choosers, table=step.table)
    with step.all_at_once("the test needs every tour"):
        compiled.bind(data, choosers).utilities()
    return step.run(model, compiled)


KINDS = {name: Kind(run=f, meets=never) for name, f in {"alone": alone, "chunked": chunked, "together": together}.items()}
"""


@pytest.fixture
def city(tmp_path, monkeypatch):
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "gateext_kinds.py").write_text(KIND)
    monkeypatch.syspath_prepend(str(tmp_path / "site"))
    monkeypatch.setattr(extensions, "modules", lambda: {"gateext": "gateext_kinds"})

    def make(kind: str) -> Path:
        proj = tmp_path / kind
        copy_city(proj)
        pkg = proj / "packages" / "travel" / "package.yaml"
        step = "  - model: models/tour_mode.yaml\n"
        pkg.write_text(pkg.read_text().replace(step, f"{step}    kind: gateext.{kind}\n"))
        return proj

    yield make
    sys.modules.pop("gateext_kinds", None)


def _run(proj: Path):
    cg = choicegraph.open(proj, options={"households": 300})
    cg.run_package("travel")
    return cg


def test_a_kind_that_binds_outside_the_chunker_stops_the_run(city):
    with pytest.raises(SpecError, match=r"travel\.tour_mode: tour_mode was bound to its choosers outside"):
        _run(city("alone"))


def test_a_kind_binds_in_chunks_or_all_at_once_with_a_reason(city):
    chunked = _run(city("chunked")).progress.frame()
    assert chunked.filter(pl.col("name") == "tour_mode")["all_at_once"].to_list() == [None]
    together = _run(city("together")).progress.frame()
    assert together.filter(pl.col("name") == "tour_mode")["all_at_once"].to_list() == ["the test needs every tour"]


def test_outside_a_model_step_a_bind_is_free():
    from choicegraph.core.choices.chunks import gated, opened
    from choicegraph.engine import BIND_GATE, check_bind

    check_bind("m")  # a notebook, a python step
    with gated("p.s"):
        with pytest.raises(SpecError, match="p.s: m was bound"):
            check_bind("m")
        with opened():
            check_bind("m")
    assert BIND_GATE.get() is None


def test_the_test_city_makes_the_same_choices_in_tiny_chunks():
    assert_chunking(CITY, options={"households": 300, "firms": 200})
