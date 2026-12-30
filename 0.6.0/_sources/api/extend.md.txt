# Write an extension

An extension imports everything it needs from `choicegraph.extend`. Other modules may change without notice.
[Extensions](../develop/extensions.md) shows how the pieces fit together.

```python
from choicegraph.extend import ChoiceResult, Kind, SpecError, never
```

## Declare a kind or a step

```{eval-rst}
.. autoclass:: choicegraph.extend.Kind
.. autofunction:: choicegraph.extend.never
.. autoclass:: choicegraph.extend.ExtensionStep
```

## Run it

A kind's function gets a [`StepContext`](step.md) and returns a `ChoiceResult`.

```{eval-rst}
.. autoclass:: choicegraph.extend.ChoiceResult
```

## Everything else it holds

```{eval-rst}
.. automodule:: choicegraph.extend
   :no-members:
```
