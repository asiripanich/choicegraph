# Measuring speed and memory

Read this before you compare speed or memory, change what a run keeps, or need the example data.

To compare two refs on speed and memory, run `benchmarks/run_region.sh --old origin/main --new HEAD --households 5k` (5k, 50k or full; README: `benchmarks/README.md`) on a quiet machine,
rather than writing a harness; it makes the worktrees, runs cold and interleaved warm runs on the data pack and writes the tables and charts.

A change that stores, copies or keeps data runs `benchmarks/memory/` (README: what holds a run's memory) and
`uv run pytest --runbenchmark tests/test_memory_held.py`, whose ceilings it lowers, and records the figures in its PR.

Try the CLI on `examples/mtc/loop` (`check` and `graph` need no data; `run` needs the data its README sets up).

To get the MTC region's data (skim store, households, network, ActivitySim env lock) from a prebuilt data pack, run `CHOICEGRAPH_DATA_PACK=<pack folder> scripts/data_pack.sh use ~/data`; its header says how and how to build a pack.
