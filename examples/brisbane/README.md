# Brisbane, from open data

A model of South East Queensland (Brisbane, the Gold Coast, the Sunshine Coast and what lies between) that ActivitySim has no
example of. Everything comes from files that anyone can download: a travel survey, the map, the timetable and public statistics.

```mermaid
flowchart LR
  S["Travel survey<br>2017 to 2026"] --> T["Households, people,<br>tours and trips"]
  A["Census areas"] --> Z["2,121 zones"]
  P["Places on the map"] --> Z
  R["OpenStreetMap roads"] --> N["Network"]
  G["Translink timetable"] --> N
  Z --> N --> K["Travel times by car,<br>on foot, by transit"]
  T --> E["choicegraph estimate"]
  Z --> E
  K --> E
  E --> M["Fitted models"]
  M --> C["choicegraph calibrate"]
  T -->|"2025 and 2026"| C
  G2["People by zone,<br>ages, commutes"] --> H["Synthetic people<br>and jobs"]
  T --> H
  C --> X["choicegraph run"]
  H --> X
```

**The people are synthetic.** The census's tables of who lives and works where are not in yet. Until they are, a run is of households of
the survey, repeated until they add up to the real number of residents in each zone and the real ages in each suburb. It has no incomes,
and it does not know how the zones of a suburb differ. So it shows how the chain works. **Do not use it for a
forecast, a decision, or to say anything about a suburb or a group of people.** [More](../../docs/brisbane-run.md)

## Make it

From the repository's folder:

```bash
uv run --extra aequilibrae --with access-parser==0.0.6 --with rdata==1.1.0 --with fastexcel==0.22.0 python examples/brisbane/build.py
```

This downloads 420 MB, checks every file, and makes the zones, the network, the travel times, the synthetic people and the
survey's tables. Then fit any part and look at its report, run the models, and look at them:

```bash
cd examples/brisbane
uv run choicegraph estimate modes project          # writes project/runs/modes/estimation/report.md
uv run choicegraph run calibrated --name try --sample 100000              # about a minute; all of them: leave --sample out
uv run --extra aequilibrae python check.py calibrated/runs/try            # beside survey, tickets and census that it has not seen
uv run choicegraph ui calibrated
```

| Estimation | Models |
| --- | --- |
| `long_term` | cars owned, working from home, days a week worked from home |
| `days` | who goes to work or school, how many tours, who goes together |
| `modes` | mode of tours and trips |
| `destinations` | school, workplace, and where other tours go |
| `trips` | where the stops of a tour are |
| `times`, `work_times` | when tours leave, and leave for home |
| `stops` | stops on the way, tours from work |

The fitted values are in `project/coefficients/`. Those in `project/packages/activitysim/models/` are where the fits start.

The models are fitted on 2017 to 2024. `calibrated/` moves some of their constants until a run does what two thirds of the households of
2025 and 2026 did, in five stages: `homes`, `day`, `hours`, `tours` and `trips`. The other third is for the test.
[What moved, and how the test went](../../docs/brisbane-calibration.md)

## Get the same model again

- **The files are pinned.** [sources.csv](sources.csv) has the address, licence and SHA-256 of each. If a publisher has replaced
  one, the build stops and names it. It never goes on with other data without saying so.
- **Two publishers do not keep old files.** Translink writes each new timetable over the last, and Overture Maps deletes a release
  after about two months. So the build takes the timetable, the roads and the places from
  [our copies](https://github.com/asiripanich/choicegraph/releases/tag/brisbane-data-1). To take today's instead, name the file
  (`--new seq_gtfs.zip`), and expect other numbers.
- **Every estimate can be checked.** `build.py --estimate` fits all the models again from their starting values, in the order they
  need each other, and prints the largest difference from the values here. `--calibrate` does the same with the calibrations.

## What is in the folder

| File | What it does |
| --- | --- |
| [build.py](build.py) | runs everything below, in order |
| [sources.py](sources.py), [sources.csv](sources.csv) | downloads the files and checks them |
| [zones.py](zones.py) | joins 8,131 census areas into 2,121 zones and counts the places in each |
| [network.py](network.py) | roads, walks and transit lines |
| [skims.py](skims.py) | travel times between zones, with AequilibraE |
| [survey.py](survey.py) | the survey as households, people, tours and trips |
| [stops.py](stops.py) | what the survey's stops are for and when their trips leave, which a run draws from |
| [population.py](population.py) | the synthetic households and people |
| [jobs.py](jobs.py) | the number of jobs in each zone |
| [targets.py](targets.py) | what the survey of 2025 and 2026 says of the region, for the calibrations, and the households kept aside for the test |
| [check.py](check.py) | a run beside the households kept aside, Translink's tickets and the census |
| [project](project) | the models and their fitted values |
| [calibrated](calibrated) | the same models with the constants that the calibrations moved |
| [survey](survey) | the survey as a project, which the models are fitted on |

## Where the data come from

| Data | Publisher | Licence |
| --- | --- | --- |
| [Household travel survey](https://www.data.qld.gov.au/dataset/queensland-household-travel-survey-series) | Queensland Department of Transport and Main Roads | CC BY 4.0 |
| [Timetable](https://www.data.qld.gov.au/dataset/general-transit-feed-specification-gtfs-translink) | Translink | CC BY 4.0 |
| [Tickets](https://www.data.qld.gov.au/dataset/translink-origin-destination-trips-2022-onwards), October 2025 | Translink | CC BY 4.0 |
| Census areas (SA1, 2021) | Australian Bureau of Statistics, repackaged by [absmapsdata](https://github.com/wfmackey/absmapsdata) | CC BY 4.0 |
| [People](https://www.qgso.qld.gov.au/statistics/theme/population/population-estimates/regions) by SA1 and ages by SA2, June 2025 | Australian Bureau of Statistics, from the Queensland Government Statistician's Office | CC BY 4.0 |
| Journeys to work by SA4, census 2021 | Australian Bureau of Statistics, from the Queensland Government Statistician's Office | CC BY 4.0 |
| [Jobs by SA2 in the City of Brisbane](https://data.brisbane.qld.gov.au/explore/dataset/industry-employment-by-place-of-work/) | Brisbane City Council | CC BY 4.0 |
| Roads and paths | © OpenStreetMap contributors, cut from [Overture Maps](https://overturemaps.org) | ODbL 1.0 |
| Shops, schools, offices and other places | [Overture Maps](https://overturemaps.org) | CDLA Permissive 2.0 |
