# Brisbane, from open data

A model of South East Queensland (Brisbane, the Gold Coast, the Sunshine Coast and what lies between) that ActivitySim has no
example of. Everything comes from files that anyone can download: a travel survey, the map and the timetable.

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
```

**There is no population yet.** The people and jobs of each zone come from the census, which is the next step. So the models are
estimated here on the survey, and cannot be run for the whole region, calibrated or validated.

## Make it

From the repository's folder:

```bash
uv run --extra aequilibrae --with access-parser==0.0.6 --with rdata==1.1.0 python examples/brisbane/build.py
```

This downloads 420 MB, checks every file, and makes the zones, the network, the travel times and the survey's tables. Then fit any
part, look at its report, and look at the model:

```bash
cd examples/brisbane
uv run choicegraph estimate modes project          # writes project/runs/modes/estimation/report.md
uv run choicegraph ui project
```

| Estimation | Models |
| --- | --- |
| `long_term` | cars owned, working from home, days a week worked from home |
| `days` | who goes to work or school, how many tours, who goes together |
| `modes` | mode of tours and trips |
| `destinations` | school, workplace, and where other tours go |
| `trips` | where the stops of a tour are |
| `times`, `work_times` | when tours leave and get back |
| `stops` | stops on the way, tours from work |

The fitted values are in `project/coefficients/`. Those in `project/packages/activitysim/models/` are where the fits start.

## Get the same model again

- **The files are pinned.** [sources.csv](sources.csv) has the address, licence and SHA-256 of each. If a publisher has replaced
  one, the build stops and names it. It never goes on with other data without saying so.
- **Two publishers do not keep old files.** Translink writes each new timetable over the last, and Overture Maps deletes a release
  after about two months. So the build takes the timetable, the roads and the places from
  [our copies](https://github.com/asiripanich/choicegraph/releases/tag/brisbane-data-1). To take today's instead, name the file
  (`--new seq_gtfs.zip`), and expect other numbers.
- **Every estimate can be checked.** `build.py --estimate` fits all the models again from their starting values, in the order they
  need each other, and prints the largest difference from the values here.

## What is in the folder

| File | What it does |
| --- | --- |
| [build.py](build.py) | runs everything below, in order |
| [sources.py](sources.py), [sources.csv](sources.csv) | downloads the files and checks them |
| [zones.py](zones.py) | joins 8,131 census areas into 2,121 zones and counts the places in each |
| [network.py](network.py) | roads, walks and transit lines |
| [skims.py](skims.py) | travel times between zones, with AequilibraE |
| [survey.py](survey.py) | the survey as households, people, tours and trips |
| [project](project) | the models and their fitted values |
| [survey](survey) | the survey as a project, which the models are fitted on |

## Where the data come from

| Data | Publisher | Licence |
| --- | --- | --- |
| [Household travel survey](https://www.data.qld.gov.au/dataset/queensland-household-travel-survey-series) | Queensland Department of Transport and Main Roads | CC BY 4.0 |
| [Timetable](https://www.data.qld.gov.au/dataset/general-transit-feed-specification-gtfs-translink) | Translink | CC BY 4.0 |
| Census areas (SA1, 2021) | Australian Bureau of Statistics, repackaged by [absmapsdata](https://github.com/wfmackey/absmapsdata) | CC BY 4.0 |
| Roads and paths | © OpenStreetMap contributors, cut from [Overture Maps](https://overturemaps.org) | ODbL 1.0 |
| Shops, schools, offices and other places | [Overture Maps](https://overturemaps.org) | CDLA Permissive 2.0 |
