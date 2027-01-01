"""Take what docs/validation.md shows: a validation of the test city with roads.

    uv run --extra aequilibrae --group browser python docs/capture_validation.py [CHROMIUM]

CHROMIUM is a browser to use instead of Playwright's own. The city is the one of the tests (tests/roads_city.py), so
nothing is downloaded. Everything it is held against is made up from its own run, off by a few per cent, so that some
measures are inside their limits and some are not. It writes docs/validation.png, the top of the report, and
docs/validation_output/: the files of the page and what the command prints. About a minute.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import polars as pl
from playwright.sync_api import sync_playwright

from choicegraph.core.dashboard.board import Board
from choicegraph.core.tables import summaries

DOCS = Path(__file__).parent
sys.path.insert(0, str(DOCS.parent / "tests"))
from roads_city import project

OUT = DOCS / "validation_output"
CALIBRATION = """\
description: work tour modes to the survey
targets:
  work_tour_modes:
    summary: {from: tours, where: purpose == 'work', share_of: tour_mode}
    file: work_modes.csv
    tolerance: 0.01
    source: household travel survey
parameters:
  - {rows: {tour_mode: 'asc[*/bus]'}, name: bus}
"""


def command(*args: str) -> str:
    done = subprocess.run(
        [sys.executable, "-m", "choicegraph", *args], capture_output=True, text=True, encoding="utf-8"
    )
    if done.returncode not in (0, 1):
        raise SystemExit(done.stdout + done.stderr)
    return done.stdout


def shares(table: pl.DataFrame, column: str, off: dict[str, float]) -> pl.DataFrame:
    """The shares of a run's summary, each moved by `off` and brought back to add up to 1."""
    names = table[column].cast(pl.String).to_list()
    values = [v + off.get(name, 0.0) for name, v in zip(names, table["share"], strict=True)]
    return pl.DataFrame({column: names, "target": [round(v / sum(values), 3) for v in values]})


def invented(city: Path) -> None:
    """validation/ and a calibration, with numbers made up from the city's own run."""
    board = Board(city, models=False)

    def of_run(**summary: str) -> pl.DataFrame:
        return board.worked_out("base", summaries._parse("shown", summary, "summary"))

    (city / "validation").mkdir()
    cars = shares(of_run(**{"from": "households", "share_of": "cars"}), "cars", {"0": 0.03, "2": -0.03})
    cars.write_csv(city / "validation/cars.csv")
    (city / "calibrations/work_modes").mkdir(parents=True)
    work = shares(of_run(**{"from": "tours", "where": "purpose == 'work'", "share_of": "tour_mode"}), "tour_mode", {})
    work.write_csv(city / "calibrations/work_modes/work_modes.csv")
    work.write_csv(city / "validation/work_modes.csv")  # the same rows: they show as used
    (city / "calibrations/work_modes/calibration.yaml").write_text(CALIBRATION, encoding="utf-8")

    links = pl.read_parquet(city / "runs/base/outputs/aequilibrae/links.parquet").filter(pl.col("volume") > 0)
    off = 1 + 0.06 * (pl.col("link_id") % 5 - 2) + pl.when(pl.col("period") == "IP").then(0.05).otherwise(0.0)
    counts = links.sort("link_id", "period").select("link_id", "period", count=(pl.col("volume") * off).round(0))
    counts = counts.filter(pl.col("count") > 0)
    counts = counts.with_columns(
        screenline=pl.when(pl.col("link_id") % 2 == 0).then(pl.lit("north")).otherwise(pl.lit("south")),
        road_kind=pl.when(pl.col("link_id") % 3 == 0).then(pl.lit("arterial")).otherwise(pl.lit("local")),
    )
    counts.write_csv(city / "validation/counts.csv")
    page = (OUT / "validation.yaml").read_text(encoding="utf-8")
    (city / "validation/validation.yaml").write_text(page, encoding="utf-8")


def picture(report: Path, chromium: str | None) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 960, "height": 800}, device_scale_factor=2)
        page.goto(report.as_uri())
        page.locator("details").evaluate_all("all => all.forEach((d, i) => d.open = false)")
        counts = page.locator("details#m-sites")
        counts.evaluate("d => d.open = true")
        plot = counts.locator("svg").bounding_box()
        assert plot is not None
        bottom = plot["y"] + plot["height"] + 12
        page.set_viewport_size({"width": 960, "height": int(bottom)})
        page.screenshot(path=DOCS / "validation.png", clip={"x": 0, "y": 0, "width": 960, "height": bottom})
        browser.close()


def main() -> None:
    chromium = sys.argv[1] if len(sys.argv) > 1 else None
    with tempfile.TemporaryDirectory() as tmp:
        city = project(Path(tmp), capacity=100.0)
        travel = city / "packages/travel/package.yaml"  # the mode chosen as a column of the tours
        step = "model: models/tour_mode.yaml\n"
        travel.write_text(travel.read_text(encoding="utf-8").replace(step, f"{step}    as: tour_mode\n"), "utf-8")
        command("run", str(city))
        invented(city)
        printed = command("validate", str(city))
        printed = re.sub(r"report: .*", "report: runs/base/validation/report.html", printed)
        (OUT / "printed.txt").write_text(f"$ choicegraph validate\n{printed}", encoding="utf-8")
        picture(city / "runs/base/validation/report.html", chromium)
    print(printed)


if __name__ == "__main__":
    main()
