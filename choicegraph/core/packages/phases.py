"""The phases of a run in blocks (core.parallel.blocks), and what a step says of its own part in one."""

from __future__ import annotations

from dataclasses import dataclass

SHARED, BLOCKS, COMBINE, ONCE, TOGETHER = 1, 2, 3, 4, 5
PHASES = {
    SHARED: "shared",
    BLOCKS: "blocks",
    TOGETHER: "together",
    COMBINE: "combine",
    ONCE: "once a pass",
}


@dataclass(frozen=True)
class Meets:
    """Why households meet inside a step, so that every one of them has to be there."""

    why: str = ""  # "" when they do not
    summed: bool = False  # processes that each hold a share of the households add up what they meet over (step.team)


@dataclass(frozen=True)
class InBlocks:
    """What a step that comes after the shared phase does in a run in blocks."""

    phase: int = BLOCKS  # each block runs it, or it waits for them: COMBINE after them all, ONCE after those of a pass
    why: str = ""  # why it waits, or what is done with what the blocks make
    refused: str = ""  # why it cannot run after the blocks start ("reads x, which ..."); "" when it can
