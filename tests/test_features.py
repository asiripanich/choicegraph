"""docs/features.md says what each way into choicegraph can do: a new command, chat tool, public function or screen goes on it."""

from __future__ import annotations

import argparse
import inspect
import re
from pathlib import Path

import yaml

import choicegraph
from choicegraph.cli import build_parser
from choicegraph.core.project import Project
from choicegraph.core.steps.call_model import ModelCall

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs" / "features.md"
COLUMNS = ["You want to", "Python", "Command line", "App", "AI chat"]

# a screen of the app, as docs/_help.yaml names it (`at:`) -> a row that the app can do there
SCREENS = {
    "start": "Make a project from a starter or an example",
    "project": "Change a constant or a setting",
    "project/data": "Use your own data files",
    "project/tables": "See the tables and their columns",
    "project/constants": "Change a constant or a setting",
    "project/skims": "Use your own data files",
    "project/maps": "Use your own data files",
    "project/simulation": "Choose the seed, cores and memory",
    "project/size": "Choose the households",
    "project/keep": "Change a constant or a setting",
    "project/disk": "Free the disk that runs take",
    "project/log": "See who changed what, and when, and go back",
    "project/ai": "Connect an AI chat",
    "project/files": "See what the project holds",
    "models": "Change a coefficient or a term",
    "models/add": "Reorder the run, or add a step",
    "models/alternatives": "Change a coefficient or a term",
    "models/arrange": "Reorder the run, or add a step",
    "models/attributes": "Change a coefficient or a term",
    "models/availability": "Change a coefficient or a term",
    "models/loop": "Change a constant or a setting",
    "models/nests": "Change a coefficient or a term",
    "models/prepare": "Change a coefficient or a term",
    "models/settings": "Change a constant or a setting",
    "models/table": "Read a model's terms and coefficients",
    "scenarios": "Make a scenario",
    "scenarios/find": "Find the value that meets a goal",
    "run": "Run the model",
    "run/calibrate": "Calibrate to targets",
    "run/estimate": "Estimate from a survey",
    "run/validate": "Validate the base run against data that the calibration did not use",
    "validation": "Validate the base run against data that the calibration did not use",
    "results/validation": "Validate the base run against data that the calibration did not use",
    "calibration": "Calibrate to targets",
    "estimation": "Estimate from a survey",
    "estimation/terms": "Compare specifications",
    "results": "Compare one run with another",
    "results/calibration": "Calibrate to targets",
    "results/could": "See what people could choose",
    "results/gains": "See who gains, and by how much",
    "results/how": "See the time and memory of a run",
    "results/map": "See a change on a map of zones",
    "results/parts": "See the effect of each change",
    "results/shadow": "See whether shadow prices settled, zone by zone",
    "results/roads": "See what roads and lines carry",
    "summary": "Add a summary table of your own",
    "against": "Check it against an ActivitySim run",
    "explain": "Follow a household through its day",
    "explain/model": "Explain a whole model",
}


def rows() -> dict[str, dict[str, str]]:
    """{what the user wants to do: {column: cell}} of the tables with these columns."""
    out: dict[str, dict[str, str]] = {}
    for line in PAGE.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if line.startswith("|") and len(cells) == len(COLUMNS) and cells != COLUMNS and set(cells[0]) != {"-", " "}:
            if cells[0].startswith("---"):
                continue
            assert cells[0] not in out, f"two rows: {cells[0]}"
            out[cells[0]] = dict(zip(COLUMNS[1:], cells[1:], strict=True))
    return out


def named(column: str) -> set[str]:
    """What the ✅ cells of a column name between backticks."""
    return {n for row in rows().values() if row[column].startswith("✅") for n in re.findall(r"`([^`]+)`", row[column])}


def commands(parser: argparse.ArgumentParser, name: str = "") -> set[str]:
    """The commands of choicegraph, "skills list" and the like by both their words."""
    subs = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    if not subs:
        return {name}
    out = {name} if name and not subs[0].required else set()
    return out.union(*(commands(its, f"{name} {sub}".strip()) for a in subs for sub, its in a.choices.items()))


def chat_tools() -> set[str]:
    """The tools of `choicegraph mcp`, read from the file so that this needs no SDK. lines_here is for its map alone."""
    server = (ROOT / "choicegraph" / "chat" / "server.py").read_text(encoding="utf-8")
    return set(re.findall(r"@said\s+(?:@drawn\s+)?def (\w+)", server)) - {"lines_here"}


def public_python() -> set[str]:
    """What `choicegraph` gives, what a Project can do, and what the API reference describes; errors aside."""
    api = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "docs" / "api").glob("*.md"))
    documented = {m.rstrip(".").split(".")[-1] for m in re.findall(r"\.\. auto\w+:: ([\w.]+)", api)}
    methods = {n for n, v in inspect.getmembers(Project) if not n.startswith("_")}
    names = {*choicegraph.__all__, "open", *methods, *documented}
    errors = {n for n in names if isinstance(e := getattr(choicegraph, n, None), type) and issubclass(e, Exception)}
    return names - errors


def test_every_row_has_a_mark_in_every_column_and_a_reason_for_what_is_left_out() -> None:
    table = rows()
    assert len(table) > 40
    wrong = [
        f"{what} / {column}: {cell}"
        for what, row in table.items()
        for column, cell in row.items()
        if not (cell == "○" or re.fullmatch(r"[✅✕] \S.*", cell))
    ]
    assert not wrong


def test_every_command_is_in_the_table() -> None:
    has = commands(build_parser())
    told = {re.split(r" -", n)[0] for n in named("Command line")}
    assert not has - told, "give the command a row in docs/features.md, or add it to one"
    assert not told - has, "docs/features.md names a command that is not there"


def test_every_chat_tool_is_in_the_table() -> None:
    has = chat_tools()
    assert not has - named("AI chat"), "give the tool a row in docs/features.md, or add it to one"
    assert not named("AI chat") - has, "docs/features.md names a chat tool that is not there"


def test_every_public_function_is_in_the_table() -> None:
    has = public_python()
    told = {n.split(".")[-1] for n in named("Python")}
    fits = (ModelCall, choicegraph.Calibration, choicegraph.Estimation)
    assert not has - told, "give it a row in docs/features.md, or add it to one"
    assert not {n for n in told - has if not any(hasattr(c, n) for c in fits)}, (
        "docs/features.md names what is not there"
    )


def test_every_screen_of_the_app_is_in_the_table() -> None:
    topics = yaml.safe_load((ROOT / "docs" / "_help.yaml").read_text(encoding="utf-8"))
    screens = {s for t in topics for s in (t["at"], *t.get("more", []))}
    assert screens == set(SCREENS), "say in SCREENS which row of docs/features.md a new screen is for"
    table = rows()
    assert not [s for s, what in SCREENS.items() if not table.get(what, {}).get("App", "").startswith("✅")]
