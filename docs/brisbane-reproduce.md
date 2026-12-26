# Make the model again

**One command makes every table, every estimate and every calibration again.** Nothing is typed in by hand on the way, so anyone can
check these numbers, change a step, and see what moves.

![Each file is downloaded and its checksum compared with the list. If it is the same the numbers are the same as ours. If it is a newer one, the build warns and goes on, and the numbers differ a little](_static/brisbane/reproduce.svg)

```console
$ uv run --extra aequilibrae --with access-parser==0.0.6 --with rdata==1.1.0 --with fastexcel==0.22.0 \
    python examples/brisbane/build.py --estimate --calibrate
```

It downloads the files, makes the tables (7 minutes), fits all the models in order from their starting values (6 minutes more),
calibrates them in five stages (17 to 30 minutes more), and prints the largest difference from the values in the repository, model by model.

## Will the numbers be the same?

| Files | Numbers |
| --- | --- |
| **The same as ours** | The 1,304 estimates come out the same. On another kind of machine the last digits may differ. The 501 calibrated coefficients in the repository were found with the solver as it was before [its last change](https://github.com/asiripanich/choicegraph/blob/main/CHANGELOG.md), and half of them now come out within 0.03. The largest difference is 0.9, for cycling on escort tours, which [the targets barely hold](calibration.md#does-anything-hold-this-shift). Nearly as many targets are met: 399 of 424, and 400 before. |
| **Others** | A little different. We tried it with a timetable of one day later and a map of one month earlier: 95% of the estimates moved by less than half their standard error. In a run, the share of every mode stayed within 0.3 points, and boardings of transit within 2%. |

**Yours will most likely be newer.** Two publishers do not keep their old files, so the build takes what they have today, warns, and goes on.
[sources.csv](https://github.com/asiripanich/choicegraph/blob/main/examples/brisbane/sources.csv) has the address, the licence and the
SHA-256 checksum of each file that we used.

| File | What its publisher does |
| --- | --- |
| Travel survey | has kept its old releases so far |
| Census areas | a file in a public repository |
| People, ages and commutes | has a new address for each year |
| Jobs in Brisbane | one table, last changed in 2025 |
| Tickets | has a file for each month |
| **Timetable** | writes a new one **over the last every day** |
| **Roads and places** | deletes a release after **about two months** |

The timetable is read for one Wednesday when schools are open: 3 February 2027, or the first such day in a newer timetable.

To get your own numbers again next year, keep `examples/brisbane/work/data/` and point the build at it:

```console
$ python examples/brisbane/build.py --copies FOLDER
```

## Do the same in your project

- **Pin what you download.** An address is not enough: Translink's has whatever timetable is the newest.
- **Keep copies** of what a publisher will replace, if the licence allows it.
- **Fit from the starting values, not from the last fit**, so that the result does not depend on the order you worked in.
- **Write the reason beside each odd rule** in the code. The survey's traps are easy to forget and hard to find twice.
