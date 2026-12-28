ActivitySim's `production_semcog_full` covers the whole region: 1,938,208 households and 28,637 small zones in 2,811 large, 3.6 GB to download. A run of 100,000 households took 39 minutes and 4.3 GB of memory, on [this machine](/activitysim-models.md#with-100000-households).

```console
$ uv run python examples/activitysim/build.py semcog WORK --larger
$ uv run choicegraph run WORK/semcog-larger --sample 100000
```
