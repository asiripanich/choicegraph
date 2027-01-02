"""What `choicegraph compare SCENARIO --parts` prints: the parts of the scenario and the runs that it takes, then a table with a column
for all of them together and one for the share of each (core.change_by_part)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from .change_by_part import CONVENTION, Split, compared
from .compare_printout import lines as table_lines, wrapped
from .compare_results.effect_of_each_change import ALL
from .compare_results.results_screen import Board
from .reporting.colour import mark
from .settings.scenario_parts import TOGETHER, WHOLE


def before(split: Split, there: Mapping[str, Path | None], why: str, again: bool = False) -> list[str]:
    """What stands before the runs: what each part is, and how many runs are still to be made. there, why: `Split.standing`."""
    wide = max(map(len, split.names))
    out = [mark("strong", f"{split.parts.scenario.name}, taken apart into {len(split.names)} parts")]
    out += [f"  {part.name.ljust(wide)}  {mark('quiet', part.says)}" for part in split.parts.parts]
    left = len(there) if again else sum(folder is None for folder in there.values())
    whole = len(there) + 1  # with the base run
    if left:
        out.append(
            f"{whole} runs tell them apart; {whole - left} of them {'is' if whole - left == 1 else 'are'} there, so {left} {'is' if left == 1 else 'are'} made now"
        )
    if why and not again:
        out += wrapped(f"note: {why}, so they are made again")
    return out


def lines(board: Board, base: str, split: Split, segment: str | None = None) -> list[str]:
    """The tables."""
    found = compared(board, base, split, segment)
    first = f"effect of each change: {split.parts.scenario.name} beside {base}"
    if found.segment is not None:
        first += f", for {found.segment.name}"
    head = [mark("strong", first), f"  {WHOLE}: every part at once, and then the share of each part in that"]
    if len(split.names) > ALL:
        head.append(f"  {TOGETHER}: what they do together, and no part has for itself")
    return [*head, *table_lines(found, head=[]), *(mark("quiet", line) for line in wrapped(CONVENTION))]
