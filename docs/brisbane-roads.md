# Its own traffic

**A road is slow because people drive on it, and the model knows who drives.** So a run puts its own cars on the roads. Where a road fills
up, the trips over it take longer, and everybody chooses again with the new times. Now a policy that takes cars off the road also makes the
road faster, and a new suburb makes it slower.

```{raw} html
:file: _generated/showcase/video-own-traffic.html
```

![A loop: everybody chooses, their cars and the other traffic go on the roads, the roads get slower where they fill, and everybody chooses again with the new times, until under 1% of the car trips change](_static/brisbane/own-roads.svg)

## Do the times agree with what people said?

**Yes for most of the day, and the morning is too slow.** In a run of the whole region a trip of 10 to 20 km takes 26.1 minutes, and people said 24.9.
In the evening peak a trip takes 1.19 times as long as at night, and people said 1.18. In the middle of the day both are 1.08.

![How many times as long as at night a car trip takes, by the part of the day, and the minutes of a car trip by distance, as people of the survey said it and on the roads as the run fills them](_static/brisbane/own-times.svg)

**Nothing here was moved to fit.** Two things come from the survey: at night, on nearly empty roads, a trip takes 1.18 times as long as the
map says, and how the car trips of a period spread over its hours. Traffic makes the rest. The lanes of a road, what it can take, the wait at traffic lights and how a full road slows down come from
the map and from handbooks. The chart adds the 3 minutes that people take to get in and out.

**From 6 to 9 in the morning the run is too slow**: 1.28 times as long as at night, where people said 1.14. Nearly four fifths of the morning's extra time is on
roads with more cars than they can take, and trips into the inner city are the slowest. So probably too many cars go there in the morning. We left it, because a number moved to fit would hide why.
The [traffic counts](brisbane-calibration.md#what-is-left-to-check-against) can say how many cars there really are.

![Map of the main roads around Brisbane from 6 to 9 in the morning. The motorways and many main roads towards the city have more cars than they can take](_static/brisbane/full-roads.svg)

## What it takes

**About an hour and 5 GB of memory for all 3.78 million people**, on a machine with 4 cores and 16 GB. The run went round seven times. 8.9% of the car trips changed
in the second pass, 3.3% in the third, and just under 1% in the last. Putting the riders on their lines at the end is two and a half minutes of it.

```console
$ uv run --extra aequilibrae choicegraph run examples/brisbane/calibrated --name base
```

To run the models once, without the loop, add `--flow models`. They then read [the travel times that the survey gave](brisbane-network.md#check-the-times-before-you-use-them).

| In a pass | How |
| --- | --- |
| **The roads** | The map has 752,905 links, too many to search again and again. Most are streets that no quickest way uses. Without them, and with each road between two junctions as one link, 114,548 are left, and the quickest ways stay the same |
| **Who goes where** | one car for each trip of the run that [somebody drives](brisbane-cars.md#on-the-roads), by period |
| **The way** | [AequilibraE](extensions/aequilibrae.md) sends each car the way that is quickest in the traffic, tolls included, until nobody can save time |
| **The new times** | the minutes by car change. Transit keeps to its timetable, and the drive to a station keeps the times that the survey gave |

## Who waits at the lights

**In town a car waits at traffic lights, also when hardly anybody else is there.** The map has the lights of 2,561 junctions. Nobody publishes how
long each one is red, so a handbook for such places gives it.

```{raw} html
:file: _generated/showcase/video-brisbane-lights.html
```

![Where two main roads cross, a car waits 18 seconds on average to go straight on and 51 to turn right, which waits for its own arrow. The lights go round once in 120 seconds where two main roads meet, in 90 where a smaller road meets a main one, in 60 where two smaller ones meet, and in 60 everywhere from 19:00 to 6:00](_static/brisbane/lights.svg)

- **A road's time has the wait at the lights it comes to**, and where more cars come than one green lets through, the queue grows with them.
- **2,908 right turns wait for an arrow of their own**, across the traffic. Drivers know it, and some turn elsewhere.
- **From 19:00 to 6:00 the lights go round quickly**, and a gap to turn in comes soon.

## Who rides which line

After the last pass the run puts its riders on the lines of the timetable. `outputs/aequilibrae/transit.parquet` then says how many board and ride each
bus, train, tram and ferry, piece by piece. Who parks at a station or is dropped off there rides from that station.

![Boardings on a weekday by kind of line. Bus: 353,000 by the tickets and 449,000 in the run. Train: 173,000 and 190,000. Tram: 44,000 and 11,000. Ferry: 22,000 and 3,000](_static/brisbane/riders.svg)

**Trains come close to the tickets. Buses carry too many, and trams and ferries far too few.** The run weighs a minute the same on each of them, and takes the quickest way.
The tickets are a check, so nothing was moved to match them.

## The traffic that no household makes

Trucks, vans and cars from elsewhere fill the roads too. The region publishes no table of them that we know of, so **each of these is a stand-in, to be replaced
where you have better**. They are the same in every pass.

| | Vehicles a day | Kilometres a day | Where it comes from |
| --- | ---: | ---: | --- |
| **The region's own cars** | 5,676,000 | 63 million | the run |
| **Vans** | 546,000 | 10.0 million | How many for each job and home, and how far: a US handbook for places with no data of their own ([Quick Response Freight Manual](https://ops.fhwa.dot.gov/freight/publications/qrfm2/index.htm)). It has far more trips than Australia, so they are scaled to be 13% of all kilometres, as the ratio of vans to trucks in Sydney says |
| **Trucks** | 201,000 | 4.3 million | the same handbook, scaled to 5.5% of all kilometres, the share in Australia's large cities |
| **Cars from outside** | 38,000 | 1.6 million | 728,000 people live in 68 towns and suburbs up to 200 km around, from Gympie to Byron Bay and Toowoomba. They are taken to visit the region as often as its own people make trips that long |

Left out are those who drive through without a stop, visitors, taxis on their way to the next passenger, and lifts from outside the home.

## What a road can take

| | Number | From |
| --- | --- | --- |
| Lanes | 1.0 to 3.3 a direction, by the kind of road and how many people live and work near it | the mean of these roads on OpenStreetMap; a guess for the smaller ones |
| Vehicles an hour in a lane | 1,800 on a motorway, 900 on a main road with traffic lights, 600 to 800 on smaller ones | Austroads, Guide to Traffic Management, parts 2 and 3; a guess for the smaller ones |
| Hours that the cars of a period fill | 1.7 before 6:00, 2.6 of the three to 9:00, 5.6 to 15:00, 3.5 to 19:00, 3.7 after | when the survey's people set out: the busiest hour of a period carries more than its share |
| How a full road slows down | 15% longer when as many cars come as it can take, and 3.4 times as long with twice as many | the curve of the US Bureau of Public Roads |
| Where the lights are | 2,561 junctions | OpenStreetMap |
| How long they take | a round of 60 to 120 seconds, of which a main road has green for 45% | [a guide for places without signal plans](https://doi.org/10.17226/23632), from the United States. Queensland's department of roads says [60 to 160 seconds for Brisbane](https://www.tmr.qld.gov.au/-/media/busind/techstdpubs/Cycling/Guideline-Options-for-reducing-pedestrian-delays-at-traffic-signals-.pdf?la=en). With the longest usual rounds, driving would take about 2% longer |
| How a queue at lights grows | 30 to 50 seconds more when as many cars come as the green lets through | the same guide |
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
