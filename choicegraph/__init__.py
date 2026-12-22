"""choicegraph: a travel demand and supply model system, written as YAML specs and CSV coefficients."""

from importlib.metadata import PackageNotFoundError as _NotInstalled
from importlib.metadata import version as _version

try:
    __version__ = _version("choicegraph")
except _NotInstalled:  # run from a source tree that is not installed
    __version__ = "0.0.0+unknown"

from . import _cache  # noqa: F401  first: it points Numba at its cache before any kernel is defined
from .data import DataError
from .skimstore import SkimStore, convert_omx, export_omx
from .spec import SpecError
from .core.store import World
from .core.log import ChoiceLog
from .core.launch import RunResult, run
from .core.project import Project, load, open, resume  # noqa: A004  cg = choicegraph.open(folder)

__all__ = [
    "DataError",
    "SpecError",
    "SkimStore",
    "convert_omx",
    "export_omx",
    "World",
    "ChoiceLog",
    "Project",
    "RunResult",
    "open",
    "load",
    "resume",
    "run",
]
