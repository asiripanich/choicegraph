ActivitySim's `prototype_arc_fulton` covers Fulton County, with Atlanta: 415,345 households and 1,296 zones, 600 MB to download. A run of 100,000 households took 82 seconds and 3.9 GB of memory, on [this machine](/activitysim-models.md#with-100000-households).

```console
$ uv run python examples/activitysim/build.py arc WORK --larger
$ uv run choicegraph run WORK/arc-larger --sample 100000
```
