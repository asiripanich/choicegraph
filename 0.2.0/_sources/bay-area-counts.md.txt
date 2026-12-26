# The Bay Area beside its traffic counts

**How close does a run come to the real roads?** This page puts one run of the whole Bay Area beside what was observed there in
2015: the vehicles that Caltrans's detectors counted on 953 road links, the riders that the transit operators counted, the trips by
mode of the household travel survey, and where people live and work. Nothing in the model was changed to fit them.

**The model has 98% of the vehicle miles that were counted**, with trucks, traffic from outside the region and ride hail on the
roads. The cars of the region's households alone make 59% of them. A single link is less exact: its day is typically off by 21% (RMSE).

```{image} _static/bay-area/counts-by-time.svg
:alt: Vehicle miles on the counted roads by time of day, counted in 2015 and modelled, the model's split into cars and trucks.
:width: 100%
```

## Road by road

Each dot is a stretch of road in one direction. On the dashed line the model has as many vehicles as were counted.

```{image} _static/bay-area/counts-by-road.svg
:alt: A dot for each counted road link, counted vehicles across and modelled vehicles up, scattered around the line where they are equal.
:width: 100%
```

## Place by place

```{image} _static/bay-area/counts-map.svg
:alt: A map of the counted roads, one dot a mile, coloured by the model's vehicles over the counted ones.
:width: 80%
```

- **Too few south of San Francisco**: 0.83 of the counted vehicles in San Mateo county. The [commuters](#how-people-travel-and-where-they-work) show why: too few
  people live in San Francisco and work down the Peninsula, or the other way round. Passengers of the airport are missing too.
- **Too many on the bridges**: 1.22 of the count on the Bay Bridge and 1.53 on the Dumbarton. More people in the model than in the survey live on
  one side of the bay and work on the other.
- **Too many on US 101 south of San Jose.** Most of it is vehicles from outside the region and commercial vehicles, whose spread over
  the region we had to assume.

## How people travel, and where they work

```{image} _static/bay-area/trips-by-mode.svg
:alt: Two bars for each way to travel, its share of a weekday's trips observed and in the model.
:width: 100%
```

```{image} _static/bay-area/boardings.svg
:alt: Two bars for each transit operator, the boardings of a weekday that it counted and those of the model.
:width: 100%
```

```{image} _static/bay-area/commuters.svg
:alt: Two bars for each pair of places, the share of the region's workers who live in one and work in the other, observed and in the model.
:width: 100%
```

**Transit is where the model is furthest off**: it has twice as many boardings as were counted, and three to four times as many on most
of the bus operators. Even that is too kind, because the model puts only the riders who walk to transit on its lines. The 420,000 trips
a weekday that go by car to a station are missing, most of them on BART, which has 0.89 of its own count without them.

Two things to calibrate first are therefore the trips by bus (local buses take 4.3% of all trips, where MTC's target is 2.8%) and by taxi and
ride hail (6.5%, where it is 1.1%). The third is how far people travel to work. [Calibrate the Bay Area to its surveys](bay-area-calibration.md)
does all three.

## Run it yourself

You need a clone of the repository (`uv sync --extra aequilibrae`), about 10 GB of disk and 16 GB of memory. The first command
downloads 1.0 GB. `WORK` is a folder of your choosing.

```console
$ uv run python examples/mtc_region/build.py WORK --households all --shadow-pricing --other-traffic --transit
$ uv run choicegraph run WORK/project --name region --workers 4 --blocks 12
$ uv run --with pyreadr python benchmarks/aequilibrae/counts.py WORK/cache WORK/counts.parquet
$ uv run python benchmarks/aequilibrae/compare_counts.py WORK/counts.parquet WORK/project/runs/region
$ uv run --with openpyxl python benchmarks/aequilibrae/compare_shares.py WORK/cache WORK/project/runs/region --charts CHARTS
$ uv run python benchmarks/aequilibrae/count_charts.py WORK/counts.parquet WORK/project/runs/region CHARTS
```

`--households 50000` instead of `all` takes a third of the time and gives nearly the same roads: the vehicles on a counted link
differ by 2% (RMSE, both after five passes).

| | |
| --- | --- |
| run | 2,875,192 households, trucks, outside traffic, ride hail, transit and shadow prices |
| machine | cloud, 4 cores and 16 GB, December 2026 |
| run time | 3 h 49 min, some of it beside other work |
| of which | six passes of 35 minutes (20 of models, 15 of roads), 8 minutes before them and 12 after, for the tables and the transit riders |
| memory | 6.6 GB at the peak, by the run's own count |
| settled | 0.9% of the car trips moved after the sixth pass |

The steps after the last pass were run apart from the others, after a fault in one of them was fixed.

## Where the numbers come from

- **Counts.** The Metropolitan Transportation Commission (MTC) publishes a typical weekday of each Caltrans detector
  ([pems-typical-weekday](https://github.com/BayAreaMetro/pems-typical-weekday)). `counts.py` matches them to the links of MTC's 2015
  road network as MTC does for its own model, and drops the detectors that look wrong: other lanes than the road has, the peaks of
  the other direction, or a count far from its neighbours'. That leaves half of the freeway miles, and few other roads.
- **Cars of the region's households** are the models' own trips.
- **Trucks, and vehicles from outside the region**, are not modelled person by person. They follow the equations and totals of MTC's
  Travel Model One ([what is in them](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc_region#with-the-other-traffic)).
- **Trips by mode and boardings** are the figures MTC calibrated its model to, from the 2012 California Household Travel Survey, the
  on-board surveys and the operators' counts of 2015.

## What this does not show

- **Not every road was judged.** Almost all the counts are on freeways, so local streets are untested.
- **The region's edge is no test.** The traffic at the gateways is put in from counts, and MTC adjusted its truck rates to counts.
- **Some of the truck and outside traffic is a stand-in** for numbers that MTC keeps on a file share that isn't public. The largest is
  how fast trips of small commercial vehicles fall with time. With a rate a quarter higher or lower they drive 15 or 24 million miles a
  day inside the region, where this run has 19.
- **Cars and vans are not told apart.** The detectors count every vehicle alike. By MTC's times of day, trucks and commercial vehicles
  make 45% of the model's vehicle miles on these roads from 10 to 15 h and 4% from 6 to 10 h, and no count here can confirm that.
- **Large trucks are far too few** where long-distance freight enters: MTC's share for the gateways is 0.6% of the vehicles, and the
  truck census counts several times that.
- **Left out:** air passengers' trips to the airports and the empty miles of ride hail between two rides.

## All the numbers

In the tables of vehicles, the number of the model is over the counted one: 1.00 is equal, and 0.90 is a tenth too few.

```{include} bay_area_output/counts.md
```

```{include} bay_area_output/shares.md
```
