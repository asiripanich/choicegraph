<!-- Copied from docs/import-activitysim.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Import your ActivitySim configs

**One command turns an ActivitySim configs folder into a choicegraph project.** It converts the settings, the
specs, the coefficients, the annotate files and the preprocessors, and writes a report of anything it could
not convert. Most of the work after that is reading the report.


```console
$ choicegraph import activitysim configs myproject
made myproject: 31 steps; 0 rows not converted, 0 models not imported; see myproject/import_report.md
```

That line is from prototype_mtc's configs, where every one of its 4,037 spec and preprocessor rows converts.

## Which ActivitySim examples import

Each ActivitySim 1.6.0 example below was imported, and the first four were run on the data that ActivitySim ships
with them.

| Example | Rows converted | Runs every step |
| --- | --- | --- |
| prototype_mtc | 4,037 of 4,037 | yes, as imported |
| placeholder_psrc (two zones) | 4,022 of 4,022 | yes, as imported |
| prototype_arc | 5,257 of 5,257 | after two edits that the report names: the skims file under `skims:` in `project.yaml`, and a column `auto_ownership` of 0 in `households.csv` |
| prototype_mwcog | 4,890 of 4,890 | after two edits that the report names: the skims file, and a `rename` line for a column the persons file lacks |
| prototype_mtc_extended | 4,416 of 4,475 | not yet: school escorting and disaggregate accessibility run here (the MTC starter has them), but the import does not add them; 59 rows of vehicle type, vehicle allocation, mode choice and scheduling are left to write |
| production_semcog | 4,773 of 4,779 | not as imported: 6 rows are left to write (text methods on NAICS codes, two `other_than` rows), and its data needs edits; its four university models and `input_checker` are not imported |

A model written in a region's own Python in `extensions/` is not imported, and three-zone transit (TVPB) is not
supported.

## What becomes what

| In the configs folder | In the project |
| --- | --- |
| `settings.yaml`: `input_table_list` | `inputs:` in `project.yaml` |
| `settings.yaml`: `models:` | the run order: the steps in `packages/activitysim/package.yaml` |
| a model's YAML, spec CSV and coefficients CSV | `packages/activitysim/models/<model>.yaml` and its CSV ([below](#how-a-spec-is-converted)) |
| `annotate_persons.csv` and the other annotate files | derived columns in the package's `entities.yaml` |
| a model's preprocessor | that spec's `prepare:` block |
| `CONSTANTS:` in a model's YAML | `constants.yaml`, read as `c.name` ([below](#constants)) |
| `output_tables:` in `settings.yaml` | `models/write_tables.yaml`: the [final tables](final-tables.md) |
| `write_trip_matrices.yaml` and its preprocessor | `models/trip_matrices.yaml`: the same OMX files with the same matrix names |
| (none) | `models/summaries.yaml`: the MTC starter's summaries whose columns the project has, for `choicegraph compare` |
| `summarize.csv` | not converted: write the summaries you need in `models/summaries.yaml` |

The import also sets `method: monte_carlo` in `project.yaml`, so that the project draws its choices as
ActivitySim does.

## 1. Import

```console
$ choicegraph import activitysim CONFIGS_DIR OUT_DIR [--configs-dir MORE ...] [--name NAME]
```

`CONFIGS_DIR` is the first of `activitysim run`'s `-c` folders. `--configs-dir` adds the later ones, and a file
comes from the first folder that has it, as in ActivitySim.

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
| Notes | settings the import changed or does not read, such as `households_sample_size` (use `--sample N`), `FAILFIX: drop_and_cleanup` and `use_shadow_pricing: True` | read it before the first run |
| Unavailable (-999) made availability | -999 terms that became `availability:` rules | only if a -999 was a calibrated value |

## 3. Finish what is left

A step with rows not converted has `not_imported:` in its spec, so `choicegraph lint` fails until you write
those rows as terms ([Choice model specs](https://cg.amarin.dev/stable/models/spec.html)) and delete the key. Then check the project:

```console
$ choicegraph lint OUT_DIR
```

Three of ActivitySim's ways to write a row need care:

- **The size of a destination** (`size_term`, or `size_terms.get(...)` in trip destination) becomes the sum of land
  use columns that `destination_choice_size_terms.csv` gives, with the row's own coefficient. A zone with no size
  is not available.
- **Blanks** are made and filled where pandas does it: `fillna(0)`, a `map` with no value for a key, `pd.cut`
  outside its bins.
- **`&` and `|` between two numbers**, which pandas takes bit by bit, are refused and reported. Between flags
  they are `and` and `or`.

The import reads ActivitySim 1.6 only ([which examples import](#which-activitysim-examples-import)).
[Coverage](coverage.md) lists every ActivitySim step and how it runs here.

## 4. Point it at your data

`inputs:` in `project.yaml` names a file for each table. Put the households, persons, land use and
`skims.omx` files in `OUT_DIR/inputs/`, or leave them where they are and write `inputs_dir: FOLDER` in
`OUT_DIR/local.yaml`. `choicegraph lint` then lists the columns the models read that the files lack.

## 5. Run it small, then check it

```console
$ choicegraph run OUT_DIR --sample 5000
```

A failed run names the file and the line. The results go to `runs/base/outputs/activitysim/`, with the same
table names as ActivitySim's.

To check that the project chooses as ActivitySim does, run both on the same households (ActivitySim's
`households_sample_size` takes the first N households, `--sample N` draws them at random) with several seeds
each (`--seeds 3`), and compare the counts. A gap between one run of each is chance; one that stays over every
seed is a real difference. The Gaps section of [Coverage](coverage.md) lists the
differences that are known.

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
[`choicegraph estimate`](https://cg.amarin.dev/stable/estimation.html) reads to fit the coefficients to a survey:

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
- a number the accessibility step reads (that step does not read `constants.yaml` yet),
- a constant a spec only compares with `==`, `!=` or `in` (`ID_SAN_FRANCISCO`).

The report's Constants section lists what was made, renamed and left as plain values.

</details>
