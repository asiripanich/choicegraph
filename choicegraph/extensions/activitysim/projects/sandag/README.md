# SANDAG ABM3 on choicegraph

SANDAG's resident model (ABM3), as ActivitySim runs it in
[ActivitySim/sandag-abm3-example](https://github.com/ActivitySim/sandag-abm3-example),
on that repository's small sample: 55,269 households in 874 small zones (MAZs) and 385
large ones (TAZs). It shows the models that SANDAG has and the other starter projects
don't. Every spec, coefficients file and constant here is this project's own; the
models themselves come from the activitysim extension.

| File | What it holds |
|---|---|
| `project.yaml` | What runs, the two skim stores, and under `inputs:` which of the land use, household and person CSV files fills which table |
| `new.yaml` | The settings that `choicegraph new` lists, as comments, in the `project.yaml` of a project made from this one |
| `constants.yaml` | The taxi and ride-hail fares the mode choice specs read as `c.name` |
| `adapters.py` | Writes the skims between large zones and between pairs of small zones, and makes the NAICS code |
| `packages/activitysim/entities.yaml` | SANDAG's columns, and its annotate steps as derived columns; it adds to the extension's tables (keys and links) |
| `packages/activitysim/package.yaml` | The names of the models to run, in order |
| `packages/activitysim/models/` | One YAML file (the step's settings and the spec) and one coefficients CSV per model |

## Run it

```
git clone https://github.com/ActivitySim/sandag-abm3-example /tmp/sandag
git -C /tmp/sandag checkout 68b23d4
choicegraph run choicegraph/extensions/activitysim/projects/sandag --inputs-dir /tmp/sandag/data
```

## Two zone systems

SANDAG's road and transit skims are between large zones; its walk and bike values are
between pairs of small zones near each other. On the first run `adapters.py` writes each at
its own level (1 GB for the sample), and choicegraph looks small zones up in both
([two zone levels](../../../../../docs/two-zone.md)). A pair's own value comes first, then
the value between its large zones, then 0 for a skim the large zones don't have:
ActivitySim's rule.

## Models so far

A larger check, of 1,500 households with the same random draws and of 100,000 with two seeds a side, is in
[Match with ActivitySim](../../../../../docs/parity.md#san-diegos-model).

| ActivitySim step | Here | Checked against the repository's own ActivitySim results (100 households) |
|---|---|---|
| initialize_landuse, initialize_households | `inputs:` in project.yaml and derived columns in `packages/activitysim/entities.yaml` | Every column kept matches on all 874 zones, 100 households and 173 persons, except the three random ones (e-bike, two time factors) |
| compute_accessibility | `models/accessibility_peak.yaml`, `models/accessibility_offpeak.yaml` | All 11 columns match on all 874 zones |
| compute_disaggregate_accessibility | the `activitysim.disaggregate_accessibility` step, `models/proto_*.csv` | Work, shopping and other discretionary parts, each by number of cars. Both sides sample 100 destinations with their own draws: over the 100 households the three work columns differ by 0.01 or less on average (standard deviation 0.07) and correlate at 0.993 or more; the six shopping and discretionary ones by 0.06 or less (standard deviation 0.27 to 0.49) and at 0.945 or more |
| av_ownership, auto_ownership_simulate, work_from_home, external_worker_identification, transit_pass_subsidy, transit_pass_ownership, transponder_ownership, free_parking, telecommute_frequency, telecommute_status | `models/<name>.yaml` | Every choice is the same with ActivitySim's own random draws (`benchmarks/activitysim/scripts/sandag_replay.py`) |
| school_location, workplace_location | `models/<name>.yaml` | Every choice is the same, when the check also draws its sample in ActivitySim's two steps (large zones, then small zones within them) and follows its shadow pricing. choicegraph itself samples small zones directly. Workplace shadow pricing works here and not in the example: see [Workplace shadow pricing](#workplace-shadow-pricing) |
| external_workplace_location | `models/external_workplace_location.yaml` | Written, not checked: the saved run has no external worker |
| tour_mode_choice_simulate | `models/tour_mode_choice.yaml` | Every choice and logsum is the same. ABM3 later gives 7 escorted children's school tours their chauffeur's mode, as `activitysim.school_escort_tour_modes` does here |
| vehicle_type_choice, adjust_auto_operating_cost | `models/vehicle_type_choice.yaml`, the `activitysim.scale_operating_cost` step | Every vehicle's type and cost per mile is the same |
| cdap_simulate | `models/cdap.yaml` and the three specs it names | Every person's pattern and every household's joint tour pick is the same with ActivitySim's draws |
| mandatory_tour_frequency | `models/mandatory_tour_frequency.yaml` | Every person's choice is the same with ActivitySim's draws, and so are the tours made |
| mandatory_tour_scheduling | `models/mandatory_tour_scheduling_work.yaml`, `_school.yaml`, `_univ.yaml` | Every tour starts and ends at the same time with ActivitySim's draws |
| school_escorting | `models/school_escorting_outbound.yaml`, `_inbound.yaml`, `_outbound_cond.yaml` | Every choice is the same with ActivitySim's draws, and so are the bundles and tours made; the sample has only 6 households with children to escort |
| joint_tour_frequency_composition | `models/joint_tour_frequency_composition.yaml` | Every choice is the same with ActivitySim's own random draws (14 households) |
| external_joint_tour_identification | `models/external_tour_identification.yaml` | Every choice is the same (19 joint tours, 2 of them external) |
| joint_tour_participation | `models/joint_tour_participation.yaml` | The same 38 people go. All were in households of two, who must both go, so the draws decide nothing; the probabilities equal those of ABM3's own spec for made-up parties of every kind in all 100 households |
| joint_tour_destination | `models/non_mandatory_tour_destination.yaml` | With ActivitySim's sampled zones and draws every choice is the same (17 tours within the region) and the logsums agree to 3e-7 |
| external_joint_tour_destination | `models/external_tour_destination.yaml` | The same 2 stations and logsums (to 4e-7) once the correction for how often a station was drawn, which ABM3 leaves out of this spec, is taken out for the check |
| joint_tour_scheduling | `models/joint_tour_scheduling.yaml` | Every tour starts and ends at the same time with ActivitySim's draws (19 tours), and the utilities equal those of ABM3's own spec for made-up tours of every type and party at all 1,176 times |
| non_mandatory_tour_frequency | `models/non_mandatory_tour_frequency.yaml` | Everybody (147) chooses the same combination, and the extra tours drawn next and the numbering give the same 214 tours; the utilities equal those of ABM3's own spec for 1,600 made-up persons |
| external_non_mandatory_identification | `models/external_tour_identification.yaml` | Every choice is the same (127 non-mandatory tours, 1 of them external) |
| non_mandatory_tour_destination | `models/non_mandatory_tour_destination.yaml` | With ActivitySim's sample of zones and draws, every tour goes to the same zone (117 tours, escorting children to school apart) and its logsum is within 4e-7 |
| external_non_mandatory_destination | `models/external_tour_destination.yaml` | The one external tour leaves by the same station, with the sample correction taken out as for external_joint_tour_destination |
| non_mandatory_tour_scheduling | `models/non_mandatory_tour_scheduling.yaml` | Every tour starts and ends at the same time with ActivitySim's draws (127 tours, 9 of them to take children to or from school). As in ABM3, a tour to take children to or from school is unlikely (-50), not unavailable, at other times than school escorting gave it, so a chauffeur whose own tours overlap that time still gets one that fits |
| vehicle_allocation | `models/vehicle_allocation.yaml` | Every vehicle and its cost per mile is the same, at all three occupancies |
| atwork_subtour_frequency | `models/atwork_subtour_frequency.yaml` | Every choice is the same |
| atwork_subtour_destination | `models/atwork_subtour_destination.yaml` | Every choice is the same, with ActivitySim's own sample of zones. Some logsums differ (by up to 0.12 in a run of 1,500 households, where 1 of 251 subtours goes elsewhere), as ABM3 takes the terminal time and the densities at the start of a subtour from the home zone, not the workplace |
| atwork_subtour_scheduling | `models/atwork_subtour_scheduling.yaml` | Every choice is the same |
| atwork_subtour_mode_choice | `models/tour_mode_choice.yaml`, as for tours | Every choice is the same, and the logsums |
| stop_frequency | `models/stop_frequency.yaml`, then `activitysim.school_escort_trips` | Every choice and all 641 trips are the same. ActivitySim starts 2 trips home from school at home (children who went alone and are picked up); here they start at school |
| trip_purpose | `models/trip_purpose.yaml` | Every choice is the same |
| trip_destination | `models/trip_destination.yaml` and `models/trip_destination_sample.yaml`, then `activitysim.trip_purpose_and_destination` | Every choice is the same, and the logsums to 3e-5, once the trip mode logsums read the zones ABM3 reads: for the legs to and from a stop it takes terminal times, walks to transit and densities from where the trip starts and the half tour ends, not from the stop. Here each leg reads its own two ends (and both share one ride-hail draw), which moves 40 of 165 stops |
| trip_scheduling | `models/trip_scheduling.yaml`, with `relative: true` | Every trip leaves in the same half hour: the 160 that draw when they leave, and the rest, which leave with their tour. School escort trips keep the time escorting gave them |
| trip_mode_choice | `models/trip_mode_choice.yaml`, then `activitysim.school_escort_trip_modes` | Every choice is the same, and the logsums to 1e-6. ActivitySim then gives 5 chauffeurs the mode of the child they take (so its children are never drive alone); here the child takes the chauffeur's, and a trip that carries children cannot be drive alone (at 50,000 households choicegraph without that rule had 1,052 drive-alone trips by children under 16, ActivitySim none) |
| parking_location_choice | `models/parking_location_choice.yaml` | All 121 drive trips to zones that charge for parking park in the same zone. ABM3's four segments share their coefficients, so here they are one, and its two parking cost rows, the same for every zone a trip can park in, are left out |
| write_trip_matrices | the `trip_matrices` `od_matrices` step and `activitysim.write_trip_matrices`, with `models/trip_matrices.yaml` | The 25 OMX files of ABM3's `write_trip_matrices.yaml` in the run's `outputs/activitysim/` (autotrips by period and value-of-time bin, trantrips and nmottrips by period), with its 205 tables, between large zones. Every table equals the sum of ABM3's own expressions over choicegraph's trips, cell by cell; against ActivitySim's trips the tables are all present, and each group's total is within what the two sets of draws give |

## Workplace shadow pricing

Here workers choose their workplace with the simulation method of shadow pricing, as ABM3's
`shadow_pricing.yaml` asks: zones that draw more than their share of jobs close, and some of their
workers choose again. In the example repository's ActivitySim run this never happens. Its
`shadow_pricing.yaml` has no `SEGMENT_TO_NAME`, so ActivitySim looks for the workers' segment in
`income_segment` (1 to 4) and compares it with the occupation names of `SEGMENT_IDS`. Nothing matches,
no worker chooses again, and iterations 2 to 10 leave every choice as the first one made it (413 zones
fail the fit each time). School location's segments do match, so its shadow pricing works on both sides.

On the first 50,000 households (2026-12-16, ActivitySim 1.6.0):

| Run | Home to work, mean miles | Workers per zone against jobs (correlation) |
|---|---|---|
| ActivitySim, example as shipped | 1.74 | 0.87 |
| choicegraph without workplace shadow pricing | 1.76 | 0.87 |
| ActivitySim with `SEGMENT_TO_NAME: {school: school_segment, workplace: occupation}` | 1.84 | 0.995 |
| choicegraph (this project) | 1.87 | 0.99 |

The distance distributions of the first two agree (KS statistic 0.003), and so do the last two on the same
households (0.003); two seeds of choicegraph differ by 0.005. Workers who fill the jobs where they are pull
the average commute up by about 7%.

With `SEGMENT_TO_NAME` set, ActivitySim skips 617 of the 50,000 households: once every zone with military jobs
has closed, the military workers it moves have no open zone, and it drops their households. Here a closed zone
is a utility adjustment of -999, so such a worker chooses among the closed zones they can work in.

## Trip matrices

Written as ABM3 does, in `outputs/activitysim/` of the run: `autotrips_<period>_<low|med|high>.omx` (SOV, SR2 and SR3,
with and without a transponder, by the bin of the person's value of time), `trantrips_<period>.omx` (walk,
park and ride, kiss and ride and ride-hail access to local, premium and mixed transit, drive access split into
out and in) and `nmottrips_<period>.omx` (walk and bike), for the periods EA, AM, MD, PM and EV. A joint trip
counts all its participants and a shared ride divides by ABM3's occupancy (2.0 and 3.33). As in ABM3, taxi, ride-hail
and school bus trips are in no matrix. The value of time and its bins are columns of the trips (`entities.yaml`), which
trip mode choice and the matrices both read.

A run on some of the households (`--sample 5000`) divides its trips by the share of the households it drew, so the
matrices hold everyone's trips, as ABM3 does with its `sample_rate`.

On the first 50,000 households of the sample (`--sample 50000`; 4 vCPU, 16 GB cloud machine, skims already built) the
project runs every model, through parking location and the trip matrices, in about 4.3 minutes with a peak of 2.4 GB
(318,000 trips). Trip destination takes the longest (65 s). Summing the trips into matrices and writing the 25 files takes 1.5 seconds and
adds nothing to the peak. ABM3 has no summarize step, so this is the whole resident model.

## Summaries

`models/summaries.yaml` has the summaries of the MTC starter, for `choicegraph compare` and the Results tab of `choicegraph ui`: trips by mode, purpose and
half hour, and the distance driven, in all, per person and by zone.
