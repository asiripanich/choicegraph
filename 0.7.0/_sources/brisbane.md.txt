# Brisbane, step by step

**This is how a city gets its first activity-based model, from files that anyone can download.** ActivitySim has no example of
Brisbane. We made one for the whole of South East Queensland, from a travel survey, a map and a timetable, and these pages say what we
did at each step, so that you can do the same for your city.

```{raw} html
:file: _generated/showcase/video-brisbane.html
```

![Six steps: find the data, turn the survey into tables, build the network, estimate the models, run them on people who add up to the census, and calibrate them to the newest survey](_static/brisbane/steps.svg)

| Step | What happens | Read more |
| --- | --- | --- |
| **1. Find** | A travel survey with places in it, small areas for zones, roads, and a transit timetable. | [Below](#find-the-data) |
| **2. Survey** | The survey's answers become households, people, tours and trips, with what each person chose. | [From survey to tables](brisbane-survey.md) |
| **3. Network** | Roads, walks and transit lines give the time between any two zones. | [Network and travel times](brisbane-network.md) |
| **4. Estimate** | `choicegraph estimate` fits every model to what the survey's people chose. | [The estimates](brisbane-estimates.md) |
| **5. Run** | Households of the survey are repeated until they add up to the census of each zone: 3.78 million people. The models choose a day for each, a home shares its cars, and a parent drives the child to school. A first run finds the faults that no fit shows. | [The first run](brisbane-run.md), [Whose car is it?](brisbane-cars.md), [Who takes the children to school?](brisbane-lifts.md) |
| **6. Calibrate** | `choicegraph calibrate` moves constants until a run does what the newest survey found. Then we test it on what it has not seen. | [Calibrate and test](brisbane-calibration.md) |
| **7. Traffic** | The run's own cars, with trucks and cars from outside, fill the roads. Where they are full a trip takes longer, and everybody chooses again. | [Its own traffic](brisbane-roads.md) |

**There is another way to model a day.** In [Brisbane, the TASHA way](brisbane-tasha.md) the same people plan their day at home together: what they do, who has the
car, and who drives whom.

**This model cannot forecast yet.** The number of jobs in each suburb is known only for the City of Brisbane, trucks and cars from outside the region
are stand-ins, and no traffic count has tested it.

## Try it

**Without installing anything:** Brisbane [runs in the no-install version](in-your-browser.md#brisbane-all-zones), on a computer with all 2,121 zones and 20,000 homes, or [as a small one](in-your-browser.md#two-examples), on a phone too.

The whole one needs a clone of the repository, 3 GB of disk and 16 GB of memory. The first command downloads the zones, people, travel times and survey
that we made, 298 MB. The second fits the mode choice models to 59,000 tours and 113,000 trips.

```console
$ uv run choicegraph fetch examples/brisbane/survey
$ uv run choicegraph estimate modes examples/brisbane/project
```

The files never change, so your numbers are the ones on these pages. They are in [a repository of their own](https://github.com/asiripanich/choicegraph-data),
with their credits. [Make the model again](brisbane-reproduce.md) shows how to build them from the public files.

## Find the data

A model needs these four things to be fitted, and people and jobs by zone to be run. The survey is the one that decides whether a city can be done: many are published without places, or with
areas too large to tell a walk from a drive.

| You need | For | Look for | In Brisbane |
| --- | --- | --- | --- |
| **A travel survey** | what people chose | a diary of a day for every member of a household, with both ends of each trip in small areas | [Queensland Household Travel Survey](https://www.data.qld.gov.au/dataset/queensland-household-travel-survey-series), 37,000 households, areas of about 400 people |
| **Small areas** | zones | the census's own, as the survey names them | 8,131 areas, joined into 2,121 zones |
| **Roads and places** | times, and what draws people | OpenStreetMap, anywhere in the world | [Overture Maps](https://overturemaps.org) |
| **A timetable** | transit times | a GTFS file, which most operators publish | [Translink](https://www.data.qld.gov.au/dataset/general-transit-feed-specification-gtfs-translink), 1,422 lines |
| **People and jobs** | whom to run it for | how many live and work in each small area, by age, work and size of household, from a census | the 2021 census of the [Australian Bureau of Statistics](https://www.abs.gov.au/census), its [estimates for 2025](https://www.qgso.qld.gov.au), and [Brisbane City Council](https://data.brisbane.qld.gov.au) for jobs |

Read the licence of each before you publish anything made from it. All of them here allow it, if you name the publisher, but for two small tables whose page states no licence: the ages and the journeys to work.

## What to decide first

These choices shaped everything after them. Each has the reason we made it.

- **Which years to fit on.** Every year that a model can use. A question asked only since 2020, such as working from home, gives a model
  only those years.
- **Which years to keep.** The newest, 2025 and 2026, are fitted on by nothing. They are for the calibration, and a third of them
  only for the test, because a model that is tested on what it was fitted to always looks good.
- **What to leave out.** What type of vehicle a tour takes, and who takes a child to sport or to a friend. Both can be added later.
- **How many zones.** Small in a city centre and larger outside, about 2,100 in all, so that a walk to the shops still leaves the zone.

```{toctree}
:hidden:

Survey <brisbane-survey>
Network <brisbane-network>
Estimates <brisbane-estimates>
Run <brisbane-run>
Cars <brisbane-cars>
School <brisbane-lifts>
Calibration <brisbane-calibration>
Traffic <brisbane-roads>
Reproduce <brisbane-reproduce>
The TASHA way <brisbane-tasha>
```
