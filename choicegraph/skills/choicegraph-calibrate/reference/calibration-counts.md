<!-- Copied from docs/calibration-counts.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Calibrate to traffic counts

**`choicegraph calibrate` can aim at the vehicles that were counted on the roads.** It moves a few constants of the choice models, puts
the new trips on the roads, and looks again, until the model has as many vehicles there as were counted.



The project needs a [road assignment](https://cg.amarin.dev/stable/extensions/aequilibrae.html), alone or in a [demand and supply loop](https://cg.amarin.dev/stable/models/loops.html).
[Calibration](calibration.md) shows the first steps, which are the same for every target.

**Tried on made-up counts only so far**, in [a trial whose answer is known](#a-trial-where-the-answer-is-known). No real city has been calibrated to its counts with
it yet.

## Write it

**1. The counts**, in a CSV beside `calibration.yaml`, a row for each link and period that somebody counted:

```csv
# calibrations/roads/lines.csv
link_id,period,count,error,line
8,AM,280,5%,north
8,MD,1162,5%,north
8,PM,1208,5%,north
9,AM,930,5%,north
...
```

| column | what it says |
| --- | --- |
| `link_id` | the link of the project's `links` table, which goes one way. For a count of both ways, give one row the count and the other 0, and add the two up |
| `period` | a period of the assignment. Blank, or no such column: all its periods together |
| `count` | the vehicles in the whole period, not in an hour |
| `error` | optional: how far off the count itself may be, one standard error as a share of it. A target is held no tighter than twice its error |
| `use` | optional: `no` leaves the row out |
| `note`, and columns of your own | such as the line that the road crosses, or the kind of road |

**2. The calibration**, which names the file with `counts:`:

```yaml
# calibrations/roads/calibration.yaml
targets:
  lines:
    counts: lines.csv
    by: [line, period]           # rows of one line and period are added up
    tolerance: 5%
  kept_back:                     # counts that nothing is moved for
    counts: kept_back.csv
    by: [line, period]
    tolerance: 10%
    objective: false
parameters:                      # what may move, and which counts say how far
  - rows: {tour_mode_choice: "ASC_*[work/WALK*|BIKE]"}
    name: without a car, to work
    move: [-2, 2]
    link: {target: lines, where: {period: [AM, PM]}, direction: down}
  - rows: {tour_mode_choice: "ASC_*[shopping|social/WALK*|BIKE]"}
    name: without a car, to shops and friends
    move: [-2, 2]
    link: {target: lines, where: {period: MD}, direction: down}
```

- **`by:` adds rows up**, in the counts and in the model. Leave it out and each row stands alone. `by: []` adds up the whole file.
- **`link:` is needed**, as no probability gives a traffic count. `direction: down` says that more people without a car mean fewer cars.
  A sum that no entry is linked to is only reported.

**3. Check it, and run it.** `check` reads the counts and their periods. Before the first solve, `calibrate` stops at a count on a link that the
roads do not have.

```console
$ choicegraph check . --calibration roads
$ choicegraph calibrate roads
```

Each pass runs the loop whole, so a pass takes as long as the loop. Expect about six passes. When a pass draws other choices, a sum near the edge of its tolerance
can fall out again, so look at how far off it is, not only at whether it is inside.

**In the app**, the calibration stands on the Run tab with the others, and each sum beside what a run of yours has there. The counts themselves are
edited in their file.

![Three lines, north, south and west, each in the morning, at midday and in the evening: the cars of the model as a bar, and the count as a mark
that the bar runs past](https://cg.amarin.dev/stable/_images/ui-calibrate-counts.png)

## A trial where the answer is known

The people of 25 zones in San Francisco drive on the roads of the Bay Area ([the `mtc/loop` project](https://cg.amarin.dev/stable/examples.html#mtcloop)). For the trial, one run gets two constants
changed: going to work without a car is liked better by 0.6, and going elsewhere by 0.3. The cars that this run puts across five lines through the city, each count
off by 5% at random, are the counts. Then the calibration starts from the project as it was, and sees three of the five lines.


After six passes, 7 minutes for 20,000 households, 8 of the 9 sums that it was calibrated to are inside their tolerance, and the ninth is 6% off. All six sums that
were kept back are inside too, where the project was 17% to 36% too high.

| going without a car is liked better | in the run that was counted | found from the counts |
| --- | ---: | ---: |
| to work | +0.60 | +0.64 |
| elsewhere | +0.30 | +0.38 |

The counts are off by some, and so are the constants. The [printed output](https://github.com/asiripanich/choicegraph/blob/main/docs/calibration_output/roads.txt) has
every pass. `python docs/capture_calibration_counts.py` makes the trial again.

## Calibrate without bending the model

Counts say how many cars passed. They do not say who drove, where to or why, and many wrong models give the right count. So:

| do | because |
| --- | --- |
| **move a few constants of the choice models** | constants shift how many go by car, or at what hour, and leave how people react as it was estimated. Never change the trip table itself: it would fit today and say nothing of tomorrow |
| **aim at lines across several roads**, with `by:` | cars move to the next street for reasons that no constant knows. Their sum over a line hardly changes |
| **keep your survey's targets in the same file** | or the calibration may take cars off the road by making everybody walk. [Several targets](calibration-targets.md#several-targets-several-models) are solved together |
| **keep half of the counts back**, with `objective: false` | the gap has to get smaller there too. If it does not, the calibration bent the model to its own counts |
| **have enough cars behind each sum** | a sample of 1% of the households puts each of its cars on the road 100 times. A sum of 30 such cars is off by about a fifth by chance alone |

**When the counts cannot be met**, the roads or the trips that no household makes (trucks, visitors, people from outside) may be what is
wrong. Look at the counts where they are furthest off before you let more numbers move.

## What it can't do, and what to do instead

- **It can't tell trucks from cars.** Where 900 cars and 100 trucks passed, it aims at 1,000 vehicles. If the model has only the residents' cars, it
  makes them drive more to fill the gap. So [put the trucks on the roads](https://cg.amarin.dev/stable/extensions/aequilibrae.html#traffic-the-models-dont-make) from a file, or take them off the count.
- **It can't aim at speeds, or at riders of a transit line**, only at the vehicles of the run's last road assignment. For riders, use shares of modes
  from a survey as targets.
- **It needs the traffic of everybody.** The cars of a tenth of the households are far below any count. A run with `--sample 10%` counts each trip ten
  times by itself. But if your households file is already a sample, a tenth of the region say, tell the assignment so: `scale: 10` in
  [its settings](https://cg.amarin.dev/stable/extensions/aequilibrae.html#the-assignment-step).
- **Its first step is a guess.** Nothing says beforehand how many cars leave a road when people like walking a little more. The first pass tries it, and
  each later one goes by what the last one showed. Keep `move:` narrow, so that a wrong guess can't go far.
