# MTC with a road assignment loop

ActivitySim's prototype_mtc example (25 zones of downtown San Francisco, 5,000 households)
on choicegraph's models, with AequilibraE assigning the car trips to MTC's own 2015 road
network. The congested times go back to the models until the trips settle. It is the MTC
starter project (`choicegraph/extensions/activitysim/projects/mtc`) with the loop added,
so the models, specs and coefficients are the starter's: the project `extends: activitysim/mtc` and holds only the
files below that differ (`choicegraph lint examples/mtc_small` lists them, `choicegraph config examples/mtc_small` says which file each setting comes from).

```bash
uv sync --extra aequilibrae                       # Linux or Windows; AequilibraE has no macOS wheels
activitysim create -e prototype_mtc -d /tmp/asim  # the example's data (ActivitySim's own installer)
uv run python benchmarks/aequilibrae/network.py /tmp/cache examples/mtc_small/inputs/network/links.parquet   # 11 MB, once
uv run choicegraph run examples/mtc_small --option data_dir=/tmp/asim/prototype_mtc/data --name mtc_small
```

It takes under a minute on 4 cores once its kernels are compiled, and peaks under 1 GB. The
loop stops after three passes, when under 1% of the car trips moved. Every pass chooses the long-term choices
again (accessibility, school and work location, car ownership, vehicles) on the latest
skims, as MTC's Travel Model One does in each feedback pass; on this small sample almost no
one changes (docs/quickstart.md has the counts).

## What differs from the MTC starter project

| File | Change |
| --- | --- |
| `project.yaml` | adds the `aequilibrae` package, the `links` input and option, and `chunk_mb`, keeps the reasons of household 72220 for `choicegraph explain`, and draws with explicit error terms (the default) where the starter sets `method: monte_carlo` to compare with ActivitySim |
| `packages/aequilibrae/entities.yaml` | adds the road network's columns to the extension's `links` table |
| `adapters.py` | cuts the road network (one more entry under `inputs:`) to the zones a run has |
| `packages/aequilibrae/package.yaml` | the road assignment, as the extension's two steps: `free_flow` (the skims of the empty roads), then the road trips (`od_matrices`, the drivers' trips summed inside the loop) and `assign`. Its settings (periods, delay function, algorithm, the scale) are here |
| `packages/aequilibrae/models/classes.yaml` | the classes that drive: the modes each sums (for the road trips) and the costs, closed links and skims each is assigned with |
| `packages/activitysim/package.yaml` | the starter's, without the shadow pricing of the two location models |
| `project.yaml` | `run:`: the empty roads, then a `loop:` over every stage of activitysim but its outputs, then the assignment, then the outputs |
| the two location models | no shadow pricing: it needs more choosers per zone than a sample has |
| `scenarios/dearer_driving.yaml` | a [scenario](../../docs/scenarios.md): driving at 25 cents a mile instead of 18.29; run it with `--scenario dearer_driving` |

## The traffic is scaled by 120

The 5,000 households are a sample of the 25 zones' households; their roads also carry the
rest of the region's traffic, which the example doesn't have. Left alone, the sample puts
about 350 car trips on a network of 28,000 links and the roads stay empty. So the assignment
step takes `scale: 1169.83`, which is 9.7486 (the example's households to every household of
the 25 zones, from `TOTHH`) times 120 (more traffic, invented to load the roads). This tests
that the parts fit together and that times and trips respond to each other. It says nothing
about San Francisco. For no extra traffic set `scale: 9.7486`.

`benchmarks/aequilibrae/README.md` has the checks of the network against the example's
own skims, and the whole region run.
