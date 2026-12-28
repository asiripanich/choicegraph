# Match with ActivitySim

**choicegraph makes the same choices as ActivitySim 1.6.0 from the same specs, but for faults of ActivitySim's own that we know of.** Three
checks of the [MTC starter project](extensions/activitysim/index.md) show it, from the closest to the widest. To check a project of your
own, see [Check that it chooses the same](import-check.md#check-that-it-chooses-the-same).

| Check | Result |
| --- | --- |
| **Same random draws**, 10,000 households, every step | 20 of 24 steps give exactly ActivitySim's choices. The other 4 differ in a few choices (7 to 55), all because of ActivitySim. The check also found two small choicegraph bugs, now fixed |
| **Whole region**, 2.9 million households, 10 choicegraph runs against 1 ActivitySim run | About 3,780 figures compared. Four causes explain every gap; with them removed, the gaps are no bigger than chance. Two more runs on 28 December show nothing new |
| **40 seeds a side**, 5,000 households | 342 of 377 summaries within two standard errors, 5 over three: 3 from a fault of ActivitySim's, 2 by chance |

## Same random draws, every step

Chance hides small differences, so this check removes it. ActivitySim ran 10,000 households of
the MTC region with seed 0 and saved its tables after every step. For each step choicegraph
loaded ActivitySim's tables from just before it, used ActivitySim's own random draw for every
chooser, and compared each choice. If the specs and the code agree, every choice is the same.
They are the same in 20 of the 24 steps, including all the location,
scheduling, tour mode and trip mode choices (logsums within 1e-6).
[`choicegraph compare activitysim`](import-check.md#check-that-it-chooses-the-same) makes the same check on your own
project. With it the MTC starter and six imported examples were checked again on 28 December, and everything that differs but one
logsum is again a fault of ActivitySim's ([the results](import-check.md#what-is-left-in-activitysims-examples)).

The check found two real bugs in choicegraph's MTC starter, fixed in
[PR 437](https://github.com/asiripanich/choicegraph/pull/437): school location computed its
logsum for the wrong period (3% of school choices moved), and the logsum for at-work
subtours left drive-to-transit available (19 of 2,954 choices moved). Four steps still differ, because of
ActivitySim:

| Step | Choices that differ | Why |
| --- | --- | --- |
| Trip mode, trips in school escort bundles | 14 of 12,024 | ActivitySim gives the driver the last child's mode (the second cause below), and labels 14 university trips "school" |
| School escorting | 9 of 30,673 | ActivitySim tests that a work zone is above 0 after zone numbers start at 0, so a worker in the first zone looks like they have no work location |
| Non-mandatory tour frequency | 7 persons of 58,628 | ActivitySim keeps a person's old time windows when escorting moved their tour |
| Stop frequency | 55 of 95,634 trips (origin only) | ActivitySim starts an escorted child's first trip home at home, until its trip destination step puts it right |

## The whole region

All 2,875,192 households, shadow pricing off, 10 choicegraph runs (different seeds) against
one ActivitySim run, on about 3,780 figures: shares, means and counts per model. With one
ActivitySim run, a very small real gap could still hide in the noise.

Four causes explain every gap that is bigger than chance:

1. **ActivitySim takes a school pick-up of two or more children to the wrong school.**
   28,253 tours in the full run. ActivitySim never visits the first school, so its escort tours are shorter:
   3.39 miles on average against 3.44 in choicegraph, which visits every school and leaves no trip chain broken. The ten runs were made
   before [PR 438](https://github.com/asiripanich/choicegraph/pull/438) and still jumped from one school to the other.
2. **ActivitySim copies escort trip modes the wrong way.** The driver takes the mode of the last child
   whose trip comes after the driver's in the trips table, and the children keep their own. Walk is 11.79% of trips in ActivitySim and 11.05% in
   choicegraph. Leave out escorted trips and no mode share differs by more than 0.024 points.
3. **ActivitySim leaves tour durations out of date after school escorting** (255,638 tours), and its
   stop frequency step reads them.
4. **ActivitySim labels some university students' escort trips "school".** Count the two
   purposes together and no stop purpose differs.

```{image} _static/performance/v010-gaps.svg
:alt: Figures differing from ActivitySim by more than 3, 4, 5 and 8 standard errors. Expected by chance 56, 12, 3 and 0. As run 99, 50, 36 and 21. With the four causes removed 57, 13, 3 and 0.
:width: 100%
```

Where chance alone would give 56 figures over 3 standard errors, the run has 99 and, with the four
causes removed, 57. Over 5 it is 36 against 3 expected, then 3. Over 8 it is 21, then none.

**Checked again on 28 December 2026.** Two more runs of the whole region, at commit `fd82262`, give the same picture: 98 figures over 3
standard errors, 55 over 4, 37 over 5 and 22 over 8. What moved since the ten runs comes from the two fixes made after them,
[PR 437](https://github.com/asiripanich/choicegraph/pull/437) and [PR 438](https://github.com/asiripanich/choicegraph/pull/438). A third
run with both taken out differs from the ten by chance alone: 50 figures over 3, 8 over 4, 2 over 5 and none over 8.

<details>
<summary>One figure per model, ActivitySim against choicegraph</summary>

| Model | Figure | ActivitySim | choicegraph | Widest gap among its figures |
| --- | --- | --- | --- | --- |
| Work and school location | Mean miles to work | 11.49 | 11.50 | 0.2% |
| Car ownership | Households with no car | 9.68% | 9.70% | 0.02 points |
| Vehicle type | Vehicles per household | 1.743 | 1.742 | 0.02 points |
| Daily activity pattern | Full-time workers going to work | 82.7% | 82.7% | 0.20 points |
| Work and school timing | Mean work tour start hour | 7.97 | 7.97 | 0.1% |
| School escorting | Households escorting in the morning | 18.65% | 18.68% | 0.03 points |
| Joint tours | Participants per household | 0.160 | 0.159 | 0.9% |
| Other tours | Shopping tours per household | 0.401 | 0.401 | 0.2% |
| Tour mode | Work and school tours by walking | 4.63% | 4.61% | 0.06 points |
| Stops | Work and school tours with no stop | 62.3% | 62.3% | 0.11 points |
| Trips | Trips in total | 27,372,876 | 27,378,494 | 0.4% |

The widest gaps in trip mode (the whole day, all trips) are the escort ones: walk 11.79% against
11.05%, single ride-hail 3.70% against 4.07%, two-person car 18.51% against 18.86%.

</details>

<details>
<summary>What the v0.1.0 benchmark showed</summary>

In the [benchmark](performance.md#v0-1-0-benchmark), with 100,000 households, the counts agree within 0.5%.

- **ActivitySim's stop frequency step has a bug** that explains the 0.3 to 0.4% trip gap (choicegraph makes 949,399 trips against 953,082). It looks up a household's shopping and maintenance tour counts by person ID, so they are usually missing. The times above were measured with the bug in place. The benchmark fix is [PR 430](https://github.com/asiripanich/choicegraph/pull/430) (issue 429).
- **Joint tour participants are 3.7% lower in choicegraph** (15,819 against 16,427). The stop frequency bug cannot cause this, because stop frequency runs after the joint tour models. Those models give the same choices as ActivitySim's on the same draws, so the gap is chance.
- **SANDAG skipped 12 of 50,000 households (0.02%)** in the choicegraph run. A trip with no parking zone in walking distance stopped the whole run; ActivitySim only drops that trip's parking choice. Fixed since by [PR 427](https://github.com/asiripanich/choicegraph/pull/427), so the SANDAG times above are from the run before the fix.

</details>

<details>
<summary>40 seeds a side, 5,000 households</summary>


Every model, from accessibility to trip mode choice, was run 40 times with independent
seeds in each engine, on the same 5,000 households, against ActivitySim 1.6.0. That
gives 377 summaries (zone shares, shares by alternative, means and counts per
household), each compared as the difference of the two means in standard errors.

```{image} _static/performance/parity.svg
:alt: Summaries in each model by how many standard errors apart the two engines are. Of 377, 342 are within 2, 30 between 2 and 3, and 5 over 3.
:width: 100%
```

35 summaries are over 2 standard errors apart and 5 over 3, where chance alone would
give about 18 and 1. The five over 3, and where each comes from:

| over 3 standard errors | ActivitySim | choicegraph | Why |
| --- | --- | --- | --- |
| trips by walking | 0.660 | 0.657 | ActivitySim copies escort trip modes the wrong way (the second cause above) |
| trips by shared ride 3+ | 0.0045 | 0.0049 | the same |
| trips by TNC alone | 0.0129 | 0.0136 | the same |
| grade school students at school in zone 2 | 0.0055 | 0.0040 | chance |
| grade school students at school in zone 7 | 0.071 | 0.073 | chance |

- **Trip modes.** Leave out the half tours that take children to or from school, and no trip mode is more than
  2 standard errors apart: walking is 0.655 on both sides.
- **School zones.** 200 more seeds of school location on each side close both gaps: of 820 pupils, 3.77 in ActivitySim and
  3.75 here go to zone 2, and 59.2 and 59.6 to zone 7. The mean distance to high school is 0.939 miles on both sides.

Two output steps were checked a different way, by applying ActivitySim's own
expressions to the trips of one choicegraph run: the 24 `summarize` outputs agree to
within 6e-7, and all 115 trip matrices agree exactly.

The 40 seeds were last run at commit `fd82262`, on 28 December 2026. The numbers are in
[`mtc_full_parity.json`](https://github.com/asiripanich/choicegraph/blob/main/benchmarks/activitysim/results/mtc_full_parity.json),
and the
[starter project's README](https://github.com/asiripanich/choicegraph/tree/main/choicegraph/extensions/activitysim/projects/mtc)
says how to rerun it.

</details>
