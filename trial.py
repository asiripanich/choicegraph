

def test_trial_mac(shaped, browser):
    """What the map looks like, and which colours its canvas holds."""
    import os
    from pathlib import Path

    out = Path(os.environ["TRIAL"])
    out.mkdir(parents=True, exist_ok=True)
    top = """(all) => { const n = new Map(); for (let i = 0; i < all.length; i += 4) { const k = [all[i], all[i+1], all[i+2], all[i+3]].join(); n.set(k, (n.get(k) || 0) + 1); }
      return [...n].sort((a, b) => b[1] - a[1]).slice(0, 9); }"""
    of_png = f"""async (png) => {{ const image = new Image(), canvas = document.createElement("canvas"), c = canvas.getContext("2d");
      image.src = `data:image/png;base64,${{png}}`; await image.decode(); [canvas.width, canvas.height] = [image.width, image.height]; c.drawImage(image, 0, 0);
      return ({top})(c.getImageData(0, 0, image.width, image.height).data); }}"""
    of_canvas = f"""() => {{ const canvas = document.querySelector(".zm-ground"), c = canvas.getContext("2d", {{ alpha: false }});
      return [canvas.width, canvas.height, devicePixelRatio, JSON.stringify(c.getContextAttributes && c.getContextAttributes()), ({top})(c.getImageData(0, 0, canvas.width, canvas.height).data), canvas.toDataURL()]; }}"""
    window = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    window.route("https://tile.openstreetmap.org/**", lambda r: r.fulfill(body=picture((90, 90, 90)), content_type="image/png"))
    page = window.new_page()
    page.set_default_timeout(PATIENCE)
    go(page, shaped, "results?base=base&show=map&area=zones")
    page.get_by_role("article", name="Map").wait_for()

    def tell(name: str) -> None:
        page.wait_for_timeout(1500)
        for part, png in (("map", page.locator(".zm-items").screenshot()), ("page", page.screenshot())):
            (out / f"{name}-{part}.png").write_bytes(png)
            print("TRIAL", out.name, name, part, page.evaluate(of_png, base64.b64encode(png).decode()))
            if part == "map":
                text = base64.b64encode(png).decode()
                for i in range(0, len(text), 4000):
                    print(f"PNG {out.name}-{name} {i // 4000:04} {text[i : i + 4000]}")
        key = page.locator(".ckeys i").evaluate_all("all => all.map((i) => getComputedStyle(i).backgroundColor)")
        print("TRIAL key", key)
        if name == "osm":
            return
        *about, url = page.evaluate(of_canvas)
        (out / f"{name}-canvas.png").write_bytes(base64.b64decode(url.partition(",")[2]))
        print("TRIAL", out.name, name, "canvas", about)

    print("TRIAL", browser.version, page.evaluate("navigator.userAgent"))
    tell("none")
    if "lies_under" in globals():
        lies_under(page, "OpenStreetMap")
        tell("osm")
    window.close()
