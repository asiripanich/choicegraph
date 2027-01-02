# Brisbane, the TASHA way

**Here a home plans its day together: what they do, who has the car, and who drives whom.** So does TASHA, the model of Toronto by Eric
Miller and his group. [Brisbane, the TASHA way](../../../docs/brisbane-tasha.md) explains it, with a video, and says how close it comes to the
survey.

It is here to learn from. For a forecast use [../calibrated](../calibrated), whose people, zones and travel times it shares.

## Run it

Without a clone: `choicegraph new my_tasha --from brisbane-tasha`, then `choicegraph fetch my_tasha --all --run` and `choicegraph run my_tasha`. The app's New project
offers it as **Brisbane, the TASHA way**. Fitting and calibrating it again needs a clone.

From the repository's folder, after `uv run choicegraph fetch examples/brisbane/survey` and then `uv run choicegraph fetch examples/brisbane/calibrated`, for the roads:

```bash
P=examples/brisbane/tasha
uv run choicegraph run $P --name base --sample 100000                       # a minute. For all 3.8 million people leave --sample out
```

Beside the survey and `../calibrated`:

```bash
uv run choicegraph run examples/brisbane/calibrated --name models --flow models
uv run --extra aequilibrae python $P/compare.py
```

All the people need 8 to 9 GB of memory. With `--workers 4 --blocks 16` it is 4.5 GB.

## Fit and calibrate it again

Its coefficients are the result of these lines, so you need them only after a change. They need what [../build.py](../build.py) and [../targets.py](../targets.py) make:

```bash
uv run --extra aequilibrae --with access-parser==0.0.6 python $P/survey_days.py    # the survey's days as activities
uv run choicegraph estimate ways $P                   # once more with --accept to keep it. Then take, places and own
uv run python $P/outing_correlation.py                          # how often people come back the way they went
uv run --extra aequilibrae --with access-parser==0.0.6 python $P/targets.py
uv run choicegraph calibrate day $P --sample 20000    # once more with --accept to keep it. Then modes
```

## Known limits

- **Too many tours only to drive someone**: 148 for every 1,000 people, where the homes kept aside have 128. Most of the extra ones take
  a child to a shop, sport or a visit (21, and 3 in the survey's other homes), one child to or from school (53, not 40), or an adult
  (22, not 12).
- **Lifts by people of other homes** (a trip's `way` is `RIDE`) and to a station (`KISS_RIDE`) have no driver behind them. A tour that
  somebody makes only as a passenger has the mode `RIDE`, whoever drives.
- **Hours are not calibrated**, and tours from work are the ones of `../calibrated`.
- **A car left at a station**: 2 in 100 of those tours make one more stop by transit. Their way out and their way back can go through two
  different stations.
- **The cars don't go on the roads**: travel times are the survey's.

## What is in the folder

| File | What it does |
| --- | --- |
| [survey_days.py](survey_days.py) | tells each day of the survey as activities, and writes the shares that the planner draws from |
| [packages/tasha/models](packages/tasha/models) | the four new models, each with its coefficients: [own_activities](packages/tasha/models/own_activities.yaml), [activity_place](packages/tasha/models/activity_place.yaml), [take](packages/tasha/models/take.yaml) (what a tour takes from home) and [trip_way](packages/tasha/models/trip_way.yaml) (each trip without a car) |
| [day_planner.py](packages/tasha/day_planner.py) | puts activities into a day |
| [household_lifts.py](packages/tasha/household_lifts.py) | lifts, and the clock |
| [steps.py](packages/tasha/steps.py) | the steps of a run, which call the two above, and share the cars of a home as [the ActivitySim extension](../../../docs/extensions/activitysim/household-cars.md) does |
| [outing_correlation.py](outing_correlation.py) | fits how much of their luck the trips of one tour share |
| [targets.py](targets.py), [compare.py](compare.py) | what it is calibrated to, and how close it comes to the survey |

The method is from TASHA's papers and its documentation. No code of it is here.
