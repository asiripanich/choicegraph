"""Convert an ActivitySim spec CSV and its coefficients into a choicegraph spec + CSV.

    python benchmarks/activitysim/scripts/asim_spec.py SPEC.csv COEFFICIENTS.csv \
        --model cdap_indiv --unit persons --out DIR \
        --name auto_ownership=household.auto_ownership --name auPkTotal=orig.auPkTotal \
        --od orig=chooser.home_zone_id --constants MODEL.yaml

Plain column names become chooser.<column> unless --name maps them (to household.,
orig., alt. ...). --constants reads CONSTANTS from an ActivitySim model yaml. Each row
becomes one term, and its cells one row of the coefficients CSV. Rows the
importer cannot convert are printed, so they can be written by hand. The importer
itself is choicegraph/extensions/activitysim/importer/spec.py (unavailable cells, templates,
nests) and translate_expressions.py beside it (expressions).
"""

from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from choicegraph.extensions.activitysim.importer import spec as imp
from choicegraph.extensions.activitysim.importer.coefficients import Coefficients
from choicegraph.extensions.activitysim.importer.models_folder import ModelsFolder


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
    o = a.parse_args(argv)
    consts = (yaml.safe_load(Path(o.constants).read_text()) or {}).get("CONSTANTS", {}) if o.constants else {}
    names = dict(n.split("=", 1) for n in o.name)
    od = dict(n.split("=", 1) for n in o.od) or None
    got = imp.import_spec(
        imp.read_spec(o.spec),
        Coefficients.read(o.coefficients),
        model=o.model,
        unit=o.unit,
        constants=consts,
        names=names,
        od=od,
        header=o.header or f"from ActivitySim's {Path(o.spec).name}",
    )
    folder = ModelsFolder()
    folder.add_spec(got)
    folder.write(Path(o.out))
    print(f"{Path(o.out) / o.model}.yaml: {got.rows} rows, {len(got.skipped)} skipped")
    for label, expr, why in got.skipped:
        print(f"  skipped {label}: {expr}  ({why})")


if __name__ == "__main__":
    main()
