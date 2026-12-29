

def test_trial_mac(shaped, browser, monkeypatch):
    """Does the map come back after the graphics of the browser died, once somebody comes back to the page?"""
    import subprocess

    of_png = """async (png) => { const image = new Image(), canvas = document.createElement("canvas"), c = canvas.getContext("2d");
      image.src = `data:image/png;base64,${png}`; await image.decode(); [canvas.width, canvas.height] = [image.width, image.height]; c.drawImage(image, 0, 0);
      const all = c.getImageData(0, 0, image.width, image.height).data, n = new Map();
      for (let i = 0; i < all.length; i += 4) { const k = [all[i], all[i+1], all[i+2]].join(); n.set(k, (n.get(k) || 0) + 1); }
      return [...n].sort((a, b) => b[1] - a[1]).slice(0, 4).map((x) => x.join(":")).join("  "); }"""

    def get(box, file, told, stop) -> None:
        west, south, east, north = around = quiet.around(box)
        wide, tall = round((east - west) * quiet.FINE), round((north - south) * quiet.FINE)
        layers = {"green": [], "water": [[[0, 0, wide, 0, 0, tall, -wide, 0, 0, -tall]]], "streams": [], "roads": [[], [], [], []], "names": []}
        file.parent.mkdir(exist_ok=True)
        file.write_bytes(gzip.compress(f"{json.dumps({'release': 'x', 'box': around, 'streets': True, 'credit': quiet.CREDIT})}\n{json.dumps(layers)}".encode()))

    monkeypatch.setattr(quiet, "get", get)
    import os
    for kind in (os.environ["KIND"],):
        window = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        window.route("https://tile.openstreetmap.org/**", lambda r: r.fulfill(body=picture((90, 90, 90)), content_type="image/png"))
        page = window.new_page()
        page.set_default_timeout(PATIENCE)
        go(page, shaped, "results?base=base&show=map&area=zones")
        page.get_by_role("article", name="Map").wait_for()
        if kind.startswith("Quiet"):
            page.get_by_role("button", name="Base map").click()
            page.get_by_role("radio", name=kind, exact=True).check()
            page.get_by_role("button", name="Get the map").click()
            page.get_by_text("Kept with the project, and works without the internet.").wait_for()
            page.keyboard.press("Escape")
        elif kind != "None":
            lies_under(page, kind)
        page.wait_for_timeout(2000)
        tell = lambda name: print("TRIAL", kind, "|", name, "|", page.evaluate(of_png, base64.b64encode(page.locator(".zm-items").screenshot()).decode()), flush=True)
        tell("before")
        print("TRIAL kill", subprocess.run("pkill -9 -f 'WebKit[.]GPU'", shell=True).returncode)
        page.wait_for_timeout(3000)
        tell("after the kill")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(1500)
        tell("back at the page")
        if kind == "None":
            png = base64.b64encode(page.locator(".zm-items").screenshot()).decode()
            for i in range(0, len(png), 4000):
                print(f"PNG after {i // 4000:04} {png[i : i + 4000]}")
        window.close()
