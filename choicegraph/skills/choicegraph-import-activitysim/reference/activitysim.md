<!-- Copied from docs/extensions/activitysim/index.md by scripts/update_skills.py. Edit that page, not this copy. -->

# ActivitySim models

**`choicegraph.extensions.activitysim` holds every model ActivitySim 1.6.0 registers, written for
choicegraph.** Car ownership, work from home, daily activity patterns, tour frequency, destination,
scheduling, mode choice and the rest run from the same specs and coefficients as in ActivitySim. A project
uses them by name, and changes only its own specs and coefficients.

To bring your own ActivitySim configs, see [Import your ActivitySim configs](import.md).
To see where each ActivitySim step stands, see [Coverage](coverage.md).


The MTC starter runs them in stages, from long-term choices down to single trips: `accessibility`,
`long_term`, `vehicles`, `daily_pattern`, `school_escorting`, `joint_tours`, `non_mandatory_tours`,
`tour_mode`, `atwork_subtours`, `trips` and `outputs`.

## In this section

| page | holds |
| --- | --- |
| [Coverage](coverage.md) | every model ActivitySim 1.6.0 registers, how choicegraph runs it, and the gaps |
| [Location models and accessibility](https://cg.amarin.dev/stable/extensions/activitysim/location-models.html) | workplace, school and destination choice with sampling, shadow pricing, and disaggregate accessibility |
| [Vehicles](https://cg.amarin.dev/stable/extensions/activitysim/vehicles.html) | vehicle type choice and vehicle allocation |
| [Telework](telework.md) | who works at home for some hours of the day, and for how long |
| [Park and ride](https://cg.amarin.dev/stable/extensions/activitysim/park-and-ride.html) | which lot a tour drives to, full lots, and the lots in destination choice |
| [School escorting](https://cg.amarin.dev/stable/extensions/activitysim/school-escorting.html) | the three escorting choices and the tours and trips they make |
| [Tours](https://cg.amarin.dev/stable/extensions/activitysim/tours.html) | mandatory tour scheduling, cross-border tours and joint tours |
| [Stops and trips](https://cg.amarin.dev/stable/extensions/activitysim/stops-and-trips.html) | stop frequency, trip purpose, destination, scheduling and mode |
| [Final tables](final-tables.md) | the step that writes ActivitySim's final_households, final_persons, final_tours and final_trips |
| [Kinds](https://cg.amarin.dev/stable/extensions/activitysim/kinds.html) | the options of each kind the extension's models run on |

## How a project uses them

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

## Steps that need no spec

ActivitySim's code between its models ships whole too, as steps that need no spec, such as `initialize_vehicles`
above. A package lists one by its name like any other; the step says what it reads and writes. One that has
settings takes them from its own file, and `lint` checks them:

```yaml
# models/school_escort_tours.yaml
with: {drop_off_order: time_home_to_school, pick_up_order: time_home_to_school_pm}
```

| step | what it does |
|---|---|
| `initialize_vehicles`, `scale_operating_cost` | [vehicles](https://cg.amarin.dev/stable/extensions/activitysim/vehicles.html) for each car a household owns; ABM3's cost per mile |
| `school_escort_participants`, `school_escort_tours`, `renumber_tours`, `school_escort_trips`, `school_escort_tour_modes`, `school_escort_trip_modes` | [school escorting](https://cg.amarin.dev/stable/extensions/activitysim/school-escorting.html) around its three choices |
| `trip_purpose_and_destination` | [another try](https://cg.amarin.dev/stable/extensions/activitysim/stops-and-trips.html) for the stops that found no zone |
| `parked_trip_ends`, `write_trip_matrices`, `trip_distances`, `write_tables` | the trip matrices with parked cars at their parking zones, and as OMX files, each trip's distance, ActivitySim's final tables |
| `disaggregate_accessibility`, `nearest_external_station` | [disaggregate accessibility](https://cg.amarin.dev/stable/extensions/activitysim/location-models.html); ABM3's nearest external station |

A project that extends a starter changes one of them, or any step, with `steps:` in its `project.yaml`
([changing one step](https://cg.amarin.dev/stable/concepts/packages.html#extending-another-project)), not a copy of `package.yaml`.

## Models that share a spec

When a model's choosers are only some rows of a table, `models.yaml` says which with
`filter:`, joined to the spec's own filter, and the choices are logged under the
model's own name. That is how ActivitySim's tour mode choice
and at-work subtour mode choice can share one `tour_mode_choice.yaml`, as they share it
in ActivitySim.

## The starters

`projects/mtc` in the extension is a starter project on ActivitySim's prototype_mtc
data, which `choicegraph new myregion --from mtc` extends (or copies, with `--copy`).
`projects/sandag` is SANDAG's ABM3 resident model on its small sample. They are
demonstrations and parity checks, not the scope: the extension covers every model
ActivitySim 1.6.0 registers. For another of ActivitySim's examples, such as
prototype_mwcog with its work from home and transit pass models,
[import it](import.md).

## Models

Every group below runs on the MTC starter unless it says otherwise. [Coverage](coverage.md) says how each was
checked against ActivitySim.

<details>
<summary>Plain choices: car ownership, work from home, telecommute, transit pass, free parking, vehicles, tour, subtour and trip mode, trip purpose</summary>

- Auto ownership, work from home, transit pass subsidy and ownership, free parking and telecommute frequency:
  done. Free parking runs on MTC, all of them in an [import](import.md) of prototype_mwcog.
- Telecommute status: done on SANDAG. It was checked on MWCOG's data with SANDAG ABM3's spec, its 2-3 days a week counted as 2.5. Over 3 seeds
  the share telecommuting by days a week is within 1.8 standard errors of days / 5.
- Vehicle type choice: done on MTC, from prototype_mtc_extended, one vehicle at a time by rounds without a
  timetable.
- Vehicle allocation: done on MTC, from prototype_mtc_extended, kind `allocation`.
- Joint tour composition: done on MTC.
- Tour mode and at-work subtour mode: done on MTC.
- Trip purpose: done on MTC, as a `probabilities:` table.
- Trip mode: done on MTC.

</details>

<details>
<summary>Location: workplace, school, destinations, trip destination, parking, park and ride, tour origin and destination</summary>

- Workplace and school: done, as destination models with a sample of 30 zones and the tour mode logsum.
  Shadow pricing is done for both (`location` kind: ctramp, daysim and simulation methods, checked on a small
  project).
- Joint tour, non-mandatory tour and subtour destination: done on MTC.
- Trip destination: done on MTC (stops kind), with trip purpose and destination's further tries (step
  `activitysim.trip_purpose_and_destination`).
- Tour origin and destination: done (od kind, from SANDAG's cross-border model, tested on a small project).
- [Park and ride](https://cg.amarin.dev/stable/extensions/activitysim/park-and-ride.html) lot: done, as a plain location model through the lot, with lots that fill up, lots for tours
  from work, and a lot drawn for each destination in the logsums. ActivitySim's settings for it all
  [import](import.md).
- Parking location: done, as a plain location model through the parking zone (`od: via: alt`). prototype_arc's
  spec, which its example leaves switched off, is in tests/data/parking_location, and the import
  [converts it](import.md#where-a-trip-parks). On that example with parking switched on and
  made-up parking zones, 1,000 households, all 4,207 trips park where ActivitySim's do
  ([`choicegraph compare activitysim`](import.md#6-check-that-it-chooses-the-same)).

</details>

<details>
<summary>Generation: mandatory, non-mandatory, joint and subtour frequency, stop frequency, school escorting</summary>

- The generation kind is done.
- Mandatory, joint, non-mandatory and at-work subtour frequency, and stop frequency: done on MTC.
- Joint frequency with composition: done, with SANDAG ABM3's spec. It runs on MTC in place of joint frequency
  and composition.
- School escorting's three choices and its escort tours and trips: done on MTC, from prototype_mtc_extended.

</details>

<details>
<summary>Scheduling: tour scheduling, probabilistic tour scheduling, trip scheduling, trip departure</summary>

- The round runner is done.
- Mandatory tour scheduling: done on MTC (a work step, then a school step).
- Joint, non-mandatory and subtour scheduling: done on MTC.
- Trip scheduling: done on MTC (departures kind).
- Trip scheduling choice and trip departure: done with ARC's specs, run on MTC in place of trip scheduling
  (leg_departures kind). `choicegraph import activitysim` writes both from ARC's configs (the alternatives file,
  the stop counts and the main leg's skims included), and ARC's trips run to trip mode choice.
- Probabilistic tour scheduling: done (start_end kind, from SANDAG's cross-border model, tested on a small
  project).

</details>

<details>
<summary>Group choices: daily activity pattern (CDAP), joint tour participation</summary>

- CDAP: done on MTC (cdap kind).
- Joint tour participation: done on MTC (participation kind).

</details>

<details>
<summary>Accessibility: zone and disaggregate accessibility</summary>

- Zone accessibility: done (accessibility kind).
- Disaggregate accessibility: done on MTC, from prototype_mtc_extended (step
  `activitysim.disaggregate_accessibility`, off by default).

</details>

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

