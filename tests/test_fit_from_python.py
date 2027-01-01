"""choicegraph.calibrate and choicegraph.estimate: the commands from Python, and what they found as tables."""

import polars as pl
import pytest

import calibration_city
import choicegraph as cg
import specifications_city
from surveydata import HEAD, ask


def test_a_calibration_from_python(tmp_path, monkeypatch):
    city = calibration_city.make(tmp_path / "city")
    monkeypatch.chdir(tmp_path)  # a project is found from where Python is, and so is the result later
    with pytest.raises(cg.SpecError, match="modes"):
        cg.calibrate("city", "mode")
    done = cg.calibrate("city", "modes", options={"households": 600})
    assert done.met and done.scenario == "modes" and done.seconds > 0 and done.folder == city / "runs" / "modes"
    assert done.targets["inside"].all() and done.targets.height == 7
    assert done.passes["pass"][0] == 1 and not done.shifts["at_limit"].any()
    moved = done.coefficients
    assert set(moved["name"]) == {"asc"} and (moved["before"] != moved["after"]).any()
    assert done.load().name == "modes"

    monkeypatch.chdir(tmp_path.parent)
    again = cg.load_calibration(city / "runs" / "modes")
    assert (again.seconds, again.reason) == (None, done.reason) and again.targets.equals(done.targets)
    assert (city / "scenarios" / "modes.yaml").is_file()
    assert any("calibrated now" in line for line in again.accept())
    assert not (city / "scenarios" / "modes.yaml").exists()
    with pytest.raises(cg.SpecError, match="accepted already"):
        again.accept()
    with pytest.raises(cg.SpecError, match="holds no finished calibration"):
        cg.load_calibration(city)


@pytest.mark.slow  # five fits
def test_an_estimation_from_python(tmp_path, monkeypatch):
    city = specifications_city.copy(specifications_city.make(tmp_path / "made"), tmp_path / "all")
    monkeypatch.chdir(city.parent)
    fit = cg.estimate("city", "modes")
    assert fit.settled and fit.scenario == "modes_estimated" and fit.specification is None and fit.seconds > 0
    cost = fit.coefficients.row(by_predicate=pl.col("coefficient") == "b_cost", named=True)
    assert (
        cost["before"] == -0.15 and cost["value"] < -0.25 and cost["standard_error"] > 0 and cost["status"] == "fitted"
    )
    (one,) = fit.fits.iter_rows(named=True)
    assert one["models"] == ["tour_mode"] and one["log_likelihood_fitted"] > one["log_likelihood_now"]
    assert set(fit.shares["model"]) == {"tour_mode"}

    table = cg.compare_specifications("city", "modes")
    assert table["specification"].to_list() == [None, "no_nest", "other", "rich"] and table["bic"].null_count() == 0
    rich = cg.load_estimation(city / "runs/modes/specifications/rich")
    assert rich.specification == "rich" and rich.scenario.is_file() and rich.coefficients["coefficient"].len() > 16

    again = cg.load_estimation("city/runs/modes")
    assert again.coefficients.equals(fit.coefficients) and again.folder == fit.folder
    monkeypatch.chdir(tmp_path)
    assert any("has the values now" in line for line in again.accept())
    assert not (city / "scenarios" / "modes_estimated.yaml").exists()
    assert rich.accept() and cg.compare_specifications(city, "modes")["in_project"].any()

    ask(city, HEAD.replace("tour_mode", "tour_mod"))
    with pytest.raises(cg.NotRun, match="nothing was fitted:.*\n.*tour_mod"):
        cg.estimate(city, "modes")
    with pytest.raises(cg.SpecError, match="holds no fit"):
        cg.load_estimation(city)
