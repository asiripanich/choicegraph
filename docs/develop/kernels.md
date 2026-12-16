# Kernels

A model's utilities are written once in YAML, then turned into Python source that Numba
compiles. Coefficients are an input array, so a kernel compiles once per spec structure
and is cached on disk. When a kernel cannot take a model, NumPy computes its utilities with
the same result.

```text
 spec (YAML + CSV)
      |  utility_plan.py, logsum_plan.py      what to compute, value by value
      v
 plan                                         constants, coefficient slots, row,
      |  kernel_source.py                       zone and skim values, givens, tables
      v
 Python source                                imports only numpy and numba
      |  utility_numba.py, logsum_numba.py
      v
 compiled kernel   -->  cache folder (_cache.py), named by the hash of its source
      |
      v
 engine.BoundModel    asks the kernel first, falls back to NumPy,
                      reports which one ran (kernel_report.py)
```

| Kernel | Computes | Used by |
| --- | --- | --- |
| logsum kernel | sub-model logsums over sampled pairs | destination and location models, trip destination's return legs |
| utility kernel | utilities over an alternatives table | destinations, tour frequency, vehicle type, scheduling |

<details>
<summary>When a model falls back to NumPy</summary>

When the plan refuses a value it cannot compile, or the block is too small to be worth
it (`KERNEL_MIN_PAIRS` and `UTILITY_KERNEL_MIN_CELLS` in `engine.py`). The run table's
`engine` column says `kernel`, `numpy` or `mixed`, and `kernel_note` says why.
`--option kernels=require` makes a refusal an error, which is how tests prove a model
runs compiled.

</details>

<details>
<summary>Compiling ahead of a run</summary>

`choicegraph compile PROJECT` builds every kernel the project's models need without
loading data, so the first run starts warm. The MTC project has 28. The cache is
`CHOICEGRAPH_CACHE`, or `choicegraph` in the user's cache folder, readable by the user
alone. A lock stops two processes compiling the same kernel at once.

</details>

<details>
<summary>Adding a value or a model to a kernel</summary>

1. Teach the plan the new value, in `utility_plan.py` or `logsum_plan.py`.
2. Write its source in `kernel_source.py`, so both kernels share it.
3. Report which engine ran through `kernel_report.computed` or `refused`.
4. Show that no choice changed: run the MTC project with the kernel off and on, and
   compare with `benchmarks/kernels/compare_runs.py`.

A kernel never keeps a value per term: that array (choosers by alternatives by terms)
is the memory the kernels exist to avoid. Reasons, which need term values, take the
NumPy path for any chunk that holds a chooser whose reasons the run keeps.

</details>
