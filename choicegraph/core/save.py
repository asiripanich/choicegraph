"""save: in project.yaml: what a run keeps on disk beside its results.

    save:
      reasons: 1%              # whose reasons the choice log keeps, for `choicegraph explain` (core.reasons)
      checkpoints: all         # checkpoints to carry on from: all, none, or a list of steps (core.checkpoints)
      state: false             # leave out the tables and the choices, which explain and resume read

Every key may be left out: a run then keeps no reasons and no checkpoints, and keeps its state. The world and the
choice log (the state) are most of a run's disk use, so a project that compares many scenarios can drop them.
Summaries, matrices, the loop's record and shadow prices are always kept.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..errors import SpecError
from .checkpoints import Checkpoint
from .checkpoints import parse as parse_checkpoints
from .options import STATE_OPTION
from .reasons import NONE, Reasons, parse_reasons

KEY = "save"
KEYS = ("reasons", "state", "checkpoints")


@dataclass(frozen=True)
class Save:
    reasons: Reasons = NONE  # whose reasons the choice log keeps
    state: bool = True  # keep the world and the choice log
    checkpoints: Checkpoint = field(default_factory=Checkpoint)  # the checkpoints written as the run goes

    def keeps_state(self, option: object) -> bool:
        """Whether a run keeps its state. option: its --option save.state, or None."""
        return self.state if option is None else parse_state(option, f"--option {STATE_OPTION}")


def parse(raw: object, where: str) -> Save:
    """save: of project.yaml."""
    if raw is None:
        return Save()
    if not isinstance(raw, dict) or set(raw) - set(KEYS):
        extra = f", not {', '.join(sorted(map(str, set(raw) - set(KEYS))))}" if isinstance(raw, dict) else ""
        raise SpecError(f"{where}: save: takes {', '.join(f'{k}:' for k in KEYS)}{extra}")
    save = Save(
        parse_reasons(raw.get("reasons"), f"{where}: save"),
        parse_state(raw.get("state", True), f"{where}: save: state:"),
        parse_checkpoints(raw.get("checkpoints"), f"{where}: save: checkpoints:"),
    )
    if save.checkpoints.on and not save.state:
        raise SpecError(f"{where}: save: checkpoints need the tables and the choices, so not state: false")
    return save


def parse_state(value: object, where: str) -> bool:
    if not isinstance(value, bool):
        raise SpecError(f"{where} is true or false, not {value!r}")
    return value
