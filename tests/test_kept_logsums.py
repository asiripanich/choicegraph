"""The mode choice logsums that one round of shadow pricing hands on to the next (choicegraph/kept_logsums.py)."""

import numpy as np
import pytest

import choicegraph
from choicegraph import engine
from choicegraph.kept_logsums import KEPT, KeptLogsums
from shadow_project import MODE, make

LOTS = """
model: lots
unit: persons
alternatives_from: zones
od: {orig: chooser.home, dest: chooser.destination, via: alt}
coefficients: workplace_location.csv
alternatives: [zone]
utilities:
  - p.pull * alt.pull
"""

IDS = np.array([11, 12, 15])


def asked(kept, drawn, ids=IDS, name="mode"):
    """One round in which each chooser draws the zones listed for them: (the logsums read, the pairs worked out)."""
    row = np.repeat(np.arange(len(ids)), [len(d) for d in drawn])
    zone = np.concatenate(drawn).astype(np.int64)
    new = []

    def compute(q):
        assert KEPT.get() is None  # what the logsum's own model reads is not kept as this model's
        new.extend((int(ids[row[i]]), int(zone[i])) for i in q)
        return ids[row[q]] + zone[q] / 10

    with kept.round():
        assert KEPT.get() is kept
        out = kept.read(name, ids, row, zone, 10, compute)
    assert KEPT.get() is None
    assert (out == ids[row] + zone / 10).all()  # each pair's own, wherever it came from
    return new


def test_a_round_works_out_only_the_pairs_that_the_last_one_did_not_have():
    kept = KeptLogsums(4)
    assert len(asked(kept, [[0, 3], [3], [1, 2, 9]])) == 6
    assert asked(kept, [[0, 4], [3], [0, 9]]) == [(11, 4), (15, 0)]  # 12's zone 3 is not 11's or 15's
    assert asked(kept, [[0, 3], [3], [0, 9]]) == [(11, 3)]  # of two rounds before: not held
    assert asked(kept, [[], [3], []]) == []


def test_other_choosers_or_another_model_find_nothing():
    kept = KeptLogsums(9)
    drawn = [[0, 3], [3], [1]]
    asked(kept, drawn)
    assert len(asked(kept, drawn, ids=np.array([11, 13, 15]))) == 4
    assert len(asked(kept, drawn, ids=np.array([11, 13, 15]), name="other")) == 4


def test_the_last_round_keeps_nothing():
    kept = KeptLogsums(2)
    asked(kept, [[0, 3], [3], [1]])
    assert kept._before
    asked(kept, [[0, 3], [3], [2]])
    assert not kept._before and not kept._now


@pytest.mark.parametrize("lots", [False, True])  # a logsum may go through a lot drawn for the person and the zone
@pytest.mark.parametrize("chunk_mb", [None, 0.05])
@pytest.mark.parametrize("method, draw", [("ctramp", "eet"), ("ctramp", "monte_carlo"), ("daysim", "monte_carlo")])
def test_shadow_prices_come_out_the_same_with_fewer_logsums(tmp_path, monkeypatch, method, draw, chunk_mb, lots):
    """The choices, the prices and the logged logsums are those of rounds that work out every pair again."""
    monkeypatch.setattr(engine, "KERNEL_MIN_PAIRS", 1)
    monkeypatch.setattr(engine.CompiledModel, "kernel_logsums", lambda *_, **__: None)  # NumPy: nothing to compile
    rows = engine.CompiledModel.row_logsums
    pairs = [0]

    def counted(self, ctx, n, *args, **kwargs):
        pairs[0] += n
        return rows(self, ctx, n, *args, **kwargs)

    monkeypatch.setattr(engine.CompiledModel, "row_logsums", counted)
    proj = make(tmp_path, f"method: {method}, max_iterations: 6, fail_threshold: 0, percent_tolerance: 0")
    models = proj / "packages" / "work" / "models"
    mode = MODE
    if lots:
        (models / "lots.yaml").write_text(LOTS)
        mode = mode.replace("chooser.destination}", "chooser.destination, via: chooser.lot}\nlogsum_via: lots.yaml")
        mode = mode.replace("dest.pull", "(dest.pull + via.jobs1 / 100)")
    (models / "mode.yaml").write_text(mode)
    spec = models / "workplace_location.yaml"
    reads = "logsums: {mode: mode.yaml}\nprepare: {derived: {home: 1, destination: 1}}\nalternatives: [zone]"
    text = spec.read_text().replace("alternatives: [zone]", reads)
    spec.write_text(text.replace("availability:", "  - 0.1 * logsum.mode\navailability:"))
    with (proj / "project.yaml").open("a") as f:
        f.write(f"method: {draw}\n")
    if chunk_mb:
        (proj / "local.yaml").write_text(f"chunk_mb: {chunk_mb}\n")

    def run():
        pairs[0] = 0
        cg = choicegraph.open(proj)
        cg.simulate()
        shadow = cg.results["workplace_location"].shadow
        assert shadow["iterations"].max() == 6
        return cg.log.choices("workplace_location"), shadow, pairs[0]

    choices, shadow, some = run()
    monkeypatch.setattr(KeptLogsums, "read", lambda self, name, ids, row, zone, zones, compute: compute(slice(None)))
    again, shadow_again, every = run()
    assert choices.equals(again) and shadow.equals(shadow_again)
    assert 0 < some < every * 0.6
