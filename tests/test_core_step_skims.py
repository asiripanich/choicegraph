"""Python steps read only the skims they declare under skims: in package.yaml."""

import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.data import DataError

URBAN = Path(__file__).resolve().parents[1] / "examples" / "urban"

STEP = """

def far_tours(step):
    t = step.table("tours")
    d = step.skims.lookup("{name}", t["home_zone"].to_numpy(), t["dest_zone"].to_numpy(), "AM")
    step.attach("tours", t.select("tour_id").with_columns(far=d > 5))


def sneaky(step):
    return step.world.skims
"""


def project(tmp_path, name="dist", declared="[dist]", target="far_tours"):
    proj = tmp_path / "proj"
    shutil.copytree(URBAN, proj, ignore=shutil.ignore_patterns("demography", "landuse", "__pycache__"))
    pkg = proj / "packages" / "travel"
    (pkg / "steps.py").write_text((pkg / "steps.py").read_text() + STEP.replace("{name}", name))
    text = (pkg / "package.yaml").read_text()
    extra = f"  - python: steps.{target}\n    reads: [tours]\n    writes: [tours.far]\n"
    extra += f"    skims: {declared}\n" if declared else ""
    (pkg / "package.yaml").write_text(
        text.replace("  - model: models/tour_mode.yaml", extra + "  - model: models/tour_mode.yaml")
    )
    y = (proj / "project.yaml").read_text().replace("[demography, landuse, travel]", "[travel]")
    (proj / "project.yaml").write_text(y)
    return proj


def test_declared_skim_is_read(tmp_path):
    cg = choicegraph.open(project(tmp_path), households=200)
    cg.run("travel", 2025)
    far = cg.view("tours", 2025)["far"]
    assert far.null_count() == 0 and far.dtype == pl.Boolean
    g = describe(project(tmp_path / "b"))
    assert not g.problems
    assert any(e.kind == "skims" and e.label == "dist" for e in g.edges)


def test_undeclared_skim_stops_the_step_and_lint_names_it(tmp_path):
    proj = project(tmp_path, declared=None)
    g = describe(proj)
    assert any("reads skim 'dist'" in p for p in g.problems)
    cg = choicegraph.open(proj, households=200)
    with pytest.raises(DataError, match="without declaring it"):
        cg.run("travel", 2025)


def test_world_skims_are_closed_to_steps(tmp_path):
    proj = project(tmp_path, declared=None, target="sneaky")
    assert any("through the world" in p for p in describe(proj).problems)
    cg = choicegraph.open(proj, households=200)
    with pytest.raises(DataError, match="step.skims"):
        cg.run("travel", 2025)


def test_models_still_read_skims_through_their_specs(tmp_path):
    cg = choicegraph.open(project(tmp_path), households=200)
    cg.run("travel", 2025)
    assert np.isfinite(cg.log.frame["logsum"].to_numpy()).all()


def test_skims_option_is_only_for_python_steps(tmp_path):
    proj = project(tmp_path)
    pkg = proj / "packages" / "travel" / "package.yaml"
    pkg.write_text(
        pkg.read_text().replace(
            "  - model: models/tour_mode.yaml", "  - model: models/tour_mode.yaml\n    skims: [dist]"
        )
    )
    with pytest.raises(Exception, match="for python steps"):
        choicegraph.open(proj, households=50)
