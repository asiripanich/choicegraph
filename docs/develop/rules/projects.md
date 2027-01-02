# Projects, packages and steps

Read this before you change how a project, a package, a step or an extension is found, read or run.

## Run order, packages and steps

What runs, and in which order, is `Project.plan` (`core/packages/run_order.py`): one flat list of steps with the loops over them, made
from `run:` (entries `package`, `package.stage`, `loop:`; a loop is declared only there, never in a package.yaml; `run:` may name several flows, and `--flow` takes one). Walk it;
never read `run:` or a package's loops directly, and never name a saved step by its index (`package.label`).

A package.yaml holds the run order alone: step names under stages (`steps: {tours: [make_tours, tour_mode]}`). A step's settings are top-level keys
of `models/<step>.yaml`, beside its spec (`_yaml.STEP_KEYS`, `_named_step` in `core/steps/package_files.py`), and its file names start from that file: read them with `StepContext.file`.

Read a spec with `_yaml.read_spec_yaml`, which drops those keys. How shadow prices are found (`method:` ...) is in the spec's `shadow_pricing:` block and reaches the
step as `options["shadow_pricing"]`. A step written out in package.yaml still loads (the test city uses it), but starters, examples and docs use names.

An extension ships whole steps that need no spec in `STEPS` (`ExtensionStep`, `core/packages/extensions.py`); a package named after the extension lists one by
name, another says `use: <extension>.<step>` in its file, with settings under `with:`. Its reads, writes and skims come from its settings, which `check` checks.

ActivitySim's code between its models (vehicles, school escorting, trip retries, trip matrices, ...) is such steps (`extensions/activitysim/steps.py`):
a starter lists the step's name, never `python:` with hand-written reads:/writes: for the extension's own code.

Tables a run writes for other tools are one such step, `write_tables` (`core/steps/outputs.py`; `core/settings/save.py` reads `save:`, what a run keeps: reasons, checkpoints, state); what a package writes for people goes flat in `runs/NAME/outputs/<package>/` (`Layout.of_package`, `core/world/run_folder_layout.py`; summaries in its `summaries/`), core's own files (`loop.parquet`, `skipped_households.parquet`) at `outputs/`, everything else in `state/`; a run writes them only when its `run:` has the step. A step that gives `ExtensionStep.join` runs in every block and the combine phase joins its files.

A model kind binds models only through `step.chunks`/`step.row_chunks`, or `step.all_at_once(reason)`; a bind
outside core's chunker inside a model step stops the run (`engine.BIND_GATE`, `tests/test_core_bind_gate.py`).

## Project folders

Code that writes settings files of a project does so inside `change_log.written(root, how)` (`core/editing/change_log.py`), which logs what it changed; the app's
orders that do are in `CHANGES` of `ui/answers.py`.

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
checks every starter with the comments taken off, so what they show must work as it stands.
