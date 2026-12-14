# ActivitySim's prototype_mtc on choicegraph

A starter project to copy. It runs ActivitySim's prototype_mtc models in ActivitySim's
order, and every spec, coefficients file and constant in it is this project's own.

| File | What it holds |
|---|---|
| `project.yaml` | Packages, base year, seed and where the input data is |
| `inputs.py` | Reads ActivitySim's land_use, households and persons CSV files and the skims |
| `packages/mtc/entities.yaml` | MTC's columns, and ActivitySim's annotate steps as derived columns |
| `packages/activitysim/package.yaml` | The models to run, in order |
| `packages/activitysim/models/` | One YAML spec and one coefficients CSV per model, with the alternatives files they use (as ActivitySim keeps them beside its configs) |

The tables and links (zones, households, persons, tours, `home_zone`, `work_zone` and
so on) come from the activitysim extension itself.

## Run it

```
activitysim create -e prototype_mtc -d /tmp/asim
choicegraph run choicegraph/extensions/activitysim/projects/mtc --option data_dir=/tmp/asim/prototype_mtc/data
```

The first run makes a float32 skim store from `skims.omx` in `skims/`.

Two steps are ActivitySim's write_trip_matrices: trips by mode and
period in `matrices/trips_<period>.omx` under the run's folder (`choicegraph run
... --out runs/base` keeps it), with `trip_matrices.yaml` naming the matrices.

`summaries.yaml` is ActivitySim's summarize: the same 24 outputs, under the same
names, in `summaries/<name>.csv` under the run's folder. ActivitySim's own
expressions, applied to one run's trips, give the same numbers.

## Checked against ActivitySim 1.6.0

Every model, from accessibility to trip mode choice, was run 40 times with
independent seeds and compared with 40 ActivitySim runs on the same 5,000
households: 377 summaries (zone shares, shares by alternative, means and counts per
household), each compared as the difference of the two means in standard errors.
37 cells land over 2 standard errors and 7 over 3, against about 18 and 1 expected
by chance. The full list is in `benchmarks/activitysim/results/mtc_full_parity.json`.

| Models | Cells | Over 2 se | Over 3 se |
|---|---|---|---|
| school and workplace location, with shadow pricing | 64 | 6 | 2 |
| auto ownership, vehicle type, free parking | 19 | 0 | 0 |
| coordinated daily activity pattern | 22 | 4 | 0 |
| mandatory tour frequency and scheduling | 21 | 7 | 0 |
| school escorting | 4 | 0 | 0 |
| joint tours (frequency, composition, participation, destination, scheduling) | 13 | 0 | 0 |
| non-mandatory tour frequency and scheduling | 24 | 5 | 0 |
| tour mode choice | 36 | 2 | 1 |
| at-work subtours | 20 | 1 | 0 |
| stop frequency | 64 | 4 | 1 |
| trip purpose, destination and scheduling | 77 | 4 | 0 |
| trip mode choice | 13 | 4 | 3 |

The seven cells over 3 standard errors:

- mean distance to school for high school students, 0.962 miles against 0.934
  (8.2 se), and the share of grade school students at school in zone 9 (3.2 se);
- non-mandatory tours by TNC alone, 0.083 against 0.085 (3.1 se);
- non-mandatory tours with no stops, 0.792 against 0.787 (4.2 se);
- trips by TNC alone, shared ride 3+ and walk, 0.0137 against 0.0128 (4.0 se),
  0.0049 against 0.0045 (4.0 se) and 0.657 against 0.660 (3.5 se).

The high school distance gap is the only large one, and it was there at 3.2 se over
10 seeds too, so it is a real difference not yet explained.

An earlier run over 10 seeds also put the share of part-time workers with a mandatory
pattern 3.8 se low (0.654 against 0.675). That was chance. ActivitySim's own CDAP
probabilities, taken from its run, match this project's for every person to 5e-8,
the expected share is 0.663, and over 40 seeds this project gives 0.659 and ActivitySim 0.665
(1.8 se). Escort tours per household, then 3.6 se, are 2.7 se over 40 seeds.

The reference is not prototype_mtc_extended as it ships. This project runs
prototype_mtc's specs with the models only prototype_mtc_extended has, and
`benchmarks/activitysim/scripts/mtc_reference_configs.py` writes the ActivitySim
configs that match it. It leaves out prototype_mtc_extended's demonstration rows and
re-estimated terms, and fixes its trip mode preprocessor, which counts every trip as
escorting a child (`len(''.split('_'))` is 1), so that no trip there drives alone.

To rerun:

```
python benchmarks/activitysim/scripts/mtc_reference_configs.py EXAMPLE /tmp/refcfg
python benchmarks/activitysim/scripts/asim_reference.py EXAMPLE /tmp/asim --upto trip_mode_choice \
    --seeds $(seq 1 40) --configs /tmp/refcfg configs configs_extended/configs \
    --tables households persons tours trips vehicles joint_tour_participants
python benchmarks/activitysim/scripts/mtc_full_parity.py run 1 /tmp/ours DATA SKIMS   # seeds 1 to 40
python benchmarks/activitysim/scripts/mtc_full_parity.py compare /tmp/asim /tmp/ours --json out.json
```

EXAMPLE is ActivitySim's prototype_mtc_extended folder and DATA prototype_mtc's data
folder. A run of this project takes about a minute and 3.7 GB of memory.
`benchmarks/activitysim/scripts/mtc_extension_parity.py` reruns the earlier checks of
the location and auto ownership models alone.
