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

`choicegraph compare`, its files and the [Results tab of the app](https://cg.amarin.dev/stable/ui-results.html#compare) give each change its range, from one run of each side:


### How to read it

Run the same comparison many times, each time with other random numbers and other households like these, and each gives a slightly different change. **The effect of the
scenario is the average of them all.** Your one run is one of them, and its range says where that average lies: it is right 95 times in 100.

![One run says 19 fewer trips, with a range from 36 to 2 fewer. The average of 40 runs, 11 fewer, is in the range. Of the 39 other runs, 35 are in it and 4 are not](https://cg.amarin.dev/stable/_images/range-of-one-run.svg)

- **It is a range for the average, not for your next run.** One more run has luck of its own, so it falls in the range less often: about 86 times in 100 in our test.
- **`?` and a hollow dot** mark a change with 0 in its range: it may be chance.
- **`none changed`** marks a row that no household changed, so there is nothing to work a range out from. It says what happened in these runs, and not that it never would.

### How it is worked out

**One run is taken as 100 small ones.** The two runs have the same households and the same random numbers, so they differ only where the scenario changed something. What is
left to ask is how much the change depends on which households are in the run. Here is one row of a real run:

![Two runs of the same households have 219 and 200 trips of two in a car. Of 100 lots of households, 78 did not change, 18 lost trips and 4 gained. From how much the lots differ, the range is 19 fewer, plus or minus 17](https://cg.amarin.dev/stable/_images/range-of-lots.svg)

1. **The change.** 219 trips became 200, so it is −19.
2. **The lots.** `compare` shares the 5,000 households out into 100 lots, by chance. A household is in the same lot in both runs. The changes of the lots add up to −19.
3. **How much the lots differ.** 78 lots did not change, 18 lost up to 3 trips, and 4 gained up to 3. From that comes the *standard error*, how far the change moves by chance: 7.5 trips.
4. **The range** is about twice that on each side, here 2.2 times, as only a few lots made the change. So −19 ± 17, which is −36 to −2.

Had every lot lost the same, other households would do so too, and the range would be narrow. The more the change rests on a few lots, the wider it is.

Survey statistics calls this the **method of random groups**: it says how sure a number from one sample is. Using the same random numbers on both sides, or *common random numbers*,
is a usual way to compare two runs of a simulation.

<details>
<summary>The formula</summary>

Take $e_i$, the change of lot $i$ less its share of the whole change, for the households that it has. With $n = 100$ lots, the standard error of the change is

$$
\text{SE} = \sqrt{\frac{n}{n-1} \sum_i e_i^2}
$$

and the range is the change plus or minus $t \times \text{SE}$, with $t$ from Student's distribution at 95%. When a few lots make most of the change, there is less to learn from, so $t$ is
taken for a smaller number of lots, $(\sum e_i^2)^2 / \sum e_i^4$: 11 in the row above, which makes $t$ 2.2 and not 2.0. A share or a mean is worked out in the same way, from what
each lot adds to it.

</details>

### Is it right?

We ran a scenario that doubles the cost of driving, with 5,000 households and 40 seeds, and looked at the range that each seed gives alone:

| Runs | Ranges that hold the average change | How wide they are, beside what the seeds say |
| --- | ---: | ---: |
| the same households in each run | 96 of 100 | the same |
| other households in each run | 96 of 100 | the same |
| with shadow prices | 96 of 100 | the same |
| with a road loop (12 seeds) | 93 of 100 | the same |

These are for rows where at least six lots or so changed. **Take care with a row that only a few households changed**, such as a rare mode: a few households say little about the
others, so its range is a rough one. Run more households to be surer.

### When to run several seeds

In an [AI chat](https://cg.amarin.dev/stable/ai-chat-gains.html#how-sure-is-it), ask how sure it is.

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

                           base_200  dearer_200           change               range
trips in the matrices        36,003      35,831   -172.0 (-0.5%)      -1.2% to +0.3% ?
tours                         770.5       768.8    -1.75 (-0.2%)      -0.7% to +0.3% ?
trips                         1,900       1,892     -7.5 (-0.4%)     -0.8% to -0.02%  
person_tours                  792.5         791     -1.5 (-0.2%)      -0.8% to +0.4% ?
person_trips                  1,954       1,946     -7.5 (-0.4%)     -0.8% to -0.02%  
total_vmt                     9,683       9,027   -656.3 (-6.8%)     -10.9% to -2.7%  
vmt_per_capita                 18.1        16.8    -1.23 (-6.8%)     -11.0% to -2.6%  
tours_per_household_count      3.96        3.96  -0.0075 (-0.2%)      -0.8% to +0.4% ?
trips_per_household_count      9.77        9.73  -0.0375 (-0.4%)     -0.8% to -0.02%  

trips_by_mode_count (sum)
  BIKE                         21.5          26    +4.5 (+20.9%)     +6.8% to +35.1%  
  DRIVEALONEFREE              736.8         714    -22.8 (-3.1%)      -4.1% to -2.0%  
  DRIVE_LRF                       8           8                0    -36.3% to +36.3% ?
  SHARED2FREE                 342.5       348.8    +6.25 (+1.8%)      +1.0% to +2.6%  
  SHARED3FREE                 291.8       279.2    -12.5 (-4.3%)     -10.4% to +1.8% ?
  TNC_SHARED                     35        37.2    +2.25 (+6.4%)     -9.9% to +22.8% ?
  WALK                        242.5       246.5       +4 (+1.6%)      -1.0% to +4.3% ?
  WALK_LOC                     78.5        85.5       +7 (+8.9%)     +5.2% to +12.6%  
  and 12 rows that changed less

means over 4 seeds; ? marks a change that may be chance: its range has 0 in it. The range holds the
  average change of many more seeds 95 times in 100
```

That is enough to say that dearer driving cuts driving: the range of `total_vmt` stays below zero.

<details>
<summary>How the seeds are paired, and what the files have</summary>

Seed 3 of the scenario is paired with seed 3 of the base. The change is the mean over the pairs, and the range is that mean plus or
minus Student's t times the standard error of the pairs' changes. It needs 3 seeds or more. With fewer, the range is that of the households.

Three seeds give a range about as wide as one run does, as three numbers say little about how far seeds differ. In our test 5 seeds halved it, and 8 made it a third.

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
  BIKE                     1.4%                   1.4%       -0.03 pts    -0.1 to 0.00 pts ?
  DRIVEALONE              46.0%                  45.5%        -0.5 pts    -0.5 to -0.4 pts  
  KISS_RIDE                0.7%                   0.8%        +0.1 pts   +0.03 to +0.1 pts  
  PARK_RIDE                1.3%                   1.5%        +0.2 pts    +0.1 to +0.2 pts  
  SHARED2                 21.4%                  21.2%        -0.2 pts    -0.3 to -0.2 pts  
  SHARED3                 17.1%                  17.0%        -0.2 pts    -0.2 to -0.1 pts  
  WALK                     7.5%                   7.5%        -0.1 pts   -0.1 to -0.02 pts  
  WALK_TRANSIT             3.1%                   3.8%        +0.7 pts    +0.6 to +0.7 pts  
  and 2 rows that changed less
```

Chance hardly matters here: +0.6 to +0.7 points. For the other two doubts, the example has a study, ready to run:

```console
$ choicegraph study how_sure examples/brisbane/calibrated --sample 20000 --flow models
```


**What we can say.** Faster transit adds 0.6 to 0.8 points in 90 of 100 draws, and adds in every one of them. How many use transit at all is much less sure: 2.4% to
3.6% of all trips. Many doubts are the same with and without the scenario, so they drop out of the change.

**What it varies.** The 1,700 [estimated](https://cg.amarin.dev/stable/brisbane-estimates.html) numbers that have an error, by that error, and the times of cars and of transit by up to 10% each.
**The 10% is our guess**: nobody has measured how far off those times are. The people, the jobs and the prices stay as they are, and count as certain.
`--flow models` leaves out [the loop with the roads](https://cg.amarin.dev/stable/brisbane-roads.html), which would make its own car times in place of the drawn ones.

**What it costs.** 60 draws, each with and without the scenario, took about 15 minutes for 20,000 households, with four runs at once of 0.4 GB each.

<details>
<summary>All that the study prints</summary>

```console
                        project   90 in 100 runs lie between   moved most by
trips_by_mode (share)
  DRIVEALONE             0.4598   0.4544 and 0.4636            estimated coefficients 73%, transit times 23%
  SHARED2                 0.214   0.210 and 0.221              estimated coefficients 71%, transit times 17%
  SHARED3                0.1712   0.1658 and 0.1749            estimated coefficients 91%
  WALK                   0.0753   0.0724 and 0.0806            estimated coefficients 91%
  WALK_TRANSIT            0.031   0.024 and 0.036              transit times 57%, estimated coefficients 38%
  BIKE                   0.0143   0.0134 and 0.0160            estimated coefficients 96%
  and 4 more
own_tours_for (share)
  othdiscr                0.283   0.277 and 0.288              estimated coefficients 91%
  escort                 0.2319   0.2278 and 0.2373            estimated coefficients 90%, car times 10%
  shopping               0.2281   0.2234 and 0.2313            estimated coefficients 95%
  othmaint               0.1625   0.1595 and 0.1667            estimated coefficients 100%
  social                 0.0485   0.0466 and 0.0506            estimated coefficients 100%
  eatout                 0.0457   0.0428 and 0.0472            estimated coefficients 94%
more tables: 3 more by name and 16 by zone, by hour or by two columns; every table is in ranges/
2 of 915 results are the same in every run, and are left out

faster_transit beside the base, same draws
                         project   90 in 100 runs lie between                           moved most by
trips_by_mode (share)
  WALK_TRANSIT           +0.0068   +0.0063 and +0.0081          up in 60 of 60 runs     estimated coefficients 83%, transit times 11%
  DRIVEALONE             -0.0046   -0.0057 and -0.0040          down in 60 of 60 runs   estimated coefficients 88%
  SHARED2                -0.0021   -0.0030 and -0.0019          down in 60 of 60 runs   estimated coefficients 87%, car times 11%
  PARK_RIDE             +0.00183   +0.00160 and +0.00255        up in 60 of 60 runs     estimated coefficients 85%, transit times 15%
  SHARED3               -0.00162   -0.00187 and -0.00103        down in 60 of 60 runs   estimated coefficients 100%
  KISS_RIDE             +0.00065   +0.00061 and +0.00103        up in 60 of 60 runs     estimated coefficients 100%
  and 4 more
5 of 915 results do not change in any run, and are left out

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

