# AGENTS.md

Rules for coding agents that every change to choicegraph needs. The rest is in developer pages: read the ones your work touches.
Keep this file under 2,000 words (a test fails over that). When you change a rule, a command or the layout, update this file or
its page in the same PR, and run `python scripts/update_agents_md.py` for the generated blocks (a test fails while they are stale).

## What to read, and when

All pages are in `docs/develop/rules/`.

| Read | Before you |
| --- | --- |
| `commands-and-map.md` | look for a command, or for where something lives |
| `checks.md` | change a workflow or a dependency, or a check or an install fails |
| `tests.md` | write or move a test |
| `features.md` | add or change what a user does, reads or types, or do release work |
| `projects.md` | change how projects, packages, steps or extensions are found, read or run |
| `fitting.md` | work on calibration, estimation, constants, `coefficients:` or `groups:` |
| `code.md` | add or move code in `choicegraph/` |
| `blocks.md` | work on runs in blocks, or on a step, a kind or project code that must run in one |
| `activitysim.md` | work on the ActivitySim import or a ported model, or judge a shadow pricing result |
| `measuring.md` | compare speed or memory, change what a run keeps, or need the example data |

What a model author reads is in `docs/models/` (spec, prepare, steps, summaries, coefficients), `docs/concepts/`
(entities, choice log, micro vs fractional) and `docs/extensions/activitysim/`. Point to these rather than copying them.

## Commands

<!-- BEGIN GENERATED: checks -->
```
uv sync                                                            # setup: environment from uv.lock, Python >=3.11; add --extra (aequilibrae, mcp) or --group (tab, browser, docs)
uv run pytest                                                      # quick suite on every core; run this while developing (tiers in tests/conftest.py)
uv run pytest -n 0                                                 # the same in one process, for pdb or a single test
uv run ruff check .                                                # lint (bug rules, unused noqa comments, import order); CI fails on any finding
uv run ruff format --check .                                       # formatting; run `uv run ruff format .` to fix
uv run mypy                                                        # mypy on choicegraph/, untyped functions included; CI fails on any error
uv run sphinx-build -W --keep-going -b html docs docs/_build/html  # docs build
```
<!-- END GENERATED: checks -->

Run only the quick tests that your change touches; CI is the gate. Run lint, the format check and mypy before pushing.

## Where things are

```
choicegraph/core/        # a project and its run; its folders are layers, each uses only the ones before it
choicegraph/kernels/     # compiled Numba kernels
choicegraph/machine/     # cores, memory, processes, locks
choicegraph/extensions/  # activitysim (every ActivitySim model) and aequilibrae (road assignment)
choicegraph/ui/          # `choicegraph ui`, the app
choicegraph/chat/        # `choicegraph mcp`, for AI chats
docs/                    # the Sphinx site
examples/                # example projects
tests/                   # pytest suite
```

## Locked rules

These were decided by the project owner. Don't change them without being asked.

- **A run is one year.** One state of every table: no history, no validity years, and no
  year anywhere (not as an argument, not in `project.yaml`, not in formulas, not in the
  log's folders). A record that needs an age carries it. `run:` arranges the
  packages' stages and loops. Never add a year back; if many years are ever needed, each year will be a new
  run started from the saved run before it. See `docs/concepts/entities.md#one-state`.
- **One PR per model or feature.** It may include the small core change that feature
  needs. Core changes that alter shared design or other projects (like link naming)
  get their own PR first.
- **One shape for PR descriptions.** `.github/pull_request_template.md`: video cover, 1 to 3 sentences,
  `## What changes`, `## Checked`, with empty parts left out. `gh api` and `--body` do not fill the
  template in, so write the body in this order yourself.
- **Show what changes.** A new feature has a short video, its cover at the very top of the description. A small repair that users
  can see has before and after pictures. A change inside the code or to tests needs only a short text. Elsewhere, add a picture
  or a graph where it helps. Video files never go into `main`.
- **Tests stay quick.** Tiny fixtures by default; anything over about a second gets
  `@pytest.mark.slow` (or `benchmark` if it needs outside data). The test run fails
  any unmarked test that uses over 3 s of CPU time (`QUICK_LIMIT` in `tests/conftest.py`), not counting
  Python's full garbage collections, whose cost is the worker's heap and not the test's.
- **One check, one test.** Before you write a test, look for one that sets up the same thing, and add an assert or a row to it. A
  parametrised case is for another branch of the code, not another value on the same one; rows of a table that share a setup are a loop
  in one test, with the row in the assert's message.
- **Parity is risk based.** While porting, tiny tests and a quick run on 1 or 2 seeds are not a parity check. Choose the
  check by what the change can touch (`docs/parity.md`): the same random draws on 10,000 households for one model, where any
  differing choice shows; 40 seeds a side on 5,000 households for a model's averages; the full population for anything that
  depends on scale or place, which needs a large machine. `docs/extensions/activitysim/coverage.md` records which check each
  ActivitySim step has had.
- **Alpha:** no backward compatibility, no aliases, no shims. Rename and delete freely.
- **Specs are YAML only; coefficients are CSV.** The Python spec builder is retired. Only the few values that a project or
  a scenario changes over a model's CSV may stand in YAML (`coefficients:`), and `check` says what each goes over.
- **Python only in four places a YAML file names:** steps with `reads`/`writes`,
  `prepare` functions, input adapters, summary functions.
- **Inputs are named in YAML.** `inputs:` in project.yaml says which file fills which table
  (`core/world/inputs.py`: file, rename, links, draw, sample); Python is one `python:` adapter per table. A new
  starter or example has no inputs.py; `data:` stays for data that no file holds (the tests' synthetic city).
- **No skim names in Python code.** Skims are named in YAML. Use `od.X` for the
  outbound leg and `do.X` for the return leg.
- **Skims:** the memory-mapped skim store is the only run-time format; OMX is for
  exchange only. A matrix is float32 or exact integer codes plus a table of its float32
  values (`convert_omx` codes="exact" by default), never lossy, and every period of a
  skim has one code width. A store is one `skims.bin` plus a manifest (no format version while choicegraph is alpha):
  keep the open-file count independent of the number of matrices. See `docs/skims.md`.
- **Polars** for bigger data steps; no SQL.
- **Store narrow, compute wide.** The world stores an integer column in the smallest of
  Int8/16/32/64 that holds its values, a text column with few labels as a Polars `Enum`, and
  no weight column while every weight is 1.0 (`choicegraph/compact_columns.py`). Polars and NumPy wrap
  around silently (an Int8 `100 * 2` is -56) and an Enum joins to nothing but the same Enum,
  so code that does arithmetic or joins gets columns through `Project.view`/`StepContext.table`
  (Int64, String, weight made) or casts with `widen`/`wide_numpy`/`to_polars(..., schema)`; it never reads
  `World._rows` or `Snapshot.table` into arithmetic. A model step is given only the columns
  describe lists for it, so a kind that reads a column by name declares it in its `reads`.
- **Link names are nouns named after the target:** `person`, `household`,
  `home_zone_id`, `workplace_zone_id` (the activitysim extension names a link as ActivitySim names the column, `_id` and all); plurals for many (`participants`).
- **Extensions define their models; projects own specs, coefficients, preprocessors
  and the step list.** An extension's `models.yaml` says who chooses, where the
  choice goes and which kind runs it; a project's step `use:`s a model and gives
  its spec. The activitysim extension covers every ActivitySim 1.6.0 model; its MTC
  starter project is a demo and parity check.
- **Extensions use deep modules and shared APIs**, so there is less code to review.

## Every change

- **Layers.** A module of `core/` imports from its own folder and the ones before it in the docstring of `core/__init__.py`
  (`tests/test_layout.py`).
- **Runs on Windows too, and without Numba.** Give every text file and subprocess `encoding="utf-8"`; more in `code.md`.
- **A message never follows the order of a set**, which differs from one process to the next: sort, or keep the file's order.
- **Tests use the test city** in `tests/data/city`, never `examples/` and never a download.
- **Dependencies** change with `uv add`/`uv remove` (or `pyproject.toml` and `uv lock`); commit `uv.lock`.
- **Fix a lint or type finding** rather than silencing it; a `# noqa` or `# type: ignore[code]` needs a reason after it.
  Type new functions' parameters and returns.
- **A new feature** goes in a file of its own in `changes/` (never in `CHANGELOG.md`), its guide and `docs/features.md`, and updates any agent skill that speaks of it
  (`features.md` has the rest).
- **Only the maintainer publishes a release.**
