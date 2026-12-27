# ActivitySim's prototype_mtc on choicegraph

A starter project to copy. It runs ActivitySim's prototype_mtc models in ActivitySim's
order, and every spec, coefficients file and constant in it is this project's own.

| File | What it holds |
|---|---|
| `project.yaml` | What runs, the skims, and under `inputs:` which of ActivitySim's land_use, households and persons files fills which table |
| `new.yaml` | The settings that `choicegraph new` lists, as comments, in the `project.yaml` of a project made from this one |
| `constants.yaml` | The fixed numbers the mode choice specs read as `c.name`, with ActivitySim's names: cost per mile, the cost share of shared rides, the walk speed. Change one here (or in a project that `extends:` this one) and no kernel compiles again |
| `packages/activitysim/entities.yaml` | MTC's columns, and ActivitySim's annotate steps as derived columns; it adds to the extension's tables (keys and links) |
| `packages/activitysim/package.yaml` | The names of the models to run, in order |
| `packages/activitysim/models/` | One YAML file (the step's settings and the spec) and one coefficients CSV per model, with the alternatives files they use, each named under `files:` in the specs that read it (as ActivitySim keeps them beside its configs). Also the files of the output steps: the final tables, the trip matrices and the summaries |

The tables and links (zones, households, persons, tours, `home_zone_id`, `workplace_zone_id` and
so on) come from the activitysim extension itself.

## Run it

From `pip install choicegraph`, make a project and bring ActivitySim's example data (4.7 MB):

```
choicegraph new myregion --from mtc
cd myregion/inputs
curl -fsSL --remote-name-all "https://raw.githubusercontent.com/ActivitySim/activitysim/main/activitysim/examples/prototype_mtc/data/{land_use.csv,households.csv,persons.csv,skims.omx}"
cd ..
choicegraph run . --sample 1000
```

The first run makes a float32 skim store from `skims.omx` in `inputs/skims/`. The data goes in `inputs/` of your project, or name its folder with `--inputs-dir FOLDER` (`inputs_dir:` in `local.yaml` keeps it).

What the run makes is in `runs/base/outputs/activitysim/` (`--name` names another run).

`choicegraph ui .` shows the project and its runs in the browser. For its maps, bring the shapes of MTC's zones (3 MB), which `map:` in
`project.yaml` names and no run reads:

```
cd inputs
curl -fsSL --remote-name-all "https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/1b4bea5ae8dc967b99629ce6a2e0857aac575069/utilities/geographies/bayarea_rtaz1454_rev1_WGS84.{shp,dbf,prj}"
cd ..
```

Two steps are ActivitySim's write_trip_matrices: trips by mode and
period in `trips_<period>.omx` there, with `models/trip_matrices.yaml` naming the matrices.

The last step, `write_tables`, is ActivitySim's: `final_households`, `final_persons`, `final_vehicles`,
`final_tours`, `final_trips`, `final_joint_tour_participants`, `final_escort_bundles`, `final_land_use` and
`final_accessibility`, with ActivitySim's column names and order (`models/write_tables.yaml`; links are written `<link>_id`).
Left out: `sample_rate`, `tdd`, `destination_logsum` and the tours' `origin`. `steps: {write_tables: null}` in
project.yaml writes none. docs/extensions/activitysim/final-tables.md has the rest.

`models/summaries.yaml` is ActivitySim's summarize: the same 24 outputs, under the same
names, in `summaries/<name>.csv` beside them. ActivitySim's own
expressions, applied to one run's trips, give the same numbers.

## Checked against ActivitySim 1.6.0

Every model, from accessibility to trip mode choice, was run 40 times with
independent seeds and compared with 40 ActivitySim runs on the same 5,000
households: 377 summaries (zone shares, shares by alternative, means and counts per
household), each compared as the difference of the two means in standard errors.
41 cells land over 2 standard errors and 7 over 3, against about 18 and 1 expected
by chance. The full list is in `benchmarks/activitysim/results/mtc_full_parity.json`.

| Models | Cells | Over 2 se | Over 3 se |
|---|---|---|---|
| school and workplace location, with shadow pricing | 64 | 6 | 1 |
| auto ownership, vehicle type, free parking | 19 | 0 | 0 |
| coordinated daily activity pattern | 22 | 4 | 0 |
| mandatory tour frequency and scheduling | 21 | 5 | 0 |
| school escorting | 4 | 0 | 0 |
| joint tours (frequency, composition, participation, destination, scheduling) | 13 | 2 | 0 |
| non-mandatory tour frequency and scheduling | 24 | 6 | 0 |
| tour mode choice | 36 | 2 | 1 |
| at-work subtours | 20 | 1 | 0 |
| stop frequency | 64 | 7 | 1 |
| trip purpose, destination and scheduling | 77 | 3 | 1 |
| trip mode choice | 13 | 5 | 3 |

The seven cells over 3 standard errors:

- the share of grade school students at school in zone 9, 0.178 against 0.174 (3.2 se);
- non-mandatory tours by shared ride 3+ without toll, 0.051 against 0.048 (3.5 se);
- non-mandatory tours with no stops, 0.793 against 0.787 (4.3 se);
- eating out stops on school tours, 0.096 against 0.081 (3.4 se);
- trips by shared ride 3+, TNC alone and walk, 0.0048 against 0.0045 (3.3 se),
  0.0135 against 0.0128 (3.1 se) and 0.658 against 0.660 (3.0 se).

All are small differences. Mean distance to school for high school students was the
one large gap, 0.962 miles against 0.934 (8.2 se). Only 2 of the 25 zones have a high
school, and ActivitySim drops the others before it sets the sample size, so each
student draws twice where `sample: {size: 30}` here drew 25 times. The destination
and location models now set `cap_at_available: true`, which draws as ActivitySim
does: 0.942 against 0.934 (2.4 se). What is left is chance: over 200 more seeds of
school location, all 240 give 0.9385 against 0.9386. So few draws move the answer:
choosing among every zone, both give about 0.965.

An earlier run over 10 seeds also put the share of part-time workers with a mandatory
pattern 3.8 se low (0.654 against 0.675). That was chance. ActivitySim's own CDAP
probabilities, taken from its run, match this project's for every person to 5e-8,
the expected share is 0.663, and over 40 seeds this project gives 0.659 and ActivitySim 0.665
(1.8 se). Escort tours per household, then 3.6 se, are 1.9 se over 40 seeds.

The reference is not prototype_mtc_extended as it ships. This project runs
prototype_mtc's specs with the models only prototype_mtc_extended has, and
`benchmarks/activitysim/scripts/mtc_reference_configs.py` writes the ActivitySim
configs that match it. It leaves out prototype_mtc_extended's demonstration rows and
re-estimated terms, and fixes its trip mode preprocessor, which counts every trip as
escorting a child (`len(''.split('_'))` is 1), so that no trip there drives alone.
It also fixes the stop frequency preprocessor both examples share, which looks up the
household's shopping and maintenance tour counts by person id, so most tours get 0
and make more stops than the specs intend (about 0.3% more trips on MTC 100k). The
40-seed results above came before that fix.

To rerun:

```
python benchmarks/activitysim/scripts/mtc_reference_configs.py EXAMPLE /tmp/refcfg
python benchmarks/activitysim/scripts/asim_reference.py EXAMPLE /tmp/asim --upto trip_mode_choice \
    --seeds $(seq 1 40) --configs /tmp/refcfg configs configs_extended/configs \
    --tables households persons tours trips vehicles joint_tour_participants
python benchmarks/activitysim/scripts/mtc_full_parity.py run 1 /tmp/ours DATA SKIMS
python benchmarks/activitysim/scripts/mtc_full_parity.py compare /tmp/asim /tmp/ours --json out.json
```

Repeat the `run` line for seeds 1 to 40. EXAMPLE is ActivitySim's prototype_mtc_extended folder and DATA prototype_mtc's data
folder. A run of this project takes about a minute and 3.7 GB of memory.
To check the project choice by choice against one ActivitySim run, use
`choicegraph compare activitysim ASIM_OUTPUT PROJECT`. It leaves out the location models with shadow prices, which the
40 runs above cover.
