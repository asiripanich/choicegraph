"""ARC's spec rows through the importer's expression translator (ActivitySim 1.6.0's prototype_arc).

The configs come from the source distribution on PyPI (or the folder in $ACTIVITYSIM_PROTOTYPE_ARC_CONFIGS);
a machine that cannot reach it skips these tests. ARC writes its fixed-period skim lookups as
od_skims[('SOV_FREE_DISTANCE', 'MD')], which the importer reads as od.SOV_FREE_DISTANCE__MD."""

import io
import json
import os
import tarfile
import tempfile
import urllib.request
from collections import Counter
from pathlib import Path

import polars as pl
import pytest
import yaml

from choicegraph.extensions.activitysim.importer import spec as imp

pytestmark = pytest.mark.slow

VERSION = "1.6.0"
NOT_SPECS = (
    "annotate",
    "preprocessor",
    "write_trip",
)  # annotate and preprocessor files are read by the annotate translator
# what is still refused: accessibility.csv is a python-defined model, and size_terms.get is trip_destination's
NOT_YET = {"accessibility.csv", "trip_destination.csv", "trip_destination_sample.csv"}


def _configs() -> Path:
    if os.environ.get("ACTIVITYSIM_PROTOTYPE_ARC_CONFIGS"):
        return Path(os.environ["ACTIVITYSIM_PROTOTYPE_ARC_CONFIGS"])
    folder = Path(tempfile.gettempdir()) / f"choicegraph-activitysim-{VERSION}"
    configs = folder / "activitysim/examples/prototype_arc/configs"
    if configs.exists():
        return configs
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/activitysim/{VERSION}/json", timeout=30) as r:
            url = next(f["url"] for f in json.load(r)["urls"] if f["packagetype"] == "sdist")
        with urllib.request.urlopen(url, timeout=120) as r:
            data = r.read()
    except Exception as exc:  # no network, or PyPI changed
        pytest.skip(f"ActivitySim {VERSION} source not reachable: {exc}")
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        prefix = f"activitysim-{VERSION}/activitysim/examples/prototype_arc/configs/"
        members = [m for m in tar.getmembers() if m.name.startswith(prefix) and m.isfile()]
        for m in members:
            target = folder / "activitysim/examples/prototype_arc/configs" / m.name[len(prefix) :]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(m).read())  # type: ignore[union-attr]
    return configs


def _rows(configs: Path):
    constants: dict = {}
    for y in configs.glob("*.yaml"):
        try:
            constants.update((yaml.safe_load(y.read_text()) or {}).get("CONSTANTS") or {})
        except (yaml.YAMLError, AttributeError):
            continue
    for f in sorted(configs.glob("*.csv")):
        if any(k in f.name for k in NOT_SPECS):
            continue
        df = pl.read_csv(f, infer_schema=False, comment_prefix=None, truncate_ragged_lines=True)
        df = df.rename({c: c.strip() for c in df.columns})
        if "Expression" not in df.columns:
            continue
        for r in df.iter_rows(named=True):
            e = (r.get("Expression") or "").strip()
            if e and not e.startswith("#") and not (r.get(df.columns[0]) or "").strip().startswith("#"):
                yield f.name, e, constants


def test_every_spec_row_of_arc_translates_except_what_is_listed():
    refused: Counter = Counter()
    fixed = 0
    for name, expr, constants in _rows(_configs()):
        try:
            tree = imp.translate(expr, constants, {}, {}, "chooser", {}, ())
        except (imp.ImportError_, SyntaxError, KeyError):
            refused[name] += 1
            continue
        import ast

        fixed += "__" in ast.unparse(tree) and any(w in ast.unparse(tree) for w in ("od.", "do.", "dp.", "ov.", "vd."))
    assert set(refused) <= NOT_YET, dict(refused)
    assert fixed > 250  # the fixed-period lookups: 283 rows in ARC


def test_arc_trip_scheduling_choice_and_trip_departure_choice_are_imported(tmp_path):
    from choicegraph.extensions.activitysim.importer.project import import_project

    out = tmp_path / "arc"
    import_project([_configs()], out)
    models = out / "packages/activitysim/models"
    for name in ("trip_scheduling_choice", "trip_departure_choice"):
        assert "not_imported" not in yaml.safe_load((models / f"{name}.yaml").read_text())
    scheduling = yaml.safe_load((models / "trip_scheduling_choice.yaml").read_text())
    assert scheduling["alternatives_from"] == "schedule_alts"
    assert "main_leg" in scheduling["attributes"]
    alts = pl.read_csv(models / "trip_scheduling_choice_alternatives.csv")
    assert alts.height == 48 * 49 // 2  # every pair of periods out and back that fits ARC's longest tour (47)
    departure = yaml.safe_load((models / "trip_departure_choice.yaml").read_text())
    assert departure["alternatives_from"] == {"grid": {"stop_time_duration": "0..47"}}
    assert departure["keys"]["direction"]["values"] == ["out", "in"]
    # the MTC starter's trip_departure_choice.csv is ARC's spec, written by hand: the same numbers
    starter = Path(__file__).parents[1] / "choicegraph/extensions/activitysim/projects/mtc/packages/activitysim/models"
    assert _by_coefficient(models / "trip_departure_choice.csv") == _by_coefficient(
        starter / "trip_departure_choice.csv"
    )


def _by_coefficient(path: Path) -> list:
    """(out, in) of each coefficient, whatever it is called; the -999 row, which the import made an availability, is left out."""
    table = pl.read_csv(path).filter(pl.col("value") > -999)
    wide = table.pivot(on="index", index="name", values="value")
    return sorted((round(a, 9), round(b, 9)) for a, b in zip(wide["out"], wide["in"], strict=True))
