# choicegraph: next-generation choice simulation

This repository holds **choicegraph**, a prototype discrete choice simulation framework
for strategic transport models. It is being designed to replace ActivitySim-style
tooling with something easier to write specs for, faster, more memory efficient and
friendlier to AI tooling. It is a design prototype, not a production model.

What it has today:

- **Specs:** YAML, compiled to one immutable model IR
  (`p.` parameters, indexing, WTP space, set templates, derived locals and Box-Cox).
- **Data:** Polars tables; dense, memory-mapped skims.
- **Engines:** a NumPy reference engine (utilities, probabilities, logsums,
  simulation, explain) and a generated Numba kernel for sampled destination logsums.
- **Runs:** micro-simulation with keyed random streams, and fractional runs that
  apply choice probabilities to weighted population segments.
- **Shadow pricing** for location choice, with appraisal switches.
- **A general core** (`choicegraph.core`): declared, weighted entities and links, a
  choice log that every model writes to (outputs are views of it, `explain()` says
  why), capacity balancing for any chooser (shadow, price or target), and loops that
  repeat demand and supply until they agree. A run is one year: one state of every
  table, no history and no year in the project. `examples/mtc_loop` runs it on
  ActivitySim's MTC example.
- **A `choicegraph` command:** `lint`, `graph` (draws the model system as HTML,
  SVG, Mermaid, DOT or JSON), `run` and `explain`.

See the [documentation](#documentation) below for the concepts and model reference, and
[`benchmarks/activitysim`](benchmarks/activitysim/README.md) for a tour mode choice
comparison against ActivitySim.

## Documentation

The documentation site is built from `docs/` with Sphinx. `.github/workflows/docs.yml`
can publish it to GitHub Pages; it runs only when started by hand for now, because
Pages isn't available for this private repository. Build it locally:

```
uv sync --group docs
uv run sphinx-build -W --keep-going -b html docs docs/_build/html
```

## Layout

```
choicegraph/          the package (spec, data, engine, logsum kernels, rng, shadow, cli)
choicegraph/core/     the general core (decl, store, log, capacity, choice, project, graph)
choicegraph/extensions/  packages that ship with choicegraph (found like any installed extension)
tests/                pytest suite, with the specs and toy data it reads in tests/data and tests/toy_data.py
examples/             the example project (mtc_loop: ActivitySim's MTC example with a road assignment loop)
benchmarks/activitysim/  ActivitySim comparison: scripts, configs, results
benchmarks/skims/     skim file formats: why OMX is slow, and the skim store
```

## Extensions

A project's `project.yaml` names packages. Each name is looked up in the project's own
`packages/<name>/` folder and in the installed extensions, in that order, file by file. An
extension is a package folder inside an installed Python distribution, registered under the
`choicegraph.packages` entry point group:

```toml
[project.entry-points."choicegraph.packages"]
mymodels = "mymodels_pkg"        # an importable module; its folder holds package.yaml
```

The extensions that ship with choicegraph need no entry point: they are found in the
package's own `extensions/` folder, whether choicegraph is installed or run from a checkout.
To change an extension for one region, put only the files that differ in `packages/<name>/` with the same
relative path (a spec, its coefficients CSV, or `package.yaml` for a different step list); every
other file still comes from the extension, like ActivitySim's stacked config folders.

An extension can also supply **model kinds**: library code for choices that a spec alone
can't run, such as sampled destination choice with size terms. The project still owns
the spec, coefficients and constants and picks which models run in which order; a
step just names the kind and gives its options:

```yaml
steps:
  - model: models/auto_ownership.yaml          # a plain choice needs no kind
  - model: models/workplace_location.yaml
    kind: activitysim.location                 # <extension>.<kind>
    with: {shadow_pricing: {method: simulation}}   # the kind's own options
```

The extension module lists its kinds in `KINDS = {"location": Kind(run=location)}`; a
`Kind` is `run(step, model, compiled)`, which returns the choice result (logged and used by
`as:`, `link:` and `then:` like any model's), and optionally `writes`, `reads`, `chooses` and
`plain`. `choicegraph graph` shows the kind on the model's box, and lint reports a kind that
no installed extension has, or whose `writes` or `reads` fails.

## Running the tests

Python 3.11 or 3.12, with [uv](https://docs.astral.sh/uv/) managing the environment.

```
uv sync                          # environment from uv.lock, with the dev tools
uv run pytest                    # quick suite, a few seconds
uv run pytest --runslow          # also the Numba kernel tests (about 20 s the first time)
```

Tests are sized for quick development: the default run skips tests marked `slow`
(they compile the Numba kernels) and `benchmark` (they need data from outside the
repository). CI runs `--runslow`. The ActivitySim parity check is a benchmark test:
`CHOICEGRAPH_BENCH_DATA=<folder with x1/ and skims_stm/> uv run pytest --runbenchmark tests/test_activitysim_parity.py`.
Tests run on every core with pytest-xdist (`-n auto` in `pyproject.toml`); add
`-n 0` to run them in one process, for `pdb` or a single test.
Keep new tests to well under a second; mark anything slower.

## Running an example

`examples/mtc_loop` is ActivitySim's prototype_mtc example (25 zones of San Francisco, 5,000
households) with AequilibraE assigning the car trips, run one year until demand and supply
agree. About 90 seconds on 4 cores. [Its README](examples/mtc_loop/README.md) has the data
setup (an ActivitySim download and one 11 MB road network script); then:

```
uv sync --extra aequilibrae                       # Linux or Windows
uv run choicegraph run examples/mtc_loop --option data_dir=/tmp/asim/prototype_mtc/data --name mtc_loop
```

## The command line

```
choicegraph lint    examples/mtc_loop                       # declarations, models, links, measures; no data loaded
choicegraph graph   examples/mtc_loop                       # Mermaid text to stdout
choicegraph graph   examples/mtc_loop -o mtc.html           # an interactive page: stages open into steps
choicegraph run     examples/mtc_loop --option data_dir=... --out runs/mtc_loop   # one year, demand and supply until they agree
choicegraph explain runs/mtc_loop tour_mode_choice --shares
choicegraph explain runs/mtc_loop tour_mode_choice --shares --analytic   # do the draws match the probabilities?
```

Big runs: `choicegraph run PROJECT --memory 16` keeps a run inside 16 GB by running households in blocks;
`--workers N` runs N blocks at once for speed. See
[Workers, memory and chunks](docs/workers-memory-chunks.md).

Inside the repository, `uv run choicegraph ...` runs the command from the project's environment.

## Releases

Publishing a GitHub release runs `.github/workflows/publish.yml`, which builds the
package from the release's tag and uploads it to PyPI as `choicegraph`. Anything
uploaded is public, so only publish a release when the code it points at is meant
to be public. The `pypi-reserve` branch holds a placeholder (version 0.0.1) used to
reserve the name.

## Licence

choicegraph is released under the BSD 3-Clause License (see `LICENSE`). Third-party
material, including the ActivitySim-derived starter projects, is listed in `NOTICE`.
