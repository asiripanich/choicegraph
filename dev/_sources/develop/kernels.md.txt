# Kernels

A model's utilities are written once in YAML, then turned into Python source that Numba
compiles. Coefficients are an input array, so a kernel compiles once per spec structure
and is cached on disk. When a kernel cannot take a model, NumPy computes its utilities with
the same result.

```{raw} html
:file: ../_generated/showcase/kernel-pipeline.html
```

| Kernel | Computes | Used by |
| --- | --- | --- |
| logsum kernel | sub-model logsums over sampled pairs, or pairs of periods | destination and location models, trip destination's return legs, scheduling, and models with named alternatives, such as mode choice and stop frequency |
| utility kernel | utilities over an alternatives table | destinations, tour frequency, vehicle type, scheduling |
| sample kernel | the utilities of a sample model over every zone, and its draws | models with `sample:` |

<details>
<summary>When a model falls back to NumPy</summary>

When the plan refuses a value it cannot compile, or the block is too small to be worth
it (`KERNEL_MIN_PAIRS` and `UTILITY_KERNEL_MIN_CELLS` in `engine.py`). The run table's
`engine` column says `kernel`, `numpy` or `mixed`, and `kernel_note` says why.
`--option kernels=require` makes a refusal an error, which is how tests prove a model
runs compiled.

</details>

<details>
<summary>When a chooser has many logsums</summary>

A scheduling model asks for a tour's mode choice logsum at every pair of periods (`logsum_inputs:`).
`CompiledModel.repeated_logsums` works out what reads none of those columns once for each
tour, and `logsum_plan.repeated_inputs` copies it into the pairs' rows. What does read them, such as
a cost that grows with the hours, is worked out for each pair. The logsums are the same to the last digit as
from a row made for each pair, which is still what happens when the columns move an end of the trip, one has a
missing value, or a tour has no logsum, so that the error is the same too.

</details>

<details>
<summary>What makes a kernel compile again</summary>

A kernel is named by the hash of the source generated from its spec, so it compiles
again only when that source changes:

- the spec's terms or expressions, alternatives, nests or availability rules;
- the skims or columns it reads;
- a coefficient cell filled that was blank, which adds a term;
- a change to choicegraph's code generator.

Outside the spec, a new Numba or NumPy version, another CPU type or an emptied cache
also compile again. Kernels not loaded for 30 days are removed (`STALE_DAYS` in
`kernels/cache.py`).

Changing a coefficient's value, the data, the skims or the number of households never
compiles again. Compile time depends on the size of the spec, not on the input.

</details>

<details>
<summary>Why the logsum kernel's functions switch off reference counting</summary>

Numba counts a reference every time an array is handed to a function that is not
inlined, with an atomic operation on a count that every thread shares. A logsum kernel
hands each skim to an alternative's function for every pair, so counting took half its
time on float skims and two thirds on coded ones (a coded skim is two arrays). Its
functions make no arrays, so they are compiled with `_nrt=False` and count nothing. The
utility and sample kernels make arrays and keep counting, and a test of the generated
source fails if a logsum function loses the flag. Taking each skim out of its tuple once
before the loop is as fast but made the mode kernels compile four times slower (21 s to
88 s).

</details>

<details>
<summary>Why compiling is quicker than in sharrow</summary>

ActivitySim's sharrow also compiles utilities with Numba. Compiling the MTC models took
it about 11 minutes, against 28 s for `choicegraph compile` (4 processes, 28 kernels,
cloud machine with 4 cores). The two generate different code:

| | sharrow 2.16 | choicegraph |
| --- | --- | --- |
| Code split | one function per spec row, plus one that calls them all | one function per alternative, holding only its terms |
| Loop over choosers | compiled in Numba's parallel mode | plain loop; Python splits choosers across threads |
| Compiles again when | spec, data types or category codes change | spec changes |

Numba's compile time grows faster than the code it is given, so the split matters:
moving to one function per alternative halved tour mode's compile, 37 s to 17 s
(#227).

Sharrow's choices fit its job. It had to take ActivitySim's existing spec unchanged,
where any pandas-style expression is a row, and return every row's value for tracing.
Compiling for exact data types lets it compare text as integer codes and read
dictionary-coded skims inline. choicegraph designed the spec and the kernels together, so
the spec knows each alternative's terms and the code can split by alternative.

</details>

<details>
<summary>Compiling ahead of a run</summary>

`choicegraph compile PROJECT` builds every kernel the project's models need without
loading data (it builds the skim store first, for the types of its skims), so the first run starts warm.
The MTC project has 29, and `compile_kernels.helpers` adds the small ones every run shares (`skim_lookups.py`, `draw_choices.py`). The cache is
`CHOICEGRAPH_CACHE`, or `choicegraph` in the user's cache folder, readable by the user
alone. A lock stops two processes compiling the same kernel at once. `choicegraph run` does
this too, unless `--no-compile`: `compile_kernels.start` plans the kernels, builds the skim stores
(the kernels compile for their types), asks Numba's cache index which kernels are missing
(`compile_kernels.missing`, nothing loaded) and compiles those in the background while the data loads.

</details>

<details>
<summary>Adding a value or a model to a kernel</summary>

1. Teach the plan the new value: in `plan.py` for all kernels, in `utility_plan.py` or `logsum_plan.py` for one.
2. Write its source in `write_code.py`, so the kernels share it. A source compiles and runs on every core
   through `runtime.CompiledKernel`.
3. Report which engine ran through `engine_used.computed` or `refused`.
4. Show that no choice changed: run the MTC project with the kernel off and on, and
   compare with `benchmarks/kernels/compare_runs.py`.

A kernel never keeps a value per term: that array (choosers by alternatives by terms)
is the memory the kernels exist to avoid. Reasons, which need term values, take the
NumPy path for any chunk that holds a chooser whose reasons the run keeps.

</details>

## Where compiled kernels are kept

In one folder that every project and every choicegraph version shares ([which](../performance.md#compiled-kernels)).

A kernel written from a spec is named by its own text, so an upgrade or a
scenario that does not change it does not compile it again, and one not loaded for 30 days is removed. Another model of CPU compiles
its own. Scenarios that start together compile each kernel once: the others wait for it under a lock on a file
beside the kernel's source. The hand-written kernels are there too, in `numba`.

Only you can use the folder: it is made with mode 0700, and choicegraph refuses one that belongs to another user. Windows has no such
mode: there the folder is private because it is in your user folder, so set `CHOICEGRAPH_CACHE` only to a folder that nobody else
can write to. When the folder cannot be made, `choicegraph-<user id>` in the temporary folder is used.
