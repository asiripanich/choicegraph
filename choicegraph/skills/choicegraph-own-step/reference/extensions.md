<!-- Copied from docs/develop/extensions.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Writing an extension

An extension is a Python package that adds steps, model kinds or spec types to choicegraph without
changing choicegraph. It ships what a project cannot say in YAML and one project's `steps.py` should not
carry: road assignment, or a choice that must come out at a target share. A project of one person's own code
needs no extension: see [Write your own step](write-your-own-step.md), which also has a worked extension to read.


## Register it

The package's `pyproject.toml` names it under the entry point group `choicegraph.packages`. The value is an
importable module, and the name before the `=` is what a project writes before the dot:

`examples/own_code/cg_av/pyproject.toml`:

```toml
[project]
name = "cg-av"
version = "0.0.1"
description = "An extension for choicegraph: the model kind av.target_share, a choice whose share is set by a target"
requires-python = ">=3.11"
dependencies = ["choicegraph"]

[project.entry-points."choicegraph.packages"]
av = "cg_av"

[build-system]
requires = ["setuptools>=69"]
build-backend = "setuptools.build_meta"

[tool.setuptools]
packages = ["cg_av"]
```

`kind: av.target_share` finds the installed extension `av`, imports `cg_av`, and takes `target_share` from its
`KINDS`. `use: aequilibrae.assign` takes `assign` from `STEPS` the same way. choicegraph's own extensions
(`activitysim`, `aequilibrae`) need no entry point.
A name that nothing registers is an error that lists what is installed.

A project does not name the extension in `run:` to use a kind or a step of it. A package that an
extension ships, with its own `package.yaml` and models, is named in `run:` like any other.

## A kind: `KINDS`

A kind runs a model step whose spec and coefficients the project owns. It is a `Kind` (from
`choicegraph.extend`):

| field | is |
|---|---|
| `run(step, model, compiled)` | runs the step and returns the `ChoiceResult` to log, or `None` for a kind that only writes columns; `step.options` is the settings `options` returned |
| `options(model, given, decl)` | the step's settings, checked and with the defaults filled in, from `given`: what the step has under `with:` and, when the step finds shadow prices, `shadow_pricing`, the block's `method:` and its settings. `decl` is what the project declares (`decl.entities`, `decl.link("tours", "person")`). It raises `SpecError` for a setting the kind cannot take. A kind without `options` takes no settings |
| `writes(model, options)` | what the kind writes besides its choice, as a python step lists it under `writes:` (`["trips", "tours.stops"]`: new rows of trips, and one column of tours); `check` checks the names, and the graph shows them |
| `reads(model, options)` | the same, for what the kind reads that the spec does not name; `check` reports a column here that a setting names and no table has |
| `chooses` | `False` for a kind that works out columns and chooses nothing (default `True`) |
| `plain` | `True` when the kind makes one plain choice for each chooser, so `cg.model` can compute utilities for it alone |
| `meets(model, options)` | required: the reason households meet inside the step (`"a target share of all households"`), or `None`; `meets=never` (from the same module) for a kind where they never do. A run in blocks runs such a step on every household together: in the shared phase, with everything before it, or by itself between blocks once there are tours |
| `summed` | `True` when `run` adds up what the households meet over with `step.team` (a sum, a count for each zone), so that with `--workers N` the step runs on N processes, each with a share of the households. Without it the phase stays one process |
| `micro` | why the kind needs one choice for each chooser (`"each stop starts where the one before ended"`), or `(model, options)` to it, `""` when it doesn't. `run --mode fractional` then refuses the step before anything runs |
| `call_inputs(call, shadow)` | extra arguments `cg.model` binds the model with, for a kind that adds terms of its own, such as shadow prices |
| `before(step, model, compiled)` | for a kind that changes what its own model reads: puts the tables back as the step found them (a stop's trip goes to the end of its leg), on a copy that is dropped after, and returns the columns it put back. `cg.model` and `explain` then compute the utilities of the model alone |
| `logged(model, options)` | for a kind that runs its model several times for each chooser: the names the choice log has them by, each with the columns the kind sets for it. Each is then a model to `cg.model` |
| `again(step, model, compiled, keys)` | for a choice that is part of a larger one: yields bound models that hold the choosers `keys` (`None`: all), each `within` a `Larger` that says what the rest adds to each alternative, which random draws it had and what the log calls the alternatives. A spec that is no `ChoiceModel` gives as `member` the one that a chooser's own utilities come from, and so does its compiled model |
| `made(model, options)` | for a plain kind that makes new rows from its choice (tours from a tour frequency): the table the rows go to, their link to the choosers, the columns the step gives them and a frame of the rows it can make (or `None`). With `remake`, a calibration works out a summary of those rows from the choice's probabilities |
| `remake(step, model, choosers, options, labels)` | adds the rows the step makes for these chooser rows at these choices (as `run` logs them), random extras drawn as the run draws them, and returns their keys |
| `chooses_again(model, options)` | for a plain kind: which choosers choose again once all have chosen (`"the tours that find no car at home"`), or `None`. A calibration then goes by what the run ends with |
| `marginals(step, model, compiled)` | for a kind whose choosers choose together (the members of a household): each chooser's key, its probability of each alternative, and the alternatives, so that a calibration can work on the choosers' own choices. Its compiled model then says which coefficients it reads: `coefficient_table`, `coefficients_path`, `models()` and `with_rows` |
| `on_survey(step, model, observed)` | for a kind whose choosers a run takes one after the other: writes what a row held before its choice where a survey has the choice (a trip going to the end of its leg), so that `choicegraph estimate` computes what the run did. `observed` lists the columns with what each chooser took. It is undone after the model |
| `fills(model, options)` | with `on_survey`: the columns it works out from what everybody took (whether a car was left for a tour), named as in `writes`. A survey need not hold them, for this model and later ones |
| `together(step, model, compiled, observed)` | for a kind whose choosers choose together: yields a `Party` for the groups of each size, with their combinations, and a `LeftOut` for those that cannot be fitted, so that `choicegraph estimate` can fit it. `observed` is the `key` and the `observed` choice of each member, or `None` for a step with no `as:` |
| `group(model, decl)` | with `together`: the table with a row for each group (`"households"`) |
| `seen(step, model)` | for a kind that runs a plain model several times for each row, each time with other values in a column (a tour's vehicle, by the number of people in it): from a survey, a row for each choice that was seen, with its chooser's `key`, `observed` (the alternative's name, or empty) and the columns the kind sets. `choicegraph estimate` fits each as one plain choice |
| `seen_in(model, options)` | with `seen`: the columns of the choosers in which a survey may hold those choices |

`writes`, `reads` and `meets` get the settings that `options` returned, as `run` does: only `options` checks them or
knows a default.
A hook that raises, or returns the wrong shape, is an error naming the kind. The AV ownership kind:

`examples/own_code/cg_av/cg_av/__init__.py`:

```python
KINDS = {"target_share": Kind(run=target_share, options=options, plain=True, meets=meets)}
```

`run` does the work, by the rules of a core step:

- **Bind the choosers in chunks.** `step.run(model, compiled)` binds and chooses a chunk at a time within the
  step's `chunk_mb`. A kind that needs the utilities, not a choice, iterates `step.model_chunks(compiled, model)`;
  a kind that calls the model more than once makes `prepared = step.prepare(model)` once and calls
  `prepared.run(...)`. `target_share` does the second: one pass over the chunks to compute the
  utilities and keep a probability gap and a weight for every chooser, a bisection on that, then
  `prepared.run(compiled.with_coefficients(...))` to choose once.
- **Choose with the run's draws.** `prepared.run` draws with the run's own seed and the chooser's key, so the
  same households choose the same way in one piece and in blocks.
- **Keep derived columns true.** A kind that sets a column of rows it holds and writes them only at the end passes the
  rows through `step.rederive(table, columns, changed, where)`, which works out again the derived columns that read it.
- **Store what comes with the choice** (a logsum) with `step.keep_columns(model, keys, values)`, and put the rounds of
  shadow prices in the run log with `step.record_shadow(model, method, rounds)`. Inside a loop
  `step.iteration_before(model)` is what the model chose in the pass before, or `None`, for prices to start from; anything else
  the next pass can start from goes through [`step.keep` and `step.kept`](https://cg.amarin.dev/stable/models/loops.html#a-python-step-in-a-loop).
- **Say what meets.** A kind that adds up over all households (`step.team.sum`, a share, capacity) gives a `meets` that returns the reason, and `summed=True` when `step.team` does all the adding up. Leaving `meets` out is an error, because a run in blocks would choose wrongly.
- **Refuse a bad setting in `options`**, with a `SpecError` that starts at the setting (`target: is a share from 0 to 1, not
  10`): check reports it, and a run stops with it before the step does anything. choicegraph puts the model and the kind in front.

[Developer guide: kinds](kinds.md) has every call on `step` that binds a model.

## A step: `STEPS`

An `ExtensionStep` is a whole step with settings of its own and no spec, such as
road assignment. It runs as a Python step:

| field | is |
|---|---|
| `run(step)` | the step's function, with the step context |
| `options(with, find, where)` | returns the checked settings from `with:`; `find(file)` looks a file up in the package (None if it has none); raise `SpecError` naming `where` |
| `reads(options)` | what a Python step lists under `reads:`, from the settings |
| `writes(options)` | what it lists under `writes:` |
| `description` | one line for `check` and the graph |
| `join` | for a step that writes files (to `step.outputs`) for the households it runs on: a run in blocks runs the step in every block and calls `join(options, saves, folder, partitioned, package)` in the combine phase to make the blocks' files the run's. Without it, such a step cannot use `step.outputs` |
| `check(options, decl, known)` | what `check` reports about the names in the settings; `known(table)` is the columns the table has |
| `skims(options)` | what it lists under `skims:`, the skims it reads through `step.skims` |
| `meets(options)` | the reason households meet inside the step (`"a mean of all vehicles"`), or `None`, as a kind's `meets` does. Give it when the step works out a mean, a share or a total over people or trips: without it each block uses only its own households, and nothing says so (unless the project gives the step `blocks: 1`) |
| `libraries` | the Python packages the step needs that choicegraph does not install, each a `Library(module, name, requirement)`, such as `Library("aequilibrae", "AequilibraE", "choicegraph[aequilibrae]")`, whose last part is for `pip install`. When one is missing, a run stops [before the first step](https://cg.amarin.dev/stable/cli.html#what-a-run-needs) |
| `follows` | for a step that assigns trips to a network: the table whose rows it loads (`links`, `transit_segments`), and the output it needs to follow trips again after the run. The app's [Where they live](https://cg.amarin.dev/stable/ui-roads.html#where-they-live) needs it |
| `follow(step, measure, ids, period, demand)` | how often a trip between two zones uses the rows `ids` of that table. It returns a zones by zones array for each class of the matrices `demand` that is on them, and the number that turns trips into the run's `measure` (`volume`, `load` or `boardings`) |
| `ways(step)` | for a step that assigns trips to roads: an object whose `split(class, period, origin, destination)` lists the ways its drivers took, each with its link ids and share, the largest first. [Car trips on roads](https://cg.amarin.dev/stable/ui-roads.html#one-households-car-trips) needs it |
| `volumes` | the output of a road assignment with the vehicles on each link, for [traffic counts](https://cg.amarin.dev/stable/calibration-counts.html): `link_id`, `period`, `volume` |
| `summed` | as a kind's: `True` when `run` adds up with `step.team.sum` |
| `runs_models` | `True` when `run` calls the models of other steps in a `step.sandbox()`: they read columns that `reads` does not name, so [`choicegraph status`](https://cg.amarin.dev/stable/cli.html#status) counts the step as reading every table, and the files of the models of the steps that its `with:` names (of every model when it names none) |
| `micro` | as a kind's, a text: why the step needs one choice for each chooser |
| `rest` | the name of the setting that the file's other keys make up, for a step whose settings are mostly one list: `write_tables.yaml` is its `tables` |

`choicegraph/extensions/aequilibrae/steps.py`:

```python
STEPS = {
    "assign": ExtensionStep(
        roads.assign_roads,
        _settings(True),
        _reads,
        _writes,
        "assign the road trips the loop summed to the roads and write the congested times as skims "
        "(and, with transit:, the transit skims on those roads)",
        skims=_given_trips,
        libraries=AEQUILIBRAE,
        follows=("links", warm_start.PATHS),
        follow=trips_on_a_road.on_a_road,
        ways=driver_routes.Ways,
        volumes="links.parquet",
    ),
    "free_flow": ExtensionStep(
        roads.assign_roads,
        _settings(False),
        _reads,
        _writes,
        "skims of the empty roads, so that every model reads skims of one network",
        libraries=AEQUILIBRAE,
    ),
    "road_users": ExtensionStep(
        volumes_by_user.road_users,
        _users_settings,
        _reads,
        lambda opts: [],
        "split the volume of each road by who makes the trips, from the paths of the last road assignment",
        skims=_given_trips,
        libraries=AEQUILIBRAE,
    ),
    "transit_assign": ExtensionStep(
        transit.assign_transit,
        _transit_settings,
        _transit_reads,
        lambda opts: [],
        "assign the transit trips to the lines and write each line's boardings and riders",
        libraries=AEQUILIBRAE,
        follows=("transit_segments", "transit.parquet"),
        follow=trips_on_a_road.on_lines,
    ),
}
```

A project lists it by name, `assign` in a package called `aequilibrae`, with its settings under `with:` in
`models/assign.yaml`; in a package of another name the file says `use: aequilibrae.assign` too. The step takes `with:`,
`description:` and `blocks:` and nothing else: what it reads and writes comes from `reads(options)`, `writes(options)` and
`skims(options)`.

## A spec type: `SPEC_TYPES`

A model that a spec cannot list alternatives for, a household's whole day, is a class of
`choicegraph.extend.ExtensionModel`. The module lists them in `SPEC_TYPES`, a spec names one with
`type: <extension>.<type>`, and a kind runs it (so `kind:` is required). The class loads and compiles the
spec and tells `check` and the graph what it reads. Its `load(path, folders)` gets the folders of the spec's package,
nearest first: find each file the spec names with `named_file(path, name, folders)`, so that a project can hold its own
copy of one of them. The activitysim extension's `type: activitysim.joint` is the
example, in `choicegraph/extensions/activitysim/joint_choice.py`.

## A package inside an extension

An extension that ships models, as ActivitySim's does, has the folder of a package beside its `__init__.py`:
`package.yaml`, `entities.yaml`, `models.yaml` (what each model is, who chooses and which kind runs it) and the
default specs. A project that names the package uses them and overlays any file with one of the same
name under its own `packages/<name>/`. [Extending another project](https://cg.amarin.dev/stable/concepts/changing-a-project.html#extending-another-project) has the search order.

## Test it

Test the pieces without a run: a function that solves for a value, with synthetic arrays (`tests/test_example_own_code_av.py`
does it for `solve_shift`), and `find_kind("av.target_share")` once the package is installed. An extension's own
tests can call `choicegraph.testing.assert_chunking(project)` on a small project, which checks that the same
choices come out in one chunk as in tiny ones. In this repository, `uv sync` installs `cg_av` as a
development dependency (a path source in `pyproject.toml`) so the tests see a real entry point.
