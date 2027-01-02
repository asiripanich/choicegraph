"""What the person means by "this" on the open page, in words for an AI chat: what they clicked, and what the pointer rests on.

The tab says the names that the page has for them (static/chat-this.js), never a text that was typed. A page that is of single
places, or of a household that is not shared, has names that the chat is not told: then only that there is something.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

LONG = 120  # characters of a name
HELD = ("results/map", "results/roads", "results/shadow", "results/validation")  # by zones, roads and stations
A_PLACE = re.compile(r"(zone|taz|maz)?\s*\d+", re.IGNORECASE)
WHAT = {"clicked": "They clicked", "rests": "Their pointer rests on"}


def told(this: Mapping[str, Any], at: str, simulated: bool) -> list[str]:
    """this: as OpenTabs.front has it. simulated: whether the household that is open is shared."""
    out, same = [], {k: v for k, v in (this.get("clicked") or {}).items() if k != "ago"}
    for key, says in WHAT.items():
        its = this.get(key)
        if key == "rests" and its and same == {k: v for k, v in its.items() if k != "ago"}:
            continue
        name, column, of = (_plain(its.get(part)) for part in ("name", "column", "of")) if its else ("", "", "")
        if not (name or column):
            continue
        ago = float(its.get("ago") or 0)
        when = f" ({ago:.0f} seconds ago)" if ago >= 5 else ""
        if at in HELD or at == "explain" and not simulated or A_PLACE.fullmatch(name):
            out.append(
                f"{says} something on this page whose name is not told, to protect privacy: ask them what it is{when}."
            )
            continue
        where = [name, f"column {column}" if column else "", f"in {of}" if of and of != name else ""]
        out.append(f"{says}: {', '.join(w for w in where if w)}{when}")
    if out:
        out.append('That is what "this", "that" or "here" means, if they say so: the numbers of it are in the tools.')
    return out


def _plain(said: object) -> str:
    return " ".join(str(said or "").split())[:LONG]
