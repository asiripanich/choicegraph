"""A model reads another model's logsum, with that model's spec named under logsums:."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.errors import SpecError
from citydata import DESTINATION, copy_with_destination


def test_destination_reads_the_mode_logsum_of_each_zone(tmp_path):
    cg = choicegraph.open(copy_with_destination(tmp_path / "proj"), options={"households": 150})
    cg.run_package("travel")
    steps = {m.name: s for _, s, m in cg.models()}
    _, mode = cg._compiled(steps["tour_mode"])
    snap = cg.world.snapshot()
    tours = cg.view("tours").sort("tour_id")
    zones = snap.table("zones")["zone_id"].to_list()
    per_zone = []
    for z in zones:  # the mode logsum with each zone as the destination
        t = tours.with_columns(dest_zone=pl.lit(z, dtype=tours["dest_zone"].dtype))
        ctx = snap.context("tours", choosers=t, table=lambda e: cg.view(e))
        per_zone.append(mode.bind(ctx, t).logsums())
    L = np.column_stack(per_zone)
    expected = np.log(np.exp(L).sum(1))  # b_ls = 1, no other term
    got = (
        cg.log.frame.filter(pl.col("model") == "tour_destination")
        .group_by("key")
        .agg(pl.col("logsum").first())
        .sort("key")["logsum"]
        .to_numpy()
    )
    assert np.ptp(L, axis=1).max() > 0.1  # the logsum differs by zone
    np.testing.assert_allclose(got, expected, rtol=1e-6)


def test_lint_and_errors(tmp_path):
    assert not describe(copy_with_destination(tmp_path / "proj")).problems
    no_entry = DESTINATION.replace("logsums: {tour_mode: tour_mode.yaml}\n", "")
    assert any(
        "name its spec under logsums:" in p for p in describe(copy_with_destination(tmp_path / "a", no_entry)).problems
    )
    with pytest.raises(SpecError, match="name its spec under logsums:"):
        choicegraph.open(copy_with_destination(tmp_path / "b", no_entry), options={"households": 20}).run_package(
            "travel"
        )
    unread = DESTINATION.replace("{tour_mode: tour_mode.yaml}", "{tour_mode: tour_mode.yaml, walk: tour_mode.yaml}")
    problems = describe(copy_with_destination(tmp_path / "c", unread)).problems  # one spec may serve two logsums
    assert any("logsums: names walk, but no utility reads logsum.walk" in p for p in problems)
    with pytest.raises(SpecError, match="expected model name: spec file"):
        choicegraph.open(
            copy_with_destination(tmp_path / "d", DESTINATION.replace("tour_mode.yaml}", "tour_mode.csv}")),
            options={"households": 20},
        ).run_package("travel")


def test_a_spec_that_samples_is_refused_as_a_logsum(tmp_path):
    root = copy_with_destination(tmp_path / "proj")
    models = root / "packages" / "travel" / "models"
    (models / "place.yaml").write_text((models / "tour_destination.yaml").read_text() + "sample: {size: 3}\n")
    spec = (models / "tour_mode.yaml").read_text() + "logsums: {place: place.yaml}\n"
    (models / "tour_mode.yaml").write_text(spec)
    assert any("place.yaml has a sample:, but a logsum" in p for p in describe(root).problems)


def test_an_error_in_the_model_of_a_logsum_names_its_own_file(tmp_path):
    root = copy_with_destination(tmp_path / "proj", DESTINATION.replace("tour_mode.yaml}", "mode.yaml}"))
    models = root / "packages" / "travel" / "models"
    spec = (models / "tour_mode.yaml").read_text().replace("tour_mode.csv", "gone.csv")
    (models / "mode.yaml").write_text(spec)
    line = 1 + spec[: spec.index("coefficients:")].count("\n")
    cg = choicegraph.open(root, options={"households": 20})
    with pytest.raises(SpecError, match=rf"mode\.yaml:{line}: tour_mode\.coefficients: .*gone\.csv not found"):
        cg.run_package("travel")


def test_logsum_inputs_can_fix_a_column_the_submodel_reads(tmp_path):
    spec = DESTINATION + "logsum_inputs:\n  tour_mode: {period: IP}\n"
    cg = choicegraph.open(copy_with_destination(tmp_path / "proj", spec), options={"households": 150})
    cg.run_package("travel")
    steps = {m.name: s for _, s, m in cg.models()}
    _, mode = cg._compiled(steps["tour_mode"])
    snap = cg.world.snapshot()
    tours = cg.view("tours").sort("tour_id")
    assert set(tours["period"].unique()) != {"IP"}  # the tours keep their own periods
    zones = snap.table("zones")["zone_id"].to_list()
    per_zone = []
    for z in zones:  # every tour's mode logsum in the inter-peak
        t = tours.with_columns(dest_zone=pl.lit(z, dtype=tours["dest_zone"].dtype), period=pl.lit("IP"))
        ctx = snap.context("tours", choosers=t, table=lambda e: cg.view(e))
        per_zone.append(mode.bind(ctx, t).logsums())
    expected = np.log(np.exp(np.column_stack(per_zone)).sum(1))
    got = (
        cg.log.frame.filter(pl.col("model") == "tour_destination")
        .group_by("key")
        .agg(pl.col("logsum").first())
        .sort("key")["logsum"]
        .to_numpy()
    )
    np.testing.assert_allclose(got, expected, rtol=1e-6)
    assert not describe(copy_with_destination(tmp_path / "lint", spec)).problems


def test_logsum_inputs_with_a_sample_reads_each_drawn_zone(tmp_path):
    sampled = DESTINATION.replace("logsums:", "sample: {size: 3, spec: dest_sample.yaml}\nlogsums:")
    sample = "model: dest_sample\nunit: tours\nalternatives: [zone]\nalternatives_from: zones\n"
    sample += "utilities:\n  - p.b_cbd * dest.is_cbd\ncoefficients: tour_destination.csv\n"
    frames = []
    for name, spec in (
        ("plain", sampled),
        ("inputs", sampled + "logsum_inputs:\n  tour_mode: {dest_zone: alt.zone_id}\n"),
    ):
        proj = copy_with_destination(tmp_path / name, spec)
        (proj / "packages" / "travel" / "models" / "dest_sample.yaml").write_text(sample)
        cg = choicegraph.open(proj, options={"households": 150})
        cg.run_package("travel")
        frames.append(cg.log.frame.filter(pl.col("model") == "tour_destination").sort("key"))
    # setting the destination to each drawn zone is what the logsum does anyway
    assert frames[0].select("key", "option", "logsum").equals(frames[1].select("key", "option", "logsum"))
