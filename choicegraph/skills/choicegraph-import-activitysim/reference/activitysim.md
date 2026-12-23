<!-- Copied from docs/extensions/activitysim/index.md by scripts/update_skills.py. Edit that page, not this copy. -->

# ActivitySim models

`choicegraph.extensions.activitysim` provides the models of ActivitySim's example
model system (MTC) as a choicegraph extension: car ownership, work from home, daily
activity patterns, tour frequency, destination, scheduling, mode choice and the rest.


The MTC starter runs them in stages, from long-term choices down to single trips: `accessibility`,
`long_term`, `vehicles`, `daily_pattern`, `school_escorting`, `joint_tours`, `non_mandatory_tours`,
`tour_mode`, `atwork_subtours`, `trips` and `outputs`.

The extension works like ActivitySim's own list of models. It defines each model in
`models.yaml`: who chooses, where the choice goes and which kind runs it, for the
steps that plain choices can't express (location, scheduling, generation, group
choices). A project owns only its specs, coefficients, preprocessors (each spec's
`prepare:` block, or columns in its own tables) and the list of steps in order:

```yaml
# packages/activitysim/package.yaml in a project
steps:
  long_term: [auto_ownership, free_parking]   # specs: models/auto_ownership.yaml, models/free_parking.yaml
  vehicles: [initialize_vehicles]
```

ActivitySim's code between its models ships whole too, as steps that need no spec, such as `initialize_vehicles`
above. A package lists one by its name like any other; the step says what it reads and writes. One that has
settings takes them from its own file, and `lint` checks them:

```yaml
# models/school_escort_tours.yaml
with: {order: time_home_to_school}
```

| step | what it does |
|---|---|
| `initialize_vehicles`, `scale_operating_cost` | [vehicles](https://cg.amarin.dev/stable/extensions/activitysim/vehicles.html) for each car a household owns; ABM3's cost per mile |
| `school_escort_participants`, `school_escort_tours`, `renumber_tours`, `school_escort_trips`, `school_escort_tour_modes`, `school_escort_trip_modes` | [school escorting](https://cg.amarin.dev/stable/extensions/activitysim/school-escorting.html) around its three choices |
| `trip_purpose_and_destination` | [another try](https://cg.amarin.dev/stable/extensions/activitysim/stops-and-trips.html) for the stops that found no zone |
| `write_trip_matrices`, `trip_distances`, `write_tables` | the trip matrices as OMX files, each trip's distance, ActivitySim's final tables |
| `disaggregate_accessibility`, `nearest_external_station` | [disaggregate accessibility](https://cg.amarin.dev/stable/extensions/activitysim/location-models.html); ABM3's nearest external station |

A project that extends a starter changes one of them, or any step, with `steps:` in its `project.yaml`
([changing one step](https://cg.amarin.dev/stable/concepts/packages.html#extending-another-project)), not a copy of `package.yaml`.

When a model's choosers are only some rows of a table, `models.yaml` says which with
`filter:`, joined to the spec's own filter, and the choices are logged under the
model's own name. That is how ActivitySim's tour mode choice
and at-work subtour mode choice can share one `tour_mode_choice.yaml`, as they share it
in ActivitySim.

`projects/mtc` in the extension is a starter project on ActivitySim's prototype_mtc
data, which `choicegraph new myregion --from mtc` extends (or copies, with `--copy`).
`projects/mwcog` does the same on prototype_mwcog for the models MTC doesn't run (work
from home, transit passes, free parking, telecommute frequency, and SANDAG ABM3's
telecommute status), and `projects/sandag` is SANDAG's ABM3 resident model on its small
sample. They are demonstrations and parity checks, not the scope: the extension
covers every model ActivitySim 1.6.0 registers.

## Importing a configs folder

```
choicegraph import activitysim CONFIGS_DIR OUT_DIR [--configs-dir MORE ...]
```

makes a project folder from an ActivitySim configs folder (the first of `activitysim run`'s `-c`
flags; `--configs-dir` adds the later ones, and a file comes from the first folder that has it, as in
ActivitySim). `settings.yaml`'s `input_table_list` becomes `inputs:`, its `models:` list the run order, and each
model with a step here (`models.yaml`) gets its spec and coefficients imported, as below. Rows the importer
cannot convert are listed in `OUT_DIR/import_report.md` with the reason, and that step's spec carries
`not_imported:`, so `choicegraph lint` fails until you write them. The annotate files (`annotate_persons.csv`
and the rest) and each model's preprocessor become derived columns of the entity and `prepare:` blocks of the
spec: `persons.age` is `age`, a household's persons are `members`, `other_than(...)` is a household count,
`reindex(land_use.area_type, persons.workplace_zone_id)` is `workplace_zone_id.area_type`. `OUT_DIR` is a new
folder: the import refuses one that holds files.

What the import leaves out is in the report. Read these parts of it before the first run:

| part of the report | what it says |
|---|---|
| Models | each model of `models:` that has no step here, or that is not converted yet |
| Rows not converted | each row left out, with its reason, and a nest coefficient at the top that is not 1 |
| Notes | each setting that the import does not read, such as `FAILFIX: drop_and_cleanup`, and `use_shadow_pricing: True` |

Three of ActivitySim's ways to write a row need care:

- **The size of a destination** (`size_term`, or `size_terms.get(...)` in trip destination) becomes the sum of land use
  columns that `destination_choice_size_terms.csv` gives, with the row's own coefficient. A zone with no size is not
  available.
- **Blanks** are made and filled where pandas does it: `fillna(0)`, a `map` with no value for a key, `pd.cut` outside its
  bins.
- **`&` and `|` between two numbers**, which pandas takes bit by bit, are refused and reported. Between flags they are
  `and` and `or`.

The run order ends with a stage `outputs`, so a run of the imported project writes what ActivitySim's does:

| in the configs | in the project | what a run writes to `outputs/activitysim/` |
|---|---|---|
| `output_tables:` in `settings.yaml` | `models/write_tables.yaml` | [`final_households`, `final_persons` and the rest](final-tables.md) |
| `write_trip_matrices.yaml` and its preprocessor | `models/trip_matrices.yaml` | the same OMX files with the same matrix names |
| (none) | `models/summaries.yaml` | the MTC starter's summaries whose columns the project has, for `choicegraph compare` |

The report's "What a run writes" section lists them, and what was left out and why. `summarize.csv` is not converted.

A number in a model yaml's `CONSTANTS` (`costPerMile`) becomes an entry of `OUT_DIR/constants.yaml` and is
read as `c.costPerMile` in the specs, so a fuel cost is one number to change. One entry serves every model
that gives the name the same value; where two models disagree (MTC's `walkThresh` is 1.5 for tour mode choice and
1.0 for trip mode choice) each gets `<name>_<model yaml>`. A table of numbers is read as `c.name[column]` when
a spec indexes it by a column. These stay plain values in the specs: the configs folder's own `constants.yaml`
(`PTYPE_FULL` and other codes), lists, text, tables of whole numbers named `*_MAP` (a mode name to its code), a
table indexed by a computed value, a number the accessibility step reads (that step does not read
`constants.yaml` yet), and a constant a spec only compares with `==`, `!=` or `in` (`ID_SAN_FRANCISCO`). The
report's Constants section lists what was made, renamed and left as plain values.

## Specs from ActivitySim's

ActivitySim writes most choice models as a sheet: one row per variable, one column per
alternative, and in each cell the name of that alternative's coefficient.
`choicegraph import activitysim` (or, for one spec,
`benchmarks/activitysim/scripts/asim_spec.py`) turns such a sheet and its coefficients
into a choicegraph spec and CSV. Each row of the sheet becomes one term, and its
cells one row of the coefficients CSV:

```yaml
utilities:
  - p.coef_drivers_2[alt] * (chooser.num_drivers == 2)
  - p.coef_asc[alt]                    # coef_cars1_asc, coef_cars2_asc ... in one parameter
```

A row whose cells all name one coefficient, in every alternative, reads it without
`[alt]` and fills `value`. Otherwise the cells fill the alternatives' columns. A
coefficient that the sheet repeats across alternatives or rows is then copied into
each cell, so changing it, or estimating it, treats the copies as separate.

## Alternatives tables

Every ActivitySim alternatives file becomes a table of the same name. Each model's spec
names the files it reads under `files:`, as ActivitySim's model settings name theirs, and
the files sit beside the specs in `packages/activitysim/models`:

```yaml
# mandatory_tour_scheduling_work.yaml
alternatives_from: tdd_alts
files: {tdd_alts: tour_departure_and_duration_alternatives.csv}   # beside this spec
```

The run reads each file into its table before the first step. A file that several models
read (the departure and duration alternatives of every scheduling model, school escorting's
bundles) is named by each of them and read once; two models that name different files for
one table stop the run. Python steps read the tables by name (`reads: [tdd_alts]`).

The extension's `entities.yaml` declares each table's key and columns. A table takes its
key from the file's column of that name when the file has one (school escorting's `Alt`);
otherwise its rows are numbered from 0 in file order, as ActivitySim numbers `tdd` and
the tour frequency alternatives. Specs choose among a table with
`alternatives_from: tdd_alts`; generation steps read counts with `counts: mtf_alts` (the step's spec names the file), whose
`alt` column holds the spec's labels (work1, work_and_school).

| table | file |
| --- | --- |
| vehicle_types | vehicle_type_data.csv |
| tdd_alts | tour_departure_and_duration_alternatives.csv |
| mtf_alts | mandatory_tour_frequency_alternatives.csv |
| jtf_alts | joint_tour_frequency_alternatives.csv |
| nmtf_alts | non_mandatory_tour_frequency_alternatives.csv |
| subtour_alts | atwork_subtour_frequency_alternatives.csv |
| stop_alts | stop_frequency_alternatives.csv |
| escort_alts | school_escorting_alts.csv |
| jtfc_alts | joint_tour_frequency_composition_alternatives.csv |
| schedule_alts | trip_scheduling_choice_alternatives.csv (every pair of hours out and back within 23; ActivitySim makes these in code) |

## Models

| group | models | status |
| --- | --- | --- |
| plain choices | auto ownership, work from home, telecommute status, telecommute frequency, transit pass subsidy, transit pass ownership, free parking, vehicle type, vehicle allocation, joint tour composition (done on MTC), trip purpose, tour mode, subtour mode, trip mode | auto ownership, work from home, transit pass subsidy and ownership, free parking, telecommute frequency done (free parking also on MTC); telecommute status done on MWCOG (SANDAG ABM3's spec, its 2-3 days a week counted as 2.5; over 3 seeds the share telecommuting by days a week is within 1.8 standard errors of days / 5); vehicle type choice done on MTC (from prototype_mtc_extended, one vehicle at a time by rounds without a timetable); vehicle allocation done on MTC (from prototype_mtc_extended, kind `allocation`); tour mode and at-work subtour mode done on MTC; trip purpose done on MTC (a `probabilities:` table); trip mode done on MTC |
| location | workplace, school, non-mandatory destination, joint destination, subtour destination, trip destination, parking location, park and ride lot, tour origin and destination | workplace and school done (destination models with a sample of 30 zones and the tour mode logsum); joint tour destination, non-mandatory tour destination and subtour destination done on MTC; trip destination done on MTC (stops kind), with trip purpose and destination's further tries (step `activitysim.trip_purpose_and_destination`); tour origin and destination done (od kind, from SANDAG's cross-border model, tested on a small project); park and ride lot done (a plain location model through the lot: `od: via: alt` with the `ov.` `vd.` `dv.` `vo.` legs; no example uses it, so it is checked against ActivitySim's own test data; lot capacity done (the mode kind's `pnr:` option reruns lot and tour mode choice for tours at full lots, checked on a small project), and transit skim eligibility (TRANSIT_SKIMS_FOR_ELIGIBILITY) is a zone column the project gives); parking location done (a plain location model through the parking zone, `od: via: alt`; prototype_arc's spec, which its example leaves switched off, is in tests/data/parking_location and matches ActivitySim's probabilities on that example with parking switched on and made-up parking zones: 3,705 trips, largest difference 8.6e-8, `benchmarks/activitysim/results/arc_parking_parity.json`); shadow pricing done for school and workplace location (`location` kind: ctramp, daysim and simulation methods, checked on a small project) |
| generation | mandatory, non-mandatory, joint and subtour frequency, joint frequency with composition, stop frequency, school escorting | generation kind done; mandatory, joint, non-mandatory and at-work subtour frequency and stop frequency done on MTC; joint frequency with composition done (SANDAG ABM3's spec, runs on MTC in place of joint frequency and composition); school escorting's three choices and its escort tours and trips done on MTC (from prototype_mtc_extended) |
| scheduling | mandatory, non-mandatory, joint and subtour scheduling, probabilistic tour scheduling, trip scheduling, trip scheduling choice, trip departure | round runner done; mandatory tour scheduling done on MTC (work then school step); joint, non-mandatory and subtour scheduling done on MTC; trip scheduling done on MTC (departures kind); trip scheduling choice and trip departure done (ARC's specs, run on MTC in place of trip scheduling; leg_departures kind); `choicegraph import activitysim` writes both from ARC's configs (the alternatives file, the stop counts and the main leg's skims included), and ARC's trips run to trip mode choice; probabilistic tour scheduling done (start_end kind, from SANDAG's cross-border model, tested on a small project) |
| group choices | daily activity pattern (CDAP), joint tour participation | CDAP done on MTC (cdap kind); joint tour participation done on MTC (participation kind) |
| accessibility | zone accessibility, disaggregate accessibility | zone accessibility done (accessibility kind); disaggregate accessibility done on MTC (from prototype_mtc_extended, step `activitysim.disaggregate_accessibility`, off by default) |

## In this section

| page | holds |
| --- | --- |
| [Coverage](coverage.md) | every model ActivitySim 1.6.0 registers, how choicegraph runs it, and the gaps |
| [Location models and accessibility](https://cg.amarin.dev/stable/extensions/activitysim/location-models.html) | workplace, school and destination choice with sampling, shadow pricing, and disaggregate accessibility |
| [Vehicles](https://cg.amarin.dev/stable/extensions/activitysim/vehicles.html) | vehicle type choice and vehicle allocation |
| [School escorting](https://cg.amarin.dev/stable/extensions/activitysim/school-escorting.html) | the three escorting choices and the tours and trips they make |
| [Tours](https://cg.amarin.dev/stable/extensions/activitysim/tours.html) | mandatory tour scheduling, cross-border tours and joint tours |
| [Stops and trips](https://cg.amarin.dev/stable/extensions/activitysim/stops-and-trips.html) | stop frequency, trip purpose, destination, scheduling and mode |
| [Final tables](final-tables.md) | the step that writes ActivitySim's final_households, final_persons, final_tours and final_trips |
| [Kinds](https://cg.amarin.dev/stable/extensions/activitysim/kinds.html) | the options of each kind the extension's models run on |

