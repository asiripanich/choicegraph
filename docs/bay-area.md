# The Bay Area, step by step

**This is choicegraph on a real region, from the raw data to a calibrated model.** The San Francisco Bay Area has 2.9 million households,
and its planners, the Metropolitan Transportation Commission (MTC), publish what they counted and surveyed there in 2015. So every step
here can be judged against what people really did.

```{raw} html
:file: _generated/showcase/video-bay-area.html
```

## What we did

```{image} _static/bay-area/steps.svg
:alt: Five steps. Build the region with its 2.9 million households, run it until the trips settle, compare it with the counts and surveys, calibrate it to 182 survey targets, and test it on the traffic counts.
:width: 100%
```

| Step | What happens | Read more |
| --- | --- | --- |
| **1. Build** | ActivitySim's models of the region, with MTC's roads and transit lines. Trucks, traffic from outside the region and ride hail join the roads. | [The example](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc_region) |
| **2. Run** | The models choose, [AequilibraE](extensions/aequilibrae.md) puts the trips on the roads, and the new times go back to the models, until the trips settle. | [Run the loop](mtc-loop.md) |
| **3. Compare** | Set the run beside 953 counted roads, the riders of each transit operator, and the surveys. The roads come out well, and transit and ride hail don't. | [Beside its traffic counts](bay-area-counts.md) |
| **4. Calibrate** | Write MTC's surveys as 182 targets, and let [`calibrate`](calibration.md) move the constants until the models meet them. | [The 182 targets](bay-area-targets.md), [the calibration](bay-area-calibration.md) |
| **5. Test** | Run the whole loop again, and look at the traffic counts, which the calibration never saw. | [The test](bay-area-calibration.md#the-test) |

## What came out

| | observed | as shipped | calibrated |
| --- | ---: | ---: | ---: |
| survey targets met | | 59 of 182 | **182 of 182** |
| trips by taxi and ride hail | 1.1% | 6.5% | 2.3% |
| transit trips of a weekday, by people who walk to the stop | 1.01 million | 2.05 million | 1.09 million |
| vehicle miles on the counted roads, over the count | | 0.98 | 0.99 |
| how far a road link is typically off | | 21% | 19% |

"As shipped" is the model with the constants that come with ActivitySim. Both columns are runs of all 2.9 million households, except that
the 59 were counted in a run of 50,000.

**Not everything is right yet.** The models still make more trips than the survey found, and the transit riders change lines too often.
[What the calibration does not show](bay-area-calibration.md#what-this-does-not-show) has the list.

## Try it

You need a clone of the repository (`uv sync --extra aequilibrae`), about 10 GB of disk and 16 GB of memory. This runs the calibrated models
for 50,000 of the households:

```console
$ uv run python examples/mtc_region/build.py WORK --calibrated --shadow-pricing --other-traffic --transit
$ uv run choicegraph run WORK/project --name calibrated
```

## Try projects and policies on it

Seventeen [scenarios](scenarios.md) come with the example: tolls and fares, a rail line, a closed bridge, a wider highway, more and fewer jobs.
Each has a range for what a planner would expect, written down before the run. On 50,000 households, every result came out inside its range.

![For each policy, the range that a planner expected for one figure, and what the run said, in percent of the base run: every result
is inside its range](_static/policies.svg)

Two commands write the scenarios and check the results.
[The cases](https://github.com/asiripanich/choicegraph/blob/main/examples/mtc_region/POLICIES.md) says how to run them, and what they can't tell.

```{toctree}
:hidden:

Traffic counts <bay-area-counts>
Targets <bay-area-targets>
Calibration <bay-area-calibration>
```
