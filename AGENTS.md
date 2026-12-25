# AGENTS.md

Notes for coding agents working on choicegraph. Keep this file short. When you change
a rule, a command or the layout, update this file in the same PR: run
`python scripts/update_agents_md.py` for the generated blocks (a test fails while they
are stale) and edit the rest by hand.

## Commands

<!-- BEGIN GENERATED: commands -->
```
uv sync                                                            # setup: environment from uv.lock, Python >=3.11; add --extra (aequilibrae) or --group (docs)
uv run pytest                                                      # quick suite on every core; run this while developing (tiers in tests/conftest.py)
uv run pytest -n 0                                                 # the same in one process, for pdb or a single test
uv run pytest --runslow                                            # also run tests marked slow (Numba compilation, large examples)
uv run pytest --runbenchmark                                       # also run tests marked benchmark (need external data)
uv run pytest -q --runslow                                         # every test, as CI runs them (Python versions below)
uv run ruff check .                                                # lint (bug rules only); CI fails on any finding
uv run ruff format --check .                                       # formatting; run `uv run ruff format .` to fix
uv run mypy                                                        # mypy on choicegraph/ at its default level; CI fails on any error
uv run pytest -q --runslow --cov                                   # tests with coverage; a manual CI job fails below the floor in pyproject.toml
uv run choicegraph graph PROJECT                                   # draw the model system: entities, links, models, inputs and run order
uv run choicegraph lint PROJECT                                    # check declarations, models, links and measures without loading data
uv run choicegraph estimate NAME PROJECT                           # experimental: fit a model's coefficients to what a survey's people chose
uv run choicegraph config PROJECT                                  # print what project.yaml resolves to, each value with the file it came from (no run)
uv run choicegraph list PROJECT                                    # list the project's saved runs: name, status, time, memory, households, disk
uv run choicegraph compare RUN PROJECT                             # a scenario's run beside its base run: summaries, trips, roads, time and memory
uv run choicegraph new NAME                                        # make a project folder that extends a starter and holds only your changes (--copy: all its files)
uv run choicegraph copy STEPS                                      # copy one step's files (its spec, coefficients) from the project's parent into it, to edit them
uv run choicegraph import TOOL                                     # turn another tool's configs into a project: import activitysim CONFIGS OUT
uv run choicegraph trace COLUMN PROJECT                            # where a column comes from and which steps use it: trace tours.cars
uv run choicegraph status RUN PROJECT                              # which steps of a saved run an edit made stale; no data is loaded
uv run choicegraph compile PROJECT                                 # build the kernels the project's models need, so that runs start warm; no data is loaded
uv run choicegraph run PROJECT                                     # run the project in its run order
uv run choicegraph explain RUN MODEL                               # why choosers chose what they chose, from a saved run
uv run choicegraph coefficients SPEC NAMES                         # print a spec's coefficients: by key and alternative for p.name[..., alt]
uv run choicegraph spec WHAT                                       # show how a model spec reads: spec show SPEC prints its terms and attributes
uv run choicegraph tables PROJECT                                  # describe every table as Markdown: its columns, units, ranges, codes and links
uv run choicegraph schema PROJECT                                  # write JSON Schemas so editors check and complete the project's YAML
uv run choicegraph skills ACTION                                   # install or list the agent skills this version ships, for the agents that write specs and projects
uv run sphinx-build -W --keep-going -b html docs docs/_build/html  # docs build; also run by the docs workflow
```
<!-- END GENERATED: commands -->

`scripts/container_checks.sh` runs CI's lint and test jobs (lint and tests on Python 3.11 by default; name 3.12, 3.13 or 3.14 to test those), in
Linux Docker containers or, without Docker, directly on the machine; when GitHub Actions can't run, run it once the PR is ready to
merge and record the results in the PR.

`.github/workflows/tests.yml` and `docs-check.yml` run on GitHub's own runners (`ubuntu-latest`), never on a
self-hosted one, because a PR from a fork runs them. The kernel cache comes from `actions/cache`.
Every run, PR or main, runs every test (`pytest -q --runslow`): a PR on Python 3.11, main and a run started by hand on 3.11 to 3.14. Locally, run only the quick relevant tests.

uv manages the environment: change dependencies with `uv add`/`uv remove` (or edit
`pyproject.toml` and run `uv lock`) and commit `uv.lock`. Run lint, the format check and mypy
before pushing; CI runs the same commands. Ruff checks bug rules only, and
`uv run ruff format .` sets the style (config in `pyproject.toml`). Fix a finding
rather than silencing it; a `# noqa` or `# type: ignore[code]` needs a reason after it.
Type new functions' parameters and returns; narrow `X | None` with a check instead of
ignoring it.

Run `uv run pre-commit install` once per clone. Its hook runs `ruff check --fix` and
`ruff format` on the files you stage (`.pre-commit-config.yaml`, the same ruff version as
the dev group). It is a fast local check only; CI's `ruff check .` and `ruff format --check .` stay the gate.

AequilibraE on a Mac compiles from source (under a minute): `brew install libomp`, then `uv sync --extra aequilibrae`.
No llvm, `CC` or `CXX`. A sandboxed agent (error: `Unknown linker(s)`, or `~/.cache/uv` not writable) needs:

```
export UV_CACHE_DIR="$TMPDIR/uv-cache"    # keep it set for later uv commands
AR="$(xcode-select -p)/Toolchains/XcodeDefault.xctoolchain/usr/bin/ar" uv sync --extra aequilibrae
```

Agent skills (`choicegraph/skills/<name>/SKILL.md`, in the wheel) are for the agents of people who use choicegraph, not for working on this repo. `reference/` holds
the docs pages they read, copied as plain Markdown, and the help of every command: never edit it, change `docs/` or the parser and run `python scripts/update_skills.py`
(`tests/test_skills.py` fails while it is stale and checks that each spec example lints and each `choicegraph ...` a skill names exists). `.claude/skills/<name>` links to the
package copy, so this repo's agents use the same skills.
Importing ActivitySim configs: `choicegraph import activitysim CONFIGS_DIR OUT_DIR` (`extensions/activitysim/importer/`: `spec.py` converts one spec, `project.py` a whole folder, `annotate.py` annotate and preprocessor CSVs, `ties.py` which cells are one ActivitySim coefficient and which it holds fixed (`<model>.parameters.yaml`),
`wiring.yaml` holds what ActivitySim's names and configs don't say). Porting one ActivitySim model: `benchmarks/activitysim/scripts/asim_spec.py` turns a spec
CSV and its coefficients into a choicegraph spec and CSV (one term per row, one CSV
column per alternative), and
`benchmarks/activitysim/scripts/asim_reference.py` makes ActivitySim reference runs up
to a given model (kept, so each seed runs once).
To compare two refs on speed and memory, run `benchmarks/run_region.sh --old origin/main --new HEAD --households 5k` (5k, 50k or full; README: `benchmarks/README.md`) on a quiet machine,
rather than writing a harness; it makes the worktrees, runs cold and interleaved warm runs on the data pack and writes the tables and charts.
A change that stores, copies or keeps data runs `benchmarks/memory/` (README: what holds a run's memory) and
`uv run pytest --runbenchmark tests/test_memory_held.py`, whose ceilings it lowers, and records the figures in its PR.
Try the CLI on `examples/mtc_small` (`lint` and `graph` need no data; `run` needs the data its README sets up).
To get the MTC region's data (skim store, households, network, ActivitySim env lock) from a prebuilt data pack, run `CHOICEGRAPH_DATA_PACK=<pack folder> scripts/data_pack.sh use ~/data`; its header says how and how to build a pack.
What runs, and in which order, is `Project.plan` (`core/runplan.py`): one flat list of steps with the loops over them, made
from `run:` (entries `package`, `package.stage`, `loop:`; a loop is declared only there, never in a package.yaml; `run:` may name several flows, and `--flow` takes one). Walk it;
never read `run:` or a package's loops directly, and never name a saved step by its index (`package.label`).
A package.yaml holds the run order alone: step names under stages (`steps: {tours: [make_tours, tour_mode]}`). A step's settings are top-level keys
of `models/<step>.yaml`, beside its spec (`_yaml.STEP_KEYS`, `decl._named_step`), and its file names start from that file: read them with `StepContext.file`.
Read a spec with `_yaml.read_spec_yaml`, which drops those keys. How shadow prices are found (`method:` ...) is in the spec's `shadow_pricing:` block and reaches the
step as `options["shadow_pricing"]`. A step written out in package.yaml still loads (the test city uses it), but starters, examples and docs use names.
An extension ships whole steps that need no spec in `STEPS` (`ExtensionStep`, `core/extensions.py`); a package named after the extension lists one by
name, another says `use: <extension>.<step>` in its file, with settings under `with:`. Its reads, writes and skims come from its settings, which lint checks.
ActivitySim's code between its models (vehicles, school escorting, trip retries, trip matrices, ...) is such steps (`extensions/activitysim/steps.py`):
a starter lists the step's name, never `python:` with hand-written reads:/writes: for the extension's own code.
Tables a run writes for other tools are one such step, `write_tables` (`core/outputs.py`; `core/save.py` reads `save:`, what a run keeps: reasons, checkpoints, state); what a package writes for people goes flat in `runs/NAME/outputs/<package>/` (`Layout.of_package`, `core/layout.py`; summaries in its `summaries/`), core's own files (`loop.parquet`, `skipped_households.parquet`) at `outputs/`, everything else in `state/`; a run writes them only when its `run:` has the step. A step that gives `ExtensionStep.join` runs in every block and the combine phase joins its files.
A model kind binds models only through `step.chunks`/`step.row_chunks`, or `step.all_at_once(reason)`; a bind
outside core's chunker inside a model step stops the run (`engine.BIND_GATE`, `tests/test_core_bind_gate.py`).
Tests read the small test city in `tests/data/city` (`copy_city`, and `copy_loop` for a demand and supply loop, in
`tests/citydata.py`), never `examples/` and never a download. The MTC starter and `examples/mtc_small`'s loop are run whole on a checked-in slice
of prototype_mtc (`tests/data/mtc`, helpers in `tests/mtcdata.py`, `tests/test_mtc_slice.py`), and the importer tests read ActivitySim's configs in
`tests/data/asim_configs`. The benchmark tier reads `CHOICEGRAPH_BENCH_DATA`.

## Map

<!-- BEGIN GENERATED: map -->
```
benchmarks/                                          # activitysim, aequilibrae and skims comparisons, and kernels (step timing, parity), with results
choicegraph/                                         # package root: spec compiler, engines (NumPy reference, generated Numba logsum kernels), skim store, CLI
choicegraph/core/                                    # general core: declarations (project_decl), steps (the types of step a package lists, one class each), store, choice log, capacity, project (step_context: what a step sees), graph (lint), render (graph drawings), launch (`execute`: the one way a run starts, from `choicegraph run` and `choicegraph.run`), rounds
choicegraph/core/graph_page/                         # the interactive page of `choicegraph graph -o page.html`; holds vis-network, not ours to edit
choicegraph/extensions/                              # extensions that ship with choicegraph, one folder each
choicegraph/extensions/activitysim/                  # the activitysim extension: models.yaml (every ActivitySim model) and its kinds
choicegraph/extensions/activitysim/importer/         # `choicegraph import activitysim`: spec.py converts one spec, project.py a whole configs folder, wiring.yaml
choicegraph/extensions/activitysim/projects/mtc/     # starter project on prototype_mtc data: a demo and parity check
choicegraph/extensions/activitysim/projects/mwcog/   # starter project on prototype_mwcog data: work from home, transit passes, free parking, telecommute
choicegraph/extensions/activitysim/projects/sandag/  # SANDAG ABM3 on its small sample: two zone systems, external travel (being ported)
choicegraph/extensions/aequilibrae/                  # road assignment with AequilibraE, inside a demand and supply loop
choicegraph/skills/                                  # agent skills that ship in the package (SKILL.md by hand, reference/ by scripts/update_skills.py)
docs/                                                # Sphinx site: index (run picture), status.md, concepts/, models/, develop/ (developer guide), api/, extensions/
examples/                                            # the example projects: mtc_region (the whole Bay Area, 50,000 households) is the one the docs' loop walkthrough runs; mtc_small is its 25-zone base, which it extends
examples/mtc_region/                                 # mtc_small for all 1,454 zones, the docs' MTC loop example: build.py downloads the data and makes the project, with a household count and a loop pass limit (docs/mtc-loop.md)
examples/mtc_small/                                  # prototype_mtc's 5,000 households with an AequilibraE road assignment loop: the small version, and the project mtc_region extends (needs data and a download)
examples/own_code/                                   # the MTC starter with a project Python step (cars_per_worker), summaries and the pip extension cg_av (kind av.target_share, AV ownership); its README has the commands (needs data)
scripts/                                             # repository tooling, such as update_agents_md.py
tests/                                               # pytest suite; tiers and markers in tests/conftest.py; data/ and toy_data.py hold what tests read
tests/data/asim_configs/                             # ActivitySim 1.6.0's prototype_mtc, prototype_mwcog and prototype_arc configs, for the importer's tests
tests/data/city/                                     # the one-year test city: travel, land use and housing on synthetic data; tests copy it
tests/data/mtc/                                      # a slice of prototype_mtc (25 zones, 200 households, skims) for whole runs of the MTC starter; README.md says where it comes from
```
<!-- END GENERATED: map -->

A project is a folder with `project.yaml`; read `docs/concepts/packages.md` before
changing how packages, extensions or kinds are found.
A package's files are found first match wins, except `entities.yaml`: every folder's file is used, nearest first, and each adds to the
ones below (`core/entity_files.py`: keys agree, columns, derived columns, links and checks are united), so a project adds its region's columns in
`packages/activitysim/entities.yaml` (the starters do) or a road network's in `packages/aequilibrae/entities.yaml` without copying the extension's file. Never make a
package only to carry columns. A project changes one step's settings with `steps: {<package>.<label>: {...}}` in project.yaml
(`core/step_changes.py`, merged into the step as JSON merge patch, null deletes), never by copying a `package.yaml`.
An estimation (`estimations/NAME/estimation.yaml`, `core/estimation.py`) calls each listed model on a survey project's tables with `project.model`: nothing is drawn, and
the models need not be in the survey's package.yaml (`ProjectDecl.estimated`), and only packages whose package.yaml is the survey's own run steps. A bundle (`core/bundle.py`) must give the engine's utilities from its files alone (`tests/test_estimation.py`).
`core/fit.py` fits bundles (likelihood, derivatives, limits, errors; knows no project), and `core/estimate.py` is all around it: which cells are one number, what is held and why, the report,
the scenario `<name>_estimated` and `--accept`. A coefficients file has one set of cells, so models that read one file are fitted together. Models are fitted in the order of `models:` (`estimation.run`): a bundle is written after the
fits whose values its logsums read (`Plan.needs`, `Project._change_coefficients`), and a wrong order is refused (`Plan.wrong`). Destinations go through `core/fit_zones.py`, which reads the
bundle's files at each step and must give `fit.Data`'s numbers (`tests/test_estimate_destination.py`): never hold every zone's rows. `sample: N` under a model writes a sample of zones instead: `BoundModel._with_observed` puts the
observed zone in once more than it was drawn, always, which is what `sample_correction` needs for draws with replacement (a fit draws no other way); its draws are not the run's (`ModelCall.design`). A nest's scale is a limit to those inside it (`fit._step`); a size term's weights are fitted by their logs, one held as the unit (`estimate._units`), from tables the bundle has beside its rows (`bundle.size_terms`). A step takes a cost and its product with a value of time (`fit._products`), so `evaluate(..., straight=)` leaves the bend of those products out, but at the end. Derivatives are analytic: check a change against differences (`tests/test_fit.py`).
Named numbers are `constants.yaml` at a project's root (`core/constants.py`), merged along `extends:` (nearest wins per name), read as `c.name` / `c.name[code or alt]` in specs and entity expressions.
`parameters:` in a settings file (calibration, estimation) says which coefficients may change: `core/parameters.py` parses the block (row patterns, `group:`, `move:`, `bounds:`, `keep_sign:`), picks the cells of the models' coefficient tables into groups (one number each: a shift to add, or a tie to set) and writes them as `coefficients:` rows. Read it there; do not write a second parser.
`coefficients:` rows are one ordered list (`core/coefficient_rows.py`, `Rows`), root parent first and scenario last. Read a package's changed files with `ProjectDecl.changed_files`, never `coefficient_rows.apply` on the package itself, which misses models that are not listed.
`c.x` is rewritten to a parameter leaf `p.c.x` so constants ride the parameter-slot path (changing one never recompiles a kernel); they are not coefficients (`CompiledModel.constants`, never calibrated). Call `with_constants`, not `with_coefficients`.

## Locked rules

These were decided by the project owner. Don't change them without being asked.

- **A run is one year.** One state of every table: no history, no validity years, and no
  year anywhere (not as an argument, not in `project.yaml`, not in formulas, not in the
  log's folders). A record that needs an age carries it. `run:` arranges the
  packages' stages and loops. Never add a year back; if many years are ever needed, each year will be a new
  run started from the saved run before it. See `docs/concepts/entities.md#one-state`.
- **One PR per model or feature.** It may include the small core change that feature
  needs. Core changes that alter shared design or other projects (like link naming)
  get their own PR first.
- **Tests stay quick.** Tiny fixtures by default; anything over about a second gets
  `@pytest.mark.slow` (or `benchmark` if it needs outside data). The test run fails
  any unmarked test that uses over 3 s of CPU time (`QUICK_LIMIT` in `tests/conftest.py`), not counting
  Python's full garbage collections, whose cost is the worker's heap and not the test's.
- **Parity is risk based.** While porting a model, check it with tiny tests and a quick
  run on 1 or 2 seeds. The full 10-seed comparison with ActivitySim runs once, across
  all ported models together, before the coverage table.
- **Alpha:** no backward compatibility, no aliases, no shims. Rename and delete freely.
- **Specs are YAML only; coefficients are CSV.** The Python spec builder is retired.
- **Python only in four places a YAML file names:** steps with `reads`/`writes`,
  `prepare` functions, input adapters, summary functions.
- **Inputs are named in YAML.** `inputs:` in project.yaml says which file fills which table
  (`core/inputs.py`: file, rename, links, draw, sample); Python is one `python:` adapter per table. A new
  starter or example has no inputs.py; `data:` stays for data that no file holds (the tests' synthetic city).
- **No skim names in Python code.** Skims are named in YAML. Use `od.X` for the
  outbound leg and `do.X` for the return leg.
- **Skims:** the memory-mapped skim store is the only run-time format; OMX is for
  exchange only. A matrix is float32 or exact integer codes plus a table of its float32
  values (`convert_omx` codes="exact" by default), never lossy, and every period of a
  skim has one code width. A store is one `skims.bin` plus a manifest (no format version while choicegraph is alpha):
  keep the open-file count independent of the number of matrices. See `docs/skims.md`.
- **Polars** for bigger data steps; no SQL.
- **Store narrow, compute wide.** The world stores an integer column in the smallest of
  Int8/16/32/64 that holds its values, a text column with few labels as a Polars `Enum`, and
  no weight column while every weight is 1.0 (`choicegraph/narrow.py`). Polars and NumPy wrap
  around silently (an Int8 `100 * 2` is -56) and an Enum joins to nothing but the same Enum,
  so code that does arithmetic or joins gets columns through `Project.view`/`StepContext.table`
  (Int64, String, weight made) or casts with `widen`/`wide_numpy`/`to_polars(..., schema)`; it never reads
  `World._rows` or `Snapshot.table` into arithmetic. A model step is given only the columns
  describe lists for it, so a kind that reads a column by name declares it in its `reads`.
- **Link names are nouns named after the target:** `person`, `household`,
  `home_zone_id`, `workplace_zone_id` (the activitysim extension names a link as ActivitySim names the column, `_id` and all); plurals for many (`participants`).
- **Extensions define their models; projects own specs, coefficients, preprocessors
  and the step list.** An extension's `models.yaml` says who chooses, where the
  choice goes and which kind runs it; a project's step `use:`s a model and gives
  its spec. The activitysim extension covers every ActivitySim 1.6.0 model; its MTC
  starter project is a demo and parity check.
- **Extensions use deep modules and shared APIs**, so there is less code to review.

## Blocks

`choicegraph run --workers N` / `--blocks B` (N blocks at once; `core/blocks.py`, `core/combine.py`, `core/share.py`, `core/merge.py`) is a run in
three phases: **shared**, **blocks** and **combine** (a household goes to a block by a keyed draw, `World.in_slice`: the households `inputs:` fills take their share in `load_inputs`, an adapter by
calling `world.sample("households", ...)`; a household and everything linked to it, `partitioned_entities`, is in one block and other tables are whole in every block): the shared phase runs every household together up to the last step where households meet inside the step
(`Kind.meets`, or `shadow_pricing:` on a choice among entities) and the steps at the start that touch no household table, in a child process (with `--workers N`, on N processes, and each pass's shared phase of a loop (`core/passes.py`) the same way,
`core/team.py` `run_team`: each holds a keyed share of the households and the hub adds up `team.sum`/`gather`/`once`, the shadow price rounds'
zone counts; each saves to `shared/<rank>/` and a block loads the one that holds its households, so N divides the blocks:
`Plan.shared_processes`, `Plan.shared_alone` says when the shared phase stays one process),
and saves a checkpoint; the blocks phase starts B blocks, K at a time, each `Project.resume(shared, team=BlockTeam)`: it loads only its
share of the save (`World.load(slice=)`, `core/share.py`), runs the rest, streams its log, saves its own files and exits (every process adds its steps to `run.log`, `core/runlog.py`, and sends the hub its error marked with the step and the line, `core/failure.py`; Ctrl-C is kept by `core/interrupt.py`, as Polars can lose it; `core/board.py` knows how far the run is, and says it in lines or, on a terminal, as the screen of `core/screen.py`, the only module that imports Rich);
the combine phase stacks the blocks' saves file by file (`merge.stack_files`), adds up what blocks left for the whole (`od_matrices` sums,
`BlockTeam.sum` writes each block's share to `<save>/sums/`), runs the python steps put off (`team.once` does nothing in a
block) and works out summaries from only the tables and columns they read (`combine.needed`). `blocks.make_plan` decides the phase of every
step from the declarations and refuses, before anything runs, what a block cannot do (a step that reads what the combine phase
adds up or what the shared phase chose, a step that writes skims, a block step after a once-a-pass step in a loop, two loops after the shared phase). Every kind says whether
households meet in it (`Kind.meets`, `never` when they do not; leaving it out is an error).

A loop that reaches past the shared phase runs in passes (`core/passes.py`, the hub: `run_passes`): steps before the loop in one child
(`_shared` with `loop_first`); each pass is the shared phase in a child (`passes._shared_pass`, loop steps up to the last meeting step, saved to
`passes/k/shared`), the blocks (`blocks._block` with `job.extra["block"]`, `Project.run_range`) to the first once-step, and a
child for the once-steps (`passes._once`: adds the blocks' `sums/` shares, Msa average, `supply.assign`, returns the skim
version records); the hub decides `done`. Carried between passes: skim versions (`SkimCatalog.set_versions`, children never
delete them), averaged matrices, the shared phase's shadow prices (`iteration_before` raises in a block), skipped households. After the
last pass the steps after the loop run in blocks again (`tail`) and `combine.finish(looped=)` writes `log.loops`, demand, the
merged `steps.csv` and the skim versions. Tests: `tests/test_blocks.py` (the run in blocks equals the run of one
process, and the refusals); `benchmarks/memory/blocks.py` measures memory over all live processes and the DIGEST.

The user does not choose B and K: `memory: 16` in local.yaml or `--memory 16` (GB of own memory, skims not counted; default
the memory available at start less 10% of the machine's) is the budget, and `core/budget.py` picks (`core/launch.py` `_split`): one piece when its estimate fits, else the
fewest blocks that fit, then K up while K blocks fit, counting the shared phase and the combine phase too. Its estimates are the numbers in
`budget.FIGURES`, the only place they live: re-fit them from `benchmarks/memory/blocks.py` runs when steps change; `run`
prints each phase's real peak beside its estimate to show when they have drifted. `--workers N` runs N blocks at once, in blocks even when one piece fits (`budget.for_workers`: the fewest blocks, at least N, that fit; `--workers auto` is what `budget.pick` gives), and `--blocks` overrides the count. In
everything a user reads, the three phases of a run in blocks are "shared", "blocks" and "combine" (`stage` is the name of a group of steps in
project.yaml; never call a phase a stage or a part).

## Expressions

Every function and operator a spec, an entity expression or a compiled kernel reads is one
entry in `choicegraph/expressions.py`, with a NumPy, a Polars and a scalar (Numba) form.
A new function adds all three and a case in `tests/test_expressions.py`, which runs it
through every evaluator; do not keep a function table anywhere else.

## Where to read more

`docs/models/` (spec, prepare, steps, summaries, coefficients), `docs/concepts/`
(entities, choice log, micro vs fractional), `docs/extensions/activitysim/`.
Point to these rather than copying them here.

Before judging a shadow pricing result, read "Reading a simulation result" in
`docs/extensions/activitysim/kinds.md`: `converged: false`, −999 everywhere and targets that
don't add up to the choosers are all expected of the simulation method.
