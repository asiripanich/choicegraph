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

## Checked against ActivitySim 1.6.0

Every model, from accessibility to trip mode choice, was run 10 times with
independent seeds and compared with 10 ActivitySim runs on the same 5,000
households: 373 summaries (zone shares, shares by alternative, means and counts per
household), each compared as the difference of the two means in standard errors.
35 cells land over 2 standard errors and 3 over 3, against about 22 and 3 expected
by chance. The full list is in `benchmarks/activitysim/results/mtc_full_parity.json`.

| Models | Cells | Over 2 se | Over 3 se |
|---|---|---|---|
| school and workplace location, with shadow pricing | 64 | 3 | 1 |
| auto ownership, vehicle type, free parking | 19 | 0 | 0 |
| coordinated daily activity pattern | 22 | 4 | 1 |
| mandatory tour frequency and scheduling | 21 | 3 | 0 |
| school escorting | 4 | 0 | 0 |
| joint tours (frequency, composition, participation, destination, scheduling) | 13 | 0 | 0 |
| non-mandatory tour frequency and scheduling | 24 | 8 | 1 |
| tour mode choice | 33 | 2 | 0 |
| at-work subtours | 20 | 0 | 0 |
| stop frequency | 64 | 4 | 0 |
| trip purpose, destination and scheduling | 77 | 9 | 0 |
| trip mode choice | 12 | 2 | 0 |

The three cells over 3 standard errors:

- mean distance to school for high school students, 0.959 miles against 0.935 (3.2 se);
- the share of part-time workers with a mandatory pattern, 0.654 against 0.675 (3.8 se);
- escort tours per household, 0.165 against 0.156 (3.6 se). The number of
  households that escort children matches; more of the chauffeurs make a separate
  escort tour (0.072 against 0.068 outbound) and fewer escort on their way to work
  (0.035 against 0.039), which fits fewer part-time workers going to work.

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
    --seeds 1 2 3 4 5 6 7 8 9 10 --configs /tmp/refcfg configs configs_extended/configs \
    --tables households persons tours trips vehicles joint_tour_participants
python benchmarks/activitysim/scripts/mtc_full_parity.py run 1 /tmp/ours DATA SKIMS   # seeds 1 to 10
python benchmarks/activitysim/scripts/mtc_full_parity.py compare /tmp/asim /tmp/ours --json out.json
```

EXAMPLE is ActivitySim's prototype_mtc_extended folder and DATA prototype_mtc's data
folder. A run of this project takes about a minute and 3.7 GB of memory.
`benchmarks/activitysim/scripts/mtc_extension_parity.py` reruns the earlier checks of
the location and auto ownership models alone.
