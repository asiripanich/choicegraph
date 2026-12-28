# Engine

For tools that compile and run a spec without a project. Projects do this for you, and an extension imports from [`choicegraph.extend`](extend.md).

This page is internal: it changes without notice. Import these from their modules (`choicegraph.engine`, `choicegraph.evaluator`, `choicegraph.spec`, `choicegraph.spec_files`, `choicegraph.data`, `choicegraph.rng`, `choicegraph.shadow`), not from the top-level `choicegraph`.

```{eval-rst}
.. autofunction:: choicegraph.spec_files.load_spec
.. autofunction:: choicegraph.spec.parse_spec
.. autoclass:: choicegraph.spec.ChoiceModel
.. autofunction:: choicegraph.engine.load_coefficients
.. autofunction:: choicegraph.engine.compile_model
.. autoclass:: choicegraph.engine.CompiledModel
.. autoclass:: choicegraph.engine.BoundModel
.. autoclass:: choicegraph.evaluator.Evaluator
.. autoclass:: choicegraph.rng.RandomStreams
.. autoclass:: choicegraph.shadow.ShadowPrices
```
