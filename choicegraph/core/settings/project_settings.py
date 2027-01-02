"""ProjectDecl: what project.yaml and its parents declare (the loaders; Project runs it)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

from ..._closest_name import closest
from ...errors import SpecError
from ...yaml_lines import at_file
from ..choices.choice import METHODS
from ..choices.skip_households import NONE as NO_SKIP, OPTION as SKIP_OPTION, SkipLimit, parse_skip_limit
from ..packages import step_changes
from ..packages.declarations import DEFAULT_CHUNK_MB, Declarations, PackageDecl
from ..packages.extensions import package_roots
from ..packages.run_order import DEFAULT_FLOW, RunEntry, packages_of, parse_flows
from ..packages.step_changes import Place
from ..steps.package_files import load_package, step_names
from ..tables import constants as constants_file
from ..tables.constants import Constants
from ..world import homes_kept_aside
from ..world.inputs import SAMPLE_OPTION, InputDecl, change_to, changed, parse_inputs
from ..world.skim_catalog import Entry, Scaling, parse_catalog, take_scaling
from . import (
    ai_chat,
    coefficient_rows,
    extends,
    groups,
    local,
    options as project_options,
    scenario_specs,
    scenarios,
)
from .extends import Layer
from .fetch import KEY as FETCH, Fetch, parse as parse_fetch
from .options import KERNELS_OPTION
from .save import KEY as SAVE, Save, parse as parse_save
from .scenarios import Scenario
from .zone_map import KEY as MAP, ZoneMap, parse as parse_map

# keys that save: took over: {key: how it is written now}
MOVED = {
    "log": "save: {reasons: 1%}",
    "outputs": "save: {state: false}",
    "checkpoint": "save: {checkpoints: all}",
}


@dataclass
class ProjectDecl:
    name: str
    root: Path
    packages: list[str]
    seed: int
    data: str | None
    options: dict = field(
        default_factory=dict
    )  # options:, and sample, inputs_dir and skims_dir (core.settings.options)
    run: list[RunEntry] | None = None  # the chosen flow: packages, stages and loops, in order
    skims: list[Entry] = field(default_factory=list)  # the run's skim stores, as parse_catalog reads skims:
    scaling: Scaling | None = None  # times: of skims:, the skims read times a number
    method: str = "eet"  # how micro choices are drawn: eet (explicit error terms) or monte_carlo
    save: Save = field(default_factory=Save)  # save: what a run keeps on disk beside its results (core.settings.save)
    skip_failed_households: SkipLimit = NO_SKIP  # households a run may skip when a chooser has no alternative
    option_sources: dict = field(default_factory=dict)  # option name -> project.yaml or local.yaml
    inputs: dict[str, InputDecl] = field(default_factory=dict)  # which file fills which table
    # where project.yaml, packages/ and the input adapter are read: the project folder, or the config/ a saved
    # run keeps of them (root is then the project folder its inputs are read from)
    config: Path = None  # type: ignore[assignment]  # set to root by __post_init__
    # the project and the projects it extends (core.settings.extends), nearest first; packages and adapters are looked
    # up in each in turn. A saved run's config/ is one project with no parent.
    chain: list[Layer] = None  # type: ignore[assignment]  # set to [config] by __post_init__
    origins: dict[str, str] = field(default_factory=dict)  # "seed", "options.links" -> the project.yaml that set it
    flow: str = DEFAULT_FLOW  # the flow of run: this project runs (--flow; default: the first one written)
    flows: dict = field(default_factory=dict)  # every flow of run: by name, in order (None entries: left out)
    keep_aside: float | None = None  # keep_aside: of a survey, the share of its homes that only validate reads
    survey_part: str | None = (
        None  # which homes are read (core.world.homes_kept_aside), None: all of them, as a run does
    )
    # local.yaml's memory:, cores:, max_workers:, chunk_mb: and heartbeat:, how a run is done on this machine (core.settings.local)
    memory_gb: float | None = None  # the run's own memory in GB (core.parallel.budget), None: available memory less 10%
    cores: int | None = None  # the cores the run may use, threads and processes (machine.cores), None: every core
    max_workers: int | None = None  # the most blocks at once, as `choicegraph tune` found
    max_workers_cores: int | None = None  # on how many cores it was found
    chunk_mb: float | None = DEFAULT_CHUNK_MB  # memory budget of each model step, in MB (None: one chunk)
    heartbeat: float | None = (
        None  # seconds between the lines a run in blocks says how far it is (core.reporting.progress)
    )
    constants: Constants = field(default_factory=Constants)  # constants.yaml of the project and its parents: c.name
    scenario: Scenario | None = None  # --scenario, already applied to the fields above
    # steps: of project.yaml, {package: {step label: change}} (None takes the step out), applied to the packages
    # (core.packages.step_changes)
    step_changes: dict[str, dict[str, dict | None]] = field(default_factory=dict)
    # steps: without the scenario's, as step_changes and step_places are; None: the scenario has none
    own_steps: tuple[dict[str, dict[str, dict | None]], dict[str, list[Place]]] | None = None
    # "<package>.<step label>" -> where steps: of the project and of those it extends changes it, nearest first
    step_places: dict[str, list[Place]] = field(default_factory=dict)
    # coefficients: of project.yaml and the projects it extends, in the order they apply (core.settings.coefficient_rows)
    changed_rows: coefficient_rows.Rows = field(default_factory=list)
    fetch: list[Fetch] = field(default_factory=list)  # the commands that bring the data files (core.settings.fetch)
    zone_map: ZoneMap | None = None  # map: the shapes of the zones, for the app's maps alone (core.settings.zone_map)
    # a survey project read for an estimation (core.estimation): package -> the steps whose models it reads, which are
    # there whether its package.yaml lists them or not, and choose nothing. None: a project as any other
    estimated: dict[str, tuple[str, ...]] | None = None
    # a parent's summaries this run cannot work out, left out of the packages: {package: {summary: why}} (core.check.graph)
    dropped: dict[str, dict[str, str]] = field(default_factory=dict)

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
        """The folder of the chain that holds the file of `file.py:function`."""
        file = ref.partition(":")[0]
        return next((f for f in self.folders if (f / file).exists()), self.config)

    @property
    def tuned(self) -> tuple[int | None, int | None]:
        """What `choicegraph tune` found, as core.parallel.budget takes it."""
        return self.max_workers, self.max_workers_cores

    @classmethod
    def load(
        cls,
        root: str | Path,
        config: str | Path | None = None,
        flow: str | None = None,
        scenario: str | Path | None = None,
        seed: int | None = None,
    ) -> "ProjectDecl":
        """The project at `root`. config: read project.yaml, packages/ and the adapter from this folder
        instead (a saved run's config/); relative paths and the inputs still resolve from root.
        flow: which of project.yaml's flows of run: to take (None: the first one written).
        scenario: the name of a file of scenarios/, or the path of a scenario file (.yaml), to apply over project.yaml
        and local.yaml, after those that it starts from (core.settings.scenarios).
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
            for key in local.MACHINE:
                if key in raw:
                    raise SpecError(f"{key}: is about the machine, not the project; move {key}: to {local.FILE}")
            for key, now in MOVED.items():
                if key in raw:
                    raise SpecError(f"{key}: what a run keeps goes under save: now; write {now}")
            flows = parse_flows(raw.get("run"))
            packages = packages_of(flows)
            name = flow or next(iter(flows))
            if name not in flows:
                hint = closest(name, flows, f"; flows: {', '.join(flows)}")
                raise SpecError(f"project.yaml: no flow {name!r} under run:{hint}")
            run = flows[name]
            if "base_year" in raw:
                raise SpecError("base_year: a run is one year and has no year; delete base_year:")
            ai_chat.parse(raw.get(ai_chat.KEY))  # a mistake is said here; the chat reads it by itself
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
            inputs, constants = raw.get("inputs"), constants_file.load(resolved.chain)
            skims, scaling = take_scaling(raw.get("skims"), resolved.origins.get("skims", "project.yaml"))
            chosen = scenarios.read(resolved.chain, scenario) if scenario else None
            named_by = "project.yaml"  # the file that names the skims' stores
            for layer in chosen.layers if chosen is not None else ():  # each over what is there; --option still wins
                options.update(layer.options)
                sources.update(dict.fromkeys(layer.options, layer.label))
                with at_file(layer.file):
                    inputs = changed(inputs, layer.inputs) if layer.inputs else inputs
                skims, scaling = scenarios.laid_over(layer, skims, scaling)
                named_by = layer.label if layer.skims is not None else named_by
                constants = scenarios.apply_constants(constants, layer)
            if chosen is not None:
                chosen = replace(chosen, inputs=change_to(raw.get("inputs") or {}, inputs or {}))
            steps = extends.over(resolved, chosen.layers if chosen is not None else ())
            if steps.own:
                assert chosen is not None
                chosen = replace(chosen, steps=steps.own)
            stores = parse_catalog(skims, named_by)
            if scaling is not None and not stores:
                raise SpecError(
                    f"{scaling.where}: skims: times: goes with a store, and skims: of project.yaml names none"
                )
            decl = cls(
                raw.get("name", root.resolve().name),
                root,
                packages,
                int(raw.get("seed", 0)) if seed is None else seed,
                raw.get("data"),
                options,
                run,
                stores,
                scaling,
                _parse_method(raw.get("method"), "project.yaml"),
                parse_save(raw.get(SAVE), "project.yaml"),
                parse_skip_limit(raw.get(SKIP_OPTION), "project.yaml"),
                sources,
                parse_inputs(inputs, "project.yaml", _input_places(chosen)),
                config,
                resolved.chain,
                resolved.origins if seed is None else {**resolved.origins, "seed": "--seed"},
                flow=name,
                flows=flows,
                memory_gb=here.memory_gb,
                cores=here.cores,
                max_workers=here.max_workers,
                max_workers_cores=here.max_workers_cores,
                chunk_mb=here.chunk_mb,
                heartbeat=here.heartbeat,
                constants=constants,
                scenario=chosen,
                step_changes=step_changes.parse(steps.changes, packages, written=steps.places),
                step_places=steps.places,
                own_steps=(step_changes.parse(raw.get(step_changes.KEY), packages), resolved.step_places)
                if steps.own
                else None,
                changed_rows=resolved.rows,
                fetch=parse_fetch(
                    raw.get(FETCH), resolved.origins, {layer.label: layer.folder for layer in resolved.chain}
                ),
                zone_map=parse_map(raw.get(MAP), [root, *(layer.folder for layer in resolved.chain[1:])], options),
                keep_aside=homes_kept_aside.share(raw.get("keep_aside"), "project.yaml: keep_aside"),
            )
        for layer in chosen.layers if chosen is not None and chosen.options else ():
            base = replace(decl, options={k: v for k, v in options.items() if k in declared})
            project_options.check(layer.options, base, f"{layer.label}: options:")
        return decl

    def without_scenario(self) -> ProjectDecl:
        """The project as it reads its packages without the scenario: their files, coefficient rows and steps."""
        changes, places = self.own_steps or (self.step_changes, self.step_places)
        return replace(self, scenario=None, step_changes=changes, step_places=places, own_steps=None)

    def load_package(self, name: str) -> PackageDecl:
        """One of the project's packages, its files looked up along the chain and its steps changed as
        project.yaml's steps: says."""
        estimated = None if self.estimated is None else self.estimated.get(name, ())
        runs = estimated is None or self.run is None or name in packages_of({self.flow: self.run})
        changes, places = self._changes(name)
        own, roots = Path(self.folders[0]) / "packages" / name, package_roots(self.folders, name)
        specs = scenario_specs.over(self.scenario, name, roots)
        pkg = load_package([*specs.roots, *roots], changes, places, estimated, runs, own)
        pkg.whole = specs.whole
        pkg.changed = self.changed_files(pkg)
        return pkg.without(self.dropped.get(name))

    def _changes(self, package: str) -> tuple[dict[str, dict | None], dict[str, list[Place]]]:
        """What steps: changes in a package, and where, by the step's label."""
        changes = self.step_changes.get(package, {})
        return changes, {label: self.step_places.get(f"{package}.{label}", []) for label in changes}

    def changed_files(self, pkg: PackageDecl) -> dict[Path, Path]:
        """The coefficients files of a package whose rows the project changes, and the files read in their place."""
        rows = self.coefficient_rows
        return coefficient_rows.apply(rows, self.with_named(pkg)) if rows else {}

    def scenario_rows(self, packages: list[PackageDecl]) -> list[tuple[str, coefficient_rows.Given]]:
        """The coefficient rows that the scenario changes, and those that it starts from, in the order they apply, each with
        its package."""
        if self.scenario is None:
            return []
        by = {layer.label for layer in self.scenario.layers}
        each = ((pkg.name, coefficient_rows.each_row(self.coefficient_rows, self.with_named(pkg))) for pkg in packages)
        return [(package, given) for package, rows in each for given in rows if given.named.by in by]

    def with_named(self, pkg: PackageDecl) -> PackageDecl:
        """The package with the models `coefficients:` names and its package.yaml does not list, as a project it extends
        has them, or as their files say when the project took their steps out: a model that is listed may read their
        files (a logsum), and so may an estimation's."""
        there = {s.label for s in pkg.models}
        left = [m for m in coefficient_rows.by_model(self.coefficient_rows) if m not in there]
        (changes, places), read = self._changes(pkg.name), (self.estimated or {}).get(pkg.name, ())
        listed = _listed(pkg) if left else []
        more = [m for m in left if m in listed or changes.get(m) is not None or self._left_out(pkg, m)]
        return replace(load_package(pkg.roots, changes, places, (*read, *more)), whole=pkg.whole) if more else pkg

    def _left_out(self, pkg: PackageDecl, model: str) -> bool:
        """Whether a model that the package does not list still has its spec there, and no other package has the model."""
        if pkg.find(f"models/{model}.yaml") is None:
            return False
        others = (step_names(p, package_roots(self.folders, p)).listed for p in self.packages if p != pkg.name)
        return not any(model in names for names in others)

    def unknown_rows(self, packages: dict[str, PackageDecl]) -> list[str]:
        """A problem for each model of `coefficients:` that no package has, in its run or out of it, and for each package of
        a scenario's `specs:` that the project has not."""
        whole = {name: self.with_named(pkg) for name, pkg in packages.items()}
        return scenario_specs.unknown(self.scenario, list(packages)) + coefficient_rows.unknown(
            self.coefficient_rows, whole, lambda: [m for p in packages.values() for m in _listed(p)]
        )

    def idle_rows(self, packages: dict[str, PackageDecl]) -> list[str]:
        """A note for each model that this project's own `coefficients:` changes and its run does not have."""
        below = {str(layer.folder / "project.yaml") for layer in self.chain[1:]}
        own = coefficient_rows.by_model([n for n in self.coefficient_rows if n.by not in below])
        run = {s.label for p in packages.values() for s in p.models}
        return [
            f"{rows[0].at}: {coefficient_rows.KEY}.{model}: the run has no {model}, so these numbers are kept and change "
            f"nothing in it"
            for model, rows in own.items()
            if model not in run
        ]

    @property
    def input_places(self) -> dict[str, str]:
        """The file that a message names for a table's entry of inputs:, where it is not project.yaml."""
        return _input_places(self.scenario)

    @property
    def coefficient_rows(self) -> coefficient_rows.Rows:
        """The coefficient rows changed over the packages' CSVs: project.yaml's, and the scenario's over them."""
        return [*self.changed_rows, *(self.scenario.rows if self.scenario is not None else [])]

    def declarations(self, packages: list[str] | None = None) -> Declarations:
        decl = Declarations(constants=self.constants, method=self.method)
        for name in packages or self.packages:
            decl.add(self.load_package(name))
        if set(decl.packages) == set(self.packages):
            for problem in self.unknown_rows(decl.packages):
                raise SpecError(problem)
        groups.apply(decl, self)
        return decl


def _input_places(scenario: Scenario | None) -> dict[str, str]:
    """The tables whose entry a scenario changes, or one that it starts from, with the file that does so last."""
    layers = scenario.layers if scenario is not None else ()
    return {str(table): layer.label for layer in layers for table in layer.inputs}


def _listed(pkg: PackageDecl) -> list[str]:
    """The steps that any package.yaml among a package's folders lists, also one that another stands over."""
    layers = [pkg.roots[i:] for i, root in enumerate(pkg.roots) if (root / "package.yaml").exists()]
    return [label for roots in layers for label in step_names(pkg.name, roots).listed]


def _parse_method(raw: object, where: str) -> str:
    """method: of project.yaml: eet (the default) or monte_carlo."""
    if raw is None:
        return "eet"
    if raw not in METHODS:
        raise SpecError(f"{where}: method: is {' or '.join(METHODS)}, got {raw!r}")
    return str(raw)


def parse_kernels(raw: object) -> bool:
    """--option kernels=require: True when a model with no kernel is an error. auto (the
    default) goes on with NumPy."""
    if raw is None or str(raw).lower() == "auto":
        return False
    if str(raw).lower() == "require":
        return True
    raise SpecError(f"--option {KERNELS_OPTION} is require or auto, not {raw!r}")
