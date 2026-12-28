# Two zone levels

Some models choose among **small zones** (SANDAG and ARC call them MAZs) while most of
their skims are between **large zones** (TAZs), each holding several small ones. Walk and
bike skims are between small zones, but only for pairs near each other. **Name both kinds under `skims:`, and the specs stay as they are.**

```{raw} html
:file: _generated/showcase/two-zone.html
```

## Using it

```yaml
skims:
  store: skims/large          # inputs/skims/large
  small_zones: skims/small
```

- `store:` is an ordinary [skim store](skims.md), between large zones.
- `small_zones:` is a folder that says which large zone each small zone is in, and holds
  the skims between near pairs of small zones.

Specs don't change. The model's zones are the small ones, and `od.X`, `do.X` and the other
legs take small zones whichever level X is stored at.

```python
from choicegraph.twozone import SmallZonesWriter

with SmallZonesWriter("skims/small", zones["zone_id"], zones["TAZ"]) as w:
    w.add_pairs(walk["OMAZ"], walk["DMAZ"], {"DISTWALK": walk["DISTWALK"]})
    w.add_pairs(bike["OMAZ"], bike["DMAZ"], {"BIKE_TIME": bike["BIKE_TIME"]})
```

Starting from OMX files and CSV files of pairs, `write_two_zone_store` writes both folders
in one call. It converts the OMX files with `convert_omx` (so each matrix gets the float32
precision check and note, and `ignore` leaves out names by pattern), keeping only the large
zones the model has zones in, then writes the pairs of each CSV (columns OMAZ, DMAZ and
the skims):

```python
from choicegraph.twozone import write_two_zone_store

write_two_zone_store(
    "skims",
    zones["zone_id"],
    zones["TAZ"],
    omx=["traffic_skims_AM.omx", "transit_skims_AM.omx"],
    pairs={"maz_to_maz_walk.csv": ["DISTWALK"], "maz_to_maz_bike.csv": ["BIKE_TIME"]},
    ignore=["BIKE_TIME__*"],
)
```

Called again, it writes only when a file, the zones, `pairs`, `ignore` or `mapping` changed.

### Which value a pair of small zones gets

1. The pair's own value, when the pair is listed (and its value is not NaN).
2. Otherwise the value between the two large zones, when the store has a skim of that name.
3. Otherwise 0.

This is ActivitySim's rule for two zones. Pair skims have no period. A name held both as
a pair skim and by period in the store is refused, since ActivitySim ignores the pairs
there and choicegraph would not know which is meant.

ActivitySim can also blend: with `max_blend_distance`, a listed pair's value becomes
`f x large + (1 - f) x pair`, where `f = min(distance / max_blend_distance, 1)`. SANDAG has
it switched off and choicegraph doesn't have it.

### Whole matrices

A step that needs a whole matrix works between large zones: `step.skims.whole.matrix(...)`.
`matrix()` on the skims themselves raises, because a full matrix between small zones is what
this design avoids; `block(name, period, origins, destinations)` reads part of one.
`od_matrices:` sums trips to large zones, and `step.write_skims()` writes between them, so a
road assignment in a loop works at the large level.

## Memory

With 25,000 small and 5,000 large zones, float32:

| | one matrix | SANDAG's 1,755 matrices |
|---|---|---|
| between large zones | 0.1 GB | 176 GB on disk |
| copied out to small zones | 2.5 GB | 4,400 GB |

The large store is memory mapped: a run holds only the pages it touches, the operating
system drops them under pressure, and scenarios that read the same store share one copy.
A step reading 60 matrices touches at most 6 GB. Copied out it would be 150 GB.

Pairs take 4 bytes for the destination and 4 for each skim, plus 8 bytes per small zone.
The row numbers left in the sample's CSV files show that the region has at least 10.1
million walk pairs and 4.9 million bike pairs, so two skims each take about 0.18 GB.

(how-it-works)=
(alternatives-rejected)=
[How skims are stored and read](develop/skims.md#two-zone-levels) has the design.

## Sampling destinations

A destination model with a sample computes utilities for the large zones and draws a small zone inside one, in place of computing
utilities for 25,000 small zones for every chooser. Each zone is drawn with exactly the probability that the sample model gives it.

This works when every term of the sample model reads either skims between large zones or columns of the destination, never both. A model
that doesn't split this way (a pair skim, or a term that multiplies a destination column by a skim) computes utilities for every small zone and says so
in a warning. At a region's size that is too slow, so change the spec ([the maths](develop/skims.md#sampling-among-small-zones)).

## Not covered yet

- Destination models without `sample:`, and fractional runs, still compute utilities for every small zone.
- Utilities and logsums that read the skims are computed with NumPy, not by a compiled kernel.
- A Poisson sample (`sample: {method: poisson}`, the default with explicit error terms)
  draws each zone on its own, so it computes utilities for every small zone, and says so in a warning.
- The park and ride origin-destination kind (`activitysim.od`) draws its own sample and
  computes utilities for every small zone.
- Blending pair values with large-zone values by distance.
- No region-sized model has been run. A trial of the sampling step alone, with 25,000 small
  zones in 5,000 large ones and one skim, drew 30 zones for 2,000 choosers in under 2
  seconds and stayed below 0.4 GB.
