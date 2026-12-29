ActivitySim's `placeholder_psrc_seattle` covers Seattle: 336,725 households and 8,400 small zones in 781 large, 355 MB to download. A run of 100,000 households took 63 seconds and 2.7 GB of memory, on [this machine](/activitysim-models.md#with-100000-households).

```console
$ uv run python examples/activitysim/build.py psrc WORK --larger
$ uv run choicegraph run WORK/psrc-larger --sample 100000
```
