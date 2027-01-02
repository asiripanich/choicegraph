"""What an extension imports: the one supported place for code that adds a kind of model step or a `use:` step.

    from choicegraph.extend import ChoiceResult, Kind, SpecError, never

The other modules of choicegraph may change without notice. The shipped extensions and the example
(`examples/own_code/cg_av`) import from here alone, and a test keeps it so: a name an extension needs that is
missing here is added here.

Settled: `Kind`, `never`, `ExtensionStep`, `StepContext`, `ChoiceResult`, `SpecError`, `DataError`, `RandomStreams` and
`ShadowPrices`. The other names serve the shipped extensions first, and change with them.

- Declare: `Kind`, `never`, `ExtensionStep`, `Library` (a Python package that a step needs), `SpecError` (the project's
  files are wrong), `DataError` (its data is), `Declarations` (the tables, links and packages of the project, which a check of settings is given).
- Run a step: `StepContext`, `OdMatrices` (what `step.matrices` gives), `ChoiceResult`, `METHOD`, `TAP`, `combine`,
  `extension_model`, `Layout` (a run's folder, or the save of a block of one).
- Draw: `RandomStreams`, `StepStream`, `alt_keys`, `error_terms`, `pick`, `pick_counts`, `pick_with_errors`.
- Compute utilities in a way of its own: `compile_model`, `CompiledModel`, `Evaluator`, `DataContext`, `check_bind`,
  `as_coef_table`, `logsumexp`, `softmax`, `apply_numpy`, `row_chunks`, `WORKING_COPIES`, `KEY_ROWS`, `SAMPLE_KEY`, `widen`.
- Read a spec format of its own (`SPEC_TYPES`): `ExtensionModel`, `ChoiceModel`, `load_spec`, `named_file` (a file the spec
  names, from the package's folders), `read_spec_yaml` (a model's file without the step's settings), `read_yaml`, and the schema pieces `obj`, `described`, `STR`, `INT`, `BOOL`.
- Find rows by key: `positions`, and `key_text` and `key_texts` (a value and a column as the text that codes are compared by).
- Be fitted to a survey where the members of a group choose together: `Party`, `LeftOut`, `NOT_OBSERVED`, `TOO_LARGE`,
  `MOST`, and `blank_keys` (the members a model has no utilities for).
- Be called alone where a choice is part of a larger one (`Kind.again`): `BoundModel`, `Larger`.
- Meet a target or a capacity: `ShadowPrices`, `ShadowTargets`, `Solve`, and the module `expected`; `KeptLogsums` hands the
  logsums of one round of choices on to the next.
- Write files: the module `outputs`, and `write_omx`.
- Say what a misspelt name was probably meant to be: `near`.
"""

from ._closest_name import near
from ._yaml import read_spec_yaml, read_yaml
from .blank_keys import blank_keys
from .compact_columns import widen
from .core.choices import expected_shadow_prices as expected
from .core.choices.choice import METHOD, TAP, ChoiceResult, combine
from .core.choices.chunks import WORKING_COPIES, row_chunks
from .core.choices.entity_shadow_prices import Solve
from .core.choices.joint_choosers import MOST, NOT_OBSERVED, TOO_LARGE, LeftOut, Party
from .core.choices.models import ExtensionModel
from .core.choices.shadow_targets import ShadowTargets
from .core.packages.declarations import Declarations
from .core.packages.extensions import ExtensionStep, Kind, Library, extension_model, never
from .core.steps import outputs
from .core.steps.step_context import StepContext
from .core.tables.matrices import OdMatrices
from .core.world.run_folder_layout import Layout
from .core.world.run_tables import KEY_ROWS
from .data import DataContext, key_text, key_texts, positions
from .engine import (
    SAMPLE_KEY,
    BoundModel,
    CompiledModel,
    Larger,
    as_coef_table,
    check_bind,
    compile_model,
    logsumexp,
    softmax,
)
from .errors import DataError, SpecError
from .expression_values import Evaluator
from .expressions import apply_numpy
from .kept_logsums import KeptLogsums
from .omx import write_omx
from .random_draws import RandomStreams, StepStream, alt_keys, error_terms, pick, pick_counts, pick_with_errors
from .schema import BOOL, INT, STR, described, obj
from .shadow_prices import ShadowPrices
from .spec import ChoiceModel
from .spec_files import load_spec, named_file

__all__ = [
    "BOOL",
    "BoundModel",
    "INT",
    "KEY_ROWS",
    "Larger",
    "METHOD",
    "SAMPLE_KEY",
    "STR",
    "WORKING_COPIES",
    "ChoiceModel",
    "ChoiceResult",
    "CompiledModel",
    "DataContext",
    "DataError",
    "Declarations",
    "Evaluator",
    "ExtensionModel",
    "ExtensionStep",
    "KeptLogsums",
    "Kind",
    "Layout",
    "LeftOut",
    "Library",
    "MOST",
    "NOT_OBSERVED",
    "OdMatrices",
    "Party",
    "RandomStreams",
    "ShadowPrices",
    "ShadowTargets",
    "Solve",
    "SpecError",
    "StepContext",
    "StepStream",
    "TAP",
    "TOO_LARGE",
    "alt_keys",
    "apply_numpy",
    "blank_keys",
    "as_coef_table",
    "check_bind",
    "combine",
    "compile_model",
    "described",
    "error_terms",
    "expected",
    "extension_model",
    "key_text",
    "key_texts",
    "load_spec",
    "read_spec_yaml",
    "read_yaml",
    "logsumexp",
    "named_file",
    "near",
    "never",
    "obj",
    "outputs",
    "pick",
    "pick_counts",
    "pick_with_errors",
    "positions",
    "row_chunks",
    "softmax",
    "widen",
    "write_omx",
]
