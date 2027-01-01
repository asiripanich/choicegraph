# Match with ActivitySim

**With the Bay Area's model, the [MTC starter project](extensions/activitysim/index.md), choicegraph 0.7.0 makes the same choices as ActivitySim 1.6.0, but for faults of ActivitySim's own that we know of.** Three
checks show it, from the closest to the widest. [San Diego's model](#san-diegos-model) had two of them. To check a project of your
own, see [Check that it chooses the same](import-check.md#check-that-it-chooses-the-same).

| Check | What it can find | Result for 0.7.0 |
| --- | --- | --- |
| **Same random draws**, 10,000 households | Any difference, in any single choice | 594,746 of 596,631 choices are the same. The other 1,885 (0.3%) come from two faults of ActivitySim's |
| **40 seeds a side**, 5,000 households | A model that is off on average | 342 of 377 summaries within two standard errors, 5 over three: 3 from a fault of ActivitySim's, 2 by chance |
| **Whole region**, 2.9 million households | Small gaps that only many people show | About 3,780 figures compared. Four faults of ActivitySim's explain every gap; without them, the gaps are no bigger than chance |

## Same random draws, every model

Chance hides small differences, so this check removes it. ActivitySim ran 10,000 households of the MTC region and saved its tables after
every step. For each model, choicegraph loads ActivitySim's tables from just before it, uses ActivitySim's own random draw for every
chooser, and compares each choice. If the specs and the code agree, every choice is the same.

```{image} _static/performance/parity-same-draws.svg
:alt: The 28 models of the MTC starter. In 25 every choice is ActivitySim's. Three differ, by faults of ActivitySim's - joint tour frequency in 2 of 6,505 choices, other tour frequency in 7 of 23,361 and trip mode choice in 1,876 of 95,636.
:width: 100%
```

24 of the 28 models match in every choice and logsum (logsums to 7e-5 or closer). The other four:

| Model | What differs | Why |
| --- | --- | --- |
| Trip mode choice | 1,876 of 95,636 choices | ActivitySim never gives an escorted child the driver's mode (the second cause below) |
| Other (non-mandatory) tour frequency | 7 of 23,361 choices | ActivitySim takes the hours that a tour had before school escorting moved it for busy still |
| Joint tour frequency | 2 of 6,505 choices | the same |
| Other (non-mandatory) tour destination | 1 logsum of 15,174, by 0.007; no choice | A random number of its sample lies on the edge between two zones: rounding, on neither side a fault |

Of the 192 columns that both sides have, 187 hold the same values. The other five are about school escort tours and trips, and
[faults of ActivitySim's](import-check.md#faults-of-activitysims-own) explain each.

Run the same check on your own project with [`choicegraph compare activitysim`](import-check.md#check-that-it-chooses-the-same). Six imported
examples were checked with it too ([the results](import-check.md#what-is-left-in-activitysims-examples)).

## The whole region

All 2,875,192 households, shadow pricing off, 10 choicegraph runs (different seeds) against
one ActivitySim run, on about 3,780 figures: shares, means and counts per model. With one
ActivitySim run, a very small real gap could still hide in the noise.

Four causes explain every gap that is bigger than chance:

1. **ActivitySim takes a school pick-up of two or more children to the wrong school.**
   28,253 tours in the full run. ActivitySim never visits the first school, so its escort tours are shorter:
   3.39 miles on average against 3.44 in choicegraph, which visits every school and leaves no trip chain broken.
2. **ActivitySim copies escort trip modes the wrong way.** The driver takes the mode of the last child
   whose trip comes after the driver's in the trips table, and the children keep their own. Walk is 11.79% of trips in ActivitySim and 11.05% in
   choicegraph. Leave out escorted trips and no mode share differs by more than 0.024 points.
3. **ActivitySim leaves tour durations out of date after school escorting** (255,638 tours), and its
   stop frequency step reads them.
4. **ActivitySim labels some university students' escort trips "school".** Count the two
   purposes together and no stop purpose differs.

```{image} _static/performance/parity-gaps.svg
:alt: Figures differing from ActivitySim by more than 3, 4, 5 and 8 standard errors. Expected by chance 56, 12, 3 and 0. As run 99, 50, 36 and 21. With the four causes removed 57, 13, 3 and 0.
:width: 100%
```

Where chance alone would give 56 figures over 3 standard errors, the run has 99 and, with the four
causes removed, 57. Over 5 it is 36 against 3 expected, then 3. Over 8 it is 21, then none.

The ten runs are of an earlier version. Release 0.7.0 ran the whole region once more and gives the same picture: 104 figures
over 3 standard errors, 50 over 4, 30 over 5 and 19 over 8, before the four causes are removed.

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

## San Diego's model

The [SANDAG starter project](https://github.com/asiripanich/choicegraph/tree/main/choicegraph/extensions/activitysim/projects/sandag)
(ABM3, 41 models with a choice to compare) had two of the checks, against ActivitySim 1.6.0 on the small sample of SANDAG's example:
55,269 households in 874 zones, repeated up to 100,000. They ran on 1 January 2027, with the development version after 0.7.0.
Workplace shadow pricing was off in choicegraph, as it [moves nobody](https://github.com/asiripanich/choicegraph/tree/main/choicegraph/extensions/activitysim/projects/sandag#workplace-shadow-pricing) in ActivitySim's run of the example.

### Same random draws, 1,500 households

```{image} _static/performance/parity-same-draws-sandag.svg
:alt: The 41 models of the SANDAG starter. In 37 every choice is ActivitySim's. Four differ - school escorting in 3 of 1,178 choices, and workplace location, joint tour frequency and at-work subtour destination in 1 choice each.
:width: 100%
```

81,470 of 81,476 choices are the same. The other six:

| Model | What differs | Why |
| --- | --- | --- |
| School escorting | 3 of 1,178 tours | ActivitySim ends a pick-up of several children at the last school, choicegraph at the first |
| At-work subtour destination | 1 of 251 choices | ABM3 reads the terminal time and the densities at the start of a subtour from the home, not the workplace |
| Joint tour frequency | 1 of 127 choices | ActivitySim rounds some utilities to half precision |
| Workplace location | 1 of 1,367 choices | A worker with no income: choicegraph leaves out ABM3's terms for incomes of $2 or less |

For this check, trip destination reads what ActivitySim reads: the walk to transit, the parking and the density of a stop come from
where the trip starts and where the half tour ends, not from the stop. In a run of its own, choicegraph reads them at the stop, and 28% of
the stops then go elsewhere. That shows in the next check.

### 100,000 households, two seeds a side

| | ActivitySim | choicegraph |
| --- | --- | --- |
| Tours per household | 2.27 | 2.26 |
| Trips per household | 6.16 | 6.14 |
| Miles to work | 1.72 | 1.75 |
| People with a work or school tour | 34.2% | 34.2% |
| Trips on foot | 59.1% | 59.3% |
| Trips by driving alone | 28.6% | 28.5% |
| Trips by transit | 0.70% | 0.73% |

Of about 950 figures compared, 11 are over 3 standard errors apart. Four come from ActivitySim or ABM3:

| What differs | ActivitySim | choicegraph | Why |
| --- | --- | --- | --- |
| Miles on foot per household | 1.90 | 1.96 | The stops above. On tours without a stop the two are within 1% |
| Trips by two in a car | 5.0% | 4.8% | ActivitySim gives a parent who drives a child the mode of the child |
| Tours marked as leaving the region | 2,761 | 3,093 | ActivitySim loses the mark of the joint ones in a later step |
| Miles by train, walking to it | 14,000 | 16,700 | ABM3 leaves out the correction for how often a station at the region's edge was drawn, so small stations get 3% of the tours that leave the region, not 10% |

The other seven are luck, or close to it:

- **Miles and time to school (3).** The shadow pricing of ABM3 closes full zones one after another, and the last one left takes
  hundreds of preschool children. Which zone that is changes with the seed, on both sides: the fullest zone had 185 to 683 of them in four runs of
  ActivitySim, and 186 to 954 in eight of choicegraph.
- **Tours that start at two of the half hours, and a rare pair of trips out from work (3).** With four more seeds of choicegraph each gap shrinks to under 3 standard errors.
- **One accessibility (1).** It is 0.02% apart. All households share its random draws, which the standard error does not know.

## A bug in ActivitySim's stop frequency

ActivitySim's stop frequency step looks up a household's shopping and maintenance tour counts by person ID, so they are usually
missing. The whole-region runs of ActivitySim on these pages have it repaired
([issue 429](https://github.com/asiripanich/choicegraph/issues/429)).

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

The 40 seeds were run with release 0.7.0, on 1 January 2027. The numbers are in
[`mtc_full_parity.json`](https://github.com/asiripanich/choicegraph/blob/main/benchmarks/activitysim/results/mtc_full_parity.json),
and the
[starter project's README](https://github.com/asiripanich/choicegraph/tree/main/choicegraph/extensions/activitysim/projects/mtc)
says how to rerun it.

</details>
