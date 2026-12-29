"""Capture what a run prints, for docs/run-output.md and docs/cli.md: docs/mtc_loop_output/run-table.txt (a row for each step, of which the middle is
left out) and run-screen.txt (the live screen of a terminal, halfway).

    uv run python docs/capture_run.py PROJECT OUT_DIR

PROJECT is the MTC starter on 50,000 households, as docs/capture_gains.py makes it (`docs/capture_app.py DATA WORK gains`: WORK/gains/bay_area).
It is run twice, in about 2 minutes on 4 cores, and its saved runs stay as they are. Linux and macOS only: the screen is drawn on a
pseudo terminal.
"""

import os
import pty
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from choicegraph.core.reporting.colour import plain

WIDE, HIGH = 92, 40  # of the terminal
KEPT = (7, 6)  # steps shown at the start and at the end
AGAIN = re.compile(r"\r\x1b\[2K(?:\x1b\[1A\x1b\[2K)+")  # the terminal goes back up to draw the screen anew
COLOURS = {**os.environ, "FORCE_COLOR": "1", "TERM": "xterm-256color", "COLUMNS": str(WIDE), "LINES": str(HIGH)}


def table(project: Path, saved: Path) -> str:
    """A run small enough to go in one piece: every step in a row, with those in the middle left out."""
    words = [sys.executable, "-m", "choicegraph", "run", "--sample", "5000", "--out", str(saved)]
    done = subprocess.run(words, cwd=project, env=COLOURS, stdout=subprocess.PIPE, encoding="utf-8", check=True)
    lines = [line for line in done.stdout.splitlines() if not plain(line).startswith("local.yaml sets")]
    steps = [i for i, line in enumerate(lines) if re.match(r"\s+\d\d:\d\d:\d\d\s+\d+  ", plain(line))]
    lines[steps[KEPT[0]] : steps[-KEPT[1]]] = ["    ..."]
    return "\n".join(["$ choicegraph run --sample 5000", *lines]).replace(str(saved), "runs/base") + "\n"


def screen(project: Path, saved: Path) -> str:
    """The live screen of a run in blocks, in the middle of its longest phase."""
    ours, theirs = pty.openpty()
    words = [sys.executable, "-m", "choicegraph", "run", "--out", str(saved)]
    run = subprocess.Popen(words, cwd=project, env=COLOURS, stdout=theirs, stderr=theirs, close_fds=True)
    os.close(theirs)
    drawn = bytearray()
    while True:
        try:
            piece = os.read(ours, 65536)
        except OSError:  # Linux says so when the other end is closed
            break
        if not piece:
            break
        drawn += piece
    if run.wait():
        raise RuntimeError(f"the run failed:\n{drawn.decode()[-2000:]}")
    frames = AGAIN.split(drawn.decode("utf-8").replace("\r\n", "\n"))
    blocks = [f for f in frames if re.search(r"\n\s+b1 +\d+/\d+", plain(f)) and " 0 of " in plain(f)]
    drawing = (
        blocks[len(blocks) * 3 // 5].strip("\n").replace("\x1b[38;5;237m", "\x1b[2m")
    )  # the bar's empty part, in a colour of the docs
    lines = [line.rstrip() for line in re.sub(r"\x1b\[\d+m( +)\x1b\[0m", r"\1", drawing).splitlines()]
    return "\n".join(["$ choicegraph run", "", *lines]) + "\n"


def main(project: Path, out: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        for name, made in (("run-table", table), ("run-screen", screen)):
            (out / f"{name}.txt").write_text(made(project, Path(tmp) / name / "base"), encoding="utf-8")
            print(name, flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
