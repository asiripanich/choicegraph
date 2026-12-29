ActivitySim's `prototype_mtc_sf` covers San Francisco: 412,758 households and 190 zones, 77 MB to download. A run of 100,000 households took 34 seconds and 2.4 GB of memory, on [this machine](/activitysim-models.md#with-100000-households).

```console
$ uv run python examples/activitysim/build.py mtc WORK --larger
$ uv run choicegraph run WORK/mtc-larger --sample 100000
```
