---
name: choicegraph-import-activitysim
description: Turn an ActivitySim configs folder into a choicegraph project with `choicegraph import activitysim`, finish what the import could not convert, and check that the project chooses the same as ActivitySim. Use when someone has ActivitySim configs (settings.yaml and the spec CSVs) and wants them in choicegraph.
---

# Import an ActivitySim model into choicegraph

`choicegraph import activitysim` reads an ActivitySim 1.6 configs folder and writes a choicegraph
project: `project.yaml` (inputs, run order), the package with every spec and coefficients file, a
`constants.yaml`, and `import_report.md`, which lists what it could not convert. Then you finish the
rest by hand and check the project against ActivitySim.

Read a reference page when you need it, not all of them first:

- `reference/import.md`: the import step by step, what becomes what, how specs and constants are converted.
- `reference/activitysim.md`: the extension's models, its steps that need no spec, the alternatives tables.
- `reference/coverage.md`: every ActivitySim 1.6.0 step, where it is in choicegraph, how it was checked, known differences.
- `reference/final-tables.md`: the `write_tables` step that writes ActivitySim's `final_*` tables.
- `reference/commands.md`: every `choicegraph` command with its options.

To edit a spec or a coefficients file, use the `choicegraph-specs` skill.

## Steps

1. **Gather the configs folders** in the order of ActivitySim's `-c` flags. The first folder wins for
   a file, as in ActivitySim. The first is the main argument, the others are `--configs-dir`:

   ```
   choicegraph import activitysim CONFIGS OUT --configs-dir MORE --name NAME
   ```

   The import takes seconds and copies no data. `OUT` must be a new or empty folder: one that holds files is
   refused. Put it under git before you edit, and import into a scratch folder to see the report again.
2. **Read `OUT/import_report.md`.** It can be tens of KB, mostly the -999 table at its end: read its first line
   (rows converted, models not imported) and the Models, Rows not converted and Notes sections, and skim the rest.
   The step count it prints ("31 steps") counts the steps that write the outputs too, so it can exceed the "27 models"
   that `lint` counts.
   - *Models*: a note `no choicegraph step` or `not imported` means the model is still to do.
   - *Rows not converted*: each row with the reason. A step with rows here has `not_imported:` in its
     spec, so `choicegraph lint` fails until you write them as terms and delete the key.
   - *Notes*: settings the import changed (`households_sample_size` is left out: `--sample N` says it for a run;
     `recode_columns` is not applied, so zone ids stay as in the file), and settings it does not read
     (`the import does not read ...`). Go through the second kind one by one: each is a rule of the ActivitySim model
     that the project does not have yet. `use_shadow_pricing: True` is one: add a `shadow_pricing:` block to the specs of the
     location models.
   - *Unavailable (-999)*: rows that became `availability:` rules. Information, not work, unless a
     -999 was a calibrated value (then put the term back as a coefficient).
   - *Constants*: names made into `c.name` in `constants.yaml`.
3. **Finish what is left.** For each row: read the reason, edit the spec with the `choicegraph-specs`
   skill, delete `not_imported:` when its list is done, and run `choicegraph lint OUT`. Known cases:
   - A model from a region's own Python in `extensions/` (SEMCOG's university models) is not imported,
     and the importer reads only ActivitySim 1.6. Tell the user; do not write those models.
   - 3-zone transit (TVPB) is not supported. Tell the user.
   - A `rename_columns` entry whose column the input file lacks: ActivitySim skips it, choicegraph
     stops the run. Delete that line under `inputs.TABLE.rename`.
   - `choicegraph lint` notes "read by nothing" (a constant the import kept that no spec reads) and "no term
     reads" (a coefficient row) are not errors; delete them if you like.
   - A lint note "coefficients X and Y are at or below -999 in N rows" names coefficients that still act as "unavailable".
     It is not an error: leave it unless the user wants availability written as a rule (then add an
     `availability:` line for those alternatives and delete the row), and mention it.
4. **Point the inputs at the data.** `inputs:` in project.yaml names a file for each table. Put `households`, `persons`,
   `land_use` (any of `.csv` or `.parquet`) and `skims.omx` in `OUT/inputs/`, or leave them where they are and
   write `inputs_dir: FOLDER` in `OUT/local.yaml` (`--inputs-dir FOLDER` for one run).
   `choicegraph lint OUT` lists the columns the steps read that the input files lack (without data files
   it prints only the general note that N columns must come from the inputs). The page on `inputs:` is
   https://cg.amarin.dev/stable/models/inputs.html (renames, links, draws).
5. **Run it small.** `choicegraph run OUT --sample 5000` (`--no-compile` skips
   compiling the kernels first, for a few hundred households; a first run otherwise spends about a minute on it). If it fails, read
   the message: it names the file and line. A column that no table has means an annotate or
   preprocessor row was not converted or an input is missing a column.
6. **Check what the run writes.** The import ends the run order with a stage `outputs`, made from the configs:
   the tables of settings.yaml's `output_tables:` (`models/write_tables.yaml`), the matrices of
   `write_trip_matrices.yaml` (`models/trip_matrices.yaml`) and the summaries `choicegraph compare` reads
   (`models/summaries.yaml`). They go to `runs/NAME/outputs/activitysim/`. "What a run writes" in
   import_report.md lists them, and each table or matrix that was left out with the reason. To add a column to a
   table, add its name in `models/write_tables.yaml` (`reference/final-tables.md`). ActivitySim's `summarize.csv` is
   not converted: write a summary the user needs in `models/summaries.yaml`.

## Check the accuracy

A project that imports and runs is not yet one that chooses like ActivitySim. Do these in order and
stop at the first one that fails.

1. **Report and lint clean** (step 2 and 3): 0 rows not converted, 0 models not imported (or each one
   explained to the user), `choicegraph lint OUT` with no problems.
2. **Same households on both sides.** ActivitySim's `households_sample_size` takes the first N
   households of the file and choicegraph's `--sample N` draws a random sample, so the two
   would not be the same households. Cut `households` and `persons` to the same N households (a file of
   their own, or a list of ids) and run both on all of them: `households_sample_size: 0` in ActivitySim,
   no `sample:` in choicegraph. With `method: monte_carlo` in project.yaml (the import sets it)
   choicegraph draws like ActivitySim; with `eet` it does not. Draws are not shared between the two
   tools, so every count differs a little by chance.
3. **Several seeds on each side.** Run 3 or more seeds of each: ActivitySim's `rng_base_seed` in
   settings.yaml, choicegraph's `--seeds 3` (a run for each, `runs/base/seed_K/`). A gap between
   one run of each is not a finding.
4. **Compare the counts.** Both sides write `final_*` tables (ActivitySim with `output_tables` in its
   settings.yaml). Save the script at the end of this page as `compare.py` and run
   `python compare.py CG_RUN1,CG_RUN2,CG_RUN3 ASIM_OUT1,ASIM_OUT2,ASIM_OUT3`. Each argument is a
   comma-separated list of folders with one `final_tours`, `final_trips` and `final_persons` file each
   (a choicegraph run's `outputs/` folder; it looks in the subfolders).

   Add the shares you care about (work and school locations by district: join
   `workplace_zone_id` to the land use file's district column). ActivitySim numbers zones from 0
   inside a run; compare the smallest zone id of each side before comparing zones, and shift one side
   if they differ by one.
5. **Read the gaps.** Ranges that overlap are chance. A cell that stays apart over all seeds is a
   real difference: name the model (`tour_mode`, `trip_mode`...), and look at `reference/coverage.md`,
   whose "Gaps" section lists differences that are known and on purpose (school escorting, joint trips,
   shadow pricing). A gap in a model the import changed (a row you wrote by hand) is yours to check
   first: `choicegraph explain RUN MODEL --shares --analytic` shows the shares the model's own
   probabilities give against what was chosen. Say plainly that a count comparison cannot tell which
   side is wrong; ActivitySim's own configs have bugs too.

## The comparison script

```python compare
import sys
from pathlib import Path

import polars as pl


def read(folder, table):
    for path in sorted(Path(folder).rglob(f"final_{table}.*")):
        if path.suffix == ".parquet":
            return pl.read_parquet(path)
        if path.suffix == ".csv":
            return pl.read_csv(path, infer_schema_length=10000)
    raise SystemExit(f"no final_{table} under {folder}")


def counts(folders, table, column):
    """{value: [count in each folder]}"""
    out = {}
    for i, folder in enumerate(folders):
        for value, n in read(folder, table).group_by(column).len().iter_rows():
            out.setdefault(value, [0] * len(folders))[i] = n
    return out


def main(cg, asim):
    print("table.column value: choicegraph min-max | ActivitySim min-max")
    checks = [
        ("tours", "tour_type"),
        ("tours", "tour_mode"),
        ("trips", "purpose"),
        ("trips", "trip_mode"),
    ]
    for table, column in checks:
        a, b = counts(cg, table, column), counts(asim, table, column)
        for value in sorted(set(a) | set(b), key=str):
            x, y = a.get(value, [0]), b.get(value, [0])
            apart = " <- ranges do not overlap" if max(x) < min(y) or max(y) < min(x) else ""
            print(f"{table}.{column} {value}: {min(x)}-{max(x)} | {min(y)}-{max(y)}{apart}")
    for name, side in (("choicegraph", cg), ("ActivitySim", asim)):
        per = [len(read(f, "tours")) / len(read(f, "persons")) for f in side]
        print(f"tours per person, {name}: {min(per):.3f}-{max(per):.3f}")


if __name__ == "__main__":
    main(sys.argv[1].split(","), sys.argv[2].split(","))
```

## Tell the user

Say what was imported (steps, rows converted), what is left (the models with no step, each row not
converted, with the reason), what you ran (households, seeds) and the comparison table, with the cells
that stayed apart. Say so when you could not run for lack of data or of an ActivitySim run: a project
that lints clean has not been compared.
