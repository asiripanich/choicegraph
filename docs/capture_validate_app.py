"""Take the pictures of a validation in the app that docs/validation.md shows (docs/ui-validate*.png), with the maps of
its results (ui-validate-map and ui-validate-counts-map); and the note of an AI beside them in docs/ai-chat-fit.md (_static/chat-validation.png).

    uv run --extra aequilibrae --group browser python docs/capture_validate_app.py OUT_DIR [CHROMIUM]

CHROMIUM is a browser to use instead of Playwright's own. The project is the one of capture_validation.py: the test city with roads,
held against numbers that are made up from its own run, so nothing is downloaded. About a minute.
"""

import re
import sys
import tempfile
from pathlib import Path

import polars as pl
from capture_ui import Camera
from capture_validation import command, invented, places, project, shares
from playwright.sync_api import sync_playwright

from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.tables import summaries

BY_DISTRICT = """  cars_by_district:
    summary: {from: households, share_of: cars, within: [home_zone.district]}
    file: cars_district.csv
    tolerance: 0.02
    source: census
"""
OFF = {"East": 0.07, "North": 0.035, "West": -0.005, "South": -0.03}  # of the households without a car

SAYS = """() => import('/static/chat-note.js').then((its) => its.showNote('Where should I look first?',
  'The two gaps cancel: 3 points too few homes without a car, and 3 too many with two. One of them may be all there is to repair.'))"""


def by_district(city: Path) -> None:
    """A measure by district of the home zone, held against the run's own shares, moved by OFF."""
    summary = {"from": "households", "share_of": "cars", "within": ["home_zone.district"]}
    said = Board(city, models=False).worked_out("base", summaries._parse("shown", summary, "summary"))
    column = said.columns[0]
    tables = []
    for district, off in OFF.items():
        these = said.filter(pl.col(column).cast(pl.String) == district)
        moved = shares(these, "cars", {"0": off, "1": -off})
        tables.append(moved.with_columns(pl.lit(district).alias(column)).select(column, "cars", "target"))
    pl.concat(tables).write_csv(city / "validation/cars_district.csv")
    with (city / "validation/validation.yaml").open("a", encoding="utf-8") as file:
        file.write(BY_DISTRICT)


def main() -> None:
    out, chromium = Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else None
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as playwright:
        made = project(Path(tmp), capacity=100.0)
        city = made.rename(made.with_name("test_city"))  # the name that the app shows
        for file in city.rglob("*.*"):  # the step that reads the roads has the folder's path in it
            if file.suffix in (".py", ".yaml"):
                file.write_text(file.read_text(encoding="utf-8").replace(str(made), str(city)), encoding="utf-8")
        travel = city / "packages/travel/package.yaml"  # the mode chosen as a column of the tours
        step = "model: models/tour_mode.yaml\n"
        travel.write_text(travel.read_text(encoding="utf-8").replace(step, f"{step}    as: tour_mode\n"), "utf-8")
        places(city)
        command("run", str(city))
        invented(city)
        counts = city / "validation/counts.csv"  # of the ring only: nobody counts what joins a zone to the roads
        pl.read_csv(counts).filter(pl.col("link_id") <= 50).write_csv(counts)
        command("validate", str(city))
        browser = playwright.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1200, "height": 820})
        camera = Camera(page, out, width=1200)
        camera.serve(city)
        camera.go("validation", height=760)
        page.get_by_role("button", name="Change").first.click()
        page.get_by_role("button", name="Take out").wait_for()
        camera.shoot("ui-validate-setup")
        camera.go("results?base=base&show=validation", height=900)
        page.get_by_text(re.compile("^Each measure")).first.wait_for()
        camera.shoot("ui-validate")
        camera.go("results?base=base&show=validation&measure=cars", height=760)
        page.get_by_role("button", name=re.compile("Cars$"), expanded=True).wait_for()
        page.evaluate(SAYS)
        page.locator(".cn-says").wait_for()
        page.wait_for_timeout(3000)  # the note grows
        camera.shoot("_static/chat-validation")
        by_district(city)
        command("validate", str(city))
        for measure, name in (("cars_by_district", "ui-validate-map"), ("sites", "ui-validate-counts-map")):
            camera.go(f"results?base=base&show=validation&maps={measure}", height=900)
            page.locator(f"#va-{measure} .cmap-box canvas").first.wait_for()
            page.wait_for_timeout(1000)
            page.locator(f"#va-{measure}").screenshot(path=out / f"{name}.png")
        browser.close()


if __name__ == "__main__":
    main()
