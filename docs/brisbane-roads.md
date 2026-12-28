# Its own traffic

**A road is slow because people drive on it, and the model knows who drives.** So a run puts its own cars on the roads. Where a road fills
up, the trips over it take longer, and everybody chooses again with the new times. Now a policy that takes cars off the road also makes the
road faster, and a new suburb makes it slower.

```{raw} html
:file: _generated/showcase/video-own-traffic.html
```

![A loop: everybody chooses, their cars and the other traffic go on the roads, the roads get slower where they fill, and everybody chooses again with the new times, until under 1% of the car trips change](_static/brisbane/own-roads.svg)

## Do the times agree with what people said?

**Yes, to about a minute, at every distance.** In a run of the whole region a trip of 10 to 20 km takes 23.5 minutes, and people said 24.5. In the morning peak a
trip takes 1.31 times as long as on empty roads, and people said the same.

![How many times as long as on empty roads a car trip takes, by the part of the day, and the minutes of a car trip by distance, as people of the survey said it and on the roads as the run fills them](_static/brisbane/own-times.svg)

**Nothing here was moved to fit.** Two things come from the survey: at night, on nearly empty roads, a trip takes 1.14 times as long as the
map says, and how the car trips of a period spread over its hours. Traffic makes the rest. The lanes of a road, what a lane can take and how a full road slows down come from the map and from
handbooks. The chart adds the 3 minutes that people take to get in and out.

**In the middle of the day and the evening peak the run is too quick**: 1.15 and 1.24 times as long as on empty roads, where people said 1.27 and 1.37.
We left it, because a number moved to fit would hide why. The [traffic counts](brisbane-calibration.md#what-is-left-to-check-against) can say whether cars are missing at these hours.

![Map of the main roads around Brisbane from 6 to 9 in the morning. The motorways and many main roads towards the city have more cars than they can take](_static/brisbane/full-roads.svg)

## What it takes

**36 minutes and 4.2 GB of memory for all 3.78 million people**, on a machine with 4 cores and 16 GB. The run went round five times. 6.9% of the car trips changed
in the second pass, 2.3% and 1.2% in the next two, and 0.9% in the last.

```console
$ uv run --extra aequilibrae choicegraph run examples/brisbane/calibrated --name base --blocks 4 --workers 2
```

To run the models once, without the loop, add `--flow models`. They then read [the travel times that the survey gave](brisbane-network.md#check-the-times-before-you-use-them).

| In a pass | How |
| --- | --- |
| **The roads** | The map has 752,905 links, too many to search again and again. Most are streets that no quickest way uses. Without them, and with each road between two junctions as one link, 112,819 are left, and the quickest ways stay the same |
| **Who goes where** | the car trips of the run, by period. Two people in a car are one car |
| **The way** | [AequilibraE](extensions/aequilibrae.md) sends each car the way that is quickest in the traffic, tolls included, until nobody can save time |
| **The new times** | the minutes by car change. Transit keeps to its timetable, and the drive to a station keeps the times that the survey gave |

## The traffic that no household makes

Trucks, vans and cars from elsewhere fill the roads too. The region publishes no table of them that we know of, so **each of these is a stand-in, to be replaced
where you have better**. They are the same in every pass.

| | Vehicles a day | Kilometres a day | Where it comes from |
| --- | ---: | ---: | --- |
| **The region's own cars** | 5,162,000 | 61.9 million | the run |
| **Vans** | 518,000 | 9.6 million | How many for each job and home, and how far: a US handbook for places with no data of their own ([Quick Response Freight Manual](https://ops.fhwa.dot.gov/freight/publications/qrfm2/index.htm)). It has far more trips than Australia, so they are scaled to be 13% of all kilometres, as the ratio of vans to trucks in Sydney says |
| **Trucks** | 191,000 | 4.1 million | the same handbook, scaled to 5.5% of all kilometres, the share in Australia's large cities |
| **Cars from outside** | 38,000 | 1.6 million | 728,000 people live in 68 towns and suburbs up to 200 km around, from Gympie to Byron Bay and Toowoomba. They are taken to visit the region as often as its own people make trips that long |

Left out are those who drive through without a stop, visitors, taxis on their way to the next passenger, and the drive to a station or
to drop somebody there.

## What a road can take

| | Number | From |
| --- | --- | --- |
| Lanes | 1.0 to 3.3 a direction, by the kind of road and how many people live and work near it | the mean of these roads on OpenStreetMap; a guess for the smaller ones |
| Vehicles an hour in a lane | 1,800 on a motorway, 900 on a main road with traffic lights, 600 to 800 on smaller ones | Austroads, Guide to Traffic Management, parts 2 and 3; a guess for the smaller ones |
| Hours that the cars of a period fill | 1.7 before 6:00, 2.6 of the three to 9:00, 5.6 to 15:00, 3.5 to 19:00, 3.7 after | when the survey's people set out: the busiest hour of a period carries more than its share |
| How a full road slows down | 15% longer when as many cars come as it can take, and 3.4 times as long with twice as many | the curve of the US Bureau of Public Roads |
| Tolls | a car's prices of July 2026 at eight places | [Linkt](https://www.linkt.com.au) |
| Minutes that a toll is worth | an hour for $21.93, 40% of the average wage | [Australian Transport Assessment and Planning](https://www.atap.gov.au) |

**No traffic count was used for any of it.** The state counts the cars on its main roads, and those counts are the test. How far off the model may be is
written down before anybody opens them.

## What to look out for

- **Give a busy zone more than one door.** All 14,000 cars that come to the airport in the morning first had to take one small street, and
  waited for hours. One way in for every 1,000 people who live or work in a zone solved it.
- **A road's lanes depend on where it is.** The same kind of main road has one lane in the country and two in the city. With one mean for both,
  the bridges in the city jammed.
- **Do not scale somebody else's trucks by trips alone.** With the handbook's numbers as they are, vans alone would drive a quarter of all kilometres.
- **Compare with what people said before you trust the loop.** A loop always settles on something.
