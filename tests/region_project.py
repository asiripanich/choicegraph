"""What the tests of examples/mtc/loop-region share: its build.py, loaded as a module, as it is no part of the package."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
    return module


build = load("mtc_region_build", ROOT / "examples" / "mtc" / "loop-region" / "build.py")
