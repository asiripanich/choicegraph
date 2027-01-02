"""Record the demo that Gumbel shows in the no-install version: scripts/ui_tab/demo/, a picture of the app for each thing that is asked.

    uv run --extra mcp --group browser python docs/capture_gumbel_demo.py PROJECT [CHROMIUM]

PROJECT is the Bay Area example of the no-install version, which `make_project` of scripts/ui_tab/build.py makes, with its run `base`: with
another one the numbers differ from the words. It is copied, and stays as it is. CHROMIUM is a browser to use instead of Playwright's own. An
AI assistant's side is played here: a client asks `choicegraph mcp` for the tools that an assistant would call, and the app in the browser
follows. So each picture is the app as it was then.

The words are in scenes.json, written by hand. FACTS are what the tools must have answered for those words to be true: where one is missing this stops,
and the words need a change. The place of the ring, in parts of the picture, is written into scenes.json.
"""

import asyncio
import base64
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from playwright.async_api import Page, async_playwright

DEMO = Path(__file__).resolve().parents[1] / "scripts" / "ui_tab" / "demo"
WIDE, HIGH = 1440, 820
TRIES = 5  # to point at something
SCENARIO = "free_transit"
MODE = "tour_mode_choice"
HOME = "28861"  # one person without a car, who walks in base and takes the bus when it is free
TO_21 = "p.coef_age1619_da_multiplier[purpose, alt] * (chooser.age >= 16 and chooser.age <= 21)"
FARES = {"name": SCENARIO, "description": "Every transit fare is 0", "changes": [{"id": "skims/*_FAR", "value": "0"}]}
EDIT = {"model": MODE, "do": "change", "term": 1, "formula": TO_21, "label": "Aged 16 to 21"}
EDIT |= {"why": "Let the young driver term run to age 21"}
# of each picture: what is asked of choicegraph, what the page must show, and what has the ring (empty: what the chat points at)
SCENES = (
    (
        [
            ("open_app", {"page": "scenarios"}),
            ("write_scenario", FARES),
            ("point_at", {"what": f"*_FAR in {SCENARIO}"}),
        ],
        f"text={SCENARIO}",
        "",
    ),
    (
        [
            ("run_scenario", {"scenario": SCENARIO}),
            ("results", {"run": SCENARIO, "table": MODE}),
            ("open_app", {"page": "results", "run": SCENARIO, "named": MODE, "part": "change"}),
            ("point_at", {"what": "Transit"}),
        ],
        ".cresult:not(.cdim)",
        "row",
    ),
    (
        [
            ("open_app", {"run": SCENARIO, "show": MODE}),
            ("point_at", {"what": "The largest clear changes"}),
        ],
        "text=The largest clear changes",
        "list",
    ),
    (
        [
            ("open_app", {"page": "explain_household", "named": HOME, "run": "base"}),
            ("current_page", {}),
            ("open_app", {"page": "explain_household", "named": HOME, "run": SCENARIO}),
            ("current_page", {}),
            ("household_in_app", {"choice": MODE}),
            ("point_at", {"what": "Walk to bus"}),
        ],
        "text=Man, 56",
        "",
    ),
    ([("coefficients", {"model": MODE}), ("propose_edit", EDIT)], "text=proposes", ".pe-card"),
)
FACTS = {
    2: ("Transit: went from 30.8% to 40.1% (+9.2 points", "Walk: went from 42.2% to 35.8% (−6.4", "By car: went from 10.1% to 9.7% (−0.4"),
    4: (f"{MODE} (person 1): Walk,", f"{MODE} (person 1): Walk to bus, 40.9%", "- Walk: 51"),
}  # fmt: skip

WEBP = """async (png) => {
  const picture = await createImageBitmap(await (await fetch(`data:image/png;base64,${png}`)).blob());
  const canvas = Object.assign(document.createElement('canvas'), {width: picture.width, height: picture.height});
  canvas.getContext('2d').drawImage(picture, 0, 0);
  return canvas.toDataURL('image/webp', 0.82).split(',')[1];
}"""


async def address(app: asyncio.subprocess.Process) -> str:
    while line := (await app.stdout.readline()).decode():
        if found := re.search(r"http://\S+", line):
            return found[0]
    raise SystemExit("the app did not start")


async def ring_on(page: Page, its: str) -> list[float]:
    """Where the ring goes: around what the chat points at, or the row or the list that it begins, or an element. In parts of the picture."""
    points = its in ("", "row", "list")
    box = await page.locator(".chat-points" if points else its).first.bounding_box()
    if its == "row":
        box["width"] = WIDE - 36 - box["x"]
    if its == "list":
        box["height"] = HIGH - 8 - box["y"]
    edge = 0 if points else 6
    left, top = max(4, box["x"] - edge), max(4, box["y"] - edge)
    right, low = min(WIDE - 4, box["x"] + box["width"] + edge), min(HIGH - 4, box["y"] + box["height"] + edge)
    return [round(v, 4) for v in (left / WIDE, top / HIGH, (right - left) / WIDE, (low - top) / HIGH)]


async def record(project: Path, chromium: str | None) -> None:
    scenes = json.loads((DEMO / "scenes.json").read_text(encoding="utf-8"))
    me = (sys.executable, "-m", "choicegraph")
    app = await asyncio.create_subprocess_exec(
        *me, "ui", str(project), "--no-open", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    try:
        url = await address(app)
        chat = StdioServerParameters(command=me[0], args=[*me[1:], "mcp", str(project)])
        async with async_playwright() as p, stdio_client(chat) as (said, heard), ClientSession(said, heard) as client:
            await client.initialize()
            browser = await p.chromium.launch(executable_path=chromium)
            page = await browser.new_page(viewport={"width": WIDE, "height": HIGH}, device_scale_factor=2)
            await page.goto(url)
            for no, (asks, shows, rings) in enumerate(SCENES, 1):
                told = ""
                for tool, given in asks:
                    for _ in range(TRIES):
                        answer = await client.call_tool(tool, given)
                        said = "\n".join(part.text for part in answer.content if part.type == "text")
                        if tool != "point_at" or not said.startswith("Error"):
                            break
                        await page.wait_for_timeout(2000)  # a slow machine still draws what it is to point at
                    else:
                        await page.screenshot(path="what-the-page-showed.png")
                        raise SystemExit(f"picture {no}: {said}")
                    told += f"{said}\n"
                    if tool == "run_scenario":
                        while "finished" not in told:
                            answer = await client.call_tool("run_status", {"run": SCENARIO})
                            told += answer.content[0].text
                    if tool == "open_app":
                        if "run" in given:
                            await page.locator(shows).first.wait_for()
                        await page.wait_for_timeout(3000)  # the map's tiles, and boxes that fade in
                print(f"---------- {no}\n{told}")
                if missing := [fact for fact in FACTS.get(no, ()) if fact not in told]:
                    raise SystemExit(f"picture {no}: the words of scenes.json need a change, as no tool said {missing}")
                await page.locator(shows).first.wait_for()
                await page.wait_for_timeout(1000)
                scenes[no - 1]["ring"] = await ring_on(page, rings)
                # the demo draws the ring and Gumbel itself, over the picture, which stays when the commit of today is long past
                hide = await page.add_style_tag(
                    content=".chat-note, .chat-points, .chat-points-says, .ver { visibility: hidden !important }"
                )
                await page.mouse.move(WIDE / 2, 2)
                shot = await page.screenshot()
                await hide.evaluate("(style) => style.remove()")
                small = await page.evaluate(WEBP, base64.b64encode(shot).decode())
                (DEMO / scenes[no - 1]["picture"]).write_bytes(base64.b64decode(small))
            await browser.close()
    finally:
        app.terminate()
        await app.wait()
    (DEMO / "scenes.json").write_text(json.dumps(scenes, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(project: Path, chromium: str | None = None) -> None:
    with tempfile.TemporaryDirectory() as folder:
        mine = Path(folder).resolve() / "myregion"
        shutil.copytree(project, mine, ignore=shutil.ignore_patterns("history", SCENARIO, f"{SCENARIO}.yaml"))
        file = mine / "project.yaml"
        text = file.read_text(encoding="utf-8")
        if "ai_chat:" not in text:
            file.write_text(f"{text}\nai_chat:\n  share_simulated: true\n", encoding="utf-8")
        asyncio.run(record(mine, chromium))


if __name__ == "__main__":
    main(Path(sys.argv[1]), *sys.argv[2:])
