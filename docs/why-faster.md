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

```{image} _static/performance/region-vs.svg
:alt: Two whole regions, choicegraph 0.7 on a laptop and on GitHub's free Linux runner, beside ActivitySim's fastest published runs. Bay Area: 4.6 minutes and 25.3 GB on the laptop, 21.3 minutes and 5.8 GB on GitHub (15.5 to 22.5 minutes on three runners), ActivitySim 110 minutes on 24 processes, and about 145 GB on one process. San Diego: 30.0 minutes and 27.6 GB on the laptop, 168 minutes and 8.1 GB on GitHub, ActivitySim 141.1 minutes on 40 processes, and about 540 GB on one process. The machines differ, so read this as a rough guide.
:width: 100%
```

choicegraph runs the whole MTC region in 4.6 minutes and 25.3 GB, and San Diego in 30.0 minutes and 27.6 GB, each allowed up to 32 GB of memory. ActivitySim's fastest published
times are 110 minutes (the Bay Area, 24 processes) and 141.1 minutes (San Diego, 40 processes), and its memory about 145 and 540 GB, from other runs. [Performance](performance.md#against-activitysim) says where each comes from.

choicegraph is not faster because it does less. Fed ActivitySim's own random draws, it makes the same choices in 20 of 24 steps on
10,000 households, and the few that differ in the other 4 are due to ActivitySim
([parity](parity.md)).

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
  to compile, and choicegraph [about 55 s](performance.md#compiled-kernels) on four cores. Sharrow
  compiles one function per spec row, and choicegraph one per alternative
  ([why](develop/kernels.md)).

The cost is a slower first run: compiling is paid once on each machine and cached after that. Every project and
version on the machine shares the cache.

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
works. Inside a process a step computes utilities for a chunk of choosers at a time (512 MB
of working arrays by default), and the next choice bounds what a whole run holds.

</details>

<details>
<summary>5. Skims are stored once, read only where needed, and in fewer bytes</summary>

**ActivitySim.** Skims arrive as OMX files, a compressed format. ActivitySim 1.6's standard loader
reads every matrix of the file into memory before the model starts and keeps all of them for
the whole run. In a measurement on synthetic skims for 5,000 zones (4.9 GB of OMX, 12 December
2026), the load took 51 s, and about 85% of it was unpacking the compression on one core. ActivitySim
shares those matrices between its own worker processes. A script or a second run that opens
the file itself makes a private copy in each process.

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
<summary>6. Households run in blocks, one for each core, inside a memory budget</summary>

**ActivitySim.** Memory grows with the number of households. ActivitySim can split a run
into chunks and into several processes, each set by its own settings.

**choicegraph.** You give nothing. The run counts the households, the cores and the free
memory (or you say how much it may use, `--memory 16`), and estimates what each part needs.
Then it splits the households into blocks, runs as many at a time as the cores and the
memory allow, and puts the results together at the end. So every core has work, and the
peak depends on the size of a block and not on the size of the region.

**What it was worth.** The whole MTC region (2,875,192 households) took 15.7 GB in one piece and 7.2 GB in 16 blocks, four at
once, in less than half the time and with the same households, tours and trips ([every row](performance.md#less-memory-say-how-much-you-have)). On a 4-core
cloud machine a whole region is cut into blocks to fit the memory it is given, and its peak is then set by the final step that puts the
blocks together.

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
the first stale step. A [scenario](scenario-reuse.md) does so by itself, from the run that it starts from. Changing a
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
- **Not measured yet:** ActivitySim and choicegraph on the whole region on the same machine, run alike, or with a road
  assignment loop, and how much of each gain belongs to which choice (the rows above measure one change against the
  version before it, and the totals come from all of them together).
