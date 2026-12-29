"""A page of a chat app as one text: chat/map.html with the parts of the browser app that it is made of.

A chat app gets a page as one HTML text and lets it fetch nothing, so the modules that the page imports from ui/static stand in it, each as
a function that gives back what the module exports. There is no build step: this is done when the server starts.
"""

from __future__ import annotations

import posixpath
import re
from functools import cache
from importlib.resources import files

HERE = "// THE PARTS OF THE APP"  # in the page: where the modules come, and in its style the sheets
SHEETS = "/* THE SHEETS OF THE APP */"
_IMPORT = re.compile(r'^import\s*\{([^}]*)\}\s*from\s*"([^"]+)";[ \t]*$', re.MULTILINE)
_EXPORT = re.compile(r"^export (?=(?:async )?(?:function|const|let|class)\b)", re.MULTILINE)
_NAMED = re.compile(r"^export (?:async )?(?:function|const|let|class) (\w+)", re.MULTILINE)
_LIST = re.compile(r"export\s*\{([^}]*)\};?\s*$")


@cache
def page(name: str, sheets: tuple[str, ...] = ()) -> str:
    """The page with its modules. sheets: the style sheets of the app that it needs too, whole."""
    text = (files(__package__) / name).read_text(encoding="utf-8")
    script = text[text.index(HERE) :]
    done: dict[str, str] = {}
    for _, path in _IMPORT.findall(script):
        _take(_at("", path), done)
    text = _IMPORT.sub(lambda m: _bound(m[1], _at("", m[2])), text)
    parts = "\n".join(["const modules = {};", *done.values()])
    text = text.replace(HERE, parts, 1)
    return text.replace(SHEETS, "\n".join(_static(sheet) for sheet in sheets), 1)


def _static(path: str) -> str:
    return (files("choicegraph.ui") / "static" / path).read_text(encoding="utf-8")


def _at(module: str, path: str) -> str:
    """The place in ui/static of what a module there imports."""
    return posixpath.normpath(posixpath.join(posixpath.dirname(module), path))


def _take(path: str, done: dict[str, str]) -> None:
    """Put a module, after those that it imports, into `done`."""
    if path in done:
        return
    text = _static(path)
    for _, other in _IMPORT.findall(text):
        _take(_at(path, other), done)
    out = {name: name for name in _NAMED.findall(text)}
    if last := _LIST.search(text):
        out |= {public: own for own, public in _pairs(last[1])}
        text = text[: last.start()]
    text = _EXPORT.sub("", _IMPORT.sub(lambda m: _bound(m[1], _at(path, m[2])), text))
    if left := re.search(r"^(?:import|export)\b.*", text, re.MULTILINE):
        raise ValueError(f"{path} has a line that this file does not know: {left[0][:80]}")
    given = ", ".join(f"{public}: {own}" for public, own in out.items())
    done[path] = f'modules["{path}"] = (() => {{\n{text}\nreturn {{ {given} }};\n}})();'


def _pairs(names: str) -> list[tuple[str, str]]:
    """`a as b, c` as [(a, b), (c, c)]."""
    each = [n.split(" as ") for n in names.split(",") if n.strip()]
    return [(n[0].strip(), n[-1].strip()) for n in each]


def _bound(names: str, path: str) -> str:
    return f'const {{ {", ".join(f"{a}: {b}" for a, b in _pairs(names))} }} = modules["{path}"];'
