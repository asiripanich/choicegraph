# stmchoice: reference prototype

A small, working sketch of the layered discrete choice API proposed for the STM
refactor. It exists to test the API design, not to run the STM.

Stack: Polars for tables, NumPy for the reference engine, Numba for the
compiled destination x mode kernel, dense (memory-mappable) arrays for skims.
No pandas.

```
stmchoice/
  spec.py      model specification layer: two file formats -> one immutable IR
               (format 2: p. parameters, indexes, templates, derived locals)
  dsl.py       Python front-end for specs: builds the same IR through the same parser
  data.py      data layer (Polars): schemas with dtype checks, derived variables
               as Polars expressions, ID-column lookups, memory-mapped skims
  engine.py    NumPy reference engine: compile, bind, utilities, probabilities,
               logsums, simulate (Monte Carlo or explicit error terms), enumerate,
               explain, design_matrix, and branch / expected / aggregate for
               fractional runs
  fused.py     Numba kernel: destination x mode straight into OD matrices, with
               utility terms sorted into od / segment / mixed
  rng.py       keyed random streams: draw = f(seed, step, agent id, index)
  pipeline.py  orchestration: steps return result tables, contexts are replaced,
               checkpoints written as Parquet
examples/
  specs/*.yaml, coefficients/*.csv   tour mode, work destination, car ownership,
                                     tour frequency
  specs_v2/tour_mode.yaml            7 modes in format 2: WTP space, constants by
                                     income group, a PT template, Box-Cox walk
  specs_v2/tour_mode_compat.yaml     the format-1 tour mode model in format 2
  specs_v2/user_draft*.yaml          the draft as received, and with the fixes
                                     that make it load
  specs_py/*.py                      tour mode and destination in Python, plus a
                                     generated-alternatives example
  toy_data.py                        synthetic data: individuals (build_context)
                                     or weighted segments (build_fractional_context)
  run_example.py                     end to end, micro-simulation
  run_fractional.py                  fractional chain checked against 10 micro runs
  bench_fused.py                     NumPy path vs Numba kernel at growing zone counts
  compare_formats.py                 YAML vs Python: same spec, same probabilities
  inspect_spec.py                    what the parser made of a spec
tests/                               73 tests: api, dsl, data, fractional, fused, spec_v2
```

Run:

```
pip install numpy polars numba pyyaml pytest
python -m pytest tests
cd examples
PYTHONPATH=.. python run_example.py
PYTHONPATH=.. python run_fractional.py
PYTHONPATH=.. python bench_fused.py 8 50 100 150 400 1000
NUMPY_MAX_ZONES=100 PYTHONPATH=.. python bench_fused.py v2 8 50 100 400 1000
PYTHONPATH=.. python inspect_spec.py specs_v2/user_draft.yaml
```

The first kernel call compiles it (a few seconds); the result is cached on disk.

## Spec format 2

Recognised by a `utilities:` block. Parameters carry a `p.` prefix and can be
indexed by alternatives and by data: `p.asc[alt, person.income_group]`.
`for alt in pt:` writes one utility for every alternative in the set `pt`;
`skim[alt].fare` means the skim `<alt>_fare`. Local names go under `derived:`
(data only). Functions include `clamp` and `boxcox`.

The parser rewrites every utility as a sum of
`effective coefficient x data expression`. An effective coefficient is an
expression of parameters, so willingness-to-pay space
`p.b_cost * (cost + p.wtp * time)` becomes `b_cost x cost + (b_cost*wtp) x time`.
Parameters inside a data transform (`boxcox(skim.dist, p.lambda_walk)`) are fixed
when the model is bound. Utilities stay linear in effective coefficients, so
tracing, the design matrix and the compiled kernel all keep working.

The coefficients file has columns `name, index, value`. index joins index
values with `|` (`train|low`); `*` matches anything in its position, a lone `*`
matches any index, and the most specific row wins. Format-1 files call the
column `segment`.

## Data layer

Tables are Polars DataFrames with an explicit ID column per table
(`DataContext.ids`); relations look rows up by ID, not by position.
Derived variables are Polars expressions, and their inputs are read from the
expression itself:

```python
derived("households", "income_k", (pl.col("income") / 1000).clip(10, 250))
```

Skims stay dense arrays. `Skims.save(folder)` writes one `.npy` per matrix and
`Skims.open(folder)` memory-maps them read-only.

## Fractional runs

- `branch(weight, into, values)` splits each row into one row per alternative,
  weight x probability, with the outcome in a new column for later models.
- `expected(values)` gives an expected value per row (e.g. tours per person).
- `aggregate(weight, by)` sums weight x probability by keys.
- `fused.compile_fused(dest, mode).run(ctx, weight)` does destination x mode in
  one compiled pass straight into OD matrices.

A relation set to `"chooser"` means the attributes sit on the row itself, so
`hh.cars` reads a households table in micro-simulation and the segment row in
a fractional run. Specs do not change.

## Kernel limits

The kernel refuses (FusedSpecError) mixed terms that are not a product of an
od factor and a segment factor, zone-level transforms whose parameter varies
by chooser, availability conditions that mix the two,
nests deeper than one level, destination availability, and logsum terms other
than `coef * logsum.<mode model>`. Those models use the NumPy path.

## YAML or Python specs

Both produce the same parsed spec. YAML is editable without Python; Python
allows helper functions and loops but needs `lint_python_spec` to keep specs
declarative (a guard against mistakes, not a sandbox). The DSL raises a
TypeError for `and`/`or`/`not`, chained comparisons, and `a & x > 0` without
brackets.

Not in the prototype: format 2 for destination models (alternatives_from) and
for the Python DSL, estimation export for models with parameters inside data
transforms, JAX backend, sampling of alternatives, explicit error
terms for nested logit, logsums by car level, OMX/Zarr readers, multiprocess runs.
