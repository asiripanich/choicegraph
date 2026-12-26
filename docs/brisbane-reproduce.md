# Get the same model again

**One command makes every table again, and one more makes every estimate again.** Nothing is typed in by hand on the way, so anyone can
check these numbers, change a step, and see what moves.

![Each file is downloaded and its checksum compared with the list. If it is the same the build goes on, and if not it stops and names the file, and you give it a kept copy or say that you want the new one](_static/brisbane/reproduce.svg)

```console
$ uv run --extra aequilibrae --with access-parser==0.0.6 --with rdata==1.1.0 \
    python examples/brisbane/build.py --estimate
```

It downloads the files, makes the tables (7 minutes), fits all the models in order from their starting values (6 minutes more), and prints
the largest difference from the values in the repository, model by model.

**We did this in a fresh copy of the repository**, with every file downloaded again: 13 minutes, and all 1,304 coefficients came out the same.
On another kind of machine the last digits may differ.

## When a file has changed

[sources.csv](https://github.com/asiripanich/choicegraph/blob/main/examples/brisbane/sources.csv) has the address, the licence and the
SHA-256 checksum of each file. The build never goes on with other data without saying so.

| File | What its publisher does | If it is gone |
| --- | --- | --- |
| Travel survey | has kept its old releases so far | a kept copy: the licence allows one |
| Census areas | a file in a public repository | the Bureau of Statistics publishes the same areas |
| **Timetable** | writes each new one **over the last** | a kept copy, or today's |
| **Roads and places** | deletes a release after **about two months** | a kept copy, or today's |

```console
$ python examples/brisbane/build.py --copies FOLDER     # has the kept files
$ python examples/brisbane/build.py --new seq_gtfs.zip  # takes today's
```

With today's file everything still runs, and the estimates come out a little different.

## Do the same in your project

- **Pin what you download.** An address is not enough: Translink's has whatever timetable is the newest.
- **Keep copies** of what a publisher will replace, if the licence allows it.
- **Fit from the starting values, not from the last fit**, so that the result does not depend on the order you worked in.
- **Write the reason beside each odd rule** in the code. The survey's traps are easy to forget and hard to find twice.
