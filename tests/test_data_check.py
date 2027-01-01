"""`choicegraph check --data`: the tables as a run checks them, and the values of the skims, with no model run."""

import numpy as np
import polars as pl

from choicegraph.cli import main as cli
from choicegraph.core.world import skim_checks
from choicegraph.skimstore import SkimStack, SkimStore, SkimStoreWriter
from choicegraph.twozone import SmallZones, SmallZonesWriter, TwoZoneSkims

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [area]}
  households:
    key: household_id
    attrs: {income: {type: float, min: 0}, size: }
    links: {home_zone_id: {to: zones}}
"""
STEPS = """package: base
steps:
  - python: steps.use
    reads: [households.income, households.size, zones.area]
    writes: [households.income]
    skims: [time, cost]
"""


def write(folder, name, frame):
    pl.DataFrame(frame).write_csv(folder / f"{name}.csv")


def project(root, zones=(1, 2, 3), households=(), times=None):
    package = root / "packages" / "base"
    package.mkdir(parents=True)
    (package / "entities.yaml").write_text(ENTITIES, encoding="utf-8")
    (package / "package.yaml").write_text(STEPS, encoding="utf-8")
    (package / "steps.py").write_text("def use(step):\n    raise AssertionError('no model runs')\n", encoding="utf-8")
    (root / "project.yaml").write_text(
        "run: [base]\nsample: 1\nskims: skims\ninputs:\n  zones: {file: zones}\n  households: {file: households}\n",
        encoding="utf-8",
    )
    inputs = root / "inputs"
    inputs.mkdir()
    write(inputs, "zones", {"zone_id": list(zones), "area": [1.0] * len(zones)})
    homes = {"household_id": [1, 2, 3], "income": [1.0, 2.0, 3.0], "size": [1, 2, 3], "home_zone_id": [1, 2, 3]}
    write(inputs, "households", {**homes, **dict(households)})
    with SkimStoreWriter(inputs / "skims", [1, 2, 3]) as w:
        for period in ("AM", "PM"):
            w.add("time", period, np.full((3, 3), 5.0) if times is None else times)
        w.add("cost", None, np.full((3, 3), 1.0))
        w.add("unused", None, np.full((3, 3), np.nan))  # no step reads it
    return str(root)


def check(root, capsys, *flags):
    code = cli(["check", root, "--data", *flags])
    return code, capsys.readouterr().out


def test_good_data_passes_and_every_household_is_looked_at(tmp_path, capsys):
    root = project(tmp_path)
    code, out = check(root, capsys)
    assert code == 0, out
    assert "3 households" in out and "no problems in the data" in out  # not the 1 of sample:
    assert "households: 1 column that models read has no type: or codes:" in out and "size" in out
    assert "warning" not in out
    assert not (tmp_path / "runs").exists()
    assert "1 households" in check(root, capsys, "--sample", "1")[1]


def test_everything_that_is_wrong_is_in_one_report(tmp_path, capsys):
    times = np.full((3, 3), 5.0)
    times[0, 1], times[1, 2], times[2, 0] = -5.0, np.nan, np.inf
    root = project(
        tmp_path,
        zones=(1, 2, 3, 9),
        households={"household_id": [1, 2, 2], "income": [np.inf, -1.0, 2.0], "home_zone_id": [1, 2, 7]},
        times=times,
    )
    code, out = check(root, capsys)
    assert code == 1, out
    for line in (
        "households: 1 row with a household_id that a row before has, e.g. household_id 2",
        "households.income: 1 row with an infinite value, e.g. household_id 1",
        "households.income: 1 row below 0, e.g. household_id 2",
        "zones: 1 zone has no skims, e.g. zone_id 9; the skims have 3 zones",
        "skim time: 2 NaN values in AM, PM, e.g. from zone 2 to zone 3 in AM",
        "skim time: 2 infinite values in AM, PM, e.g. from zone 3 to zone 1 in AM",
        "skim time: 2 negative values in AM, PM, e.g. -5 from zone 1 to zone 2 in AM",
    ):
        assert line in out
    assert "unused" not in out


def test_skim_warnings_alone_pass_and_the_plain_check_does_not_look(tmp_path, capsys):
    times = np.full((3, 3), 5.0)
    times[0, 0] = -1.0
    root = project(tmp_path, times=times)
    code, out = check(root, capsys)
    assert code == 0 and "1 warning" in out and "but read the warnings" in out
    assert cli(["check", root]) == 0
    assert "skim time" not in capsys.readouterr().out


def test_coded_skims_scaled_skims_stacks_and_pairs_of_small_zones(tmp_path):
    def store(folder, **matrices):
        with SkimStoreWriter(folder, [1, 2]) as w:
            for name, array in matrices.items():
                w.add(name, None, np.array(array, np.float32))
            if "coded" in matrices:
                assert w.encode("coded")
        return folder

    low = SkimStore(store(tmp_path / "low", coded=[[-2, 1], [1, 1]], plain=[[-1, 1], [1, 1]]), times={"coded": 3})
    assert skim_checks.value_problems(low, {"coded", "plain"}) == [
        "skim coded: 1 negative value, e.g. -6 from zone 1 to zone 1",
        "skim plain: 1 negative value, e.g. -1 from zone 1 to zone 1",
    ]
    mended = SkimStack(low, SkimStore(store(tmp_path / "high", plain=[[1, 1], [1, 1]])))
    assert skim_checks.value_problems(mended, {"plain"}) == []  # the store on top answers

    with SmallZonesWriter(tmp_path / "small", [11, 12, 21], [1, 1, 2]) as w:
        w.add_pairs([11, 12], [12, 11], {"walk": [0.5, -0.5]})
    two = TwoZoneSkims(low, SmallZones.open(tmp_path / "small"))
    assert skim_checks.value_problems(two, {"walk"}) == [
        "skim walk between pairs of small zones: 1 negative value, e.g. -0.5 from zone 12 to zone 11"
    ]


def test_not_with_an_estimation(tmp_path, capsys):
    assert cli(["check", str(tmp_path), "--data", "--estimation", "x"]) == 2
    assert "--data" in capsys.readouterr().err
