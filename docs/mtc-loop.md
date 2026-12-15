# MTC with a road assignment loop

`examples/mtc_loop` is the larger example: ActivitySim's prototype_mtc (25 zones of
downtown San Francisco, 5,000 households) on choicegraph's models, with
[AequilibraE](extensions/aequilibrae.md) assigning the car trips to MTC's own 2015 road
network. Each pass makes the day's trips, assigns the car trips, and hands the congested
times back to the models, until under 1% of the car trips move.

```bash
uv sync --extra aequilibrae                       # Linux or Windows; no macOS wheels
activitysim create -e prototype_mtc -d /tmp/asim  # the example's data
uv run python benchmarks/aequilibrae/network.py /tmp/cache examples/mtc_loop/network/links.parquet
uv run choicegraph run examples/mtc_loop --option data_dir=/tmp/asim/prototype_mtc/data --out runs/mtc_loop
```

The project is the [MTC starter project](extensions/activitysim/index.md) with the loop
added: an `Empty roads` step first, and the models from the daily pattern to trip mode
choice inside a `loop:` that ends with the assignment.

```{literalinclude} ../examples/mtc_loop/packages/activitysim/package.yaml
:language: yaml
:caption: examples/mtc_loop/packages/activitysim/package.yaml, the loop
:start-at: "  - loop:"
:end-at: "      steps:"
```

## What a run does

Three passes, on 4 cores of a cloud machine: 99 seconds, peaking at 0.92 GB. This is the
run's loop record (`log/loops.parquet` in the run folder):

| pass | car trips that moved | trips a day (sample) | change in the skims, minutes | assignment gap | vehicle hours |
| --- | --- | --- | --- | --- | --- |
| 1 | | 346.9 | 1.34 | 9.0e-5 | 24,952 |
| 2 | 1.70% | 346.8 | 0.36 | 9.2e-5 | 24,934 |
| 3 | 0.85%, so it stops | 346.4 | 0.32 | 9.3e-5 | 24,896 |

The gap is AequilibraE's, against a target of 1e-4. The busiest road reaches 1.17 times
its capacity in the PM peak.

:::{important}
**The traffic is scaled up by 120.** The example's 5,000 households are a sample, and its
roads also carry the rest of the region's traffic, which the example doesn't have. As it
is, the sample puts about 350 car trips on 28,000 links and the roads stay empty, so the
loop would have nothing to settle. The assignment step takes `scale: 1169.83`, which is
9.7486 (the example's households to every household of the 25 zones) times 120 (traffic
invented to load the roads). The run shows that the parts fit together, and that times
and trips answer each other. It says nothing about San Francisco. Set `scale: 9.7486`
to run without the extra traffic.
:::

On empty roads the network's times between zones match the example's own skims to within
0.004 minutes on average. The checks, and a run on a 30,000 household sample of the whole
region (1,454 zones), are in `benchmarks/aequilibrae/README.md`.
