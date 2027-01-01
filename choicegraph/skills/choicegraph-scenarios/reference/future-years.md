<!-- Copied from docs/future-years.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Future years

**A future year is a scenario with its own people, land use and roads. What you try in that year is a scenario that starts from it**, and holds only what
it changes. So one project has today, 2050, and every policy of both.



**Coming from ActivitySim:** there, a future year is a second set of configs and data folders, and each policy of that year is one more copy.
Here the year is one small file, and each of its policies another.

## Write the year

```yaml
# scenarios/2050.yaml
description: people, jobs and roads of 2050
inputs:
  households: 2050/households
  persons: 2050/persons
  zones: 2050/land_use
skims: [skims.omx, 2050/roads.omx]
constants:
  costPerMile: 22
```

- **The files are the year's own.** They come from your land-use forecast, a population synthesizer and your road and transit networks: choicegraph
  makes none of them. They have the same columns as today's, so how `project.yaml` reads each table still holds.
- **Skims in a list lie over each other.** The run takes the road times from `2050/roads.omx`, and everything that this file does not have from `skims.omx`.
  A year with a whole set of its own names that alone: `skims: 2050/skims.omx`.
- **The coefficients stay as they are.** Most forecasts assume that people will weigh time and money as they do today. If yours does not, change a few under
  [`coefficients:`](scenarios.md#write-one).

## Write a policy of that year

`extends:` names the scenario that this one starts from:

```yaml
# scenarios/2050_dearer_driving.yaml
description: driving costs 30 cents a mile in 2050
extends: 2050
constants:
  costPerMile: 30
```

Name another file for the people of 2050 in `2050.yaml`, and every policy that starts from it reads that one too. `choicegraph status` then calls their runs stale.
A scenario starts from one other, which may start from another itself. Without `extends:` it starts from the project.

## What a run reads

The nearest file that sets a value gives it:

| | The project | `2050` | `2050_dearer_driving` | Its run reads |
| --- | --- | --- | --- | --- |
| **People, land use, roads** | today's | 2050's | | 2050's |
| **`costPerMile`** | 18.29 | 22 | 30 | **30** |
| **Every coefficient** | estimated | | | the project's |

`choicegraph config` names the file that each setting comes from:

```console
$ choicegraph config . --scenario 2050_dearer_driving
bay_area: . with scenarios/2050_dearer_driving.yaml over scenarios/2050.yaml
  skims                  ["skims.omx", "2050/roads.omx"]  scenarios/2050.yaml
  inputs.persons         {"file": "2050/persons", "rena…  scenarios/2050.yaml; rename: activitysim/mtc
  constants.costPerMile  30                               scenarios/2050_dearer_driving.yaml
  constants.walkSpeed    3.0                              activitysim/mtc
  ...
```

Each kind of value goes over the one below it in its own way:

| In the file | What goes over what |
| --- | --- |
| `constants:` | a constant by its name, and a table's by each of its keys |
| `coefficients:` | a coefficient by its name and index, so 2050 may change one purpose and its policy another |
| `inputs:` | a table's entry by its keys: another `file:` keeps the `rename:` below it |
| `skims:` | the files as a whole. The numbers under `times:` go one pattern at a time, and a skim that two files scale takes the nearest number |
| `options:` | an option by its name |

## Run and compare

```console
$ choicegraph run .
$ choicegraph run . --scenario 2050,2050_dearer_driving
```

2050 goes first, because its policies [start from its road times and shadow prices](scenarios.md#starting-from-another-run), which saves passes. For a trial on fewer households give
a percent, `--sample 10%`: 5,000 households would be another share of 2050's than of today's, and `compare` refuses such a pair.

**`compare` puts each run beside that of the scenario it starts from**, so the change is what this one file does. `--base` puts them all beside one run, for another question:

| The question | The command |
| --- | --- |
| What do the years bring, and what does the policy do in 2050? | `choicegraph compare 2050,2050_dearer_driving` |
| What do the years and the policy bring together? | `choicegraph compare 2050_dearer_driving --base base` |


This is 50,000 households of the Bay Area beside a made-up 2050 with 30% more households and jobs. Beside today, dearer driving seems to bring more traffic, because of all who live there in 2050.

The first command prints both, each beside its own:

```console
$ choicegraph compare 2050,2050_dearer_driving
2050 beside base; 2050_dearer_driving beside 2050
note: 2050 has other households than base, 65,000 instead of 50,000. Totals hold that difference;
  shares and numbers per household or person do not

                                                       |               2050_dearer_
                                base           2050    |       2050         driving
trips in the matrices        356,869         +29.8% *  |    463,177          +0.03% *
households                    50,000         +30.0%    |     65,000               0  
persons                      131,787         +28.8%    |    169,701               0  
tours                        190,252    +28.3% ±1.2    |    244,004    -0.04% ±0.02  
trips                        476,946    +27.7% ±1.2    |    609,055     -0.2% ±0.03  
person_tours                 195,149    +28.3% ±1.2    |    250,432    -0.04% ±0.02  
person_trips                 489,138    +27.8% ±1.1    |    625,030     -0.2% ±0.03  
total_vmt                  2,444,653    +12.4% ±1.4    |  2,747,142      -7.7% ±0.2  
vmt_per_capita                  18.6    -12.7% ±1.2    |       16.2      -7.7% ±0.2  
tours_per_household_count        3.9     -1.3% ±1.0    |       3.85    -0.04% ±0.02  
trips_per_household_count       9.78     -1.7% ±1.0    |       9.62     -0.2% ±0.03  
```

**2050 has other households, and the note says so.** Totals hold that difference: more people drive more miles. Shares, and numbers per household or person, do not: each person
drives 12.7% less (`vmt_per_capita`).

**Between two years the range is wider.** Two scenarios of 2050 have the same people, so most of what chance does is the same in both and drops out of the change. Today and
2050 have different people, so the range holds the chance of both: here the miles change by 11.0% to 13.7% from today to 2050, and by 7.5% to 7.9% with the policy.

## In the app

Put the files of the year in a folder of their own, under the names that today's files have: `inputs/2050/households.csv` beside `inputs/households.csv`.
**New scenario**, on the Scenarios tab, offers the folder, and says which file it takes for each table:

![The form of a new scenario, called 2050: it starts from the project, its data is the folder inputs/2050/, and under that stand the files that it found for zones, households, persons and the skims](https://cg.amarin.dev/stable/_images/ui-future-folder.png)

**New scenario from it**, in the **⋯** menu of 2050, makes a policy of that year. The tree over the columns shows what starts from what. Each value is a band, from the
scenario that sets it over all that take it:

![The Scenarios sheet: 2050 hangs on the project, and 2050_dearer_driving and 2050_fast_transit on 2050. The files of 2050 are violet bands over all three, and the cost per mile is 22 in 2050, 30 in 2050_dearer_driving, and 22 from 2050 in 2050_fast_transit](https://cg.amarin.dev/stable/_images/ui-future-years.png)

Change the cost per mile of 2050, and 2050_fast_transit follows, while 2050_dearer_driving keeps its own 30. The bar at the bottom says so, and how many saved runs are
out of date. [More about the sheet](https://cg.amarin.dev/stable/ui-scenarios.html).

On the Results tab, tick the year and its policies, and each stands beside the one that it starts from. **Compared with** puts them all beside one instead:


![Three runs, each beside the one it starts from. 2050 has other households than base, 65,000 instead of 50,000. Vehicle miles: 2,444,653 in base, 12.4% more in 2050; 2,747,142 in 2050, 7.7% fewer with dearer driving there and 1.0% fewer with fast transit](https://cg.amarin.dev/stable/_images/ui-future-results.png)

## When 2050 is what you work from

[Make 2050 the project](new-base.md): today stays, as a scenario of it, and every scenario and saved run keeps its numbers. Or save 2050 as a project of its own.

## Read next

- [Scenarios](scenarios.md): every key of the file, and how to run and compare.
- [Input data](https://cg.amarin.dev/stable/models/inputs.html): how a table's entry is read.
- [How sure is a forecast?](how-sure.md): what the range holds, and what it doesn't.
