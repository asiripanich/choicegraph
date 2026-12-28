<!-- Copied from docs/extensions/activitysim/coverage.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Coverage of ActivitySim 1.6.0

Every step ActivitySim 1.6.0 registers, and where it is here. "40 seeds" means that the step is in the comparison
of 40 runs a side of the starter MTC project with ActivitySim, on every model: 342 of 377 summaries are within two
standard errors, and [Match with ActivitySim](https://cg.amarin.dev/stable/parity.html) lists those that are not (the raw
results are in `benchmarks/activitysim/results/mtc_full_parity.json`).

Your own project can be checked choice by choice: `choicegraph compare activitysim` runs its models with a finished
ActivitySim run's tables and random numbers
([how](import-check.md#check-that-it-chooses-the-same)). The MTC starter was, on 10,000 households of the
whole region: every choice and column that differed came from one of ActivitySim's faults that the Gaps below name, and
one logsum was 0.007 off.

| ActivitySim step | Here | Checked against ActivitySim |
| --- | --- | --- |
| input_checker | the project's `inputs:` and entity checks | not compared |
| initialize_landuse, initialize_households | `inputs:` and derived columns in the project's entities | every column on MTC, and on the examples that [import](import-check.md#what-is-left-in-activitysims-examples) |
| compute_accessibility | `accessibility` (accessibility kind) | all 10 columns on MTC |
| initialize_proto_population, compute_disaggregate_accessibility | step `activitysim.disaggregate_accessibility` | MTC (prototype_mtc_extended) |
| school_location, workplace_location | `school_location`, `workplace_location` (location kind, shadow pricing) | 40 seeds |
| work_from_home, transit_pass_subsidy, transit_pass_ownership, telecommute_frequency | plain models | choice by choice on MWCOG's example, all the same |
| telecommute_status | plain model | MWCOG's data with SANDAG ABM3's spec, 3 seeds |
| telework_arrangement, telework_duration (in ActivitySim's main version, not in 1.6.0) | plain models ([telework](telework.md)) | choice by choice on MTC with made-up coefficients, all the same |
| auto_ownership_simulate, free_parking | `auto_ownership`, `free_parking` | 40 seeds |
| vehicle_type_choice, vehicle_allocation | plain and allocation kind | 40 seeds (allocation through tour mode) |
| cdap_simulate | `cdap` (cdap kind) | 40 seeds |
| mandatory_tour_frequency, mandatory_tour_scheduling | generation kind, round runner | 40 seeds |
| school_escorting | three plain models and the `activitysim.school_escort_*` and `activitysim.renumber_tours` steps | 40 seeds |
| joint_tour_frequency, joint_tour_composition, joint_tour_participation | generation, plain, participation kind | 40 seeds |
| joint_tour_frequency_composition | generation kind with `slots:` | utilities to 1e-12 and same tours on MTC with SANDAG ABM3's spec, 3 seeds |
| joint_tour_destination, joint_tour_scheduling | plain models | 40 seeds |
| non_mandatory_tour_frequency, non_mandatory_tour_destination, non_mandatory_tour_scheduling | generation kind, plain models | 40 seeds |
| tour_mode_choice_simulate | `tour_mode_choice` (mode kind) | 40 seeds |
| park_and_ride_lot_choice | plain model through the lot ([park and ride](https://cg.amarin.dev/stable/extensions/activitysim/park-and-ride.html)); lot capacity in the mode kind; a lot for each destination in the logsums | choice by choice on MTC with made-up lots, all the same |
| atwork_subtour_frequency, _destination, _scheduling, _mode_choice | generation kind, plain models | 40 seeds |
| stop_frequency | generation kind | 40 seeds |
| trip_purpose, trip_destination, trip_purpose_and_destination | plain, stops kind, step `activitysim.trip_purpose_and_destination` | 40 seeds (no trip fails on MTC, so the retries ran only in tests) |
| trip_scheduling | departures kind | 40 seeds |
| trip_scheduling_choice, trip_departure_choice | plain, leg_departures kind | same utilities to 3e-14 on MTC with ARC's specs |
| trip_mode_choice | plain model | 40 seeds |
| parking_location | plain model through the parking zone | choice by choice on prototype_arc, imported with parking switched on: all 4,207 the same |
| tour_od_choice, tour_scheduling_probabilistic, initialize_tours | od and start_end kinds; the project makes the tours | small project only |
| summarize | the core's `models/summaries.yaml`, and `summaries.*` python for distances, ratios and quantiles | ActivitySim's own expressions on the same MTC trips: all 24 outputs identical |
| write_trip_matrices | the core's `od_matrices` step and the steps `activitysim.write_trip_matrices` and, where trips park, `activitysim.parked_trip_ends` | ActivitySim's own preprocessor expressions on the same MTC trips: all 115 matrices identical. SANDAG ABM3's: its 205 tables over 25 files, with `tables:` naming them as ABM3 does, equal ABM3's expressions on the same trips. ARC's with parking: all 70 equal ActivitySim's, [but for its evening hours](import-check.md#what-is-left-in-activitysims-examples) |

## Gaps

- MTC's summaries have prototype_mtc's names and numbers, in choicegraph's layout: one
  row a cell, not a column a mode or purpose, and bins as `lo` and `hi`. The trip
  preprocessor's times and costs are not ported, since no output reads them.
- write_trip_matrices divides by one sample rate for the run, not by a sample_rate
  column that differs by household.
- The cross-border models have not run against ActivitySim's cross-border example,
  which needs SANDAG's own extension code, and no cross-border project ships here.
- Park and ride is checked with made-up lots, as no example of ActivitySim's has any.
- Parking location: no example ships parking data, so it is checked on made-up parking zones only.
- Shadow pricing: the simulation method can't start from saved prices. The ctramp method
  assumes the size term is log(1 + target) with a
  coefficient of 1.
- Value of time is drawn by a template, not ActivitySim's random draw.
- Disaggregate accessibility has no uniform-zone or k-means sampling of origins, and finds the
  nearest zone by a skim only.
- ActivitySim's CREATE_TABLES settings are replaced by templates, which the import takes from
  ActivitySim's own proto tables.
- In the MTC project, SANDAG's joint tour frequency with composition spec and the CDAP joint term read a
  shopping accessibility that is 0. The SANDAG project works it out.
- ARC's trip timing ignores escort trips.
- School escorting differs on purpose: tour duration is recomputed, an escortee
  dropped off only on the way back starts at school, a trip's num_escortees is a
  true count (ActivitySim gives 1 to every trip), the trips of an escorted university student
  keep the purpose univ (ActivitySim writes school), a pick-up tour of several children
  has the first school as its destination so its trips join up (ActivitySim uses the
  last), and the trip mode copy goes from the chauffeur to the child (ActivitySim's
  runs backwards: the driver takes the mode of the last child whose trip comes after the
  driver's in the trips table, and no child takes the driver's).
- ActivitySim's own faults, which the starters and an import do not repeat: a tour that school escorting moved still takes
  up its old hours in the models that read a person's free hours, and a count of tours times an hour is worked out in 8
  bits, where 8 times 16 is -128 (`non_mandatory_tour_scheduling`, for a person with six or more escort tours, or with
  three or more tours where the day has 48 periods: 2 of 1,409 tours on MWCOG's example). For the same reason
  a row such as `(df.duration ** 2) / 100` in a tour scheduling spec is wrong there from 12 hours on, as 144 is
  more than 8 bits hold.
- A trip back that found no hour is held to the last trip out when it tries again, in every tour alike. ActivitySim does so
  only while some tour of the run has a trip out left to place, so there the hour depends on other households.
- Transit skim eligibility (TRANSIT_SKIMS_FOR_ELIGIBILITY) is a zone column the
  project gives.
- The starter MTC project uses prototype_mtc's specs, so mode choice costs a mile
  (costPerMile) rather than the allocated vehicle's operating cost, and it leaves out
  prototype_mtc_extended's re-estimated non-mandatory scheduling and size terms.
- Full parity over 40 seeds leaves five cells over 3 standard errors (about 1
  expected). Three are trips by walking, by shared ride 3+ and by TNC alone, as ActivitySim copies the modes of
  escort trips the wrong way. Two are the shares of grade school students in zones 2 and 7, which are chance. The part-time worker gap seen over 10 seeds was chance: CDAP
  probabilities match ActivitySim's to 5e-8.
- A destination model's `cap_at_available: true` draws as ActivitySim does, which is
  no more often than the zones with size. With few such zones, such as two high
  schools, the few draws move the result: MTC's mean distance to high school is 0.94
  miles sampled and 0.965 choosing among every zone, in both.
  In a two-zone model the cap here counts the small zones with size, and ActivitySim's counts the
  large ones, so the two draw a different number of times where fewer than 30 zones have size.
- Trip scheduling ports the departure mode with `choose_most_initial` (logic version 1, as MTC runs it) and the relative
  mode (logic version 2, as SANDAG's ABM3 runs it), not `drop_and_cleanup` or the stop duration mode.
