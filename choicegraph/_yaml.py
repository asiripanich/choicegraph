"""YAML reading for the whole package: libyaml's C parser where PyYAML has it.

The C parser builds the same Python objects as ``yaml.safe_load`` about ten times
faster, which matters because a project's lint reads every spec and package file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

NOT_YAML = "not valid YAML:"
_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def load_yaml(text: str) -> Any:
    """yaml.safe_load(text), with the C parser when it is there."""
    return yaml.load(text, Loader=_Loader)  # noqa: S506 - a safe loader, C or Python


def read_yaml(path: str | Path, text: str | None = None) -> Any:
    """What a YAML file holds. A file that is not valid YAML is a SpecError of one line, `file:line: not valid YAML:
    what is wrong there`. text: the file's content, when it is read already."""
    path = Path(path)
    try:
        return load_yaml(path.read_text() if text is None else text)
    except yaml.YAMLError as exc:
        from .spec import SpecError  # here, as spec reads YAML too
        from .yaml_lines import shown

        mark = getattr(exc, "problem_mark", None)
        line = mark.line + 1 if mark is not None else None
        what = getattr(exc, "problem", None) or str(exc).splitlines()[0]
        error = SpecError(f"{shown(path)}{f':{line}' if line else ''}: {NOT_YAML} {what}")
        error.file, error.line = str(path), line  # type: ignore[attr-defined]
        raise error from None
