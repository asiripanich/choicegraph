# Import your ActivitySim configs

**One command turns an ActivitySim configs folder into a choicegraph project.** It converts the settings, the
specs, the coefficients, the annotate files and the preprocessors, and writes a report of anything it could
not convert. Most of the work after that is reading the report.

```{raw} html
:file: _generated/showcase/video-import.html
```

```console
$ choicegraph import activitysim configs myproject
made myproject: 31 steps; 0 rows not converted, 0 models not imported; see myproject/import_report.md
```

That line is from prototype_mtc's configs, where every one of its 4,046 spec and preprocessor rows converts.

```{raw} html
:file: _generated/showcase/asim-import.html
```

## Which ActivitySim examples import

Each ActivitySim 1.6.0 example below was imported and run on the data that ActivitySim ships with it.

| Example | Rows converted | Runs every step |
| --- | --- | --- |
| prototype_mtc | 4,046 of 4,046 | yes, as imported |
| placeholder_psrc (two zones) | 4,032 of 4,032 | yes, as imported |
| prototype_arc | 5,320 of 5,320 | yes, as imported |
| prototype_mwcog | 4,943 of 4,943 | yes, as imported |
| prototype_mtc_extended | 5,338 of 5,338 | yes, as imported |
| production_semcog (two zones) | 5,092 of 5,092 | yes, as imported, without its four university models: the report names them |

Where `network_los.yaml` names the skims by a pattern (`skims*.omx`), the import looks for the files in the `data`
folder next to the configs. If yours are elsewhere, name them under `skims:` in `project.yaml`.

A model written in a region's own Python in `extensions/` is not imported.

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
| `output_tables:` in `settings.yaml` | `models/write_tables.yaml`: the [final tables](extensions/activitysim/final-tables.md) |
| `write_trip_matrices.yaml` and its preprocessor | `models/trip_matrices.yaml`: the same OMX files with the same matrix names |
| (none) | `models/summaries.yaml`: the MTC starter's summaries whose columns the project has, for `choicegraph compare` |
| `summarize.csv` | not converted: write the summaries you need in `models/summaries.yaml` |

The import also sets `method: monte_carlo` in `project.yaml`, so that the project draws its choices as
ActivitySim does. The end of that file lists, as comments, a few settings that people often add, such as `sample: 10%`.

## Shadow prices

```{raw} html
:file: _generated/showcase/video-shadow-prices.html
```

Configs with `use_shadow_pricing: True` give a project that uses shadow prices from its first run. The three methods of
ActivitySim are all here, and the block has the settings that its method reads, by their names in lower case:

```{raw} html
:file: _generated/showcase/asim-shadow.html
```

- **What each zone should attract** (`supply:`) is the column that `school_segmentation_targets` or
  `workplace_segmentation_targets` names for each segment with the `simulation` method, and the size term with `ctramp` and
  `daysim`.
- **A sample works with every method.** ActivitySim uses `ctramp` and `daysim` only in a run of every household, and by
  default compares the choosers with the size terms as they are. The project scales the size terms to the number of
  choosers. For ActivitySim's way, write `scale_targets: false` in the block.
- **Saved prices are not read.** ActivitySim starts from a file of its data folder if there is one
  (`LOAD_SAVED_SHADOW_PRICES`). Here a run starts afresh, or from an earlier run with
  `--option shadow_prices=runs/NAME` (`ctramp` and `daysim`).
- **What a block can't say** is a line of the report's notes, and the model runs without shadow prices: a segment with no
  column of targets, or `ctramp` with a size term that isn't `log(1 + size)` with a coefficient of 1.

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

`parking_location` sends a drive trip to a parking zone near its destination. ARC's example ships with it switched off.
Switch it on (`- parking_location` in `models:`) and it is imported as a choice among zones:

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

The trip matrices then count the car to and from its [parking zone](extensions/activitysim/location-models.md#cars-that-park-in-the-trip-matrices),
as ActivitySim's do.

ActivitySim 1.6 does not start with ARC's own file: add `AUTO_MODES:` to it, the list of its drive modes. The import takes the file without it,
but then the matrices send a drive trip to its destination, and the report says so.

## 1. Import

```console
$ choicegraph import activitysim CONFIGS_DIR OUT_DIR [--configs-dir MORE ...] [--name NAME]
```

`CONFIGS_DIR` is the first of `activitysim run`'s `-c` folders. `--configs-dir` adds the later ones, and a file
comes from the first folder that has it, as in ActivitySim. A YAML with `inherit_settings: True` also takes the
keys that it does not set from the file of that name in the folders after it.

The import takes seconds and copies no data. `OUT_DIR` is a new folder: the import refuses one that holds
files, so it never writes over an edit. Put the folder under Git before you edit it.

## 2. Read the report

`OUT_DIR/import_report.md` opens with the count of rows converted and models not imported. Its sections:

| Section | What it tells you | Work for you? |
| --- | --- | --- |
| Models | each ActivitySim model, the step it became, and its rows; a model of `models:` that has no step here, or is not converted yet | yes, for a model marked `not imported` |
| Rows not converted | each row the import could not convert, with the reason, and a nest coefficient at the top that is not 1 (only when there are some) | yes |
| What a run writes | the tables and matrices a run writes, and what was left out and why | check it |
| Constants | the names made into `c.name`, renamed, or left as plain values | no |
| Shared and fixed coefficients | how many coefficients each model has, over how many cells, what ActivitySim holds, and which models read the same files there ([below](#how-a-spec-is-converted)) | no |
| Notes | settings the import changed or does not read, such as `households_sample_size` (use `--sample N`) and `FAILFIX: drop_and_cleanup`, how the project's [shadow prices](#shadow-prices) differ, and rows that convert but may not do what they seem to | read it before the first run |
| Unavailable (-999) made availability | -999 terms that became `availability:` rules | only if a -999 was a calibrated value |

A setting in the YAML of a model, or in `network_los.yaml`, that the import did not ask for is in the notes: `the import
does not read ...`. It passes over in silence only the settings that change no choice, as far as it knows them: the
names of tables and columns, how ActivitySim runs the model (chunks, sharrow, caches), and a value that is what the
project does anyway.

## 3. Finish what is left

Each row that was not converted is named under `not_imported:`, and `choicegraph lint` and `choicegraph run`
fail until you write it and delete the key:

- in a step's spec, for a row of its spec or preprocessor: write it as a term or under `prepare:`
  ([Choice model specs](models/spec.md));
- on a table in the package's `entities.yaml`, for a row of an annotate file: write it under `derived:`.

Then check the project:

```console
$ choicegraph lint OUT_DIR
```

A file that a YAML names and no folder has, or that is not a table with the columns it needs, is named there too.
Import again with the folder that has it (`--configs-dir`).

Some of ActivitySim's ways to write a row need care:

- **The size of a destination** (`size_term`, or `size_terms.get(...)` in trip destination) becomes the sum of land
  use columns that `destination_choice_size_terms.csv` gives, with the row's own coefficient. A zone with no size
  is not available.
- **A destination choice with no `LOGSUM_SETTINGS`**, or a blank one, has no `logsums:`, and a row that reads a logsum reads
  0, as in ActivitySim. The notes name it.
- **Blanks** are made and filled where pandas does it: `fillna(0)`, a `map` with no value for a key, `pd.cut`
  outside its bins, a person whose household has no row in a `groupby`. A comparison with a blank is false, as
  in pandas, and `!=` is true. The import does this for the columns that may be blank: those that a row of the configs
  tests or fills (`.isna()`, `.fillna(0)`), those with an empty cell in the data file, and those that a row makes from one
  of them, such as a row of a mode choice's preprocessor. It does so in a -999 row too. It looks for the data files in the
  `data` folder next to the configs, and the notes of the report name those that are not there.
- **A yes or no that a model gives its choosers only** (`work_from_home`, `free_parking_at_work`) is false in ActivitySim for
  everyone else, and a blank here. A row of a spec, also a -999 row, and of a mode choice's preprocessor reads that blank
  as false. An annotate file and the preprocessor of another model keep it, so `persons.work_from_home == False` is false for
  someone who was not asked: write `persons.work_from_home.fillna(False) == False` there. In configs without the model, a
  column of your data with such a name is read as it is.
- **A division of whole numbers by 0** (`df.cars // df.workers`, `%`) is infinite or a blank in a row that starts with
  `@` or makes a column, and 0 in the other rows of a spec, as in ActivitySim. A utility that comes out infinite or
  blank stops the run, here too.
- **`persons.age` and `age`** are two things in a file that makes columns: `persons.age` (or `df.age`) is the
  column from before the file, also after a row of the file gave `age` again, and a plain `age` is what the file gave.
  The project keeps the earlier one under another name (`age_input`, `own_age`) where a row reads it.
- **`'x' in persons.columns`** is settled when you import, by the columns that ActivitySim's table has at that point of
  the run. So it is false for a column that a later model makes, and in a tour mode choice it depends on who asks: a tour
  has a `tour_type` and hours, a person who weighs up a workplace has not. When the settings do not list a table's columns
  (`keep_columns`), the import cannot tell and leaves the row out.
- **A random draw in a mode choice** (`rng.lognormal_for_df`, the wait for a taxi) is its mean where all the deviations
  are 0, as in ActivitySim's examples. With another deviation the row is left out: a mode choice here draws no waits. In
  an annotate file a draw becomes a column that the project draws, such as the value of time.
- **The number of a zone in a row** (`home_zone_id < 10`, `.isin([1, 2])`, `% 2`) is another zone's in ActivitySim when the
  settings have `recode_pipeline_columns: True`: it then numbers the zones itself, from 0. The project reads your own
  numbers, and the notes name each such row.
- **Numbers that outgrow their type.** ActivitySim keeps the hours of a tour in 8 bits, which hold -128 to 127, so
  `(df.duration ** 2) / 100` in a tour scheduling spec is wrong there from 12 hours on. The project works out the right
  number, so the two choose differently. The notes name a row that asks for 8 bits itself (`.astype(np.int8) * 5`).
- **Numbers with fewer digits.** ActivitySim keeps the logarithm of a column of small whole numbers, such as ARC's
  `np.log1p(time_window_overlap_adult)`, in 16 bits: 2.83398 for the logarithm of 17, which is 2.83321. It adds skims in 32
  bits. choicegraph works with 64, so a choice can differ now and then, where the random number is within a thousandth of the
  edge, or where a sum of skims comes out exactly at a limit of the row (a detour of 2.00 miles, and `< 2`).
- **`df.tour_type.shift(-1)`** is the next row of ActivitySim's table, whoever's it is. In the preprocessor of
  the mandatory tours that is the person's next tour, when the person has one, and the project reads it so. In a tour scheduling
  spec the table has a row for each start and end of a tour, so the next row is the same tour's: the row reads the
  tour's own type there, in ActivitySim and in the project, which is probably not what its author meant. The notes name both.
- **A row with an empty Expression** is left out, as in ActivitySim, and the notes name it if it has a coefficient.
- **`&`, `|` and `~` on numbers**, which pandas takes bit by bit, are refused and reported. Between flags they
  are `and`, `or` and `not`.
- **A column of your data** can be numbers or flags, and the configs do not say which. The import takes it for
  a flag beside `&`, `|` and `~` and for a number beside `+`, and `.astype(int)` leaves it as it is, for a
  column of whole numbers. A column that some row compares with a number other than 0 or 1 is a number
  everywhere. Look at such a row if your column is another kind: two columns of true and false that a row adds
  up are `or` in pandas.
- **A `#` outside quotes** ends its row, as ActivitySim reads the files. The report's notes name the lines where
  that leaves out cells, and a row with a note in quotes that starts with `#` counts.
- **A keyword or an argument that the import does not read**, such as `case=False`, leaves the row out: the
  report's reason names it.
- **A count of all of a person's tours** in an annotate file is left out while a later model makes more tours,
  because the project's column would count those too. Test `tour_category` or `tour_type` in the row.
- **A column that a later annotate file gives again** is left out there when a model that runs before that file, or a
  column of another table, reads it: the project has one column of a name, and they would read the later value. Give it
  another name in that file and in the specs after it.
- **A type of tour that ActivitySim's examples do not have**, in the alternatives file of a tour frequency model,
  is reported and not made: the step that makes the tours knows the examples' types only.

The import reads ActivitySim 1.6, and the two [telework models](extensions/activitysim/telework.md) that came after it
([which examples import](#which-activitysim-examples-import)).
[Coverage](extensions/activitysim/coverage.md) lists every ActivitySim step and how it runs here.

## 4. Point it at your data

`inputs:` in `project.yaml` names a file for each table. Put the households, persons, land use and
`skims.omx` files in `OUT_DIR/inputs/`, or leave them where they are and write `inputs_dir: FOLDER` in
`OUT_DIR/local.yaml`. `choicegraph lint` then lists the columns the models read that the files lack.

## 5. Run it small

```console
$ choicegraph run OUT_DIR --sample 5000
```

A failed run names the file and the line. The results go to `runs/base/outputs/activitysim/`, with the same
table names as ActivitySim's.

## 6. Check that it chooses the same

**`choicegraph compare activitysim` lists every choice your project makes that ActivitySim did not.** It reads the
output folder of one finished ActivitySim run. For each ActivitySim step it takes ActivitySim's own tables from just
before that step, runs your project's step on them with the random numbers ActivitySim drew, and compares the choices and
the columns that the step changed. So no difference is chance, and one in an early model does not spread to the models
after it. It needs neither ActivitySim nor pandas.

```{raw} html
:file: _generated/showcase/video-switching.html
```

```{raw} html
:file: _generated/showcase/asim-compare.html
```

Run ActivitySim 1.6 once with these lines in the `settings.yaml` of its first configs folder. A few thousand households
are enough for most models:

```yaml
households_sample_size: 5000
checkpoints: True             # keep the tables after every step
checkpoint_format: parquet
multiprocess: False
use_shadow_pricing: False
use_explicit_error_terms: False
```

Then give the command its output folder and your project, which must read the same input files:

```console
$ choicegraph compare activitysim ASIM_OUTPUT OUT_DIR
24 of 25 models choose what ActivitySim chose, for 200 households.
1 of ActivitySim's 27 models was not compared, for the reasons below.
All 161 columns that both sides have hold the same values.
What differs comes from faults of ActivitySim's own, named below: nothing to correct in what was compared.

model                          choices  differ  logsums off by
school_location                     55       0           4e-07
workplace_location                 158       0           1e-07
auto_ownership_simulate            200       0
...
stop_frequency                     380       4                  first: tour 171019444, 2out_1in in ActivitySim (we give it 0.0044), 2out_0in here
                                                                4 of these: ActivitySim counts the shopping and maintenance tours of the household whose number is the person's
...
Few choices to go by, compare more households to be sure of: school_location (55), joint_tour_frequency (68), ...

Differ: stop_frequency (4 of 380)

Not compared:
  trip_purpose_and_destination: nobody had this choice to make in the run
  how many chose in each model, whether several processes shared the run, whether it chose with explicit error terms, whether it used shadow prices: only the run's activitysim.log says it, and ASIM_OUTPUT has none that does
  write_trip_matrices, summarize: it writes files, which this command does not read

All differences: compare-activitysim/differences.csv
```

That is prototype_mtc's import on the 200 households of the test data (the table is shortened), whose ActivitySim run is
kept without its log. The first lines are the answer: how many models make all of ActivitySim's choices, how many of
ActivitySim's models were not compared, how many columns (of the input files, the annotate files and the preprocessors)
hold the same values, and whether there is something to look into. Then comes a line per model, what differs, and what was
not compared and why.

The exit code says whether something is left for you to do:

| exit code | meaning |
| --- | --- |
| 0 | nothing: all that was compared is the same, but for rounding and faults of ActivitySim's own that the command recognises. Read "Not compared", as what is named there was not checked |
| 1 | there is something to look into: a choice, a logsum or a column that differs, a choice that others had to make, a model that your project lacks or that could not run, a step of your own that changes what ActivitySim's models left or what a compared model reads, or steps in another order |
| 2 | the two cannot be compared, and the message says why: such as a run without the tables of every step, or persons or zones that only one side has |

**The same choices prove little for a model with few choices.** A wrong coefficient moves a few choices in a hundred,
so a model with 41 choices often makes all of them right with a wrong sign in its spec. Look at the `choices` column:
the report names the models with fewer than 100. Joint tours are the usual ones. Run ActivitySim on more households, all of
them if need be, before you rely on those. In the same way, a wrong column that your project alone has shows only once it
changes a choice.

`compare-activitysim/differences.csv` has a row for each differing choice: both choices, the probability your project
gives each, the random number, and how far that number lies from the edge of ActivitySim's choice. A small distance is a
small difference in a utility. A choice that one side alone made has nothing on the other side. `columns.csv` has the
values that differ in a column. Both name ActivitySim's own fault where the command recognises one.

A comparison takes far less than the ActivitySim run it reads. With 10,000 households of the whole MTC region (1,454
zones) the MTC starter's 28 models took under a minute and 3.5 GB on four cores, against ActivitySim's 5.9 minutes and
8.4 GB. The first one also compiles the project's kernels and converts its skims.

### Find the cause of a difference

Take the first model that differs, and correct the columns that differ before the models that read them:

```console
$ choicegraph compare activitysim ASIM_OUTPUT OUT_DIR --model stop_frequency
```

`--model` compares that model alone and prints the terms of your project's utilities for the first three choices that
differ. To see ActivitySim's side of one, run it again with `trace_hh_id:` set to the `household` in
`differences.csv`, and compare the terms one by one.

| What the report says | What it usually means |
| --- | --- |
| a model differs in many choices | a coefficient, a rule of availability or a term of its spec is not ActivitySim's |
| only a model's logsums differ, or its choices and logsums both | the mode choice spec it reads, or what the model gives it (`logsum_inputs:`), such as the period |
| `Differ and read the logsums of ...` | the fault is in the model whose logsums they read: correct that one first |
| `N persons had this choice to make in ActivitySim, as its log says, and M here`, or `N of these had a choice in ActivitySim and none here`, or the reverse | who makes the choice: the model's `filter:` |
| `pay or no choice in ActivitySim` | fewer had the choice to make in ActivitySim, whose table holds the same for one who chose to pay and for one who had nothing to choose: look at the `filter:` first |
| a column differs | its row of an annotate file; the models after it are compared with ActivitySim's values, so it is counted once |
| `persons.household`, `households.home_zone_id` or another link differs | the input files, or the column of them that your project reads |
| `To look into, as the project keeps them from being compared` | your project has no step for a model that ActivitySim ran, or a step of its own that changes ActivitySim's columns or what a compared model reads; the line says which |
| `Run in another order than ActivitySim's` | the order of the steps in the package's `package.yaml`: a model then reads columns before they are worked out, or after a later step changed them |
| `N of these: ActivitySim ...` | a fault of ActivitySim's own that the command recognises; nothing to correct in your project |
| `N more by rounding` | nothing: the random number lies within a millionth of the edge between two alternatives |
| rows made by one side alone | the step makes other tours or trips, so look at the choice that makes them |
| nearly every choice differs | ActivitySim's run had an `rng_base_seed`: give it with `--base-seed`. Or it chose with explicit error terms, and its log, which says so, is not there |

### What it does not compare

The report lists each of these under "Not compared", so that nothing is passed over in silence:

- **Location models with shadow prices.** Run ActivitySim with `use_shadow_pricing: False` to compare them; the other
  models are compared either way.
- **Destinations sampled among two-zone small zones** (PSRC, SEMCOG, SANDAG). ActivitySim draws a sample of large zones and then
  a small zone in each, choicegraph draws small zones at once, so the samples hold other zones. Who has a destination to
  choose is compared.
- **A model that nobody in the run had to choose in**, and disaggregate accessibilities, which ActivitySim works out on
  made-up households.
- **A step that only your project has**, where it changes no column that ActivitySim has, none that such a column is worked
  out from, and none that a compared model reads.
- **Files**, such as trip matrices and summaries: only the tables are read.
- **Choices that a later part of the same step replaces.** School escorting sets the stops and the modes of its tours after
  they were drawn, and ActivitySim's tables keep the last value only. The model's line says how many.
- **A mode choice with too few choices** to tell how many random numbers ActivitySim drew before it. Who chooses is
  compared.
- **What only `activitysim.log` says**, if the output folder has no log: how many chose in each model, and whether the run
  had several processes, explicit error terms, shadow prices or matched modes of children and drivers. The tables hold the
  same for a person who chose to pay for parking and for one who had nothing to choose, so only the log's number shows that
  your project left the first one out. The same goes for those who chose not to work from home, no joint tours or no other
  tours. ActivitySim logs no number for `trip_scheduling_choice`, whose table holds the same for a tour that got no time
  for its stops and for one without stops.
- **Columns that only number rows**, and a workplace that ActivitySim's `work_from_home` empties and your project keeps: the
  value from before is compared, and the line says for how many persons.

For these, compare counts over several seeds of whole runs: a gap that stays over every seed is a real difference.

A run made with several processes, without the tables of every step, or with explicit error terms is refused, and the
message says which setting to change. ActivitySim's log says the first and the last, so keep it in the output folder.

### What is left in ActivitySim's examples

The examples were imported and compared with ActivitySim 1.6.0 on 2,000 households each (prototype_mtc_extended on
5,000, production_semcog on 3,000), and the MTC starter with ActivitySim on 10,000 households of the whole region:

```{raw} html
:file: _generated/showcase/asim-compare-examples.html
```

| Example | Models that choose the same | What differs, all by faults of ActivitySim's |
| --- | --- | --- |
| prototype_mtc | 24 of 25 | `stop_frequency`, 39 of 3,970 choices |
| prototype_mtc_extended | 26 of 28 | `stop_frequency`, 108 of 9,303; `trip_mode_choice`, 97 of 26,998; and 5 of 202 columns of escort tours and trips |
| prototype_arc | 25 of 26 | `stop_frequency`, 82 of 6,388 |
| prototype_mwcog | 27 of 29 | `stop_frequency`, 34 of 3,397; `non_mandatory_tour_scheduling`, 2 of 1,409 |
| placeholder_psrc | 18 of 19 | `stop_frequency`, 75 of 5,890 |
| production_semcog | 22 of 23 | `stop_frequency`, 124 of 7,025 |
| the MTC starter | 23 of 28 | 1,910 choices of four models, 1,876 of them in `trip_mode_choice`; the same 5 of 192 columns; and no fault of ActivitySim's, one logsum of 15,174 in `non_mandatory_tour_destination` that is 0.007 off, as a random number of its sample lies on the edge between two zones |

prototype_arc was compared once more with `parking_location` switched on, for 1,000 households and with made-up parking zones, as the
example has none: all 4,207 trips that park do so in the same zone, and the 172 that ActivitySim gives no zone get none here. On the same
trips its 70 trip matrices are the same too, but for the evening's: ARC's preprocessor tests the hours with `|` where the evening
does not run over midnight, so in ActivitySim they hold the trips of the whole day. The project's hold the evening's.

The six destination models of placeholder_psrc and production_semcog are sampled among two-zone small zones and not
compared. ActivitySim ran production_semcog without its four university models. `trip_purpose_and_destination` was compared
in none, as nobody had this choice, and neither were the disaggregate accessibilities of prototype_mtc_extended. The
command ends with 0 for each example, and with 1 for the starter because of its logsum.

The faults of ActivitySim 1.6 that the command recognises, each written beside the choices or the column it changes. It
names one only where the run shows it: your project makes ActivitySim's choice once it has the same fault, or ActivitySim's
value is the one that the fault gives and your project's is the right one:

- `stop_frequency` looks up a household's shopping and maintenance tours by the person's number
  ([issue 429](https://github.com/asiripanich/choicegraph/issues/429)).
- `trip_mode_choice` is to give the children in a car the mode of their driver, and never does. The driver gets the mode
  drawn for the last child whose trip comes after the driver's in the trips table. Where the driver's trip comes last,
  everyone keeps their own. The command names this one only if the log says that ActivitySim matched the modes
  (`FORCE_ESCORTEE_CHAUFFEUR_MODE_MATCH`) and the tables show it.
- `trip_scheduling` holds a trip back that found no hour to the last trip out when it tries again, but only as long as some
  tour of the run has a trip out left to place. So another household decides its hour.
- `joint_tour_frequency`, `non_mandatory_tour_frequency` and the other models that read a person's free hours take the
  hours a tour had before school escorting moved it for busy still.
- `non_mandatory_tour_scheduling` multiplies a count of tours by an hour in 8 bits, where 8 times 16 is -128. It
  concerns a person with six or more escort tours, or with three or more tours where the day has 48 periods.
- `school_escorting` leaves a tour that it moved its old `duration`, gives a tour that picks several children up the last
  school as its `destination`, not the first, and gives an escorted university student's trips the purpose school. The
  `origin` of an escorted child's first trip home is home, until `trip_destination` puts it right.

[Coverage](extensions/activitysim/coverage.md) lists the other known differences.

## How a spec is converted

ActivitySim writes most choice models as a sheet: one row per variable, one column per alternative, and in each
cell the name of that alternative's coefficient. Each row of the sheet becomes one term, and its cells one row
of the coefficients CSV:

```yaml
utilities:
  - p.coef_drivers_2[alt] * (chooser.num_drivers == 2)
  - p.coef_asc[alt]                    # coef_cars1_asc, coef_cars2_asc ... in one parameter
```

A row whose cells all name one coefficient, in every alternative, reads it without `[alt]` and fills `value`.
Otherwise the cells fill the alternatives' columns. A coefficient that the sheet repeats across alternatives or
rows is then copied into each cell, so the CSV alone cannot say which cells are one number, and changing one
leaves the copies as they were.

The import therefore writes `<model>.parameters.yaml` beside each spec, which
[`choicegraph estimate`](estimation.md) reads to fit the coefficients to a survey:

- `parameters:` has an entry for each ActivitySim coefficient, under its ActivitySim name. Its `rows:` are the
  cells it fills, and `group: one` makes them one number.
- `fixed:` lists the cells ActivitySim holds (`constrain` is `T`) and the numbers its spec writes.
  A model whose spec has only numbers has no free coefficient. To fit some, name them under `parameters:` in
  estimation.yaml, which takes the place of the file.
- The weights of `destination_choice_size_terms.csv` are entries too, one for each segment and column. Its zeros
  are under `fixed:`.

Two models that read the same spec and coefficients in ActivitySim (joint and non-mandatory tour destination) each get a
copy, and the report names them. To keep a coefficient one number, list both models in estimation.yaml and name both in one
entry of `parameters:`. That takes the place of both models' files, so name every other coefficient to fit there too.

A coefficient in a segment's own coefficients file is a coefficient of that file. The import checks that each
pattern picks exactly its cells, and the report lists how many coefficients and cells each model has.

A model that first draws a sample of zones draws it by [its own spec without the logsum](models/spec.md#sampling-alternatives),
as long as ActivitySim's `SAMPLE_SPEC` has the same terms with the same values; rows that the sample lacks are named under
`leave_out:`. Where that sheet has a term or a value of its own, it becomes a second spec and CSV, `<model>_sample`, so a
coefficient that both sheets name can have another value in each. An estimation fits the model's own CSV and leaves the sample's.
The report's note on the model says which.

For one spec on its own, `benchmarks/activitysim/scripts/asim_spec.py` does the same conversion.

<details>
<summary>How annotate files and preprocessors are converted</summary>

The annotate files and each model's preprocessor become derived columns of the entity and `prepare:` blocks of
the spec. Their expressions are rewritten in choicegraph's names:

| ActivitySim expression | choicegraph |
| --- | --- |
| `persons.age` | `age` |
| a household's persons | `members` |
| `other_than(...)` | a household count |
| `reindex(land_use.area_type, persons.workplace_zone_id)` | `workplace_zone_id.area_type` |

</details>

## Constants

A number in a model YAML's `CONSTANTS` (`costPerMile`) becomes an entry of `OUT_DIR/constants.yaml` and is read
as `c.costPerMile` in the specs, so a fuel cost is one number to change.

- One entry serves every model that gives the name the same value.
- Where two models disagree (MTC's `walkThresh` is 1.5 for tour mode choice and 1.0 for trip mode choice), each
  gets `<name>_<model yaml>`.
- A table of numbers is read as `c.name[column]` when a spec indexes it by a column.

<details>
<summary>What stays a plain value in the specs</summary>

- the configs folder's own `constants.yaml` (`PTYPE_FULL` and other codes),
- lists, text, and tables of whole numbers named `*_MAP` (a mode name to its code),
- a table indexed by a computed value,
- a table in a row that gives a value to the keys it lacks (`df.area_type.map(WAIT).fillna(0)`), or asks for them (`.notna()`),
- a number the accessibility step reads (that step does not read `constants.yaml` yet),
- a constant a spec only compares with `==`, `!=` or `in` (`ID_SAN_FRANCISCO`).

The report's Constants section lists what was made, renamed and left as plain values.

</details>
