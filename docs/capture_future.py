"""Make what docs/future-years.md shows of a real model: docs/compare_output/future.txt, from which its chart is drawn, and years.txt, docs/ui-future-years.png,
docs/ui-future-folder.png and docs/ui-future-results.png. And what docs/new-base.md does: docs/ui-new-base.png and docs/ui-own-project.png.

    uv run --group browser python docs/capture_future.py DATA OUT_DIR PROJECT [CHROMIUM]

DATA holds `region-50k/`, `region-full/` and `skims/`, as `scripts/data_pack.sh use DATA region-50k region-full skims` copies them, and
CHROMIUM is a browser to use instead of Playwright's own. The project is the MTC starter on 50,000 households of the whole region, without shadow
prices. **Its 2050 is made up**: 65,000 households, most of the new ones in San Francisco and Santa Clara, 30% more jobs, and car
times 10% longer in the peaks. It is made in PROJECT, a new folder that ends in the name that the app shows, with four runs, in
about 3 minutes on 4 cores. A PROJECT that is there already is only compared and photographed.
"""

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import polars as pl
from playwright.sync_api import sync_playwright

from choicegraph.omx import write_omx
from choicegraph.skimstore import SkimStore
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App

SCENARIOS = {
    "2050": """\
description: people, jobs and roads of 2050
inputs:
  households: 2050/households
  persons: 2050/persons
  zones: 2050/land_use
skims: [skims.omx, 2050/roads.omx]
constants:
  costPerMile: 22
""",
    "2050_dearer_driving": """\
description: driving costs 30 cents a mile in 2050
extends: 2050
constants:
  costPerMile: 30
""",
    "2050_fast_transit": """\
description: trains and buses are a fifth faster in 2050
extends: 2050
skims:
  times: {"*_TOTIVT|*_KEYIVT": 0.8}
""",
}
TODAY = "description: driving costs 30 cents a mile\nconstants:\n  costPerMile: 30\n"  # a scenario beside 2050, for the questions
ASKED = {  # the picture -> the menu item, and the question that it opens
    "ui-new-base": ("Make it the project…", "Make 2050 the project"),
    "ui-own-project": ("Save as a project of its own…", "Save 2050 as a project of its own"),
}
PROJECT = """\
extends: activitysim/mtc
method: eet
steps:
  activitysim.school_location: {shadow_pricing: null}
  activitysim.workplace_location: {shadow_pricing: null}
"""
COMPARED = ("2050", "2050_dearer_driving", "2050_dearer_driving --base base")
TOGETHER = "2050,2050_dearer_driving"  # the year and its policy in one table
COUNTIES = (1, 3)  # San Francisco and Santa Clara, where most of the made-up growth is


def future(data: Path, inputs: Path) -> None:
    """The files of the made-up year, its people numbered from 1 as a population synthesizer does."""
    land_use = pl.read_parquet(inputs / "land_use.parquet")
    jobs = [c for c in land_use.columns if c == "TOTEMP" or c.endswith("EMPN")]
    land_use.with_columns((pl.col(jobs) * 1.3).round().cast(pl.Int64)).write_parquet(inputs / "2050/land_use.parquet")
    homes = pl.read_parquet(data / "region-full/households.parquet")
    growing = land_use.filter(pl.col("COUNTY").is_in(COUNTIES))["TAZ"]
    weight = np.where(homes["TAZ"].is_in(growing.implode()), 3.0, 1.0)
    drawn = np.random.default_rng(1).choice(homes.height, 65_000, replace=False, p=weight / weight.sum())
    homes = homes[np.sort(drawn)].with_columns(number=pl.int_range(1, pl.len() + 1))
    numbers = homes.select(household_id="HHID", number="number")
    people = (
        pl.read_parquet(data / "region-full/persons.parquet").join(numbers, on="household_id").sort("number", "PNUM")
    )
    people = people.with_columns(household_id="number", PERID=pl.int_range(1, pl.len() + 1)).drop("number")
    people.write_parquet(inputs / "2050/persons.parquet")
    homes.with_columns(HHID="number").drop("number").write_parquet(inputs / "2050/households.parquet")
    skims = SkimStore(data / "skims")
    times = [
        n
        for n in skims.names()
        if n in {f"{who}{toll}_TIME" for who in ("SOV", "HOV2", "HOV3") for toll in ("", "TOLL")}
    ]
    longer = (
        (f"{n}__{p}", np.asarray(skims.matrix(n, p), np.float32) * np.float32(1.1)) for n in times for p in ("AM", "PM")
    )
    write_omx(inputs / "2050/roads.omx", np.load(data / "skims/zones.npy"), longer)


def command(project: Path, *words: str, coloured: bool = False) -> str:
    real = [sys.executable, "-m", "choicegraph", *words]
    env = {**os.environ, "FORCE_COLOR": "1", "TERM": "xterm-256color"} if coloured else None
    return subprocess.run(real, cwd=project, env=env, check=True, stdout=subprocess.PIPE, encoding="utf-8").stdout


def compared(project: Path, words: str, coloured: bool = False) -> str:
    """What a comparison prints down to its totals: what comes after them is one table for each summary."""
    total = command(project, "compare", *words.split(), coloured=coloured).split("\n\n", 2)[:2]
    return f"$ choicegraph compare {words}\n" + "\n\n".join(total) + "\n"


def make(project: Path, data: Path) -> None:
    files = {"project.yaml": PROJECT, "local.yaml": f"skims_dir: {data}\n"}
    for name, text in {**files, **{f"scenarios/{name}.yaml": text for name, text in SCENARIOS.items()}}.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text, encoding="utf-8")
    (project / "inputs/2050").mkdir(parents=True)
    for table in ("households", "persons", "land_use"):
        shutil.copy(data / "region-50k" / f"{table}.parquet", project / "inputs")
    future(data, project / "inputs")
    print(command(project, "run"), command(project, "run", "--scenario", ",".join(SCENARIOS)))


def main(data: Path, out: Path, project: Path, chromium: str | None = None) -> None:
    if not project.exists():
        make(project, data)
    printed = "\n".join(compared(project, words) for words in COMPARED)
    (out / "compare_output/future.txt").write_text(printed, encoding="utf-8")
    (out / "compare_output/years.txt").write_text(compared(project, TOGETHER, coloured=True), encoding="utf-8")
    app = App(Workspace(project), 0, token="pictures")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1360, "height": 764}, device_scale_factor=2)
        address = f"http://127.0.0.1:{app.port}/?token={app.token}#"
        page.set_viewport_size({"width": 1360, "height": 894})  # down to the end of the figures
        page.goto(f"{address}results?base=base&runs={','.join(SCENARIOS)}")
        page.locator(".cresult:not(.cdim)").first.wait_for()
        page.wait_for_timeout(1500)  # numbers and boxes fade in
        page.screenshot(path=out / "ui-future-results.png")
        page.set_viewport_size({"width": 1360, "height": 790})
        page.goto("about:blank")
        page.goto(f"{address}scenarios")
        page.get_by_text("from 2050").first.wait_for()
        page.wait_for_timeout(4000)  # check has answered, and what the saved runs are
        page.screenshot(path=out / "ui-future-years.png")
        page.get_by_role("button", name="New scenario").click()
        page.get_by_label("its data").select_option("2050")
        page.get_by_label("Name of the scenario").fill("2050")
        page.get_by_role("list", name="What inputs/2050 has").wait_for()
        page.evaluate("document.activeElement.blur()")
        form = page.locator(".scn-more").bounding_box()
        assert form is not None
        page.screenshot(path=out / "ui-future-folder.png", clip={**form, "width": 860, "height": form["height"] - 4})
        (project / "scenarios/dearer_driving.yaml").write_text(TODAY, encoding="utf-8")
        page.reload()
        page.add_style_tag(
            content=".ask::backdrop { background: #fff }"
        )  # what is behind a question shows at its round corners
        for picture, (item, question) in ASKED.items():
            page.get_by_role("button", name="What to do with 2050", exact=True).click()
            page.get_by_role("menuitem", name=item).click()
            asked = page.get_by_role("dialog", name=question)
            asked.wait_for()
            page.wait_for_timeout(1500)  # the input files are counted
            page.evaluate("document.activeElement.blur()")
            asked.screenshot(path=out / f"{picture}.png")
            asked.get_by_role("button", name="Cancel").click()
        browser.close()
    (project / "scenarios/dearer_driving.yaml").unlink()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]).resolve(), *sys.argv[4:5])
