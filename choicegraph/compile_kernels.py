"""`choicegraph compile PROJECT`: build every kernel the project's models need before a run.

A kernel compiles when a model first computes utilities with it, 10 to 40 s for a large mode choice and
about 0.7 GB while it does. Scenarios started together on a cold cache would each pay that.
This module reads the project's specs (no data is loaded), plans the kernel of every model
that has one, and compiles them, several at once in separate processes. They are kept in the
cache folder (`_cache`), so the scenarios that follow load them in a fraction of a second,
and a spec edit shows its compile cost once, here, rather than in the first step that uses it.

A model whose logsum has no plan is listed with the reason; a run computes its utilities in NumPy.

Besides the models' kernels, a run uses four small ones that every project shares (`Helper`): the
lookup of a skim by origin and destination (`_gather`, once for each type of skim the store keeps),
and the draws of choices and zone samples (`_pick`). With two zone levels there is a fifth, the lookup
of pairs of small zones. They compile for the types the run gives them, so they are built here for the
store's skims, which is why the store is built before anything compiles.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterable, Iterator
from concurrent.futures import Future, ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field

import numba
import numpy as np

from . import _cache, _cores
from ._spawn import SPAWN
from .core.project import Project
from .engine import SAMPLE_KEY, CompiledModel
from .skimstore import SkimStore
from . import logsum_numba, utility_numba
from .kernel_plan import NotPlanned
from .logsum_plan import LogsumPlan, plan_logsums, varies_for, worth_a_row_kernel
from .spec import ChoiceModel, Ref
from .utility_plan import UtilityPlan, plan_utilities

MAX_PROCESSES = 4  # compiles at once by default: each needs about 0.7 GB


@dataclass
class Kernel:
    """One kernel to build, and the models whose utilities it computes: their logsums or their own
    utilities, when they have named alternatives (a LogsumPlan: one function does both), or their
    utilities over a table of alternatives (a UtilityPlan)."""

    plan: LogsumPlan | UtilityPlan
    models: list[str] = field(default_factory=list)
    sample: bool = (
        False  # the kernel that computes a sample model's utilities and draws its sample, not its utilities alone
    )

    @property
    def what(self) -> str:
        if isinstance(self.plan, UtilityPlan):
            return "sample over a table" if self.sample else "utilities over a table"
        origin = ", zone as origin" if self.plan.varies == "orig" else ""
        return f"{len(self.plan.alternatives)} alternatives{origin}"

    @property
    def label(self) -> str:
        return ", ".join(self.models)


@dataclass(frozen=True)
class Helper:
    """A small kernel that every project's runs share, built for the types a run gives it: the lookup
    of a skim by origin and destination (`codes` says the type of the skim's codes, None for float32
    skims) or between small zones (`overlay`), or the draw of choices (`inverse_cdf`) and of zone samples
    (`sample_rows`)."""

    function: str  # gather, gather_coded, overlay, inverse_cdf or sample_rows
    codes: str | None = None  # gather_coded: "uint8" or "uint16"

    @property
    def label(self) -> str:
        return f"{self.function} ({self.codes} codes)" if self.codes else self.function

    @property
    def what(self) -> str:
        return {
            "gather": "skim lookups, float32 skims",
            "gather_coded": f"skim lookups, {self.codes} codes",
            "overlay": "skim lookups, pairs of small zones",
            "inverse_cdf": "draws of choices",
            "sample_rows": "draws of zone samples",
        }[self.function]


@dataclass
class Result:
    kernel: "Kernel | Helper"
    seconds: float
    compiled: bool  # false: it was in the cache already


def compiled_models(project: Project) -> Iterator[object]:
    """The compiled model of every model step of the project, in run order."""
    for package in project.packages:
        for step in project.declarations.packages[package].models:
            yield project._compiled(step)[1]


def find(models: Iterable[object]) -> tuple[list[Kernel], dict[str, str]]:
    """The kernels the compiled models use, and why the others have none ({model name:
    reason}): the logsum kernel of each logsum sub-model, and the utility kernel of each
    model over a table of alternatives (the model itself, or its sample model). Models whose
    specs give the same source share a kernel."""
    kernels: dict[str, Kernel] = {}
    refused: dict[str, str] = {}

    def add(name: str, plan: LogsumPlan | UtilityPlan, sample: bool = False) -> None:
        source = logsum_numba.source if isinstance(plan, LogsumPlan) else utility_numba.source
        if sample:
            source = utility_numba.sample_source
        found = kernels.setdefault(source(plan), Kernel(plan, sample=sample))  # type: ignore[arg-type]
        if name not in found.models:
            found.models.append(name)

    def computed(name: str, model: object, sample: bool = False) -> None:
        spec = getattr(model, "spec", None)
        if not isinstance(spec, ChoiceModel):  # an extension's own model (a joint model) computes itself
            return
        try:
            if getattr(spec, "alternatives_from", None):  # the utilities of a table
                plan = plan_utilities(spec)
                add(name, plan)
                if sample and not plan.givens:  # a sample model draws in a kernel of its own
                    add(name, plan, sample=True)
            else:  # named alternatives: the model itself is chosen from
                row_plan = plan_logsums(spec)
                if worth_a_row_kernel(row_plan):
                    add(name, row_plan)
        except NotPlanned as exc:
            refused.setdefault(name, str(exc))

    def walk(parent: str, given: dict, submodels: dict[str, CompiledModel]) -> None:
        for name, sub in submodels.items():
            if name == SAMPLE_KEY:  # computed by the engine: its logsums have kernels, and its utilities
                computed(f"{parent}{SAMPLE_KEY}", sub, sample=True)
            else:
                # a sub-model whose origin the parent sets to each zone has a second kernel, origin varying
                zone_refs = {col: v for col, v in (given.get(name) or {}).items() if isinstance(v, Ref)}
                for varies in ("dest", varies_for(sub.spec, zone_refs)):
                    if varies is None:
                        continue
                    try:
                        add(name, plan_logsums(sub.spec, varies))
                    except NotPlanned as exc:
                        refused[name] = str(exc)
            walk(parent if name == SAMPLE_KEY else name, getattr(sub.spec, "logsum_inputs", {}), sub.submodels)

    for model in models:  # an extension's own models (a joint model) have no logsum sub-models
        spec = getattr(model, "spec", None)
        top = getattr(spec, "name", "model")
        computed(top, model)
        walk(top, getattr(spec, "logsum_inputs", {}), getattr(model, "submodels", {}))
    planned = {m for k in kernels.values() for m in k.models}
    return list(kernels.values()), {m: why for m, why in refused.items() if m not in planned}


def store_coding(project: Project) -> tuple[dict[str, str], list[str]]:
    """(which skims the project's stores keep as codes, and the stores not built yet). A kernel
    is compiled for the types of its skims, so it is built for the coded ones as the run will
    read them; the manifest is read, no matrix. A skim the stores disagree on is left out."""
    coding: dict[str, str] = {}
    odd: set[str] = set()
    missing: list[str] = []
    for folder in project.world.skim_catalog.stores():
        if not (folder / "manifest.json").exists():
            missing.append(str(folder))
            continue
        for name, kind in SkimStore(folder).coding.items():
            if coding.setdefault(name, kind) != kind:
                odd.add(name)
    return {n: k for n, k in coding.items() if n not in odd}, missing


def built_coding(project: Project) -> tuple[dict[str, str], list[str]]:
    """`store_coding`, once the project's skim store is built from its omx files if need be, as a run
    builds it before its first step: a kernel compiles for the types of the skims it will read, so
    the types are known only when the store is. The second part lists the stores that cannot be
    built (no manifest and nothing to build them from)."""
    project.world.skim_catalog.build_stores()
    return store_coding(project)


def helpers(coding: dict[str, str] | None = None, two_zones: bool = False) -> list[Helper]:
    """The helper kernels a run uses besides the models' own, for the skims a store keeps as `coding` says.
    two_zones: the project's skims have small zones too (`SkimCatalog.two_zones`)."""
    found = [Helper("gather")]
    found += [Helper("gather_coded", kind) for kind in sorted(set((coding or {}).values()))]
    found += [Helper("overlay")] if two_zones else []
    return found + [Helper("inverse_cdf"), Helper("sample_rows")]


_READY: set[Helper] = set()  # helpers this process has made ready


def _helper_call(helper: Helper) -> tuple[object, tuple]:
    """The kernel and a call over one row, with arrays of the types the run gives it (see `data.gather_od`,
    `twozone.PairSkim.overlay`, `rng.pick` and `rng.sample_rows`): skims as a store holds them, read-only; the
    rest writable and contiguous."""
    from . import _gather, _pick

    def read_only(a: np.ndarray) -> np.ndarray:
        a.flags.writeable = False
        return a

    ints, floats = np.zeros(1, dtype=np.int64), np.zeros((1, 1))
    values = read_only(np.zeros(1, dtype=np.float32))
    if helper.function == "gather":
        return _gather.gather, (read_only(np.zeros((1, 1), dtype=np.float32)), ints, ints, ints, np.zeros(1))
    if helper.function == "gather_coded":
        codes = read_only(np.zeros((1, 1), dtype=str(helper.codes)))
        return _gather.gather_coded, (codes, values, ints, ints, ints, np.zeros(1))
    if helper.function == "overlay":
        dest = read_only(np.zeros(1, dtype=np.int32))
        return _gather.overlay, (np.zeros(2, dtype=np.int64), dest, values, ints, ints, np.zeros(1))
    one = np.ones((1, 1))
    if helper.function == "inverse_cdf":
        return _pick.inverse_cdf, (one, floats.copy(), np.zeros((1, 1), dtype=np.int64), 1)
    taken = np.zeros((1, 1), dtype=np.int64)
    return _pick.sample_rows, (one, one.copy(), ints, floats.copy(), ints + 1, taken, taken.copy(), floats.copy())


def _warm_helper(helper: Helper, check: bool = False) -> Result:
    """Compile the helper's kernel for a run's types or load it; with `check`, only look at Numba's index."""
    if helper in _READY:
        return Result(helper, 0.0, False)
    compiled, args = _helper_call(helper)
    if check:
        return Result(helper, 0.0, logsum_numba._in_cache(compiled, tuple(numba.typeof(a) for a in args)) is not True)  # type: ignore[arg-type]
    with _cache.lock(f"helper-{helper.function}-{helper.codes or 'float32'}"):
        start = time.perf_counter()
        before = sum(compiled.stats.cache_misses.values())  # type: ignore[attr-defined]  # not in the stubs
        compiled(*args)  # type: ignore[operator]  # one row: it compiles or loads, and computes nothing of use
        seconds = time.perf_counter() - start
        fresh = sum(compiled.stats.cache_misses.values()) > before  # type: ignore[attr-defined]
    _READY.add(helper)
    return Result(helper, seconds, fresh)


def _warm(kernel: "Kernel | Helper", coding: dict[str, str] | None = None, check: bool = False) -> Result:
    """Compile the kernel or load it; with `check`, only say (in `compiled`) whether it would compile."""
    if isinstance(kernel, Helper):
        return _warm_helper(kernel, check)
    if isinstance(kernel.plan, LogsumPlan):
        seconds, compiled = logsum_numba.warm(kernel.plan, coding, check)
    else:
        warm = utility_numba.warm_sample if kernel.sample else utility_numba.warm
        seconds, compiled = warm(kernel.plan, coding, check)
    return Result(kernel, seconds, compiled)


def missing(kernels: "list[Kernel | Helper]", coding: dict[str, str] | None = None) -> "list[Kernel | Helper]":
    """The kernels Numba's cache does not hold yet, for the skims of the stores: a look at its
    index for each, with nothing loaded or compiled, so that a warm cache costs a fraction of a second."""
    return [k for k in kernels if _warm(k, coding, check=True).compiled]


def compile_all(
    kernels: "list[Kernel | Helper]", processes: int | None = None, coding: dict[str, str] | None = None
) -> Iterator[Result]:
    """Compile the kernels, giving each result as it is done. In `processes` separate
    processes (default: one for each, up to the cores and MAX_PROCESSES); one runs here.
    `coding` says which skims are coded (`store_coding`)."""
    n = processes or min(len(kernels), _cores.available(), MAX_PROCESSES)
    if _cores.capped():  # --cores caps the processes too, whatever --processes asked for
        n = min(n, _cores.available())
    if n <= 1 or len(kernels) <= 1:
        for kernel in kernels:
            yield _warm(kernel, coding)
        return
    with ProcessPoolExecutor(n, mp_context=SPAWN) as pool:
        futures: list[Future[Result]] = [pool.submit(_warm, kernel, coding) for kernel in kernels]
        for done in as_completed(futures):
            yield done.result()


class Background:
    """Plan the project's kernels, find the ones the cache lacks and compile them in separate
    processes, all in a thread of its own while the caller does other work (a run loads its data
    meanwhile). `wait` joins it and says what happened."""

    def __init__(self, project: Project, processes: int | None = None, coding: dict[str, str] | None = None):
        self.kernels: list[Kernel | Helper] = []  # the ones the cache lacks, once the thread has found them
        self.results: list[Result] = []
        self.failure: Exception | None = None
        self.started = time.perf_counter()
        self._thread = threading.Thread(target=self._go, args=(project, processes, coding), name="choicegraph-compile")
        self._thread.start()

    def _go(self, project: Project, processes: int | None, coding: dict[str, str] | None) -> None:
        try:
            kernels, _ = find(compiled_models(project))
            two_zones = project.world.skim_catalog.two_zones
            self.kernels = missing([*kernels, *(helpers(coding, two_zones) if kernels else [])], coding)
            if self.kernels:
                print(f"kernels: compiling the {len(self.kernels)} the cache lacks while the data loads", flush=True)
                for done in compile_all(self.kernels, processes, coding):
                    self.results.append(done)
        except Exception as exc:  # reported by `wait`: the run goes on and compiles what is left when a step needs it
            self.failure = exc

    def wait(self) -> str | None:
        """Join the thread; one line on what it did, or None when the cache had every kernel."""
        self._thread.join()
        seconds = time.perf_counter() - self.started
        if self.failure is not None:
            return (
                f"a kernel did not compile in advance ({type(self.failure).__name__}: {self.failure}); "
                "the run compiles the others as steps need them"
            )
        if not self.kernels:
            return None
        made = sum(r.compiled for r in self.results)
        return f"{made} of {len(self.kernels)} kernels compiled, {seconds:.0f} s from the start"


def start(project: Project, processes: int | None = None) -> Background:
    """Start, in the background, compiling the kernels the project's models need and the cache
    lacks: the up-front compile of `choicegraph run`. `project` is made with `build=False`, so no
    data is loaded. Its skim store is built here if need be, before this returns, because a kernel
    compiles for the types of its skims (`built_coding`); the planning of the kernels, the look at
    the cache and the compiling go on in the background."""
    coding, _ = built_coding(project)
    return Background(project, processes, coding)
