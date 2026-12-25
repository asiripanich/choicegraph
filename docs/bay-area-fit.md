# Fit the Bay Area to its surveys

**Can the models be brought in line with the region they run on?** The example's constants come with ActivitySim. In the Bay Area
they make twice as many transit trips as the surveys found, and six times as many by taxi and ride hail. `choicegraph calibrate` moved
142 numbers until the models met the 182 targets that the Metropolitan Transportation Commission (MTC) fitted its own model to for 2015.

**The fitted models meet all 182 targets, and as shipped they met 59.** The traffic counts, which nothing was fitted to, are closer too:
a road link is typically off by 19% of its count, from 21%.

```{image} _static/bay-area/fit-targets.svg
:alt: Two squares, each with a dot for every target, its share in the surveys across and in the model up. As shipped the dots scatter around the line where they are equal, and after the fit they lie along it.
:width: 100%
```

The other two targets are how far pupils and students travel to school.

## The steps

```{image} _static/bay-area/fit.svg
:alt: Surveys of where people work and study fit "places", surveys of how they travel fit "modes", and then the whole run is tested on traffic counts that nothing was fitted to.
:width: 100%
```

Both fits are ordinary [calibrations](calibration.md): a file that lists which constants may move, and the targets. Neither
changes how people weigh time, cost or walking, so a dearer fare or a new line still works through the model as before.

## Before and after

As shipped is [the run of the whole region](bay-area-counts.md). Fitted is a run of 50,000 of its households, each standing for 57. The
models were fitted on the same 50,000.

```{image} _static/bay-area/fit-trips-by-mode.svg
:alt: Three bars for each way to travel, its share of a weekday's trips observed, in the model as shipped, and in the fitted model.
:width: 100%
```

Ride hail and most kinds of transit come close. Driving alone and walking go past their share, because the model makes more trips than the
survey found, and [how much people travel is not fitted](#what-this-does-not-show).

```{image} _static/bay-area/fit-transit-trips.svg
:alt: Three bars for each kind of transit that riders walk to, and one group for those who go by car to a station, the trips of a weekday in the surveys, in the model as shipped, and in the fitted model.
:width: 100%
```

```{image} _static/bay-area/fit-commuters.svg
:alt: Three bars for each pair of places, the share of the region's workers who live in one and work in the other, observed, in the model as shipped, and fitted.
:width: 100%
```

## The test

The surveys can't show whether the fit went too far, because the models were fitted to them. The traffic counts can:

| | as shipped | fitted |
| --- | ---: | ---: |
| vehicle miles on the counted roads, over the count | 0.98 | 0.99 |
| how far a road link is typically off (RMSE) | 21% | 19% |
| vehicles in San Mateo county, over the count | 0.83 | 0.91 |
| vehicles on the seven toll bridges, over the count | 1.20 | 1.15 |

San Mateo county had too few commuters from San Francisco, and the fit gave it the number of the census.

The operators' own counts of their boardings are a harder test:

```{image} _static/bay-area/fit-boardings.svg
:alt: Three bars for each transit operator, the boardings of a weekday that it counted, and those of the model as shipped and fitted.
:width: 100%
```

They came much closer, but two things are not right yet:

- **Riders who go by car to a station are missing**, 340,000 trips a weekday. The model puts only those who walk to transit on its
  lines. Most of the others take BART, so its bar can't reach the count.
- **Riders change lines too often.** They board 1.72 lines a trip, where the surveys have 1.17. At that rate there would be 600,000 boardings
  fewer. MTC's own transit times have 1.5 boardings for the same trips, so part of it is who takes transit and to where, and part is
  the lines they take.

## What had to be right first

- **The times.** The models choose by road and transit times, so the fit has to read the ones that the loop settles on. With the times
  that came with the data, a third fewer tours walk to BART than in the loop, and a fit to them would have been undone by it.
- **The jobs.** Each part of the region has a fixed number of jobs, whatever the commute constants say. So the census gives the pattern of
  the commutes, and the run the workers and the jobs. With the raw census shares, some targets could not be met together.
- **Three constants of ride hail.** Most of its extra trips were made by people who had driven somewhere and then took a taxi on the way.
  ActivitySim's example has two constants at 0 there that MTC later set to -7. A third one, for families, is at -7, but one line
  of the example applies it to the wrong trips. The fit starts from all three put right.
- **Pupils with a parent.** A parent takes 70% of the pupils to school in the model, and an escorted child gets the parent's way to travel, BART
  or a taxi too. No constant of the pupils can change that, so the fit pushed them to their limits. Such a pupil now counts as in the car,
  as the survey has it, unless the two walk or cycle.
- **What the survey can know.** It tells that people travel together by the car they share, so no family in it ever walks together.
  The fit leaves out such a target, or walking would vanish.
- **Groups that are large enough.** Thirteen students without a car answered the survey. A constant fitted to thirteen answers runs away,
  so small groups are fitted together, and the tolerance of every target follows from the number of answers behind it.

## Do it yourself

You need a clone of the repository (`uv sync --extra aequilibrae`), about 10 GB of disk and 16 GB of memory. `--fitted` gives you the
fitted models at once:

```console
$ uv run python examples/mtc_region/build.py WORK --shadow-pricing --other-traffic --transit --fitted
$ uv run choicegraph run WORK/project --name fitted
```

<details>
<summary>Fit them again</summary>

```console
$ uv run --with openpyxl python examples/mtc_region/targets.py WORK/project fitted --cache WORK/cache
$ uv run choicegraph calibrate places WORK/project             # about 5 minutes
$ uv run choicegraph calibrate places WORK/project --accept
$ uv run --with openpyxl python examples/mtc_region/targets.py WORK/project places --cache WORK/cache
$ uv run choicegraph calibrate modes WORK/project              # about 20 minutes
$ uv run choicegraph calibrate modes WORK/project --accept
$ uv run choicegraph run WORK/project --name refitted
```

`targets.py` downloads MTC's workbooks, writes a target file for each summary and has the calibrations read the times that the run
settled on. From then on every run says how many targets it meets:

```text
targets: commutes: 25 of 25 target rows inside
targets: distance_to_school: 2 of 2 target rows inside
targets: kinds_of_transit: 20 of 20 target rows inside
targets: tour_modes: 93 of 93 target rows inside
targets: trip_modes: 42 of 42 target rows inside
```

[`fitted/`](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc_region#fitted-to-the-regions-surveys) holds the two
calibrations and the constants they found.

</details>

## What this does not show

- **How much people travel is not fitted.** The model makes 28 million trips a weekday and MTC's table has 23 million, with twice the
  joint trips of a family. So a tour of each purpose goes the right way, but the trips of all purposes together still differ: 44% are
  drive alone, where MTC has 41%, and 15% are on foot, where it has 12%. How often people travel is the next thing to fit.
- **The lines that riders take** come from the transit assignment, not from these models. It needs the riders who drive to a station, and
  fewer changes between lines.
- **A constant fits a year, not a reason.** It takes up whatever the models miss in 2015, and nothing here says that it holds in another year.
