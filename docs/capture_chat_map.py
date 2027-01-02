"""Take the picture of the map in an AI chat that docs/ai-chat-map.md shows: how the riders of the transit lines change if fares are halved
(docs/_static/chat-map.png).

    uv run --extra mcp --extra aequilibrae --group browser python docs/capture_chat_map.py PROJECT OUT_DIR [CHROMIUM]

PROJECT is the whole Bay Area as examples/mtc/loop-region/build.py makes it, with 50,000 households, its riders put on the lines and its run `base`
(docs/capture_app.py makes one), and CHROMIUM a browser to use instead of Playwright's own. The scenario is written and run, unless the project has
that run already. The map under it comes from OpenStreetMap.
"""

import sys
from pathlib import Path

from capture_calibration_counts import choicegraph
from capture_chat import FRAME, PROGRAM
from playwright.sync_api import sync_playwright

from choicegraph.chat.answers import Chat
from choicegraph.chat.map_page import page as whole_page
from choicegraph.chat.maps import Asked

HALF = "half_fares"
SAYS = "Transit costs half of what it does today; nothing else changes"
BAY = (0.46, 0.45)  # where the map goes nearer, as shares of its width and height


def main(project: Path, out: Path, chromium: str | None = None) -> None:
    chat = Chat(project)
    if not (project / "runs" / HALF / "run.json").exists():
        if not (project / "scenarios" / f"{HALF}.yaml").exists():
            print(chat.write_scenario(HALF, SAYS, [{"id": "skims/*_FAR", "value": "-50%"}]))
        choicegraph("run", str(project), "--scenario", HALF)
    told = chat.network(HALF, "", Asked("transit", "", "AM", True))
    print(told.text)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1000, "height": 900}, device_scale_factor=1.5)
        page.set_content(FRAME)
        page.evaluate(PROGRAM, [whole_page("map.html", ("zone-map.css",)), told.map])
        chart = page.frame_locator("iframe")
        chart.get_by_role("button", name="Map layers").click()
        chart.get_by_role("radio", name="OpenStreetMap").check()
        page.keyboard.press("Escape")
        chart.locator(":focus").evaluate("e => e.blur()")
        ground = chart.locator("canvas").first.bounding_box()
        assert ground is not None
        page.mouse.move(ground["x"] + BAY[0] * ground["width"], ground["y"] + BAY[1] * ground["height"])
        page.mouse.wheel(0, -600)
        page.mouse.move(0, 0)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(2000)  # the map is painted
        page.locator("iframe").screenshot(path=out / "_static/chat-map.png")
        print("chat-map")
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), *sys.argv[3:4])
