# AGENTS.md

Notes for coding agents working on choicegraph. Keep this file short. When you change
a rule, a command or the layout, update this file in the same PR: run
`python scripts/update_agents_md.py` for the generated blocks (a test fails while they
are stale) and edit the rest by hand.

## Commands

<!-- BEGIN GENERATED: commands -->
```
uv sync                                                            # setup: environment from uv.lock, Python >=3.11; add --extra (aequilibrae, mcp) or --group (tab, browser, docs)
uv run pytest                                                      # quick suite on every core; run this while developing (tiers in tests/conftest.py)
uv run pytest -n 0                                                 # the same in one process, for pdb or a single test
uv run pytest --runslow                                            # also run tests marked slow (Numba compilation, large examples)
uv run pytest --runbenchmark                                       # also run tests marked benchmark (need external data)
uv run pytest --part I/N                                           # run part I of N of the tests, such as 2/3, as CI does on several machines at once
uv run pytest --browser NAME                                       # also run tests marked browser, in chromium, firefox, webkit, chrome or msedge (needs uv sync --group browser)
uv run pytest -q --runslow                                         # every test, as CI runs them (Python versions below)
uv run ruff check .                                                # lint (bug rules, unused noqa comments, import order); CI fails on any finding
uv run ruff format --check .                                       # formatting; run `uv run ruff format .` to fix
uv run mypy                                                        # mypy on choicegraph/, untyped functions included; CI fails on any error
uv run pytest -q --runslow --cov                                   # tests with coverage; a manual CI job fails below the floor in pyproject.toml
uv run choicegraph graph PROJECT                                   # draw the model system: entities, links, models, inputs and run order
uv run choicegraph ui PROJECT                                      # open the project in the app, in your browser: the run order, each model's utilities and coefficients
uv run choicegraph mcp PROJECT                                     # let an AI program on this computer, such as the Claude desktop app, read a project's totals, write scenarios and run them (Model Context Protocol; needs choicegraph[mcp])
uv run choicegraph lint PROJECT                                    # check declarations, models, links and measures without loading data
uv run choicegraph estimate NAME PROJECT                           # experimental: fit a model's coefficients to what a survey's people chose
uv run choicegraph config PROJECT                                  # print what project.yaml resolves to, each value with the file it came from (no run)
uv run choicegraph list PROJECT                                    # list the project's saved runs: name, status, time, memory, households, disk
uv run choicegraph compare RUN PROJECT                             # scenarios' runs beside their base run: summaries, trips, roads, time and memory
uv run choicegraph compare activitysim OUTPUT PROJECT              # whether each model of a project chooses what ActivitySim chose, from its output folder
uv run choicegraph calibrate CALIBRATION PROJECT                   # move coefficients until summaries meet their targets: calibrate NAME reads calibrations/NAME/calibration.yaml
uv run choicegraph new NAME                                        # make a project folder with every file of a starter, yours to edit (--extends: only your changes)
uv run choicegraph copy STEPS                                      # copy one step's files (its spec, coefficients) from the project's parent into it, to edit them
uv run choicegraph promote SCENARIO                                # make a scenario the project, and keep what the project is now as a scenario: every one keeps its numbers
uv run choicegraph import TOOL                                     # turn another tool's configs into a project: import activitysim CONFIGS OUT
uv run choicegraph trace COLUMN PROJECT                            # where a column comes from and which steps use it: trace tours.cars
uv run choicegraph fetch PROJECT                                   # download the data files that the project lacks, from the addresses in its project.yaml
uv run choicegraph status RUN PROJECT                              # which steps of a saved run an edit made stale; no data is loaded
uv run choicegraph compile PROJECT                                 # build the kernels the project's models need, so that runs start warm; no data is loaded
uv run choicegraph run PROJECT                                     # run the project in its run order
uv run choicegraph tune PROJECT                                    # find how many blocks of households are best run at once on this machine, and save it as max_workers: in local.yaml
uv run choicegraph study STUDY PROJECT                             # run the project many times with uncertain numbers drawn, and say how far its results can move and why
uv run choicegraph find WHAT PROJECT                               # find the value of one number at which a result is what you want, by running the model
uv run choicegraph explain RUN MODEL                               # why choosers chose what they chose, from a saved run
uv run choicegraph coefficients SPEC NAMES                         # print a spec's coefficients: by key and alternative for p.name[..., alt]
uv run choicegraph spec WHAT                                       # show how a model spec reads: spec show SPEC prints its terms and attributes
uv run choicegraph tables PROJECT                                  # describe every table, as a page or as Markdown: its columns, units, ranges, codes and links
uv run choicegraph schema PROJECT                                  # write JSON Schemas so editors check and complete the project's YAML
uv run choicegraph skills ACTION                                   # install or list the agent skills this version ships, for the agents that write specs and projects
uv run sphinx-build -W --keep-going -b html docs docs/_build/html  # docs build; also run by the docs workflow
```
<!-- END GENERATED: commands -->

`scripts/container_checks.sh` runs CI's lint and test jobs (lint and tests on Python 3.11 by default; name 3.12, 3.13 or 3.14 to test those), in
Linux Docker containers or, without Docker, directly on the machine; when GitHub Actions can't run, run it once the PR is ready to
merge and record the results in the PR.

`.github/workflows/tests.yml` and `docs-check.yml` run on GitHub's own runners (`ubuntu-latest`, and `windows-latest` and `macos-latest` for the tests), never on a
self-hosted one, because a PR from a fork runs them. The kernel cache comes from `actions/cache`.
`main` can require three checks, which every pull request has: `tests passed` and `browser passed` (the last job of each workflow, green too when only documentation changed) and `sphinx build`. `rerun.yml` asks again for a Mac that GitHub did not give; it never runs a failed test again.
`pr-text.yml` fails a pull request whose title, description or commit messages hold a private link or path (`scripts/check_pr_text.py` has the list), and runs again when the description is edited.
`browser.yml` clicks through `choicegraph ui` in real browsers (`tests/test_browser.py`, marker `browser`): change a label or a screen of the app and run it with `--browser chrome`.
`scripts/ui_tab/` runs the app inside a browser tab with no server, on Pyodide: `tab.py` has the app and a run in a worker each (on a phone one worker does both, for its memory), `lacks.py` what stands in for what
Python lacks there (threads, Parquet), `page.js` and `worker.js` join them, and `build.py` makes the page of the docs, with `agencies.py` for ActivitySim's examples in it and `roads.py` for the one with road traffic, whose AequilibraE `aequilibrae_wasm/compile.py` compiles (Linux only; a new version of Pyodide or AequilibraE needs new addresses there). `packed.py` holds the travel times of Brisbane with all its zones in a tenth of the room. `tests/test_ui_tab.py` tests it without a browser and
`tests/test_browser_tab.py` in one (it downloads Python, or takes it from the folder in `PYODIDE`, and keeps the compiled AequilibraE in the one in `CHOICEGRAPH_TAB_CACHE`). A new option of `write_parquet` or `read_parquet` in the core goes in `lacks.py` too. Pyodide has an older Polars (1.33.1) than `pyproject.toml` asks for: code that the tab runs uses nothing that is new in 2.x. Python is 32-bit in a tab, so a whole-number NumPy array that meets an Int64 column needs `dtype=np.int64`.
`nightly.yml` fits the 24 models of `examples/mtc/estimate` at night when code changed: `tests/test_example_mtc_estimation.py` has the log-likelihoods it expects and the command.
Every run, PR or main, runs every test (`pytest -q --runslow`): a PR on Python 3.11, split over several machines (`--part`), main and a run started by hand on 3.11 to 3.14 (Windows: 3.11 and 3.14). macOS has one job, on 3.14, on main and in a run started by hand but not on a PR, as GitHub is short of Macs: start one by hand on the branch of a change that is about macOS, and look at main's run after a merge. On a PR the first job that fails cancels the others of its workflow: a cancelled check is not green. Locally, run only the quick relevant tests.

uv manages the environment: change dependencies with `uv add`/`uv remove` (or edit
`pyproject.toml` and run `uv lock`) and commit `uv.lock`. Run lint, the format check and mypy
before pushing; CI runs the same commands. Ruff checks for bugs, unused `noqa` comments and the order of
imports, and `uv run ruff format .` sets the style (config in `pyproject.toml`). Fix a finding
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

A new feature goes in `CHANGELOG.md` and in its guide, and a main one also gets a section in `docs/whats-new/<release>.md`: what it lets a user do, its video (`{clips} NAME`, from `docs/_videos.py`)
and how to try it. The docs build stops when a video of that table is on none of these pages.
What the Help panel of the app says is in `docs/_help.yaml`: a new screen gets its topics there, and so does a new thing to do: a test asks for a topic for each video about the app. `python scripts/update_help.py` writes them for the app, also after a change of `docs/_videos.py` (`tests/test_help.py`).
`docs/features.md` says what Python, the command line, the app and the AI chat can each do: something new that a user can do gets a row there, or a mark in one.
A test fails for a command, a chat tool, a public Python name or a screen of the app that it lacks (`tests/test_features.py`).
A docs page shows at most 2,500 words outside code and folds (`tests/test_docs_length.py`): split it, and leave `(old-heading)=` where a section was, so that links to it still work.

A time or amount of memory on the README or a main page goes in `docs/_figures.yaml` too, with what it was measured on (`tests/test_figures.py`).
A release's description is `.github/release-notes/X.Y.Z.md`, in the layout of `TEMPLATE.md` there (`scripts/release_notes.py check`, held by `tests/test_release_notes.py`). `release-draft.yml` makes
the draft release by itself once the tests and the browser tests of `main` pass; the maintainer presses Publish. Never publish a release for them ([steps](docs/develop/workflow.md#making-a-release)).

Agent skills (`choicegraph/skills/<name>/SKILL.md`, in the wheel) are for the agents of people who use choicegraph, not for working on this repo. A change to what a user types
or reads updates the SKILL.md that speaks of it, in the same PR; a test fails for a command that no SKILL.md names. `reference/` holds
the docs pages they read, copied as plain Markdown, and the help of every command: never edit it, change `docs/` or the parser and run `python scripts/update_skills.py`
(`tests/test_skills.py` fails while it is stale and checks that each spec example lints and each `choicegraph ...` a skill names exists). `.claude/skills/<name>` links to the
package copy, so this repo's agents use the same skills.
Importing ActivitySim configs: `choicegraph import activitysim CONFIGS_DIR OUT_DIR` (`extensions/activitysim/importer/`: `spec.py` converts one spec, `model.py` one model, `project.py` a whole folder, `annotate.py` annotate and preprocessor CSVs,
`tables.py` knows which columns each table has, `folder.py` holds the models' files until all are known and writes them once, `ties.py` says which cells are one ActivitySim coefficient and which it holds fixed (`<model>.parameters.yaml`),
`wiring.yaml` holds what ActivitySim's names and configs don't say). Porting one ActivitySim model: `benchmarks/activitysim/scripts/asim_spec.py` turns a spec
CSV and its coefficients into a choicegraph spec and CSV (one term per row, one CSV
column per alternative), and
`benchmarks/activitysim/scripts/asim_reference.py` makes ActivitySim reference runs up
to a given model (kept, so each seed runs once).
To compare two refs on speed and memory, run `benchmarks/run_region.sh --old origin/main --new HEAD --households 5k` (5k, 50k or full; README: `benchmarks/README.md`) on a quiet machine,
rather than writing a harness; it makes the worktrees, runs cold and interleaved warm runs on the data pack and writes the tables and charts.
A change that stores, copies or keeps data runs `benchmarks/memory/` (README: what holds a run's memory) and
`uv run pytest --runbenchmark tests/test_memory_held.py`, whose ceilings it lowers, and records the figures in its PR.
Try the CLI on `examples/mtc/loop` (`lint` and `graph` need no data; `run` needs the data its README sets up).
To get the MTC region's data (skim store, households, network, ActivitySim env lock) from a prebuilt data pack, run `CHOICEGRAPH_DATA_PACK=<pack folder> scripts/data_pack.sh use ~/data`; its header says how and how to build a pack.
What runs, and in which order, is `Project.plan` (`core/packages/runplan.py`): one flat list of steps with the loops over them, made
from `run:` (entries `package`, `package.stage`, `loop:`; a loop is declared only there, never in a package.yaml; `run:` may name several flows, and `--flow` takes one). Walk it;
never read `run:` or a package's loops directly, and never name a saved step by its index (`package.label`).
A package.yaml holds the run order alone: step names under stages (`steps: {tours: [make_tours, tour_mode]}`). A step's settings are top-level keys
of `models/<step>.yaml`, beside its spec (`_yaml.STEP_KEYS`, `_named_step` in `core/steps/package_files.py`), and its file names start from that file: read them with `StepContext.file`.
Read a spec with `_yaml.read_spec_yaml`, which drops those keys. How shadow prices are found (`method:` ...) is in the spec's `shadow_pricing:` block and reaches the
step as `options["shadow_pricing"]`. A step written out in package.yaml still loads (the test city uses it), but starters, examples and docs use names.
An extension ships whole steps that need no spec in `STEPS` (`ExtensionStep`, `core/packages/extensions.py`); a package named after the extension lists one by
name, another says `use: <extension>.<step>` in its file, with settings under `with:`. Its reads, writes and skims come from its settings, which lint checks.
ActivitySim's code between its models (vehicles, school escorting, trip retries, trip matrices, ...) is such steps (`extensions/activitysim/steps.py`):
a starter lists the step's name, never `python:` with hand-written reads:/writes: for the extension's own code.
Tables a run writes for other tools are one such step, `write_tables` (`core/steps/outputs.py`; `core/settings/save.py` reads `save:`, what a run keeps: reasons, checkpoints, state); what a package writes for people goes flat in `runs/NAME/outputs/<package>/` (`Layout.of_package`, `core/world/layout.py`; summaries in its `summaries/`), core's own files (`loop.parquet`, `skipped_households.parquet`) at `outputs/`, everything else in `state/`; a run writes them only when its `run:` has the step. A step that gives `ExtensionStep.join` runs in every block and the combine phase joins its files.
A model kind binds models only through `step.chunks`/`step.row_chunks`, or `step.all_at_once(reason)`; a bind
outside core's chunker inside a model step stops the run (`engine.BIND_GATE`, `tests/test_core_bind_gate.py`).
Tests read the small test city in `tests/data/city` (`copy_city`, and `copy_loop` for a demand and supply loop, in
`tests/citydata.py`), never `examples/` and never a download. The MTC starter and `examples/mtc/loop`'s loop are run whole on a checked-in slice
of prototype_mtc (`tests/data/mtc`, helpers in `tests/mtcdata.py`, `tests/test_mtc_slice.py`), and the importer tests read ActivitySim's configs in
`tests/data/asim_configs`. `tests/data/asim_estimation` is the survey, cut small, on which two models are fitted beside ActivitySim's published estimates. The benchmark tier reads `CHOICEGRAPH_BENCH_DATA`.
A test that needs a tiny project of its own writes it with `write_project` (`tests/projects.py`); one that several test files run is a module
`tests/<name>_project.py`, and `citydata.add_step` puts one more step in a copy of the city. No test module imports another
(`tests/test_layout.py`): what two of them share is in a helper module (`citydata.py`, `blockdata.py`, `toy_models.py`, `kerneldata.py` for the
compiled kernels) or a fixture of `tests/conftest.py`.
What takes long to make and many tests only read is made once for all of them: `starter_run` (the MTC starter run on the slice),
`imported_example` (one of ActivitySim's configs, imported), or `once(name, make)` for another. Copy it to change it. On Linux the processes of a run in blocks
are forked in the tests, from one that has imported choicegraph (`tests/forked.py`), and a user's are spawned: a test that is about how they start takes the
fixture `spawned`.
Slow tests of one file that share a module fixture which runs a whole model are marked `xdist_group` with one name: one core runs them all, and makes it once.

## Map

<!-- BEGIN GENERATED: map -->
```
benchmarks/                                          # activitysim and aequilibrae comparisons, and kernels (step timing, parity), with results
choicegraph/                                         # package root: spec compiler, engines (NumPy reference, generated Numba logsum kernels), skim store, CLI
choicegraph/chat/                                    # `choicegraph mcp`: a project for an AI chat over the Model Context Protocol. server.py has the tools and is the only file that imports the SDK (an extra); chart.html and map.html are what a chat app shows, and page.py puts the parts of the app that draw a map into the second
choicegraph/core/                                    # A project and its run: what its files declare, the tables, the steps, and what a run leaves.
choicegraph/core/calibration/                        # A calibration: passes of a run from a checkpoint, the solve that moves the shifts, and its report.
choicegraph/core/choices/                            # Running a choice model on rows of choosers: in chunks, in rounds, among entities, with shadow prices.
choicegraph/core/dashboard/                          # The scenario dashboard: many saved runs beside a base, for everyone or for one part of the population.
choicegraph/core/diary/                              # One household of a saved run: its people, their day, and every choice behind it.
choicegraph/core/estimation/                         # Fitting the coefficients of a project's models to what the people of a survey chose.
choicegraph/core/lint/                               # The model system as a graph, without its data: its problems (`choicegraph lint`), its drawings and its traces.
choicegraph/core/lint/graph_page/                    # the drawing of the model system: the page of `choicegraph graph -o page.html` and the Run screen of `choicegraph ui`
choicegraph/core/packages/                           # What a package of a project declares, and the checks of it: tables, links, steps, extensions and the run order.
choicegraph/core/panels/                             # What each model and each summary of a run shows as a table, for everyone or under any filter.
choicegraph/core/parallel/                           # One run in blocks of households, on several processes: the plan, the phases, the processes and the memory budget.
choicegraph/core/reporting/                          # What a run says while it goes: the lines and the screen, run.log, the time and memory of each step, and its
choicegraph/core/saved/                              # Runs on disk: run.json, seeds, studies, the saved state and checkpoints, and carrying on from them.
choicegraph/core/settings/                           # What a project's own files set: project.yaml along `extends:`, local.yaml, scenarios, studies, calibrations and the
choicegraph/core/steps/                              # The types of step, a package's files read into them, what a step sees (`StepContext`), and a model called alone.
choicegraph/core/tables/                             # What is worked out from tables alone, with no knowledge of a project: formulas, named numbers, summaries and
choicegraph/core/world/                              # What a run holds: its tables, its skims and its choice log, how the inputs fill them, and where each lies on disk.
choicegraph/extensions/                              # extensions that ship with choicegraph, one folder each
choicegraph/extensions/activitysim/                  # the activitysim extension: models.yaml (every ActivitySim model) and its kinds
choicegraph/extensions/activitysim/compare/          # `choicegraph compare activitysim`: a project's steps held against an ActivitySim run; check.py is what is special about each step, known.py ActivitySim's own faults
choicegraph/extensions/activitysim/importer/         # `choicegraph import activitysim`: spec.py converts one spec, model.py one model, project.py a whole configs folder, wiring.yaml
choicegraph/extensions/activitysim/projects/mtc/     # starter project on prototype_mtc data: a demo and parity check
choicegraph/extensions/activitysim/projects/sandag/  # SANDAG ABM3 on its small sample: two zone systems, external travel
choicegraph/extensions/aequilibrae/                  # road assignment with AequilibraE, inside a demand and supply loop
choicegraph/kernels/                                 # Compiled kernels: the plan of a spec, the Numba source written from it, and the cache folder of what was compiled.
choicegraph/machine/                                 # The machine a run is on: its cores, memory and open files, new processes, locks on files and Ctrl-C.
choicegraph/skills/                                  # agent skills that ship in the package (SKILL.md by hand, reference/ by scripts/update_skills.py)
choicegraph/ui/                                      # `choicegraph ui`: the app, a local server and its page over a project's files (stdlib server, workspace, each model as one table with plain names, line edits, the list of changes with undo and revert, step settings and moves, a loop's limits, every scenario side by side in one sheet with the studies as columns of ranges, a study run and followed, setting a calibration or an estimation up and accepting it, making a summary, run start/watch/stop, results and compare, static/ page with vendored Preact + htm)
docs/                                                # Sphinx site: index (run picture), status.md, concepts/, models/, develop/ (developer guide), api/, extensions/; capture_app.py takes every picture of the app again ([how](docs/develop/workflow.md#figures))
examples/                                            # the example projects: mtc/loop-region (the whole Bay Area, 50,000 households) is the one the docs' loop walkthrough runs; mtc/loop is its 25-zone base, which it extends; README.md says which to open
examples/activitysim/                                # ActivitySim's models of six regions: build.py NAME WORK downloads one with its data, imports it (sandag: copies the starter) and lays NAME/ over it; NAME/model/ is that project without its data, to read, written by model_files.py (run it after an importer change: a test fails while they differ, never edit them); docs/activitysim-models.md shows them, from what docs/capture_activitysim_model.py keeps
examples/brisbane/                                   # a new city from open data (South East Queensland), explained in docs/brisbane*.md: build.py downloads the files of sources.csv (and warns when one is newer than its checksum), makes zones, network, skims, synthetic people, jobs, the roads that a run loads (loads.py), other traffic (traffic.py) and survey tables, with --estimate fits every model again and with --calibrate moves the constants again; check.py compares a run with the survey households, tickets and census that nothing was calibrated to; docs/capture_brisbane.py draws its charts
examples/brisbane/calibrated/                        # the same models with constants moved to the survey of 2025-26: five calibrations whose targets targets.py counts, in the order of build.py's STAGES. Its run is a loop with the roads; the calibrations take the flow `models`, without it
examples/brisbane/project/                           # the city's models, its eight estimations and the fitted coefficients (build.py makes inputs/; its people are synthetic)
examples/brisbane/survey/                            # the travel survey as a project, which the estimations read
examples/brisbane/tasha/                             # the same people the way TASHA models them (docs/brisbane-tasha.md): activities put into a day (day.py), the home's cars shared by the extension's cars.py, lifts by a driver of the home (household.py), four models of its own; days.py makes what it draws from, compare.py sets it beside the survey and calibrated/
examples/brisbane/tasha/survey/                      # the survey's days as activities, which its estimations read
examples/mtc/estimate/                               # `choicegraph estimate` on the survey of ActivitySim's estimation example: build.py downloads it, imports the configs and makes project/ and survey/ (docs/capture_estimation_example.py draws the docs' chart)
examples/mtc/estimate/survey/                        # the survey's settings, and the adapters that make ActivitySim's survey files what the models read; build.py copies them beside project/
examples/mtc/loop-region/                            # mtc/loop for all 1,454 zones, the docs' MTC loop example: build.py downloads the data and makes the project, with a household count and a loop pass limit (docs/mtc-loop.md)
examples/mtc/loop/                                   # prototype_mtc's 5,000 households with an AequilibraE road assignment loop: the small version, and the project mtc/loop-region extends (needs data and a download)
examples/mtc/shares/                                 # a fractional run: prototype_mtc's households as weighted segments, the MTC car ownership and the expected households by zone; the example of docs/concepts/micro-fractional.md (needs data)
examples/own_code/                                   # the MTC starter with a project Python step (cars_per_worker), summaries and the pip extension cg_av (kind av.target_share, AV ownership); its README has the commands (needs data)
scripts/                                             # repository tooling, such as update_agents_md.py
scripts/ui_tab/brisbane/                             # the second project of that page: a small Brisbane, 327 suburbs and 5,000 homes; build.py adds its data (fetched, not in the repo) and the models of examples/brisbane/calibrated
scripts/ui_tab/brisbane/survey/                      # the small Brisbane fitted to its travel survey: the project that Estimate uses there
scripts/ui_tab/project/                              # the project of the docs' page that runs `choicegraph ui` in a browser tab: the MTC starter with two scenarios, three segments and the shapes of the zones
tests/                                               # pytest suite; tiers and markers in tests/conftest.py; data/ and toy_data.py hold what tests read
tests/data/asim_configs/                             # ActivitySim 1.6.0's example configs (prototype_mtc, _extended, _arc, _mwcog, production_semcog), for the importer's tests
tests/data/city/                                     # the one-year test city: travel, land use and housing on synthetic data; tests copy it
tests/data/mtc/                                      # a slice of prototype_mtc (25 zones, 200 households, skims) for whole runs of the MTC starter; README.md says where it comes from
```
<!-- END GENERATED: map -->

A project is a folder with `project.yaml`; read `docs/concepts/packages.md` and `docs/concepts/changing-a-project.md` before
changing how packages, extensions or kinds are found.
A package's files are found first match wins, except `entities.yaml`: every folder's file is used, nearest first, and each adds to the
ones below (`core/packages/entity_files.py`: keys agree, columns, derived columns, links and checks are united), so a project adds its region's columns in
`packages/activitysim/entities.yaml` (the starters do) or a road network's in `packages/aequilibrae/entities.yaml` without copying the extension's file. Never make a
package only to carry columns. A project that extends another changes one step's settings with `steps: {<package>.<label>: {...}}` in project.yaml
(`core/packages/step_changes.py`, merged into the step as JSON merge patch, null deletes), never by copying a `package.yaml`.
`choicegraph new` (`core/new.py`) copies every file of a starter, and of a project that extends another makes one project with the files of both;
with `--extends` the project.yaml holds only `extends:`. At its end either lists the settings that people change most, as comments: a few that any
project may have, and those of the starter's `new.yaml`, which is YAML as a project that extends the starter would write it. `tests/test_new.py`
lints every starter with the comments taken off, so what they show must work as it stands.
A calibration is `calibrations/<name>/calibration.yaml` with its target CSVs beside it (`core/settings/calibration.py` reads it, `core/calibration/calibrate.py` runs it, `docs/calibration.md` is the guide, `docs/calibration-file.md` has the keys).
An estimation (`estimations/NAME/estimation.yaml`, `core/estimation/estimation.py`) calls each listed model on a survey project's tables with `project.model`: nothing is drawn, and
the models need not be in the survey's package.yaml (`ProjectDecl.estimated`), and only packages whose package.yaml is the survey's own run steps. A bundle (`core/estimation/bundle.py`) must give the engine's utilities from its files alone (`tests/test_estimation.py`).
`core/estimation/fit.py` fits bundles (likelihood, derivatives, limits, errors; knows no project), and `core/estimation/estimate.py` is all around it: which cells are one number, what is held and why, the report,
the scenario `<name>_estimated` and `--accept`. A coefficients file has one set of cells, so models that read one file are fitted together. Models are fitted in the order of `models:` (`estimation.run`): a bundle is written after the
fits whose values its logsums read (`Plan.needs`, `Project._change_coefficients`), and a wrong order is refused (`Plan.wrong`). Destinations go through `core/estimation/fit_zones.py`, which reads the
bundle's files at each step and must give `fit.Data`'s numbers (`tests/test_estimate_destination.py`): never hold every zone's rows. `sample: N` under a model writes a sample of zones instead: `zonesample._with_observed` puts the
observed zone in once more than it was drawn, always, which is what `sample_correction` needs for draws with replacement (a fit draws no other way); its draws are not the run's (`ModelCall.design`). A nest's scale is a limit to those inside it (`fit._step`); a size term's weights are fitted by their logs, one held as the unit (`estimate._units`), from tables the bundle has beside its rows (`bundle.size_terms`). A step takes a cost and its product with a value of time (`fit._products`), so `evaluate(..., straight=)` leaves the bend of those products out, but at the end. Derivatives are analytic: check a change against differences (`tests/test_fit.py`).
Named numbers are `constants.yaml` at a project's root (`core/tables/constants.py`), merged along `extends:` (nearest wins per name, and per key of a table), read as `c.name` / `c.name[code or alt]` in specs and entity expressions.
`parameters:` in a settings file (calibration, estimation) says which coefficients may change: `core/settings/parameters.py` parses the block (row patterns, `group:`, `move:`, `bounds:`, `keep_sign:`), picks the cells of the models' coefficient tables into groups (one number each: a shift to add, or a tie to set) and writes them as `coefficients:` rows. Read it there; do not write a second parser.
What a calibration or an estimation found is held in a scenario and accepted by one piece of code, `core/settings/fitted.py` (`Held`, `check`, `Edits`): `--accept` of both commands is that.
What `coefficients:` of a project or a scenario changes, the rows of a CSV or a value written there, is one ordered list (`core/settings/coefficient_rows.py`, `Rows`), root parent first and scenario last; `name[key/alternative]` stands for the same numbers there and in a study (`fitting`). Read a package's changed files with `ProjectDecl.changed_files`, never `coefficient_rows.apply` on the package itself, which misses models that are not listed.
What a scenario changes for a group of people alone (`groups:`, `core/settings/groups.py`) is a derived column of persons with each one's number, handed on to tours and trips, and the specs and formulas are changed as they are parsed to read it (`own_numbers.py`: `od.X` becomes `od.X * chooser.own_X`). A spec that is loaded for a step goes through `StepDecl.own`; a new place that parses expressions of a project passes them through `OwnNumbers.of(table).formula`, or reads everybody's number.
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
- **One shape for PR descriptions.** `.github/pull_request_template.md`: video cover, 1 to 3 sentences,
  `## What changes`, `## Checked`, with empty parts left out. `gh api` and `--body` do not fill the
  template in, so write the body in this order yourself.
- **Show what changes.** A new feature has a short video, its cover at the very top of the description. A small repair that users
  can see has before and after pictures. A change inside the code or to tests needs only a short text. Elsewhere, add a picture
  or a graph where it helps. Video files never go into `main`.
- **Tests stay quick.** Tiny fixtures by default; anything over about a second gets
  `@pytest.mark.slow` (or `benchmark` if it needs outside data). The test run fails
  any unmarked test that uses over 3 s of CPU time (`QUICK_LIMIT` in `tests/conftest.py`), not counting
  Python's full garbage collections, whose cost is the worker's heap and not the test's.
- **One check, one test.** Before you write a test, look for one that sets up the same thing, and add an assert or a row to it. A
  parametrised case is for another branch of the code, not another value on the same one; rows of a table that share a setup are a loop
  in one test, with the row in the assert's message.
- **Parity is risk based.** While porting a model, check it with tiny tests and a quick
  run on 1 or 2 seeds. The full 10-seed comparison with ActivitySim runs once, across
  all ported models together, before the coverage table.
- **Alpha:** no backward compatibility, no aliases, no shims. Rename and delete freely.
- **Specs are YAML only; coefficients are CSV.** The Python spec builder is retired. Only the few values that a project or
  a scenario changes over a model's CSV may stand in YAML (`coefficients:`), and lint says what each goes over.
- **Python only in four places a YAML file names:** steps with `reads`/`writes`,
  `prepare` functions, input adapters, summary functions.
- **Inputs are named in YAML.** `inputs:` in project.yaml says which file fills which table
  (`core/world/inputs.py`: file, rename, links, draw, sample); Python is one `python:` adapter per table. A new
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

## Where code goes

- The folders of `core/` are layers, in the order the docstring of `core/__init__.py` lists: a module imports from its own folder and the
  ones before it, and `tests/test_layout.py` checks it. A function that needs a later layer goes there, or takes what it needs as an argument;
  an import inside a function is not a way round it. A module at the package root is one a user may import; code that only choicegraph uses
  goes in `core/`, `kernels/` or `machine/`. An `__init__.py` re-exports nothing.
- A spec is read in three modules: `spec_tree.py` (expressions; its `LEGS` is the one table of skim legs), `spec.py` (the model and its blocks)
  and `spec_files.py` (finding, loading and keeping specs). `evaluator.py` gives the values of references and expressions without utilities.
  Code that takes `model:` or `coefficients:` from a file itself reads it with `_yaml.model_file` or `read_spec_yaml`, or through
  `_yaml.with_names`, which fill in the two names that a file leaves out. A starter, an example or an import leaves out what is the default:
  those two names, the one alternative of an `alternatives_from:` table, and the spec of a sample that is the model's own without its logsums.
- `kernels/plan.py` is what the plans of both kernels share and `kernels/runtime.py` compiles and runs them; a loop with `numba.prange` is made with `kernels/every_core.py`, never with `parallel=True`; `*_plan.py` and `*_numba.py` add
  only what is their own. `zonesample.draw` is the only way to draw the sample of a model with `sample:`, and
  `spec_files.load_sample_spec` the only way to get the model that draws it (`spec.own_sample` where `sample:` names no spec).
- Everything also runs without Numba, in NumPy, as it does in a browser tab. `kernels.worth.pays(n, least)` says whether a kernel computes n things:
  ask it first, and import a module that needs Numba only after it said yes (`tests/test_without_numba.py`).
- Read a YAML file with `_yaml.read_yaml(path, kind=...)` inside `yaml_lines.at_file`: it is checked against its schema there, so the reader needs no
  guards against wrong types. A new key gets its type in `schema.py`. `at_file` goes inside a cache of what is read, never around it.
- A cache with no bound over the text of a project's files is made with `spec_files.until_forgotten`, so that `spec_files.forget` empties it.
  Inside `reuse_loaded_specs()` spec and coefficients files are read once and shared: change none of what they give.
- A package's files are read in `core/steps/package_files.py` (`load_package`), beside the step classes it makes, and `entities.yaml` in
  `core/packages/entity_files.py`; `core/packages/decl.py` holds the declarations only and knows no step class.
- `core/world/store.py` is the state of a run and its writes, `core/world/snapshot.py` how a table is read: derived columns, sums over related
  rows, link paths (ask `Snapshot.path_values` for all the paths you need at once). What a derived column is worked out from is
  `depends.stored`; nothing else follows formulas for it. A `Snapshot` goes on giving the tables, links and skims it was made with: ask for a
  new one after a write, and read nothing of the world as it is now inside `snapshot.py`. The world drops its snapshot when a step starts and
  ends, so keep nothing on one that a later step needs. A handle from `step.prepare` keeps its rows and reads the skims as they are at each run.
- A file format has one owner, which also puts the files of blocks together: the choice log's is `core/world/log.py`, the state's
  `core/saved/state.py`. `core/parallel/merge.py` calls both and knows neither.
- Whatever a step leaves outside the tables goes in a checkpoint too: a resumed run ends with the files of one that never stopped
  (`tests/test_resume.py` compares every file). A checkpoint, and a part of a run in blocks, always keeps its tables and choices;
  `save: {state: ...}` is about a finished run.
- A run has its folder (`run_dir`) to itself from when it starts: `runs.prepare` (`core/saved/runs.py`) sets aside what an earlier run left
  there, and nothing else removes it. The code that writes a run only writes. `run.json` says `running` before the first file is written and
  `finished` after the last, and holds a new `key` at each start and save: what goes on using a run's files later asks `runs.claim(folder)`
  first, which raises once the key is another's. Write run.json with `runs.write` and delete a run's folder with `runs.clear`, which takes
  run.json last, so what a killed process leaves can still be replaced.
- A command is in one place in `cli.py`: `add_NAME` declares its flags right above `cmd_NAME`, which does the work and returns the exit code;
  `build_parser` only lists them, in the order of the help.
- `core/launch.py` starts one run; several at once (`--seeds`, `--scenario a,b`) are in `core/side_by_side.py`.
- A table that the Results screen, `compare --segment` or a study shows has one owner, `core/panels/`: it says what is shown and counts it,
  `core/dashboard/` puts runs beside each other, and `core/compare_many.py` and `ui/static/compare*.js` only print and draw. Its numbers must equal
  those of `core.tables.summaries`: `tests/test_dashboard_index.py` holds the plain code to check a new way of counting against.
- The lines of `lint --verbose` are worked out when first read: add them with `graph.make_details.append(...)`.
- A message never follows the order of a set, which differs from one process to the next: sort the names, or keep the file's order with
  `dict.fromkeys`.
- choicegraph runs on Windows too. Give every text file and every subprocess that you read or write `encoding="utf-8"` (a test fails on
  Linux when the package does not), and write a path in a message or a file with `yaml_lines.shown` or `.as_posix()`. Windows refuses to move
  or delete a file that is open or mapped: rename run folders and skim stores with `machine.files.insist`, and delete them with `delete`,
  which leaves what another program reads, or `discard`. Add lines to a file that several processes write with
  `machine.shared_log.open_shared`, and stop another process with `machine.interrupt.stop`, as Windows has no signals. What only one
  system has (a process's memory, a lock) is one function in `machine/`; `uv run mypy --platform win32` finds what Windows lacks.
- To find the rows of ids use `data.RowIndex` (extensions: `extend.positions`), not another argsort and searchsorted. For sparse keys in random
  order a Polars join can be faster, so measure.
- A value becomes the text it is looked up by (a coefficient's index, a segment, a period, a mode) through `data.key_text`, a column through
  `data.key_texts` or `data.factorise`, never with `str()` or a cast: a column of codes with an empty cell can be held as floats, and 1.0 is
  the code 1. `engine.index_patterns` does it for a CSV's index.
- A step that makes rows uses `world.add_rows(name, rows, links)`; filling missing columns with null by hand loses the draws of a `draw:` column.
- A step's id in the graph is made by `depends.node_id`, a saved run's by `runplan.step_id`; neither is ever taken apart.
- An extension works through `StepContext` (`step.declarations`, `step.key(table)`, `step.streams`, `step.outputs`, `step.rederive(...)`), with no
  private names of the core. A model kind checks its settings and fills in defaults in `Kind.options` only. A way of finding shadow prices takes
  its targets and saved prices from `ShadowTargets` (`core/choices/shadow_targets.py`) and saves through its `table`.

## Blocks

`choicegraph run --workers N` / `--blocks B` (N blocks at once) is a run in phases: **shared**, then **blocks** (with a step **together** between two of them where it needs everybody), and **combine**.
`core/parallel/` holds it: `block_plan.make_plan` decides the phase of every step, `blocks.run` starts the run, `Hub` (`hub.py`) runs the phases
and keeps their time, peaks and saves, `processes.py` starts the processes, and `phase_work.py` is what each of them does, called as
`work(rank, size, job, team)`. A `Job` is a frozen dataclass (the request, the plan, the phase's place); what one phase starts from is a field of its
work. What the phases already over leave to the next is `Carried` (`core/steps/team.py`). No module but `project.py` sets a private field of a `Project`.

- A household goes to a block by a keyed draw, `World._in_slice`: the households `inputs:` fills take their share in `load_inputs`, an adapter
  by calling `world.sample("households", ...)`. A household and everything linked to it (`links.partitioned_entities`) is in one block, and a
  row of such a table that belongs to no household is in the first; other tables are whole in every block.
- **shared** (`phase_work.shared`) runs every household together, up to the last step where households meet inside the step (`Kind.meets`,
  `ExtensionStep.meets`, or `shadow_pricing:` on a choice among entities) before any step adds rows of tours or trips, and the steps at the start that touch no household table. With `--workers N` it is a team of N
  processes (`processes.run_team`): each holds a keyed share, the hub adds up `team.sum`/`gather`/`once` and the zone counts of shadow prices, and
  each saves to `shared/<rank>/`. N divides the blocks (`Plan.shared_processes`), so that a block reads one of them.
  It stays one process (`Plan.shared_alone` says why) when households meet in a step that does not say `summed=True` (its `step.team` adds up
  what they meet over), or when a step in it writes skims or cannot run on a share of the households.
- After it the steps run in **parts** (`Plan.parts`, `Hub.parts`), each next to those divided alike: in the run's blocks, in the number that `blocks:` in their settings
  gives, or **together** (`TOGETHER`: households meet, or `blocks: 1`). A part starts from the saves of the one before, whatever their number
  (`share.overlap`, `World.load(saves=)`), and `ChoiceLog._read_before` lets its steps read the choices of every phase before it. When a step on the way cannot run
  in blocks, `make_plan` falls back to a shared phase up to the last step where households meet.
- **blocks** (`phase_work.Rest`, which also runs a part together) starts B blocks, K at a time. Each loads only its share of the saves (`core/world/share.py`), runs its steps,
  streams its log, saves its own files and exits. Its `BlockTeam.sum` writes its share to `<save>/sums/`, and `team.once` does nothing.
- **combine** (`combine.finish`) stacks the blocks' saves file by file (`stack.stack_files`), adds up what blocks left for the whole
  (`od_matrices` sums), runs the python steps put off, and works out summaries from only the tables and columns they read (`combine.needed`).

Every process adds its steps to `run.log` (`core/reporting/runlog.py`) and sends the hub its error marked with the step and the line
(`core/reporting/failure.py`). `Board` knows how far the run is, and says it in lines or, on a terminal, as the screen of
`core/reporting/screen.py`, the only module that draws with Rich. `machine/interrupt.py` keeps Ctrl-C, as Polars can lose it.

`make_plan` works from the declarations and refuses, before anything runs, what a block cannot do (a step that reads the matrices the combine phase
adds up, a step that writes skims, a block step after a once-a-pass step in a loop, two loops after the shared
phase, a step or `then:` hook that writes a whole table or a measure from divided tables or the choice log, a choice among divided rows). `blocks: 1` lets most of them run.
Every block holds the whole tables, so only block 0's part of what they choose or ship counts (`ChoiceLog._merge`, `MatricesStep.run`). Every kind says whether households meet in it (`Kind.meets`, `never` when they do not; leaving it out is an error). An
extension's step may say it with `meets(options)`; without it the step runs once per block, on that block's households.
A project's own Python that works out one number from all of a divided table's rows gets its block's: `core/steps/own_block.py` finds such lines in the source
(`Plan.own_numbers`, a note of `lint` and of the run). It stays silent where the code does not say, so that it is seldom wrong.

A loop that reaches past the shared phase runs in passes (`passes.run_passes`): the steps before the loop in one child (`phase_work.shared`); each
pass is a shared phase (`phase_work.SharedPass`, loop steps up to the last meeting step, saved to `passes/k/shared`), the blocks up to the first
once-step, and a child for the once-steps (`phase_work.OncePass`: adds the blocks' `sums/` shares, Msa average, `supply.assign`, returns the skim
version records). `LoopState.row` (`core/steps/loop.py`) decides whether the demand has settled. Carried between passes: skim versions
(`SkimCatalog.set_versions`, children never delete them), averaged matrices, the shared phase's shadow prices (`iteration_before` raises in a
block), what steps keep (`step.keep`: the once-a-pass steps' only), skipped households. After the last pass the steps after the loop run in blocks again and `combine.finish(looped=)` writes `log.loops`,
demand, the merged `steps.csv` and the skim versions. Tests: `tests/test_blocks.py` and `tests/test_blocks_whole_tables.py` (the run in blocks equals the run of one
process, and the refusals); `benchmarks/memory/blocks.py` measures memory over all live processes and the DIGEST.

The user does not choose B and K: `memory: 16` in local.yaml or `--memory 16` (GB of own memory, skims not counted; default
the memory available at start less 10% of the machine's) is the budget (`budget.settle`: never work it out elsewhere), and `core/parallel/budget.py` picks (`core/launch.py` `_split`), one number of blocks for the whole run: as many at once as
the cores and 85% of the budget allow, in the fewest blocks that fit, counting the shared phase and the combine phase too. A run that fits in one piece stays in one piece when blocks would
be less than `WORTH` times as fast (few households, few cores) or could change what it does (`Plan.whole_because`: a number the project's own code works out from every row, a row of two households, checkpoints). When
such rows only show once it runs, the process raises `BlocksError`, and `launch.execute` starts again in one piece if nobody asked for blocks. Its estimates are the numbers in
`budget.FIGURES`, the only place they live: re-fit them from `benchmarks/memory/blocks.py` runs when steps change; `run`
prints each phase's real peak beside its estimate to show when they have drifted. `--workers N` runs N blocks at once, in blocks even when one piece is as fast (`budget.for_workers`: the fewest blocks, at least N, that fit; `--workers auto`: as many as the cores; `--workers 1`: one at a time), and `--blocks` overrides the count. In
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
