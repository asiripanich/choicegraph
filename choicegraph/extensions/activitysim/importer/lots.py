"""ActivitySim's park and ride: the choice of a lot (park_and_ride_lot_choice) and the mode choices that go through it.

ActivitySim says it in two yamls. park_and_ride_lot_choice.yaml has the choice, the rules of who chooses a lot, and what
happens at a full one; tour_mode_choice.yaml says whether the logsums and the at-work subtours have lots. Here

- the lot's spec chooses among the zones, each the via zone (`od: {via: alt}`); its `filter:` and `availability:` have
  the rules of who chooses and what a lot is;
- the tour mode choice goes through the tour's lot (`od: {via: chooser.pnr_zone}`), draws one for each destination in a
  logsum (`logsum_via:`), and has the capacity of the lots in its `with: {pnr: ...}`;
- the at-work subtours choose with the same spec, in a step of their own.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from . import spec as imp
from .configs import Configs, Settings
from .translator import ImportError_, Translator

if TYPE_CHECKING:
    from .model import Planned

MODEL = "park_and_ride_lot_choice"
AT_WORK = {"use": f"activitysim.atwork_{MODEL}", "spec": f"models/{MODEL}.yaml"}
SCREEN = "park_and_ride_destinations"  # the step and spec that find the zones with transit from a lot
ACCESS = "park_and_ride_access"  # ... and the zones column it writes
FULL = "pnr_lot_full"  # ActivitySim's column of the lots: 1 while tours choose again and the lot is full
ZONE, LINK = "pnr_zone_id", "pnr_zone"  # a tour's lot, in ActivitySim and here
_CAPACITY = {  # the settings of the lots' capacity -> those of `pnr:`, with the defaults of both
    "MAX_ITERATIONS": ("max_iterations", 5),
    "ACCEPTED_TOLERANCE": ("tolerance", 0.95),
    "RESAMPLE_STRATEGY": ("resample", "latest"),
}


def chosen(models: Sequence[Planned]) -> Settings | None:
    """The settings of the lot choice, None for a project without one."""
    return next((planned.yml for planned in models if planned.model == MODEL), None)


# ---- the mode choice through the lot
def through(over: dict, mode: Settings, lots: Settings) -> tuple[dict, dict]:
    """What wiring.yaml says of the tour mode choice, with the tour's lot in it, and the step's `with:`."""
    wired = over["mode"]
    flags = {f"has:{ZONE}": True, f"reindex:land_use:df.{ZONE}": "via", f"reindex:land_use:{ZONE}": "via"}
    lot = {ZONE: f"chooser.{LINK}"}
    wired = {
        **wired,
        "names": {**wired.get("names", {}), **lot},
        "flags": {**wired.get("flags", {}), **flags},
        "od": {**wired["od"], "via": f"chooser.{LINK}"},
    }
    spec = dict(over.get("spec") or {})
    if mode.get("include_pnr_for_logsums"):
        spec["logsum_via"] = f"{MODEL}.yaml"
    return {**over, "names": {**(over.get("names") or {}), **lot}, "mode": wired, "spec": spec}, _capacity(lots)


def _capacity(lots: Settings) -> dict:
    """`with:` of the mode choice whose tours at full lots choose again (ITERATE_WITH_TOUR_MODE_CHOICE)."""
    if not lots.get("ITERATE_WITH_TOUR_MODE_CHOICE") or lots.get("MAX_ITERATIONS", 5) <= 0:
        return {}
    if not (modes := lots.get("PARK_AND_RIDE_MODES")):
        raise ImportError_(
            f"{MODEL}.yaml: ITERATE_WITH_TOUR_MODE_CHOICE needs PARK_AND_RIDE_MODES, for ActivitySim too"
        )
    given = {name: lots.get(key, default) for key, (name, default) in _CAPACITY.items()}
    usual = dict(_CAPACITY.values())
    more = {name: value for name, value in given.items() if value != usual[name]}
    return {"pnr": {"modes": list(modes), "spaces": lots["LANDUSE_PNR_SPACES_COLUMN"], "full": FULL, **more}}


# ---- the choice of a lot
class Lots:
    """The parts of the lot choice that its spec's rows do not say, or say of two tables at once.

    ActivitySim puts a row of the tours beside a row of the lots, which are rows of land_use. A column that both have is
    the lot's, and the tour's is then called `<column>_chooser`."""

    def __init__(self, yml: Settings, cfgs: Configs, zones: Sequence[str]):
        self.yml, self.cfgs, self.zones = yml, cfgs, zones
        self.spaces = str(yml["LANDUSE_PNR_SPACES_COLUMN"])
        if self.spaces not in zones:
            raise ImportError_(f"land_use has no column {self.spaces}, its LANDUSE_PNR_SPACES_COLUMN")

    def names(self, names: Mapping[str, str]) -> dict[str, str]:
        """What the spec's plain names read: names, the ones of the tour, with those of the lot over them."""
        both = {f"{column}_chooser": names.get(column, f"chooser.{column}") for column in self.zones}
        lot = {column: f"alt.{column}" for column in (*self.zones, FULL)}
        return {**names, **both, **lot, ZONE: "alt.zone_id"}

    def renamed(self, attributes: dict[str, str]) -> dict[str, str]:
        """The attributes of a tour, those with the name of a lot's column under their other name."""
        for column in [name for name in attributes if name in self.zones]:
            name = re.compile(rf"(?<![\w.]){column}\b")
            attributes = {
                f"{column}_chooser" if made == column else made: name.sub(f"{column}_chooser", text)
                for made, text in attributes.items()
            }
        return attributes

    def of_lots(self, constants: dict, kinds: dict[str, str]) -> tuple[str, imp.Preprocessed]:
        """The alts_preprocessor's file, and its rows as attributes of a lot."""
        pre, files = self.cfgs.preprocessor(self.yml.get("alts_preprocessor"))
        translator = Translator(
            constants,
            {ZONE: "alt.zone_id"},
            default_ns="alt",
            flags={f"reindex:land_use:df.{ZONE}": "alt", **{f"has:{column}": True for column in self.zones}},
            kinds=kinds,
            on_table=True,
        )
        return pre, imp.import_preprocessor([row for rows in files for row in rows], translator)

    def filter(self, translator: Translator) -> str:
        """Which tours choose a lot: those to a zone that a lot has transit to, and CHOOSER_FILTER_EXPR."""
        tests = []
        if column := self.yml.get("LANDUSE_COL_FOR_PNR_ELIGIBLE_DEST"):
            tests.append(f"dest.{column}")
        elif self.yml.get("TRANSIT_SKIMS_FOR_ELIGIBILITY") is not None:
            tests.append(f"dest.{ACCESS} > 0")
        if given := self.yml.get("CHOOSER_FILTER_EXPR"):
            tree = translator.translate(str(given))
            tests += [ast.unparse(test) for test in (tree.values if _is_and(tree) else [tree])]
        return " and ".join(f"({test})" if " or " in test else test for test in tests)

    def screen(self) -> dict[str, Any] | None:
        """The spec that finds the zones with transit from a lot (TRANSIT_SKIMS_FOR_ELIGIBILITY): log(1 + the number of
        lots that have some)."""
        skims = self.yml.get("TRANSIT_SKIMS_FOR_ELIGIBILITY")
        if self.yml.get("LANDUSE_COL_FOR_PNR_ELIGIBLE_DEST") or skims is None:
            return None
        some = " or ".join(f"do.{skim} > 0" for skim in skims) or "False"
        return {
            "model": SCREEN,
            "type": "mnl",
            "unit": "zones",
            "od": {"orig": "chooser.zone_id", "period": "MD"},
            "alternatives": [ACCESS],
            "utilities": [f"where(dest.{self.spaces} > 0 and ({some}), 1, 0)"],
        }

    def spec(self, filter_: str) -> dict[str, Any]:
        """What the lot choice's spec has beside the rows."""
        out: dict[str, Any] = {"filter": filter_} if filter_ else {}
        out["alternatives_from"] = "zones"
        out["availability"] = {"lot": f"alt.{self.spaces} > 0"}
        if self.yml.get("ALLOW_ZERO_PROBS"):
            out["allow_zero_probs"] = True
        return out


def _is_and(tree: ast.expr) -> bool:
    return isinstance(tree, ast.BoolOp) and isinstance(tree.op, ast.And)
