# Runs in blocks

Read this before you work on runs in blocks, or on a step, a kind or project code that must run in one.

`choicegraph run --workers N` / `--blocks B` (N blocks at once) is a run in phases: **shared**, then **blocks** (with a step **together** between two of them where it needs everybody), and **combine**.

`core/parallel/` holds it: `block_plan.make_plan` decides the phase of every step, `blocks.run` starts the run, `Hub` (`block_manager.py`) runs the phases
and keeps their time, peaks and saves, `processes.py` starts the processes, and `phase_work.py` is what each of them does, called as
`work(rank, size, job, team)`. A `Job` is a frozen dataclass (the request, the plan, the phase's place); what one phase starts from is a field of its
work. What the phases already over leave to the next is `Carried` (`core/steps/block_processes.py`). No module but `project.py` sets a private field of a `Project`.

- A household goes to a block by a keyed draw, `World._in_slice`: the households `inputs:` fills take their share in `load_inputs`, an adapter
  by calling `world.sample("households", ...)`. A household and everything linked to it (`links.partitioned_entities`) is in one block, and a
  row of such a table that belongs to no household is in the first; other tables are whole in every block.
- **shared** (`phase_work.shared`) runs every household together, up to the last step where households meet inside the step (`Kind.meets`,
  `ExtensionStep.meets`, or `shadow_pricing:` on a choice among entities) before any step adds rows of tours or trips, and the steps at the start that touch no household table. With `--workers N` it is a team of N
  processes (`processes.run_team`): each holds a keyed share, the hub adds up `team.sum`/`gather`/`once` and the zone counts of shadow prices, and
  each saves to `shared/<rank>/`. N divides the blocks (`Plan.shared_processes`), so that a block reads one of them.
  It stays one process (`Plan.shared_alone` says why) when households meet in a step that does not say `summed=True` (its `step.team` adds up
  what they meet over), or when a step in it writes skims or cannot run on a share of the households.
- After it the steps run in **parts** (`Plan.parts`, `Hub.parts`), each next to those divided alike: in the run's blocks, in the number that `blocks:` in their settings
  gives, or **together** (`TOGETHER`: households meet, or `blocks: 1`). A part starts from the saves of the one before, whatever their number
  (`block_rows.overlap`, `World.load(saves=)`), and `ChoiceLog._read_before` lets its steps read the choices of every phase before it. When a step on the way cannot run
  in blocks, `make_plan` falls back to a shared phase up to the last step where households meet.
- **blocks** (`phase_work.Rest`, which also runs a part together) starts B blocks, K at a time. Each loads only its share of the saves (`core/world/block_rows.py`), runs its steps,
  streams its log, saves its own files and exits. Its `BlockTeam.sum` writes its share to `<save>/sums/`, and `team.once` does nothing.
- **combine** (`combine_phase.finish`) stacks the blocks' saves file by file (`join_parquet.stack_files`), adds up what blocks left for the whole
  (`od_matrices` sums), runs the python steps put off, and works out summaries from only the tables and columns they read (`combine_phase.needed`).

Every process adds its steps to `run.log` (`core/reporting/run_log.py`) and sends the hub its error marked with the step and the line
(`core/reporting/failure.py`). `Board` knows how far the run is, and says it in lines or, on a terminal, as the screen of
`core/reporting/screen.py`, the only module that draws with Rich. `machine/interrupt.py` keeps Ctrl-C, as Polars can lose it.

A checkpoint of a run in blocks (`core/parallel/block_checkpoints.py`) is the share of every process, linked into one folder with the saves of the phases before (`saves/<phase>/<process>`), so none is put together. Each process saves its
share after the steps that the hub names (`Job.places`, `checkpoints.Writer.share`). A run that carries on links those saves into its own folder (`carry_on`) and starts its first phase from them, whatever their number.
`Plan.left_from` is where that ends: the first step that leaves something for the combine phase, or that is in a loop. Tests: `tests/test_blocks_checkpoints.py`.

`make_plan` works from the declarations and refuses, before anything runs, what a block cannot do (a step that reads the matrices the combine phase
adds up, a step that writes skims, a block step after a once-a-pass step in a loop, two loops after the shared
phase, a step or `then:` hook that writes a whole table or a measure from divided tables or the choice log, a choice among divided rows). `blocks: 1` lets most of them run.

Every block holds the whole tables, so only block 0's part of what they choose or ship counts (`ChoiceLog._merge`, `MatricesStep.run`). Every kind says whether households meet in it (`Kind.meets`, `never` when they do not; leaving it out is an error). An
extension's step may say it with `meets(options)`; without it the step runs once per block, on that block's households.

A project's own Python that works out one number from all of a divided table's rows gets its block's: `core/steps/whole_table_values.py` finds such lines in the source
(`Plan.own_numbers`, a note of `check` and of the run). It stays silent where the code does not say, so that it is seldom wrong.

A loop that reaches past the shared phase runs in passes (`loop_passes.run_passes`): the steps before the loop in one child (`phase_work.shared`); each
pass is a shared phase (`phase_work.SharedPass`, loop steps up to the last meeting step, saved to `passes/k/shared`), the blocks up to the first
once-step, and a child for the once-steps (`phase_work.OncePass`: adds the blocks' `sums/` shares, Msa average, `supply.assign`, returns the skim
version records). `LoopState.row` (`core/steps/loop.py`) decides whether the demand has settled. Carried between passes: skim versions
(`SkimCatalog.set_versions`, children never delete them), averaged matrices, the shared phase's shadow prices (`iteration_before` raises in a
block), what steps keep (`step.keep`: the once-a-pass steps' only), skipped households. After the last pass the steps after the loop run in blocks again and `combine_phase.finish(looped=)` writes `log.loops`,
demand, the merged `steps.csv` and the skim versions. Tests: `tests/test_blocks.py` and `tests/test_blocks_whole_tables.py` (the run in blocks equals the run of one
process, and the refusals); `benchmarks/memory/blocks.py` measures memory over all live processes and the DIGEST.

The user does not choose B and K: `memory: 16` in local.yaml or `--memory 16` (GB of own memory, skims not counted; default
the memory available at start less 10% of the machine's) is the budget (`budget.settle`: never work it out elsewhere), and `core/parallel/budget.py` picks (`core/start_run.py` `_split`), one number of blocks for the whole run: as many at once as
the cores and 85% of the budget allow, in the fewest blocks that fit, counting the shared phase and the combine phase too. A run that fits in one piece stays in one piece when blocks would
be less than `WORTH` times as fast (few households, few cores) or could change what it does (`Plan.whole_because`: a number the project's own code works out from every row, a row of two households, a named checkpoint that blocks cannot make). When
such rows only show once it runs, the process raises `BlocksError`, and `start_run.execute` starts again in one piece if nobody asked for blocks. Its estimates are the numbers in
`budget.FIGURES`, the only place they live (`budget.keeping` adds the skim values that a process keeps when the skims do not fit in memory): re-fit them from `benchmarks/memory/blocks.py` runs when steps change; `run`
prints each phase's real peak beside its estimate to show when they have drifted. `--workers N` runs N blocks at once, in blocks even when one piece is as fast (`budget.for_workers`: the fewest blocks, at least N, that fit; `--workers auto`: as many as the cores; `--workers 1`: one at a time), and `--blocks` overrides the count. In
everything a user reads, the three phases of a run in blocks are "shared", "blocks" and "combine" (`stage` is the name of a group of steps in
project.yaml; never call a phase a stage or a part).
