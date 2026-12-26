# Why choicegraph is faster

A travel model makes millions of small choices: which mode, which zone, what time. Each choice
needs a **utility** (a number that says how attractive an option is to one traveller), and
utilities are computed from tables of travel times and costs between zones, called **skims**.
A run is that, repeated for every household and trip in a region.

Real applications are big: the MTC region has 2.9 million households and 1,454 zones, so a run
holds tens of millions of trips, and the skims alone run to gigabytes. At that size a run costs
two things, time and memory, and a model system that wastes either one stops fitting on an
ordinary machine, let alone several scenarios on one. choicegraph is built around those
two costs. The figures below are all from runs at that scale.

| Run (v0.1.0 benchmark) | choicegraph | ActivitySim | choicegraph is |
| --- | --- | --- | --- |
| MTC, 100,000 households, 1 core | 65 s, 5.1 GB | 437 s, 13.6 GB | 6.7 times faster |
| MTC, 100,000 households, 4 cores | 32 s, 7.1 GB | 222 s, 14.3 GB | 6.9 times faster |
| SANDAG ABM3, 50,000 households, 1 core | 122 s, 2.5 GB | 375 s, 11.8 GB | 3.1 times faster, 5 times less memory |
| MTC whole region, 2.9 million households, 8 cores, no shadow pricing | 6.3 min, 23 to 24 GB | 2 hours, in ten runs of a tenth, 18 to 19 GB each | 19 times faster, 9 times less CPU time |
| MTC whole region, 1 core, shadow pricing on | 31 min, 19.4 GB | not run | |
| MTC whole region, 8 cores, shadow pricing on | 6.3 min, 25 GB | not run | |

Times are the middle of three runs and memory is the peak of the whole run, including the
skim files. Everything ran on one Apple M3 Pro in Docker (8 cores, 31 GB, a 32 GB limit for
every run), choicegraph at commit `bd2cfa4d` (the whole region without shadow pricing: `9c59d103`, with the memory fix #579) and ActivitySim 1.6.0 with sharrow, one run at a
time, and both tools got the same households, models and cores. choicegraph ran on 23 December 2026, on mains power with Low Power Mode off, and ActivitySim on 17 and 18 December 2026.

The whole-region ActivitySim run could not be done in one go (location choice alone held 23.6 GB at a
fifth of the households), so ActivitySim ran ten slices one after another on 8 threads, and its peak memory is per
slice. choicegraph's peak with files is the higher of the two there. ActivitySim did not write trip matrices;
choicegraph did.

choicegraph is not faster because it does less. Fed ActivitySim's own random draws, it makes the same
choices in 20 of 24 steps on 10,000 households, and the 4 others differ in 7 to 55 choices, all because of
ActivitySim.
On the whole region, 10 choicegraph runs against one ActivitySim run, about 3,780 figures agree to within chance once four
known causes are removed (three are ActivitySim's, one is a school pick-up bug in both, since fixed in choicegraph).
At 100,000 households the counts agree within 0.5%
([parity](performance.md#parity-with-activitysim)). ActivitySim's memory limit (its "chunking") was off, so it
could be made to use less. The SANDAG run skipped 12 of 50,000 households because of a parking bug that is
fixed since. Detail is on [Performance](performance.md#v0-1-0-benchmark). Nothing here is an estimate, and where
a number is missing the page says so.

## The nine choices, in one picture

```{raw} html
:file: _generated/showcase/why-faster.html
```

None of the nine is a trick. Each removes work or memory that a model system does not need,
and each is measured below. Open one to see what ActivitySim does, what choicegraph does
instead, and what that was worth.

## Less work per choice

<details>
<summary>1. Rules are data that become small fast programs, not text read row by row</summary>

**ActivitySim.** A model is a table of text expressions, such as a condition on age or a
distance from a skim. Without sharrow, each expression is evaluated across all the choosers
at once by general-purpose table code, and the values of every row are kept so that they
can be added up afterwards.

**choicegraph.** A model is a YAML file of terms and a CSV of coefficients. choicegraph
turns the YAML into the source of a small program (a *kernel*) written for that one model,
and Numba, a tool that turns Python into machine code, compiles it. The kernel computes the
utilities in one pass over choosers and alternatives and never keeps a value per term. The
coefficients are an input to the kernel, so changing a coefficient, the data or the number of
households never compiles it again: only a change to the rules themselves does. Compiled
kernels are kept on disk, and when a model cannot be compiled the same utilities are
computed with NumPy, with the same result.

**What it was worth.**

- On four cores, the compiled part of a 50,000-household run took 28.5 s on one thread and
  15.5 s on four, a 1.85 times speed-up.
- Where the logsum kernel took over work scheduling at 50,000 households, that step fell from
  7.1 s to 3.0 s, with no choice changed.
- Sharrow also compiles ActivitySim's expressions. The MTC models took it about 11 minutes
  to compile; `choicegraph compile` took 28 s for its 28 kernels on four cores. Sharrow
  compiles one function per spec row, and choicegraph one per alternative
  ([why](develop/kernels.md)).

The cost is a slower first run: compiling is paid once per checkout and cached after that, so
a run on a new machine pays the compile once.

</details>

<details>
<summary>2. Impossible options are skipped, not given a huge negative number</summary>

**ActivitySim.** Specs usually mark an option that cannot be chosen with a coefficient of
-999. The option's utility is still computed for every chooser, then loses.

**choicegraph.** A model says when an option is unavailable (`availability:`), and the
option is then not computed at all: no utility, no skim lookups, no random draw. A chooser
with no option left stops the run with a message that names the model, where a column of
-999 would pick one anyway without saying so.

**What it was worth.** Small in time and larger in safety. On the MTC models at 50,000
households (one thread, medians of three runs, identical final tables), non-mandatory tour
frequency fell from 2.66 s to 2.13 s (20% less) and trip mode choice from 3.65 s to 3.28 s
(10% less). The whole run was about 75 s either way, so this one is about 1% of a run.

</details>

<details>
<summary>3. The reasons behind a choice are kept only when you ask</summary>

**choicegraph.** Every choice and its probability go into one log. The *reasons* (what each
term of the utility added to the option that won) come to about five rows per choice, so
20 million trips would keep about 600 million of them. A run keeps none, and `choicegraph explain` works them out
again from the saved tables when you ask. [A few models](explain.md#what-explain-cannot-say) need them kept, for the
people that `save: reasons:` names.

**What it was worth.** On 50,000 households, making "keep none" the default took a run from
86.4 s to 75.2 s and its held memory from 2.23 GB to 1.10 GB, with no
choice changed.

</details>

## Less held in memory

<details>
<summary>4. Tables use the smallest numbers that fit, and are dropped when no step needs them</summary>

**choicegraph.** A person's age fits in one byte, a zone number in two, and a label such as
"work" is stored once and referred to by a small code. choicegraph starts each column at the
narrowest size that holds its values, with room to grow, and widens it only when a value
needs it. A step is handed only the columns its spec names. A column that no later step
reads is dropped. Trip matrices, which are mostly empty, are kept as the cells that have
trips.

**What it was worth.** A finished run held about 15 KB for every household (measured at
100,000 households). After these changes it held about 2.2 KB (50,000 households), and the
trip matrices of a scenario went from 1.74 GB to 3.6 MB. A test (`tests/test_memory_held.py`)
fails if a later change makes a run hold more than its ceiling.

What is held between steps is not the peak. The peak is set by what a step makes while it
works. Inside a process a step computes utilities for a chunk of choosers at a time (256 MB
of working arrays by default), and the next choice bounds what a whole run holds.

</details>

<details>
<summary>5. Skims are stored once, read only where needed, and in fewer bytes</summary>

**ActivitySim.** Skims arrive as OMX files, a compressed format. ActivitySim 1.6's standard loader
reads every matrix of the file into memory before the model starts and keeps all of them for
the whole run. In a measurement on synthetic skims for 5,000 zones (4.9 GB of OMX, 12 December
2026), the load took 51 s, and about 85% of it was unpacking the compression on one core. ActivitySim
shares those matrices between its own worker processes. A script or a second run that opens
the file itself makes a private copy: two processes took 12.2 GB.

**choicegraph.** The skims are converted once into a **skim store**: one file of raw
matrices. A run *memory-maps* it, which means the operating system reads a part of the file
only when a model looks at it, and keeps one copy that every process on the machine shares,
including a second scenario started beside the first. A run of the MTC models reads 746 of the
file's 826 matrices. A matrix with few different values (most are) is stored as one-byte or two-byte
codes and a small table of the exact values, the way sharrow's digital encoding does. The
values do not change.

**What it was worth.**

- On the whole MTC region (50,000 households, medians of three runs), the skim bytes read into
  memory fell from 6.56 GB to 2.89 GB, and three scenarios at once used 5.4 GB for the machine
  instead of 9.5 GB. The run took 77.3 s instead of 79.4 s, and 0 of 3,035,470 choices
  differed.
- Converting the full MTC skims (826 matrices) takes about 27 s on four cores.

The cost is the conversion step. OMX stays the format for exchange, and `export_omx` writes
a store back out for other tools.

</details>

<details>
<summary>6. Households run in blocks inside a memory budget you set</summary>

**ActivitySim.** Memory grows with the number of households. ActivitySim can split a run
into chunks and into several processes, each set by its own settings.

**choicegraph.** You give one number, `--memory 16` (gigabytes), or nothing, in which case
the run uses what the machine has free less a margin. choicegraph estimates what each part
of the run needs. If the whole run fits, it runs in one piece. If it does not, it splits the
households into blocks, runs a few at a time, and puts the results together at the end. So
the peak depends on the size of a block and not on the size of the region.

**What it was worth.** On the whole MTC region (2,875,192 households), the same results came
out on one core and on eight:

| how it ran | time | peak memory (with skim files) |
| --- | --- | --- |
| 1 core | 31 min | 19.1 to 19.4 GB (12.7 to 14.3 GB of its own) |
| 8 cores | 6.3 min | 25.4 to 25.9 GB (18.8 to 19.3 GB of its own) |

Both ran inside the 32 GB limit. The extra memory is the cost of the extra cores: every block
alive at once holds its own households. An earlier measurement on an 11-core Mac (before the
memory work, summed over every process) showed the same trade: one piece 15.6 GB and 1,212 s,
16 blocks 4 at once 8.9 GB and 602 s. On a 4-core 16 GB cloud machine `--memory 10` chose 24
blocks and ran in 22.4 min with a 9.64 GB peak, set by the final step that puts the blocks
together.

Blocks do not help below about 6 GB: one stage has to hold every household at once. Details
are on [Workers, memory and chunks](workers-memory-chunks.md).

</details>

## More runs at once

<details>
<summary>7. Skims are shared read-only by every process and scenario</summary>

This is choice 5 seen from the other side. Because the skim store is never edited and is
mapped from one file, a block, a worker, or a second scenario all read the same bytes, and
each costs only its own households (about 0.5 GB beyond that for the process itself). That is
what makes running several scenarios on one machine affordable.

`choicegraph run . --scenario a,b --seeds 5` makes such a set of runs with one command, as many at once
as fit in memory ([Scenarios](scenarios.md#memory-and-time)).

</details>

<details>
<summary>8. Blocks run side by side on worker processes</summary>

**Why not just more threads?** A *thread* is one worker inside a process. The compiled part
of a run uses threads well, and the rest (table handling, Python) runs one call at a time.
On the MTC region at 50,000 households, 1, 2 and 4 threads took 101, 85 and 79 s, so
threads stop near a 1.6 times speed-up whatever the core count.

**choicegraph.** `--workers N` runs N blocks at the same time as N processes. Steps where
households interact, such as location choice with shadow prices (a price adjustment that
keeps the number of workers in a zone close to its jobs), run on N processes too: each holds
its share of the households, and they add up the zone counts every round, so the prices are
the ones one process would have found.

**What it was worth.** On 50,000 MTC households on 4 cores, one worker took 99 s and four
took 65 s, and 0 of 3,026,371 choices differed. On the whole region on a Mac, the
shadow-price stage took 67 s on four processes and 123 s on one. The fixed work that does not
split (writing the trip matrices, repeated set-up) limits the gain, which is why four workers
give 1.5 times on four cores and not four times.

</details>

<details>
<summary>9. The choices are the same however a run is split</summary>

Every random draw depends only on the seed, the step and the chooser. So one process, four
blocks, or four workers give the same choices. This is what lets choicegraph split a run freely without the user having to check
that the split did not change the answer: on 50,000 MTC households, the saved tables hash the
same for one, four and seven blocks. Sums such as trip totals can differ in the last digit,
from the order blocks are added.

</details>

## Two design rules that do not show in a timing

<details>
<summary>Rerun only what changed</summary>

A saved run records a hash of the files each step read. `choicegraph status` says which steps
an edit made stale, and `choicegraph run --from` carries on from the latest checkpoint before
the first stale step, when the run saved checkpoints (`--checkpoint`). Changing a
coefficient in a late model then does not mean running every model before it again.
ActivitySim can also resume from a named checkpoint; choicegraph adds the check of which steps
an edit made stale. This has not been timed.

</details>

<details>
<summary>One state, no history</summary>

A run holds one state of the households, tours and trips, and no history carried beside
it. The usual use is to repeat the demand models and the road assignment until trips
settle. Nothing is held for earlier states. This has not been measured on its own.

</details>

## Limits

- **choicegraph is an early release.** ActivitySim is the established, widely used model system, and
  [Status](status.md) lists what choicegraph does not do yet.
- **Sharrow is a real answer to the same problem.** It also compiles models and reads coded
  skims, and it takes ActivitySim's specs unchanged, which is its strength. choicegraph
  designed its specs and kernels together, which is why it can compile faster, and it pays for
  that by being a new format. `choicegraph import activitysim` converts a spec folder.
- **Not measured yet:** ActivitySim on the whole region with
  shadow pricing on, or with a road assignment loop, and how much of each gain belongs to which choice (the rows above measure one change against the
  version before it, and the totals come from all of them together).
