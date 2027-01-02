"""A call on a model that chooses in rounds (a `sequence:`): the step run again on scratch state.

A round sees what the rounds before it chose: the owners' time windows, the last choice of each
chain and the columns the model keeps. So the rounds cannot have their utilities computed one by one from the
tables; a call runs the step's own rounds (core.choices.choice_rounds.choose) on a copy of the project's tables, windows and
chains, and a tap (core.choices.choice.Tap) hands each round's bound model to the call, which reads utilities,
probabilities or shares off it and lets it go. The project's own state and its choice log are never touched.

The step must have run, so that the log holds its choices. The copy is first set back to what the earlier steps left
(core.choices.choice_rounds.rewind), and each round applies the logged choice in place of a draw. A call with other
coefficients then computes utilities for the run's own history, which is what calibrating one model needs. A project
stopped before the step (run_until) has no choices to replay and is refused; drawing the earlier rounds on scratch state
was left out.

A later step may have written what the model read of its choosers, such as the tours' numbers once more tours were made. The
columns that the model read are in the log (ChoiceLog._read_by) and are put back first. So are the windows that a step of
another kind wrote (ChoiceLog._windows_of), such as those of the parents who take a child to school.

What is not put back: a kept column the input data held before the step (it is empty, not as it was), and
anything else that steps after this one wrote.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

import polars as pl

from ...errors import DataError
from ...spec import ChoiceModel
from ..choices import choice_rounds
from ..choices.choice import Tap, choosing, tapping
from ..choices.chunks import chunked
from ..choices.reasons import NONE, SCOPE, Scope, logging_reasons
from ..packages.run_order import step_id
from ..world.choice_log import round_mark
from .steps import ModelStep

if TYPE_CHECKING:
    from .call_model import ModelCall


def replay(call: ModelCall, make: Callable[[Any], Any], keys: Any = None, terms: bool = True) -> list:
    """make(bound) for each round's (or chunk's) bound model, in the order the rounds run. keys: the choosers asked about
    (None: all); the rounds have these and the choosers whose choices theirs read (core.choices.choice_rounds.sharing), as
    every choice is the logged one. terms: False where make asks for no term of the utility, only for their sum: the rounds
    are then bound without them, as in a run that keeps no reasons, which takes a fraction of the time."""
    from .step_context import StepContext

    p, model = call.project, call.spec
    _, rows, _ = call._prepared
    if call._logged is None:
        raise DataError(
            f"{model.name}: a model that chooses in rounds has its utilities computed on the choices the run logged for the rounds "
            f"before, and this project has none. Run it past the step, or open a finished run with "
            f"choicegraph.load(folder); a call on a project stopped before the step is not supported"
        )
    _same_rounds(call, rows)
    ctx = StepContext(p, call.package, call.step, "micro")
    logged = p.log.choices(model.name, run=p.run_id, columns=["key", "option"])
    out: list = []
    tap = Tap(see=lambda b: out.append(make(b)), logged=logged)
    mb = p._step_chunk_mb(call.step)
    reasons = logging_reasons(SCOPE.get() if terms else Scope(NONE, p.world))
    with call._skims_as_read(), call._columns_as_read(), tapping(tap), choosing(p.decl.method), chunked(mb), reasons:
        choice_rounds.rewind(ctx, model, _before(call))
        some = rows if keys is None else choice_rounds.sharing(ctx, model, rows, keys)
        choice_rounds.choose(ctx, model, call.compiled, some)
    return out


def _same_rounds(call: ModelCall, rows: pl.DataFrame) -> None:
    """Refuse a call whose choosers are not in the rounds they chose in: a later step numbered them again, and the run
    did not keep the numbers they had (a run saved by an earlier version)."""
    p, model = call.project, call.spec
    assert model.sequence is not None
    by = model.sequence.rounds
    if p._skip.skipped:
        return  # a household skipped since has left the table, and the marks no longer say anything
    later, column = call._written_later(), f"{model.choosers}.{by}"
    if p.log.part:  # nor do they of one household: the run kept its numbers if a later step was to write them again
        read = p.log._read_by(model.name, p.run_id)
        if column not in later or read is not None and by in read.columns:
            return
    elif round_mark(rows[call._key], rows[by]) == p.log.models[model.name].rounds:
        return
    steps = list(dict.fromkeys([*later.get(column, ()), *later.get(f"{model.choosers} rows", ())]))
    raise DataError(
        f"{model.name}: chose in rounds by {column}, which {' or '.join(steps) or 'a later step'} has changed since, and "
        f"the run did not keep the numbers they had, so its rounds cannot be gone through again. Run it again, or call the "
        f"model on a project stopped before that step (run_until)"
    )


def _before(call: ModelCall) -> Iterator[ChoiceModel | pl.DataFrame]:
    """The models that choose in rounds of the steps that ran before this one, in run order, and among them the windows that
    a step of another kind left."""
    p = call.project
    for name, i in p.plan.steps:
        pkg = p.declarations.packages[name]
        step = pkg.steps[i]
        if pkg is call.package and step is call.step:
            return
        if (wrote := p.log._windows_of(step_id(step), p.run_id)) is not None:
            yield wrote
        if isinstance(step, ModelStep):
            model, _ = p._compiled(step)
            if isinstance(model, ChoiceModel) and model.sequence is not None:
                yield model
