# MTC test slice

A slice of ActivitySim's `prototype_mtc` example data, so that CI runs the MTC starter and its demand and supply
loop end to end with no download (`tests/test_mtc_slice.py`, helpers in `tests/mtcdata.py`).

| File | What |
| --- | --- |
| `land_use.csv` | all 25 zones |
| `households.csv`, `persons.csv` | 200 households (a seeded random sample of the example's 5,000) and their 322 people |
| `skims.omx` | the example's 826 skim matrices, float32 (the skim store converts to float32), 3 MB |
| `activitysim_run/` | the tables of an ActivitySim run on these files, as they stood after each of its steps, 0.5 MB, for the tests of `choicegraph compare activitysim` |

Source: ActivitySim (BSD 3-Clause), `activitysim/examples/prototype_mtc/data` of
https://github.com/ActivitySim/activitysim. The licence is in `NOTICE`. Rebuild with
`python tests/data/mtc/make_slice.py DATA_DIR [HOUSEHOLDS]`, where `DATA_DIR` is that folder.

`activitysim_run/` is the `pipeline.parquetpipeline/` of ActivitySim 1.6.0 with `prototype_mtc`'s configs, run in
`benchmarks/activitysim/README.md`'s environment. A `configs/settings.yaml` of its own came before them:

```yaml
inherit_settings: True
households_sample_size: 0
checkpoints: True
checkpoint_format: parquet
multiprocess: False
use_shadow_pricing: False
```

Make it again with (about a minute; numpy 2 has no `NaN`, which ActivitySim 1.6.0 reads):

```bash
python -c "import numpy, sys; numpy.NaN = numpy.nan; from activitysim.cli.main import main; sys.exit(main())" \
  run -c configs -c EXAMPLES/prototype_mtc/configs -d tests/data/mtc -o output
python tests/data/mtc/pack_run.py output/pipeline.parquetpipeline tests/data/mtc/activitysim_run
```

`tests/data/asim_configs/` holds ActivitySim 1.6.0's configs folders of `prototype_mtc`, `prototype_mwcog` and
`prototype_arc` (from its source distribution on PyPI; ARC's 2.4 MB `trip_departure_sample_patterns.csv` and its
`legacy-1.1.3` folder are left out, the importer reads neither), for the importer's tests. Of `prototype_mtc_extended`,
whose configs add to `prototype_mtc`'s, and of `production_semcog` it holds the files that the importer reads, but for two
large tables of trip departure probabilities: `prototype_mtc_extended`'s `trip_scheduling_probs.csv` is left out, so that
`prototype_mtc`'s is read, and `production_semcog`'s is cut to its first 59 rows.
