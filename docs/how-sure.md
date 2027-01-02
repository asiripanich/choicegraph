# How sure is a forecast?

**A forecast is a range, not a number.** choicegraph shows how far chance could move each result by itself, and works out the rest when you ask.

```{raw} html
:file: _generated/showcase/video-range-on-forecasts.html
```

![Three doubts of a forecast. Chance is shown by itself, by choicegraph compare. The errors of the coefficients and the inputs take a study, made when you ask. The model itself is in no range: test it on what it has not seen](_static/how-sure.svg)

| The doubt | Where you see it | More households |
| --- | --- | --- |
| **Chance**: which random numbers were drawn, and which households are in the run | [on every comparison](#chance-shown-by-itself) | make it smaller |
| **The coefficients**: a survey asked some people and not all | in [a study](#coefficients-and-inputs-when-you-ask) | leave it as it is |
| **The inputs**: travel times, prices, next year's fares | in the same study | leave it as it is |
| **The model itself** | [in no range](#the-model-itself-in-no-range) | leave it as it is |

A run of the whole region has almost no chance left in it. It looks sure, and says nothing yet about the other three.

## Chance, shown by itself

`choicegraph compare`, its files and the [Results tab of the app](ui-results.md#compare) give each change its range, from one run of each side:

```{raw} html
:file: _generated/showcase/compare-one.html
```

### How to read it

Run the same comparison many times, each time with other random numbers and other households like these, and each gives a slightly different change. **The effect of the
scenario is the average of them all.** Your one run is one of them, and its range says where that average lies: it is right 95 times in 100.

![One run says 19 fewer trips, with a range from 36 to 2 fewer. The average of 40 runs, 11 fewer, is in the range. Of the 39 other runs, 35 are in it and 4 are not](_static/range-of-one-run.svg)

- **It is a range for the average, not for your next run.** One more run has luck of its own, so it falls in the range less often: about 86 times in 100 in our test.
- **`?` and a hollow dot** mark a change with 0 in its range: it may be chance.
- **`none changed`** marks a row that no household changed, so there is nothing to work a range out from. It says what happened in these runs, and not that it never would.

### How it is worked out

**One run is taken as 100 small ones.** The two runs have the same households and the same random numbers, so they differ only where the scenario changed something. What is
left to ask is how much the change depends on which households are in the run. Here is one row of a real run:

![Two runs of the same households have 219 and 200 trips of two in a car. Of 100 lots of households, 78 did not change, 18 lost trips and 4 gained. From how much the lots differ, the range is 19 fewer, plus or minus 17](_static/range-of-lots.svg)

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

In an [AI chat](ai-chat-gains.md#how-sure-is-it), ask how sure it is.

`compare` marks a number with `*` when the households alone can't tell its range: traffic on the roads, riders of a transit line, and the trips in the matrices. Run
both sides with several seeds, and these get a range too:

```console
$ choicegraph run . --seeds 4
$ choicegraph run . --scenario dearer_driving --seeds 4
$ choicegraph compare dearer_driving
```

The runs are saved to `runs/base/seed_0` to `seed_3`, and the same under `runs/dearer_driving/`. Here are 200 households (`--sample 200`) over 4 seeds, in runs named
`base_200` and `dearer_200`:

```{literalinclude} compare_output/few.txt
:language: console
:class: cg-wide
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

What if every bus, train, tram and ferry in [Brisbane](brisbane.md) were 20% quicker? `WALK_TRANSIT` is a trip by one of them with a walk to the stop:

```{literalinclude} compare_output/brisbane.txt
:language: console
:class: cg-wide
```

Chance hardly matters here: +0.6 to +0.7 points. For the other two doubts, the example has a study, ready to run:

```console
$ choicegraph study how_sure examples/brisbane/calibrated --sample 20000 --flow models
```

```{raw} html
:file: _generated/showcase/study-brisbane.html
```

**What we can say.** Faster transit adds 0.6 to 0.8 points in 90 of 100 draws, and adds in every one of them. How many use transit at all is much less sure: 2.4% to
3.6% of all trips. Many doubts are the same with and without the scenario, so they drop out of the change.

**What it varies.** The 1,700 [estimated](brisbane-estimates.md) numbers that have an error, by that error, and the times of cars and of transit by up to 10% each.
**The 10% is our guess**: nobody has measured how far off those times are. The people, the jobs and the prices stay as they are, and count as certain.
`--flow models` leaves out [the loop with the roads](brisbane-roads.md), which would make its own car times in place of the drawn ones.

**What it costs.** 60 draws, each with and without the scenario, took about 15 minutes for 20,000 households, with four runs at once of 0.4 GB each.

<details>
<summary>All that the study prints</summary>

```{literalinclude} study_output/brisbane.txt
:language: console
:class: cg-wide
```

</details>

## The model itself, in no range

No range says whether the model has the right form. These doubts stay outside of it, however many households or runs you make:

- **What the model leaves out**, such as a lift from a friend, or a car that comes with a job.
- **How it puts together what it has.** A model with another structure, fitted to the same survey, could answer otherwise.
- **What was held or fixed in the fit.** It has no error, so a study takes it as certain. The constants that a calibration moved keep the error of the fit, and not one of
  the targets.
- **What the study does not vary.** It counts as certain too. Say what you varied when you show the range.

What helps is a test on something the model has not seen: [households kept aside, tickets, a census](brisbane-calibration.md#what-is-left-to-check-against). For an assumption that you can
change, run it as [a scenario](scenarios.md) of its own.

```{toctree}
:hidden:

Studies <studies>
```
