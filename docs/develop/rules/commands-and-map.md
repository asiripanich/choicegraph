# Commands and folders

Every command and every folder, written by `python scripts/update_agents_md.py`. Read this to find a command or where code lives.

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
uv run pytest -q --runslow                                         # every test, as CI runs them (checks.md has the Python versions)
uv run ruff check .                                                # lint (bug rules, unused noqa comments, import order); CI fails on any finding
uv run ruff format --check .                                       # formatting; run `uv run ruff format .` to fix
uv run mypy                                                        # mypy on choicegraph/, untyped functions included; CI fails on any error
uv run pytest -q --runslow --cov                                   # tests with coverage; a manual CI job fails below the floor in pyproject.toml
uv run choicegraph graph PROJECT                                   # draw the model system: entities, links, models, inputs and run order
uv run choicegraph ui PROJECT                                      # open the project in the app, in your browser: the run order, each model's utilities and coefficients
uv run choicegraph mcp                                             # let an AI assistant on this computer, such as the Claude desktop app, read the totals of every project that is open in the app, write scenarios and run them (Model Context Protocol; needs choicegraph[mcp])
uv run choicegraph check PROJECT                                   # check declarations, models, links and measures; --data checks the input tables and skims too
uv run choicegraph estimate NAME PROJECT                           # fit a model's coefficients to what a survey's people chose
uv run choicegraph config PROJECT                                  # print what project.yaml resolves to, each value with the file it came from (no run)
uv run choicegraph list PROJECT                                    # list the project's saved runs: name, status, time, memory, households, disk
uv run choicegraph prune PROJECT                                   # free the disk that the runs take: lists what can go, and deletes only what you ask for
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
uv run choicegraph validate PROJECT                                # compare the saved base run with data that no calibration or estimation used, and write a report
uv run choicegraph compile PROJECT                                 # build the kernels the project's models need, so that runs start warm; no data is loaded
uv run choicegraph run PROJECT                                     # run the project in its run order
uv run choicegraph tune PROJECT                                    # find how many blocks of households are best run at once on this machine, and save it as max_workers: in local.yaml
uv run choicegraph benchmark PROJECT                               # time the project on this computer: how long a run takes and how much memory it needs (tune, not this, finds and saves how many blocks to run at once)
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

## Map

<!-- BEGIN GENERATED: map -->
```
benchmarks/                                          # activitysim and aequilibrae comparisons, and kernels (step timing, parity), with results
benchmarks/release/sandag/                           # the release benchmark's San Diego project: ActivitySim's SANDAG example with every household
changes/                                             # what each pull request since the last release changed, one file each; scripts/changes.py joins them at a release (README.md says how)
choicegraph/                                         # package root: spec compiler, engines (NumPy reference, generated Numba logsum kernels), skim store, CLI
choicegraph/chat/                                    # `choicegraph mcp`: the open projects for an AI chat over the Model Context Protocol. server.py has the tools and is the only file that imports the SDK (an extra); chart.html and map.html are what a chat app shows, and map_page.py puts the parts of the app that draw a map into the second
choicegraph/core/                                    # A project and its run: what its files declare, the tables, the steps, and what a run leaves.
choicegraph/core/calibration/                        # A calibration: passes of a run from a checkpoint, the solve that moves the shifts, and its report.
choicegraph/core/check/                              # The model system as a graph, without its data: its problems (`choicegraph check`), its drawings and its traces.
choicegraph/core/check/graph_page/                   # the drawing of the model system: the page of `choicegraph graph -o page.html` and the Run screen of `choicegraph ui`
choicegraph/core/choices/                            # Running a choice model on rows of choosers: in chunks, in rounds, among entities, with shadow prices.
choicegraph/core/compare_results/                    # The scenario dashboard: many saved runs beside a base, for everyone or for one part of the population.
choicegraph/core/editing/                            # Changing the files of a project in place: a few lines of a spec or a settings file, and every other line as it was.
choicegraph/core/estimation/                         # Fitting the coefficients of a project's models to what the people of a survey chose.
choicegraph/core/explain/                            # One household of a saved run: its people, their day, and every choice behind it.
choicegraph/core/fit_checks/                         # What a developer looks at and tries on the way to a calibration or an estimation: the survey beside the model, what may move,
choicegraph/core/packages/                           # What a package of a project declares, and the checks of it: tables, links, steps, extensions and the run order.
choicegraph/core/parallel/                           # One run in blocks of households, on several processes: the plan, the phases, the processes and the memory budget.
choicegraph/core/reporting/                          # What a run says while it goes: the lines and the screen, run.log, the time and memory of each step, and its
choicegraph/core/result_tables/                      # What each model and each summary of a run shows as a table, for everyone or under any filter.
choicegraph/core/saved/                              # Runs on disk: run.json, seeds, studies, the saved state and checkpoints, and carrying on from them.
choicegraph/core/settings/                           # What a project's own files set: project.yaml along `extends:`, local.yaml, scenarios, studies, calibrations and the
choicegraph/core/steps/                              # The types of step, a package's files read into them, what a step sees (`StepContext`), and a model called alone.
choicegraph/core/tables/                             # What is worked out from tables alone, with no knowledge of a project: formulas, named numbers, summaries and
choicegraph/core/validation/                         # `choicegraph validate`: a saved base run beside data that no calibration or estimation used, in one report.
choicegraph/core/world/                              # What a run holds: its tables, its skims and its choice log, how the inputs fill them, and where each lies on disk.
choicegraph/extensions/                              # extensions that ship with choicegraph, one folder each
choicegraph/extensions/activitysim/                  # the activitysim extension: models.yaml (every ActivitySim model) and its kinds
choicegraph/extensions/activitysim/compare/          # `choicegraph compare activitysim`: a project's steps held against an ActivitySim run; check.py is what is special about each step, known_faults.py ActivitySim's own faults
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
examples/brisbane/                                   # a new city from open data (South East Queensland), explained in docs/brisbane*.md: build.py downloads the files of sources.csv (and warns when one is newer than its checksum), makes zones, network, skims, synthetic people, jobs, the roads that a run loads (loaded_roads.py), other traffic (traffic.py) and survey tables, with --estimate fits every model again and with --calibrate moves the constants again; check.py compares a run with the survey households, tickets and census that nothing was calibrated to; docs/capture_brisbane.py draws its charts
examples/brisbane/calibrated/                        # the same models with constants moved to the survey of 2025-26: five calibrations whose targets targets.py counts, in the order of build.py's STAGES. Its run is a loop with the roads; the calibrations take the flow `models`, without it
examples/brisbane/project/                           # the city's models, its eight estimations and the fitted coefficients (build.py makes inputs/; its people are synthetic)
examples/brisbane/survey/                            # the travel survey as a project, which the estimations read
examples/brisbane/tasha/                             # the same people the way TASHA models them (docs/brisbane-tasha.md): activities put into a day (day.py), the home's cars shared by the extension's tour_cars.py, lifts by a driver of the home (household_lifts.py), four models of its own; survey_days.py makes what it draws from, compare.py sets it beside the survey and calibrated/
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
