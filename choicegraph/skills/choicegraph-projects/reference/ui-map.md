<!-- Copied from docs/ui-map.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Where it changes, on a map

**Click a choice model at the left of the Results tab, then Map, to see in which zones a scenario changes something.** This page shows how to read that map in
[the app](ui.md).


![The Results tab on its map: tours by bike when bikes are faster, by the suburb of the home. Darker blue suburbs gained more, pale ones could be chance, and a list beside the map names the largest changes with their ranges](https://cg.amarin.dev/stable/_images/ui-map.png)

Here bikes go at 25 km/h in place of 15, as electric ones do, and 100,000 households of [Brisbane](https://cg.amarin.dev/stable/brisbane.html) make 3,000 more tours by bike. The map says where
they live.

| Colour | What it says |
|---|---|
| blue | more than in the base; the darker, the larger the change |
| orange | less than in the base |
| pale blue or orange | the change could be chance |
| white | no change, or nobody there |

A quiet map of the place lies under the colours, as in the picture. **Base map**, in the layers button, has others: a dark one, OpenStreetMap, your own, or none ([A map under the results](https://cg.amarin.dev/stable/ui-base-map.html)).

## Pick what it shows

1. Tick a run beside the base, as in the [overview](ui-results.md#compare). With several, buttons above the map pick one.
2. Click a choice model or a summary at the left, then **Map**.
3. Set the rest above the map:

| Setting | Picks |
|---|---|
| **Count** | one alternative, such as Bike, a nest of alternatives, such as all of transit, or every row |
| **By zone of** | whose zone: the home, the workplace or the school, or the start or end of a tour or a trip |
| **Show** | every zone, or larger areas, such as suburbs or counties |
| **Numbers** or **Percent** | the change itself, or as a share of what the base has there |

[Filters and segments](ui-results.md#filters-and-segments) work here too: pick one, or press **Change the filters**. Click an area, or its row in the list, for its numbers
in both runs. The address holds all you picked, so a reload or a link shows the same map.

**With no run beside the base** the map shows the base's own numbers: where people work, or where trips by bus end.

## Start with larger areas

Most zones are small. In one zone, a handful of households changed what they do, and another handful could have done the opposite.
In the example above:

| Shown by | Areas with a change | Clear ones |
|---|---|---|
| zone | 1,421 | 6 |
| suburb | 316 | 187 |
| council | 8 | 8 |

So a map of more than 100 zones starts with larger areas, when the zones have a column that puts them together. A line under the map says when most changes could be
chance, with a link to larger areas.

Any column of the zones that is a name, a code or a whole number can do this, such as `suburb` or `county_id`. A column that measures something does not: give it a
`unit:` in [`entities.yaml`](inputs.md), and the menu leaves it out.

## Is it more than chance?

Two runs with the same households and seed draw the same random numbers, so most households do in both what they did before. A change is what the few others add up to.

- **One run beside one:** the range comes from how differently the households changed, as [everywhere else](https://cg.amarin.dev/stable/how-sure.html#chance-shown-by-itself). Six households that all
  change the same way are not enough for a clear change, and seven are.
- **Three [seeds](https://cg.amarin.dev/stable/scenarios.html#is-the-change-real-or-chance) or more on each side:** the range comes from the seeds, as in [the panels](ui-results.md#the-panels).

A range holds the average change of many runs 95 times in 100. So of 100 areas where nothing really changes, about 5 look clear.

## What a map needs

- **Where the zones are.** Their [shapes](inputs.md#the-shapes-of-the-zones), or their coordinates: then each zone is a dot. Without both, you still get the list.
- **The tables of both runs**, as every run keeps without `save: {state: false}`.
- **Something to count.** A mean, a largest value and a summary made by your own Python code can't be added up zone by zone, so they are grey in the list, and a click says why. The runs of a
  [study](https://cg.amarin.dev/stable/studies.html) keep no tables: run its scenario on its own.
