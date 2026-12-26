"""The Python files of a project: a package's steps.py, and the adapters that read its data in."""

from __future__ import annotations

import hashlib
import importlib.util
import sys
import threading
from pathlib import Path
from types import ModuleType

# a module is in sys.modules while it runs: nobody else may take it then. Reentrant, as a file may load another
_loading = threading.RLock()


def load_file(path: Path, name: str) -> ModuleType:
    """The module in the file at `path`, imported once for what the file says: after an edit it is another module, so
    that a notebook which edits a step and runs again runs the edit. `name`: how it is called in a traceback."""
    content = path.read_bytes()
    # by file too: two projects with a package of the same name never share a module
    tag = hashlib.sha256(str(path.resolve()).encode() + b"\0" + content).hexdigest()[:10]
    qual = f"choicegraph_own_{name}_{tag}"
    with _loading:
        if qual in sys.modules:
            return sys.modules[qual]
        spec = importlib.util.spec_from_file_location(qual, path)
        assert spec is not None  # the name ends in .py
        module = importlib.util.module_from_spec(spec)
        sys.modules[qual] = module  # before it runs: a dataclass looks its module up
        try:
            # not through __pycache__, which knows a file by the second it was written in
            exec(compile(content, str(path), "exec"), module.__dict__)
        except BaseException:
            del sys.modules[qual]  # not half of it: the next try is made afresh
            raise
        return module
