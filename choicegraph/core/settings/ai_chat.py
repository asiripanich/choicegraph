"""`ai_chat:` of project.yaml: what an AI chat (`choicegraph mcp`) may be told beyond totals.

    ai_chat:
      share_simulated: true      # the household that is open in Explain, where the households are made up by a model (false)
      share_surveys: [survey]    # records of these surveys, each by the name of its folder (none)

It is read from the project's own file each time it is needed, so that a change counts at once. A project that `extends:` this one
does not get it (core.settings.extends), as that one's households can be people who answered a survey. A scenario can't hold it
(core.settings.scenarios), and no tool of the chat writes project.yaml, so an AI can't give itself the permission with one.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..._yaml import read_yaml
from ...errors import ChoicegraphError, SpecError

KEY = "ai_chat"
SIMULATED = "share_simulated"
SURVEYS = "share_surveys"
SHARED = f"{KEY}: {{{SIMULATED}: true}}"  # as a person writes it


@dataclass(frozen=True)
class AiChat:
    simulated: bool = False
    surveys: tuple[str, ...] = ()


def shares_survey(name: str) -> str:
    """What a person writes to share the records of a survey."""
    return f"{KEY}: {{{SURVEYS}: [{name}]}}"


def parse(value: object) -> AiChat:
    """Of `ai_chat:`. Left out, it shares nothing."""
    if value is None:
        return AiChat()
    if not isinstance(value, dict) or set(value) - {SIMULATED, SURVEYS}:
        raise SpecError(f"{KEY}: holds {SIMULATED}: true or false, and {SURVEYS}: a list of names, not {value!r}")
    simulated, surveys = value.get(SIMULATED), value.get(SURVEYS)
    if simulated is not None and not isinstance(simulated, bool):
        raise SpecError(f"{KEY}: {SIMULATED}: {simulated!r} is not true or false")
    if surveys is not None and not (isinstance(surveys, list) and all(isinstance(name, str) for name in surveys)):
        raise SpecError(f"{KEY}: {SURVEYS}: {surveys!r} is not a list of names, such as [survey]")
    return AiChat(bool(simulated), tuple(surveys or ()))


def of(project: Path) -> AiChat:
    """What the project's own project.yaml shares. A file that can't be read shares nothing."""
    try:
        raw = read_yaml(project / "project.yaml", kind="project")
        return parse(raw.get(KEY)) if isinstance(raw, dict) else AiChat()
    except (ChoicegraphError, OSError, ValueError):
        return AiChat()
