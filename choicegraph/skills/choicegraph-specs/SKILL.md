---
name: choicegraph-specs
description: Write or change a choicegraph model spec (the YAML file and its coefficients CSV) - utilities, attributes, availability, nests, sampling, probabilities, constants, shadow pricing. Use when adding a term, a new model, a new alternative or shadow prices to a choicegraph project, changing a coefficient, or when `choicegraph check` rejects a spec.
---

# Write or change a choicegraph model spec

A choice model is two files side by side: `NAME.yaml`, the spec (which terms compute each
alternative's utility, which alternatives are available), and `NAME.csv`, its coefficients. The
spec holds no numbers to estimate; the CSV holds no formulas.

Read a reference page when you need its rules, not all of them first (`choicegraph COMMAND --help` has every option of a command):

- `reference/spec.md`: every key of a spec, the names an expression can read, nests, keys, sampling, probability tables.
- `reference/coefficients.md`: the CSV, its `index` column, blank cells, which row wins.
- `reference/prepare.md`: where a column that a model needs should be made.
- `reference/shadow-pricing.md`: the `shadow_pricing:` block of a destination model: methods, supply, options.

## Steps

1. **Find the model.** A package lists its steps by name under `steps:` in `packages/NAME/package.yaml`,
   and the spec of `tour_mode_choice` is `packages/NAME/models/tour_mode_choice.yaml`. Keys such as `with:`, `as:`, `kind:`,
   `link:`, `use:`, `then:` and `blocks:` above the spec in that file are the step's settings, not the spec's. A project that `choicegraph new`
   made has these files: edit them there. One whose `project.yaml` says `extends:` finds
   each file in its own `packages/NAME/` first, then in each parent, then in the installed extension, so it may hold no
   spec of its own. `choicegraph config PROJECT` prints the parent's folder on its `extends` line: read the
   spec there. To change it, run `choicegraph copy MODEL` in the project: it copies the `.yaml` and its `.csv` into the
   project's `packages/NAME/models/`, where they replace the parent's, and says how many other models read them. Leave
   the other files the spec names (its sample, its alternatives) with the parent. Never edit a file of the installed package.
2. **Find the columns a term can read.** `choicegraph tables PROJECT` lists every table with its
   columns, units, codes and links. `choicegraph trace tours.cars PROJECT` says where a column comes
   from and which steps use it. Never invent a column name: a name that no table has stops `check`. A
   skim name (`od.X`) is checked too, once the skim store is there (the first run makes it); until then `check` says in a
   note that skim names were not checked. The chooser's own columns are `chooser.X`; a column of a table it links to takes the link's name, as
   `choicegraph tables` gives it (in the ActivitySim starters `household.hhsize`, not `hh.hhsize`).
   `tables` lists a column's unit; a skim's unit is the data's (the project README names it), so check it
   before you write a number against it, and say in your answer which unit you assumed.
3. **Look before you add.** Read the spec for a term or clause that already does what was asked
   (`grep -i parking packages/*/models/NAME.*`). A starter's model often has one, and a second term
   double-counts; a limit such as a walk distance may already sit in `availability:`, so change that
   clause instead of adding another. A spec file can serve several models and purposes (the one
   `trip_mode_choice` spec serves every purpose; `tour_mode_choice` also serves the at-work subtour
   model): say which models your edit reaches. When the ask names a model loosely ("trip mode"), take
   the model of that name, and say that you did.
4. **Edit the spec and the CSV together.** The rules below are the ones most often broken. Read the CSV's
   header first: some files have no `note` column, so a row needs exactly as many fields as the header
   has, and a note that holds a comma goes in double quotes.
5. **Check how it reads.** `choicegraph spec show SPEC` prints one row per term and one column per
   alternative, with the coefficient's value in each cell and a blank where the term does not enter.
   `choicegraph coefficients SPEC NAME` prints one parameter by key and alternative. SPEC is the path of
   the `.yaml` file (`packages/NAME/models/tour_mode.yaml`, or the parent's), not a model name; both commands read the
   `constants.yaml` of the project the file sits in.
6. **`check` until clean.** `choicegraph check PROJECT` checks every spec and coefficient file without
   loading data, and names the file and line of each problem.
7. **Run it small.** `choicegraph run PROJECT --sample 1000` (the project
   README says how to get the data) before and after the change, with another `--name`, and compare
   `choicegraph explain RUN MODEL --shares`: check that the shares moved the way the change should move them.
   `choicegraph explain RUN MODEL --where option=WALK` says why choosers chose it, and `--where key=ID --detail` prints
   one choice's utility term by term. `labels:` in the spec gives the terms plain names there.
   `--what-if parking=2` says who would switch if that part of the utility counted double, without another run; it needs
   a run made with `method: eet`, the default (the ActivitySim starters set `monte_carlo`).
8. **A new model** also needs its step. In a package of the project's own, add its name under a stage of `steps:` in
   `package.yaml`, and make sure the package is in `run:` of `project.yaml`. In a package that comes from a parent, leave
   `package.yaml` alone: put the spec in the project's `packages/NAME/models/` and write
   `steps: {MODEL: {after: OTHER_STEP}}` in `project.yaml`.

## Rules that bite

- **One term per list item.** `p.asc + p.b * x` is two items, so two lines. A sum inside brackets or a
  function is fine; a sum at the top of the item is not. A long term uses YAML's `>-`.
- **Write `utilities:` as a block list** (`- term` lines). In `[...]` form the brackets of `p.asc[alt]`
  break the list.
- **A blank cell leaves the term out of that alternative.** A base alternative has blank cells; an
  explicit `0` keeps the term with a coefficient of 0.
- **Availability goes in `availability:`, never in a -999 coefficient.** A chooser with no available
  alternative stops the run and says why; a -999 term picks silently. `check` notes each coefficient at or
  below -999 (a calibrated value that low is fine).
- **Data that differs by alternative goes in `attributes:`.** `alt` is only the last index of a
  parameter (`p.asc[alt]`). A test on which alternative it is, or a skim named by it, is an attribute
  (`for alt in transit:` writes one block for each alternative of a set).
- **Fixed numbers are constants, not coefficients.** Write `c.cost_per_mile` and give the number in
  `constants.yaml`. A coefficient is an estimated value; a constant is not.
- **A list of codes used more than once can be a constant**: `nonmotorized: [WALK, BIKE]` in `constants.yaml`,
  read only as `trip.mode in c.nonmotorized` or `not in`.
- **Values never go in the spec.** A `p.` name needs a row in the CSV of the spec's own name (`tour_mode.csv` beside
  `tour_mode.yaml`). The spec has a `coefficients:` line only to read another CSV, and a `model:` line only for another
  name than its file's.
- **Changing a value:** when the project has the CSV itself, change it there. A parent's or a starter's CSV is not
  copied: write the few new values under `coefficients:` in `project.yaml`, by model, a line each: `coef_ivt[work]: -0.02`,
  `asc[*/WALK]: 0.3` (the alternative is the last key; `*` is any key). More than about ten go in a CSV of only the changed
  rows (`name,index,value`), named as `MODEL: rows.csv`. Every model that reads the model's CSV, for a logsum too, gets the
  new values, and `check` says what each goes over. To try other values against a base run, put the same lines in a
  scenario instead.
- **Never invent an estimated value.** A new coefficient has no right value until the model is estimated
  or calibrated. Ask the user for it, or write `0` (the model is then unchanged), and tell the user that it
  is a placeholder. With a survey, `choicegraph estimate` fits it (the `choicegraph-calibrate` skill); a `<spec>.parameters.yaml` beside the
  spec lists what is fitted, so name the new coefficient there. A value that was in the file before and went missing may be in `runs/` or git.
- **A parameter indexed by data** (`p.asc[hh.income_group, alt]`) needs a row for each value in the
  CSV's `index` column, joined with `/` for several keys; `*` matches any value. Name a key once under
  `keys:` and write `p.b[purpose]`.
- **A new alternative** is a name in `alternatives:`, a column in the CSV (not named `alt`, `name`,
  `index`, `value` or `note`) with a cell in every row whose term it takes, a line in `availability:`
  if it can be unavailable, and a place in `nests:` of a nested logit.
- **Nest scales** are `mu` rows in the CSV, one per nest, each in (0, 1] and no larger than its parent's.
- **Skims** are `od.X` (origin to destination, outbound period) and `do.X` (back), named as in the skim
  store; `od[alt].X` reads the skim of an alternative. Never write a year.
- **Other models' logsums** come from `logsums:` (`logsums: {tour_mode: tour_mode.yaml}`, read as
  `logsum.tour_mode`); tables from files beside the spec from `files:`.
- **Functions:** `log exp log1p isnull sin cos abs sqrt min max clip where boxcox`; conditions use
  `and`, `or`, `not`; `x in [6, 7, 8]` tests a list.

## A worked change

Add a parking cost term to a mode choice. The column `dest.parking_cost` is a zone column (found with
`choicegraph tables`), so it belongs in the attribute of the alternative that pays it, and it needs one
coefficient row:

```yaml spec
# tour_mode.yaml, with its coefficients in tour_mode.csv
unit: tours
od: {orig: chooser.home_zone, dest: chooser.dest_zone, period: chooser.period}

alternatives: [drive_alone, walk]
attributes:
  drive_alone: {cost: od.car_cost, parking: dest.parking_cost}

utilities:
  - p.asc[alt]
  - p.b_cost * cost
  - p.b_parking * parking
  - p.b_walk_dist[alt] * od.dist

availability:
  drive_alone: person.licensed_adult and hh.cars > 0
  walk: od.dist <= 3
```

```csv coefficients
name,index,value,drive_alone,walk,note
asc,,,,-0.4,drive_alone is the base
b_cost,,-0.35,,,per dollar
b_parking,,-0.3,,,per dollar of parking
b_walk_dist,,,,-1.6,per km
```

`parking` is an attribute of `drive_alone` only, so it is 0 for `walk` and the term needs no cell there.
After the edit run `choicegraph spec show` on the file, then `choicegraph check`.

## Tell the user

Say which files you changed, what `check` said, and what the small run's shares showed. Say so when
you could not run (no data): a spec that passes `check` has not been run, and `check` cannot tell whether a
threshold or a coefficient is right. Say which models the edit reaches, which unit you assumed, and which
coefficient values are placeholders.
