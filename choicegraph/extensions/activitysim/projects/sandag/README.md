# SANDAG ABM3 on choicegraph

SANDAG's resident model (ABM3), as ActivitySim runs it in
[ActivitySim/sandag-abm3-example](https://github.com/ActivitySim/sandag-abm3-example),
on that repository's small sample: 55,269 households in 874 small zones (MAZs) and 385
large ones (TAZs). It shows the models that SANDAG has and the other starter projects
don't. Every spec, coefficients file and constant here is this project's own; the
models themselves come from the activitysim extension.

| File | What it holds |
|---|---|
| `project.yaml` | Packages, base year, seed, where the input data is and which skims to use |
| `inputs.py` | Reads the land use, household and person CSV files, and makes the skim store between small zones |
| `packages/sandag/entities.yaml` | SANDAG's columns, and its annotate steps as derived columns |
| `packages/activitysim/package.yaml` | The models to run, in order |
| `packages/activitysim/models/` | One YAML spec and one coefficients CSV per model |

## Run it

```
git clone https://github.com/ActivitySim/sandag-abm3-example /tmp/sandag
git -C /tmp/sandag checkout 68b23d4
choicegraph run choicegraph/extensions/activitysim/projects/sandag --option data_dir=/tmp/sandag/data
```

## Two zone systems

SANDAG's road and transit skims are between large zones; its walk and bike values are
between pairs of small zones near each other. On the first run `inputs.py` puts both in
one skim store between small zones (5 GB for the sample). A pair's own value comes
first, then the value between its large zones, then 0 for a skim the large zones don't
have: ActivitySim's rule. This is for the sample only. The region has 24,333 small
zones, and a store between all of them would be thousands of gigabytes.

## Models so far

| ActivitySim step | Here | Checked against the repository's own ActivitySim results (100 households) |
|---|---|---|
| initialize_landuse, initialize_households | `inputs.py` and derived columns in `packages/sandag/entities.yaml` | Every column kept matches on all 874 zones, 100 households and 173 persons, except the three random ones (e-bike, two time factors) |
| compute_accessibility | `models/accessibility_peak.yaml`, `models/accessibility_offpeak.yaml` | All 11 columns match on all 874 zones |
| av_ownership, auto_ownership_simulate, work_from_home, external_worker_identification, transit_pass_subsidy, transit_pass_ownership, transponder_ownership, free_parking, telecommute_frequency, telecommute_status | `models/<name>.yaml` | Every choice is the same with ActivitySim's own random draws (`benchmarks/activitysim/scripts/sandag_replay.py`) |
| vehicle_type_choice | `models/vehicle_type_choice.yaml` | Written, not checked yet |
| cdap_simulate | `models/cdap.yaml` and the three specs it names | Every person's pattern and every household's joint tour pick is the same with ActivitySim's draws |
| mandatory_tour_frequency | `models/mandatory_tour_frequency.yaml` | Every person's choice is the same with ActivitySim's draws, and so are the tours made |
| mandatory_tour_scheduling | `models/mandatory_tour_scheduling_work.yaml`, `_school.yaml`, `_univ.yaml` | Every tour starts and ends at the same time with ActivitySim's draws |
| school_escorting | `models/school_escorting_outbound.yaml`, `_inbound.yaml`, `_outbound_cond.yaml` | Every choice is the same with ActivitySim's draws, and so are the bundles and tours made; the sample has only 6 households with children to escort |

The whole project does not run end to end yet: the models above read work places and
destination choice logsums, whose models come next (tour mode choice, then school, workplace
and external workplace location, then the disaggregate accessibilities). The check sets each
model's inputs from ActivitySim's saved tables, so it doesn't need them.
