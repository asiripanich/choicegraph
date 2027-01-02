"""`ai_chat:` of project.yaml: what an AI chat (`choicegraph mcp`) may be told beyond totals.

    ai_chat:
      share_simulated: true    # the household that is open in Explain, where the households are made up by a model (false)

It is read from the project's own file each time it is needed, so that a change counts at once. A project that `extends:` this one
does not get it (core.settings.extends), as that one's households can be people who answered a survey. A scenario can't hold it
(core.settings.scenarios), and no tool of the chat writes project.yaml, so an AI can't give itself the permission with one.
"""

from __future__ import annotations

from pathlib import Path

from ..._yaml import read_yaml
from ...errors import ChoicegraphError, SpecError

KEY = "ai_chat"
SIMULATED = "share_simulated"
SHARED = f"{KEY}: {{{SIMULATED}: true}}"  # as a person writes it


def parse(value: object) -> bool:
    """Whether `ai_chat:` shares the simulated household. Left out: no."""
    if value is None:
        return False
    if not isinstance(value, dict) or set(value) - {SIMULATED}:
        raise SpecError(f"{KEY}: holds {SIMULATED}: true or false, not {value!r}")
    share = value.get(SIMULATED)
    if share is not None and not isinstance(share, bool):
        raise SpecError(f"{KEY}: {SIMULATED}: {share!r} is not true or false")
    return bool(share)


def shares_simulated(project: Path) -> bool:
    """What the project's own project.yaml says. A file that can't be read shares nothing."""
    try:
        raw = read_yaml(project / "project.yaml", kind="project")
        return isinstance(raw, dict) and parse(raw.get(KEY))
    except (ChoicegraphError, OSError, ValueError):
        return False
