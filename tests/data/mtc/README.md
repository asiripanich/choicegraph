# MTC test slice

A slice of ActivitySim's `prototype_mtc` example data, so that CI runs the MTC starter and its demand and supply
loop end to end with no download (`tests/test_mtc_slice.py`, helpers in `tests/mtcdata.py`).

| File | What |
| --- | --- |
| `land_use.csv` | all 25 zones |
| `households.csv`, `persons.csv` | 200 households (a seeded random sample of the example's 5,000) and their 322 people |
| `skims.omx` | the example's 826 skim matrices, float32 (the skim store converts to float32), 3 MB |

Source: ActivitySim (BSD 3-Clause), `activitysim/examples/prototype_mtc/data` of
https://github.com/ActivitySim/activitysim. The licence is in `NOTICE`. Rebuild with
`python tests/data/mtc/make_slice.py DATA_DIR [HOUSEHOLDS]`, where `DATA_DIR` is that folder.

`tests/data/asim_configs/` holds ActivitySim 1.6.0's configs folders of `prototype_mtc`, `prototype_mwcog` and
`prototype_arc` (from its source distribution on PyPI; ARC's 2.4 MB `trip_departure_sample_patterns.csv` and its
`legacy-1.1.3` folder are left out, the importer reads neither), for the importer's tests. Of `prototype_mtc_extended`,
whose configs add to `prototype_mtc`'s, and of `production_semcog` it holds the files that the importer reads, but for two
large tables of trip departure probabilities: `prototype_mtc_extended`'s `trip_scheduling_probs.csv` is left out, so that
`prototype_mtc`'s is read, and `production_semcog`'s is cut to its first 59 rows.
