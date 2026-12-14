# The MTC example with a demand and supply loop

ActivitySim's MTC example (25 zones of downtown San Francisco, 5,000 households) with
choicegraph's ActivitySim models making the trips and AequilibraE assigning them to MTC's
own 2015 road network. The congested times go back to the models until the trips settle.

```bash
python benchmarks/aequilibrae/network.py CACHE_DIR WORK/links.parquet   # downloads 11 MB once
python benchmarks/aequilibrae/run_loop.py MTC_DATA WORK                 # the sample's trips, scaled to every household
python benchmarks/aequilibrae/run_loop.py MTC_DATA WORK --traffic 120   # the same on full roads
```

It needs Linux or Windows (AequilibraE has no macOS wheels); `MTC_DATA` is the data folder
of `activitysim create -e prototype_mtc`.

## What was run

2026-12-14, in a Linux container on a laptop that was doing other work, so read the times
as rough. `results/mtc_sample.json` and `results/mtc_full_roads.json` hold every number.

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

## Where this differs from MTC's assignment

- MTC uses Akcelik's delay curve on roads other than freeways. AequilibraE takes one kind
  of curve at a time, so every road uses MTC's freeway curve.
- Left out: trucks, commercial vehicles, trips from outside the region, the Golden Gate
  Bridge's reversible lanes and the bridge bypass links.
- Paths weigh time, tolls and operating cost with MTC's one value of time ($15 an hour).
- Toll skims are the example's own; only times and distances come from the assignment.

## The data

`network.py` downloads two tables from a fixed commit of
[BayAreaMetro/TM1_2015_Base_Network](https://github.com/BayAreaMetro/TM1_2015_Base_Network),
checks their SHA-256 and stops if either differs. It reads them as data and runs nothing
from that repository. The repository states no licence, so the files stay out of this one.
