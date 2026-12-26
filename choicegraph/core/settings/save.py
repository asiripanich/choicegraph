"""save: in project.yaml: what a run keeps on disk beside its results.

    save:
      reasons: 1%              # whose reasons the choice log keeps, for `choicegraph explain` (core.choices.reasons)
      checkpoints: all         # checkpoints to carry on from: all, none, or a list of steps (core.saved.checkpoints)
      state: false             # keep the results only: leave out what explain, load and a warm start read
      margin: true             # keep how far ahead of the runner-up each choice came, a column of the choice log

Every key may be left out: a run then keeps no reasons, no checkpoints and no margin, and keeps its state: the tables, the
choices and the road times its loops wrote. They are nearly all of a run's disk use, so a project that compares many
scenarios can drop them once each run has finished (core.saved.state `drop`). What is in outputs/ (tables, summaries,
matrices, the loop's record) and the shadow prices are always kept.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ...errors import SpecError
from ..choices.reasons import NONE, Reasons, parse_reasons
from .options import MARGIN_OPTION, STATE_OPTION

KEY = "save"
KEYS = ("reasons", "state", "checkpoints", "margin")
KEEP = ("all", "latest")  # how many checkpoints are kept


@dataclass(frozen=True)
class Checkpoint:
    """What a run checkpoints: the steps (none, all, or their names) and how many folders are kept."""

    steps: str | tuple[str, ...] = "none"
    keep: str = "all"

    @property
    def on(self) -> bool:
        return self.steps != "none"

    @property
    def names(self) -> tuple[str, ...]:
        """The steps it names, as they were written; all and none name no step."""
        return self.steps if isinstance(self.steps, tuple) else ()


def parse_checkpoints(raw: object, where: str) -> Checkpoint:
    """checkpoints: of save: in project.yaml, or --checkpoint: all, none, a list of steps, or {steps:, keep:}."""
    if raw is None:
        return Checkpoint()
    keep = "all"
    if isinstance(raw, dict):
        if set(raw) - {"steps", "keep"}:
            raise SpecError(f"{where} takes steps: and keep:")
        keep = str(raw.get("keep", "all"))
        raw = raw.get("steps", "none")
    if keep not in KEEP:
        raise SpecError(f"{where} keep: is {' or '.join(KEEP)}, got {keep!r}")
    if isinstance(raw, str):
        if raw in ("all", "none"):
            return Checkpoint(raw, keep)
        raw = [s.strip() for s in raw.split(",") if s.strip()]  # the command line's a,b
    if isinstance(raw, list) and raw and all(isinstance(s, str) for s in raw):
        return Checkpoint(tuple(raw), keep)
    raise SpecError(f"{where} is all, none or a list of step names, got {raw!r}")


@dataclass(frozen=True)
class Save:
    reasons: Reasons = NONE  # whose reasons the choice log keeps
    state: bool = True  # keep the world, the choice log and the loops' road times
    checkpoints: Checkpoint = field(default_factory=Checkpoint)  # the checkpoints written as the run goes
    margin: bool = False  # keep the choice log's margin column, which nothing reads back and which is random digits

    def keeps_state(self, option: object) -> bool:
        """Whether a run keeps its state. option: its --option save.state, or None."""
        return self.state if option is None else parse_flag(option, f"--option {STATE_OPTION}")

    def keeps_margin(self, option: object) -> bool:
        """Whether the choice log keeps the margins. option: the run's --option save.margin, or None."""
        return self.margin if option is None else parse_flag(option, f"--option {MARGIN_OPTION}")


def parse(raw: object, where: str) -> Save:
    """save: of project.yaml."""
    if raw is None:
        return Save()
    if not isinstance(raw, dict) or set(raw) - set(KEYS):
        extra = f", not {', '.join(sorted(map(str, set(raw) - set(KEYS))))}" if isinstance(raw, dict) else ""
        raise SpecError(f"{where}: save: takes {', '.join(f'{k}:' for k in KEYS)}{extra}")
    save = Save(
        parse_reasons(raw.get("reasons"), f"{where}: save"),
        parse_flag(raw.get("state", True), f"{where}: save: state:"),
        parse_checkpoints(raw.get("checkpoints"), f"{where}: save: checkpoints:"),
        parse_flag(raw.get("margin", False), f"{where}: save: margin:"),
    )
    if save.checkpoints.on and not save.state:
        raise SpecError(f"{where}: save: checkpoints need the tables and the choices, so not state: false")
    return save


def parse_flag(value: object, where: str) -> bool:
    if not isinstance(value, bool):
        raise SpecError(f"{where} is true or false, not {value!r}")
    return value
