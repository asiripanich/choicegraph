"""Temporary: a console with its screen, Ctrl-C, a file of the run that is open, and long paths on Windows."""

import ctypes
import signal
import subprocess
import sys
import time
import traceback
from ctypes import wintypes
from pathlib import Path

k = ctypes.WinDLL("kernel32", use_last_error=True)
CG = str(Path(sys.executable).with_name("choicegraph"))
ME = str(Path(__file__).resolve())
work = Path(sys.argv[2] if sys.argv[1] == "inside" else sys.argv[1])


def pythons():
    """The Python processes of the venv and what they started: (pid, parent, command)."""
    say = "Get-CimInstance Win32_Process -Filter \"name like 'python%' or name like 'choicegraph%'\" | % { \"$($_.ProcessId)|$($_.ParentProcessId)|$($_.CommandLine)\" }"
    out = subprocess.run(["pwsh", "-NoProfile", "-Command", say], capture_output=True, encoding="utf-8").stdout
    return {int(l.split("|")[0]): l for l in out.splitlines() if "|" in l}


class Coord(ctypes.Structure):
    _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]


def screen():
    """What the console of this process shows."""
    k.CreateFileW.restype = wintypes.HANDLE
    h = wintypes.HANDLE(k.CreateFileW("CONOUT$", 0xC0000000, 3, None, 3, 0, None))
    lines, n = [], wintypes.DWORD()
    buf = ctypes.create_unicode_buffer(400)
    for y in range(60):
        n.value = 0
        k.ReadConsoleOutputCharacterW(h, buf, 120, Coord(0, y), ctypes.byref(n))
        lines.append(buf[: n.value].rstrip())
    k.CloseHandle(h)
    return "\n".join(l for l in lines if l)


def inside():
    """In a console of its own: run, look at the screen, press Ctrl-C when the run is in its blocks, and wait."""
    out, after, args = Path(sys.argv[3]), sys.argv[4], sys.argv[5:]
    k.SetConsoleCtrlHandler(None, False)  # Ctrl-C may be off in what started this
    said, seen, pressed = [], "", None
    p = subprocess.Popen([CG, *args], cwd=work)
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # this process goes on
    t0 = time.monotonic()
    while p.poll() is None and time.monotonic() - t0 < 200:
        time.sleep(0.3)
        now = screen()
        seen = max(seen, now, key=len)
        if after != "never" and pressed is None and after in now:
            time.sleep(2)
            said.append(f"pythons before: {len(pythons())}")
            pressed = time.monotonic()
            said.append(f"pressed: {k.GenerateConsoleCtrlEvent(0, 0)}")
    if pressed:
        said.append(f"ended {time.monotonic() - pressed:.1f} s after Ctrl-C")
    time.sleep(1)
    said.append(f"exit code {p.poll()}; pythons after: {len(pythons())} (this one is of them)")
    said += ["---- the fullest screen", seen, "---- the last screen", screen()]
    out.write_text("\n".join(map(str, said)), encoding="utf-8")


def console(title, after, *args):
    out = work / "console.txt"
    out.unlink(missing_ok=True)
    before = pythons()
    p = subprocess.Popen(
        [sys.executable, ME, "inside", str(work), str(out), after, *args], creationflags=subprocess.CREATE_NEW_CONSOLE
    )
    code = p.wait(400)
    print(f"\n======== {title}: helper {code}")
    print(out.read_text(encoding="utf-8") if out.exists() else "NOTHING WRITTEN")
    left = {pid: l for pid, l in pythons().items() if pid not in before}
    print("processes left:", left or "none")


def cg(*args, cwd=work, show=6):
    done = subprocess.run([CG, *map(str, args)], capture_output=True, cwd=cwd)
    text = (done.stdout + done.stderr).decode("utf-8")
    print(f"-> {done.returncode} choicegraph {' '.join(map(str, args))[:200]}")
    print("\n".join("     | " + line[:900] for line in text.splitlines()[-show:]))
    return done.returncode


if sys.argv[1] == "inside":
    try:
        inside()
    except BaseException:
        Path(sys.argv[3]).write_text(traceback.format_exc(), encoding="utf-8")
    sys.exit()

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
console("a run in its console", "never", "run", "trial", "--name", "seen")
console("a run in blocks in its console", "never", "run", "trial", "--name", "seen2", "--workers", "2")
console("Ctrl-C in one process", "of 45 steps", "run", "trial", "--name", "c1")
console("Ctrl-C in blocks", "of 2 done", "run", "trial", "--name", "c2", "--workers", "2")
console("Ctrl-C in blocks with --cores", "of 2 done", "run", "trial", "--name", "c3", "--workers", "2", "--cores", "2")
print(sorted(p.name for p in (work / "trial/runs").iterdir()))
cg("list", "trial", show=20)
cg("run", "trial", "--name", "c2", show=2)  # over the interrupted one

(work / "trial/scenarios/cheap.yaml").write_text("constants: {costPerMile: 4.0}\n")
console("Ctrl-C in two scenarios at once", "== run 2", "run", "trial", "--scenario", "dear,cheap", "--at-once", "2")
print("\n======== a file of the run is open in another program")
cg("run", "trial", "--name", "seen", show=1)
for name in ("run.log", "outputs"):
    file = next(p for p in [work / "trial/runs/seen" / name] if p.exists())
    file = file if file.is_file() else next(file.rglob("*.parquet"))
    with open(file, "rb"):
        print("open:", file)
        cg("run", "trial", "--name", "seen")
    print(sorted(p.name for p in (work / "trial/runs").iterdir()))
cg("run", "trial", "--name", "seen", show=2)
print(sorted(p.name for p in (work / "trial/runs").iterdir()))

print("\n======== long paths")
key = r"HKLM\SYSTEM\CurrentControlSet\Control\FileSystem"
for on in ("1", "0"):
    subprocess.run(["reg", "add", key, "/v", "LongPathsEnabled", "/t", "REG_DWORD", "/d", on, "/f"], check=True)
    for n in (60, 140, 170, 200):  # characters of the project's folder before trial\
        deep = Path(f"C:\\long{on}" + ("\\" + "x" * 48) * 5)
        root = Path(str(deep)[:n].rstrip("\\"))
        if on == "0" and n == 200:
            continue
        code = "import shutil, sys; shutil.copytree(sys.argv[1], sys.argv[2], ignore=shutil.ignore_patterns('runs'))"
        made = subprocess.run(
            [sys.executable, "-c", code, str(work / "trial"), str(root / "trial")], capture_output=True
        )
        print(
            f"long paths {'on' if on == '1' else 'off'}, the project's path has {len(str(root / 'trial'))} characters; copied: {made.returncode}"
        )
        if made.returncode:
            print(made.stderr.decode(errors="replace")[-600:])
            continue
        cg("run", ".", cwd=root / "trial", show=2)
        if cg("run", root / "trial", "--workers", "2", show=5 if on == "1" else 30) == 0:
            longest = max((len(str(p)) for p in root.rglob("*")), default=0)
            print("longest path of the project and the run:", longest)
