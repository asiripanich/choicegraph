# The first run

**The census says who lives where, but not as a list of people.** It publishes counts for small areas. A model needs households: this
one has two parents who work, a child at school and one car. So we take the households of the travel survey and repeat them, until every
zone adds up to its census counts.

![The census of 2021 gives 17 numbers for each zone, and the Bureau's estimates the people and ages of 2025. The survey's households are repeated until every zone adds up to them, which makes 3.78 million people](_static/brisbane/population.svg)

| Each of the 2,121 zones has its real number of | From | How close, in the wrong zone |
| --- | --- | ---: |
| people of ten groups of age | census 2021, brought to the people and ages of June 2025 | 1% |
| workers | census 2021 | 0.2% |
| full-time students | census 2021 says where, the survey how many | 2% |
| households of one to six or more people | census 2021 | 0.2 to 1.6% |
| homes with one parent and children under 15 | census 2021 | 1.4% |
| houses, townhouses and flats | census 2021 says how many, the survey who lives in them | 1% |

**Real and not real.** The counts are real. Nobody in the list is a real person at a real address, which is why the tables of a run are named
`synthetic_households`, `synthetic_persons`, `synthetic_tours` and `synthetic_trips`.

## What the census showed

- **The survey hears from too few homes with one parent.** They are 7% of the survey's homes with children under 15, and 17% of the census's. The zones now
  have the census's number.
- **98,000 people live in no household**, 2.5% of all: in prisons, nursing homes, colleges and barracks. The survey never asks them, so they are
  not in a run. One zone in Wacol, with a prison, has 4,237 residents and 312 of them in homes.
- **New suburbs.** One zone near Caloundra had 361 people in the census and has 3,873 now. It grows with the people it had, and a zone that had almost
  nobody is taken to be like the rest of its suburb.

:::{warning}
**Do not use this run for a forecast or a decision yet.** How many jobs each suburb has is known only for the City of Brisbane, and no traffic count has tested the roads, which here are as busy as the survey
says. (In the calibrated models [their own trips make the traffic](brisbane-roads.md).) The census's count of jobs by suburb is not open until January 2027. The people have no incomes.
:::

## Run it

After the [build](brisbane-reproduce.md), from the repository's folder:

```console
$ uv run choicegraph run examples/brisbane/project --name try --sample 100000   # 30 seconds
$ uv run choicegraph run examples/brisbane/project --name base                    # everyone
$ uv run --extra aequilibrae python examples/brisbane/check.py examples/brisbane/project/runs/base
```

**Everyone took 4 and a half minutes and 3.3 GB of memory** on a machine with 4 cores: 3,780,582 people, 3.78 million tours and 8.74 million
trips. The last command compares the run with what no model was fitted on, and writes every number to `check.csv` in the run's folder.

**A run [uses every core](workers-memory-chunks.md#what-a-run-picks).** It put the 1.47 million households in 8 blocks, 4 at once. In one piece they take 12
minutes and 5.5 GB. We compared the two: every person, tour and trip came out the same.

## Is it any good?

This is the run of the models as they were estimated, before [the calibration](brisbane-calibration.md).

**The survey of 2025 and 2026** was kept aside. No model was fitted on it, and the charts show a third of its households, which are not
calibrated to either. (Some of the households that we repeat come from
it, so it is a test of what people do, and not of who they are.)

![Share of tours by mode, and tours for each 100 people by what they are for, in the survey of 2025 and 2026 and in the run](_static/brisbane/first-run.svg)

![Share of trips that leave in each half hour, in the survey and in the run](_static/brisbane/through-the-day.svg)

The model has the number of tours right to within 3%, and most modes to within a point. It is not right yet in these, which is what a calibration
is for:

| | Survey | Model |
| --- | ---: | ---: |
| tours of a driver with one other person | 22% | 20% |
| workers who are at home all week | 7.6% | 9.5% |
| trips that leave between 8:00 and 8:30 | 11.1% | 8.8% |
| trips that leave between 14:30 and 15:00, when many schools end | 6.4% | 5.0% |
| half of the tours to work go further than | 12.2 km | 15.0 km |

**The census** counted where people live and work in 2021.

![For ten areas, the share of workers who work in their own area and in the inner city, in the census and in the run](_static/brisbane/commutes.svg)

How many work in each area is given to the run. Who goes there is not, and **91% of the workers go between the same two areas** as on census
day. The rest go too far: in every area more people work close to home than the model says, which agrees with the distances in the survey.

## What only a run could show

A fit looks at one model at a time, with the survey's answers in front of it. A run gives each model what the one before it made. So run
early.

- **Those who work at home went out to work.** One model wrote yes or no, and the next looked for a word. Every fit was right, and the run
  had nobody at home all week. Comparing the day's tours with the survey showed it.
- **Two steps had no table.** What a stop is for and when its trips leave are in the survey, so no fit missed them. A run draws them from
  the survey's shares.
- **Too few people worked in Ipswich and too many in the inner city.** The map knows places and not jobs. Now each area gets its share of
  workers from the census, by [shadow prices](models/shadow-pricing.md).

- **Trips home came an hour late.** The survey says when somebody got home. In a run a tour ends in the half hour in which the last
  trip *leaves*. So the trips of children leaving school at 14:45 came after 15:00. No fit can see this, because the survey agrees with itself.
  The trips of each half hour, beside the survey's, showed it.
- **Stops were chosen with the travel times of the evening.** A trip gets its time after its stop has a place, so the model that places it read a
  time that was not there yet, and fell back on the last period. Now it reads the times of the tour.
- **Park-and-ride drove almost the whole way.** The survey says 15 minutes to a station and 40 on board. The travel times said 33 and 2, because driving
  towards the city looked quicker than any train. No fit complained: the time by car took the blame. We found it by comparing the two parts with the survey.
- **People drove without a licence.** One in 18 tours by a person driving alone was by somebody without one, and one in 600 in the survey. The fit learned how rarely
  the young drive, but nobody had told it why. The survey asks for the licence, so now the models do too.
- **Homes with no car were full of drivers.** The model of cars owned knew how many adults a home has, and not how many of them may drive. Where nobody
  has a licence, 93% of the survey's homes own no car, and 19% did in the run. The number of cars was right, but many were in the wrong homes. So people from homes with
  no car drove alone on 18% of their tours, and on 10% in the survey (5% with its weights). Now the model counts licences, and the run has 11%, and 12% after the calibration. We did not forbid it: the people of the survey
  with a licence and no car at home drove alone on 179 of their 782 tours, mostly to work, in a car that belongs to somebody else.
- **Adults without a licence went out like everybody else.** They drove somebody somewhere, or went along, on 14 of 100 days, and on 1 to 4 in the survey. The calibration then took the passengers and the walks
  away from everybody's tours to make up for it. Now the two models that say who goes out, and what for, know the licence.
- **People with a job who also study went to class about ten times too often.** The survey knows a school only of those who went there that day, and class was available only to people whose school is known. So
  of all who work and study, the fit saw nearly nobody who only went to work. Now what is available follows from who a person is, and never from what the survey saw them do.
- **Children rode to school with nobody at the wheel.** A child chose to ride, and nobody of the home chose to drive. In the survey someone of the home drives at that time for 96% of these rides, and in the run
  it was 37%. Every fit was right, because each looks at one person at a time. Now [a parent really drives them](brisbane-lifts.md).
- **One car was in two places.** Everybody chose a mode alone, so in 3% of the homes more cars were out at once than the home has, and in 1% of the survey's. No fit
  can see it, because each looks at one person at a time. Now [the home shares its cars](brisbane-cars.md), and no home has one too many out.

## What the census can still test

It counts the cars of each household, and no model was given those of a suburb. The test found a fault in the calibration. See [the calibration](brisbane-calibration.md#on-the-census-suburb-by-suburb).
