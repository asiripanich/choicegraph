"""The phases of a run in blocks (core.parallel.blocks), and what a step says of its own part in one."""

from __future__ import annotations

from dataclasses import dataclass

SHARED, BLOCKS, COMBINE, ONCE = 1, 2, 3, 4
PHASES = {
    SHARED: "shared",
    BLOCKS: "blocks",
    COMBINE: "combine",
    ONCE: "once a pass",
}


@dataclass(frozen=True)
class InBlocks:
    """What a step that comes after the shared phase does in a run in blocks."""

    phase: int = BLOCKS  # each block runs it, or it waits for them: COMBINE after them all, ONCE after those of a pass
    why: str = ""  # why it waits, or what is done with what the blocks make
    refused: str = ""  # why it cannot run after the blocks start ("reads x, which ..."); "" when it can
