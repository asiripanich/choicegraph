"""choicegraph: a travel demand and supply model system, written as YAML specs and CSV coefficients."""

from importlib.metadata import PackageNotFoundError as _NotInstalled
from importlib.metadata import version as _version

try:
    __version__ = _version("choicegraph")
except _NotInstalled:  # run from a source tree that is not installed
    __version__ = "0.0.0+unknown"

from . import _cache  # noqa: F401  first: it points Numba at its cache before any kernel is defined
from .data import DataContext, DataError, Skims
from .engine import BoundModel, CompiledModel, compile_model, load_coefficients
from .shadow import ShadowPrices
from .skimstore import SkimStore, SkimStoreWriter, convert_omx, export_omx
from .rng import RandomStreams
from .spec import ChoiceModel, SpecError, load_spec, parse_spec

__all__ = [
    "DataContext",
    "DataError",
    "Skims",
    "BoundModel",
    "CompiledModel",
    "compile_model",
    "load_coefficients",
    "RandomStreams",
    "ChoiceModel",
    "SpecError",
    "load_spec",
    "parse_spec",
    "ShadowPrices",
    "SkimStore",
    "SkimStoreWriter",
    "convert_omx",
    "export_omx",
    "World",
    "ChoiceLog",
    "Project",
    "open",
    "load",
    "resume",
]

from .core.store import World  # general core: dated entities and links
from .core.log import ChoiceLog
from .core.project import Project, load, open, resume  # noqa: A004  cg = choicegraph.open(folder)
