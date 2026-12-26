# The first run, on synthetic people

**The people in this run are made up.** The census tables that say who lives where are not open until January 2027. Until they are, we
give the models a synthetic population: households from the travel survey, repeated where people like them live. Its totals are real, and
nobody in it is.

![The people in each zone, the ages in each suburb and the sizes of households are known. The survey's households are repeated until they add up to them, which makes 3.88 million synthetic people](_static/brisbane/population.svg)

| Real | Made up |
| --- | --- |
| how many people live in each zone, June 2025 | which household lives in which zone |
| how many of each suburb are under 15, 15 to 64, and older | who of them works or studies, and in what industry |
| how many households of each size a council has, as the survey estimates it | how the zones of one suburb differ, beside their number of people |
| how many of the region's workers work in each of its eleven areas, 2021 | how many work in each zone of an area |

:::{warning}
**Do not use this run for a decision, or to say anything about one suburb or one group of people.** It has no incomes, it places
everybody in a household, also those in a nursing home or a college. It is good for trying the whole chain, for finding faults, and for learning how such a model is made.
:::

Every table of a run says so in its name: `synthetic_households`, `synthetic_persons`, `synthetic_tours` and `synthetic_trips`.

## Run it

After the [build](brisbane-reproduce.md), from the repository's folder:

```console
$ uv run choicegraph run examples/brisbane/project --name try --sample 100000   # 35 seconds
$ uv run choicegraph run examples/brisbane/project --name base                    # everyone
$ uv run --extra aequilibrae python examples/brisbane/check.py examples/brisbane/project/runs/base
```

**Everyone took 7 minutes and 4.3 GB of memory** on a machine with 4 cores: 3,884,487 people, 3.94 million tours and 9.17 million
trips. The last command compares the run with what no model was fitted on, and writes every number to `check.csv` in the run's folder.

**In blocks it is faster and smaller, and the same.** With `--blocks 4 --workers 2`, everyone took 5.4 minutes and 2.8 GB on that machine (the
calibrated models, against 8 minutes and 4.2 GB in one piece). We compared all of them: every person, tour and trip came out the
same. On a machine with less memory a run [splits itself](workers-memory-chunks.md).

## Is it any good?

This is the run of the models as they were estimated, before [the calibration](brisbane-calibration.md).

**The survey of 2025 and 2026** was kept aside. No model was fitted on it, and the charts show a third of its households, which are not
calibrated to either. (Some of the synthetic
households do come from it, so it is a test of what people do, and not of who they are.)

![Share of tours by mode, and tours for each 100 people by what they are for, in the survey of 2025 and 2026 and in the run](_static/brisbane/first-run.svg)

![Share of trips that leave in each hour, in the survey and in the run](_static/brisbane/through-the-day.svg)

The model has the number of tours right to about 4%, and most modes to within a point. It is not right yet in these, which is what a calibration
is for:

| | Survey | Model |
| --- | ---: | ---: |
| tours by car with two people | 27% | 24% |
| workers who are at home all week | 7.6% | 9.9% |
| trips that leave between 8:00 and 9:00 | 15.2% | 12.9% |
| trips that leave between 14:00 and 15:00, when schools end | 9.2% | 7.5% |
| half of the tours to work go further than | 12.4 km | 15.5 km |

**The census** counted where people live and work in 2021.

![For ten areas, the share of workers who work in their own area and in the inner city, in the census and in the run](_static/brisbane/commutes.svg)

How many work in each area is given to the run. Who goes there is not, and **91% of the workers go between the same two areas** as on census
day. The rest go too far: in every area more people work close to home than the model says, which agrees with the distances in the survey.

## What only a run could show

A fit looks at one model at a time, with the survey's answers in front of it. A run gives each model what the one before it made. So run
early, even on people who are not real.

- **Those who work at home went out to work.** One model wrote yes or no, and the next looked for a word. Every fit was right, and the run
  had nobody at home all week. Comparing the day's tours with the survey showed it.
- **Two steps had no table.** What a stop is for and when its trips leave are in the survey, so no fit missed them. A run draws them from
  the survey's shares.
- **Too few people worked in Ipswich and too many in the inner city.** The map knows places and not jobs. Now each area gets its share of
  workers from the census, by [shadow prices](models/shadow-pricing.md).

- **Trips home came an hour late.** The survey says when somebody got home. In a run the hour that ends a tour is the one in which the last
  trip *leaves*. So the trips of children leaving school at 14:45 came after 15:00. No fit can see this, because the survey agrees with itself.
  The trips by the hour, beside the survey's, showed it.

## When the census is in

Two tables change and no model does. `population.py` makes `households` and `persons`, and `jobs.py` the column `jobs` of the zones. With
the census, each gets its totals from better tables, and the columns stay as they are.
