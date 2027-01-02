# How skims are stored and read

What a user needs is on [The skim store](../skims.md) and [Two zone levels](../two-zone.md). This page is the design under them.

## The files of a store

```text
<store>/manifest.json            shape, dtype, zones, the data file, when it was made, source, matrices (offset, dtype)
<store>/zones.npy                zone ids in matrix row order
<store>/skims.bin                every matrix, each starting at a multiple of 16,384 bytes, then the tables of values
<store>/transposed/<digest>/<NAME>__<PERIOD>.npy   a matrix transposed, made the first time a kernel needs it
```

One data file, so a run holds one file handle for the store however many matrices it reads. A file for each matrix would need more
handles than a Mac Terminal (256) or most Linux shells (1,024) allow.

- Each manifest entry says where its matrix starts (`offset`) and its `dtype`. A coded one also says where its
  table of values is (`values_offset`) and how many (`distinct`).
- A matrix starts on a 16 KB boundary, the page size of Apple Silicon and a multiple of the 4 KB pages
  elsewhere. So no page is shared by two matrices, and every array is aligned for its type. The padding costs
  under 0.5%.
- The reader views `skims.bin` through one read-only map, so a kernel is compiled for one kind of array, whatever the matrix.

### A matrix read by column

A kernel that reads a column of a matrix (every zone to one destination, as the distance from a drawn stop back
to the tour's end) walks a cache line for each zone. So the first one to ask makes the matrix's transpose,
`store.transposed(name, period)`, as a file in the store's `transposed` folder, and every later read, in this
process or any other on the store, maps it.

- It is made under a temporary name and renamed whole, so scenarios started together cannot see half of it.
- A store that cannot be written to gives the caller a copy held in memory instead.
- A data file newer than a transpose makes it again, and so does another store copied into the folder: `<digest>` is
  that of the store's manifest.
- The files are not in the manifest, so they are not copied by `local_copy` or counted in its digest.

### Skims larger than the memory

The operating system reads a page of the data file when a cell in it is first touched, with the 128 KB around it, and keeps it as long as there
is room. SANDAG's 989 matrices are 50 GB, so on a machine of 16 GB they push each other out at every chunk of choosers. But the
households of a chunk live near each other, so it reads few rows of each matrix:

| The matrices of a model | What is read from the disk |
|---|---|
| fit in 70% of the free memory | all of them once, before the first chunk, in one pass |
| do not fit, a logsum or a mode for one destination each | each matrix once for the whole step, and the values of the step's trips are kept (`choicegraph/large_skims.py`) |
| do not fit, a logsum for each zone of a sample | each matrix once for each chunk and period, and the values of those pairs are kept until they are used (`large_skims.apart`) |
| do not fit, any other model | the pages that a chunk's kernel is about to read, asked for together before it starts (`choicegraph/skim_read_ahead.py`) |

- `gathering` goes around a step's chunks and rounds. The first kernel that needs a matrix has the zones of every chooser of the step
  worked out. A matrix is read from end to end, or only its pages when they are under a quarter of it, so nothing waits for one page after another.
- The kernel is the same: it is given the values as a matrix of one row or one column, with a place for each pair of zones.
- The values held at once take no more than the step's `chunk_mb`. A step or a chunk with more reads the matrices again for the next part of its pairs.
  The memory estimate counts them in every process that holds households (`budget.kept_skims_gb`).
- `plan.by_periods` has the zones of every leg, and tells the skims which cells come next (`Skims.expect`). A store works out their pages only
  when its matrices do not fit. The legs between the same zones share that work.
- A page that several legs read is asked for once, and runs of pages up to 4 apart as one.
- The processes of a run together ask for no more than 70% of the free memory at a time, each for the share that it has of the cores, and the
  matrices with the fewest pages first.
- What is left out is read when it is touched, and then a page alone, without the 128 KB around it (`MADV_RANDOM`): these would push out what
  the other processes need.
- Windows takes no such request, so there the pages are read as they are touched. A model computed with NumPy reads them so too.

## Two zone levels

`TwoZoneSkims` (`choicegraph/two_zone_skims.py`) stands where a `SkimStore` would. It turns small
zones into positions of large ones, reads the store, and lays the pairs over the answer.
Pairs are rows sorted by origin and destination: where each origin starts, the
destinations, and one array per skim. A lookup is a binary search in one origin's row.

The NumPy engine calls `lookup()`, and a step that reads whole rows of zones calls `block()`. The compiled kernels do the
same inside their loops: a leg of the skims comes to them as the large-zone matrix and each zone's position in it, with the arrays
of the pairs where the skim has any.

- A kernel that reads one cell searches the origin's pairs first, then reads the matrix.
- The kernel that draws a sample computes utilities for every small zone of one chooser, so it lays out the row of that chooser's
  zone once: the large-zone values, with the pairs written over them.
- A leg read by column, every zone to one destination, needs the pairs in order of the destination. The first one to ask makes
  them as a file beside the pairs, in `transposed/<digest>`, under the rules of [a transposed matrix](#a-matrix-read-by-column).

A model that computes utilities for every small zone with NumPy, such as an accessibility, works out what it can between large
zones (`_LargeZones` in `expression_values.py`). An expression that reads a zone only through skims from or to the chooser's own, such as
`exp((od.TIME + do.TIME) * -0.05)`, is worked out for one small zone of each large one and laid out over them all, then worked out
again at the listed pairs. The numbers are the same to the last bit. And where a model reads nothing of its origins but skims between
large zones, `CompiledModel.like_origins` says so, and accessibility computes one origin for each large zone.

### Sampling among small zones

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
warning. With SEMCOG's 28,637 small zones that is about ten times the work of the split.

Where each large zone's small zones are next to each other in the zones table, the draws are
also the same ones, number for number, as computing utilities for every small zone gives. Otherwise each zone
is drawn as often, by other random numbers.

Computing utilities for the large zones for a block of choosers keeps within about 64 MB, plus one row of
25,000 for each group in the block. 

### Alternatives rejected

- **Copy the large skims out to small zones.** 25 times [the memory](../two-zone.md#memory).
- **Give every skim a level in the spec** (`maz.DISTWALK`). Specs would have to know how
  skims are stored, and could not be shared with a one-zone model.
- **A dense small-zone matrix for walk and bike only.** 2.5 GB each, over 97% of it empty.
- **One 8-byte key per pair** in place of rows by origin. Twice the index, and a search over
  millions of keys where a row holds hundreds.
- **ActivitySim's presample.** It is a valid sample, but of another model, and needs the size
  terms named apart from the spec.
