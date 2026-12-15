"""`choicegraph compile PROJECT`: build every kernel the project's models need before a run.

A kernel compiles when a model first scores with it, 10 to 40 s for a large mode choice and
about 0.7 GB while it does. Scenarios started together on a cold cache would each pay that.
This module reads the project's specs (no data is loaded), plans the kernel of every model
that has one, and compiles them, several at once in separate processes. They are kept in the
cache folder (`_cache`), so the scenarios that follow load them in a fraction of a second,
and a spec edit shows its compile cost once, here, rather than in the first step that uses it.

A model whose logsum has no plan is listed with the reason; a run scores it in NumPy.
"""

from __future__ import annotations

import multiprocessing
import os
from collections.abc import Iterable, Iterator
from concurrent.futures import Future, ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field

from .core.project import Project
from .engine import SAMPLE_KEY, CompiledModel
from .logsum_numba import source, warm
from .logsum_plan import LogsumPlan, NotPlanned, plan_logsums

MAX_PROCESSES = 4  # compiles at once by default: each needs about 0.7 GB


@dataclass
class Kernel:
    """One kernel to build, and the models whose logsums it scores."""

    plan: LogsumPlan
    models: list[str] = field(default_factory=list)


@dataclass
class Result:
    kernel: Kernel
    seconds: float
    compiled: bool  # false: it was in the cache already


def compiled_models(project: Project) -> Iterator[object]:
    """The compiled model of every model step of the project, in run order."""
    for package in project.packages:
        for step in project.declarations.packages[package].steps:
            if step.kind == "model":
                yield project.compiled(step)[1]


def find(models: Iterable[object]) -> tuple[list[Kernel], dict[str, str]]:
    """The kernels the compiled models' logsums use, and why the others have none
    ({logsum name: reason}). Logsums whose specs give the same source share a kernel."""
    kernels: dict[str, Kernel] = {}
    refused: dict[str, str] = {}

    def walk(submodels: dict[str, CompiledModel]) -> None:
        for name, sub in submodels.items():
            if name != SAMPLE_KEY:  # the sample model is scored by the engine; its logsums have kernels
                try:
                    plan = plan_logsums(sub.spec)
                except NotPlanned as exc:
                    refused[name] = str(exc)
                else:
                    found = kernels.setdefault(source(plan), Kernel(plan))
                    if name not in found.models:
                        found.models.append(name)
            walk(sub.submodels)

    for model in models:  # an extension's own models (a joint model) have no logsum sub-models
        walk(getattr(model, "submodels", {}))
    planned = {m for k in kernels.values() for m in k.models}
    return list(kernels.values()), {m: why for m, why in refused.items() if m not in planned}


def _warm(kernel: Kernel) -> Result:
    seconds, compiled = warm(kernel.plan)
    return Result(kernel, seconds, compiled)


def compile_all(kernels: list[Kernel], processes: int | None = None) -> Iterator[Result]:
    """Compile the kernels, giving each result as it is done. In `processes` separate
    processes (default: one for each, up to the cores and MAX_PROCESSES); one runs here."""
    n = processes or min(len(kernels), os.cpu_count() or 1, MAX_PROCESSES)
    if n <= 1 or len(kernels) <= 1:
        for kernel in kernels:
            yield _warm(kernel)
        return
    with ProcessPoolExecutor(n, mp_context=multiprocessing.get_context("spawn")) as pool:
        futures: list[Future[Result]] = [pool.submit(_warm, kernel) for kernel in kernels]
        for done in as_completed(futures):
            yield done.result()
