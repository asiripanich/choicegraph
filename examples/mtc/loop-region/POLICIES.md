# Projects and policies to try on the whole region

Seventeen changes that a planning team might ask about, each as one [scenario](../../../docs/scenarios.md) for the project that `build.py` makes.
They are a stress test: do the results move the way a planner would expect, on every household of the Bay Area, with the roads and the
transit lines in the loop?

```bash
uv run python examples/mtc/loop-region/build.py WORK --households all --calibrated --shadow-pricing --other-traffic --transit
uv run python examples/mtc/loop-region/policies.py WORK               # writes the scenarios and their input files
cd WORK/project
choicegraph run --name base                                      # once
choicegraph run --scenario downtown_charge --option save.state=false
choicegraph compare downtown_charge                              # every figure beside the base run
python examples/mtc/loop-region/check_policies.py WORK                # from the repository: "ok" or "LOOK" for each run that has finished
```

`save.state=false` keeps a scenario's results only, which saves most of the disk. Keep the base run whole: the scenarios start from its
roads.

Build the project at the size you want, `--households 50000` for a trial. Don't make a big one smaller with `run --sample`: the
school places are counted for the project's own households.

## The cases

"Expected" is a planner's rule of thumb, written down before any of them had run and not taken from a study. A result outside it is
one to explain, not a fault yet. The ranges are in `check_policies.py`.

| scenario | what changes | expected against the base run |
| --- | --- | --- |
| **Prices** | | |
| `dearer_fuel` | driving costs half as much again, 27.4 cents a mile | car miles −3 to −15%, more transit |
| `double_tolls` | the tolls of the eight bridges doubled | bridge crossings −3 to −25% |
| `downtown_charge` | 5 dollars for each car trip into downtown San Francisco, 6 am to 7 pm | car trips into downtown −8 to −35% |
| `free_transit` | every fare is 0 | transit trips +15 to +70% |
| **Transit** | | |
| `bart_twice` | BART runs twice as often | BART boardings +10 to +60% |
| `geary_rail` | a rail line under Geary, every 5 minutes, in place of the 38R bus | boardings on Geary +20 to +200% |
| **Roads** | | |
| `bay_bridge_closed` | no cars between Oakland and Yerba Buena Island; the buses still cross | no car on the bridge, BART +3 to +80%, more hours on the road |
| `wider_101` | a lane more each way, San Francisco to San Jose | miles on US 101 +1 to +20% |
| **Land use** | | |
| `downtown_jobs_up` | a quarter more jobs in downtown San Francisco | people who work there +18 to +27%, more transit |
| `downtown_jobs_down` | a quarter fewer | people who work there −19 to −28%, less transit |
| `jobs_up_everywhere` | a fifth more jobs in every zone, nobody new to fill them | almost nothing: the workers are the same people |
| `recession` | a tenth of the workers lose their jobs, and each zone a tenth of its jobs | work tours −7 to −13% |
| `homes_near_transit` | a tenth more households, all in the city centres, and a tenth more jobs | transit trips +11 to +40%, car miles +2 to +9% |
| **Habits and packages** | | |
| `telework` | fewer full-time workers travel to work on a day | work tours −10 to −30% |
| `whole_package` | the downtown charge, free transit and the Geary line together | car trips into downtown −10 to −50% |
| **Extremes** | | |
| `same_again` | nothing | nothing moves: what a run changes by itself |
| `fuel_times_25` | driving costs 4.57 dollars a mile | car miles −45 to −97%, and the run finishes |

Money is in the model's own year-2000 dollars and cents.

## What these runs can't tell

- **Jobs don't bring workers.** Who works is in the persons file. More jobs move workers between zones; to add workers, add households, as
  `homes_near_transit` does.
- **Fares and park-and-ride times stay the input ones.** The loop works out new walk-to-transit times, not fares or drive-to-transit times. A new
  line brings nothing to people who drive to the station, and a place that had no service before has no fare. The gain of
  `geary_rail` is a lower bound for that reason.
- **Telework is a guess at a coefficient.** The scenario lowers one constant of the daily pattern model; check how far work tours fall
  before you call it a policy.
- **One run is one draw.** For a small change, run it with `--seeds` and compare the ranges.

## A smaller trial first

`choicegraph run --flow demand --scenario NAME --base BASE_RUN` runs the models alone, without the road and transit loop. It is quick, and enough to see a wrong sign
in the cases about prices and land use. The four about roads and transit lines need the loop. So do vehicle miles and boardings in the check.
