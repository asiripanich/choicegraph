# The 182 targets of the Bay Area

**A target is a number from a survey that the run should come close to.** For example, 21.7% of the workers who live in San Mateo county
should work in San Francisco. As shipped the model has 19.5% there, and after [the calibration](bay-area-calibration.md) it has 21.9%.

The Metropolitan Transportation Commission (MTC) calibrated its own model of 2015 to these numbers. Each square is one of them:

```{image} _static/bay-area/targets.svg
:alt: A square for each of the 182 targets in five groups, where people work, how far they go to school, how they travel, which transit they take, and the trips on the way. 59 were met as shipped and the other 123 after the calibration.
:width: 100%
```

## What they say

| | Targets | One of them | From |
| --- | ---: | --- | --- |
| **Where people work** | 25 | 12% of the workers of the East Bay work in San Francisco | census survey, 2011 to 2015 |
| **How far they go to school** | 2 | pupils travel 2.9 miles to school, students 9.4 miles to university | household survey |
| **How they travel** | 93 | 67% of the commuters whose household has a car for every worker drive alone | household and on-board surveys |
| **Which transit they take** | 20 | 40% of the commuters on transit take BART | household and on-board surveys |
| **The trips on the way** | 42 | 68% of the trips of someone who walks to transit for their commute are by transit too | household and on-board surveys |

"How they travel" has the most, because it tells seven purposes apart, from work to a dinner out, and for three of them the households
without a car, with fewer cars than workers, and with enough.

## What the calibration may move

Every target needs something that can move it. `calibrate` adds a number to some constants of a model:

| Model | Numbers | One for each | To meet |
| --- | ---: | --- | --- |
| where people work | 20 | pair of different places | 25 commutes |
| where they study | 2 | mile, for a pupil and for a student | 2 distances |
| the way to travel on a tour | 73 | purpose and way, some by cars too | 93 shares |
| | 16 | purpose and kind of transit | 20 shares |
| the way to travel on each trip | 29 | purpose, and way of the tour and the trip | 42 shares |

There are fewer numbers than targets because shares add up to 100%: once the others are right, the last one is too.

## When is a target met?

When the model is inside its **tolerance**. It is one point (of 100%) for a commute, and two for a kind of transit or a trip. For the way
to travel on a tour it depends on how many tours the survey has: with 5,019 commutes of people who have a car, it is about one point, and
with the 206 of those who have none, up to four.

- **Groups that are too small are taken together.** The survey has thirteen tours to university by people without a car. A constant calibrated
  to thirteen tours runs away.
- **What a survey can't see is no target.** It tells that people travel together by the car they share, so no family in it ever walks
  together. If we asked for that, walking would vanish.
- **The jobs are fixed.** Each part of the region has a given number of jobs, whatever the commute constants say. So the census gives the
  pattern of the commutes, and the run the workers and the jobs. With the raw census shares, some targets could not be met together.
- **Transit riders are counted, the others are not.** So the number of transit tours stays as it was counted, and the other ways to travel
  share the rest. That is MTC's own rule.

The numbers are in workbooks that MTC publishes on GitHub.
[`targets.py`](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/loop-region#calibrated-to-the-regions-surveys) downloads them and
writes a target file for each group. How to write your own is in [Calibration](calibration.md).
