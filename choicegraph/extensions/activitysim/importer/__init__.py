"""Import an ActivitySim configs folder into a choicegraph project (`choicegraph import activitysim`).

translator.py turns one pandas expression into choicegraph's, spec.py one spec sheet and its
coefficients into a choicegraph spec; project.py reads a whole configs folder (settings.yaml,
each model's yaml, the input tables) and writes a project folder and its report of what could
not be converted.
"""
