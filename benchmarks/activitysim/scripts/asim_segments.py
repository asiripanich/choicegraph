"""Merge one model's per-segment specs into one spec whose coefficients are indexed by a chooser column.

The code is `choicegraph.extensions.activitysim.importer.segments`; this keeps the old command line.
"""

from choicegraph.extensions.activitysim.importer.segments import *  # noqa: F403
from choicegraph.extensions.activitysim.importer.segments import main

if __name__ == "__main__":
    main()
