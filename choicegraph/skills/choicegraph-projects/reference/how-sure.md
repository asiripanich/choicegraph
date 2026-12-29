<!-- Copied from docs/how-sure.md by scripts/update_skills.py. Edit that page, not this copy. -->

# How sure is a forecast?

**A forecast is a range, not a number.** choicegraph shows how far chance could move each result by itself, and works out the rest when you ask.


![Three doubts of a forecast. Chance is shown by itself, by choicegraph compare. The errors of the coefficients and the inputs take a study, made when you ask. The model itself is in no range: test it on what it has not seen](https://cg.amarin.dev/stable/_images/how-sure.svg)

| The doubt | Where you see it | More households |
| --- | --- | --- |
| **Chance**: which random numbers were drawn, and which households are in the run | [on every comparison](#chance-shown-by-itself) | make it smaller |
| **The coefficients**: a survey asked some people and not all | in [a study](#coefficients-and-inputs-when-you-ask) | leave it as it is |
| **The inputs**: travel times, prices, next year's fares | in the same study | leave it as it is |
| **The model itself** | [in no range](#the-model-itself-in-no-range) | leave it as it is |

A run of the whole region has almost no chance left in it. It looks sure, and says nothing yet about the other three.

## Chance, shown by itself

`choicegraph compare`, its files and the [Results tab of the browser app](ui-results.md#compare) give each change its range, from one run of each side:


**How to read it.** Other random numbers, and other households like these, would leave the change in its range 95 times in 100. A change with 0 in its range is
marked `?`, and has a hollow dot: it may be chance.

**How it is worked out.** Two runs of the same households and random numbers differ only where the scenario changed something. `compare` shares the households out into 100
lots and sees how differently the lots changed. If a few households make the whole change, other households could have made another one, and the range is wide.

**Is it right?** We ran 5,000 households with 8 or 10 seeds and set the range of one pair beside what the seeds really did:

| Runs | Changes that lie in their range | How wide it is, beside what the seeds say |
| --- | ---: | ---: |
| no loop, no shadow prices | 95 of 100 | the same |
| with shadow prices | 94 of 100 | the same |
| with a road loop | 93 of 100 | 5% wider |

### When to run several seeds

`compare` marks a number with `*` when the households alone can't tell its range: traffic on the roads, riders of a transit line, and the trips in the matrices. Run
both sides with several seeds, and these get a range too:

```console
$ choicegraph run . --seeds 4
$ choicegraph run . --scenario dearer_driving --seeds 4
$ choicegraph compare dearer_driving
```

The runs are saved to `runs/base/seed_0` to `seed_3`, and the same under `runs/dearer_driving/`. Here are 200 households (`--sample 200`) over 4 seeds, in runs named
`base_200` and `dearer_200`:

```console
$ choicegraph compare dearer_200 --base base_200
dearer_200 beside base_200

                           base_200  dearer_200            change               range
trips in the matrices        36,003      35,831    -172.0 (-0.5%)      -1.2% to +0.3% ?
tours                         770.5       768.8     -1.75 (-0.2%)      -0.7% to +0.3% ?
trips                         1,900       1,892      -7.5 (-0.4%)     -0.8% to -0.02%  
person_tours                  792.5         791      -1.5 (-0.2%)      -0.8% to +0.4% ?
person_trips                  1,954       1,946      -7.5 (-0.4%)     -0.8% to -0.02%  
total_vmt                     9,683       9,027    -656.3 (-6.8%)     -10.9% to -2.7%  
vmt_per_capita                 18.1        16.8     -1.23 (-6.8%)     -11.0% to -2.6%  
tours_per_household_count      3.96        3.96   -0.0075 (-0.2%)      -0.8% to +0.4% ?
trips_per_household_count      9.77        9.73   -0.0375 (-0.4%)     -0.8% to -0.02%  

trips_by_mode_count (sum)
  BIKE                         21.5          26     +4.5 (+20.9%)     +6.8% to +35.1%  
  DRIVEALONEFREE              736.8         714     -22.8 (-3.1%)      -4.1% to -2.0%  
  DRIVE_LRF                       8           8                 0    -36.3% to +36.3% ?
  SHARED2FREE                 342.5       348.8     +6.25 (+1.8%)      +1.0% to +2.6%  
  SHARED3FREE                 291.8       279.2     -12.5 (-4.3%)     -10.4% to +1.8% ?
  TNC_SHARED                     35        37.2     +2.25 (+6.4%)     -9.9% to +22.8% ?
  WALK                        242.5       246.5        +4 (+1.6%)      -1.0% to +4.3% ?
  WALK_LOC                     78.5        85.5        +7 (+8.9%)     +5.2% to +12.6%  
  and 12 rows that changed less

means over 4 seeds; ? marks a change that may be chance: the range that holds it 95 times in 100 has
  0 in it
```

That is enough to say that dearer driving cuts driving: the range of `total_vmt` stays below zero.

<details>
<summary>How the seeds are paired, and what the files have</summary>

Seed 3 of the scenario is paired with seed 3 of the base. The change is the mean over the pairs, and the range is that mean plus or
minus Student's t times the standard error of the pairs' changes. It needs 3 seeds or more. With fewer, the range is that of the households.

In the CSVs each `<value>_change` has `<value>_low` and `<value>_high` beside it. `compare.json` says under `ranges` what they are worked out from (`worked_out_from`), and
which numbers have none (`without`).

`--seeds N` runs the project's `seed:` and the ones after it; `--seed K` sets the first, or the seed of one run. A
sampled run draws its households again with each seed, so the range covers the sample too. `Project.load("runs/base/seed_3")` opens
the run of one seed, and `compare dearer_driving/seed_3` compares one pair.

</details>

## Coefficients and inputs, when you ask

This range takes many runs, so it is made only when you ask for it. A [study](studies.md) runs the project again and again with other coefficients and inputs, each as far
from yours as it could well be:

```yaml
# studies/how_sure.yaml
runs: 60
scenarios: [faster_transit]
vary:
  estimations: [modes, destinations]                       # by the errors that `choicegraph estimate` found
  skims:
    "CAR_TIME": {from: -10%, to: +10%, name: car times}    # by as much as you think it could be off
```

- **The errors of the coefficients are known**, when you fitted them to a survey. The fit leaves them in the project, with which coefficients
  [go together](studies.md#coefficients-that-you-estimated).
- **Those of the inputs are mostly your guess.** Say so when you show the range.

## Brisbane: a forecast with its range

What if every bus, train, tram and ferry in [Brisbane](https://cg.amarin.dev/stable/brisbane.html) were 20% quicker? `WALK_TRANSIT` is a trip by one of them with a walk to the stop:

```console
$ choicegraph compare faster_transit.models
faster_transit.models beside models

                         models  faster_transit.models          change               range

trips_by_mode (share)
  BIKE                     1.4%                   1.4%       -0.05 pts   -0.1 to -0.02 pts  
  DRIVEALONE              46.0%                  45.6%        -0.5 pts    -0.5 to -0.4 pts  
  KISS_RIDE                0.7%                   0.8%        +0.1 pts   +0.05 to +0.1 pts  
  PARK_RIDE                1.4%                   1.6%        +0.2 pts    +0.2 to +0.3 pts  
  SCHOOL_BUS               0.9%                   0.9%       -0.03 pts    -0.1 to 0.00 pts  
  SHARED2                 21.7%                  21.4%        -0.2 pts    -0.3 to -0.2 pts  
  SHARED3                 17.0%                  16.8%        -0.2 pts    -0.3 to -0.1 pts  
  WALK_TRANSIT             3.1%                   3.8%        +0.7 pts    +0.6 to +0.8 pts  
  and 2 rows that changed less
```

Chance hardly matters here: +0.6 to +0.8 points. For the other two doubts, the example has a study, ready to run:

```console
$ choicegraph study how_sure examples/brisbane/calibrated --sample 20000 --flow models
```


**What we can say.** Faster transit adds 0.6 to 0.8 points in 90 of 100 draws, and adds in every one of them. How many use transit at all is much less sure: 2.5% to
3.6% of all trips. Many doubts are the same with and without the scenario, so they drop out of the change.

**What it varies.** The 1,400 [estimated](https://cg.amarin.dev/stable/brisbane-estimates.html) numbers that have an error, by that error, and the times of cars and of transit by up to 10% each.
**The 10% is our guess**: nobody has measured how far off those times are. The people, the jobs and the prices stay as they are, and count as certain.
`--flow models` leaves out [the loop with the roads](https://cg.amarin.dev/stable/brisbane-roads.html), which would make its own car times in place of the drawn ones.

**What it costs.** 60 draws, each with and without the scenario, took about 13 minutes for 20,000 households, with four runs at once of 0.4 GB each.

<details>
<summary>All that the study prints</summary>

```console
                        project   90 in 100 runs lie between   moved most by
trips_by_mode (share)
  DRIVEALONE             0.4603   0.4547 and 0.4637            estimated coefficients 67%, transit times 28%
  SHARED2                 0.217   0.211 and 0.222              estimated coefficients 77%, transit times 16%
  SHARED3                0.1696   0.1635 and 0.1734            estimated coefficients 95%
  WALK                   0.0740   0.0706 and 0.0792            estimated coefficients 93%
  WALK_TRANSIT            0.031   0.025 and 0.036              transit times 57%, estimated coefficients 38%
  BIKE                   0.0142   0.0130 and 0.0156            estimated coefficients 95%
  and 4 more
own_tours_for (share)
  othdiscr                0.283   0.278 and 0.289              estimated coefficients 92%
  escort                  0.230   0.225 and 0.235              estimated coefficients 91%
  shopping               0.2293   0.2247 and 0.2329            estimated coefficients 93%
  othmaint               0.1640   0.1607 and 0.1681            estimated coefficients 100%
  social                 0.0478   0.0465 and 0.0508            estimated coefficients 100%
  eatout                 0.0456   0.0426 and 0.0473            estimated coefficients 92%
more tables: 3 more by name and 16 by zone, by hour or by two columns; every table is in ranges/
2 of 615 results are the same in every run, and are left out

faster_transit beside the base, same draws
                         project   90 in 100 runs lie between                           moved most by
trips_by_mode (share)
  WALK_TRANSIT           +0.0069   +0.0057 and +0.0080          up in 60 of 60 runs     estimated coefficients 65%, transit times 27%
  DRIVEALONE             -0.0047   -0.0057 and -0.0042          down in 60 of 60 runs   estimated coefficients 71%, transit times 28%
  SHARED2                -0.0024   -0.0031 and -0.0020          down in 60 of 60 runs   estimated coefficients 97%
  PARK_RIDE             +0.00219   +0.00185 and +0.00259        up in 60 of 60 runs     estimated coefficients 99%
  SHARED3               -0.00192   -0.00208 and -0.00122        down in 60 of 60 runs   estimated coefficients 84%, transit times 10%
  KISS_RIDE             +0.00075   +0.00059 and +0.00105        up in 60 of 60 runs     estimated coefficients 98%
  and 4 more
4 of 615 results do not change in any run, and are left out

the results as a page: examples/brisbane/calibrated/runs/how_sure.models/report.html
```

</details>

## The model itself, in no range

No range says whether the model has the right form. These doubts stay outside of it, however many households or runs you make:

- **What the model leaves out**, such as a lift from a friend, or a car that comes with a job.
- **How it puts together what it has.** A model with another structure, fitted to the same survey, could answer otherwise.
- **What was held or fixed in the fit.** It has no error, so a study takes it as certain. The constants that a calibration moved keep the error of the fit, and not one of
  the targets.
- **What the study does not vary.** It counts as certain too. Say what you varied when you show the range.

What helps is a test on something the model has not seen: [households kept aside, tickets, a census](https://cg.amarin.dev/stable/brisbane-calibration.html#what-is-left-to-check-against). For an assumption that you can
change, run it as [a scenario](scenarios.md) of its own.
