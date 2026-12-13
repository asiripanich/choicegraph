"""Convert an ActivitySim spec CSV and its coefficients into a choicegraph spec + CSV.

    python benchmarks/activitysim/scripts/asim_spec.py SPEC.csv COEFFICIENTS.csv \
        --model cdap_indiv --unit persons --out DIR \
        --name auto_ownership=household.auto_ownership --name auPkTotal=orig.auPkTotal \
        --od orig=chooser.home_zone_id --constants MODEL.yaml

Plain column names become chooser.<column> unless --name maps them (to household.,
orig., alt. ...). --constants reads CONSTANTS from an ActivitySim model yaml. A row
that gives several alternatives coefficients of their own becomes one `utilities: all:`
term with an `[alt]` coefficient (--no-share keeps it in each alternative). Rows the
importer cannot convert are printed, so they can be written by hand. The importer
itself is examples/activitysim_mtc/asim_mtc/importer.py (expression translation,
unavailable cells, templates, nests).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "examples" / "activitysim_mtc"))
from asim_mtc import importer as imp  # noqa: E402


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("spec")
    a.add_argument("coefficients")
    a.add_argument("--model", required=True)
    a.add_argument("--unit", required=True)
    a.add_argument("--out", required=True)
    a.add_argument("--name", action="append", default=[], help="column=ns.column")
    a.add_argument("--od", action="append", default=[], help="orig=chooser.home_zone_id, period=MD ...")
    a.add_argument("--constants", help="ActivitySim model yaml whose CONSTANTS to inline")
    a.add_argument("--header", default="")
    a.add_argument(
        "--no-share",
        action="store_true",
        help="keep every row in each alternative's utility (default: rows that give alternatives "
        "coefficients of their own become utilities: all: terms)",
    )
    o = a.parse_args(argv)
    consts = (yaml.safe_load(Path(o.constants).read_text()) or {}).get("CONSTANTS", {}) if o.constants else {}
    names = dict(n.split("=", 1) for n in o.name)
    od = dict(n.split("=", 1) for n in o.od) or None
    got = imp.import_spec(
        o.spec,
        imp.read_coefficients(o.coefficients),
        model=o.model,
        unit=o.unit,
        constants=consts,
        names=names,
        od=od,
        header=o.header or f"from ActivitySim's {Path(o.spec).name}",
        share=not o.no_share,
    )
    path = got.write(o.out)
    text = path.read_text()
    if text.startswith("'# ': "):  # the importer's header key, as a plain comment
        path.write_text("# " + text[len("'# ': ") :])
    print(f"{path}: {got.rows} rows, {len(got.skipped)} skipped")
    for label, expr, why in got.skipped:
        print(f"  skipped {label}: {expr}  ({why})")


if __name__ == "__main__":
    main()
