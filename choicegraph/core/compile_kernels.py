"""`choicegraph compile PROJECT`: build every kernel the project's models need before a run.

A kernel compiles when a model first computes utilities with it, 10 to 40 s for a large mode choice and
about 0.7 GB while it does. Scenarios started together on a cold cache would each pay that.
This module reads the project's specs (no data is loaded), plans the kernel of every model
that has one, and compiles them, several at once in separate processes. They are kept in the
cache folder (`kernels/cache.py`), so the scenarios that follow load them in a fraction of a second,
and a spec edit shows its compile cost once, here, rather than in the first step that uses it.

A model whose logsum has no plan is listed with the reason; a run computes its utilities in NumPy.

Besides the models' kernels, a run uses four small ones that every project shares (`Helper`): the
lookup of a skim by origin and destination (`kernels/skim_lookups.py`, once for each type of skim the store keeps),
and the draws of choices and zone samples (`kernels/draw_choices.py`). With two zone levels there is a fifth, the lookup
of pairs of small zones. They compile for the types the run gives them, so they are built here for the
store's skims, which is why the store is built before anything compiles.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field

import numpy as np

from ..engine import SAMPLE_KEY, CompiledModel
from ..expression_values import varies_for
from ..kernels import logsum_numba, runtime, utility_numba
from ..kernels.logsum_plan import LogsumPlan, plan_logsums, worth_a_row_kernel
from ..kernels.plan import NotPlanned, SkimTypes, read_only
from ..kernels.utility_plan import UtilityPlan, plan_utilities
from ..machine import cores
from ..machine.start_process import SPAWN
from ..skimstore import SkimStore, is_store
from ..spec import ChoiceModel
from ..spec_expressions import Ref
from ..two_zone_skims import SmallZones
from ..via_zone_logsums import VIA_KEY
from .project import Project
from .reporting.colour import mark, show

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
            yield project._models.of(step)[1]  # not project._compiled, which hashes the step's files for a run to save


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
            elif name == VIA_KEY:
                computed(sub.spec.name, sub)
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


def store_types(project: Project) -> tuple[SkimTypes, list[str]]:
    """(how the project's stores keep its skims, the stores not built yet). A kernel
    is compiled for the types of its skims, so it is built for them as the run will
    read them; the manifests are read, no matrix. A skim the stores disagree on is taken for a float32 one."""
    kinds: dict[str, set[str | None]] = {}  # skim -> how each store with it keeps it (None: as float32)
    missing: list[str] = []
    catalog = project.world.skim_catalog
    for folder in catalog.stores():
        if not is_store(folder):
            missing.append(str(folder))
            continue
        store = SkimStore(folder)
        for name in store.names():
            kinds.setdefault(name, set()).add(store.coding.get(name))
    codes = {n: kind for n, (kind, *others) in kinds.items() if kind is not None and not others}
    if (small := catalog.small_zones) is None:
        return SkimTypes(codes), missing
    if not is_store(small):
        return SkimTypes(codes, frozenset()), [*missing, str(small)]
    return SkimTypes(codes, frozenset(SmallZones.open(small).pairs)), missing


def built_types(project: Project) -> tuple[SkimTypes, list[str]]:
    """`store_types`, once the project's skim store is built from its omx files if need be, as a run
    builds it before its first step: a kernel compiles for the types of the skims it will read, so
    the types are known only when the store is. The second part lists the stores that cannot be
    built (no manifest and nothing to build them from)."""
    project.world.skim_catalog.build_stores()
    return store_types(project)


def helpers(types: SkimTypes | None = None) -> list[Helper]:
    """The helper kernels a run uses besides the models' own, for skims kept as `types` says."""
    types = types or SkimTypes()
    found = [Helper("gather")]
    found += [Helper("gather_coded", kind) for kind in sorted(set(types.codes.values()))]
    found += [Helper("overlay")] if types.pairs is not None else []
    return found + [Helper("inverse_cdf"), Helper("sample_rows")]


def _helper_call(helper: Helper) -> tuple[Callable, tuple]:
    """The kernel and a call over one row, with arrays of the types the run gives it (see `data.gather_od`,
    `two_zone_skims.PairSkim.overlay`, `random_draws.pick` and `random_draws.sample_rows`): skims as a store holds them, read-only; the
    rest writable and contiguous."""
    from ..kernels import draw_choices, skim_lookups

    ints, floats = np.zeros(1, dtype=np.int64), np.zeros((1, 1))
    values = read_only(np.zeros(1, dtype=np.float32))
    if helper.function == "gather":
        return skim_lookups.gather, (read_only(np.zeros((1, 1), dtype=np.float32)), ints, ints, ints, np.zeros(1))
    if helper.function == "gather_coded":
        codes = read_only(np.zeros((1, 1), dtype=str(helper.codes)))
        return skim_lookups.gather_coded, (codes, values, ints, ints, ints, np.zeros(1))
    if helper.function == "overlay":
        dest = read_only(np.zeros(1, dtype=np.int32))
        return skim_lookups.overlay, (np.zeros(2, dtype=np.int64), dest, values, ints, ints, np.zeros(1))
    one = np.ones((1, 1))
    if helper.function == "inverse_cdf":
        return draw_choices.inverse_cdf, (one, floats.copy(), np.zeros((1, 1), dtype=np.int64), 1)
    taken = np.zeros((1, 1), dtype=np.int64)
    return draw_choices.sample_rows, (
        one,
        one.copy(),
        ints,
        floats.copy(),
        ints + 1,
        taken,
        taken.copy(),
        floats.copy(),
    )


def _warm(kernel: "Kernel | Helper", types: SkimTypes | None = None, check: bool = False) -> Result:
    """Compile the kernel or load it; with `check`, only say (in `compiled`) whether it would compile."""
    if isinstance(kernel, Helper):
        compiled, args = _helper_call(kernel)
        name = f"helper-{kernel.function}-{kernel.codes or 'float32'}"
        return Result(kernel, *runtime.warm(compiled, name, args, check))
    if isinstance(kernel.plan, LogsumPlan):
        return Result(kernel, *logsum_numba.warm(kernel.plan, types, check))
    warm = utility_numba.warm_sample if kernel.sample else utility_numba.warm
    return Result(kernel, *warm(kernel.plan, types, check))


def missing(kernels: "list[Kernel | Helper]", types: SkimTypes | None = None) -> "list[Kernel | Helper]":
    """The kernels Numba's cache does not hold yet, for the skims of the stores: a look at its
    index for each, with nothing loaded or compiled, so that a warm cache costs a fraction of a second."""
    return [k for k in kernels if _warm(k, types, check=True).compiled]


def compile_all(
    kernels: "list[Kernel | Helper]", processes: int | None = None, types: SkimTypes | None = None
) -> Iterator[Result]:
    """Compile the kernels, giving each result as it is done. In `processes` separate
    processes (default: one for each, up to the cores and MAX_PROCESSES); one runs here.
    `types` says how the skims are kept (`store_types`)."""
    n = processes or min(len(kernels), cores.available(), MAX_PROCESSES)
    if cores.capped():  # --cores caps the processes too, whatever --processes asked for
        n = min(n, cores.available())
    if n <= 1 or len(kernels) <= 1:
        for kernel in kernels:
            yield _warm(kernel, types)
        return
    with ProcessPoolExecutor(n, mp_context=SPAWN) as pool:
        futures: list[Future[Result]] = [pool.submit(_warm, kernel, types) for kernel in kernels]
        for done in as_completed(futures):
            yield done.result()


class Background:
    """Plan the project's kernels, find the ones the cache lacks and compile them in separate
    processes, all in a thread of its own while the caller does other work (a run loads its data
    meanwhile). `wait` joins it and says what happened. types: how the skims are kept, None when that is not known yet (with two
    zone levels, an input adapter writes the store as the data loads): then nothing is compiled, and the steps compile what they need."""

    def __init__(self, project: Project, processes: int | None = None, types: SkimTypes | None = None):
        self.kernels: list[Kernel | Helper] = []  # the ones the cache lacks, once the thread has found them
        self.results: list[Result] = []
        self.failure: Exception | None = None
        self.started = time.perf_counter()
        self._thread = threading.Thread(target=self._go, args=(project, processes, types), name="choicegraph-compile")
        self._thread.start()

    def _go(self, project: Project, processes: int | None, types: SkimTypes | None) -> None:
        if types is None:
            return
        try:
            kernels, _ = find(compiled_models(project))
            self.kernels = missing([*kernels, *(helpers(types) if kernels else [])], types)
            if self.kernels:
                show(mark("quiet", f"kernels: compiling the {len(self.kernels)} the cache lacks while the data loads"))
                for done in compile_all(self.kernels, processes, types):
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
    compiles for the types of its skims (`built_types`); the planning of the kernels, the look at
    the cache and the compiling go on in the background."""
    types, unbuilt = built_types(project)
    unknown = (
        unbuilt and types.pairs is not None
    )  # which skims pairs of small zones have; one level is taken for float32
    return Background(project, processes, None if unknown else types)
