# Where code goes

Read this before you add or move code in `choicegraph/`.

- The folders of `core/` are layers, in the order the docstring of `core/__init__.py` lists: a module imports from its own folder and the
  ones before it, and `tests/test_layout.py` checks it. A function that needs a later layer goes there, or takes what it needs as an argument;
  an import inside a function is not a way round it. An `__init__.py` re-exports nothing.
- The modules at the package root are the library of choice models, which works without a project, and the ways in (`cli.py`, `fitting.py`,
  `extend.py`). The library imports nothing of `core/` at its top. Inside a function it may, for the blocks of a spec that core reads
  (`reasons:`, `shadow_pricing:`, `prepare:`). Code that needs a project goes in `core/`.
- The modules beside `core/project.py` are the commands. List a new one in the docstring of `core/__init__.py`.
- Name a file for what it does, in two or three whole words that a transport modeller uses (skims, logsum, shadow prices, benefits). No
  abbreviation, no single vague word, and no name that another file has for something else.
- A spec is read in three modules: `spec_expressions.py` (expressions; its `LEGS` is the one table of skim legs), `spec.py` (the model and its blocks)
  and `spec_files.py` (finding, loading and keeping specs). `expression_values.py` gives the values of references and expressions without utilities.
  Code that takes `model:` or `coefficients:` from a file itself reads it with `_yaml.model_file` or `read_spec_yaml`, or through
  `_yaml.with_names`, which fill in the two names that a file leaves out. A starter, an example or an import leaves out what is the default:
  those two names, the one alternative of an `alternatives_from:` table, and the spec of a sample that is the model's own without its logsums.
- `kernels/plan.py` is what the plans of both kernels share and `kernels/runtime.py` compiles and runs them; a loop with `numba.prange` is made with `kernels/every_core.py`, never with `parallel=True`; `*_plan.py` and `*_numba.py` add
  only what is their own. `destination_sampling.draw` is the only way to draw the sample of a model with `sample:`, and
  `spec_files.load_sample_spec` the only way to get the model that draws it (`spec.own_sample` where `sample:` names no spec).
- Everything also runs without Numba, in NumPy, as it does in a browser tab. `kernels.when_to_use.pays(n, least)` says whether a kernel computes n things:
  ask it first, and import a module that needs Numba only after it said yes (`tests/test_without_numba.py`).
- Read a YAML file with `_yaml.read_yaml(path, kind=...)` inside `yaml_lines.at_file`: it is checked against its schema there, so the reader needs no
  guards against wrong types. A new key gets its type in `schema.py`. `at_file` goes inside a cache of what is read, never around it.
- A cache with no bound over the text of a project's files is made with `spec_files.until_forgotten`, so that `spec_files.forget` empties it.
  Inside `reuse_loaded_specs()` spec and coefficients files are read once and shared: change none of what they give.
- A package's files are read in `core/steps/package_files.py` (`load_package`), beside the step classes it makes, and `entities.yaml` in
  `core/packages/entity_files.py`; `core/packages/declarations.py` holds the declarations only and knows no step class.
- `core/world/run_tables.py` is the state of a run and its writes, `core/world/table_views.py` how a table is read: derived columns, sums over related
  rows, link paths (ask `Snapshot.path_values` for all the paths you need at once). What a derived column is worked out from is
  `step_dependencies.stored`; nothing else follows formulas for it. A `Snapshot` goes on giving the tables, links and skims it was made with: ask for a
  new one after a write, and read nothing of the world as it is now inside `table_views.py`. The world drops its snapshot when a step starts and
  ends, so keep nothing on one that a later step needs. A handle from `step.prepare` keeps its rows and reads the skims as they are at each run.
- A file format has one owner, which also puts the files of blocks together: the choice log's is `core/world/choice_log.py`, the state's
  `core/saved/run_state.py`. `core/parallel/join_block_saves.py` calls both and knows neither.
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
- `core/start_run.py` starts one run; several at once (`--seeds`, `--scenario a,b`) are in `core/several_runs.py`.
- A table that the Results screen, `compare --segment` or a study shows has one owner, `core/result_tables/`: it says what is shown and counts it,
  `core/compare_results/` puts runs beside each other, and `core/compare_many.py` and `ui/static/compare*.js` only print and draw. Its numbers must equal
  those of `core.tables.summaries`: `tests/test_result_tables_index.py` holds the plain code to check a new way of counting against.
- The lines of `check --verbose` are worked out when first read: add them with `graph.make_details.append(...)`.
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
- A step's id in the graph is made by `step_dependencies.node_id`, a saved run's by `run_order.step_id`. Only the functions beside them take
  one apart again: `step_dependencies.node_place`, and `run_order.package_of`, `label_in` and `name_in_list`.
- Whether a folder holds a skim store is asked of `skimstore.is_store`; only `skimstore.py`, `two_zone_skims.py` and `omx.py` read and write its files.
- An extension works through `StepContext` (`step.declarations`, `step.key(table)`, `step.streams`, `step.outputs`, `step.rederive(...)`), with no
  private names of the core. Its commands, such as the ActivitySim import and comparison, aren't steps and may use every layer of `core/`. A model kind checks its settings and fills in defaults in `Kind.options` only. A way of finding shadow prices takes
  its targets and saved prices from `ShadowTargets` (`core/choices/shadow_targets.py`) and saves through its `table`.

## Expressions

Every function and operator a spec, an entity expression or a compiled kernel reads is one
entry in `choicegraph/expressions.py`, with a NumPy, a Polars and a scalar (Numba) form.

A new function adds all three and a case in `tests/test_expressions.py`, which runs it
through every evaluator; do not keep a function table anywhere else.
