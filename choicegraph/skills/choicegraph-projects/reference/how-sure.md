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
$ choicegraph compare faster_transit
faster_transit beside base

                                      base  faster_transit              change               range

trips_by_mode (share)
  BIKE                                1.4%            1.4%           -0.03 pts  -0.05 to -0.01 pts  
  DRIVEALONE                         45.4%           44.7%            -0.8 pts    -0.9 to -0.7 pts  
  KISS_RIDE                           0.6%            0.7%            +0.1 pts    +0.1 to +0.2 pts  
  PARK_RIDE                           1.3%            1.6%            +0.2 pts    +0.2 to +0.3 pts  
  SHARED2                            22.9%           22.7%            -0.2 pts    -0.3 to -0.2 pts  
  SHARED3                            15.7%           15.6%            -0.1 pts    -0.2 to -0.1 pts  
  WALK                                8.2%            8.2%           -0.03 pts   -0.1 to +0.01 pts ?
  WALK_TRANSIT                        3.1%            3.9%            +0.8 pts    +0.7 to +0.9 pts  
  and 2 rows that changed less
```

Chance hardly matters here: +0.7 to +0.9 points. For the other two doubts, the example has a study, ready to run:

```console
$ choicegraph study how_sure examples/brisbane/calibrated --sample 20000
```


**What we can say.** Faster transit adds 0.7 to 0.9 points in 90 of 100 draws, and adds in every one of them. How many use transit at all is much less sure: 2.4% to
3.8% of all trips. Many doubts are the same with and without the scenario, so they drop out of the change.

**What it varies.** All 1,295 numbers that were [estimated](https://cg.amarin.dev/stable/brisbane-estimates.html), by the errors of the survey, and the times of cars and of transit by up to 10% each.
**The 10% is our guess**: nobody has measured how far off those times are. The people, the jobs and the prices stay as they are, and count as certain.

**What it costs.** 60 draws, each with and without the scenario, took 11 minutes for 20,000 households, with four runs at once of 0.4 GB each.

<details>
<summary>All that the study prints</summary>

```console
                        project   90 in 100 runs lie between   moved most by
trips_by_mode (share)
  DRIVEALONE              0.454   0.446 and 0.460              transit times 53%, estimated coefficients 38%
  SHARED2                0.2292   0.2239 and 0.2323            estimated coefficients 65%, transit times 25%
  SHARED3                0.1570   0.1532 and 0.1606            estimated coefficients 89%, transit times 11%
  WALK                   0.0824   0.0792 and 0.0870            estimated coefficients 73%, car times 27%
  WALK_TRANSIT            0.031   0.024 and 0.038              transit times 68%, estimated coefficients 31%
  BIKE                   0.0139   0.0125 and 0.0153            estimated coefficients 100%
  and 4 more
days_at_home (share)
  No_Telecommute          0.703   0.697 and 0.708              estimated coefficients 99%
  2_days_week            0.1075   0.1035 and 0.1120            estimated coefficients 100%
  1_day_week             0.0850   0.0811 and 0.0892            estimated coefficients 95%
  3_days_week            0.0652   0.0616 and 0.0688            estimated coefficients 100%
  4_days_week            0.0397   0.0378 and 0.0428            estimated coefficients 96%
more tables: 3 more by name and 13 by zone, by hour or by two columns; every table is in ranges/
2 of 495 results are the same in every run, and are left out

faster_transit beside the base, same draws
                         project   90 in 100 runs lie between                           moved most by
trips_by_mode (share)
  WALK_TRANSIT           +0.0082   +0.0073 and +0.0095          up in 60 of 60 runs     estimated coefficients 60%, transit times 33%
  DRIVEALONE             -0.0079   -0.0081 and -0.0064          down in 60 of 60 runs   estimated coefficients 67%, transit times 31%
  SHARED2                -0.0021   -0.0028 and -0.0018          down in 60 of 60 runs   estimated coefficients 84%, transit times 11%
  PARK_RIDE             +0.00212   +0.00165 and +0.00243        up in 60 of 60 runs     estimated coefficients 100%
  SHARED3               -0.00111   -0.00160 and -0.00090        down in 60 of 60 runs   estimated coefficients 100%
  KISS_RIDE             +0.00138   +0.00079 and +0.00129        up in 60 of 60 runs     estimated coefficients 87%, transit times 10%
  and 4 more
4 of 495 results do not change in any run, and are left out

the results as a page: examples/brisbane/calibrated/runs/how_sure/report.html
```

</details>

## The model itself, in no range

No range says whether the model has the right form. These doubts stay outside of it, however many households or runs you make:

- **What the model leaves out**, such as a parent who drives a child to school, or a car that somebody else has taken.
- **How it puts together what it has.** A model with another structure, fitted to the same survey, could answer otherwise.
- **What was held or fixed in the fit.** It has no error, so a study takes it as certain. The constants that a calibration moved keep the error of the fit, and not one of
  the targets.
- **What the study does not vary.** It counts as certain too. Say what you varied when you show the range.

What helps is a test on something the model has not seen: [households kept aside, tickets, a census](https://cg.amarin.dev/stable/brisbane-calibration.html#what-is-left-to-check-against). For an assumption that you can
change, run it as [a scenario](scenarios.md) of its own.
