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
  G2["Census of 2021,<br>people in 2025"] --> H["People and jobs<br>of each zone"]
  T --> H
  C --> X["choicegraph run"]
  H --> X
  X -->|"cars"| L["Traffic on the roads,<br>with trucks and cars<br>from outside"]
  L -->|"new times by car"| X
```

**The people add up to the census.** The census publishes counts and no answers. So a run is of households of the survey, repeated until
each zone has its real number of people of each age, workers, students and households of each size. None of them is a real person at a
real address, and they have no incomes. **Do not use it for a forecast or a decision yet:** jobs are known by suburb only in the City of Brisbane, trucks and cars from outside
are stand-ins, and no traffic count has tested the roads. [More](../../docs/brisbane-run.md)

**A home shares its cars.** Nobody takes one that is out already, a passenger takes none, and every car comes home.
[Whose car is it?](../../docs/brisbane-cars.md)

**A parent really drives the child to school**, on the way to work or only for it, so a policy for schools changes the parent's day too. `calibrated/scenarios/` has
two to try: pupils who live near their school walk or cycle, and high schools start 30 minutes later.
[Who takes the children to school?](../../docs/brisbane-lifts.md)

## Try it

From the repository's folder:

```bash
uv run choicegraph fetch examples/brisbane/survey        # the zones, the people, the travel times and the survey
uv run choicegraph fetch examples/brisbane/calibrated    # the roads
```

These download 541 MB from [the repository of the examples' data](https://github.com/asiripanich/choicegraph-data): the zones, the travel times, the people, the
roads and the survey's tables. Then fit any part and look at its report, run the models, and look at them:

```bash
cd examples/brisbane
uv run choicegraph estimate modes project          # writes project/runs/modes/estimation/report.md
uv run choicegraph run calibrated --name try --sample 100000 --flow models    # the models once, about a minute; all people: leave --sample out
uv run --extra aequilibrae choicegraph run calibrated --name loop --sample 100000   # and their own traffic: about 20 minutes
uv run --extra aequilibrae python check.py calibrated/runs/try            # beside survey, tickets and census that it has not seen
uv run choicegraph run calibrated --scenario faster_transit --base try --sample 100000 --flow models   # what would faster transit change?
uv run choicegraph compare faster_transit.models calibrated
uv run choicegraph run calibrated --scenario high_schools_later --base try --sample 100000 --flow models   # and a later start for high schools?
uv run choicegraph study how_sure calibrated --sample 20000 --flow models    # and how sure is that? 123 runs
uv run choicegraph ui calibrated
```

| Estimation | Models |
| --- | --- |
| `long_term` | cars owned, working from home, days a week worked from home |
| `days` | who goes to work or school, how many tours, who goes together |
| `rides` | who drives each child to school, and home |
| `modes` | mode of tours and trips |
| `destinations` | school, workplace, and where other tours go |
| `trips` | where the stops of a tour are |
| `times`, `work_times` | when tours leave, and leave for home, and how long a school run takes |
| `stops` | stops on the way, tours from work |

The fitted values are in `project/coefficients/`, and their errors in `project/estimations/*/covariance.csv`, for
[the range of a forecast](../../docs/how-sure.md#brisbane-a-forecast-with-its-range). Those in `project/packages/activitysim/models/` are where the fits start.

The models are fitted on 2017 to 2024. `calibrated/` moves some of their constants until a run does what two thirds of the households of
2025 and 2026 did, in six stages: `homes`, `rides`, `day`, `hours`, `tours` and `trips`. The other third is for the test.
[What moved, and how the test went](../../docs/brisbane-calibration.md)

## Make the same model again

```bash
uv run --extra aequilibrae --with access-parser==0.0.6 --with rdata==1.1.0 --with fastexcel==0.22.0 python examples/brisbane/build.py
```

This downloads 430 MB from the publishers, checks every file, and makes all the tables again in about 10 minutes. `check.py` needs what it leaves in `work/`.

- **Your numbers will differ a little.** Every file comes from its publisher, and two of them do not keep old files: Translink writes a new
  timetable over the last every day, and Overture Maps deletes a release of its roads and places after about two months. The build then
  takes the newest, and warns. [How much it changes](../../docs/brisbane-reproduce.md)
- **You can see which files are other ones.** [sources.csv](sources.csv) has the address, licence and SHA-256 of each that we used.
  Keep `work/data/` to make your own numbers again later (`--copies FOLDER`).
- **Every estimate can be checked.** `build.py --estimate` fits all the models again from their starting values, in the order they
  need each other, and prints the largest difference from the values here. `--calibrate` does the same with the calibrations.

## What is in the folder

| File | What it does |
| --- | --- |
| [build.py](build.py) | runs everything below, in order |
| [sources.py](sources.py), [sources.csv](sources.csv) | downloads the files and checks them |
| [zones.py](zones.py) | joins 8,131 census areas into 2,121 zones, counts the places in each, and draws the zones for the maps of the app |
| [network.py](network.py) | roads, walks and transit lines |
| [skims.py](skims.py) | travel times between zones, with AequilibraE |
| [loaded_roads.py](loaded_roads.py) | the roads that a run puts its cars on: fewer links, and the lanes, capacity and toll of each |
| [traffic.py](traffic.py) | the traffic that no household makes: vans, trucks, and cars from the towns around |
| [survey.py](survey.py) | the survey as households, people, tours and trips, and at which minute pupils leave |
| [stop_purposes.py](stop_purposes.py) | what the survey's stops are for and when their trips leave, which a run draws from |
| [census.py](census.py) | what the census says of each zone, brought to the people of 2025 |
| [population.py](population.py) | the households and people, who add up to it |
| [jobs.py](jobs.py) | the number of jobs in each zone |
| [targets.py](targets.py) | what the survey of 2025 and 2026 says of the region, and the census of its cars, for the calibrations, and the households kept aside for the test |
| [check.py](check.py) | a run beside the households kept aside, Translink's tickets and the census |
| [small_brisbane.py](small_brisbane.py), [browser_version.py](browser_version.py) | the data of the two Brisbanes that run [in a browser tab](../../docs/in-your-browser.md): one of whole suburbs, and one with every zone |
| [project](project) | the models and their fitted values, and [who may drive whom to school](project/packages/activitysim/school_runs.py) |
| [calibrated](calibrated) | the same models with the constants that the calibrations moved, in a loop with the roads |
| [survey](survey) | the survey as a project, which the models are fitted on |
| [tasha](tasha) | another way to model the same people: a home plans its day together, shares its cars and finds who drives whom |

## Where the data come from

| Data | Publisher | Licence |
| --- | --- | --- |
| [Household travel survey](https://www.data.qld.gov.au/dataset/queensland-household-travel-survey-series) | Queensland Department of Transport and Main Roads | CC BY 4.0 |
| [Timetable](https://www.data.qld.gov.au/dataset/general-transit-feed-specification-gtfs-translink) | Translink | CC BY 4.0 |
| [Tickets](https://www.data.qld.gov.au/dataset/translink-origin-destination-trips-2022-onwards), October 2025 | Translink | CC BY 4.0 |
| Census areas (SA1, 2021) | Australian Bureau of Statistics, repackaged by [absmapsdata](https://github.com/wfmackey/absmapsdata) | CC BY 4.0 |
| [People](https://www.qgso.qld.gov.au/statistics/theme/population/population-estimates/regions) by SA1 and ages by SA2, June 2025 | Australian Bureau of Statistics, from the Queensland Government Statistician's Office | CC BY 4.0 for the people; none is stated for the ages |
| [Census of 2021](https://www.abs.gov.au/census/find-census-data/datapacks), General Community Profile by SA1: people, households, work, cars | Australian Bureau of Statistics, from [a copy](https://github.com/Zoe-juwubafff/UQ_DATA7001Code_G14) on GitHub while its own site is closed, until January 2027 | CC BY 4.0 |
| Journeys to work by SA4, census 2021 | Australian Bureau of Statistics, from the Queensland Government Statistician's Office | none is stated |
| [Jobs by SA2 in the City of Brisbane](https://data.brisbane.qld.gov.au/explore/dataset/industry-employment-by-place-of-work/) | Brisbane City Council | CC BY 4.0 |
| Roads and paths | © OpenStreetMap contributors, cut from [Overture Maps](https://overturemaps.org) | ODbL 1.0 |
| Shops, schools, offices and other places | [Overture Maps](https://overturemaps.org) | CDLA Permissive 2.0 |
