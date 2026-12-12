"""Reference prototype of a layered discrete choice API for the STM refactor."""

from .data import Column, DataContext, DataError, DerivedRegistry, Schema, Skims
from .engine import BoundModel, CompiledModel, compile_model, load_coefficients, od_matrices
from .pipeline import DestinationResult, ShadowPriceResult, apply_shadow_prices, run_destination, solve_shadow_prices
from .shadow import ShadowPrices
from .skimstore import SkimStore, SkimStoreWriter, convert_omx, export_omx
from .rng import RandomStreams
from .spec import ChoiceModel, SpecError, load_spec, parse_spec

__all__ = [
    "Column",
    "DataContext",
    "DataError",
    "DerivedRegistry",
    "Schema",
    "Skims",
    "BoundModel",
    "CompiledModel",
    "compile_model",
    "load_coefficients",
    "od_matrices",
    "RandomStreams",
    "ChoiceModel",
    "SpecError",
    "load_spec",
    "parse_spec",
    "ShadowPrices",
    "ShadowPriceResult",
    "DestinationResult",
    "solve_shadow_prices",
    "apply_shadow_prices",
    "run_destination",
    "SkimStore",
    "SkimStoreWriter",
    "convert_omx",
    "export_omx",
    "World",
    "ChoiceLog",
    "Project",
    "open",
    "load",
]

from .core.store import World  # noqa: E402  general core: dated entities and links
from .core.log import ChoiceLog  # noqa: E402
from .core.project import Project, load, open  # noqa: E402,A004  cg = choicegraph.open(folder)
