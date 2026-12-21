"""YAML reading for the whole package: libyaml's C parser where PyYAML has it.

The C parser builds the same Python objects as ``yaml.safe_load`` about ten times
faster, which matters because a project's lint reads every spec and package file.
"""

from __future__ import annotations

from typing import Any

import yaml

_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def load_yaml(text: str) -> Any:
    """load_yaml(text), with the C parser when it is there."""
    return yaml.load(text, Loader=_Loader)  # noqa: S506 - a safe loader, C or Python


def load_spec_yaml(text: str) -> Any:
    """A model's file without its step: block (the step's settings, which package.yaml's loader reads): what a
    spec's own loader parses."""
    raw = load_yaml(text)
    if isinstance(raw, dict) and "step" in raw:
        raw = {k: v for k, v in raw.items() if k != "step"}
    return raw
