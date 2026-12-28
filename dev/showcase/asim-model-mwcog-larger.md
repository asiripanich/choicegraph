ActivitySim's `prototype_mwcog_full` covers the whole region: 2,790,357 households and 3,722 zones, 9.1 GB to download. A run of 100,000 households took 4 minutes and 2.8 GB of memory, on [this machine](/activitysim-models.md#with-100000-households). 199 of them were left out, since someone in them had nothing to choose.

```console
$ uv run python examples/activitysim/build.py mwcog WORK --larger
$ uv run choicegraph run WORK/mwcog-larger --sample 100000
```
