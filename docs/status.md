# Status

On main in mid-December 2026, every ActivitySim 1.6 model of prototype_mtc runs, matches
ActivitySim statistically, and takes under a third of its time. What is left before the
platform meets its goal is scale: memory per household, the full region end to end, and
several scenarios side by side on one machine.

| Area | State | Where it stands |
| --- | --- | --- |
| Specs and checks | works | YAML specs and CSV coefficients; `lint`, `graph` and `schema` read them without data |
| ActivitySim models | works | every ActivitySim 1.6 step of prototype_mtc, [full parity](performance.md#parity-with-activitysim) on its 5,000 households |
| Compiled kernels | works | every MTC model step computes its utilities in a Numba kernel; `choicegraph compile` builds them ahead of a run |
| Demand and supply loop | works | [AequilibraE road assignment](extensions/aequilibrae.md), shown on the [MTC example](quickstart.md); roads only, no transit |
| Call one model | works | [`cg.model(name)`](models/call.md) computes one model's utilities on a saved run, and again with new coefficients |
| Checkpoints and resume | works | off by default; `--checkpoint`, `--from`, `--resume-after` |
| Choosers with no alternative, or blank utilities | works | the run stops and names the clause or the term; opt-in `skip_failed_households` |
| Skims shared across runs | works | the [skim store](skims.md) keeps one copy in RAM for every run on a machine |
| Memory per household | in progress | about 15 KB per household measured; the next changes aim at about 1.6 KB |
| SANDAG ABM3 | works | every resident model through parking location, and ABM3's trip matrices (it has no summarize step); the whole-sample run is not repeated here |
| Full region end to end | not yet | 2.9 million households has not run to the end since the latest fixes |
| Several scenarios at once | not yet | the `scenarios/` folder is designed, with no runner yet |
| `inputs:` in project.yaml | works | which file fills which table, with Python only as a per-table adapter ([inputs](models/inputs.md#inputs)) |
| `constants.yaml`, targets | not yet | designed |

<details>
<summary>Speed and memory in numbers</summary>

On prototype_mtc's 5,000 households, one thread: see [Performance](performance.md) for
time and memory against ActivitySim and sharrow, and how they were measured.

At full-region scale (MTC, 1,454 zones) memory is the limit. Runs measured on a Mac
before the latest memory changes peaked at 4.0 GB for 100,000 households, 10.4 GB for
500,000 and 17.9 GB for a million, which puts the full 2.9 million near 47 GB. Two
changes since (results trimmed once logged, trip matrices held sparse) cut what a
50,000-household run holds at its end from 2.83 GB to 1.09 GB. `benchmarks/memory/`
measures what a run holds, table by table, and `tests/test_memory_held.py` keeps it from
growing back.

</details>

<details>
<summary>What is being worked on now</summary>

- **Memory:** keep derived columns only while a later step reads them, a copy-free view
  of the tables and a one-state store are done; narrower stored types come next.
- **Trip destination:** a compiled zone sample, the step's largest cost
  (22 s to 15 s at 100,000 households).
- **Next for kernels:** compute the utilities of models with named alternatives, such as mode choice and
  stop frequency, in the utility kernel too.

</details>

<details>
<summary>What a call on one model cannot do yet</summary>

`cg.model(name)` covers plain choices, destination and location models (with shadow
prices), tour frequency, scheduling and vehicle type. It cannot yet call stops, trip
departures, leg departures, participation, allocation, od or CDAP.

</details>

<details>
<summary>Gaps against ActivitySim</summary>

The [coverage page](extensions/activitysim/coverage.md) lists every ActivitySim step and
each known difference.

</details>
