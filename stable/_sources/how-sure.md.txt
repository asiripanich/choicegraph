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

`choicegraph compare`, its files and the [Results tab of the browser app](ui-results.md#compare) give each change its range, from one run of each side:

```{raw} html
:file: _generated/showcase/compare-one.html
```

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

```{literalinclude} compare_output/few.txt
:language: console
:class: cg-wide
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
