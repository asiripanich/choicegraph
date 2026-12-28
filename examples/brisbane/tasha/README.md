# Brisbane, the way TASHA models a day

**An experiment. [../calibrated](../calibrated) is the model to use.** The people, zones and travel times are the same.

Most activity-based models choose tours, and then fill them with stops. TASHA, the model of Toronto by Eric Miller and his group, goes
the other way round: people choose what they want to do, the activities are put into the day one after another, and tours come out of
that. Then the home shares its cars. This folder does the same with choicegraph, on Brisbane's survey.

```mermaid
flowchart TB
  A["<b>Who</b> works, studies, goes out or stays home,<br>and who goes out together<br>(the models of ../calibrated)"]
  A --> B["<b>Work and school</b>: when they begin and end.<br>Some parents fit their hours to a child's"]
  B --> C["<b>Together</b>: when, where and for how long"]
  C --> D["<b>Alone</b>: errands, sport, visits.<br>In the free time of the day, or on the way"]
  D --> E["<b>Cars</b>: to those for whom they are worth most.<br>Never more out than the home owns"]
  E --> F["<b>Without a car</b>: a lift by someone of the home<br>who really drives, or another way for each trip"]
  F --> G["<b>The clock</b>: a train takes longer than a car,<br>so they leave earlier and get home later"]
```

## What it does better, and where it is behind

Neither model has seen these homes: they are the third of the survey of 2025 and 2026 that was kept aside.

| | Survey | ../calibrated | Here |
| --- | ---: | ---: | ---: |
| Homes with more cars out than they own | 0.6% | 2.1% | **0.0%** |
| Children driven to or from school while someone of the home drives | 98% | 37% | **95%** |
| Tours a person a day | 1.07 | 1.06 | 1.11 |
| Trips a person a day | 2.43 | 2.42 | 2.52 |
| of them, to take someone somewhere | 0.26 | 0.27 | 0.32 |

| How far the shares are from the survey's | Rest of the survey | ../calibrated | Here |
| --- | ---: | ---: | ---: |
| What tours are for | 2.8% | 3.0% | 6.4% |
| Mode of tours | 6.5% | 6.5% | 8.2% |
| Mode of trips, inside each kind of tour | 1.8% | 1.9% | 3.3% |
| Distance of tours | 11.2% | 11.7% | 12.1% |
| Hour that tours leave | 8.7% | 8.9% | 12.2% |
| Hour that tours are back | 9.6% | 9.5% | 9.6% |

The rest of the survey is there because two parts of one survey are never the same: no model can be expected to come nearer than that.
`../calibrated` was calibrated in five stages, hours and distances included, and this one in two: how much people do, and how they travel.

All of South East Queensland, 3.8 million people, takes 4 minutes on 4 cores, as long as `../calibrated`, but 8.0 GB of memory where `../calibrated` needs 3.0. With `--blocks 16` it is 4.9 GB and 4 minutes 26 seconds.

## Make it

From the repository's folder, after [../build.py](../build.py) and [../targets.py](../targets.py):

```bash
P=examples/brisbane/tasha
uv run --extra aequilibrae --with access-parser==0.0.6 python $P/days.py       # the survey's days as activities
uv run choicegraph estimate ways $P                   # and take, places, own: the coefficients here are their results
uv run python $P/same_way.py                          # how often people come back the way they went
uv run --extra aequilibrae --with access-parser==0.0.6 python $P/targets.py
uv run choicegraph calibrate day $P --sample 20000    # and then modes, with --accept to keep each
uv run choicegraph run $P --name try --sample 100000  # a minute. All people: leave --sample out
uv run --extra aequilibrae python $P/compare.py       # beside ../calibrated/runs/today and the homes kept aside
```

## What is as in TASHA, and what is not

| | TASHA | Here |
| --- | --- | --- |
| How much people do | drawn from tables of the survey | a choice: it depends on free time, cars, children and what is near |
| When, and for how long | drawn from tables, then moved, shortened or drawn again until it fits | the same |
| Where | chosen as the activity goes into the day, between the place before and the one after | the same |
| Tours | come out by themselves: people go home when there is time for it | the same |
| Cars and lifts | where the home's utility is largest. First drivers who are on the road anyway, then those at home | the same |
| Modes | each trip has its own, and a car that leaves home comes back | the same |
| Luck | normal errors | Gumbel errors, partly shared by the trips of one tour. So the choices are logit models that `choicegraph estimate` can fit |

## Known limits

- **Too many tours only to drive someone**: 151 for every 1,000 people, where the homes kept aside have 118. Most of the extra ones take
  one child to or from school (57, and 40 in the survey's other homes), a child to a shop, sport or a visit (16, not 3), or an adult
  (22, not 12). One reason: in the survey, a parent who drives a child to a shop, sport or a visit stays there too 9 times out of 10,
  and here 7 times.
- **Lifts by people of other homes** (`RIDE`) and to a station (`KISS_RIDE`) have no driver behind them.
- **Hours are not calibrated**, and tours from work are the ones of `../calibrated`.
- **A car left at a station**: the way out and the way back can go through two different stations, as in `../calibrated`.
- **The cars don't go on the roads yet**: travel times are the survey's.

## What is in the folder

| File | What it does |
| --- | --- |
| [days.py](days.py) | tells each day of the survey as activities, and writes the shares that the planner draws from |
| [packages/tasha/models](packages/tasha/models) | the four new models, each with its coefficients: [own_activities](packages/tasha/models/own_activities.yaml), [activity_place](packages/tasha/models/activity_place.yaml), [take](packages/tasha/models/take.yaml) (what a tour takes from home) and [trip_way](packages/tasha/models/trip_way.yaml) (each trip without a car) |
| [day.py](packages/tasha/day.py) | puts activities into a day |
| [cars.py](packages/tasha/cars.py) | shares the cars of a home |
| [household.py](packages/tasha/household.py) | lifts, and the clock |
| [steps.py](packages/tasha/steps.py) | the steps of a run, which call the three above |
| [same_way.py](same_way.py) | fits how much of their luck the trips of one tour share |
| [targets.py](targets.py), [compare.py](compare.py) | what it is calibrated to, and the tables above |

The method is from [TASHA's papers](https://tmg.utoronto.ca/wp-content/uploads/2025/09/ABM-Workshop_EJMiller_UNSW_Sept-02-25.pdf) and its
documentation. No code of it is here.
