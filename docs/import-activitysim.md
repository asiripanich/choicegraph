# Import your ActivitySim configs

**One command turns an ActivitySim configs folder into a choicegraph project.** It converts the settings, the specs, the
coefficients, the annotate files and the preprocessors, and writes a report of anything it could not convert. This page takes
you from your configs to a first run, and says what becomes what.

```console
$ choicegraph import activitysim configs myproject
made myproject: 31 steps; 0 rows not converted, 0 models not imported; see myproject/import_report.md
```

That line is from prototype_mtc's configs: all 4,046 rows convert. The [browser app](ui-start.md#from-activitysim) imports too.

```{raw} html
:file: _generated/showcase/video-import.html
```

```{raw} html
:file: _generated/showcase/asim-import.html
```

| On other pages | |
| --- | --- |
| [Check that it chooses the same](import-check.md) | compare every choice with your own ActivitySim run, and find what causes a difference |
| [Coverage](extensions/activitysim/coverage.md) | every ActivitySim step, how it runs here, and the known differences |

## 1. Import

```console
$ choicegraph import activitysim CONFIGS_DIR OUT_DIR [--configs-dir MORE ...] [--name NAME]
```

- **`CONFIGS_DIR`** is the first of `activitysim run`'s `-c` folders, and `--configs-dir` adds the later ones. A file comes
  from the first folder that has it, as in ActivitySim. A YAML with `inherit_settings: True` also takes the keys that it does
  not set from the file of that name in the folders after it.
- **`OUT_DIR`** is a new folder. The import refuses one that holds files, so it never writes over an edit. Put the folder under
  Git before you edit it.
- **Your data** is not copied, and the import takes seconds. Keep the `data` folder next to the configs: the import looks there
  for columns with empty cells, and for the skims that `network_los.yaml` names by a pattern (`skims*.omx`). If
  your skims are elsewhere, name them under `skims:` in `project.yaml`.

## 2. Read the report

`OUT_DIR/import_report.md` opens with the count of rows converted and models not imported. Its sections:

| Section | What it tells you | Work for you? |
| --- | --- | --- |
| Models | each ActivitySim model, the step it became, and its rows | yes, for a model marked `not imported` or with no step here |
| Rows not converted | each row that the import could not convert, with the reason, and a nest coefficient at the top that is not 1 (only when there are some) | yes |
| Notes | settings that the import changed or does not read, such as `households_sample_size` (use `--sample N`) and `FAILFIX: drop_and_cleanup`, how [shadow prices](#shadow-prices) differ, and [rows to look at](#rows-to-look-at) | read it before the first run |
| What a run writes | the tables and matrices a run writes, and what was left out and why | check it |
| Unavailable (-999) made availability | -999 terms that became `availability:` rules | only if a -999 was a calibrated value |
| Constants | the names made into [`c.name`](#constants), renamed, or left as plain values | no |
| Shared and fixed coefficients | the [coefficients](#how-a-spec-is-converted) of each model, the cells they fill, and what ActivitySim holds fixed | no |

The notes also name each setting that the import does not know (`the import does not read ...`). Only settings that change no
choice are left out without a word, such as names of tables and columns, chunks, sharrow and caches.

## 3. Finish what is left

Each row that was not converted is named under `not_imported:`, and `choicegraph lint` and `choicegraph run` fail until you write
the row and delete the key:

- in a step's spec, for a row of its spec or preprocessor: write it as a term or under `prepare:`
  ([Choice model specs](models/spec.md));
- on a table in the package's `entities.yaml`, for a row of an annotate file: write it under `derived:`.

[What the import can't convert](#what-the-import-cant-convert) lists the usual reasons. Then check the project:

```console
$ choicegraph lint OUT_DIR
```

Lint also names a file that a YAML asks for and no folder has, or that is not a table with the columns it needs. Import again
with the folder that has it (`--configs-dir`).

## 4. Point it at your data

`inputs:` in `project.yaml` names a file for each table. Put the households, persons, land use and `skims.omx` files in
`OUT_DIR/inputs/`, or leave them where they are and write `inputs_dir: FOLDER` in `OUT_DIR/local.yaml`. `choicegraph lint` then
lists the columns that the models read and the files lack.

## 5. Run it small

```console
$ choicegraph run OUT_DIR --sample 5000
```

A failed run names the file and the line. The results go to `runs/base/outputs/activitysim/`, with the same table names as
ActivitySim's.

## 6. Check that it chooses the same

(find-the-cause-of-a-difference)=
(what-it-does-not-compare)=
(what-is-left-in-activitysims-examples)=
(what-is-left-in-activitysim-s-examples)=

A project that runs may still choose otherwise than ActivitySim. Run ActivitySim 1.6 once on the same input files, with the
tables kept after every step, and give the command its output folder:

```console
$ choicegraph compare activitysim ASIM_OUTPUT OUT_DIR
```

It lists every choice that differs, and as it uses ActivitySim's own tables and random numbers, no difference is chance.
[Check that it chooses the same](import-check.md) has the settings for that run, how to read the answer,
[how to find a cause](import-check.md#find-the-cause-of-a-difference), and
[what is left in ActivitySim's examples](import-check.md#what-is-left-in-activitysims-examples).

## Which ActivitySim examples import

Each of [these ActivitySim 1.6.0 examples](activitysim-models.md) was run on the data that it ships with. Every row converts and
every step runs, as imported:

| Example | Rows |
| --- | --- |
| prototype_mtc | 4,046 |
| prototype_mtc_extended | 5,338 |
| prototype_arc | 5,320 |
| prototype_mwcog | 4,943 |
| placeholder_psrc (two zones) | 4,032 |
| production_semcog (two zones) | 5,092, without its four university models: the report names them |

The import also reads the two [telework models](extensions/activitysim/telework.md) that came after ActivitySim 1.6.

## What becomes what

| In the configs folder | In the project |
| --- | --- |
| `settings.yaml`: `input_table_list` | `inputs:` in `project.yaml` |
| `settings.yaml`: `models:` | the run order: the steps in `packages/activitysim/package.yaml` |
| a model's YAML, spec CSV and coefficients CSV | `packages/activitysim/models/<model>.yaml` and its CSV ([below](#how-a-spec-is-converted)) |
| the mode choice that a `LOGSUM_SETTINGS` names, when `models:` does not run it | its spec, which the logsums read, without a step |
| `annotate_persons.csv` and the other annotate files | derived columns in the package's `entities.yaml` |
| a model's preprocessor | that spec's `prepare:` block |
| `school_escorting.yaml` and its specs | a model for each of its three choices, and the MTC starter's steps that give the tours their escorts |
| `park_and_ride_lot_choice.yaml`, and what `tour_mode_choice.yaml` says of lots | the lot choice, its step for tours from work, the rounds at full lots, and the lots in the logsums ([park and ride](extensions/activitysim/park-and-ride.md#from-activitysims-configs)) |
| `disaggregate_accessibility.yaml` and the made-up households | the step `activitysim.disaggregate_accessibility` and its template files |
| `shadow_pricing.yaml`, with `use_shadow_pricing: True` in `settings.yaml` | a `shadow_pricing:` block in the spec of each location model ([below](#shadow-prices)) |
| `parking_location_choice.yaml` and its spec | a choice among the parking zones, with the coefficients of each segment ([below](#where-a-trip-parks)) |
| `CONSTANTS:` in a model's YAML | `constants.yaml`, read as `c.name` ([below](#constants)) |
| `output_tables:` in `settings.yaml` | `models/write_tables.yaml`: the [final tables](extensions/activitysim/final-tables.md). The report names what ActivitySim adds. A logsum is one line: `destination_logsum: logsum(trip_destination)` |
| `skim_time_periods:` | `clock` of trips, for [the app](ui-results.md#explain) |
| `write_trip_matrices.yaml` and its preprocessor | `models/trip_matrices.yaml`: the same OMX files with the same matrix names |
| (none) | `models/summaries.yaml`: the MTC starter's summaries whose columns the project has, for `choicegraph compare` |
| `summarize.csv` | not converted: write the summaries you need in `models/summaries.yaml` |

The import also sets `method: monte_carlo` in `project.yaml`, to draw as ActivitySim does. Settings that people often
add, such as `sample: 10%`, are comments at the end of that file.

## Shadow prices

Configs with `use_shadow_pricing: True` give a project that uses shadow prices from its first run, by any of ActivitySim's three
methods. The block has the settings that are not the defaults (`DAMPING_FACTOR` is `damping`):

```{raw} html
:file: _generated/showcase/asim-shadow.html
```

```{raw} html
:file: _generated/showcase/video-shadow-prices.html
```

- **What each zone should attract** (`supply:`) is, with the `simulation` method, the column that
  `school_segmentation_targets` or `workplace_segmentation_targets` names for each segment. With `ctramp` and `daysim` it is
  the size term.
- **A sample works with every method**, as the project scales the size terms to the number of choosers. ActivitySim uses `ctramp`
  and `daysim` only in a run of every household, and by default takes the size terms as they are: for its way, write
  `scale_targets: false` in the block.
- **Saved prices are not read** (`LOAD_SAVED_SHADOW_PRICES`). A run starts afresh or, with `ctramp` and `daysim`, from an earlier
  run: `--option shadow_prices=runs/NAME`.
- **What a block can't say** is in the report's notes, and the model runs without shadow prices: a segment with no column of
  targets, or `ctramp` with a size term that isn't `log(1 + size)` with a coefficient of 1.

<details>
<summary>Checked against ActivitySim</summary>

ActivitySim 1.6.0 and the imported project ran on all 5,000 households of its 25-zone example, up to 10 rounds, with
size terms scaled to the choosers in both. The table has the share of people who would have to go to another zone for every
zone to have its target. Without shadow prices it is 4 to 5% of workers and 6 to 7% of pupils and students. The draws
differ, so the people do too.

| Method | Workers: ActivitySim | Workers: choicegraph | Pupils and students: ActivitySim | Pupils and students: choicegraph |
| --- | --- | --- | --- | --- |
| `ctramp` | 4.9% | 1.5% | 4.4% | 1.4% |
| `daysim` | 3.8% | 1.1% | 3.8% | 3.0% |
| `simulation` | 1.4% | 1.3% | 1.6% | 1.9% |

With so few people `ctramp` and `daysim` do not settle in ActivitySim, which draws new random numbers in each round (unless it
chooses with explicit error terms). Here every round has the same draws, so only the prices move the choices.

</details>

[Shadow pricing](models/shadow-pricing.md) says how each method works and how to change it in `project.yaml`.

## Where a trip parks

`parking_location` sends a drive trip to a parking zone near its destination. ARC's example ships with it switched off. Switch it
on (`- parking_location` in `models:`) and it is imported as a choice among zones:

```{raw} html
:file: _generated/showcase/asim-parking.html
```

| In ActivitySim | In the project |
| --- | --- |
| a column of the spec for each segment (`mandatory_free`, `mandatory_pay`, `nonmandatory`) | one term, whose coefficient has a row for each segment: `p.Parking_Cost[parking_segment]` |
| `CHOOSER_FILTER_COLUMN_NAME: is_park_eligible` | `filter: chooser.is_park_eligible` |
| `ALTERNATIVE_FILTER_COLUMN_NAME: is_parking_zone` | `availability: alt.is_parking_zone` |
| `PROPFREE`, a column of both the trip and the zones | the parking zone's, `alt.PROPFREE`, as ActivitySim reads it |
| -1 for a trip with no parking zone in reach | `allow_zero_probs: true`: the trip's `parking_zone` is empty |
| `AUTO_MODES`, the drive modes | `modes:` of the step `parked_trip_ends` |

The trip matrices then count the car to and from its
[parking zone](extensions/activitysim/location-models.md#cars-that-park-in-the-trip-matrices), as ActivitySim's do.

Add `AUTO_MODES:`, the list of drive modes, to ARC's own file: ActivitySim 1.6 does not start without it. The import does, but
then the matrices send a drive trip to its destination, and the report says so.

## What the import can't convert

The report names each of these, with the reason:

| Left out | Why, and what to do |
| --- | --- |
| a model in a region's own Python in `extensions/` | write it as [a step of your own](models/write-your-own-step.md) |
| a keyword or an argument that the import does not read, such as `case=False` | write the row by hand |
| `&`, <code>&#124;</code> and `~` on numbers | pandas takes them bit by bit. Between flags they become `and`, `or` and `not` |
| a random draw in a mode choice (`rng.lognormal_for_df`, the wait for a taxi) with a deviation that is not 0 | a mode choice here draws no waits. Where all deviations are 0, as in ActivitySim's examples, the row takes the mean |
| `'x' in persons.columns`, when the settings do not list the table's columns (`keep_columns`) | the import can't tell. When they do, it settles the test by the columns that ActivitySim's table has at that point of the run |
| a count of all of a person's tours in an annotate file, while a later model makes more tours | the project's column would count those too: test `tour_category` or `tour_type` in the row |
| a column that a later annotate file gives again, when an earlier model or another table's column reads it | the project has one column of a name: give it another name in that file and in the specs after it |
| a type of tour that ActivitySim's examples do not have, in the alternatives file of a tour frequency model | the step that makes the tours knows the examples' types only |

### Rows to look at

These convert, but may not do what they seem to. The report's notes name them, but for the last row:

| Row | What happens |
| --- | --- |
| the number of a zone (`home_zone_id < 10`, `.isin([1, 2])`, `% 2`) | with `recode_pipeline_columns: True` ActivitySim numbers the zones itself, from 0, so the row means another zone there. The project reads your own numbers |
| `df.tour_type.shift(-1)` | reads the next row of ActivitySim's table, here too: in the preprocessor of the mandatory tours the person's next tour, if there is one, but in a tour scheduling spec the same tour |
| a destination choice with no `LOGSUM_SETTINGS`, or a blank one | a row that reads a logsum reads 0, as in ActivitySim |
| a `#` outside quotes | ends its row, as in ActivitySim. The notes name the lines where that leaves out cells. A row with a note in quotes that starts with `#` counts |
| an empty Expression | the row is left out, as in ActivitySim. The notes name it if it has a coefficient |
| a column of your data that could hold fractions, whole numbers or flags | the import looks in the data folder next to the configs and does as pandas does. Without the file, it takes the column for a flag beside `&`, <code>&#124;</code> and `~` and for a number beside `+`, and everywhere if some row compares it with a number other than 0 or 1 |

ActivitySim also keeps some numbers [in fewer bits](import-check.md#numbers-in-fewer-bits), such as the hours of a tour in
`(df.duration ** 2) / 100`, so the two can choose differently there.

<details>
<summary>Rows that work as they do in ActivitySim</summary>

The names in annotate files and preprocessors are rewritten in choicegraph's:

| ActivitySim expression | choicegraph |
| --- | --- |
| `persons.age` | `age` |
| a household's persons | `members` |
| `other_than(...)` | a household count |
| `reindex(land_use.area_type, persons.workplace_zone_id)` | `workplace_zone_id.area_type` |

- **The size of a destination** (`size_term`, or `size_terms.get(...)` in trip destination) becomes the sum of land use columns
  that `destination_choice_size_terms.csv` gives, with the row's own coefficient. A zone with no size is not available.
- **Blanks** are made and filled where pandas does it: `fillna(0)`, a `map` with no value for a key, `pd.cut` outside its bins, a
  person whose household has no row in a `groupby`. A comparison with a blank is false, and `!=` is true, in a -999 row too. The
  import does this for the columns that may be blank: those that a row tests or fills (`.isna()`, `.fillna(0)`), those with an
  empty cell in the data file, and those made from one of them. The notes name the data files that it did not find.
- **A yes or no that a model gives its choosers only** (`work_from_home`, `free_parking_at_work`) is false for everyone else
  once the model has run. In configs without the model, a column of your data with such a name is read as it is.
- **A division of whole numbers by 0** (`df.cars // df.workers`, `%`) is infinite or a blank in a row that starts with `@` or
  makes a column, and 0 in the other rows of a spec. A utility that comes out infinite or blank stops the run.
- **`persons.age` and `age`** are two things in a file that makes columns: `persons.age` (or `df.age`) is the column from before
  the file, and `age` is what the file gave. Where a row reads the earlier one, the project keeps it under another name
  (`age_input`, `own_age`).
- **`'x' in persons.columns`** is false for a column that a later model makes. In a tour mode choice it depends on who asks: a
  tour has a `tour_type` and hours, a person who weighs up a workplace has not.
- **A random draw in an annotate file** becomes a column that the project draws, such as the value of time.

</details>

## How a spec is converted

Each row of ActivitySim's spec sheet becomes one term, and its cells become one row of the coefficients CSV:

```yaml
utilities:
  - p.coef_drivers_2[alt] * (chooser.num_drivers == 2)
  - p.coef_asc[alt]                    # coef_cars1_asc, coef_cars2_asc ... in one parameter
```

The cells fill the alternatives' columns. A row that names one coefficient for every alternative reads it without `[alt]` and
fills the CSV's `value`.

**A coefficient that the sheet repeats is copied into each cell**, so if you change one by hand, change its copies too.
`<model>.parameters.yaml` beside each spec says which cells are one number, and [`choicegraph estimate`](estimation.md) reads it
to fit the coefficients to a survey:

- `parameters:` has an entry for each ActivitySim coefficient, under its ActivitySim name. Its `rows:` are the cells it fills, and
  `group: one` makes them one number. Each weight of `destination_choice_size_terms.csv` has an entry too, by segment and column.
- `fixed:` lists the cells that ActivitySim holds (`constrain` is `T`), the numbers that its spec writes, and the zeros of the
  size terms. A model whose spec has only numbers has no free coefficient. To fit some, name them under `parameters:` in
  estimation.yaml, which takes the place of the file.

<details>
<summary>Models that share a file, and samples of zones</summary>

**Two models that read the same files** in ActivitySim (joint and non-mandatory tour destination) each get a copy, and the report
names them. To keep a coefficient one number in an estimation, list both models in estimation.yaml and name both in one entry
of `parameters:`. That takes the place of both models' files, so name every other coefficient to fit there too.

**A coefficient in a segment's own coefficients file** is a coefficient of that file, not one number with the others of its name.

**A model that draws a sample of zones** draws it by [its own spec without the logsum](models/spec.md#sampling-alternatives), if
ActivitySim's `SAMPLE_SPEC` has the same terms and values. Rows that it lacks are named under `leave_out:`. If that sheet
has a term or a value of its own, it becomes a second spec and CSV, `<model>_sample`, which an estimation leaves as it is.
The report says which.

</details>

## Constants

A number in a model YAML's `CONSTANTS` (`costPerMile`) becomes an entry of `OUT_DIR/constants.yaml` and is read as
`c.costPerMile` in the specs, so a fuel cost is one number to change.

- One entry serves every model that gives the name the same value.
- Where two models disagree (MTC's `walkThresh` is 1.5 for tour mode choice and 1.0 for trip mode choice), each gets
  `<name>_<model yaml>`.
- A table of numbers is read as `c.name[column]` when a spec indexes it by a column.
- A list keeps its name where a row asks `isin` or `in`: `tour_mode.isin(TRANSIT_MODES)` becomes
  `tour_mode in c.TRANSIT_MODES`. This holds for the lists of a model YAML and of the folder's `constants.yaml`
  (`HHT_FAMILY`).

<details>
<summary>What stays a plain value in the specs</summary>

- the numbers of the configs folder's own `constants.yaml` (`PTYPE_FULL` and other codes),
- a list that no row asks with `isin` or `in`,
- text, and tables of whole numbers named `*_MAP` (a mode name to its code),
- a table indexed by a computed value,
- a table in a row that gives a value to the keys it lacks (`df.area_type.map(WAIT).fillna(0)`), or asks for them (`.notna()`),
- a number the accessibility step reads (that step does not read `constants.yaml` yet),
- a number a spec only compares with `==`, `!=` or `in` (`ID_SAN_FRANCISCO`).

The report's Constants section lists what was made, renamed and left as plain values.

</details>

```{toctree}
:hidden:

import-check
```
