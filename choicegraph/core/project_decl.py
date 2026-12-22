"""ProjectDecl: what project.yaml and its parents declare (the loaders; Project runs it)."""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING


from ..spec import SpecError
from .choice import (
    METHODS,
)
from .checkpoints import Checkpoint
from .checkpoints import parse as parse_checkpoint
from . import local
from .. import _cores
from .budget import parse_memory
from .progress import parse_heartbeat
from .catalog import Entry, parse_catalog
from .decl import (
    DEFAULT_CHUNK_MB,
    Declarations,
    PackageDecl,
    chunk_mb,
    load_package,
)
from . import constants as constants_file
from . import coefficient_rows, extends, scenarios, step_changes
from . import options as project_options
from .options import KERNELS_OPTION, SAMPLE_OPTION
from .constants import Constants
from .scenarios import Scenario
from .extends import Layer
from .extensions import package_roots
from ..yaml_lines import at_file, key_lines
from .inputs import InputDecl, parse_inputs
from .outputs import Outputs, parse_outputs
from .runplan import DEFAULT_FLOW, RunEntry, packages_of, parse_flows
from .skip import NONE as NO_SKIP, OPTION as SKIP_OPTION, SkipLimit, parse_skip_limit
from .reasons import (
    NONE,
    Reasons,
    parse_reasons,
)

if TYPE_CHECKING:
    pass


@dataclass
class ProjectDecl:
    name: str
    root: Path
    packages: list[str]
    seed: int
    data: str | None
    options: dict = field(default_factory=dict)  # options:, and sample, inputs and skims (core.options)
    run: list[RunEntry] | None = None  # the chosen flow: packages, stages and loops, in order
    chunk_mb: float | None = DEFAULT_CHUNK_MB  # memory budget of each model step, in MB (None: one chunk)
    skims: Entry | None = None  # the run's skim store, as parse_catalog reads skims:
    reasons: Reasons = NONE  # log: reasons: whose reasons the choice log keeps
    method: str = "eet"  # how micro choices are drawn: eet (explicit error terms) or monte_carlo
    outputs: Outputs = field(default_factory=Outputs)  # what a saved run keeps on disk
    checkpoint: Checkpoint = field(default_factory=Checkpoint)  # checkpoints a run writes as it goes
    skip_failed_households: SkipLimit = NO_SKIP  # households a run may skip when a chooser has no alternative
    option_sources: dict = field(default_factory=dict)  # option name -> project.yaml or local.yaml
    inputs: dict[str, InputDecl] = field(default_factory=dict)  # which file fills which table
    # where project.yaml, packages/ and the input adapter are read: the project folder, or the config/ a saved
    # run keeps of them (root is then the project folder its inputs are read from)
    config: Path = None  # type: ignore[assignment]  # set to root by __post_init__
    # the project and the projects it extends (core.extends), nearest first; packages and adapters are looked up in
    # each in turn. A saved run's config/ is one project with no parent.
    chain: list[Layer] = None  # type: ignore[assignment]  # set to [config] by __post_init__
    origins: dict[str, str] = field(default_factory=dict)  # "seed", "options.links" -> the project.yaml that set it
    memory_gb: float | None = None  # memory: the run's own memory in GB (core.budget), None: available memory less 10%
    flow: str = DEFAULT_FLOW  # the flow of run: this project runs (--flow; default: the first one written)
    flows: dict = field(default_factory=dict)  # every flow of run: by name, in order (None entries: left out)
    heartbeat: float | None = (
        None  # heartbeat: seconds between the lines a run in blocks says how far it is (core.progress)
    )
    cores: int | None = None  # cores: the cores the run may use, threads and processes (_cores), None: every core
    constants: Constants = field(default_factory=Constants)  # constants.yaml of the project and its parents: c.name
    scenario: Scenario | None = None  # --scenario: scenarios/<name>.yaml, already applied to the fields above
    # steps: of project.yaml, {package: {step label: change}} (None takes the step out), applied to the packages (core.step_changes)
    step_changes: dict[str, dict[str, dict | None]] = field(default_factory=dict)
    # coefficients: of project.yaml and the projects it extends, model -> its CSVs of changed rows (core.coefficient_rows)
    changed_rows: coefficient_rows.Rows = field(default_factory=dict)
    # a survey project read for an estimation (core.estimation): package -> the steps whose models it reads, which are
    # there whether its package.yaml lists them or not, and choose nothing. None: a project as any other
    estimated: dict[str, tuple[str, ...]] | None = None

    def __post_init__(self) -> None:
        if self.config is None:
            self.config = self.root
        if self.chain is None:
            self.chain = [Layer(self.config)]

    @property
    def folders(self) -> list[Path]:
        """The folders project.yaml, packages/ and the adapters are read from, nearest first."""
        return [layer.folder for layer in self.chain]

    def find_config(self, rel: str | Path) -> Path | None:
        """A file of the project's config (an adapter, a file under packages/), from the first project of the
        chain that has it."""
        return extends.find(self.chain, rel)

    def adapter_root(self, ref: str) -> Path:
        """The folder of the chain that holds the file of `file.py:function`, for _load_function."""
        file = ref.partition(":")[0]
        return next((f for f in self.folders if (f / file).exists()), self.config)

    @classmethod
    def load(
        cls,
        root: str | Path,
        config: str | Path | None = None,
        flow: str | None = None,
        scenario: str | None = None,
        seed: int | None = None,
    ) -> "ProjectDecl":
        """The project at `root`. config: read project.yaml, packages/ and the adapter from this folder
        instead (a saved run's config/); relative paths and the inputs still resolve from root.
        flow: which of project.yaml's flows of run: to take (None: the first one written).
        scenario: the name of a file of scenarios/ to apply over project.yaml and local.yaml (core.scenarios).
        seed: the seed of the random draws, over project.yaml's (run --seed)."""
        root = Path(root)
        config = Path(config) if config is not None else root
        path = config / "project.yaml"
        if not path.exists():
            raise SpecError(f"{config}: no project.yaml")
        with at_file(path):
            resolved = extends.resolve(config)  # project.yaml over the projects it extends
            raw = resolved.raw
            if "packages" in raw:
                raise SpecError("packages: run: is the only list of packages now; delete packages:")
            flows = parse_flows(raw.get("run"))
            packages = packages_of(flows)
            name = flow or next(iter(flows))
            if name not in flows:
                near = difflib.get_close_matches(name, list(flows), n=3)
                raise SpecError(
                    f"project.yaml: no flow {name!r} under run:"
                    + (f"; closest: {', '.join(near)}" if near else f"; flows: {', '.join(flows)}")
                )
            run = flows[name]
            if "base_year" in raw:
                raise SpecError("base_year: a run is one year and has no year; delete base_year:")
            options = dict(raw.get("options") or {})
            declared = set(options)
            sources = {k: resolved.origins.get(f"options.{k}", "project.yaml") for k in options}
            project_options.refuse_settings(options, "project.yaml: options")
            if raw.get(SAMPLE_OPTION) is not None:
                options[SAMPLE_OPTION] = raw[SAMPLE_OPTION]
                sources[SAMPLE_OPTION] = resolved.origins.get(SAMPLE_OPTION, "project.yaml")
            here = local.read(config, declared)  # this machine's options win over project.yaml's
            options.update(here.options)
            sources.update(dict.fromkeys(here.options, "local.yaml"))
            inputs, skims, constants = raw.get("inputs"), raw.get("skims"), constants_file.load(resolved.chain)
            chosen = scenarios.read(resolved.chain, scenario) if scenario else None
            if chosen is not None:  # over project.yaml and local.yaml; --option still wins
                parse_inputs(chosen.inputs, chosen.label)  # an error names the scenario's file
                options.update(chosen.options)
                sources.update(dict.fromkeys(chosen.options, chosen.label))
                inputs = {**(inputs or {}), **chosen.inputs} if chosen.inputs else inputs
                skims = chosen.skims if chosen.skims is not None else skims
                constants = scenarios.apply_constants(constants, chosen)
            decl = cls(
                raw.get("name", root.name),
                root,
                packages,
                int(raw.get("seed", 0)) if seed is None else seed,
                raw.get("data"),
                options,
                run,
                chunk_mb(raw.get("chunk_mb", DEFAULT_CHUNK_MB), "project.yaml"),
                parse_catalog(skims, chosen.label if chosen and chosen.skims is not None else "project.yaml"),
                _parse_log(raw.get("log"), "project.yaml"),
                _parse_method(raw.get("method"), "project.yaml"),
                parse_outputs(raw.get("outputs"), "project.yaml"),
                parse_checkpoint(raw.get("checkpoint"), "project.yaml"),
                parse_skip_limit(raw.get(SKIP_OPTION), "project.yaml"),
                sources,
                parse_inputs(inputs, "project.yaml"),
                config,
                resolved.chain,
                resolved.origins if seed is None else {**resolved.origins, "seed": "--seed"},
                parse_memory(raw.get("memory"), "project.yaml"),
                flow=name,
                flows=flows,
                cores=_cores.parse(raw.get("cores"), "project.yaml"),
                heartbeat=parse_heartbeat(raw.get("heartbeat"), "project.yaml"),
                constants=constants,
                scenario=chosen,
                step_changes=step_changes.parse(raw.get(step_changes.KEY), packages),
                changed_rows=resolved.rows,
            )
        if chosen is not None and chosen.options:
            base = replace(decl, options={k: v for k, v in options.items() if k in declared})
            project_options.check(chosen.options, base, f"{chosen.label}: options:")
        return decl

    def load_package(self, name: str) -> PackageDecl:
        """One of the project's packages, its files looked up along the chain and its steps changed as
        project.yaml's steps: says."""
        changes = self.step_changes.get(name)
        rows = self.coefficient_rows
        estimated = None if self.estimated is None else self.estimated.get(name, ())
        pkg = load_package(package_roots(self.folders, name), changes, self._added(name, changes or {}), estimated)
        if rows:
            pkg.changed = coefficient_rows.apply(rows, pkg)
        return pkg

    @property
    def coefficient_rows(self) -> coefficient_rows.Rows:
        """The coefficient rows changed over the packages' CSVs: project.yaml's, and the scenario's over them."""
        out = dict(self.changed_rows)
        for model, file in (self.scenario.rows if self.scenario is not None else {}).items():
            out[model] = [*out.get(model, []), file]
        return out

    def _added(self, package: str, changes: dict) -> dict[str, tuple[str, int | None]]:
        """{label: (file, line)} of each step that project.yaml's steps: adds to `package`, for the graph and lint."""
        files = {layer.label: layer.folder / "project.yaml" for layer in self.chain}
        out: dict[str, tuple[str, int | None]] = {}
        for label, change in changes.items():
            if not isinstance(change, dict) or not set(change) & set(step_changes.KINDS):
                continue
            file = files.get(
                self.origins.get(f"{step_changes.KEY}.{package}.{label}", ""), self.chain[0].folder / "project.yaml"
            )
            lines = key_lines(file.read_text()) if file.exists() else {}
            full = (step_changes.KEY, f"{package}.{label}")  # as <package>.<step>, or by its name alone
            out[label] = (str(file), lines.get(full) or lines.get((step_changes.KEY, label)))
        return out

    def declarations(self, packages: list[str] | None = None) -> Declarations:
        decl = Declarations(constants=self.constants)
        for name in packages or self.packages:
            decl.add(self.load_package(name))
        if set(decl.packages) == set(self.packages) and self.estimated is None:
            for problem in coefficient_rows.unknown(self.coefficient_rows, decl.packages):
                raise SpecError(problem)
        return decl


def _parse_method(raw: object, where: str) -> str:
    """method: of project.yaml: eet (the default) or monte_carlo."""
    if raw is None:
        return "eet"
    if raw not in METHODS:
        raise SpecError(f"{where}: method: is {' or '.join(METHODS)}, got {raw!r}")
    return str(raw)


def _parse_log(raw, where: str) -> Reasons:
    """The log: block of project.yaml: reasons: (all, none, 1%, {households: [...]})."""
    if raw is None:
        return NONE
    if not isinstance(raw, dict) or set(raw) - {"reasons"}:
        raise SpecError(f"{where}: log: takes reasons: (all, none, a percent such as 1%, or {{households: [ids]}})")
    return parse_reasons(raw.get("reasons"), f"{where}: log")


def parse_kernels(raw: object) -> bool:
    """--option kernels=require: True when a model with no kernel is an error. auto (the
    default) goes on with NumPy."""
    if raw is None or str(raw).lower() == "auto":
        return False
    if str(raw).lower() == "require":
        return True
    raise SpecError(f"--option {KERNELS_OPTION} is require or auto, not {raw!r}")
