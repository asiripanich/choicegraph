<!-- Copied from docs/develop/index.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Developer guide

choicegraph is one Python package. Specs become plans, plans become generated Numba
kernels, and a project runs them as steps over a world store with one state of every table.

## How one model step runs


A spec is turned into a compiled kernel once. After that, every step reads its tables, computes utilities,
draws a choice for each row and records it, and the next step reads the result.

<details>
<summary>The same flow, file by file</summary>

1. `core/start_run.py` starts the run, whoever asked for it (`choicegraph run` or `choicegraph.run`): the run's folder, the
   kernels, and whether it runs in one piece or in blocks. `core/packages/run_order.py` turns `run:` into one list of steps and loops.
2. `core/project.py` takes the next step from that list. Each type of step is a class in `core/steps/steps.py`, and
   `core/steps/step_context.py` is what a step sees. The class also draws the step for `choicegraph graph` and checks it for
   `choicegraph check`, with what the types share in `core/steps/step_checks.py`, and says which phase
   of a run in blocks it belongs to (`core/packages/block_phases.py`).
3. It builds a snapshot of the tables the step reads (`core/world/table_views.py`): the stored
   frames, plus the derived columns the step needs (`core/packages/step_dependencies.py` knows which) and the columns made for this run
   alone (`core/saved/run_state.py`).
4. A plain model goes to `core/choices/choice.py`; a step that names a kind goes to that kind's
   code in an extension, which calls the same machinery.
5. `engine.py` binds the compiled model to the rows in chunks. A Numba kernel computes their
   utilities when one fits (see [Kernels](https://cg.amarin.dev/stable/develop/kernels.html)); NumPy computes the rest, from the values
   `expression_values.py` reads. `destination_sampling.py` first draws the zones of a model with `sample:`.
6. Draws come from `random_draws.py`: each is a function of the seed, the step, the chooser and
   the draw number, so a run repeats exactly.
7. Choices go to the log (`core/world/choice_log.py`) and the chosen values back to the store. The
   step's time, memory and engine go to the run table (`core/reporting/progress.py`).

</details>

## Rules that shape the code

| Rule | Why |
| --- | --- |
| YAML is the only way to write a model | a reviewer, `check` or an AI tool can read the whole system from its files |
| Python runs only where a YAML file names it, with `reads:` and `writes:` | so every step's inputs and outputs are known before a run |
| Alpha: no backward compatibility, no aliases | old names are deleted, not kept beside new ones |
| Kernels take coefficients as an array | changing a coefficient never recompiles |
| A speed change must not change a choice | PRs report "0 choices differ" on the MTC runs |
| A change that keeps data measures memory | `benchmarks/memory/` and the ceilings in `tests/test_memory_held.py` |

<details>
<summary>Where every file lives</summary>

The folders of `core/` are layers: each uses only the ones below it, and `tests/test_layout.py` checks that. So most changes
touch one folder, and a folder can be read without those above it.


`docs/develop/rules/commands-and-map.md` lists every folder and command.
`python scripts/update_agents_md.py` rewrites it, and a test fails while it is stale.

</details>

<details>
<summary>Kinds: adding a choice a spec cannot say alone</summary>

A kind is library code in an extension, declared as a `Kind` object and named by a step
(`kind: activitysim.location`). The project still owns the spec, coefficients and run order. The
ActivitySim extension's kinds are listed in
[ActivitySim kinds](https://cg.amarin.dev/stable/extensions/activitysim/kinds.html). A new kind should reuse
`core/choices/choice.py` for utilities and draws, so kernels, reasons and `explain` work for it.

A kind computes utilities within the step's memory budget (`chunk_mb`), so nothing the size of the whole table
is prepared at once. Pick the call by what the kind does:

| The kind | Calls | What it gets |
| --- | --- | --- |
| chooses with the step's model | `step.run(model, compiled, rows=None, keep=...)` | core slices the rows (default: the step's table of the choosers) a chunk at a time, gives each chunk its `prepare:` columns, binds and chooses; `keep` names chooser columns (`prepare:` ones too) handed back in `result.kept` |
| binds the model itself | `step.model_chunks(compiled, model, rows=None, keep=..., variants=...)` | the model bound to one prepared chunk at a time (details below) |
| calls the model more than once on the same rows (shadow price rounds) | `prepared = step.prepare(model, rows=None)` once, then `prepared.run(compiled, ...)` or `prepared.model_chunks(compiled, ...)` as often as it needs | the python prepare function and the related tables are made once; each run reads the skims as they are then, and stops when the step has changed a linked table since `prepare()` (a derived column of a table that reads a skim is part of the rows, and keeps its value). When every run has the same choosers and skims, `kept=KeptLogsums(rounds)` in each hands the logsums of the zones drawn to the next |
| prepared its choosers itself | `step.chunks(compiled, data, choosers)` | the model bound to one chunk of choosers at a time |
| has memory that is not one plain bind | `step.row_chunks(frame, bytes_per_row)` | its own rows, cut into chunks |
| needs every row at once (shadow prices on a choice among entities) | `with step.all_at_once("why"):` | the reason shows in the step's row of steps.csv |

<details>
<summary>The details of each call</summary>

- **`step.model_chunks`.** `bound.choosers` is the chunk without the rows the spec's `filter:` leaves out, with
  integers as Int64 and labels as text. The tables of its data context, the ones the choosers reach through
  links, are in their stored narrow types, so read a value through `bound.ctx.related(...)`, which widens what
  it gathers, and not a whole column. `ctx.table(...)` of the choosers' own table gives the chunk's rows, and
  `ctx.every_row(...)` all of them. `keep` names columns of the whole chunk, `prepare:` ones too, which come
  back as `bound.kept`. `variants` binds each chunk once for each mapping of column to value, so a chunk is
  prepared once for a kind that runs the model several ways on it, such as occupancy levels.
- **`prepared`.** `prepared.only(keys)` and `prepared.with_rows(rows)` run on some of the rows or on rows it
  changed. `prepared.columns(names)` gives a prepared column for rows the kind does not bind (a lookup's
  probabilities). `prepared.row_chunks(bytes_per_row, replace=frame)` hands out (prepared choosers, data
  context) for a kind that binds in its own way (`replace` puts a column the kind just chose in place of a
  prepared one).
- **`together=`** keeps a group's rows (a household's persons) in one chunk.

</details>

A kind that binds a model to its choosers any other way stops the run with an error naming the step, and
`tests/test_core_bind_gate.py` lists the few places in the shipped extensions that bind inside a chunker. An
extension's own tests can run `choicegraph.testing.assert_chunking(project)` on a small project: the same
choices and tables in one chunk as in tiny ones.

</details>

<details>
<summary>The extensions that ship with choicegraph</summary>

- `extensions/activitysim/`: every ActivitySim model and its kinds, with starter
  projects for MTC and SANDAG ABM3.
- `extensions/aequilibrae/`: road assignment and transit skims inside the demand and supply loop, and transit assignment after it.

</details>
