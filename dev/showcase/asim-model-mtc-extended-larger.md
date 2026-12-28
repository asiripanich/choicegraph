ActivitySim's `prototype_mtc_sf` covers San Francisco: 412,758 households and 190 zones, 77 MB to download. A run of 100,000 households took 52 seconds and 2.7 GB of memory, on [this machine](/activitysim-models.md#with-100000-households).

```console
$ uv run python examples/activitysim/build.py mtc-extended WORK --larger
$ uv run choicegraph run WORK/mtc-extended-larger --sample 100000
```
