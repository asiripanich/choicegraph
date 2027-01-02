"""macOS's own crash reports, in short."""
import json, sys
from pathlib import Path
seen = Path("/tmp/seen"); old = set(seen.read_text().split("\n")) if seen.exists() else set()
found = [p for d in (Path.home()/"Library/Logs/DiagnosticReports", Path("/Library/Logs/DiagnosticReports")) if d.is_dir() for p in d.rglob("*.ips")]
print("REPORTS", len(found))
for p in found:
    if str(p) in old: continue
    old.add(str(p))
    try:
        head, _, body = p.read_text(errors="replace").partition("\n"); b = json.loads(body)
    except Exception as e: print("REPORT", p.name, "unreadable", e); continue
    print("REPORT", p.name, head[:300])
    for k in ("exception", "termination", "asi", "vmRegionInfo", "faultingThread", "uptime", "bug_type", "largestProcess", "memoryStatus"):
        if k in b: print("  ", k, json.dumps(b[k])[:600])
    images = b.get("usedImages", [])
    for t in b.get("threads", []):
        if t.get("triggered"):
            print("   thread", t.get("name"), t.get("queue"))
            for f in t.get("frames", [])[:30]:
                i = f.get("imageIndex", -1)
                print("     ", images[i].get("name") if 0 <= i < len(images) else "?", f.get("symbol", ""), f.get("symbolLocation", ""), hex(f.get("imageOffset", 0)))
seen.write_text("\n".join(old))
