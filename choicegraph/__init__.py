"""choicegraph: a travel demand and supply model system, written as YAML specs and CSV coefficients."""

from importlib.metadata import PackageNotFoundError as _NotInstalled
from importlib.metadata import version as _version

try:
    __version__ = _version("choicegraph")
except _NotInstalled:  # run from a source tree that is not installed
    __version__ = "0.0.0+unknown"

from .kernels import cache as _cache  # noqa: F401  first: it points Numba at its cache before any kernel is defined
from .errors import ChoicegraphError, DataError, SpecError
from .omx import convert_omx, export_omx
from .skimstore import SkimStore
from .core.world.store import World
from .core.world.log import ChoiceLog
from .core.launch import NotRun, RunResult, run
from .core.project import Project, load, resume
from .core.project import open as open  # noqa: A004  not in __all__: `import *` would replace Python's own

__all__ = [
    "ChoicegraphError",
    "DataError",
    "NotRun",
    "SpecError",
    "SkimStore",
    "convert_omx",
    "export_omx",
    "World",
    "ChoiceLog",
    "Project",
    "RunResult",
    "load",
    "resume",
    "run",
]
