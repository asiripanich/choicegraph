# The MTC example with a demand and supply loop

ActivitySim's MTC example (25 zones of downtown San Francisco, 5,000 households) with
choicegraph's ActivitySim models making the trips and AequilibraE assigning them to MTC's
own 2015 road network. The congested times go back to the models until the trips settle.

Two example projects hold the loop, and their READMEs say how to run it:
[`examples/mtc_small`](../../examples/mtc_small/README.md) on the 25 zones and
[`examples/mtc_region`](../../examples/mtc_region/README.md) on a sample of the whole region.
This folder keeps the scripts that make their data (`network.py`, `transit.py`, `region.py`, `other_traffic.py`, `zone_shapes.py`),
the scripts that put a run beside what was observed ([below](#beside-what-was-observed)), the checks of the network, and the
figures of the loop's first runs.

## What was run

2026-12-14, in a Linux container on a laptop that was doing other work, so read the times
as rough. `results/mtc_sample.json` and `results/mtc_full_roads.json` hold every number. The
script that made these runs is gone: `examples/mtc_small` scales its trips as the second column
does, and as the first with `scale: 9.7486` in its `assign.yaml`.

| | sample's trips | 120 times the trips |
| --- | --- | --- |
| car trips that moved, by iteration (stops under 1%) | 0% | 1.3%, 0.6% |
| iterations | 2 | 3 |
| busiest link, volume over capacity | 0.04 | 1.17 |
| mean PM minutes between zones (3.25 on empty roads) | 3.25 | 3.56 |
| final assignment gap (the target is 1e-4) | 0 | 9.7e-5 |
| run time (42 s without a loop or roads) | 80 s | 108 s |
| peak memory (4.3 GB without) | 4.7 GB | 5.0 GB |

- **The network is right.** On empty roads, the times between different zones are within
  0.004 minutes of the example's own early-morning skims on average (0.19 at most;
  correlation above 0.999), and distances within 0.003 miles (0.27 at most). Within-zone
  times match except in three zones, whose nearest zone is outside the sample.
- **The sample can't fill the roads.** Its residents make about 24,000 trips a day, 360 of
  them by car, and the other 1,429 zones' traffic is missing. So the first column tests
  that the parts fit together, and the second, with invented traffic, that times and
  trips respond to each other. Neither says anything about San Francisco.
- **Car trips answer only a little.** Even on the full roads an average trip gets about
  0.3 minutes slower in the PM, and few of these residents drive.
- **The loop sums car trips alone.** The stopping rule counts every trip that the loop's
  `od_matrices` steps sum. With all 24,000 trips in it, walking hid the car trips, so the
  loop sums the drivers' trips and the full matrices are summed once after it.

## The whole region

`region.py` draws a sample of households from ActivitySim's full MTC example (1,454 zones,
2.9 million households). `examples/mtc_region/build.py` calls it, and makes a project that
scales the sample's trips to every household:

```bash
python examples/mtc_region/build.py WORK --households 30000 --passes 2   # downloads 1.0 GB once
choicegraph run WORK/project --out WORK/run
```

On a sample, school and workplace location run without shadow pricing. ActivitySim's
simulation method closes a zone for good once its share of the choosers passes its share
of the target, and a sample has only a few choosers in each zone. Most zones close, and
the last open ones fill: with 30,000 households, two zones near Gilroy drew 10 to 15 times
their share of the region's jobs, their one-lane roads ran at over 1,000 times their
empty-road time, and the AM and PM assignments stopped at the 500-iteration cap above the
1e-4 gap.

2026-12-14, 30,000 households, two rounds of the loop, in a Linux container with 4 cores
and 15 GB (`results/mtc_region_30k.json`):

| | round 1 | round 2 |
| --- | --- | --- |
| assignment iterations (EA, AM, MD, PM, EV) | 2, 47, 18, 42, 7 | 2, 37, 18, 38, 7 |
| worst final gap (the target is 1e-4) | 1.0e-4 | 9.9e-5 |
| road assignment and its skims | 3.3 minutes | 3.0 minutes |
| car trips that moved since the round before | | 9.5% |

- The whole run took 15 minutes. Peak memory read 10.5 GB, most of it the skims, which
  are mapped from disk; the memory in use never passed 4.4 GB.
- Two rounds don't settle the trips: 9.5% moved, against the 1% the loop stops at.
- AM driving times between zones average 51 minutes, against 59 in the example's own
  skims (14 and 15 by trip). Trucks and trips from outside the region are left out.
- The 25-zone results above were run before this change, with shadow pricing.

## Beside what was observed

[The docs page](../../docs/bay-area-counts.md) shows the whole region beside the traffic counts of 2015, and has the commands.

| script | what it does |
| --- | --- |
| `other_traffic.py` | the trucks, and the cars and trucks from outside the region, by MTC's equations; `examples/mtc_region/build.py --other-traffic` calls it |
| `counts.py` | matches the weekday counts of Caltrans's detectors, as MTC publishes them, to the links of `network.py`: 953 links, 52% of the freeway miles |
| `compare_counts.py` | one or more runs over the counts, by time of day, county, road, bridge and county line, and for large trucks |
| `compare_shares.py` | runs beside the trips by mode that MTC calibrates to, the transit trips of its on-board surveys, the boardings of each transit operator, and where people live and work |
| `count_charts.py` | the charts and the map of the docs page |
| `calibration_chart.py` | the [targets](../../docs/bay-area-targets.md) of a [calibrated](../../docs/bay-area-calibration.md) project beside two of its runs |

What `counts.py` drops and why, and what `other_traffic.py` had to assume, stand in the scripts. Two separate reviews checked them
against MTC's scripts and the raw counts.

## Where this differs from MTC's assignment

- MTC uses Akcelik's delay curve on roads other than freeways. AequilibraE takes one kind
  of curve at a time, so every road uses MTC's freeway curve.
- Left out: trucks, commercial vehicles and trips from outside the region, unless the example is built with
  `--other-traffic`; the Golden Gate Bridge's reversible lanes; and the closing of three bridges' carpool lanes outside the peaks
  (cars pay the same toll there, and large trucks may not use them).
- Paths weigh time, tolls and operating cost with MTC's one value of time ($15 an hour).
- Toll skims are the example's own; only times and distances come from the assignment.

## The data

`network.py` downloads two tables from a fixed commit of
[BayAreaMetro/TM1_2015_Base_Network](https://github.com/BayAreaMetro/TM1_2015_Base_Network),
checks their SHA-256 and stops if either differs. It reads them as data and runs nothing
from that repository. The repository states no licence, so the files stay out of this one.

`zone_shapes.py` does the same with the shapes of the zones, from a fixed commit of
[BayAreaMetro/travel-model-one](https://github.com/BayAreaMetro/travel-model-one), and writes them as the GeoJSON file that `map:` of a
project names. Their numbers are those of the data: 1,448 of the 1,454 zones hold the road network's own centre point of the same number.
