"""Which engine computed what: the compiled kernel or the NumPy reference.

A model that has no kernel, or whose data a kernel cannot read, has its utilities computed in NumPy, which
gives the same numbers more slowly. That used to happen silently. A project wraps each model
step in `collecting()`; the engine reports into it as it computes, and the step's row in
`steps.csv` (core/reporting/progress.py) shows what came of it:

    engine        kernel: every bind a kernel was asked for ran in it; mixed: some did and
                  at least one was refused (kernel_note says why); numpy: none did;
                  empty for a step that computes no utilities
    kernel_pairs  rows (or chooser x alternative pairs) a kernel computed
    numpy_pairs   rows NumPy computed, for want of a kernel or because there were too few to pay
    kernel_note   why a kernel was refused, from the last refusal of each sub-model

`collecting(require=True)` (run option `kernels=require`) turns a refusal into an error naming
the model and the reason, for tests and benchmarks that must not fall back. A model too small
to be worth a kernel is not a refusal: its rows count as `numpy_pairs`, so the share stays
visible, and a step whose models are all of that kind says plain `numpy`, with no `kernel_note`. Only a
refusal adds a note, or turns `kernel` into `mixed`, so a kernel that was expected and fell back stays visible.

Every kernel reports through `computed`, so later kernels (utilities, not only logsums) show up
in the same columns. Outside `collecting()` nothing is counted and nothing is required.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from ..errors import DataError
from .when_to_use import NUMBA, WITHOUT


class KernelRefused(DataError):
    """A kernel was asked for under `kernels=require` and the model has none."""


@dataclass
class Report:
    """What the engines computed in one step: rows by kernel and by NumPy, per model."""

    require: bool = False
    kernel: dict[str, int] = field(default_factory=dict)
    numpy: dict[str, int] = field(default_factory=dict)
    why: dict[str, str] = field(default_factory=dict)  # model -> the text of its last refusal
    gave: dict[str, list[str]] = field(default_factory=dict)  # model -> expressions its kernel is given from NumPy

    @property
    def engine(self) -> str | None:
        k, n = sum(self.kernel.values()), sum(self.numpy.values())
        if not (k or n):
            return None
        return "numpy" if not k else "mixed" if self.why else "kernel"

    @property
    def note(self) -> str | None:
        """The refusals, and the expressions NumPy still works out for a kernel (which do not change the engine)."""
        parts = [f"{model}: {why}" for model, why in self.why.items()]
        parts += [f"{model}: given {', '.join(texts)}" for model, texts in self.gave.items()]
        return "; ".join(parts) or None

    def row(self) -> dict:
        """The fields a step's row in core.reporting.progress takes."""
        return {
            "engine": self.engine,
            "kernel_pairs": sum(self.kernel.values()) if self.engine else None,
            "numpy_pairs": sum(self.numpy.values()) if self.engine else None,
            "kernel_note": self.note,
        }


_REPORT: ContextVar[Report | None] = ContextVar("kernel_report", default=None)


@contextmanager
def collecting(require: bool = False) -> Iterator[Report]:
    """Collect what the engines compute inside the block."""
    if require and not NUMBA:
        raise KernelRefused(f"{WITHOUT}; the run has kernels=require")
    report = Report(require)
    token = _REPORT.set(report)
    try:
        yield report
    finally:
        _REPORT.reset(token)


def computed(model: str, n: int, kernel: bool) -> None:
    """n rows of `model` have their utilities computed by its kernel or, if kernel is false, by NumPy."""
    report = _REPORT.get()
    if report is not None and n:
        counts = report.kernel if kernel else report.numpy
        counts[model] = counts.get(model, 0) + int(n)


def refused(model: str, why: str) -> None:
    """A kernel for `model` was asked for and refused, for the reason `why`: noted, and an
    error when the run asked for kernels=require. The caller goes on with NumPy."""
    report = _REPORT.get()
    if report is None:
        return
    report.why[model] = why
    if report.require:
        raise KernelRefused(f"{model}: no kernel ({why}); the run has kernels=require")


def given(model: str, texts: list[str]) -> None:
    """The kernel of `model` reads these expressions as values NumPy works out (a sub-model's
    logsum, a timetable feature): not a refusal, but a spec author should see them."""
    report = _REPORT.get()
    if report is not None:
        report.gave[model] = texts
