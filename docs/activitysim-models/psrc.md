# PSRC, Seattle

**MTC's models on a piece of Seattle, and the simplest of ActivitySim's examples with two zone levels.** ActivitySim
calls it `placeholder_psrc`. Every coefficient it shares with the San Francisco example, `prototype_mtc`, has the same
value.

```{raw} html
:file: ../_generated/showcase/asim-model-psrc.html
```

## Get it and run it

```console
$ python examples/activitysim/get.py psrc my_psrc
$ choicegraph run my_psrc --sample 2000
```

```{literalinclude} ../activitysim_models_output/psrc/run.txt
:language: text
```

Measured on 4 cores and 16 GB of memory. The first run also compiles the kernels; later runs take about 12 seconds.

The run warns that the samples of destinations compute utilities for all 487 zones. That costs time, nothing else: the
distance here is between small zones, so there is no large zone to draw first.

## What is special here

### Two zone levels

People choose among 487 small zones. Most skims are between the 27 large zones that hold them.

![The sample's 27 large zones, each with a dot for each of its small zones](../_static/activitysim-models/psrc-zones.svg)

The import writes `adapters.py`, which builds both skim stores on the first run. The project names them:

```yaml
skims:
  store: skims/large        # between large zones
  small_zones: skims/small  # which large zone each small one is in, and near pairs
```

A walk between two small zones reads the pair's own distance when it is listed, else the distance between their large
zones ([the rules](../two-zone.md)). This sample lists one pair only, so it is nearly always the large zones' distance.

### Why nobody takes transit

The only transit in the skims is a local bus, and these skims hold its boardings in hundredths: 100 is one bus. The
spec, like MTC's, expects a count and takes the first one off:

```yaml
- |-
  p.coef_ivt_9[tour_purpose, alt] * (c.xfers_wlk_multiplier_tour_mode_choice * (max(od.WLK_LOC_WLK_BOARDS - 1, 0) + max(do.WLK_LOC_WLK_BOARDS - 1, 0)))
```

![As imported, one bus reads as 99 transfers and 990 minutes of penalty each way](../_static/activitysim-models/psrc-boardings.svg)

The import keeps what ActivitySim's files say, so the run has no transit trips.

## Try a change

[A scenario](../scenarios.md#scale-skims) can put the boardings right without touching the skim files:

```yaml
# my_psrc/scenarios/boardings_as_count.yaml
description: boardings as a count of rides, not in hundredths
skims:
  times: {"*_BOARDS": 0.01}
```

```console
$ choicegraph run my_psrc --sample 2000 --scenario boardings_as_count
$ choicegraph compare boardings_as_count my_psrc
```

```{literalinclude} ../activitysim_models_output/psrc/compare.txt
:language: text
```

About 3 trips in 100 now go by bus, mostly instead of driving alone, cycling or a ride-hail car.

## How far it matches ActivitySim

18 of the 19 models compared choose the same, and `stop_frequency` differs by a fault of ActivitySim's. The six
destination models were not compared ([details](../import-check.md#what-is-left-in-activitysims-examples)).

## What it is not

- A sample of 27 large zones, 14,871 households and 9,686 jobs. Its numbers say nothing about Seattle.
- Not a PSRC model: the coefficients are MTC's.
- The transit skims are rough. Every fare is 2.50, and every place is taken to be a third of a mile from a stop.
- The full region is not part of the sample.
