

@pytest.fixture(autouse=True)
def trial(request, browser, monkeypatch):
    """After every test: does a canvas still come out on a screenshot? After those of the map: what is on its canvas?"""
    import subprocess

    said, seen = [], []
    new = browser.new_context

    def watched(**how):
        context = new(**how)
        context.on("page", lambda p: (seen.append(p), p.on("console", lambda m: said.append(m.text[:300])), p.on("pageerror", lambda e: said.append(f"ERROR {e}"[:300]))))
        return context

    monkeypatch.setattr(browser, "new_context", watched)
    if "page" in request.fixturenames:
        request.getfixturevalue("page")
    yield
    name = request.node.name
    count = """async ([png, rgb]) => { const image = new Image(), canvas = document.createElement("canvas"), c = canvas.getContext("2d");
      image.src = `data:image/png;base64,${png}`; await image.decode(); [canvas.width, canvas.height] = [image.width, image.height]; c.drawImage(image, 0, 0);
      const all = c.getImageData(0, 0, image.width, image.height).data, n = new Map();
      for (let i = 0; i < all.length; i += 4) { const k = [all[i], all[i+1], all[i+2]].join(); n.set(k, (n.get(k) || 0) + 1); }
      return [...n].sort((a, b) => b[1] - a[1]).slice(0, 7); }"""
    fresh = new(viewport={"width": 300, "height": 200})
    try:
        own = fresh.new_page()
        own.set_content('<body style="margin:0"><canvas id=c width=300 height=200></canvas>')
        read = own.evaluate("""() => { const c = document.getElementById("c").getContext("2d", { alpha: false }); if (!c) return "no context";
          c.fillStyle = "#5b21c9"; c.fillRect(0, 0, 300, 200); return [...c.getImageData(5, 5, 1, 1).data].join(); }""")
        shot = own.evaluate(count, [base64.b64encode(own.screenshot()).decode(), 0])
        rss = subprocess.run("ps axo rss,comm | grep -i webkit | awk '{n++; s+=$1; k=$2; sub(/.*\\//,\"\",k); m[k]+=$1; q[k]++} END {for (k in m) printf \"%s x%d %dMB; \", k, q[k], m[k]/1024}'", shell=True, capture_output=True, text=True).stdout
        print(f"TRIAL {name[:60]} | read {read} | shot {shot[:2]} | {rss}")
        if "streets" in name or "quiet_map_is" in name:
            print("TRIAL said", said[:10])
            for p in seen:
                if p.is_closed():
                    print("TRIAL closed")
                    continue
                png = base64.b64encode(p.screenshot()).decode()
                print("TRIAL colours", own.evaluate(count, [png, 0]))
                try:
                    print("TRIAL canvas", p.evaluate("""() => [...document.querySelectorAll("canvas")].map((k) => { const c = k.getContext("2d"); if (!c) return "no context";
                      try { const d = c.getImageData(k.width / 2, k.height / 2, 1, 1).data; return [k.className, k.width, k.height, ...d].join(); } catch (e) { return `${k.className} ${k.width} ${k.height} ${e}`; } })"""))
                except Exception as e:
                    print("TRIAL canvas failed", e)
                for i in range(0, len(png), 4000):
                    print(f"PNG {name[:20]} {i // 4000:04} {png[i : i + 4000]}")
    except Exception as e:
        print("TRIAL failed", name, repr(e)[:300])
    fresh.close()
