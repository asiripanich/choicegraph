# Get the same model again

**One command makes every table, every estimate and every calibration again.** Nothing is typed in by hand on the way, so anyone can
check these numbers, change a step, and see what moves.

![Each file is downloaded and its checksum compared with the list. If it is the same the build goes on, and if not it stops and names the file, and you give it a kept copy or say that you want the new one](_static/brisbane/reproduce.svg)

```console
$ uv run --extra aequilibrae --with access-parser==0.0.6 --with rdata==1.1.0 --with fastexcel==0.22.0 \
    python examples/brisbane/build.py --estimate --calibrate
```

It downloads the files, makes the tables (7 minutes), fits all the models in order from their starting values (6 minutes more),
calibrates them in five stages (17 minutes more), and prints the largest difference from the values in the repository, model by model.

**We did this in a fresh copy of the repository**, with every file fetched again. All 1,304 estimated and all 501 calibrated coefficients
came out the same.
On another kind of machine the last digits may differ.

## When a file has changed

[sources.csv](https://github.com/asiripanich/choicegraph/blob/main/examples/brisbane/sources.csv) has the address, the licence and the
SHA-256 checksum of each file. The build never goes on with other data without saying so.

| File | What its publisher does | Where the build gets it |
| --- | --- | --- |
| Travel survey | has kept its old releases so far | the publisher |
| Census areas | a file in a public repository | the publisher |
| People, ages and commutes | has a new address for each year | the publisher |
| Jobs in Brisbane | one table, last changed in 2025 | the publisher |
| Tickets | has a file for each month | the publisher |
| **Timetable** | writes each new one **over the last** | [our copy](https://github.com/asiripanich/choicegraph/releases/tag/brisbane-data-1), then the publisher |
| **Roads and places** | deletes a release after **about two months** | [our copy](https://github.com/asiripanich/choicegraph/releases/tag/brisbane-data-1), then the publisher |

```console
$ python examples/brisbane/build.py --new seq_gtfs.zip  # takes today's timetable
$ python examples/brisbane/build.py --copies FOLDER     # has files that you kept yourself
```

With today's file everything still runs, and the estimates come out a little different.

## Do the same in your project

- **Pin what you download.** An address is not enough: Translink's has whatever timetable is the newest.
- **Keep copies** of what a publisher will replace, if the licence allows it.
- **Fit from the starting values, not from the last fit**, so that the result does not depend on the order you worked in.
- **Write the reason beside each odd rule** in the code. The survey's traps are easy to forget and hard to find twice.
