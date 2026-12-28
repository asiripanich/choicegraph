<!-- Copied from docs/ui-roads.md by scripts/update_skills.py. Edit that page, not this copy. -->

# The roads and the transit lines, on a map

**Press Roads and transit, at the top of the Results tab, to see what every road and every transit line carries, and what a scenario changes there.** This page shows
how to read that map in [the browser app](ui.md).


![The Results tab on its map of the roads in the evening peak: a wider road carries more vehicles and a darker one is fuller. A list beside the map names the longest full stretches, and bars under it pick the time of day](https://cg.amarin.dev/stable/_images/ui-roads.png)

This is the [whole Bay Area](https://cg.amarin.dev/stable/bay-area.html) in the evening peak: 352 km of road are at least 90% full. When driving costs 25 cents a mile in place of 18, it is 305 km.

| Map | Width | Colour |
|---|---|---|
| **Roads**, **How full** | vehicles | the volume over the capacity: grey under 70%, then darker, and darkest over 100% |
| **Transit**, **Riders** | riders | the type of line |
| **Change from** the base | how many more or fewer | blue for more, orange for less, grey within 2% |

The two ways of a street lie side by side, each on the right of its middle line. **Streets** lays the map of OpenStreetMap under them
([Streets under the map](inputs.md#streets-under-the-map)).

## Pick what it shows

1. Tick a run, and another beside it if you want to compare them ([Results](ui-results.md#results)).
2. Pick **Roads** or **Transit**, and **Change from** the base for what the other run changes.
3. Pick a time of day under the map. At first it is the one when most of the road is full. For **Whole day** the vehicles of all times add up, and a road is as full as at its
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

A row of the list also takes the map to its road or line.

## Whose trips these are

[Filters and segments](ui-results.md#filters-and-segments) do not reach this map. An assignment puts trips on the network, and does not know who makes them. For who drives and who
rides, see [What they chose](ui-results.md#compare).

A few percent on a small road can be chance, as the trips are those of the sampled households. The large roads and lines tell more. A run of several
[seeds](scenarios.md#is-the-change-real-or-chance) shows the mean of its seeds.

## What the map needs

- **A run that assigns its trips**, with the [AequilibraE extension](https://cg.amarin.dev/stable/extensions/aequilibrae.html). Without one, the part is not there.
- **Where the nodes are.** Name a file with a point for each node of the network, under `map:` in `project.yaml`
  ([The places of the roads](inputs.md#the-places-of-the-roads)). No run reads it, so runs that you have show the map too.
- **Names, if you have them.** A column `name` in the file of your links, or in that of your transit lines, says what the list calls a road or a line. Without it,
  a road is called by the number of its link.
