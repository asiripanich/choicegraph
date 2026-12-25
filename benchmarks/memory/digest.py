"""The DIGEST of saved runs, one line a run: two runs that made the same choices print the same.

    uv run python benchmarks/memory/digest.py RUN [RUN ...]

RUN is the folder of a saved run (PROJECT/runs/NAME, or what --out named). README.md says what a DIGEST is.
"""

import json
import sys

from measure import digest  # beside this script

import choicegraph

if __name__ == "__main__":
    for run in sys.argv[1:]:
        print(run, json.dumps(digest(choicegraph.load(run))))
