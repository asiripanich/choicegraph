"""Keep the reference pages of the agent skills in step with the docs and the command line.

Each skill in ``choicegraph/skills/<name>/`` is a ``SKILL.md`` written by hand and a ``reference/``
folder that this script writes:

- pages copied from ``docs/`` (the model reference), turned into plain Markdown: Sphinx's
  ``csv-table`` and ``note`` blocks are rewritten, a ``toctree`` is left out, a link to a page that is copied too points at the
  copy, and any other link points at the docs site (https://cg.amarin.dev). A ``literalinclude``
  is replaced by the code it quotes, a ``raw`` html block (a picture) is dropped, and a label
  line such as ``(adapters)=`` is dropped. A page that uses another Sphinx directive or role
  stops the script, so the copy never holds syntax a skill's reader (an agent, with no Sphinx)
  can't read. A section that opens with a "**Planned" note (a feature not built yet) is left out.
- ``commands.md``: the help of every ``choicegraph`` command, from the parser in ``choicegraph.cli``.
  argparse lays out its help a little differently on each Python version, so this page is written
  only on Python 3.11 (the floor, which CI's 3.11 job checks); on a newer Python the script keeps
  the page it finds and checks the rest.

Edit the docs page or the parser, then run this script; never edit a reference page by hand. Run
from anywhere:

    python scripts/update_skills.py          # rewrite the reference pages
    python scripts/update_skills.py --check  # exit 1 if a reference page is stale (tests run this)
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import csv
import io
import os
import posixpath
import re
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
SKILLS = ROOT / "choicegraph" / "skills"
SITE = "https://cg.amarin.dev/stable/"

# skill -> {its reference page: the docs page it is copied from}
PAGES: dict[str, dict[str, str]] = {
    "choicegraph-specs": {
        "spec.md": "models/spec.md",
        "coefficients.md": "models/coefficients.md",
        "prepare.md": "models/prepare.md",
        "shadow-pricing.md": "models/shadow-pricing.md",
    },
    "choicegraph-import-activitysim": {
        "import.md": "import-activitysim.md",
        "import-check.md": "import-check.md",
        "activitysim.md": "extensions/activitysim/index.md",
        "coverage.md": "extensions/activitysim/coverage.md",
        "final-tables.md": "extensions/activitysim/final-tables.md",
        "telework.md": "extensions/activitysim/telework.md",
    },
    "choicegraph-projects": {
        "quickstart.md": "quickstart.md",
        "packages.md": "concepts/packages.md",
        "changing-a-project.md": "concepts/changing-a-project.md",
        "inputs.md": "models/inputs.md",
        "scenarios.md": "scenarios.md",
        "future-years.md": "future-years.md",
        "scenario-reuse.md": "scenario-reuse.md",
        "one-group.md": "one-group.md",
        "other-terms.md": "other-terms.md",
        "new-base.md": "new-base.md",
        "segments.md": "segments.md",
        "how-sure.md": "how-sure.md",
        "find-a-value.md": "find-a-value.md",
        "studies.md": "studies.md",
        "loops.md": "models/loops.md",
        "workers-memory-chunks.md": "workers-memory-chunks.md",
        "run-output.md": "run-output.md",
        "calibration.md": "calibration.md",
        "validation.md": "validation.md",
        "calibration-targets.md": "calibration-targets.md",
        "calibration-counts.md": "calibration-counts.md",
        "calibration-file.md": "calibration-file.md",
        "estimation.md": "estimation.md",
        "estimation-models.md": "estimation-models.md",
        "compare-specifications.md": "compare-specifications.md",
        "explain.md": "explain.md",
        "ui.md": "ui.md",
        "ui-start.md": "ui-start.md",
        "ui-project.md": "ui-project.md",
        "ui-model.md": "ui-model.md",
        "ui-run.md": "ui-run.md",
        "ui-estimate.md": "ui-estimate.md",
        "ui-studies.md": "ui-studies.md",
        "ui-results.md": "ui-results.md",
        "ui-whole-model.md": "ui-whole-model.md",
        "ui-summaries.md": "ui-summaries.md",
        "ui-map.md": "ui-map.md",
        "who-gains.md": "who-gains.md",
        "ui-roads.md": "ui-roads.md",
    },
    "choicegraph-own-step": {
        "write-your-own-step.md": "models/write-your-own-step.md",
        "steps.md": "models/steps.md",
        "summaries.md": "models/summaries.md",
        "extensions.md": "develop/extensions.md",
        "kinds.md": "develop/index.md",
    },
}
# skills that hold commands.md, the help of every command
COMMANDS = ("choicegraph-specs", "choicegraph-import-activitysim", "choicegraph-projects")
# the Python version whose argparse writes commands.md (Python 3.13 and 3.14 changed how help lays out options and usage)
HELP_PYTHON = (3, 11)
LANGUAGES = {".py": "python", ".yaml": "yaml", ".yml": "yaml", ".toml": "toml", ".csv": "csv", ".txt": "text"}

ESCAPES = re.compile(r"\x1b\[[0-9;]*m")  # the colours of a captured output
FENCE = re.compile(r"^(\s*)(```+|~~~+)(.*)$")
LINK = re.compile(r"\]\(([^)\s#]+)(#[^)\s]*)?\)")
ROLE = re.compile(r"(?<!`)\{[a-z:]+\}`")  # a Sphinx role such as {doc}`page`
LABEL = re.compile(r"^\([\w-]+\)=\s*$")  # a Sphinx target such as (adapters)=
ADMONITIONS = ("note", "important")


def _site_url(docs_path: str, anchor: str) -> str:
    """The address of a docs page or picture on the site: models/spec.md -> https://cg.amarin.dev/stable/models/spec.html."""
    if not (DOCS / docs_path).is_file():
        raise SystemExit(f"a docs link points at {docs_path}, which is not a page under docs/")
    if not docs_path.endswith(".md"):  # a picture: Sphinx copies it to _images/ under its own name
        page = "_images/" + posixpath.basename(docs_path)
    elif docs_path == "index.md":
        page = ""
    elif docs_path.endswith("/index.md"):
        page = docs_path.removesuffix("index.md")
    else:
        page = docs_path.removesuffix(".md") + ".html"
    return SITE + page + anchor


def _links(line: str, source: str, copies: dict[str, str]) -> str:
    """Point a relative link at the copy of its page, or at the docs site."""

    def fix(m: re.Match) -> str:
        target, anchor = m.group(1), m.group(2) or ""
        if re.match(r"[a-z][a-z0-9+.-]*:", target):  # https:, mailto:
            return m.group(0)
        docs_path = posixpath.normpath(posixpath.join(posixpath.dirname(source), target))
        if docs_path in copies:
            return f"]({copies[docs_path]}{anchor})"
        return f"]({_site_url(docs_path, anchor)})"

    return LINK.sub(fix, line)


def _quoted(value: str) -> str:
    value = value.strip()
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value


def _literal_include(options: list[str], source: str) -> list[str]:
    """The lines of a fenced code block that quotes a file, as the ``literalinclude`` directive picks them."""
    target = options[0].strip()
    settings = {}
    for option in options[1:]:
        m = re.match(r"^:([\w-]+):\s*(.*)$", option.strip())
        if not m:
            raise SystemExit(f"{source}: cannot read the literalinclude option {option!r}")
        settings[m.group(1)] = _quoted(m.group(2))
    unknown = set(settings) - {"caption", "pyobject", "start-at", "end-before", "language", "class"}
    if unknown:
        raise SystemExit(f"{source}: literalinclude option {sorted(unknown)[0]} has no plain Markdown form")
    path = (DOCS / posixpath.dirname(source) / target).resolve()
    if not path.is_relative_to(ROOT) or not path.is_file():
        raise SystemExit(f"{source}: literalinclude {target} is not a file of the repository")
    text = ESCAPES.sub("", path.read_text(encoding="utf-8"))
    lines = text.splitlines()
    if "pyobject" in settings:
        name = settings["pyobject"]
        found = [
            n
            for n in ast.parse(text).body
            if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and n.name == name
        ]
        if not found:
            raise SystemExit(f"{source}: {target} has no {name} to quote")
        node = found[0]
        first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        lines = lines[first - 1 : node.end_lineno]
    if "start-at" in settings:
        at = next((i for i, line in enumerate(lines) if settings["start-at"] in line), None)
        if at is None:
            raise SystemExit(f"{source}: {target} has no line with {settings['start-at']!r}")
        lines = lines[at:]
    if "end-before" in settings:
        end = next((i for i, line in enumerate(lines) if i > 0 and settings["end-before"] in line), None)
        if end is None:
            raise SystemExit(f"{source}: {target} has no line with {settings['end-before']!r} to stop at")
        lines = lines[:end]
    while lines and not lines[-1].strip():  # blank lines between the quoted part and what follows it
        lines = lines[:-1]
    language = settings.get("language") or LANGUAGES.get(path.suffix, "text")
    caption = [f"`{settings['caption']}`:", ""] if "caption" in settings else []
    return [*caption, f"```{language}", *lines, "```"]


def convert(text: str, source: str, copies: dict[str, str]) -> str:
    """One docs page as plain Markdown. `source` is its path under docs/, `copies` maps the pages copied to their names."""
    out: list[str] = []
    lines = iter(text.splitlines())
    in_fence = False
    in_note = False
    for line in lines:
        fence = FENCE.match(line)
        if in_fence:
            out.append(line)
            in_fence = not (fence and fence.group(2).startswith("`") and not fence.group(3).strip())
            continue
        if fence:
            info = fence.group(3).strip()
            if info == "{csv-table}":  # the table's rows, as a csv block
                for option in lines:  # :header-rows: 1 and the blank line after the options
                    if option.strip() and not option.startswith(":"):
                        rows = [option]
                        break
                else:
                    raise SystemExit(f"{source}: a csv-table with no rows")
                for row in lines:
                    if FENCE.match(row):
                        break
                    rows.append(row)
                body = io.StringIO()
                csv.writer(body, lineterminator="\n").writerows(csv.reader(r.replace("``", "`") for r in rows))
                out += ["```csv", body.getvalue().rstrip("\n").replace("`", ""), "```"]
                continue
            if info == "{raw} html":  # a picture that the docs site draws
                for dropped in lines:
                    if FENCE.match(dropped):
                        break
                continue
            if info.startswith("{literalinclude}"):
                options = [info.removeprefix("{literalinclude}")]
                for option in lines:
                    if FENCE.match(option):
                        break
                    if option.strip():
                        options.append(option)
                out += _literal_include(options, source)
                continue
            if info == "{toctree}":  # navigation of the docs site; a page's own table of links stays
                for skipped in lines:
                    if FENCE.match(skipped):
                        break
                continue
            if info.startswith("{"):
                raise SystemExit(
                    f"{source}: the directive {info} has no plain Markdown form; handle it in update_skills.py"
                )
            in_fence = True
            out.append(line)
            continue
        if LABEL.match(line):
            continue
        note = re.match(r"^:::\{(\w+)\}\s*$", line)
        if note:
            if note.group(1) not in ADMONITIONS:
                raise SystemExit(f"{source}: the directive :::{{{note.group(1)}}} has no plain Markdown form")
            in_note = True
            continue
        if line.strip() == ":::":
            in_note = False
            continue
        if ROLE.search(line):
            raise SystemExit(f"{source}: a Sphinx role in {line!r} has no plain Markdown form")
        line = _links(line, source, copies)
        out.append(f"> {line}".rstrip() if in_note else line)
    return "\n".join(out) + "\n"


def drop_planned(text: str) -> str:
    """Leave out a section (below the title) that opens with a "**Planned" note: a command that does not exist yet must not reach an agent."""
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        heading = re.match(r"^(#{2,6}) ", lines[i])
        if heading:
            rest = [line for line in lines[i + 1 : i + 6] if line.strip()]
            if len(rest) >= 2 and rest[0].startswith(":::{note}") and rest[1].startswith("**Planned"):
                level = len(heading.group(1))
                fenced = False
                i += 1
                while i < len(lines) and (fenced or not re.match(rf"^#{{1,{level}}} ", lines[i])):
                    if FENCE.match(lines[i]):  # a `# comment` in a code block is not a heading
                        fenced = not fenced
                    i += 1
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out) + "\n"


def copied_page(name: str, docs_path: str, copies: dict[str, str]) -> str:
    body = convert(drop_planned((DOCS / docs_path).read_text(encoding="utf-8")), docs_path, copies)
    note = f"<!-- Copied from docs/{docs_path} by scripts/update_skills.py. Edit that page, not this copy. -->"
    return f"{note}\n\n{body}"


@contextlib.contextmanager
def _columns(width: int) -> Iterator[None]:
    """argparse wraps its help at $COLUMNS: pin it, so the pages do not depend on the terminal."""
    saved = os.environ.get("COLUMNS")
    os.environ["COLUMNS"] = str(width)
    try:
        yield
    finally:
        if saved is None:
            del os.environ["COLUMNS"]
        else:
            os.environ["COLUMNS"] = saved


def commands_page() -> str:
    """The help of every command, each under a heading of its full name."""
    sys.path.insert(0, str(ROOT))
    from choicegraph.cli import build_parser

    sections: list[str] = []

    def walk(parser: argparse.ArgumentParser, depth: int) -> None:
        sections.append(f"{'#' * depth} {parser.prog}\n\n```text\n{parser.format_help().rstrip()}\n```\n")
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for child in action.choices.values():
                    walk(child, depth + 1)

    with _columns(100):
        walk(build_parser(), 2)
    head = (
        "<!-- Generated from the parser in choicegraph/cli.py by scripts/update_skills.py. Do not edit. -->\n\n"
        "# choicegraph commands\n\n"
        "Each command with its options, as `choicegraph COMMAND --help` prints them.\n\n"
    )
    return head + "\n".join(sections)


def expected() -> dict[Path, str]:
    """Every reference page the skills should hold, by path."""
    pages: dict[Path, str] = {}
    for skill, copied in PAGES.items():
        copies = {docs_path: name for name, docs_path in copied.items()}
        for name, docs_path in copied.items():
            pages[SKILLS / skill / "reference" / name] = copied_page(name, docs_path, copies)
    if sys.version_info[:2] == HELP_PYTHON:
        commands = commands_page()
    else:  # keep the page written on HELP_PYTHON; the copies must still match it
        first = SKILLS / COMMANDS[0] / "reference" / "commands.md"
        commands = first.read_text(encoding="utf-8") if first.is_file() else commands_page()
    for skill in COMMANDS:
        pages[SKILLS / skill / "reference" / "commands.md"] = commands
    return pages


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail if a reference page is stale instead of rewriting it")
    args = ap.parse_args(argv)
    pages = expected()
    stale = [p for p, text in pages.items() if not p.is_file() or p.read_text(encoding="utf-8") != text]
    extra = [p for skill in PAGES for p in (SKILLS / skill / "reference").glob("*") if p not in pages]
    if args.check:
        for p in stale + extra:
            print(
                f"{p.relative_to(ROOT)} is stale: run python scripts/update_skills.py and commit the result",
                file=sys.stderr,
            )
        return 1 if stale or extra else 0
    for p in stale:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(pages[p], encoding="utf-8", newline="\n")
    for p in extra:
        p.unlink()
    if stale or extra:
        print(f"updated {len(stale)} reference page(s), removed {len(extra)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
