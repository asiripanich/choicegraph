"""docs/cli.md says that it has every command with its options, so it must."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from choicegraph.cli import build_parser

DOCS = Path(__file__).parent.parent / "docs"


def _commands(parser: argparse.ArgumentParser, name: str = "") -> dict[str, list[str]]:
    """{command: its options}, "compare activitysim" and the like among them."""
    out: dict[str, list[str]] = {name: []} if name else {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub, its in action.choices.items():
                out |= _commands(its, f"{name} {sub}".strip())
        elif name and action.help != argparse.SUPPRESS:
            out[name] += [o for o in action.option_strings if o.startswith("--") and o != "--help"]
    return out


def test_every_command_and_option_is_on_the_command_line_page() -> None:
    page = (DOCS / "cli.md").read_text(encoding="utf-8")
    sections = {m[1]: m[2] for m in re.finditer(r"(?ms)^## (.+?)\n(.*?)(?=^## |\Z)", page)}
    sections["ui"] = (DOCS / "ui.md").read_text(encoding="utf-8")  # has a page of its own
    missing = []
    for command, options in _commands(build_parser()).items():
        if f"| [`{command.split()[0]}" not in page:
            missing.append(command)
        text = sections.get(command) or sections.get(command.split()[0], "")
        missing += [f"{command} {o}" for o in options if not re.search(rf"{o}(?![\w-])", text)]
    assert not missing
