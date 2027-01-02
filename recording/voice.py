"""Speaks the lines of lines.json with Kokoro: OUT/NAME-NO.wav, 24 kHz."""

import json
import sys
from pathlib import Path

import numpy as np
import soundfile
from kokoro import KPipeline

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
speak = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M")
for name, lines in json.loads((Path(__file__).parent / "lines.json").read_text(encoding="utf-8")).items():
    for no, line in enumerate(lines):
        sound = np.concatenate([np.asarray(audio) for _, _, audio in speak(line, voice="af_heart", speed=1.05)])
        loud = np.flatnonzero(np.abs(sound) > 0.01)
        sound = sound[max(0, loud[0] - 1200) : loud[-1] + 2400]
        soundfile.write(out / f"{name}-{no}.wav", sound, 24000)
        print(name, no, round(len(sound) / 24000, 2), line)
