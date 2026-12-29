"""Take the pictures of people's days in the browser app: docs/ui-household*.png, which docs/ui-results.md, docs/quickstart.md, docs/examples.md and
docs/models/inputs.md show, and docs/ui-other-region.png.

    uv run --group browser --with pillow python docs/capture_households.py DATA OUT_DIR WORK [CHROMIUM]

DATA is the folder with the inputs of examples/mtc_small (its README fetches them), and CHROMIUM a browser to use instead of Playwright's own. Five
projects are made in WORK and run once, in about 6 minutes on 4 cores: `story/myregion`, which extends the MTC starter with method: eet, which keeps
the random draws; `quickstart/myregion`, the starter's own files, as docs/quickstart.md makes it; `mtc_small`; the small
Brisbane that scripts/ui_tab/build.py makes (9 MB); and ARC's example, which examples/activitysim/build.py downloads (55 MB). A project that is there already is only photographed.

The page tells the story of one household: another one, or a change that moves its choices, needs other words in docs/ui-results.md.
"""

import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from PIL import Image
from playwright.sync_api import Browser, FloatRect, Locator, Page, sync_playwright

from choicegraph.ui.server import App
from choicegraph.ui.workspace import Workspace

HERE = Path(__file__).resolve().parents[1]
STORY = "1747146"  # the woman in San Francisco of docs/ui-results.md, whose least likely choice is of a place
BUSY = "1259325/1"  # of the quickstart's project: 14 trips on foot, by transit, by car and by taxi
PUPIL = "499611/3"  # of the same one: an eleven-year-old who goes to school on foot
STARTER, LOOP = "1081629", "257785"
TAKEN = "6255/4/trip_mode_choice:16495050101"  # the way to school of a boy in Brisbane, whom a parent drives in the end
STUDENT = "60034/4"  # a day in Atlanta by transit and by car
WIDE = 1100  # narrower than the app's other pictures, which are 1360: a map and a panel have many small words


class Camera:
    def __init__(self, page: Page, out: Path):
        self.page, self.out, self.address = page, out, ""

    def go(self, household: str) -> None:
        self.page.goto("about:blank")
        self.page.goto(self.address + household)

    def size(self, width: int, height: int) -> None:
        self.page.set_viewport_size({"width": width, "height": height})

    def settled(self) -> None:
        self.page.locator(".hh-panel").wait_for()
        # the list of the households comes last, and with it the button that goes to the next one
        self.page.get_by_role("button", name="The next household", disabled=False).wait_for()
        self.page.get_by_text("Working out what else was available").wait_for(state="hidden")
        self.page.mouse.move(400, 1)  # away from the rows and the map, which say what is under it
        self.page.wait_for_timeout(1200)  # the map comes to rest

    def shoot(self, name: str, clip: FloatRect | None = None) -> None:
        self.settled()
        path = self.out / f"{name}.png"
        self.page.screenshot(path=path, clip=clip)
        fewer_colours(path)


def fewer_colours(path: Path) -> None:
    """256 colours make a map with all its borders four times smaller; this way of picking them keeps the rare ones, such as those of the people."""
    image = Image.open(path).convert("RGB")
    image.quantize(256, Image.Quantize.MAXCOVERAGE, kmeans=2, dither=Image.Dither.NONE).save(path, optimize=True)
    print(path.stem, f"{path.stat().st_size / 1000:.0f} kB")


def to_the_top(part: Locator) -> None:
    """Scroll the panel until this part begins at its top."""
    part.evaluate("e => { e.style.scrollMarginTop = '14px'; e.scrollIntoView({block: 'start'}); }")


def household(camera: Camera) -> None:
    page = camera.page
    camera.size(WIDE, 780)
    camera.shoot("ui-household")
    page.get_by_role("heading", name="The least likely choices of the day").locator("xpath=..").get_by_role(
        "button"
    ).first.click()
    camera.shoot("ui-household-choice")
    camera.size(WIDE, 900)
    camera.settled()
    page.locator(".hh-mini").first.click()  # what the first part of the utility adds, on the large map
    to_the_top(page.get_by_role("heading", name=re.compile("^Why this and not")))
    camera.shoot("ui-household-why")
    camera.size(WIDE, 780)
    page.get_by_role("button", name=re.compile("^‹ The day of")).click()
    camera.shoot("ui-household-person")


def finder(camera: Camera) -> None:
    """The list of households."""
    page = camera.page
    camera.size(1201, 680)  # from this width on the button has its words
    page.get_by_role("button", name="Everyone").click()
    page.get_by_role("slider", name="Time of day").press(
        "Home"
    )  # everybody is at home, and the lines are pale beside the list
    page.get_by_role("button", name="Find a household").click()
    page.locator(".hh-homes button").first.wait_for()
    camera.shoot("ui-household-find")


def day_by_mode(camera: Camera) -> None:
    """The day of somebody with many trips, a line for each mode."""
    camera.size(WIDE, 900)
    camera.settled()
    path = camera.out / "ui-household-modes.png"
    camera.page.locator(".hh-time").screenshot(path=path)
    fewer_colours(path)


def school(camera: Camera) -> None:
    """Where a pupil goes to school, over the streets."""
    page = camera.page
    camera.size(WIDE, 780)
    camera.settled()
    page.get_by_role("button", name=re.compile("^Where to go to school")).first.click()
    camera.settled()
    page.get_by_role("button", name="Streets").click()
    page.wait_for_timeout(5000)  # the pictures of the streets
    camera.shoot("ui-household-streets")


def changed(camera: Camera) -> None:
    """A choice that a later step changed: the head of the panel and the box with the answer."""
    camera.size(WIDE, 780)
    camera.settled()
    head, box = (camera.page.locator(at).bounding_box() for at in (".hh-panel header h2", ".hh-answer"))
    assert head and box
    around = {"x": box["x"] - 16, "y": head["y"] - 5, "width": box["width"] + 32}
    camera.shoot("ui-household-changed", {**around, "height": box["y"] + box["height"] + 16 - around["y"]})


# ---------------------------------------------------------------- the projects
def choicegraph(folder: Path, *words: str) -> None:
    subprocess.run([sys.executable, "-m", "choicegraph", *words], cwd=folder, check=True, stdout=subprocess.DEVNULL)


def inputs(data: Path, project: Path) -> None:
    shutil.copytree(
        data, project / "inputs", dirs_exist_ok=True, ignore=shutil.ignore_patterns("skims", "cache", "*.md")
    )


def story(data: Path, project: Path) -> None:
    choicegraph(project.parent, "new", project.name, "--extends", "mtc")
    with (project / "project.yaml").open("a", encoding="utf-8") as f:
        f.write("method: eet\n")
    inputs(data, project)
    choicegraph(project, "run")


def quickstart(data: Path, project: Path) -> None:
    choicegraph(project.parent, "new", project.name, "--from", "mtc")
    inputs(data, project)
    choicegraph(project, "run")


def mtc_small(data: Path, project: Path) -> None:
    shutil.copytree(
        HERE / "examples/mtc_small", project, ignore=shutil.ignore_patterns("runs", "inputs", ".choicegraph")
    )
    inputs(data, project)
    choicegraph(project, "run")


def small_brisbane(data: Path, project: Path) -> None:
    """Its data are its own, not those of the Bay Area."""
    make = "import sys; from pathlib import Path; import build; to, file = map(Path, sys.argv[1:]); build.small_brisbane(file); build.make_brisbane(to, file)"
    file = project.with_suffix(".tar.gz")
    subprocess.run([sys.executable, "-c", make, str(project), str(file)], cwd=HERE / "scripts/ui_tab", check=True)
    choicegraph(project, "run")


def arc(data: Path, project: Path) -> None:
    build = HERE / "examples/activitysim/build.py"
    subprocess.run([sys.executable, str(build), "arc", str(project.parent)], check=True)
    choicegraph(project, "run", "--sample", "2000")


@contextmanager
def opened(browser: Browser, project: Path, out: Path) -> Iterator[Camera]:
    app = App(Workspace(project), 0, token="t0ken")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    page = browser.new_context(device_scale_factor=2, reduced_motion="reduce", color_scheme="light").new_page()
    page.set_default_timeout(60_000)
    camera = Camera(page, out)
    camera.address = f"http://127.0.0.1:{app.port}/?token={app.token}#explain/base/"
    try:
        yield camera
    finally:
        page.close()
        app.shutdown()


def main(data: Path, out: Path, work: Path, chromium: str | None = None) -> None:
    work.mkdir(parents=True, exist_ok=True)
    made = {name: work / name for name in ("story/myregion", "quickstart/myregion", "mtc_small", "brisbane", "arc")}
    for project, make in zip(made.values(), (story, quickstart, mtc_small, small_brisbane, arc), strict=True):
        if not project.exists():
            project.parent.mkdir(exist_ok=True)
            make(data, project)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        with opened(browser, made["story/myregion"], out) as camera:
            camera.go(STORY)
            household(camera)
            finder(camera)
        with opened(browser, made["quickstart/myregion"], out) as camera:
            camera.go(BUSY)
            day_by_mode(camera)
            camera.go(PUPIL)
            school(camera)
        with opened(browser, made["brisbane"], out) as camera:
            camera.go(TAKEN)
            changed(camera)
        for project, key, name, (wide, high) in (
            ("quickstart/myregion", STARTER, "ui-household-starter", (WIDE, 760)),
            ("mtc_small", LOOP, "ui-household-mtc", (WIDE, 780)),
            ("arc", STUDENT, "ui-other-region", (1180, 520)),
        ):
            with opened(browser, made[project], out) as camera:
                camera.size(wide, high)
                camera.go(key)
                camera.shoot(name)
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]).resolve(), *sys.argv[4:5])
