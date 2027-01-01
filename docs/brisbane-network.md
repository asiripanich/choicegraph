# Network and travel times

**Where people go, and how, depends on how long it takes.** This step turns a map and a timetable into the minutes between every two of the
2,121 zones, by car, on foot and by transit, at five times of the day.

![Two maps of the zones, shaded by minutes to the centre of Brisbane. By car most of the region is within an hour and a half. By transit only what lies along the train lines is, and some zones have none](_static/brisbane/to-the-city.svg)

| Part | From | Becomes |
| --- | --- | --- |
| **Zones** | 8,131 census areas and the places on the map | 2,121 zones, each with its number of shops, schools, offices and more |
| **Roads** | OpenStreetMap | 752,905 links with a length, a speed and the wait at traffic lights |
| **Transit** | one school-day Wednesday of the timetable | 1,422 lines, with how often each runs in each period and how long it takes then |
| **Travel times** | all of the above, with [AequilibraE](extensions/aequilibrae.md) | car, walk, transit, and transit reached by car |

## Check the times before you use them

The survey asked how long each trip took. That is a free test of the network, and every model after it depends on the answer.

![Minutes of a car trip as people said it and on the network, by distance. They differ by at most three minutes](_static/brisbane/car-times.svg)

**One number for each period came from the survey.** The map knows speed limits and [traffic lights](brisbane-roads.md#who-waits-at-the-lights), and no traffic. So we multiply
the time between the lights by 1.18, which is what people took at night, and the whole by what they took on top of it in the other periods: 1.08 times in the morning peak, 1.03 in the
middle of the day, 1.13 in the evening peak, and nothing in the evening. The chart adds the 3 minutes that people take to get in and out.
The model's travel times leave them out, as the constants of its modes stand for them. How the time grows with distance was not fitted, and
it agrees.

**Park and ride has one station** for each home and place to go, the one that makes the way there and the way back together the quickest. So
[the car is where its driver left it](brisbane-cars.md#every-car-comes-home). A minute of driving counts like four on the train, for full car parks and the traffic
towards the city. With that, half of the survey's park-and-ride tours would drive less than 5.7 km to the station, and they did 5.5.

The models are estimated on these times. In a run of the calibrated models, [its own trips make the traffic](brisbane-roads.md), and only the night's
number is left.

## What to look out for

- **Cut the map wider than the region.** The fastest road between two suburbs may leave it.
- **Take one ordinary day from the timetable.** A file covers weeks, and a holiday runs fewer services.
- **Let a bus take its own time in each period.** The timetable gives buses 11% less than their mean of the day after 19:00, and 3% more in the two peaks.
- **Look at who has no transit.** 22% of the pairs of zones have none in the morning peak, and the models then don't offer it.
- **Places are not jobs.** The map counts a shop and a tower of offices once each. So the fit has a term for the
  city centre, and a run takes [the number of jobs](brisbane-run.md) from the census and the council.
