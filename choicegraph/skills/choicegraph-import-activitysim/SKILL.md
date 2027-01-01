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
- `reference/import-check.md`: run ActivitySim for the comparison, read `compare activitysim`, find a difference's cause.
- `reference/activitysim.md`: the extension's models, its steps that need no spec, the alternatives tables.
- `reference/coverage.md`: every ActivitySim 1.6.0 step, where it is in choicegraph, how it was checked, known differences.
- `reference/final-tables.md`: the `write_tables` step that writes ActivitySim's `final_*` tables.
- `reference/telework.md`: the two telework models, their columns and how ActivitySim's settings for them come across.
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
   that `check` counts.
   - *Models*: a note `no choicegraph step` or `not imported` means the model is still to do.
   - *Rows not converted*: each row with the reason. `not_imported:` names them in the step's spec, or on the table
     in the package's `entities.yaml` for a row of an annotate file, and `choicegraph check` fails until you write them
     (as terms, or under `derived:`) and delete the key.
   - *Notes*: settings the import changed (`households_sample_size` is left out: `--sample N` says it for a run;
     `recode_columns` is not applied, so zone ids stay as in the file), and settings it does not read
     (`the import does not read ...`). Go through the second kind one by one: each is a rule of the ActivitySim model
     that the project does not have yet. A third kind names a row that converts but may not do what it seems to: it holds the number of a zone
     (`home_zone_id < 10`) where ActivitySim numbers the zones itself, or a number that overflows in ActivitySim. Tell the
     user of these, as ActivitySim's result is probably not what the author of the row meant.
   - *Shadow prices*: with `use_shadow_pricing: True` the import writes a `shadow_pricing:` block in the specs of the location
     models, from `shadow_pricing.yaml`. A note says where the project differs (`ctramp` and `daysim` scale the size terms to the
     choosers, saved prices are not read), or why a model has no block: then write it with the `choicegraph-specs` skill.
   - *Unavailable (-999)*: rows that became `availability:` rules. Information, not work, unless a
     -999 was a calibrated value (then put the term back as a coefficient).
   - *Constants*: names made into `c.name` in `constants.yaml`.
3. **Finish what is left.** For each row: read the reason, edit the spec or `entities.yaml` with the
   `choicegraph-specs` skill, delete `not_imported:` when its list is done, and run `choicegraph check OUT`. Known cases:
   - A model from a region's own Python in `extensions/` (SEMCOG's university models) is not imported,
     and the importer reads ActivitySim 1.6 and the two telework models of its newer versions
     (`reference/telework.md`). Tell the user; do not write those models.
   - A `rename_columns` entry whose column the input file lacks: ActivitySim skips it, choicegraph
     stops the run unless the file has the new name already. The import leaves the entry out if the file is in the `data`
     folder beside the configs. Else delete that line under `inputs.TABLE.rename`.
   - `choicegraph check` notes "read by nothing" (a constant the import kept that no spec reads) and "no term
     reads" (a coefficient row) are not errors; delete them if you like.
   - A `check` note "coefficients X and Y are at or below -999 in N rows" names coefficients that still act as "unavailable".
     It is not an error: leave it unless the user wants availability written as a rule (then add an
     `availability:` line for those alternatives and delete the row), and mention it.
4. **Point the inputs at the data.** `inputs:` in project.yaml names a file for each table. Put `households`, `persons`,
   `land_use` (any of `.csv` or `.parquet`) and `skims.omx` in `OUT/inputs/`, or leave them where they are and
   write `inputs_dir: FOLDER` in `OUT/local.yaml` (`--inputs-dir FOLDER` for one run).
   `choicegraph check OUT` lists the columns the steps read that the input files lack (without data files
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

A project that imports and runs is not yet one that chooses like ActivitySim. `choicegraph compare activitysim` finds
every choice that differs. It runs each model of the project from the tables of a finished ActivitySim run, as they
stood just before ActivitySim ran that model, with the random numbers ActivitySim drew. So no difference is chance, and
one in an early model does not spread to the models after it.

1. **Report and passes `check`** (steps 2 and 3): 0 rows not converted, 0 models not imported (or each one
   explained to the user), `choicegraph check OUT` with no problems.
2. **One ActivitySim 1.6 run with its tables kept**, on the input files the project reads. Ask the user for one, or run it
   where ActivitySim is installed. It needs these lines in the `settings.yaml` of the first configs folder; put them
   in a copy, not in the user's own file:

   ```yaml
   households_sample_size: 5000
   checkpoints: True
   checkpoint_format: parquet
   multiprocess: False
   use_shadow_pricing: False
   use_explicit_error_terms: False
   ```

   Use a few thousand households: a small error in a coefficient changes no choice among a few hundred. The project
   needs no `--sample`, as the command takes the run's households. The `choices` column of the report says how much
   each model was tested: with the 41 joint tours of 2,000 households even a wrong sign often changes no choice. The
   report names the models with fewer than 100 choices; for those, ask for a run on more households.
3. **Compare.** `choicegraph compare activitysim ASIM_OUTPUT OUT`, where `ASIM_OUTPUT` holds
   `pipeline.parquetpipeline/`. It ends with 0 only when nothing is left to look into: what differs, if anything, is
   rounding or a fault of ActivitySim's own that the report names. It ends with 1 when something is left: any other
   difference, a choice that others had to make, a model that the project lacks or that could not run, a step of its own
   that changes ActivitySim's columns or what a compared model reads, or steps in another order. It ends with 2 when the two cannot be compared (the message says why).
   The app does it too (**Results**, **Against ActivitySim**), and for programs `compare-activitysim/report.json` holds all of it.
   The first lines say how many models were not compared: a 0 says nothing of those (point 7).
4. **Clear "To look into" and "Run in another order" first**: give the project the step it lacks, move the step, or
   explain to the user why a step of its own changes ActivitySim's columns or what the models read.
5. **Correct the columns that differ next, then the models in the order of the run.** The models after a wrong
   column are compared with ActivitySim's values of it. For a model, `--model NAME` prints the terms of the utilities of
   the first choices that differ. Hold them against the rows of ActivitySim's spec: a missing term, another
   coefficient, a rule of availability. Where the report says that another number of persons or tours had the choice to
   make, look at the model's `filter:` before anything else. A model whose logsums differ has its fault in the mode choice spec it reads
   or in its `logsum_inputs:`. When that is not enough, run ActivitySim again with `trace_hh_id:` set to the
   `household` in `differences.csv` and compare its traced terms one by one. A spec row you wrote by hand is the first
   suspect.
6. **Leave ActivitySim's own faults.** A line such as `4 of these: ActivitySim counts ...` names one that the command
   recognises. Do not copy it into the project unless the user asks for it. When nothing else differs the exit code is 0.
7. **Read "Not compared"** at the end of the report, and compare counts for those models alone: location models with
   shadow prices, destinations sampled among two-zone small zones, a region's own steps. It also says what is not known
   of a run without its `activitysim.log`: ask the user for the log, as only its numbers show some choosers that the
   project left out. Run both sides whole on
   the same households, 3 or more seeds each (`rng_base_seed` in ActivitySim's settings.yaml, `--seeds 3` here), and
   compare the shares in the `final_*` tables. ActivitySim's `households_sample_size` takes the first N households and
   `--sample N` a random N, so cut the input files to the same households. Ranges that overlap are chance; a share that
   stays apart over every seed is a real difference. The "Gaps" section of `reference/coverage.md` lists those that
   are known.

## Tell the user

Say what was imported (steps, rows converted), what is left (the models with no step, each row not
converted, with the reason), and the first lines of the comparison: how many models choose the same, for how many
households, and how many were not compared. Then name each model or column that still differs with its cause, or say that
you did not find it, what was not compared, and the models with too few choices to be sure of. Say so when you could not compare for lack of data or of an ActivitySim run: a project
that passes `check` has not been compared.
