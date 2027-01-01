<!-- Copied from docs/scenario-reuse.md by scripts/update_skills.py. Edit that page, not this copy. -->

# What a scenario takes from its base


**A scenario runs only the steps from its change on.** The steps before it would do again what they did in `runs/base`, so their choices and tables are taken from there:


```console
$ choicegraph run .
$ choicegraph run . --scenario trip_time
taking 33 of 45 steps from runs/base, starting at stop_frequency
```

The results are those of a run of every step, choice for choice, also when one of the two runs is [in blocks](https://cg.amarin.dev/stable/workers-memory-chunks.html) and the other is not. The run it starts from is that of the scenario
it [starts from](future-years.md), else `runs/base`, and must have finished with the same seed, flow, packages, mode and options.

## How much it saves

That depends on what the scenario changes:

| The scenario changes | On the MTC starter it takes |
|---|---|
| a coefficient of trip mode choice, or the stops on the way | 33 of 45 steps |
| a cost or a fare | 2, as the choice of a school or a work place reads it already |
| the skims, or an input file | none |

It starts at a [checkpoint](https://cg.amarin.dev/stable/models/call.html#checkpoints-as-the-run-goes). The project's own run saves one after each stage of its package, and so does the run of a scenario that another one starts from.
In a package without stages it is every fifth step.

## When every step runs

**When anything else changed too, every step runs**, and the first line says why:

```text
running every step: inputs/persons.csv changed since runs/base ran
```

- **What it looks at**: the input files, the skims, every Python file of the project, choicegraph itself, the settings of the run, and what each step reads.
- **What it can't see**: a file outside the inputs folder that your own Python opens by itself. After a change to such a file, run the project again, or give `--cold`.
- **`--cold` runs every step.** So does `--checkpoint all` on the command, as the run then makes them all itself.
- **The two runs stay apart.** The scenario's folder has all it took, so you can delete the base run, or run it again.
- [`steps.csv`](https://cg.amarin.dev/stable/run-output.html#the-time-and-memory-of-each-step) says in `taken_from` which steps came from where. A [study](studies.md) saves in the same way.


## The loop and the shadow prices

The steps that the scenario does run start from what that run found, and the next lines say so:

```text
loop: starts from the final road times of runs/base (its skim version 4); --cold starts from the project's skims
shadow prices: start from those of runs/base; --cold starts afresh
```

**A [loop](https://cg.amarin.dev/stable/models/loops.html)** between demand and supply starts from the base's final road times, which saves passes when the scenario leaves
the roads much as they were. On `examples/mtc/loop` (5,000 households) the base takes 3 passes and a scenario that changes nothing 2.
`dearer_driving` takes 4 with or without this start, as a handful of its about 350 car trips can add a pass.
The two `dearer_driving` runs ended 1.3% apart in vehicle hours.

- Only the loop starts there. The steps before it read the skims that the base's read, or are taken from it. The loop itself always runs whole.
- The run's folder gets the road times as links (copies where the disk cannot link), so the base can be run again later.
- A scenario whose `skims:` names another store starts from that store's times; with `times:` alone it starts from the base's.

**[Shadow prices](https://cg.amarin.dev/stable/models/shadow-pricing.html#results-and-saved-prices)** start from the base's, with or without a loop. A zone whose target changed,
because the scenario moves jobs or school places, starts afresh. So does every zone with the `simulation` method, and a model whose prices the base found by [another method](https://cg.amarin.dev/stable/models/shadow-pricing.html#try-another-method). A model that
the scenario leaves alone fits in its first round and makes the base's choices. One that is taken from the base has its prices too, settled or not.

## Another base run

Without a base to start from, the run says why, runs every step and starts cold, as the base did. `--cold` does so anyway. `--base RUN` names another
base run, by name or folder:

```console
$ choicegraph run . --name base_2000 --option households=2000 --checkpoint stages
$ choicegraph run . --scenario dearer_driving --option households=2000 --base base_2000
```

A run under a name of its own saves checkpoints only when you ask for them. Without `--checkpoint stages` the scenario would run every step, and start from its road times and shadow prices alone.
That run must fit as `runs/base` would: one with other options, or of a scenario that this one does not start from, is no base. `compare` then puts the
scenario beside it unless you give another. `run.json` names what the run started from (`base_run`, `warm_start`, `warm_prices`). A run
[carried on from a checkpoint](https://cg.amarin.dev/stable/models/call.html#carrying-on-from-a-checkpoint) starts as the checkpoint's run did, and warns
when it cannot, because the base was run again since or is gone.
