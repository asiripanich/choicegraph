"""Whom the page of the results counts: everyone, a segment of the project, or the group that the person set there.

What the AI chat says of low incomes has to stand beside a page of low incomes, so open_app can narrow the page as the tools narrow
their numbers (results.told), and an answer says when the open page shows something else.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, urlencode

from ..core.settings import segments
from ..errors import ChoicegraphError, SpecError
from . import app_pages, privacy_limits

if TYPE_CHECKING:
    from ..ui.project_view import Workspace

EVERYONE = "everyone"
COUNTED = (
    "",
    "could",
    "gains",
    "parts",
    "map",
)  # the looks with "Who and what to count" (`counts` in ui/static/results.js)


def query(place: str) -> dict[str, str]:
    return dict(parse_qsl(place.partition("?")[2]))


def filters(place: str) -> dict[str, str]:
    """table -> the rows that an address of the results counts."""
    return {k[2:]: v for k, v in query(place).items() if k.startswith("f.") and v.strip()}


def named(ws: "Workspace", kept: Mapping[str, str]) -> str:
    """The segment that has just these filters, "" where none does."""
    have = segments.read(ws._loaded().decl.chain)
    return next((name for name, its in have.items() if its.filters == kept), "")


def words(ws: "Workspace", kept: Mapping[str, str]) -> str:
    """Whom they leave, for the chat: in the words of the filters only where a group of the chat could go by them."""
    if not kept:
        return EVERYONE
    try:
        privacy_limits.columns(ws._loaded().declarations, "on the page", segments.Segment("page", dict(kept)))
    except ChoicegraphError:
        return "a group that the chat is not told of, to protect privacy"
    its = " and ".join(f"{table}: {text}" for table, text in kept.items())
    return f"the segment {name} ({its})" if (name := named(ws, kept)) else its


def narrowed(ws: "Workspace", place: str, segment: str, before: str) -> tuple[str, str]:
    """An address of the results that counts a segment, and that in words. segment: everyone, or "" for what the page before it
    counts, whose address `before` is."""
    asked = query(place)
    counts = place.startswith("#results?") and asked.get("show", "") in COUNTED
    if not counts:
        if segment and segment.casefold() != EVERYONE:
            raise SpecError("that page is of everyone, and no segment narrows it: leave segment out")
        return place, ""
    have = segments.read(ws._loaded().decl.chain)
    if segment in have:
        kept = dict(have[segment].filters)
    elif segment.casefold() == EVERYONE:
        kept = {}
    elif segment:
        raise SpecError(f"no segment {segment!r}: {', '.join([EVERYONE, *have])}")
    else:
        kept = filters(before) if before.startswith("results?") else {}
    if not kept:
        return place, ""
    still = "" if segment else "still "
    hint = "" if segment else f" (segment {EVERYONE} shows all)"
    address = "#results?" + urlencode({**asked, **{f"f.{table}": text for table, text in kept.items()}})
    return address, f", {still}counting {words(ws, kept)}{hint}"


def other(ws: "Workspace", place: str, page: str, run: str, base: str, table: str, segment: str) -> str:
    """What the open page of the results shows that an answer is not of, "" where the two are of the same.
    page: the one that shows such an answer, by its name in app_pages; base: the run that it stands beside, or the run itself."""
    asked, kept = query(place), filters(place)
    have = segments.read(ws._loaded().decl.chain)
    out, show, now = [], app_pages.VIEWS[page][1], asked.get("show", "")
    if now != show:
        out.append("another view")
    if run not in (asked.get("base", ""), *asked.get("runs", "").split(",")):
        out.append("another run")
    elif asked.get("base", "") != base:
        out.append(f"beside {asked.get('base', '')}, not {base}")
    if asked.get("open", "") not in ("", table):
        out.append("another table" if table else "one table alone")
    if kept != (have[segment].filters if segment in have else {}):
        out.append(words(ws, kept))
    return " and ".join(out)
