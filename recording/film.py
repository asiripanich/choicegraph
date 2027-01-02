"""Films Gumbel in the no-install version: the page as the docs make it, in a browser, then the frames of the video around it.

    uv run python recording/film.py DATA VOICE WORK OUT
"""

import base64
import json
import shutil
import subprocess
import sys
import threading
import time
import wave
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from playwright.sync_api import Page, sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts/ui_tab"))
import build  # noqa: E402

FPS, RATE = 30, 24000
data, voice, work, out = (Path(a).resolve() for a in sys.argv[1:5])
LINES = json.loads((HERE / "lines.json").read_text(encoding="utf-8"))
CURSOR = """addEventListener("DOMContentLoaded", () => {
  const c = document.createElement("div");
  c.innerHTML = '<svg width="26" height="32" viewBox="0 0 26 32"><path d="M2 2v23l6-5 4 10 5-2-4-10h8z" fill="#111" stroke="#fff" stroke-width="2"/></svg>';
  c.style.cssText = "position:fixed;left:-60px;top:0;z-index:99999;pointer-events:none";
  document.body.append(c);
  addEventListener("mousemove", (e) => { c.style.left = `${e.clientX - 2}px`; c.style.top = `${e.clientY - 2}px`; }, true);
});"""


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def serve(folder: Path) -> str:
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"


def sound_of(name: str, no: int) -> np.ndarray:
    with wave.open(str(voice / f"{name}-{no}.wav")) as f:
        return np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32) / 32768


LONG = {(name, no): len(sound_of(name, no)) / RATE for name, lines in LINES.items() for no in range(len(lines))}


class Film:
    """What the page shows, as the browser draws it, with the time of each picture."""

    def __init__(self, page: Page, folder: Path) -> None:
        self.page, self.folder, self.frames, self.marks = page, folder, [], {}
        folder.mkdir(parents=True)
        self.cdp = page.context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", self._keep)
        self.x, self.y = 900.0, 760.0

    def start(self) -> None:
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 93, "maxWidth": 2560, "maxHeight": 1600})

    def _keep(self, it: dict) -> None:
        name = f"{len(self.frames):05}.jpg"
        (self.folder / name).write_bytes(base64.b64decode(it["data"]))
        self.frames.append([it["metadata"]["timestamp"], name])
        self.cdp.send("Page.screencastFrameAck", {"sessionId": it["sessionId"]})

    def mark(self, name: str) -> None:
        self.marks[name] = time.time()

    def wait(self, seconds: float) -> None:
        self.page.wait_for_timeout(seconds * 1000)

    def click(self, what, name: str) -> None:
        """Move there in 0.8 s, rest, and click."""
        a, b, began = self.x, self.y, time.time()
        while (u := (time.time() - began) / 0.8) < 1:
            box = what.bounding_box()  # each time: Gumbel steps aside
            x, y = box["x"] + box["width"] * 0.6, box["y"] + box["height"] * 0.6
            e = u * u * (3 - 2 * u)
            self.page.mouse.move(a + (x - a) * e, b + (y - b) * e)
            self.wait(0.025)
        self.page.mouse.move(x, y)
        self.x, self.y = x, y
        self.wait(0.35)
        self.mark(name)
        self.page.mouse.click(x, y)


def record() -> Film:
    site = work / "site"
    pages = site / "dev/in-your-browser"
    listed = [{"name": name, "label": name, "app": True} for name in ("dev", "0.9.0", "0.8.0")]
    pages.mkdir(parents=True)
    (site / "versions.json").write_text(json.dumps(listed), encoding="utf-8")
    build.make_project(project := work / "myregion", data)
    build.run(project)
    build.build(pages, project)
    address = f"{serve(site)}/dev/in-your-browser/index.html"
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--window-size=1280,800", "--force-device-scale-factor=1.5", "--hide-scrollbars"])
        page = browser.new_context(no_viewport=True).new_page()
        page.add_init_script(CURSOR)
        film = Film(page, work / "stage/frames")
        film.start()
        page.goto(address)
        page.locator(".tg-greets").wait_for()
        film.mark("greets")
        print("window", page.evaluate("[innerWidth, innerHeight, devicePixelRatio]"))
        page.locator(".tg-says").wait_for(timeout=180_000)
        film.mark("note")
        film.wait(4.5)
        film.click(page.get_by_role("button", name="See a recorded demo"), "demo1")
        demo = page.get_by_role("dialog", name="Recorded demo")
        for no in range(1, 6):
            demo.get_by_role("img", name=f"{no} of 5").wait_for()
            film.wait(6)
            if no < 5:
                film.click(demo.get_by_role("button", name="Next"), f"demo{no + 1}")
        film.click(demo.get_by_role("button", name="Get it on your computer"), "try")
        film.wait(5)
        film.click(page.get_by_role("button", name="Done"), "done")
        film.wait(2.5)
        film.click(page.get_by_role("button", name="Gumbel, the mascot"), "again")
        film.wait(1.5)
        film.click(page.get_by_role("button", name="Hide Gumbel"), "hide")
        film.wait(1.6)
        film.mark("end")
        film.cdp.send("Page.stopScreencast")
        film.wait(0.3)
        browser.close()
    took = film.frames[-1][0] - film.frames[0][0]
    print("marks", {k: round(v - film.frames[0][0], 2) for k, v in film.marks.items()})
    print(f"{len(film.frames)} pictures in {took:.1f} s")
    return film


def plan(film: Film) -> dict:
    m = film.marks
    rings = [s["ring"] for s in json.loads((ROOT / "scripts/ui_tab/demo/scenes.json").read_text(encoding="utf-8"))]
    parts, lines = [{"at": 0.0, "lasts": 2.8, "title": "Meet Gumbel in your browser"}], []
    t = 2.8

    def part(no: int, head: str, name: str, begins: float = 0.45, gap: float = 0.3, after: float = 0.5) -> tuple[dict, list[float]]:
        nonlocal t
        its, now, at = {"at": t, "no": no, "head": head, "shots": []}, t + begins, []
        for k, says in enumerate(LINES[name]):
            at.append(now)
            lines.append({"at": now, "to": now + LONG[name, k] + 0.15, "says": shown(says), "voice": [name, k]})
            now += LONG[name, k] + gap
        its["lasts"] = now - gap + after - t
        t += its["lasts"]
        parts.append(its)
        return its, at

    def shot(its: dict, at: float, begin: float, end: float, near: list[float] | None = None) -> None:
        its["shots"].append({"at": at, "from": begin, "to": end, "near": near})

    def near(no: int) -> list[float]:
        """Between the ring and Gumbel's words, in parts of the window, where the demo is about 947 px wide."""
        x, _, wide, _ = rings[no - 1]
        return [0.13 + 0.74 * min(0.7, x + wide / 2), 0.66, 1.28]

    its, _ = part(1, "While the app loads", "greet")
    shot(its, its["at"], m["greets"] + 0.1, m["note"] - 0.4)

    its, at = part(2, "When you ask", "ask", after=0.9)
    over = its["at"] + its["lasts"]
    shot(its, its["at"], m["note"] - 1.0, m["demo1"] - 1.4)
    shot(its, over - 2.0, m["demo1"] - 1.3, m["demo1"] + 0.7, None)

    its, at = part(3, "Five questions", "demo", gap=0.75, after=0.9)
    stops = [its["at"], *(x - 0.45 for x in at[1:])]
    for no, begins in enumerate(stops, 1):
        ends = m.get(f"demo{no + 1}", m["try"]) - 1.3
        shot(its, begins, m[f"demo{no}"] + 1.15, ends, near(no))

    its, at = part(4, "Your turn", "try", after=1.6)
    shot(its, its["at"], m["try"] + 0.35, m["done"] - 1.3)
    shot(its, at[1] - 0.1, m["hide"] - 1.5, m["end"])

    parts.append({"at": t, "lasts": 3.6, "title": "Try it in your browser", "small": "Read more in the docs"})
    parts[-1]["note"] = "Recorded with the development version, January 2027. The demo is a recording. Computer-generated voice."
    return {"parts": parts, "lines": lines, "frames": film.frames, "lasts": t + 3.6}


def shown(says: str) -> str:
    return says.replace("Press: see a recorded demo.", "Press “See a recorded demo”.")


def draw(its: dict) -> None:
    stage = work / "stage"
    shutil.copy(HERE / "stage.html", stage / "index.html")
    shutil.copytree(ROOT / "docs/_static/fonts", stage / "fonts")
    shutil.copy(ROOT / "docs/_static/logo/choicegraph-light.svg", stage / "logo.svg")
    track = np.zeros(int(its["lasts"] * RATE), np.float32)
    for line in its["lines"]:
        sound, at = sound_of(*line["voice"]), int(line["at"] * RATE)
        track[at : at + len(sound)] += sound
    with wave.open(str(work / "voice.wav"), "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", ""))
        f.writeframes((np.clip(track, -1, 1) * 32767).astype(np.int16).tobytes())
    film = out / "gumbel-in-the-browser.mp4"
    encode = f"ffmpeg -v error -y -f image2pipe -c:v mjpeg -r {FPS} -i - -i {work / 'voice.wav'} -af loudnorm=I=-16:TP=-1.5 -ar 48000 -ac 1 -c:a aac -b:a 96k".split()
    encode += ["-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    encode += "-c:v libx264 -preset slow -crf 20 -movflags +faststart -t".split() + [f"{its['lasts']:.3f}", str(film)]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        page.goto(f"{serve(stage)}/index.html")
        page.evaluate("(p) => begin(p)", its)
        to = subprocess.Popen(encode, stdin=subprocess.PIPE)
        for k in range(int(its["lasts"] * FPS)):
            page.evaluate("(t) => render(t)", k / FPS)
            to.stdin.write(page.screenshot(type="jpeg", quality=95))
        to.stdin.close()
        if to.wait():
            raise SystemExit("ffmpeg failed")
        second = next(x for x in its["parts"] if x.get("no") == 3)["shots"][1]["at"]
        page.evaluate("(t) => render(t, true)", second + 2.2)
        page.screenshot(type="png", path=out / "cover.png")
        browser.close()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(out / "cover.png"), "-vf", "scale=1280:720:flags=lanczos", "-q:v", "3", str(out / "gumbel-in-the-browser.jpg")], check=True)
    (out / "cover.png").unlink()


out.mkdir(parents=True, exist_ok=True)
its = plan(record())
(out / "plan.json").write_text(json.dumps({**its, "frames": len(its["frames"])}, indent=1), encoding="utf-8")
print("lasts", round(its["lasts"], 2))
draw(its)
