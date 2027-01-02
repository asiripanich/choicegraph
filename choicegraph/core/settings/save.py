"""save: in project.yaml: what a run keeps on disk beside its results.

    save:
      reasons: 1%              # whose reasons the choice log keeps, for `choicegraph explain` (core.choices.reasons)
      checkpoints: all         # checkpoints to carry on from: all, stages, none, or a list of steps (core.saved.checkpoints)
      state: false             # keep the results only: leave out what explain, load and a warm start read
      margin: true             # keep how far ahead of the runner-up each choice came, a column of the choice log
      passes: all              # keep each pass of a loop, to debug it: all, none, [1, 2] or {last: 3} (core.saved.kept_passes)

Every key may be left out: a run then keeps no reasons, no passes and no margin, checkpoints after each stage when scenarios
start from it (core.start_run), and its state: the tables, the choices and the road times its loops wrote. They are nearly all of a run's disk use, so a project that compares many
scenarios can drop them once each run has finished (core.saved.run_state `drop`). What is in outputs/ (tables, summaries,
matrices, the loop's record) and the shadow prices are always kept.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import yaml

from ...errors import SpecError
from ..choices.reasons import NONE, Reasons, parse_reasons
from .options import MARGIN_OPTION, PASSES_OPTION, STATE_OPTION

KEY = "save"
KEYS = ("reasons", "state", "checkpoints", "margin", "passes")
AUTO = "auto"
KEEP = ("all", "latest")  # how many checkpoints are kept


@dataclass(frozen=True)
class Checkpoint:
    """What a run checkpoints: the steps (none, all, stages for the last of each stage, or their names) and how many folders
    are kept. auto, where nobody says: none or stages, by the run (core.start_run)."""

    steps: str | tuple[str, ...] = "none"
    keep: str = "all"

    @property
    def on(self) -> bool:
        return self.steps not in ("none", AUTO)

    @property
    def names(self) -> tuple[str, ...]:
        """The steps it names, as they were written; a word for several names no step."""
        return self.steps if isinstance(self.steps, tuple) else ()


NO_CHECKPOINTS, STAGES = Checkpoint(), Checkpoint("stages")
WORDS = ("all", "stages", "none")


def parse_checkpoints(raw: object, where: str) -> Checkpoint:
    """checkpoints: of save: in project.yaml, or --checkpoint: all, stages, none, a list of steps, or {steps:, keep:}."""
    if raw is None:
        return Checkpoint(AUTO)
    keep = "all"
    if isinstance(raw, dict):
        if set(raw) - {"steps", "keep"}:
            raise SpecError(f"{where} takes steps: and keep:")
        keep = str(raw.get("keep", "all"))
        raw = raw.get("steps", AUTO)
    if keep not in KEEP:
        raise SpecError(f"{where} keep: is {' or '.join(KEEP)}, got {keep!r}")
    if isinstance(raw, str):
        if raw in (*WORDS, AUTO):
            return Checkpoint(raw, keep)
        raw = [s.strip() for s in raw.split(",") if s.strip()]  # the command line's a,b
    if isinstance(raw, list) and raw and all(isinstance(s, str) for s in raw):
        return Checkpoint(tuple(raw), keep)
    raise SpecError(f"{where} is all, stages, none or a list of step names, got {raw!r}")


@dataclass(frozen=True)
class Passes:
    """Which passes of a loop a run keeps: none, all, the numbers listed, or the last `last`."""

    every: bool = False
    numbers: tuple[int, ...] = ()
    last: int | None = None

    @property
    def on(self) -> bool:
        return self.every or bool(self.numbers) or self.last is not None

    def wants(self, k: int) -> bool:
        """Whether pass k is saved as it ends. With last: every one is, and the older ones go."""
        return self.every or self.last is not None or k in self.numbers


def parse_passes(raw: object, where: str) -> Passes:
    """passes: of save: in project.yaml, or --option save.passes=: all, none, a list of passes, or {last: N}."""
    wrong = SpecError(f"{where} is all, none, a list of passes such as [1, 2], or {{last: 3}}, not {raw!r}")
    value = raw
    if isinstance(value, str):  # the command line's
        text = value.strip()
        if text in ("all", "none"):
            return Passes(every=text == "all")
        try:
            value = yaml.safe_load(text if text[:1] in "[{" else f"[{text}]")
        except yaml.YAMLError:
            raise wrong from None
    if value is None:
        return Passes()
    whole = lambda n: isinstance(n, int) and not isinstance(n, bool) and n >= 1
    if whole(value):
        return Passes(numbers=(value,))  # type: ignore[arg-type]  # `whole` says it is an int
    if isinstance(value, list) and value and all(map(whole, value)):
        return Passes(numbers=tuple(sorted(set(value))))
    if isinstance(value, dict) and set(value) == {"last"} and whole(value["last"]):
        return Passes(last=value["last"])
    raise wrong


@dataclass(frozen=True)
class Save:
    reasons: Reasons = NONE  # whose reasons the choice log keeps
    state: bool = True  # keep the world, the choice log and the loops' road times
    checkpoints: Checkpoint = Checkpoint(AUTO)  # the checkpoints written as the run goes
    margin: bool = False  # keep the choice log's margin column, which nothing reads back and which is random digits
    passes: Passes = field(default_factory=Passes)  # the passes of a loop kept whole, to debug it

    def keeps_state(self, option: object) -> bool:
        """Whether a run keeps its state. option: its --option save.state, or None."""
        return self.state if option is None else parse_flag(option, f"--option {STATE_OPTION}")

    def keeps_passes(self, option: object) -> Passes:
        """Which passes of a loop a run keeps. option: its --option save.passes, or None."""
        return self.passes if option is None else parse_passes(option, f"--option {PASSES_OPTION}")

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
        parse_passes(raw.get("passes"), f"{where}: save: passes:"),
    )
    if save.checkpoints.on and not save.state:
        raise SpecError(f"{where}: save: checkpoints need the tables and the choices, so not state: false")
    if save.passes.on and not save.state:
        raise SpecError(f"{where}: save: passes need the tables and the choices, so not state: false")
    return save


def parse_flag(value: object, where: str) -> bool:
    if not isinstance(value, bool):
        raise SpecError(f"{where} is true or false, not {value!r}")
    return value
