# Two zone levels

Some models choose among **small zones** (SANDAG and ARC call them MAZs) while most of
their skims are between **large zones** (TAZs), each holding several small ones. Walk and
bike skims are between small zones, but only for pairs near each other. This page says how
choicegraph reads such skims, and why it does it this way.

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

## How it works

`TwoZoneSkims` (`choicegraph/twozone.py`) stands where a `SkimStore` would. It turns small
zones into positions of large ones, reads the store, and lays the pairs over the answer.
Pairs are rows sorted by origin and destination: where each origin starts, the
destinations, and one array per skim. A lookup is a binary search in one origin's row.

Both evaluation paths go through it. The NumPy engine calls `lookup()`. The compiled kernel
reads a few origins at a time with `block()`.

## Sampling destinations

Drawing a sample computes utilities for every alternative for every chooser. Among 25,000 small zones that
is 25,000 numbers a chooser, most of them the same: zones in one large zone have the same
large-zone skims.

ActivitySim draws a large zone from a model with summed sizes, then a small zone inside it
in proportion to size. That is a different model from the sample model applied to small
zones whenever the size enters as anything but `log(size)`; SANDAG's is `log(1 + size)`.
The sampling correction uses the probability it really drew with, so it remains valid.

choicegraph draws from the sample model itself. When every term reads either large-zone
skims or columns of the destination, never both, the utility of small zone $j$ in large
zone $T$ is $A(\text{chooser}, T) + B(\text{group}, j)$. $B$ varies only with the few chooser values its
terms read (a purpose, a shadow price segment). Then

$$
\begin{aligned}
P(T) &\propto e^{A(\text{chooser},\,T)}\, S(\text{group},\,T),
  \qquad S(\text{group},\,T) = \sum_{j \in T} e^{B(\text{group},\,j)} \\
P(j \mid T) &= \frac{e^{B(\text{group},\,j)}}{S(\text{group},\,T)} \\
P(j) &= P(T)\, P(j \mid T)
\end{aligned}
$$

which is exactly the probability the sample model gives $j$, found from 5,000 numbers a
chooser in place of 25,000. One uniform number makes each draw: it picks the large zone, and
what is left of it picks the small zone.

The main model then computes utilities for only the zones drawn: 30 numbers a chooser and term, not 25,000.

A sample model that doesn't split this way (a pair skim, or a term that multiplies a
destination column by a skim) has its utilities computed in full, as with one zone level, and says so in a
warning. At a region's size that is too slow, so the spec should be changed.

Where each large zone's small zones are next to each other in the zones table, the draws are
also the same ones, number for number, as computing utilities for every small zone gives. Otherwise each zone
is drawn as often, by other random numbers.

Computing utilities for the large zones for a block of choosers keeps within about 64 MB, plus one row of
25,000 for each group in the block. A result by zone (`attractions()`, `branch()`) is spread
back over every zone, so it holds one number for each chooser and zone.

## Not covered yet

- Destination models without `sample:`, and fractional runs, still compute utilities for every small zone.
  The compiled kernel's output matrices are between small zones too.
- A Poisson sample (`sample: {method: poisson}`, the default with explicit error terms)
  draws each zone on its own, so it computes utilities for every small zone, and says so in a warning.
- The park and ride origin-destination kind (`activitysim.od`) draws its own sample and
  computes utilities for every small zone.
- Blending pair values with large-zone values by distance.
- No region-sized model has been run. A trial of the sampling step alone, with 25,000 small
  zones in 5,000 large ones and one skim, drew 30 zones for 2,000 choosers in under 2
  seconds and stayed below 0.4 GB.

## Alternatives rejected

- **Copy the large skims out to small zones.** 25 times the memory, above.
- **Give every skim a level in the spec** (`maz.DISTWALK`). Specs would have to know how
  skims are stored, and could not be shared with a one-zone model.
- **A dense small-zone matrix for walk and bike only.** 2.5 GB each, over 97% of it empty.
- **One 8-byte key per pair** in place of rows by origin. Twice the index, and a search over
  millions of keys where a row holds hundreds.
- **ActivitySim's presample.** It is a valid sample, but of another model, and needs the size
  terms named apart from the spec.
