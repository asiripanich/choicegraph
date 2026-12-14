"""A model reads another model's logsum, with that model's spec named under logsums:."""

import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.spec import SpecError

URBAN = Path(__file__).resolve().parents[1] / "examples" / "urban"

DEST = """
model: tour_destination
unit: tours
alternatives: [zone]
alternatives_from: zones
logsums: {tour_mode: tour_mode.yaml}
utilities:
  zone:
    - p.b_ls * logsum.tour_mode
    - p.b_cbd * dest.is_cbd
coefficients: tour_destination.csv
"""


def project(tmp_path, spec=DEST):
    proj = tmp_path / "proj"
    shutil.copytree(URBAN, proj, ignore=shutil.ignore_patterns("demography", "landuse", "__pycache__"))
    pkg = proj / "packages" / "travel"
    (pkg / "models" / "tour_destination.yaml").write_text(spec)
    (pkg / "models" / "tour_destination.csv").write_text("name,index,value,note\nb_ls,*,1.0,\nb_cbd,*,0.0,\n")
    text = (pkg / "package.yaml").read_text()
    (pkg / "package.yaml").write_text(
        text.replace(
            "  - model: models/tour_mode.yaml",
            "  - model: models/tour_destination.yaml\n  - model: models/tour_mode.yaml",
        )
    )
    y = (proj / "project.yaml").read_text().replace("[demography, landuse, travel]", "[travel]")
    (proj / "project.yaml").write_text(y)
    return proj


def test_destination_reads_the_mode_logsum_of_each_zone(tmp_path):
    cg = choicegraph.open(project(tmp_path), households=150)
    cg.run("travel", 2025)
    steps = {m.name: s for _, s, m in cg.models()}
    _, mode = cg.model(steps["tour_mode"])
    snap = cg.world.snapshot(2025)
    tours = cg.view("tours", 2025).sort("tour_id")
    zones = snap.table("zones")["zone_id"].to_list()
    per_zone = []
    for z in zones:  # the mode logsum with each zone as the destination
        t = tours.with_columns(dest_zone=pl.lit(z, dtype=tours["dest_zone"].dtype))
        ctx = snap.context("tours", choosers=t, table=lambda e: cg.view(e, 2025))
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
    assert not describe(project(tmp_path)).problems
    no_entry = DEST.replace("logsums: {tour_mode: tour_mode.yaml}\n", "")
    assert any("name its spec under logsums:" in p for p in describe(project(tmp_path / "a", no_entry)).problems)
    with pytest.raises(SpecError, match="name its spec under logsums:"):
        choicegraph.open(project(tmp_path / "b", no_entry), households=20).run("travel", 2025)
    unread = DEST.replace("{tour_mode: tour_mode.yaml}", "{tour_mode: tour_mode.yaml, walk: tour_mode.yaml}")
    problems = describe(project(tmp_path / "c", unread)).problems  # one spec may serve two logsums
    assert any("logsums: names walk, but no utility reads logsum.walk" in p for p in problems)
    with pytest.raises(SpecError, match="expected model name: spec file"):
        choicegraph.open(project(tmp_path / "d", DEST.replace("tour_mode.yaml}", "tour_mode.csv}")), households=20).run(
            "travel", 2025
        )


def test_logsum_inputs_can_fix_a_column_the_submodel_reads(tmp_path):
    spec = DEST + "logsum_inputs:\n  tour_mode: {period: IP}\n"
    cg = choicegraph.open(project(tmp_path, spec), households=150)
    cg.run("travel", 2025)
    steps = {m.name: s for _, s, m in cg.models()}
    _, mode = cg.model(steps["tour_mode"])
    snap = cg.world.snapshot(2025)
    tours = cg.view("tours", 2025).sort("tour_id")
    assert set(tours["period"].unique()) != {"IP"}  # the tours keep their own periods
    zones = snap.table("zones")["zone_id"].to_list()
    per_zone = []
    for z in zones:  # every tour's mode logsum in the inter-peak
        t = tours.with_columns(dest_zone=pl.lit(z, dtype=tours["dest_zone"].dtype), period=pl.lit("IP"))
        ctx = snap.context("tours", choosers=t, table=lambda e: cg.view(e, 2025))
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
    assert not describe(project(tmp_path / "lint", spec)).problems


def test_logsum_inputs_with_a_sample_reads_each_drawn_zone(tmp_path):
    sampled = DEST.replace("logsums:", "sample: {size: 3, spec: dest_sample.yaml}\nlogsums:")
    sample = "model: dest_sample\nunit: tours\nalternatives: [zone]\nalternatives_from: zones\n"
    sample += "utilities:\n  zone:\n    - p.b_cbd * dest.is_cbd\ncoefficients: tour_destination.csv\n"
    frames = []
    for name, spec in (
        ("plain", sampled),
        ("inputs", sampled + "logsum_inputs:\n  tour_mode: {dest_zone: alt.zone_id}\n"),
    ):
        proj = project(tmp_path / name, spec)
        (proj / "packages" / "travel" / "models" / "dest_sample.yaml").write_text(sample)
        cg = choicegraph.open(proj, households=150)
        cg.run("travel", 2025)
        frames.append(cg.log.frame.filter(pl.col("model") == "tour_destination").sort("key"))
    # setting the destination to each drawn zone is what the logsum does anyway
    assert frames[0].select("key", "option", "logsum").equals(frames[1].select("key", "option", "logsum"))
