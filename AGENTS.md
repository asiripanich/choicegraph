# AGENTS.md

Notes for coding agents working on choicegraph. Keep this file short. When you change
a rule, a command or the layout, update this file in the same PR.

## Commands

```
python -m pip install -e ".[test]"          # setup (Python 3.11+); add ,docs to build the docs
python -m pytest                            # quick suite, a few seconds; run this while developing
python -m pytest --runslow                  # also tests marked slow (Numba kernels); CI runs this
python -m pytest --runbenchmark             # also tests marked benchmark (need external data, CHOICEGRAPH_BENCH_DATA)
python -m choicegraph lint examples/urban   # check a project's declarations and links, no data loaded
python -m choicegraph graph examples/urban -o urban.html
python -m sphinx -W --keep-going -b html docs docs/_build/html   # docs; the docs workflow is manual-only
```

There is no code formatter or linter configured; match the surrounding style.
CLI subcommands: `graph`, `lint`, `run`, `explain`.

## Map

```
choicegraph/core/                     general core: declarations, store, choice log, capacity, project, graph, rounds
choicegraph/extensions/activitysim/   the activitysim extension: model kinds for ActivitySim models
choicegraph/*.py                      spec compiler, engines (NumPy reference, Numba fused), skim store, CLI
examples/urban/                       a project on the general core (project.yaml + packages/)
examples/activitysim_mtc/             the older MTC port and its parity checks
docs/                                 Sphinx site: concepts/, models/, api/, extensions/, cli.md, skims.md
docs/choicegraph.md                   full design notes
benchmarks/                           activitysim, skims and dest_memory comparisons with results
tests/                                pytest suite; tiers and markers in tests/conftest.py
```

A project is a folder with `project.yaml`; read `docs/concepts/packages.md` before
changing how packages, extensions or kinds are found.

## Locked rules

These were decided by the project owner. Don't change them without being asked.

- **One PR per concern.** Split unrelated changes.
- **Tests stay quick.** Tiny fixtures by default; anything over about a second gets
  `@pytest.mark.slow` (or `benchmark` if it needs outside data).
- **Alpha:** no backward compatibility, no aliases, no shims. Rename and delete freely.
- **Specs are YAML only; coefficients are CSV.** The Python spec builder is retired.
- **Python only in four places a YAML file names:** steps with `reads`/`writes`,
  `prepare` functions, input adapters, summary functions.
- **No skim names in Python code.** Skims are named in YAML. Use `od.X` for the
  outbound leg and `do.X` for the return leg.
- **Skims:** the float32 memory-mapped skim store is the only run-time format; OMX
  is for exchange only. See `docs/skims.md`.
- **Polars** for bigger data steps; no SQL.
- **Link names are nouns named after the target:** `person`, `household`,
  `home_zone`, `work_zone`; plurals for many (`participants`).
- **Extensions supply model kinds; projects own their models.** Each project lists
  its models in order, names each step's kind, and owns every spec, coefficients
  file and constant. No hidden defaults in an extension.
- **Extensions use deep modules and shared APIs**, so there is less code to review.

## Where to read more

`docs/models/` (spec, prepare, steps, summaries, coefficients), `docs/concepts/`
(entities, choice log, micro vs fractional), `docs/extensions/activitysim.md`.
Point to these rather than copying them here.
