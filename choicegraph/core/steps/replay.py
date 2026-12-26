"""A call on a model that chooses in rounds (a `sequence:`): the step run again on scratch state.

A round sees what the rounds before it chose: the owners' time windows, the last choice of each
chain and the columns the model keeps. So the rounds cannot have their utilities computed one by one from the
tables; a call runs the step's own rounds (core.choices.rounds.choose) on a copy of the project's tables, windows and
chains, and a tap (core.choices.choice.Tap) hands each round's bound model to the call, which reads utilities,
probabilities or shares off it and lets it go. The project's own state and its choice log are never touched.

The step must have run, so that the log holds its choices. The copy is first set back to what the earlier steps left
(core.choices.rounds.rewind), and each round applies the logged choice in place of a draw. A call with other
coefficients then computes utilities for the run's own history, which is what calibrating one model needs. A project
stopped before the step (run_until) has no choices to replay and is refused; drawing the earlier rounds on scratch state
was left out.

What is not put back: a kept column the input data held before the step (it is empty, not as it was), and
anything steps after this one wrote.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

import polars as pl

from ...errors import DataError
from ...spec import ChoiceModel
from ..choices import rounds
from ..choices.choice import Tap, choosing, tapping
from ..choices.chunks import chunked
from ..world.log import round_mark
from .steps import ModelStep

if TYPE_CHECKING:
    from .call import ModelCall


def replay(call: ModelCall, make: Callable[[Any], Any]) -> list:
    """make(bound) for each round's (or chunk's) bound model, in the order the rounds run."""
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
    with call._skims_as_read(), p._scratch(), tapping(tap), choosing(p.decl.method), chunked(mb):
        rounds.rewind(ctx, model, _before(call))
        rounds.choose(ctx, model, call.compiled, rows)
    return out


def _same_rounds(call: ModelCall, rows: pl.DataFrame) -> None:
    """Refuse a call whose choosers are no longer in the rounds they chose in: a later step numbered them again, and the
    log does not say in which round each choice was made."""
    p, model = call.project, call.spec
    assert model.sequence is not None
    by = model.sequence.rounds
    if p._skip.skipped or round_mark(rows[call._key], rows[by]) == p.log.models[model.name].rounds:
        return  # a household skipped since has left the table, and the marks no longer say anything
    later = call._written_later()
    column = f"{model.choosers}.{by}"
    steps = list(dict.fromkeys([*later.get(column, ()), *later.get(f"{model.choosers} rows", ())]))
    raise DataError(
        f"{model.name}: chose in rounds by {column}, which {' or '.join(steps) or 'a later step'} has changed since, so "
        f"its rounds cannot be gone through again. Have that step write another column, or call the model on a project "
        f"stopped before it (run_until)"
    )


def _before(call: ModelCall) -> Iterator[ChoiceModel]:
    """The models that choose in rounds of the steps that ran before this one, in run order."""
    p = call.project
    for name, i in p.plan.steps:
        pkg = p.declarations.packages[name]
        step = pkg.steps[i]
        if pkg is call.package and step is call.step:
            return
        if isinstance(step, ModelStep):
            model, _ = p._compiled(step)
            if isinstance(model, ChoiceModel) and model.sequence is not None:
                yield model
