"""choicegraph: a travel demand and supply model system, written as YAML specs and CSV coefficients."""

from importlib.metadata import PackageNotFoundError as _NotInstalled, version as _version

try:
    __version__ = _version("choicegraph")
except _NotInstalled:  # run from a source tree that is not installed
    __version__ = "0.0.0+unknown"

from .kernels import cache as _cache  # noqa: F401  first: it points Numba at its cache before any kernel is defined

# isort: split
from .core.calibration_run import CalibrationResult
from .core.compare_runs import RunComparison, compare
from .core.estimation_run import EstimationResult
from .core.project import (
    Project,
    load,
    open as open,  # not in __all__: `import *` would replace Python's own
    resume,
)
from .core.start_run import NotRun, RunResult, run
from .core.study import StudyResult, load_study, study
from .core.world.choice_log import ChoiceLog
from .core.world.run_tables import World
from .errors import ChoicegraphError, DataError, SpecError
from .fitting import Calibration, Estimation
from .omx import convert_omx, export_omx
from .skimstore import SkimStore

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
    "RunComparison",
    "RunResult",
    "Calibration",
    "CalibrationResult",
    "Estimation",
    "EstimationResult",
    "StudyResult",
    "compare",
    "load",
    "load_study",
    "resume",
    "run",
    "study",
]
