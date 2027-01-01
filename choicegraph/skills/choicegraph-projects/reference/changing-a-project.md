<!-- Copied from docs/concepts/changing-a-project.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Change a project without editing its models

**Three keys of `project.yaml` change a project and leave its model files as they are: `steps:` for one step, `coefficients:` for a
few numbers, and `extends:` to build on another project.** Use them to try a change that is easy to take back, or to keep a
variant that holds only what differs. This page has each one with an example.

| to change | write in `project.yaml` |
| --- | --- |
| a setting of a step, or which steps run and where | [`steps:`](#changing-one-step) |
| a few coefficients | [`coefficients:`](#changing-a-few-coefficients) |
| a variant of a whole model | [`extends:`](#extending-another-project), with only what differs |
| numbers or data, to compare with a base run | a [scenario](https://cg.amarin.dev/stable/scenarios.html) instead: it takes `coefficients:` too, and keeps the base's households and seed |

In a project that has its own copy of the models, you can also [change the files themselves](packages.md#changing-the-models).
`choicegraph check` checks each change, and lists what goes over the files.

## Changing one step

Name the step under `steps:`, with what changes:

```yaml
steps:
  school_location: {shadow_pricing: null}          # null takes a setting out: no shadow prices
  trip_scheduling: {with: {max_iterations: 50}}    # the step's other settings stay
  write_trip_matrices: null                        # take the step out of the run
  cdap: {after: vehicle_type_choice}               # move it
  my_tour_purpose: {after: mandatory_tour_frequency}   # not in package.yaml: this adds it
```

`examples/mtc/loop` takes shadow pricing out of the starter's two location models this way.

- **Change a setting:** write only that setting. The step's other settings, which are in [its file](packages.md#packages), stay. A mapping
  merges key by key, a list or a value replaces, and `null` takes the key out. A `null` for a setting that the step does not have is an
  error. `chunk_mb: null` is a value: the step then takes all its rows at once.
- **Take a step out:** `null` instead of a mapping. When other steps read a column that it made, `check` names the column and the
  first step that reads it ([what to do then](packages.md#a-model-that-your-region-does-not-have)).
- **Move a step:** `after:` or `before:` another step of the same package, or `first_in: <stage>`. It then runs in the stage where it
  lands. To order packages and stages, use [`run:`](packages.md#the-order-of-the-run).
- **Add a step:** a name that `package.yaml` doesn't list, and a place. What the step is comes from its file `models/<step>.yaml`, or
  from the extension's step of that name.

`steps:` does not change a model's spec, with one exception: `shadow_pricing:` changes how the prices are found (`method:`,
`max_iterations:` and the [other settings](https://cg.amarin.dev/stable/models/shadow-pricing.html)). What the prices fit, and the rest of the spec, change in the
file only. A `method:` starts from its own defaults, so the settings of the method before it are gone.

When two packages have a step of the same name, write the package too: `activitysim.school_location`. The long name is always
right, and `choicegraph config` and error messages use it.

Steps are taken out, moved and added in the order that `steps:` has them. A name that is no step and adds none is an error, and
`check` gives the closest names.

## Changing a few coefficients

Write the new values under `coefficients:`, by model:

```yaml
coefficients:
  tour_mode_choice:
    coef_ivt[work]: -0.02                       # name[index]
    walk_light_rail_ASC[*/WALK_LRF]: 1.2        # the alternative is the last key; * is any key, a|b either
  workplace_location: coefficients/work.csv     # many: a CSV of only the changed rows, in this project's folder
```

`check` says what goes over the CSV beside a model, so that nobody takes that CSV for the last word:

```text
project.yaml:31: coefficients.tour_mode_choice: 2 values over tour_mode_choice.csv: coef_ivt[work] -0.0134 -> -0.02,
walk_light_rail_ASC[*/WALK_LRF] 10 numbers -> 1.2
project.yaml:33: coefficients: changed rows go over the CSV beside the model: workplace_location (1 row of coefficients/work.csv)
```

**A value** is for a number that the model's CSV has, named as in a [study](https://cg.amarin.dev/stable/studies.html#what-can-vary):

- A name alone is its one number. When it has several, name one, or write `coef_ivt[*]` for all of them.
- **The more exact name counts**, whatever the order: `coef_ivt[*]: -0.02` with `coef_ivt[work]: -0.03` is -0.03 for work and -0.02 for the rest.
- `*` leaves a -999 as it is, since that switches an alternative off.
- Between `{` and `}`, a name with brackets needs quotes: `{"coef_ivt[work]": -0.02}`.

**A CSV of changed rows** is better for more than about ten values (`check` says so), and it can add a row. Its columns are `name`, `index`
and `value`. `index` is the row's whole index, with the alternative last when the coefficient differs by alternative:

```csv
name,index,value
walk_ferry_ASC,eatout/WALK_LRF,1.2
coef_age010_trn_multiplier,eatout,0.1
```

- To give a CSV and values for one model, name the CSV with `file:`: `workplace_location: {file: coefficients/work.csv, mode_logsum: 0.4}`.
- You need not write it by hand: [the app](ui.md#which-file-an-edit-goes-to) puts the numbers you change there, and
  [`choicegraph calibrate --accept`](https://cg.amarin.dev/stable/calibration.html#5-keep-it) those it moved.
- A row for several keys (`work|school`) is one row, and takes those keys out of the rows that had them.

**Every step that reads the model's CSV gets the changes**, so tour mode choice and the logsum that work location takes from it stay the
same model. When the model that draws a location model's sample has a CSV of its own, write `sample.<name>` for its coefficients.

**A misspelt name is an error**, at its line of `project.yaml` and with the nearest name. So is a value for a key that no row has
(`lwo` for `low`). A CSV of changed rows adds such a key as a new row, and `check` and the run's first lines note it with the nearest key.

A saved run's `config/` holds the whole CSV with the changes in.

## Extending another project

A project can hold only what differs from another, its parent. Use it for a variant of your model, or for
[a survey](https://cg.amarin.dev/stable/estimation.html#estimate-a-model) to fit the model to:

```yaml
extends: activitysim/mtc        # <extension>/<starter>, or a path to a project folder, such as ../base
run: [aequilibrae, activitysim]
inputs:                         # the starter's entries stay; this one is added
  links: {file: network/links}
```

[`choicegraph new NAME --extends PARENT`](https://cg.amarin.dev/stable/cli.html#new) makes such a project, and [`choicegraph copy STEP`](https://cg.amarin.dev/stable/cli.html#copy) brings one
model's files into it, to edit there. The project reads the rest from its parent each time, so later changes to the parent reach it.
They don't reach a full copy.

A project has one parent, and a parent may extend another; a cycle is an error. Without a `name:`, a project is named like its folder. `inputs/`
and `runs/` are the project's own, not the parent's. Three things come from the parents: the keys of `project.yaml`, the files of the packages, and
`constants.yaml`.


### project.yaml

A key that you write replaces the parent's whole, except these six, where you write only what changes:

- `options:`, [`fetch:`](inputs.md#say-where-the-files-come-from) and [`map:`](inputs.md#the-shapes-of-the-zones)
  merge by name.
- [`inputs:`](inputs.md#over-another-project) and [`steps:`](#changing-one-step) also merge the keys inside an entry, and
  `null` takes out a key or a whole entry. For a step, your place replaces the parent's, and a change to a step that the
  parent took out brings it back.
- [`coefficients:`](#changing-a-few-coefficients) apply number by number: the parent's first, yours over them, and a scenario's last. This also
  holds when they name different models that read the same CSV. The parent's changes to a model that you don't name count too.
  `tour_mode_choice: null` drops what the parent wrote under that name, and is an error when it wrote nothing. Changes for a package that your project does not run are
  an error; drop them with `null`.

### Package files

A file is looked up in your project's `packages/<name>/`, then in each parent's, then in the installed extension. The first one
found is used. So a project with its own `packages/activitysim/package.yaml` replaces that one file and keeps the parent's models.

The files that a spec names (`coefficients:`, `sample:`, `logsums:`, `files:`, a table of probabilities) are looked up the same way. To
change one term, copy that one spec.

`entities.yaml` is the exception: the file of every folder is used, and each goes over the ones below it. So you add your region's
columns to the extension's tables without a copy of its file, as the starters do in `packages/activitysim/entities.yaml`.

To change something that the starter says of a column, write that key alone. This lets people be 130 years old, gives `income` another unit, and ends a check:

```yaml
entities:
  persons:
    key: person_id                 # always, and the same as below
    attrs:
      age: {max: 130}              # still a whole number of years, 0 or more
  households:
    key: household_id
    attrs:
      income: {unit: dollars, min: null}         # null takes out what a file below says
    checks:
      - {that: hhsize == count(members), level: none}   # a check is known by its formula
```

A formula under `derived:` replaces the one below, and `null` takes it out. A link says its `to:` again beside what it changes. `check` lists the columns
that a file adds and changes. The app writes all of this under [Tables and columns](ui-model.md#tables-and-columns).

### constants.yaml

Every project's file is used, and a name that you write replaces the parent's value. To change `c.costPerMile`, write that one line. Of
a table, write only the keys that change: `fare_factor: {bus: 0.0}`. A scenario does the same.

### See what is replaced

- `check` lists the parents. It says "delete it" of a file that is the same as the one it replaces, and names a file that nothing reads,
  as one with a misspelt name. `check --verbose` and the first lines of a run's `run.log` also list the files that your project replaces or
  adds, and the steps it changes.
- `choicegraph config PROJECT` prints every value with the file it came from (a project.yaml, local.yaml or `--option`), and runs nothing.
- A saved run opens without its parents: its `config/` holds the resolved project.yaml (no `extends:`), the resolved constants.yaml and each
  package file as it was used. run.json lists the parents.
