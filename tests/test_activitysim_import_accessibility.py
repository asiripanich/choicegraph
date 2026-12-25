"""accessibility.csv becomes a spec of the accessibility kind that computes what ActivitySim's rows say."""

import numpy as np
import yaml

import choicegraph
from choicegraph.extensions.activitysim.importer.accessibility import import_accessibility
from citydata import copy_city

ROWS = """Description,Target,Expression
#,,auto peak
,_t,"skim_od[('car_time', 'AM')] + skim_do[('car_time', 'IP')]"
decay,_decay,exp(_t * disp)
,parkingAccess,df.parking_cost * _decay
#,,off-peak: the same name again
,_d,skim_od['dist']
,_near,_d <= near
decay,_decay,_near * exp(_d * disp)
,nearParking,df.parking_cost * _decay
"""


def test_each_column_is_the_jobs_times_the_decay_of_its_own_block(tmp_path):
    csv = tmp_path / "accessibility.csv"
    csv.write_text(ROWS)
    spec, skipped, rows, _remarks = import_accessibility(csv, {"disp": -0.1, "near": 5.0}, model="access")
    assert skipped == [] and rows == 7
    assert spec["alternatives"] == ["parkingAccess", "nearParking"]
    assert spec["attributes"]["parkingAccess"] == {
        "jobs_parkingAccess": "dest.parking_cost * exp((od.car_time__AM + do.car_time__IP) * -0.1)"
    }

    proj = tmp_path / "proj"
    copy_city(proj)
    pkg = proj / "packages" / "travel"
    spec["od"]["period"] = "AM"  # the city's skims have no MD period
    (pkg / "models" / "access.yaml").write_text(yaml.dump(spec, sort_keys=False))
    (pkg / "package.yaml").write_text(
        (pkg / "package.yaml")
        .read_text()
        .replace("steps:\n", "steps:\n  - model: models/access.yaml\n    kind: activitysim.accessibility\n", 1)
    )
    cg = choicegraph.open(proj, options={"households": 50})
    cg.run_package("travel")
    zones = cg.view("zones").sort("zone_id")
    skims = cg.world.current_skims()
    pos = skims.positions(zones["zone_id"].to_numpy())

    def m(name, period):
        return np.asarray(skims.matrix(name, period), dtype=float)[np.ix_(pos, pos)]

    cost = zones["parking_cost"].to_numpy().astype(float)
    got = np.exp((m("car_time", "AM") + m("car_time", "IP").T) * -0.1) @ cost
    assert np.allclose(zones["parkingAccess"].to_numpy(), np.log1p(got))
    near = (m("dist", "AM") <= 5.0) * np.exp(m("dist", "AM") * -0.1) @ cost
    assert np.allclose(zones["nearParking"].to_numpy(), np.log1p(near))


def test_a_row_that_cannot_be_read_is_left_out_with_the_reason(tmp_path):
    csv = tmp_path / "accessibility.csv"
    csv.write_text(ROWS + ',size,"pd.cut(df.TOTEMP, bins=BINS, labels=[1, 2])"\n')
    spec, skipped, rows, _remarks = import_accessibility(csv, {"disp": -0.1, "near": 5.0}, model="access")
    assert [target for target, _expr, _why in skipped] == ["size"] and rows == 8
    assert spec["alternatives"] == ["parkingAccess", "nearParking"]


def test_a_row_reads_a_column_that_a_row_before_it_made(tmp_path):
    """ActivitySim gives a later row the column by its name alone; `df.parking_cost` stays the zones' own."""
    csv = tmp_path / "accessibility.csv"
    csv.write_text("Target,Expression\nparking_cost,df.parking_cost * 2\nboth,parking_cost + df.parking_cost\n")
    spec, skipped, _rows, _remarks = import_accessibility(csv, {}, model="access")
    assert skipped == []
    assert spec["attributes"]["both"] == {"jobs_both": "dest.parking_cost * 2 + dest.parking_cost"}
