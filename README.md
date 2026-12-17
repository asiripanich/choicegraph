# choicegraph

Choice simulation for strategic transport models: demand models written as YAML specs and
CSV coefficients, run one model year at a time, with a road assignment that repeats until
trips settle. It aims to beat ActivitySim on speed, on memory and on how easy a model is
to read and check.

> **Alpha.** Names and file formats still change, with no backward compatibility.
> [What works today](https://github.com/asiripanich/choicegraph/blob/main/docs/status.md).

## Try it in five minutes

You need Python 3.11 or 3.12. This runs ActivitySim's prototype_mtc example (25 zones of
San Francisco, 1,000 of its 5,000 households) on choicegraph's models.

```
pip install choicegraph
choicegraph new myregion --from mtc          # a project that extends the MTC starter
cd myregion/inputs
B=https://raw.githubusercontent.com/ActivitySim/activitysim/main/activitysim/examples/prototype_mtc/data
curl -fsSLO $B/land_use.csv -O $B/households.csv -O $B/persons.csv -O $B/skims.omx   # 4.7 MB
cd ..
choicegraph run . --option households=1000   # about a minute; the first run compiles its kernels
```

The run is saved in `runs/base/`. The first run is slower because it compiles the models'
kernels (Numba); they are cached on disk, so later runs start warm.

<details>
<summary>What you get</summary>

```
runs/base/
  results/tables/     final_households, final_persons, final_tours, final_trips ... (Parquet)
  results/summaries/  ActivitySim's summaries, as CSV files for a spreadsheet
  results/matrices/   trip matrices by mode and period (OMX)
  graph.html          the run as an interactive graph of steps
  steps.csv           time and memory of every step
```

```
choicegraph runs                                       # list the project's saved runs
choicegraph explain runs/base tour_mode_choice --shares   # tour mode shares from the choice log
choicegraph graph . -o model.html                      # draw the model system
```

</details>

## What next

| You want to | Start at |
| --- | --- |
| a slower, step-by-step first run | [Quickstart](https://github.com/asiripanich/choicegraph/blob/main/docs/quickstart.md) |
| install, or get the road assignment (AequilibraE) | [Install](https://github.com/asiripanich/choicegraph/blob/main/docs/install.md) |
| run a demand and supply loop | [Run the MTC loop example](https://github.com/asiripanich/choicegraph/blob/main/docs/mtc-loop.md) |
| run a whole region in a fixed amount of memory | [Workers, memory and chunks](https://github.com/asiripanich/choicegraph/blob/main/docs/workers-memory-chunks.md): `--memory 16`, `--workers 4` |
| write or change a model | [Writing a model](https://github.com/asiripanich/choicegraph/blob/main/docs/models/index.md) |
| change choicegraph's own code | [Developer guide](https://github.com/asiripanich/choicegraph/blob/main/docs/develop/index.md) |

Starters for ActivitySim's MTC, SANDAG and MWCOG examples ship with the package
(`choicegraph new myregion --from sandag`). The documentation is built from `docs/` with
Sphinx.

## Licence

See the repository for the licence and the third-party notices.
