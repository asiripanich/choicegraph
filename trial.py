

def test_trial_mac(shaped, browser):
    """Does the map come back after the graphics of the browser died, or while the memory is short?"""
    import os
    import subprocess
    import time

    of_png = """async (png) => { const image = new Image(), canvas = document.createElement("canvas"), c = canvas.getContext("2d");
      image.src = `data:image/png;base64,${png}`; await image.decode(); [canvas.width, canvas.height] = [image.width, image.height]; c.drawImage(image, 0, 0);
      const all = c.getImageData(0, 0, image.width, image.height).data, n = new Map();
      for (let i = 0; i < all.length; i += 4) { const k = [all[i], all[i+1], all[i+2]].join(); n.set(k, (n.get(k) || 0) + 1); }
      return [(n.get("91,33,201") || 0), [...n].sort((a, b) => b[1] - a[1]).slice(0, 3).map((x) => x.join(":"))]; }"""
    sh = lambda what: subprocess.run(what, shell=True, capture_output=True, text=True)
    gpu = lambda: sh("pgrep -f WebKit[.]GPU").stdout.split()

    def opened():
        window = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        page = window.new_page()
        page.set_default_timeout(PATIENCE)
        page.on("console", lambda m: print("TRIAL   console", m.text[:200]))
        page.on("pageerror", lambda e: print("TRIAL   pageerror", str(e)[:200]))
        page.on("crash", lambda: print("TRIAL   page crashed"))
        go(page, shaped, "results?base=base&show=map&area=zones")
        page.get_by_role("article", name="Map").wait_for()
        page.evaluate("""() => { for (const k of document.querySelectorAll("canvas")) for (const e of ["contextlost", "contextrestored"]) k.addEventListener(e, () => console.log(k.className, e)); }""")
        page.wait_for_timeout(1000)
        return page

    def tell(page, name: str, *, image=False) -> None:
        try:
            png = base64.b64encode(page.locator(".zm-items").screenshot()).decode()
            canvas = page.evaluate("""() => { const k = document.querySelector(".zm-ground"), c = k.getContext("2d", { alpha: false }); if (!c) return "no context";
              const all = c.getImageData(0, 0, k.width, k.height).data; let n = 0, black = 0;
              for (let i = 0; i < all.length; i += 4) { if (all[i] === 91 && all[i+1] === 33 && all[i+2] === 201) n++; if (!all[i] && !all[i+1] && !all[i+2]) black++; }
              return [n, black, c.isContextLost ? c.isContextLost() : "?"].join(" "); }""")
            print(f"TRIAL {name} | on the screen {page.evaluate(of_png, png)} | on the canvas {canvas} | gpu {gpu()}", flush=True)
            if image:
                for i in range(0, len(png), 4000):
                    print(f"PNG {name.replace(' ', '-')} {i // 4000:04} {png[i : i + 4000]}")
        except Exception as e:
            print("TRIAL", name, "failed", repr(e)[:300], flush=True)

    page = opened()
    tell(page, "start")
    for n in range(3):
        print("TRIAL kill", gpu(), sh("pkill -9 -f WebKit[.]GPU").returncode)
        page.wait_for_timeout(2500)
        tell(page, f"old page after kill {n}", image=not n)
        page.mouse.move(700, 500)
        page.mouse.wheel(0, 120)
        page.wait_for_timeout(1500)
        tell(page, f"old page zoomed after kill {n}")
        later = opened()
        tell(later, f"new page after kill {n}")
        later.context.close()
    page.context.close()
    page = opened()
    tell(page, "fresh")
    for level in ("warn", "critical"):
        did = sh(f"sudo -n memory_pressure -S -l {level}")
        print("TRIAL pressure", level, did.returncode, did.stderr[:200])
        page.wait_for_timeout(3000)
        tell(page, f"old page at {level}")
        later = opened()
        tell(later, f"new page at {level}", image=level == "critical")
        later.context.close()
    held = []
    for n in range(8):
        held.append(os.urandom(1024**3))
        print("TRIAL held", n + 1, "GB", sh("sysctl vm.swapusage kern.memorystatus_vm_pressure_level").stdout.replace("\n", " "))
        time.sleep(1)
        tell(page, f"old page with {n + 1} GB")
        later = opened()
        tell(later, f"new page with {n + 1} GB")
        later.context.close()
    page.context.close()
