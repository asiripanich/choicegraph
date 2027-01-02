<!-- Copied from docs/ui-roads.md by scripts/update_skills.py. Edit that page, not this copy. -->

# The roads and the transit lines, on a map

**Press Roads or Transit, under Whole run at the left of the Results tab, to see what every road and every transit line carries, who uses it and where they live, and what a
scenario changes there.** This page shows how to read that map in [the app](ui.md).


![The Results tab on its map of the roads in the evening peak: a wider road carries more vehicles and a darker one is fuller. A list beside the map names the longest full stretches, and bars under it pick the time of day](https://cg.amarin.dev/stable/_images/ui-roads.png)

This is the [whole Bay Area](https://cg.amarin.dev/stable/bay-area.html) in the evening peak: 360 km of road are at least 90% full. When driving costs 25 cents a mile in place of 18, it is 302 km.

| Map | Width | Colour |
|---|---|---|
| **Roads**, **Volume / capacity** | vehicles | the volume over the capacity: grey under 70%, then darker, and darkest over 100% |
| **Transit**, **Riders** | riders | the type of line |
| **Who uses it** | how many of the group that you picked | their share there: grey for much less than on the whole network, then darker violet for more |
| **Change from** the base | how many more or fewer | blue for more, orange for less, grey within 2% |

From an [AI chat](https://cg.amarin.dev/stable/ai-chat-map.html#straight-to-a-map), ask for a road or a line by its name, and this map opens there.

**No loop of your own yet?** [An example in the no-install version](https://cg.amarin.dev/stable/in-your-browser.html#traffic-on-the-roads) has this map, with nothing to install.

The two ways of a street lie side by side, each on the right of its middle line. **Base map**, in the layers button, lays a map of the place under them
([A map under the results](https://cg.amarin.dev/stable/ui-base-map.html)).

## Pick what it shows

1. Tick a run, and another beside it if you want to compare them ([Results](ui-results.md#results)).
2. Press **Roads** or **Transit** at the left. Beside a run you compare, each says how much more or less is driven, or how many more or fewer get on, over the whole day, and
   the map opens on that change. Then pick **Who uses it** for one group of people, or **Change from** the base for what the other run changes.
3. Pick a time of day under the map. For **Whole day** the vehicles of all times add up, and a road is as full as at its
   fullest time.

Lengths are measured on the map, in straight lines from node to node, so a winding road counts a little short.

The address holds all you picked, so a reload or a link shows the same map.

## Click a road or a line

![A road that was clicked: the bridge from San Francisco to Oakland, with its vehicles at each time of day, how full it is, and how long it takes to drive, in both runs](https://cg.amarin.dev/stable/_images/ui-roads-link.png)

| Click | Shows, in both runs |
|---|---|
| a road | its vehicles by time of day, how full it is, and how long it takes to drive |
| a place on a transit line | the riders there, and which lines carry them |
| a line, in the list | its boardings by time of day, and how many are on it from the first stop to the last |
| any of them | who uses it, by income and purpose, or by what your project splits its trips by, and [where they live](#where-they-live) |

A row of the list also takes the map to its road or line.

**The list adds up, the card is one piece.** A row of the list holds all the links that join under one name, and a click on it opens the card of one of them, so the two can
have different numbers. The card then draws the small shape of them all and says both: **black**, white in the dark look, is the piece that you picked, **green** the whole road, or the connected
roads where they branch. The map marks them in the same colours.

## Who uses it


![The roads of the Bay Area in the morning peak by the share of low income people on them: dark violet in Oakland, Richmond and parts of San Jose, grey on the freeways of the hills](https://cg.amarin.dev/stable/_images/ui-roads-who.png)

Which roads do people with a low income drive on? Press **Who uses it** and pick the group. A road is as wide as their vehicles, and the darker its violet, the higher
their share. The list names where it is highest.


![The card of a road in Oakland: 42% of its morning traffic has a low income, likely 29 to 56%, where all roads together have 11%](https://cg.amarin.dev/stable/_images/ui-roads-who-link.png)

A click on a road or a line says who uses it, and **how sure each share is**. Low income people make up 42% of the drivers on this road, and likely 29 to 56%. The upright
line is no part of the range: it is their share on **all roads** together, 11%. It lies outside the range, so this road does have more of them.

- **Pale**, or dim in the dark look, means under 30 sampled trips: too few to tell. A larger sample has fewer pale roads, and so has **Whole day**, which adds up its times.
- **The likely range** holds the share that a run of every household would give, about 95 times in 100. It rests on the sampled trips: the more a road has, the narrower.
  It is [Wilson's range](https://en.wikipedia.org/wiki/Binomial_proportion_confidence_interval#Wilson_score_interval), with three trips counted as two, as trips of one home are
  alike. The seeds of a run have the same homes, so they don't make it narrower. Like every range of [chance](https://cg.amarin.dev/stable/how-sure.html), it says nothing of whether the model is right.
- **Residents only.** Traffic that comes from a file, such as trucks and cars from outside, has no group, and the shares leave it out.
- **Your own groups.** A project says what its trips are split by, with `by:` in the step that sums them
  ([Who uses each road and line](https://cg.amarin.dev/stable/extensions/aequilibrae.html#who-uses-each-road-and-line)). `examples/mtc/loop` has income and purpose.

## Where they live


![Where the people live who drive over the bridge from San Francisco to Oakland in the morning peak: most of them in San Francisco and just south of it. The bridge is a black line on the map](https://cg.amarin.dev/stable/_images/ui-roads-homes.png)

Whose road is it? Click a road or a line, then **Show where they live**. The map shades the places where the people who use it live: the darker, the more of them. This is the
bridge from San Francisco to Oakland in the morning peak, and 84% of its drivers live in five districts of the city or just south of it.

- **Of** picks one group, such as people with a low income.
- **Homes by** picks larger or smaller areas. A project with over 100 zones starts with larger ones, because a single zone has few sampled trips.
- **The first time takes a while**: up to half a minute for a road or a line of this map, and a minute and a half for the whole day. The run keeps the answer, so the next time
  is at once.

The numbers add up to the traffic of residents on the road, or to the boardings of the line.

[Filters and segments](ui-results.md#filters-and-segments) do not reach these maps.

## One household's car trips


![The day of two women in San Francisco, with Car trips on roads ticked: their car trips follow the streets from home to the shops and to friends, and one walk is a straight dotted line](https://cg.amarin.dev/stable/_images/ui-household-roads.png)

In the **Explain** tab, press the layers button at the top right of the map and tick **Car trips on roads**. The car trips of the [household](ui-results.md#explain) then follow the roads of the run, and its people move along them when
you play the day. Untick it for straight lines. For a household with no car trip it is grey, and it keeps your choice for the next household.

**These are the most used roads, not the trip's own.** An assignment shares out all the drivers between two zones over several ways, and does not say who took which. The map draws the way
that had the most drivers at that time of day. Click a trip on the map to see the others:

![The trip of a girl from school to her home: 54% of the drivers between the two zones took the way in green, and 46% another one, in grey](https://cg.amarin.dev/stable/_images/ui-household-ways.png)

Trips on foot, by bike, by transit and by taxi stay straight lines, and so does a car trip that the run did not assign.

## Chance

A few percent on a small road can be chance, as the trips are those of the sampled households. The large roads and lines tell more. A run of several
[seeds](https://cg.amarin.dev/stable/scenarios.html#is-the-change-real-or-chance) shows the mean of its seeds. For who uses a road or a line, the card gives [a likely range](#who-uses-it).

## What the map needs

- **A run that assigns its trips**, with the [AequilibraE extension](https://cg.amarin.dev/stable/extensions/aequilibrae.html). Without one, the part is not there.
- **Where the nodes are.** Name a file with a point for each node of the network, under `map:` in `project.yaml`
  ([The places of the roads](inputs.md#the-places-of-the-roads)). No run reads it, so runs that you have show the map too.
- **The run's skims**, for **Car trips on roads**. It is there when the run assigned the trips of its households.
- **Who makes the trips**, for **Who uses it**: a run made with `by:`, as above.
- **Where the zones are**, for **Where they live**: [the shapes of your zones, or their places](inputs.md#the-shapes-of-the-zones).
- **Names, if you have them.** A column `name` in the file of your links, or in that of your transit lines, says what the list calls a road or a line. Without it,
  a road is called by the number of its link.
