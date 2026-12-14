# Performance and parity

How choicegraph's [MTC starter project](extensions/activitysim/index.md) compares with
ActivitySim 1.6.0. Run time and memory will be added once they have been measured on an
otherwise idle machine.

## Parity with ActivitySim

Every model, from accessibility to trip mode choice, was run 40 times with independent
seeds in each engine, on the same 5,000 households, against ActivitySim 1.6.0. That
gives 377 summaries (zone shares, shares by alternative, means and counts per
household), each compared as the difference of the two means in standard errors.

```{image} _static/performance/parity.svg
:alt: Summaries in each model by how many standard errors apart the two engines are. Of 377, 336 are within 2, 34 between 2 and 3, and 7 over 3.
:width: 100%
```

41 summaries are over 2 standard errors apart and 7 over 3, where chance alone would
give about 18 and 1. So there is more difference than noise explains, though every
remaining gap over 3 is small in absolute terms:

| over 3 standard errors | ActivitySim | choicegraph |
| --- | --- | --- |
| grade school students at school in zone 9 | 0.174 | 0.178 |
| non-mandatory tours by shared ride 3+, no toll | 0.048 | 0.051 |
| non-mandatory tours with no stops | 0.787 | 0.793 |
| eating out stops on school tours | 0.081 | 0.096 |
| trips by shared ride 3+ | 0.0045 | 0.0048 |
| trips by TNC alone | 0.0128 | 0.0135 |
| trips by walking | 0.660 | 0.658 |

The one large gap found earlier, mean distance to school for high school students
(0.962 miles against ActivitySim's 0.934), came from how many zones each student's
sample drew. With that matched, the 40-seed runs gave 0.942 against 0.934, and 240
seeds of school location gave 0.9385 against 0.9386, so what was left was chance.

Two output steps were checked a different way, by applying ActivitySim's own
expressions to the trips of one choicegraph run: the 24 `summarize` outputs agree to
within 6e-7, and all 115 trip matrices agree exactly.

The 40-seed comparison was last run at commit `ff0beb2`. The numbers are in
[`mtc_full_parity.json`](https://github.com/asiripanich/choicegraph/blob/main/benchmarks/activitysim/results/mtc_full_parity.json),
and the
[starter project's README](https://github.com/asiripanich/choicegraph/tree/main/choicegraph/extensions/activitysim/projects/mtc)
says how to rerun it.
