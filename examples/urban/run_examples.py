"""The four examples of the plan, on the synthetic city in this folder.

    python examples/urban/run_examples.py

1. Package declaration: three packages declare entities and links on one core;
   `choicegraph lint` checks them without data.
2. Firm location choice with capacity: firms[relocating] choose buildings,
   floorspace is the capacity and rents clear it (balance: price).
3. A yearly loop 2026-2040: demography, land use, travel, in the run order of
   project.yaml; travel publishes accessibility that the others read next year.
4. Asking the choice log why: firms that chose zone 412 (the CBD) in 2031.

The same run from the command line:

    choicegraph lint    examples/urban
    choicegraph graph   examples/urban -o urban.html
    choicegraph run     examples/urban --out runs/urban
    choicegraph explain runs/urban firm_location --year 2031 --where chosen_zone=412
"""
import time
from pathlib import Path

import polars as pl

import choicegraph
from choicegraph.core.graph import describe

HERE = Path(__file__).parent

# ---- 1. package declaration -------------------------------------------------
g = describe(HERE)
print("1. packages:", ", ".join(g.packages), "| lint problems:", len(g.problems))
print("   entities:", ", ".join(n.label for n in g.nodes.values() if n.kind == "entity"))
print("   run order:", g.run_order)

# ---- 3. the yearly loop (it includes example 2 every year) ------------------
t = time.perf_counter()
cg = choicegraph.open(HERE)
cg.simulate()                       # base: travel in 2025; then 2026-2040 demography -> landuse -> travel
print(f"3. ran 2025-2040 in {time.perf_counter() - t:.1f} s; {cg.log.frame.height:,} choices in the log")

# ---- 2. firm location with capacity, as of 2031 ------------------------------
res = cg.results[(2031, "firm_location")]
rep = res.capacity.report(res.alt_ids).filter(pl.col("price_change") > 0.5).sort("price_change", descending=True)
print(f"2. firm_location 2031: {len(res.keys)} firms moved; rents balanced in {res.capacity.iterations} rounds; "
      f"{rep.height} buildings were bid up, the most by {rep['price_change'][0]:.0f}")

# ---- 4. why firms chose the CBD ----------------------------------------------
print("4.", cg.log.where(model="firm_location", year=2031, chosen_zone=412).explain())

# the outputs other tools expect are views of the log
print(cg.log.where(model="tour_mode", year=2040).shares())
