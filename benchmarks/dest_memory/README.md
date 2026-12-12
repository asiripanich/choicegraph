# Destination choice memory: where it went and the fix

*2026-12-12. Work destination choice with the tour mode logsum (`examples/specs/stm_work_destination.yaml`, `stm_tour_mode.yaml`) on the synthetic STM-sized skims of `benchmarks/skims` (5,000 zones, 5 periods, float32 skim store). Cloud container: 4 cores, 15 GB RAM. Memory is the process's private memory (skim pages read through the memory map are shared file cache and not counted), sampled every 2 ms.*

![memory chart](results/dest_memory.png)

## In one paragraph

Two separate problems. **Micro runs** went through the NumPy path, which expands every chunk of choosers to chooser x zone rows (500,000 rows for 100 tours) and builds a mode design matrix for them; on top of that, a reference cycle in `BoundModel.probabilities()` kept every chunk's arrays alive until Python's cycle collector happened to run, so memory grew with the number of chunks rather than staying at one chunk. **Fractional runs** went through the compiled kernel, which evaluated every zone-level term on the full zone x zone grid in float64 before starting: 11 terms x 5 periods x 25M cells x 8 bytes = 11 GB at 5,000 zones, plus 0.6 GB of availability masks. Both now run through the same kernel, one block of origins at a time (about 64 MB of zone-level values per block, 28 origins at 5,000 zones). Micro runs draw each chooser's destination inside the kernel. Results are unchanged: identical choices, bit-identical OD matrices.

## Where the memory went

| Path | What held memory | Size at 5,000 zones |
|---|---|---|
| Micro, NumPy (`simulate(chunk_size=c)`) | chooser x zone expansion for the mode logsum: design matrix (rows x 5 modes x 12 coefficients, float64), 11 skim lookups, coefficient matrix | about 0.5 GB per chunk of 100 tours |
| Micro, NumPy | recursive closures `visit()` and `descend()` in `_inclusive()` / `probabilities()` refer to themselves, so each chunk's utilities and probabilities stayed alive until the cycle collector ran. Large NumPy arrays don't count towards its trigger, so it ran rarely | grew by about 0.5 GB per chunk: 2.9 GB (chunk 50) to 5.2 GB (chunk 100) for 1,000 tours, killed at 1M tours with chunk 500 in the skim store test |
| Fractional, kernel (`fused.run`) | every od factor on the full grid, float64: `od_vals[factor, period, Z, Z]` | 11 GB |
| Fractional, kernel | availability masks `avail_od[mode, period, Z, Z]` | 0.6 GB |
| Fractional, kernel | the output OD matrices `out[period, mode, Z, Z]`, float64 | 5 GB (this is the result itself) |

So chunk size never bounded memory: the cycle let chunks pile up, and the compiled path didn't chunk at all.

## What changed

1. **Cycle removed** (`engine.py`): the recursion goes through methods (`_visit`, `_descend`) instead of nested functions. On its own this brings the NumPy micro path from 5.2 GB to 0.55 GB for 1,000 tours, same choices. A test checks that a bound model is freed without the cycle collector.
2. **Origin blocks** (`fused.py`): od factors and od availability are evaluated for a block of origins at a time, reading only those rows of each skim from the store, and only for the periods the block's choosers use. Block size comes from a 64 MB budget (`block_rows()`), or `block=` sets it. Output matrices are filled block by block.
3. **Micro runs use the kernel** (`FusedDestinationMode.simulate`, and `CompiledModel.simulate(engine="auto")`): the kernel computes each chooser's destination probabilities and picks the destination with the chooser's keyed uniform draw, walking zones in the zones table's order and normalising the cumulative sum the way `BoundModel.choose()` does. `engine="auto"` (the default) uses the kernel for a destination model with one mode logsum when the kernel supports the spec, and falls back to NumPy otherwise; `engine="numpy"` forces the reference path. Shadow prices work in both.
4. **Output options** for fractional runs: `run(dtype=np.float32)` halves the OD matrices (each cell is summed in float64 within its block and rounded once), and `run(out_dir=...)` writes them as a skim store (one file per mode and period) and returns memory maps, so the output takes no private memory and opens with `SkimStore` or `export_omx`.
5. `destination_probabilities()` for checks on small runs, and `destination_utilities()` (shadow pricing pass one) now also run by block. Pass one still stores rows x zones utilities, which is inherent to that design (float32 halves it).

Not changed: the NumPy path still expands chooser x zone rows when it is used (`engine="numpy"`, or specs the kernel can't run, such as destination availability or nests deeper than one level).

## Results

Raw lines: `results/baseline.jsonl` (before) and `results/after.jsonl`. Script: `profile_dest.py`.

| Run | Before | After |
|---|---|---|
| Micro, 1,000 work tours, 5,000 zones | 5.2 GB, 38 s (NumPy, chunk 100) | 0.12 GB, 6.4 s |
| Micro, same, cycle fix only (NumPy path) | 5.2 GB | 0.55 GB, 38 s |
| Micro, 10,000 tours | not run (about 6 min on the NumPy path) | 0.13 GB, 10 s |
| Micro, 100,000 tours | not run (about 1 hour) | 0.16 GB, 32 s |
| Fractional, 2,000 segment rows, 2,000 zones | 2.5 GB, 1.7 s | 0.92 GB, 1.8 s (0.75 GB of it is the output) |
| Fractional, 2,000 rows, 5,000 zones, float64 output | 15.5 GB computed; doesn't fit this 15 GB machine | 4.8 GB, 8.9 s (4.7 GB is the output) |
| Same, float32 output | | 2.5 GB, 8.6 s |
| Same, float32 output written to disk | | 0.17 GB, 21 s |

The "before" figure at 5,000 zones is computed from the array sizes; the same formula gives 2.48 GB at 2,000 zones against 2.48 GB measured (2,542 MB).

**Results match:**

- Micro, 1,000 tours at 5,000 zones: all 1,000 destinations identical between the NumPy path, the NumPy path with the cycle fix, and the kernel.
- Destination probabilities, 200 tours x 5,000 zones: largest difference 2.2e-16 (relative 3.6e-15 where p > 1e-6).
- Fractional OD matrices at 2,000 zones: bit-identical to the old kernel (largest difference 0.0).
- Small-fixture tests (8 to 30 zones, `tests/test_dest_memory.py`): identical micro choices for block sizes 1, 3 and automatic, with the zones table in a different order from the skims, and with shadow prices (including a zone with no target); OD matrices identical for block sizes 1, 4, 7 and all origins; float32 and disk output equal to the float64 result rounded once.

A micro draw could only differ if a uniform draw fell within about 1e-15 of a cumulative probability boundary; none did in these runs.

## Scaling

Private memory after the change, approximately:

- **Zone-level values:** one block, about 64 MB whatever the zone count (fewer origins per block as zones grow).
- **Per chooser:** about 100 bytes (segment values, availability, coefficient group, origin, period, draw, choice), so 1M tours is about 0.1 GB on top of the tables themselves.
- **Fractional output:** periods x modes x zones^2 x 4 bytes in float32: 2.5 GB at 5,000 zones, 10 GB at 10,000, 22.5 GB at 15,000. Above about 5,000 zones, write it to disk (`out_dir`).
- **Shadow pricing pass one:** rows x zones x 4 bytes in float32 (unchanged by this work).

Before, the fractional kernel needed (11 x 5 x 8 + 25) x zones^2 bytes before output: 11.6 GB at 5,000 zones, 46 GB at 10,000.

Time: a micro run costs about 6 s at 5,000 zones to read and combine every skim row once, plus about 0.26 ms per tour on 4 cores, so 1M work tours is about 4 to 5 minutes. The NumPy path took about 38 ms per tour.

## Reproduce

```bash
python benchmarks/dest_memory/gen_store.py /tmp/skims5000 5000          # 35 s, 5.6 GB
python benchmarks/dest_memory/profile_dest.py --store /tmp/skims5000 --path stream_micro --tours 1000
python benchmarks/dest_memory/profile_dest.py --store /tmp/skims5000 --path numpy --tours 1000 --chunk 100
python benchmarks/dest_memory/profile_dest.py --store /tmp/skims5000 --path stream --tours 2000 --out mem32
CHOICEGRAPH_ROOT=/path/to/old/checkout python benchmarks/dest_memory/profile_dest.py --store /tmp/skims2000 --path fused --tours 2000
python benchmarks/dest_memory/make_chart.py
```

For quick checks use a small store (`gen_store.py /tmp/skims150 150`): every path runs in well under a second.
