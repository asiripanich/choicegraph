# Calibrate and estimate

`choicegraph.calibrate` and `choicegraph.estimate` do what [`choicegraph calibrate`](../calibration.md) and
[`choicegraph estimate`](../estimation.md) do, and return what they found as tables, for a notebook or a script of your own.
They read the same files of the project: `calibrations/NAME/calibration.yaml` and `estimations/NAME/estimation.yaml`.

```python
import choicegraph as cg

done = cg.calibrate("myregion", "work_modes", sample=5000)
done.met  # True when every target row is inside its tolerance
done.targets  # each target row, before and after
done.coefficients  # each coefficient that moved, before and after

cg.run("myregion", scenario=done.scenario, sample=5000)  # try it
done.accept()  # keep it: this changes the project's own files
```

**Nothing of the project changes until you call `accept()`.** Until then the new coefficients are a
[scenario](../scenarios.md), which a new calibration of that name replaces.

An estimation goes the same way:

```python
fit = cg.estimate("myregion", "modes")
fit.coefficients  # value, standard error and t of each, and why one was held
fit.fits  # the log-likelihood before and after
fit.shares  # each alternative: observed, before and fitted

cg.estimate("myregion", "modes", specification="no_nest")  # another way to write the model
cg.compare_specifications("myregion", "modes")  # which one fits better
```

| To | Call |
| --- | --- |
| open a result again, without running | `cg.load_calibration("myregion/runs/work_modes")`, `cg.load_estimation("myregion/runs/modes")` |
| open the calibrated run, with its tables and choices | `done.load()` |
| carry on with a calibration that was stopped | `cg.calibrate("myregion", "work_modes", resume=True)` |

A calibration that misses some targets, or a fit that did not settle, is a result and no error: look at `done.met`, `done.reason` and
`fit.settled`. A mistake in the files raises `NotRun` before anything starts.

The tables are [Polars](https://pola.rs) data frames. `.to_pandas()` makes one for pandas.

```{eval-rst}
.. autofunction:: choicegraph.calibrate
.. autoclass:: choicegraph.CalibrationResult()
   :members:
   :exclude-members: folder, seconds
.. autofunction:: choicegraph.load_calibration
.. autofunction:: choicegraph.estimate
.. autoclass:: choicegraph.EstimationResult()
   :members:
   :exclude-members: folder, seconds
.. autofunction:: choicegraph.load_estimation
.. autofunction:: choicegraph.compare_specifications
```
