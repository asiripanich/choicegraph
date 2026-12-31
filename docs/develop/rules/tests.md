# Writing tests

Read this before you write or move a test.

Tests read the small test city in `tests/data/city` (`copy_city`, and `copy_loop` for a demand and supply loop, in
`tests/citydata.py`), never `examples/` and never a download. The MTC starter and `examples/mtc/loop`'s loop are run whole on a checked-in slice
of prototype_mtc (`tests/data/mtc`, helpers in `tests/mtcdata.py`, `tests/test_mtc_slice.py`), and the importer tests read ActivitySim's configs in
`tests/data/asim_configs`. `tests/data/asim_estimation` is the survey, cut small, on which two models are fitted beside ActivitySim's published estimates. The benchmark tier reads `CHOICEGRAPH_BENCH_DATA`.

A test that needs a tiny project of its own writes it with `write_project` (`tests/projects.py`); one that several test files run is a module
`tests/<name>_project.py`, and `citydata.add_step` puts one more step in a copy of the city. No test module imports another
(`tests/test_layout.py`): what two of them share is in a helper module (`citydata.py`, `blockdata.py`, `toy_models.py`, `kerneldata.py` for the
compiled kernels) or a fixture of `tests/conftest.py`.

What takes long to make and many tests only read is made once for all of them: `starter_run` (the MTC starter run on the slice),
`imported_example` (one of ActivitySim's configs, imported), or `once(name, make)` for another. Copy it to change it. On Linux the processes of a run in blocks
are forked in the tests, from one that has imported choicegraph (`tests/forked.py`), and a user's are spawned: a test that is about how they start takes the
fixture `spawned`.

Slow tests of one file that share a module fixture which runs a whole model are marked `xdist_group` with one name: one core runs them all, and makes it once.
