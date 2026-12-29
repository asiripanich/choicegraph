# Calibrate the Bay Area to its surveys

**Can the models be brought in line with the region they run on?** The example's constants come with ActivitySim. In the Bay Area
they make twice as many transit trips as the surveys found, and six times as many by taxi and ride hail. `choicegraph calibrate` moved
140 numbers until the models met [the 182 targets](bay-area-targets.md) that the Metropolitan Transportation Commission (MTC) calibrated its
own model to for 2015.

**The calibrated models meet all 182 targets, and as shipped they met 59.** The traffic counts, which nothing was calibrated to, are closer too:
a road link is typically off by 19% of its count, from 21%.

```{image} _static/bay-area/calibrated-targets.svg
:alt: Two squares, each with a dot for every target, its share in the surveys across and in the model up. As shipped the dots scatter around the line where they are equal, and after the calibration they lie along it.
:width: 100%
```

The other two targets are how far pupils and students travel to school. All of this is what the runs' people chose, not the chances
that the calibration works with.

## The steps

```{image} _static/bay-area/calibration.svg
:alt: Surveys of where people work and study calibrate "places", surveys of how they travel calibrate "tours" and then "trips", and the whole run is tested on traffic counts that nothing was calibrated to.
:width: 100%
```

The three are ordinary [calibrations](calibration.md): a file that lists which coefficients may move, and the targets. These are constants, and in
"places" also what a mile to school weighs. None of them changes how people weigh time, cost or walking, so a dearer fare or a new line still works through the model as before.

## Before and after

Both are runs of the whole region, with its 2.9 million households: as shipped is [the run beside the traffic counts](bay-area-counts.md),
and calibrated is the same with the new constants, started from the road times of an earlier run. The models were calibrated on 50,000 and
200,000 of the households, so most of the region is new to them. Only the 59 targets met as shipped are from a run of 50,000.

```{image} _static/bay-area/calibrated-trips-by-mode.svg
:alt: Three bars for each way to travel, its share of a weekday's trips observed, in the model as shipped, and in the calibrated model.
:width: 100%
```

Ride hail and most kinds of transit come close. Driving alone and walking go past their share, because the model makes more trips than the
survey found, and [how much people travel is not calibrated](#what-this-does-not-show).

```{image} _static/bay-area/calibrated-transit-trips.svg
:alt: Three bars for each kind of transit that riders walk to, and one group for those who go by car to a station, the trips of a weekday in the surveys, in the model as shipped, and in the calibrated model.
:width: 100%
```

```{image} _static/bay-area/calibrated-commuters.svg
:alt: Three bars for each pair of places, the share of the region's workers who live in one and work in the other, observed, in the model as shipped, and calibrated.
:width: 100%
```

## The test

The surveys can't show whether the calibration went too far, because the models were calibrated to them. The traffic counts can:

| | as shipped | calibrated |
| --- | ---: | ---: |
| vehicle miles on the counted roads, over the count | 0.98 | 0.99 |
| how far a road link is typically off (RMSE) | 21% | 19% |
| vehicles in San Mateo county, over the count | 0.83 | 0.91 |
| vehicles on the seven toll bridges, over the count | 1.20 | 1.15 |

San Mateo county had too few commuters from San Francisco, and the calibration gave it the number of the census. Not every road came closer: the
Bay Bridge went from 1.22 to 1.28 times its count.

The operators' own counts of their boardings are a harder test:

```{image} _static/bay-area/calibrated-boardings.svg
:alt: Three bars for each transit operator, the boardings of a weekday that it counted, and those of the model as shipped and calibrated.
:width: 100%
```

They came much closer, but two things are not right yet:

- **Riders who go by car to a station are missing**, 340,000 trips a weekday. The model puts only those who walk to transit on its
  lines. Most of the others take BART, so its bar can't reach the count.
- **Riders change lines too often.** They board 1.71 lines a trip, where the surveys have 1.17. At that rate there would be 600,000 boardings
  fewer. MTC's own transit times have 1.5 boardings for the same trips, so part of it is who takes transit and to where, and part is
  the lines they take.

## What had to be right first

- **The times.** The models choose by road and transit times, so the calibration has to read the ones that the loop settles on. With the times
  that came with the data, a third fewer tours walk to BART than in the loop, and a calibration to them would have been undone by it.
- **Three constants of ride hail.** Most of its extra trips were made by people who had driven somewhere and then took a taxi on the way.
  ActivitySim's example has two constants at 0 there that MTC later set to -7. A third one, for families, is at -7, but one line
  of the example applies it to the wrong trips. The calibration starts from all three put right.
- **Room at the schools.** At first the [shadow prices](models/shadow-pricing.md) had to fill every school exactly. That does not go
  together with the short ways to school that the survey found: the prices of schools far from where pupils live grew without end, and the
  whole region did not settle. Now a school takes up to a fifth more pupils than it has places, and it need not be full. That leaves
  little to calibrate: a mile to school weighs 0.05 more than in ActivitySim's constants, where it was 0.33 with every school full.
- **Enough people in the smallest group.** In 50,000 households the pupils make only 19 tours by light rail. A calibration to those follows
  chance: in the whole region it missed three small groups of riders. So the tours were calibrated once more on 200,000 households.
- **The same room for a sample.** The room at a school is written for the households that `build.py` takes. A calibration on a `--sample` of the
  whole region's project gave the schools 14 times too much, and students went to other campuses than in the real run. So a calibration on fewer
  households needs a project that is built for them.
- **Pupils with a parent.** A parent takes 70% of the pupils to school in the model, and an escorted child gets the parent's way to travel, BART
  or a taxi too. No constant of the pupils can change that, so the calibration pushed them to their limits. Such a pupil now counts as in the car,
  as the survey has it, unless the two walk or cycle.

How the targets themselves were made is on [their page](bay-area-targets.md#when-is-a-target-met).

## Do it yourself

You need a clone of the repository (`uv sync --extra aequilibrae`), about 10 GB of disk and 16 GB of memory. `--calibrated` gives you the
calibrated models at once:

```console
$ uv run python examples/mtc/loop-region/build.py WORK --calibrated --shadow-pricing --other-traffic --transit
$ uv run choicegraph run WORK/project --name calibrated
```

<details>
<summary>Calibrate them again</summary>

```console
$ uv run --with openpyxl python examples/mtc/loop-region/targets.py WORK/project calibrated --cache WORK/cache
$ uv run choicegraph calibrate places WORK/project             # about 5 minutes
$ uv run choicegraph calibrate places WORK/project --accept
$ uv run --with openpyxl python examples/mtc/loop-region/targets.py WORK/project places --cache WORK/cache
$ uv run choicegraph calibrate tours WORK/project              # about 15 minutes
$ uv run choicegraph calibrate tours WORK/project --accept
$ uv run choicegraph calibrate trips WORK/project              # about 5 minutes
$ uv run choicegraph calibrate trips WORK/project --accept
$ uv run choicegraph run WORK/project --name recalibrated
```

This is for the 50,000 households that `build.py` takes by itself, which meets most targets. The small groups of tours need more: build a
second project with `--households 200000`, and run `calibrate tours` there. `calibrate trips` stays with the 50,000: on 200,000 it needs
more than 16 GB of memory.

`targets.py` downloads MTC's workbooks, writes a target file for each summary and has the calibrations read the times that the run
settled on. The project has the calibrated constants already, so a calibration can find that nothing has to move. Then it writes no scenario, and
there is nothing to accept. From then on every run says how many targets it meets:

```text
targets: commutes: 25 of 25 target rows inside
targets: distance_to_school: 2 of 2 target rows inside
targets: kinds_of_transit: 20 of 20 target rows inside
targets: tour_modes: 93 of 93 target rows inside
targets: trip_modes: 42 of 42 target rows inside
```

[`calibrated/`](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/loop-region#calibrated-to-the-regions-surveys) holds the three
calibrations and the constants they found.

</details>

## What this does not show

- **How much people travel is not calibrated.** The model makes 28 million trips a weekday and MTC's table has 23 million, with twice the
  joint trips of a family. So a tour of each purpose goes the right way, but the trips of all purposes together still differ: 44% are
  drive alone, where MTC has 41%, and 15% are on foot, where it has 12%. How often people travel is the next thing to calibrate.
- **The lines that riders take** come from the transit assignment, not from these models. It needs the riders who drive to a station, and
  fewer changes between lines.
- **A constant is calibrated to a year, not to a reason.** It takes up whatever the models miss in 2015, and nothing here says that it holds in another year.
