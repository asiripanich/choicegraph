"""ActivitySim's shadow_pricing.yaml as the `shadow_pricing:` block of a location spec.

The yaml sets one method for all the models that `shadow_pricing_models` lists. The block says the method, the settings
that this method reads and that are not its defaults, and what each zone should attract (`supply:`): the size term for
ctramp and daysim, the columns of land_use that `<selector>_segmentation_targets` names for simulation.
"""

from __future__ import annotations

from . import location, spec as imp
from .configs import Configs, Settings
from .report import Report
from .segments import segment_value
from .translate_expressions import ImportError_

MODELS = {"school": "school_location", "workplace": "workplace_location"}  # ActivitySim's default
_FIT = {"PERCENT_TOLERANCE": 5, "FAIL_THRESHOLD": 10}
# method -> the settings that it reads, with their defaults, which are choicegraph's too
READS: dict[str, dict[str, float]] = {
    "ctramp": {"SIZE_THRESHOLD": 10, **_FIT, "DAMPING_FACTOR": 1},
    "daysim": {"SIZE_THRESHOLD": 10, **_FIT, "DAYSIM_ABSOLUTE_TOLERANCE": 50, "DAYSIM_PERCENT_TOLERANCE": 10},
    "simulation": {"TARGET_THRESHOLD": 20, **_FIT},
}
NAMES = {"DAMPING_FACTOR": "damping"}  # the others are the same in lower case


def settings(cfgs: Configs) -> Settings | None:
    """shadow_pricing.yaml, None for configs that do not use shadow prices."""
    return cfgs.yaml("shadow_pricing") if cfgs.yaml("settings").get("use_shadow_pricing") else None


def _priced(shadow: Settings) -> dict[str, str]:
    """The selector of each model with shadow prices -> its name in ActivitySim."""
    return {str(k): str(v) for k, v in (shadow.get("shadow_pricing_models") or MODELS).items()}


def _method(shadow: Settings) -> str:
    return str(shadow.get("SHADOW_PRICE_METHOD", "ctramp"))


def block(got: imp.Imported, yml: dict, cfgs: Configs) -> dict | None:
    """The `shadow_pricing:` of an imported location spec, None for a model without shadow prices. `got`: the spec after
    location.destination. Raises ImportError_ for settings that the block cannot say."""
    shadow, selector = settings(cfgs), str(yml.get("MODEL_SELECTOR"))
    if shadow is None or selector not in _priced(shadow) or selector not in MODELS:
        return None
    method, column = _method(shadow), yml.get("CHOOSER_SEGMENT_COLUMN_NAME")
    if method not in READS:
        raise ImportError_(f"shadow_pricing.yaml: SHADOW_PRICE_METHOD {method!r} is not one of {sorted(READS)}")
    out: dict = {"method": method, "max_iterations": int(shadow.get("MAX_ITERATIONS", 5))}
    if method != "simulation" and shadow.get("LOAD_SAVED_SHADOW_PRICES", True):
        out["max_iterations_saved"] = int(shadow.get("MAX_ITERATIONS_SAVED", 1))
    for key, default in READS[method].items():
        if (value := shadow.get(key, default)) != default:
            out[NAMES.get(key, key.lower())] = value
    if column:
        out["segment"] = f"chooser.{column}"
    out["supply"] = _targets(shadow, yml, selector) if method == "simulation" else _size(got, method)
    return out


def _targets(shadow: Settings, yml: dict, selector: str) -> str:
    """The column of land_use that holds each segment's target, as an expression over the chooser's segment."""
    key = f"{selector}_segmentation_targets"
    named = {str(k): str(v) for k, v in (shadow.get(key) or {}).items()}
    ids = {str(k): str(v) for k, v in (yml.get("SEGMENT_IDS") or {}).items()}
    if lost := [segment for segment in ids if segment not in named]:
        raise ImportError_(f"shadow_pricing.yaml: {key} has no column for the segment {', '.join(lost)}")
    by_target: dict[str, list] = {}
    for segment, value in ids.items():
        by_target.setdefault(f"dest.{named[segment]}", []).append(segment_value(value))
    return location.per_segment(by_target, yml.get("CHOOSER_SEGMENT_COLUMN_NAME"))


def _size(got: imp.Imported, method: str) -> str:
    """The size term, which is what ctramp and daysim hold each zone's choosers to."""
    size = location.size_of(got)
    if size is None or (method == "ctramp" and f"log(1 + {size})" not in got.yaml["utilities"]):
        raise ImportError_(
            f"shadow_pricing.yaml: the {method} method needs a spec with the size term as log(1 + size), with a "
            "coefficient of 1"
        )
    return size


def notes(cfgs: Configs, written: set[str], report: Report) -> None:
    """What a user should know of the shadow prices of the import. written: the models whose specs have a block."""
    shadow = settings(cfgs)
    if shadow is None:
        return
    method, priced = _method(shadow), _priced(shadow).values()
    if without := [model for model in priced if model not in written]:
        report.notes.append(
            f"settings.yaml has `use_shadow_pricing: True` (method `{method}`), and {', '.join(without)} "
            f"{'run' if len(without) > 1 else 'runs'} without shadow prices until the spec has a `shadow_pricing:` block"
        )
    if not written:
        return
    if method != "simulation" and not shadow.get("SCALE_SIZE_TABLE"):
        report.notes.append(
            f"shadow_pricing.yaml: ActivitySim's `{method}` compares each zone's choosers with its size term as it is, "
            "and only in a run of every household. The import has the size terms scaled to the number of choosers, so "
            "that a sample works too; `scale_targets: false` in a spec's `shadow_pricing:` block compares them as they are"
        )
    if shadow.get("LOAD_SAVED_SHADOW_PRICES", True):
        report.notes.append(
            "shadow_pricing.yaml: ActivitySim starts from the shadow prices saved in its data folder, if there are any. "
            "The import does not read them: "
            + (
                "the `simulation` method always starts afresh"
                if method == "simulation"
                else "the first run starts afresh, and a later one from an earlier run's prices with "
                "`--option shadow_prices=runs/NAME`"
            )
        )
